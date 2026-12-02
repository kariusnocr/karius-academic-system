"""Bộ kiểm thử cho quy trình tự động cài đặt thư viện & công cụ trên Android (APK Chaquopy & Termux):
- Không gọi `sys.executable -m pip` (gây mã lỗi 1) trên Android APK gốc (`chaquopy_apk`)
- Tự động tải, kiểm chứng SHA-256 & giải nén wheel thuần Python (`*-none-any.whl`) kể cả phụ thuộc bắc cầu vào `android_site_packages`
- Từ chối wheel có đường dẫn không an toàn (ZipSlip) hoặc sai SHA-256
- Bỏ qua các thư viện desktop-only (`fastapi`, `uvicorn`, `pywebview`) & thư viện C/native (`Pillow`, `numpy`) một cách sạch sẽ trên `chaquopy_apk`
- Xử lý hộp cát Android (`SELinux/W^X`) cho công cụ CLI mà không báo lỗi thiếu `winget/pkg`
- Hỗ trợ trình quản lý gói `pkg` trên Android Termux (`termux`)
- Kiểm chứng cấu hình `packaging/android/app/build.gradle`, `install_android_termux.sh`, `doctor.py` & giao diện di động (`index.html`, `app.js`, `styles.css`).
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from karius_academic_system import core as sc
from karius_academic_system.ops import doctor, setup_tools

REPO_ROOT = Path(__file__).resolve().parent.parent


def _make_wheel_bytes(files: dict[str, str]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, content in files.items():
            zf.writestr(name, content)
    return buf.getvalue()


class _FakeHttpResp:
    def __init__(self, payload: bytes) -> None:
        self._payload = payload

    def read(self) -> bytes:
        return self._payload

    def __enter__(self) -> "_FakeHttpResp":
        return self

    def __exit__(self, *args) -> None:
        return None


class TestAndroidAutoSetupAndDoctor(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self._env_backup = {
            k: os.environ.get(k)
            for k in (
                "KAS_CONFIG_DIR",
                "KAS_DATA_DIR",
                "KAS_TESSDATA_DIR",
                "KAS_ANDROID_RUNTIME",
                "KAS_BACKEND",
            )
        }
        self._sys_path_backup = list(sys.path)
        os.environ["KAS_CONFIG_DIR"] = str(self.root / "cfg")
        os.environ["KAS_DATA_DIR"] = str(self.root / "data")
        os.environ["KAS_TESSDATA_DIR"] = str(self.root / "tessdata")
        os.environ.pop("KAS_BACKEND", None)
        sc.reload_config()

    def tearDown(self) -> None:
        for k, v in self._env_backup.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        sys.path[:] = self._sys_path_backup
        for mod_name in list(sys.modules):
            if mod_name.startswith("kas_demo_purepkg") or mod_name.startswith("kas_demo_dep"):
                sys.modules.pop(mod_name, None)
        sc.reload_config()
        sc.reset_ocr_cache()
        self._tmp.cleanup()

    def test_chaquopy_apk_never_invokes_pip_subprocess_and_handles_cli_sandbox(self) -> None:
        os.environ["KAS_ANDROID_RUNTIME"] = "chaquopy_apk"

        def _fake_probe(mod_name: str):
            return False, "", False

        logs: list[str] = []
        with (
            mock.patch.object(setup_tools, "probe_python_package", side_effect=_fake_probe),
            mock.patch.object(setup_tools, "find_cli_tool", return_value=""),
            mock.patch.object(setup_tools.subprocess, "run", side_effect=AssertionError("Không được gọi subprocess pip trên Android APK")),
        ):
            py_res = setup_tools.install_python_packages(dry_run=True, log_cb=logs.append)
            tl_res = setup_tools.install_system_tools(dry_run=False, log_cb=logs.append)

        self.assertTrue(py_res["ok"])
        self.assertEqual(py_res["runtime_flavor"], "chaquopy_apk")
        self.assertIn("openpyxl", py_res["installed"])
        self.assertIn("google-api-python-client", py_res["installed"])
        self.assertIn("fastapi", py_res["skipped_platform"])
        self.assertIn("uvicorn", py_res["skipped_platform"])
        self.assertIn("Pillow", py_res["skipped_platform"])
        self.assertIn("numpy", py_res["skipped_platform"])

        self.assertTrue(tl_res["ok"])
        self.assertEqual(tl_res["package_manager"], "android_sandbox")
        self.assertTrue(tl_res["unsupported_on_platform"])
        self.assertEqual(tl_res["errors"], [])
        joined = "\n".join(logs)
        self.assertIn("GitHub PAT", joined)
        self.assertIn("Wi-Fi LAN", joined)
        self.assertNotIn("Không tìm thấy trình quản lý gói tự động", joined)

    def test_pure_python_wheel_runtime_installer_resolves_deps_and_verifies_sha256(self) -> None:
        os.environ["KAS_ANDROID_RUNTIME"] = "chaquopy_apk"

        dep_whl = _make_wheel_bytes({
            "kas_demo_dep/__init__.py": "__version__ = '1.0.0'\nVALUE = 42\n",
            "kas_demo_dep-1.0.0.dist-info/METADATA": "Name: kas-demo-dep\nVersion: 1.0.0\n",
        })
        dep_sha = hashlib.sha256(dep_whl).hexdigest()

        main_whl = _make_wheel_bytes({
            "kas_demo_purepkg/__init__.py": "import kas_demo_dep\n__version__ = '2.1.0'\nANSWER = kas_demo_dep.VALUE\n",
            "kas_demo_purepkg-2.1.0.dist-info/METADATA": "Name: kas-demo-purepkg\nVersion: 2.1.0\n",
        })
        main_sha = hashlib.sha256(main_whl).hexdigest()

        url_map = {
            "https://pypi.org/pypi/kas-demo-purepkg/json": json.dumps({
                "info": {
                    "requires_dist": [
                        "kas-demo-dep>=1.0",
                        "ignored-win-dep; sys_platform == 'win32'",
                        "ignored-extra-dep; extra == 'dev'",
                    ]
                },
                "urls": [{
                    "packagetype": "bdist_wheel",
                    "filename": "kas_demo_purepkg-2.1.0-py3-none-any.whl",
                    "url": "https://files.pythonhosted.org/kas_demo_purepkg-2.1.0-py3-none-any.whl",
                    "digests": {"sha256": main_sha},
                    "requires_python": ">=3.8",
                    "yanked": False,
                }],
            }).encode("utf-8"),
            "https://pypi.org/pypi/kas-demo-dep/json": json.dumps({
                "info": {"requires_dist": []},
                "urls": [{
                    "packagetype": "bdist_wheel",
                    "filename": "kas_demo_dep-1.0.0-py2.py3-none-any.whl",
                    "url": "https://files.pythonhosted.org/kas_demo_dep-1.0.0-py2.py3-none-any.whl",
                    "digests": {"sha256": dep_sha},
                    "requires_python": ">=3.8",
                    "yanked": False,
                }],
            }).encode("utf-8"),
            "https://files.pythonhosted.org/kas_demo_purepkg-2.1.0-py3-none-any.whl": main_whl,
            "https://files.pythonhosted.org/kas_demo_dep-1.0.0-py2.py3-none-any.whl": dep_whl,
        }

        def _fake_urlopen(req, timeout=45):
            url = req.full_url if hasattr(req, "full_url") else str(req)
            if url not in url_map:
                raise AssertionError(f"Unexpected URL requested: {url}")
            return _FakeHttpResp(url_map[url])

        with mock.patch("urllib.request.urlopen", side_effect=_fake_urlopen):
            ok, detail, extracted = setup_tools._install_pure_python_wheel_android("kas-demo-purepkg")

        self.assertTrue(ok, detail)
        self.assertEqual(len(extracted), 2)
        ok_probe, ver, sac = setup_tools.probe_python_package("kas_demo_purepkg")
        self.assertTrue(ok_probe)
        self.assertEqual(ver, "2.1.0")
        self.assertFalse(sac)

    def test_pure_python_wheel_rejects_bad_sha256_and_zipslip(self) -> None:
        os.environ["KAS_ANDROID_RUNTIME"] = "chaquopy_apk"
        bad_whl = _make_wheel_bytes({"../evil.py": "print('boom')"})
        with self.assertRaises(ValueError):
            setup_tools._extract_wheel_safely(bad_whl, self.root / "dest")

        good_whl = _make_wheel_bytes({"pkg/__init__.py": "__version__ = '0.1'\n"})
        url_map = {
            "https://pypi.org/pypi/badsha-pkg/json": json.dumps({
                "info": {"requires_dist": []},
                "urls": [{
                    "packagetype": "bdist_wheel",
                    "filename": "badsha_pkg-0.1-py3-none-any.whl",
                    "url": "https://files.pythonhosted.org/badsha_pkg-0.1-py3-none-any.whl",
                    "digests": {"sha256": "0" * 64},
                    "yanked": False,
                }],
            }).encode("utf-8"),
            "https://files.pythonhosted.org/badsha_pkg-0.1-py3-none-any.whl": good_whl,
        }
        with mock.patch("urllib.request.urlopen", side_effect=lambda req, timeout=45: _FakeHttpResp(url_map[req.full_url])):
            ok, msg, _ = setup_tools._install_pure_python_wheel_android("badsha-pkg")
        self.assertFalse(ok)
        self.assertIn("SHA-256", msg)

    def test_termux_uses_pkg_manager_and_no_user_pip_flag(self) -> None:
        os.environ["KAS_ANDROID_RUNTIME"] = "termux"
        cmd = setup_tools._build_pip_install_cmd("openpyxl", runtime_flavor="termux")
        self.assertNotIn("--user", cmd)
        self.assertNotIn("--break-system-packages", cmd)
        self.assertEqual(cmd[-1], "openpyxl")

        with mock.patch.object(setup_tools.shutil, "which", side_effect=lambda b: "/data/data/com.termux/files/usr/bin/pkg" if b == "pkg" else None):
            self.assertEqual(setup_tools._detect_pkg_manager(), "pkg")
        spec_7z = next(s for s in setup_tools.SYSTEM_TOOL_SPECS if s.id == "7z")
        self.assertEqual(setup_tools._tool_install_command("pkg", spec_7z), ["pkg", "install", "-y", "p7zip"])

    def test_doctor_and_setup_plan_on_android_apk_and_packaging_guards(self) -> None:
        os.environ["KAS_ANDROID_RUNTIME"] = "chaquopy_apk"
        with mock.patch.object(setup_tools, "find_cli_tool", return_value=""), mock.patch.object(sc, "find_cli_tool", return_value=""):
            doc = doctor.run_doctor()
            plan = doc["setup_plan"]
            report = doctor.format_doctor_report(doc)

        self.assertTrue(doc["is_android_apk"])
        self.assertEqual(doc["runtime_flavor"], "chaquopy_apk")
        self.assertEqual(plan["package_manager"], "android_sandbox")
        self.assertEqual(plan["missing_tools"], [])
        self.assertGreaterEqual(len(plan["platform_unavailable_tools"]), 6)
        self.assertIn("fastapi", plan["skipped_platform_python"])
        self.assertIn("uvicorn", plan["skipped_platform_python"])

        fastapi_entry = next(p for p in doc["python_packages"] if p["name"] == "fastapi")
        if not fastapi_entry["ok"]:
            self.assertTrue(fastapi_entry["not_applicable"])
        gh_tool = next(t for t in doc["cli_tools"] if t["name"] == "gh")
        self.assertTrue(gh_tool["not_applicable"])
        self.assertIn("GitHub PAT", gh_tool["note"])
        self.assertIn("Sandbox Android", report)

        # Kiểm chứng build.gradle đã đóng gói sẵn các thư viện Python cốt lõi & media
        gradle = (REPO_ROOT / "packaging" / "android" / "app" / "build.gradle").read_text(encoding="utf-8")
        for pkg in (
            'install "certifi"',
            'install "openpyxl"',
            'install "google-api-python-client"',
            'install "google-auth-oauthlib"',
            'install "google-auth-httplib2"',
            'install "Pillow"',
            'install "numpy"',
        ):
            self.assertIn(pkg, gradle)

        # Kiểm chứng script Termux không dùng cờ `--only` sai
        termux_sh = (REPO_ROOT / "packaging" / "android" / "install_android_termux.sh").read_text(encoding="utf-8")
        self.assertIn("kas setup --ocr-data", termux_sh)
        self.assertNotIn("--only ocr_data", termux_sh)

        # Kiểm chứng UI di động có banner Android & CSS chống tràn nút trên màn hình nhỏ
        html = (REPO_ROOT / "src" / "karius_academic_system" / "web" / "static" / "index.html").read_text(encoding="utf-8")
        self.assertIn('id="doctorAndroidBanner"', html)
        self.assertIn('id="btnSetupTools"', html)
        self.assertIn('id="gdAuthLinkWrap"', html)
        css = (REPO_ROOT / "src" / "karius_academic_system" / "web" / "static" / "styles.css").read_text(encoding="utf-8")
        self.assertIn("white-space: normal;", css)
        js = (REPO_ROOT / "src" / "karius_academic_system" / "web" / "static" / "app.js").read_text(encoding="utf-8")
        self.assertIn("openGoogleAuthUrlInBrowser", js)
        self.assertIn("window.KASAndroid.openExternalUrl", js)

    def test_google_drive_oauth_loopback_survives_missing_browser_and_completes_on_android(self) -> None:
        import threading
        import time
        import urllib.error
        import urllib.parse
        import urllib.request
        import webbrowser

        from karius_academic_system.core import accounts, drive_api

        os.environ["KAS_ANDROID_RUNTIME"] = "chaquopy_apk"

        class _FakeCreds:
            valid = True
            expired = False
            refresh_token = "fake_refresh_tok"

            def to_json(self) -> str:
                return json.dumps({
                    "token": "fake_access_tok",
                    "refresh_token": "fake_refresh_tok",
                    "client_id": "demo-client-id",
                    "client_secret": "demo-secret",
                })

        class _FakeFlow:
            def __init__(self) -> None:
                self.redirect_uri = ""
                self.credentials = _FakeCreds()
                self.fetched_code = ""

            def authorization_url(self, **kwargs):
                params = urllib.parse.urlencode({
                    "redirect_uri": self.redirect_uri,
                    "state": "kas_state_123",
                    "access_type": kwargs.get("access_type", "offline"),
                })
                return f"https://accounts.google.com/o/oauth2/auth?{params}", "kas_state_123"

            def fetch_token(self, code: str = "") -> None:
                self.fetched_code = code

        # 1. Kiểm thử _run_loopback_oauth_flow khi webbrowser.open ném `could not locate runnable browser`
        flow = _FakeFlow()
        captured_urls: list[tuple[str, bool]] = []

        def _simulate_android_chrome_callback(auth_url: str, opened: bool) -> None:
            captured_urls.append((auth_url, opened))
            qs = urllib.parse.parse_qs(urllib.parse.urlsplit(auth_url).query)
            redir = qs["redirect_uri"][0]

            def _hit() -> None:
                # Chrome luôn gọi /favicon.ico trước — máy chủ phải bỏ qua (204) thay vì kết thúc sớm
                with urllib.request.urlopen(redir.rstrip("/") + "/favicon.ico", timeout=5) as fav:
                    self.assertEqual(fav.status, 204)
                cb = f"{redir}?code=ANDROID_AUTH_CODE_99&state=kas_state_123"
                with urllib.request.urlopen(cb, timeout=5) as resp:
                    self.assertEqual(resp.status, 200)
                    body = resp.read().decode("utf-8")
                    self.assertIn("Đăng nhập Google Drive thành công", body)

            threading.Thread(target=_hit, daemon=True).start()

        with mock.patch.object(webbrowser, "open", side_effect=webbrowser.Error("could not locate runnable browser")):
            creds = drive_api._run_loopback_oauth_flow(
                flow,
                redirect_host="127.0.0.1",
                port=0,
                open_browser=True,
                on_auth_url=_simulate_android_chrome_callback,
                timeout_seconds=15.0,
            )

        self.assertEqual(flow.fetched_code, "ANDROID_AUTH_CODE_99")
        self.assertTrue(creds.valid)
        self.assertEqual(len(captured_urls), 1)
        self.assertFalse(captured_urls[0][1])
        self.assertIn("127.0.0.1", captured_urls[0][0])

        # 2. Kiểm thử start_google_oauth_login_async trên chaquopy_apk trả auth_url ngay & hoàn tất sau callback
        cpath = sc.oauth_credentials_path()
        cpath.parent.mkdir(parents=True, exist_ok=True)
        cpath.write_text(json.dumps({"installed": {"client_id": "demo-client", "client_secret": "s"}}), encoding="utf-8")

        flow2 = _FakeFlow()

        class _FakeFlowCls:
            @staticmethod
            def from_client_secrets_file(_path: str, _scopes):
                return flow2

        fake_auth_st = {
            "backend": "api",
            "libs_installed": True,
            "credentials_path": str(cpath),
            "credentials_exists": True,
            "token_path": str(sc.oauth_token_path()),
            "token_exists": False,
            "authenticated": False,
            "expired": False,
            "has_refresh_token": False,
        }

        with (
            mock.patch.object(accounts, "auth_status", return_value=fake_auth_st),
            mock.patch.object(drive_api, "_require_google_api", return_value=(object, object, _FakeFlowCls, object, (object, object))),
            mock.patch.object(webbrowser, "open", side_effect=AssertionError("Không được gọi webbrowser.open trên Android APK")),
        ):
            res = accounts.start_google_oauth_login_async(open_browser=True)
            self.assertTrue(res["ok"])
            self.assertEqual(res["status"], "running")
            self.assertTrue(res["auth_url"].startswith("https://accounts.google.com/o/oauth2/auth?"))
            self.assertFalse(res["browser_opened"])

            qs = urllib.parse.parse_qs(urllib.parse.urlsplit(res["auth_url"]).query)
            redir = qs["redirect_uri"][0]
            with urllib.request.urlopen(f"{redir}?code=APK_OK_CODE&state=kas_state_123", timeout=5) as resp:
                self.assertEqual(resp.status, 200)

            final_state = res
            for _ in range(40):
                final_state = accounts.get_google_oauth_login_state()
                if final_state["status"] != "running":
                    break
                time.sleep(0.05)

            self.assertEqual(final_state["status"], "done")
            self.assertEqual(flow2.fetched_code, "APK_OK_CODE")
            self.assertTrue(sc.oauth_token_path().exists())

        # 3. Kiểm thử phát hiện lỗi CSRF state_mismatch
        flow3 = _FakeFlow()

        def _hit_bad_state(auth_url: str, _opened: bool) -> None:
            qs3 = urllib.parse.parse_qs(urllib.parse.urlsplit(auth_url).query)
            redir3 = qs3["redirect_uri"][0]

            def _req() -> None:
                try:
                    urllib.request.urlopen(f"{redir3}?code=XYZ&state=WRONG_STATE", timeout=5)
                except urllib.error.HTTPError as exc:
                    self.assertEqual(exc.code, 400)

            threading.Thread(target=_req, daemon=True).start()

        with self.assertRaises(drive_api.DriveError) as ctx:
            drive_api._run_loopback_oauth_flow(
                flow3,
                redirect_host="127.0.0.1",
                port=0,
                open_browser=False,
                on_auth_url=_hit_bad_state,
                timeout_seconds=10.0,
            )
        self.assertIn("state_mismatch", str(ctx.exception))

    def test_android_native_oauth_custom_uri_scheme_pkce_flow(self) -> None:
        import urllib.parse

        from karius_academic_system.core import accounts, drive_api

        # Android OAuth client JSON không có `client_secret`
        android_creds_json = json.dumps({
            "installed": {
                "client_id": "1234567890-abc.apps.googleusercontent.com",
                "project_id": "kas-demo",
                "auth_uri": "https://accounts.google.com/o/oauth2/auth",
                "token_uri": "https://oauth2.googleapis.com/token",
            }
        })
        saved = accounts.save_google_credentials_json(android_creds_json)
        self.assertTrue(saved["ok"])
        self.assertEqual(saved["client_kind"], "android_native")
        self.assertIn("Enable custom URI scheme", saved["note"])

        # Trên desktop_host, phải từ chối sớm với hướng dẫn rõ ràng thay vì để Google chặn loopback
        os.environ["KAS_ANDROID_RUNTIME"] = "desktop_host"
        fake_st = {
            "backend": "api",
            "libs_installed": True,
            "credentials_path": saved["credentials_path"],
            "credentials_exists": True,
            "client_kind": "android_native",
            "has_client_secret": False,
            "token_path": str(sc.oauth_token_path()),
            "token_exists": False,
            "authenticated": False,
            "expired": False,
            "has_refresh_token": False,
        }
        with mock.patch.object(accounts, "auth_status", return_value=fake_st):
            desk_res = accounts.start_google_oauth_login_async(open_browser=False)
        self.assertFalse(desk_res["ok"])
        self.assertIn("Desktop app", desk_res["message"])

        # Trên chaquopy_apk, phải tự chuyển sang Custom URI Scheme `io.github.kariusnocr.kas:/oauth2redirect` + PKCE S256
        os.environ["KAS_ANDROID_RUNTIME"] = "chaquopy_apk"
        with mock.patch.object(accounts, "auth_status", return_value=fake_st):
            apk_res = accounts.start_google_oauth_login_async(open_browser=True)
        self.assertTrue(apk_res["ok"])
        self.assertEqual(apk_res["flow_mode"], "android_custom_scheme")
        self.assertEqual(apk_res["redirect_uri"], "io.github.kariusnocr.kas:/oauth2redirect")
        parsed_auth = urllib.parse.urlsplit(apk_res["auth_url"])
        qs_auth = urllib.parse.parse_qs(parsed_auth.query)
        self.assertEqual(qs_auth["redirect_uri"][0], "io.github.kariusnocr.kas:/oauth2redirect")
        self.assertEqual(qs_auth["code_challenge_method"][0], "S256")
        self.assertTrue(len(qs_auth["code_challenge"][0]) >= 32)
        state = qs_auth["state"][0]

        # Mô phỏng MainActivity nhận Intent `io.github.kariusnocr.kas:/oauth2redirect?code=...&state=...`
        class _FakeCredentials:
            def __init__(self, **kwargs) -> None:
                self._data = kwargs

            def to_json(self) -> str:
                return json.dumps(self._data)

        fake_tok_resp = _FakeHttpResp(
            json.dumps({
                "access_token": "ya29.fake_android_access",
                "refresh_token": "1//fake_android_refresh",
                "scope": "https://www.googleapis.com/auth/drive",
                "token_type": "Bearer",
            }).encode("utf-8")
        )
        captured_post: dict[str, str] = {}

        def _fake_urlopen(req, timeout=25, context=None):
            captured_post["url"] = req.full_url
            captured_post["body"] = req.data.decode("utf-8")
            return fake_tok_resp

        with (
            mock.patch.object(drive_api, "_require_google_api", return_value=(_FakeCredentials, object, object, object, (object, object))),
            mock.patch("urllib.request.urlopen", side_effect=_fake_urlopen),
            mock.patch.object(accounts, "auth_status", return_value={**fake_st, "authenticated": True, "token_exists": True}),
        ):
            cb_res = accounts.submit_google_oauth_callback(
                f"io.github.kariusnocr.kas:/oauth2redirect?code=ANDROID_PKCE_CODE&state={state}"
            )

        self.assertTrue(cb_res["ok"], cb_res)
        self.assertEqual(cb_res["status"], "done")
        self.assertTrue(sc.oauth_token_path().exists())
        post_qs = urllib.parse.parse_qs(captured_post["body"])
        self.assertEqual(post_qs["code"][0], "ANDROID_PKCE_CODE")
        self.assertEqual(post_qs["redirect_uri"][0], "io.github.kariusnocr.kas:/oauth2redirect")
        self.assertIn("code_verifier", post_qs)
        self.assertNotIn("client_secret", post_qs)

        # Kiểm chứng AndroidManifest.xml, MainActivity.java và kas_android_boot.py đã khai báo đầy đủ
        manifest = (REPO_ROOT / "packaging" / "android" / "app" / "src" / "main" / "AndroidManifest.xml").read_text(encoding="utf-8")
        self.assertIn('android:scheme="io.github.kariusnocr.kas"', manifest)
        main_java = (
            REPO_ROOT / "packaging" / "android" / "app" / "src" / "main" / "java" / "io" / "github" / "kariusnocr" / "kas" / "MainActivity.java"
        ).read_text(encoding="utf-8")
        self.assertIn("handleOAuthRedirectIntent", main_java)
        self.assertIn("submit_google_oauth_callback", main_java)
        boot_py = (REPO_ROOT / "packaging" / "android" / "app" / "src" / "main" / "python" / "kas_android_boot.py").read_text(encoding="utf-8")
        self.assertIn("def submit_google_oauth_callback", boot_py)

    def test_android_public_token_auth_status_and_refresh_without_client_secret(self) -> None:
        import urllib.parse
        from datetime import datetime, timedelta, timezone

        from karius_academic_system.core import drive_api

        # Stub Credentials giống hành vi thật của `google.oauth2.credentials.Credentials`:
        # `from_authorized_user_file` từ chối nếu thiếu `client_secret`, còn constructor nhận `client_secret=None`.
        class _StrictGoogleCredentials:
            def __init__(
                self,
                token=None,
                refresh_token=None,
                token_uri=None,
                client_id=None,
                client_secret=None,
                scopes=None,
            ) -> None:
                self.token = token
                self.refresh_token = refresh_token
                self.token_uri = token_uri
                self.client_id = client_id
                self.client_secret = client_secret
                self.scopes = list(scopes or [])
                self.expiry = None

            @property
            def expired(self) -> bool:
                if self.expiry is None:
                    return False
                return datetime.now(timezone.utc).replace(tzinfo=None) >= self.expiry

            @property
            def valid(self) -> bool:
                return bool(self.token) and not self.expired

            @classmethod
            def from_authorized_user_file(cls, filename: str, scopes=None):
                data = json.loads(Path(filename).read_text(encoding="utf-8"))
                missing = {"refresh_token", "client_id", "client_secret"}.difference(data.keys())
                if missing:
                    raise ValueError(f"Authorized user info missing fields {', '.join(sorted(missing))}")
                return cls(
                    token=data.get("token"),
                    refresh_token=data.get("refresh_token"),
                    token_uri=data.get("token_uri"),
                    client_id=data.get("client_id"),
                    client_secret=data.get("client_secret"),
                    scopes=scopes,
                )

            def refresh(self, _request) -> None:
                raise AssertionError("Không được gọi super().refresh() cho Android Public OAuth Client không có client_secret")

        tpath = sc.oauth_token_path()
        tpath.parent.mkdir(parents=True, exist_ok=True)
        # 1. Mô phỏng chính xác tệp `token.json` do v2.4.3 tạo ra trên điện thoại (bị lược bỏ hoàn toàn `client_secret` và `expiry`)
        tpath.write_text(
            json.dumps({
                "token": "ya29.legacy_v243_android_token",
                "refresh_token": "1//legacy_v243_refresh_token",
                "token_uri": "https://oauth2.googleapis.com/token",
                "client_id": "1234567890-android.apps.googleusercontent.com",
                "scopes": ["https://www.googleapis.com/auth/drive"],
            }),
            encoding="utf-8",
        )

        with (
            mock.patch.object(drive_api, "is_google_api_installed", return_value=True),
            mock.patch.object(
                drive_api,
                "_require_google_api",
                return_value=(_StrictGoogleCredentials, object, object, object, (object, object)),
            ),
        ):
            st = drive_api.auth_status(token_file=tpath)
            self.assertTrue(st["authenticated"], st)
            self.assertTrue(st["has_refresh_token"])
            self.assertFalse(st["expired"])
            self.assertNotIn("error", st)

            # GoogleDriveAPIClient._load_credentials() cũng phải nạp thành công ngay không cần đăng nhập lại
            client = drive_api.GoogleDriveAPIClient(token_file=tpath)
            loaded = client._load_credentials()
            self.assertEqual(loaded.token, "ya29.legacy_v243_android_token")
            self.assertIsNone(loaded.client_secret)

        # 2. Kiểm thử exchange_oauth_code_for_token lưu `expiry` từ `expires_in` + `auth_status()` chuyển xanh ngay
        fake_exchange_resp = _FakeHttpResp(
            json.dumps({
                "access_token": "ya29.fresh_v244_token",
                "refresh_token": "1//fresh_v244_refresh",
                "expires_in": 3599,
                "scope": "https://www.googleapis.com/auth/drive",
                "token_type": "Bearer",
            }).encode("utf-8")
        )
        with (
            mock.patch.object(drive_api, "is_google_api_installed", return_value=True),
            mock.patch.object(
                drive_api,
                "_require_google_api",
                return_value=(_StrictGoogleCredentials, object, object, object, (object, object)),
            ),
            mock.patch("urllib.request.urlopen", return_value=fake_exchange_resp),
        ):
            saved_path = drive_api.exchange_oauth_code_for_token(
                code="CODE_V244",
                redirect_uri="io.github.kariusnocr.kas:/oauth2redirect",
                client_id="1234567890-android.apps.googleusercontent.com",
                code_verifier="verifier_xyz",
                client_secret="",
                token_file=tpath,
            )
            saved_json = json.loads(saved_path.read_text(encoding="utf-8"))
            self.assertIn("expiry", saved_json)
            self.assertEqual(saved_json["client_secret"], "")
            st2 = drive_api.auth_status(token_file=tpath)
            self.assertTrue(st2["authenticated"], st2)
            self.assertFalse(st2["expired"])

        # 3. Kiểm thử tự làm mới token đã hết hạn cho Android Public Client (không gửi `client_secret`)
        past_iso = (datetime.now(timezone.utc) - timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M:%SZ")
        tpath.write_text(
            json.dumps({
                "token": "ya29.expired_android_token",
                "refresh_token": "1//valid_android_refresh",
                "token_uri": "https://oauth2.googleapis.com/token",
                "client_id": "1234567890-android.apps.googleusercontent.com",
                "client_secret": "",
                "scopes": ["https://www.googleapis.com/auth/drive"],
                "expiry": past_iso,
            }),
            encoding="utf-8",
        )
        refresh_posts: list[str] = []

        def _fake_refresh_urlopen(req, timeout=25, context=None):
            refresh_posts.append(req.data.decode("utf-8"))
            return _FakeHttpResp(
                json.dumps({
                    "access_token": "ya29.refreshed_android_token",
                    "expires_in": 3600,
                    "token_type": "Bearer",
                }).encode("utf-8")
            )

        with (
            mock.patch.object(drive_api, "is_google_api_installed", return_value=True),
            mock.patch.object(
                drive_api,
                "_require_google_api",
                return_value=(_StrictGoogleCredentials, object, object, object, (object, object)),
            ),
            mock.patch("urllib.request.urlopen", side_effect=_fake_refresh_urlopen),
        ):
            st_exp = drive_api.auth_status(token_file=tpath)
            self.assertTrue(st_exp["authenticated"])
            self.assertTrue(st_exp["expired"])

            client2 = drive_api.GoogleDriveAPIClient(token_file=tpath)
            refreshed = client2._load_credentials()
            self.assertEqual(refreshed.token, "ya29.refreshed_android_token")
            self.assertFalse(refreshed.expired)
            self.assertEqual(len(refresh_posts), 1)
            rqs = urllib.parse.parse_qs(refresh_posts[0])
            self.assertEqual(rqs["grant_type"][0], "refresh_token")
            self.assertEqual(rqs["refresh_token"][0], "1//valid_android_refresh")
            self.assertNotIn("client_secret", rqs)

            # Tệp token.json trên đĩa đã được cập nhật token mới + hạn mới
            persisted = json.loads(tpath.read_text(encoding="utf-8"))
            self.assertEqual(persisted["token"], "ya29.refreshed_android_token")

            # Kiểm thử _exec() tự phục hồi khi nhận HTTP 401 Invalid Credentials
            calls = {"n": 0}

            def _flaky_401():
                calls["n"] += 1
                if calls["n"] == 1:
                    raise RuntimeError("HttpError 401: Invalid Credentials")
                return {"files": [{"id": "f1", "name": "Demo"}]}

            res_401 = client2._exec(_flaky_401, "ls")
            self.assertEqual(calls["n"], 2)
            self.assertEqual(res_401["files"][0]["id"], "f1")
            self.assertEqual(len(refresh_posts), 2)

    def test_fast_batched_drive_rest_scan_and_live_task_streaming(self) -> None:
        import threading
        import time

        from karius_academic_system.core import drive_api
        from karius_academic_system.web import app as web_app

        # 1. Kiểm thử GoogleDriveAPIClient.stream_ls gộp 25 thư mục thành chỉ 2 truy vấn REST (20 + 5) thay vì 25 lần gọi
        rest_calls: list[tuple[str, dict]] = []

        def _fake_rest_get(path: str, params: dict, timeout: float = 25.0) -> dict:
            rest_calls.append((path, dict(params)))
            if path == "/drive/v3/changes/startPageToken":
                return {"startPageToken": "tok_999"}
            if path.startswith("/drive/v3/files/"):
                fid = path.rsplit("/", 1)[-1]
                return {"id": fid, "name": f"Folder_{fid}"}
            q = str(params.get("q") or "")
            # Mô phỏng trả về tệp con cho mọi folder id xuất hiện trong `q`
            files = []
            for idx in range(25):
                fid = f"folder_{idx:02d}"
                if f"'{fid}' in parents" in q and idx % 2 == 0:
                    files.append({"id": f"file_{idx:02d}", "name": f"Doc_{idx:02d}.pdf", "parents": [fid]})
            return {"files": files}

        client = drive_api.GoogleDriveAPIClient(token_file=sc.oauth_token_path())
        try:
            with (
                mock.patch.object(client, "_rest_get_json", side_effect=_fake_rest_get),
                mock.patch.object(client, "_service", side_effect=AssertionError("Không được gọi discovery build() cho luồng quét REST")),
            ):
                self.assertEqual(client.get_start_page_token(), "tok_999")
                self.assertEqual(client.info("root_abc")["name"], "Folder_root_abc")

                folder_ids = [f"folder_{i:02d}" for i in range(25)]
                out_map, err_map = client.stream_ls(folder_ids, concurrency=8)
                self.assertEqual(err_map, {})
                self.assertEqual(len(out_map), 25)
                self.assertEqual(len(out_map["folder_00"]), 1)
                self.assertEqual(out_map["folder_01"], [])
                self.assertEqual(out_map["folder_24"][0]["name"], "Doc_24.pdf")
                list_calls = [c for c in rest_calls if c[0] == "/drive/v3/files"]
                self.assertEqual(len(list_calls), 2, f"Phải gộp 25 thư mục thành 2 truy vấn, thực tế: {len(list_calls)}")

            # Kiểm thử tự hạ cấp từng thư mục khi một lô gặp lỗi quyền ở 1 thư mục con
            def _flaky_batch_rest(path: str, params: dict, timeout: float = 25.0) -> dict:
                q = str(params.get("q") or "")
                if " or " in q:
                    raise RuntimeError("HttpError 400: bad batch query")
                if "'bad_fid'" in q:
                    raise RuntimeError("HttpError 403: forbidden")
                return {"files": [{"id": "ok_file", "name": "OK.pdf", "parents": ["good_fid"]}]}

            with mock.patch.object(client, "_rest_get_json", side_effect=_flaky_batch_rest):
                out2, err2 = client.stream_ls(["good_fid", "bad_fid"], concurrency=4)
                self.assertIn("good_fid", out2)
                self.assertEqual(len(out2["good_fid"]), 1)
                self.assertIn("bad_fid", err2)
        finally:
            client.close()

        # 2. Kiểm thử tác vụ nền `_api_task_run_data` phát tiến độ LIVE ngay khi `status == 'running'`
        started_ev = threading.Event()
        release_ev = threading.Event()

        def _fake_invoke(_cmd: str, _args: list[str]) -> int:
            sc.log("Đang kết nối Google Drive API...")
            sc.log("  → 20 thư mục | 120 mục | 40.0 thư mục/giây")
            started_ev.set()
            release_ev.wait(timeout=5.0)
            sc.log("=== KẾT QUẢ QUÉT ===")
            return 0

        with mock.patch("karius_academic_system.cli.pipelines.invoke_module_in_process", side_effect=_fake_invoke):
            code, task = web_app._api_task_run_data("quet", [])
            self.assertEqual(code, 200)
            self.assertTrue(started_ev.wait(timeout=3.0))

            s_code, live = web_app._api_task_status_data(task["id"])
            self.assertEqual(s_code, 200)
            self.assertEqual(live["status"], "running")
            self.assertIn("20 thư mục", live["output"])

            release_ev.set()
            final = live
            for _ in range(40):
                _, final = web_app._api_task_status_data(task["id"])
                if final["status"] != "running":
                    break
                time.sleep(0.05)
            self.assertEqual(final["status"], "done")
            self.assertIn("=== KẾT QUẢ QUÉT ===", final["output"])

    def test_auto_drive_backend_prefers_oauth_api_over_unauthenticated_gdrive_cli(self) -> None:
        from karius_academic_system.core import drive_api, drive_cli, drive_factory

        # Mô phỏng máy Windows 11 cá nhân: có binary `gdrive-*.exe` của plugin nhưng CHƯA đăng nhập
        api_not_logged = {
            "backend": "api",
            "libs_installed": True,
            "credentials_exists": False,
            "token_exists": False,
            "authenticated": False,
            "expired": False,
            "has_refresh_token": False,
        }
        api_logged = {**api_not_logged, "credentials_exists": True, "token_exists": True, "authenticated": True}

        with (
            mock.patch.object(drive_factory.cfg, "active_vault", return_value=None),
            mock.patch.object(drive_factory.cfg, "drive_backend_preference", return_value="auto"),
            mock.patch.object(drive_factory, "is_gdrive_cli_available", return_value=True),
            mock.patch.object(drive_factory, "find_gdrive_bin", return_value="C:\\Users\\Admin\\.gemini\\antigravity\\plugin_data\\gdrive\\bin\\gdrive-123.exe"),
            mock.patch.object(drive_factory, "is_google_api_installed", return_value=True),
        ):
            # 1. Binary gdrive tồn tại nhưng chưa đăng nhập -> PHẢI chọn `api`, không gọi `gdrive-*.exe` gây `no credentials found`
            with (
                mock.patch.object(drive_factory, "is_gdrive_cli_authenticated", return_value=False),
                mock.patch.object(drive_factory, "auth_status", return_value=api_not_logged),
            ):
                det = drive_factory.detect_drive_backends()
                self.assertEqual(det["selected"], "api")
                self.assertFalse(det["cli"]["authenticated"])
                drv = drive_factory.create_backend()
                self.assertIsInstance(drv, drive_api.GoogleDriveAPIClient)

            # 2. Người dùng đã đăng nhập OAuth 2.0 trong KAS -> luôn ưu tiên `api`
            with (
                mock.patch.object(drive_factory, "is_gdrive_cli_authenticated", return_value=True),
                mock.patch.object(drive_factory, "auth_status", return_value=api_logged),
            ):
                det2 = drive_factory.detect_drive_backends()
                self.assertEqual(det2["selected"], "api")
                drv2 = drive_factory.create_backend()
                self.assertIsInstance(drv2, drive_api.GoogleDriveAPIClient)

            # 3. Trên Cloud VM (CLI đã xác thực, chưa có OAuth token cục bộ) -> chọn `cli`
            with (
                mock.patch.object(drive_factory, "is_gdrive_cli_authenticated", return_value=True),
                mock.patch.object(drive_factory, "auth_status", return_value=api_not_logged),
                mock.patch.object(drive_cli, "find_gdrive_bin", return_value="/opt/antigravity/bin/gdrive"),
            ):
                det3 = drive_factory.detect_drive_backends()
                self.assertEqual(det3["selected"], "cli")
                drv3 = drive_factory.create_backend()
                self.assertIsInstance(drv3, drive_cli.GDriveCLIClient)


if __name__ == "__main__":
    unittest.main()

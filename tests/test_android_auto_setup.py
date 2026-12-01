"""Bộ kiểm thử cho quy trình tự động cài đặt thư viện & công cụ trên Android (APK Chaquopy & Termux):
- Không gọi `sys.executable -m pip` (gây mã lỗi 1) trên Android APK gốc (`chaquopy_apk`)
- Tự động tải, kiểm chứng SHA-256 & giải nén wheel thuần Python (`*-none-any.whl`) kể cả phụ thuộc bắc cầu vào `android_site_packages`
- Từ chối wheel có đường dẫn không an toàn (ZipSlip) hoặc sai SHA-256
- Bỏ qua các thư viện desktop-only (`fastapi`, `uvicorn`, `pywebview`) & thư viện C/native (`Pillow`, `numpy`) một cách sạch sẽ trên `chaquopy_apk`
- Xử lý hộp cát Android (`SELinux/W^X`) cho công cụ CLI mà không báo lỗi thiếu `winget/apt`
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
        css = (REPO_ROOT / "src" / "karius_academic_system" / "web" / "static" / "styles.css").read_text(encoding="utf-8")
        self.assertIn("white-space: normal;", css)


if __name__ == "__main__":
    unittest.main()

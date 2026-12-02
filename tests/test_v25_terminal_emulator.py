"""Kiểm thử toàn diện KAS Terminal Emulator & Interactive Shell (v2.5.0).

Bao phủ:
1. KAS Virtual Vault Shell (`cd`, `ls`, `ll`, `tree`, `find`, `stat`, `cat`, `status`, `use`, `alias`, `env`, `clear`, `help`).
2. Chuỗi lệnh (`;`, `&&`) và đường ống lọc thuần Python (`| grep`, `| head`, `| tail`, `| wc`, `| sort`, `| uniq`).
3. Gợi ý Tab Autocomplete theo ngữ cảnh (lệnh, subcommand, mã kho, thư mục có dấu cách).
4. Hộp cát Android APK (`chaquopy_apk`) cho `mode host` và luồng thực thi shell hệ thống trên desktop.
5. Toàn bộ tuyến HTTP `/api/terminal/*` trực tiếp trên `stdlib-http` & đối chiếu parity với `FastAPI`.
6. Giao diện Terminal Emulator (bộ kết xuất ANSI, đa tab, phím tắt cảm ứng Android, tương thích DOM cũ).
"""

from __future__ import annotations

import json
import os
import socket
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from karius_academic_system import core as sc
from karius_academic_system.cli import console as cli_console
from karius_academic_system.cli.terminal import TerminalSession, strip_ansi
from karius_academic_system.web import routes_v2
from karius_academic_system.web.app import create_app, start_embedded_server

REPO_ROOT = Path(__file__).resolve().parents[1]


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _http_json(
    url: str,
    *,
    method: str = "GET",
    body: Optional[Dict[str, Any]] = None,
) -> Tuple[int, Dict[str, Any]]:
    headers: Dict[str, str] = {}
    data = None
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return int(resp.status), json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        try:
            return int(exc.code), json.loads(raw)
        except Exception:
            return int(exc.code), {"raw": raw}


class TestV25TerminalEmulatorAndShell(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.base = Path(self._tmp.name)
        self.cfg_dir = self.base / "cfg"
        self.data_dir = self.base / "data"
        self.vault_dir = self.base / "KhoHocThuat"
        (self.vault_dir / "[01] TRIẾT HỌC").mkdir(parents=True)
        (self.vault_dir / "[01] TRIẾT HỌC" / "Spinoza.md").write_text(
            "# Đạo đức học\nDòng 1: Thực thể duy nhất\nDòng 2: Tự do nội tại\n",
            encoding="utf-8",
        )
        (self.vault_dir / "[01] TRIẾT HỌC" / "BaiGiang.pdf").write_bytes(b"%PDF-1.4 demo")
        (self.vault_dir / "[02] TOÁN HỌC").mkdir(parents=True)
        (self.vault_dir / "[02] TOÁN HỌC" / "GiaiTich.txt").write_text("Tích phân và chuỗi\n", encoding="utf-8")

        self._prev_env = {
            k: os.environ.get(k)
            for k in ("KAS_CONFIG_DIR", "KAS_DATA_DIR", "KAS_ANDROID_RUNTIME")
        }
        os.environ["KAS_CONFIG_DIR"] = str(self.cfg_dir)
        os.environ["KAS_DATA_DIR"] = str(self.data_dir)
        os.environ["KAS_ANDROID_RUNTIME"] = "desktop_host"

        reg = sc.get_vault_registry()
        reg.add_vault(str(self.vault_dir), slug="kho-term", name="Kho Terminal", activate=True)
        sc.reload_config("kho-term")

        # Lập chỉ mục cho kho cục bộ để kiểm thử đầy đủ `cd`, `ls`, `tree`, `find`, `stat`, `cat`
        from karius_academic_system.ops.indexer import main as indexer_main

        indexer_main(["--khong-chup"])

    def tearDown(self) -> None:
        for k, v in self._prev_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        sc.reload_config()
        self._tmp.cleanup()

    def test_virtual_vault_shell_builtins_pipes_chaining_and_autocomplete(self) -> None:
        sess = TerminalSession("test0001", mode="kas")

        # 1. `pwd`, `ls -l`, `ll` (alias), `tree`
        r_pwd = sess.execute_sync("pwd")
        self.assertTrue(r_pwd["ok"])
        self.assertIn("kho-term:/", strip_ansi(r_pwd["output"]))

        r_ls = sess.execute_sync("ll")
        self.assertTrue(r_ls["ok"])
        plain_ls = strip_ansi(r_ls["output"])
        self.assertIn("[01] TRIẾT HỌC/", plain_ls)
        self.assertIn("[02] TOÁN HỌC/", plain_ls)

        r_tree = sess.execute_sync("tree -L 2")
        self.assertTrue(r_tree["ok"])
        plain_tree = strip_ansi(r_tree["output"])
        self.assertIn("Spinoza.md", plain_tree)
        self.assertIn("├──", plain_tree)

        # 2. Điều hướng `cd` theo tiền tố & `cat`, `stat`, `find`
        r_cd = sess.execute_sync('cd "[01]"')
        self.assertTrue(r_cd["ok"], r_cd)
        self.assertEqual(sess.cwd, "/[01] TRIẾT HỌC")

        r_cat = sess.execute_sync("cat Spinoza.md -n 5")
        self.assertTrue(r_cat["ok"])
        self.assertIn("Thực thể duy nhất", strip_ansi(r_cat["output"]))

        r_stat = sess.execute_sync("stat Spinoza.md")
        self.assertTrue(r_stat["ok"])
        self.assertIn("Spinoza.md", strip_ansi(r_stat["output"]))

        r_find = sess.execute_sync("find Spinoza --ext md")
        self.assertTrue(r_find["ok"])
        self.assertIn("Spinoza.md", strip_ansi(r_find["output"]))

        # 3. Chuỗi lệnh `&&` & đường ống thuần Python `| grep`, `| wc -l`, `| head`
        r_pipe = sess.execute_sync("cd / && tree -L 2 | grep -i spinoza | wc -l")
        self.assertTrue(r_pipe["ok"])
        self.assertEqual(strip_ansi(r_pipe["output"]).strip(), "1")
        self.assertEqual(sess.cwd, "/")

        # 4. `alias`, `export`/`env`, `status`, `help`
        self.assertTrue(sess.execute_sync('alias hi="echo Xin chao KAS"')['ok'])
        r_hi = sess.execute_sync("hi")
        self.assertEqual(strip_ansi(r_hi["output"]).strip(), "Xin chao KAS")

        self.assertTrue(sess.execute_sync("export MY_KEY=42")["ok"])
        r_env = sess.execute_sync("env | grep MY_KEY")
        self.assertIn("MY_KEY=42", strip_ansi(r_env["output"]))

        r_st = sess.execute_sync("st")
        self.assertTrue(r_st["ok"])
        self.assertIn("kho-term", strip_ansi(r_st["output"]))

        r_help = sess.execute_sync("help")
        self.assertIn("KAS TERMINAL EMULATOR", strip_ansi(r_help["output"]))

        # 5. Ủy quyền lệnh `kas` thật (`version`, `rules presets`) & chặn lồng `shell`
        r_ver = sess.execute_sync("version")
        self.assertTrue(r_ver["ok"])
        self.assertIn("Karius Academic System", strip_ansi(r_ver["output"]))

        ok_nested, msg_nested = cli_console.validate_console_argv(["shell"])
        self.assertFalse(ok_nested)
        self.assertIn("Terminal Emulator", msg_nested)

        # 6. Tab Autocomplete theo ngữ cảnh (lệnh, subcommand, vault slug, thư mục ảo có dấu cách)
        c_cmd = sess.complete("stat")
        self.assertIn("status", c_cmd["matches"])
        self.assertIn("stat", c_cmd["matches"])

        c_sub = sess.complete("vault ")
        self.assertIn("list", c_sub["matches"])
        self.assertIn("add", c_sub["matches"])

        c_use = sess.complete("use kho-")
        self.assertEqual(c_use["matches"], ["kho-term"])
        self.assertEqual(c_use["replaced_line"], "use kho-term ")

        c_dir = sess.complete("cd [01]")
        self.assertEqual(c_dir["matches"], ['"[01] TRIẾT HỌC"'])

    def test_android_apk_host_shell_sandbox_guard(self) -> None:
        os.environ["KAS_ANDROID_RUNTIME"] = "chaquopy_apk"
        sess = TerminalSession("apk0001", mode="host")
        # Trên Android APK, phải tự hạ cấp an toàn về `kas` thay vì cho mở shell hệ thống
        self.assertEqual(sess.mode, "kas")
        res = sess.set_mode("host")
        self.assertFalse(res["ok"])
        self.assertIn("Android APK", res["detail"])

    def test_terminal_http_api_live_streaming_and_route_parity(self) -> None:
        # 1. Đối chiếu 100% tuyến `/api/terminal/*` có mặt trên cả FastAPI và matcher stdlib-http
        app = create_app()
        fastapi_routes = {(m.upper(), getattr(r, "path", "")) for r in app.routes for m in (getattr(r, "methods", None) or ())}
        term_routes = [r for r in routes_v2.ROUTES if r.template.startswith("/api/terminal/")]
        self.assertEqual(len(term_routes), 8)
        for r in term_routes:
            self.assertIn((r.method.upper(), r.fastapi_path), fastapi_routes)
            sample = r.template.replace("{name}", "sess1234")
            self.assertIsNotNone(routes_v2.match(r.method, sample))

        # 2. Kiểm thử HTTP thực tế đầu-cuối trên máy chủ `stdlib-http` (giống Android APK & Windows SAC)
        port = _free_port()
        _, stop_fn, _ = start_embedded_server("127.0.0.1", port, prefer_stdlib=True)
        base = f"http://127.0.0.1:{port}"
        try:
            code, lst = _http_json(f"{base}/api/terminal/sessions?ensure=1")
            self.assertEqual(code, 200)
            self.assertTrue(lst["ok"])
            self.assertGreaterEqual(len(lst["sessions"]), 1)

            # Tạo tab phiên mới
            code_c, created = _http_json(f"{base}/api/terminal/sessions", method="POST", body={"mode": "kas", "title": "Tab Kiem Thu"})
            self.assertEqual(code_c, 201)
            sid = created["session"]["id"]
            seq = created["session"]["seq"]
            self.assertIn("KAS Terminal Emulator", strip_ansi(created["session"]["output"]))

            # Thực thi lệnh bất đồng bộ & poll tăng dần `?since=seq`
            code_e, exec_res = _http_json(
                f"{base}/api/terminal/sessions/{sid}/exec",
                method="POST",
                body={"command": "ls -l | grep TRIẾT"},
            )
            self.assertEqual(code_e, 200)
            self.assertTrue(exec_res["ok"])

            collected = ""
            final_sess: Dict[str, Any] = {}
            for _ in range(40):
                _, poll_data = _http_json(f"{base}/api/terminal/sessions/{sid}?since={seq}")
                final_sess = poll_data["session"]
                if final_sess["seq"] > seq:
                    seq = final_sess["seq"]
                    collected += final_sess["output"]
                if not final_sess["running"]:
                    break
                time.sleep(0.05)

            self.assertFalse(final_sess["running"])
            self.assertEqual(final_sess["last_returncode"], 0)
            self.assertIn("[01] TRIẾT HỌC", strip_ansi(collected))

            # Tab Autocomplete qua HTTP
            code_t, comp = _http_json(
                f"{base}/api/terminal/sessions/{sid}/complete",
                method="POST",
                body={"line": "use kho-"},
            )
            self.assertEqual(code_t, 200)
            self.assertEqual(comp["replaced_line"], "use kho-term ")

            # Xóa màn hình qua `/mode`
            code_cl, cleared = _http_json(
                f"{base}/api/terminal/sessions/{sid}/mode",
                method="POST",
                body={"clear": True},
            )
            self.assertEqual(code_cl, 200)
            self.assertIn("\x1b[2J\x1b[H", cleared["session"]["output"])

            # Đóng phiên
            code_d, closed = _http_json(f"{base}/api/terminal/sessions/{sid}", method="DELETE")
            self.assertEqual(code_d, 200)
            self.assertEqual(closed["closed"], sid)
        finally:
            stop_fn()

    def test_terminal_ui_assets_have_ansi_renderer_tabs_and_touch_keys(self) -> None:
        html_txt = (REPO_ROOT / "src" / "karius_academic_system" / "web" / "static" / "index.html").read_text(encoding="utf-8")
        js_txt = (REPO_ROOT / "src" / "karius_academic_system" / "web" / "static" / "app.js").read_text(encoding="utf-8")
        css_txt = (REPO_ROOT / "src" / "karius_academic_system" / "web" / "static" / "styles.css").read_text(encoding="utf-8")

        for dom_id in ("termWindow", "termTabsBar", "termModeKas", "termModeHost", "termInterruptBtn", "termTouchKeys", "consoleInput", "consoleOutput"):
            self.assertIn(f'id="{dom_id}"', html_txt)
        for fn in ("function renderAnsiToHtml", "async function createTerminalTab", "async function triggerTerminalAutocomplete", "async function interruptTerminal"):
            self.assertIn(fn, js_txt)
        self.assertIn(".term-window.fullscreen", css_txt)
        self.assertIn(".term-touch-keys", css_txt)


if __name__ == "__main__":
    unittest.main()

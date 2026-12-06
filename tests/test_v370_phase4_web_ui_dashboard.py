"""Bộ kiểm thử Pha 4 — Bảng điều khiển Web SPA cho HLC/CRDT Oplog & Phòng thủ 3 Lớp MCP (`mcp_security.js` + `sync_backends.js`)."""

from __future__ import annotations

import collections
import http.client
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path

from karius_academic_system import core as sc
from karius_academic_system.web import app as web_app

_STATIC_DIR = Path(web_app.__file__).resolve().parent / "static"


class TestPhase4WebSpaOplogAndMcpDashboard(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="kas_v370_ui_"))
        self._old_env = {
            "KAS_CONFIG_DIR": os.environ.get("KAS_CONFIG_DIR"),
            "KAS_DATA_DIR": os.environ.get("KAS_DATA_DIR"),
            "KAS_VAULT": os.environ.get("KAS_VAULT"),
        }
        os.environ["KAS_CONFIG_DIR"] = str(self.tmp / "cfg")
        os.environ["KAS_DATA_DIR"] = str(self.tmp / "data")
        os.environ.pop("KAS_VAULT", None)
        vault = self.tmp / "KhoUI"
        vault.mkdir(parents=True)
        reg = sc.get_vault_registry()
        reg.add_vault(str(vault), slug="kho-ui-p4", name="Kho UI P4", activate=True)
        sc.reload_config("kho-ui-p4")

        self.srv = web_app.create_stdlib_server(host="127.0.0.1", port=0)
        self.port = int(self.srv.server_address[1])
        self.th = threading.Thread(target=self.srv.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True)
        self.th.start()

    def tearDown(self) -> None:
        self.srv.shutdown()
        self.srv.server_close()
        for k, v in self._old_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        sc.reload_config()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _get(self, path: str) -> tuple[int, str, bytes]:
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            conn.request("GET", path)
            resp = conn.getresponse()
            return resp.status, resp.getheader("Content-Type", ""), resp.read()
        finally:
            conn.close()

    # 1. Phục vụ tài nguyên tĩnh & cú pháp ES Module hợp lệ 100% (node --check)
    def test_static_assets_delivery_and_js_esm_syntax(self) -> None:
        for asset_path in (
            "/static/js/mcp_security.js",
            "/static/js/sync_backends.js",
            "/static/js/main.js",
            "/sw.js",
        ):
            code, ctype, raw = self._get(asset_path)
            self.assertEqual(code, 200, f"Tài nguyên {asset_path} trả mã {code}")
            self.assertIn("javascript", ctype.lower())
            self.assertGreater(len(raw), 100)

        # Kiểm chứng cú pháp ES Module / SW trực tiếp bằng Node.js nếu có sẵn
        node_bin = shutil.which("node")
        if node_bin:
            for rel in ("js/mcp_security.js", "js/sync_backends.js", "js/main.js"):
                src = (_STATIC_DIR / rel).read_text(encoding="utf-8")
                proc = subprocess.run(
                    [node_bin, "--input-type=module", "--check"],
                    input=src,
                    text=True,
                    capture_output=True,
                    timeout=10,
                )
                self.assertEqual(proc.returncode, 0, f"Lỗi cú pháp ESM trong {rel}: {proc.stderr}")
            proc_sw = subprocess.run(
                [node_bin, "--check", str(_STATIC_DIR / "sw.js")],
                text=True,
                capture_output=True,
                timeout=10,
            )
            self.assertEqual(proc_sw.returncode, 0, f"Lỗi cú pháp sw.js: {proc_sw.stderr}")

    # 2. Toàn vẹn DOM ID, không trùng lặp, không phụ thuộc CDN, không alert/confirm/prompt & chuẩn hóa XSS
    def test_dom_wiring_sw_cache_and_security_hygiene(self) -> None:
        html = (_STATIC_DIR / "index.html").read_text(encoding="utf-8")
        mcp_js = (_STATIC_DIR / "js" / "mcp_security.js").read_text(encoding="utf-8")
        sync_js = (_STATIC_DIR / "js" / "sync_backends.js").read_text(encoding="utf-8")
        main_js = (_STATIC_DIR / "js" / "main.js").read_text(encoding="utf-8")
        sw_js = (_STATIC_DIR / "sw.js").read_text(encoding="utf-8")

        # 2a. Không trùng lặp HTML IDs và mọi getElementById của mcp_security.js đều tồn tại trong index.html
        all_ids = re.findall(r'\bid="([A-Za-z0-9_-]+)"', html)
        dups = [k for k, v in collections.Counter(all_ids).items() if v > 1]
        self.assertEqual(dups, [], f"Phát hiện ID HTML trùng lặp: {dups}")

        mcp_ids = set(re.findall(r"""getElementById\(['"]([A-Za-z0-9_-]+)['"]\)""", mcp_js))
        self.assertTrue(
            {"mcpSecurityBadge", "mcpSecurityGrid", "mcpAuditTableWrap", "btnMcpAuditRefresh"}.issubset(mcp_ids)
        )
        missing_mcp_ids = sorted(mcp_ids - set(all_ids))
        self.assertEqual(missing_mcp_ids, [], f"Thiếu DOM ID cho mcp_security.js trong index.html: {missing_mcp_ids}")

        # 2b. Kiểm chứng nối đủ endpoint Pha 3 trong cả 2 module giao diện
        for ep in ("/api/mcp/security", "/api/mcp/audit"):
            self.assertIn(ep, mcp_js)
        for ep in ("/api/sync/oplog/status", "/api/sync/oplog/delta", "/api/sync/oplog/apply", "/api/sync/oplog/compact"):
            self.assertIn(ep, sync_js)
        self.assertIn('data-synctab="oplog"', sync_js)

        # 2c. Kiểm chứng đăng ký vào main.js và bộ đệm ngoại tuyến PWA sw.js
        self.assertIn("initMcpSecurityUi", main_js)
        self.assertIn("/static/js/mcp_security.js", sw_js)
        self.assertIn("/static/js/sync_backends.js", sw_js)

        # 2d. Không dùng alert()/confirm()/prompt(), không dùng mã màu tím cấm, có escHtml chống XSS
        for name, js_src in (("mcp_security.js", mcp_js), ("sync_backends.js", sync_js)):
            self.assertIsNone(
                re.search(r"(?<![.\w])(?:alert|confirm|prompt)\s*\(", js_src),
                f"{name} không được gọi alert/confirm/prompt trình duyệt.",
            )
            self.assertIn("escHtml(", js_src)
            for forbidden_hex in ("#6366f1", "#8b5cf6", "#a855f7", "#4f46e5"):
                self.assertNotIn(forbidden_hex, js_src.lower())

    # 3. Kiểm chứng App Lock: module JS mới vẫn mở 200 khi khóa nhưng API audit/oplog phải bị chặn 401
    def test_app_lock_serves_phase4_js_while_protecting_audit_and_oplog_apis(self) -> None:
        sc.register_account("karius_p4", "secret1234", display_name="Karius P4", require_login=True)

        code_js, _, _ = self._get("/static/js/mcp_security.js")
        self.assertEqual(code_js, 200)

        for protected in ("/api/mcp/security", "/api/mcp/audit", "/api/sync/oplog/status"):
            code_api, _, raw = self._get(protected)
            self.assertEqual(code_api, 401, f"Tuyến nhạy cảm {protected} phải bị App Lock chặn 401")
            self.assertTrue(json.loads(raw.decode("utf-8")).get("locked"))


if __name__ == "__main__":
    unittest.main()

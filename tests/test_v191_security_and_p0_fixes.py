"""Bộ kiểm thử bảo mật & vá lỗi khẩn cấp (Giai đoạn 0 — KAS v1.9.1):
1. Chặn chiếm quyền App Lock qua `/api/account/register` (403) trên cả stdlib-http và FastAPI.
2. Phiên đăng nhập bền vững SQLite (`sessions.db`, chỉ lưu hash SHA-256, tồn tại sau khởi động lại).
3. Giới hạn tốc độ đăng nhập & ghép nối LAN (HTTP 429 + Retry-After sau 5 lần thử sai).
4. Ghép nối thiết bị Wi-Fi LAN bằng mã PIN 6 số + mã QR SVG thuần Python + chặn truy cập LAN chưa ghép nối + thu hồi thiết bị.
5. Chặn tấn công CSRF xuyên nguồn (Origin/Referer không khớp Host -> 403) + security headers.
6. Bộ bắt stdout/stderr an toàn đa luồng (`capture_thread_output`) không trộn đầu ra khi chạy song song.
7. Vá lỗi runtime P0: `bootstrap_android_vault`, Trợ lý AI ngoại tuyến (`undo`, `search`, `stats`), `ops/watcher.py --nhanh`, và đồng bộ FastAPI ↔ stdlib.
"""

from __future__ import annotations

import io
import json
import os
import socket
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

from karius_academic_system import __version__
from karius_academic_system import core as sc
from karius_academic_system.ai.bridge import chat_with_agent
from karius_academic_system.cli.main import main as kas_cli
from karius_academic_system.ops import watcher
from karius_academic_system.web import android_bridge
from karius_academic_system.web.app import _check_request_access, create_app, start_embedded_server


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _http_req(
    url: str,
    method: str = "GET",
    body: dict | None = None,
    headers: dict[str, str] | None = None,
) -> tuple[int, dict, dict[str, str]]:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req_headers = dict(headers or {})
    if body is not None:
        req_headers.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=data, headers=req_headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            resp_headers = {k.lower(): v for k, v in resp.headers.items()}
            raw = resp.read().decode("utf-8", errors="replace")
            try:
                payload = json.loads(raw)
            except Exception:
                payload = {"raw": raw}
            return resp.status, payload, resp_headers
    except urllib.error.HTTPError as exc:
        resp_headers = {k.lower(): v for k, v in exc.headers.items()}
        raw = exc.read().decode("utf-8", errors="replace")
        try:
            payload = json.loads(raw)
        except Exception:
            payload = {"detail": raw}
        return exc.code, payload, resp_headers


def _extract_cookie_pair(headers: dict[str, str]) -> str:
    sc_hdr = headers.get("set-cookie", "")
    return sc_hdr.split(";", 1)[0].strip() if sc_hdr else ""


class TestKASv191SecurityAndP0Fixes(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self._env_backup = {
            k: os.environ.get(k)
            for k in ("KAS_CONFIG_DIR", "KAS_DATA_DIR", "KAS_ROOT_ID", "KAS_ROOT_NAME", "KAS_BACKEND")
        }
        os.environ["KAS_CONFIG_DIR"] = str(self.root / "cfg")
        os.environ["KAS_DATA_DIR"] = str(self.root / "data")
        for k in ("KAS_ROOT_ID", "KAS_ROOT_NAME", "KAS_BACKEND"):
            os.environ.pop(k, None)
        sc.reset_rate_limits()
        sc.destroy_all_sessions()
        sc.reload_config()

        self.vault_dir = self.root / "KhoP0"
        (self.vault_dir / "[01] HỌC THUẬT").mkdir(parents=True)
        (self.vault_dir / "[01] HỌC THUẬT" / "Triết Học Nhập Môn - 2026.pdf").write_text("noi dung", encoding="utf-8")
        (self.vault_dir / "[05] SƯU TẦM").mkdir(parents=True)
        (self.vault_dir / "[05] SƯU TẦM" / "bad_file_name.pdf").write_text("noi dung 2", encoding="utf-8")
        self.assertEqual(kas_cli(["vault", "add", "Kho P0", str(self.vault_dir)]), 0)
        self.assertEqual(kas_cli(["quet"]), 0)

    def tearDown(self) -> None:
        sc.reset_rate_limits()
        sc.destroy_all_sessions()
        for k, v in self._env_backup.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        sc.reload_config()
        self._tmp.cleanup()

    def test_register_takeover_blocked_and_sessions_persisted_hashed_in_sqlite(self) -> None:
        # 1. Đăng ký tài khoản đầu tiên thành công & phiên được lưu hash SHA-256 trong sessions.db
        _, tok = sc.register_account("owner", "MatKhau@2026", require_login=True)
        db_file = sc.sessions_db_path()
        self.assertTrue(db_file.exists())
        raw_db_bytes = db_file.read_bytes()
        self.assertNotIn(tok.encode("utf-8"), raw_db_bytes)
        self.assertIsNotNone(sc.verify_session(tok))

        # 2. Cố đăng ký đè trực tiếp -> bị chặn PermissionError
        with self.assertRaises(PermissionError):
            sc.register_account("attacker", "hacked123", require_login=False)

        # 3. Kiểm tra qua cả stdlib-http và FastAPI: POST /api/account/register trả 403
        port = _free_port()
        _, stop_fn, _ = start_embedded_server(host="127.0.0.1", port=port, prefer_stdlib=True)
        try:
            st, body, hdrs = _http_req(
                f"http://127.0.0.1:{port}/api/account/register",
                method="POST",
                body={"username": "attacker", "password": "hacked123", "require_login": False},
            )
            self.assertEqual(st, 403)
            self.assertEqual(body.get("code"), "account_already_exists")
            self.assertEqual(hdrs.get("x-content-type-options"), "nosniff")
            self.assertEqual(hdrs.get("x-frame-options"), "SAMEORIGIN")
            # Tài khoản gốc vẫn an toàn
            self.assertEqual(sc.load_account().get("username"), "owner")
            self.assertTrue(sc.is_app_lock_enabled())
        finally:
            stop_fn()

        client = TestClient(create_app())
        r = client.post(
            "/api/account/register",
            json={"username": "attacker2", "password": "hacked456", "require_login": False},
        )
        self.assertEqual(r.status_code, 403)
        self.assertEqual(r.json().get("code"), "account_already_exists")
        self.assertEqual(r.headers.get("x-content-type-options"), "nosniff")

    def test_login_and_lan_pair_rate_limiting_returns_429(self) -> None:
        sc.register_account("karius", "CorrectPass1", require_login=True)
        client = TestClient(create_app())

        for _ in range(5):
            r = client.post("/api/account/login", json={"username": "karius", "password": "WrongPassword"})
            self.assertEqual(r.status_code, 401)

        r_blocked = client.post("/api/account/login", json={"username": "karius", "password": "CorrectPass1"})
        self.assertEqual(r_blocked.status_code, 429)
        self.assertIn("retry-after", {k.lower() for k in r_blocked.headers.keys()})

        # Reset & kiểm tra rate limit cho LAN PIN
        sc.reset_rate_limits()
        for _ in range(5):
            r_pin = client.post("/api/android/lan-pair", json={"pin": "000000", "device_name": "Evil Phone"})
            self.assertEqual(r_pin.status_code, 401)
        r_pin_429 = client.post("/api/android/lan-pair", json={"pin": "000000", "device_name": "Evil Phone"})
        self.assertEqual(r_pin_429.status_code, 429)

    def test_lan_client_access_requires_pin_pairing_and_supports_revocation_and_qr_svg(self) -> None:
        # Không bật App Lock: máy loopback truy cập bình thường, máy LAN bị chặn 401 + lan_pairing_required
        self.assertIsNone(_check_request_access("/api/overview", "", lan_token="", client_ip="127.0.0.1"))
        denied = _check_request_access("/api/overview", "", lan_token="", client_ip="192.168.1.55")
        self.assertIsNotNone(denied)
        assert denied is not None
        self.assertEqual(denied[0], 401)
        self.assertTrue(denied[1].get("lan_pairing_required"))

        # Lấy mã PIN 6 số + QR SVG qua API
        client = TestClient(create_app())
        r_pin = client.get("/api/android/lan-pin")
        self.assertEqual(r_pin.status_code, 200)
        pin_data = r_pin.json()
        pin = pin_data["pin"]
        self.assertEqual(len(pin), 6)
        self.assertTrue(pin.isdigit())
        self.assertIn("<svg", pin_data["qr_svg"])
        self.assertIn("</svg>", pin_data["qr_svg"])
        self.assertIn(f"?pair_pin={pin}", pin_data["pairing_url"])

        # Xác thực QR matrix cho URL dài hơn (phiên bản QR cao hơn)
        mat = sc.encode_qr_matrix(pin_data["pairing_url"])
        self.assertGreaterEqual(len(mat), 21)
        self.assertEqual(len(mat), len(mat[0]))

        # Ghép nối thiết bị LAN bằng đúng mã PIN
        pair_res = sc.pair_lan_device_with_pin(pin, device_name="Pixel 9 Pro", client_ip="192.168.1.55")
        self.assertTrue(pair_res["ok"])
        lan_tok = pair_res["token"]

        # Có token LAN -> truy cập được
        self.assertIsNone(_check_request_access("/api/overview", "", lan_token=lan_tok, client_ip="192.168.1.55"))
        devs = sc.list_paired_lan_devices()
        self.assertEqual(len(devs), 1)
        self.assertEqual(devs[0]["device_name"], "Pixel 9 Pro")

        # Thu hồi thiết bị -> lập tức bị chặn 401 trở lại
        r_rev = client.post("/api/android/lan-devices/revoke", json={"device_id": devs[0]["device_id"]})
        self.assertEqual(r_rev.status_code, 200)
        self.assertTrue(r_rev.json().get("revoked"))
        denied_after = _check_request_access("/api/overview", "", lan_token=lan_tok, client_ip="192.168.1.55")
        self.assertIsNotNone(denied_after)

        # Đổi mã PIN tạo mã 6 số hợp lệ
        r_rot = client.post("/api/android/lan-pin", json={})
        self.assertEqual(r_rot.status_code, 200)
        self.assertEqual(len(r_rot.json()["pin"]), 6)

    def test_csrf_cross_origin_post_blocked_on_both_engines(self) -> None:
        client = TestClient(create_app())
        r_bad = client.post(
            "/api/settings",
            json={"theme": "light"},
            headers={"Origin": "https://evil-attacker.example"},
        )
        self.assertEqual(r_bad.status_code, 403)
        self.assertEqual(r_bad.json().get("code"), "csrf_origin_mismatch")

        port = _free_port()
        _, stop_fn, _ = start_embedded_server(host="127.0.0.1", port=port, prefer_stdlib=True)
        try:
            st_bad, body_bad, _ = _http_req(
                f"http://127.0.0.1:{port}/api/settings",
                method="POST",
                body={"theme": "light"},
                headers={"Origin": "https://evil-attacker.example"},
            )
            self.assertEqual(st_bad, 403)
            self.assertEqual(body_bad.get("code"), "csrf_origin_mismatch")

            # Same-origin được chấp nhận bình thường
            st_ok, _, _ = _http_req(
                f"http://127.0.0.1:{port}/api/settings",
                method="POST",
                body={"theme": "light"},
                headers={"Origin": f"http://127.0.0.1:{port}"},
            )
            self.assertEqual(st_ok, 200)

            # Kiểm tra parity header Service-Worker-Allowed trên /sw.js của stdlib-http
            st_sw, _, hdrs_sw = _http_req(f"http://127.0.0.1:{port}/sw.js")
            self.assertEqual(st_sw, 200)
            self.assertEqual(hdrs_sw.get("service-worker-allowed"), "/")
        finally:
            stop_fn()

    def test_thread_safe_stream_capture_under_concurrency(self) -> None:
        results: dict[int, str] = {}
        errors: list[Exception] = []

        def _worker(tid: int) -> None:
            try:
                buf = io.StringIO()
                with sc.capture_thread_output(buf):
                    for step in range(40):
                        print(f"T{tid}-STEP{step}")
                results[tid] = buf.getvalue()
            except Exception as exc:
                errors.append(exc)

        threads = [threading.Thread(target=_worker, args=(i,)) for i in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=10)

        self.assertEqual(errors, [])
        for tid in range(8):
            out = results[tid]
            self.assertIn(f"T{tid}-STEP0", out)
            self.assertIn(f"T{tid}-STEP39", out)
            for other in range(8):
                if other != tid:
                    self.assertNotIn(f"T{other}-STEP", out)

    def test_android_bootstrap_indexes_vault_without_errors(self) -> None:
        sc.clear_logs()
        target = self.root / "AndroidVaultBootstrap"
        res = android_bridge.bootstrap_android_vault(
            preferred_dir=str(target),
            vault_name="Kho Android P0",
            create_starter_files=True,
            force_new=True,
        )
        self.assertTrue(res["ok"])
        self.assertTrue(res["created"])
        err_logs = sc.list_logs(level="ERROR")
        self.assertEqual(err_logs["filtered_count"], 0)
        with sc.StorageDB() as db:
            st = db.stats_summary()
        self.assertGreaterEqual(st["total_folders"], 3)
        self.assertGreaterEqual(st["total_files"], 1)

    def test_offline_ai_agent_stats_search_and_undo_do_not_crash(self) -> None:
        # Tạo 1 lô Undo thật trong SQLite để kiểm thử nhánh lịch sử hoàn tác
        with sc.StorageDB() as db:
            db.record_undo_batch(
                batch_id="batch-p0-001",
                kind="rename",
                description="Đổi tên kiểm thử",
                actions=[sc.UndoAction(op="rename", item_id="loc:a.pdf", old_name="a.pdf", new_name="A.pdf")],
            )

        # 1. Tổng quan kho phải trả số liệu thật (không rơi vào lời chào kho trống)
        res_overview = chat_with_agent("Xin chào, tóm tắt giúp tôi tình hình kho")
        self.assertTrue(res_overview["ok"])
        self.assertIn("Tổng quan kho", res_overview["reply"])
        self.assertNotIn("chưa thấy kho nào", res_overview["reply"].lower())

        # 2. Hỏi lịch sử hoàn tác không còn KeyError
        res_undo = chat_with_agent("Xem lịch sử hoàn tác undo")
        self.assertTrue(res_undo["ok"])
        self.assertIn("batch-p0-001", res_undo["reply"])
        self.assertIn("1", res_undo["reply"])
        self.assertIn("Khả dụng", res_undo["reply"])

        # 3. Tìm kiếm hiển thị đúng biểu tượng thư mục/tệp
        res_search = chat_with_agent("tìm Triết Học")
        self.assertTrue(res_search["ok"])
        self.assertIn("Triết Học Nhập Môn", res_search["reply"])

    def test_watcher_poll_once_honors_branch_filter(self) -> None:
        fake_items = [
            {
                "id": "loc:[01] HỌC THUẬT/bad_in_branch.pdf",
                "name": "bad_in_branch.pdf",
                "mimeType": "application/pdf",
                "modifiedTime": "2026-11-29T10:00:00Z",
            },
            {
                "id": "loc:[05] SƯU TẦM/bad_outside_branch.pdf",
                "name": "bad_outside_branch.pdf",
                "mimeType": "application/pdf",
                "modifiedTime": "2026-11-29T10:05:00Z",
            },
        ]
        fake_drive = mock.MagicMock()
        fake_drive.search.return_value = fake_items

        res = watcher.poll_once(fake_drive, "2026-11-29T00:00:00Z", branch="[01] HỌC THUẬT")
        self.assertEqual(res["changed_count"], 1)
        self.assertGreaterEqual(len(res["violations"]), 1)
        self.assertEqual({v["name"] for v in res["violations"]}, {"bad_in_branch.pdf"})

        res_all = watcher.poll_once(fake_drive, "2026-11-29T00:00:00Z", branch=None)
        self.assertEqual(res_all["changed_count"], 2)
        self.assertEqual({v["name"] for v in res_all["violations"]}, {"bad_in_branch.pdf", "bad_outside_branch.pdf"})
        self.assertGreaterEqual(tuple(int(x) for x in __version__.split(".")[:3]), (2, 0, 0))


if __name__ == "__main__":
    unittest.main()

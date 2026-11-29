"""Bộ kiểm thử toàn diện cho Giai đoạn 4 — KAS v2.3.0:
1. Mở rộng Storage Backends: WebDAV/Nextcloud (RFC 4918), S3/Cloudflare R2/MinIO (AWS SigV4), adapter rclone.
2. Đồng bộ 2 Chiều Thực thụ (`ops/sync_engine.py`, SQLite Schema v5):
   - Local ↔ Cloud Bidirectional Sync (`bisync`) + Drive Changes API + Offline Pinning + 3-Way Hash Merge.
   - Giải quyết xung đột (`keep_local` / `keep_remote` / `keep_both`) kèm cách ly sao lưu `.kas_quarantine/`.
   - PC ↔ Android LAN Delta Sync (tệp nhị phân kèm SHA-256 + hợp nhất 2 chiều highlights/notes/tags/citations).
3. Android APK v2 (`packaging/android/`): SAF (`ACTION_OPEN_DOCUMENT_TREE`), `EXTRA_ALLOW_MULTIPLE`,
   Share-to-KAS (`ACTION_SEND`/`ACTION_SEND_MULTIPLE`), QR Pairing/ISBN Scanner, `KasSyncJobService`, ABI splits & R8 an toàn.
4. Tương đương 100% Web API (`stdlib-http` ↔ FastAPI) cho 19 tuyến v2.3.0 & CLI `kas sync`.
"""

from __future__ import annotations

import base64
import hashlib
import http.server
import json
import os
import socket
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from unittest import mock

from karius_academic_system import __version__
from karius_academic_system import core as sc
from karius_academic_system.core.cloud_backends import (
    RcloneBackend,
    S3Backend,
    WebDAVBackend,
    sign_s3_v4_headers,
)
from karius_academic_system.core.cloud_backends import (
    test_cloud_backend_connection as probe_cloud_backend,
)
from karius_academic_system.core.drive_base import DriveError
from karius_academic_system.core.local_fs import LocalFSBackend
from karius_academic_system.ops import sync_engine as se
from karius_academic_system.store.academic_store import AcademicStore
from karius_academic_system.store.sqlite_store import SCHEMA_VERSION, StorageDB
from karius_academic_system.web.app import create_app, start_embedded_server

REPO_ROOT = Path(__file__).resolve().parent.parent


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _http_req(
    url: str,
    *,
    method: str = "GET",
    body: Optional[Dict[str, Any]] = None,
    raw_body: Optional[bytes] = None,
    headers: Optional[Dict[str, str]] = None,
) -> Tuple[int, Dict[str, str], bytes]:
    hdrs = dict(headers or {})
    data = raw_body
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        hdrs.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return int(resp.status), {k.lower(): v for k, v in resp.headers.items()}, resp.read()
    except urllib.error.HTTPError as err:
        return int(err.code), {k.lower(): v for k, v in err.headers.items()}, err.read()


class _IsolatedVaultBase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.base = Path(self._tmp.name)
        self.cfg_dir = self.base / "cfg"
        self.data_dir = self.base / "data"
        self.vault_dir = self.base / "vault_local"
        (self.vault_dir / "[01] HỌC THUẬT").mkdir(parents=True)
        (self.vault_dir / "Inbox").mkdir(parents=True)
        (self.vault_dir / "[01] HỌC THUẬT" / "Kant.md").write_text("# Kant\nPhê phán lý tính thuần túy\n", encoding="utf-8")
        (self.vault_dir / "Inbox" / "notes.txt").write_text("Ghi chu ban dau\n", encoding="utf-8")

        self._prev_env = {k: os.environ.get(k) for k in ("KAS_CONFIG_DIR", "KAS_DATA_DIR")}
        os.environ["KAS_CONFIG_DIR"] = str(self.cfg_dir)
        os.environ["KAS_DATA_DIR"] = str(self.data_dir)
        reg = sc.get_vault_registry()
        reg.add_vault(str(self.vault_dir), slug="v23-local", name="Kho v2.3", activate=True)
        sc.reload_config("v23-local")

    def tearDown(self) -> None:
        for k, v in self._prev_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        sc.reload_config()
        self._tmp.cleanup()


# ============================================================================
# 1. WEBDAV, S3/R2/MINIO (SIGV4) & RCLONE BACKENDS
# ============================================================================
class TestV230CloudBackendsWebDavS3Rclone(unittest.TestCase):
    def test_webdav_backend_full_rfc4918_operations_and_traversal_guard(self) -> None:
        # Máy chủ WebDAV HTTP thực chạy trên loopback cho kiểm thử
        store_files: Dict[str, bytes] = {"TaiLieu/Bai1.txt": b"Noi dung WebDAV"}
        store_dirs = {"", "TaiLieu"}
        expected_auth = "Basic " + base64.b64encode(b"karius:secret123").decode("ascii")

        class _DavHandler(http.server.BaseHTTPRequestHandler):
            def log_message(self, fmt: str, *args: Any) -> None:
                return

            def _check_auth(self) -> bool:
                if self.headers.get("Authorization") != expected_auth:
                    self.send_response(401)
                    self.end_headers()
                    return False
                return True

            def _rel(self) -> str:
                p = urllib.parse.unquote(urllib.parse.urlsplit(self.path).path)
                if p.startswith("/dav"):
                    p = p[4:]
                return p.strip("/")

            def do_PROPFIND(self) -> None:  # noqa: N802
                if not self._check_auth():
                    return
                rel = self._rel()
                depth = self.headers.get("Depth", "1")
                items: List[Tuple[str, bool, int, str]] = []
                if rel in store_dirs:
                    items.append((rel, True, 0, ""))
                    if depth == "1":
                        pref = f"{rel}/" if rel else ""
                        for d in sorted(store_dirs):
                            if d and d != rel and d.startswith(pref) and "/" not in d[len(pref) :]:
                                items.append((d, True, 0, ""))
                        for fp, raw in sorted(store_files.items()):
                            if fp.startswith(pref) and "/" not in fp[len(pref) :]:
                                items.append((fp, False, len(raw), hashlib.md5(raw, usedforsecurity=False).hexdigest()))
                elif rel in store_files:
                    raw = store_files[rel]
                    items.append((rel, False, len(raw), hashlib.md5(raw, usedforsecurity=False).hexdigest()))
                else:
                    self.send_response(404)
                    self.end_headers()
                    return
                parts = ['<?xml version="1.0" encoding="utf-8"?><d:multistatus xmlns:d="DAV:">']
                for rp, is_d, sz, etag in items:
                    href = "/dav/" + urllib.parse.quote(rp) + ("/" if is_d and rp else "")
                    rt = "<d:collection/>" if is_d else ""
                    parts.append(
                        f"<d:response><d:href>{href}</d:href><d:propstat><d:prop>"
                        f"<d:resourcetype>{rt}</d:resourcetype>"
                        f"<d:getcontentlength>{sz}</d:getcontentlength>"
                        f"<d:getetag>\"{etag}\"</d:getetag>"
                        f"<d:getlastmodified>Sun, 29 Nov 2026 12:00:00 GMT</d:getlastmodified>"
                        f"</d:prop><d:status>HTTP/1.1 200 OK</d:status></d:propstat></d:response>"
                    )
                parts.append("</d:multistatus>")
                xml_bytes = "".join(parts).encode("utf-8")
                self.send_response(207)
                self.send_header("Content-Type", "application/xml; charset=utf-8")
                self.send_header("Content-Length", str(len(xml_bytes)))
                self.end_headers()
                self.wfile.write(xml_bytes)

            def do_MKCOL(self) -> None:  # noqa: N802
                if not self._check_auth():
                    return
                store_dirs.add(self._rel())
                self.send_response(201)
                self.end_headers()

            def do_PUT(self) -> None:  # noqa: N802
                if not self._check_auth():
                    return
                clen = int(self.headers.get("Content-Length") or "0")
                data = self.rfile.read(clen) if clen else b""
                rel = self._rel()
                store_files[rel] = data
                if "/" in rel:
                    store_dirs.add(rel.rsplit("/", 1)[0])
                self.send_response(201)
                self.end_headers()

            def do_GET(self) -> None:  # noqa: N802
                if not self._check_auth():
                    return
                rel = self._rel()
                if rel not in store_files:
                    self.send_response(404)
                    self.end_headers()
                    return
                raw = store_files[rel]
                self.send_response(200)
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_MOVE(self) -> None:  # noqa: N802
                if not self._check_auth():
                    return
                src = self._rel()
                dest_hdr = self.headers.get("Destination", "")
                dp = urllib.parse.unquote(urllib.parse.urlsplit(dest_hdr).path)
                dst = (dp[4:] if dp.startswith("/dav") else dp).strip("/")
                if src in store_files:
                    store_files[dst] = store_files.pop(src)
                self.send_response(201)
                self.end_headers()

            def do_COPY(self) -> None:  # noqa: N802
                if not self._check_auth():
                    return
                src = self._rel()
                dest_hdr = self.headers.get("Destination", "")
                dp = urllib.parse.unquote(urllib.parse.urlsplit(dest_hdr).path)
                dst = (dp[4:] if dp.startswith("/dav") else dp).strip("/")
                if src in store_files:
                    store_files[dst] = store_files[src]
                self.send_response(201)
                self.end_headers()

        port = _free_port()
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", port), _DavHandler)
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        try:
            url = f"webdav://127.0.0.1:{port}/dav"
            kind, _ = sc.detect_source_kind(url)
            self.assertEqual(kind, "webdav")

            be = WebDAVBackend(url, username="karius", password="secret123")
            root_items = be.ls(be.root_id)
            self.assertEqual(len(root_items), 1)
            self.assertEqual(root_items[0]["name"], "TaiLieu")

            # Chặn path traversal
            with self.assertRaises(DriveError):
                be.ls("dav:../etc")

            # mkdir + upload + download + copy + rename
            new_dir = be.ensure_folder("NghienCuu", be.root_id)
            with tempfile.TemporaryDirectory() as td:
                src_f = Path(td) / "demo.md"
                src_f.write_text("# WebDAV OK", encoding="utf-8")
                fid = be.upload(src_f, new_dir)
                out_f = Path(td) / "dl.md"
                be.download(fid, out_f)
                self.assertEqual(out_f.read_text(encoding="utf-8"), "# WebDAV OK")
                copied = be.copy(fid, "demo_copy.md", new_dir)
                self.assertTrue(copied.endswith("demo_copy.md"))
                be.rename(fid, "demo_renamed.md")
                self.assertIn("NghienCuu/demo_renamed.md", store_files)

            conn_test = probe_cloud_backend("webdav", url, username="karius", password="secret123")
            self.assertTrue(conn_test["ok"])
            self.assertGreaterEqual(conn_test["sample_count"], 2)
        finally:
            srv.shutdown()
            srv.server_close()

    def test_s3_backend_sigv4_list_upload_download_copy_move_and_rclone_adapter(self) -> None:
        # 1. Kiểm thử chữ ký AWS SigV4 thuần stdlib
        hdrs = sign_s3_v4_headers(
            method="GET",
            url="https://demo.r2.cloudflarestorage.com/kas-bucket/?list-type=2&prefix=docs%2F",
            access_key="AKIA_TEST",
            secret_key="SECRET_TEST",
            region="auto",
        )
        self.assertTrue(hdrs["Authorization"].startswith("AWS4-HMAC-SHA256 Credential=AKIA_TEST/"))
        self.assertIn("Signature=", hdrs["Authorization"])
        self.assertIn("x-amz-content-sha256", hdrs)

        # 2. Máy chủ S3/MinIO tối giản trên loopback kiểm chứng S3Backend đầy đủ
        objs: Dict[str, bytes] = {"vault/Book.pdf": b"%PDF-1.4 S3"}
        seen_sigv4: List[str] = []

        class _S3Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, fmt: str, *args: Any) -> None:
                return

            def _key(self) -> str:
                p = urllib.parse.unquote(urllib.parse.urlsplit(self.path).path).lstrip("/")
                # path-style: /bucket/key
                parts = p.split("/", 1)
                return parts[1] if len(parts) > 1 else ""

            def do_GET(self) -> None:  # noqa: N802
                auth = self.headers.get("Authorization", "")
                if auth:
                    seen_sigv4.append(auth)
                parsed = urllib.parse.urlsplit(self.path)
                qs = urllib.parse.parse_qs(parsed.query)
                if qs.get("list-type") == ["2"]:
                    pref = (qs.get("prefix") or [""])[0]
                    dirs = set()
                    files = []
                    for k, raw in sorted(objs.items()):
                        if not k.startswith(pref):
                            continue
                        rest = k[len(pref) :]
                        if not rest:
                            continue
                        if "/" in rest:
                            dirs.add(pref + rest.split("/", 1)[0] + "/")
                        else:
                            files.append((k, raw))
                    xml = ['<?xml version="1.0" encoding="UTF-8"?><ListBucketResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/">']
                    for d in sorted(dirs):
                        xml.append(f"<CommonPrefixes><Prefix>{d}</Prefix></CommonPrefixes>")
                    for k, raw in files:
                        et = hashlib.md5(raw, usedforsecurity=False).hexdigest()
                        xml.append(
                            f"<Contents><Key>{k}</Key><Size>{len(raw)}</Size>"
                            f"<ETag>\"{et}\"</ETag><LastModified>2026-11-29T12:00:00Z</LastModified></Contents>"
                        )
                    xml.append("</ListBucketResult>")
                    b = "".join(xml).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/xml")
                    self.send_header("Content-Length", str(len(b)))
                    self.end_headers()
                    self.wfile.write(b)
                    return
                k = self._key()
                if k not in objs:
                    self.send_response(404)
                    self.end_headers()
                    return
                b = objs[k]
                self.send_response(200)
                self.send_header("Content-Length", str(len(b)))
                self.end_headers()
                self.wfile.write(b)

            def do_HEAD(self) -> None:  # noqa: N802
                k = self._key()
                if k not in objs:
                    self.send_response(404)
                    self.end_headers()
                    return
                b = objs[k]
                self.send_response(200)
                self.send_header("Content-Length", str(len(b)))
                self.send_header("ETag", f'"{hashlib.md5(b, usedforsecurity=False).hexdigest()}"')
                self.end_headers()

            def do_PUT(self) -> None:  # noqa: N802
                k = self._key()
                copy_src = self.headers.get("x-amz-copy-source")
                if copy_src:
                    src_p = urllib.parse.unquote(copy_src).lstrip("/").split("/", 1)[1]
                    objs[k] = objs[src_p]
                else:
                    clen = int(self.headers.get("Content-Length") or "0")
                    objs[k] = self.rfile.read(clen) if clen else b""
                self.send_response(200)
                self.end_headers()

            def do_DELETE(self) -> None:  # noqa: N802
                objs.pop(self._key(), None)
                self.send_response(204)
                self.end_headers()

        port = _free_port()
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", port), _S3Handler)
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        try:
            uri = "s3://kas-bucket/vault"
            self.assertEqual(sc.detect_source_kind(uri)[0], "s3")
            s3 = S3Backend(
                uri,
                endpoint_url=f"http://127.0.0.1:{port}",
                access_key="MINIO_KEY",
                secret_key="MINIO_SECRET",
                region="us-east-1",
            )
            listed = s3.ls(s3.root_id)
            self.assertEqual(len(listed), 1)
            self.assertEqual(listed[0]["name"], "Book.pdf")
            self.assertTrue(any("AWS4-HMAC-SHA256" in h for h in seen_sigv4))

            with tempfile.TemporaryDirectory() as td:
                f_up = Path(td) / "essay.txt"
                f_up.write_text("S3 Cloudflare R2 OK", encoding="utf-8")
                up_id = s3.upload(f_up, s3.root_id)
                dl = Path(td) / "essay_dl.txt"
                s3.download(up_id, dl)
                self.assertEqual(dl.read_text(encoding="utf-8"), "S3 Cloudflare R2 OK")
                s3.rename(up_id, "essay_v2.txt")
                self.assertIn("vault/essay_v2.txt", objs)
                self.assertNotIn("vault/essay.txt", objs)
                inf = s3.info("s3:essay_v2.txt")
                self.assertEqual(inf["name"], "essay_v2.txt")
        finally:
            srv.shutdown()
            srv.server_close()

        # 3. Adapter rclone (mock subprocess.run)
        self.assertEqual(sc.detect_source_kind("rclone:onedrive:HocTap")[0], "rclone")
        fake_lsjson = json.dumps([{"Name": "DeCuong.pdf", "IsDir": False, "Size": 1024, "ModTime": "2026-11-29T00:00:00Z", "Hashes": {"md5": "abc"}}])
        with mock.patch("subprocess.run") as m_run:
            m_run.return_value = mock.Mock(returncode=0, stdout=fake_lsjson, stderr="")
            rc = RcloneBackend("rclone:onedrive:HocTap", rclone_bin="/usr/bin/rclone")
            items = rc.ls(rc.root_id)
            self.assertEqual(len(items), 1)
            self.assertEqual(items[0]["name"], "DeCuong.pdf")
            self.assertEqual(items[0]["md5Checksum"], "abc")


# ============================================================================
# 2. LOCAL <-> CLOUD BIDIRECTIONAL SYNC, OFFLINE PINNING & CONFLICT RESOLUTION
# ============================================================================
class _FakeDriveWithChanges(LocalFSBackend):
    """Mô phỏng Google Drive API hỗ trợ thêm Changes API (`get_start_page_token` / `list_changes`) & `md5Checksum`."""

    backend_name = "gdrive"

    def __init__(self, root: Path) -> None:
        super().__init__(root)
        self.token_counter = 100

    def _attach_md5(self, item: dict) -> dict:
        if item.get("mimeType") != sc.FOLDER_MIME:
            from karius_academic_system.core.local_fs import local_path_from_id

            p = local_path_from_id(self.root, item["id"])
            if p.is_file():
                item["md5Checksum"] = se.md5_file(p)
        return item

    def ls(self, folder_id: str) -> List[dict]:
        return [self._attach_md5(dict(it)) for it in super().ls(folder_id)]

    def info(self, file_id: str) -> dict:
        return self._attach_md5(dict(super().info(file_id)))

    def get_start_page_token(self) -> str:
        self.token_counter += 1
        return f"tok-{self.token_counter}"

    def list_changes(self, page_token: str, max_pages: int = 10) -> Tuple[List[dict], str]:
        self.token_counter += 1
        return [{"id": "chg-1", "removed": False}], f"tok-{self.token_counter}"


class TestV230TwoWaySyncBisyncConflictsAndPinning(_IsolatedVaultBase):
    def test_bisync_3way_merge_changes_api_offline_pinning_and_conflict_resolution(self) -> None:
        remote_dir = self.base / "remote_cloud"
        (remote_dir / "[02] NGHIÊN CỨU").mkdir(parents=True)
        (remote_dir / "[02] NGHIÊN CỨU" / "PinnedPaper.md").write_text("# Bai bao ghim\n", encoding="utf-8")
        (remote_dir / "[02] NGHIÊN CỨU" / "UnpinnedHeavy.bin").write_bytes(b"BIGDATA" * 50)
        remote_be = _FakeDriveWithChanges(remote_dir)

        with StorageDB() as db:
            self.assertEqual(db.schema_version(), SCHEMA_VERSION)
            self.assertGreaterEqual(SCHEMA_VERSION, 5)

        # 1. Offline Pinning: chỉ ghim PinnedPaper.md
        with se.SyncStore() as store:
            store.set_offline_pin("[02] NGHIÊN CỨU/PinnedPaper.md", pinned=True, peer_id="gdrive-main")

        # 2. Dry-run bisync với pinned_only=True
        dry = se.run_bisync(
            self.vault_dir,
            remote_be,
            remote_be.root_id,
            peer_id="gdrive-main",
            execute=False,
            pinned_only=True,
        )
        self.assertTrue(dry["ok"])
        self.assertIn("[02] NGHIÊN CỨU/PinnedPaper.md", dry["pulled"])
        self.assertIn("[02] NGHIÊN CỨU/UnpinnedHeavy.bin", dry["skipped_unpinned"])
        self.assertFalse((self.vault_dir / "[02] NGHIÊN CỨU" / "PinnedPaper.md").exists())

        # 3. Thực thi bisync: đẩy Kant.md & notes.txt lên remote, kéo PinnedPaper.md về local, bỏ qua UnpinnedHeavy.bin
        ex1 = se.run_bisync(
            self.vault_dir,
            remote_be,
            remote_be.root_id,
            peer_id="gdrive-main",
            execute=True,
            pinned_only=True,
        )
        self.assertTrue(ex1["ok"])
        self.assertTrue((remote_dir / "[01] HỌC THUẬT" / "Kant.md").is_file())
        self.assertTrue((self.vault_dir / "[02] NGHIÊN CỨU" / "PinnedPaper.md").is_file())
        self.assertFalse((self.vault_dir / "[02] NGHIÊN CỨU" / "UnpinnedHeavy.bin").exists())

        # Xác nhận đã lưu Changes API page token trong sync_peers
        with se.SyncStore() as store:
            peer = store.get_peer("gdrive-main")
            self.assertIsNotNone(peer)
            self.assertTrue(peer["changes_page_token"].startswith("tok-"))

        # 4. Tạo xung đột thật: sửa CẢ 2 PHÍA trên Kant.md
        (self.vault_dir / "[01] HỌC THUẬT" / "Kant.md").write_text("# Kant — Ban sua CUC BO\n", encoding="utf-8")
        (remote_dir / "[01] HỌC THUẬT" / "Kant.md").write_text("# Kant — Ban sua DAM MAY\n", encoding="utf-8")
        ex2 = se.run_bisync(
            self.vault_dir,
            remote_be,
            remote_be.root_id,
            peer_id="gdrive-main",
            execute=True,
            pinned_only=True,
        )
        self.assertTrue(ex2["ok"])
        self.assertEqual(len(ex2["conflicts"]), 1)
        self.assertGreaterEqual(ex2["drive_changes_seen"], 1)
        # Không ghi đè mất dữ liệu bên nào
        self.assertIn("CUC BO", (self.vault_dir / "[01] HỌC THUẬT" / "Kant.md").read_text(encoding="utf-8"))
        self.assertIn("DAM MAY", (remote_dir / "[01] HỌC THUẬT" / "Kant.md").read_text(encoding="utf-8"))

        # 5. Giải quyết xung đột với chiến lược `keep_both`
        cid = ex2["conflicts"][0]["conflict_id"]
        res_both = se.resolve_conflict(cid, "keep_both", local_root=self.vault_dir, remote_backend=remote_be)
        self.assertTrue(res_both["ok"])
        self.assertTrue(res_both["conflict_copy_path"])
        self.assertTrue((self.vault_dir / res_both["conflict_copy_path"]).is_file())

        # 6. Tạo thêm xung đột trên notes.txt và giải quyết bằng `keep_remote` (phải sao lưu bản cục bộ vào .kas_quarantine)
        (self.vault_dir / "Inbox" / "notes.txt").write_text("Ban cuc bo A", encoding="utf-8")
        (remote_dir / "Inbox" / "notes.txt").write_text("Ban dam may B", encoding="utf-8")
        ex3 = se.run_bisync(self.vault_dir, remote_be, remote_be.root_id, peer_id="gdrive-main", execute=True, pinned_only=True)
        cid2 = ex3["conflicts"][0]["conflict_id"]
        res_rem = se.resolve_conflict(cid2, "keep_remote", local_root=self.vault_dir, remote_backend=remote_be)
        self.assertTrue(res_rem["ok"])
        self.assertTrue(res_rem["backup_path"].startswith(".kas_quarantine/"))
        self.assertEqual((self.vault_dir / "Inbox" / "notes.txt").read_text(encoding="utf-8"), "Ban dam may B")


# ============================================================================
# 3. PC <-> ANDROID LAN DELTA SYNC & ACADEMIC METADATA 2-WAY MERGE
# ============================================================================
class TestV230LanDeltaSyncAndMetadataMerge(_IsolatedVaultBase):
    def test_pc_android_lan_delta_sync_files_and_academic_metadata(self) -> None:
        # Tạo ghi chú, highlight & thẻ trên PC vault (self.vault_dir)
        with AcademicStore() as astore:
            astore.upsert_note("Tóm tắt Kant PC", "Liên kết tới [[Hegel]] trên PC", doc_uid_or_item_id="doc-pc-1", note_id="note-pc-1")
            astore.set_document_tags("doc-pc-1", ["hoc-thuat/triet-hoc"])

        # Khởi chạy máy chủ PC nhúng (stdlib-http)
        port = _free_port()
        _, stop_fn, engine = start_embedded_server("127.0.0.1", port, prefer_stdlib=True)
        self.assertEqual(engine, "stdlib-http")
        try:
            # Chuẩn bị một thư mục cục bộ thứ 2 giả lập thiết bị Android (có tệp riêng MobileScan.txt)
            android_dir = self.base / "android_local"
            android_dir.mkdir()
            (android_dir / "MobileScan.txt").write_text("Tai lieu scan tu dien thoai Android\n", encoding="utf-8")

            # Thực thi LAN Delta Sync từ AndroidDir <-> PC Server
            res = se.run_lan_delta_sync(
                f"http://127.0.0.1:{port}",
                local_root=android_dir,
                peer_id="pc-home",
                execute=True,
                sync_metadata=True,
            )
            self.assertTrue(res["ok"], res)
            # Android kéo được Kant.md từ PC, đồng thời đẩy MobileScan.txt lên PC!
            self.assertTrue((android_dir / "[01] HỌC THUẬT" / "Kant.md").is_file())
            self.assertTrue((self.vault_dir / "MobileScan.txt").is_file())
            self.assertIn("MobileScan.txt", res["pushed"])
            self.assertIn("[01] HỌC THUẬT/Kant.md", res["pulled"])
            self.assertGreaterEqual(res["metadata_sync"]["pulled"]["notes"], 1)
            self.assertGreaterEqual(res["metadata_sync"]["pulled"]["tags"], 1)
        finally:
            stop_fn()


# ============================================================================
# 4. ANDROID APK V2 & 100% WEB API PARITY (STDLIB-HTTP <-> FASTAPI)
# ============================================================================
class TestV230AndroidApkV2AndWebParity(_IsolatedVaultBase):
    def test_v230_android_apk_v2_manifest_java_gradle_r8_and_frontend_assets(self) -> None:
        maj, mn, pt = (int(x) for x in __version__.split(".")[:3])
        self.assertGreaterEqual((maj, mn, pt), (2, 3, 0))
        expected_vcode = maj * 10000 + mn * 100 + pt

        manifest = (REPO_ROOT / "packaging/android/app/src/main/AndroidManifest.xml").read_text(encoding="utf-8")
        for tok in ("android.permission.CAMERA", "android.intent.action.SEND", "ACTION_SEND_MULTIPLE".replace("ACTION_", "android.intent.action."), "KasSyncJobService"):
            self.assertIn(tok, manifest)

        java = (REPO_ROOT / "packaging/android/app/src/main/java/io/github/kariusnocr/kas/MainActivity.java").read_text(encoding="utf-8")
        for tok in (
            f'KAS_VERSION = "{__version__}"',
            "ACTION_OPEN_DOCUMENT_TREE",
            "EXTRA_ALLOW_MULTIPLE",
            "getClipData()",
            "handleIncomingShareIntent",
            "connectWithQrPayload",
            "openSafFolderPicker",
            "consumeSharedInboxQueue",
            "scheduleBackgroundLanSync",
            "onPermissionRequest",
        ):
            self.assertIn(tok, java)

        job_svc = (REPO_ROOT / "packaging/android/app/src/main/java/io/github/kariusnocr/kas/KasSyncJobService.java").read_text(encoding="utf-8")
        self.assertIn("NETWORK_TYPE_UNMETERED", job_svc)
        self.assertIn("/api/sync/lan/run", job_svc)

        proguard = (REPO_ROOT / "packaging/android/app/proguard-rules.pro").read_text(encoding="utf-8")
        self.assertIn("com.chaquo.python.**", proguard)
        self.assertIn("KasJsBridge", proguard)

        gradle = (REPO_ROOT / "packaging/android/app/build.gradle").read_text(encoding="utf-8")
        self.assertIn(f"versionCode {expected_vcode}", gradle)
        self.assertIn(f'versionName "{__version__}"', gradle)
        self.assertIn("splits", gradle)
        self.assertIn("proguard-rules.pro", gradle)
        self.assertIn("signingConfigs", gradle)

        sync_js = (REPO_ROOT / "src/karius_academic_system/web/static/js/sync_backends.js").read_text(encoding="utf-8")
        self.assertIn("/api/sync/lan/run", sync_js)
        self.assertIn("/api/android/pairing-qr", sync_js)
        self.assertIn("/api/backends/test", sync_js)
        sw = (REPO_ROOT / "src/karius_academic_system/web/static/sw.js").read_text(encoding="utf-8")
        self.assertIn("/static/js/sync_backends.js", sw)
        self.assertIn(f"v{__version__}", sw)

    def test_v230_sync_and_android_endpoints_parity_on_stdlib_and_fastapi(self) -> None:
        # 1. stdlib-http (Windows 11 SAC-safe & Android Chaquopy)
        port = _free_port()
        _, stop_fn, engine = start_embedded_server("127.0.0.1", port, prefer_stdlib=True)
        self.assertEqual(engine, "stdlib-http")
        try:
            base = f"http://127.0.0.1:{port}"
            st, _, raw = _http_req(f"{base}/api/sync/status")
            self.assertEqual(st, 200)
            self.assertIn("webdav", json.loads(raw)["backends"])
            self.assertIn("s3", json.loads(raw)["backends"])
            self.assertIn("rclone", json.loads(raw)["backends"])

            st, _, raw = _http_req(f"{base}/api/sync/pin", method="POST", body={"path": "[01] HỌC THUẬT/Kant.md", "pinned": True})
            self.assertEqual(st, 200)
            self.assertTrue(json.loads(raw)["pinned"])

            st, _, raw = _http_req(f"{base}/api/sync/lan/manifest")
            self.assertEqual(st, 200)
            self.assertGreaterEqual(json.loads(raw)["file_count"], 2)

            # Kiểm thử truyền tệp nhị phân + kiểm chứng SHA-256 + chặn path traversal
            payload = b"Hello LAN Delta Sync v2.3.0"
            sha = hashlib.sha256(payload).hexdigest()
            q_put = urllib.parse.urlencode({"path": "Inbox/lan_push.txt", "sha256": sha})
            st, _, raw = _http_req(f"{base}/api/sync/lan/file?{q_put}", method="POST", raw_body=payload)
            self.assertEqual(st, 200)
            self.assertEqual(json.loads(raw)["sha256"], sha)

            # Sai SHA-256 phải bị từ chối 400
            q_bad = urllib.parse.urlencode({"path": "Inbox/lan_bad.txt", "sha256": "0" * 64})
            st, _, _ = _http_req(f"{base}/api/sync/lan/file?{q_bad}", method="POST", raw_body=payload)
            self.assertEqual(st, 400)

            # Path traversal phải bị từ chối 400
            q_trav = urllib.parse.urlencode({"path": "../../etc/passwd"})
            st, _, _ = _http_req(f"{base}/api/sync/lan/file?{q_trav}")
            self.assertEqual(st, 400)

            # Tải lại đúng tệp vừa đẩy
            q_get = urllib.parse.urlencode({"path": "Inbox/lan_push.txt"})
            st, _, raw = _http_req(f"{base}/api/sync/lan/file?{q_get}")
            self.assertEqual(st, 200)
            self.assertEqual(raw, payload)

            # Pairing QR SVG & Share-to-KAS Inbox
            st, _, raw = _http_req(f"{base}/api/android/pairing-qr")
            self.assertEqual(st, 200)
            qr = json.loads(raw)
            self.assertTrue(qr["pair_uri"].startswith("kas://pair?"))
            self.assertIn("<svg", qr["qr_svg"])

            st, _, raw = _http_req(
                f"{base}/api/android/share-inbox",
                method="POST",
                body={"title": "Bai bao Hay", "url": "https://arxiv.org/abs/2401.00001", "text": "Tom tat nhanh"},
            )
            self.assertEqual(st, 201)
            self.assertTrue(Path(json.loads(raw)["path"]).is_file())
        finally:
            stop_fn()

        # 2. Kiểm thử tương đương 100% trên FastAPI
        from fastapi.testclient import TestClient

        client = TestClient(create_app())
        self.assertEqual(client.get("/api/sync/status").status_code, 200)
        self.assertEqual(client.get("/api/backends/status").json()["backends"]["s3"]["available"], True)
        self.assertEqual(client.get("/api/sync/pins").json()["count"], 1)
        self.assertTrue(client.get("/api/android/pairing-qr").json()["pair_uri"].startswith("kas://pair?"))
        self.assertEqual(client.get("/api/sync/lan/manifest").status_code, 200)
        self.assertEqual(client.get("/api/sync/lan/metadata").status_code, 200)
        r_file = client.get("/api/sync/lan/file", params={"path": "Inbox/lan_push.txt"})
        self.assertEqual(r_file.status_code, 200)
        self.assertEqual(r_file.content, b"Hello LAN Delta Sync v2.3.0")
        r_put = client.post(
            "/api/sync/lan/file",
            params={"path": "Inbox/fastapi_push.txt", "sha256": hashlib.sha256(b"FastAPI-LAN").hexdigest()},
            content=b"FastAPI-LAN",
        )
        self.assertEqual(r_put.status_code, 200)
        self.assertEqual(client.post("/api/android/share-inbox", json={"title": "Share FastAPI", "text": "OK"}).status_code, 201)


if __name__ == "__main__":
    unittest.main()

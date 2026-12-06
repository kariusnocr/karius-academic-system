"""Bảng tuyến API Đồng bộ 2 Chiều, Đa Kho Đám mây & Android APK v2 (KAS v2.3.0).

Dùng chung 100% giữa `stdlib-http` (Windows 11 SAC-safe / Android Chaquopy) và FastAPI.
"""

from __future__ import annotations

import hashlib
import mimetypes
import urllib.parse
from pathlib import Path
from typing import Any, Callable, Dict, List, Tuple

from karius_academic_system import core as sc
from karius_academic_system.core.accounts import get_or_create_lan_pairing_pin
from karius_academic_system.core.cloud_backends import (
    RcloneBackend,
    S3Backend,
    WebDAVBackend,
    test_cloud_backend_connection,
)
from karius_academic_system.core.drive_factory import detect_drive_backends
from karius_academic_system.core.qrcode_svg import render_qr_svg
from karius_academic_system.ops import sync_engine as se
from karius_academic_system.web import android_bridge


def _active_local_root() -> Path:
    root = se._active_local_root()
    if root is None:
        raise ValueError("Chưa cấu hình kho cục bộ đang hoạt động.")
    return root


# -- Sync overview, peers, Offline Pinning & Conflicts -----------------------
def _h_sync_status(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    return 200, se.sync_overview()


def _h_sync_peers_list(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    with se.SyncStore() as store:
        return 200, {"ok": True, "peers": store.list_peers()}


def _h_sync_peers_upsert(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    peer_id = str(body.get("peer_id") or "").strip()
    peer_name = str(body.get("peer_name") or peer_id).strip()
    peer_kind = str(body.get("peer_kind") or "lan_pc").strip()
    endpoint = str(body.get("endpoint_url") or "").strip()
    device_id = str(body.get("device_id") or "").strip()
    meta = body.get("meta") if isinstance(body.get("meta"), dict) else {}
    with se.SyncStore() as store:
        peer = store.upsert_peer(
            peer_id,
            peer_name=peer_name,
            peer_kind=peer_kind,
            endpoint_url=endpoint,
            device_id=device_id,
            meta=meta,
        )
    return 200, {"ok": True, "peer": peer}


def _h_sync_pins_list(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    peer_id = query.get("peer_id") or None
    with se.SyncStore() as store:
        pins = store.list_pinned(peer_id)
    return 200, {"ok": True, "pins": pins, "count": len(pins)}


def _h_sync_pin_set(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    rel = str(body.get("path") or body.get("rel_path") or "").strip()
    if not rel:
        return 400, {"ok": False, "detail": "Thiếu đường dẫn `path` cần ghim ngoại tuyến."}
    pinned = bool(body.get("pinned", True))
    peer_id = str(body.get("peer_id") or "default").strip() or "default"
    doc_uid = str(body.get("doc_uid") or "").strip()
    try:
        with se.SyncStore() as store:
            res = store.set_offline_pin(rel, pinned=pinned, peer_id=peer_id, doc_uid=doc_uid)
        return 200, res
    except ValueError as exc:
        return 400, {"ok": False, "detail": str(exc)}


def _h_sync_conflicts_list(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    status = str(query.get("status") or "open").strip()
    peer_id = query.get("peer_id") or None
    with se.SyncStore() as store:
        items = store.list_conflicts(status=status, peer_id=peer_id)
    return 200, {"ok": True, "conflicts": items, "count": len(items)}


def _h_sync_conflict_resolve(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    cid = str(body.get("conflict_id") or "").strip()
    strategy = str(body.get("strategy") or "").strip()
    if not cid or not strategy:
        return 400, {"ok": False, "detail": "Cần `conflict_id` và `strategy` (`keep_local` | `keep_remote` | `keep_both`)."}
    remote_backend = None
    remote_root_id = ""
    remote_kind = str(body.get("remote_kind") or "").strip().lower()
    remote_root = str(body.get("remote_root") or "").strip()
    if remote_kind and remote_root:
        try:
            remote_backend, remote_root_id = _build_remote_backend(remote_kind, remote_root, body)
        except Exception as exc:
            return 400, {"ok": False, "detail": str(exc)}
    res = se.resolve_conflict(
        cid,
        strategy,
        remote_backend=remote_backend,
        remote_root_id=remote_root_id,
    )
    return (200 if res.get("ok") else 400), res


def _build_remote_backend(kind: str, root: str, opts: Dict[str, Any]) -> Tuple[Any, str]:
    k = kind.lower()
    be: Any
    if k == "webdav":
        be = WebDAVBackend(
            root,
            username=str(opts.get("username") or ""),
            password=str(opts.get("password") or ""),
            bearer_token=str(opts.get("bearer_token") or ""),
        )
        return be, be.root_id
    if k in {"s3", "r2", "minio"}:
        be = S3Backend(
            root,
            endpoint_url=str(opts.get("endpoint_url") or ""),
            access_key=str(opts.get("access_key") or ""),
            secret_key=str(opts.get("secret_key") or ""),
            region=str(opts.get("region") or ""),
        )
        return be, be.root_id
    if k == "rclone":
        be = RcloneBackend(root)
        return be, be.root_id
    if k in {"gdrive", "api", "cli"}:
        be = sc.create_backend(backend=None if k == "gdrive" else k)
        return be, root or sc.ROOT_ID
    raise ValueError(f"Loại kho từ xa không hỗ trợ: `{kind}`")


def _h_sync_bisync(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    remote_kind = str(body.get("remote_kind") or "gdrive").strip().lower()
    remote_root = str(body.get("remote_root") or sc.ROOT_ID).strip()
    peer_id = str(body.get("peer_id") or f"{remote_kind}-bisync").strip()
    execute = bool(body.get("execute", False))
    pinned_only = bool(body.get("pinned_only", False))
    try:
        local_root = Path(str(body["local_root"])).expanduser().resolve() if body.get("local_root") else _active_local_root()
        remote_backend, remote_root_id = _build_remote_backend(remote_kind, remote_root, body)
        res = se.run_bisync(
            local_root,
            remote_backend,
            remote_root_id,
            peer_id=peer_id,
            peer_name=str(body.get("peer_name") or peer_id),
            execute=execute,
            pinned_only=pinned_only,
        )
        return (200 if res.get("ok") else 400), res
    except Exception as exc:
        return 400, {"ok": False, "detail": str(exc)}


# -- PC <-> Android LAN Delta Sync -------------------------------------------
def _h_lan_manifest(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    peer_id = str(query.get("peer_id") or "lan-default").strip()
    res = se.build_lan_manifest(peer_id=peer_id)
    return (200 if res.get("ok") else 400), res


def _h_lan_diff(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    raw_files = body.get("files")
    remote_files_raw: Dict[str, Any] = raw_files if isinstance(raw_files, dict) else {}
    peer_id = str(body.get("peer_id") or "lan-peer").strip()
    pinned_only = bool(body.get("pinned_only", False))
    local_res = se.build_lan_manifest(peer_id=peer_id)
    if not local_res.get("ok"):
        return 400, local_res
    remote_files: Dict[str, Dict[str, Any]] = {}
    for rp, info in remote_files_raw.items():
        if isinstance(info, dict):
            remote_files[rp] = {**info, "id": rp, "hash": str(info.get("sha256") or info.get("md5") or "")}
    with se.SyncStore() as store:
        states = store.get_states(peer_id)
        pins = {p["rel_path"] for p in store.list_pinned(peer_id)} | {p["rel_path"] for p in store.list_pinned("default")}
    plan = se.compute_3way_plan(local_res["files"], remote_files, states, pinned_only=pinned_only, pinned_paths=pins)
    return 200, {"ok": True, "peer_id": peer_id, "plan_counts": {k: len(v) for k, v in plan.items()}, "plan": plan}


def _h_lan_metadata_get(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    return 200, {"ok": True, **se.export_metadata_bundle()}


def _h_lan_metadata_post(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    if not isinstance(body, dict):
        return 400, {"ok": False, "detail": "Payload siêu dữ liệu không hợp lệ."}
    return 200, se.merge_metadata_bundle(body)


def _h_oplog_status(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    peer_id = str(query.get("peer_id") or "").strip()
    device_id = str(query.get("device_id") or "kas-local").strip() or "kas-local"
    return 200, se.hlc_oplog_status(peer_id=peer_id, device_id=device_id)


def _h_oplog_delta_get(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    peer_id = str(query.get("peer_id") or "").strip()
    device_id = str(query.get("device_id") or "kas-local").strip() or "kas-local"
    raw_lim = query.get("limit") or "5000"
    try:
        limit = max(1, min(10000, int(raw_lim)))
    except ValueError:
        limit = 5000
    return 200, se.export_hlc_oplog_delta(peer_id=peer_id, device_id=device_id, limit=limit)


def _h_oplog_append_post(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    if not isinstance(body, dict):
        return 400, {"ok": False, "detail": "Payload thao tác HLC không hợp lệ."}
    entity_type = str(body.get("entity_type") or "").strip()
    entity_id = str(body.get("entity_id") or "").strip()
    if not entity_type or not entity_id:
        return 400, {"ok": False, "detail": "Cần cung cấp `entity_type` và `entity_id`."}
    raw_payload = body.get("payload")
    payload = raw_payload if isinstance(raw_payload, dict) else {}
    device_id = str(body.get("device_id") or "kas-local").strip() or "kas-local"
    merge_strategy = str(body.get("merge_strategy") or "lww_register").strip() or "lww_register"
    is_deleted = bool(body.get("is_deleted", False))
    try:
        res = se.append_hlc_oplog_op(
            entity_type,
            entity_id,
            payload,
            merge_strategy=merge_strategy,
            is_deleted=is_deleted,
            device_id=device_id,
        )
        return 200, res
    except ValueError as exc:
        return 400, {"ok": False, "detail": str(exc)}


def _h_oplog_apply_post(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    if not isinstance(body, dict) or not isinstance(body.get("ops"), list):
        return 400, {"ok": False, "detail": "Payload áp dụng delta HLC phải có danh sách `ops`."}
    peer_id = str(body.get("peer_id") or query.get("peer_id") or "").strip()
    device_id = str(body.get("device_id") or "kas-local").strip() or "kas-local"
    return 200, se.apply_hlc_oplog_delta(body, peer_id=peer_id, device_id=device_id)


def _h_oplog_compact_post(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    b = body if isinstance(body, dict) else {}
    raw_days = b.get("keep_tombstone_days", 90)
    try:
        keep_days = max(1, int(raw_days))
    except (TypeError, ValueError):
        keep_days = 90
    device_id = str(b.get("device_id") or "kas-local").strip() or "kas-local"
    return 200, se.compact_hlc_oplog(keep_tombstone_days=keep_days, device_id=device_id)


def _h_lan_run(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    remote_url = str(body.get("remote_url") or "").strip()
    if not remote_url:
        return 400, {"ok": False, "detail": "Thiếu địa chỉ `remote_url` của máy chủ KAS ngang hàng."}
    res = se.run_lan_delta_sync(
        remote_url,
        lan_token=str(body.get("lan_token") or ""),
        peer_id=str(body.get("peer_id") or "lan-peer").strip() or "lan-peer",
        execute=bool(body.get("execute", False)),
        pinned_only=bool(body.get("pinned_only", False)),
        sync_metadata=bool(body.get("sync_metadata", True)),
    )
    return (200 if res.get("ok") else 400), res


def handle_lan_file_get(query: Dict[str, str]) -> Tuple[int, bytes, str]:
    """Gửi nội dung tệp nhị phân phục vụ LAN Delta Sync (chặn path traversal tuyệt đối)."""
    rel = str(query.get("path") or "").strip()
    if not rel:
        return 400, b"Missing path", "text/plain; charset=utf-8"
    try:
        root = _active_local_root()
        target = se._resolve_under_root(root, rel)
    except ValueError as exc:
        return 400, str(exc).encode("utf-8"), "text/plain; charset=utf-8"
    if not target.is_file():
        return 404, b"Not found", "text/plain; charset=utf-8"
    mt, _ = mimetypes.guess_type(target.name)
    return 200, target.read_bytes(), mt or "application/octet-stream"


def handle_lan_file_put(query: Dict[str, str], raw_bytes: bytes) -> Tuple[int, Dict[str, Any]]:
    """Nhận tệp nhị phân từ thiết bị LAN ngang hàng (kiểm chứng SHA-256 + sao lưu an toàn nếu ghi đè)."""
    rel = str(query.get("path") or "").strip()
    expected_sha = str(query.get("sha256") or "").strip().lower()
    if not rel:
        return 400, {"ok": False, "detail": "Thiếu đường dẫn `path`."}
    try:
        root = _active_local_root()
        target = se._resolve_under_root(root, rel)
    except ValueError as exc:
        return 400, {"ok": False, "detail": str(exc)}
    actual_sha = hashlib.sha256(raw_bytes).hexdigest()
    if expected_sha and actual_sha != expected_sha:
        return 400, {"ok": False, "detail": f"Chữ ký SHA-256 không khớp ({actual_sha[:12]} != {expected_sha[:12]})."}
    if target.is_file():
        se._quarantine_backup(root, target, reason="lan_sync_incoming")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(raw_bytes)
    return 200, {"ok": True, "path": se._safe_rel(rel), "sha256": actual_sha, "size": len(raw_bytes)}


# -- Android Pairing QR & Share-to-KAS Inbox ---------------------------------
def _h_android_pairing_qr(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    rotate = str(query.get("rotate") or "").lower() in {"1", "true", "yes"}
    pin_info = get_or_create_lan_pairing_pin(force_new=rotate)
    _, eff_port = android_bridge.get_active_server_binding()
    port = eff_port or 8765
    lan_ips = android_bridge.discover_lan_ipv4()
    primary_url = str(query.get("url") or "").strip() or (f"http://{lan_ips[0]}:{port}" if lan_ips else f"http://127.0.0.1:{port}")
    pair_uri = f"kas://pair?{urllib.parse.urlencode({'url': primary_url, 'pin': pin_info['pin']})}"
    svg = render_qr_svg(pair_uri, border=2, size_px=200)
    return 200, {
        "ok": True,
        "pair_uri": pair_uri,
        "primary_url": primary_url,
        "lan_urls": [f"http://{ip}:{port}" for ip in lan_ips],
        "pin": pin_info["pin"],
        "ttl_seconds": pin_info.get("ttl_seconds", 300),
        "qr_svg": svg,
    }


def _h_android_share_inbox(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    """Lưu nội dung text / URL được chia sẻ từ ứng dụng Android khác (Share-to-KAS) vào hộp thư đến `Inbox/`."""
    text = str(body.get("text") or "").strip()
    url = str(body.get("url") or "").strip()
    title = str(body.get("title") or "Chia se Android").strip()
    if not text and not url:
        return 400, {"ok": False, "detail": "Thiếu nội dung `text` hoặc `url` được chia sẻ."}
    try:
        root = _active_local_root()
        inbox_dir = root / "Inbox"
    except ValueError:
        inbox_dir = sc.data_dir() / "inbox"
    inbox_dir.mkdir(parents=True, exist_ok=True)
    safe_title = "".join(ch if (ch.isalnum() or ch in " -_") else "_" for ch in title)[:48].strip() or "Share"
    fname = f"Share_{sc.now_stamp()}_{safe_title}.md"
    out = inbox_dir / fname
    lines = [
        "---",
        f'title: "{title.replace(chr(34), chr(39))}"',
        "source: android_share_intent",
        f'shared_at: "{sc.now_utc_iso()}"',
        "---",
        "",
        f"# {title}",
        "",
    ]
    if url:
        lines.append(f"- Liên kết: {url}")
    if text:
        lines.append("")
        lines.append(text)
    out.write_text("\n".join(lines).strip() + "\n", encoding="utf-8")
    return 201, {"ok": True, "filename": fname, "path": str(out)}


# -- Cloud Storage Backends Status & Test ------------------------------------
def _h_backends_status(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    return 200, {"ok": True, "backends": detect_drive_backends()}


def _h_backends_test(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    kind = str(body.get("kind") or "").strip().lower()
    root = str(body.get("root") or "").strip()
    if not kind or not root:
        return 400, {"ok": False, "detail": "Cần cung cấp `kind` (`webdav` | `s3` | `rclone`) và `root`."}
    opts: Dict[str, Any] = {}
    for k in ("username", "password", "bearer_token", "endpoint_url", "access_key", "secret_key", "region"):
        if body.get(k):
            opts[k] = str(body[k])
    res = test_cloud_backend_connection(kind, root, **opts)
    return (200 if res.get("ok") else 400), res


def build_sync_routes(route_cls: Callable[..., Any]) -> List[Any]:
    """Tạo danh sách tuyến Đồng bộ 2 chiều, HLC/CRDT Oplog (Schema v9), Đa kho Đám mây & Android APK v2."""
    return [
        route_cls("GET", "/api/sync/status", _h_sync_status, summary="Tổng quan đồng bộ 2 chiều, thiết bị, ghim ngoại tuyến & xung đột"),
        route_cls("GET", "/api/sync/peers", _h_sync_peers_list, summary="Danh sách thiết bị / kho đồng bộ ngang hàng"),
        route_cls("POST", "/api/sync/peers", _h_sync_peers_upsert, summary="Đăng ký hoặc cập nhật peer đồng bộ"),
        route_cls("GET", "/api/sync/pins", _h_sync_pins_list, summary="Danh sách tệp/thư mục đã ghim ngoại tuyến"),
        route_cls("POST", "/api/sync/pin", _h_sync_pin_set, summary="Bật/tắt ghim ngoại tuyến (Offline Pinning)"),
        route_cls("GET", "/api/sync/conflicts", _h_sync_conflicts_list, summary="Danh sách xung đột đồng bộ 2 chiều"),
        route_cls("POST", "/api/sync/conflicts/resolve", _h_sync_conflict_resolve, summary="Giải quyết xung đột (keep_local/keep_remote/keep_both)"),
        route_cls("POST", "/api/sync/bisync", _h_sync_bisync, summary="Đồng bộ 2 chiều Local ↔ Cloud (Drive/WebDAV/S3/rclone)"),
        route_cls("GET", "/api/sync/lan/manifest", _h_lan_manifest, summary="Xuất manifest delta SHA-256 cho đồng bộ LAN"),
        route_cls("POST", "/api/sync/lan/diff", _h_lan_diff, summary="So sánh delta 3 chiều giữa 2 manifest LAN"),
        route_cls("GET", "/api/sync/lan/metadata", _h_lan_metadata_get, summary="Xuất gói siêu dữ liệu học thuật (highlights/notes/tags/citations)"),
        route_cls("POST", "/api/sync/lan/metadata", _h_lan_metadata_post, summary="Hợp nhất 2 chiều gói siêu dữ liệu học thuật qua LAN"),
        route_cls("GET", "/api/sync/oplog/status", _h_oplog_status, summary="Trạng thái đồng hồ HLC, nhật ký thao tác CRDT & mốc đồng bộ ngang hàng"),
        route_cls("GET", "/api/sync/oplog/delta", _h_oplog_delta_get, summary="Xuất lô delta thao tác HLC/CRDT mới hơn watermark của peer"),
        route_cls("POST", "/api/sync/oplog/append", _h_oplog_append_post, summary="Ghi một thao tác cục bộ gắn nhãn HLC vào sync_oplog"),
        route_cls("POST", "/api/sync/oplog/apply", _h_oplog_apply_post, summary="Áp dụng giao hoán–lũy đẳng lô thao tác HLC/CRDT từ thiết bị ngang hàng"),
        route_cls("POST", "/api/sync/oplog/compact", _h_oplog_compact_post, summary="Nén an toàn các bản ghi LWW cũ trong sync_oplog"),
        route_cls("GET", "/api/sync/lan/file", None, stream="lan_file_get", summary="Tải tệp nhị phân delta qua LAN"),
        route_cls("POST", "/api/sync/lan/file", None, stream="lan_file_put", summary="Gửi tệp nhị phân delta qua LAN kèm kiểm chứng SHA-256"),
        route_cls("POST", "/api/sync/lan/run", _h_lan_run, summary="Chạy đồng bộ 2 chiều PC ↔ Android LAN Delta Sync"),
        route_cls("GET", "/api/android/pairing-qr", _h_android_pairing_qr, summary="Sinh mã QR SVG ghép nối PC ↔ Android kèm PIN 6 số"),
        route_cls("POST", "/api/android/share-inbox", _h_android_share_inbox, summary="Nhận nội dung Share-to-KAS từ Android vào Inbox"),
        route_cls("GET", "/api/backends/status", _h_backends_status, summary="Trạng thái đa kho đám mây (Local/Drive/WebDAV/S3/rclone)"),
        route_cls("POST", "/api/backends/test", _h_backends_test, summary="Kiểm thử kết nối WebDAV / S3 / R2 / MinIO / rclone"),
    ]

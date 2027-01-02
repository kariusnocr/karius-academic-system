"""Các trình điều khiển lưu trữ Đám mây mở rộng (`WebDAV/Nextcloud`, `S3/Cloudflare R2/MinIO`, `rclone`).

Facade tổng hợp tái xuất 100% API công khai và nội bộ từ `_common.py`, `_webdav_backend.py`,
`_s3_backend.py`, và `_rclone_backend.py` (giữ mỗi tệp <= 520 LOC & CC <= 12).
"""

from __future__ import annotations

from typing import Any, Dict

from kas_plugin_cloud_backends._common import (
    _DAV_NS,
    _S3_NS_DEFAULT,
    RCLONE_ID_PREFIX,
    S3_ID_PREFIX,
    WEBDAV_ID_PREFIX,
    _find_child_local,
    _guess_mime,
    _http_date_to_iso,
    _iter_local,
    _sanitize_rel_path,
    _tag_local,
)
from kas_plugin_cloud_backends._rclone_backend import (
    RcloneBackend,
    find_rclone_bin,
    is_rclone_available,
    list_rclone_remotes,
)
from kas_plugin_cloud_backends._s3_backend import (
    S3Backend,
    _hmac_sha256,
    parse_s3_uri,
    sign_s3_v4_headers,
)
from kas_plugin_cloud_backends._webdav_backend import WebDAVBackend


def test_cloud_backend_connection(kind: str, root: str, **kwargs: Any) -> Dict[str, Any]:
    """Kiểm tra kết nối trực tiếp tới WebDAV / S3 / R2 / MinIO / rclone và trả về số mục ở thư mục gốc."""
    k = (kind or "").strip().lower()
    try:
        if k == "webdav":
            be: Any = WebDAVBackend(root, **kwargs)
        elif k in {"s3", "r2", "minio"}:
            be = S3Backend(root, **kwargs)
        elif k == "rclone":
            be = RcloneBackend(root, **kwargs)
        else:
            return {"ok": False, "error": f"Loại kho đám mây không hỗ trợ: `{kind}`"}
        items = be.ls(be.root_id)
        return {"ok": True, "backend": k, "root": root, "sample_count": len(items), "sample": items[:10]}
    except Exception as exc:
        return {"ok": False, "backend": k, "root": root, "error": str(exc)}


__all__ = [
    "RCLONE_ID_PREFIX",
    "RcloneBackend",
    "S3Backend",
    "S3_ID_PREFIX",
    "WEBDAV_ID_PREFIX",
    "WebDAVBackend",
    "_DAV_NS",
    "_S3_NS_DEFAULT",
    "_find_child_local",
    "_guess_mime",
    "_hmac_sha256",
    "_http_date_to_iso",
    "_iter_local",
    "_sanitize_rel_path",
    "_tag_local",
    "find_rclone_bin",
    "is_rclone_available",
    "list_rclone_remotes",
    "parse_s3_uri",
    "sign_s3_v4_headers",
    "test_cloud_backend_connection",
]

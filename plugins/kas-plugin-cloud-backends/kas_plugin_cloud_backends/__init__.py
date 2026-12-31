"""KAS Optional Plugin: Extended Cloud Backends (WebDAV/Nextcloud, S3/R2/MinIO, rclone)."""

from __future__ import annotations

from kas_plugin_cloud_backends.cloud_backends import (
    RCLONE_ID_PREFIX,
    S3_ID_PREFIX,
    WEBDAV_ID_PREFIX,
    RcloneBackend,
    S3Backend,
    WebDAVBackend,
    find_rclone_bin,
    is_rclone_available,
    list_rclone_remotes,
    parse_s3_uri,
    sign_s3_v4_headers,
    test_cloud_backend_connection,
)
from kas_plugin_cloud_backends.plugin import CloudBackendsPlugin, create_plugin

__version__ = "1.3.0"

__all__ = [
    "CloudBackendsPlugin",
    "RCLONE_ID_PREFIX",
    "RcloneBackend",
    "S3Backend",
    "S3_ID_PREFIX",
    "WEBDAV_ID_PREFIX",
    "WebDAVBackend",
    "__version__",
    "create_plugin",
    "find_rclone_bin",
    "is_rclone_available",
    "list_rclone_remotes",
    "parse_s3_uri",
    "sign_s3_v4_headers",
    "test_cloud_backend_connection",
]

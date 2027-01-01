"""Entry point plugin `kas-cloud-backends` cho Karius Academic System (KAS)."""

from __future__ import annotations

from typing import Any, Callable, Dict

from karius_academic_system.core.plugins import KasPlugin
from kas_plugin_cloud_backends.cloud_backends import (
    RcloneBackend,
    S3Backend,
    WebDAVBackend,
)


class CloudBackendsPlugin(KasPlugin):
    """Plugin cung cấp trình điều khiển lưu trữ đám mây mở rộng: WebDAV, S3, Cloudflare R2 và rclone."""

    name: str = "kas-cloud-backends"
    version: str = "2.0.0"
    description: str = (
        "Extended pure-Python cloud storage backends (WebDAV/Nextcloud RFC 4918, "
        "S3/Cloudflare R2/MinIO SigV4, rclone adapter) for Karius Academic System."
    )
    author: str = "kariusnocr"

    def register_backends(self) -> Dict[str, Callable[..., Any]]:
        return {
            "webdav": WebDAVBackend,
            "s3": S3Backend,
            "r2": S3Backend,
            "rclone": RcloneBackend,
        }


def create_plugin() -> CloudBackendsPlugin:
    return CloudBackendsPlugin()

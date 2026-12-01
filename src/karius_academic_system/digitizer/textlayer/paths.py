"""Đường dẫn làm việc cho pipeline số hóa PDF có lớp chữ (text-layer)."""

from __future__ import annotations

import os
from pathlib import Path

DEFAULT_PROFILE = "default"


def work_dir() -> Path:
    """Thư mục làm việc (JSON IR, .docx, QA). Đặt bằng biến môi trường KAS_TEXTLAYER_WORK_DIR."""
    env = os.environ.get("KAS_TEXTLAYER_WORK_DIR")
    base = Path(env).expanduser() if env else Path.home() / ".local" / "share" / "kas" / "textlayer"
    return base


def profile_dir(name: str = DEFAULT_PROFILE) -> Path:
    """Hồ sơ tài liệu (manifest.json, multilingual_fixes.json, page_specials.json, assets/) nằm NGOÀI mã nguồn:
    <KAS_TEXTLAYER_WORK_DIR>/profiles/<name>/ — mỗi dự án tự cung cấp hồ sơ riêng."""
    return work_dir() / "profiles" / name


def manifest_path(name: str = DEFAULT_PROFILE) -> Path:
    return profile_dir(name) / "manifest.json"


def units_dir() -> Path:
    return work_dir() / "units"


def output_dir() -> Path:
    return work_dir() / "output"


def preview_dir(name: str) -> Path:
    return work_dir() / "qa_previews" / name


def resolve_source_pdf(manifest: dict) -> Path:
    """Tìm PDF nguồn: đường dẫn tuyệt đối trong manifest nếu tồn tại, ngược lại <work>/source/<tên file>."""
    raw = Path(manifest["source_pdf"])
    if raw.exists():
        return raw
    return work_dir() / "source" / raw.name

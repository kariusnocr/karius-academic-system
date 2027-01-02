"""Shared helpers & constants for KAS Cloud Storage Backends (WebDAV, S3/R2/MinIO, rclone)."""

from __future__ import annotations

import datetime as _dt
import mimetypes
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
from typing import Dict, List, Optional

from karius_academic_system.core.config import FOLDER_MIME
from karius_academic_system.core.drive_base import DriveError

WEBDAV_ID_PREFIX = "dav:"
S3_ID_PREFIX = "s3:"
RCLONE_ID_PREFIX = "rclone:"

_DAV_NS = "DAV:"
_S3_NS_DEFAULT = "http://s3.amazonaws.com/doc/2006-03-01/"


def _sanitize_rel_path(raw: str, prefix: str = "") -> str:
    """Chuẩn hóa đường dẫn tương đối trong kho đám mây và chặn tuyệt đối path traversal (`..`)."""
    s = (raw or "").strip()
    if prefix and s.startswith(prefix):
        s = s[len(prefix) :]
    s = s.replace("\\", "/").strip("/")
    if not s or s == ".":
        return ""
    parts: List[str] = []
    for seg in s.split("/"):
        if not seg or seg == ".":
            continue
        if seg == ".." or "\x00" in seg:
            raise DriveError(f"Đường dẫn đám mây không hợp lệ (chặn path traversal): `{raw}`")
        parts.append(seg)
    return "/".join(parts)


def _guess_mime(name: str, is_dir: bool = False) -> str:
    if is_dir:
        return FOLDER_MIME
    mt, _ = mimetypes.guess_type(name)
    return mt or "application/octet-stream"


def _http_date_to_iso(raw: str) -> str:
    text = (raw or "").strip()
    if not text:
        return ""
    if "T" in text and (text.endswith("Z") or "+" in text):
        return text
    try:
        dt = parsedate_to_datetime(text)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=_dt.UTC)
        return dt.astimezone(_dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    except Exception:
        return text


def _tag_local(tag: str) -> str:
    if "}" in tag:
        return tag.rsplit("}", 1)[1]
    return tag


def _find_child_local(elem: ET.Element, name: str) -> Optional[ET.Element]:
    target = name.lower()
    for ch in elem:
        if _tag_local(ch.tag).lower() == target:
            return ch
    return None


def _iter_local(elem: ET.Element, name: str) -> List[ET.Element]:
    target = name.lower()
    return [el for el in elem.iter() if _tag_local(el.tag).lower() == target]


def _matches_search_filter(
    item: Dict[str, object],
    *,
    name_exact: Optional[str] = None,
    name_contains: Optional[str] = None,
    file_type: Optional[str] = None,
    modified_after: Optional[str] = None,
    modified_before: Optional[str] = None,
) -> bool:
    nm = str(item.get("name", ""))
    is_dir = item.get("mimeType") == FOLDER_MIME
    if name_exact and nm != name_exact:
        return False
    if name_contains and name_contains.lower() not in nm.lower():
        return False
    if file_type == "folder" and not is_dir:
        return False
    if file_type == "file" and is_dir:
        return False
    mt = str(item.get("modifiedTime", ""))
    if modified_after and mt and mt < modified_after:
        return False
    return not (modified_before and mt and mt > modified_before)


__all__ = [
    "RCLONE_ID_PREFIX",
    "S3_ID_PREFIX",
    "WEBDAV_ID_PREFIX",
    "_DAV_NS",
    "_S3_NS_DEFAULT",
    "_find_child_local",
    "_guess_mime",
    "_http_date_to_iso",
    "_iter_local",
    "_matches_search_filter",
    "_sanitize_rel_path",
    "_tag_local",
]

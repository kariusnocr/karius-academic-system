"""Immutable domain constants for Karius Academic System (L1, stdlib only)."""

from __future__ import annotations

from types import MappingProxyType
from typing import FrozenSet, Mapping, Tuple

FOLDER_MIME: str = "application/vnd.google-apps.folder"
SHORTCUT_MIME: str = "application/vnd.google-apps.shortcut"
SHEET_MIME: str = "application/vnd.google-apps.spreadsheet"

GOOGLE_NATIVE_MIMES: FrozenSet[str] = frozenset(
    {
        "application/vnd.google-apps.document",
        SHEET_MIME,
        "application/vnd.google-apps.presentation",
        "application/vnd.google-apps.form",
        "application/vnd.google-apps.drawing",
        "application/vnd.google-apps.jam",
        "application/vnd.google-apps.site",
        "application/vnd.google-apps.map",
        "application/vnd.google-apps.colaboratory",
        SHORTCUT_MIME,
    }
)

TONG_QUAN_FOLDER: str = "[00] TỔNG QUAN"
DANH_SACH_FOLDER: str = "[01] DANH SÁCH"
QUARANTINE_FOLDER: str = "[07] KIỂM TRA"
KIEM_TRA_FOLDER: str = "[07] KIỂM TRA"
QUARANTINE_MARKERS: Tuple[str, ...] = ("[07] KIỂM TRA", "[99] KIỂM TRA")

SEVERITY_ORDER: Mapping[str, int] = MappingProxyType({"LỖI": 0, "CẢNH BÁO": 1, "GỢI Ý": 2})

__all__ = [
    "DANH_SACH_FOLDER",
    "FOLDER_MIME",
    "GOOGLE_NATIVE_MIMES",
    "KIEM_TRA_FOLDER",
    "QUARANTINE_FOLDER",
    "QUARANTINE_MARKERS",
    "SEVERITY_ORDER",
    "SHEET_MIME",
    "SHORTCUT_MIME",
    "TONG_QUAN_FOLDER",
]

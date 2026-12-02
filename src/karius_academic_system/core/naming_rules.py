"""Bộ máy thiết lập & tùy chỉnh quy tắc đặt tên chuẩn quốc tế theo kho hoặc toàn cục cho Karius Academic System (KAS V8)."""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from karius_academic_system.core import config as _cfg
from karius_academic_system.core.utils import nfc, strip_accents

_DEFAULT_FORBIDDEN_CHARS = '<>:"/\\|?*'
_DEFAULT_IGNORED_FOLDERS = [
    ".git",
    ".obsidian",
    "__pycache__",
    "node_modules",
    ".venv",
    "venv",
    "MACOSX",
    "__MACOSX",
]

# Tên thiết bị dành riêng của Windows NTFS/FAT (cấm dùng làm tên tệp hoặc phần thân trước dấu chấm)
WINDOWS_RESERVED_NAMES = frozenset(
    {
        "CON",
        "PRN",
        "AUX",
        "NUL",
        *(f"COM{i}" for i in range(1, 10)),
        *(f"LPT{i}" for i in range(1, 10)),
    }
)

# Ký tự điều khiển ASCII (0x00–0x1F, 0x7F) và ký tự vô hình Unicode gây lỗi đồng bộ/tìm kiếm
_RE_CONTROL_OR_ZW = re.compile(r"[\x00-\x1f\x7f\u200b-\u200f\u202a-\u202e\ufeff]")
_RE_POSIX_SAFE = re.compile(r"^[A-Za-z0-9._-]+$")

FOLDER_INDEX_STYLES: Dict[str, Dict[str, str]] = {
    "bracket_2": {"label": "[01] Ngoặc vuông 2 chữ số (KAS V6/V8)", "example": "[01] HỌC THUẬT"},
    "bracket_3": {"label": "[001] Ngoặc vuông 3 chữ số", "example": "[001] HỌC THUẬT"},
    "dot_2": {"label": "01. Số + dấu chấm", "example": "01. HỌC THUẬT"},
    "dash_2": {"label": "01 - Số + gạch ngang", "example": "01 - HỌC THUẬT"},
    "johnny_decimal": {"label": "11.01 Hệ phân loại Johnny.Decimal", "example": "11.01 Triết Học"},
    "iso_code": {"label": "ACA-01 Mã danh mục ISO/Archival", "example": "ACA-01 HOC_THUAT"},
    "none": {"label": "Không dùng tiền tố số", "example": "Học Thuật"},
}

FOLDER_CASE_OPTIONS = ("upper", "title", "lower", "snake", "kebab", "preserve")
FILE_CASE_OPTIONS = ("title", "sentence", "lower", "upper", "snake", "kebab", "preserve")
DATE_FORMAT_OPTIONS = ("none", "iso_8601", "iso_compact", "vn_dmy")
VERSION_STYLE_OPTIONS = ("none", "semver", "rev")

_INDEX_PATTERNS: Dict[str, re.Pattern[str]] = {
    "bracket_2": re.compile(r"^\[(\d{2,3})\] (\S.*\S|\S)$"),
    "bracket_3": re.compile(r"^\[(\d{3})\] (\S.*\S|\S)$"),
    "dot_2": re.compile(r"^(\d{2,3})\. (\S.*\S|\S)$"),
    "dash_2": re.compile(r"^(\d{2,3}) - (\S.*\S|\S)$"),
    "johnny_decimal": re.compile(r"^(\d{2}(?:-\d{2}|\.\d{2})?) (\S.*\S|\S)$"),
    "iso_code": re.compile(r"^([A-Z]{2,5}-\d{2,3}(?:\.\d{2})?)[ _-](\S.*\S|\S)$"),
}
_ANY_INDEX_PREFIX = re.compile(
    r"^\s*(?:\[(\d{1,3})\]|(\d{1,3})(?:\.|\s*-\s*)|(\d{2}(?:-\d{2}|\.\d{2}))\s+|([A-Z]{2,5}-\d{2,3}(?:\.\d{2})?)[ _-])\s*"
)
_RE_STT_PREFIX = re.compile(r"^\s*\[\d{1,3}\]\s*")
_RE_NUM_PREFIX = re.compile(r"^\d{1,3}[_\-. ]")
_RE_DATE_PREFIX = re.compile(r"^(\d{2,4}_)?\d{6}_")
_RE_EXT = re.compile(r"\.([A-Za-z0-9]{1,6})$")

# Mẫu nhận diện ngày tháng quốc tế & Việt Nam (dùng ranh giới không phải chữ/số để khớp cả khi ngăn cách bằng `_`)
_RE_ISO_DATE = re.compile(r"(?<![A-Za-z0-9])((?:19|20)\d{2})-(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])(?![A-Za-z0-9])")
_RE_ISO_COMPACT = re.compile(r"(?<![A-Za-z0-9])((?:19|20)\d{2})(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])(?![A-Za-z0-9])")
_RE_DMY_DATE = re.compile(r"(?<![A-Za-z0-9])(0?[1-9]|[12]\d|3[01])[-/.](0?[1-9]|1[0-2])[-/.]((?:19|20)\d{2})(?![A-Za-z0-9])")
_RE_YMD_SLASH = re.compile(r"(?<![A-Za-z0-9])((?:19|20)\d{2})[/.](0?[1-9]|1[0-2])[/.](0?[1-9]|[12]\d|3[01])(?![A-Za-z0-9])")
_RE_YYMMDD_PREFIX = re.compile(r"^(?:\d{2}_)?(\d{2})(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])[_-]")

# Mẫu nhận diện phiên bản (SemVer / Revision / Tiếng Việt)
_RE_SEMVER = re.compile(r"(?<![A-Za-z0-9])v(\d+)\.(\d+)(?:\.(\d+))?(?![A-Za-z0-9])", re.I)
_RE_REV = re.compile(r"(?<![A-Za-z0-9])r(\d{2,3})(?![A-Za-z0-9])", re.I)
_RE_INFORMAL_VER = re.compile(
    r"(?i)(?:(?<![A-Za-z0-9])(?:phiên\s*bản|phien\s*ban|version|ver|rev|bản|ban)\s*[:.#-]?\s*(\d+(?:\.\d+){0,2})(?![A-Za-z0-9])|(?<![A-Za-z0-9])[vV](\d+)(?!\.\d)(?![A-Za-z0-9]))"
)


def is_windows_reserved_name(name: str) -> bool:
    """Trả về True nếu tên tệp/thư mục trùng tên thiết bị dành riêng của Windows (CON, PRN, AUX, NUL, COM1..9, LPT1..9)."""
    clean = (name or "").strip().rstrip(".")
    if not clean:
        return False
    stem = clean.split(".", 1)[0].strip().upper()
    return stem in WINDOWS_RESERVED_NAMES


def utf8_byte_length(text: str) -> int:
    """Độ dài thực theo byte UTF-8 (quan trọng với tiếng Việt có dấu trên ext4/APFS/S3/R2/ZIP)."""
    return len((text or "").encode("utf-8"))


def truncate_utf8_bytes(base: str, ext: str, max_bytes: int) -> str:
    """Cắt chuỗi theo giới hạn byte UTF-8 an toàn (không làm hỏng ký tự Unicode nhiều byte, bảo toàn đuôi tệp)."""
    if max_bytes <= 0:
        return f"{base}.{ext}" if ext else base
    suffix = f".{ext}" if ext else ""
    full = f"{base}{suffix}"
    if utf8_byte_length(full) <= max_bytes:
        return full
    budget = max(8, max_bytes - utf8_byte_length(suffix))
    out_chars: List[str] = []
    used = 0
    for ch in base:
        b = len(ch.encode("utf-8"))
        if used + b > budget:
            break
        out_chars.append(ch)
        used += b
    trimmed = "".join(out_chars).rstrip(" .-_")
    return f"{trimmed}{suffix}" if trimmed else f"{base[:8]}{suffix}"


def _format_ymd(y: str, m: str, d: str, target_format: str) -> str:
    mm = str(int(m)).zfill(2)
    dd = str(int(d)).zfill(2)
    if target_format == "iso_compact":
        return f"{y}{mm}{dd}"
    if target_format == "vn_dmy":
        return f"{dd}-{mm}-{y}"
    return f"{y}-{mm}-{dd}"


def extract_and_normalize_dates(text: str, target_format: str = "iso_8601") -> Tuple[str, Optional[str]]:
    """
    Nhận diện ngày tháng (DD-MM-YYYY, DD/MM/YYYY, YYYY/MM/DD, YYYY-MM-DD, YYMMDD_) và chuẩn hóa sang `target_format`.
    Trả về `(chuỗi_đã_chuẩn_hóa, ngày_iso_YYYY_MM_DD_hoặc_None)`.
    """
    if not text:
        return text, None
    found_iso: Optional[str] = None
    out = text

    # 1. Đã có dạng YYYY-MM-DD
    m_iso = _RE_ISO_DATE.search(out)
    if m_iso:
        y, m, d = m_iso.group(1), m_iso.group(2), m_iso.group(3)
        found_iso = f"{y}-{m}-{d}"
        if target_format != "none":
            out = _RE_ISO_DATE.sub(lambda mm: _format_ymd(mm.group(1), mm.group(2), mm.group(3), target_format), out)
        return out, found_iso

    # 2. Dạng YYYY/MM/DD hoặc YYYY.MM.DD
    m_ys = _RE_YMD_SLASH.search(out)
    if m_ys:
        y, m, d = m_ys.group(1), m_ys.group(2), m_ys.group(3)
        found_iso = f"{y}-{str(int(m)).zfill(2)}-{str(int(d)).zfill(2)}"
        if target_format != "none":
            out = _RE_YMD_SLASH.sub(lambda mm: _format_ymd(mm.group(1), mm.group(2), mm.group(3), target_format), out)
        return out, found_iso

    # 3. Dạng Việt Nam DD-MM-YYYY hoặc DD/MM/YYYY hoặc DD.MM.YYYY
    m_dmy = _RE_DMY_DATE.search(out)
    if m_dmy:
        d, m, y = m_dmy.group(1), m_dmy.group(2), m_dmy.group(3)
        found_iso = f"{y}-{str(int(m)).zfill(2)}-{str(int(d)).zfill(2)}"
        if target_format != "none":
            out = _RE_DMY_DATE.sub(lambda mm: _format_ymd(mm.group(3), mm.group(2), mm.group(1), target_format), out)
        return out, found_iso

    # 4. Dạng ISO gọn YYYYMMDD
    m_ic = _RE_ISO_COMPACT.search(out)
    if m_ic:
        y, m, d = m_ic.group(1), m_ic.group(2), m_ic.group(3)
        found_iso = f"{y}-{m}-{d}"
        if target_format != "none":
            out = _RE_ISO_COMPACT.sub(lambda mm: _format_ymd(mm.group(1), mm.group(2), mm.group(3), target_format), out)
        return out, found_iso

    # 5. Tiền tố YYMMDD_ cũ (ví dụ `261019_...` → `2026-10-19`)
    m_yy = _RE_YYMMDD_PREFIX.match(out)
    if m_yy:
        yy, m, d = int(m_yy.group(1)), m_yy.group(2), m_yy.group(3)
        y = f"{2000 + yy}" if yy <= 69 else f"{1900 + yy}"
        found_iso = f"{y}-{m}-{d}"
        if target_format != "none":
            rest = out[m_yy.end() :]
            formatted = _format_ymd(y, m, d, target_format)
            out = f"{formatted}_{rest}" if rest else formatted
        return out, found_iso

    return out, found_iso


def extract_and_normalize_version(text: str, style: str = "semver") -> Tuple[str, Optional[str]]:
    """
    Nhận diện và chuẩn hóa nhãn phiên bản (`Phiên Bản 2`, `ver 2.1`, `v2`, `Rev 3`) sang chuẩn SemVer (`v2.0`) hoặc `r02`.
    Trả về `(chuỗi_đã_chuẩn_hóa, phiên_bản_chuẩn_hoặc_None)`.
    """
    if not text:
        return text, None
    m_sem = _RE_SEMVER.search(text)
    if m_sem:
        maj, minor = int(m_sem.group(1)), int(m_sem.group(2))
        patch = m_sem.group(3)
        ver_str = f"v{maj}.{minor}.{int(patch)}" if patch is not None else f"v{maj}.{minor}"
        if style == "rev":
            ver_out = f"r{maj:02d}"
            return _RE_SEMVER.sub(ver_out, text, count=1), ver_out
        if style == "semver":
            return _RE_SEMVER.sub(ver_str, text, count=1), ver_str
        return text, ver_str

    m_inf = _RE_INFORMAL_VER.search(text)
    if m_inf:
        raw_num = m_inf.group(1) or m_inf.group(2) or "1"
        parts = [int(p) for p in raw_num.split(".")]
        if style == "rev":
            ver_out = f"r{parts[0]:02d}"
        else:
            if len(parts) == 1:
                ver_out = f"v{parts[0]}.0"
            elif len(parts) == 2:
                ver_out = f"v{parts[0]}.{parts[1]}"
            else:
                ver_out = f"v{parts[0]}.{parts[1]}.{parts[2]}"
        if style != "none":
            return _RE_INFORMAL_VER.sub(ver_out, text, count=1), ver_out
        return text, ver_out

    m_rev = _RE_REV.search(text)
    if m_rev:
        num = int(m_rev.group(1))
        ver_out = f"v{num}.0" if style == "semver" else f"r{num:02d}"
        if style != "none":
            return _RE_REV.sub(ver_out, text, count=1), ver_out
        return text, f"r{num:02d}"

    return text, None


@dataclass
class NamingRuleSet:
    """Cấu hình quy tắc đặt tên đầy đủ chuẩn quốc tế (hỗ trợ preset + tùy chỉnh chi tiết theo kho hoặc toàn cục)."""

    preset: str = "academic_v6"
    # Quy tắc thư mục
    folder_require_index_prefix: bool = True
    folder_index_style: str = "bracket_2"
    folder_case: str = "upper"
    folder_forbid_underscore: bool = True
    # Quy tắc tệp tin
    file_forbid_index_prefix: bool = True
    file_forbid_date_prefix: bool = True
    file_case: str = "title"
    file_separator: str = " - "
    file_require_extra_info: bool = True
    file_forbid_underscore: bool = True
    # Quy tắc chung & an toàn đa nền tảng (Windows NTFS / POSIX / Cloud Drive / S3)
    lowercase_extension: bool = True
    unicode_nfc: bool = True
    strip_accents: bool = False
    forbid_double_spaces: bool = True
    forbid_edge_spaces: bool = True
    max_name_length: int = 180
    forbidden_chars: str = _DEFAULT_FORBIDDEN_CHARS
    # Quy tắc chuẩn quốc tế V8 (ISO 8601, ISO 15489, SemVer, NTFS/POSIX, UTF-8 byte cap, Template)
    date_format: str = "none"  # none | iso_8601 | iso_compact | vn_dmy
    require_date_iso: bool = False
    normalize_dates_to_iso: bool = False
    version_style: str = "none"  # none | semver | rev
    normalize_version_tags: bool = False
    forbid_windows_reserved: bool = True
    forbid_trailing_dot_space: bool = True
    forbid_control_chars: bool = True
    posix_portable_only: bool = False
    max_utf8_bytes: int = 240
    max_full_path_length: int = 250
    file_template: str = ""
    catalog_profile: str = "academic_v7"
    # Danh sách tùy biến nâng cao
    acronyms_upper: Dict[str, str] = field(default_factory=dict)
    lowercase_particles: List[str] = field(default_factory=list)
    ignored_folders: List[str] = field(default_factory=lambda: list(_DEFAULT_IGNORED_FOLDERS))
    custom_replacements: Dict[str, str] = field(default_factory=dict)
    custom_regex_blacklist: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "NamingRuleSet":
        base_preset = str(data.get("preset") or "academic_v6")
        if base_preset in NAMING_PRESETS:
            merged = asdict(cls())
            merged.update(NAMING_PRESETS[base_preset]["rules"])
        else:
            merged = asdict(cls())
        merged.update({k: v for k, v in data.items() if k in cls.__dataclass_fields__})
        # Chuẩn hóa kiểu dữ liệu an toàn
        if merged.get("folder_index_style") not in FOLDER_INDEX_STYLES:
            merged["folder_index_style"] = "bracket_2"
        if merged.get("folder_case") not in FOLDER_CASE_OPTIONS:
            merged["folder_case"] = "upper"
        if merged.get("file_case") not in FILE_CASE_OPTIONS:
            merged["file_case"] = "title"
        if merged.get("date_format") not in DATE_FORMAT_OPTIONS:
            merged["date_format"] = "none"
        if merged.get("version_style") not in VERSION_STYLE_OPTIONS:
            merged["version_style"] = "none"
        for int_key, default_val in (
            ("max_name_length", 180),
            ("max_utf8_bytes", 240),
            ("max_full_path_length", 250),
        ):
            try:
                merged[int_key] = max(0, int(merged.get(int_key, default_val)))
            except (TypeError, ValueError):
                merged[int_key] = default_val
        ac = merged.get("acronyms_upper")
        if isinstance(ac, list):
            merged["acronyms_upper"] = {str(x).strip().lower(): str(x).strip() for x in ac if str(x).strip()}
        elif isinstance(ac, dict):
            merged["acronyms_upper"] = {str(k).strip().lower(): str(v).strip() for k, v in ac.items() if str(k).strip()}
        else:
            merged["acronyms_upper"] = {}
        merged["lowercase_particles"] = [
            str(x).strip().lower() for x in (merged.get("lowercase_particles") or []) if str(x).strip()
        ]
        merged["ignored_folders"] = [
            str(x).strip() for x in (merged.get("ignored_folders") or []) if str(x).strip()
        ]
        cr = merged.get("custom_replacements")
        merged["custom_replacements"] = (
            {str(k): str(v) for k, v in cr.items() if str(k)} if isinstance(cr, dict) else {}
        )
        merged["custom_regex_blacklist"] = [
            str(x).strip() for x in (merged.get("custom_regex_blacklist") or []) if str(x).strip()
        ]
        merged["file_template"] = str(merged.get("file_template") or "").strip()
        merged["catalog_profile"] = str(merged.get("catalog_profile") or "academic_v7").strip()
        return cls(**merged)


NAMING_PRESETS: Dict[str, Dict[str, Any]] = {
    "academic_v6": {
        "name": "Chuẩn Học Thuật KAS V6",
        "standard": "KAS V6",
        "description": "Thư mục `[01] TÊN IN HOA CÓ DẤU`; tệp `Tên Viết Hoa Đầu Chữ - Thông Tin Bổ Sung.ext`; chuẩn hóa NFC & viết tắt học thuật.",
        "rules": {
            "preset": "academic_v6",
            "folder_require_index_prefix": True,
            "folder_index_style": "bracket_2",
            "folder_case": "upper",
            "folder_forbid_underscore": True,
            "file_forbid_index_prefix": True,
            "file_forbid_date_prefix": True,
            "file_case": "title",
            "file_separator": " - ",
            "file_require_extra_info": True,
            "file_forbid_underscore": True,
            "lowercase_extension": True,
            "unicode_nfc": True,
            "strip_accents": False,
            "forbid_double_spaces": True,
            "forbid_edge_spaces": True,
            "max_name_length": 180,
            "forbidden_chars": _DEFAULT_FORBIDDEN_CHARS,
            "date_format": "none",
            "require_date_iso": False,
            "normalize_dates_to_iso": False,
            "version_style": "none",
            "normalize_version_tags": False,
            "posix_portable_only": False,
            "max_utf8_bytes": 240,
            "max_full_path_length": 250,
            "file_template": "{title} - {author}, {year}",
            "catalog_profile": "academic_v7",
            "ignored_folders": list(_DEFAULT_IGNORED_FOLDERS),
        },
    },
    "kas_v8_international": {
        "name": "Chuẩn Học Thuật Quốc Tế KAS V8 (ISO 8601 + SemVer)",
        "standard": "KAS V8 / ISO 8601 / Dublin Core",
        "description": "Nâng cấp Chuẩn V6 theo tiêu chuẩn quốc tế: tiếng Việt NFC dễ đọc, ngày chuẩn ISO 8601 (`YYYY-MM-DD`), phiên bản `v1.0`, bảo vệ NTFS/UTF-8 220B & Danh mục V8.",
        "rules": {
            "preset": "kas_v8_international",
            "folder_require_index_prefix": True,
            "folder_index_style": "bracket_2",
            "folder_case": "upper",
            "folder_forbid_underscore": True,
            "file_forbid_index_prefix": True,
            "file_forbid_date_prefix": False,
            "file_case": "title",
            "file_separator": " - ",
            "file_require_extra_info": True,
            "file_forbid_underscore": True,
            "lowercase_extension": True,
            "unicode_nfc": True,
            "strip_accents": False,
            "forbid_double_spaces": True,
            "forbid_edge_spaces": True,
            "max_name_length": 160,
            "forbidden_chars": _DEFAULT_FORBIDDEN_CHARS,
            "date_format": "iso_8601",
            "require_date_iso": False,
            "normalize_dates_to_iso": True,
            "version_style": "semver",
            "normalize_version_tags": True,
            "forbid_windows_reserved": True,
            "forbid_trailing_dot_space": True,
            "forbid_control_chars": True,
            "posix_portable_only": False,
            "max_utf8_bytes": 220,
            "max_full_path_length": 240,
            "file_template": "{title} - {author}, {date_or_year}, {version}",
            "catalog_profile": "iso_archival_v8",
            "ignored_folders": list(_DEFAULT_IGNORED_FOLDERS),
        },
    },
    "iso_8601_archival": {
        "name": "Chuẩn Lưu Trữ Quốc Tế ISO 15489 / ISO 8601 / NARA",
        "standard": "ISO 15489 / ISO 8601 / POSIX",
        "description": "Chuẩn lưu trữ văn thư & bảo tồn số quốc tế: `YYYY-MM-DD_Category_Title_Creator_v1.0.ext`, 100% ASCII POSIX an toàn trên mọi OS & Cloud.",
        "rules": {
            "preset": "iso_8601_archival",
            "folder_require_index_prefix": True,
            "folder_index_style": "iso_code",
            "folder_case": "snake",
            "folder_forbid_underscore": False,
            "file_forbid_index_prefix": True,
            "file_forbid_date_prefix": False,
            "file_case": "snake",
            "file_separator": "_",
            "file_require_extra_info": False,
            "file_forbid_underscore": False,
            "lowercase_extension": True,
            "unicode_nfc": True,
            "strip_accents": True,
            "forbid_double_spaces": True,
            "forbid_edge_spaces": True,
            "max_name_length": 128,
            "forbidden_chars": _DEFAULT_FORBIDDEN_CHARS,
            "date_format": "iso_8601",
            "require_date_iso": True,
            "normalize_dates_to_iso": True,
            "version_style": "semver",
            "normalize_version_tags": True,
            "forbid_windows_reserved": True,
            "forbid_trailing_dot_space": True,
            "forbid_control_chars": True,
            "posix_portable_only": True,
            "max_utf8_bytes": 128,
            "max_full_path_length": 240,
            "file_template": "{date}_{category_code}_{title}_{author}_{version}",
            "catalog_profile": "iso_archival_v8",
            "ignored_folders": list(_DEFAULT_IGNORED_FOLDERS),
        },
    },
    "johnny_decimal": {
        "name": "Chuẩn Phân Loại Hệ Thống Johnny.Decimal",
        "standard": "Johnny.Decimal (XX.YY)",
        "description": "Hệ đánh số phân tầng quốc tế `10-19 Area` / `11 Category` / `11.01 Item`, tối ưu tra cứu nhanh không quá 3 tầng.",
        "rules": {
            "preset": "johnny_decimal",
            "folder_require_index_prefix": True,
            "folder_index_style": "johnny_decimal",
            "folder_case": "title",
            "folder_forbid_underscore": True,
            "file_forbid_index_prefix": False,
            "file_forbid_date_prefix": False,
            "file_case": "title",
            "file_separator": " - ",
            "file_require_extra_info": False,
            "file_forbid_underscore": True,
            "lowercase_extension": True,
            "unicode_nfc": True,
            "strip_accents": False,
            "forbid_double_spaces": True,
            "forbid_edge_spaces": True,
            "max_name_length": 160,
            "forbidden_chars": _DEFAULT_FORBIDDEN_CHARS,
            "date_format": "iso_8601",
            "require_date_iso": False,
            "normalize_dates_to_iso": True,
            "version_style": "semver",
            "normalize_version_tags": True,
            "forbid_windows_reserved": True,
            "forbid_trailing_dot_space": True,
            "forbid_control_chars": True,
            "posix_portable_only": False,
            "max_utf8_bytes": 220,
            "max_full_path_length": 240,
            "file_template": "{category_code} {title} - {author}, {date_or_year}",
            "catalog_profile": "johnny_decimal_v8",
            "ignored_folders": list(_DEFAULT_IGNORED_FOLDERS),
        },
    },
    "fair_research_data": {
        "name": "Chuẩn Dữ Liệu Nghiên Cứu FAIR / DataCite",
        "standard": "FAIR / DataCite / IEEE POSIX",
        "description": "Chuẩn cho tập dữ liệu, mã nguồn nghiên cứu & xuất bản khoa học mở: không khoảng trắng, ASCII POSIX, ngày ISO 8601 & SemVer.",
        "rules": {
            "preset": "fair_research_data",
            "folder_require_index_prefix": False,
            "folder_index_style": "none",
            "folder_case": "kebab",
            "folder_forbid_underscore": True,
            "file_forbid_index_prefix": True,
            "file_forbid_date_prefix": False,
            "file_case": "kebab",
            "file_separator": "-",
            "file_require_extra_info": False,
            "file_forbid_underscore": False,
            "lowercase_extension": True,
            "unicode_nfc": True,
            "strip_accents": True,
            "forbid_double_spaces": True,
            "forbid_edge_spaces": True,
            "max_name_length": 120,
            "forbidden_chars": _DEFAULT_FORBIDDEN_CHARS,
            "date_format": "iso_8601",
            "require_date_iso": False,
            "normalize_dates_to_iso": True,
            "version_style": "semver",
            "normalize_version_tags": True,
            "forbid_windows_reserved": True,
            "forbid_trailing_dot_space": True,
            "forbid_control_chars": True,
            "posix_portable_only": True,
            "max_utf8_bytes": 120,
            "max_full_path_length": 240,
            "file_template": "{date}-{category_code}-{title}-{version}",
            "catalog_profile": "posix_flat_v8",
            "ignored_folders": list(_DEFAULT_IGNORED_FOLDERS),
        },
    },
    "academic_citation_apa": {
        "name": "Chuẩn Trích Dẫn Học Thuật Quốc Tế (Author-Year-Title)",
        "standard": "APA 7 / Zotero / BibTeX",
        "description": "Đặt tên tài liệu theo chuẩn thư mục nghiên cứu `Author (YYYY) - Title.ext`, tối ưu đồng bộ Zotero, Obsidian & trích dẫn DOI/ISBN.",
        "rules": {
            "preset": "academic_citation_apa",
            "folder_require_index_prefix": False,
            "folder_index_style": "none",
            "folder_case": "title",
            "folder_forbid_underscore": True,
            "file_forbid_index_prefix": True,
            "file_forbid_date_prefix": True,
            "file_case": "title",
            "file_separator": " - ",
            "file_require_extra_info": False,
            "file_forbid_underscore": True,
            "lowercase_extension": True,
            "unicode_nfc": True,
            "strip_accents": False,
            "forbid_double_spaces": True,
            "forbid_edge_spaces": True,
            "max_name_length": 170,
            "forbidden_chars": _DEFAULT_FORBIDDEN_CHARS,
            "date_format": "iso_8601",
            "require_date_iso": False,
            "normalize_dates_to_iso": True,
            "version_style": "semver",
            "normalize_version_tags": True,
            "forbid_windows_reserved": True,
            "forbid_trailing_dot_space": True,
            "forbid_control_chars": True,
            "posix_portable_only": False,
            "max_utf8_bytes": 230,
            "max_full_path_length": 250,
            "file_template": "{author} ({year}) - {title}",
            "catalog_profile": "bilingual_academic_v8",
            "ignored_folders": list(_DEFAULT_IGNORED_FOLDERS),
        },
    },
    "general_clean": {
        "name": "Gọn Sạch Phổ Thông",
        "standard": "Cross-Platform Clean",
        "description": "Không bắt buộc `[STT]` cho thư mục và không ép kiểu chữ; chỉ bắt lỗi khoảng trắng thừa/kép, ký tự cấm, NFD, tên cấm Windows, đuôi viết hoa & rác OS.",
        "rules": {
            "preset": "general_clean",
            "folder_require_index_prefix": False,
            "folder_index_style": "none",
            "folder_case": "preserve",
            "folder_forbid_underscore": False,
            "file_forbid_index_prefix": False,
            "file_forbid_date_prefix": False,
            "file_case": "preserve",
            "file_separator": "",
            "file_require_extra_info": False,
            "file_forbid_underscore": False,
            "lowercase_extension": True,
            "unicode_nfc": True,
            "strip_accents": False,
            "forbid_double_spaces": True,
            "forbid_edge_spaces": True,
            "max_name_length": 180,
            "forbidden_chars": _DEFAULT_FORBIDDEN_CHARS,
            "date_format": "none",
            "require_date_iso": False,
            "normalize_dates_to_iso": False,
            "version_style": "none",
            "normalize_version_tags": False,
            "posix_portable_only": False,
            "max_utf8_bytes": 240,
            "max_full_path_length": 250,
            "file_template": "",
            "catalog_profile": "academic_v7",
            "ignored_folders": list(_DEFAULT_IGNORED_FOLDERS),
        },
    },
    "snake_case_dev": {
        "name": "Kỹ Thuật snake_case",
        "standard": "PEP 8 / POSIX",
        "description": "Không dấu tiếng Việt, chữ thường nối bằng dấu gạch dưới `_` — tối ưu cho kho mã nguồn, bộ dữ liệu nghiên cứu & tự động hóa.",
        "rules": {
            "preset": "snake_case_dev",
            "folder_require_index_prefix": False,
            "folder_index_style": "none",
            "folder_case": "snake",
            "folder_forbid_underscore": False,
            "file_forbid_index_prefix": True,
            "file_forbid_date_prefix": False,
            "file_case": "snake",
            "file_separator": "_",
            "file_require_extra_info": False,
            "file_forbid_underscore": False,
            "lowercase_extension": True,
            "unicode_nfc": True,
            "strip_accents": True,
            "forbid_double_spaces": True,
            "forbid_edge_spaces": True,
            "max_name_length": 140,
            "forbidden_chars": _DEFAULT_FORBIDDEN_CHARS,
            "date_format": "iso_8601",
            "require_date_iso": False,
            "normalize_dates_to_iso": False,
            "version_style": "none",
            "normalize_version_tags": False,
            "posix_portable_only": False,
            "max_utf8_bytes": 180,
            "max_full_path_length": 240,
            "file_template": "{title}_{author}_{year}",
            "catalog_profile": "posix_flat_v8",
            "ignored_folders": list(_DEFAULT_IGNORED_FOLDERS),
        },
    },
    "kebab_web": {
        "name": "Chuẩn Xuất Bản kebab-case",
        "standard": "RFC 3986 / Web Slug",
        "description": "Không dấu tiếng Việt, chữ thường nối bằng dấu gạch ngang `-` — phù hợp xuất bản web, tài liệu kỹ thuật & bài viết Markdown.",
        "rules": {
            "preset": "kebab_web",
            "folder_require_index_prefix": False,
            "folder_index_style": "none",
            "folder_case": "kebab",
            "folder_forbid_underscore": True,
            "file_forbid_index_prefix": True,
            "file_forbid_date_prefix": False,
            "file_case": "kebab",
            "file_separator": "-",
            "file_require_extra_info": False,
            "file_forbid_underscore": True,
            "lowercase_extension": True,
            "unicode_nfc": True,
            "strip_accents": True,
            "forbid_double_spaces": True,
            "forbid_edge_spaces": True,
            "max_name_length": 140,
            "forbidden_chars": _DEFAULT_FORBIDDEN_CHARS,
            "date_format": "iso_8601",
            "require_date_iso": False,
            "normalize_dates_to_iso": False,
            "version_style": "none",
            "normalize_version_tags": False,
            "posix_portable_only": False,
            "max_utf8_bytes": 180,
            "max_full_path_length": 240,
            "file_template": "{title}-{year}",
            "catalog_profile": "posix_flat_v8",
            "ignored_folders": list(_DEFAULT_IGNORED_FOLDERS),
        },
    },
}


def global_naming_rules_path() -> Path:
    return _cfg.user_config_dir() / "naming_rules.json"


def vault_naming_rules_path() -> Path:
    return _cfg.data_dir() / "naming_rules.json"


def has_custom_naming_rules(scope: str = "any") -> bool:
    if scope == "vault":
        return vault_naming_rules_path().exists()
    if scope == "global":
        return global_naming_rules_path().exists()
    return vault_naming_rules_path().exists() or global_naming_rules_path().exists()


def preset_rules(preset_name: str) -> NamingRuleSet:
    if preset_name not in NAMING_PRESETS:
        raise ValueError(f"Preset quy tắc không tồn tại: `{preset_name}`. Hợp lệ: {', '.join(NAMING_PRESETS)}")
    return NamingRuleSet.from_dict(NAMING_PRESETS[preset_name]["rules"])


def get_active_naming_rules(vault_mode: Optional[str] = None) -> Tuple[NamingRuleSet, str]:
    """Trả về `(NamingRuleSet, nguồn)` theo thứ tự ưu tiên: kho hiện tại → toàn cục → mặc định theo chế độ kho."""
    vp = vault_naming_rules_path()
    if vp.exists():
        try:
            return NamingRuleSet.from_dict(json.loads(vp.read_text(encoding="utf-8"))), f"vault:{vp}"
        except Exception:
            pass
    gp = global_naming_rules_path()
    if gp.exists():
        try:
            return NamingRuleSet.from_dict(json.loads(gp.read_text(encoding="utf-8"))), f"global:{gp}"
        except Exception:
            pass
    eff_mode = vault_mode or _cfg.effective_vault_mode()
    if eff_mode == "general":
        return preset_rules("general_clean"), "default:general_clean"
    return preset_rules("academic_v6"), "default:academic_v6"


def save_naming_rules(rules: NamingRuleSet, scope: str = "vault") -> Path:
    """Lưu quy tắc đặt tên cho kho hiện hành (`vault`) hoặc mặc định toàn cục (`global`)."""
    target = global_naming_rules_path() if scope == "global" else vault_naming_rules_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(rules.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(target)
    return target


def reset_naming_rules(scope: str = "vault") -> bool:
    """Xóa cấu hình tùy chỉnh để quay về quy tắc mặc định theo chế độ kho."""
    target = global_naming_rules_path() if scope == "global" else vault_naming_rules_path()
    if target.exists():
        target.unlink()
        return True
    return False


def apply_naming_preset(preset_name: str, scope: str = "vault") -> Tuple[NamingRuleSet, Path]:
    rules = preset_rules(preset_name)
    path = save_naming_rules(rules, scope=scope)
    return rules, path


def _merged_acronyms(rules: NamingRuleSet) -> Dict[str, str]:
    base = dict(_cfg.CONFIG.get("acronyms_upper", {}))
    base.update({k.lower(): v for k, v in rules.acronyms_upper.items()})
    return base


def _merged_lowercase_words(rules: NamingRuleSet) -> set[str]:
    base = set(_cfg.CONFIG.get("lowercase_prefix_words", [])) | set(_cfg.CONFIG.get("title_exceptions", []))
    base.update(w.lower() for w in rules.lowercase_particles)
    return base


def _to_slug_case(text: str, sep: str, do_strip_accents: bool = True) -> str:
    s = strip_accents(text) if do_strip_accents else text
    s = s.lower()
    # Bảo toàn dấu chấm trong số phiên bản SemVer `v1.0` trước khi slugify
    s = re.sub(
        r"(?<![a-z0-9])v(\d+)\.(\d+)(?:\.(\d+))?(?![a-z0-9])",
        lambda m: f"v{m.group(1)}semverdot{m.group(2)}" + (f"semverdot{m.group(3)}" if m.group(3) else ""),
        s,
    )
    s = re.sub(r"[^\w\s.-]+", " ", s, flags=re.UNICODE)
    s = re.sub(r"\.(?!\d)", " ", s)
    s = re.sub(r"[\s_\-]+", sep, s).strip(sep)
    s = s.replace("semverdot", ".")
    return s


def _transform_case(text: str, case_mode: str, acronyms: Dict[str, str], do_strip_accents: bool = False) -> str:
    from karius_academic_system.core.naming import title_case_vn

    s = strip_accents(text) if do_strip_accents else text
    if case_mode == "upper":
        return s.upper()
    if case_mode == "lower":
        return s.lower()
    if case_mode == "title":
        return title_case_vn(s, acronyms=acronyms)
    if case_mode == "sentence":
        s_clean = re.sub(r"\s{2,}", " ", s.strip())
        return (s_clean[:1].upper() + s_clean[1:].lower()) if s_clean else s_clean
    if case_mode == "snake":
        return _to_slug_case(s, "_", do_strip_accents=do_strip_accents)
    if case_mode == "kebab":
        return _to_slug_case(s, "-", do_strip_accents=do_strip_accents)
    return s


def _apply_custom_replacements(text: str, replacements: Dict[str, str]) -> str:
    out = text
    for src, dst in replacements.items():
        if src:
            out = out.replace(src, dst)
    return out


def _format_index_prefix(num_str: str, style: str) -> str:
    clean = num_str.strip()
    if style == "bracket_2":
        digits = re.sub(r"\D", "", clean) or "01"
        return f"[{digits.zfill(2)}] "
    if style == "bracket_3":
        digits = re.sub(r"\D", "", clean) or "001"
        return f"[{digits.zfill(3)}] "
    if style == "dot_2":
        digits = re.sub(r"\D", "", clean) or "01"
        return f"{digits.zfill(2)}. "
    if style == "dash_2":
        digits = re.sub(r"\D", "", clean) or "01"
        return f"{digits.zfill(2)} - "
    if style == "johnny_decimal":
        if re.match(r"^\d{2}(?:-\d{2}|\.\d{2})$", clean):
            return f"{clean} "
        digits = re.sub(r"\D", "", clean) or "01"
        return f"{digits.zfill(2)} "
    if style == "iso_code":
        if re.match(r"^[A-Z]{2,5}-\d{2,3}(?:\.\d{2})?$", clean):
            return f"{clean}_"
        digits = re.sub(r"\D", "", clean) or "01"
        return f"CAT-{digits.zfill(2)}_"
    return ""


def _is_ignored_folder(name: str, parent_path: str, rules: NamingRuleSet) -> bool:
    ignored = {x.lower() for x in rules.ignored_folders}
    if name.lower() in ignored or name.startswith("."):
        return True
    for seg in parent_path.split("/"):
        if seg.lower() in ignored:
            return True
    return False


def evaluate_name_with_rules(
    name: str,
    *,
    is_folder: bool,
    mime: str = "",
    parent_path: str = "",
    rules: Optional[NamingRuleSet] = None,
) -> List[Tuple[str, str, str]]:
    """Kiểm tra tên tệp/thư mục theo `NamingRuleSet` chuẩn quốc tế (trả về danh sách `(mức độ, mã, mô tả)`)."""
    from karius_academic_system.core.naming import (
        GOOGLE_NATIVE_MIMES,
        _is_cased_alpha,
        is_tech_exception,
        split_ext,
    )

    if rules is None:
        rules, _ = get_active_naming_rules()

    issues: List[Tuple[str, str, str]] = []
    if is_folder and _is_ignored_folder(name, parent_path, rules):
        return issues
    if not is_folder and is_tech_exception(parent_path, name):
        return issues
    if not is_folder and name == "TongQuan.md" and rules.preset in {"academic_v6", "kas_v8_international"}:
        issues.append(("CẢNH BÁO", "TEP_HE_THONG_CU", "Tệp `TongQuan.md` cũ — cần chuẩn hóa thành `Tổng Quan Hệ Thống - <Tên Thư Mục>.md`"))
        return issues

    if rules.forbid_control_chars and _RE_CONTROL_OR_ZW.search(name):
        issues.append(("LỖI", "KY_TU_DIEU_KHIEN", "Chứa ký tự điều khiển hoặc ký tự vô hình Unicode (zero-width/BOM)"))
    if rules.forbid_edge_spaces and name != name.strip():
        issues.append(("LỖI", "KHOANG_TRANG_THUA", "Có khoảng trắng ở đầu/cuối tên"))
    if rules.forbid_trailing_dot_space and (name.endswith(".") or name.endswith(" ")):
        issues.append(("LỖI", "CHAM_HOAC_KHOANG_TRANG_CUOI", "Tên kết thúc bằng dấu chấm `.` hoặc khoảng trắng (gây lỗi trên Windows NTFS)"))
    if rules.forbid_double_spaces and "  " in name:
        issues.append(("LỖI", "KHOANG_TRANG_DOI", "Có hai khoảng trắng liên tiếp"))
    if rules.unicode_nfc and name != nfc(name):
        issues.append(("CẢNH BÁO", "UNICODE_NFD", "Tên dùng Unicode tổ hợp (NFD) — nên chuẩn hóa NFC (W3C/Unicode UAX #15)"))
    if rules.forbid_windows_reserved and is_windows_reserved_name(name):
        issues.append(("LỖI", "TEN_CAM_WINDOWS", "Trùng tên thiết bị dành riêng của Windows (CON/PRN/AUX/NUL/COM1..9/LPT1..9)"))
    if rules.max_name_length > 0 and len(name) > rules.max_name_length:
        issues.append(("CẢNH BÁO", "TEN_QUA_DAI", f"Độ dài tên ({len(name)}) vượt giới hạn {rules.max_name_length} ký tự"))
    if rules.max_utf8_bytes > 0 and utf8_byte_length(name) > rules.max_utf8_bytes:
        issues.append(
            ("CẢNH BÁO", "VUOT_GIOI_HAN_BYTE_UTF8", f"Kích thước UTF-8 ({utf8_byte_length(name)}B) vượt ngưỡng an toàn {rules.max_utf8_bytes}B")
        )
    if parent_path and rules.max_full_path_length > 0:
        full_len = len(parent_path.rstrip("/")) + 1 + len(name)
        if full_len > rules.max_full_path_length:
            issues.append(
                ("GỢI Ý", "DUONG_DAN_QUA_DAI", f"Đường dẫn đầy đủ ({full_len} ký tự) vượt ngưỡng an toàn Windows MAX_PATH ({rules.max_full_path_length})")
            )
    bad_chars = [ch for ch in rules.forbidden_chars if ch in name]
    if bad_chars:
        issues.append(("LỖI", "KY_TU_CAM", f"Chứa ký tự bị cấm: {' '.join(sorted(set(bad_chars)))}"))
    if rules.strip_accents and name != strip_accents(name):
        issues.append(("CẢNH BÁO", "CO_DAU_TIENG_VIET", "Quy tắc hiện tại yêu cầu tên không dấu tiếng Việt"))
    if rules.posix_portable_only and name and not _RE_POSIX_SAFE.match(name):
        issues.append(("CẢNH BÁO", "KHONG_CHUAN_POSIX", "Chỉ cho phép ký tự POSIX IEEE 1003.1 (`A-Z`, `a-z`, `0-9`, `.`, `_`, `-`)"))
    for pat in rules.custom_regex_blacklist:
        try:
            if re.search(pat, name):
                issues.append(("CẢNH BÁO", "VI_PHAM_REGEX_TUY_CHINH", f"Khớp mẫu cấm tùy chỉnh `{pat}`"))
        except re.error:
            pass

    stripped = name.strip()
    if is_folder:
        body = stripped
        if rules.folder_require_index_prefix and rules.folder_index_style != "none":
            rx = _INDEX_PATTERNS.get(rules.folder_index_style, _INDEX_PATTERNS["bracket_2"])
            m = rx.match(stripped)
            if not m:
                ex = FOLDER_INDEX_STYLES[rules.folder_index_style]["example"]
                issues.append(("LỖI", "THIEU_STT", f"Thư mục phải có tiền tố đúng mẫu `{ex}`"))
                body = _ANY_INDEX_PREFIX.sub("", stripped)
            else:
                body = m.group(2)
        if rules.folder_forbid_underscore and "_" in body:
            issues.append(("LỖI", "GACH_DUOI", "Không dùng dấu gạch dưới `_` trong tên thư mục"))
        letters = [c for c in body if _is_cased_alpha(c)]
        if rules.folder_case == "upper" and letters and any(c.islower() for c in letters):
            issues.append(("LỖI", "CHUA_IN_HOA", "Tên thư mục phải viết IN HOA toàn bộ"))
        elif rules.folder_case == "lower" and letters and any(c.isupper() for c in letters):
            issues.append(("CẢNH BÁO", "CHUA_CHU_THUONG", "Tên thư mục phải viết chữ thường"))
        elif rules.folder_case == "snake" and not re.match(r"^[a-z0-9]+(?:_[a-z0-9]+)*$", body):
            issues.append(("CẢNH BÁO", "CHUA_SNAKE_CASE", "Tên thư mục phải theo chuẩn `snake_case`"))
        elif rules.folder_case == "kebab" and not re.match(r"^[a-z0-9]+(?:-[a-z0-9]+)*$", body):
            issues.append(("CẢNH BÁO", "CHUA_KEBAB_CASE", "Tên thư mục phải theo chuẩn `kebab-case`"))
        return issues

    # Tệp tin
    base, ext = split_ext(stripped, mime)
    if rules.forbid_trailing_dot_space and base and (base.endswith(".") or base.endswith(" ")):
        issues.append(("LỖI", "CHAM_HOAC_KHOANG_TRANG_CUOI", "Phần tên gốc trước đuôi tệp kết thúc bằng dấu chấm hoặc khoảng trắng"))
    if rules.lowercase_extension and ext and ext != ext.lower():
        issues.append(("LỖI", "DUOI_VIET_HOA", f"Đuôi tệp phải viết thường (`.{ext}` → `.{ext.lower()}`)"))
    if mime in GOOGLE_NATIVE_MIMES:
        m = _RE_EXT.search(name)
        if m and m.group(1).lower() in {"docx", "xlsx", "pptx", "pdf", "doc", "xls", "ppt", "gdoc", "gsheet"}:
            issues.append(("CẢNH BÁO", "DUOI_THUA_GOOGLE", "Tệp Google gốc/Shortcut không nên có phần mở rộng"))
    if rules.file_forbid_index_prefix and _RE_STT_PREFIX.match(base):
        issues.append(("LỖI", "TIEN_TO_STT", "Tên tệp không được bắt đầu bằng `[STT]`"))
    elif rules.file_forbid_date_prefix and _RE_DATE_PREFIX.match(base):
        issues.append(("LỖI", "TIEN_TO_NGAY", "Tên tệp không được bắt đầu bằng chuỗi ngày `YYMMDD_`"))
    elif rules.file_forbid_index_prefix and _RE_NUM_PREFIX.match(base) and "_" in base[:5]:
        issues.append(("CẢNH BÁO", "TIEN_TO_SO", "Tên tệp bắt đầu bằng số thứ tự kiểu cũ"))
    if rules.file_forbid_underscore and "_" in base:
        issues.append(("CẢNH BÁO", "GACH_DUOI", "Nên thay dấu gạch dưới `_` bằng khoảng trắng"))
    if rules.file_require_extra_info and rules.file_separator and rules.file_separator not in base:
        issues.append(("GỢI Ý", "THIEU_THONG_TIN_BO_SUNG", f"Chưa có phần phân cách `{rules.file_separator}Thông Tin Bổ Sung`"))

    # Kiểm tra chuẩn ngày ISO 8601
    if rules.require_date_iso:
        has_iso = bool(_RE_ISO_DATE.search(base) or (rules.date_format == "iso_compact" and _RE_ISO_COMPACT.search(base)))
        if not has_iso:
            issues.append(("CẢNH BÁO", "THIEU_NGAY_ISO8601", "Chuẩn lưu trữ yêu cầu ngày định dạng ISO 8601 (`YYYY-MM-DD`)"))
    if rules.normalize_dates_to_iso and (_RE_DMY_DATE.search(base) or _RE_YMD_SLASH.search(base) or _RE_YYMMDD_PREFIX.match(base)):
        issues.append(("CẢNH BÁO", "NGAY_CHUA_CHUAN_ISO", "Ngày tháng chưa theo chuẩn quốc tế ISO 8601 (`YYYY-MM-DD`)"))

    # Kiểm tra chuẩn phiên bản SemVer / Revision
    if rules.normalize_version_tags and _RE_INFORMAL_VER.search(base):
        issues.append(("GỢI Ý", "PHIEN_BAN_CHUA_CHUAN", "Nhãn phiên bản nên chuẩn hóa theo SemVer (`v1.0`, `v2.1`)"))

    main = base.split(rules.file_separator, 1)[0] if (rules.file_separator and rules.file_separator in base) else base
    if rules.file_case == "title":
        low_allowed = _merged_lowercase_words(rules)
        words = [w for w in re.split(r"\s+", main) if w]
        bad_title = False
        for w in words:
            core = w.strip("()[]{}\"'“”‘’,.;:!?«»+-")
            if not core:
                continue
            low = core.lower()
            if low in low_allowed or strip_accents(low) in low_allowed:
                continue
            if re.match(r"^\([a-z][+-]?\)$", w.strip()) or re.match(r"^(?:e-[A-Z]|i[A-Z])", core) or re.match(r"^v\d+(?:\.\d+)*$", low):
                continue
            if _is_cased_alpha(core[0]) and not core[0].isupper():
                bad_title = True
                break
        if bad_title:
            issues.append(("CẢNH BÁO", "CHUA_TITLE_CASE", "Tên chính nên viết hoa chữ cái đầu mỗi từ"))
    elif rules.file_case == "snake" and base and not re.match(r"^[a-z0-9]+(?:[._-][a-z0-9]+)*$", base):
        issues.append(("CẢNH BÁO", "CHUA_SNAKE_CASE", "Tên tệp phải theo chuẩn `snake_case`"))
    elif rules.file_case == "kebab" and base and not re.match(r"^[a-z0-9]+(?:[.-][a-z0-9]+)*$", base):
        issues.append(("CẢNH BÁO", "CHUA_KEBAB_CASE", "Tên tệp phải theo chuẩn `kebab-case`"))
    elif rules.file_case == "lower":
        letters = [c for c in base if _is_cased_alpha(c)]
        if letters and any(c.isupper() for c in letters):
            issues.append(("CẢNH BÁO", "CHUA_CHU_THUONG", "Tên tệp phải viết chữ thường"))
    elif rules.file_case == "upper":
        letters = [c for c in base if _is_cased_alpha(c)]
        if letters and any(c.islower() for c in letters):
            issues.append(("CẢNH BÁO", "CHUA_IN_HOA", "Tên tệp phải viết IN HOA"))
    elif rules.file_case == "sentence":
        first_alpha = next((c for c in main if _is_cased_alpha(c)), "")
        if first_alpha and not first_alpha.isupper():
            issues.append(("CẢNH BÁO", "CHUA_VIET_HOA_DAU_CAU", "Chữ cái đầu câu cần viết hoa"))

    if rules.file_separator == " - " and re.search(r"\s-\S|\S-\s", base) and " - " not in base:
        issues.append(("CẢNH BÁO", "PHAN_CACH_SAI", "Dấu phân cách phải là ` - ` (có khoảng trắng hai bên)"))
    return issues


def normalize_name_with_rules(
    name: str,
    *,
    is_folder: bool,
    mime: str = "",
    rules: Optional[NamingRuleSet] = None,
) -> str:
    """Đề xuất tên chuẩn hóa theo `NamingRuleSet` chuẩn quốc tế (bảo toàn phần mở rộng, an toàn NTFS/POSIX/UTF-8)."""
    from karius_academic_system.core.naming import GOOGLE_NATIVE_MIMES, split_ext

    if rules is None:
        rules, _ = get_active_naming_rules()

    new = _RE_CONTROL_OR_ZW.sub("", name) if rules.forbid_control_chars else name
    new = nfc(new) if rules.unicode_nfc else new
    if rules.forbid_edge_spaces:
        new = new.strip()
    if new.startswith("- "):
        return name
    if rules.custom_replacements:
        new = _apply_custom_replacements(new, rules.custom_replacements)
    for ch in rules.forbidden_chars:
        if ch in new:
            new = new.replace(ch, " ")
    if rules.forbid_double_spaces:
        new = re.sub(r"\s{2,}", " ", new).strip()

    acronyms = _merged_acronyms(rules)
    if is_folder:
        m = _ANY_INDEX_PREFIX.match(new)
        num_str = next((g for g in (m.groups() if m else ()) if g), "")
        body = new[m.end() :].strip() if m else new
        if rules.forbid_trailing_dot_space:
            body = body.rstrip(". ")
        if rules.folder_forbid_underscore:
            body = re.sub(r"\s*_+\s*", " ", body).strip()
        if rules.normalize_dates_to_iso and rules.date_format != "none":
            body, _ = extract_and_normalize_dates(body, target_format=rules.date_format)
        body = _transform_case(body, rules.folder_case, acronyms, do_strip_accents=rules.strip_accents or rules.posix_portable_only)
        if rules.posix_portable_only:
            sep = "-" if rules.folder_case == "kebab" else "_"
            body = re.sub(r"[^A-Za-z0-9._-]+", sep, strip_accents(body)).strip(sep)
        if rules.folder_require_index_prefix and rules.folder_index_style != "none" and num_str:
            out = _format_index_prefix(num_str, rules.folder_index_style) + body if body else new
        elif num_str and not rules.folder_require_index_prefix and rules.folder_case in {"preserve", "upper", "title"}:
            out = f"{new[:m.end()]}{body}" if m else body
        else:
            out = body or new
        if rules.forbid_trailing_dot_space:
            out = out.rstrip(". ")
        if rules.forbid_windows_reserved and is_windows_reserved_name(out):
            out = f"{out}_dir"
        if rules.max_name_length > 0:
            out = out[: rules.max_name_length].rstrip(" .")
        if rules.max_utf8_bytes > 0:
            out = truncate_utf8_bytes(out, "", rules.max_utf8_bytes)
        return out

    if mime in GOOGLE_NATIVE_MIMES:
        m_ext = _RE_EXT.search(new)
        if m_ext and m_ext.group(1).lower() in {"pdf", "docx", "xlsx", "pptx", "doc", "xls", "ppt"}:
            new = new[: m_ext.start()].strip()

    base, ext = split_ext(new, mime)
    if rules.forbid_trailing_dot_space:
        base = base.rstrip(". ")
    if rules.file_forbid_index_prefix and _RE_STT_PREFIX.match(base):
        base = _RE_STT_PREFIX.sub("", base).strip()
    if rules.normalize_dates_to_iso and rules.date_format != "none":
        base, _ = extract_and_normalize_dates(base, target_format=rules.date_format)
    if rules.normalize_version_tags and rules.version_style != "none":
        base, _ = extract_and_normalize_version(base, style=rules.version_style)
    if rules.file_forbid_underscore and "_" in base and not _RE_DATE_PREFIX.match(base):
        base = re.sub(r"\s*_+\s*", " ", base).strip()
    if rules.file_separator == " - " and re.search(r"\s-\S|\S-\s", base):
        base = re.sub(r"\s+-\s*|\s*-\s+", " - ", base)

    do_strip = rules.strip_accents or rules.posix_portable_only
    if rules.file_case in {"snake", "kebab"}:
        # Bảo toàn ngày ISO 8601 `YYYY-MM-DD` khi chuyển snake_case
        iso_tokens: List[str] = []
        if rules.file_case == "snake" and rules.date_format == "iso_8601":
            def _stash_iso(match: re.Match[str]) -> str:
                iso_tokens.append(match.group(0))
                return f"ISODATE{len(iso_tokens) - 1}TOKEN"

            base = _RE_ISO_DATE.sub(_stash_iso, base)
        base = _transform_case(base, rules.file_case, acronyms, do_strip_accents=True)
        for idx_tok, val_tok in enumerate(iso_tokens):
            base = base.replace(f"isodate{idx_tok}token", val_tok)
    elif rules.file_case != "preserve":
        if rules.file_separator and rules.file_separator in base:
            p1, p2 = base.split(rules.file_separator, 1)
            base = (
                _transform_case(p1, rules.file_case, acronyms, do_strip_accents=do_strip)
                + rules.file_separator
                + (strip_accents(p2.strip()) if do_strip else p2.strip())
            )
        else:
            base = _transform_case(base, rules.file_case, acronyms, do_strip_accents=do_strip)
    elif do_strip:
        base = strip_accents(base)

    if rules.posix_portable_only:
        sep = "-" if rules.file_case == "kebab" else "_"
        base = re.sub(r"[^A-Za-z0-9._-]+", sep, strip_accents(base))
        base = re.sub(rf"{re.escape(sep)}{{2,}}", sep, base).strip(sep + ".")

    if rules.forbid_double_spaces:
        base = re.sub(r"\s{2,}", " ", base).strip()
    if rules.forbid_trailing_dot_space:
        base = base.rstrip(". ")
    if rules.forbid_windows_reserved and is_windows_reserved_name(base):
        base = f"{base}_file"

    ext_out = ext.lower() if (ext and rules.lowercase_extension) else ext
    out = f"{base}.{ext_out}" if ext_out else base
    if rules.max_name_length > 0 and len(out) > rules.max_name_length:
        reserve = len(ext_out) + 1 if ext_out else 0
        out = base[: max(8, rules.max_name_length - reserve)].rstrip(" .-_") + (f".{ext_out}" if ext_out else "")
    if rules.max_utf8_bytes > 0:
        cur_base, cur_ext = split_ext(out, mime)
        out = truncate_utf8_bytes(cur_base, cur_ext, rules.max_utf8_bytes)
    return out


def render_name_from_metadata(
    metadata: Dict[str, Any],
    *,
    ext: str = "",
    is_folder: bool = False,
    mime: str = "",
    rules: Optional[NamingRuleSet] = None,
) -> str:
    """
    Kết xuất tên tệp/thư mục có cấu trúc từ siêu dữ liệu trích xuất (Title, Author, Date ISO, Year, Category Code, Version, Language, Identifier)
    theo mẫu `rules.file_template` và chuẩn hóa bảo vệ đa nền tảng.
    """
    if rules is None:
        rules, _ = get_active_naming_rules()

    title = str(metadata.get("title") or "").strip()
    author = str(metadata.get("author") or "").strip()
    date_iso = str(metadata.get("date_iso") or "").strip()
    year = str(metadata.get("year") or (date_iso[:4] if len(date_iso) >= 4 else "")).strip()
    date_or_year = date_iso or year
    version = str(metadata.get("version") or "").strip()
    cat_code = str(metadata.get("category_code") or "").strip()
    doc_type = str(metadata.get("doc_type") or "").strip()
    lang = str(metadata.get("language") or "").strip().lower()
    identifier = str(metadata.get("identifier") or "").strip()
    extra = str(metadata.get("extra") or "").strip()

    if is_folder:
        raw = title or extra or "Untitled"
        if cat_code and rules.folder_index_style in {"johnny_decimal", "iso_code"}:
            raw = f"{cat_code} {raw}"
        return normalize_name_with_rules(raw, is_folder=True, mime=mime, rules=rules)

    template = (rules.file_template or "").strip()
    if not template:
        # Mặc định theo kiểu phân cách của preset
        if rules.file_separator == " - ":
            extra_parts = [p for p in (author, date_or_year, version, extra) if p]
            raw_base = f"{title} - {', '.join(extra_parts)}" if (title and extra_parts) else (title or extra or "Untitled")
        else:
            sep = rules.file_separator or "_"
            parts = [p for p in (date_iso, cat_code, title, author, year if not date_iso else "", version) if p]
            raw_base = sep.join(parts) if parts else (title or "untitled")
    else:
        slots = {
            "title": title,
            "author": author,
            "date": date_iso,
            "date_iso": date_iso,
            "year": year,
            "date_or_year": date_or_year,
            "version": version,
            "category_code": cat_code,
            "doc_type": doc_type,
            "lang": lang,
            "language": lang,
            "id": identifier,
            "identifier": identifier,
            "extra": extra,
        }
        rendered = template
        for k, v in slots.items():
            rendered = rendered.replace("{" + k + "}", v)
        # Dọn dẹp gọn gàng các dấu phân cách bị trống khi thiếu trường siêu dữ liệu
        rendered = re.sub(r"\(\s*\)|\[\s*\]", "", rendered)
        rendered = re.sub(r",\s*,+", ", ", rendered)
        rendered = re.sub(r"-\s*,", "- ", rendered)
        rendered = re.sub(r"^\s*[-_,./:\s]+|[-_,./:\s]+\s*$", "", rendered)
        rendered = re.sub(r"\s+-\s*$", "", rendered)
        rendered = re.sub(r"_{2,}", "_", rendered)
        rendered = re.sub(r"-{2,}", "-", rendered)
        rendered = re.sub(r"\s{2,}", " ", rendered).strip()
        raw_base = rendered or title or "Untitled"

    clean_ext = ext.lstrip(".").lower() if (ext and rules.lowercase_extension) else ext.lstrip(".")
    candidate = f"{raw_base}.{clean_ext}" if clean_ext else raw_base
    return normalize_name_with_rules(candidate, is_folder=False, mime=mime, rules=rules)


def preview_naming(
    name: str,
    *,
    is_folder: bool = False,
    mime: str = "",
    parent_path: str = "",
    rules: Optional[NamingRuleSet] = None,
) -> Dict[str, Any]:
    """Chạy thử & kiểm tra tức thì 1 tên tệp/thư mục theo `NamingRuleSet` (dùng cho CLI `kas rules test`, Web UI và AI Agent)."""
    if rules is None:
        rules, _ = get_active_naming_rules()
    issues = evaluate_name_with_rules(name, is_folder=is_folder, mime=mime, parent_path=parent_path, rules=rules)
    suggested = normalize_name_with_rules(name, is_folder=is_folder, mime=mime, rules=rules)
    return {
        "original": name,
        "suggested": suggested,
        "changed": suggested != name,
        "compliant": len(issues) == 0,
        "preset": rules.preset,
        "standard": NAMING_PRESETS.get(rules.preset, {}).get("standard", "Custom"),
        "is_folder": is_folder,
        "utf8_bytes": utf8_byte_length(suggested),
        "issues": [{"severity": s, "code": c, "description": d} for s, c, d in issues],
    }

"""Naming presets (V6/V7/V8), `NamingRuleSet`, JSON loader/saver, and core text/path utilities."""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

from karius_academic_system.core import config as _cfg
from karius_academic_system.core.config import CONFIG
from karius_academic_system.core.constants import (
    FOLDER_MIME,
    GOOGLE_NATIVE_MIMES,
    SHEET_MIME,
    SHORTCUT_MIME,
)
from karius_academic_system.core.constants import SEVERITY_ORDER as SEVERITY_ORDER
from karius_academic_system.core.utils import nfc, strip_accents

RE_FOLDER_V6 = re.compile(r"^\[(\d{2,3})\] (\S.*\S|\S)$")
RE_STT_PREFIX = re.compile(r"^\s*\[\d{1,3}\]\s*")
RE_NUM_PREFIX = re.compile(r"^\d{1,3}[_\-. ]")
RE_DATE_PREFIX = re.compile(r"^(\d{2,4}_)?\d{6}_")
RE_EXT = re.compile(r"\.([A-Za-z0-9]{1,6})$")

KNOWN_EXTS = set(
    ["pdf", "epub", "mobi", "azw3", "djvu", "doc", "docx", "xls", "xlsx", "csv", "tsv", "ppt", "pptx", "txt", "md", "rtf", "odt", "ods", "odp", "html", "htm", "mht", "mhtml", "json", "xml", "yaml", "yml", "py", "ipynb", "js", "ts", "css", "sh", "bat", "zip", "rar", "7z", "tar", "gz", "jpg", "jpeg", "png", "gif", "webp", "bmp", "tif", "tiff", "heic", "svg", "mp3", "m4a", "wav", "flac", "ogg", "aac", "wma", "mp4", "mkv", "avi", "mov", "wmv", "webm", "flv", "m4v", "srt", "vtt", "ass", "apk", "exe", "msi", "iso", "psd", "ai", "indd", "tex", "bib", "enl", "ris", "canvas", "base", "pages", "numbers", "key", "drawio", "prc", "opf", "db", "ini", "whl"]
)
TITLE_EXCEPTIONS = set(CONFIG["title_exceptions"])
LOWERCASE_PREFIX_WORDS = set(CONFIG["lowercase_prefix_words"])
ACRONYMS_UPPER: Dict[str, str] = dict(CONFIG["acronyms_upper"])
TECH_EXCEPTION_PATH_MARKERS = tuple(CONFIG["tech_exception_path_markers"])
TECH_FILE_RE = re.compile(
    r"^(?:readme|[a-z0-9_\-.]+\.(?:py|json|js|ts|sh|yaml|yml|toml|cfg|ini|txt|md|zip|whl|tar\.gz|opf|db))$"
)
_VOWELS = set("aeiouyàáảãạăằắẳẵặâầấẩẫậèéẻẽẹêềếểễệìíỉĩịòóỏõọôồốổỗộơờớởỡợùúủũụưừứửữựỳýỷỹỵáéíóúñüäöüß")
_GOOGLE_MIME_LABELS: Dict[str, str] = {
    FOLDER_MIME: "Thư mục",
    SHORTCUT_MIME: "Shortcut",
    SHEET_MIME: "Google Sheets",
    "application/vnd.google-apps.document": "Google Docs",
    "application/vnd.google-apps.presentation": "Google Slides",
    "application/vnd.google-apps.form": "Google Forms",
    "application/vnd.google-apps.drawing": "Google Drawings",
    "application/vnd.google-apps.colaboratory": "Google Colab",
    "application/vnd.google-apps.site": "Google Sites",
    "application/vnd.google-apps.map": "Google My Maps",
    "application/vnd.google-apps.jam": "Google Jamboard",
}
_ROMAN_PREDECESSORS = set(["chuong", "phan", "tap", "quyen", "ki", "ky", "cap", "muc", "hang", "lan", "buoi", "so", "giai", "doan", "loai", "vong", "the"])

SHEET_PREFIX = "Danh Mục Hệ Thống - "
TONG_QUAN_PREFIX = "Tổng Quan Hệ Thống - "
_DEFAULT_FORBIDDEN_CHARS = '<>:"/\\|?*'
_DEFAULT_IGNORED_FOLDERS = [".git", ".obsidian", "__pycache__", "node_modules", ".venv", "venv", "MACOSX", "__MACOSX"]
WINDOWS_RESERVED_NAMES = frozenset(
    {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}
)

_RE_CONTROL_OR_ZW = re.compile(r"[\x00-\x1f\x7f\u200b-\u200f\u202a-\u202e\ufeff]")
_RE_POSIX_SAFE = re.compile(r"^[A-Za-z0-9._-]+$")
_RE_ISO_DATE = re.compile(r"(?<![A-Za-z0-9])((?:19|20)\d{2})-(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])(?![A-Za-z0-9])")
_RE_ISO_COMPACT = re.compile(r"(?<![A-Za-z0-9])((?:19|20)\d{2})(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])(?![A-Za-z0-9])")
_RE_DMY_DATE = re.compile(r"(?<![A-Za-z0-9])(0?[1-9]|[12]\d|3[01])[-/.](0?[1-9]|1[0-2])[-/.]((?:19|20)\d{2})(?![A-Za-z0-9])")
_RE_YMD_SLASH = re.compile(r"(?<![A-Za-z0-9])((?:19|20)\d{2})[/.](0?[1-9]|1[0-2])[/.](0?[1-9]|[12]\d|3[01])(?![A-Za-z0-9])")
_RE_YYMMDD_PREFIX = re.compile(r"^(?:\d{2}_)?(\d{2})(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])[_-]")
_RE_SEMVER = re.compile(r"(?<![A-Za-z0-9])v(\d+)\.(\d+)(?:\.(\d+))?(?![A-Za-z0-9])", re.I)
_RE_REV = re.compile(r"(?<![A-Za-z0-9])r(\d{2,3})(?![A-Za-z0-9])", re.I)
_RE_INFORMAL_VER = re.compile(
    r"(?i)(?:(?<![A-Za-z0-9])(?:phiên\s*bản|phien\s*ban|version|ver|rev|bản|ban)\s*[:.#-]?\s*"
    r"(\d+(?:\.\d+){0,2})(?![A-Za-z0-9])|(?<![A-Za-z0-9])[vV](\d+)(?!\.\d)(?![A-Za-z0-9]))"
)

FOLDER_INDEX_STYLES: Dict[str, Dict[str, str]] = {
    k: {"label": lbl, "example": ex}
    for k, lbl, ex in (
        ("bracket_2", "[01] Ngoặc vuông 2 chữ số (KAS V6/V8)", "[01] HỌC THUẬT"),
        ("bracket_3", "[001] Ngoặc vuông 3 chữ số", "[001] HỌC THUẬT"),
        ("dot_2", "01. Số + dấu chấm", "01. HỌC THUẬT"),
        ("dash_2", "01 - Số + gạch ngang", "01 - HỌC THUẬT"),
        ("johnny_decimal", "11.01 Hệ phân loại Johnny.Decimal", "11.01 Triết Học"),
        ("iso_code", "ACA-01 Mã danh mục ISO/Archival", "ACA-01 HOC_THUAT"),
        ("none", "Không dùng tiền tố số", "Học Thuật"),
    )
}
FOLDER_CASE_OPTIONS = ("upper", "title", "lower", "snake", "kebab", "preserve")
FILE_CASE_OPTIONS = ("title", "sentence", "lower", "upper", "snake", "kebab", "preserve")
DATE_FORMAT_OPTIONS = ("none", "iso_8601", "iso_compact", "vn_dmy")
VERSION_STYLE_OPTIONS = ("none", "semver", "rev")

_INDEX_PATTERNS: Dict[str, re.Pattern[str]] = {
    "bracket_2": RE_FOLDER_V6,
    "bracket_3": re.compile(r"^\[(\d{3})\] (\S.*\S|\S)$"),
    "dot_2": re.compile(r"^(\d{2,3})\. (\S.*\S|\S)$"),
    "dash_2": re.compile(r"^(\d{2,3}) - (\S.*\S|\S)$"),
    "johnny_decimal": re.compile(r"^(\d{2}(?:-\d{2}|\.\d{2})?) (\S.*\S|\S)$"),
    "iso_code": re.compile(r"^([A-Z]{2,5}-\d{2,3}(?:\.\d{2})?)[ _-](\S.*\S|\S)$"),
}
_ANY_INDEX_PREFIX = re.compile(
    r"^\s*(?:\[(\d{1,3})\]|(\d{1,3})(?:\.|\s*-\s*)|(\d{2}(?:-\d{2}|\.\d{2}))\s+|([A-Z]{2,5}-\d{2,3}(?:\.\d{2})?)[ _-])\s*"
)


def normalize_branch(branch: Optional[str]) -> Optional[str]:
    if not branch:
        return None
    b = nfc(branch.strip().strip("/"))
    return f"{_cfg.ROOT_NAME}/{b}" if (_cfg.ROOT_NAME and not b.startswith(_cfg.ROOT_NAME)) else b


def is_in_tong_quan(path: str) -> bool:
    return f"/{_cfg.TONG_QUAN_FOLDER}" in path


def catalog_folder_for_path(target_path: str) -> str:
    clean = nfc(target_path or "").strip().rstrip("/")
    rname, tq, ds_path = _cfg.ROOT_NAME, _cfg.TONG_QUAN_FOLDER, _cfg.DANH_SACH_PATH
    if not clean or clean == rname:
        return f"{rname}/{tq}"
    return f"{ds_path}/{clean[len(rname) + 1:]}" if clean.startswith(f"{rname}/") else f"{clean}/{tq}"


def next_available_stt(existing_items: Iterable[Any], min_stt: int = 1) -> str:
    used = set()
    for it in existing_items:
        if isinstance(it, dict):
            if it.get("mimeType") != FOLDER_MIME:
                continue
            raw_name = it.get("name", "").strip()
        else:
            raw_name = str(it).strip()
        if (m := re.match(r"^\[(\d{2,3})\]", raw_name)) and 0 < int(m.group(1)) < 90:
            used.add(int(m.group(1)))
    cur = max(1, min_stt)
    while cur in used:
        cur += 1
    return f"[{cur:02d}]"


def split_ext(name: str, mime: str = "") -> Tuple[str, str]:
    if mime in GOOGLE_NATIVE_MIMES:
        return name, ""
    if (m := RE_EXT.search(name)) and (m.group(1).lower() in KNOWN_EXTS) and m.start() > 0:
        return name[: m.start()], m.group(1)
    return name, ""


def format_label(mime: str, name: str = "") -> str:
    m = (mime or "").strip()
    if m in _GOOGLE_MIME_LABELS:
        return _GOOGLE_MIME_LABELS[m]
    if m.startswith("application/vnd.google-apps."):
        return "Google Workspace"
    if ext := split_ext(name or "", m)[1]:
        return ext.upper()
    if m in {"application/pdf": "PDF", "text/markdown": "MD", "text/plain": "TXT"}:
        return {"application/pdf": "PDF", "text/markdown": "MD", "text/plain": "TXT"}[m]
    if "/" in m:
        sub = m.split("/", 1)[1].split(";", 1)[0].strip()
        if sub.isalnum() and len(sub) <= 8:
            return sub.upper()
    return "Tệp khác"


def extract_extra_info_v6(
    name: str, mime: str = "", parent_path: str = "", shortcut_info: Optional[dict] = None
) -> str:
    clean_name = nfc(name or "").strip()
    if mime == FOLDER_MIME:
        return "Thư mục tổng quan & danh mục hệ thống" if clean_name == _cfg.TONG_QUAN_FOLDER else ""
    if mime == SHORTCUT_MIME:
        if not shortcut_info:
            return ""
        tname = shortcut_info.get("targetName") or ""
        tmime = shortcut_info.get("targetMime") or shortcut_info.get("targetMimeType") or ""
        tlbl = format_label(tmime, tname) if (tmime or tname) else ""
        base_str = (f"→ [{tlbl}] {tname}" if tlbl else f"→ {tname}") if tname else (f"→ [{tlbl}]" if tlbl else "→ Shortcut")
        suffix = {"broken": " (lỗi 404)", "trashed": " (trong thùng rác)"}.get(shortcut_info.get("targetStatus") or "", "")
        return base_str + suffix
    base, _ = split_ext(clean_name, mime)
    return base.split(" - ", 1)[1].strip() if " - " in base else ""


def is_tech_exception(parent_path: str, name: str) -> bool:
    if name.lower() in {"metadata.opf", "desktop.ini", "thumbs.db"} or (
        parent_path.endswith("[02] NHẬT KÍ") and name == "sheets_index.json"
    ):
        return True
    if any(mark in parent_path for mark in TECH_EXCEPTION_PATH_MARKERS) and TECH_FILE_RE.match(name):
        return True
    return parent_path.endswith(".obsidian") or "/.obsidian" in parent_path


def _has_tone_or_vowel_diacritic(word: str) -> bool:
    no_d = word.replace("đ", "d").replace("Đ", "D")
    return no_d != strip_accents(no_d)


def _title_case_part(core: str, ac_map: Dict[str, str], prev_norm: str = "") -> str:
    if not core:
        return core
    low_exact, low_ascii = core.lower(), strip_accents(core).lower()
    if low_exact in ac_map:
        return ac_map[low_exact]
    if low_ascii in ac_map and not _has_tone_or_vowel_diacritic(core):
        return ac_map[low_ascii]
    if low_exact == "vi" and prev_norm in _ROMAN_PREDECESSORS and prev_norm != "tu":
        return "VI"
    if any(ch.isdigit() for ch in core) or not (set(low_ascii) & _VOWELS) or "&" in core:
        return core
    return core[:1].upper() + core[1:].lower()


def title_case_vn(text: str, acronyms: Optional[Dict[str, str]] = None) -> str:
    """Chuyển tên thư mục/tiêu đề sang Title Case tiếng Việt, giữ nguyên viết tắt và từ ghép gạch nối."""
    ac_map, out, prev_norm = acronyms or ACRONYMS_UPPER, [], ""
    for raw in re.sub(r"\s{2,}", " ", text.strip()).split(" "):
        if not raw:
            continue
        if raw in ("-", "&", "/", "–", "+", ":"):
            out.append(raw)
            continue
        lead_len = len(raw) - len(raw.lstrip("([{\"'“‘«*"))
        trail_len = len(raw) - len(raw.rstrip(")]}.:,\"'”’»*"))
        core = raw[lead_len : len(raw) - trail_len if trail_len else len(raw)]
        lead, trail = raw[:lead_len], (raw[len(raw) - trail_len :] if trail_len else "")
        if not core:
            out.append(raw)
        elif "-" in core and not core.startswith("-"):
            out.append(lead + "-".join(_title_case_part(p, ac_map, prev_norm) for p in core.split("-")) + trail)
            prev_norm = strip_accents(core.split("-")[-1]).lower()
        else:
            out.append(lead + _title_case_part(core, ac_map, prev_norm) + trail)
            prev_norm = strip_accents(core).lower()
    return " ".join(out)


def is_windows_reserved_name(name: str) -> bool:
    clean = (name or "").strip().rstrip(".")
    return bool(clean) and clean.split(".", 1)[0].strip().upper() in WINDOWS_RESERVED_NAMES


def utf8_byte_length(text: str) -> int:
    return len((text or "").encode("utf-8"))


def truncate_utf8_bytes(base: str, ext: str, max_bytes: int) -> str:
    suffix = f".{ext}" if ext else ""
    full = f"{base}{suffix}"
    if max_bytes <= 0 or utf8_byte_length(full) <= max_bytes:
        return full
    budget, out_chars, used = max(8, max_bytes - utf8_byte_length(suffix)), [], 0
    for ch in base:
        b = len(ch.encode("utf-8"))
        if used + b > budget:
            break
        out_chars.append(ch)
        used += b
    trimmed = "".join(out_chars).rstrip(" .-_")
    return f"{trimmed}{suffix}" if trimmed else f"{base[:8]}{suffix}"


def _format_ymd(y: str, m: str, d: str, target_format: str) -> str:
    mm, dd = str(int(m)).zfill(2), str(int(d)).zfill(2)
    return f"{y}{mm}{dd}" if target_format == "iso_compact" else (f"{dd}-{mm}-{y}" if target_format == "vn_dmy" else f"{y}-{mm}-{dd}")


def extract_and_normalize_dates(text: str, target_format: str = "iso_8601") -> Tuple[str, Optional[str]]:
    """Nhận diện ngày tháng (ISO, YYYY/MM/DD, DD-MM-YYYY, YYYYMMDD, YYMMDD_) và chuẩn hóa sang `target_format`."""
    if not text:
        return text, None
    for rx, (i0, i1, i2) in ((_RE_ISO_DATE, (1, 2, 3)), (_RE_YMD_SLASH, (1, 2, 3)), (_RE_DMY_DATE, (3, 2, 1)), (_RE_ISO_COMPACT, (1, 2, 3))):
        if m := rx.search(text):
            iso = f"{m.group(i0)}-{str(int(m.group(i1))).zfill(2)}-{str(int(m.group(i2))).zfill(2)}"
            if target_format != "none":
                def _sub_ymd(mm: re.Match[str], a: int = i0, b: int = i1, c: int = i2) -> str:
                    return _format_ymd(mm.group(a), mm.group(b), mm.group(c), target_format)
                text = rx.sub(_sub_ymd, text)
            return text, iso
    if m_yy := _RE_YYMMDD_PREFIX.match(text):
        yy, mo, d = int(m_yy.group(1)), m_yy.group(2), m_yy.group(3)
        y = f"{2000 + yy}" if yy <= 69 else f"{1900 + yy}"
        if target_format != "none":
            rest, fmt = text[m_yy.end() :], _format_ymd(y, mo, d, target_format)
            text = f"{fmt}_{rest}" if rest else fmt
        return text, f"{y}-{mo}-{d}"
    return text, None


def extract_and_normalize_version(text: str, style: str = "semver") -> Tuple[str, Optional[str]]:
    """Nhận diện và chuẩn hóa nhãn phiên bản (`Phiên Bản 2`, `ver 2.1`, `v2`, `r02`) sang SemVer hoặc `rNN`."""
    if not text:
        return text, None
    if m_sem := _RE_SEMVER.search(text):
        maj, minor, patch = int(m_sem.group(1)), int(m_sem.group(2)), m_sem.group(3)
        ver = f"v{maj}.{minor}.{int(patch)}" if patch is not None else f"v{maj}.{minor}"
        out_v = f"r{maj:02d}" if style == "rev" else ver
        return (_RE_SEMVER.sub(out_v, text, count=1), out_v) if style != "none" else (text, ver)
    if m_inf := _RE_INFORMAL_VER.search(text):
        parts = [int(p) for p in (m_inf.group(1) or m_inf.group(2) or "1").split(".")]
        out_v = f"r{parts[0]:02d}" if style == "rev" else (f"v{parts[0]}.0" if len(parts) == 1 else f"v{'.'.join(map(str, parts[:3]))}")
        return (_RE_INFORMAL_VER.sub(out_v, text, count=1), out_v) if style != "none" else (text, out_v)
    if m_rev := _RE_REV.search(text):
        num = int(m_rev.group(1))
        out_v = f"v{num}.0" if style == "semver" else f"r{num:02d}"
        return (_RE_REV.sub(out_v, text, count=1), out_v) if style != "none" else (text, f"r{num:02d}")
    return text, None


@dataclass
class NamingRuleSet:
    """Cấu hình quy tắc đặt tên chuẩn quốc tế (hỗ trợ preset + tùy chỉnh chi tiết theo kho hoặc toàn cục)."""

    preset: str = "academic_v6"
    folder_require_index_prefix: bool = True
    folder_index_style: str = "bracket_2"
    folder_case: str = "upper"
    folder_forbid_underscore: bool = True
    file_forbid_index_prefix: bool = True
    file_forbid_date_prefix: bool = True
    file_case: str = "title"
    file_separator: str = " - "
    file_require_extra_info: bool = True
    file_forbid_underscore: bool = True
    lowercase_extension: bool = True
    unicode_nfc: bool = True
    strip_accents: bool = False
    forbid_double_spaces: bool = True
    forbid_edge_spaces: bool = True
    max_name_length: int = 180
    forbidden_chars: str = _DEFAULT_FORBIDDEN_CHARS
    date_format: str = "none"
    require_date_iso: bool = False
    normalize_dates_to_iso: bool = False
    version_style: str = "none"
    normalize_version_tags: bool = False
    forbid_windows_reserved: bool = True
    forbid_trailing_dot_space: bool = True
    forbid_control_chars: bool = True
    posix_portable_only: bool = False
    max_utf8_bytes: int = 240
    max_full_path_length: int = 250
    file_template: str = ""
    catalog_profile: str = "academic_v7"
    acronyms_upper: Dict[str, str] = field(default_factory=dict)
    lowercase_particles: List[str] = field(default_factory=list)
    ignored_folders: List[str] = field(default_factory=lambda: list(_DEFAULT_IGNORED_FOLDERS))
    custom_replacements: Dict[str, str] = field(default_factory=dict)
    custom_regex_blacklist: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "NamingRuleSet":
        merged = asdict(cls())
        if (bp := str(data.get("preset") or "academic_v6")) in NAMING_PRESETS:
            merged.update(NAMING_PRESETS[bp]["rules"])
        merged.update({k: v for k, v in data.items() if k in cls.__dataclass_fields__})
        for key, valid, fb in (
            ("folder_index_style", FOLDER_INDEX_STYLES, "bracket_2"),
            ("folder_case", FOLDER_CASE_OPTIONS, "upper"),
            ("file_case", FILE_CASE_OPTIONS, "title"),
            ("date_format", DATE_FORMAT_OPTIONS, "none"),
            ("version_style", VERSION_STYLE_OPTIONS, "none"),
        ):
            if merged.get(key) not in valid:
                merged[key] = fb
        for key, dval in (("max_name_length", 180), ("max_utf8_bytes", 240), ("max_full_path_length", 250)):
            try:
                merged[key] = max(0, int(merged.get(key, dval)))
            except (TypeError, ValueError):
                merged[key] = dval
        ac = merged.get("acronyms_upper")
        merged["acronyms_upper"] = (
            {str(x).strip().lower(): str(x).strip() for x in ac if str(x).strip()}
            if isinstance(ac, list)
            else ({str(k).strip().lower(): str(v).strip() for k, v in ac.items() if str(k).strip()} if isinstance(ac, dict) else {})
        )
        merged["lowercase_particles"] = [str(x).strip().lower() for x in (merged.get("lowercase_particles") or []) if str(x).strip()]
        merged["ignored_folders"] = [str(x).strip() for x in (merged.get("ignored_folders") or []) if str(x).strip()]
        cr = merged.get("custom_replacements")
        merged["custom_replacements"] = {str(k): str(v) for k, v in cr.items() if str(k)} if isinstance(cr, dict) else {}
        merged["custom_regex_blacklist"] = [str(x).strip() for x in (merged.get("custom_regex_blacklist") or []) if str(x).strip()]
        merged["file_template"] = str(merged.get("file_template") or "").strip()
        merged["catalog_profile"] = str(merged.get("catalog_profile") or "academic_v7").strip()
        return cls(**merged)


def _preset(key: str, name: str, standard: str, description: str, **overrides: Any) -> Dict[str, Any]:
    rules = {**asdict(NamingRuleSet()), "preset": key, "ignored_folders": list(_DEFAULT_IGNORED_FOLDERS), **overrides}
    return {"name": name, "standard": standard, "description": description, "rules": rules}


NAMING_PRESETS: Dict[str, Dict[str, Any]] = {
    "academic_v6": _preset(
        "academic_v6", "Chuẩn Học Thuật KAS V6", "KAS V6",
        "Thư mục `[01] TÊN IN HOA CÓ DẤU`; tệp `Tên Viết Hoa Đầu Chữ - Thông Tin Bổ Sung.ext`; chuẩn hóa NFC & viết tắt học thuật.",
        file_template="{title} - {author}, {year}",
    ),
    "kas_v8_international": _preset(
        "kas_v8_international", "Chuẩn Học Thuật Quốc Tế KAS V8 (ISO 8601 + SemVer)", "KAS V8 / ISO 8601 / Dublin Core",
        "Nâng cấp Chuẩn V6 theo tiêu chuẩn quốc tế: tiếng Việt NFC dễ đọc, ngày chuẩn ISO 8601 (`YYYY-MM-DD`), phiên bản `v1.0`, bảo vệ NTFS/UTF-8 220B & Danh mục V8.",
        file_forbid_date_prefix=False, max_name_length=160, date_format="iso_8601", normalize_dates_to_iso=True,
        version_style="semver", normalize_version_tags=True, max_utf8_bytes=220, max_full_path_length=240,
        file_template="{title} - {author}, {date_or_year}, {version}", catalog_profile="iso_archival_v8",
    ),
    "iso_8601_archival": _preset(
        "iso_8601_archival", "Chuẩn Lưu Trữ Quốc Tế ISO 15489 / ISO 8601 / NARA", "ISO 15489 / ISO 8601 / POSIX",
        "Chuẩn lưu trữ văn thư & bảo tồn số quốc tế: `YYYY-MM-DD_Category_Title_Creator_v1.0.ext`, 100% ASCII POSIX an toàn trên mọi OS & Cloud.",
        folder_index_style="iso_code", folder_case="snake", folder_forbid_underscore=False, file_forbid_date_prefix=False,
        file_case="snake", file_separator="_", file_require_extra_info=False, file_forbid_underscore=False,
        strip_accents=True, max_name_length=128, date_format="iso_8601", require_date_iso=True,
        normalize_dates_to_iso=True, version_style="semver", normalize_version_tags=True, posix_portable_only=True,
        max_utf8_bytes=128, max_full_path_length=240, file_template="{date}_{category_code}_{title}_{author}_{version}",
        catalog_profile="iso_archival_v8",
    ),
    "johnny_decimal": _preset(
        "johnny_decimal", "Chuẩn Phân Loại Hệ Thống Johnny.Decimal", "Johnny.Decimal (XX.YY)",
        "Hệ đánh số phân tầng quốc tế `10-19 Area` / `11 Category` / `11.01 Item`, tối ưu tra cứu nhanh không quá 3 tầng.",
        folder_index_style="johnny_decimal", folder_case="title", file_forbid_index_prefix=False,
        file_forbid_date_prefix=False, file_require_extra_info=False, max_name_length=160, date_format="iso_8601",
        normalize_dates_to_iso=True, version_style="semver", normalize_version_tags=True, max_utf8_bytes=220,
        max_full_path_length=240, file_template="{category_code} {title} - {author}, {date_or_year}",
        catalog_profile="johnny_decimal_v8",
    ),
    "fair_research_data": _preset(
        "fair_research_data", "Chuẩn Dữ Liệu Nghiên Cứu FAIR / DataCite", "FAIR / DataCite / IEEE POSIX",
        "Chuẩn cho tập dữ liệu, mã nguồn nghiên cứu & xuất bản khoa học mở: không khoảng trắng, ASCII POSIX, ngày ISO 8601 & SemVer.",
        folder_require_index_prefix=False, folder_index_style="none", folder_case="kebab", file_forbid_date_prefix=False,
        file_case="kebab", file_separator="-", file_require_extra_info=False, file_forbid_underscore=False,
        strip_accents=True, max_name_length=120, date_format="iso_8601", normalize_dates_to_iso=True,
        version_style="semver", normalize_version_tags=True, posix_portable_only=True, max_utf8_bytes=120,
        max_full_path_length=240, file_template="{date}-{category_code}-{title}-{version}", catalog_profile="posix_flat_v8",
    ),
    "academic_citation_apa": _preset(
        "academic_citation_apa", "Chuẩn Trích Dẫn Học Thuật Quốc Tế (Author-Year-Title)", "APA 7 / Zotero / BibTeX",
        "Đặt tên tài liệu theo chuẩn thư mục nghiên cứu `Author (YYYY) - Title.ext`, tối ưu đồng bộ Zotero, Obsidian & trích dẫn DOI/ISBN.",
        folder_require_index_prefix=False, folder_index_style="none", folder_case="title", file_require_extra_info=False,
        max_name_length=170, date_format="iso_8601", normalize_dates_to_iso=True, version_style="semver",
        normalize_version_tags=True, max_utf8_bytes=230, file_template="{author} ({year}) - {title}",
        catalog_profile="bilingual_academic_v8",
    ),
    "general_clean": _preset(
        "general_clean", "Gọn Sạch Phổ Thông", "Cross-Platform Clean",
        "Không bắt buộc `[STT]` cho thư mục và không ép kiểu chữ; chỉ bắt lỗi khoảng trắng thừa/kép, ký tự cấm, NFD, tên cấm Windows, đuôi viết hoa & rác OS.",
        folder_require_index_prefix=False, folder_index_style="none", folder_case="preserve",
        folder_forbid_underscore=False, file_forbid_index_prefix=False, file_forbid_date_prefix=False,
        file_case="preserve", file_separator="", file_require_extra_info=False, file_forbid_underscore=False,
    ),
    "snake_case_dev": _preset(
        "snake_case_dev", "Kỹ Thuật snake_case", "PEP 8 / POSIX",
        "Không dấu tiếng Việt, chữ thường nối bằng dấu gạch dưới `_` — tối ưu cho kho mã nguồn, bộ dữ liệu nghiên cứu & tự động hóa.",
        folder_require_index_prefix=False, folder_index_style="none", folder_case="snake",
        folder_forbid_underscore=False, file_forbid_date_prefix=False, file_case="snake", file_separator="_",
        file_require_extra_info=False, file_forbid_underscore=False, strip_accents=True, max_name_length=140,
        date_format="iso_8601", max_utf8_bytes=180, max_full_path_length=240, file_template="{title}_{author}_{year}",
        catalog_profile="posix_flat_v8",
    ),
    "kebab_web": _preset(
        "kebab_web", "Chuẩn Xuất Bản kebab-case", "RFC 3986 / Web Slug",
        "Không dấu tiếng Việt, chữ thường nối bằng dấu gạch ngang `-` — phù hợp xuất bản web, tài liệu kỹ thuật & bài viết Markdown.",
        folder_require_index_prefix=False, folder_index_style="none", folder_case="kebab", file_forbid_date_prefix=False,
        file_case="kebab", file_separator="-", file_require_extra_info=False, strip_accents=True, max_name_length=140,
        date_format="iso_8601", max_utf8_bytes=180, max_full_path_length=240, file_template="{title}-{year}",
        catalog_profile="posix_flat_v8",
    ),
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
    for label, path in (("vault", vault_naming_rules_path()), ("global", global_naming_rules_path())):
        if path.exists():
            try:
                return NamingRuleSet.from_dict(json.loads(path.read_text(encoding="utf-8"))), f"{label}:{path}"
            except Exception:
                pass
    key = "general_clean" if (vault_mode or _cfg.effective_vault_mode()) == "general" else "academic_v6"
    return preset_rules(key), f"default:{key}"


def save_naming_rules(rules: NamingRuleSet, scope: str = "vault") -> Path:
    target = global_naming_rules_path() if scope == "global" else vault_naming_rules_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(rules.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(target)
    return target


def reset_naming_rules(scope: str = "vault") -> bool:
    target = global_naming_rules_path() if scope == "global" else vault_naming_rules_path()
    if target.exists():
        target.unlink()
        return True
    return False


def apply_naming_preset(preset_name: str, scope: str = "vault") -> Tuple[NamingRuleSet, Path]:
    rules = preset_rules(preset_name)
    return rules, save_naming_rules(rules, scope=scope)

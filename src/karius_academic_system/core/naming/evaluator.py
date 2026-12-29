"""Rule-based filename/folder evaluator and normalizer (`core/naming/evaluator.py`, CC <= 18)."""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

from karius_academic_system.core import config as _cfg
from karius_academic_system.core.config import GOOGLE_NATIVE_MIMES
from karius_academic_system.core.naming.rules import (
    _ANY_INDEX_PREFIX,
    _INDEX_PATTERNS,
    _RE_CONTROL_OR_ZW,
    _RE_DMY_DATE,
    _RE_INFORMAL_VER,
    _RE_ISO_COMPACT,
    _RE_ISO_DATE,
    _RE_POSIX_SAFE,
    _RE_YMD_SLASH,
    _RE_YYMMDD_PREFIX,
    FOLDER_INDEX_STYLES,
    NAMING_PRESETS,
    RE_DATE_PREFIX,
    RE_EXT,
    RE_FOLDER_V6,
    RE_NUM_PREFIX,
    RE_STT_PREFIX,
    NamingRuleSet,
    extract_and_normalize_dates,
    extract_and_normalize_version,
    get_active_naming_rules,
    is_tech_exception,
    is_windows_reserved_name,
    preset_rules,
    split_ext,
    title_case_vn,
    truncate_utf8_bytes,
    utf8_byte_length,
)
from karius_academic_system.core.utils import nfc, strip_accents


def _is_cased_alpha(ch: str) -> bool:
    return ch.isalpha() and ch.lower() != ch.upper()


def _merged_acronyms(rules: NamingRuleSet) -> Dict[str, str]:
    return {**_cfg.CONFIG.get("acronyms_upper", {}), **{k.lower(): v for k, v in rules.acronyms_upper.items()}}


def _merged_lowercase_words(rules: NamingRuleSet) -> set[str]:
    return (
        set(_cfg.CONFIG.get("lowercase_prefix_words", []))
        | set(_cfg.CONFIG.get("title_exceptions", []))
        | {w.lower() for w in rules.lowercase_particles}
    )


def _to_slug_case(text: str, sep: str, do_strip_accents: bool = True) -> str:
    s = (strip_accents(text) if do_strip_accents else text).lower()
    s = re.sub(
        r"(?<![a-z0-9])v(\d+)\.(\d+)(?:\.(\d+))?(?![a-z0-9])",
        lambda m: f"v{m.group(1)}semverdot{m.group(2)}" + (f"semverdot{m.group(3)}" if m.group(3) else ""),
        s,
    )
    cleaned = re.sub(r"\.(?!\d)", " ", re.sub(r"[^\w\s.-]+", " ", s, flags=re.UNICODE))
    return re.sub(r"[\s_\-]+", sep, cleaned).strip(sep).replace("semverdot", ".")


def _transform_case(text: str, case_mode: str, acronyms: Dict[str, str], do_strip_accents: bool = False) -> str:
    s = strip_accents(text) if do_strip_accents else text
    if case_mode == "title":
        return title_case_vn(s, acronyms=acronyms)
    if case_mode == "sentence":
        c = re.sub(r"\s{2,}", " ", s.strip())
        return (c[:1].upper() + c[1:].lower()) if c else c
    if case_mode in {"snake", "kebab"}:
        return _to_slug_case(s, "_" if case_mode == "snake" else "-", do_strip_accents=do_strip_accents)
    return s.upper() if case_mode == "upper" else (s.lower() if case_mode == "lower" else s)


def _format_index_prefix(num_str: str, style: str) -> str:
    clean, digits = num_str.strip(), re.sub(r"\D", "", num_str.strip()) or "01"
    if style == "johnny_decimal":
        return f"{clean} " if re.match(r"^\d{2}(?:-\d{2}|\.\d{2})$", clean) else f"{digits.zfill(2)} "
    if style == "iso_code":
        return f"{clean}_" if re.match(r"^[A-Z]{2,5}-\d{2,3}(?:\.\d{2})?$", clean) else f"CAT-{digits.zfill(2)}_"
    return {
        "bracket_2": f"[{digits.zfill(2)}] ",
        "bracket_3": f"[{digits.zfill(3)}] ",
        "dot_2": f"{digits.zfill(2)}. ",
        "dash_2": f"{digits.zfill(2)} - ",
    }.get(style, "")


def _is_ignored_folder(name: str, parent_path: str, rules: NamingRuleSet) -> bool:
    ignored = {x.lower() for x in rules.ignored_folders}
    return name.lower() in ignored or name.startswith(".") or any(seg.lower() in ignored for seg in parent_path.split("/"))


def _check_title_case(main: str, rules: NamingRuleSet) -> List[Tuple[str, str, str]]:
    low_allowed = _merged_lowercase_words(rules)
    for w in (x for x in re.split(r"\s+", main) if x):
        core = w.strip("()[]{}\"'“”‘’,.;:!?«»+-")
        low = core.lower()
        if not core or low in low_allowed or strip_accents(low) in low_allowed:
            continue
        if re.match(r"^\([a-z][+-]?\)$", w.strip()) or re.match(r"^(?:e-[A-Z]|i[A-Z])", core) or re.match(r"^v\d+(?:\.\d+)*$", low):
            continue
        if _is_cased_alpha(core[0]) and not core[0].isupper():
            return [("CẢNH BÁO", "CHUA_TITLE_CASE", "Tên chính nên viết hoa chữ cái đầu mỗi từ")]
    return []


def _check_case_issues(text: str, main: str, case_mode: str, is_folder: bool, rules: NamingRuleSet) -> List[Tuple[str, str, str]]:
    label = "Tên thư mục" if is_folder else "Tên tệp"
    letters = [c for c in text if _is_cased_alpha(c)]
    if case_mode == "upper" and letters and any(c.islower() for c in letters):
        return [("LỖI" if is_folder else "CẢNH BÁO", "CHUA_IN_HOA", f"{label} phải viết IN HOA" + (" toàn bộ" if is_folder else ""))]
    if case_mode == "lower" and letters and any(c.isupper() for c in letters):
        return [("CẢNH BÁO", "CHUA_CHU_THUONG", f"{label} phải viết chữ thường")]
    if case_mode == "snake" and text:
        pat = r"^[a-z0-9]+(?:_[a-z0-9]+)*$" if is_folder else r"^[a-z0-9]+(?:[._-][a-z0-9]+)*$"
        if not re.match(pat, text):
            return [("CẢNH BÁO", "CHUA_SNAKE_CASE", f"{label} phải theo chuẩn `snake_case`")]
    if case_mode == "kebab" and text:
        pat = r"^[a-z0-9]+(?:-[a-z0-9]+)*$" if is_folder else r"^[a-z0-9]+(?:[.-][a-z0-9]+)*$"
        if not re.match(pat, text):
            return [("CẢNH BÁO", "CHUA_KEBAB_CASE", f"{label} phải theo chuẩn `kebab-case`")]
    if not is_folder and case_mode == "title":
        return _check_title_case(main, rules)
    if not is_folder and case_mode == "sentence":
        first_alpha = next((c for c in main if _is_cased_alpha(c)), "")
        if first_alpha and not first_alpha.isupper():
            return [("CẢNH BÁO", "CHUA_VIET_HOA_DAU_CAU", "Chữ cái đầu câu cần viết hoa")]
    return []


def _collect_common_issues(name: str, parent_path: str, rules: NamingRuleSet) -> List[Tuple[str, str, str]]:
    byte_len = utf8_byte_length(name)
    full_len = (len(parent_path.rstrip("/")) + 1 + len(name)) if parent_path else 0
    bad_chars = sorted({ch for ch in rules.forbidden_chars if ch in name})
    checks = (
        (rules.forbid_control_chars and bool(_RE_CONTROL_OR_ZW.search(name)), "LỖI", "KY_TU_DIEU_KHIEN", "Chứa ký tự điều khiển hoặc ký tự vô hình Unicode (zero-width/BOM)"),
        (rules.forbid_edge_spaces and name != name.strip(), "LỖI", "KHOANG_TRANG_THUA", "Có khoảng trắng ở đầu/cuối tên"),
        (rules.forbid_trailing_dot_space and name.endswith((".", " ")), "LỖI", "CHAM_HOAC_KHOANG_TRANG_CUOI", "Tên kết thúc bằng dấu chấm `.` hoặc khoảng trắng (gây lỗi trên Windows NTFS)"),
        (rules.forbid_double_spaces and "  " in name, "LỖI", "KHOANG_TRANG_DOI", "Có hai khoảng trắng liên tiếp"),
        (rules.unicode_nfc and name != nfc(name), "CẢNH BÁO", "UNICODE_NFD", "Tên dùng Unicode tổ hợp (NFD) — nên chuẩn hóa NFC (W3C/Unicode UAX #15)"),
        (rules.forbid_windows_reserved and is_windows_reserved_name(name), "LỖI", "TEN_CAM_WINDOWS", "Trùng tên thiết bị dành riêng của Windows (CON/PRN/AUX/NUL/COM1..9/LPT1..9)"),
        (rules.max_name_length > 0 and len(name) > rules.max_name_length, "CẢNH BÁO", "TEN_QUA_DAI", f"Độ dài tên ({len(name)}) vượt giới hạn {rules.max_name_length} ký tự"),
        (rules.max_utf8_bytes > 0 and byte_len > rules.max_utf8_bytes, "CẢNH BÁO", "VUOT_GIOI_HAN_BYTE_UTF8", f"Kích thước UTF-8 ({byte_len}B) vượt ngưỡng an toàn {rules.max_utf8_bytes}B"),
        (bool(parent_path) and rules.max_full_path_length > 0 and full_len > rules.max_full_path_length, "GỢI Ý", "DUONG_DAN_QUA_DAI", f"Đường dẫn đầy đủ ({full_len} ký tự) vượt ngưỡng an toàn Windows MAX_PATH ({rules.max_full_path_length})"),
        (bool(bad_chars), "LỖI", "KY_TU_CAM", f"Chứa ký tự bị cấm: {' '.join(bad_chars)}"),
        (rules.strip_accents and name != strip_accents(name), "CẢNH BÁO", "CO_DAU_TIENG_VIET", "Quy tắc hiện tại yêu cầu tên không dấu tiếng Việt"),
        (rules.posix_portable_only and bool(name) and not _RE_POSIX_SAFE.match(name), "CẢNH BÁO", "KHONG_CHUAN_POSIX", "Chỉ cho phép ký tự POSIX IEEE 1003.1 (`A-Z`, `a-z`, `0-9`, `.`, `_`, `-`)"),
    )
    issues = [(sev, code, desc) for cond, sev, code, desc in checks if cond]
    for pat in rules.custom_regex_blacklist:
        try:
            if re.search(pat, name):
                issues.append(("CẢNH BÁO", "VI_PHAM_REGEX_TUY_CHINH", f"Khớp mẫu cấm tùy chỉnh `{pat}`"))
        except re.error:
            pass
    return issues


def _evaluate_folder_issues(stripped: str, rules: NamingRuleSet) -> List[Tuple[str, str, str]]:
    issues: List[Tuple[str, str, str]] = []
    body = stripped
    if rules.folder_require_index_prefix and rules.folder_index_style != "none":
        if m := _INDEX_PATTERNS.get(rules.folder_index_style, RE_FOLDER_V6).match(stripped):
            body = m.group(2)
        else:
            issues.append(("LỖI", "THIEU_STT", f"Thư mục phải có tiền tố đúng mẫu `{FOLDER_INDEX_STYLES[rules.folder_index_style]['example']}`"))
            body = _ANY_INDEX_PREFIX.sub("", stripped)
    if rules.folder_forbid_underscore and "_" in body:
        issues.append(("LỖI", "GACH_DUOI", "Không dùng dấu gạch dưới `_` trong tên thư mục"))
    issues.extend(_check_case_issues(body, body, rules.folder_case, True, rules))
    return issues


def _evaluate_file_issues(name: str, stripped: str, mime: str, rules: NamingRuleSet) -> List[Tuple[str, str, str]]:
    base, ext = split_ext(stripped, mime)
    ext_m = RE_EXT.search(name) if mime in GOOGLE_NATIVE_MIMES else None
    checks = (
        (rules.forbid_trailing_dot_space and bool(base) and base.endswith((".", " ")), "LỖI", "CHAM_HOAC_KHOANG_TRANG_CUOI", "Phần tên gốc trước đuôi tệp kết thúc bằng dấu chấm hoặc khoảng trắng"),
        (rules.lowercase_extension and bool(ext) and ext != ext.lower(), "LỖI", "DUOI_VIET_HOA", f"Đuôi tệp phải viết thường (`.{ext}` → `.{ext.lower()}`)"),
        (bool(ext_m and ext_m.group(1).lower() in {"docx", "xlsx", "pptx", "pdf", "doc", "xls", "ppt", "gdoc", "gsheet"}), "CẢNH BÁO", "DUOI_THUA_GOOGLE", "Tệp Google gốc/Shortcut không nên có phần mở rộng"),
        (rules.file_forbid_underscore and "_" in base, "CẢNH BÁO", "GACH_DUOI", "Nên thay dấu gạch dưới `_` bằng khoảng trắng"),
        (rules.file_require_extra_info and bool(rules.file_separator) and rules.file_separator not in base, "GỢI Ý", "THIEU_THONG_TIN_BO_SUNG", f"Chưa có phần phân cách `{rules.file_separator}Thông Tin Bổ Sung`"),
        (rules.require_date_iso and not (_RE_ISO_DATE.search(base) or (rules.date_format == "iso_compact" and _RE_ISO_COMPACT.search(base))), "CẢNH BÁO", "THIEU_NGAY_ISO8601", "Chuẩn lưu trữ yêu cầu ngày định dạng ISO 8601 (`YYYY-MM-DD`)"),
        (rules.normalize_dates_to_iso and bool(_RE_DMY_DATE.search(base) or _RE_YMD_SLASH.search(base) or _RE_YYMMDD_PREFIX.match(base)), "CẢNH BÁO", "NGAY_CHUA_CHUAN_ISO", "Ngày tháng chưa theo chuẩn quốc tế ISO 8601 (`YYYY-MM-DD`)"),
        (rules.normalize_version_tags and bool(_RE_INFORMAL_VER.search(base)), "GỢI Ý", "PHIEN_BAN_CHUA_CHUAN", "Nhãn phiên bản nên chuẩn hóa theo SemVer (`v1.0`, `v2.1`)"),
    )
    issues = [(sev, code, desc) for flag, sev, code, desc in checks if flag]
    if rules.file_forbid_index_prefix and RE_STT_PREFIX.match(base):
        issues.append(("LỖI", "TIEN_TO_STT", "Tên tệp không được bắt đầu bằng `[STT]`"))
    elif rules.file_forbid_date_prefix and RE_DATE_PREFIX.match(base):
        issues.append(("LỖI", "TIEN_TO_NGAY", "Tên tệp không được bắt đầu bằng chuỗi ngày `YYMMDD_`"))
    elif rules.file_forbid_index_prefix and RE_NUM_PREFIX.match(base) and "_" in base[:5]:
        issues.append(("CẢNH BÁO", "TIEN_TO_SO", "Tên tệp bắt đầu bằng số thứ tự kiểu cũ"))
    main = base.split(rules.file_separator, 1)[0] if (rules.file_separator and rules.file_separator in base) else base
    issues.extend(_check_case_issues(base, main, rules.file_case, False, rules))
    if rules.file_separator == " - " and re.search(r"\s-\S|\S-\s", base) and " - " not in base:
        issues.append(("CẢNH BÁO", "PHAN_CACH_SAI", "Dấu phân cách phải là ` - ` (có khoảng trắng hai bên)"))
    return issues


def evaluate_name_with_rules(
    name: str, *, is_folder: bool, mime: str = "", parent_path: str = "", rules: Optional[NamingRuleSet] = None
) -> List[Tuple[str, str, str]]:
    """Kiểm tra tên tệp/thư mục theo `NamingRuleSet` chuẩn quốc tế (trả về danh sách `(mức độ, mã, mô tả)`)."""
    if rules is None:
        rules, _ = get_active_naming_rules()
    if (is_folder and _is_ignored_folder(name, parent_path, rules)) or (not is_folder and is_tech_exception(parent_path, name)):
        return []
    if not is_folder and name == "TongQuan.md" and rules.preset in {"academic_v6", "kas_v8_international"}:
        return [("CẢNH BÁO", "TEP_HE_THONG_CU", "Tệp `TongQuan.md` cũ — cần chuẩn hóa thành `Tổng Quan Hệ Thống - <Tên Thư Mục>.md`")]
    issues = _collect_common_issues(name, parent_path, rules)
    stripped = name.strip()
    if is_folder:
        issues.extend(_evaluate_folder_issues(stripped, rules))
    else:
        issues.extend(_evaluate_file_issues(name, stripped, mime, rules))
    return issues


def check_folder_name(name: str, parent_path: str = "") -> List[Tuple[str, str, str]]:
    if parent_path.endswith(".obsidian") or "/.obsidian" in parent_path or name.startswith("."):
        return []
    if "[00] TỔNG QUAN/[03] QUẢN LÝ" in parent_path and name in {"tests", "__pycache__", "scripts", "releases", "docs"}:
        return []
    return evaluate_name_with_rules(name, is_folder=True, parent_path=parent_path, rules=preset_rules("academic_v6"))


def check_file_name(name: str, mime: str = "", parent_path: str = "") -> List[Tuple[str, str, str]]:
    return evaluate_name_with_rules(name, is_folder=False, mime=mime, parent_path=parent_path, rules=preset_rules("academic_v6"))


def safe_fix_name(name: str, is_folder: bool, mime: str = "") -> str:
    """Sửa an toàn các lỗi hình thức cơ bản (khoảng trắng, gạch dưới, đuôi viết hoa, tiền tố [STT])."""
    new = nfc(name).strip()
    if new.startswith("- "):
        return name
    new = re.sub(r"\s{2,}", " ", new)
    if is_folder:
        if m := re.match(r"^\[(\d{1,3})\]\s*(.*)$", new):
            stt, body = m.group(1).zfill(2), re.sub(r"\s*_+\s*", " ", m.group(2)).strip().upper()
            return f"[{stt}] {body}" if body else new
        return new
    if mime in GOOGLE_NATIVE_MIMES and (m_ext := RE_EXT.search(new)) and m_ext.group(1).lower() in {"pdf", "docx", "xlsx", "pptx", "doc", "xls", "ppt"}:
        new = new[: m_ext.start()].strip()
    base, ext = split_ext(new, mime)
    if "_" in base and not RE_DATE_PREFIX.match(base):
        base = re.sub(r"\s*_+\s*", " ", base).strip()
    if re.search(r"\s-\S|\S-\s", base):
        base = re.sub(r"\s+-\s*|\s*-\s+", " - ", base)
    base = re.sub(r"\s{2,}", " ", base).strip()
    return f"{base}.{ext.lower()}" if ext else base


def _finalize_normalized(base: str, ext: str, *, is_folder: bool, mime: str, rules: NamingRuleSet) -> str:
    if rules.forbid_trailing_dot_space:
        base = base.rstrip(". ")
    if rules.forbid_windows_reserved and is_windows_reserved_name(base):
        base = f"{base}_{'dir' if is_folder else 'file'}"
    ext_out = ext.lower() if (ext and rules.lowercase_extension) else ext
    out = f"{base}.{ext_out}" if ext_out else base
    if rules.max_name_length > 0 and len(out) > rules.max_name_length:
        reserve = len(ext_out) + 1 if ext_out else 0
        out = base[: max(8, rules.max_name_length - reserve)].rstrip(" .-_") + (f".{ext_out}" if ext_out else "")
    if rules.max_utf8_bytes > 0:
        cur_b, cur_e = (out, "") if is_folder else split_ext(out, mime)
        out = truncate_utf8_bytes(cur_b, cur_e, rules.max_utf8_bytes)
    return out


def _preprocess_raw_name(name: str, rules: NamingRuleSet) -> str:
    new = _RE_CONTROL_OR_ZW.sub("", name) if rules.forbid_control_chars else name
    new = nfc(new) if rules.unicode_nfc else new
    new = new.strip() if rules.forbid_edge_spaces else new
    if new.startswith("- "):
        return new
    for src, dst in rules.custom_replacements.items():
        if src:
            new = new.replace(src, dst)
    for ch in rules.forbidden_chars:
        if ch in new:
            new = new.replace(ch, " ")
    if rules.forbid_double_spaces:
        new = re.sub(r"\s{2,}", " ", new).strip()
    return new


def _normalize_folder_name(new: str, mime: str, acronyms: Dict[str, str], do_strip: bool, rules: NamingRuleSet) -> str:
    m = _ANY_INDEX_PREFIX.match(new)
    num_str = next((g for g in (m.groups() if m else ()) if g), "")
    body = (new[m.end() :].strip() if m else new).rstrip(". " if rules.forbid_trailing_dot_space else "")
    if rules.folder_forbid_underscore:
        body = re.sub(r"\s*_+\s*", " ", body).strip()
    if rules.normalize_dates_to_iso and rules.date_format != "none":
        body, _ = extract_and_normalize_dates(body, target_format=rules.date_format)
    body = _transform_case(body, rules.folder_case, acronyms, do_strip_accents=do_strip)
    if rules.posix_portable_only:
        sep = "-" if rules.folder_case == "kebab" else "_"
        body = re.sub(r"[^A-Za-z0-9._-]+", sep, strip_accents(body)).strip(sep)
    if rules.folder_require_index_prefix and rules.folder_index_style != "none" and num_str:
        out = _format_index_prefix(num_str, rules.folder_index_style) + body if body else new
    elif num_str and not rules.folder_require_index_prefix and rules.folder_case in {"preserve", "upper", "title"}:
        out = f"{new[:m.end()]}{body}" if m else body
    else:
        out = body or new
    return _finalize_normalized(out, "", is_folder=True, mime=mime, rules=rules)


def _apply_file_case(base: str, acronyms: Dict[str, str], do_strip: bool, rules: NamingRuleSet) -> str:
    if rules.file_case in {"snake", "kebab"}:
        iso_tokens: List[str] = []
        if rules.file_case == "snake" and rules.date_format == "iso_8601":
            def _stash_iso(match: re.Match[str]) -> str:
                iso_tokens.append(match.group(0))
                return f"ISODATE{len(iso_tokens) - 1}TOKEN"
            base = _RE_ISO_DATE.sub(_stash_iso, base)
        base = _transform_case(base, rules.file_case, acronyms, do_strip_accents=True)
        for idx_tok, val_tok in enumerate(iso_tokens):
            base = base.replace(f"isodate{idx_tok}token", val_tok)
        return base
    if rules.file_case != "preserve":
        if rules.file_separator and rules.file_separator in base:
            p1, p2 = base.split(rules.file_separator, 1)
            right = strip_accents(p2.strip()) if do_strip else p2.strip()
            return _transform_case(p1, rules.file_case, acronyms, do_strip_accents=do_strip) + rules.file_separator + right
        return _transform_case(base, rules.file_case, acronyms, do_strip_accents=do_strip)
    return strip_accents(base) if do_strip else base


def _normalize_file_name(new: str, mime: str, acronyms: Dict[str, str], do_strip: bool, rules: NamingRuleSet) -> str:
    if mime in GOOGLE_NATIVE_MIMES and (m_ext := RE_EXT.search(new)) and m_ext.group(1).lower() in {"pdf", "docx", "xlsx", "pptx", "doc", "xls", "ppt"}:
        new = new[: m_ext.start()].strip()
    base, ext = split_ext(new, mime)
    if rules.forbid_trailing_dot_space:
        base = base.rstrip(". ")
    if rules.file_forbid_index_prefix and RE_STT_PREFIX.match(base):
        base = RE_STT_PREFIX.sub("", base).strip()
    if rules.normalize_dates_to_iso and rules.date_format != "none":
        base, _ = extract_and_normalize_dates(base, target_format=rules.date_format)
    if rules.normalize_version_tags and rules.version_style != "none":
        base, _ = extract_and_normalize_version(base, style=rules.version_style)
    if rules.file_forbid_underscore and "_" in base and not RE_DATE_PREFIX.match(base):
        base = re.sub(r"\s*_+\s*", " ", base).strip()
    if rules.file_separator == " - " and re.search(r"\s-\S|\S-\s", base):
        base = re.sub(r"\s+-\s*|\s*-\s+", " - ", base)
    base = _apply_file_case(base, acronyms, do_strip, rules)
    if rules.posix_portable_only:
        sep = "-" if rules.file_case == "kebab" else "_"
        base = re.sub(rf"{re.escape(sep)}{{2,}}", sep, re.sub(r"[^A-Za-z0-9._-]+", sep, strip_accents(base))).strip(sep + ".")
    if rules.forbid_double_spaces:
        base = re.sub(r"\s{2,}", " ", base).strip()
    return _finalize_normalized(base, ext, is_folder=False, mime=mime, rules=rules)


def normalize_name_with_rules(
    name: str, *, is_folder: bool, mime: str = "", rules: Optional[NamingRuleSet] = None
) -> str:
    """Đề xuất tên chuẩn hóa theo `NamingRuleSet` chuẩn quốc tế (bảo toàn đuôi, an toàn NTFS/POSIX/UTF-8)."""
    if rules is None:
        rules, _ = get_active_naming_rules()
    new = _preprocess_raw_name(name, rules)
    if new.startswith("- "):
        return name
    acronyms = _merged_acronyms(rules)
    do_strip = rules.strip_accents or rules.posix_portable_only
    if is_folder:
        return _normalize_folder_name(new, mime, acronyms, do_strip, rules)
    return _normalize_file_name(new, mime, acronyms, do_strip, rules)


def render_name_from_metadata(
    metadata: Dict[str, Any], *, ext: str = "", is_folder: bool = False, mime: str = "", rules: Optional[NamingRuleSet] = None
) -> str:
    """Kết xuất tên tệp/thư mục có cấu trúc từ siêu dữ liệu trích xuất theo `rules.file_template`."""
    if rules is None:
        rules, _ = get_active_naming_rules()
    keys = ("title", "author", "date_iso", "year", "version", "category_code", "doc_type", "language", "identifier", "extra")
    vals = {k: str(metadata.get(k) or "").strip() for k in keys}
    title, author, date_iso, version = vals["title"], vals["author"], vals["date_iso"], vals["version"]
    year = vals["year"] or (date_iso[:4] if len(date_iso) >= 4 else "")
    date_or_year, cat_code, extra = date_iso or year, vals["category_code"], vals["extra"]

    if is_folder:
        raw = f"{cat_code} {title or extra or 'Untitled'}" if (cat_code and rules.folder_index_style in {"johnny_decimal", "iso_code"}) else (title or extra or "Untitled")
        return normalize_name_with_rules(raw, is_folder=True, mime=mime, rules=rules)

    template = (rules.file_template or "").strip()
    if not template:
        if rules.file_separator == " - ":
            extra_parts = [p for p in (author, date_or_year, version, extra) if p]
            raw_base = f"{title} - {', '.join(extra_parts)}" if (title and extra_parts) else (title or extra or "Untitled")
        else:
            parts = [p for p in (date_iso, cat_code, title, author, year if not date_iso else "", version) if p]
            raw_base = (rules.file_separator or "_").join(parts) if parts else (title or "untitled")
    else:
        slots = {**vals, "date": date_iso, "year": year, "date_or_year": date_or_year, "lang": vals["language"].lower(), "language": vals["language"].lower(), "id": vals["identifier"]}
        rendered = template
        for k, v in slots.items():
            rendered = rendered.replace("{" + k + "}", v)
        for pat, rep in ((r"\(\s*\)|\[\s*\]", ""), (r",\s*,+", ", "), (r"-\s*,", "- "), (r"^\s*[-_,./:\s]+|[-_,./:\s]+\s*$", ""), (r"\s+-\s*$", ""), (r"_{2,}", "_"), (r"-{2,}", "-"), (r"\s{2,}", " ")):
            rendered = re.sub(pat, rep, rendered)
        raw_base = rendered.strip() or title or "Untitled"
    clean_ext = ext.lstrip(".").lower() if (ext and rules.lowercase_extension) else ext.lstrip(".")
    return normalize_name_with_rules(f"{raw_base}.{clean_ext}" if clean_ext else raw_base, is_folder=False, mime=mime, rules=rules)


def preview_naming(
    name: str, *, is_folder: bool = False, mime: str = "", parent_path: str = "", rules: Optional[NamingRuleSet] = None
) -> Dict[str, Any]:
    if rules is None:
        rules, _ = get_active_naming_rules()
    issues = evaluate_name_with_rules(name, is_folder=is_folder, mime=mime, parent_path=parent_path, rules=rules)
    suggested = normalize_name_with_rules(name, is_folder=is_folder, mime=mime, rules=rules)
    return {
        "original": name,
        "suggested": suggested,
        "changed": suggested != name,
        "compliant": not issues,
        "preset": rules.preset,
        "standard": NAMING_PRESETS.get(rules.preset, {}).get("standard", "Custom"),
        "is_folder": is_folder,
        "utf8_bytes": utf8_byte_length(suggested),
        "issues": [{"severity": s, "code": c, "description": d} for s, c, d in issues],
    }

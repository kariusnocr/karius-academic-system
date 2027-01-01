"""Catalog naming profiles (V7/V8), international taxonomy, and canonical `render_citation_filename()`."""

from __future__ import annotations

import collections
import re
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple, Union

from karius_academic_system.core import config as _cfg
from karius_academic_system.core.config import FOLDER_MIME, catalog_policy, is_in_danh_sach_tree
from karius_academic_system.core.models import CatalogDecision
from karius_academic_system.core.naming.evaluator import normalize_name_with_rules, render_name_from_metadata
from karius_academic_system.core.naming.rules import (
    SHEET_PREFIX,
    NamingRuleSet,
    catalog_folder_for_path,
    get_active_naming_rules,
    title_case_vn,
)
from karius_academic_system.core.utils import nfc, strip_accents

CATALOG_NAMING_PROFILES: Dict[str, Dict[str, Any]] = {
    k: {"name": n, "standard": st, "example": ex, "description": desc}
    for k, n, st, ex, desc in (
        ("academic_v7", "Chuẩn Danh Mục Học Thuật KAS V7", "KAS V7 (Zero-Collision)", "Danh Mục Hệ Thống - Triết Học Phương Tây, Sách", "Đặt tên bảng danh mục tiếng Việt chuẩn hóa duy nhất 1 dấu ` - `, tự động chống trùng bằng ngữ cảnh cha."),
        ("iso_archival_v8", "Chuẩn Danh Mục Lưu Trữ Quốc Tế ISO 15489 / Dublin Core (V8)", "ISO 15489 / Dublin Core / DDC", "CAT-COL.PHI-01 - Triết Học Phương Tây, Sách", "Gắn mã định danh phân cấp quốc tế `CAT-<AREA>.<DOMAIN>-<STT>` kết hợp tên chuẩn hóa NFC & chống trùng 100%."),
        ("johnny_decimal_v8", "Chuẩn Danh Mục Phân Tầng Johnny.Decimal (V8)", "Johnny.Decimal (XX.YY)", "51.01 Triết Học Phương Tây, Sách", "Hệ đánh số thập phân 2 tầng `Area.Category` quốc tế giúp định vị nhanh mọi danh mục chỉ bằng mã số."),
        ("bilingual_academic_v8", "Chuẩn Danh Mục Song Ngữ Học Thuật Quốc Tế (V8)", "Bilingual Academic / DDC", "Catalog [COL-PHI · DDC 100] - Triết Học Phương Tây", "Hiển thị đồng thời mã phân loại học thuật + mã thập phân Dewey (DDC) và tên danh mục chuẩn hóa."),
        ("posix_flat_v8", "Chuẩn Danh Mục Máy Đọc POSIX / FAIR / S3 (V8)", "IEEE POSIX / FAIR / S3", "cat_col_phi_01_triet_hoc_phuong_tay", "Tên danh mục thuần ASCII không dấu, không khoảng trắng, tối ưu cho đồng bộ S3/R2, CI/CD và xuất bản dữ liệu mở."),
    )
}

KAS_ROOT_AREA_MAP: List[Tuple[Tuple[str, ...], str, int, str, str]] = [
    (("tong quan", "quan tri", "danh sach", "nhat ki", "quan ly"), "SYS", 0, "Quản Trị Hệ Thống", "System Administration"),
    (("hoc thuat", "dai hoc", "cao hoc", "pho thong", "chung chi"), "ACA", 10, "Học Thuật", "Academic"),
    (("nghien cuu", "linh vuc", "lien nganh", "du an"), "RES", 20, "Nghiên Cứu", "Research"),
    (("sang tac", "tho", "van", "trich dan"), "CRE", 30, "Sáng Tác", "Creative Writing"),
    (("bien tap", "ghi chep", "ocr sach"), "EDT", 40, "Biên Tập & Số Hóa", "Editorial & Digitization"),
    (("suu tam", "sach", "tai lieu", "khoa hoc", "am nhac"), "COL", 50, "Sưu Tầm & Thư Viện", "Collection & Library"),
    (("dong bo", "obsidian", "sync"), "SYN", 60, "Đồng Bộ Đa Thiết Bị", "Cross-Device Sync"),
    (("kiem tra", "nhap du lieu", "trung lap", "rac he thong"), "QAR", 70, "Kiểm Tra & Cách Ly", "Audit & Quarantine"),
]

INTERNATIONAL_DOMAIN_TAXONOMY: List[Dict[str, Any]] = [
    {"code": c, "ddc": d, "vi": vi, "en": en, "keywords": tuple(kws.split("|")), "default_route": rt}
    for c, d, vi, en, kws, rt in (
        ("PHI", "100", "Triết Học", "Philosophy", "triet hoc|sieu hinh|nhan thuc luan|logic|dao duc hoc|my hoc|hien sinh|hien tuong|bien chung|kant|hegel|spinoza|plato|aristotle|descartes|nietzsche|heidegger|philosophy|metaphysics|epistemology", "[05] SƯU TẦM/[01] SÁCH/[01] TRIẾT HỌC"),
        ("OCC", "130", "Huyền Học & Cổ Học", "Esoteric & Divination", "huyen hoc|kinh dich|tu vi|phong thuy|phi tinh|bat tu|chiem tinh|tarot|tuong phap|dich ly|co hoc", "[05] SƯU TẦM/[01] SÁCH/[06] HUYỀN HỌC"),
        ("PSY", "150", "Tâm Lý Học", "Psychology", "tam ly|phan tam|freud|jung|adler|lacan|hanh vi|nhan cach|tam than|psychology|cognitive|psychotherapy", "[05] SƯU TẦM/[01] SÁCH/[05] TÂM LÝ HỌC"),
        ("REL", "200", "Tôn Giáo – Tín Ngưỡng", "Religion & Theology", "ton giao|tin nguong|phat giao|cong giao|kito|hoi giao|kinh thanh|kinh phat|thien tong|dao giao|nho giao|theology|buddhism", "[05] SƯU TẦM/[01] SÁCH/[07] TÔN GIÁO"),
        ("SOC", "300", "Khoa Học Xã Hội & Nhân Học", "Social Sciences", "xa hoi hoc|nhan hoc|chinh tri|van hoa|sociology|anthropology|politics", "[05] SƯU TẦM/[01] SÁCH"),
        ("ECO", "330", "Kinh Tế & Quản Trị", "Economics & Management", "kinh te|tai chinh|quan tri|marketing|chung khoan|dau tu|economics|finance|business|management", "[05] SƯU TẦM/[01] SÁCH/[04] KINH TẾ"),
        ("LAW", "340", "Luật Học & Pháp Lý", "Law & Jurisprudence", "luat|phap ly|hien phap|dan su|hinh su|law|legal", "[05] SƯU TẦM/[01] SÁCH"),
        ("EDU", "370", "Giáo Dục & Học Thuật", "Education", "giao duc|su pham|de thi|luyen thi|thpt|dai hoc|cao hoc|hoc phan|education", "[01] HỌC THUẬT"),
        ("LNG", "400", "Ngôn Ngữ & Ngoại Ngữ", "Languages & Linguistics", "ngon ngu|tieng anh|tieng trung|tieng phap|tieng duc|tieng nhat|ielts|toefl|toeic|hsk|vstep|linguistics|grammar|vocabulary", "[01] HỌC THUẬT/[04] CHỨNG CHỈ"),
        ("MAT", "510", "Toán Học", "Mathematics", "toan|giai tich|dai so|hinh hoc|xac suat|thong ke|tich phan|ham so|mathematics|calculus|algebra|statistics", "[01] HỌC THUẬT"),
        ("SCI", "500", "Khoa Học Tự Nhiên", "Natural Sciences", "vat ly|vat li|hoa hoc|sinh hoc|thien van|luong tu|physics|chemistry|biology|science", "[05] SƯU TẦM/[01] SÁCH"),
        ("MED", "610", "Y Học & Sức Khỏe", "Medicine & Health", "y hoc|suc khoe|giai phau|benh hoc|duoc hoc|dong y|dinh duong|anatomy|medical|medicine|clinical|physiology|pathology|netter", "[05] SƯU TẦM/[01] SÁCH/[14] SỨC KHOẺ - Y HỌC"),
        ("TEC", "004", "Công Nghệ & Khoa Học Máy Tính", "Technology & Computing", "cong nghe|may tinh|lap trinh|tri tue nhan tao|python|du lieu|machine learning|deep learning|software|computer|algorithm|ai|mcp|rag", "[02] NGHIÊN CỨU"),
        ("ART", "700", "Nghệ Thuật & Âm Nhạc", "Arts & Music", "am nhac|nghe thuat|hoi hoa|kien truc|dien anh|music|art|cinema", "[05] SƯU TẦM/[04] ÂM NHẠC"),
        ("LIT", "800", "Văn Học & Sáng Tác", "Literature", "van hoc|tieu thuyet|truyen|tho|thi tap|ngu van|literature|novel|poetry", "[05] SƯU TẦM/[01] SÁCH/[03] VĂN HỌC"),
        ("HIS", "900", "Lịch Sử & Địa Lý", "History & Geography", "lich su|su hoc|dia li|dia ly|co dai|trung dai|history|geography", "[05] SƯU TẦM/[01] SÁCH/[02] LỊCH SỬ"),
    )
]


def render_citation_filename(
    author: Union[str, Sequence[str]],
    year: Union[int, str, None],
    title: str,
    ext: str = ".pdf",
    *,
    template: Optional[str] = None,
    rules: Optional[NamingRuleSet] = None,
) -> str:
    """Single canonical citation filename normalizer `(author, year, title, ext) -> str`."""
    author_str = (str(author[0]).strip() if author else "") if isinstance(author, (list, tuple)) else str(author or "").strip()
    clean_author = author_str or "Khuyết Danh"
    year_str = str(year).strip() if year not in (None, "", 0) else ""
    clean_title = str(title or "").strip() or "Tài Liệu"
    clean_ext = str(ext or "").strip().lstrip(".")

    active_rules = rules if rules is not None else get_active_naming_rules()[0]
    eff_rules = NamingRuleSet.from_dict({**active_rules.to_dict(), "file_template": template}) if template is not None else active_rules

    if eff_rules.file_template:
        return render_name_from_metadata(
            {"title": clean_title, "author": clean_author, "year": year_str},
            ext=clean_ext,
            is_folder=False,
            rules=eff_rules,
        )

    suffix_meta = ", ".join(p for p in (clean_author, year_str) if p)
    raw = f"{clean_title} - {suffix_meta}" if suffix_meta else clean_title
    candidate = f"{raw}.{clean_ext}" if clean_ext else raw
    return normalize_name_with_rules(candidate, is_folder=False, rules=eff_rules)


def _effective_catalog_policy(policy: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    return {**catalog_policy(), **(policy or {})}


def _strip_stt(segment: str) -> str:
    return re.sub(r"^\[\d{1,3}\]\s*", "", nfc(segment or "").strip()).strip()


def _norm_key(text: str) -> str:
    return strip_accents(nfc(text or "").strip()).lower()


def _slugify_ascii(text: str, sep: str = "_") -> str:
    return re.sub(r"[^a-z0-9]+", sep, strip_accents(nfc(text or "")).lower()).strip(sep) or "item"


def is_excluded_catalog_folder(folder_path: str, policy: Optional[Dict[str, Any]] = None) -> bool:
    pol = _effective_catalog_policy(policy)
    excl = {s.upper() for s in pol.get("exclude_names") or ("__MACOSX", "MACOSX", ".OBSIDIAN", ".GIT", "__PYCACHE__", "NODE_MODULES", "TESTS")}
    clean, rname, tq = nfc(folder_path or "").strip().rstrip("/"), _cfg.ROOT_NAME, _cfg.TONG_QUAN_FOLDER
    if not clean or clean == rname:
        return False
    parts = clean.split("/")[1:] if (rname and clean.startswith(rname + "/")) else clean.split("/")
    return any(
        (up := p.strip().upper()) in excl or (bup := _strip_stt(p).upper()) in excl or up.startswith(".") or bup.endswith("MACOSX") or p == tq
        for p in parts
    )


def normalize_catalog_segment(folder_name: str) -> str:
    body = _strip_stt(folder_name)
    if not body:
        return ""
    if m_s := re.match(r"^\[([A-Za-z])\]\s+(.+)$", body):
        body = m_s.group(2).strip()
    code_prefix = ""
    if m_c := re.match(r"^\[([^\]]+)\]\s*(.+)$", body):
        code_prefix, body = m_c.group(1).strip(), m_c.group(2).strip()
    else:
        body = re.sub(r"^\[([^\]]+)\]$", r"\1", body)
    for pat, rep, fl in (
        (r"\s*[-–]\s*(pdf|docx?|xlsx?|pptx?|epub)\s*$", "", re.I),
        (r"\.(pdf|docx?|xlsx?|pptx?)$", "", re.I),
        (r"\s*_+\s*", " ", 0),
        (r"(\S)\(", r"\1 (", 0),
        (r"\)(\S)", r") \1", 0),
    ):
        body = re.sub(pat, rep, body, flags=fl)
    body = re.sub(r"\(([^)]+)\)", lambda m: "(" + re.sub(r"\s*-\s*", " ", m.group(1).strip()) + ")", body)
    body = re.sub(r"(?<=[A-Za-zÀ-ỹ]{2})\s*-\s*(?=[A-ZÀ-Ỹ][a-zà-ỹ]{2,})", " – ", re.sub(r"\s+[-–—]\s+", " – ", body))
    formatted = title_case_vn(re.sub(r"\s{2,}", " ", body).strip())
    if code_prefix:
        fc = code_prefix if (" " not in code_prefix and (code_prefix.isupper() or any(ch.isdigit() for ch in code_prefix))) else title_case_vn(code_prefix)
        return f"{fc}: {formatted}" if formatted else fc
    return formatted


def _root_display_label(root_name: Optional[str] = None) -> str:
    return normalize_catalog_segment(nfc((root_name or _cfg.ROOT_NAME or "Kho Dữ Liệu").strip())) or "Kho Dữ Liệu"


def normalize_catalog_title(
    folder_path: str, context_segments: Optional[Sequence[str]] = None, *, is_list_copy: bool = False
) -> str:
    clean, rname = nfc(folder_path or "").strip().rstrip("/"), _cfg.ROOT_NAME
    if not clean or clean == rname or ("/" not in clean and re.match(r"^\[[A-Za-z]\]\s+", clean)):
        label = _root_display_label(clean or rname)
        return f"{SHEET_PREFIX}{label}, Bản Danh Sách" if is_list_copy else f"{SHEET_PREFIX}{label}"
    seg, ctx = normalize_catalog_segment(clean.split("/")[-1]), ", ".join(s for s in (context_segments or ()) if s)
    return f"{SHEET_PREFIX}{seg}, {ctx}" if ctx else f"{SHEET_PREFIX}{seg}"


def normalize_sheet_title(folder_path: str, style: str = "v7") -> str:
    return normalize_catalog_title(nfc(folder_path or "").strip().rstrip("/"))


def should_have_catalog(
    folder_path: str, index: Dict[str, Dict[str, Any]], policy: Optional[Dict[str, Any]] = None
) -> CatalogDecision:
    pol = _effective_catalog_policy(policy)
    clean, rname, tq = nfc(folder_path or "").strip().rstrip("/"), _cfg.ROOT_NAME, _cfg.TONG_QUAN_FOLDER
    if not clean or clean == rname:
        title = normalize_catalog_title(clean or rname)
        return CatalogDecision(
            folder_path=clean or rname, depth=0, include=True, reason="root",
            base_title=title, final_title=title, catalog_folder_path=catalog_folder_for_path(clean or rname),
        )
    parts = clean.split("/")
    depth = len(parts) - 1 if (rname and parts[0] == rname) else (len(parts) - 1 if "/" in clean else 0)
    if is_in_danh_sach_tree(clean) or is_excluded_catalog_folder(clean, pol):
        return CatalogDecision(folder_path=clean, depth=depth, include=False, reason="excluded_or_system", catalog_folder_path=catalog_folder_for_path(clean))
    items = [it for it in (index.get(clean) or {}).get("items", []) if not (it.get("mimeType") == FOLDER_MIME and it.get("name") == tq)]
    n_items, n_subs = len(items), sum(1 for it in items if it.get("mimeType") == FOLDER_MIME)
    mode = str(pol.get("mode", "smart")).lower()
    always_d, std_d, prom_d = int(pol.get("always_include_max_depth", 4)), int(pol.get("standard_max_depth", 5)), int(pol.get("promote_depth_limit", 6))
    min_leaf, min_prom = int(pol.get("min_items_for_leaf", 1)), int(pol.get("min_items_for_promote", 15))
    if mode == "full":
        inc, reason = True, "full_mode"
    elif depth <= always_d:
        inc, reason = True, f"core_depth<={always_d}"
    elif depth <= std_d:
        inc, reason = (True, f"depth_{depth}_active") if (n_items >= min_leaf or n_subs >= 1) else (False, f"depth_{depth}_empty_leaf")
    elif depth <= prom_d and n_items >= min_prom:
        inc, reason = True, f"depth_{depth}_promoted(items={n_items}>={min_prom})"
    else:
        inc, reason = False, f"pruned_depth_{depth}(items={n_items})"
    base_title = normalize_catalog_title(clean)
    return CatalogDecision(
        folder_path=clean, depth=depth, include=inc, reason=reason, direct_items=n_items,
        direct_subfolders=n_subs, base_title=base_title, final_title=base_title,
        catalog_folder_path=catalog_folder_for_path(clean),
    )


def evaluate_catalog_scope(
    index: Dict[str, Dict[str, Any]], branch: Optional[str] = None, policy: Optional[Dict[str, Any]] = None
) -> Dict[str, CatalogDecision]:
    pol, rname, tq, prefix = _effective_catalog_policy(policy), _cfg.ROOT_NAME, _cfg.TONG_QUAN_FOLDER, (branch.rstrip("/") + "/" if branch else "")
    decisions: Dict[str, CatalogDecision] = {}
    for fpath in sorted(index):
        if (branch and not (fpath == branch or fpath.startswith(prefix))) or (
            fpath != rname and (is_in_danh_sach_tree(fpath) or fpath == f"{rname}/{tq}" or fpath.startswith(f"{rname}/{tq}/"))
        ):
            continue
        decisions[fpath] = should_have_catalog(fpath, index, pol)
    for p, rec in compute_catalog_titles_v8([p for p, d in decisions.items() if d.include], profile="academic_v7", policy=pol).items():
        decisions[p].final_title = rec["title"]
    return decisions


def infer_category_taxonomy(folder_path: str, text_hint: str = "") -> Dict[str, Any]:
    """Suy luận hệ thống phân loại quốc tế (Area, Domain, DDC, Johnny.Decimal, ISO Code)."""
    clean_path = nfc(folder_path or "").strip().rstrip("/")
    haystack = strip_accents(f"{clean_path} {text_hint}").lower()
    parts = [p for p in clean_path.strip("/").split("/") if p]
    rel = parts[1:] if (parts and (parts[0] == _cfg.ROOT_NAME or re.match(r"^\[[A-Za-z]\]\s+", parts[0]))) else parts
    indices = [int(m.group(1) or m.group(2)) for seg in rel if (m := re.match(r"^(?:\[(\d{1,3})\]|(\d{1,3})(?:\.|\s*-\s*|\s+))", seg.strip()))]

    area_code, area_base, area_vi, area_en = "GEN", 80, "Tổng Hợp", "General"
    for target in (strip_accents(rel[0]).lower() if rel else "", haystack):
        if hit := next((row for row in KAS_ROOT_AREA_MAP if any(kw in target for kw in row[0])), None):
            _, area_code, area_base, area_vi, area_en = hit
            break

    best_dom, best_score = None, 0
    for dom in INTERNATIONAL_DOMAIN_TAXONOMY:
        if (sc_val := sum(2 if " " in kw else 1 for kw in dom["keywords"] if kw in haystack)) > best_score:
            best_score, best_dom = sc_val, dom
    dom_code, ddc = (best_dom["code"], best_dom["ddc"]) if best_dom else ("GEN", "000")
    if not indices:
        jd, seq = f"{area_base:02d}", "00"
    elif len(indices) == 1:
        jd, seq = f"{area_base:02d}-{area_base + 9:02d}", f"{indices[0]:02d}"
    elif len(indices) == 2:
        jd, seq = f"{area_base + min(9, max(0, indices[1])):02d}", f"{indices[1]:02d}"
    else:
        jd, seq = f"{area_base + min(9, max(0, indices[1])):02d}.{min(99, max(1, indices[2])):02d}", f"{indices[1]:02d}.{indices[2]:02d}"
    iso_code = f"{area_code}.{dom_code}-{seq}" if dom_code not in {"GEN", area_code} else f"{area_code}-{seq}"
    return {
        "area_code": area_code, "area_vi": area_vi, "area_en": area_en, "domain_code": dom_code,
        "domain_vi": best_dom["vi"] if best_dom else area_vi, "domain_en": best_dom["en"] if best_dom else area_en,
        "ddc": ddc, "johnny_decimal": jd, "iso_code": iso_code,
        "default_route": best_dom["default_route"] if best_dom else "",
        "confidence": round(min(0.95, 0.55 + best_score * 0.12), 2) if best_dom else 0.50,
    }


def render_catalog_title_v8(
    folder_path: str, *, profile: str = "iso_archival_v8", context_segments: Optional[Sequence[str]] = None, is_list_copy: bool = False
) -> str:
    """Sinh tên bảng Danh Mục theo 5 hồ sơ chuẩn quốc tế V8."""
    prof = profile if profile in CATALOG_NAMING_PROFILES else "academic_v7"
    if prof == "academic_v7":
        return normalize_catalog_title(folder_path, context_segments=context_segments, is_list_copy=is_list_copy)
    clean, rname = nfc(folder_path or "").strip().rstrip("/"), _cfg.ROOT_NAME
    is_root = not clean or clean == rname or ("/" not in clean and bool(re.match(r"^\[[A-Za-z]\]\s+", clean)))
    seg = _root_display_label(clean or rname) if is_root else normalize_catalog_segment(clean.split("/")[-1])
    ctx_list = ["Bản Danh Sách"] if (is_root and is_list_copy) else [s for s in (context_segments or ()) if s]
    ctx_str, tax = ", ".join(ctx_list), infer_category_taxonomy(clean)
    if prof == "posix_flat_v8":
        base_s = f"cat_{'root' if is_root else _slugify_ascii(tax['iso_code'], '_')}_{_slugify_ascii(seg, '_')}"
        return f"{base_s}__{'__'.join(_slugify_ascii(c, '_') for c in ctx_list)}" if ctx_list else base_s
    if prof == "iso_archival_v8":
        base = f"CAT-{'ROOT' if is_root else tax['iso_code']} - {seg}"
    elif prof == "johnny_decimal_v8":
        base = f"{'00.00' if is_root else tax['johnny_decimal']} {seg}"
    else:
        tag = "ROOT · DDC 000" if is_root else f"{tax['area_code']}-{tax['domain_code']} · DDC {tax['ddc']}"
        base = f"Catalog [{tag}] - {seg}"
    return f"{base}, {ctx_str}" if ctx_str else base


def _render_disambiguated_title(
    p: str,
    lv: int,
    base_seg: Dict[str, str],
    ancestors: Dict[str, List[str]],
    prof: str,
) -> str:
    ctx: List[str] = []
    seen = {_norm_key(base_seg[p])}
    for cand in (ancestors[p] if lv > 0 else ()):
        if (ck := _norm_key(cand)) not in seen:
            seen.add(ck)
            ctx.append(cand)
            if len(ctx) >= lv:
                break
    return render_catalog_title_v8(p, profile=prof, context_segments=ctx)


def _apply_numeric_collision_suffixes(colliding: List[str], titles: Dict[str, str], prof: str) -> None:
    by_key: Dict[str, List[str]] = collections.defaultdict(list)
    for p in colliding:
        by_key[_norm_key(titles[p])].append(p)
    for group in by_key.values():
        if len(group) > 1:
            for i, p in enumerate(sorted(group), start=1):
                titles[p] = f"{titles[p]}_{i:02d}" if prof == "posix_flat_v8" else f"{titles[p]} ({i})"


def _disambiguate_titles(
    clean_paths: List[str],
    base_seg: Dict[str, str],
    ancestors: Dict[str, List[str]],
    levels: Dict[str, int],
    *,
    prof: str,
    max_levels: int,
) -> Dict[str, str]:
    titles: Dict[str, str] = {}
    for _ in range(12):
        titles = {p: _render_disambiguated_title(p, levels[p], base_seg, ancestors, prof) for p in clean_paths}
        counts = collections.Counter(_norm_key(t) for t in titles.values())
        colliding = [p for p, t in titles.items() if counts[_norm_key(t)] > 1]
        if not colliding:
            break
        progressed = False
        for p in colliding:
            if levels[p] < max(max_levels, len(ancestors[p])):
                levels[p] += 1
                progressed = True
        if not progressed:
            _apply_numeric_collision_suffixes(colliding, titles, prof)
            break
    return titles


def compute_catalog_titles_v8(
    folder_paths: Iterable[str], *, profile: str = "iso_archival_v8", policy: Optional[Dict[str, Any]] = None
) -> Dict[str, Dict[str, Any]]:
    """Tính tên danh mục V8 độc nhất 100% (Zero-Collision) kèm siêu dữ liệu phân loại ISO/DDC/Johnny.Decimal."""
    prof = profile if profile in CATALOG_NAMING_PROFILES else "academic_v7"
    pol, rname = _effective_catalog_policy(policy), _cfg.ROOT_NAME
    generic_keys = {_norm_key(g) for g in pol.get("generic_names") or []}
    max_levels = max(1, int(pol.get("max_disambiguate_levels", 2)))
    clean_paths = sorted(dict.fromkeys(nfc(p).strip().rstrip("/") for p in folder_paths if p))
    base_seg: Dict[str, str] = {}
    ancestors: Dict[str, List[str]] = {}
    taxonomies: Dict[str, Dict[str, Any]] = {}
    for p in clean_paths:
        taxonomies[p] = infer_category_taxonomy(p)
        if p == rname or "/" not in p:
            base_seg[p], ancestors[p] = _root_display_label(p), []
        else:
            rel = p.split("/")[1:]
            base_seg[p] = normalize_catalog_segment(rel[-1])
            ancestors[p] = [s for s in (normalize_catalog_segment(seg) for seg in reversed(rel[:-1])) if s]
    levels = {
        p: (1 if (p != rname and "/" in p and _norm_key(base_seg[p]) in generic_keys and ancestors[p]) else 0)
        for p in clean_paths
    }
    titles = _disambiguate_titles(clean_paths, base_seg, ancestors, levels, prof=prof, max_levels=max_levels)
    return {p: {"title": titles[p], "profile": prof, "taxonomy": taxonomies[p], "disambiguation_level": levels[p]} for p in clean_paths}


def build_catalog_taxonomy_plan(
    index: Dict[str, Dict[str, Any]], *, profile: str = "iso_archival_v8", branch: Optional[str] = None, policy: Optional[Dict[str, Any]] = None
) -> Dict[str, Any]:
    """Lập bản đồ danh mục & phân loại quốc tế V8 cho toàn kho (0 va chạm)."""
    prof = profile if profile in CATALOG_NAMING_PROFILES else "iso_archival_v8"
    decisions = evaluate_catalog_scope(index, branch=branch, policy=policy)
    included = sorted(p for p, d in decisions.items() if d.include)
    v8_map = compute_catalog_titles_v8(included, profile=prof, policy=policy)
    entries: List[Dict[str, Any]] = []
    domain_counts: collections.Counter[str] = collections.Counter()
    area_counts: collections.Counter[str] = collections.Counter()
    title_counter: collections.Counter[str] = collections.Counter()
    for p in included:
        dec, rec = decisions[p], v8_map[p]
        tax = rec["taxonomy"]
        domain_counts[f"{tax['domain_code']} ({tax['domain_vi']})"] += 1
        area_counts[f"{tax['area_code']} ({tax['area_vi']})"] += 1
        title_counter[_norm_key(rec["title"])] += 1
        entries.append({
            "folder_path": p, "depth": dec.depth, "direct_items": dec.direct_items, "reason": dec.reason,
            "v7_title": dec.final_title, "v8_title": rec["title"], "iso_code": tax["iso_code"],
            "johnny_decimal": tax["johnny_decimal"], "ddc": tax["ddc"], "area_code": tax["area_code"],
            "domain_code": tax["domain_code"], "domain_vi": tax["domain_vi"], "domain_en": tax["domain_en"],
            "disambiguation_level": rec["disambiguation_level"],
        })
    return {
        "ok": True, "profile": prof, "profile_meta": CATALOG_NAMING_PROFILES[prof],
        "summary": {
            "total_evaluated_folders": len(decisions), "eligible_catalogs": len(entries),
            "pruned_folders": len(decisions) - len(entries), "collisions": sum(1 for c in title_counter.values() if c > 1),
            "by_area": dict(area_counts.most_common()), "by_domain": dict(domain_counts.most_common()),
        },
        "entries": entries,
    }

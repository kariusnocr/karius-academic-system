"""Chuẩn Đặt Tên & Chính Sách Tinh Gọn Thông Minh Danh Mục Hệ Thống (Chuẩn Danh Mục V7).

Giải quyết triệt để 4 nhóm lỗi thực tế trên kho `[A] STORAGE`:
1. Chống trùng tên tuyệt đối (Zero-Collision): Tự động gắn `, <Ngữ Cảnh Cha>` khi tên danh mục
   thuộc nhóm tên chung (`Handout`, `Key`, `Slide`, `Tập 1`...) hoặc trùng tên trên toàn cây.
2. Duy nhất một dấu phân cách `" - "`:
   - `[USSH] TRƯỜNG ĐH KHXH&NV` → `USSH: Trường ĐH KHXH&NV` (không sinh thêm `" - "` thứ 2).
   - `TÔN GIÁO - TÍN NGƯỠNG` → `Tôn Giáo – Tín Ngưỡng` (dùng en-dash `–` cho cụm nội bộ).
   - Chuẩn hóa ngoặc dính chữ (`12(CHƯƠNG-1)TỪ` → `12 (Chương 1) Từ`).
3. Chính sách Tinh gọn Thông minh (Phương án 2):
   - Loại trừ tuyệt đối thư mục rác/kỹ thuật (`MACOSX`, `__MACOSX`, `.obsidian`, `.git`, ...).
   - Lập bảng riêng cho gốc (`depth=0`), cấp `1..4`, cấp `5` không rỗng (`>= 1` mục), và thăng hạng
     cấp `6` quy mô lớn (`>= 15` mục trực tiếp) — giảm từ `2.741` xuống `~493` bảng tinh gọn.
4. Kiểm toán 5 mã chuyên biệt: `DANH_MUC_RAC_KY_THUAT`, `DANH_MUC_MO_COI`, `DANH_MUC_TRUNG_TEN`,
   `DANH_MUC_SAI_TEN`, `DANH_MUC_CO_THE_TINH_GON`.
"""

from __future__ import annotations

import collections
import re
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

from karius_academic_system.core import config as _cfg
from karius_academic_system.core.config import (
    FOLDER_MIME,
    SHEET_MIME,
    catalog_policy,
    is_in_danh_sach_tree,
)
from karius_academic_system.core.models import AuditFinding, CatalogDecision, UndoAction
from karius_academic_system.core.naming import catalog_folder_for_path, title_case_vn
from karius_academic_system.core.utils import nfc, strip_accents

SHEET_PREFIX = "Danh Mục Hệ Thống - "
TONG_QUAN_PREFIX = "Tổng Quan Hệ Thống - "


def _root_display_label(root_name: Optional[str] = None) -> str:
    raw = nfc((root_name or _cfg.ROOT_NAME or "Kho Dữ Liệu").strip())
    seg = normalize_catalog_segment(raw)
    return seg or "Kho Dữ Liệu"


def _effective_policy(policy: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    base = catalog_policy()
    if policy:
        base.update(policy)
    return base


def _strip_stt(segment: str) -> str:
    return re.sub(r"^\[\d{1,3}\]\s*", "", nfc(segment or "").strip()).strip()


def is_excluded_catalog_folder(folder_path: str, policy: Optional[Dict[str, Any]] = None) -> bool:
    """Trả về True nếu đường dẫn chứa thư mục rác/kỹ thuật không được phép lập Danh Mục."""
    pol = _effective_policy(policy)
    excl = {s.upper() for s in pol.get("exclude_names") or ("__MACOSX", "MACOSX", ".OBSIDIAN", ".GIT", "__PYCACHE__", "NODE_MODULES", "TESTS")}
    clean = nfc(folder_path or "").strip().rstrip("/")
    rname = _cfg.ROOT_NAME
    tq = _cfg.TONG_QUAN_FOLDER
    if not clean or clean == rname:
        return False
    parts = clean.split("/")[1:] if (rname and clean.startswith(rname + "/")) else clean.split("/")
    for part in parts:
        raw_upper = part.strip().upper()
        body_upper = _strip_stt(part).upper()
        if raw_upper in excl or body_upper in excl:
            return True
        if raw_upper.startswith(".") or body_upper.endswith("MACOSX"):
            return True
        if part == tq:
            return True
    return False


def normalize_catalog_segment(folder_name: str) -> str:
    """
    Chuẩn hóa 1 đoạn tên thư mục thành phần tên hiển thị theo Chuẩn Danh Mục V7:
    - Bỏ `[STT]` ở đầu (`[01] HỌC THUẬT` → `Học Thuật`).
    - Chuyển tiền tố mã `[USSH] TRƯỜNG ĐH KHXH&NV` → `USSH: Trường ĐH KHXH&NV` (không tạo `" - "` kép).
    - Chuyển cụm gạch nối nội bộ ` - ` → ` – ` (en-dash) để bảo toàn duy nhất 1 dấu `" - "` theo Chuẩn V6.
    - Sửa ngoặc đơn dính chữ (`Toán 12(CHƯƠNG-1)TỪ` → `Toán 12 (Chương 1) Từ`), bỏ đuôi `.pdf`/`.docx`.
    """
    body = _strip_stt(folder_name)
    if not body:
        return ""
    # Khối định danh `[A] STORAGE` (1 ký tự nhóm kho) → lấy phần thân `STORAGE`; `[USSH] ...` → `USSH: ...`
    m_single_prefix = re.match(r"^\[([A-Za-z])\]\s+(.+)$", body)
    if m_single_prefix:
        body = m_single_prefix.group(2).strip()
    m_code = re.match(r"^\[([^\]]+)\]\s*(.+)$", body)
    code_prefix = ""
    if m_code:
        code_prefix = m_code.group(1).strip()
        body = m_code.group(2).strip()
    else:
        body = re.sub(r"^\[([^\]]+)\]$", r"\1", body)

    # Xóa đuôi tệp bị dính trong tên thư mục cũ (`SÁCH TÂM LINH - PDF`)
    body = re.sub(r"\s*[-–]\s*(pdf|docx?|xlsx?|pptx?|epub)\s*$", "", body, flags=re.I)
    body = re.sub(r"\.(pdf|docx?|xlsx?|pptx?)$", "", body, flags=re.I)
    body = re.sub(r"\s*_+\s*", " ", body)

    # Tách ngoặc đơn dính chữ: `12(CHƯƠNG-1)TỪ` → `12 (CHƯƠNG 1) TỪ`
    body = re.sub(r"(\S)\(", r"\1 (", body)
    body = re.sub(r"\)(\S)", r") \1", body)
    body = re.sub(r"\(([^)]+)\)", lambda m: "(" + re.sub(r"\s*-\s*", " ", m.group(1).strip()) + ")", body)

    # Chuẩn hóa dấu gạch nối nội bộ có khoảng trắng thành en-dash `–` (bảo toàn `" - "` duy nhất)
    body = re.sub(r"\s+[-–—]\s+", " – ", body)
    # Tách gạch nối đơn bị dính giữa chữ thường/hoa không phải mã viết tắt như `RC-Nguyễn`
    body = re.sub(r"(?<=[A-Za-zÀ-ỹ]{2})\s*-\s*(?=[A-ZÀ-Ỹ][a-zà-ỹ]{2,})", " – ", body)
    body = re.sub(r"\s{2,}", " ", body).strip()

    formatted_body = title_case_vn(body)
    if code_prefix:
        is_code_token = (" " not in code_prefix) and (code_prefix.isupper() or any(ch.isdigit() for ch in code_prefix))
        formatted_code = code_prefix if is_code_token else title_case_vn(code_prefix)
        return f"{formatted_code}: {formatted_body}" if formatted_body else formatted_code
    return formatted_body


def normalize_catalog_title(
    folder_path: str,
    context_segments: Optional[Sequence[str]] = None,
    *,
    is_list_copy: bool = False,
) -> str:
    """
    Sinh tên bảng chuẩn Chuẩn Danh Mục V7 cho mọi kho dữ liệu:
    - Gốc kho (vd. `[A] STORAGE` hoặc `Kho Triết Học`): `Danh Mục Hệ Thống - <Tên Kho>` (hoặc `, Bản Danh Sách`).
    - Thư mục con: `Danh Mục Hệ Thống - <Tên Chuẩn Hóa>[, <Ngữ Cảnh Cha>]`.
    """
    clean = nfc(folder_path or "").strip().rstrip("/")
    rname = _cfg.ROOT_NAME
    if not clean or clean == rname or ("/" not in clean and re.match(r"^\[[A-Za-z]\]\s+", clean)):
        label = _root_display_label(clean or rname)
        return f"{SHEET_PREFIX}{label}, Bản Danh Sách" if is_list_copy else f"{SHEET_PREFIX}{label}"
    last = clean.split("/")[-1]
    seg = normalize_catalog_segment(last)
    if context_segments:
        ctx = ", ".join(s for s in context_segments if s)
        if ctx:
            return f"{SHEET_PREFIX}{seg}, {ctx}"
    return f"{SHEET_PREFIX}{seg}"


def normalize_sheet_title(folder_path: str, style: str = "v7") -> str:
    """
    Hàm tương thích cho toàn bộ hệ thống.
    - `style="v7"` (mặc định): dùng Chuẩn Danh Mục V7 (1 dấu `" - "` duy nhất, en-dash nội bộ).
    - `style="v6"`: giữ quy tắc cũ v3.x khi cần đối chiếu lịch sử.
    """
    clean = nfc(folder_path or "").strip().rstrip("/")
    rname = _cfg.ROOT_NAME
    if style == "v6":
        if not clean or clean == rname:
            return f"{SHEET_PREFIX}{_root_display_label(clean or rname)}"
        last = clean.split("/")[-1]
        body = re.sub(r"^\[\d{2,3}\]\s*", "", last)
        body = re.sub(r"^\[([^\]]+)\]\s*(.+)$", lambda m: f"{m.group(1).strip()} - {m.group(2).strip()}", body)
        body = re.sub(r"^\[([^\]]+)\]$", r"\1", body)
        body = re.sub(r"\.(pdf|docx?|xlsx?|pptx?)$", "", body, flags=re.I)
        body = re.sub(r"\s*_+\s*", " ", body).strip()
        return f"{SHEET_PREFIX}{title_case_vn(body)}"
    return normalize_catalog_title(clean)


def should_have_catalog(
    folder_path: str,
    index: Dict[str, Dict[str, Any]],
    policy: Optional[Dict[str, Any]] = None,
) -> CatalogDecision:
    """Đánh giá một thư mục có nên lập bảng `Danh Mục Hệ Thống` riêng theo Chính sách Tinh gọn Thông minh V7 không."""
    pol = _effective_policy(policy)
    clean = nfc(folder_path or "").strip().rstrip("/")
    rname = _cfg.ROOT_NAME
    tq = _cfg.TONG_QUAN_FOLDER
    if not clean or clean == rname:
        return CatalogDecision(
            folder_path=clean or rname,
            depth=0,
            include=True,
            reason="root",
            base_title=normalize_catalog_title(clean or rname),
            final_title=normalize_catalog_title(clean or rname),
            catalog_folder_path=catalog_folder_for_path(clean or rname),
        )

    parts = clean.split("/")
    depth = len(parts) - 1 if (rname and parts[0] == rname) else len(parts) - 1 if "/" in clean else 0
    if is_in_danh_sach_tree(clean) or is_excluded_catalog_folder(clean, pol):
        return CatalogDecision(
            folder_path=clean,
            depth=depth,
            include=False,
            reason="excluded_or_system",
            catalog_folder_path=catalog_folder_for_path(clean),
        )

    items = (index.get(clean) or {}).get("items", [])
    non_tq = [it for it in items if not (it.get("mimeType") == FOLDER_MIME and it.get("name") == tq)]
    subs = [it for it in non_tq if it.get("mimeType") == FOLDER_MIME]
    n_items = len(non_tq)
    n_subs = len(subs)

    mode = str(pol.get("mode", "smart")).lower()
    always_d = int(pol.get("always_include_max_depth", 4))
    std_d = int(pol.get("standard_max_depth", 5))
    prom_d = int(pol.get("promote_depth_limit", 6))
    min_leaf = int(pol.get("min_items_for_leaf", 1))
    min_prom = int(pol.get("min_items_for_promote", 15))

    if mode == "full":
        inc, reason = True, "full_mode"
    elif depth <= always_d:
        inc, reason = True, f"core_depth<={always_d}"
    elif depth <= std_d:
        if n_items >= min_leaf or n_subs >= 1:
            inc, reason = True, f"depth_{depth}_active"
        else:
            inc, reason = False, f"depth_{depth}_empty_leaf"
    elif depth <= prom_d and n_items >= min_prom:
        inc, reason = True, f"depth_{depth}_promoted(items={n_items}>={min_prom})"
    else:
        inc, reason = False, f"pruned_depth_{depth}(items={n_items})"

    base_title = normalize_catalog_title(clean)
    return CatalogDecision(
        folder_path=clean,
        depth=depth,
        include=inc,
        reason=reason,
        direct_items=n_items,
        direct_subfolders=n_subs,
        base_title=base_title,
        final_title=base_title,
        catalog_folder_path=catalog_folder_for_path(clean),
    )


def _norm_key(text: str) -> str:
    return strip_accents(nfc(text or "").strip()).lower()


def compute_catalog_titles(
    folder_paths: Iterable[str],
    policy: Optional[Dict[str, Any]] = None,
) -> Dict[str, str]:
    """
    Tính tên bảng `Danh Mục Hệ Thống - ...` ĐỘC NHẤT TOÀN KHO (Zero-Collision) cho tập thư mục.
    - Tên thuộc nhóm chung (`generic_names`) hoặc bị trùng lặp (`count >= 2`) sẽ tự động gắn
      `, <Ngữ Cảnh Cha>` (tăng dần cấp cha cho đến khi độc nhất 100%).
    """
    pol = _effective_policy(policy)
    generic_keys = {_norm_key(g) for g in pol.get("generic_names") or []}
    max_levels = max(1, int(pol.get("max_disambiguate_levels", 2)))
    rname = _cfg.ROOT_NAME

    clean_paths = sorted(dict.fromkeys(nfc(p).strip().rstrip("/") for p in folder_paths if p))
    base_seg: Dict[str, str] = {}
    ancestors: Dict[str, List[str]] = {}

    for p in clean_paths:
        if p == rname or ("/" not in p):
            base_seg[p] = _root_display_label(p)
            ancestors[p] = []
            continue
        parts = p.split("/")
        rel_parts = parts[1:] if (rname and parts[0] == rname) else parts[1:]
        base_seg[p] = normalize_catalog_segment(rel_parts[-1])
        anc_segs = [normalize_catalog_segment(seg) for seg in reversed(rel_parts[:-1])]
        ancestors[p] = [s for s in anc_segs if s]

    levels: Dict[str, int] = {}
    for p in clean_paths:
        if p == rname or ("/" not in p):
            levels[p] = 0
        elif _norm_key(base_seg[p]) in generic_keys and ancestors[p]:
            levels[p] = 1
        else:
            levels[p] = 0

    def _render(p: str, lv: int) -> str:
        if p == rname or ("/" not in p):
            return f"{SHEET_PREFIX}{_root_display_label(p)}"
        if lv <= 0 or not ancestors[p]:
            return f"{SHEET_PREFIX}{base_seg[p]}"
        ctx: List[str] = []
        seen_k = {_norm_key(base_seg[p])}
        for cand in ancestors[p]:
            ck = _norm_key(cand)
            if ck in seen_k:
                continue
            seen_k.add(ck)
            ctx.append(cand)
            if len(ctx) >= lv:
                break
        return normalize_catalog_title(p, ctx)

    # Bước 2: Lặp tăng cấp ngữ cảnh cho mọi nhóm trùng tên cho đến khi 0 va chạm
    for _ in range(12):
        titles = {p: _render(p, levels[p]) for p in clean_paths}
        counts = collections.Counter(_norm_key(t) for t in titles.values())
        colliding = [p for p, t in titles.items() if counts[_norm_key(t)] > 1]
        if not colliding:
            return titles
        progressed = False
        for p in colliding:
            cap = max(max_levels, len(ancestors[p]))
            if levels[p] < cap:
                levels[p] += 1
                progressed = True
        if not progressed:
            # Phòng hờ cực hiếm (cùng tên ở các nhánh sâu có cha giống hệt nhau): thêm STT phân biệt
            by_key: Dict[str, List[str]] = collections.defaultdict(list)
            for p in colliding:
                by_key[_norm_key(titles[p])].append(p)
            for group in by_key.values():
                if len(group) <= 1:
                    continue
                for idx_i, p in enumerate(sorted(group), start=1):
                    titles[p] = f"{titles[p]} ({idx_i})"
            return titles

    return {p: _render(p, levels[p]) for p in clean_paths}


def evaluate_catalog_scope(
    index: Dict[str, Dict[str, Any]],
    branch: Optional[str] = None,
    policy: Optional[Dict[str, Any]] = None,
) -> Dict[str, CatalogDecision]:
    """Đánh giá toàn bộ cây thư mục nội dung theo Chính sách Tinh gọn Thông minh V7 và tính tên chuẩn độc nhất."""
    pol = _effective_policy(policy)
    rname = _cfg.ROOT_NAME
    tq = _cfg.TONG_QUAN_FOLDER
    prefix = branch.rstrip("/") + "/" if branch else ""
    decisions: Dict[str, CatalogDecision] = {}

    for fpath in sorted(index.keys()):
        if branch and not (fpath == branch or fpath.startswith(prefix)):
            continue
        if fpath != rname and (is_in_danh_sach_tree(fpath) or fpath == f"{rname}/{tq}" or fpath.startswith(f"{rname}/{tq}/")):
            continue
        dec = should_have_catalog(fpath, index, pol)
        decisions[fpath] = dec

    included_paths = [p for p, d in decisions.items() if d.include]
    titles = compute_catalog_titles(included_paths, pol)
    for p, t in titles.items():
        decisions[p].final_title = t
    return decisions


def _source_path_from_danh_sach_folder(ds_folder: str) -> str:
    ds_path = _cfg.DANH_SACH_PATH
    rname = _cfg.ROOT_NAME
    if ds_folder == ds_path:
        return rname
    prefix = ds_path + "/"
    if ds_folder.startswith(prefix):
        return f"{rname}/{ds_folder[len(prefix):]}"
    return ""


def audit_catalog_tree(
    index: Dict[str, Dict[str, Any]],
    branch: Optional[str] = None,
    policy: Optional[Dict[str, Any]] = None,
) -> List[AuditFinding]:
    """
    Kiểm toán chuyên sâu toàn bộ cây `[01] DANH SÁCH` theo Chuẩn Danh Mục V7:
    - `DANH_MUC_RAC_KY_THUAT` (LỖI): bảng/thư mục gương cho `MACOSX` hoặc vùng loại trừ.
    - `DANH_MUC_MO_COI` (CẢNH BÁO): bảng tồn tại nhưng thư mục nội dung nguồn không còn.
    - `DANH_MUC_TRUNG_TEN` (CẢNH BÁO): nhiều bảng dùng chung một tên trên toàn cây.
    - `DANH_MUC_SAI_TEN` (CẢNH BÁO): tên bảng chưa đúng chuẩn V7 (có kèm đề xuất chuẩn).
    - `DANH_MUC_CO_THE_TINH_GON` (GỢI Ý): bảng nằm ngoài ngưỡng Tinh gọn Thông minh V7.
    """
    pol = _effective_policy(policy)
    rname = _cfg.ROOT_NAME
    ds_path = _cfg.DANH_SACH_PATH
    decisions = evaluate_catalog_scope(index, branch=branch, policy=pol)
    findings: List[AuditFinding] = []
    sheet_name_groups: Dict[str, List[Tuple[str, dict]]] = collections.defaultdict(list)
    b_prefix = branch.rstrip("/") + "/" if branch else ""

    for fpath, meta in index.items():
        if not is_in_danh_sach_tree(fpath):
            continue
        src_path = _source_path_from_danh_sach_folder(fpath)
        if branch and src_path and not (src_path == branch or src_path.startswith(b_prefix)):
            continue
        for it in meta.get("items", []):
            if it.get("mimeType") != SHEET_MIME or not str(it.get("name", "")).startswith(SHEET_PREFIX):
                continue
            sheet_name_groups[_norm_key(it["name"])].append((fpath, it))

            # Bảng tổng tại gốc `[01] DANH SÁCH`
            if fpath == ds_path:
                expected_root_copy = normalize_catalog_title(rname, is_list_copy=True)
                if nfc(it["name"]) != expected_root_copy:
                    findings.append(
                        AuditFinding(
                            severity="CẢNH BÁO",
                            code="DANH_MUC_SAI_TEN",
                            parent_path=fpath,
                            name=it["name"],
                            item_id=it["id"],
                            item_type="Google Sheets",
                            description=f"Tên bảng danh mục chưa đạt Chuẩn V7 (`{expected_root_copy}`)",
                            suggestion=expected_root_copy,
                        )
                    )
                continue

            if is_excluded_catalog_folder(src_path, pol):
                findings.append(
                    AuditFinding(
                        severity="LỖI",
                        code="DANH_MUC_RAC_KY_THUAT",
                        parent_path=fpath,
                        name=it["name"],
                        item_id=it["id"],
                        item_type="Google Sheets",
                        description=f"Bảng danh mục sinh nhầm cho thư mục rác/kỹ thuật `{src_path}` — cần chuyển về khu cách ly",
                        suggestion="",
                    )
                )
                continue

            if src_path not in index:
                findings.append(
                    AuditFinding(
                        severity="CẢNH BÁO",
                        code="DANH_MUC_MO_COI",
                        parent_path=fpath,
                        name=it["name"],
                        item_id=it["id"],
                        item_type="Google Sheets",
                        description=f"Thư mục nguồn `{src_path}` không còn tồn tại trong chỉ mục",
                        suggestion="",
                    )
                )
                continue

            dec = decisions.get(src_path)
            if dec and not dec.include:
                findings.append(
                    AuditFinding(
                        severity="GỢI Ý",
                        code="DANH_MUC_CO_THE_TINH_GON",
                        parent_path=fpath,
                        name=it["name"],
                        item_id=it["id"],
                        item_type="Google Sheets",
                        description=f"Nằm ngoài ngưỡng tinh gọn thông minh V7 ({dec.reason}) — có thể gom về bảng cấp cha",
                        suggestion="",
                    )
                )
                continue

            if dec and dec.final_title and nfc(it["name"]) != nfc(dec.final_title):
                findings.append(
                    AuditFinding(
                        severity="CẢNH BÁO",
                        code="DANH_MUC_SAI_TEN",
                        parent_path=fpath,
                        name=it["name"],
                        item_id=it["id"],
                        item_type="Google Sheets",
                        description=f"Tên bảng chưa đúng Chuẩn Danh Mục V7 (đề xuất: `{dec.final_title}`)",
                        suggestion=dec.final_title,
                    )
                )

    for grp in sheet_name_groups.values():
        if len(grp) <= 1:
            continue
        for fpath, it in grp:
            src_path = _source_path_from_danh_sach_folder(fpath)
            dec = decisions.get(src_path)
            sug = dec.final_title if (dec and dec.include and dec.final_title != it["name"]) else ""
            findings.append(
                AuditFinding(
                    severity="CẢNH BÁO",
                    code="DANH_MUC_TRUNG_TEN",
                    parent_path=fpath,
                    name=it["name"],
                    item_id=it["id"],
                    item_type="Google Sheets",
                    description=f"Trùng tên với {len(grp) - 1} bảng Danh Mục khác trong `[01] DANH SÁCH`",
                    suggestion=sug,
                )
            )
    return findings


def build_catalog_migration_plan(
    index: Dict[str, Dict[str, Any]],
    branch: Optional[str] = None,
    policy: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Lập kế hoạch chuyển đổi cây `[01] DANH SÁCH` sang Chuẩn Danh Mục V7 (mặc định chỉ đọc):
    - `renames`: giữ nguyên Drive File ID, đổi tên tại chỗ sang tên V7 độc nhất.
    - `prunes`: di chuyển bảng rác (`MACOSX`) hoặc bảng ngoài ngưỡng tinh gọn về `[07] KIỂM TRA` (không xóa cứng).
    - `missing`: thư mục đạt chuẩn tinh gọn nhưng chưa có bảng Danh Mục.
    """
    pol = _effective_policy(policy)
    decisions = evaluate_catalog_scope(index, branch=branch, policy=pol)
    b_prefix = branch.rstrip("/") + "/" if branch else ""

    renames: List[Dict[str, Any]] = []
    prunes: List[Dict[str, Any]] = []
    kept_unchanged = 0
    covered_sources: Set[str] = set()

    rname = _cfg.ROOT_NAME
    ds_path = _cfg.DANH_SACH_PATH
    tq = _cfg.TONG_QUAN_FOLDER
    for fpath, meta in sorted(index.items()):
        if not is_in_danh_sach_tree(fpath):
            continue
        src_path = _source_path_from_danh_sach_folder(fpath)
        if branch and src_path and not (src_path == branch or src_path.startswith(b_prefix)):
            continue
        parent_id = meta.get("id", "")
        for it in meta.get("items", []):
            if it.get("mimeType") != SHEET_MIME or not str(it.get("name", "")).startswith(SHEET_PREFIX):
                continue

            if fpath == ds_path:
                expected = normalize_catalog_title(rname, is_list_copy=True)
                if nfc(it["name"]) != expected:
                    renames.append({
                        "id": it["id"],
                        "parent_id": parent_id,
                        "catalog_folder": fpath,
                        "source_path": rname,
                        "old_name": it["name"],
                        "new_name": expected,
                        "reason": "root_list_copy_v7",
                    })
                else:
                    kept_unchanged += 1
                covered_sources.add(rname)
                continue

            if is_excluded_catalog_folder(src_path, pol):
                src_parts = src_path.split("/")
                is_tq_only = (tq in src_parts) and not any(
                    _strip_stt(seg).upper() in {"__MACOSX", "MACOSX", ".OBSIDIAN", ".GIT", "__PYCACHE__", "NODE_MODULES", "TESTS"}
                    or seg.strip().startswith(".")
                    or _strip_stt(seg).upper().endswith("MACOSX")
                    for seg in src_parts
                )
                prunes.append({
                    "id": it["id"],
                    "parent_id": parent_id,
                    "catalog_folder": fpath,
                    "source_path": src_path,
                    "name": it["name"],
                    "category": "pruned_catalog" if is_tq_only else "system_junk",
                    "reason": "excluded_tong_quan_meta" if is_tq_only else "excluded_tech_or_macosx",
                })
                continue

            if src_path not in index:
                prunes.append({
                    "id": it["id"],
                    "parent_id": parent_id,
                    "catalog_folder": fpath,
                    "source_path": src_path,
                    "name": it["name"],
                    "category": "pruned_catalog",
                    "reason": "orphan_source_missing",
                })
                continue

            dec = decisions.get(src_path)
            if dec and not dec.include:
                prunes.append({
                    "id": it["id"],
                    "parent_id": parent_id,
                    "catalog_folder": fpath,
                    "source_path": src_path,
                    "name": it["name"],
                    "category": "pruned_catalog",
                    "reason": dec.reason,
                })
                continue

            covered_sources.add(src_path)
            if dec and nfc(it["name"]) != nfc(dec.final_title):
                renames.append({
                    "id": it["id"],
                    "parent_id": parent_id,
                    "catalog_folder": fpath,
                    "source_path": src_path,
                    "old_name": it["name"],
                    "new_name": dec.final_title,
                    "reason": "normalize_v7_zero_collision",
                })
            else:
                kept_unchanged += 1

    # Kiểm tra bảng gốc tại `[00] TỔNG QUAN`
    root_tq = f"{rname}/{tq}"
    if root_tq in index and any(
        it.get("mimeType") == SHEET_MIME and str(it.get("name", "")).startswith(SHEET_PREFIX)
        for it in index[root_tq].get("items", [])
    ):
        covered_sources.add(rname)

    missing = [
        {
            "source_path": p,
            "expected_title": d.final_title,
            "catalog_folder": d.catalog_folder_path,
            "depth": d.depth,
            "reason": d.reason,
        }
        for p, d in sorted(decisions.items())
        if d.include and p not in covered_sources
    ]

    total_eligible = sum(1 for d in decisions.values() if d.include)
    total_existing = kept_unchanged + len(renames) + len(prunes)
    return {
        "policy": pol,
        "summary": {
            "existing_sheets": total_existing,
            "target_eligible_catalogs": total_eligible,
            "kept_unchanged": kept_unchanged,
            "renames_count": len(renames),
            "prunes_count": len(prunes),
            "prunes_junk_count": sum(1 for x in prunes if x["category"] == "system_junk"),
            "prunes_smart_count": sum(1 for x in prunes if x["category"] == "pruned_catalog"),
            "missing_count": len(missing),
        },
        "renames": renames,
        "prunes": prunes,
        "missing": missing,
    }


def apply_catalog_migration_plan(
    drive: Any,
    plan: Dict[str, Any],
    *,
    execute: bool = False,
    apply_prunes: bool = True,
    db: Optional[Any] = None,
    quarantine_root_id: Optional[str] = None,
    workers: int = 12,
    chunk_size: int = 100,
    index: Optional[Dict[str, Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """
    Thực thi kế hoạch chuẩn hóa & tinh gọn Danh Mục V7 (mặc định dry-run).
    - Đổi tên tại chỗ theo từng lô (bảo toàn 100% Drive File ID).
    - Di chuyển bảng rác / bảng đã tinh gọn vào thư mục kiểm tra/cách ly theo lô song song (không xóa cứng).
    - Lưu toàn bộ thao tác vào `StorageDB` Unified Undo Journal để hoàn tác 1 lệnh.
    """
    from karius_academic_system.core.utils import log as _log

    renames = plan.get("renames", [])
    prunes = plan.get("prunes", []) if apply_prunes else []
    if not execute:
        return {
            "execute": False,
            "renamed": len(renames),
            "pruned": len(prunes),
            "errors": [],
            "batch_id": "",
            "index_updated": False,
        }

    actions: List[UndoAction] = []
    errors: List[str] = []
    renamed_map: Dict[str, str] = {}
    pruned_ids: Set[str] = set()

    if renames:
        by_id = {r["id"]: r for r in renames}
        ren_chunk = 50
        done_ren = 0
        for i in range(0, len(renames), ren_chunk):
            batch = renames[i : i + ren_chunk]
            pairs = [(r["id"], r["new_name"]) for r in batch]
            res = drive.batch_rename(pairs)
            for fid, ok, err in res:
                rec = by_id[fid]
                if ok:
                    done_ren += 1
                    renamed_map[fid] = rec["new_name"]
                    actions.append(
                        UndoAction(
                            op="catalog_rename",
                            item_id=fid,
                            old_name=rec["old_name"],
                            new_name=rec["new_name"],
                            old_parent_id=rec.get("parent_id", ""),
                            path=rec.get("catalog_folder", ""),
                        )
                    )
                else:
                    errors.append(f"rename {fid}: {err}")
            if len(renames) > ren_chunk:
                _log(f"  [V7 đổi tên] {min(i + len(batch), len(renames))}/{len(renames)} (thành công: {done_ren}, lỗi: {len(errors)})")

    if prunes:
        qroot = quarantine_root_id or _cfg.quarantine_root_id()
        if not qroot and _cfg.ROOT_ID:
            qroot = drive.ensure_folder(_cfg.QUARANTINE_FOLDER, _cfg.ROOT_ID)
        qsubs = _cfg.CONFIG.get("quarantine_subfolders") or {}
        dest_cache: Dict[str, str] = {}
        move_items: List[Tuple[str, str]] = []
        prune_by_id: Dict[str, Tuple[Dict[str, Any], str]] = {}
        for pr in prunes:
            cat = pr.get("category", "pruned_catalog")
            sub_name = qsubs.get(cat, "[07] DANH MỤC ĐÃ TINH GỌN" if cat == "pruned_catalog" else "[06] RÁC HỆ THỐNG")
            if sub_name not in dest_cache:
                dest_cache[sub_name] = drive.ensure_folder(sub_name, qroot)
            dest_id = dest_cache[sub_name]
            move_items.append((pr["id"], dest_id))
            prune_by_id[pr["id"]] = (pr, dest_id)

        step = max(10, int(chunk_size))
        eff_workers = max(1, int(workers))
        done_pr = 0
        for i in range(0, len(move_items), step):
            chunk = move_items[i : i + step]
            try:
                mres = drive.batch_move(chunk, workers=eff_workers)
            except TypeError:
                mres = drive.batch_move(chunk)
            for fid, ok, err in mres:
                pr, dest_id = prune_by_id[fid]
                if ok:
                    done_pr += 1
                    pruned_ids.add(fid)
                    actions.append(
                        UndoAction(
                            op="catalog_prune",
                            item_id=fid,
                            old_name=pr["name"],
                            new_name=pr["name"],
                            old_parent_id=pr.get("parent_id", ""),
                            new_parent_id=dest_id,
                            path=pr.get("catalog_folder", ""),
                            extra={"reason": pr.get("reason", "")},
                        )
                    )
                else:
                    errors.append(f"move {fid}: {err}")
            if len(move_items) > step:
                _log(f"  [V7 tinh gọn] {min(i + len(chunk), len(move_items))}/{len(move_items)} (thành công: {done_pr}, lỗi: {len(errors)})")

    index_updated = False
    if index is not None and (renamed_map or pruned_ids):
        for fpath, meta in index.items():
            if not is_in_danh_sach_tree(fpath):
                continue
            items = meta.get("items")
            if not isinstance(items, list):
                continue
            new_items = []
            changed = False
            for it in items:
                iid = it.get("id")
                if iid in pruned_ids:
                    changed = True
                    continue
                if iid in renamed_map:
                    it = dict(it)
                    it["name"] = renamed_map[iid]
                    changed = True
                new_items.append(it)
            if changed:
                meta["items"] = new_items
                index_updated = True

    batch_id = ""
    if db is not None and actions:
        batch_id = db.record_undo_batch(
            kind="catalog_v7",
            actions=actions,
            description=f"Chuẩn hóa & tinh gọn Danh Mục V7 ({len(renamed_map)} đổi tên, {len(pruned_ids)} tinh gọn)",
        )

    return {
        "execute": True,
        "renamed": len(renamed_map),
        "pruned": len(pruned_ids),
        "errors": errors,
        "batch_id": batch_id,
        "index_updated": index_updated,
    }


# ============================================================================
# HỆ THỐNG ĐẶT TÊN DANH MỤC & PHÂN LOẠI QUỐC TẾ THẾ HỆ MỚI (CATALOG V8)
# ============================================================================

CATALOG_NAMING_PROFILES: Dict[str, Dict[str, Any]] = {
    "academic_v7": {
        "name": "Chuẩn Danh Mục Học Thuật KAS V7",
        "standard": "KAS V7 (Zero-Collision)",
        "example": "Danh Mục Hệ Thống - Triết Học Phương Tây, Sách",
        "description": "Đặt tên bảng danh mục tiếng Việt chuẩn hóa duy nhất 1 dấu ` - `, tự động chống trùng bằng ngữ cảnh cha.",
    },
    "iso_archival_v8": {
        "name": "Chuẩn Danh Mục Lưu Trữ Quốc Tế ISO 15489 / Dublin Core (V8)",
        "standard": "ISO 15489 / Dublin Core / DDC",
        "example": "CAT-COL.PHI-01 - Triết Học Phương Tây, Sách",
        "description": "Gắn mã định danh phân cấp quốc tế `CAT-<AREA>.<DOMAIN>-<STT>` kết hợp tên chuẩn hóa NFC & chống trùng 100%.",
    },
    "johnny_decimal_v8": {
        "name": "Chuẩn Danh Mục Phân Tầng Johnny.Decimal (V8)",
        "standard": "Johnny.Decimal (XX.YY)",
        "example": "51.01 Triết Học Phương Tây, Sách",
        "description": "Hệ đánh số thập phân 2 tầng `Area.Category` quốc tế giúp định vị nhanh mọi danh mục chỉ bằng mã số.",
    },
    "bilingual_academic_v8": {
        "name": "Chuẩn Danh Mục Song Ngữ Học Thuật Quốc Tế (V8)",
        "standard": "Bilingual Academic / DDC",
        "example": "Catalog [COL-PHI · DDC 100] - Triết Học Phương Tây",
        "description": "Hiển thị đồng thời mã phân loại học thuật + mã thập phân Dewey (DDC) và tên danh mục chuẩn hóa.",
    },
    "posix_flat_v8": {
        "name": "Chuẩn Danh Mục Máy Đọc POSIX / FAIR / S3 (V8)",
        "standard": "IEEE POSIX / FAIR / S3",
        "example": "cat_col_phi_01_triet_hoc_phuong_tay",
        "description": "Tên danh mục thuần ASCII không dấu, không khoảng trắng, tối ưu cho đồng bộ S3/R2, CI/CD và xuất bản dữ liệu mở.",
    },
}

# Ánh xạ nhánh gốc KAS → Mã vùng (Area Code) & Khối Johnny.Decimal (00..79)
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

# Bảng phân loại lĩnh vực tri thức quốc tế (Dewey Decimal Classification + ISO Domain Code)
INTERNATIONAL_DOMAIN_TAXONOMY: List[Dict[str, Any]] = [
    {
        "code": "PHI",
        "ddc": "100",
        "vi": "Triết Học",
        "en": "Philosophy",
        "keywords": (
            "triet hoc", "sieu hinh", "nhan thuc luan", "logic", "dao duc hoc", "my hoc",
            "hien sinh", "hien tuong", "bien chung", "kant", "hegel", "spinoza", "plato",
            "aristotle", "descartes", "nietzsche", "heidegger", "philosophy", "metaphysics", "epistemology",
        ),
        "default_route": "[05] SƯU TẦM/[01] SÁCH/[01] TRIẾT HỌC",
    },
    {
        "code": "OCC",
        "ddc": "130",
        "vi": "Huyền Học & Cổ Học",
        "en": "Esoteric & Divination",
        "keywords": (
            "huyen hoc", "kinh dich", "tu vi", "phong thuy", "phi tinh", "bat tu",
            "chiem tinh", "tarot", "tuong phap", "dich ly", "co hoc",
        ),
        "default_route": "[05] SƯU TẦM/[01] SÁCH/[06] HUYỀN HỌC",
    },
    {
        "code": "PSY",
        "ddc": "150",
        "vi": "Tâm Lý Học",
        "en": "Psychology",
        "keywords": (
            "tam ly", "phan tam", "freud", "jung", "adler", "lacan", "hanh vi",
            "nhan cach", "tam than", "psychology", "cognitive", "psychotherapy",
        ),
        "default_route": "[05] SƯU TẦM/[01] SÁCH/[05] TÂM LÝ HỌC",
    },
    {
        "code": "REL",
        "ddc": "200",
        "vi": "Tôn Giáo – Tín Ngưỡng",
        "en": "Religion & Theology",
        "keywords": (
            "ton giao", "tin nguong", "phat giao", "cong giao", "kito", "hoi giao",
            "kinh thanh", "kinh phat", "thien tong", "dao giao", "nho giao", "theology", "buddhism",
        ),
        "default_route": "[05] SƯU TẦM/[01] SÁCH/[07] TÔN GIÁO",
    },
    {
        "code": "SOC",
        "ddc": "300",
        "vi": "Khoa Học Xã Hội & Nhân Học",
        "en": "Social Sciences",
        "keywords": (
            "xa hoi hoc", "nhan hoc", "chinh tri", "van hoa", "sociology", "anthropology", "politics",
        ),
        "default_route": "[05] SƯU TẦM/[01] SÁCH",
    },
    {
        "code": "ECO",
        "ddc": "330",
        "vi": "Kinh Tế & Quản Trị",
        "en": "Economics & Management",
        "keywords": (
            "kinh te", "tai chinh", "quan tri", "marketing", "chung khoan", "dau tu",
            "economics", "finance", "business", "management",
        ),
        "default_route": "[05] SƯU TẦM/[01] SÁCH/[04] KINH TẾ",
    },
    {
        "code": "LAW",
        "ddc": "340",
        "vi": "Luật Học & Pháp Lý",
        "en": "Law & Jurisprudence",
        "keywords": ("luat", "phap ly", "hien phap", "dan su", "hinh su", "law", "legal"),
        "default_route": "[05] SƯU TẦM/[01] SÁCH",
    },
    {
        "code": "EDU",
        "ddc": "370",
        "vi": "Giáo Dục & Học Thuật",
        "en": "Education",
        "keywords": ("giao duc", "su pham", "de thi", "luyen thi", "thpt", "dai hoc", "cao hoc", "hoc phan", "education"),
        "default_route": "[01] HỌC THUẬT",
    },
    {
        "code": "LNG",
        "ddc": "400",
        "vi": "Ngôn Ngữ & Ngoại Ngữ",
        "en": "Languages & Linguistics",
        "keywords": (
            "ngon ngu", "tieng anh", "tieng trung", "tieng phap", "tieng duc", "tieng nhat",
            "ielts", "toefl", "toeic", "hsk", "vstep", "linguistics", "grammar", "vocabulary",
        ),
        "default_route": "[01] HỌC THUẬT/[04] CHỨNG CHỈ",
    },
    {
        "code": "MAT",
        "ddc": "510",
        "vi": "Toán Học",
        "en": "Mathematics",
        "keywords": (
            "toan", "giai tich", "dai so", "hinh hoc", "xac suat", "thong ke", "tich phan",
            "ham so", "mathematics", "calculus", "algebra", "statistics",
        ),
        "default_route": "[01] HỌC THUẬT",
    },
    {
        "code": "SCI",
        "ddc": "500",
        "vi": "Khoa Học Tự Nhiên",
        "en": "Natural Sciences",
        "keywords": (
            "vat ly", "vat li", "hoa hoc", "sinh hoc", "thien van", "luong tu",
            "physics", "chemistry", "biology", "science",
        ),
        "default_route": "[05] SƯU TẦM/[01] SÁCH",
    },
    {
        "code": "MED",
        "ddc": "610",
        "vi": "Y Học & Sức Khỏe",
        "en": "Medicine & Health",
        "keywords": (
            "y hoc", "suc khoe", "giai phau", "benh hoc", "duoc hoc", "dong y",
            "dinh duong", "anatomy", "medical", "medicine", "clinical", "physiology", "pathology",
        ),
        "default_route": "[05] SƯU TẦM/[01] SÁCH/[14] SỨC KHOẺ - Y HỌC",
    },
    {
        "code": "TEC",
        "ddc": "004",
        "vi": "Công Nghệ & Khoa Học Máy Tính",
        "en": "Technology & Computing",
        "keywords": (
            "cong nghe", "may tinh", "lap trinh", "tri tue nhan tao", "python", "du lieu",
            "machine learning", "deep learning", "software", "computer", "algorithm", "ai", "mcp", "rag",
        ),
        "default_route": "[02] NGHIÊN CỨU",
    },
    {
        "code": "ART",
        "ddc": "700",
        "vi": "Nghệ Thuật & Âm Nhạc",
        "en": "Arts & Music",
        "keywords": ("am nhac", "nghe thuat", "hoi hoa", "kien truc", "dien anh", "music", "art", "cinema"),
        "default_route": "[05] SƯU TẦM/[04] ÂM NHẠC",
    },
    {
        "code": "LIT",
        "ddc": "800",
        "vi": "Văn Học & Sáng Tác",
        "en": "Literature",
        "keywords": ("van hoc", "tieu thuyet", "truyen", "tho", "thi tap", "ngu van", "literature", "novel", "poetry"),
        "default_route": "[05] SƯU TẦM/[01] SÁCH/[03] VĂN HỌC",
    },
    {
        "code": "HIS",
        "ddc": "900",
        "vi": "Lịch Sử & Địa Lý",
        "en": "History & Geography",
        "keywords": ("lich su", "su hoc", "dia li", "dia ly", "co dai", "trung dai", "history", "geography"),
        "default_route": "[05] SƯU TẦM/[01] SÁCH/[02] LỊCH SỬ",
    },
]


def _extract_path_indices(folder_path: str) -> List[int]:
    """Trích xuất chuỗi STT số học từ đường dẫn thư mục (ví dụ `[01] HỌC THUẬT/[02] CAO HỌC` → `[1, 2]`)."""
    rname = _cfg.ROOT_NAME
    parts = [p for p in nfc(folder_path or "").strip("/").split("/") if p]
    if parts and (parts[0] == rname or re.match(r"^\[[A-Za-z]\]\s+", parts[0])):
        parts = parts[1:]
    nums: List[int] = []
    for seg in parts:
        m = re.match(r"^(?:\[(\d{1,3})\]|(\d{1,3})(?:\.|\s*-\s*|\s+))", seg.strip())
        if m:
            nums.append(int(m.group(1) or m.group(2)))
    return nums


def infer_category_taxonomy(folder_path: str, text_hint: str = "") -> Dict[str, Any]:
    """
    Suy luận hệ thống phân loại quốc tế cho một thư mục/danh mục hoặc tài liệu:
    - Mã vùng KAS (`area_code`: `SYS`, `ACA`, `RES`, `CRE`, `EDT`, `COL`, `SYN`, `QAR`, `GEN`)
    - Mã lĩnh vực học thuật (`domain_code`: `PHI`, `MAT`, `MED`, `TEC`, ...) + Mã Dewey (`ddc`)
    - Mã Johnny.Decimal (`johnny_decimal`: `10`, `11`, `11.02`, ...)
    - Mã danh mục ISO (`iso_code`: `ACA-PHI-01`, `COL.PHI-01`, ...)
    """
    clean_path = nfc(folder_path or "").strip().rstrip("/")
    haystack = strip_accents(f"{clean_path} {text_hint}").lower()
    indices = _extract_path_indices(clean_path)

    # 1. Xác định vùng gốc (Area)
    area_code, area_base, area_vi, area_en = "GEN", 80, "Tổng Hợp", "General"
    parts = [p for p in clean_path.split("/") if p]
    top_seg = ""
    if parts:
        rname = _cfg.ROOT_NAME
        rel_parts = parts[1:] if (parts[0] == rname or re.match(r"^\[[A-Za-z]\]\s+", parts[0])) else parts
        top_seg = strip_accents(rel_parts[0]).lower() if rel_parts else ""
    for kws, code, base_num, vi_lbl, en_lbl in KAS_ROOT_AREA_MAP:
        if any(kw in top_seg for kw in kws):
            area_code, area_base, area_vi, area_en = code, base_num, vi_lbl, en_lbl
            break
    else:
        for kws, code, base_num, vi_lbl, en_lbl in KAS_ROOT_AREA_MAP:
            if any(kw in haystack for kw in kws):
                area_code, area_base, area_vi, area_en = code, base_num, vi_lbl, en_lbl
                break

    # 2. Xác định lĩnh vực tri thức (DDC / Domain) bằng điểm khớp từ khóa
    best_domain: Optional[Dict[str, Any]] = None
    best_score = 0
    for dom in INTERNATIONAL_DOMAIN_TAXONOMY:
        score = sum(2 if " " in kw else 1 for kw in dom["keywords"] if kw in haystack)
        if score > best_score:
            best_score = score
            best_domain = dom

    domain_code = best_domain["code"] if best_domain else "GEN"
    ddc_code = best_domain["ddc"] if best_domain else "000"
    domain_vi = best_domain["vi"] if best_domain else area_vi
    domain_en = best_domain["en"] if best_domain else area_en
    default_route = best_domain["default_route"] if best_domain else ""

    # 3. Sinh mã Johnny.Decimal (`10-19` / `11` / `11.02`) & mã ISO phân cấp (`COL-PHI-01`)
    if not indices:
        jd_code = f"{area_base:02d}"
        seq_suffix = "00"
    elif len(indices) == 1:
        jd_code = f"{area_base:02d}-{area_base + 9:02d}"
        seq_suffix = f"{indices[0]:02d}"
    elif len(indices) == 2:
        cat_num = area_base + min(9, max(0, indices[1]))
        jd_code = f"{cat_num:02d}"
        seq_suffix = f"{indices[1]:02d}"
    else:
        cat_num = area_base + min(9, max(0, indices[1]))
        item_num = min(99, max(1, indices[2]))
        jd_code = f"{cat_num:02d}.{item_num:02d}"
        seq_suffix = f"{indices[1]:02d}.{indices[2]:02d}"

    if domain_code != "GEN" and domain_code != area_code:
        iso_code = f"{area_code}.{domain_code}-{seq_suffix}"
    else:
        iso_code = f"{area_code}-{seq_suffix}"

    return {
        "area_code": area_code,
        "area_vi": area_vi,
        "area_en": area_en,
        "domain_code": domain_code,
        "domain_vi": domain_vi,
        "domain_en": domain_en,
        "ddc": ddc_code,
        "johnny_decimal": jd_code,
        "iso_code": iso_code,
        "default_route": default_route,
        "confidence": round(min(0.95, 0.55 + best_score * 0.12), 2) if best_domain else 0.50,
    }


def _slugify_ascii(text: str, sep: str = "_") -> str:
    s = strip_accents(nfc(text or "")).lower()
    s = re.sub(r"[^a-z0-9]+", sep, s).strip(sep)
    return s or "item"


def render_catalog_title_v8(
    folder_path: str,
    *,
    profile: str = "iso_archival_v8",
    context_segments: Optional[Sequence[str]] = None,
    is_list_copy: bool = False,
) -> str:
    """
    Sinh tên bảng Danh Mục theo hồ sơ chuẩn quốc tế V8:
    - `academic_v7`          : `Danh Mục Hệ Thống - <Tên>[, <Ngữ Cảnh>]`
    - `iso_archival_v8`      : `CAT-<ISO_CODE> - <Tên>[, <Ngữ Cảnh>]`
    - `johnny_decimal_v8`    : `<JD_CODE> <Tên>[, <Ngữ Cảnh>]`
    - `bilingual_academic_v8`: `Catalog [<AREA>-<DOMAIN> · DDC <DDC>] - <Tên>[, <Ngữ Cảnh>]`
    - `posix_flat_v8`        : `cat_<iso_code_slug>_<ten_slug>[__<ngu_canh_slug>]`
    """
    prof = (profile or "academic_v7").strip()
    if prof not in CATALOG_NAMING_PROFILES:
        prof = "academic_v7"
    if prof == "academic_v7":
        return normalize_catalog_title(folder_path, context_segments=context_segments, is_list_copy=is_list_copy)

    clean = nfc(folder_path or "").strip().rstrip("/")
    rname = _cfg.ROOT_NAME
    is_root = not clean or clean == rname or ("/" not in clean and bool(re.match(r"^\[[A-Za-z]\]\s+", clean)))
    seg = _root_display_label(clean or rname) if is_root else normalize_catalog_segment(clean.split("/")[-1])
    ctx_list = [s for s in (context_segments or []) if s]
    if is_root and is_list_copy:
        ctx_list = ["Bản Danh Sách"]
    ctx_str = ", ".join(ctx_list)
    tax = infer_category_taxonomy(clean)

    if prof == "iso_archival_v8":
        code = "ROOT" if is_root else tax["iso_code"]
        base = f"CAT-{code} - {seg}"
        return f"{base}, {ctx_str}" if ctx_str else base

    if prof == "johnny_decimal_v8":
        jd = "00.00" if is_root else tax["johnny_decimal"]
        base = f"{jd} {seg}"
        return f"{base}, {ctx_str}" if ctx_str else base

    if prof == "bilingual_academic_v8":
        tag = "ROOT · DDC 000" if is_root else f"{tax['area_code']}-{tax['domain_code']} · DDC {tax['ddc']}"
        base = f"Catalog [{tag}] - {seg}"
        return f"{base}, {ctx_str}" if ctx_str else base

    # posix_flat_v8
    code_slug = "root" if is_root else _slugify_ascii(tax["iso_code"], "_")
    seg_slug = _slugify_ascii(seg, "_")
    if ctx_list:
        ctx_slug = "__".join(_slugify_ascii(c, "_") for c in ctx_list)
        return f"cat_{code_slug}_{seg_slug}__{ctx_slug}"
    return f"cat_{code_slug}_{seg_slug}"


def compute_catalog_titles_v8(
    folder_paths: Iterable[str],
    *,
    profile: str = "iso_archival_v8",
    policy: Optional[Dict[str, Any]] = None,
) -> Dict[str, Dict[str, Any]]:
    """
    Tính tên danh mục V8 ĐỘC NHẤT 100% (Zero-Collision) kèm toàn bộ siêu dữ liệu phân loại (ISO, DDC, Johnny.Decimal).
    Trả về `{folder_path: {title, profile, taxonomy, disambiguation_level}}`.
    """
    prof = profile if profile in CATALOG_NAMING_PROFILES else "academic_v7"
    pol = _effective_policy(policy)
    generic_keys = {_norm_key(g) for g in pol.get("generic_names") or []}
    max_levels = max(1, int(pol.get("max_disambiguate_levels", 2)))
    rname = _cfg.ROOT_NAME

    clean_paths = sorted(dict.fromkeys(nfc(p).strip().rstrip("/") for p in folder_paths if p))
    base_seg: Dict[str, str] = {}
    ancestors: Dict[str, List[str]] = {}
    taxonomies: Dict[str, Dict[str, Any]] = {}

    for p in clean_paths:
        taxonomies[p] = infer_category_taxonomy(p)
        if p == rname or ("/" not in p):
            base_seg[p] = _root_display_label(p)
            ancestors[p] = []
            continue
        parts = p.split("/")
        rel_parts = parts[1:] if (rname and parts[0] == rname) else parts[1:]
        base_seg[p] = normalize_catalog_segment(rel_parts[-1])
        anc_segs = [normalize_catalog_segment(seg) for seg in reversed(rel_parts[:-1])]
        ancestors[p] = [s for s in anc_segs if s]

    levels: Dict[str, int] = {
        p: (1 if (p != rname and "/" in p and _norm_key(base_seg[p]) in generic_keys and ancestors[p]) else 0)
        for p in clean_paths
    }

    def _render_path(p: str, lv: int) -> str:
        ctx: List[str] = []
        if lv > 0 and ancestors[p]:
            seen_k = {_norm_key(base_seg[p])}
            for cand in ancestors[p]:
                ck = _norm_key(cand)
                if ck in seen_k:
                    continue
                seen_k.add(ck)
                ctx.append(cand)
                if len(ctx) >= lv:
                    break
        return render_catalog_title_v8(p, profile=prof, context_segments=ctx)

    titles: Dict[str, str] = {}
    for _ in range(12):
        titles = {p: _render_path(p, levels[p]) for p in clean_paths}
        counts = collections.Counter(_norm_key(t) for t in titles.values())
        colliding = [p for p, t in titles.items() if counts[_norm_key(t)] > 1]
        if not colliding:
            break
        progressed = False
        for p in colliding:
            cap = max(max_levels, len(ancestors[p]))
            if levels[p] < cap:
                levels[p] += 1
                progressed = True
        if not progressed:
            by_key: Dict[str, List[str]] = collections.defaultdict(list)
            for p in colliding:
                by_key[_norm_key(titles[p])].append(p)
            for group in by_key.values():
                if len(group) <= 1:
                    continue
                for idx_i, p in enumerate(sorted(group), start=1):
                    sep = "_" if prof == "posix_flat_v8" else " "
                    suffix = f"{idx_i:02d}" if prof == "posix_flat_v8" else f"({idx_i})"
                    titles[p] = f"{titles[p]}{sep}{suffix}"
            break

    return {
        p: {
            "title": titles[p],
            "profile": prof,
            "taxonomy": taxonomies[p],
            "disambiguation_level": levels[p],
        }
        for p in clean_paths
    }


def build_catalog_taxonomy_plan(
    index: Dict[str, Dict[str, Any]],
    *,
    profile: str = "iso_archival_v8",
    branch: Optional[str] = None,
    policy: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Lập bản đồ danh mục & phân loại quốc tế V8 cho toàn kho (chỉ đọc, 0 va chạm):
    - Đánh giá phạm vi tinh gọn thông minh (`should_have_catalog`)
    - Sinh mã phân loại ISO/DDC/Johnny.Decimal & tên danh mục V8 theo hồ sơ `profile`
    - Thống kê phân bố theo lĩnh vực tri thức (DDC) & kiểm chứng 0 trùng tên.
    """
    prof = profile if profile in CATALOG_NAMING_PROFILES else "iso_archival_v8"
    decisions = evaluate_catalog_scope(index, branch=branch, policy=policy)
    included_paths = [p for p, d in decisions.items() if d.include]
    v8_map = compute_catalog_titles_v8(included_paths, profile=prof, policy=policy)

    entries: List[Dict[str, Any]] = []
    domain_counts: collections.Counter[str] = collections.Counter()
    area_counts: collections.Counter[str] = collections.Counter()
    title_counter: collections.Counter[str] = collections.Counter()

    for p in sorted(included_paths):
        dec = decisions[p]
        rec = v8_map[p]
        tax = rec["taxonomy"]
        domain_counts[f"{tax['domain_code']} ({tax['domain_vi']})"] += 1
        area_counts[f"{tax['area_code']} ({tax['area_vi']})"] += 1
        title_counter[_norm_key(rec["title"])] += 1
        entries.append(
            {
                "folder_path": p,
                "depth": dec.depth,
                "direct_items": dec.direct_items,
                "reason": dec.reason,
                "v7_title": dec.final_title,
                "v8_title": rec["title"],
                "iso_code": tax["iso_code"],
                "johnny_decimal": tax["johnny_decimal"],
                "ddc": tax["ddc"],
                "area_code": tax["area_code"],
                "domain_code": tax["domain_code"],
                "domain_vi": tax["domain_vi"],
                "domain_en": tax["domain_en"],
                "disambiguation_level": rec["disambiguation_level"],
            }
        )

    collisions = sum(1 for c in title_counter.values() if c > 1)
    return {
        "ok": True,
        "profile": prof,
        "profile_meta": CATALOG_NAMING_PROFILES[prof],
        "summary": {
            "total_evaluated_folders": len(decisions),
            "eligible_catalogs": len(entries),
            "pruned_folders": len(decisions) - len(entries),
            "collisions": collisions,
            "by_area": dict(area_counts.most_common()),
            "by_domain": dict(domain_counts.most_common()),
        },
        "entries": entries,
    }


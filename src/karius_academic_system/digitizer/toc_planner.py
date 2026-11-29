"""Trích xuất Mục lục, lập kế hoạch đơn vị nội dung và chia nhỏ / gộp đơn vị (`toc_planner.py`)."""

from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from PIL import Image  # type: ignore

from karius_academic_system.core.ocr import resolve_tesseract_lang
from karius_academic_system.core.tools_env import find_cli_tool
from karius_academic_system.digitizer.image_preprocessor import preprocess_scan_page
from karius_academic_system.digitizer.models import (
    ContentUnit,
    PipelineManifest,
    SourceProfile,
    TOCEntry,
    UnitQAReport,
)
from karius_academic_system.digitizer.text_normalizer import strip_accents


def scan_printed_toc_entries(
    pdf_path: Path,
    total_pages: int,
    tessdata_dir: Optional[Path] = None,
) -> Tuple[List[TOCEntry], List[int]]:
    """Quét tìm trang `MỤC LỤC` ở đầu (trang 1..12) và cuối sách (15 trang cuối) trong PDF quét ảnh."""
    tess_bin = find_cli_tool("tesseract")
    if not tess_bin:
        return [], []

    lang_str, sys_td = resolve_tesseract_lang()
    use_lang = "vie" if "vie" in (lang_str or "") else (lang_str or "eng")
    td = str(tessdata_dir) if (tessdata_dir and tessdata_dir.exists()) else sys_td
    tess_args = ["--tessdata-dir", td] if td else []

    pymupdf_doc = None
    try:
        import pymupdf  # type: ignore

        pymupdf_doc = pymupdf.open(str(pdf_path))
    except ImportError:
        pass

    candidate_pages = sorted(set(list(range(0, min(12, total_pages))) + list(range(max(0, total_pages - 15), total_pages))))
    env = os.environ.copy()
    env["OMP_THREAD_LIMIT"] = "1"
    toc_pages: List[int] = []
    entries: List[TOCEntry] = []
    in_toc = False

    try:
        for idx in candidate_pages:
            prep = preprocess_scan_page(pdf_path, idx, scale=1.25, pymupdf_doc=pymupdf_doc)
            if prep.is_color_cover:
                continue
            with tempfile.NamedTemporaryFile(suffix=".png", delete=True) as tmp:
                Image.fromarray(prep.enhanced_gray, mode="L").save(tmp.name, format="PNG")
                proc = subprocess.run(
                    [tess_bin, tmp.name, "stdout", *tess_args, "-l", use_lang, "--psm", "6"],
                    capture_output=True,
                    text=True,
                    env=env,
                    timeout=35,
                )
                txt = proc.stdout or ""

            ascii_up = strip_accents(txt).upper()
            dotted_lines = len(re.findall(r"[\.\-]{4,}\s*\d{1,4}", txt))
            if "MUC LUC" in ascii_up or (in_toc and dotted_lines >= 3) or dotted_lines >= 6:
                in_toc = True
                toc_pages.append(idx + 1)
                for raw_ln in txt.splitlines():
                    ln = raw_ln.strip()
                    if not ln or re.match(r"^MỤC\s+LỤC$", ln, re.I):
                        continue
                    m = re.match(r"^(.*?)\s*[\.\-·_]{2,}\s*(\d{1,4})\s*$", ln)
                    if not m:
                        m = re.match(r"^((?:CHƯƠNG|PHẦN|\d+\.)\s+.*?)\s+(\d{1,4})\s*$", ln, re.I)
                    if m:
                        title = re.sub(r"[\.\-·_]{2,}", " ", m.group(1)).strip(" .-")
                        pnum = int(m.group(2))
                        lvl = 1 if re.match(r"^(CHƯƠNG|PHẦN|CHAPTER|PART)\b", strip_accents(title), re.I) else 2
                        entries.append(TOCEntry(level=lvl, title=title, printed_page=pnum))
    finally:
        if pymupdf_doc is not None:
            pymupdf_doc.close()

    return entries, toc_pages


def build_plan_from_toc_or_pages(
    source_profile: SourceProfile,
    *,
    max_pages_per_unit: int = 75,
    toc_entries: Optional[List[TOCEntry]] = None,
    document_title: str = "",
    document_authors: str = "",
    publisher_info: str = "",
) -> PipelineManifest:
    """Tự động chia đơn vị nội dung theo Mục lục (nếu có) hoặc theo kích thước trang cân đối."""
    total = max(1, source_profile.total_pages)
    toc_list = list(toc_entries or [])
    chapters = [e for e in toc_list if e.level == 1 and (e.pdf_page or e.printed_page)]

    units: List[ContentUnit] = []
    if len(chapters) >= 2 and total > max_pages_per_unit:
        # Sắp xếp các chương theo trang ước lượng và chia thành các đơn vị cân đối
        chap_starts = [max(1, min(total, int(c.pdf_page or c.printed_page or 1))) for c in chapters]
        if chap_starts[0] > 1:
            chap_starts[0] = 1
        for i, ch in enumerate(chapters):
            start_p = chap_starts[i]
            end_p = (chap_starts[i + 1] - 1) if (i + 1 < len(chap_starts)) else total
            if end_p < start_p:
                continue
            span = end_p - start_p + 1
            if span <= int(max_pages_per_unit * 1.4):
                u_idx = len(units) + 1
                units.append(
                    ContentUnit(
                        unit_id=f"unit_{u_idx:02d}",
                        order=u_idx,
                        title=f"Đơn vị {u_idx:02d} — {ch.title}",
                        pdf_page_start=start_p,
                        pdf_page_end=end_p,
                        toc_entries=[
                            e for e in toc_list if start_p <= int(e.pdf_page or e.printed_page or start_p) <= end_p
                        ],
                    )
                )
            else:
                # Tự chia nhỏ chương quá dài thành các phần đều nhau
                part_no = 1
                for sub_s in range(start_p, end_p + 1, max_pages_per_unit):
                    sub_e = min(end_p, sub_s + max_pages_per_unit - 1)
                    u_idx = len(units) + 1
                    units.append(
                        ContentUnit(
                            unit_id=f"unit_{u_idx:02d}",
                            order=u_idx,
                            title=f"Đơn vị {u_idx:02d} — {ch.title} (Phần {part_no})",
                            pdf_page_start=sub_s,
                            pdf_page_end=sub_e,
                            toc_entries=[
                                e for e in toc_list if sub_s <= int(e.pdf_page or e.printed_page or sub_s) <= sub_e
                            ],
                        )
                    )
                    part_no += 1
    elif total <= max_pages_per_unit:
        units.append(
            ContentUnit(
                unit_id="unit_01",
                order=1,
                title=f"Đơn vị 01 — {document_title or Path(source_profile.original_name).stem}",
                pdf_page_start=1,
                pdf_page_end=total,
                toc_entries=toc_list,
            )
        )
    else:
        idx = 1
        for start in range(1, total + 1, max_pages_per_unit):
            end = min(total, start + max_pages_per_unit - 1)
            units.append(
                ContentUnit(
                    unit_id=f"unit_{idx:02d}",
                    order=idx,
                    title=f"Đơn vị {idx:02d} (Trang {start}–{end})",
                    pdf_page_start=start,
                    pdf_page_end=end,
                )
            )
            idx += 1

    title_final = document_title or Path(source_profile.original_name).stem
    return PipelineManifest(
        project_id=re.sub(r"\W+", "_", title_final.lower()).strip("_")[:80] or "digitization_project",
        document_title=title_final,
        document_authors=document_authors,
        publisher_info=publisher_info,
        source_profile=source_profile,
        master_toc=toc_list,
        units=units,
    )


def split_unit_in_manifest(manifest: PipelineManifest, unit_id: str, split_at_pdf_page: int) -> PipelineManifest:
    """Chia nhỏ một đơn vị nội dung thành 2 đơn vị tại trang chỉ định."""
    new_units: List[ContentUnit] = []
    for u in manifest.units:
        if u.unit_id != unit_id:
            new_units.append(u)
            continue
        if not (u.pdf_page_start < split_at_pdf_page <= u.pdf_page_end):
            raise ValueError(f"Trang tách {split_at_pdf_page} phải nằm trong ({u.pdf_page_start}, {u.pdf_page_end}]")
        part_a = ContentUnit(
            unit_id=f"{u.unit_id}a",
            order=u.order,
            title=f"{u.title} (Phần 1: tr.PDF {u.pdf_page_start}–{split_at_pdf_page - 1})",
            pdf_page_start=u.pdf_page_start,
            pdf_page_end=split_at_pdf_page - 1,
            start_heading_anchor=u.start_heading_anchor,
            toc_entries=[e for e in u.toc_entries if (e.pdf_page or 0) < split_at_pdf_page],
        )
        part_b = ContentUnit(
            unit_id=f"{u.unit_id}b",
            order=u.order + 1,
            title=f"{u.title} (Phần 2: tr.PDF {split_at_pdf_page}–{u.pdf_page_end})",
            pdf_page_start=split_at_pdf_page,
            pdf_page_end=u.pdf_page_end,
            end_before_heading_anchor=u.end_before_heading_anchor,
            toc_entries=[e for e in u.toc_entries if (e.pdf_page or 0) >= split_at_pdf_page],
        )
        new_units.extend([part_a, part_b])

    for i, u in enumerate(new_units, 1):
        u.order = i
    manifest.units = new_units
    return manifest


def merge_units_in_manifest(manifest: PipelineManifest, unit_id_first: str, unit_id_second: str) -> PipelineManifest:
    """Gộp hai đơn vị nội dung liền kề thành một đơn vị duy nhất."""
    idx1 = next((i for i, u in enumerate(manifest.units) if u.unit_id == unit_id_first), -1)
    idx2 = next((i for i, u in enumerate(manifest.units) if u.unit_id == unit_id_second), -1)
    if idx1 < 0 or idx2 != idx1 + 1:
        raise ValueError("Chỉ có thể gộp hai đơn vị nội dung liền kề nhau.")
    u1, u2 = manifest.units[idx1], manifest.units[idx2]
    merged = ContentUnit(
        unit_id=f"{u1.unit_id}_{u2.unit_id}",
        order=u1.order,
        title=f"{u1.title} + {u2.title}",
        pdf_page_start=u1.pdf_page_start,
        pdf_page_end=u2.pdf_page_end,
        printed_page_start=u1.printed_page_start,
        printed_page_end=u2.printed_page_end,
        start_heading_anchor=u1.start_heading_anchor,
        end_before_heading_anchor=u2.end_before_heading_anchor,
        toc_entries=u1.toc_entries + u2.toc_entries,
    )
    new_units = manifest.units[:idx1] + [merged] + manifest.units[idx2 + 1 :]
    for i, u in enumerate(new_units, 1):
        u.order = i
    manifest.units = new_units
    return manifest


def save_manifest(manifest: PipelineManifest, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(manifest.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")


def load_manifest(path: Path) -> PipelineManifest:
    data: Dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    sp = SourceProfile(**data["source_profile"])
    mtoc = [TOCEntry(**e) for e in data.get("master_toc", [])]
    units: List[ContentUnit] = []
    for ud in data.get("units", []):
        ud = dict(ud)
        t_entries = [TOCEntry(**e) for e in ud.pop("toc_entries", [])]
        qa_raw = ud.pop("qa_report", None)
        qa = UnitQAReport(**qa_raw) if qa_raw else None
        units.append(ContentUnit(**ud, toc_entries=t_entries, qa_report=qa))
    return PipelineManifest(
        project_id=data["project_id"],
        document_title=data["document_title"],
        document_authors=data.get("document_authors", ""),
        publisher_info=data.get("publisher_info", ""),
        source_profile=sp,
        master_toc=mtoc,
        units=units,
        drive_root_folder_id=data.get("drive_root_folder_id", ""),
        drive_units_folder_id=data.get("drive_units_folder_id", ""),
        drive_master_folder_id=data.get("drive_master_folder_id", ""),
        drive_code_folder_id=data.get("drive_code_folder_id", ""),
        master_docx_path=data.get("master_docx_path", ""),
        master_drive_file_id=data.get("master_drive_file_id", ""),
        awaiting_final_merge_confirmation=data.get("awaiting_final_merge_confirmation", True),
    )

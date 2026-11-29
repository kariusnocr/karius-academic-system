"""Bộ điều phối xử lý cuốn chiếu tự động qua toàn bộ các đơn vị nội dung (`batch_runner.py`).

Thực thi tuần tự (cuốn chiếu) các đơn vị nội dung chưa hoàn tất từ đầu đến cuối tài liệu:
- Tận dụng bộ nhớ đệm trang (`page_cache`) để không phải nhận dạng lại các trang ranh giới dùng chung
  hoặc các trang đã hoàn tất trước đó nếu quy trình tạm dừng/tiếp tục.
- Ngay khi xong từng đơn vị: hậu kiểm `qa_auditor`, kết xuất `.docx` chuẩn Times New Roman, kiểm định kỹ thuật OOXML,
  tải tệp `.docx` của đơn vị đó lên Google Drive (nếu bật) và lưu bền vững `manifest.json`.
- Sau khi hoàn tất 100% các đơn vị nội dung, xuất báo cáo tổng kết toàn cục (`rolling_summary.json`),
  sao lưu gói mã nguồn phân hệ `digitizer` và chuyển sang trạng thái chờ xác nhận tổng hợp bản hoàn chỉnh.
"""

from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from karius_academic_system.digitizer.docx_builder import build_unit_docx
from karius_academic_system.digitizer.drive_sync import package_source_code_zip, upload_or_update_drive_file
from karius_academic_system.digitizer.intake_router import extract_blocks_from_non_pdf
from karius_academic_system.digitizer.models import UnitQAReport
from karius_academic_system.digitizer.ocr_engine import process_pdf_unit
from karius_academic_system.digitizer.qa_auditor import audit_and_refine_unit_blocks, verify_docx_integrity
from karius_academic_system.digitizer.toc_planner import load_manifest, save_manifest

DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def slug_filename(title: str) -> str:
    """Chuẩn hóa tiêu đề đơn vị thành tên tệp an toàn giữ nguyên dấu tiếng Việt."""
    clean = re.sub(r"[^\w\s\-À-ỹ]", "", title, flags=re.UNICODE).strip()
    clean = re.sub(r"[\s\-]+", "_", clean)
    return clean[:110] or "Don_Vi"


def run_rolling_pipeline(
    work_dir: Path,
    *,
    max_workers: int = 2,
    upload_to_drive: bool = True,
    tessdata_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    """Xử lý cuốn chiếu tuần tự toàn bộ các đơn vị chưa hoàn tất cho đến hết tài liệu."""
    work_dir = Path(work_dir).resolve()
    manifest_path = work_dir / "manifest.json"
    manifest = load_manifest(manifest_path)
    src_path = Path(manifest.source_profile.source_path)

    total_units = len(manifest.units)
    unit_summaries: List[Dict[str, Any]] = []
    t_batch_start = time.time()

    for idx, unit in enumerate(manifest.units, 1):
        if unit.status == "confirmed" and unit.output_docx_path and Path(unit.output_docx_path).exists():
            print(
                f"[{idx:02d}/{total_units:02d}] Bỏ qua {unit.unit_id} (đã hoàn thành & xác nhận: {Path(unit.output_docx_path).name})",
                flush=True,
            )
            if unit.qa_report:
                unit_summaries.append(
                    {
                        "unit_id": unit.unit_id,
                        "title": unit.title,
                        "pages": f"{unit.pdf_page_start}-{unit.pdf_page_end}",
                        "chars": unit.qa_report.normalized_chars,
                        "words": unit.qa_report.word_count,
                        "headings": unit.qa_report.heading_count,
                        "footnotes": unit.qa_report.footnote_count,
                        "drive_url": unit.drive_web_url,
                    }
                )
            continue

        t_u0 = time.time()
        print(
            f"[{idx:02d}/{total_units:02d}] Đang xử lý {unit.unit_id}: {unit.title} "
            f"(PDF tr.{unit.pdf_page_start}–{unit.pdf_page_end}, {unit.page_count} trang)...",
            flush=True,
        )
        unit.status = "processing"
        save_manifest(manifest, manifest_path)

        if manifest.source_profile.detected_format.startswith("pdf"):
            blocks, qa = process_pdf_unit(
                pdf_path=src_path,
                unit=unit,
                all_toc_entries=manifest.master_toc,
                running_title=manifest.document_title,
                work_dir=work_dir,
                tessdata_dir=tessdata_dir,
                max_workers=max_workers,
            )
        else:
            blocks = extract_blocks_from_non_pdf(src_path, work_dir / "media" / unit.unit_id)
            chars = sum(len(b.text) for b in blocks)
            words = sum(len(b.text.split()) for b in blocks)
            qa = UnitQAReport(
                unit_id=unit.unit_id,
                pages_expected=1,
                pages_processed=1,
                raw_ocr_chars=chars,
                normalized_chars=chars,
                word_count=words,
                paragraph_count=len(blocks),
                heading_count=sum(1 for b in blocks if b.block_type.startswith("heading_")),
                footnote_count=0,
                media_count=sum(1 for b in blocks if b.block_type == "media"),
                table_count=sum(1 for b in blocks if b.block_type == "table"),
                avg_ocr_confidence=100.0,
                low_confidence_repaired=0,
                orthographic_fixes_count=0,
                char_retention_ratio=1.0,
            )

        blocks, audit_summary = audit_and_refine_unit_blocks(unit, blocks)
        qa.orthographic_fixes_count += int(audit_summary.get("extra_orthographic_fixes", 0))
        qa.heading_count = (
            int(audit_summary["final_heading_1_count"])
            + int(audit_summary["final_heading_2_count"])
            + int(audit_summary["final_heading_3_count"])
        )
        qa.normalized_chars = sum(len(b.text) for b in blocks if b.text)

        blocks_dir = work_dir / "blocks"
        blocks_dir.mkdir(parents=True, exist_ok=True)
        blocks_json = blocks_dir / f"{unit.unit_id}_blocks.json"
        blocks_json.write_text(json.dumps([b.to_dict() for b in blocks], ensure_ascii=False, indent=2), encoding="utf-8")

        out_dir = work_dir / "outputs" / "units"
        docx_name = f"{unit.order:02d}_{slug_filename(unit.title)}.docx"
        out_docx = build_unit_docx(manifest, unit, blocks, out_dir / docx_name)
        docx_check = verify_docx_integrity(out_docx)

        qa_path = work_dir / "outputs" / "qa" / f"{unit.unit_id}_qa.json"
        qa_path.parent.mkdir(parents=True, exist_ok=True)
        qa_payload = {**qa.to_dict(), "audit_summary": audit_summary, "docx_integrity": docx_check}
        qa_path.write_text(json.dumps(qa_payload, ensure_ascii=False, indent=2), encoding="utf-8")

        unit.output_docx_path = str(out_docx)
        unit.output_json_blocks_path = str(blocks_json)
        unit.qa_report = qa
        unit.status = "confirmed"

        if manifest.drive_units_folder_id and upload_to_drive:
            fid, url = upload_or_update_drive_file(out_docx, manifest.drive_units_folder_id, mime_type=DOCX_MIME)
            unit.drive_file_id = fid
            unit.drive_web_url = url

        save_manifest(manifest, manifest_path)
        elapsed_u = time.time() - t_u0
        print(
            f"  [OK] Xong {unit.unit_id} sau {elapsed_u:.1f}s | {qa.normalized_chars:,} ký tự ({qa.word_count:,} từ) | "
            f"{qa.heading_count} tiêu đề | {qa.footnote_count} chú thích | Drive: {unit.drive_web_url or '(local)'}",
            flush=True,
        )
        unit_summaries.append(
            {
                "unit_id": unit.unit_id,
                "title": unit.title,
                "pages": f"{unit.pdf_page_start}-{unit.pdf_page_end}",
                "chars": qa.normalized_chars,
                "words": qa.word_count,
                "headings": qa.heading_count,
                "footnotes": qa.footnote_count,
                "drive_url": unit.drive_web_url,
            }
        )

    code_root = Path(__file__).resolve().parent
    zip_out = work_dir / "outputs" / "kas_digitizer_source_code.zip"
    package_source_code_zip(code_root, zip_out, archive_prefix="karius_academic_system/digitizer")
    if manifest.drive_code_folder_id and upload_to_drive:
        upload_or_update_drive_file(zip_out, manifest.drive_code_folder_id)

    total_chars_all = sum(int(u["chars"]) for u in unit_summaries)
    total_words_all = sum(int(u["words"]) for u in unit_summaries)
    summary_report = {
        "project_id": manifest.project_id,
        "document_title": manifest.document_title,
        "units_completed": len(unit_summaries),
        "units_expected": total_units,
        "total_normalized_chars": total_chars_all,
        "total_words": total_words_all,
        "elapsed_seconds": round(time.time() - t_batch_start, 1),
        "awaiting_final_merge_confirmation": manifest.awaiting_final_merge_confirmation,
        "units": unit_summaries,
    }
    summary_path = work_dir / "outputs" / "rolling_summary.json"
    summary_path.parent.mkdir(parents=True, exist_ok=True)
    summary_path.write_text(json.dumps(summary_report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(
        f"=== HOÀN TẤT CUỐN CHIẾU {len(unit_summaries)}/{total_units} ĐƠN VỊ | TỔNG {total_chars_all:,} KÝ TỰ ({total_words_all:,} TỪ) ===",
        flush=True,
    )
    return summary_report

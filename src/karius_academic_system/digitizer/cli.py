"""Giao diện dòng lệnh điều phối phân hệ Số hóa & Chuyển đổi Tài liệu (`kas so-hoa` / `kas digitize`).

Hỗ trợ cả tên lệnh tiếng Anh và bí danh tiếng Việt:
- `inspect` (`phan-tich`)         : Phân tích định dạng thực, ngôn ngữ, trang phi ngôn ngữ & đề xuất quy trình.
- `plan` (`lap-ke-hoach`)         : Khởi tạo kế hoạch chia đơn vị nội dung (`manifest.json`) dựa theo Mục lục/trang.
- `process-unit` (`xu-ly-don-vi`) : Xử lý 1 đơn vị nội dung → xuất `.docx` Times New Roman + báo cáo QA + tải lên Drive.
- `process-rolling` (`cuon-chieu`): Xử lý cuốn chiếu tuần tự toàn bộ các đơn vị còn lại cho đến hết.
- `reaudit-unit` (`hau-kiem`)     : Chạy lại bộ hậu kiểm `qa_auditor` trên khối JSON đã lưu và tái xuất `.docx` tức thì.
- `confirm-unit` (`xac-nhan`)     : Đánh dấu người dùng đã xác nhận hoàn thành một đơn vị nội dung.
- `split-unit` (`chia-nho`)       : Chia nhỏ thêm một đơn vị nội dung tại trang PDF chỉ định.
- `merge-units` (`gop-don-vi`)    : Gộp hai đơn vị nội dung liền kề.
- `assemble-master` (`tong-hop`)  : Tổng hợp tất cả đơn vị đã hoàn thành thành một bản `.docx` hoàn chỉnh duy nhất.
- `sync-code` (`sao-luu-ma`)      : Đóng gói và sao lưu mã nguồn phân hệ `digitizer` lên Google Drive.
- `textlayer` (`pdf-chu`)         : Pipeline PDF *có lớp chữ* → `.docx` (extract/build/merge/qa/audit/units), không cần OCR.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import List, Optional

from karius_academic_system.digitizer.batch_runner import DOCX_MIME, run_rolling_pipeline, slug_filename
from karius_academic_system.digitizer.docx_builder import assemble_master_docx, build_unit_docx
from karius_academic_system.digitizer.drive_sync import (
    initialize_project_drive_folders,
    package_source_code_zip,
    upload_or_update_drive_file,
)
from karius_academic_system.digitizer.intake_router import extract_blocks_from_non_pdf, profile_source
from karius_academic_system.digitizer.models import DocumentBlock, MediaAsset, TableData, TOCEntry, UnitQAReport
from karius_academic_system.digitizer.ocr_engine import process_pdf_unit
from karius_academic_system.digitizer.qa_auditor import audit_and_refine_unit_blocks, verify_docx_integrity
from karius_academic_system.digitizer.toc_planner import (
    build_plan_from_toc_or_pages,
    load_manifest,
    merge_units_in_manifest,
     save_manifest,
    scan_printed_toc_entries,
    split_unit_in_manifest,
)


def cmd_inspect(args: argparse.Namespace) -> int:
    prof = profile_source(Path(args.input).expanduser())
    print(json.dumps(prof.to_dict(), ensure_ascii=False, indent=2))
    return 0


def cmd_plan(args: argparse.Namespace) -> int:
    src = Path(args.input).expanduser().resolve()
    work_dir = Path(args.work_dir).expanduser().resolve()
    work_dir.mkdir(parents=True, exist_ok=True)
    prof = profile_source(src)

    toc_entries: List[TOCEntry] = []
    if args.toc_json:
        raw_toc = json.loads(Path(args.toc_json).expanduser().read_text(encoding="utf-8"))
        toc_entries = [TOCEntry(**item) for item in raw_toc]
    elif args.scan_toc and prof.detected_format.startswith("pdf"):
        td = Path(args.tessdata_dir).expanduser() if args.tessdata_dir else None
        scanned_entries, toc_pages = scan_printed_toc_entries(src, prof.total_pages, tessdata_dir=td)
        toc_entries = scanned_entries
        if toc_pages:
            prof.has_printed_toc = True
            prof.printed_toc_pages = toc_pages

    manifest = build_plan_from_toc_or_pages(
        prof,
        max_pages_per_unit=args.max_pages,
        toc_entries=toc_entries,
        document_title=args.title,
        document_authors=args.authors,
        publisher_info=args.publisher,
    )

    if args.drive_parent_id:
        folders = initialize_project_drive_folders(args.drive_parent_id, args.drive_folder_name)
        manifest.drive_root_folder_id = folders["root_id"]
        manifest.drive_units_folder_id = folders["units_id"]
        manifest.drive_master_folder_id = folders["master_id"]
        manifest.drive_code_folder_id = folders["code_id"]

    manifest_path = work_dir / "manifest.json"
    save_manifest(manifest, manifest_path)
    print(f"Đã lưu kế hoạch xử lý ({len(manifest.units)} đơn vị nội dung) tại: {manifest_path}")
    return 0


def cmd_process_unit(args: argparse.Namespace) -> int:
    work_dir = Path(args.work_dir).expanduser().resolve()
    manifest_path = work_dir / "manifest.json"
    manifest = load_manifest(manifest_path)

    unit = next((u for u in manifest.units if u.unit_id == args.unit_id), None)
    if unit is None:
        print(f"[LỖI] Không tìm thấy đơn vị: {args.unit_id}", file=sys.stderr)
        return 1

    unit.status = "processing"
    save_manifest(manifest, manifest_path)

    src_path = Path(manifest.source_profile.source_path)
    td = Path(args.tessdata_dir).expanduser() if args.tessdata_dir else None

    if manifest.source_profile.detected_format.startswith("pdf"):
        blocks, qa = process_pdf_unit(
            pdf_path=src_path,
            unit=unit,
            all_toc_entries=manifest.master_toc,
            running_title=manifest.document_title,
            work_dir=work_dir,
            tessdata_dir=td,
            max_workers=args.workers,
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
    unit.status = "completed_awaiting_confirmation"

    if manifest.drive_units_folder_id and not args.no_upload:
        fid, url = upload_or_update_drive_file(out_docx, manifest.drive_units_folder_id, mime_type=DOCX_MIME)
        unit.drive_file_id = fid
        unit.drive_web_url = url

    save_manifest(manifest, manifest_path)
    print(
        json.dumps(
            {"unit_id": unit.unit_id, "docx": str(out_docx), "drive_url": unit.drive_web_url, "qa": qa_payload},
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


def cmd_reaudit_unit(args: argparse.Namespace) -> int:
    work_dir = Path(args.work_dir).expanduser().resolve()
    manifest_path = work_dir / "manifest.json"
    manifest = load_manifest(manifest_path)
    unit = next((u for u in manifest.units if u.unit_id == args.unit_id), None)
    if unit is None or not unit.output_json_blocks_path:
        print(f"[LỖI] Chưa có dữ liệu khối cho đơn vị: {args.unit_id}", file=sys.stderr)
        return 1

    raw_list = json.loads(Path(unit.output_json_blocks_path).read_text(encoding="utf-8"))
    blocks: List[DocumentBlock] = []
    for item in raw_list:
        item_copy = dict(item)
        ma = item_copy.pop("media_asset", None)
        td = item_copy.pop("table_data", None)
        blocks.append(
            DocumentBlock(
                **item_copy,
                media_asset=MediaAsset(**ma) if ma else None,
                table_data=TableData(**td) if td else None,
            )
        )

    blocks, audit_summary = audit_and_refine_unit_blocks(unit, blocks)
    Path(unit.output_json_blocks_path).write_text(
        json.dumps([b.to_dict() for b in blocks], ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    out_docx = Path(unit.output_docx_path)
    build_unit_docx(manifest, unit, blocks, out_docx)
    docx_check = verify_docx_integrity(out_docx)

    if unit.qa_report:
        unit.qa_report.orthographic_fixes_count += int(audit_summary.get("extra_orthographic_fixes", 0))
        unit.qa_report.heading_count = (
            int(audit_summary["final_heading_1_count"])
            + int(audit_summary["final_heading_2_count"])
            + int(audit_summary["final_heading_3_count"])
        )
        unit.qa_report.normalized_chars = sum(len(b.text) for b in blocks if b.text)

    if manifest.drive_units_folder_id and not args.no_upload:
        fid, url = upload_or_update_drive_file(out_docx, manifest.drive_units_folder_id, mime_type=DOCX_MIME)
        unit.drive_file_id = fid
        unit.drive_web_url = url

    save_manifest(manifest, manifest_path)
    print(
        json.dumps(
            {
                "unit_id": unit.unit_id,
                "audit_summary": audit_summary,
                "docx_integrity": docx_check,
                "drive_url": unit.drive_web_url,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


def cmd_process_rolling(args: argparse.Namespace) -> int:
    td = Path(args.tessdata_dir).expanduser() if args.tessdata_dir else None
    run_rolling_pipeline(
        Path(args.work_dir).expanduser(),
        max_workers=args.workers,
        upload_to_drive=not args.no_upload,
        tessdata_dir=td,
    )
    return 0


def cmd_confirm_unit(args: argparse.Namespace) -> int:
    manifest_path = Path(args.work_dir).expanduser().resolve() / "manifest.json"
    manifest = load_manifest(manifest_path)
    unit = next((u for u in manifest.units if u.unit_id == args.unit_id), None)
    if unit is None:
        print(f"[LỖI] Không tìm thấy đơn vị: {args.unit_id}", file=sys.stderr)
        return 1
    unit.status = "confirmed"
    save_manifest(manifest, manifest_path)
    print(f"Đã xác nhận hoàn thành {unit.unit_id}.")
    return 0


def cmd_split_unit(args: argparse.Namespace) -> int:
    manifest_path = Path(args.work_dir).expanduser().resolve() / "manifest.json"
    manifest = load_manifest(manifest_path)
    split_unit_in_manifest(manifest, args.unit_id, args.split_page)
    save_manifest(manifest, manifest_path)
    print(f"Đã tách {args.unit_id} tại trang PDF {args.split_page}.")
    return 0


def cmd_merge_units(args: argparse.Namespace) -> int:
    manifest_path = Path(args.work_dir).expanduser().resolve() / "manifest.json"
    manifest = load_manifest(manifest_path)
    merge_units_in_manifest(manifest, args.first_unit, args.second_unit)
    save_manifest(manifest, manifest_path)
    print(f"Đã gộp {args.first_unit} và {args.second_unit}.")
    return 0


def cmd_assemble_master(args: argparse.Namespace) -> int:
    work_dir = Path(args.work_dir).expanduser().resolve()
    manifest_path = work_dir / "manifest.json"
    manifest = load_manifest(manifest_path)

    if not args.confirmed:
        print("[LỖI] Cần truyền cờ `--confirmed` sau khi người dùng xác nhận tổng hợp bản hoàn chỉnh.", file=sys.stderr)
        return 1

    out_master = work_dir / "outputs" / "master" / f"{slug_filename(manifest.document_title)}_HOÀN_CHỈNH.docx"
    assemble_master_docx(manifest, out_master)
    master_check = verify_docx_integrity(out_master)
    manifest.master_docx_path = str(out_master)
    manifest.awaiting_final_merge_confirmation = False

    master_url = ""
    if manifest.drive_master_folder_id and not args.no_upload:
        fid, master_url = upload_or_update_drive_file(out_master, manifest.drive_master_folder_id, mime_type=DOCX_MIME)
        manifest.master_drive_file_id = fid

    save_manifest(manifest, manifest_path)
    print(
        json.dumps(
            {
                "master_docx": str(out_master),
                "drive_id": manifest.master_drive_file_id,
                "drive_url": master_url,
                "integrity": master_check,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


def cmd_sync_code(args: argparse.Namespace) -> int:
    work_dir = Path(args.work_dir).expanduser().resolve()
    manifest = load_manifest(work_dir / "manifest.json")
    code_root = Path(__file__).resolve().parent
    zip_out = work_dir / "outputs" / "kas_digitizer_source_code.zip"
    package_source_code_zip(code_root, zip_out, archive_prefix="karius_academic_system/digitizer")
    if manifest.drive_code_folder_id and not args.no_upload:
        fid, url = upload_or_update_drive_file(zip_out, manifest.drive_code_folder_id)
        print(f"Đã đồng bộ gói mã nguồn lên Google Drive: {url} (id={fid})")
    else:
        print(f"Đã đóng gói mã nguồn tại: {zip_out}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="kas so-hoa",
        description="Chuẩn hoá số hóa & chuyển đổi tài liệu đa định dạng sang Word (.docx) chuẩn học thuật Times New Roman.",
    )
    sub = p.add_subparsers(dest="command")

    sp_ins = sub.add_parser("inspect", aliases=["phan-tich"], help="Phân tích định dạng thực, ngôn ngữ & đề xuất quy trình")
    sp_ins.add_argument("input", help="Đường dẫn tệp nguồn cần phân tích")
    sp_ins.set_defaults(func=cmd_inspect)

    sp_plan = sub.add_parser("plan", aliases=["lap-ke-hoach"], help="Khởi tạo kế hoạch xử lý theo đơn vị nội dung (manifest.json)")
    sp_plan.add_argument("--input", required=True, help="Đường dẫn tệp tài liệu nguồn")
    sp_plan.add_argument("--work-dir", required=True, help="Thư mục không gian làm việc của dự án số hóa")
    sp_plan.add_argument("--max-pages", type=int, default=65, help="Số trang tối đa mỗi đơn vị nội dung (mặc định: 65)")
    sp_plan.add_argument("--title", default="", help="Nhan đề tài liệu (mặc định lấy theo tên tệp)")
    sp_plan.add_argument("--authors", default="", help="Tác giả / tập thể biên soạn")
    sp_plan.add_argument("--publisher", default="", help="Thông tin nhà xuất bản / năm xuất bản")
    sp_plan.add_argument("--toc-json", default="", help="Tệp JSON danh sách Mục lục chuẩn (tùy chọn)")
    sp_plan.add_argument("--scan-toc", action="store_true", help="Tự động quét OCR tìm trang Mục lục trong PDF")
    sp_plan.add_argument("--tessdata-dir", default="", help="Thư mục tessdata tùy chỉnh (vd: tessdata_best)")
    sp_plan.add_argument("--drive-parent-id", default="", help="Folder ID hoặc URL thư mục cha trên Google Drive")
    sp_plan.add_argument("--drive-folder-name", default="Tài Liệu Chuẩn Hóa DOCX", help="Tên thư mục mới tạo trên Google Drive")
    sp_plan.set_defaults(func=cmd_plan)

    sp_proc = sub.add_parser("process-unit", aliases=["xu-ly-don-vi"], help="Xử lý 1 đơn vị nội dung và lưu thành tệp .docx riêng")
    sp_proc.add_argument("--work-dir", required=True, help="Thư mục không gian làm việc")
    sp_proc.add_argument("--unit-id", required=True, help="Mã đơn vị (vd: unit_01)")
    sp_proc.add_argument("--workers", type=int, default=2, help="Số tiến trình OCR song song")
    sp_proc.add_argument("--tessdata-dir", default="", help="Thư mục tessdata tùy chỉnh")
    sp_proc.add_argument("--no-upload", action="store_true", help="Không tải lên Google Drive")
    sp_proc.set_defaults(func=cmd_process_unit)

    sp_roll = sub.add_parser("process-rolling", aliases=["cuon-chieu"], help="Xử lý cuốn chiếu tuần tự toàn bộ các đơn vị còn lại")
    sp_roll.add_argument("--work-dir", required=True, help="Thư mục không gian làm việc")
    sp_roll.add_argument("--workers", type=int, default=2, help="Số tiến trình OCR song song")
    sp_roll.add_argument("--tessdata-dir", default="", help="Thư mục tessdata tùy chỉnh")
    sp_roll.add_argument("--no-upload", action="store_true", help="Không tải lên Google Drive")
    sp_roll.set_defaults(func=cmd_process_rolling)

    sp_reaudit = sub.add_parser("reaudit-unit", aliases=["hau-kiem"], help="Hậu kiểm lại khối nội dung và kết xuất lại .docx tức thì")
    sp_reaudit.add_argument("--work-dir", required=True, help="Thư mục không gian làm việc")
    sp_reaudit.add_argument("--unit-id", required=True, help="Mã đơn vị cần hậu kiểm lại")
    sp_reaudit.add_argument("--no-upload", action="store_true", help="Không tải lên Google Drive")
    sp_reaudit.set_defaults(func=cmd_reaudit_unit)

    sp_conf = sub.add_parser("confirm-unit", aliases=["xac-nhan"], help="Xác nhận hoàn thành 1 đơn vị nội dung từ người dùng")
    sp_conf.add_argument("--work-dir", required=True, help="Thư mục không gian làm việc")
    sp_conf.add_argument("--unit-id", required=True, help="Mã đơn vị xác nhận")
    sp_conf.set_defaults(func=cmd_confirm_unit)

    sp_split = sub.add_parser("split-unit", aliases=["chia-nho"], help="Chia nhỏ 1 đơn vị nội dung tại trang PDF chỉ định")
    sp_split.add_argument("--work-dir", required=True, help="Thư mục không gian làm việc")
    sp_split.add_argument("--unit-id", required=True, help="Mã đơn vị cần tách")
    sp_split.add_argument("--split-page", type=int, required=True, help="Trang PDF bắt đầu phần thứ 2")
    sp_split.set_defaults(func=cmd_split_unit)

    sp_merge = sub.add_parser("merge-units", aliases=["gop-don-vi"], help="Gộp 2 đơn vị nội dung liền kề")
    sp_merge.add_argument("--work-dir", required=True, help="Thư mục không gian làm việc")
    sp_merge.add_argument("--first-unit", required=True, help="Mã đơn vị đứng trước")
    sp_merge.add_argument("--second-unit", required=True, help="Mã đơn vị đứng liền sau")
    sp_merge.set_defaults(func=cmd_merge_units)

    sp_asm = sub.add_parser("assemble-master", aliases=["tong-hop"], help="Tổng hợp bản .docx hoàn chỉnh sau khi xác nhận")
    sp_asm.add_argument("--work-dir", required=True, help="Thư mục không gian làm việc")
    sp_asm.add_argument("--confirmed", action="store_true", help="Xác nhận thực hiện tổng hợp toàn bộ đơn vị")
    sp_asm.add_argument("--no-upload", action="store_true", help="Không tải lên Google Drive")
    sp_asm.set_defaults(func=cmd_assemble_master)

    sp_code = sub.add_parser("sync-code", aliases=["sao-luu-ma"], help="Đóng gói và sao lưu mã nguồn phân hệ digitizer")
    sp_code.add_argument("--work-dir", required=True, help="Thư mục không gian làm việc")
    sp_code.add_argument("--no-upload", action="store_true", help="Chỉ đóng gói cục bộ, không tải lên Drive")
    sp_code.set_defaults(func=cmd_sync_code)

    return p


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    eff_argv = list(sys.argv[1:] if argv is None else argv)
    if eff_argv and eff_argv[0] in {"textlayer", "text-layer", "pdf-chu"}:
        from karius_academic_system.digitizer.textlayer.cli import main as textlayer_main

        return textlayer_main(eff_argv[1:])
    if not eff_argv or eff_argv[0] in {"-h", "--help"}:
        parser.print_help()
        return 0
    args = parser.parse_args(eff_argv)
    if not hasattr(args, "func"):
        parser.print_help()
        return 1
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())

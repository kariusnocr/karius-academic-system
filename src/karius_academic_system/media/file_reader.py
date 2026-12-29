#!/usr/bin/env python3
"""Thin Unified Media Reader Facade (`< 180 LOC`, L2) delegating to `media/readers/`."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from karius_academic_system import core as sc
from karius_academic_system.media.readers import (
    ARCHIVE_EXTENSIONS,
    AUDIO_EXTENSIONS,
    COMPATIBLE_MAGIC_FAMILIES,
    EBOOK_MOBI_EXTENSIONS,
    GOOGLE_DOC_MIME,
    GOOGLE_SHEET_MIME,
    GOOGLE_SLIDE_MIME,
    IMAGE_EXTENSIONS,
    MAX_CACHED_TEXT_CHARS,
    MAX_PREVIEW_CHARS,
    OLE_EXTENSIONS,
    TEXT_EXTENSIONS,
    VIDEO_EXTENSIONS,
    _HTMLTextExtractor,
    backfill_content_index,
    batch_extract,
    cache_record_path,
    cache_stats,
    cache_text_path,
    check_format_mismatch,
    compute_text_stats,
    decode_bytes_smart,
    detect_magic_format,
    extract_csv_rows,
    extract_docx_structured,
    extract_epub_chapters,
    extract_pdf_page,
    extract_pptx_slides,
    extract_rtf_plain_text,
    extract_with_docling,
    extract_with_markitdown,
    extract_xlsx_workbook,
    extract_zip_entries,
    index_text_into_db,
    iter_cached_records,
    load_cached_record,
    omml_element_to_latex,
    read_archive_file,
    read_djvu_file,
    read_docx_file,
    read_drive_item,
    read_epub_file,
    read_fb2_file,
    read_image_file,
    read_local_file,
    read_media_file,
    read_mobi_file,
    read_ole_legacy_file,
    read_opf_file,
    read_pdf_file,
    read_pptx_file,
    read_rtf_file,
    read_text_like_file,
    read_xlsx_file,
    save_cached_record,
    select_candidate_items,
    split_structure_aware_chunks,
)

__all__ = [
    "ARCHIVE_EXTENSIONS", "AUDIO_EXTENSIONS", "COMPATIBLE_MAGIC_FAMILIES", "EBOOK_MOBI_EXTENSIONS",
    "GOOGLE_DOC_MIME", "GOOGLE_SHEET_MIME", "GOOGLE_SLIDE_MIME", "IMAGE_EXTENSIONS",
    "MAX_CACHED_TEXT_CHARS", "MAX_PREVIEW_CHARS", "OLE_EXTENSIONS", "TEXT_EXTENSIONS", "VIDEO_EXTENSIONS",
    "_HTMLTextExtractor", "backfill_content_index", "batch_extract", "cache_record_path", "cache_stats",
    "cache_text_path", "check_format_mismatch", "compute_text_stats", "decode_bytes_smart",
    "detect_magic_format", "extract_csv_rows", "extract_docx_structured", "extract_epub_chapters",
    "extract_pdf_page", "extract_pptx_slides", "extract_rtf_plain_text", "extract_with_docling",
    "extract_with_markitdown", "extract_xlsx_workbook", "extract_zip_entries", "index_text_into_db",
    "iter_cached_records", "load_cached_record", "main", "omml_element_to_latex", "read_archive_file",
    "read_djvu_file", "read_docx_file", "read_drive_item", "read_epub_file", "read_fb2_file",
    "read_image_file", "read_local_file", "read_media_file", "read_mobi_file", "read_ole_legacy_file",
    "read_opf_file", "read_pdf_file", "read_pptx_file", "read_rtf_file", "read_text_like_file",
    "read_xlsx_file", "save_cached_record", "select_candidate_items", "split_structure_aware_chunks",
]


def main() -> None:
    ap = argparse.ArgumentParser(description="Đọc tệp đa định dạng & quản lý bộ đệm nội dung KAS.")
    ap.add_argument("lenh", nargs="?", default="thong-ke", choices=["doc", "trich-xuat", "thong-ke"])
    ap.add_argument("muc_tieu", nargs="?")
    for flag, kw in (
        ("--nhanh", {}), ("--dinh-dang", {}), ("--min-mb", {"type": float, "default": 0.0}),
        ("--max-mb", {"type": float, "default": 50.0}), ("--gioi-han", {"type": int, "default": 50}),
        ("--luong", {"type": int, "default": 4}), ("--so-trang-pdf", {"type": int, "default": 40}),
        ("--ocr", {"action": "store_true"}), ("--kiem-tra-sau", {"action": "store_true"}),
        ("--lam-moi", {"action": "store_true"}), ("--ke-ca-kiem-tra", {"action": "store_true"}),
    ):
        ap.add_argument(flag, **kw)  # type: ignore[arg-type]
    args = ap.parse_args()
    if args.lenh == "doc":
        if not args.muc_tieu:
            raise SystemExit("Thiếu mục tiêu cho lệnh `doc`.")
        lp = Path(args.muc_tieu).expanduser()
        if lp.is_file():
            rec = {**read_local_file(lp, max_pages=args.so_trang_pdf, enable_ocr=args.ocr, deep_test=args.kiem_tra_sau), "name": lp.name, "path": str(lp), "size": lp.stat().st_size}
        else:
            fid, drive = sc.extract_drive_id(args.muc_tieu), sc.create_drive()
            _, id_map = sc.build_id_map(sc.load_index(required=False))
            pp, item = id_map[fid] if fid in id_map else ("", {k: drive.info(fid).get(k, "") for k in ("name", "mimeType", "size", "modifiedTime")} | {"id": fid})
            rec = read_drive_item(item, pp, drive, force_refresh=args.lam_moi, max_mb=args.max_mb, max_pages=args.so_trang_pdf, enable_ocr=args.ocr, deep_test=args.kiem_tra_sau)
        print(json.dumps({k: v for k, v in rec.items() if k != "text"}, ensure_ascii=False, indent=2))
    elif args.lenh == "trich-xuat":
        exts = {e.strip().lower().lstrip(".") for e in args.dinh_dang.split(",") if e.strip()} if args.dinh_dang else None
        summary = batch_extract(sc.load_index(required=True), sc.create_drive(), branch=args.nhanh, exts=exts, max_mb=args.max_mb, min_mb=args.min_mb, limit=args.gioi_han, workers=args.luong, force_refresh=args.lam_moi, max_pages=args.so_trang_pdf, enable_ocr=args.ocr, deep_test=args.kiem_tra_sau, include_quarantine=args.ke_ca_kiem_tra)
        sc.log(f"Trích xuất: total={summary['total']} (mới={summary['fresh_extracted']}, cache={summary['cache_hits']}) trong {summary['elapsed_sec']}s")
    else:
        print(json.dumps(cache_stats(index=sc.load_index(required=False)), ensure_ascii=False, indent=2))

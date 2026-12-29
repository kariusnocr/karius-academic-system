"""Unified L2 Media Readers Package & Local/Drive Extraction Dispatcher (`media/readers/`)."""

from __future__ import annotations

import concurrent.futures
import re
import shutil
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from karius_academic_system import core as sc
from karius_academic_system.media.readers.ebooks import (
    extract_epub_chapters,
    extract_rtf_plain_text,
    read_djvu_file,
    read_epub_file,
    read_fb2_file,
    read_mobi_file,
    read_opf_file,
    read_rtf_file,
)
from karius_academic_system.media.readers.ooxml import (
    extract_docx_structured,
    extract_pptx_slides,
    extract_xlsx_workbook,
    omml_element_to_latex,
    read_docx_file,
    read_pptx_file,
    read_xlsx_file,
)
from karius_academic_system.media.readers.pdf import (
    extract_pdf_page,
    extract_with_docling,
    extract_with_markitdown,
    read_pdf_file,
)
from karius_academic_system.media.readers.text import (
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
    _res,
    backfill_content_index,
    cache_record_path,
    cache_stats,
    cache_text_path,
    check_format_mismatch,
    compute_text_stats,
    decode_bytes_smart,
    detect_magic_format,
    extract_csv_rows,
    extract_zip_entries,
    index_text_into_db,
    iter_cached_records,
    load_cached_record,
    read_archive_file,
    read_image_file,
    read_media_file,
    read_ole_legacy_file,
    read_text_like_file,
    save_cached_record,
    split_structure_aware_chunks,
)


def _dispatch_reader(path: Path, eff: str, magic_fmt: str, *, max_pages: int, enable_ocr: bool, deep_test: bool) -> Dict[str, Any]:
    direct = {"docx": read_docx_file, "pptx": read_pptx_file, "xlsx": read_xlsx_file, "epub": read_epub_file, "opf": read_opf_file, "fb2": read_fb2_file, "djvu": read_djvu_file, "rtf": read_rtf_file}
    if eff == "pdf":
        return read_pdf_file(path, max_pages=max_pages, enable_ocr=enable_ocr)
    if eff in direct:
        return direct[eff](path)
    if eff in EBOOK_MOBI_EXTENSIONS or magic_fmt == "mobi":
        return read_mobi_file(path)
    if eff in OLE_EXTENSIONS or magic_fmt == "ole":
        return read_ole_legacy_file(path)
    if eff in IMAGE_EXTENSIONS:
        return read_image_file(path, enable_ocr=enable_ocr)
    if eff in AUDIO_EXTENSIONS or eff in VIDEO_EXTENSIONS or (eff == "ts" and magic_fmt == "ts"):
        return read_media_file(path)
    if eff in ARCHIVE_EXTENSIONS or magic_fmt in {"zip", "rar", "7z"}:
        return read_archive_file(path, eff, deep_test=deep_test)
    return read_text_like_file(path, eff) if (eff in TEXT_EXTENSIONS or magic_fmt == "text") else _res("ok", flags=["dinh_dang_nhi_phan"])


def read_local_file(path: Path, name: Optional[str] = None, mime: str = "", max_pages: int = 40, enable_ocr: bool = False, deep_test: bool = False) -> Dict[str, Any]:
    path = Path(path)
    ext = sc.split_ext(name or path.name, mime)[1].lower()
    if not path.exists():
        return {"status": "tep_hong", "ext": ext, "magic_format": "missing", "sha256": "", "metadata": {}, "stats": compute_text_stats(""), "outline": [], "text": "", "flags": ["tep_hong"]}
    size, sha256 = path.stat().st_size, sc.sha256_file(path)
    if size == 0:
        return {"status": "tep_rong", "ext": ext, "magic_format": "empty", "sha256": sha256, "metadata": {}, "stats": compute_text_stats(""), "outline": [], "text": "", "flags": ["tep_rong"]}
    magic_fmt = detect_magic_format(path)
    mismatch = check_format_mismatch(ext, magic_fmt)
    eff = magic_fmt if magic_fmt in {"pdf", "docx", "pptx", "xlsx", "epub", "mobi", "djvu", "rtf", "rar", "7z", "png", "jpg", "gif", "webp"} else ("doc" if magic_fmt == "ole" and ext not in OLE_EXTENSIONS else ext)
    res = _dispatch_reader(path, eff, magic_fmt, max_pages=max_pages, enable_ocr=enable_ocr, deep_test=deep_test)
    flags = list(dict.fromkeys([*res.get("flags", []), *(["sai_khop_dinh_dang"] if mismatch else [])]))
    full_text = (res.get("text") or "")[:MAX_CACHED_TEXT_CHARS]
    return {"status": res.get("status", "ok"), "ext": ext, "magic_format": magic_fmt, "sha256": sha256, "metadata": res.get("metadata", {}), "stats": res.get("stats", compute_text_stats(full_text)), "outline": res.get("outline", []), "text_preview": full_text[:MAX_PREVIEW_CHARS], "text": full_text, "flags": flags, "error": res.get("error", "")}


def _drive_rec(item: dict, parent_path: str, ext: str, *, status: str, magic_format: str, parsed: Optional[Dict[str, Any]] = None, flags: Optional[List[str]] = None, error: str = "") -> Dict[str, Any]:
    name, p = item.get("name", item["id"]), parsed or {}
    return {"id": item["id"], "name": name, "path": f"{parent_path}/{name}" if parent_path else name, "parent_path": parent_path, "mimeType": item.get("mimeType", ""), "ext": p.get("ext", ext), "size": int(item.get("size") or 0), "modifiedTime": item.get("modifiedTime", ""), "extracted_at": sc.now_utc_iso(), "status": status, "magic_format": magic_format, "sha256": p.get("sha256", ""), "metadata": p.get("metadata", {}), "stats": p.get("stats", {"char_count": 0, "word_count": 0, "line_count": 0}), "outline": p.get("outline", []), "text_preview": p.get("text_preview", ""), "flags": flags if flags is not None else p.get("flags", []), "error": error or p.get("error", ""), "cache_hit": False}


def read_drive_item(item: dict, parent_path: str, drive: sc.DriveProtocol, force_refresh: bool = False, max_mb: float = 50.0, max_pages: int = 40, enable_ocr: bool = False, deep_test: bool = False) -> Dict[str, Any]:
    fid, name, mime, size, mod = item["id"], item.get("name", item["id"]), item.get("mimeType", ""), int(item.get("size") or 0), item.get("modifiedTime", "")
    ext = sc.split_ext(name, mime)[1].lower()
    if not force_refresh and (cached := load_cached_record(fid, modified_time=mod, include_text=False)) is not None:
        cached["cache_hit"] = True
        return cached
    if max_mb > 0 and size > int(max_mb * 1024 * 1024) and mime not in sc.GOOGLE_NATIVE_MIMES:
        return save_cached_record(_drive_rec(item, parent_path, ext, status="qua_dung_luong", magic_format="skipped_large", flags=["qua_dung_luong"]), "")
    export_map = {GOOGLE_DOC_MIME: ("md", "text/markdown", "gdoc"), GOOGLE_SHEET_MIME: ("csv", "text/csv", "gsheet"), GOOGLE_SLIDE_MIME: ("txt", "text/plain", "gslide")}
    tmp_dir = Path(tempfile.mkdtemp(prefix="storage_read_"))
    try:
        if mime in export_map:
            e_ext, e_mime, e_tag = export_map[mime]
            local_tmp = tmp_dir / f"{name}.{e_ext}"
            drive.export(fid, local_tmp, e_ext)
            parsed = read_local_file(local_tmp, name=f"{name}.{e_ext}", mime=e_mime)
            parsed["ext"] = parsed["magic_format"] = e_tag
        else:
            local_tmp = tmp_dir / (re.sub(r"[/\\:\x00]", "_", name) or f"{fid}.{ext or 'bin'}")
            drive.download(fid, local_tmp)
            parsed = read_local_file(local_tmp, name=name, mime=mime, max_pages=max_pages, enable_ocr=enable_ocr, deep_test=deep_test)
    except Exception as e:
        return _drive_rec(item, parent_path, ext, status="loi_tai", magic_format="error", flags=["loi_tai"], error=str(e))
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)
    saved = save_cached_record(_drive_rec(item, parent_path, ext, status=parsed["status"], magic_format=parsed["magic_format"], parsed=parsed), parsed.get("text", ""))
    saved["cache_hit"] = False
    return saved


def select_candidate_items(index: dict, branch: Optional[str] = None, exts: Optional[Set[str]] = None, min_mb: float = 0.0, include_quarantine: bool = False, include_tong_quan: bool = False, limit: int = 100) -> List[Tuple[str, dict]]:
    nb, min_b = sc.normalize_branch(branch), (int(min_mb * 1024 * 1024) if min_mb > 0 else 0)
    exp_tq, exp_qr = bool(nb and sc.TONG_QUAN_FOLDER in nb), bool(nb and sc.is_quarantine_path(nb))
    gmap = {GOOGLE_DOC_MIME: "gdoc", GOOGLE_SHEET_MIME: "gsheet", GOOGLE_SLIDE_MIME: "gslide"}
    cands: List[Tuple[str, dict]] = []
    for pp, it in sc.iter_items(index, branch=nb):
        mime = it.get("mimeType", "")
        if mime in {sc.FOLDER_MIME, sc.SHORTCUT_MIME} or (not include_quarantine and not exp_qr and sc.is_quarantine_path(pp)) or (not include_tong_quan and not exp_tq and (sc.is_in_tong_quan(pp) or pp.endswith(f"/{sc.TONG_QUAN_FOLDER}"))) or (mime in sc.GOOGLE_NATIVE_MIMES and mime not in gmap):
            continue
        ext = gmap.get(mime) or sc.split_ext(it.get("name", ""), mime)[1].lower()
        if (exts and ext not in exts) or (min_b > 0 and int(it.get("size") or 0) < min_b):
            continue
        cands.append((pp, it))
        if limit > 0 and len(cands) >= limit:
            break
    return cands


def batch_extract(index: dict, drive: sc.DriveProtocol, branch: Optional[str] = None, exts: Optional[Set[str]] = None, max_mb: float = 50.0, min_mb: float = 0.0, limit: int = 100, workers: int = 4, force_refresh: bool = False, max_pages: int = 40, enable_ocr: bool = False, deep_test: bool = False, include_quarantine: bool = False) -> Dict[str, Any]:
    cands = select_candidate_items(index, branch=branch, exts=exts, min_mb=min_mb, include_quarantine=include_quarantine, limit=limit)
    t0, w = time.time(), max(1, min(16, int(workers or 4)))
    _one = lambda pair: read_drive_item(pair[1], pair[0], drive, force_refresh=force_refresh, max_mb=max_mb, max_pages=max_pages, enable_ocr=enable_ocr, deep_test=deep_test)  # noqa: E731
    if w == 1 or len(cands) <= 1:
        records = [_one(p) for p in cands]
    else:
        with concurrent.futures.ThreadPoolExecutor(max_workers=w) as pool:
            records = list(pool.map(_one, cands))
    by_status: Dict[str, int] = {}
    by_ext: Dict[str, int] = {}
    hits = 0
    for r in records:
        st, ex = r.get("status", "ok"), r.get("ext") or "(không đuôi)"
        by_status[st], by_ext[ex] = by_status.get(st, 0) + 1, by_ext.get(ex, 0) + 1
        hits += int(bool(r.get("cache_hit")))
    return {"total": len(records), "cache_hits": hits, "fresh_extracted": len(records) - hits, "elapsed_sec": round(time.time() - t0, 2), "by_status": by_status, "by_ext": by_ext, "records": records}


__all__ = [
    "ARCHIVE_EXTENSIONS", "AUDIO_EXTENSIONS", "COMPATIBLE_MAGIC_FAMILIES", "EBOOK_MOBI_EXTENSIONS",
    "GOOGLE_DOC_MIME", "GOOGLE_SHEET_MIME", "GOOGLE_SLIDE_MIME", "IMAGE_EXTENSIONS",
    "MAX_CACHED_TEXT_CHARS", "MAX_PREVIEW_CHARS", "OLE_EXTENSIONS", "TEXT_EXTENSIONS", "VIDEO_EXTENSIONS",
    "_HTMLTextExtractor",
    "backfill_content_index", "batch_extract", "cache_record_path", "cache_stats", "cache_text_path",
    "check_format_mismatch", "compute_text_stats", "decode_bytes_smart", "detect_magic_format",
    "extract_csv_rows", "extract_docx_structured", "extract_epub_chapters", "extract_pdf_page",
    "extract_pptx_slides", "extract_rtf_plain_text", "extract_with_docling", "extract_with_markitdown",
    "extract_xlsx_workbook", "extract_zip_entries", "index_text_into_db", "iter_cached_records",
    "load_cached_record", "omml_element_to_latex", "read_archive_file", "read_djvu_file",
    "read_docx_file", "read_drive_item", "read_epub_file", "read_fb2_file", "read_image_file",
    "read_local_file", "read_media_file", "read_mobi_file", "read_ole_legacy_file", "read_opf_file",
    "read_pdf_file", "read_pptx_file", "read_rtf_file", "read_text_like_file", "read_xlsx_file",
    "save_cached_record", "select_candidate_items", "split_structure_aware_chunks",
]

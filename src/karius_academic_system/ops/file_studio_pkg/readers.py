"""Bộ đọc đa định dạng phân trang & lịch sử phiên bản cho KAS File Studio (`ops/file_studio_pkg/readers.py`)."""

from __future__ import annotations

import contextlib
import datetime as dt
import tarfile
import urllib.parse
import zipfile
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Dict, List

from karius_academic_system import core as sc
from karius_academic_system.core.context import VaultContext
from karius_academic_system.core.utils import now_utc_iso
from karius_academic_system.media import file_reader as fr
from karius_academic_system.media.readers.ooxml import _cell_ref_to_col, _col_index_to_letters
from karius_academic_system.media.readers.text import _HTMLTextExtractor
from karius_academic_system.ops.explorer import classify_item, normalize_rel_path
from karius_academic_system.ops.file_studio_pkg._helpers import (
    _HEADING_MD_RE,
    _WIKILINK_RE,
    ARCHIVE_EXTS,
    AUDIO_EXTS,
    CODE_TEXT_EXTS,
    DOCX_EXTS,
    EBOOK_EXTS,
    FILE_TEMPLATES,
    IMAGE_EXTS,
    LANGUAGE_BY_EXT,
    MARKDOWN_EXTS,
    MAX_DIFF_PREVIEW_CHARS,
    MAX_EDIT_TEXT_BYTES,
    MAX_TABLE_COLS,
    MAX_TABLE_ROWS,
    PDF_EXTS,
    PPTX_EXTS,
    STRUCTURED_EXTS,
    TABLE_EXTS,
    VIDEO_EXTS,
    _apply_line_ending,
    _cloud_cache_dir,
    _detect_editor_mode,
    _detect_line_ending,
    _resolve_vault_target,
    _ResolvedTarget,
    _sha256_bytes,
    revisions_dir,
)
from karius_academic_system.store.sqlite_store import StorageDB


def _read_xlsx_sheets(path: Path, *, sheet_name: str = "", max_rows: int = 500) -> Dict[str, Any]:
    """Đọc bảng tính `.xlsx` qua primitive hợp nhất `file_reader.extract_xlsx_workbook`."""
    row_cap = max(1, min(MAX_TABLE_ROWS, int(max_rows)))
    parsed = fr.extract_xlsx_workbook(path, sheet_name=sheet_name, max_rows=row_cap, max_cols=MAX_TABLE_COLS, prefer_openpyxl=True)
    return {
        "format": "xlsx",
        "sheets": parsed["sheets"],
        "active_sheet": parsed["active_sheet"],
        "headers": parsed["headers"],
        "rows": parsed["rows"],
        "total_rows": parsed["total_rows"],
        "truncated": parsed["truncated"],
    }


def _read_csv_table(path: Path, *, ext: str = ".csv", max_rows: int = 500) -> Dict[str, Any]:
    raw_bytes = path.read_bytes()[:MAX_EDIT_TEXT_BYTES]
    parsed = fr.extract_csv_rows(raw_bytes, ext=ext)
    all_rows: List[List[str]] = parsed["rows"]
    row_cap = max(1, min(MAX_TABLE_ROWS, int(max_rows)))
    headers = [str(c) for c in all_rows[0][:MAX_TABLE_COLS]] if all_rows else []
    data_rows = [[str(c) for c in r[:MAX_TABLE_COLS]] for r in all_rows[1 : row_cap + 1]]
    width = max([len(headers), *(len(r) for r in data_rows)], default=0)
    headers = headers + [f"Cột {i + 1}" for i in range(len(headers), width)]
    norm_rows = [r + [""] * (width - len(r)) for r in data_rows]
    return {
        "format": "tsv" if ext == ".tsv" else "csv",
        "delimiter": parsed["delimiter"],
        "encoding": parsed["encoding"],
        "raw_text": parsed["raw_text"],
        "sheets": ["Bảng chính"],
        "active_sheet": "Bảng chính",
        "headers": headers,
        "rows": norm_rows,
        "total_rows": max(0, len(all_rows) - 1),
        "truncated": len(all_rows) > row_cap + 1,
    }


def _read_docx_as_markdown(path: Path) -> Dict[str, Any]:
    """Đọc tệp Word `.docx` sang Markdown có cấu trúc qua `file_reader.extract_docx_structured`."""
    parsed = fr.extract_docx_structured(path)
    return {"markdown": parsed["markdown"], "outline": parsed["md_outline"], "metadata": parsed["merged_metadata"]}


class _PlainXHTMLParser(HTMLParser):
    """Giữ tương thích ngược cho callers/tests nhập trực tiếp `_PlainXHTMLParser`."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._inner = _HTMLTextExtractor()

    @property
    def first_heading(self) -> str:
        return self._inner.headings[0][:120] if self._inner.headings else ""

    def feed(self, data: str) -> None:
        self._inner.feed(data)

    def get_text(self) -> str:
        return self._inner.get_text()


def _read_epub_chapters(path: Path, *, chapter: int = 1) -> Dict[str, Any]:
    """Đọc sách EPUB phân trang theo từng chương qua `file_reader.extract_epub_chapters`."""
    parsed = fr.extract_epub_chapters(path, max_chapters=0, max_chars=0)
    chapters: List[Dict[str, Any]] = [
        {"index": ch["index"], "title": ch["title"], "href": ch["href"], "text": ch["text"]}
        for ch in parsed["chapters"]
    ]
    total = len(chapters)
    cur_idx = max(1, min(total, int(chapter))) if total else 1
    active = chapters[cur_idx - 1] if total else {"index": 1, "title": path.stem, "text": ""}
    return {
        "page": cur_idx,
        "page_count": max(1, total),
        "page_title": active["title"],
        "text": active["text"],
        "outline": [{"level": 1, "title": c["title"], "page": c["index"]} for c in chapters],
        "metadata": parsed["metadata"],
        "all_chapters": chapters,
    }


def _read_pptx_slides(path: Path, *, slide: int = 1) -> Dict[str, Any]:
    """Đọc PowerPoint `.pptx` phân trang theo slide qua `file_reader.extract_pptx_slides`."""
    parsed = fr.extract_pptx_slides(path)
    meta = {**parsed["metadata"], **parsed["app_stats"]}
    slides = [{"index": s["index"], "title": s["title"], "text": s["text"]} for s in parsed["slides"]]
    total = len(slides)
    cur_idx = max(1, min(total, int(slide))) if total else 1
    active = slides[cur_idx - 1] if total else {"index": 1, "title": "Slide 1", "text": ""}
    return {
        "page": cur_idx,
        "page_count": max(1, total),
        "page_title": active["title"],
        "text": active["text"],
        "outline": [{"level": 1, "title": f"Slide {s['index']}: {s['title']}", "page": s["index"]} for s in slides],
        "metadata": meta,
        "all_slides": slides,
    }


def _read_pdf_page(path: Path, *, page: int = 1) -> Dict[str, Any]:
    """Trích văn bản từng trang PDF qua `file_reader.extract_pdf_page`."""
    return fr.extract_pdf_page(path, page=page, max_pages=30)


def _read_archive_entries(path: Path, *, inner_path: str = "") -> Dict[str, Any]:
    ext = path.suffix.lower()
    if ext == ".zip" and zipfile.is_zipfile(path):
        zres = fr.extract_zip_entries(path, max_entries=500, inner_path=inner_path, max_inner_bytes=512 * 1024)
        return {
            "entries": zres["entries"],
            "total_entries": len(zres["entries"]),
            "inner_path": inner_path,
            "inner_content": zres["inner_content"],
            "inner_encoding": zres["inner_encoding"],
        }

    entries: List[Dict[str, Any]] = []
    inner_content = ""
    inner_encoding = ""
    if tarfile.is_tarfile(path):
        with tarfile.open(path, "r:*") as tf:
            entries.extend(
                {"name": m.name, "size": int(m.size), "compressed_size": int(m.size), "is_dir": m.isdir()}
                for m in tf.getmembers()[:500]
            )
            if inner_path:
                try:
                    fobj = tf.extractfile(tf.getmember(inner_path))
                    if fobj is not None:
                        inner_content, inner_encoding = fr.decode_bytes_smart(fobj.read(512 * 1024))
                except Exception:
                    pass
    return {
        "entries": entries,
        "total_entries": len(entries),
        "inner_path": inner_path,
        "inner_content": inner_content,
        "inner_encoding": inner_encoding,
    }


def _hex_dump(raw: bytes, max_bytes: int = 2048) -> str:
    chunk = raw[:max_bytes]
    lines: List[str] = []
    for off in range(0, len(chunk), 16):
        part = chunk[off : off + 16]
        hex_part = " ".join(f"{b:02x}" for b in part)
        ascii_part = "".join(chr(b) if 32 <= b < 127 else "." for b in part)
        lines.append(f"{off:08x}  {hex_part:<47}  |{ascii_part}|")
    return "\n".join(lines)


def _populate_text_mode(out: Dict[str, Any], target: _ResolvedTarget, raw_bytes: bytes, mode: str) -> Dict[str, Any]:
    truncated = len(raw_bytes) > MAX_EDIT_TEXT_BYTES
    decoded, enc = fr.decode_bytes_smart(raw_bytes[:MAX_EDIT_TEXT_BYTES])
    out.update(content=decoded, encoding=enc, line_ending=_detect_line_ending(decoded), truncated=truncated, stats=fr.compute_text_stats(decoded))
    if truncated:
        out["editable"] = False
    out["metadata"]["lines"] = decoded.count("\n") + 1
    if mode == "markdown":
        out["outline"] = [
            {"level": len(m.group(1)), "title": m.group(2).strip(), "line": decoded[: m.start()].count("\n") + 1}
            for m in _HEADING_MD_RE.finditer(decoded)
        ]
        out["metadata"]["wikilinks"] = list(dict.fromkeys(m.group(1).strip() for m in _WIKILINK_RE.finditer(decoded)))[:60]
    elif mode == "structured":
        from karius_academic_system.ops.file_studio_pkg.transforms import validate_and_format_content

        val = validate_and_format_content(decoded, ext=target.ext, action="validate")
        out["validation"] = {"valid": val.get("valid", True), "message": val.get("message", ""), "error": val.get("error", "")}
    return out


def _populate_table_mode(out: Dict[str, Any], target: _ResolvedTarget, sheet: str, max_rows: int) -> Dict[str, Any]:
    if target.ext == ".xlsx":
        tbl = _read_xlsx_sheets(target.local_path, sheet_name=sheet, max_rows=max_rows)
        out["table"] = tbl
        out["metadata"].update(sheets=tbl["sheets"], total_rows=tbl["total_rows"])
        return out
    tbl = _read_csv_table(target.local_path, ext=target.ext, max_rows=max_rows)
    out["table"] = {k: v for k, v in tbl.items() if k != "raw_text"}
    out.update(content=tbl["raw_text"], encoding=tbl["encoding"], line_ending=_detect_line_ending(tbl["raw_text"]))
    out["metadata"].update(delimiter=tbl["delimiter"], total_rows=tbl["total_rows"])
    return out


def _populate_paged_mode(out: Dict[str, Any], target: _ResolvedTarget, mode: str, page: int) -> Dict[str, Any]:
    if mode == "pdf":
        data = _read_pdf_page(target.local_path, page=page)
    elif mode == "pptx":
        data = _read_pptx_slides(target.local_path, slide=page)
    elif target.ext == ".epub":
        data = _read_epub_chapters(target.local_path, chapter=page)
    else:
        rec = fr.read_mobi_file(target.local_path)
        out.update(page=1, page_count=1, page_title=target.name, content=str(rec.get("text") or "")[:200000], metadata=rec.get("metadata", {}))
        return out
    out.update(
        page=data["page"],
        page_count=data["page_count"],
        page_title=data["page_title"],
        content=data["text"],
        outline=data["outline"],
        metadata=data["metadata"],
    )
    return out


def _populate_media_or_binary(out: Dict[str, Any], target: _ResolvedTarget, raw_bytes: bytes, mode: str, inner_path: str, sha: str) -> Dict[str, Any]:
    if mode == "image":
        with contextlib.suppress(Exception):
            out["metadata"] = fr.read_image_file(target.local_path, enable_ocr=False).get("metadata", {})
        if target.ext == ".svg":
            decoded, enc = fr.decode_bytes_smart(raw_bytes[:MAX_EDIT_TEXT_BYTES])
            out.update(content=decoded, encoding=enc)
        return out
    if mode in {"audio", "video"}:
        with contextlib.suppress(Exception):
            out["metadata"] = fr.read_media_file(target.local_path).get("metadata", {})
        return out
    if mode == "archive":
        out["archive"] = _read_archive_entries(target.local_path, inner_path=inner_path)
        return out
    out["hex_dump"] = _hex_dump(raw_bytes, max_bytes=2048)
    out["metadata"]["sha256"] = sha
    return out


def open_file_document(
    *,
    item_id: str = "",
    path: str = "",
    page: int = 1,
    sheet: str = "",
    inner_path: str = "",
    max_rows: int = 500,
) -> Dict[str, Any]:
    """Mở & đọc toàn diện bất kỳ tệp nào trong kho KAS (đa định dạng + phân trang + metadata + sha256)."""
    target = _resolve_vault_target(item_id=item_id, path=path, must_exist=True)
    raw_bytes = target.local_path.read_bytes()
    size = len(raw_bytes)
    sha = _sha256_bytes(raw_bytes)
    mode, editable = _detect_editor_mode(target.ext, target.mime_type, raw_bytes[:4096])
    cat, _ = classify_item(target.name, target.mime_type, is_folder=False)
    try:
        mtime = dt.datetime.fromtimestamp(target.local_path.stat().st_mtime, tz=dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    except Exception:
        mtime = now_utc_iso()

    with StorageDB() as db:
        doc_uid = db.ensure_doc_uid(target.item_id)
        rev_count = int(
            db._conn.execute(
                "SELECT COUNT(*) AS c FROM file_revisions WHERE rel_path = ? OR item_id = ?",
                (target.rel_path, target.item_id),
            ).fetchone()["c"]
        )

    out: Dict[str, Any] = {
        "ok": True,
        "item_id": target.item_id,
        "doc_uid": doc_uid,
        "name": target.name,
        "path": target.rel_path,
        "ext": target.ext,
        "mime_type": target.mime_type,
        "category": cat,
        "source_kind": target.source_kind,
        "mode": mode,
        "language": LANGUAGE_BY_EXT.get(target.ext, "plaintext"),
        "editable": editable,
        "size": size,
        "size_human": sc.human_size(size),
        "modified_time": mtime,
        "sha256": sha,
        "encoding": "utf-8",
        "line_ending": "LF",
        "revisions_count": rev_count,
        "raw_url": f"/api/explorer/raw?id={urllib.parse.quote(target.item_id, safe='')}" if target.is_local else "",
        "content": "",
        "outline": [],
        "metadata": {},
        "stats": {},
    }

    if mode in {"markdown", "code", "structured"}:
        return _populate_text_mode(out, target, raw_bytes, mode)
    if mode == "table":
        return _populate_table_mode(out, target, sheet, max_rows)
    if mode == "docx":
        dx = _read_docx_as_markdown(target.local_path)
        out.update(content=dx["markdown"], outline=dx["outline"], metadata=dx["metadata"], stats=fr.compute_text_stats(dx["markdown"]), docx_presets=["academic_vn", "report", "transcript", "minimal"])
        return out
    if mode in {"pdf", "ebook", "pptx"}:
        return _populate_paged_mode(out, target, mode, page)
    return _populate_media_or_binary(out, target, raw_bytes, mode, inner_path, sha)


def list_file_revisions(*, item_id: str = "", path: str = "", limit: int = 50) -> Dict[str, Any]:
    """Liệt kê lịch sử các phiên bản sao lưu (Snapshots) của 1 tệp."""
    rel = normalize_rel_path(path) if path else ""
    iid = str(item_id or "").strip()
    if iid.startswith("loc:") and not rel:
        rel = normalize_rel_path(iid[4:])
    cap = max(1, min(200, int(limit)))
    with StorageDB() as db:
        if rel or iid:
            rows = db._conn.execute(
                "SELECT rev_id, item_id, rel_path, sha256, size_bytes, mime_type, encoding, snapshot_path, summary, diff_preview, created_at "
                "FROM file_revisions WHERE rel_path = ? OR item_id = ? ORDER BY created_at DESC LIMIT ?",
                (rel, iid, cap),
            ).fetchall()
        else:
            rows = db._conn.execute(
                "SELECT rev_id, item_id, rel_path, sha256, size_bytes, mime_type, encoding, snapshot_path, summary, diff_preview, created_at "
                "FROM file_revisions ORDER BY created_at DESC LIMIT ?",
                (cap,),
            ).fetchall()
    items = [
        {
            "rev_id": r["rev_id"],
            "item_id": r["item_id"],
            "rel_path": r["rel_path"],
            "sha256": r["sha256"],
            "size_bytes": int(r["size_bytes"] or 0),
            "size_human": sc.human_size(int(r["size_bytes"] or 0)),
            "summary": r["summary"],
            "diff_preview": r["diff_preview"],
            "created_at": r["created_at"],
            "snapshot_exists": Path(str(r["snapshot_path"])).is_file(),
        }
        for r in rows
    ]
    return {"ok": True, "count": len(items), "revisions": items}


def get_file_revision(rev_id: str) -> Dict[str, Any]:
    with StorageDB() as db:
        row = db._conn.execute("SELECT * FROM file_revisions WHERE rev_id = ?", (rev_id,)).fetchone()
    if not row:
        return {"ok": False, "error": f"Không tìm thấy phiên bản `{rev_id}`."}
    snap_p = Path(str(row["snapshot_path"]))
    preview_txt = ""
    if snap_p.is_file():
        if snap_p.suffix.lower() == ".docx":
            preview_txt = _read_docx_as_markdown(snap_p)["markdown"]
        else:
            raw = snap_p.read_bytes()[: 256 * 1024]
            if b"\x00" not in raw[:2048]:
                preview_txt, _ = fr.decode_bytes_smart(raw)
    return {
        "ok": True,
        "revision": {
            "rev_id": row["rev_id"],
            "item_id": row["item_id"],
            "rel_path": row["rel_path"],
            "sha256": row["sha256"],
            "size_bytes": int(row["size_bytes"] or 0),
            "summary": row["summary"],
            "diff_preview": row["diff_preview"],
            "created_at": row["created_at"],
            "content_preview": preview_txt,
        },
    }


def list_recent_files(limit: int = 25) -> Dict[str, Any]:
    """Lấy danh sách các tệp vừa chỉnh sửa gần đây nhất trong File Studio + kho hiện tại."""
    cap = max(1, min(100, int(limit)))
    seen: set[str] = set()
    recent: List[Dict[str, Any]] = []
    with StorageDB() as db:
        rev_rows = db._conn.execute(
            "SELECT item_id, rel_path, MAX(created_at) AS last_edit, COUNT(*) AS rev_cnt "
            "FROM file_revisions GROUP BY rel_path ORDER BY last_edit DESC LIMIT ?",
            (cap,),
        ).fetchall()
        for r in rev_rows:
            rp = str(r["rel_path"])
            if rp and rp not in seen:
                seen.add(rp)
                recent.append({"item_id": r["item_id"], "path": rp, "name": Path(rp).name, "ext": Path(rp).suffix.lower(), "last_edit": r["last_edit"], "revisions_count": int(r["rev_cnt"]), "source": "edited"})
        if len(recent) < cap:
            root_row = db._conn.execute("SELECT path FROM folders WHERE depth = 0 LIMIT 1").fetchone()
            db_root = root_row["path"] if root_row else (VaultContext.active().name or "")
            item_rows = db._conn.execute(
                "SELECT id, name, parent_path, mime_type, size, modified_time FROM items WHERE mime_type != ? ORDER BY modified_time DESC LIMIT ?",
                (sc.FOLDER_MIME, cap * 2),
            ).fetchall()
            for ir in item_rows:
                rel_p = normalize_rel_path(ir["parent_path"], root_name=db_root)
                rp = f"{rel_p}/{ir['name']}" if rel_p else ir["name"]
                if rp in seen:
                    continue
                seen.add(rp)
                recent.append({"item_id": ir["id"], "path": rp, "name": ir["name"], "ext": Path(str(ir["name"])).suffix.lower(), "last_edit": ir["modified_time"] or "", "revisions_count": 0, "source": "vault"})
                if len(recent) >= cap:
                    break
    return {"ok": True, "count": len(recent), "files": recent}


__all__ = [
    "ARCHIVE_EXTS", "AUDIO_EXTS", "CODE_TEXT_EXTS", "DOCX_EXTS", "EBOOK_EXTS",
    "FILE_TEMPLATES", "IMAGE_EXTS", "LANGUAGE_BY_EXT", "MARKDOWN_EXTS",
    "MAX_DIFF_PREVIEW_CHARS", "MAX_EDIT_TEXT_BYTES", "MAX_TABLE_COLS", "MAX_TABLE_ROWS",
    "PDF_EXTS", "PPTX_EXTS", "STRUCTURED_EXTS", "TABLE_EXTS", "VIDEO_EXTS",
    "_HEADING_MD_RE", "_PlainXHTMLParser", "_ResolvedTarget", "_WIKILINK_RE",
    "_apply_line_ending", "_cell_ref_to_col", "_cloud_cache_dir", "_col_index_to_letters",
    "_detect_editor_mode", "_detect_line_ending", "_hex_dump", "_read_archive_entries",
    "_read_csv_table", "_read_docx_as_markdown", "_read_epub_chapters", "_read_pdf_page",
    "_read_pptx_slides", "_read_xlsx_sheets", "_resolve_vault_target", "_sha256_bytes",
    "get_file_revision", "list_file_revisions", "list_recent_files", "open_file_document",
    "revisions_dir",
]

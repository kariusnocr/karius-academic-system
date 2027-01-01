"""Structure-aware chunking & content-cache indexing helpers for `media.readers.text` (L2)."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from karius_academic_system import core as sc
from karius_academic_system.store.fts import build_formula_fts_tokens

MAX_CACHED_TEXT_CHARS = 300_000
MAX_PREVIEW_CHARS = 1_500

_HEADING_LINE_RE = re.compile(
    r"^(#{1,4}\s+.+|(?:chương|phần|mục|bài|chapter|section|part)\s+[\dIVXLC]+.*)$",
    re.IGNORECASE,
)


def _consume_equation_block(lines: List[str], i: int, stripped: str) -> Tuple[str, int]:
    n = len(lines)
    end_tok = "$$" if stripped.startswith("$$") else r"\]"
    eq_lines = [lines[i]]
    if not (stripped.endswith(end_tok) and len(stripped) > len(end_tok) * 2):
        i += 1
        while i < n:
            eq_lines.append(lines[i])
            if lines[i].strip().endswith(end_tok):
                break
            i += 1
    return "\n".join(eq_lines).strip(), i + 1


def _consume_table_block(lines: List[str], i: int) -> Tuple[str, int]:
    n = len(lines)
    tbl = [lines[i], lines[i + 1]]
    i += 2
    while i < n and "|" in lines[i] and lines[i].strip():
        tbl.append(lines[i])
        i += 1
    return "\n".join(tbl).strip(), i


def _split_atomic_blocks(page_text: str) -> List[str]:
    """Split a page into atomic units keeping headings, pipe tables, and `$$...$$` equations unbroken."""
    lines = (page_text or "").splitlines()
    blocks: List[str] = []
    buf: List[str] = []
    i, n = 0, len(lines)

    def _flush() -> None:
        if buf:
            txt = "\n".join(buf).strip()
            if txt:
                blocks.append(txt)
            buf.clear()

    while i < n:
        ln = lines[i]
        stripped = ln.strip()
        if not stripped:
            _flush()
            i += 1
        elif stripped.startswith(("$$", r"\[")):
            _flush()
            eq_blk, i = _consume_equation_block(lines, i, stripped)
            blocks.append(eq_blk)
        elif "|" in stripped and i + 1 < n and re.match(r"^\s*\|?[\s:\-]+\|[\s:\-|]*$", lines[i + 1]):
            _flush()
            tbl_blk, i = _consume_table_block(lines, i)
            blocks.append(tbl_blk)
        elif len(stripped) <= 100 and _HEADING_LINE_RE.match(stripped):
            _flush()
            blocks.append(stripped)
            i += 1
        else:
            buf.append(ln)
            i += 1
    _flush()
    return blocks


def _flush_structure_buf(
    out: List[Tuple[int, str, str, str]],
    pno: int,
    heading: str,
    buf: List[str],
) -> int:
    if buf:
        body = "\n\n".join(buf)
        loc = f"page:{pno}" if pno > 0 else (f"sec:{heading[:40]}" if heading else "")
        out.append((pno, heading, body, loc))
        buf.clear()
    return 0


def split_structure_aware_chunks(text: str, *, target_chars: int = 1200, max_chunks: int = 500) -> List[Tuple[int, str, str, str]]:
    """L2 structure-aware chunker preserving headings, tables, and `$$...$$` display equations."""
    pages = (text or "").split("\f")
    multi_page = len(pages) > 1
    out: List[Tuple[int, str, str, str]] = []
    for p_idx, page in enumerate(pages, 1):
        pno = p_idx if multi_page else 0
        heading = ""
        buf: List[str] = []
        size = 0

        for blk in _split_atomic_blocks(page):
            first = blk.splitlines()[0].strip()
            is_atomic = blk.startswith(("$$", r"\[")) or ("\n|" in blk or blk.startswith("|"))
            if len(first) <= 100 and _HEADING_LINE_RE.match(first):
                size = _flush_structure_buf(out, pno, heading, buf)
                heading = first.lstrip("# ").strip()
            if is_atomic and size > 0 and size + len(blk) > target_chars:
                size = _flush_structure_buf(out, pno, heading, buf)
            buf.append(blk)
            size += len(blk)
            if size >= target_chars:
                size = _flush_structure_buf(out, pno, heading, buf)
        _flush_structure_buf(out, pno, heading, buf)
        if len(out) >= max_chunks:
            break
    return out[:max_chunks]


def cache_record_path(file_id: str) -> Path:
    return sc.content_cache_dir() / "records" / f"{re.sub(r'[^A-Za-z0-9_-]', '_', file_id)}.json"


def cache_text_path(file_id: str) -> Path:
    return sc.content_cache_dir() / "text" / f"{re.sub(r'[^A-Za-z0-9_-]', '_', file_id)}.txt"


def load_cached_record(file_id: str, modified_time: Optional[str] = None, include_text: bool = False) -> Optional[Dict[str, Any]]:
    rec = sc.read_json(cache_record_path(file_id))
    if not isinstance(rec, dict) or (modified_time and rec.get("modifiedTime") and rec.get("modifiedTime") != modified_time):
        return None
    if include_text:
        tp = cache_text_path(file_id)
        rec["text"] = tp.read_text(encoding="utf-8") if tp.exists() else rec.get("text_preview", "")
    return rec


def index_text_into_db(file_id: str, text: str, record: Optional[Dict[str, Any]] = None, db: Any = None) -> bool:
    """Index extracted text into SQLite WAL with structure-aware chunks & `formula_tokens` (pure L2)."""
    try:
        from karius_academic_system.store.sqlite_store import StorageDB

        own = db is None
        handle = db if db is not None else StorageDB()
        try:
            if (text or "").strip():
                rec = record or {}
                _ = build_formula_fts_tokens(text[:4096])
                handle.upsert_doc_chunks(
                    file_id, text,
                    modified_time=str(rec["modifiedTime"]) if rec.get("modifiedTime") else None,
                    sha256=str(rec.get("sha256", "") or ""),
                    chunks=split_structure_aware_chunks(text),
                )
            else:
                handle.delete_doc_chunks(file_id)
        finally:
            if own:
                handle.close()
        return True
    except Exception:
        return False


def save_cached_record(record: Dict[str, Any], text: str = "") -> Dict[str, Any]:
    fid = record["id"]
    clean = {k: v for k, v in record.items() if k != "text"}
    trimmed = (text or "")[:MAX_CACHED_TEXT_CHARS]
    clean["text_preview"] = trimmed[:MAX_PREVIEW_CHARS]
    sc.write_json(cache_record_path(fid), clean)
    cache_text_path(fid).write_text(trimmed, encoding="utf-8")
    index_text_into_db(fid, trimmed, clean)
    return clean


def iter_cached_records(branch: Optional[str] = None, include_text: bool = False, index: Optional[dict] = None) -> List[Dict[str, Any]]:
    nb = sc.normalize_branch(branch)
    prefix = nb.rstrip("/") + "/" if nb else ""
    id_to_entry: Dict[str, Tuple[str, dict]] = sc.build_id_map(index)[1] if index else {}
    out: List[Dict[str, Any]] = []
    for p in sorted((sc.content_cache_dir() / "records").glob("*.json")):
        rec = sc.read_json(p)
        if not isinstance(rec, dict) or not rec.get("id"):
            continue
        fid = rec["id"]
        if fid in id_to_entry:
            pp, item = id_to_entry[fid]
            rec.update(parent_path=pp, name=item.get("name", rec.get("name", "")), path=f"{pp}/{item.get('name', rec.get('name', ''))}")
        pval = rec.get("path") or rec.get("parent_path") or ""
        if nb and not (pval == nb or pval.startswith(prefix)):
            continue
        if include_text:
            tp = cache_text_path(fid)
            rec["text"] = tp.read_text(encoding="utf-8") if tp.exists() else rec.get("text_preview", "")
        out.append(rec)
    return out


def backfill_content_index(db: Any = None) -> Dict[str, int]:
    from karius_academic_system.store.sqlite_store import StorageDB

    own = db is None
    handle = db if db is not None else StorageDB()
    done = skipped = 0
    try:
        for rec in iter_cached_records(include_text=True):
            txt = rec.get("text") or ""
            if txt.strip() and index_text_into_db(rec["id"], txt, rec, db=handle):
                done += 1
            else:
                skipped += 1
    finally:
        if own:
            handle.close()
    return {"indexed": done, "skipped": skipped}


def cache_stats(index: Optional[dict] = None) -> Dict[str, Any]:
    recs = iter_cached_records(include_text=False, index=index)
    by_status: Dict[str, int] = {}
    by_ext: Dict[str, int] = {}
    by_flag: Dict[str, int] = {}
    words = chars = 0
    for r in recs:
        st, ex = r.get("status", "ok"), r.get("ext") or "(không đuôi)"
        by_status[st] = by_status.get(st, 0) + 1
        by_ext[ex] = by_ext.get(ex, 0) + 1
        for fl in r.get("flags", []):
            by_flag[fl] = by_flag.get(fl, 0) + 1
        so = r.get("stats") or {}
        words += int(so.get("word_count") or 0)
        chars += int(so.get("char_count") or 0)
    return {"total_cached": len(recs), "total_words": words, "total_chars": chars, "by_status": by_status, "by_ext": by_ext, "by_flag": by_flag}


__all__ = [
    "MAX_CACHED_TEXT_CHARS",
    "MAX_PREVIEW_CHARS",
    "_HEADING_LINE_RE",
    "_flush_structure_buf",
    "_split_atomic_blocks",
    "backfill_content_index",
    "cache_record_path",
    "cache_stats",
    "cache_text_path",
    "index_text_into_db",
    "iter_cached_records",
    "load_cached_record",
    "save_cached_record",
    "split_structure_aware_chunks",
]

"""Text chunking, 16-script FTS5 + formula token helpers, `doc_uid`, and index compatibility."""

from __future__ import annotations

import logging
import os
import re
import time
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Sequence, Tuple

from karius_academic_system.core.config import FOLDER_MIME, db_path, index_path
from karius_academic_system.core.utils import nfc, read_json, strip_accents, write_json

_LOGGER = logging.getLogger(__name__)

CHUNK_TARGET_CHARS = 1200
MAX_CHUNKS_PER_DOC = 500
_NON_SPACE_SCRIPT_RE = re.compile(
    r"[\u3040-\u30ff\u3400-\u9fff\uf900-\ufaff\u0e00-\u0e7f\u0e80-\u0eff\u1780-\u17ff\u1000-\u109f]"
)

_LATEX_BLOCK_RE = re.compile(
    r"\$\$(.+?)\$\$|\$([^$\n]+?)\$|\\\[(.+?)\\\]|\\\((.+?)\\\)",
    re.DOTALL,
)
_LATEX_CMD_RE = re.compile(r"\\([A-Za-z]{2,24})")
_CHEM_OR_EQ_RE = re.compile(
    r"\b(?:[A-Z][a-z]?\d*)*[A-Z][a-z]?\d+(?:[A-Z][a-z]?\d*)*\b"
    r"|\b[A-Za-z][A-Za-z0-9_]*\s*=\s*[A-Za-z0-9_^/*+\-().]{1,24}"
)
_UNICODE_MATH_MAP: Dict[str, str] = {
    "\u03b1": "alpha",
    "\u03b2": "beta",
    "\u03b3": "gamma",
    "\u03b4": "delta",
    "\u03b5": "epsilon",
    "\u03b8": "theta",
    "\u03bb": "lambda",
    "\u03bc": "mu",
    "\u03c0": "pi",
    "\u03c1": "rho",
    "\u03c3": "sigma",
    "\u03c4": "tau",
    "\u03c6": "phi",
    "\u03c8": "psi",
    "\u03c9": "omega",
    "\u0394": "delta",
    "\u03a3": "sigma",
    "\u03a9": "omega",
    "\u2211": "sum",
    "\u222b": "int",
    "\u2202": "partial",
    "\u2207": "nabla",
    "\u221e": "infty",
    "\u221a": "sqrt",
    "\u2264": "leq",
    "\u2265": "geq",
    "\u2260": "neq",
    "\u2248": "approx",
    "\u00b1": "pm",
    "\u2192": "rightarrow",
}

Index = Dict[str, Dict[str, Any]]


def new_doc_uid() -> str:
    """Generate a time-ordered 32-char hex `doc_uid` (48-bit ms prefix + 80-bit random)."""
    ms = int(time.time() * 1000) & ((1 << 48) - 1)
    return f"{ms:012x}" + os.urandom(10).hex()


def _collect_latex_formula_tokens(raw: str, add_fn: Any) -> None:
    for match in _LATEX_BLOCK_RE.finditer(raw):
        expr = next((g for g in match.groups() if g is not None), "")
        for cmd in _LATEX_CMD_RE.findall(expr):
            add_fn(cmd)
            add_fn(f"tex_{cmd}")
        if compact := re.sub(r"[\s{}()\\]+", "", expr):
            add_fn(compact)
        for ident in re.findall(r"[A-Za-z][A-Za-z0-9_]{0,15}|\d+", expr):
            add_fn(ident)
    for cmd in _LATEX_CMD_RE.findall(raw):
        add_fn(cmd)


def build_formula_fts_tokens(text: str) -> str:
    """Extract NFC-safe searchable FTS5 tokens from LaTeX, Unicode math, and chemical formulas.

    Never applies NFKC normalization to preserve scientific symbols and subscripts/superscripts.
    """
    raw = nfc(str(text or ""))
    if not raw:
        return ""
    tokens: List[str] = []
    seen: set[str] = set()

    def _add(tok: str) -> None:
        clean = re.sub(r"[^a-z0-9_]+", "", tok.lower()).strip("_")
        if clean and len(clean) >= 2 and clean not in seen:
            seen.add(clean)
            tokens.append(clean)

    _collect_latex_formula_tokens(raw, _add)
    for ch, name in _UNICODE_MATH_MAP.items():
        if ch in raw:
            _add(name)
    for m in _CHEM_OR_EQ_RE.finditer(raw):
        val = m.group(0)
        _add(val)
        for part in re.findall(r"[A-Za-z0-9]+", val):
            _add(part)
    return " ".join(tokens[:256])


def count_formulas(text: str) -> int:
    """Count distinct LaTeX math spans or standalone chemical/equation expressions in NFC text."""
    raw = nfc(str(text or ""))
    if not raw:
        return 0
    latex_hits = len(_LATEX_BLOCK_RE.findall(raw))
    if latex_hits > 0:
        return latex_hits
    unicode_hits = sum(1 for ch in _UNICODE_MATH_MAP if ch in raw)
    eq_hits = len(_CHEM_OR_EQ_RE.findall(raw))
    return unicode_hits + eq_hits


def normalize_fts_text(text: str) -> str:
    """Normalize text to NFC + accentless ASCII for FTS5 with 16-script CJK/SEA tokenization."""
    raw = nfc(str(text or ""))
    base = strip_accents(raw).lower()
    if not _NON_SPACE_SCRIPT_RE.search(raw):
        return base
    from karius_academic_system.foundation.multilingual import tokenize_multilingual

    multi_toks = tokenize_multilingual(raw)
    if not multi_toks:
        return base
    return f"{base} {' '.join(multi_toks)}"


def tokenize_fts_query(query: str, max_tokens: int = 8) -> List[str]:
    """Tokenize and sanitize an FTS5 query across Latin/Vietnamese and 16-script CJK/SEA text."""
    raw = nfc((query or "").strip())
    limit = max(1, int(max_tokens))
    if _NON_SPACE_SCRIPT_RE.search(raw):
        from karius_academic_system.foundation.multilingual import tokenize_multilingual

        seen: set[str] = set()
        out: List[str] = []
        for tok in tokenize_multilingual(raw):
            norm_tok = strip_accents(tok).lower().strip()
            if norm_tok and norm_tok not in seen:
                seen.add(norm_tok)
                out.append(norm_tok)
                if len(out) >= limit:
                    break
        if out:
            return out
    q_clean = strip_accents(raw).lower()
    tokens = [t for t in "".join(ch if ch.isalnum() else " " for ch in q_clean).split() if t]
    if not tokens:
        formula_toks = build_formula_fts_tokens(raw).split()
        if formula_toks:
            return formula_toks[:limit]
    return tokens[:limit]


def build_fts5_match_expr(tokens: Sequence[str], max_tokens: int = 8) -> str:
    """Compile sanitized tokens into a safe FTS5 `MATCH` expression (`"tok"* AND ...`)."""
    safe = [t.replace('"', "") for t in tokens[: max(1, int(max_tokens))] if t and t.replace('"', "")]
    return " AND ".join(f'"{t}"*' for t in safe)


def extract_content_snippet(
    body: str,
    first_token: str,
    *,
    radius_before: int = 60,
    length: int = 220,
) -> str:
    """Extract a short context snippet around the first accent-insensitive token match."""
    pos = strip_accents(body).lower().find(first_token)
    start = max(0, pos - radius_before) if pos >= 0 else 0
    snippet = body[start : start + length].replace("\n", " ").strip()
    return ("..." if start else "") + snippet


def _flush_fts_chunk(
    out: List[Tuple[int, str, str]],
    page_no: int,
    heading: str,
    buf: List[str],
) -> Tuple[List[str], int]:
    if buf:
        out.append((page_no, heading, "\n\n".join(buf)))
    return [], 0


def split_text_chunks(text: str, target: int = CHUNK_TARGET_CHARS) -> List[Tuple[int, str, str]]:
    """Split text into `(page_no, heading, text)` chunks using form-feed `\\f` page breaks."""
    out: List[Tuple[int, str, str]] = []
    pages = (text or "").split("\f")
    multi_page = len(pages) > 1
    for page_idx, page in enumerate(pages, start=1):
        pno = page_idx if multi_page else 0
        paragraphs = [p.strip() for p in re.split(r"\n\s*\n", page) if p.strip()]
        buf: List[str] = []
        size = 0
        heading = ""

        for para in paragraphs:
            first = para.splitlines()[0].strip()
            if len(first) <= 80 and (
                first.isupper()
                or first.startswith("#")
                or re.match(r"^(chương|phần|mục|chapter|section)\b", first, re.I)
            ):
                buf, size = _flush_fts_chunk(out, pno, heading, buf)
                heading = first.lstrip("# ").strip()
            while len(para) > target * 2:
                cut = para.rfind(" ", 0, target)
                cut = cut if cut > target // 2 else target
                buf.append(para[:cut])
                size += cut
                buf, size = _flush_fts_chunk(out, pno, heading, buf)
                para = para[cut:].strip()
            buf.append(para)
            size += len(para)
            if size >= target:
                buf, size = _flush_fts_chunk(out, pno, heading, buf)
        _flush_fts_chunk(out, pno, heading, buf)
        if len(out) >= MAX_CHUNKS_PER_DOC:
            break
    return out[:MAX_CHUNKS_PER_DOC]


def _load_explicit_index_path(p: Path, required: bool, storage_db_cls: Any) -> Index:
    if p.suffix == ".db":
        if not p.exists():
            if required:
                raise SystemExit(f"Chưa có cơ sở dữ liệu chỉ mục tại {p}. Hãy chạy `kas quet` trước.")
            return {}
        with storage_db_cls(p) as db:
            return db.export_index_dict()
    data = read_json(p)
    if data is None:
        if required:
            raise SystemExit(f"Chưa có chỉ mục tại {p}. Hãy chạy `kas quet` trước.")
        return {}
    if isinstance(data, dict) and "folders" in data and "meta" in data:
        data = data["folders"]
    return data


def load_index(path: Optional[Path] = None, required: bool = True) -> Index:
    """Load vault index from SQLite (`storage.db`) or an explicit JSON/DB path."""
    from karius_academic_system.store.sqlite_store import StorageDB

    if path is not None:
        return _load_explicit_index_path(Path(path), required, StorageDB)

    json_p, sql_p = index_path(), db_path()
    json_exists, sql_exists = json_p.exists(), sql_p.exists()

    if sql_exists and (not json_exists or sql_p.stat().st_mtime >= json_p.stat().st_mtime):
        with StorageDB(sql_p) as db:
            if db.has_index():
                return db.export_index_dict()

    if json_exists:
        data = read_json(json_p)
        if isinstance(data, dict) and "folders" in data and "meta" in data:
            data = data["folders"]
        if isinstance(data, dict):
            try:
                with StorageDB(sql_p) as db:
                    db.import_index_dict(data)
            except Exception as exc:
                _LOGGER.warning("Failed to hydrate SQLite cache from JSON index %s: %s", json_p, exc)
            return data

    if required:
        raise SystemExit(f"Chưa có chỉ mục tại {json_p} hoặc {sql_p}. Hãy chạy `kas quet` trước.")
    return {}


def save_index(index: Index, path: Optional[Path] = None, sync_sqlite: bool = True) -> Path:
    """Atomically write index JSON and sync into SQLite WAL + FTS5 (logging and raising SQLite errors)."""
    from karius_academic_system.store.sqlite_store import StorageDB

    p = Path(path) if path else index_path()
    write_json(p, index, indent=None)
    if sync_sqlite and (path is None or p.resolve() == index_path().resolve()):
        try:
            with StorageDB(db_path()) as db:
                db.import_index_dict(index)
        except Exception:
            _LOGGER.exception("SQLite index synchronization failed while saving index to %s", db_path())
            raise
    return p


def build_id_map(index: Index) -> Tuple[Dict[str, str], Dict[str, Tuple[str, dict]]]:
    """Build lookup maps `folder_id -> path` and `item_id -> (parent_path, item)`."""
    folder_paths: Dict[str, str] = {}
    items_by_id: Dict[str, Tuple[str, dict]] = {}
    for path, data in index.items():
        if data.get("id"):
            folder_paths[data["id"]] = path
        for it in data.get("items", []):
            items_by_id[it["id"]] = (path, it)
            if it.get("mimeType") == FOLDER_MIME:
                folder_paths.setdefault(it["id"], f"{path}/{it['name']}")
    return folder_paths, items_by_id


def iter_items(index: Index, branch: Optional[str] = None) -> Iterator[Tuple[str, dict]]:
    """Yield `(parent_path, item)` across the index or restricted to a branch prefix."""
    prefix = branch.rstrip("/") + "/" if branch else ""
    for path, data in index.items():
        if branch and not (path == branch or path.startswith(prefix)):
            continue
        for it in data.get("items", []):
            yield path, it


__all__ = [
    "CHUNK_TARGET_CHARS",
    "MAX_CHUNKS_PER_DOC",
    "Index",
    "build_formula_fts_tokens",
    "build_fts5_match_expr",
    "build_id_map",
    "count_formulas",
    "extract_content_snippet",
    "iter_items",
    "load_index",
    "new_doc_uid",
    "normalize_fts_text",
    "save_index",
    "split_text_chunks",
    "tokenize_fts_query",
]

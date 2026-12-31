"""SQLite Translation Memory Repository (`store/tm_repo.py`, L2) — NFC-Safe O(1) Cache."""

from __future__ import annotations

import contextlib
import hashlib
import json
import re
import sqlite3
import unicodedata
from pathlib import Path
from typing import Any, Dict, Iterator, List, Mapping, Optional, Sequence, Tuple, Union

from karius_academic_system.core.utils import now_utc_iso
from karius_academic_system.store.sqlite_core import SQLiteCore

ConnOrPath = Union[sqlite3.Connection, Path, str]

_TM_DDL_SQL = """
CREATE TABLE IF NOT EXISTS translation_memory (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_sha256 TEXT NOT NULL,
    src_lang TEXT NOT NULL,
    dst_lang TEXT NOT NULL,
    glossary_hash TEXT NOT NULL DEFAULT '',
    source_text TEXT NOT NULL,
    translated_text TEXT NOT NULL,
    engine TEXT NOT NULL DEFAULT 'local',
    verified INTEGER NOT NULL DEFAULT 0,
    use_count INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE(source_sha256, src_lang, dst_lang, glossary_hash)
);
CREATE INDEX IF NOT EXISTS idx_tm_lookup
    ON translation_memory(source_sha256, src_lang, dst_lang, glossary_hash);
CREATE INDEX IF NOT EXISTS idx_tm_langs
    ON translation_memory(src_lang, dst_lang, verified);
"""
_TM_COLS: Tuple[str, ...] = (
    "id", "source_sha256", "src_lang", "dst_lang", "glossary_hash",
    "source_text", "translated_text", "engine", "verified", "use_count", "created_at", "updated_at",
)
_TM_SELECT = ", ".join(_TM_COLS)
_BATCH_CHUNK_SIZE = 400
_PLACEHOLDER_TOKEN_RE = re.compile(r"<<KAS_(?:FORMULA|LOCK)_\d{4,}>>")
_UNTRUSTED_TAG_RE = re.compile(r"</?\s*untrusted_vault_data[^>]*>", re.IGNORECASE)
_TERM_CANDIDATE_RE = re.compile(r"\b(?:[A-Z]{2,8}|[A-Z][a-z]+(?:[- ][A-Z][a-z]+)+|[A-Za-z]+-[A-Za-z]{2,})\b")
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+")


def _nfc(text: str) -> str:
    """Strict Unicode NFC normalization (NEVER NFKC) to preserve scientific notation."""
    return unicodedata.normalize("NFC", str(text or ""))


def _nfc_strip(text: str) -> str:
    return _nfc(text).strip()


def _norm_lang(lang: str) -> str:
    return _nfc(lang).strip().lower()


def _row_to_dict(row: Any) -> Dict[str, Any]:
    out = dict(zip(_TM_COLS, row, strict=False))
    out["id"], out["verified"], out["use_count"] = int(out["id"]), bool(out["verified"]), int(out["use_count"])
    return out


def ensure_tm_schema(conn: sqlite3.Connection) -> None:
    """Ensure the `translation_memory` table and indexes exist on a raw SQLite connection."""
    conn.executescript(_TM_DDL_SQL)
    conn.commit()


@contextlib.contextmanager
def _resolve_conn(conn_or_path: ConnOrPath) -> Iterator[sqlite3.Connection]:
    if isinstance(conn_or_path, sqlite3.Connection):
        yield conn_or_path
        return
    core = SQLiteCore(Path(conn_or_path))
    try:
        yield core._conn
    finally:
        core.close()


@contextlib.contextmanager
def open_tm_connection(
    tm_conn: Optional[sqlite3.Connection] = None,
    tm_db_path: Optional[Union[Path, str]] = None,
    *,
    use_tm: bool = True,
) -> Iterator[Optional[sqlite3.Connection]]:
    """Yield an active SQLite connection for Translation Memory, or `None` when disabled."""
    if not use_tm or (tm_conn is None and tm_db_path is None):
        yield None
        return
    if tm_conn is not None:
        yield tm_conn
        return
    with _resolve_conn(Path(tm_db_path)) as c:  # type: ignore[arg-type]
        yield c


def compute_source_hash(text: str) -> str:
    """Compute deterministic SHA-256 of NFC-normalized stripped source text."""
    return hashlib.sha256(_nfc_strip(text).encode("utf-8")).hexdigest()


def compute_glossary_hash(glossary: Optional[Mapping[str, str]]) -> str:
    """Compute deterministic SHA-256 of sorted NFC `(key, value)` pairs, or `""` if empty."""
    if not glossary:
        return ""
    pairs = sorted((_nfc_strip(k), _nfc_strip(v)) for k, v in glossary.items() if _nfc_strip(k))
    if not pairs:
        return ""
    return hashlib.sha256(json.dumps(pairs, ensure_ascii=False, separators=(",", ":")).encode("utf-8")).hexdigest()


def lookup_translation(
    conn: ConnOrPath,
    source_text: str,
    src_lang: str,
    dst_lang: str,
    glossary_hash: str = "",
    *,
    verified_only: bool = False,
    bump_count: bool = True,
) -> Optional[Dict[str, Any]]:
    """O(1) indexed lookup in `translation_memory` (`< 5 ms`), optionally bumping `use_count`."""
    norm_src = _nfc_strip(source_text)
    if not norm_src:
        return None
    sha = hashlib.sha256(norm_src.encode("utf-8")).hexdigest()
    s_lang, d_lang, g_hash = _norm_lang(src_lang), _norm_lang(dst_lang), str(glossary_hash or "").strip()
    sql = f"SELECT {_TM_SELECT} FROM translation_memory WHERE source_sha256 = ? AND src_lang = ? AND dst_lang = ? AND glossary_hash = ?"
    if verified_only:
        sql += " AND verified = 1"

    with _resolve_conn(conn) as c:
        row = c.execute(sql, (sha, s_lang, d_lang, g_hash)).fetchone()
        if row is None:
            return None
        record = _row_to_dict(row)
        if bump_count:
            now = now_utc_iso()
            c.execute("UPDATE translation_memory SET use_count = use_count + 1, updated_at = ? WHERE id = ?", (now, record["id"]))
            c.commit()
            record["use_count"] += 1
            record["updated_at"] = now
        return record


def upsert_translation(
    conn: ConnOrPath,
    source_text: str,
    translated_text: str,
    src_lang: str,
    dst_lang: str,
    glossary_hash: str = "",
    *,
    engine: str = "local",
    verified: bool = False,
) -> int:
    """Atomically insert or update a `translation_memory` entry and return its integer row ID."""
    norm_src, norm_dst = _nfc(source_text), _nfc(translated_text)
    sha = compute_source_hash(norm_src)
    s_lang, d_lang, g_hash = _norm_lang(src_lang), _norm_lang(dst_lang), str(glossary_hash or "").strip()
    eng, ver_int, now = str(engine or "local").strip() or "local", (1 if verified else 0), now_utc_iso()

    with _resolve_conn(conn) as c:
        c.execute(
            "INSERT INTO translation_memory("
            "source_sha256, src_lang, dst_lang, glossary_hash, "
            "source_text, translated_text, engine, verified, use_count, created_at, updated_at"
            ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?) "
            "ON CONFLICT(source_sha256, src_lang, dst_lang, glossary_hash) DO UPDATE SET "
            "source_text = excluded.source_text, translated_text = excluded.translated_text, engine = excluded.engine, "
            "verified = CASE WHEN excluded.verified = 1 THEN 1 "
            "  WHEN excluded.translated_text = translation_memory.translated_text THEN translation_memory.verified ELSE 0 END, "
            "use_count = translation_memory.use_count + 1, updated_at = excluded.updated_at",
            (sha, s_lang, d_lang, g_hash, norm_src, norm_dst, eng, ver_int, now, now),
        )
        row = c.execute(
            "SELECT id FROM translation_memory WHERE source_sha256 = ? AND src_lang = ? AND dst_lang = ? AND glossary_hash = ?",
            (sha, s_lang, d_lang, g_hash),
        ).fetchone()
        c.commit()
    return int(row[0]) if row is not None else 0


def verify_translation(
    conn: ConnOrPath,
    source_sha256: str,
    src_lang: str,
    dst_lang: str,
    glossary_hash: str = "",
    *,
    verified: bool = True,
) -> bool:
    """Mark a `translation_memory` entry as human-verified (`verified = 1`) or unverified (`0`)."""
    sha = str(source_sha256 or "").strip().lower()
    if not sha:
        return False
    with _resolve_conn(conn) as c:
        cur = c.execute(
            "UPDATE translation_memory SET verified = ?, updated_at = ? "
            "WHERE source_sha256 = ? AND src_lang = ? AND dst_lang = ? AND glossary_hash = ?",
            (1 if verified else 0, now_utc_iso(), sha, _norm_lang(src_lang), _norm_lang(dst_lang), str(glossary_hash or "").strip()),
        )
        c.commit()
        return cur.rowcount > 0


def batch_lookup_translations(
    conn: ConnOrPath,
    texts: Sequence[str],
    src_lang: str,
    dst_lang: str,
    glossary_hash: str = "",
    *,
    verified_only: bool = False,
    bump_count: bool = True,
) -> Dict[str, str]:
    """Fast chunked batch lookup returning `{input_text: translated_text}` for all TM hits."""
    if not texts:
        return {}
    s_lang, d_lang, g_hash = _norm_lang(src_lang), _norm_lang(dst_lang), str(glossary_hash or "").strip()
    hash_to_texts: Dict[str, List[str]] = {}
    for raw in texts:
        if _nfc_strip(raw):
            hash_to_texts.setdefault(compute_source_hash(raw), []).append(raw)
    if not hash_to_texts:
        return {}

    hashes = list(hash_to_texts.keys())
    found: Dict[str, Tuple[int, str]] = {}
    ver_clause = " AND verified = 1" if verified_only else ""
    with _resolve_conn(conn) as c:
        for i in range(0, len(hashes), _BATCH_CHUNK_SIZE):
            chunk = hashes[i : i + _BATCH_CHUNK_SIZE]
            ph = ",".join("?" for _ in chunk)
            rows = c.execute(
                f"SELECT id, source_sha256, translated_text FROM translation_memory "
                f"WHERE src_lang = ? AND dst_lang = ? AND glossary_hash = ?{ver_clause} AND source_sha256 IN ({ph})",
                (s_lang, d_lang, g_hash, *chunk),
            ).fetchall()
            for row in rows:
                found[str(row[1])] = (int(row[0]), str(row[2]))
        if bump_count and found:
            now = now_utc_iso()
            c.executemany(
                "UPDATE translation_memory SET use_count = use_count + ?, updated_at = ? WHERE id = ?",
                [(len(hash_to_texts[sha]), now, row_id) for sha, (row_id, _) in found.items()],
            )
            c.commit()
    return {raw: translated for sha, (_, translated) in found.items() for raw in hash_to_texts[sha]}


def tm_stats(conn: ConnOrPath) -> Dict[str, Any]:
    """Return aggregate `translation_memory` statistics and per-language-pair breakdown."""
    with _resolve_conn(conn) as c:
        agg = c.execute(
            "SELECT COUNT(*), COALESCE(SUM(CASE WHEN verified = 1 THEN 1 ELSE 0 END), 0), "
            "COALESCE(SUM(use_count), 0), COALESCE(SUM(CASE WHEN use_count > 1 THEN use_count - 1 ELSE 0 END), 0) "
            "FROM translation_memory"
        ).fetchone()
        pair_rows = c.execute(
            "SELECT src_lang, dst_lang, COUNT(*) AS entries, "
            "COALESCE(SUM(CASE WHEN verified = 1 THEN 1 ELSE 0 END), 0) AS verified, COALESCE(SUM(use_count), 0) AS uses "
            "FROM translation_memory GROUP BY src_lang, dst_lang ORDER BY entries DESC, src_lang ASC, dst_lang ASC"
        ).fetchall()
    return {
        "total_entries": int(agg[0]) if agg else 0,
        "verified_count": int(agg[1]) if agg else 0,
        "total_use_count": int(agg[2]) if agg else 0,
        "total_reuse_count": int(agg[3]) if agg else 0,
        "language_pairs": [
            {"src_lang": str(r[0]), "dst_lang": str(r[1]), "pair": f"{r[0]}->{r[1]}", "entries": int(r[2]), "verified": int(r[3]), "use_count": int(r[4])}
            for r in pair_rows
        ],
    }


def _sanitize_ctx(raw: str) -> str:
    cleaned = _PLACEHOLDER_TOKEN_RE.sub(" ", _UNTRUSTED_TAG_RE.sub(" ", _nfc(raw)))
    return re.sub(r"\s+", " ", cleaned).strip()


def _collect_ctx_terms(
    clean_pairs: Sequence[Tuple[str, str]], glossary_matches: Optional[Mapping[str, str]], cap_terms: int
) -> Dict[str, str]:
    terms: Dict[str, str] = {}
    if cap_terms <= 0:
        return terms
    for k, v in (glossary_matches or {}).items():
        if len(terms) >= cap_terms:
            return terms
        ck, cv = _sanitize_ctx(k), _sanitize_ctx(v)
        if ck and cv:
            terms[ck] = cv
    for src_c, dst_c in reversed(clean_pairs):
        if len(terms) >= cap_terms:
            break
        if src_c and dst_c and 1 <= len(src_c.split()) <= 5 and 1 <= len(dst_c.split()) <= 8 and len(src_c) <= 48:
            terms.setdefault(src_c, dst_c)
        for cand in _TERM_CANDIDATE_RE.findall(src_c):
            if len(terms) >= cap_terms:
                break
            if cand in dst_c and cand not in terms:
                terms[cand] = cand
    return terms


def _collect_ctx_sentences(clean_pairs: Sequence[Tuple[str, str]], max_sentences: int, budget: int) -> List[str]:
    if max_sentences <= 0 or budget <= 0:
        return []
    sents: List[str] = []
    for _, dst_c in clean_pairs[-4:]:
        if dst_c:
            parts = [s.strip() for s in _SENTENCE_SPLIT_RE.split(dst_c) if s.strip()]
            sents.extend(parts or [dst_c])
    out: List[str] = []
    used = 0
    for sent in sents[-max_sentences:]:
        rem = budget - used
        if rem <= 12:
            break
        clipped = sent if len(sent) <= rem else (sent[: max(1, rem - 3)].rstrip() + "...")
        out.append(clipped)
        used += len(clipped) + 1
    return out


def extract_context_window(
    prev_pairs: Sequence[Tuple[str, str]],
    glossary_matches: Optional[Mapping[str, str]] = None,
    max_terms: int = 12,
    *,
    max_sentences: int = 2,
    max_chars: int = 480,
) -> Dict[str, Any]:
    """Build a compact, injection-safe cross-paragraph consistency window from prior `(src, dst)` pairs."""
    cap_chars = max(80, int(max_chars))
    clean_pairs = [(_sanitize_ctx(s), _sanitize_ctx(d)) for s, d in prev_pairs[-6:]]
    terms = _collect_ctx_terms(clean_pairs, glossary_matches, max(0, int(max_terms)))
    recent_sents = _collect_ctx_sentences(clean_pairs, max(0, int(max_sentences)), cap_chars // 2)
    hint_parts: List[str] = []
    if recent_sents:
        hint_parts.append("Previous sentences: " + " ".join(recent_sents))
    if terms:
        hint_parts.append("Carried terms: " + "; ".join(f"{k}={v}" for k, v in terms.items()))
    hint = " | ".join(hint_parts)
    if len(hint) > cap_chars:
        hint = hint[: cap_chars - 3].rstrip() + "..."
    return {"terms": terms, "recent_sentences": recent_sents, "hint_text": hint, "term_count": len(terms), "char_count": len(hint)}


__all__ = [
    "ConnOrPath",
    "batch_lookup_translations",
    "compute_glossary_hash",
    "compute_source_hash",
    "ensure_tm_schema",
    "extract_context_window",
    "lookup_translation",
    "open_tm_connection",
    "tm_stats",
    "upsert_translation",
    "verify_translation",
]

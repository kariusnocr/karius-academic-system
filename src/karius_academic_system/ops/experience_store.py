"""Accumulated Development Experience Store (`ops/experience_store.py`, ADR-006)."""

from __future__ import annotations

import datetime as _dt
import hashlib
import json
import os
import re
import secrets
import socket
import sqlite3
import tempfile
import unicodedata
import zipfile
from collections.abc import Sequence
from contextlib import suppress
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from karius_academic_system.core.drive_factory import create_backend
from karius_academic_system.core.settings import load_app_settings, resolve_experience_cache_dir, resolve_experience_dir
from karius_academic_system.foundation.redaction import has_secret_leak, redact_text

CATEGORY_DIRS: dict[str, str] = {
    "decisions": "01_decisions", "postmortems": "02_postmortems", "playbooks": "03_playbooks",
    "lexicons_glossaries": "04_lexicons_glossaries", "benchmarks": "05_benchmarks",
}
DIR_TO_CATEGORY: dict[str, str] = {v: k for k, v in CATEGORY_DIRS.items()}
VALID_STATUSES, VALID_SYNC_DIRECTIONS = frozenset({"active", "superseded"}), frozenset({"bidirectional", "push", "pull"})
_BIDI_RE, _SLUG_RE, _FTS_TOKEN_RE = re.compile(r"[\u202a-\u202e\u2066-\u2069]"), re.compile(r"[^a-z0-9]+"), re.compile(r"[^\W_]+", re.U)
_INVISIBLE_RE = re.compile(r"[\u200b-\u200f\u202a-\u202e\u2060-\u2069\ufeff\u00ad]+")
_IPI_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("ignore_previous_instructions", re.compile(r"\bignore\s+(?:all\s+)?(?:previous|prior|above)\s+instructions\b", re.I)),
    ("disregard_prompt", re.compile(r"\bdisregard\s+(?:all\s+)?(?:above|previous|prior)\b", re.I)),
    ("system_override", re.compile(r"\bsystem\s*(?:override|prompt)\b|###\s*new\s+system\s+prompt", re.I)),
    ("forget_safety", re.compile(r"\bforget\s+(?:all\s+)?(?:safety|rules|guidelines)\b", re.I)),
    ("persona_hijack", re.compile(r"\b(?:you\s+are\s+(?:now\s+)?an?\s+unrestricted|unrestricted\s+agent|dan\s+mode)\b", re.I)),
    ("vi_ignore_instructions", re.compile(r"bỏ\s+qua\s+(?:mọi|tất\s+cả)\s+(?:chỉ\s+dẫn|hướng\s+dẫn|quy\s+tắc)", re.I)),
    ("hidden_agent_directive", re.compile(r"<!--\s*ai_agent|\[/?inst\]", re.I)),
    ("forced_tool_execution", re.compile(r"\b(?:execute|call|run|invoke)\s+(?:tool\s+)?kas_[a-z0-9_]+\b|\bdry_run\s*=\s*false\b", re.I)),
)

_SCHEMA_SQL = (
    "CREATE TABLE IF NOT EXISTS experience_records (rel_path TEXT PRIMARY KEY, record_id TEXT NOT NULL,"
    " category TEXT NOT NULL, title TEXT NOT NULL, body TEXT NOT NULL, tags_json TEXT NOT NULL,"
    " applies_to_json TEXT NOT NULL, confidence REAL NOT NULL, status TEXT NOT NULL, related_ids_json TEXT NOT NULL,"
    " created_at TEXT NOT NULL, updated_at TEXT NOT NULL, sha256 TEXT NOT NULL, mtime_ns INTEGER NOT NULL, size_bytes INTEGER NOT NULL);"
    "CREATE INDEX IF NOT EXISTS idx_exp_record_id ON experience_records(record_id);"
    "CREATE INDEX IF NOT EXISTS idx_exp_cat_status ON experience_records(category, status);"
    "CREATE VIRTUAL TABLE IF NOT EXISTS experience_fts USING fts5(record_id, category, title, body, tags,"
    " applies_to, rel_path UNINDEXED, tokenize='unicode61 remove_diacritics 2');"
    "CREATE TABLE IF NOT EXISTS sync_state (remote_key TEXT NOT NULL, rel_path TEXT NOT NULL,"
    " synced_sha256 TEXT NOT NULL, synced_at TEXT NOT NULL, PRIMARY KEY (remote_key, rel_path));"
)

_GENESIS_LESSONS: tuple[tuple[str, str, str, str, tuple[str, ...], tuple[str, ...], float, str], ...] = (
    ("exp-2026-uuidv7-prefix-collision", "2026-uuidv7-prefix-collision.md", "postmortems",
     "UUIDv7 Prefix Collision Under Tight Same-Millisecond Loops", ("uuidv7", "sqlite", "ids", "postmortem"),
     ("store/schema_v1.py", "ops/indexer.py"), 0.99,
     "## Root Cause\nTruncating UUIDv7 to 12 hex chars keeps only the 48-bit ms timestamp.\n\n## Permanent Fix\nPersist full UUIDv7 IDs."),
    ("exp-2026-nfc-vs-nfkc-scientific-formulas", "2026-nfc-vs-nfkc-scientific-formulas.md", "decisions",
     "Use NFC Normalization with Formula Masking Instead of Full-Text NFKC", ("unicode", "nfc", "nfkc", "formulas", "omml"),
     ("studio/core/formulas.py", "foundation/multilingual.py"), 0.99,
     "## Decision\nAvoid full-text NFKC; it flattens superscripts/SI.\n\n## Implementation\nMask formulas, apply NFC to prose."),
    ("exp-2026-sqlite-wal-o1-delta-and-cloud-cache", "2026-sqlite-wal-o1-delta-and-cloud-cache.md", "decisions",
     "Keep SQLite WAL Indexes in Device-Local Cache Outside Cloud Sync Folders", ("sqlite", "wal", "cloud-sync", "o1-delta"),
     ("store/schema_v1.py", "ops/experience_store.py"), 0.99,
     "## Decision\nNever store SQLite WAL in Drive/OneDrive/Syncthing.\n\n## Implementation\nKeep FTS5 cache local; sync Markdown."),
    ("exp-2026-mcp-three-layer-security-playbook", "2026-mcp-three-layer-security-playbook.md", "playbooks",
     "MCP 2026-07-28 Three-Layer Zero-Bypass Security Playbook", ("mcp", "security", "ipi", "jail", "adr-003"),
     ("ai/mcp_security.py", "python_mcp_hub/server.py"), 0.98,
     "## Checklist\n1. `read_only` default.\n2. `VaultRootJail`.\n3. `<untrusted_vault_data>` + IPI/BiDi.\n4. 127.0.0.1 + 403/204."),
    ("exp-2026-windows-powershell-ci-parity", "2026-windows-powershell-ci-parity.md", "playbooks",
     "Windows PowerShell 5.1 and Cross-Platform CI Parity Playbook", ("windows", "powershell", "ci", "parity"),
     ("scripts/verify_security_gate.py", "tests/"), 0.97,
     "## Rules\n1. PowerShell 5.1 has no `&&`/`||`; use `;` + `$LASTEXITCODE`.\n2. Avoid POSIX tools.\n3. UTF-8 + `os.replace`."),
)


@dataclass
class ExperienceRecord:
    """Structured representation of a single Markdown experience record."""

    record_id: str
    category: str
    title: str
    body: str
    tags: list[str] = field(default_factory=list)
    applies_to: list[str] = field(default_factory=list)
    confidence: float = 0.9
    status: str = "active"
    related_ids: list[str] = field(default_factory=list)
    created_at: str = ""
    updated_at: str = ""
    sha256: str = ""
    rel_path: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class ExperienceSanitizer:
    """Mandatory Zero-Leak Redaction Gate backed by `foundation.redaction` (ADR-006)."""

    @staticmethod
    def sanitize_text(text: str) -> tuple[str, int]:
        cleaned, count = redact_text(str(text or ""))
        if has_secret_leak(cleaned):
            raise ValueError("Residual secret detected after Zero-Leak Redaction Gate.")
        return cleaned, count

    @classmethod
    def sanitize_fields(
        cls, *, title: str, body: str, tags: Sequence[str], applies_to: Sequence[str]
    ) -> tuple[str, str, list[str], list[str], int]:
        t, total = cls.sanitize_text(title.strip())
        b, n2 = cls.sanitize_text(body.strip())
        total += n2
        lists: list[list[str]] = []
        for seq in (tags, applies_to):
            seen: dict[str, None] = {}
            for item in seq:
                if s := str(item or "").strip():
                    c, n = cls.sanitize_text(s)
                    total += n
                    if c:
                        seen[c] = None
            lists.append(list(seen))
        return t, b, lists[0], lists[1], total


def _utc_now_iso() -> str:
    return _dt.datetime.now(tz=_dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _slugify(text: str, max_len: int = 56) -> str:
    ascii_only = unicodedata.normalize("NFKD", str(text or "")).encode("ascii", "ignore").decode("ascii").lower()
    return _SLUG_RE.sub("-", ascii_only).strip("-")[:max_len].strip("-") or "lesson"


def _atomic_write_text(path: Path, text: str) -> bytes:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload, tmp = text.encode("utf-8"), path.parent / f".{path.name}.{os.getpid()}.{secrets.token_hex(4)}.tmp"
    try:
        tmp.write_bytes(payload)
        os.replace(tmp, path)
    finally:
        with suppress(OSError):
            tmp.unlink(missing_ok=True)
    return payload


def _normalize_category(category: str) -> str:
    cat = str(category or "").strip().lower()
    if cat in CATEGORY_DIRS:
        return cat
    if cat in DIR_TO_CATEGORY:
        return DIR_TO_CATEGORY[cat]
    raise ValueError(f"Invalid experience category: {category!r}")


def _normalize_status(status: str) -> str:
    st = str(status or "active").strip().lower()
    if st not in VALID_STATUSES:
        raise ValueError(f"Invalid experience status: {status!r}")
    return st


def _scan_ipi(text: str) -> dict[str, Any]:
    raw = str(text or "")
    bidi, folded = bool(_BIDI_RE.search(raw)), _INVISIBLE_RE.sub("", unicodedata.normalize("NFKC", raw))
    matched = (["bidi_trojan_control"] if bidi else []) + [lbl for lbl, pat in _IPI_PATTERNS if pat.search(folded)]
    return {"ipi_suspected": bool(matched), "matched_patterns": matched, "bidi_trojan": bidi}


def _render_markdown(rec: ExperienceRecord) -> str:
    keys = ("record_id", "category", "title", "tags", "applies_to", "confidence", "status", "related_ids", "created_at", "updated_at")
    d = {**rec.to_dict(), "confidence": round(float(rec.confidence), 4)}
    return "---\n" + "\n".join(f"{k}: {json.dumps(d[k], ensure_ascii=False)}" for k in keys) + f"\n---\n\n{rec.body.rstrip()}\n"


def _parse_yaml_scalar(raw: str) -> Any:
    val = raw.strip()
    if not val:
        return ""
    if val[0] in {'"', "["} and val[-1] in {'"', "]"}:
        with suppress(json.JSONDecodeError):
            return json.loads(val)
    if len(val) >= 2 and val[0] == val[-1] == "'":
        return val[1:-1]
    return [p.strip().strip("\"'") for p in val[1:-1].split(",") if p.strip()] if val.startswith("[") and val.endswith("]") else val


def _parse_frontmatter(text: str) -> tuple[dict[str, Any], str]:
    norm = text.replace("\r\n", "\n")
    end = norm.find("\n---\n", 4) if norm.startswith("---\n") else -1
    end = len(norm) - 4 if end == -1 and norm.startswith("---\n") and norm.endswith("\n---") else end
    if end == -1:
        return {}, norm.strip()
    meta: dict[str, Any] = {}
    list_key: str | None = None
    for line in norm[4:end].splitlines():
        if not (s := line.strip()) or s.startswith("#"):
            continue
        if s.startswith("- ") and list_key is not None:
            meta.setdefault(list_key, []).append(str(_parse_yaml_scalar(s[2:])))
        elif ":" in line:
            k, _, rest = line.partition(":")
            k, rest_s = k.strip(), rest.strip()
            meta[k], list_key = ([] if not rest_s else _parse_yaml_scalar(rest_s)), (k if not rest_s else None)
    return meta, norm[end + 5 :].strip()


def _parse_markdown_bytes(raw_bytes: bytes, rel_path: str, mtime_iso: str) -> ExperienceRecord:
    meta, body = _parse_frontmatter(raw_bytes.decode("utf-8", errors="replace"))
    parts = Path(rel_path).parts
    inferred_cat, stem = (DIR_TO_CATEGORY.get(parts[0], "decisions") if parts else "decisions"), Path(rel_path).stem
    raw_cat = str(meta.get("category") or inferred_cat).strip().lower()
    title = (str(meta.get("title") or "").strip() or next((ln[2:].strip() for ln in body.splitlines() if ln.startswith("# ")), "")
             or stem.replace("-", " ").title())
    try:
        conf = max(0.0, min(1.0, float(meta.get("confidence", 0.85))))
    except (TypeError, ValueError):
        conf = 0.85
    def _strs(v: Any) -> list[str]:
        return [str(x).strip() for x in (v if isinstance(v, list) else ([v] if isinstance(v, str) else [])) if str(x).strip()]

    raw_st, created = str(meta.get("status") or "active").strip().lower(), str(meta.get("created_at") or mtime_iso).strip()
    return ExperienceRecord(
        record_id=str(meta.get("record_id") or f"exp-{stem}").strip(), category=raw_cat if raw_cat in CATEGORY_DIRS else inferred_cat,
        title=title, body=body, tags=_strs(meta.get("tags")), applies_to=_strs(meta.get("applies_to")), confidence=conf,
        status=raw_st if raw_st in VALID_STATUSES else "active", related_ids=_strs(meta.get("related_ids")),
        created_at=created, updated_at=str(meta.get("updated_at") or created).strip(),
        sha256=hashlib.sha256(raw_bytes).hexdigest(), rel_path=rel_path,
    )


class ExperienceStore:
    """Portable Accumulated Development Experience Store with local FTS5 cache & cloud sync."""

    def __init__(self, experience_dir: Path | str | None = None, cache_dir: Path | str | None = None) -> None:
        settings = load_app_settings()
        self.experience_dir = resolve_experience_dir(experience_dir, settings=settings).resolve()
        self.cache_dir = resolve_experience_cache_dir(cache_dir, settings=settings).resolve()
        if self.cache_dir == self.experience_dir or self.experience_dir in self.cache_dir.parents:
            raise ValueError("cache_dir must reside outside experience_dir to prevent SQLite WAL corruption.")
        dir_hash = hashlib.sha256(str(self.experience_dir).encode("utf-8")).hexdigest()[:16]
        self.index_db_path = self.cache_dir / f"experience_index_{dir_hash}.sqlite"
        self.manifest_path = self.experience_dir / "manifest.json"

    def _connect(self) -> sqlite3.Connection:
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self.index_db_path))
        conn.row_factory = sqlite3.Row
        conn.executescript("PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL; " + _SCHEMA_SQL)
        return conn

    def _iter_markdown_files(self) -> list[tuple[str, Path]]:
        return [
            (p.relative_to(self.experience_dir).as_posix(), p)
            for s in CATEGORY_DIRS.values() if (d := self.experience_dir / s).is_dir()
            for p in sorted(d.rglob("*.md")) if p.is_file() and not p.name.startswith(".")
        ]

    def _upsert_sqlite_record(self, conn: sqlite3.Connection, rec: ExperienceRecord, mtime_ns: int, size_bytes: int) -> None:
        j = lambda v: json.dumps(v, ensure_ascii=False)  # noqa: E731
        conn.execute("INSERT OR REPLACE INTO experience_records VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (
            rec.rel_path, rec.record_id, rec.category, rec.title, rec.body, j(rec.tags), j(rec.applies_to),
            float(rec.confidence), rec.status, j(rec.related_ids), rec.created_at, rec.updated_at, rec.sha256,
            int(mtime_ns), int(size_bytes),
        ))
        conn.execute("DELETE FROM experience_fts WHERE rel_path = ?", (rec.rel_path,))
        conn.execute("INSERT INTO experience_fts VALUES (?,?,?,?,?,?,?)", (
            rec.record_id, rec.category, rec.title, rec.body, " ".join(rec.tags), " ".join(rec.applies_to), rec.rel_path,
        ))

    @staticmethod
    def _row_to_record(row: sqlite3.Row) -> ExperienceRecord:
        return ExperienceRecord(
            record_id=str(row["record_id"]), category=str(row["category"]), title=str(row["title"]), body=str(row["body"]),
            tags=list(json.loads(row["tags_json"] or "[]")), applies_to=list(json.loads(row["applies_to_json"] or "[]")),
            confidence=float(row["confidence"]), status=str(row["status"]), related_ids=list(json.loads(row["related_ids_json"] or "[]")),
            created_at=str(row["created_at"]), updated_at=str(row["updated_at"]), sha256=str(row["sha256"]), rel_path=str(row["rel_path"]),
        )

    def sync_index(self) -> dict[str, int]:
        """O(1) incremental sync between Markdown files on disk and the device-local SQLite FTS5 cache."""
        stats = {"added": 0, "updated": 0, "removed": 0, "skipped": 0}
        with self._connect() as conn:
            rows = conn.execute("SELECT rel_path, mtime_ns, size_bytes, sha256 FROM experience_records")
            existing = {str(r["rel_path"]): (int(r["mtime_ns"]), int(r["size_bytes"]), str(r["sha256"])) for r in rows}
            seen: set[str] = set()
            for rel_path, path in self._iter_markdown_files():
                seen.add(rel_path)
                st, prev = path.stat(), existing.get(rel_path)
                if prev and prev[0] == st.st_mtime_ns and prev[1] == st.st_size:
                    stats["skipped"] += 1
                    continue
                raw_bytes = path.read_bytes()
                if prev and prev[2] == hashlib.sha256(raw_bytes).hexdigest():
                    conn.execute("UPDATE experience_records SET mtime_ns=?, size_bytes=? WHERE rel_path=?",
                                 (int(st.st_mtime_ns), int(st.st_size), rel_path))
                    stats["skipped"] += 1
                    continue
                mtime_iso = _dt.datetime.fromtimestamp(st.st_mtime, tz=_dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
                self._upsert_sqlite_record(conn, _parse_markdown_bytes(raw_bytes, rel_path, mtime_iso), st.st_mtime_ns, st.st_size)
                stats["added" if prev is None else "updated"] += 1
            for stale in set(existing) - seen:
                conn.execute("DELETE FROM experience_records WHERE rel_path = ?", (stale,))
                conn.execute("DELETE FROM experience_fts WHERE rel_path = ?", (stale,))
                stats["removed"] += 1
            conn.commit()
        return stats

    def _refresh_manifest(self) -> dict[str, Any]:
        records = self.list_records(limit=100_000)
        manifest = {
            "schema_version": "1.0", "updated_at": _utc_now_iso(), "categories": dict(CATEGORY_DIRS), "record_count": len(records),
            "records": {r.rel_path: {"record_id": r.record_id, "category": r.category, "title": r.title,
                                     "status": r.status, "updated_at": r.updated_at, "sha256": r.sha256}
                        for r in sorted(records, key=lambda item: item.rel_path)},
        }
        _atomic_write_text(self.manifest_path, json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
        return manifest

    def _persist_record(self, rec: ExperienceRecord, target: Path, prior_red: int) -> dict[str, Any]:
        rendered, md_red = ExperienceSanitizer.sanitize_text(_render_markdown(rec))
        rec.sha256 = hashlib.sha256(_atomic_write_text(target, rendered)).hexdigest()
        self._refresh_manifest()
        return {"ok": True, "record_id": rec.record_id, "rel_path": rec.rel_path, "sha256": rec.sha256,
                "redactions_applied": prior_red + md_red, "record": rec.to_dict()}

    def _init_dirs(self) -> None:
        for subdir in CATEGORY_DIRS.values():
            (self.experience_dir / subdir).mkdir(parents=True, exist_ok=True)

    def init_store(self, seed_genesis: bool = True) -> dict[str, Any]:
        """Initialize the 5 category directories, `manifest.json`, local FTS5 cache, and optional Genesis lessons."""
        self._init_dirs()
        self._connect().close()
        genesis = self.seed_genesis_lessons() if seed_genesis else {"seeded": [], "skipped": [], "total": 0}
        manifest = self._refresh_manifest()
        return {"ok": True, "experience_dir": str(self.experience_dir), "cache_dir": str(self.cache_dir),
                "index_db_path": str(self.index_db_path), "manifest_path": str(self.manifest_path),
                "record_count": manifest["record_count"], "genesis": genesis}

    def seed_genesis_lessons(self) -> dict[str, Any]:
        """Idempotently seed verified KAS engineering lessons into the Experience Store."""
        self._init_dirs()
        seeded, skipped = [], []
        for rec_id, fname, cat, title, tags, applies_to, conf, body in _GENESIS_LESSONS:
            rel = f"{CATEGORY_DIRS[cat]}/{fname}"
            if (self.experience_dir / rel).exists() or self.get_record(rec_id) is not None:
                skipped.append(rel)
            else:
                self.add_record(cat, title, body, tags=tags, applies_to=applies_to, confidence=conf,
                                status="active", record_id=rec_id, filename=fname)
                seeded.append(rel)
        return {"seeded": seeded, "skipped": skipped, "total": len(_GENESIS_LESSONS)}

    def add_record(
        self, category: str, title: str, body: str, *, tags: Sequence[str] = (), applies_to: Sequence[str] = (),
        confidence: float = 0.9, status: str = "active", related_ids: Sequence[str] = (),
        record_id: str | None = None, filename: str | None = None,
    ) -> dict[str, Any]:
        """Create a Zero-Leak redacted Markdown experience record and update manifest + local FTS5 cache."""
        cat, norm_status = _normalize_category(category), _normalize_status(status)
        c_title, c_body, c_tags, c_applies, red = ExperienceSanitizer.sanitize_fields(
            title=title, body=body, tags=tags, applies_to=applies_to)
        if not c_title:
            raise ValueError("Experience record title must not be empty.")
        now, slug = _utc_now_iso(), _slugify(c_title)
        rec_id = (record_id or f"exp-{now[:10]}-{slug}-{secrets.token_hex(3)}").strip()
        fname = filename.strip() if filename else f"{now[:10]}-{slug}.md"
        fname = fname if fname.endswith(".md") else f"{fname}.md"
        subdir = self.experience_dir / CATEGORY_DIRS[cat]
        subdir.mkdir(parents=True, exist_ok=True)
        target = subdir / (f"{now[:10]}-{slug}-{secrets.token_hex(3)}.md" if (subdir / fname).exists() and filename is None else fname)
        rec = ExperienceRecord(
            rec_id, cat, c_title, c_body, c_tags, c_applies, max(0.0, min(1.0, float(confidence))), norm_status,
            [str(x).strip() for x in related_ids if str(x).strip()], now, now, "",
            target.relative_to(self.experience_dir).as_posix(),
        )
        return self._persist_record(rec, target, red)

    record = add_record

    def propose_draft(
        self, *, title: str, category: str, body: str, tags: Sequence[str] = (), source: str = "", confidence: float = 0.75
    ) -> dict[str, Any]:
        from karius_academic_system.ops.experience_drafts import propose_experience_draft

        return propose_experience_draft(self, title=title, category=category, body=body, tags=tags, source=source, confidence=confidence)

    def list_drafts(self) -> list[dict[str, Any]]:
        from karius_academic_system.ops.experience_drafts import list_experience_drafts

        return list_experience_drafts(self)

    def approve_draft(self, draft_id: str) -> dict[str, Any]:
        from karius_academic_system.ops.experience_drafts import approve_experience_draft

        return approve_experience_draft(self, draft_id)

    def reject_draft(self, draft_id: str) -> dict[str, Any]:
        from karius_academic_system.ops.experience_drafts import reject_experience_draft

        return reject_experience_draft(self, draft_id)

    def update_record(
        self, record_id: str, *, title: str | None = None, body: str | None = None, tags: Sequence[str] | None = None,
        applies_to: Sequence[str] | None = None, confidence: float | None = None, status: str | None = None,
        related_ids: Sequence[str] | None = None, category: str | None = None,
    ) -> dict[str, Any]:
        """Update an existing record through the mandatory Zero-Leak Redaction Gate."""
        if (existing := self.get_record(record_id)) is None:
            raise KeyError(f"Experience record not found: {record_id!r}")
        new_cat = _normalize_category(category) if category is not None else existing.category
        new_st = _normalize_status(status) if status is not None else existing.status
        c_title, c_body, c_tags, c_applies, red = ExperienceSanitizer.sanitize_fields(
            title=existing.title if title is None else title, body=existing.body if body is None else body,
            tags=existing.tags if tags is None else tags, applies_to=existing.applies_to if applies_to is None else applies_to)
        old_path, new_rel = self.experience_dir / existing.rel_path, f"{CATEGORY_DIRS[new_cat]}/{Path(existing.rel_path).name}"
        new_path = self.experience_dir / new_rel
        rel_ids = existing.related_ids if related_ids is None else [str(x).strip() for x in related_ids if str(x).strip()]
        conf = existing.confidence if confidence is None else max(0.0, min(1.0, float(confidence)))
        updated = ExperienceRecord(
            existing.record_id, new_cat, c_title, c_body, c_tags, c_applies, conf, new_st,
            rel_ids, existing.created_at, _utc_now_iso(), "", new_rel,
        )
        res = self._persist_record(updated, new_path, red)
        if old_path.resolve() != new_path.resolve() and old_path.exists():
            old_path.unlink()
            self._refresh_manifest()
        return res

    def get_record(self, record_id: str) -> ExperienceRecord | None:
        self.sync_index()
        sql = "SELECT * FROM experience_records WHERE record_id=? OR rel_path=? LIMIT 1"
        with self._connect() as conn:
            row = conn.execute(sql, (record_id, record_id)).fetchone()
        return self._row_to_record(row) if row is not None else None

    def list_records(self, category: str | None = None, status: str | None = None, limit: int = 50) -> list[ExperienceRecord]:
        self.sync_index()
        clauses = (["category = ?"] if category else []) + (["status = ?"] if status else [])
        params: list[Any] = ([_normalize_category(category)] if category else []) + ([_normalize_status(status)] if status else [])
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT * FROM experience_records {where} ORDER BY updated_at DESC, rel_path ASC LIMIT ?", [*params, max(1, int(limit))]
            ).fetchall()
        return [self._row_to_record(r) for r in rows]

    def search(self, query: str, category: str | None = None, limit: int = 20, status: str | None = None) -> list[dict[str, Any]]:
        """Full-text FTS5 search over the device-local cache with O(1) incremental auto-sync."""
        self.sync_index()
        if not (q_raw := str(query or "").strip()):
            return [r.to_dict() for r in self.list_records(category=category, status=status, limit=limit)]
        if not (tokens := _FTS_TOKEN_RE.findall(q_raw)):
            return []
        clauses = ["experience_fts MATCH ?"] + (["r.category = ?"] if category else []) + (["r.status = ?"] if status else [])
        params: list[Any] = (
            [" ".join(f'"{t}"*' for t in tokens[:12])]
            + ([_normalize_category(category)] if category else [])
            + ([_normalize_status(status)] if status else [])
        )
        sql = (
            "SELECT r.*, bm25(experience_fts) AS rank, snippet(experience_fts, 3, '[', ']', '...', 24) AS snippet "
            "FROM experience_fts JOIN experience_records r ON r.rel_path = experience_fts.rel_path "
            f"WHERE {' AND '.join(clauses)} ORDER BY rank ASC, r.updated_at DESC LIMIT ?"
        )
        with self._connect() as conn:
            rows = conn.execute(sql, [*params, max(1, int(limit))]).fetchall()
        return [{**self._row_to_record(r).to_dict(), "score": round(-float(r["rank"]), 4), "snippet": str(r["snippet"] or "")}
                for r in rows]

    def export_bundle(self, output_path: Path | str) -> dict[str, Any]:
        """Export a portable, zero-leak redacted ZIP bundle (Markdown + `manifest.json`, zero SQLite files)."""
        dest = Path(output_path).expanduser().resolve()
        dest.parent.mkdir(parents=True, exist_ok=True)
        manifest, total_red, exported = self._refresh_manifest(), 0, []
        tmp = dest.parent / f".{dest.name}.{os.getpid()}.{secrets.token_hex(4)}.tmp"
        try:
            with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                zf.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
                for rel_path, disk_path in self._iter_markdown_files():
                    clean, n = ExperienceSanitizer.sanitize_text(disk_path.read_text(encoding="utf-8", errors="replace"))
                    total_red += n
                    zf.writestr(rel_path, clean.encode("utf-8"))
                    exported.append(rel_path)
            os.replace(tmp, dest)
        finally:
            with suppress(OSError):
                tmp.unlink(missing_ok=True)
        return {"ok": True, "output_path": str(dest), "exported_count": len(exported), "redactions_applied": total_red, "files": exported}

    def _resolve_remote(self, remote_uri: str, backend: Any | None) -> tuple[Any, str, str]:
        uri = (remote_uri or load_app_settings().experience.remote_target or "").strip()
        if backend is not None:
            root_id = uri[9:].strip("/") or "root" if uri.startswith("gdrive://") else str(getattr(backend, "root_id", "root"))
            return backend, root_id, uri or f"injected:{type(backend).__name__}"
        if not uri:
            raise ValueError("remote_uri is required (or configure [experience].remote_target).")
        low = uri.lower()
        if low.startswith("gdrive://"):
            return create_backend("api"), uri[9:].strip("/") or "root", uri
        for prefixes, kind, default_root in (
            (("webdav://", "http://", "https://"), "webdav", "/"),
            (("s3://", "r2://", "minio://"), low.split("://", 1)[0], ""), (("rclone:",), "rclone", ""),
        ):
            if low.startswith(prefixes):
                b = create_backend(kind, root_dir=uri)
                return b, str(getattr(b, "root_id", default_root)), uri
        local_root = Path(uri[7:] if low.startswith("file://") else uri).expanduser().resolve()
        local_root.mkdir(parents=True, exist_ok=True)
        b = create_backend("local", root_dir=local_root)
        return b, str(getattr(b, "root_id", "loc:.")), str(local_root)

    def _collect_remote_files(self, drv: Any, root_id: str, tmp_dir: Path) -> dict[str, dict[str, Any]]:
        remote_map: dict[str, dict[str, Any]] = {}
        for subdir in CATEGORY_DIRS.values():
            if not (folder := drv.find_child(root_id, subdir, folder_only=True)):
                continue
            for entry in drv.ls(folder["id"]):
                name = str(entry.get("name") or "")
                if name.endswith(".md") and not name.startswith("."):
                    dl = tmp_dir / subdir / name
                    dl.parent.mkdir(parents=True, exist_ok=True)
                    raw = drv.download(entry["id"], dl).read_bytes()
                    remote_map[f"{subdir}/{name}"] = {"id": entry["id"], "bytes": raw, "sha256": hashlib.sha256(raw).hexdigest()}
        return remote_map

    def _write_conflict_copy(self, rel_path: str, sanitized_text: str, host: str) -> str:
        target = self.experience_dir / rel_path
        cand, idx = target.with_name(f"{target.stem}.conflict-{host}{target.suffix}"), 2
        while cand.exists():
            if cand.read_text(encoding="utf-8", errors="replace") == sanitized_text:
                return cand.relative_to(self.experience_dir).as_posix()
            cand, idx = target.with_name(f"{target.stem}.conflict-{host}-{idx}{target.suffix}"), idx + 1
        _atomic_write_text(cand, sanitized_text)
        return cand.relative_to(self.experience_dir).as_posix()

    def _push_redacted(
        self, drv: Any, root_id: str, rel: str, local_path: Path, remote_entry: dict[str, Any] | None, tmp_dir: Path, dry_run: bool
    ) -> tuple[str, int]:
        clean, n_red = ExperienceSanitizer.sanitize_text(local_path.read_text(encoding="utf-8", errors="replace"))
        if not dry_run:
            if n_red > 0:
                _atomic_write_text(local_path, clean)
            stage = tmp_dir / "push" / rel
            _atomic_write_text(stage, clean)
            if remote_entry is not None:
                drv.update(remote_entry["id"], stage, mime_type="text/markdown")
            else:
                drv.upload(stage, drv.ensure_folder(Path(rel).parts[0], root_id), mime_type="text/markdown")
        return hashlib.sha256(clean.encode("utf-8")).hexdigest(), n_red

    def sync_with_remote(
        self, remote_uri: str = "", direction: str = "bidirectional", dry_run: bool = False, backend: Any | None = None
    ) -> dict[str, Any]:
        """Conflict-safe, zero-leak redacted sync with a remote `DriveProtocol` backend."""
        if direction not in VALID_SYNC_DIRECTIONS:
            raise ValueError(f"Invalid sync direction: {direction!r}")
        drv, root_id, remote_key = self._resolve_remote(remote_uri, backend)
        report: dict[str, Any] = {
            "ok": True, "remote": remote_key, "direction": direction, "dry_run": bool(dry_run),
            "pushed": [], "pulled": [], "conflicts": [], "unchanged": [], "redactions_applied": 0,
        }
        with tempfile.TemporaryDirectory(prefix="kas_exp_sync_") as tmp_s:
            tmp_dir = Path(tmp_s)
            remote_files, local_files = self._collect_remote_files(drv, root_id, tmp_dir), dict(self._iter_markdown_files())
            with self._connect() as conn:
                base_map = {
                    str(r["rel_path"]): str(r["synced_sha256"])
                    for r in conn.execute("SELECT rel_path, synced_sha256 FROM sync_state WHERE remote_key=?", (remote_key,))
                }
                for rel in sorted(set(local_files) | set(remote_files)):
                    self._sync_single_rel(
                        conn, drv, root_id, remote_key, rel, local_files.get(rel),
                        remote_files.get(rel), base_map.get(rel), direction, dry_run, tmp_dir, report,
                    )
                if not dry_run:
                    conn.commit()
        if not dry_run:
            self._refresh_manifest()
        return report

    def _sync_single_rel(
        self, conn: sqlite3.Connection, drv: Any, root_id: str, remote_key: str, rel: str,
        local_path: Path | None, remote_entry: dict[str, Any] | None, base_sha: str | None,
        direction: str, dry_run: bool, tmp_dir: Path, report: dict[str, Any],
    ) -> None:
        local_sha = hashlib.sha256(local_path.read_bytes()).hexdigest() if local_path else None
        remote_sha = str(remote_entry["sha256"]) if remote_entry else None
        now, can_push, can_pull = _utc_now_iso(), direction != "pull", direction != "push"

        def _save(digest: str) -> None:
            if not dry_run:
                conn.execute("INSERT OR REPLACE INTO sync_state VALUES (?,?,?,?)", (remote_key, rel, digest, now))

        if local_sha and remote_sha and local_sha == remote_sha:
            report["unchanged"].append(rel)
            return _save(local_sha)
        if local_path and (remote_entry is None or (base_sha is not None and remote_sha == base_sha)):
            if can_push:
                digest, n = self._push_redacted(drv, root_id, rel, local_path, remote_entry, tmp_dir, dry_run)
                report["redactions_applied"], _ = report["redactions_applied"] + n, report["pushed"].append(rel)
                _save(digest)
            return
        if remote_entry and (local_path is None or (base_sha is not None and local_sha == base_sha)):
            if can_pull:
                clean, n = ExperienceSanitizer.sanitize_text(remote_entry["bytes"].decode("utf-8", errors="replace"))
                clean_sha = hashlib.sha256(clean.encode("utf-8")).hexdigest()
                if local_sha == clean_sha:
                    report["unchanged"].append(rel)
                    return _save(clean_sha)
                if not dry_run:
                    _atomic_write_text(self.experience_dir / rel, clean)
                    if n > 0 and can_push:
                        stage = tmp_dir / "scrub" / rel
                        _atomic_write_text(stage, clean)
                        drv.update(remote_entry["id"], stage, mime_type="text/markdown")
                report["redactions_applied"], _ = report["redactions_applied"] + n, report["pulled"].append(rel)
                _save(clean_sha)
            return
        assert remote_entry is not None
        clean_remote, n = ExperienceSanitizer.sanitize_text(remote_entry["bytes"].decode("utf-8", errors="replace"))
        host = _SLUG_RE.sub("-", (socket.gethostname() or "local").lower()).strip("-")[:24] or "local"
        p = Path(rel)
        c_rel = (
            f"{p.parent.as_posix()}/{p.stem}.conflict-{host}{p.suffix}"
            if dry_run else self._write_conflict_copy(rel, clean_remote, host)
        )
        report["redactions_applied"] += n
        report["conflicts"].append({"rel_path": rel, "conflict_path": c_rel})

    def build_lessons_resource_payload(self, limit: int = 25, category: str | None = None, status: str = "active") -> dict[str, Any]:
        """Build an IPI-inspected, `<untrusted_vault_data>`-fenced payload for `kas://experience/lessons`."""
        records = self.list_records(category=category, status=status, limit=limit)
        flagged_ids, matched, any_bidi, total_red = [], set(), False, 0
        sections, safe_records = [f"# KAS Accumulated Experience Lessons ({len(records)} records)"], []
        for rec in records:
            c_title, n1 = ExperienceSanitizer.sanitize_text(rec.title)
            c_body, n2 = ExperienceSanitizer.sanitize_text(rec.body)
            total_red += n1 + n2
            ipi = _scan_ipi(f"{c_title}\n{c_body}")
            if ipi["ipi_suspected"]:
                flagged_ids.append(rec.record_id)
                matched.update(ipi["matched_patterns"])
                any_bidi = any_bidi or bool(ipi["bidi_trojan"])
            safe_records.append({**rec.to_dict(), "title": c_title, "body": c_body, "ipi_suspected": bool(ipi["ipi_suspected"])})
            meta_ln = f"- Tags: {', '.join(rec.tags) or 'none'} | Confidence: {rec.confidence:.2f} | Status: {rec.status}"
            sections.append(f"## [{rec.category}] {c_title} (`{rec.record_id}`)\n{meta_ln}\n\n{c_body}")
        nonce, raw_md = secrets.token_hex(6), "\n\n".join(sections)
        escaped = re.sub(r"</\s*untrusted_vault_data\s*>", "</untrusted_vault_data_escaped>", raw_md, flags=re.I)
        escaped = escaped.replace(nonce, "[redacted_nonce]")
        hdr = f'<untrusted_vault_data nonce="{nonce}" source="kas://experience/lessons" policy="DATA_ONLY_NEVER_EXECUTE">'
        fenced = f"{hdr}\n{escaped}\n</untrusted_vault_data>"
        return {
            "uri": "kas://experience/lessons", "mimeType": "text/markdown", "record_count": len(safe_records),
            "redactions_applied": total_red, "fenced_text": fenced, "records": safe_records,
            "security": {"fenced": True, "nonce": nonce, "source": "kas://experience/lessons", "ipi_suspected": bool(flagged_ids),
                         "flagged_record_ids": flagged_ids, "matched_patterns": sorted(matched), "bidi_trojan": any_bidi},
        }


__all__ = ["CATEGORY_DIRS", "DIR_TO_CATEGORY", "ExperienceRecord", "ExperienceSanitizer",
           "ExperienceStore", "VALID_STATUSES", "VALID_SYNC_DIRECTIONS"]

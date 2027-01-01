"""Accumulated Development Experience Store (`ops/experience_store.py`, ADR-006)."""

from __future__ import annotations

import datetime as _dt
import hashlib
import json
import os
import secrets
import socket
import sqlite3
import tempfile
import unicodedata
import zipfile
from collections.abc import Sequence
from contextlib import suppress
from pathlib import Path
from typing import Any

from karius_academic_system.core.drive_factory import create_backend
from karius_academic_system.core.settings import load_app_settings, resolve_experience_cache_dir, resolve_experience_dir
from karius_academic_system.ops._experience_helpers import (
    _CONTEXT_INSTRUCTIONS_PREFIX,
    _CONTEXT_POLICY,
    _CONTEXT_SCHEMA,
    _FTS_TOKEN_RE,
    _GENESIS_LESSONS,
    _SCHEMA_SQL,
    _SLUG_RE,
    CATEGORY_DIRS,
    DIR_TO_CATEGORY,
    VALID_STATUSES,
    VALID_SYNC_DIRECTIONS,
    ExperienceRecord,
    ExperienceSanitizer,
    _atomic_write_text,
    _build_fenced_lessons_payload,
    _ClosingConnection,
    _normalize_category,
    _normalize_status,
    _parse_frontmatter,
    _parse_markdown_bytes,
    _render_markdown,
    _scan_ipi,
    _slugify,
    _utc_now_iso,
)

_EXPERIENCE_REEXPORTS = (_parse_frontmatter, _scan_ipi)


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
        conn = sqlite3.connect(str(self.index_db_path), factory=_ClosingConnection)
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

    def quarantine_lesson(self, lesson_id: str, reason: str, *, matched_patterns: Sequence[str] = ()) -> dict[str, Any]:
        """Quarantine a lesson ID so it is permanently excluded from active experience context."""
        if not (lid := str(lesson_id or "").strip()):
            raise ValueError("lesson_id must not be empty.")
        clean_reason, patterns = str(reason or "quarantined").strip(), [str(p) for p in matched_patterns if str(p).strip()]
        existing, now = self.get_record(lid), _utc_now_iso()
        rel_path = existing.rel_path if existing is not None else ""
        with self._connect() as conn:
            conn.execute("INSERT OR REPLACE INTO experience_quarantine VALUES (?,?,?,?,?)",
                         (lid, rel_path, clean_reason, json.dumps(patterns, ensure_ascii=False), now))
            conn.commit()
        if existing is not None:
            self.update_record(existing.record_id, status="superseded", tags=list(dict.fromkeys([*existing.tags, "quarantined"])))
        return {"ok": True, "record_id": lid, "rel_path": rel_path, "status": "quarantined", "quarantined": True,
                "reason": clean_reason, "matched_patterns": patterns, "quarantined_at": now}

    def _load_quarantine_sets(self) -> tuple[set[str], set[str]]:
        with self._connect() as conn:
            rows = conn.execute("SELECT record_id, rel_path FROM experience_quarantine").fetchall()
        return {str(r["record_id"]) for r in rows if r["record_id"]}, {str(r["rel_path"]) for r in rows if r["rel_path"]}

    def record_lesson(
        self, category: str, title: str, body: str, *, tags: Sequence[str] = (), applies_to: Sequence[str] = (),
        confidence: float = 0.9, status: str = "active", related_ids: Sequence[str] = (),
        record_id: str | None = None, filename: str | None = None,
    ) -> dict[str, Any]:
        """Record a lesson with mandatory OWASP ASI06 poisoning guard (auto-quarantining any IPI payload)."""
        from karius_academic_system.ops.merkle_sync import scan_sync_payload_safety

        safety = scan_sync_payload_safety("\n".join([str(title or ""), str(body or ""), " ".join(str(t) for t in tags)]))
        if safety.is_poisoned:
            now, slug = _utc_now_iso(), _slugify(str(title or "poisoned"))
            rec_id = (record_id or f"exp-{now[:10]}-{slug}-{secrets.token_hex(3)}").strip()
            reason = f"OWASP ASI06 blocked: {', '.join(safety.matched_patterns) or 'poisoned_payload'}"
            self.quarantine_lesson(rec_id, reason, matched_patterns=safety.matched_patterns)
            return {"ok": False, "blocked": True, "quarantined": True, "is_poisoned": True, "record_id": rec_id,
                    "status": "quarantined", "reason": reason, "matched_patterns": list(safety.matched_patterns),
                    "bidi_trojan": safety.bidi_trojan, "redactions_applied": safety.redaction_count}
        return self.add_record(category, title, body, tags=tags, applies_to=applies_to, confidence=confidence,
                               status=status, related_ids=related_ids, record_id=record_id, filename=filename)

    def _collect_context_candidates(self, topic_nfc: str, limit: int, include_quarantined: bool) -> list[dict[str, Any]]:
        pool_lim, st_filter = max(limit * 5, 30), (None if include_quarantined else "active")
        if not topic_nfc:
            return [r.to_dict() for r in self.list_records(status=st_filter, limit=pool_lim)]
        hits = self.search(topic_nfc, limit=pool_lim, status=st_filter)
        seen_ids = {str(h.get("record_id") or "") for h in hits}
        q_toks = {t.lower() for t in _FTS_TOKEN_RE.findall(topic_nfc) if len(t) >= 2}
        if q_toks and len(hits) < limit:
            scored_fb: list[tuple[int, float, dict[str, Any]]] = []
            for rec in self.list_records(status=st_filter, limit=200):
                if rec.record_id in seen_ids:
                    continue
                hay = unicodedata.normalize("NFC", f"{rec.title} {rec.body} {' '.join(rec.tags)}").lower()
                if (overlap := sum(1 for tok in q_toks if tok in hay)) > 0:
                    scored_fb.append((overlap, rec.confidence, rec.to_dict()))
            scored_fb.sort(key=lambda x: (-x[0], -x[1], str(x[2].get("record_id") or "")))
            hits.extend(item for _, _, item in scored_fb[: max(0, pool_lim - len(hits))])
        return hits

    def query_experience_context(self, topic: str, *, limit: int = 5, include_quarantined: bool = False) -> dict[str, Any]:
        """Return Prompt-Cache prefix-stable, OWASP ASI06-filtered experience context for `topic`."""
        from karius_academic_system.ops.merkle_sync import scan_sync_payload_safety

        topic_nfc, lim = unicodedata.normalize("NFC", str(topic or "")).strip(), max(1, min(20, int(limit or 5)))
        self.sync_index()
        q_ids, q_paths = self._load_quarantine_sets()
        selected, quarantined_blocked = [], 0
        for cand in self._collect_context_candidates(topic_nfc, lim, include_quarantined):
            rid, rel = str(cand.get("record_id") or ""), str(cand.get("rel_path") or "")
            tags = [str(t).lower() for t in (cand.get("tags") or [])]
            is_q = rid in q_ids or rel in q_paths or str(cand.get("status") or "").lower() == "quarantined" or "quarantined" in tags
            c_title, _ = ExperienceSanitizer.sanitize_text(str(cand.get("title") or ""))
            c_body, _ = ExperienceSanitizer.sanitize_text(str(cand.get("body") or ""))
            if is_q or scan_sync_payload_safety(f"{c_title}\n{c_body}", node_path=rel).is_poisoned:
                quarantined_blocked += 1
                if not include_quarantined:
                    continue
            selected.append({"category": str(cand.get("category") or "decisions"),
                             "confidence": round(float(cand.get("confidence") or 0.0), 4),
                             "id": rid, "lesson": c_body, "title": c_title})
            if len(selected) >= lim:
                break
        selected.sort(key=lambda item: (str(item["id"]), str(item["title"])))
        cache_header = {"instructions_prefix": _CONTEXT_INSTRUCTIONS_PREFIX, "policy": _CONTEXT_POLICY, "schema": _CONTEXT_SCHEMA}
        return {
            "cache_header": cache_header, "schema": _CONTEXT_SCHEMA, "policy": _CONTEXT_POLICY,
            "instructions_prefix": _CONTEXT_INSTRUCTIONS_PREFIX, "topic": topic_nfc,
            "lessons": selected, "record_count": len(selected), "quarantined_blocked": quarantined_blocked,
        }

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

    def _resolve_remote(self, remote_uri: str, backend: Any | None, *, dry_run: bool = False) -> tuple[Any, str, str]:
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
        if not dry_run:
            local_root.mkdir(parents=True, exist_ok=True)
        elif not local_root.is_dir():
            return None, "loc:.", str(local_root)
        b = create_backend("local", root_dir=local_root)
        return b, str(getattr(b, "root_id", "loc:.")), str(local_root)

    def _collect_remote_files(self, drv: Any, root_id: str, tmp_dir: Path) -> dict[str, dict[str, Any]]:
        if drv is None:
            return {}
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

    def _load_merkle_quarantined_paths(self, conn: sqlite3.Connection) -> set[str]:
        q_paths = {str(r["rel_path"]) for r in conn.execute("SELECT rel_path FROM experience_quarantine").fetchall() if r["rel_path"]}
        with suppress(sqlite3.Error):
            has_tbl = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='merkle_nodes'").fetchone()
            if has_tbl:
                rows = conn.execute("SELECT node_path FROM merkle_nodes WHERE scope='experience' AND is_poisoned_flag=1").fetchall()
                q_paths.update(str(r[0]) for r in rows if r[0])
        return q_paths

    def _screen_pulled_remote(
        self, conn: sqlite3.Connection, rel: str, remote_entry: dict[str, Any], q_paths: set[str], dry_run: bool, report: dict[str, Any]
    ) -> tuple[bool, str, int]:
        from karius_academic_system.ops.merkle_sync import scan_sync_payload_safety

        raw_text = remote_entry["bytes"].decode("utf-8", errors="replace")
        safety = scan_sync_payload_safety(raw_text, node_path=rel)
        if rel in q_paths or safety.is_poisoned or b"\x00" in remote_entry["bytes"]:
            pats = list(safety.matched_patterns) or (["merkle_quarantined"] if rel in q_paths else ["poisoned_remote_payload"])
            report.setdefault("quarantined", []).append({"rel_path": rel, "matched_patterns": pats})
            if not dry_run:
                conn.execute("INSERT OR REPLACE INTO experience_quarantine VALUES (?,?,?,?,?)", (
                    f"remote:{rel}", rel, f"OWASP ASI06 blocked on pull: {', '.join(pats)}", json.dumps(pats, ensure_ascii=False), _utc_now_iso(),
                ))
            return False, "", safety.redaction_count
        clean, n = ExperienceSanitizer.sanitize_text(raw_text)
        return True, clean, n

    def sync_with_remote(
        self, remote_uri: str = "", direction: str = "bidirectional", dry_run: bool = False, backend: Any | None = None
    ) -> dict[str, Any]:
        """Conflict-safe, zero-leak redacted sync with a remote `DriveProtocol` backend."""
        if direction not in VALID_SYNC_DIRECTIONS:
            raise ValueError(f"Invalid sync direction: {direction!r}")
        drv, root_id, remote_key = self._resolve_remote(remote_uri, backend, dry_run=bool(dry_run))
        report: dict[str, Any] = {
            "ok": True, "remote": remote_key, "direction": direction, "dry_run": bool(dry_run),
            "pushed": [], "pulled": [], "conflicts": [], "unchanged": [], "quarantined": [], "redactions_applied": 0,
        }
        with tempfile.TemporaryDirectory(prefix="kas_exp_sync_") as tmp_s:
            tmp_dir = Path(tmp_s)
            remote_files, local_files = self._collect_remote_files(drv, root_id, tmp_dir), dict(self._iter_markdown_files())
            with self._connect() as conn:
                q_paths = self._load_merkle_quarantined_paths(conn)
                base_map = {str(r["rel_path"]): str(r["synced_sha256"]) for r in conn.execute("SELECT rel_path, synced_sha256 FROM sync_state WHERE remote_key=?", (remote_key,))}
                for rel in sorted(set(local_files) | set(remote_files)):
                    self._sync_single_rel(conn, drv, root_id, remote_key, rel, local_files.get(rel), remote_files.get(rel), base_map.get(rel), direction, dry_run, tmp_dir, report, q_paths)
                if not dry_run:
                    conn.commit()
        if not dry_run:
            self._refresh_manifest()
        return report

    def _apply_pull(
        self, conn: sqlite3.Connection, drv: Any, remote_key: str, rel: str, local_sha: str | None,
        remote_entry: dict[str, Any], can_push: bool, dry_run: bool, tmp_dir: Path,
        report: dict[str, Any], eff_q: set[str], now: str,
    ) -> None:
        safe_ok, clean, n = self._screen_pulled_remote(conn, rel, remote_entry, eff_q, dry_run, report)
        if not safe_ok:
            return
        clean_sha = hashlib.sha256(clean.encode("utf-8")).hexdigest()
        if local_sha == clean_sha:
            report["unchanged"].append(rel)
        else:
            if not dry_run:
                _atomic_write_text(self.experience_dir / rel, clean)
                if n > 0 and can_push:
                    stage = tmp_dir / "scrub" / rel
                    _atomic_write_text(stage, clean)
                    drv.update(remote_entry["id"], stage, mime_type="text/markdown")
            report["redactions_applied"], _ = report["redactions_applied"] + n, report["pulled"].append(rel)
        if not dry_run:
            conn.execute("INSERT OR REPLACE INTO sync_state VALUES (?,?,?,?)", (remote_key, rel, clean_sha, now))

    def _sync_single_rel(
        self, conn: sqlite3.Connection, drv: Any, root_id: str, remote_key: str, rel: str,
        local_path: Path | None, remote_entry: dict[str, Any] | None, base_sha: str | None,
        direction: str, dry_run: bool, tmp_dir: Path, report: dict[str, Any], q_paths: set[str] | None = None,
    ) -> None:
        local_sha = hashlib.sha256(local_path.read_bytes()).hexdigest() if local_path else None
        remote_sha = str(remote_entry["sha256"]) if remote_entry else None
        now, can_push, can_pull = _utc_now_iso(), direction != "pull", direction != "push"
        eff_q = q_paths if q_paths is not None else set()

        if local_sha and remote_sha and local_sha == remote_sha:
            report["unchanged"].append(rel)
            if not dry_run:
                conn.execute("INSERT OR REPLACE INTO sync_state VALUES (?,?,?,?)", (remote_key, rel, local_sha, now))
            return
        if local_path and (remote_entry is None or (base_sha is not None and remote_sha == base_sha)):
            if can_push:
                digest, n = self._push_redacted(drv, root_id, rel, local_path, remote_entry, tmp_dir, dry_run)
                report["redactions_applied"], _ = report["redactions_applied"] + n, report["pushed"].append(rel)
                if not dry_run:
                    conn.execute("INSERT OR REPLACE INTO sync_state VALUES (?,?,?,?)", (remote_key, rel, digest, now))
            return
        if remote_entry and (local_path is None or (base_sha is not None and local_sha == base_sha)):
            if can_pull:
                self._apply_pull(conn, drv, remote_key, rel, local_sha, remote_entry, can_push, dry_run, tmp_dir, report, eff_q, now)
            return
        assert remote_entry is not None
        safe_ok, clean_remote, n = self._screen_pulled_remote(conn, rel, remote_entry, eff_q, dry_run, report)
        if not safe_ok:
            return
        host = _SLUG_RE.sub("-", (socket.gethostname() or "local").lower()).strip("-")[:24] or "local"
        p = Path(rel)
        c_rel = f"{p.parent.as_posix()}/{p.stem}.conflict-{host}{p.suffix}" if dry_run else self._write_conflict_copy(rel, clean_remote, host)
        report["redactions_applied"] += n
        report["conflicts"].append({"rel_path": rel, "conflict_path": c_rel})

    def build_lessons_resource_payload(self, limit: int = 25, category: str | None = None, status: str = "active") -> dict[str, Any]:
        """Build an IPI-inspected, `<untrusted_vault_data>`-fenced payload for `kas://experience/lessons`."""
        return _build_fenced_lessons_payload(self.list_records(category=category, status=status, limit=limit))


def get_experience_context(
    topic: str,
    limit: int = 5,
    store: ExperienceStore | None = None,
    *,
    include_quarantined: bool = False,
) -> dict[str, Any]:
    """Convenience wrapper returning Prompt-Cache prefix-stable experience context."""
    active_store = store if store is not None else ExperienceStore()
    return active_store.query_experience_context(topic, limit=limit, include_quarantined=include_quarantined)


__all__ = ["CATEGORY_DIRS", "DIR_TO_CATEGORY", "ExperienceRecord", "ExperienceSanitizer",
           "ExperienceStore", "VALID_STATUSES", "VALID_SYNC_DIRECTIONS", "get_experience_context"]

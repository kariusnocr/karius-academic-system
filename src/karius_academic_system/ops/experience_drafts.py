"""Draft workflow for Accumulated Development Experience Store (`ops/experience_drafts.py`, L4)."""

from __future__ import annotations

import hashlib
import json
import re
import secrets
from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

from karius_academic_system.foundation.multilingual import detect_multilingual_ipi
from karius_academic_system.ops.experience_store import (
    CATEGORY_DIRS,
    ExperienceSanitizer,
    _atomic_write_text,
    _normalize_category,
    _parse_frontmatter,
    _scan_ipi,
    _slugify,
    _utc_now_iso,
)

if TYPE_CHECKING:
    from karius_academic_system.ops.experience_store import ExperienceStore

DRAFTS_DIR_NAME = "_drafts"
_SAFE_DRAFT_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")


def _drafts_dir(store: ExperienceStore) -> Path:
    return store.experience_dir / DRAFTS_DIR_NAME


def _validate_draft_id(draft_id: str) -> str:
    did = str(draft_id or "").strip()
    if did.endswith(".md"):
        did = did[:-3]
    if not did or ".." in did or not _SAFE_DRAFT_ID_RE.match(did):
        raise ValueError(f"Invalid experience draft_id: {draft_id!r}")
    return did


def _resolve_draft_path(store: ExperienceStore, draft_id: str) -> tuple[str, Path]:
    did = _validate_draft_id(draft_id)
    drafts_root = _drafts_dir(store).resolve()
    target = (drafts_root / f"{did}.md").resolve()
    try:
        target.relative_to(drafts_root)
    except ValueError as exc:
        raise ValueError(f"Experience draft_id escapes _drafts directory: {draft_id!r}") from exc
    return did, target


def _scan_draft_ipi(raw_text: str) -> dict[str, Any]:
    base = _scan_ipi(raw_text)
    matched: list[str] = list(base["matched_patterns"])
    bidi = bool(base["bidi_trojan"])
    multi = detect_multilingual_ipi(raw_text)
    if multi.get("bidi_trojan"):
        bidi = True
        if "bidi_trojan_control" not in matched:
            matched.append("bidi_trojan_control")
    for hit in multi.get("hits") or []:
        if isinstance(hit, dict):
            lang = str(hit.get("lang") or "").strip()
            pat = str(hit.get("pattern") or "").strip()
            tag = f"multilingual:{lang}:{pat}" if (lang and pat) else (pat or "multilingual_ipi")
            if tag not in matched:
                matched.append(tag)
    return {"ipi_suspected": bool(matched), "matched_patterns": matched, "bidi_trojan": bidi}


def _render_draft_markdown(meta: dict[str, Any], body: str) -> str:
    keys = ("draft_id", "category", "title", "tags", "source", "confidence", "status", "created_at")
    header = "\n".join(f"{k}: {json.dumps(meta[k], ensure_ascii=False)}" for k in keys)
    return f"---\n{header}\n---\n\n{body.rstrip()}\n"


def _parse_draft_file(path: Path, exp_dir: Path) -> dict[str, Any]:
    raw_bytes = path.read_bytes()
    meta, body = _parse_frontmatter(raw_bytes.decode("utf-8", errors="replace"))
    raw_cat = str(meta.get("category") or "decisions").strip().lower()
    raw_tags = meta.get("tags")
    tags = [str(t).strip() for t in (raw_tags if isinstance(raw_tags, list) else []) if str(t).strip()]
    try:
        conf = max(0.0, min(1.0, float(meta.get("confidence", 0.75))))
    except (TypeError, ValueError):
        conf = 0.75
    return {
        "draft_id": str(meta.get("draft_id") or path.stem).strip(),
        "category": raw_cat if raw_cat in CATEGORY_DIRS else "decisions",
        "title": str(meta.get("title") or path.stem).strip(),
        "body": body,
        "tags": tags,
        "source": str(meta.get("source") or "").strip(),
        "confidence": round(conf, 4),
        "status": str(meta.get("status") or "draft").strip().lower() or "draft",
        "created_at": str(meta.get("created_at") or "").strip(),
        "rel_path": path.relative_to(exp_dir).as_posix(),
        "sha256": hashlib.sha256(raw_bytes).hexdigest(),
    }


def propose_experience_draft(
    store: ExperienceStore,
    *,
    title: str,
    category: str,
    body: str,
    tags: Sequence[str] = (),
    source: str = "",
    confidence: float = 0.75,
) -> dict[str, Any]:
    """Sanitize, IPI-screen, and persist a candidate experience lesson under `_drafts/<draft_id>.md`."""
    cat = _normalize_category(category)
    raw_ipi = _scan_draft_ipi(f"{title}\n{body}\n{source}\n{' '.join(str(t) for t in tags)}")
    if raw_ipi["ipi_suspected"]:
        raise ValueError(f"IPI-poisoned experience draft blocked: {', '.join(raw_ipi['matched_patterns'])}")

    c_title, c_body, c_tags, _, red_fields = ExperienceSanitizer.sanitize_fields(title=title, body=body, tags=tags, applies_to=())
    c_source, red_src = ExperienceSanitizer.sanitize_text(str(source or "").strip())
    if not c_title or not c_body:
        raise ValueError("Experience draft title and body must not be empty.")

    clean_ipi = _scan_draft_ipi(f"{c_title}\n{c_body}\n{c_source}")
    if clean_ipi["ipi_suspected"]:
        raise ValueError(f"IPI-poisoned experience draft blocked: {', '.join(clean_ipi['matched_patterns'])}")

    now, conf = _utc_now_iso(), round(max(0.0, min(1.0, float(confidence))), 4)
    draft_id, target = _resolve_draft_path(store, f"draft-{now[:10]}-{_slugify(c_title, 40)}-{secrets.token_hex(3)}")
    meta: dict[str, Any] = {
        "draft_id": draft_id, "category": cat, "title": c_title, "tags": c_tags,
        "source": c_source, "confidence": conf, "status": "draft", "created_at": now,
    }
    rendered, red_md = ExperienceSanitizer.sanitize_text(_render_draft_markdown(meta, c_body))
    sha256 = hashlib.sha256(_atomic_write_text(target, rendered)).hexdigest()
    return {
        "ok": True, **meta, "rel_path": target.relative_to(store.experience_dir).as_posix(),
        "path": str(target), "sha256": sha256, "redactions_applied": red_fields + red_src + red_md,
    }


def list_experience_drafts(store: ExperienceStore) -> list[dict[str, Any]]:
    """List pending experience drafts stored under `<experience_dir>/_drafts/`."""
    ddir = _drafts_dir(store)
    if not ddir.is_dir():
        return []
    drafts = [
        _parse_draft_file(p, store.experience_dir)
        for p in sorted(ddir.glob("*.md"))
        if p.is_file() and not p.name.startswith(".")
    ]
    return sorted(drafts, key=lambda d: (d["created_at"], d["draft_id"]), reverse=True)


def approve_experience_draft(store: ExperienceStore, draft_id: str) -> dict[str, Any]:
    """Promote a pending draft into its active category via `store.record(...)` and remove the draft atomically."""
    did, target = _resolve_draft_path(store, draft_id)
    if not target.is_file():
        raise KeyError(f"Experience draft not found: {did!r}")
    draft = _parse_draft_file(target, store.experience_dir)
    ipi = _scan_draft_ipi(f"{draft['title']}\n{draft['body']}\n{draft['source']}")
    if ipi["ipi_suspected"]:
        raise ValueError(f"IPI-poisoned experience draft blocked on approval: {', '.join(ipi['matched_patterns'])}")
    promoted = store.record(
        draft["category"],
        draft["title"],
        draft["body"],
        tags=draft["tags"],
        confidence=float(draft["confidence"]),
        status="active",
    )
    target.unlink()
    return {
        "ok": True,
        "action": "approved",
        "draft_id": did,
        "record_id": promoted["record_id"],
        "rel_path": promoted["rel_path"],
        "redactions_applied": promoted["redactions_applied"],
        "record": promoted["record"],
    }


def reject_experience_draft(store: ExperienceStore, draft_id: str) -> dict[str, Any]:
    """Reject and permanently delete a pending experience draft from `_drafts/`."""
    did, target = _resolve_draft_path(store, draft_id)
    if not target.is_file():
        raise KeyError(f"Experience draft not found: {did!r}")
    rel_path = target.relative_to(store.experience_dir).as_posix()
    target.unlink()
    return {"ok": True, "action": "rejected", "draft_id": did, "removed_path": rel_path}


__all__ = [
    "DRAFTS_DIR_NAME",
    "approve_experience_draft",
    "list_experience_drafts",
    "propose_experience_draft",
    "reject_experience_draft",
]

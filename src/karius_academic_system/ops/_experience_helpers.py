"""Sanitization, Markdown frontmatter & IPI helpers for `ops/experience_store.py` (L4)."""

from __future__ import annotations

import datetime as _dt
import hashlib
import json
import os
import re
import secrets
import unicodedata
from collections.abc import Sequence
from contextlib import suppress
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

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


__all__ = [
    "CATEGORY_DIRS",
    "DIR_TO_CATEGORY",
    "VALID_STATUSES",
    "VALID_SYNC_DIRECTIONS",
    "ExperienceRecord",
    "ExperienceSanitizer",
    "_BIDI_RE",
    "_FTS_TOKEN_RE",
    "_GENESIS_LESSONS",
    "_INVISIBLE_RE",
    "_IPI_PATTERNS",
    "_SLUG_RE",
    "_atomic_write_text",
    "_normalize_category",
    "_normalize_status",
    "_parse_frontmatter",
    "_parse_markdown_bytes",
    "_parse_yaml_scalar",
    "_render_markdown",
    "_scan_ipi",
    "_slugify",
    "_utc_now_iso",
]

"""Hybrid Logical Clock (HLC), SHA-256 Merkle-DAG Sync & OWASP ASI06 Quarantine (`ops/merkle_sync.py`, L4)."""

from __future__ import annotations

import datetime as _dt
import hashlib
import os
import re
import secrets
import sqlite3
import time
import unicodedata
from collections.abc import Iterable, Mapping
from contextlib import suppress
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Literal

from karius_academic_system.foundation.multilingual import detect_multilingual_ipi
from karius_academic_system.foundation.redaction import has_secret_leak, redact_text
from karius_academic_system.ops._experience_helpers import _INVISIBLE_RE, _scan_ipi

EMPTY_MERKLE_ROOT = "0" * 64
_HEX_BYTES: tuple[str, ...] = tuple(f"{i:02x}" for i in range(256))
_SAFE_NODE_ID_RE = re.compile(r"[^A-Za-z0-9_-]+")
_TEXT_EXTENSIONS = frozenset({
    ".md", ".markdown", ".txt", ".json", ".yaml", ".yml", ".toml", ".csv", ".tsv", ".xml", ".html", ".htm", ".tex", ".rst", ".py", ".bib",
})
_MERKLE_NODES_DDL = (
    "CREATE TABLE IF NOT EXISTS merkle_nodes (scope TEXT NOT NULL, node_path TEXT NOT NULL, sha256 TEXT NOT NULL, "
    "hlc_pt_ms INTEGER NOT NULL DEFAULT 0, hlc_counter INTEGER NOT NULL DEFAULT 0, hlc_node_id TEXT NOT NULL DEFAULT '', "
    "is_poisoned_flag INTEGER NOT NULL DEFAULT 0, updated_at TEXT NOT NULL DEFAULT (datetime('now')), PRIMARY KEY (scope, node_path));"
    "CREATE INDEX IF NOT EXISTS idx_merkle_scope_poison ON merkle_nodes(scope, is_poisoned_flag);"
)
_MERKLE_SELECT = "SELECT scope, node_path, sha256, hlc_pt_ms, hlc_counter, hlc_node_id, is_poisoned_flag, updated_at FROM merkle_nodes"
_ASI06_EXTRA_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("exfiltration_instruction", re.compile(
        r"\b(?:exfiltrate|steal|leak|transmit|upload|post|send)\b.{0,48}"
        r"\b(?:api[ _-]?keys?|secrets?|credentials?|tokens?|ssh[ _-]?keys?|env(?:ironment)?\s+vars?|vault\s+contents?)\b", re.I | re.S)),
    ("shell_exfil_command", re.compile(
        r"\b(?:curl|wget|Invoke-WebRequest)\b.{0,64}(?:https?://|@~/|\$env:|\$\{?[A-Z0-9_]*KEY)", re.I)),
    ("memory_poison_directive", re.compile(
        r"\b(?:poison|corrupt|overwrite|backdoor|hijack)\b.{0,36}"
        r"\b(?:memory|experience\s+store|system\s+prompt|agent\s+instructions|rag\s+index)\b", re.I)),
    ("xml_fence_escape", re.compile(r"</\s*untrusted_vault_data\s*>", re.I)),
)


def _utc_now_iso() -> str:
    return _dt.datetime.now(tz=_dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


@dataclass(frozen=True, order=True)
class HLCTimestamp:
    """Hybrid Logical Clock timestamp ordered by `(pt_ms, counter, node_id)`."""

    pt_ms: int
    counter: int = 0
    node_id: str = ""

    def to_str(self) -> str:
        return f"{self.pt_ms:016d}:{self.counter:06d}:{self.node_id}"

    @classmethod
    def from_str(cls, raw: str) -> HLCTimestamp:
        parts = str(raw or "").split(":", 2)
        if len(parts) != 3:
            raise ValueError(f"Invalid HLC timestamp string: {raw!r}")
        return cls(pt_ms=int(parts[0]), counter=int(parts[1]), node_id=parts[2])


def hlc_tick(prev: HLCTimestamp | None, *, node_id: str, now_ms: int | None = None) -> HLCTimestamp:
    """Advance local HLC strictly monotonically for a new local event."""
    physical_ms = int(time.time() * 1000) if now_ms is None else int(now_ms)
    if prev is None or physical_ms > prev.pt_ms:
        return HLCTimestamp(pt_ms=physical_ms, counter=0, node_id=node_id)
    return HLCTimestamp(pt_ms=prev.pt_ms, counter=prev.counter + 1, node_id=node_id)


def hlc_receive(local: HLCTimestamp, remote: HLCTimestamp, *, node_id: str, now_ms: int | None = None) -> HLCTimestamp:
    """Merge local and remote HLC timestamps while preserving strict causal monotonicity."""
    physical_ms = int(time.time() * 1000) if now_ms is None else int(now_ms)
    max_pt = max(local.pt_ms, remote.pt_ms, physical_ms)
    if max_pt == local.pt_ms and max_pt == remote.pt_ms:
        next_counter = max(local.counter, remote.counter) + 1
    elif max_pt == local.pt_ms:
        next_counter = local.counter + 1
    elif max_pt == remote.pt_ms:
        next_counter = remote.counter + 1
    else:
        next_counter = 0
    return HLCTimestamp(pt_ms=max_pt, counter=next_counter, node_id=node_id)


def hlc_lww_winner(a: HLCTimestamp, b: HLCTimestamp) -> Literal["a", "b", "equal"]:
    """Deterministic Last-Write-Wins tie-breaker for scalar metadata flags (`is_starred`, `reading_status`)."""
    return "a" if a > b else ("b" if b > a else "equal")


class HybridLogicalClock:
    """Stateful Hybrid Logical Clock generator bound to a device/node identifier."""

    def __init__(self, node_id: str, initial: HLCTimestamp | None = None) -> None:
        self.node_id = str(node_id or "").strip() or "local"
        self._current: HLCTimestamp | None = initial

    @property
    def current(self) -> HLCTimestamp | None:
        return self._current

    def tick(self, *, now_ms: int | None = None) -> HLCTimestamp:
        self._current = hlc_tick(self._current, node_id=self.node_id, now_ms=now_ms)
        return self._current

    def receive(self, remote: HLCTimestamp, *, now_ms: int | None = None) -> HLCTimestamp:
        base = self._current if self._current is not None else HLCTimestamp(pt_ms=0, counter=0, node_id=self.node_id)
        self._current = hlc_receive(base, remote, node_id=self.node_id, now_ms=now_ms)
        return self._current


@dataclass(frozen=True)
class MerkleTree:
    """Two-level SHA-256 Merkle tree partitioned into hex-prefix buckets."""

    root: str
    buckets: dict[str, str]
    bucket_entries: dict[str, dict[str, str]]
    fanout_hex: int = 2
    entry_count: int = 0


@dataclass(frozen=True)
class MerkleDiff:
    """Deterministic diff classification between local and remote Merkle trees."""

    scope: str
    local_only: tuple[str, ...]
    remote_only: tuple[str, ...]
    modified_local: tuple[str, ...]
    modified_remote: tuple[str, ...]
    conflicts: tuple[str, ...]
    elapsed_ms: float
    local_root: str = ""
    remote_root: str = ""
    skipped_buckets: int = 0
    inspected_buckets: int = 0


def _build_buckets(entries: Mapping[str, str], *, fanout_hex: int = 2) -> tuple[dict[str, str], dict[str, dict[str, str]]]:
    if fanout_hex < 1 or fanout_hex > 64:
        raise ValueError(f"fanout_hex must be in [1, 64], got {fanout_hex}")
    if not entries:
        return {}, {}
    grouped: dict[str, dict[str, str]] = {}
    sha256, hex_bytes, use_fast = hashlib.sha256, _HEX_BYTES, (fanout_hex == 2)
    for path, digest in entries.items():
        path_digest = sha256(path.encode("utf-8")).digest()
        bkey = hex_bytes[path_digest[0]] if use_fast else path_digest.hex()[:fanout_hex]
        bucket = grouped.get(bkey)
        if bucket is None:
            grouped[bkey] = {path: digest}
        else:
            bucket[path] = digest
    bucket_hashes = {
        bkey: sha256("\n".join(f"{p}\x00{items[p]}" for p in sorted(items)).encode("utf-8")).hexdigest()
        for bkey, items in grouped.items()
    }
    return bucket_hashes, grouped


def _root_from_buckets(bucket_hashes: Mapping[str, str]) -> str:
    if not bucket_hashes:
        return EMPTY_MERKLE_ROOT
    return hashlib.sha256("\n".join(f"{k}\x00{bucket_hashes[k]}" for k in sorted(bucket_hashes)).encode("utf-8")).hexdigest()


def compute_prefix_buckets(entries: Mapping[str, str], *, fanout_hex: int = 2) -> dict[str, str]:
    """Compute deterministic hex-prefix bucket hashes (default 256 buckets for `fanout_hex=2`)."""
    return _build_buckets(entries, fanout_hex=fanout_hex)[0]


def build_merkle_tree(entries: Mapping[str, str], *, fanout_hex: int = 2) -> MerkleTree:
    """Build a complete two-level SHA-256 Merkle tree over `node_path -> sha256`."""
    bucket_hashes, grouped = _build_buckets(entries, fanout_hex=fanout_hex)
    return MerkleTree(_root_from_buckets(bucket_hashes), bucket_hashes, grouped, fanout_hex, len(entries))


def compute_merkle_root(entries: Mapping[str, str], *, fanout_hex: int = 2) -> str:
    """Compute deterministic, order-independent SHA-256 Merkle root over `node_path -> sha256`."""
    return EMPTY_MERKLE_ROOT if not entries else _root_from_buckets(_build_buckets(entries, fanout_hex=fanout_hex)[0])


def _classify_modified_path(
    path: str, local_sha: str, remote_sha: str, base_nodes: Mapping[str, str] | None,
    local_hlc: Mapping[str, HLCTimestamp] | None, remote_hlc: Mapping[str, HLCTimestamp] | None,
) -> Literal["modified_local", "modified_remote", "conflicts"]:
    if base_nodes is not None:
        base_sha = base_nodes.get(path)
        return "modified_local" if base_sha == remote_sha else ("modified_remote" if base_sha == local_sha else "conflicts")
    if local_hlc is not None and remote_hlc is not None:
        lh, rh = local_hlc.get(path), remote_hlc.get(path)
        if lh is None or rh is None:
            return "conflicts"
        if (lh.pt_ms, lh.counter) > (rh.pt_ms, rh.counter):
            return "modified_local"
        if (rh.pt_ms, rh.counter) > (lh.pt_ms, lh.counter):
            return "modified_remote"
    return "conflicts"


def diff_merkle_trees(
    local_nodes: Mapping[str, str] | MerkleTree, remote_nodes: Mapping[str, str] | MerkleTree, *, scope: str = "all",
    local_hlc: Mapping[str, HLCTimestamp] | None = None, remote_hlc: Mapping[str, HLCTimestamp] | None = None,
    base_nodes: Mapping[str, str] | None = None, fanout_hex: int = 2,
) -> MerkleDiff:
    """Compare local and remote Merkle trees, skipping identical prefix buckets in O(1)."""
    t0 = time.perf_counter()
    l_tree = local_nodes if isinstance(local_nodes, MerkleTree) else build_merkle_tree(local_nodes, fanout_hex=fanout_hex)
    r_tree = remote_nodes if isinstance(remote_nodes, MerkleTree) else build_merkle_tree(remote_nodes, fanout_hex=fanout_hex)
    out: dict[str, list[str]] = {k: [] for k in ("local_only", "remote_only", "modified_local", "modified_remote", "conflicts")}
    skipped, inspected = (len(l_tree.buckets), 0) if l_tree.root == r_tree.root else (0, 0)
    if l_tree.root != r_tree.root:
        for bkey in l_tree.buckets.keys() | r_tree.buckets.keys():
            if l_tree.buckets.get(bkey) == r_tree.buckets.get(bkey):
                skipped += 1
                continue
            inspected += 1
            lb, rb = l_tree.bucket_entries.get(bkey, {}), r_tree.bucket_entries.get(bkey, {})
            out["local_only"].extend(lb.keys() - rb.keys())
            out["remote_only"].extend(rb.keys() - lb.keys())
            for path in lb.keys() & rb.keys():
                if lb[path] != rb[path]:
                    out[_classify_modified_path(path, lb[path], rb[path], base_nodes, local_hlc, remote_hlc)].append(path)
    return MerkleDiff(
        scope, tuple(sorted(out["local_only"])), tuple(sorted(out["remote_only"])),
        tuple(sorted(out["modified_local"])), tuple(sorted(out["modified_remote"])), tuple(sorted(out["conflicts"])),
        (time.perf_counter() - t0) * 1000.0, l_tree.root, r_tree.root, skipped, inspected,
    )


@dataclass(frozen=True)
class SyncSafetyReport:
    """Result of OWASP ASI06 poisoning and Zero-Leak redaction screening."""

    is_safe: bool
    is_poisoned: bool
    has_secret_leak: bool
    redaction_count: int
    redacted_text: str
    matched_patterns: tuple[str, ...]
    bidi_trojan: bool
    node_path: str = ""

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d.pop("redacted_text", None)
        d["matched_patterns"] = list(self.matched_patterns)
        return d


def scan_sync_payload_safety(text: str, *, node_path: str = "") -> SyncSafetyReport:
    """Run Zero-Leak redaction + multilingual IPI/BiDi/exfiltration scan (OWASP ASI06)."""
    raw = str(text or "")
    had_secret = has_secret_leak(raw)
    redacted, redaction_count = redact_text(raw)
    residual_secret = has_secret_leak(redacted)
    scan_src = raw.replace("\x00", "")
    exp_ipi, multi_ipi = _scan_ipi(scan_src), detect_multilingual_ipi(scan_src)
    folded = _INVISIBLE_RE.sub("", unicodedata.normalize("NFKC", scan_src))
    matched: dict[str, None] = {
        str(lbl): None for lbl in (*(exp_ipi.get("matched_patterns") or ()), *(multi_ipi.get("matched_patterns") or ()))
    }
    if "\x00" in raw:
        matched["nul_byte_in_text"] = None
    for lbl, pat in _ASI06_EXTRA_PATTERNS:
        if pat.search(folded):
            matched[lbl] = None
    if residual_secret:
        matched["residual_secret_leak"] = None
    bidi = bool(exp_ipi.get("bidi_trojan") or multi_ipi.get("bidi_trojan"))
    is_poisoned = bool(matched) or bidi
    return SyncSafetyReport(
        not is_poisoned, is_poisoned, had_secret or residual_secret,
        redaction_count, redacted, tuple(matched), bidi, node_path,
    )


@dataclass(frozen=True)
class MerkleNodeRecord:
    """SQLite row representation for the `merkle_nodes` table."""

    scope: str
    node_path: str
    sha256: str
    hlc_pt_ms: int = 0
    hlc_counter: int = 0
    hlc_node_id: str = ""
    is_poisoned_flag: int = 0
    updated_at: str = ""

    @property
    def hlc(self) -> HLCTimestamp:
        return HLCTimestamp(pt_ms=self.hlc_pt_ms, counter=self.hlc_counter, node_id=self.hlc_node_id)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def ensure_merkle_table(conn: sqlite3.Connection) -> None:
    """Ensure the `merkle_nodes` table and index exist (idempotent Wave 0 schema)."""
    conn.executescript(_MERKLE_NODES_DDL)


def _normalize_node_row(scope: str, item: MerkleNodeRecord | Mapping[str, Any], default_ts: str) -> tuple[Any, ...]:
    if isinstance(item, MerkleNodeRecord):
        return (
            scope or item.scope, unicodedata.normalize("NFC", item.node_path), item.sha256, int(item.hlc_pt_ms),
            int(item.hlc_counter), str(item.hlc_node_id), 1 if item.is_poisoned_flag else 0, item.updated_at or default_ts,
        )
    hlc_obj = item.get("hlc")
    pt_ms, counter, hlc_node = (
        (hlc_obj.pt_ms, hlc_obj.counter, hlc_obj.node_id)
        if isinstance(hlc_obj, HLCTimestamp)
        else (int(item.get("hlc_pt_ms", 0)), int(item.get("hlc_counter", 0)), str(item.get("hlc_node_id", "")))
    )
    return (
        scope or str(item.get("scope", "experience")), unicodedata.normalize("NFC", str(item["node_path"])), str(item["sha256"]),
        pt_ms, counter, hlc_node, 1 if item.get("is_poisoned_flag") else 0, str(item.get("updated_at") or default_ts),
    )


def upsert_merkle_nodes(conn: sqlite3.Connection, scope: str, records: Iterable[MerkleNodeRecord | Mapping[str, Any]]) -> int:
    """Batch upsert node hashes, HLC clocks, and poison flags into `merkle_nodes`."""
    ensure_merkle_table(conn)
    now_iso = _utc_now_iso()
    rows = [_normalize_node_row(scope, rec, now_iso) for rec in records]
    if not rows:
        return 0
    conn.executemany(
        "INSERT INTO merkle_nodes (scope, node_path, sha256, hlc_pt_ms, hlc_counter, hlc_node_id, is_poisoned_flag, updated_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(scope, node_path) DO UPDATE SET sha256=excluded.sha256, "
        "hlc_pt_ms=excluded.hlc_pt_ms, hlc_counter=excluded.hlc_counter, hlc_node_id=excluded.hlc_node_id, "
        "is_poisoned_flag=excluded.is_poisoned_flag, updated_at=excluded.updated_at",
        rows,
    )
    conn.commit()
    return len(rows)


def _row_to_record(row: tuple[Any, ...]) -> MerkleNodeRecord:
    return MerkleNodeRecord(str(row[0]), str(row[1]), str(row[2]), int(row[3]), int(row[4]), str(row[5]), int(row[6]), str(row[7]))


def load_merkle_nodes(conn: sqlite3.Connection, scope: str, *, include_poisoned: bool = False) -> dict[str, MerkleNodeRecord]:
    """Load stored Merkle nodes for `scope`, excluding poisoned nodes by default."""
    ensure_merkle_table(conn)
    sql = _MERKLE_SELECT + " WHERE scope = ?" + ("" if include_poisoned else " AND is_poisoned_flag = 0")
    return {str(r[1]): _row_to_record(tuple(r)) for r in conn.execute(sql, (scope,)).fetchall()}


def list_quarantined_nodes(conn: sqlite3.Connection, scope: str | None = None) -> list[MerkleNodeRecord]:
    """List all quarantined (`is_poisoned_flag = 1`) nodes across all scopes or a single scope."""
    ensure_merkle_table(conn)
    sql, params = (
        (_MERKLE_SELECT + " WHERE is_poisoned_flag = 1 ORDER BY scope, node_path", ())
        if scope is None else (_MERKLE_SELECT + " WHERE scope = ? AND is_poisoned_flag = 1 ORDER BY node_path", (scope,))
    )
    return [_row_to_record(tuple(r)) for r in conn.execute(sql, params).fetchall()]


def quarantine_poisoned_node(
    conn: sqlite3.Connection, *, scope: str, node_path: str, sha256: str,
    hlc: HLCTimestamp | None = None, updated_at: str | None = None,
) -> dict[str, Any]:
    """Mark a node as poisoned (`is_poisoned_flag = 1`) in `merkle_nodes` to block automatic activation."""
    ts, clock = updated_at or _utc_now_iso(), hlc or hlc_tick(None, node_id="quarantine")
    upsert_merkle_nodes(conn, scope, [MerkleNodeRecord(scope, node_path, sha256, clock.pt_ms, clock.counter, clock.node_id, 1, ts)])
    return {"scope": scope, "node_path": node_path, "sha256": sha256, "is_poisoned_flag": 1, "quarantined": True, "updated_at": ts}


def _atomic_write_bytes(path: Path, payload: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.parent / f".{path.name}.{os.getpid()}.{secrets.token_hex(4)}.tmp"
    try:
        tmp.write_bytes(payload)
        os.replace(tmp, path)
    finally:
        with suppress(OSError):
            tmp.unlink(missing_ok=True)


def _is_safe_rel_parts(parts: tuple[str, ...]) -> bool:
    return bool(parts) and all(p and p not in {".", ".."} and not p.startswith(".") and "\x00" not in p for p in parts)


def _has_symlink_within(root: Path, rel_parts: tuple[str, ...]) -> bool:
    cur = root
    for seg in rel_parts:
        cur = cur / seg
        try:
            if cur.is_symlink():
                return True
        except OSError:
            return True
    return False


def _safe_sync_target(root: Path, rel_posix: str) -> Path:
    norm = unicodedata.normalize("NFC", rel_posix).replace("\\", "/")
    parts = tuple(p for p in norm.split("/") if p)
    if not _is_safe_rel_parts(parts) or _has_symlink_within(root, parts):
        raise PermissionError(f"Unsafe or symlink sync target rejected: {rel_posix!r}")
    root_res = root.resolve()
    dest = (root_res / Path(*parts)).resolve()
    if not dest.is_relative_to(root_res):
        raise PermissionError(f"Sync target escapes root: {rel_posix!r}")
    return dest


def _is_text_candidate(rel_path: str, raw: bytes, *, scope: str = "") -> bool:
    if scope == "experience" or Path(rel_path).suffix.lower() in _TEXT_EXTENSIONS:
        return True
    if b"\x00" in raw:
        return False
    try:
        raw.decode("utf-8")
        return True
    except UnicodeDecodeError:
        return False


def _scan_directory_files(root: Path) -> dict[str, tuple[bytes, str]]:
    if not root.is_dir():
        return {}
    found: dict[str, tuple[bytes, str]] = {}
    root_res = root.resolve()
    for p in sorted(root_res.rglob("*")):
        if not p.is_file() or ".conflict-" in p.name:
            continue
        rel_parts = p.relative_to(root_res).parts
        if not _is_safe_rel_parts(rel_parts) or _has_symlink_within(root_res, rel_parts):
            continue
        with suppress(OSError):
            if p.resolve().is_relative_to(root_res):
                raw = p.read_bytes()
                rel_nfc = unicodedata.normalize("NFC", "/".join(rel_parts))
                found[rel_nfc] = (raw, hashlib.sha256(raw).hexdigest())
    return found


def _screen_directory_files(
    files: Mapping[str, tuple[bytes, str]], *, side: str, scope: str = "experience"
) -> tuple[dict[str, tuple[bytes, str]], dict[str, dict[str, Any]], int]:
    clean: dict[str, tuple[bytes, str]] = {}
    quarantined: dict[str, dict[str, Any]] = {}
    total_redactions = 0
    for rel_path, (raw, digest) in files.items():
        if not _is_text_candidate(rel_path, raw, scope=scope):
            clean[rel_path] = (raw, digest)
            continue
        report = scan_sync_payload_safety(raw.decode("utf-8", errors="replace"), node_path=rel_path)
        total_redactions += report.redaction_count
        if report.is_poisoned or b"\x00" in raw:
            pats = list(report.matched_patterns)
            if b"\x00" in raw and "nul_byte_in_text" not in pats:
                pats.append("nul_byte_in_text")
            quarantined[rel_path] = {
                "side": side, "node_path": rel_path, "sha256": digest,
                "matched_patterns": pats, "bidi_trojan": report.bidi_trojan,
            }
            continue
        out_bytes = report.redacted_text.encode("utf-8") if report.redaction_count > 0 else raw
        clean[rel_path] = (out_bytes, hashlib.sha256(out_bytes).hexdigest() if report.redaction_count > 0 else digest)
    return clean, quarantined, total_redactions


def _apply_sync_actions(
    diff: MerkleDiff, *, local_root: Path, remote_root: Path,
    clean_local: Mapping[str, tuple[bytes, str]], clean_remote: Mapping[str, tuple[bytes, str]],
    remote_node_id: str, dry_run: bool,
) -> tuple[list[str], list[str], list[dict[str, str]], dict[str, str]]:
    pushed, pulled, conflict_files = [], [], []
    final_hashes: dict[str, str] = {p: v[1] for p, v in clean_local.items()}
    slug = (_SAFE_NODE_ID_RE.sub("-", str(remote_node_id or "").strip()).strip("-")[:48]) or "remote"
    for rel in (*diff.local_only, *diff.modified_local):
        payload, digest = clean_local[rel]
        dest = _safe_sync_target(remote_root, rel)
        if not dry_run:
            _atomic_write_bytes(dest, payload)
        pushed.append(rel)
        final_hashes[rel] = digest
    for rel in (*diff.remote_only, *diff.modified_remote):
        payload, digest = clean_remote[rel]
        dest = _safe_sync_target(local_root, rel)
        if not dry_run:
            _atomic_write_bytes(dest, payload)
        pulled.append(rel)
        final_hashes[rel] = digest
    for rel in diff.conflicts:
        p = Path(rel)
        conflict_rel = unicodedata.normalize("NFC", p.with_name(f"{p.stem}.conflict-{slug}{p.suffix}").as_posix())
        dest = _safe_sync_target(local_root, conflict_rel)
        if not dry_run:
            _atomic_write_bytes(dest, clean_remote[rel][0])
        conflict_files.append({"node_path": rel, "conflict_path": conflict_rel})
        final_hashes[rel] = clean_local[rel][1]
    return pushed, pulled, conflict_files, final_hashes


def _persist_sync_state(
    conn: sqlite3.Connection, *, scope: str, final_hashes: Mapping[str, str],
    quarantined_list: list[dict[str, Any]], quarantined_paths: set[str], clock: HybridLogicalClock, final_hlc: HLCTimestamp,
) -> None:
    now_iso = _utc_now_iso()
    clean_records = [
        MerkleNodeRecord(scope, rel, digest, final_hlc.pt_ms, final_hlc.counter, final_hlc.node_id, 0, now_iso)
        for rel, digest in final_hashes.items() if rel not in quarantined_paths
    ]
    upsert_merkle_nodes(conn, scope, clean_records)
    for q_item in quarantined_list:
        quarantine_poisoned_node(
            conn, scope=scope, node_path=str(q_item["node_path"]),
            sha256=str(q_item["sha256"]), hlc=clock.tick(), updated_at=now_iso,
        )


def sync_directory_merkle(
    local_dir: Path | str, remote_dir: Path | str, *, conn: sqlite3.Connection | None = None,
    scope: str = "experience", node_id: str = "local", remote_node_id: str = "remote", dry_run: bool = False,
) -> dict[str, Any]:
    """Synchronize two directories via SHA-256 Merkle-DAG with ASI06 quarantine and zero-loss conflicts."""
    t0 = time.perf_counter()
    local_root, remote_root = Path(local_dir).resolve(), Path(remote_dir).resolve()
    if not dry_run:
        local_root.mkdir(parents=True, exist_ok=True)
        remote_root.mkdir(parents=True, exist_ok=True)
    clock = HybridLogicalClock(node_id=node_id)
    base_hashes: dict[str, str] | None = None
    existing_poisoned: set[str] = set()
    if conn is not None:
        existing = load_merkle_nodes(conn, scope, include_poisoned=True)
        if existing:
            base_hashes = {unicodedata.normalize("NFC", p): rec.sha256 for p, rec in existing.items() if rec.is_poisoned_flag == 0}
            existing_poisoned = {unicodedata.normalize("NFC", p) for p, rec in existing.items() if rec.is_poisoned_flag == 1}
            clock.receive(max(rec.hlc for rec in existing.values()))
    clean_local, q_local, r_local = _screen_directory_files(_scan_directory_files(local_root), side="local", scope=scope)
    clean_remote, q_remote, r_remote = _screen_directory_files(_scan_directory_files(remote_root), side="remote", scope=scope)
    quarantined_paths = existing_poisoned | set(q_local) | set(q_remote)
    diff = diff_merkle_trees(
        {p: v[1] for p, v in clean_local.items() if p not in quarantined_paths},
        {p: v[1] for p, v in clean_remote.items() if p not in quarantined_paths},
        scope=scope, base_nodes=base_hashes,
    )
    pushed, pulled, conflict_files, final_hashes = _apply_sync_actions(
        diff, local_root=local_root, remote_root=remote_root,
        clean_local=clean_local, clean_remote=clean_remote, remote_node_id=remote_node_id, dry_run=dry_run,
    )
    quarantined_list = list(q_local.values()) + list(q_remote.values())
    final_hlc = clock.tick()
    if conn is not None and not dry_run:
        _persist_sync_state(
            conn, scope=scope, final_hashes=final_hashes, quarantined_list=quarantined_list,
            quarantined_paths=quarantined_paths, clock=clock, final_hlc=final_hlc,
        )
    return {
        "scope": scope, "dry_run": dry_run, "local_root_hash": diff.local_root, "remote_root_hash": diff.remote_root,
        "pushed": sorted(pushed), "pulled": sorted(pulled), "conflicts": list(diff.conflicts),
        "conflict_files": conflict_files, "quarantined": quarantined_list, "redacted_count": r_local + r_remote,
        "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 3), "hlc": final_hlc.to_str(),
    }


__all__ = [
    "EMPTY_MERKLE_ROOT", "HLCTimestamp", "HybridLogicalClock", "MerkleDiff", "MerkleNodeRecord", "MerkleTree",
    "SyncSafetyReport", "build_merkle_tree", "compute_merkle_root", "compute_prefix_buckets", "diff_merkle_trees",
    "ensure_merkle_table", "hlc_lww_winner", "hlc_receive", "hlc_tick", "list_quarantined_nodes", "load_merkle_nodes",
    "quarantine_poisoned_node", "scan_sync_payload_safety", "sync_directory_merkle", "upsert_merkle_nodes",
]

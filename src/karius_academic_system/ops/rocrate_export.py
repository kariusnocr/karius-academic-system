"""FAIR Data RO-Crate 1.1 Archival Exit Export & Cryptographic Integrity Verifier (`ops/rocrate_export.py`).

Implements ROADMAP Section 17 & Gate 3 1-Command Zero-Lock-In Exit Export:
- Exports vault documents (with VaultRootJail containment & Unicode NFC paths),
  Second Brain notes (`[[wikilinks]]`), bibliography (`.bib` & `.csl.json`),
  redacted experience lessons (`foundation/redaction.py`), and knowledge graph snapshot (`graph.json`).
- Emits standards-compliant `ro-crate-metadata.json` (`https://w3id.org/ro/crate/1.1/context`)
  and BagIt-compatible `manifest-sha256.txt` covering 100% of payload files + metadata descriptor.
- Provides `verify_rocrate_archive(crate_dir)` to detect missing, tampered, or unlisted files.
"""

from __future__ import annotations

import contextlib
import json
import mimetypes
import re
import shutil
import sqlite3
import urllib.parse
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple, Union

from karius_academic_system.core.utils import nfc, now_utc_iso, sha256_file
from karius_academic_system.foundation.redaction import redact_text, sanitize_payload
from karius_academic_system.ops.citations import format_bibtex, format_csl_json

ROCRATE_CONTEXT_1_1 = "https://w3id.org/ro/crate/1.1/context"
ROCRATE_CONFORMS_TO_1_1 = "https://w3id.org/ro/crate/1.1"
METADATA_FILENAME = "ro-crate-metadata.json"
MANIFEST_FILENAME = "manifest-sha256.txt"

_SKIP_DIRS = frozenset({
    ".git", ".kas_quarantine", ".kas_experience", "__pycache__", ".venv", "venv",
    ".mypy_cache", ".pytest_cache", ".ruff_cache", "node_modules",
})
_SKIP_SECRET_NAMES = frozenset({".env", ".npmrc", ".pypirc", "id_rsa", "id_ed25519", "credentials.json", "token.json"})
_SKIP_SECRET_SUFFIXES = frozenset({".pem", ".key", ".p12", ".pfx", ".jks"})
_EXT_MIME = {".md": "text/markdown", ".bib": "application/x-bibtex", ".json": "application/json", ".canvas": "application/json", ".base": "application/yaml"}
_WIKILINK_RE = re.compile(r"\[\[([^\]|#\r\n]+)(?:#[^\]|\r\n]+)?(?:\|[^\]\r\n]+)?\]\]")
_MANIFEST_LINE_RE = re.compile(r"^([0-9a-fA-F]{64})\s+(.+)$")
_UNSAFE_FNAME_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]+')


def _is_contained(root: Path, candidate: Path) -> bool:
    """Enforce VaultRootJail containment (blocks path traversal and symlink escapes)."""
    try:
        if candidate.is_symlink():
            return False
        candidate.resolve().relative_to(root.resolve())
        return True
    except (OSError, ValueError):
        return False


def _safe_contained_dest(root: Path, rel_posix: str) -> Path:
    """Resolve an NFC-normalized relative POSIX path strictly inside `root`."""
    parts = [p for p in nfc(rel_posix).replace("\\", "/").strip("/").split("/") if p]
    if not parts or any(p in {".", ".."} or "\x00" in p for p in parts):
        raise ValueError(f"Unsafe relative path outside crate root: {rel_posix!r}")
    root_res = root.resolve()
    dest = (root_res / Path(*parts)).resolve()
    try:
        dest.relative_to(root_res)
    except ValueError as exc:
        raise ValueError(f"Path escapes crate root: {rel_posix!r}") from exc
    return dest


def _guess_encoding_format(path: Path) -> str:
    if mime := _EXT_MIME.get(path.suffix.lower()):
        return mime
    guessed, _ = mimetypes.guess_type(str(path))
    return guessed or "application/octet-stream"


def _safe_note_filename(title: str, note_id: str, used: Set[str]) -> str:
    base = _UNSAFE_FNAME_RE.sub("_", nfc(title or note_id).strip()).strip(" .") or note_id
    cand, idx = f"{base[:120]}.md", 2
    while cand.lower() in used:
        cand, idx = f"{base[:110]}_{idx}.md", idx + 1
    used.add(cand.lower())
    return cand


def _is_skipped_secret_file(path: Path) -> bool:
    low = path.name.lower()
    return low in _SKIP_SECRET_NAMES or low.startswith(".env.") or path.suffix.lower() in _SKIP_SECRET_SUFFIXES


def _export_vault_documents(
    vault_root: Path, out_root: Path, *, skip_experience_dirs: Optional[Sequence[Path]] = None
) -> Tuple[List[str], List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Copy vault files under `documents/` enforcing VaultRootJail, secret filters, and NFC paths."""
    exported_rels: List[str] = []
    doc_nodes: List[Dict[str, Any]] = []
    md_edges: List[Dict[str, Any]] = []
    vault_res, out_res = vault_root.resolve(), out_root.resolve()
    extra_skip = [p.resolve() for p in (skip_experience_dirs or ())]

    for p in sorted(vault_res.rglob("*")):
        if not p.is_file() or p.resolve() == out_res or out_res in p.resolve().parents:
            continue
        p_res = p.resolve()
        if any(p_res == sd or sd in p_res.parents for sd in extra_skip):
            continue
        rel_parts = p.relative_to(vault_res).parts
        if any(part in _SKIP_DIRS for part in rel_parts) or _is_skipped_secret_file(p) or not _is_contained(vault_res, p):
            continue
        rel_nfc = "/".join(nfc(part) for part in rel_parts)
        crate_rel = f"documents/{rel_nfc}"
        dest = _safe_contained_dest(out_res, crate_rel)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(p, dest)
        exported_rels.append(crate_rel)
        doc_nodes.append({"id": f"file:{rel_nfc}", "kind": "file", "label": nfc(p.name), "path": crate_rel})
        if p.suffix.lower() == ".md":
            md_edges.extend(
                {"source": f"file:{rel_nfc}", "target": target_lbl, "relation": "wikilink"}
                for m in _WIKILINK_RE.finditer(p.read_text(encoding="utf-8", errors="replace"))
                if (target_lbl := nfc(m.group(1)).strip())
            )
    return exported_rels, doc_nodes, md_edges


def _export_db_artifacts(db_path: Path, out_root: Path) -> Tuple[List[str], Dict[str, Any]]:
    """Export notes, citations (`.bib` + `.csl.json`), and graph links from SQLite DB if present."""
    exported: List[str] = []
    graph_data: Dict[str, Any] = {"notes": [], "links": [], "citation_count": 0}
    if not db_path.is_file():
        return exported, graph_data

    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    try:
        tables = {str(r[0]) for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        if "notes" in tables:
            used_names: Set[str] = set()
            for r in conn.execute("SELECT note_id, title, body_md, note_type FROM notes ORDER BY note_id ASC").fetchall():
                nid, title, body = str(r["note_id"]), nfc(str(r["title"] or r["note_id"])), nfc(str(r["body_md"] or ""))
                rel = f"notes/{_safe_note_filename(title, nid, used_names)}"
                dest = _safe_contained_dest(out_root, rel)
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_text(body if body.endswith("\n") else body + "\n", encoding="utf-8")
                exported.append(rel)
                graph_data["notes"].append({"id": f"note:{nid}", "note_id": nid, "title": title, "note_type": str(r["note_type"] or "permanent"), "path": rel})

        if "citations" in tables:
            cits: List[Dict[str, Any]] = []
            for r in conn.execute("SELECT * FROM citations ORDER BY doc_uid ASC").fetchall():
                rec = dict(r)
                with contextlib.suppress(Exception):
                    rec["authors"] = json.loads(rec.get("authors_json") or "[]")
                cits.append(rec)
            if cits:
                bib_rel, csl_rel = "bibliography/references.bib", "bibliography/references.csl.json"
                bib_dest = _safe_contained_dest(out_root, bib_rel)
                bib_dest.parent.mkdir(parents=True, exist_ok=True)
                bib_dest.write_text("\n\n".join(str(c.get("bibtex_raw") or format_bibtex(c)) for c in cits) + "\n", encoding="utf-8")
                _safe_contained_dest(out_root, csl_rel).write_text(json.dumps([format_csl_json(c) for c in cits], ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
                exported.extend([bib_rel, csl_rel])
                graph_data["citation_count"] = len(cits)

        if "knowledge_links" in tables:
            for r in conn.execute("SELECT source_kind, source_id, target_kind, target_id, target_raw, relation, weight FROM knowledge_links ORDER BY link_id ASC").fetchall():
                graph_data["links"].append({"source": f"{r['source_kind']}:{r['source_id']}", "target": f"{r['target_kind']}:{r['target_id']}", "target_raw": str(r["target_raw"] or ""), "relation": str(r["relation"] or "wikilink"), "weight": float(r["weight"] or 1.0)})
    finally:
        conn.close()
    return exported, graph_data


def _export_redacted_experience(vault_root: Path, out_root: Path, experience_dir: Optional[Path]) -> Tuple[List[str], int]:
    """Export experience lessons with mandatory Zero-Leak redaction via `foundation/redaction.py`."""
    candidates: List[Path] = []
    if experience_dir is not None and experience_dir.is_dir():
        candidates.append(experience_dir)
    else:
        for sub in (".kas_experience", "experience"):
            cand = vault_root / sub
            if cand.is_dir() and _is_contained(vault_root, cand):
                candidates.append(cand)

    lessons: List[Dict[str, Any]] = []
    redactions_total = 0
    for exp_root in candidates:
        exp_res = exp_root.resolve()
        for md in sorted(exp_res.rglob("*.md")):
            if not md.is_file() or md.name.startswith(".") or not _is_contained(exp_res, md):
                continue
            clean_text, cnt = redact_text(nfc(md.read_text(encoding="utf-8", errors="replace")))
            redactions_total += cnt
            rel_src = "/".join(nfc(part) for part in md.relative_to(exp_res).parts)
            lessons.append({"rel_path": rel_src, "title": nfc(md.stem), "content": clean_text})

    if not lessons:
        return [], redactions_total
    sanitized, extra_cnt = sanitize_payload({"schema": "kas.experience.v1", "lesson_count": len(lessons), "lessons": lessons})
    rel = "experience/lessons.json"
    dest = _safe_contained_dest(out_root, rel)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps(sanitized, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return [rel], redactions_total + extra_cnt


def _build_rocrate_metadata(
    out_root: Path,
    payload_rels: Sequence[str],
    *,
    title: str,
    authors: Sequence[str],
    license_url: str,
    date_published: str,
) -> Tuple[Dict[str, Any], Dict[str, str]]:
    """Construct RO-Crate 1.1 JSON-LD metadata graph and return `(metadata, sha_by_rel)`."""
    sha_by_rel: Dict[str, str] = {}
    file_entities: List[Dict[str, Any]] = []
    has_parts: List[Dict[str, str]] = []
    for rel in sorted(set(payload_rels)):
        fpath = _safe_contained_dest(out_root, rel)
        digest = sha256_file(fpath)
        sha_by_rel[rel] = digest
        has_parts.append({"@id": rel})
        file_entities.append({"@id": rel, "@type": "File", "name": nfc(fpath.name), "encodingFormat": _guess_encoding_format(fpath), "contentSize": int(fpath.stat().st_size), "sha256": digest})

    author_refs: List[Dict[str, str]] = []
    author_entities: List[Dict[str, Any]] = []
    for idx, author_name in enumerate(authors, start=1):
        if clean_name := nfc(str(author_name or "")).strip():
            aid = f"#author-{idx}"
            author_refs.append({"@id": aid})
            author_entities.append({"@id": aid, "@type": "Person", "name": clean_name})

    root_dataset: Dict[str, Any] = {
        "@id": "./",
        "@type": "Dataset",
        "name": nfc(title) or "KAS Academic Vault Archive",
        "datePublished": date_published,
        "license": {"@id": license_url},
        "hasPart": has_parts,
    }
    if author_refs:
        root_dataset["author"] = author_refs

    graph: List[Dict[str, Any]] = [
        {"@type": "CreativeWork", "@id": METADATA_FILENAME, "conformsTo": {"@id": ROCRATE_CONFORMS_TO_1_1}, "about": {"@id": "./"}},
        root_dataset,
        {"@id": license_url, "@type": "CreativeWork", "name": license_url},
        *author_entities,
        *file_entities,
    ]
    return {"@context": ROCRATE_CONTEXT_1_1, "@graph": graph}, sha_by_rel


def export_vault_rocrate(
    vault_root: Union[Path, str],
    out_dir: Union[Path, str],
    *,
    db_path: Optional[Union[Path, str]] = None,
    title: str = "",
    authors: Optional[Sequence[str]] = None,
    license_url: str = "https://creativecommons.org/licenses/by/4.0/",
    include_zip: bool = False,
    experience_dir: Optional[Union[Path, str]] = None,
) -> Dict[str, Any]:
    """Export a KAS vault into a self-contained FAIR RO-Crate 1.1 archival package with SHA-256 manifest."""
    vroot = Path(vault_root).expanduser().resolve()
    if not vroot.is_dir():
        raise FileNotFoundError(f"Vault directory not found: {vroot}")
    out_root = Path(out_dir).expanduser().resolve()
    out_root.mkdir(parents=True, exist_ok=True)
    date_published = now_utc_iso()

    exp_path = Path(experience_dir).expanduser().resolve() if experience_dir is not None else None
    skip_exp_dirs: List[Path] = [vroot / ".kas_experience", vroot / "experience"]
    if exp_path is not None:
        skip_exp_dirs.append(exp_path)

    doc_rels, doc_nodes, md_edges = _export_vault_documents(vroot, out_root, skip_experience_dirs=skip_exp_dirs)
    payload_rels: List[str] = list(doc_rels)
    db_graph: Dict[str, Any] = {"notes": [], "links": [], "citation_count": 0}
    if db_path is not None:
        db_rels, db_graph = _export_db_artifacts(Path(db_path).expanduser().resolve(), out_root)
        payload_rels.extend(db_rels)

    exp_rels, redactions_applied = _export_redacted_experience(vroot, out_root, exp_path)
    payload_rels.extend(exp_rels)

    raw_graph_snapshot = {
        "schema": "kas.knowledge_graph.snapshot.v1",
        "exported_at": date_published,
        "vault_name": nfc(title or vroot.name),
        "nodes": [*doc_nodes, *db_graph["notes"]],
        "edges": [*md_edges, *db_graph["links"]],
        "counts": {"documents": len(doc_rels), "notes": len(db_graph["notes"]), "edges": len(md_edges) + len(db_graph["links"]), "citations": int(db_graph["citation_count"])},
    }
    graph_snapshot, graph_redactions = sanitize_payload(raw_graph_snapshot)
    redactions_applied += graph_redactions
    _safe_contained_dest(out_root, "graph.json").write_text(json.dumps(graph_snapshot, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    payload_rels.append("graph.json")

    metadata, sha_by_rel = _build_rocrate_metadata(out_root, payload_rels, title=title or vroot.name, authors=list(authors or []), license_url=license_url, date_published=date_published)
    meta_dest = _safe_contained_dest(out_root, METADATA_FILENAME)
    meta_dest.write_text(json.dumps(metadata, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    sha_by_rel[METADATA_FILENAME] = sha256_file(meta_dest)

    manifest_dest = _safe_contained_dest(out_root, MANIFEST_FILENAME)
    manifest_dest.write_text("\n".join(f"{sha_by_rel[rel]}  {rel}" for rel in sorted(sha_by_rel)) + "\n", encoding="utf-8")

    zip_path_str = ""
    if include_zip:
        zip_path = out_root.parent / f"{out_root.name}.zip"
        with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for rel in sorted([*sha_by_rel.keys(), MANIFEST_FILENAME]):
                zf.write(_safe_contained_dest(out_root, rel), arcname=rel)
        zip_path_str = str(zip_path)

    return {
        "ok": True,
        "crate_dir": str(out_root),
        "metadata_path": str(meta_dest),
        "manifest_path": str(manifest_dest),
        "zip_path": zip_path_str,
        "file_count": len(sha_by_rel),
        "redactions_applied": redactions_applied,
        "date_published": date_published,
    }


def _validate_rocrate_metadata(meta_path: Path) -> Tuple[bool, Dict[str, str], List[str]]:
    """Validate RO-Crate 1.1 JSON-LD structure and extract expected `sha256` per File entity."""
    errors: List[str] = []
    meta_shas: Dict[str, str] = {}
    if not meta_path.is_file():
        return False, meta_shas, [f"Missing {METADATA_FILENAME}"]
    try:
        doc = json.loads(meta_path.read_text(encoding="utf-8"))
    except Exception as exc:
        return False, meta_shas, [f"Invalid JSON in {METADATA_FILENAME}: {exc}"]
    if not isinstance(doc, dict):
        return False, meta_shas, ["Metadata root must be a JSON object"]

    ctx = doc.get("@context")
    if ctx != ROCRATE_CONTEXT_1_1 and not (isinstance(ctx, list) and ROCRATE_CONTEXT_1_1 in ctx):
        errors.append("Missing RO-Crate 1.1 @context")
    graph = doc.get("@graph")
    if not isinstance(graph, list):
        return False, meta_shas, [*errors, "Missing @graph list"]

    by_id = {str(ent.get("@id") or ""): ent for ent in graph if isinstance(ent, dict) and ent.get("@id")}
    desc, root_ds = by_id.get(METADATA_FILENAME), by_id.get("./")
    if not desc or (desc.get("about") or {}).get("@id") != "./":
        errors.append("Missing or invalid ro-crate-metadata.json descriptor entity")
    if not root_ds:
        errors.append("Missing root Dataset entity './'")
    else:
        rtype = root_ds.get("@type")
        if not (rtype == "Dataset" or (isinstance(rtype, list) and "Dataset" in rtype)) or not isinstance(root_ds.get("hasPart"), list):
            errors.append("Root entity './' must have @type Dataset and hasPart list")

    for ent in graph:
        if isinstance(ent, dict) and (eid := str(ent.get("@id") or "")) and isinstance(ent.get("sha256"), str):
            etype = ent.get("@type")
            if etype == "File" or (isinstance(etype, list) and "File" in etype):
                meta_shas[nfc(urllib.parse.unquote(eid))] = ent["sha256"].lower()
    return len(errors) == 0, meta_shas, errors


def _parse_manifest(manifest_path: Path) -> Tuple[Dict[str, str], List[str]]:
    entries: Dict[str, str] = {}
    errors: List[str] = []
    if not manifest_path.is_file():
        return entries, [f"Missing {MANIFEST_FILENAME}"]
    for lineno, line in enumerate(manifest_path.read_text(encoding="utf-8").splitlines(), start=1):
        if not (stripped := line.strip()):
            continue
        if m := _MANIFEST_LINE_RE.match(stripped):
            entries[nfc(m.group(2).strip())] = m.group(1).lower()
        else:
            errors.append(f"Malformed manifest line {lineno}")
    if METADATA_FILENAME not in entries:
        errors.append(f"{METADATA_FILENAME} not covered by {MANIFEST_FILENAME}")
    return entries, errors


def verify_rocrate_archive(crate_dir: Union[Path, str]) -> Dict[str, Any]:
    """Verify RO-Crate 1.1 metadata validity and 100% SHA-256 integrity against `manifest-sha256.txt`."""
    root = Path(crate_dir).expanduser().resolve()
    if not root.is_dir():
        return {"ok": False, "verified_files": 0, "total_files": 0, "tampered": [], "missing": [], "unlisted": [], "metadata_valid": False, "errors": [f"Crate directory not found: {root}"]}

    metadata_valid, meta_shas, errors = _validate_rocrate_metadata(root / METADATA_FILENAME)
    manifest_entries, man_errors = _parse_manifest(root / MANIFEST_FILENAME)
    errors.extend(man_errors)

    tampered: List[str] = []
    missing: List[str] = []
    verified_files = 0
    for rel, expected_sha in sorted(manifest_entries.items()):
        try:
            fpath = _safe_contained_dest(root, rel)
        except ValueError as exc:
            errors.append(str(exc))
            tampered.append(rel)
            continue
        if not fpath.is_file() or not _is_contained(root, fpath):
            missing.append(rel)
            continue
        actual_sha = sha256_file(fpath).lower()
        meta_expected = meta_shas.get(rel)
        if actual_sha != expected_sha or (meta_expected is not None and actual_sha != meta_expected):
            tampered.append(rel)
        else:
            verified_files += 1

    for meta_rel in sorted(meta_shas):
        if meta_rel not in manifest_entries:
            missing.append(meta_rel)
            errors.append(f"Metadata File entity `{meta_rel}` missing from {MANIFEST_FILENAME}")

    unlisted = [
        rel_disk
        for disk_file in sorted(root.rglob("*"))
        if disk_file.is_file()
        and (rel_disk := "/".join(nfc(part) for part in disk_file.relative_to(root).parts)) != MANIFEST_FILENAME
        and rel_disk not in manifest_entries
    ]
    ok = bool(metadata_valid and manifest_entries and not missing and not tampered and not unlisted and not errors)
    return {
        "ok": ok,
        "verified_files": verified_files,
        "total_files": len(manifest_entries),
        "tampered": sorted(set(tampered)),
        "missing": sorted(set(missing)),
        "unlisted": sorted(set(unlisted)),
        "metadata_valid": metadata_valid,
        "errors": errors,
    }


__all__ = [
    "MANIFEST_FILENAME",
    "METADATA_FILENAME",
    "ROCRATE_CONFORMS_TO_1_1",
    "ROCRATE_CONTEXT_1_1",
    "export_vault_rocrate",
    "verify_rocrate_archive",
]

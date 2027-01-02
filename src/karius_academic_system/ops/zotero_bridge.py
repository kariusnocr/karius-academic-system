"""Zotero 7 EAV Read-Only Bridge (`ops/zotero_bridge.py`, KAS v1.1.0 WP-1.2)."""

from __future__ import annotations

import contextlib
import re
import shutil
import sqlite3
import tempfile
import urllib.parse
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterator, Literal, Sequence

from karius_academic_system.core.context import VaultContext
from karius_academic_system.core.local_fs import make_local_id
from karius_academic_system.core.utils import nfc, now_utc_iso
from karius_academic_system.ops.citations import format_bibtex, generate_citekey
from karius_academic_system.store.academic_store import AcademicStore

EXCLUDED_ITEM_TYPES: tuple[str, ...] = ("attachment", "note", "annotation")
_VENUE_FIELDS = ("publicationTitle", "proceedingsTitle", "bookTitle", "journalAbbreviation", "conferenceName", "university", "websiteTitle")
_YEAR_RE = re.compile(r"\b(1[5-9]\d{2}|20\d{2})\b")
_ARXIV_RE = re.compile(r"(?:arXiv\s*[:/]\s*|arxiv\.org/(?:abs|pdf)/)(\d{4}\.\d{4,5}(?:v\d+)?)", re.I)
_INVALID_FN_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]+')
_WIN_RESERVED = frozenset({"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))})
_WIN_DRIVE_URI_RE = re.compile(r"^/([A-Za-z]:)(?:/|\\|$)")
_WIN_DRIVE_NETLOC_RE = re.compile(r"^[A-Za-z]:$")
_SQL_BATCH_SIZE = 400


@dataclass(frozen=True)
class ZoteroImportOptions:
    """Configuration for read-only Zotero 7 library inspection and import."""

    zotero_db_path: Path
    collection_filter: tuple[str, ...] = ()
    attachment_mode: Literal["link_metadata", "copy_into_vault"] = "link_metadata"
    dry_run: bool = True
    limit: int = 5000


def _try_connect_uri(uri: str) -> sqlite3.Connection:
    conn = sqlite3.connect(uri, uri=True)
    try:
        conn.row_factory = sqlite3.Row
        conn.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone()
        return conn
    except Exception:
        with contextlib.suppress(Exception):
            conn.close()
        raise


def _has_active_wal(src: Path) -> bool:
    wal = src.parent / f"{src.name}-wal"
    with contextlib.suppress(OSError):
        return wal.is_file() and wal.stat().st_size > 0
    return False


def _create_zotero_snapshot(src: Path) -> tuple[Path, Path]:
    tmp_dir = Path(tempfile.mkdtemp(prefix="kas_zotero_snap_"))
    try:
        snap_db = tmp_dir / src.name
        shutil.copyfile(src, snap_db)
        for suffix in ("-wal", "-shm"):
            sidecar = src.parent / f"{src.name}{suffix}"
            if sidecar.is_file():
                with contextlib.suppress(OSError):
                    shutil.copyfile(sidecar, tmp_dir / sidecar.name)
        return tmp_dir, snap_db
    except Exception:
        shutil.rmtree(tmp_dir, ignore_errors=True)
        raise


@contextlib.contextmanager
def _open_zotero_readonly(db_path: Path) -> Iterator[sqlite3.Connection]:
    """Open Zotero SQLite read-only, snapshotting active WAL sidecars first so uncheckpointed frames are never skipped."""
    src = Path(db_path).expanduser().resolve()
    if not src.is_file():
        raise FileNotFoundError(f"Zotero database not found: {src}")
    conn: sqlite3.Connection | None = None
    tmp_dir: Path | None = None
    try:
        if _has_active_wal(src):
            tmp_dir, snap_db = _create_zotero_snapshot(src)
            try:
                conn = _try_connect_uri(f"file:{snap_db.as_posix()}?mode=ro")
            except (sqlite3.Error, OSError):
                try:
                    conn = _try_connect_uri(f"file:{src.as_posix()}?mode=ro")
                except (sqlite3.Error, OSError):
                    conn = _try_connect_uri(f"file:{snap_db.as_posix()}?mode=ro&immutable=1")
        else:
            try:
                conn = _try_connect_uri(f"file:{src.as_posix()}?mode=ro&immutable=1")
            except (sqlite3.Error, OSError):
                tmp_dir, snap_db = _create_zotero_snapshot(src)
                try:
                    conn = _try_connect_uri(f"file:{snap_db.as_posix()}?mode=ro")
                except (sqlite3.Error, OSError):
                    conn = _try_connect_uri(f"file:{snap_db.as_posix()}?mode=ro&immutable=1")
        yield conn
    finally:
        if conn is not None:
            with contextlib.suppress(Exception):
                conn.close()
        if tmp_dir is not None:
            shutil.rmtree(tmp_dir, ignore_errors=True)


def _sanitize_filename(raw_name: str, fallback_stem: str) -> str:
    leaf = Path(str(raw_name or "").replace("\\", "/")).name
    cleaned = _INVALID_FN_RE.sub("_", nfc(leaf)).strip(" .")
    p = Path(cleaned) if cleaned else Path(fallback_stem)
    stem, suffix = p.stem.strip(" ."), p.suffix[:16]
    if not stem or stem.upper() in _WIN_RESERVED:
        stem = f"{fallback_stem}_{stem}" if stem else fallback_stem
    return f"{stem[: max(16, 160 - len(suffix))]}{suffix}"


def _resolve_contained_rel(base: Path, rel: str) -> Path | None:
    if not rel:
        return None
    with contextlib.suppress(OSError, ValueError):
        base_res = base.resolve()
        cand = (base_res / rel).resolve()
        cand.relative_to(base_res)
        return cand
    return None


def _resolve_attachments_prefix(rel: str, zotero_dir: Path) -> Path | None:
    cand = _resolve_contained_rel(zotero_dir, rel)
    if cand is not None and cand.is_file():
        return cand
    alt = _resolve_contained_rel(zotero_dir / "attachments", rel)
    return alt if (alt is not None and alt.is_file()) else cand


def _resolve_file_uri(raw: str) -> Path | None:
    parsed = urllib.parse.urlparse(raw)
    if parsed.scheme.lower() != "file":
        return None
    netloc = urllib.parse.unquote(parsed.netloc or "")
    path_part = urllib.parse.unquote(parsed.path or "")
    if netloc and netloc.lower() != "localhost":
        fs_path = f"{netloc}{path_part}" if _WIN_DRIVE_NETLOC_RE.match(netloc) else f"//{netloc}{path_part}"
    else:
        fs_path = path_part[1:] if _WIN_DRIVE_URI_RE.match(path_part) else path_part
    if not fs_path:
        return None
    with contextlib.suppress(OSError):
        cand = Path(fs_path)
        return cand.resolve() if cand.is_absolute() else cand
    return None


def _resolve_attachment_path(raw_path: str, zotero_dir: Path, att_key: str) -> Path | None:
    raw = str(raw_path or "").strip()
    if not raw:
        return None
    if raw.startswith("storage:"):
        base = _resolve_contained_rel(zotero_dir / "storage", att_key) if att_key else None
        return _resolve_contained_rel(base, urllib.parse.unquote(raw[len("storage:") :]).lstrip("/\\")) if base is not None else None
    if raw.startswith("attachments:"):
        return _resolve_attachments_prefix(urllib.parse.unquote(raw[len("attachments:") :]).lstrip("/\\"), zotero_dir)
    if raw.lower().startswith("file://"):
        return _resolve_file_uri(raw)
    with contextlib.suppress(OSError):
        cand = Path(raw).expanduser()
        if cand.is_absolute() and cand.exists():
            return cand.resolve()
        cand_u = Path(urllib.parse.unquote(raw)).expanduser()
        return cand_u.resolve() if cand_u.is_absolute() else None
    return None


def _jail_destination(vault_root: Path, subdir_name: str, filename: str) -> Path:
    root_res = vault_root.expanduser().resolve()
    if not root_res.is_dir():
        raise PermissionError(f"Local vault root does not exist: {root_res}")
    dest_dir = root_res / subdir_name
    if dest_dir.is_symlink():
        raise PermissionError(f"Refusing symlinked vault subdirectory: {dest_dir}")
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest_dir_res = dest_dir.resolve()
    try:
        dest_dir_res.relative_to(root_res)
        dest = dest_dir_res / filename
        if dest.is_symlink():
            raise PermissionError(f"Refusing symlink overwrite inside vault: {dest}")
        dest_res = dest.resolve()
        dest_res.relative_to(dest_dir_res)
        return dest_res
    except ValueError as exc:
        raise PermissionError(f"Destination path escapes vault root: {filename}") from exc


def _query_batches(conn: sqlite3.Connection, sql_tpl: str, ids: Sequence[int]) -> list[sqlite3.Row]:
    rows: list[sqlite3.Row] = []
    for idx in range(0, len(ids), _SQL_BATCH_SIZE):
        batch = ids[idx : idx + _SQL_BATCH_SIZE]
        rows.extend(conn.execute(sql_tpl.format(ph=",".join("?" for _ in batch)), tuple(batch)).fetchall())
    return rows


def _load_label_map(conn: sqlite3.Connection, sql_tpl: str, ids: list[int], *, dedup: bool = True) -> dict[int, list[str]]:
    out: dict[int, list[str]] = {iid: [] for iid in ids}
    for r in _query_batches(conn, sql_tpl, ids):
        val = nfc(str(r[1] or "")).strip()
        if val and (not dedup or val not in out[int(r[0])]):
            out[int(r[0])].append(val)
    return out


def _build_citation_dict(fields: dict[str, str], authors: list[str], item_key: str) -> dict[str, Any]:
    title = nfc(fields.get("title", "")).strip()
    m_yr = _YEAR_RE.search(fields.get("date", ""))
    year = int(m_yr.group(1)) if m_yr else 0
    venue = next((nfc(fields[k]).strip() for k in _VENUE_FIELDS if fields.get(k, "").strip()), "")
    url = fields.get("url", "").strip()
    m_ax = _ARXIV_RE.search(f"{fields.get('archiveID', '')}\n{fields.get('extra', '')}\n{url}")
    cit: dict[str, Any] = {
        "cite_key": fields.get("citationKey", "").strip() or generate_citekey(authors, year, title or item_key),
        "doi": fields.get("DOI", "").strip(), "isbn": fields.get("ISBN", "").strip(),
        "arxiv_id": m_ax.group(1) if m_ax else "", "title": title, "authors": authors, "year": year,
        "venue": venue, "publisher": nfc(fields.get("publisher", "")).strip(), "url": url, "source_api": "zotero7",
    }
    cit["bibtex_raw"] = format_bibtex(cit)
    return cit


def _fetch_zotero_items(conn: sqlite3.Connection, zotero_dir: Path, opts: ZoteroImportOptions) -> tuple[list[dict[str, Any]], int]:
    tables = {str(r[0]) for r in conn.execute("SELECT name FROM sqlite_master WHERE type IN ('table', 'view')").fetchall()}
    fields_tbl = "fieldsCombined" if "fieldsCombined" in tables else "fields"
    if not {"items", "itemTypes", "itemData", "itemDataValues", fields_tbl}.issubset(tables):
        raise ValueError("Database does not contain required Zotero EAV tables.")
    clauses, params = [f"it.typeName NOT IN ({','.join('?' for _ in EXCLUDED_ITEM_TYPES)})"], list[Any](EXCLUDED_ITEM_TYPES)
    if "deletedItems" in tables:
        clauses.append("i.itemID NOT IN (SELECT itemID FROM deletedItems)")
    col_filters = [c.strip().lower() for c in opts.collection_filter if str(c).strip()]
    if col_filters and {"collections", "collectionItems"}.issubset(tables):
        ph = ",".join("?" for _ in col_filters)
        clauses.append(
            f"EXISTS (SELECT 1 FROM collectionItems ci JOIN collections c ON c.collectionID = ci.collectionID "
            f"WHERE ci.itemID = i.itemID AND LOWER(TRIM(c.collectionName)) IN ({ph}))"
        )
        params.extend(col_filters)
    params.append(max(1, int(opts.limit)))
    top_rows = conn.execute(
        f"SELECT i.itemID, i.key, it.typeName FROM items i JOIN itemTypes it ON it.itemTypeID = i.itemTypeID "
        f"WHERE {' AND '.join(clauses)} ORDER BY i.itemID ASC LIMIT ?",
        tuple(params),
    ).fetchall()
    if not top_rows:
        return [], 0
    item_ids = [int(r["itemID"]) for r in top_rows]
    fields_m: dict[int, dict[str, str]] = {iid: {} for iid in item_ids}
    for r in _query_batches(conn, f"SELECT d.itemID, f.fieldName, v.value FROM itemData d JOIN {fields_tbl} f ON f.fieldID = d.fieldID JOIN itemDataValues v ON v.valueID = d.valueID WHERE d.itemID IN ({{ph}})", item_ids):
        fields_m[int(r["itemID"])][str(r["fieldName"])] = str(r["value"] or "")
    empty_m: dict[int, list[str]] = {iid: [] for iid in item_ids}
    creators_m = _load_label_map(conn, "SELECT ic.itemID, TRIM(COALESCE(c.firstName, '') || ' ' || COALESCE(c.lastName, '')) FROM itemCreators ic JOIN creators c ON c.creatorID = ic.creatorID WHERE ic.itemID IN ({ph}) ORDER BY ic.itemID ASC, ic.orderIndex ASC", item_ids, dedup=False) if {"itemCreators", "creators"}.issubset(tables) else empty_m
    cols_m = _load_label_map(conn, "SELECT ci.itemID, c.collectionName FROM collectionItems ci JOIN collections c ON c.collectionID = ci.collectionID WHERE ci.itemID IN ({ph}) ORDER BY c.collectionName ASC", item_ids) if {"collectionItems", "collections"}.issubset(tables) else empty_m
    tags_m = _load_label_map(conn, "SELECT it.itemID, t.name FROM itemTags it JOIN tags t ON t.tagID = it.tagID WHERE it.itemID IN ({ph}) ORDER BY t.name ASC", item_ids) if {"itemTags", "tags"}.issubset(tables) else empty_m
    atts_m: dict[int, list[dict[str, Any]]] = {iid: [] for iid in item_ids}
    resolved_cnt = 0
    if "itemAttachments" in tables:
        del_sql = " AND a.itemID NOT IN (SELECT itemID FROM deletedItems)" if "deletedItems" in tables else ""
        for r in _query_batches(conn, f"SELECT a.parentItemID, i.key AS attKey, a.path, a.contentType FROM itemAttachments a JOIN items i ON i.itemID = a.itemID WHERE a.parentItemID IN ({{ph}}){del_sql}", item_ids):
            resolved = _resolve_attachment_path(str(r["path"] or ""), zotero_dir, str(r["attKey"] or ""))
            exists = bool(resolved is not None and resolved.is_file())
            resolved_cnt += int(exists)
            atts_m[int(r["parentItemID"])].append({"key": str(r["attKey"] or ""), "resolved_path": resolved, "exists": exists, "content_type": str(r["contentType"] or "")})
    return [
        {"item_id": int(r["itemID"]), "zotero_key": str(r["key"]), "item_type": str(r["typeName"]),
         "citation": _build_citation_dict(fields_m[int(r["itemID"])], creators_m[int(r["itemID"])], str(r["key"])),
         "collections": cols_m[int(r["itemID"])], "tags": tags_m[int(r["itemID"])], "attachments": atts_m[int(r["itemID"])]}
        for r in top_rows
    ], resolved_cnt


def _copy_item_pdfs(item: dict[str, Any], vault_root: Path) -> list[Path]:
    copied: list[Path] = []
    for att in item["attachments"]:
        src_p: Path | None = att["resolved_path"]
        if src_p is None or not src_p.is_file():
            continue
        if src_p.suffix.lower() != ".pdf" and "pdf" not in str(att.get("content_type") or "").lower():
            continue
        dest = _jail_destination(vault_root, "Zotero", _sanitize_filename(src_p.name, f"{item['zotero_key']}_{att['key']}"))
        if dest.exists() and dest.stat().st_size != src_p.stat().st_size:
            dest = _jail_destination(vault_root, "Zotero", f"{dest.stem}_{att['key']}{dest.suffix}")
        shutil.copyfile(src_p, dest)
        copied.append(dest)
    return copied


def import_zotero_library(ctx: VaultContext, opts: ZoteroImportOptions) -> dict[str, Any]:
    """Read a Zotero 7 library and optionally write citations, tags, and jailed PDFs into KAS."""
    if opts.attachment_mode not in {"link_metadata", "copy_into_vault"}:
        raise ValueError(f"Unsupported attachment_mode: {opts.attachment_mode}")
    db_path = Path(opts.zotero_db_path).expanduser().resolve()
    with _open_zotero_readonly(db_path) as zconn:
        items, attachments_resolved = _fetch_zotero_items(zconn, db_path.parent, opts)
    imported_citations = imported_tags = attachments_copied = 0
    if not opts.dry_run and items:
        vault_root = Path(ctx.root).expanduser().resolve() if (opts.attachment_mode == "copy_into_vault" and ctx.source_kind == "local" and ctx.root) else None
        with ctx.open_db() as db:
            astore = AcademicStore(db)
            for it in items:
                item_id = f"zotero:{it['zotero_key']}"
                if vault_root is not None:
                    copied = _copy_item_pdfs(it, vault_root)
                    attachments_copied += len(copied)
                    if copied:
                        primary = copied[0]
                        item_id = make_local_id(vault_root, primary)
                        db.upsert_item_delta({"id": item_id, "name": primary.name, "mimeType": "application/pdf", "size": int(primary.stat().st_size), "modifiedTime": now_utc_iso()}, f"{ctx.name}/Zotero")
                astore.upsert_citation(item_id, it["citation"])
                imported_citations += 1
                if it["tags"]:
                    astore.set_document_tags(item_id, it["tags"], replace=False)
                    db.set_document_tags(item_id, it["tags"], source="zotero", replace=False)
                    imported_tags += len(it["tags"])
    return {
        "ok": True, "dry_run": bool(opts.dry_run), "total_items": len(items),
        "imported_citations": imported_citations, "imported_tags": imported_tags,
        "collections": sorted({c for it in items for c in it["collections"]}),
        "attachments_resolved": attachments_resolved, "attachments_copied": attachments_copied,
        "items_preview": [
            {"zotero_key": it["zotero_key"], "item_type": it["item_type"], "title": it["citation"]["title"],
             "authors": it["citation"]["authors"], "year": it["citation"]["year"], "doi": it["citation"]["doi"],
             "cite_key": it["citation"]["cite_key"], "collections": it["collections"], "tags": it["tags"],
             "attachments": [str(a["resolved_path"]) for a in it["attachments"] if a["resolved_path"] is not None]}
            for it in items[:20]
        ],
    }


__all__ = ["EXCLUDED_ITEM_TYPES", "ZoteroImportOptions", "_open_zotero_readonly", "import_zotero_library"]

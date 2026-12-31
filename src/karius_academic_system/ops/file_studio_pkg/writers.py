"""Ghi tệp an toàn nguyên tử, Snapshot phiên bản, Undo Journal, đồng bộ FTS5 & Second Brain `.md` Auto-Link (KAS File Studio)."""

from __future__ import annotations

import contextlib
import csv
import difflib
import io
import os
import tempfile
import zipfile
from html import escape as html_escape
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from karius_academic_system import core as sc
from karius_academic_system.core.context import VaultContext
from karius_academic_system.core.models import UndoAction
from karius_academic_system.core.utils import now_stamp, now_utc_iso
from karius_academic_system.media import file_reader as fr
from karius_academic_system.ops.explorer import normalize_rel_path
from karius_academic_system.ops.explorer_ops import _validate_entry_name
from karius_academic_system.ops.file_studio_pkg.readers import (
    FILE_TEMPLATES,
    MARKDOWN_EXTS,
    MAX_DIFF_PREVIEW_CHARS,
    MAX_TABLE_ROWS,
    _apply_line_ending,
    _col_index_to_letters,
    _detect_editor_mode,
    _detect_line_ending,
    _read_docx_as_markdown,
    _read_xlsx_sheets,
    _resolve_vault_target,
    _ResolvedTarget,
    _sha256_bytes,
    revisions_dir,
)
from karius_academic_system.store.sqlite_store import StorageDB


def _build_sheet_xml(headers: List[str], rows: List[List[str]]) -> str:
    all_rows: List[List[str]] = []
    if headers:
        all_rows.append([str(h) for h in headers])
    all_rows.extend([[str(c) for c in r] for r in rows])
    xml_rows: List[str] = []
    for r_i, row_vals in enumerate(all_rows, start=1):
        c_xml = [
            f'<c r="{_col_index_to_letters(c_i)}{r_i}" t="inlineStr"><is><t>{html_escape(cell_val)}</t></is></c>'
            for c_i, cell_val in enumerate(row_vals, start=1)
        ]
        xml_rows.append(f'<row r="{r_i}">{"".join(c_xml)}</row>')
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f'<sheetData>{"".join(xml_rows)}</sheetData></worksheet>'
    )


def _write_xlsx_sheets(
    out_path: Path,
    sheets_payload: Dict[str, Tuple[List[str], List[List[str]]]],
) -> None:
    """Ghi tệp `.xlsx` hợp lệ bằng `openpyxl` hoặc bộ ghi OOXML ZIP thuần Python."""
    try:
        import openpyxl  # type: ignore

        wb = openpyxl.Workbook()
        first = True
        for sname, (headers, rows) in sheets_payload.items():
            ws = wb.active if first else wb.create_sheet(title=sname[:31] or "Sheet")
            if first:
                ws.title = sname[:31] or "Sheet1"
                first = False
            if headers:
                ws.append([str(h) for h in headers])
            for r in rows:
                ws.append([str(c) for c in r])
        wb.save(str(out_path))
        wb.close()
        return
    except ImportError:
        pass

    entries = list(sheets_payload.items()) or [("Sheet1", ([], []))]
    content_overrides = [
        '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
    ]
    wb_sheets_xml: List[str] = []
    wb_rels_xml: List[str] = []
    sheet_xml_files: Dict[str, str] = {}

    for idx, (sname, (headers, rows)) in enumerate(entries, start=1):
        safe_title = html_escape((sname or f"Sheet{idx}")[:31])
        content_overrides.append(
            f'<Override PartName="/xl/worksheets/sheet{idx}.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        )
        wb_sheets_xml.append(f'<sheet name="{safe_title}" sheetId="{idx}" r:id="rId{idx}"/>')
        wb_rels_xml.append(
            f'<Relationship Id="rId{idx}" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
            f'Target="worksheets/sheet{idx}.xml"/>'
        )
        sheet_xml_files[f"xl/worksheets/sheet{idx}.xml"] = _build_sheet_xml(headers, rows)

    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        f'{"".join(content_overrides)}</Types>'
    )
    root_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
        "</Relationships>"
    )
    workbook_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        f'<sheets>{"".join(wb_sheets_xml)}</sheets></workbook>'
    )
    workbook_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">{"".join(wb_rels_xml)}</Relationships>'
    )
    with zipfile.ZipFile(out_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types)
        zf.writestr("_rels/.rels", root_rels)
        zf.writestr("xl/workbook.xml", workbook_xml)
        zf.writestr("xl/_rels/workbook.xml.rels", workbook_rels)
        for fname, xbody in sheet_xml_files.items():
            zf.writestr(fname, xbody)


def _write_markdown_to_docx(md_text: str, out_path: Path, *, title: str = "", preset: str = "academic_vn") -> Dict[str, Any]:
    from karius_academic_system.studio.builders.docx_builder import build_docx, verify_docx
    from karius_academic_system.studio.core.ir import CanonicalDocument

    eff_preset = preset if preset in {"academic_vn", "report", "transcript", "minimal"} else "academic_vn"
    doc = CanonicalDocument.from_markdown(md_text or "", title=title or out_path.stem)
    build_docx(doc, out_path, preset=eff_preset, include_cover=False, include_toc=False)
    ver = verify_docx(out_path)
    return {"preset": eff_preset, "verified": bool(ver.get("ok")), "verify_detail": ver}


def _snapshot_revision(
    db: StorageDB,
    target: _ResolvedTarget,
    old_bytes: bytes,
    *,
    summary: str = "",
    diff_preview: str = "",
    encoding: str = "utf-8",
) -> Dict[str, Any]:
    rev_id = f"rev_{now_stamp()}_{os.urandom(6).hex()}"
    snap_path = revisions_dir() / f"{rev_id}{target.ext or '.bak'}"
    snap_path.write_bytes(old_bytes)
    sha = _sha256_bytes(old_bytes)
    now = now_utc_iso()
    with db._lock:
        db._conn.execute(
            "INSERT INTO file_revisions(rev_id, item_id, rel_path, sha256, size_bytes, mime_type, encoding, snapshot_path, summary, diff_preview, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (rev_id, target.item_id, target.rel_path, sha, len(old_bytes), target.mime_type, encoding, str(snap_path), summary[:240], diff_preview[:MAX_DIFF_PREVIEW_CHARS], now),
        )
        db._conn.commit()
    return {
        "rev_id": rev_id,
        "item_id": target.item_id,
        "rel_path": target.rel_path,
        "sha256": sha,
        "size_bytes": len(old_bytes),
        "snapshot_path": str(snap_path),
        "summary": summary,
        "created_at": now,
    }


def _atomic_write_target(target: _ResolvedTarget, new_bytes: bytes) -> str:
    """Ghi nguyên tử vào Local FS hoặc tải đè lên Cloud backend, trả về `item_id` sau lưu."""
    if target.is_local:
        target.local_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.local_path.with_name(f".{target.local_path.name}.kas_edit_{os.getpid()}.tmp")
        tmp.write_bytes(new_bytes)
        os.replace(tmp, target.local_path)
        return target.item_id

    target.local_path.parent.mkdir(parents=True, exist_ok=True)
    target.local_path.write_bytes(new_bytes)
    drv = sc.create_backend()
    if target.item_id:
        drv.update(target.item_id, target.local_path, mime_type=target.mime_type)
        return target.item_id
    new_id = drv.upload(target.local_path, target.parent_id or VaultContext.active().root_id, mime_type=target.mime_type)
    target.item_id = new_id
    return new_id


def _sync_markdown_note_to_kg(db: StorageDB, target: _ResolvedTarget, doc_uid: str, md_text: str) -> Optional[str]:
    """Tự động đồng bộ siêu dữ liệu ghi chú & `[[wikilinks]]` vào `notes`/`knowledge_links` khi lưu tệp `.md` trong kho."""
    if target.ext not in MARKDOWN_EXTS or not target.rel_path:
        return None
    try:
        if target.is_local and target.vault_root is not None:
            resolved_root = target.vault_root.resolve()
            resolved_file = target.local_path.resolve()
            if not resolved_file.is_relative_to(resolved_root):
                return None

        from karius_academic_system.ops.kg.parser import parse_yaml_frontmatter
        from karius_academic_system.ops.knowledge_graph import KnowledgeGraphEngine

        fm, _ = parse_yaml_frontmatter(md_text or "")
        title = str(fm.get("title") or "").strip() or Path(target.name).stem
        folder_path = target.rel_path.rsplit("/", 1)[0] if "/" in target.rel_path else ""

        with db._lock:
            row = db._conn.execute(
                "SELECT note_id FROM notes WHERE obsidian_rel_path = ? OR (doc_uid != '' AND doc_uid = ?) LIMIT 1",
                (target.rel_path, doc_uid),
            ).fetchone()
        existing_id = str(row["note_id"]) if row else None

        kg = KnowledgeGraphEngine(db)
        note = kg.upsert_note(
            title,
            md_text or "",
            doc_uid_or_item_id=doc_uid,
            folder_path=folder_path,
            obsidian_rel_path=target.rel_path,
            note_id=existing_id,
        )
        return str(note.get("note_id") or "")
    except Exception:
        return None


def _post_write_index_sync(target: _ResolvedTarget, new_bytes: bytes, extracted_text: str = "") -> str:
    """Cập nhật tức thì bản ghi `items`, `documents`, `doc_chunks`/FTS5 & Second Brain `.md` sau khi lưu tệp."""
    now = now_utc_iso()
    root_name = VaultContext.active().name or (target.vault_root.name if target.vault_root else "Kho")
    rel_parent = target.rel_path.rsplit("/", 1)[0] if "/" in target.rel_path else ""
    full_parent = f"{root_name}/{rel_parent}" if rel_parent else root_name
    sha = _sha256_bytes(new_bytes)

    with StorageDB() as db:
        with db._lock:
            db._conn.execute(
                "INSERT INTO items(id, parent_path, name, name_ascii, mime_type, size, modified_time, extra_json) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, '{}') "
                "ON CONFLICT(id) DO UPDATE SET parent_path=excluded.parent_path, name=excluded.name, "
                "name_ascii=excluded.name_ascii, mime_type=excluded.mime_type, size=excluded.size, "
                "modified_time=excluded.modified_time",
                (target.item_id, full_parent, target.name, sc.strip_accents(target.name).lower(), target.mime_type, len(new_bytes), now),
            )
            db._conn.commit()
        doc_uid = db.ensure_doc_uid(target.item_id)
        with db._lock:
            db._conn.execute(
                "UPDATE documents SET size = ?, modified_time = ?, sha256 = ?, updated_at = ? WHERE doc_uid = ?",
                (len(new_bytes), now, sha, now, doc_uid),
            )
            db._conn.commit()
        if extracted_text:
            with contextlib.suppress(Exception):
                fr.index_text_into_db(target.item_id, extracted_text, db=db)
        if target.ext in MARKDOWN_EXTS:
            md_body = extracted_text
            if not md_body and new_bytes:
                md_body, _ = fr.decode_bytes_smart(new_bytes)
            _sync_markdown_note_to_kg(db, target, doc_uid, md_body)
        return doc_uid


def _build_new_file_bytes(
    target: _ResolvedTarget,
    eff_content: str,
    *,
    headers: Optional[Sequence[str]],
    rows: Optional[Sequence[Sequence[Any]]],
    docx_preset: str,
) -> Tuple[bytes, str]:
    ext = target.ext
    if ext == ".docx":
        with tempfile.TemporaryDirectory() as td:
            tmp_docx = Path(td) / target.name
            _write_markdown_to_docx(eff_content or f"# {target.local_path.stem}\n", tmp_docx, title=target.local_path.stem, preset=docx_preset)
            return tmp_docx.read_bytes(), eff_content
    if ext == ".xlsx":
        hdrs = [str(h) for h in headers] if headers is not None else []
        rws = [[str(c) for c in r] for r in rows] if rows is not None else []
        if not hdrs and not rws and eff_content:
            parsed_csv = list(csv.reader(io.StringIO(eff_content)))
            if parsed_csv:
                hdrs, rws = parsed_csv[0], parsed_csv[1:]
        with tempfile.TemporaryDirectory() as td:
            tmp_xlsx = Path(td) / target.name
            _write_xlsx_sheets(tmp_xlsx, {"Sheet1": (hdrs, rws)})
            raw = tmp_xlsx.read_bytes()
        return raw, "\n".join(["\t".join(hdrs), *("\t".join(r) for r in rws)])
    if ext in {".csv", ".tsv"} and (headers is not None or rows is not None):
        buf = io.StringIO()
        w = csv.writer(buf, delimiter="\t" if ext == ".tsv" else ",", lineterminator="\n")
        if headers:
            w.writerow([str(h) for h in headers])
        for r in rows or []:
            w.writerow([str(c) for c in r])
        txt = buf.getvalue()
        return txt.encode("utf-8"), txt
    return eff_content.encode("utf-8"), eff_content


def create_file_document(
    rel_path: str,
    *,
    content: Optional[str] = None,
    template: str = "",
    headers: Optional[Sequence[str]] = None,
    rows: Optional[Sequence[Sequence[Any]]] = None,
    docx_preset: str = "academic_vn",
    overwrite: bool = False,
) -> Dict[str, Any]:
    """Tạo tệp tin mới trong kho kèm Undo Journal và đồng bộ FTS5/Second Brain."""
    norm_rel = normalize_rel_path(rel_path)
    if not norm_rel:
        raise ValueError("Đường dẫn tệp mới không được để trống.")
    _validate_entry_name(norm_rel.rsplit("/", 1)[-1])

    target = _resolve_vault_target(path=norm_rel, must_exist=False)
    if target.is_local and target.local_path.exists() and not overwrite:
        raise FileExistsError(f"Tệp đã tồn tại: `{norm_rel}` (dùng `overwrite=True` nếu muốn ghi đè).")

    eff_content = content
    if eff_content is None and template:
        tpl = next((t for t in FILE_TEMPLATES if t["id"] == template.strip().lower()), None)
        if tpl:
            eff_content = str(tpl["content"])
    new_bytes, extracted_for_fts = _build_new_file_bytes(
        target, eff_content or "", headers=headers, rows=rows, docx_preset=docx_preset
    )
    new_id = _atomic_write_target(target, new_bytes)
    doc_uid = _post_write_index_sync(target, new_bytes, extracted_text=extracted_for_fts)

    with StorageDB() as db:
        undo_bid = db.record_undo_batch(
            "file_create",
            [UndoAction(op="file_create", item_id=new_id, new_name=target.name, path=target.rel_path, extra={"local_path": str(target.local_path) if target.is_local else "", "mime_type": target.mime_type})],
            description=f"File Studio: Tạo tệp `{target.rel_path}`",
            batch_id=f"file_create_{now_stamp()}_{os.urandom(4).hex()}",
        )
    return {
        "ok": True,
        "created": True,
        "item_id": new_id,
        "doc_uid": doc_uid,
        "path": target.rel_path,
        "name": target.name,
        "size": len(new_bytes),
        "sha256": _sha256_bytes(new_bytes),
        "undo_batch_id": undo_bid,
    }


def _unified_diff_preview(old_txt: str, new_txt: str, label: str) -> str:
    return "".join(
        difflib.unified_diff(old_txt.splitlines(True), new_txt.splitlines(True), fromfile=f"a/{label}", tofile=f"b/{label}", n=2)
    )[:MAX_DIFF_PREVIEW_CHARS]


def _prepare_saved_payload(
    target: _ResolvedTarget,
    old_bytes: bytes,
    mode: str,
    *,
    content: Optional[str],
    headers: Optional[Sequence[str]],
    rows: Optional[Sequence[Sequence[Any]]],
    sheet_name: str,
    docx_preset: str,
    line_ending: str,
) -> Tuple[bytes, str, str, str]:
    if mode == "docx":
        old_md = _read_docx_as_markdown(target.local_path)["markdown"]
        new_md = content if content is not None else old_md
        with tempfile.TemporaryDirectory() as td:
            tmp_docx = Path(td) / target.name
            if not _write_markdown_to_docx(new_md, tmp_docx, title=target.local_path.stem, preset=docx_preset)["verified"]:
                raise RuntimeError("Kiểm định toàn vẹn OOXML `.docx` thất bại.")
            return tmp_docx.read_bytes(), new_md, _unified_diff_preview(old_md, new_md, target.rel_path), "utf-8"

    if mode == "table" and target.ext == ".xlsx":
        cur_meta = _read_xlsx_sheets(target.local_path, sheet_name=sheet_name, max_rows=MAX_TABLE_ROWS)
        sheets_map = {s_nm: (_read_xlsx_sheets(target.local_path, sheet_name=s_nm, max_rows=MAX_TABLE_ROWS)["headers"], _read_xlsx_sheets(target.local_path, sheet_name=s_nm, max_rows=MAX_TABLE_ROWS)["rows"]) for s_nm in cur_meta["sheets"]}
        active_s = sheet_name or cur_meta["active_sheet"] or "Sheet1"
        new_hdrs = [str(h) for h in headers] if headers is not None else sheets_map.get(active_s, ([], []))[0]
        new_rows = [[str(c) for c in r] for r in rows] if rows is not None else sheets_map.get(active_s, ([], []))[1]
        old_csv = "\n".join([",".join(sheets_map.get(active_s, ([], []))[0]), *(",".join(r) for r in sheets_map.get(active_s, ([], []))[1])])
        new_csv = "\n".join([",".join(new_hdrs), *(",".join(r) for r in new_rows)])
        sheets_map[active_s] = (new_hdrs, new_rows)
        with tempfile.TemporaryDirectory() as td:
            tmp_xlsx = Path(td) / target.name
            _write_xlsx_sheets(tmp_xlsx, sheets_map)
            return tmp_xlsx.read_bytes(), new_csv, _unified_diff_preview(old_csv, new_csv, active_s), "utf-8"

    if mode == "table" and target.ext in {".csv", ".tsv"} and (headers is not None or rows is not None):
        old_txt, enc = fr.decode_bytes_smart(old_bytes)
        buf = io.StringIO()
        w = csv.writer(buf, delimiter="\t" if target.ext == ".tsv" else ",", lineterminator="\n")
        if headers is not None:
            w.writerow([str(h) for h in headers])
        for r in rows or []:
            w.writerow([str(c) for c in r])
        new_txt = _apply_line_ending(buf.getvalue(), line_ending, _detect_line_ending(old_txt))
        return new_txt.encode("utf-8"), new_txt, _unified_diff_preview(old_txt, new_txt, target.rel_path), enc

    if content is None:
        raise ValueError("Thiếu nội dung `content` để lưu.")
    old_txt, enc = fr.decode_bytes_smart(old_bytes)
    new_txt = _apply_line_ending(content, line_ending, _detect_line_ending(old_txt))
    return new_txt.encode("utf-8"), new_txt, _unified_diff_preview(old_txt, new_txt, target.rel_path), enc


def save_file_document(
    *,
    item_id: str = "",
    path: str = "",
    content: Optional[str] = None,
    headers: Optional[Sequence[str]] = None,
    rows: Optional[Sequence[Sequence[Any]]] = None,
    sheet_name: str = "",
    docx_preset: str = "academic_vn",
    line_ending: str = "preserve",
    expected_sha256: str = "",
    force: bool = False,
    summary: str = "",
) -> Dict[str, Any]:
    """Lưu chỉnh sửa tệp an toàn (Kiểm tra xung đột SHA-256 -> Snapshot -> Ghi nguyên tử -> Undo Journal -> FTS5 + KG)."""
    target = _resolve_vault_target(item_id=item_id, path=path, must_exist=True)
    old_bytes = target.local_path.read_bytes()
    cur_sha = _sha256_bytes(old_bytes)
    mode, editable = _detect_editor_mode(target.ext, target.mime_type, old_bytes[:4096])
    if not editable:
        raise ValueError(f"Định dạng `{target.ext or target.mime_type}` hiện ở chế độ chỉ đọc; hãy dùng tính năng Chuyển đổi sang Markdown/DOCX để chỉnh sửa.")

    if expected_sha256 and not force and expected_sha256.strip().lower() != cur_sha.lower():
        return {
            "ok": False,
            "conflict": True,
            "detail": "Tệp đã bị thay đổi bên ngoài kể từ lúc mở. Hãy xem Diff hoặc bật Lưu ghi đè (Force).",
            "expected_sha256": expected_sha256,
            "current_sha256": cur_sha,
        }

    new_bytes, extracted_for_fts, diff_preview, enc = _prepare_saved_payload(
        target, old_bytes, mode,
        content=content, headers=headers, rows=rows, sheet_name=sheet_name,
        docx_preset=docx_preset, line_ending=line_ending,
    )
    new_sha = _sha256_bytes(new_bytes)
    if new_sha == cur_sha:
        return {"ok": True, "unchanged": True, "item_id": target.item_id, "path": target.rel_path, "sha256": new_sha, "size": len(new_bytes)}

    with StorageDB() as db:
        snap = _snapshot_revision(db, target, old_bytes, summary=summary or f"Lưu chỉnh sửa {target.name}", diff_preview=diff_preview, encoding=enc)

    _atomic_write_target(target, new_bytes)
    doc_uid = _post_write_index_sync(target, new_bytes, extracted_text=extracted_for_fts)

    with StorageDB() as db:
        undo_bid = db.record_undo_batch(
            "file_edit",
            [
                UndoAction(
                    op="file_edit",
                    item_id=target.item_id,
                    old_name=target.name,
                    new_name=target.name,
                    path=target.rel_path,
                    extra={"snapshot_path": snap["snapshot_path"], "rev_id": snap["rev_id"], "local_path": str(target.local_path) if target.is_local else "", "mime_type": target.mime_type},
                )
            ],
            description=f"File Studio: Chỉnh sửa `{target.rel_path}` (snapshot {snap['rev_id']})",
            batch_id=f"file_edit_{now_stamp()}_{os.urandom(4).hex()}",
        )

    return {
        "ok": True,
        "unchanged": False,
        "item_id": target.item_id,
        "doc_uid": doc_uid,
        "path": target.rel_path,
        "name": target.name,
        "size": len(new_bytes),
        "size_human": sc.human_size(len(new_bytes)),
        "sha256": new_sha,
        "prev_sha256": cur_sha,
        "revision": snap,
        "undo_batch_id": undo_bid,
        "diff_preview": diff_preview,
    }


def restore_file_revision(rev_id: str) -> Dict[str, Any]:
    """Khôi phục tệp về phiên bản snapshot đã chọn (tự động chụp snapshot bản hiện tại trước khi khôi phục)."""
    with StorageDB() as db:
        row = db._conn.execute("SELECT * FROM file_revisions WHERE rev_id = ?", (rev_id,)).fetchone()
    if not row:
        return {"ok": False, "error": f"Không tìm thấy phiên bản `{rev_id}`."}
    snap_p = Path(str(row["snapshot_path"]))
    if not snap_p.is_file():
        return {"ok": False, "error": f"Tệp snapshot đã bị thiếu trên đĩa: `{snap_p}`."}

    restore_bytes = snap_p.read_bytes()
    target = _resolve_vault_target(item_id=str(row["item_id"]), path=str(row["rel_path"]), must_exist=False)
    if target.is_local and target.local_path.is_file():
        cur_bytes = target.local_path.read_bytes()
        with StorageDB() as db:
            _snapshot_revision(db, target, cur_bytes, summary=f"Sao lưu tự động trước khi khôi phục {rev_id}")

    _atomic_write_target(target, restore_bytes)
    extracted = ""
    if b"\x00" not in restore_bytes[:2048]:
        extracted, _ = fr.decode_bytes_smart(restore_bytes[: 512 * 1024])
    _post_write_index_sync(target, restore_bytes, extracted_text=extracted)
    return {
        "ok": True,
        "restored_from": rev_id,
        "path": target.rel_path,
        "item_id": target.item_id,
        "size": len(restore_bytes),
        "sha256": _sha256_bytes(restore_bytes),
    }

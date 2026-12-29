"""Diff thống nhất, Tìm & Thay thế (Regex), Kiểm cú pháp/Định dạng, Chuyển đổi định dạng & CLI `kas file` (KAS File Studio)."""

from __future__ import annotations

import argparse
import ast
import configparser
import csv
import difflib
import io
import json
import re
import tempfile
import xml.dom.minidom
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from karius_academic_system.media import file_reader as fr
from karius_academic_system.ops.explorer import normalize_rel_path
from karius_academic_system.ops.file_studio_pkg.readers import (
    LANGUAGE_BY_EXT,
    MAX_EDIT_TEXT_BYTES,
    MAX_TABLE_ROWS,
    _detect_editor_mode,
    _read_csv_table,
    _read_docx_as_markdown,
    _read_epub_chapters,
    _read_pptx_slides,
    _read_xlsx_sheets,
    _resolve_vault_target,
    list_file_revisions,
    open_file_document,
)
from karius_academic_system.ops.file_studio_pkg.writers import (
    create_file_document,
    restore_file_revision,
    save_file_document,
)


def validate_and_format_content(content: str, *, ext: str = "", action: str = "validate") -> Dict[str, Any]:
    """Kiểm tra cú pháp & tự động định dạng / thu gọn nội dung tệp văn bản có cấu trúc."""
    e = (ext or "").lower()
    if e and not e.startswith("."):
        e = "." + e
    act = (action or "validate").lower()
    text = content or ""

    if e in {".json", ".canvas"}:
        try:
            parsed = json.loads(text)
            out_txt = json.dumps(parsed, ensure_ascii=False, separators=(",", ":")) if act == "minify" else json.dumps(parsed, ensure_ascii=False, indent=2) + "\n"
            extra = {}
            if e == ".canvas" and isinstance(parsed, dict):
                extra["nodes"] = len(parsed.get("nodes") or [])
                extra["edges"] = len(parsed.get("edges") or [])
            return {"ok": True, "valid": True, "language": "json", "formatted": out_txt, "message": "JSON hợp lệ 100%.", "meta": extra}
        except json.JSONDecodeError as exc:
            return {"ok": True, "valid": False, "language": "json", "error": f"Dòng {exc.lineno}, cột {exc.colno}: {exc.msg}"}

    if e in {".xml", ".svg"}:
        try:
            ET.fromstring(text.encode("utf-8"))
            if act in {"format", "minify"}:
                dom = xml.dom.minidom.parseString(text.encode("utf-8"))
                if act == "minify":
                    out_txt = re.sub(r">\s+<", "><", dom.toxml())
                else:
                    pretty = dom.toprettyxml(indent="  ")
                    out_txt = "\n".join(ln for ln in pretty.splitlines() if ln.strip()) + "\n"
            else:
                out_txt = text
            return {"ok": True, "valid": True, "language": "xml", "formatted": out_txt, "message": "XML hợp lệ 100%."}
        except Exception as exc:
            return {"ok": True, "valid": False, "language": "xml", "error": f"Lỗi cú pháp XML: {exc}"}

    if e == ".py":
        try:
            tree = ast.parse(text)
            funcs = sum(1 for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)))
            classes = sum(1 for n in ast.walk(tree) if isinstance(n, ast.ClassDef))
            return {
                "ok": True,
                "valid": True,
                "language": "python",
                "formatted": text,
                "message": f"Python AST hợp lệ ({classes} lớp, {funcs} hàm).",
            }
        except SyntaxError as exc:
            return {"ok": True, "valid": False, "language": "python", "error": f"Dòng {exc.lineno}: {exc.msg}"}

    if e in {".ini", ".cfg"}:
        cp = configparser.ConfigParser()
        try:
            cp.read_string(text)
            return {"ok": True, "valid": True, "language": "ini", "formatted": text, "message": f"INI hợp lệ ({len(cp.sections())} mục)."}
        except Exception as exc:
            return {"ok": True, "valid": False, "language": "ini", "error": f"Lỗi INI: {exc}"}

    if e in {".csv", ".tsv"}:
        delim = "\t" if e == ".tsv" else ","
        try:
            rows = list(csv.reader(io.StringIO(text), delimiter=delim))
            buf = io.StringIO()
            w = csv.writer(buf, delimiter=delim, lineterminator="\n")
            for r in rows:
                w.writerow([c.strip() for c in r])
            return {
                "ok": True,
                "valid": True,
                "language": "tsv" if e == ".tsv" else "csv",
                "formatted": buf.getvalue(),
                "message": f"Bảng hợp lệ ({len(rows)} dòng).",
            }
        except Exception as exc:
            return {"ok": True, "valid": False, "language": "csv", "error": f"Lỗi bảng: {exc}"}

    if e in {".yaml", ".yml"}:
        bad_tabs = [i + 1 for i, ln in enumerate(text.splitlines()) if "\t" in ln[: len(ln) - len(ln.lstrip())]]
        if bad_tabs:
            return {"ok": True, "valid": False, "language": "yaml", "error": f"YAML không được thụt lề bằng ký tự Tab (dòng {bad_tabs[:5]})."}
        cleaned = "\n".join(ln.rstrip() for ln in text.splitlines()) + ("\n" if text else "")
        return {"ok": True, "valid": True, "language": "yaml", "formatted": cleaned, "message": "Cú pháp thụt lề YAML hợp lệ."}

    # Markdown / văn bản thuần: chuẩn hóa khoảng trắng thừa cuối dòng
    cleaned = "\n".join(ln.rstrip() for ln in text.splitlines()) + ("\n" if text.strip() else "")
    return {"ok": True, "valid": True, "language": LANGUAGE_BY_EXT.get(e, "plaintext"), "formatted": cleaned, "message": "Đã chuẩn hóa khoảng trắng cuối dòng."}


def diff_file_document(*, item_id: str = "", path: str = "", proposed_content: str = "") -> Dict[str, Any]:
    """Tính toán Diff thống nhất giữa bản đang lưu trên đĩa và nội dung dự kiến lưu."""
    target = _resolve_vault_target(item_id=item_id, path=path, must_exist=True)
    if target.ext == ".docx":
        cur_text = _read_docx_as_markdown(target.local_path)["markdown"]
    else:
        cur_text, _ = fr.decode_bytes_smart(target.local_path.read_bytes()[:MAX_EDIT_TEXT_BYTES])
    cur_norm = cur_text.replace("\r\n", "\n")
    prop_norm = (proposed_content or "").replace("\r\n", "\n")
    diff_lines = list(
        difflib.unified_diff(
            cur_norm.splitlines(keepends=True),
            prop_norm.splitlines(keepends=True),
            fromfile=f"a/{target.rel_path}",
            tofile=f"b/{target.rel_path}",
            n=3,
        )
    )
    added = sum(1 for ln in diff_lines if ln.startswith("+") and not ln.startswith("+++"))
    removed = sum(1 for ln in diff_lines if ln.startswith("-") and not ln.startswith("---"))
    return {
        "ok": True,
        "path": target.rel_path,
        "has_changes": bool(diff_lines),
        "added_lines": added,
        "removed_lines": removed,
        "diff": "".join(diff_lines),
    }


def _search_paged_sections(
    sections: Sequence[Tuple[str, int, str]],
    pat: re.Pattern[str],
    cap: int,
) -> List[Dict[str, Any]]:
    matches: List[Dict[str, Any]] = []
    for locator, page_num, text in sections:
        for m in pat.finditer(text):
            s = max(0, m.start() - 60)
            e = min(len(text), m.end() + 90)
            matches.append({"locator": locator, "page": page_num, "snippet": text[s:e].replace("\n", " ")})
            if len(matches) >= cap:
                return matches
    return matches


def search_in_file(
    *,
    item_id: str = "",
    path: str = "",
    query: str = "",
    regex: bool = False,
    case_sensitive: bool = False,
    limit: int = 120,
) -> Dict[str, Any]:
    """Tìm kiếm trong nội dung tệp (trả chính xác số dòng / trang PDF / chương EPUB / slide PPTX)."""
    q = str(query or "")
    if not q:
        return {"ok": False, "error": "Thiếu từ khóa tìm kiếm `query`."}
    target = _resolve_vault_target(item_id=item_id, path=path, must_exist=True)
    flags = 0 if case_sensitive else re.IGNORECASE
    try:
        pat = re.compile(q if regex else re.escape(q), flags)
    except re.error as exc:
        return {"ok": False, "error": f"Biểu thức chính quy không hợp lệ: {exc}"}

    cap = max(1, min(500, int(limit)))
    mode, _ = _detect_editor_mode(target.ext, target.mime_type, target.local_path.read_bytes()[:4096])

    if mode == "ebook" and target.ext == ".epub":
        ep = _read_epub_chapters(target.local_path, chapter=1)
        sections = [(f"Chương {ch['index']}: {ch['title']}", ch["index"], ch["text"]) for ch in ep["all_chapters"]]
        matches = _search_paged_sections(sections, pat, cap)
        return {"ok": True, "query": q, "count": len(matches), "matches": matches}

    if mode == "pptx":
        px = _read_pptx_slides(target.local_path, slide=1)
        sections = [(f"Slide {sl['index']}", sl["index"], sl["text"]) for sl in px["all_slides"]]
        matches = _search_paged_sections(sections, pat, cap)
        return {"ok": True, "query": q, "count": len(matches), "matches": matches}

    if mode == "pdf":
        rec = fr.read_pdf_file(target.local_path, max_pages=100, enable_ocr=False)
        sections = [(f"Trang {i}", i, ptxt) for i, ptxt in enumerate(str(rec.get("text") or "").split("\f"), start=1)]
        matches = _search_paged_sections(sections, pat, cap)
        return {"ok": True, "query": q, "count": len(matches), "matches": matches}

    # Văn bản / Markdown / Code / DOCX / CSV / XLSX
    if mode == "docx":
        text = _read_docx_as_markdown(target.local_path)["markdown"]
    elif mode == "table" and target.ext == ".xlsx":
        tb = _read_xlsx_sheets(target.local_path, max_rows=MAX_TABLE_ROWS)
        text = "\n".join(["\t".join(tb["headers"]), *("\t".join(r) for r in tb["rows"])])
    else:
        text, _ = fr.decode_bytes_smart(target.local_path.read_bytes()[:MAX_EDIT_TEXT_BYTES])

    text_matches: List[Dict[str, Any]] = []
    for ln_no, line in enumerate(text.splitlines(), start=1):
        for m in pat.finditer(line):
            text_matches.append(
                {
                    "line": ln_no,
                    "col": m.start() + 1,
                    "match": m.group(0),
                    "locator": f"Dòng {ln_no}:{m.start() + 1}",
                    "snippet": line.strip()[:220],
                }
            )
            if len(text_matches) >= cap:
                return {"ok": True, "query": q, "count": len(text_matches), "matches": text_matches}

    return {"ok": True, "query": q, "count": len(text_matches), "matches": text_matches}


def replace_in_file(
    *,
    item_id: str = "",
    path: str = "",
    find: str = "",
    replace: str = "",
    regex: bool = False,
    case_sensitive: bool = False,
    expected_sha256: str = "",
    force: bool = False,
    dry_run: bool = True,
) -> Dict[str, Any]:
    """Tìm & thay thế hàng loạt trong tệp (hỗ trợ Regex, xem trước Diff khi `dry_run=True` hoặc lưu kèm Snapshot)."""
    if not find:
        return {"ok": False, "error": "Chuỗi cần tìm `find` không được để trống."}
    target = _resolve_vault_target(item_id=item_id, path=path, must_exist=True)
    mode, editable = _detect_editor_mode(target.ext, target.mime_type, target.local_path.read_bytes()[:4096])
    if not editable or (mode == "table" and target.ext == ".xlsx"):
        return {"ok": False, "error": f"Tìm & thay thế hàng loạt chưa hỗ trợ định dạng `{target.ext}`."}

    flags = 0 if case_sensitive else re.IGNORECASE
    try:
        pat = re.compile(find if regex else re.escape(find), flags)
    except re.error as exc:
        return {"ok": False, "error": f"Biểu thức chính quy không hợp lệ: {exc}"}

    cur_text = _read_docx_as_markdown(target.local_path)["markdown"] if mode == "docx" else fr.decode_bytes_smart(target.local_path.read_bytes()[:MAX_EDIT_TEXT_BYTES])[0]
    new_text, count = pat.subn(replace if regex else (lambda _m: replace), cur_text)
    diff_res = diff_file_document(item_id=target.item_id, path=target.rel_path, proposed_content=new_text)

    if dry_run or count == 0:
        return {
            "ok": True,
            "dry_run": True,
            "replacements": count,
            "path": target.rel_path,
            "diff": diff_res["diff"],
            "added_lines": diff_res["added_lines"],
            "removed_lines": diff_res["removed_lines"],
        }

    saved = save_file_document(
        item_id=target.item_id,
        path=target.rel_path,
        content=new_text,
        expected_sha256=expected_sha256,
        force=force,
        summary=f"Thay thế {count} vị trí (`{find[:30]}` → `{replace[:30]}`)",
    )
    saved["replacements"] = count
    saved["dry_run"] = False
    return saved


def convert_file_format(
    *,
    item_id: str = "",
    path: str = "",
    target_format: str = "md",
    output_path: str = "",
    docx_preset: str = "academic_vn",
) -> Dict[str, Any]:
    """Chuyển đổi 1 chạm giữa các định dạng tệp học thuật (`md↔docx`, `md→html`, `csv↔tsv↔xlsx↔json`, `pdf/epub/pptx→md`)."""
    fmt = target_format.strip().lower().lstrip(".")
    if fmt not in {"md", "docx", "html", "csv", "tsv", "xlsx", "json", "txt"}:
        return {"ok": False, "error": f"Định dạng đích không hỗ trợ: `{fmt}`."}

    target = _resolve_vault_target(item_id=item_id, path=path, must_exist=True)
    parent_rel = target.rel_path.rsplit("/", 1)[0] if "/" in target.rel_path else ""
    stem = target.local_path.stem
    dest_rel = normalize_rel_path(output_path) if output_path else (f"{parent_rel}/{stem}.{fmt}" if parent_rel else f"{stem}.{fmt}")
    if dest_rel == target.rel_path:
        dest_rel = f"{parent_rel}/{stem}_converted.{fmt}" if parent_rel else f"{stem}_converted.{fmt}"

    # 1. Trích nội dung nguồn chuẩn hóa
    mode, _ = _detect_editor_mode(target.ext, target.mime_type, target.local_path.read_bytes()[:4096])
    src_text = ""
    src_headers: Optional[List[str]] = None
    src_rows: Optional[List[List[str]]] = None

    if mode == "docx":
        src_text = _read_docx_as_markdown(target.local_path)["markdown"]
    elif mode == "table":
        tb = _read_xlsx_sheets(target.local_path, max_rows=MAX_TABLE_ROWS) if target.ext == ".xlsx" else _read_csv_table(target.local_path, ext=target.ext, max_rows=MAX_TABLE_ROWS)
        src_headers = tb["headers"]
        src_rows = tb["rows"]
        src_text = "\n".join(
            [
                "| " + " | ".join(src_headers) + " |",
                "| " + " | ".join(["---"] * len(src_headers)) + " |",
                *("| " + " | ".join(r) + " |" for r in src_rows),
            ]
        )
    elif mode == "pdf":
        rec = fr.read_pdf_file(target.local_path, max_pages=100, enable_ocr=False)
        src_text = f"# {stem}\n\n" + str(rec.get("text") or "").replace("\f", "\n\n---\n\n")
    elif mode == "ebook" and target.ext == ".epub":
        ep = _read_epub_chapters(target.local_path, chapter=1)
        src_text = f"# {ep['metadata'].get('title') or stem}\n\n" + "\n\n".join(f"## {c['title']}\n\n{c['text']}" for c in ep["all_chapters"])
    elif mode == "pptx":
        px = _read_pptx_slides(target.local_path, slide=1)
        src_text = f"# {stem}\n\n" + "\n\n".join(f"## Slide {s['index']}: {s['title']}\n\n{s['text']}" for s in px["all_slides"])
    else:
        src_text, _ = fr.decode_bytes_smart(target.local_path.read_bytes()[:MAX_EDIT_TEXT_BYTES])

    # 2. Ghi ra định dạng đích
    if fmt == "html":
        from karius_academic_system.studio.builders.markup_builder import build_html
        from karius_academic_system.studio.core.ir import CanonicalDocument

        doc = CanonicalDocument.from_markdown(src_text, title=stem)
        with tempfile.TemporaryDirectory() as td:
            tmp_h = Path(td) / f"{stem}.html"
            build_html(doc, tmp_h, embed_images=False)
            html_content = tmp_h.read_text(encoding="utf-8")
        res = create_file_document(dest_rel, content=html_content, overwrite=True)
    elif fmt == "json" and src_headers is not None and src_rows is not None:
        records = [{src_headers[i]: (r[i] if i < len(r) else "") for i in range(len(src_headers))} for r in src_rows]
        res = create_file_document(dest_rel, content=json.dumps(records, ensure_ascii=False, indent=2) + "\n", overwrite=True)
    elif fmt in {"csv", "tsv", "xlsx"} and src_headers is not None and src_rows is not None:
        res = create_file_document(dest_rel, headers=src_headers, rows=src_rows, overwrite=True)
    elif fmt == "docx":
        res = create_file_document(dest_rel, content=src_text, docx_preset=docx_preset, overwrite=True)
    else:
        res = create_file_document(dest_rel, content=src_text, overwrite=True)

    res["source_path"] = target.rel_path
    res["target_format"] = fmt
    return res


# ============================================================================
# CLI `kas file` / `kas tep`
# ============================================================================
def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(
        prog="kas file",
        description="KAS File Studio — Đọc, chỉnh sửa, tìm/thay thế, định dạng, quản lý lịch sử phiên bản & chuyển đổi tệp đa định dạng.",
    )
    sub = ap.add_subparsers(dest="action", required=True)

    p_open = sub.add_parser("open", help="Đọc nội dung tệp đa định dạng (Text/MD/Code/JSON/CSV/XLSX/DOCX/PDF/EPUB/PPTX/ZIP)")
    p_open.add_argument("path", help="Đường dẫn tương đối trong kho hoặc item_id")
    p_open.add_argument("--page", type=int, default=1, help="Trang PDF / Chương EPUB / Slide PPTX")
    p_open.add_argument("--sheet", default="", help="Tên sheet khi mở .xlsx")
    p_open.add_argument("--json", dest="as_json", action="store_true")

    p_cr = sub.add_parser("create", help="Tạo tệp mới trong kho")
    p_cr.add_argument("path", help="Đường dẫn tệp mới trong kho")
    p_cr.add_argument("--content", default=None, help="Nội dung văn bản")
    p_cr.add_argument("--from-file", default="", help="Đọc nội dung từ tệp cục bộ")
    p_cr.add_argument("--template", default="", help="Mẫu có sẵn (markdown, docx, csv, xlsx, json, yaml, python, bibtex, txt)")
    p_cr.add_argument("--overwrite", action="store_true")

    p_wr = sub.add_parser("write", help="Chỉnh sửa & ghi tệp an toàn (tự chụp Snapshot + Undo Journal)")
    p_wr.add_argument("path", help="Đường dẫn tệp trong kho")
    p_wr.add_argument("--content", default=None, help="Nội dung mới")
    p_wr.add_argument("--from-file", default="", help="Đọc nội dung mới từ tệp")
    p_wr.add_argument("--preset", default="academic_vn", help="Preset DOCX (academic_vn, report, minimal)")
    p_wr.add_argument("--summary", default="", help="Mô tả chỉnh sửa")
    p_wr.add_argument("--force", action="store_true")

    p_sr = sub.add_parser("search", help="Tìm kiếm trong nội dung tệp")
    p_sr.add_argument("path")
    p_sr.add_argument("query")
    p_sr.add_argument("--regex", action="store_true")
    p_sr.add_argument("--case", action="store_true")

    p_rp = sub.add_parser("replace", help="Tìm & thay thế hàng loạt (mặc định dry-run, thêm --apply để lưu)")
    p_rp.add_argument("path")
    p_rp.add_argument("find")
    p_rp.add_argument("replace")
    p_rp.add_argument("--regex", action="store_true")
    p_rp.add_argument("--case", action="store_true")
    p_rp.add_argument("--apply", action="store_true")

    p_df = sub.add_parser("diff", help="So sánh Diff giữa tệp trong kho và tệp/nội dung đề xuất")
    p_df.add_argument("path")
    p_df.add_argument("--from-file", required=True)

    p_fm = sub.add_parser("format", help="Kiểm tra cú pháp & định dạng (JSON/XML/Python/CSV/YAML)")
    p_fm.add_argument("path")
    p_fm.add_argument("--minify", action="store_true")
    p_fm.add_argument("--apply", action="store_true")

    p_hi = sub.add_parser("history", help="Xem lịch sử phiên bản (Snapshots) của tệp")
    p_hi.add_argument("path", nargs="?", default="")

    p_rs = sub.add_parser("restore", help="Khôi phục tệp về phiên bản snapshot `rev_id`")
    p_rs.add_argument("rev_id")

    p_cv = sub.add_parser("convert", help="Chuyển đổi định dạng tệp (md, docx, html, csv, tsv, xlsx, json, txt)")
    p_cv.add_argument("path")
    p_cv.add_argument("--to", required=True, help="Định dạng đích (md/docx/html/csv/tsv/xlsx/json/txt)")
    p_cv.add_argument("--out", default="", help="Đường dẫn đích trong kho")

    args = ap.parse_args(list(argv) if argv is not None else None)
    try:
        if args.action == "open":
            res = open_file_document(path=args.path, page=args.page, sheet=args.sheet)
            if args.as_json:
                print(json.dumps(res, ensure_ascii=False, indent=2))
            else:
                print(f"=== {res['path']} ({res['mode']} · {res['size_human']} · sha256={res['sha256'][:12]}) ===")
                if res.get("table"):
                    tb = res["table"]
                    print(" | ".join(tb["headers"]))
                    for r in tb["rows"][:40]:
                        print(" | ".join(r))
                elif res.get("archive"):
                    for ent in res["archive"]["entries"][:50]:
                        print(f"  {'[D]' if ent['is_dir'] else '[F]'} {ent['name']} ({ent['size']} B)")
                else:
                    print(res.get("content") or res.get("hex_dump") or "(Không có văn bản hiển thị)")
            return 0

        if args.action == "create":
            txt = Path(args.from_file).read_text(encoding="utf-8") if args.from_file else args.content
            res = create_file_document(args.path, content=txt, template=args.template, overwrite=args.overwrite)
            print(json.dumps(res, ensure_ascii=False, indent=2))
            return 0

        if args.action == "write":
            txt = Path(args.from_file).read_text(encoding="utf-8") if args.from_file else args.content
            res = save_file_document(path=args.path, content=txt, docx_preset=args.preset, summary=args.summary, force=args.force)
            print(json.dumps(res, ensure_ascii=False, indent=2))
            return 0 if res.get("ok") else 1

        if args.action == "search":
            res = search_in_file(path=args.path, query=args.query, regex=args.regex, case_sensitive=args.case)
            print(json.dumps(res, ensure_ascii=False, indent=2))
            return 0 if res.get("ok") else 1

        if args.action == "replace":
            res = replace_in_file(
                path=args.path,
                find=args.find,
                replace=args.replace,
                regex=args.regex,
                case_sensitive=args.case,
                dry_run=not args.apply,
                force=True,
            )
            print(json.dumps(res, ensure_ascii=False, indent=2))
            return 0 if res.get("ok") else 1

        if args.action == "diff":
            proposed = Path(args.from_file).read_text(encoding="utf-8")
            res = diff_file_document(path=args.path, proposed_content=proposed)
            print(res["diff"] or "(Không có khác biệt)")
            return 0

        if args.action == "format":
            opened = open_file_document(path=args.path)
            res = validate_and_format_content(str(opened.get("content") or ""), ext=str(opened.get("ext") or ""), action="minify" if args.minify else "format")
            if args.apply and res.get("valid") and "formatted" in res:
                res["saved"] = save_file_document(path=args.path, content=res["formatted"], summary="Định dạng tệp qua CLI", force=True)
            print(json.dumps(res, ensure_ascii=False, indent=2))
            return 0 if res.get("valid") else 1

        if args.action == "history":
            res = list_file_revisions(path=args.path)
            print(json.dumps(res, ensure_ascii=False, indent=2))
            return 0

        if args.action == "restore":
            res = restore_file_revision(args.rev_id)
            print(json.dumps(res, ensure_ascii=False, indent=2))
            return 0 if res.get("ok") else 1

        if args.action == "convert":
            res = convert_file_format(path=args.path, target_format=args.to, output_path=args.out)
            print(json.dumps(res, ensure_ascii=False, indent=2))
            return 0 if res.get("ok") else 1
    except Exception as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2))
        return 1
    return 0

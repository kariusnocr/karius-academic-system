"""KAS File Studio — Công cụ Đọc & Chỉnh sửa Tệp Toàn diện Đa định dạng (KAS v2.8.0).

Kiến trúc thuần Python chuẩn (0 phụ thuộc C-extension bắt buộc; an toàn Windows 11 Smart App Control & Android APK):
1. **Đọc đa định dạng phân trang (`open_file_document`)**:
   - Văn bản / Markdown / Mã nguồn (`.md`, `.txt`, `.py`, `.js`, `.html`, `.css`, `.tex`, `.bib`, `.srt`...) kèm phát hiện mã hóa & xuống dòng (`LF`/`CRLF`) + Mục lục Heading + `[[Wikilinks]]`.
   - Dữ liệu có cấu trúc (`.json`, `.canvas`, `.yaml`, `.yml`, `.toml`, `.xml`, `.ini`, `.env`) kèm kiểm tra cú pháp tức thì.
   - Bảng tính (`.csv`, `.tsv`, `.xlsx` — hỗ trợ nhiều sheet, dùng `openpyxl` hoặc bộ đọc/ghi OOXML ZIP thuần Python).
   - Tài liệu Word (`.docx`) đọc cấu trúc đoạn/tiêu đề/bảng sang Markdown chỉnh sửa được, và xuất lại `.docx` chuẩn OOXML có kiểm định toàn vẹn (`verify_docx`).
   - Đọc sách & tài liệu phân trang: PDF (từng trang + mục lục + xem gốc), EPUB (từng chương + mục lục), PPTX (từng slide), Ảnh (metadata), Audio/Video, Kho lưu trữ ZIP/TAR (duyệt cây & xem tệp bên trong) và Hex Dump nhị phân.
2. **Chỉnh sửa an toàn tuyệt đối (`create_file_document` / `save_file_document` / `replace_in_file`)**:
   - Chặn tuyệt đối Path Traversal ngoài phạm vi kho.
   - Bảo vệ đồng thời lạc quan bằng `expected_sha256` (trả `conflict=True` / HTTP 409 nếu tệp bị sửa bên ngoài).
   - Tự động chụp bản sao lưu nhị phân (Snapshot) trong `<data_dir>/file_revisions/` + ghi bảng `file_revisions` (SQLite v8) + ghi `UndoAction` (`file_edit` / `file_create`) vào Sổ cái Hoàn tác thống nhất.
   - Ghi nguyên tử (`tmp` + `os.replace`) trên Local FS và đồng bộ trực tiếp qua `backend.update()` / `backend.upload()` cho mọi kho đám mây (Google Drive, WebDAV, S3/R2, rclone).
   - Tự động cập nhật lại chỉ mục SQLite FTS5 & Second Brain sau khi lưu.
3. **Diff thống nhất, Tìm & Thay thế (Regex), Định dạng / Kiểm cú pháp, Lịch sử phiên bản + Khôi phục & Chuyển đổi định dạng**.
"""

from __future__ import annotations

import argparse
import ast
import configparser
import csv
import difflib
import hashlib
import io
import json
import mimetypes
import os
import re
import tarfile
import tempfile
import urllib.parse
import xml.dom.minidom
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass
from html import escape as html_escape
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from karius_academic_system import core as sc
from karius_academic_system.core.local_fs import make_local_id
from karius_academic_system.core.models import UndoAction
from karius_academic_system.core.utils import now_stamp, now_utc_iso
from karius_academic_system.media import file_reader as fr
from karius_academic_system.ops.explorer import _is_active_local_vault, classify_item, normalize_rel_path
from karius_academic_system.ops.explorer_ops import _resolve_local_target, _validate_entry_name
from karius_academic_system.store.sqlite_store import StorageDB, new_doc_uid

MAX_EDIT_TEXT_BYTES = 8 * 1024 * 1024  # 8 MB
MAX_TABLE_ROWS = 4000
MAX_TABLE_COLS = 100
MAX_DIFF_PREVIEW_CHARS = 12000

MARKDOWN_EXTS = {".md", ".markdown", ".mdx", ".rmd"}
STRUCTURED_EXTS = {".json", ".canvas", ".yaml", ".yml", ".toml", ".xml", ".ini", ".cfg", ".conf", ".env"}
TABLE_EXTS = {".csv", ".tsv", ".xlsx"}
DOCX_EXTS = {".docx"}
PDF_EXTS = {".pdf"}
EBOOK_EXTS = {".epub", ".mobi"}
PPTX_EXTS = {".pptx"}
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".svg", ".ico"}
AUDIO_EXTS = {".mp3", ".wav", ".ogg", ".flac", ".m4a", ".aac", ".opus"}
VIDEO_EXTS = {".mp4", ".webm", ".mkv", ".mov", ".avi"}
ARCHIVE_EXTS = {".zip", ".tar", ".tgz", ".gz", ".bz2", ".xz"}
CODE_TEXT_EXTS = {
    ".txt",
    ".log",
    ".py",
    ".js",
    ".mjs",
    ".cjs",
    ".ts",
    ".tsx",
    ".jsx",
    ".html",
    ".htm",
    ".css",
    ".scss",
    ".sql",
    ".sh",
    ".bash",
    ".ps1",
    ".bat",
    ".cmd",
    ".java",
    ".kt",
    ".go",
    ".rs",
    ".c",
    ".h",
    ".cpp",
    ".hpp",
    ".cs",
    ".rb",
    ".php",
    ".r",
    ".tex",
    ".bib",
    ".srt",
    ".vtt",
    ".rst",
    ".org",
    ".gitignore",
    ".editorconfig",
    ".dockerfile",
}

LANGUAGE_BY_EXT: Dict[str, str] = {
    ".md": "markdown",
    ".markdown": "markdown",
    ".py": "python",
    ".js": "javascript",
    ".mjs": "javascript",
    ".ts": "typescript",
    ".tsx": "typescript",
    ".jsx": "javascript",
    ".html": "html",
    ".htm": "html",
    ".css": "css",
    ".json": "json",
    ".canvas": "json",
    ".yaml": "yaml",
    ".yml": "yaml",
    ".toml": "toml",
    ".xml": "xml",
    ".svg": "xml",
    ".sql": "sql",
    ".sh": "shell",
    ".ps1": "powershell",
    ".bat": "batch",
    ".cmd": "batch",
    ".java": "java",
    ".kt": "kotlin",
    ".go": "go",
    ".rs": "rust",
    ".c": "c",
    ".cpp": "cpp",
    ".tex": "latex",
    ".bib": "bibtex",
    ".csv": "csv",
    ".tsv": "tsv",
    ".ini": "ini",
    ".txt": "plaintext",
}

FILE_TEMPLATES: List[Dict[str, Any]] = [
    {
        "id": "markdown",
        "name": "Ghi chú Markdown (.md)",
        "ext": ".md",
        "default_name": "Ghi_Chu_Moi.md",
        "content": (
            "---\n"
            "type: permanent\n"
            "tags: [hoc-thuat]\n"
            "---\n\n"
            "# Tiêu đề Tài liệu\n\n"
            "## 1. Tóm tắt chính\n"
            "- Luận điểm cốt lõi...\n\n"
            "## 2. Liên kết Tri thức\n"
            "- related:: [[Chủ Đề Liên Quan]]\n"
        ),
    },
    {
        "id": "docx",
        "name": "Tài liệu Word chuẩn học thuật (.docx)",
        "ext": ".docx",
        "default_name": "Tai_Lieu_Moi.docx",
        "content": (
            "# Tiêu đề Tài liệu Học thuật\n\n"
            "## 1. Đặt vấn đề\n"
            "Nội dung mở đầu và mục tiêu nghiên cứu.\n\n"
            "## 2. Kết quả & Thảo luận\n"
            "- Điểm phân tích thứ nhất.\n"
            "- Điểm phân tích thứ hai.\n\n"
            "| Tiêu chí | Mô tả | Ghi chú |\n"
            "| --- | --- | --- |\n"
            "| Mục 1 | Giá trị mẫu | Đạt chuẩn |\n"
        ),
    },
    {
        "id": "csv",
        "name": "Bảng dữ liệu CSV (.csv)",
        "ext": ".csv",
        "default_name": "Bang_Du_Lieu.csv",
        "content": "STT,Tên mục,Phân loại,Trạng thái,Ghi chú\n1,Tài liệu mẫu,Học thuật,Đang xử lý,Ghi chú ban đầu\n",
    },
    {
        "id": "xlsx",
        "name": "Bảng tính Excel (.xlsx)",
        "ext": ".xlsx",
        "default_name": "Bang_Tinh_Moi.xlsx",
        "content": "STT,Tên mục,Phân loại,Trạng thái,Ghi chú\n1,Tài liệu mẫu,Học thuật,Đang xử lý,Tạo từ KAS File Studio\n",
    },
    {
        "id": "json",
        "name": "Dữ liệu JSON (.json)",
        "ext": ".json",
        "default_name": "cau_hinh.json",
        "content": '{\n  "name": "KAS Dataset",\n  "version": "1.0",\n  "items": []\n}\n',
    },
    {
        "id": "yaml",
        "name": "Cấu hình YAML (.yaml)",
        "ext": ".yaml",
        "default_name": "cau_hinh.yaml",
        "content": "title: Tai lieu KAS\nversion: 1.0\ntags:\n  - hoc-thuat\n  - second-brain\n",
    },
    {
        "id": "python",
        "name": "Kịch bản Python (.py)",
        "ext": ".py",
        "default_name": "script_moi.py",
        "content": '"""Kịch bản Python tạo trong KAS File Studio."""\n\n\ndef main() -> None:\n    print("Xin chào KAS!")\n\n\nif __name__ == "__main__":\n    main()\n',
    },
    {
        "id": "bibtex",
        "name": "Thư mục trích dẫn BibTeX (.bib)",
        "ext": ".bib",
        "default_name": "tai_lieu_tham_khao.bib",
        "content": (
            "@book{kant1781critique,\n"
            "  author    = {Immanuel Kant},\n"
            "  title     = {Critique of Pure Reason},\n"
            "  year      = {1781},\n"
            "  publisher = {Riga}\n"
            "}\n"
        ),
    },
    {
        "id": "txt",
        "name": "Văn bản thuần (.txt)",
        "ext": ".txt",
        "default_name": "van_ban_moi.txt",
        "content": "",
    },
]

_HEADING_MD_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*$", re.MULTILINE)
_WIKILINK_RE = re.compile(r"\[\[([^\]|#\r\n]+)(?:#[^\]|\r\n]+)?(?:\|[^\]\r\n]+)?\]\]")


@dataclass
class _ResolvedTarget:
    is_local: bool
    source_kind: str
    item_id: str
    rel_path: str
    name: str
    ext: str
    mime_type: str
    local_path: Path
    vault_root: Optional[Path] = None
    parent_id: str = ""
    cloud_working_copy: bool = False


def revisions_dir() -> Path:
    d = sc.data_dir() / "file_revisions"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _cloud_cache_dir() -> Path:
    d = sc.data_dir() / "file_studio_cache"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _sha256_bytes(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _detect_line_ending(text: str) -> str:
    if "\r\n" in text:
        return "CRLF"
    return "LF"


def _apply_line_ending(text: str, mode: str, original_ending: str = "LF") -> str:
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    eff = original_ending if (mode or "preserve").lower() == "preserve" else mode.upper()
    if eff == "CRLF":
        return normalized.replace("\n", "\r\n")
    return normalized


def _detect_editor_mode(ext: str, mime: str, raw_sample: bytes = b"") -> Tuple[str, bool]:
    """Xác định chế độ đọc/chỉnh sửa `(mode, editable)` dựa trên phần mở rộng & nội dung."""
    e = (ext or "").lower()
    if e in MARKDOWN_EXTS:
        return "markdown", True
    if e in STRUCTURED_EXTS:
        return "structured", True
    if e in TABLE_EXTS:
        return "table", True
    if e in DOCX_EXTS:
        return "docx", True
    if e in PDF_EXTS:
        return "pdf", False
    if e in EBOOK_EXTS:
        return "ebook", False
    if e in PPTX_EXTS:
        return "pptx", False
    if e in IMAGE_EXTS:
        return ("image", e == ".svg")
    if e in AUDIO_EXTS:
        return "audio", False
    if e in VIDEO_EXTS:
        return "video", False
    if e in ARCHIVE_EXTS:
        return "archive", False
    if e in CODE_TEXT_EXTS or (mime or "").startswith("text/"):
        return "code", True
    # Thử phát hiện tệp văn bản không có phần mở rộng quen thuộc
    if raw_sample and b"\x00" not in raw_sample[:4096]:
        try:
            raw_sample[:4096].decode("utf-8")
            return "code", True
        except UnicodeDecodeError:
            pass
    return "binary", False


def _resolve_vault_target(
    *,
    item_id: str = "",
    path: str = "",
    must_exist: bool = True,
) -> _ResolvedTarget:
    """Phân giải an toàn tệp trong kho đang kích hoạt (Local FS hoặc Cloud backend)."""
    is_local, root = _is_active_local_vault()
    raw_id = str(item_id or "").strip()
    raw_path = str(path or "").strip()

    if is_local and root is not None:
        rel = ""
        if raw_id.startswith("loc:"):
            rel = normalize_rel_path(raw_id[4:])
        elif raw_path:
            rel = normalize_rel_path(raw_path)
        elif raw_id:
            with StorageDB() as db:
                row = db._conn.execute("SELECT parent_path, name FROM items WHERE id = ?", (raw_id,)).fetchone()
            if row:
                root_name = sc.ROOT_NAME or root.name
                rel_parent = normalize_rel_path(row["parent_path"], root_name=root_name)
                rel = f"{rel_parent}/{row['name']}" if rel_parent else row["name"]
        if not rel:
            raise ValueError("Cần cung cấp `path` hoặc `item_id` của tệp cần thao tác.")
        target = _resolve_local_target(root, rel)
        if must_exist and not target.is_file():
            raise FileNotFoundError(f"Không tìm thấy tệp trong kho cục bộ: `{rel}`")
        if target.exists() and target.is_dir():
            raise IsADirectoryError(f"`{rel}` là thư mục, không phải tệp tin.")
        mime, _ = mimetypes.guess_type(str(target))
        mime = mime or "application/octet-stream"
        eid = make_local_id(root, target)
        parent_id = make_local_id(root, target.parent)
        return _ResolvedTarget(
            is_local=True,
            source_kind="local",
            item_id=eid,
            rel_path=rel,
            name=sc.nfc(target.name),
            ext=target.suffix.lower(),
            mime_type=mime,
            local_path=target,
            vault_root=root,
            parent_id=parent_id,
            cloud_working_copy=False,
        )

    # Kho Cloud (Google Drive, WebDAV, S3/R2, rclone)
    vc = sc.active_vault()
    skind = vc.source_kind if vc else "gdrive"
    with StorageDB() as db:
        root_row = db._conn.execute("SELECT path FROM folders WHERE depth = 0 LIMIT 1").fetchone()
        db_root = root_row["path"] if root_row else (sc.ROOT_NAME or "")
        row = None
        if raw_id:
            row = db._conn.execute(
                "SELECT id, parent_path, name, mime_type FROM items WHERE id = ?",
                (raw_id,),
            ).fetchone()
        elif raw_path:
            norm_rel = normalize_rel_path(raw_path, root_name=db_root)
            full_p = f"{db_root}/{norm_rel}" if norm_rel else db_root
            parent_p = full_p.rsplit("/", 1)[0] if "/" in full_p else db_root
            nm = full_p.rsplit("/", 1)[-1]
            row = db._conn.execute(
                "SELECT id, parent_path, name, mime_type FROM items WHERE parent_path = ? AND name = ?",
                (parent_p, nm),
            ).fetchone()
        parent_folder_id = sc.ROOT_ID or ""
        if row:
            pf = db._conn.execute("SELECT id FROM folders WHERE path = ?", (row["parent_path"],)).fetchone()
            if pf:
                parent_folder_id = str(pf["id"])

    if not row:
        if must_exist:
            raise FileNotFoundError(f"Không tìm thấy tệp trong kho `{skind}`: `{raw_id or raw_path}`")
        norm_rel = normalize_rel_path(raw_path)
        if not norm_rel:
            raise ValueError("Cần cung cấp đường dẫn tệp `path` khi tạo tệp mới.")
        nm = norm_rel.rsplit("/", 1)[-1]
        _validate_entry_name(nm)
        mime, _ = mimetypes.guess_type(nm)
        work = _cloud_cache_dir() / f"new_{new_doc_uid()[:10]}_{nm}"
        return _ResolvedTarget(
            is_local=False,
            source_kind=skind,
            item_id="",
            rel_path=norm_rel,
            name=nm,
            ext=Path(nm).suffix.lower(),
            mime_type=mime or "application/octet-stream",
            local_path=work,
            parent_id=sc.ROOT_ID or "",
            cloud_working_copy=True,
        )

    if row["mime_type"] == sc.FOLDER_MIME:
        raise IsADirectoryError(f"`{row['name']}` là thư mục, không phải tệp tin.")
    rel_parent = normalize_rel_path(row["parent_path"], root_name=db_root)
    rel_item = f"{rel_parent}/{row['name']}" if rel_parent else row["name"]
    safe_cache = _cloud_cache_dir() / f"{hashlib.sha1(str(row['id']).encode('utf-8')).hexdigest()[:14]}_{Path(row['name']).name}"
    drv = sc.create_backend()
    drv.download(str(row["id"]), safe_cache)
    return _ResolvedTarget(
        is_local=False,
        source_kind=skind,
        item_id=str(row["id"]),
        rel_path=rel_item,
        name=str(row["name"]),
        ext=Path(str(row["name"])).suffix.lower(),
        mime_type=str(row["mime_type"] or "application/octet-stream"),
        local_path=safe_cache,
        parent_id=parent_folder_id,
        cloud_working_copy=True,
    )


# ============================================================================
# 1. BỘ ĐỌC / GHI OOXML THUẦN PYTHON (.xlsx, .docx, .epub, .pptx, .pdf, .zip)
# ============================================================================
def _col_index_to_letters(idx: int) -> str:
    """Chuyển chỉ số cột 1-based sang chữ cái Excel (1 -> A, 27 -> AA)."""
    out: List[str] = []
    n = idx
    while n > 0:
        n, rem = divmod(n - 1, 26)
        out.append(chr(65 + rem))
    return "".join(reversed(out))


def _cell_ref_to_col(ref: str) -> int:
    """Chuyển tọa độ ô (vd: `C12`) thành chỉ số cột 0-based."""
    letters = "".join(ch for ch in ref if ch.isalpha()).upper()
    col = 0
    for ch in letters:
        col = col * 26 + (ord(ch) - 64)
    return max(0, col - 1)


def _read_xlsx_sheets(path: Path, *, sheet_name: str = "", max_rows: int = 500) -> Dict[str, Any]:
    """Đọc bảng tính `.xlsx` bằng `openpyxl` hoặc fallback OOXML thuần Python (`zipfile` + XML)."""
    row_cap = max(1, min(MAX_TABLE_ROWS, int(max_rows)))
    try:
        import openpyxl  # type: ignore

        wb = openpyxl.load_workbook(str(path), read_only=True, data_only=True)
        try:
            sheet_names = list(wb.sheetnames)
            active = sheet_name if sheet_name in sheet_names else (sheet_names[0] if sheet_names else "Sheet1")
            ws = wb[active]
            raw_rows: List[List[str]] = []
            total_rows = 0
            for r_idx, row_vals in enumerate(ws.iter_rows(values_only=True)):
                total_rows = r_idx + 1
                if r_idx < row_cap + 1:
                    raw_rows.append(["" if v is None else str(v) for v in list(row_vals)[:MAX_TABLE_COLS]])
            headers = raw_rows[0] if raw_rows else []
            data_rows = raw_rows[1:] if len(raw_rows) > 1 else []
            width = max([len(headers), *(len(r) for r in data_rows)], default=0)
            headers = headers + [f"Cột {i + 1}" for i in range(len(headers), width)]
            norm_rows = [r + [""] * (width - len(r)) for r in data_rows]
            return {
                "format": "xlsx",
                "sheets": sheet_names,
                "active_sheet": active,
                "headers": headers,
                "rows": norm_rows,
                "total_rows": max(0, total_rows - 1),
                "truncated": total_rows > row_cap + 1,
            }
        finally:
            wb.close()
    except ImportError:
        pass

    # Fallback thuần Python stdlib đọc OOXML ZIP
    with zipfile.ZipFile(path, "r") as zf:
        shared: List[str] = []
        if "xl/sharedStrings.xml" in zf.namelist():
            sroot = ET.fromstring(zf.read("xl/sharedStrings.xml"))
            for si in sroot.iter():
                if si.tag.endswith("}si") or si.tag == "si":
                    parts = [t.text or "" for t in si.iter() if t.tag.endswith("}t") or t.tag == "t"]
                    shared.append("".join(parts))

        wb_root = ET.fromstring(zf.read("xl/workbook.xml"))
        rel_map: Dict[str, str] = {}
        if "xl/_rels/workbook.xml.rels" in zf.namelist():
            rroot = ET.fromstring(zf.read("xl/_rels/workbook.xml.rels"))
            for rel in rroot:
                rid = rel.attrib.get("Id", "")
                tgt = rel.attrib.get("Target", "").lstrip("/")
                if rid and tgt:
                    rel_map[rid] = tgt if tgt.startswith("xl/") else f"xl/{tgt}"

        sheet_entries: List[Tuple[str, str]] = []
        for idx_s, sh in enumerate(wb_root.iter()):
            if sh.tag.endswith("}sheet") or sh.tag == "sheet":
                nm = sh.attrib.get("name", f"Sheet{idx_s + 1}")
                rid = ""
                for ak, av in sh.attrib.items():
                    if ak.endswith("}id") or ak == "r:id":
                        rid = av
                        break
                target_xml = rel_map.get(rid, f"xl/worksheets/sheet{len(sheet_entries) + 1}.xml")
                sheet_entries.append((nm, target_xml))

        sheet_names = [s[0] for s in sheet_entries] or ["Sheet1"]
        active = sheet_name if sheet_name in sheet_names else sheet_names[0]
        xml_path = dict(sheet_entries).get(active, "xl/worksheets/sheet1.xml")

        raw_rows_fb: List[List[str]] = []
        if xml_path in zf.namelist():
            ws_root = ET.fromstring(zf.read(xml_path))
            for r_el in ws_root.iter():
                if not (r_el.tag.endswith("}row") or r_el.tag == "row"):
                    continue
                row_cells: Dict[int, str] = {}
                max_c = -1
                for c_el in r_el:
                    if not (c_el.tag.endswith("}c") or c_el.tag == "c"):
                        continue
                    ref = c_el.attrib.get("r", "")
                    c_idx = _cell_ref_to_col(ref) if ref else (max_c + 1)
                    if c_idx >= MAX_TABLE_COLS:
                        continue
                    max_c = max(max_c, c_idx)
                    ctype = c_el.attrib.get("t", "")
                    val = ""
                    if ctype == "inlineStr":
                        val = "".join(t.text or "" for t in c_el.iter() if t.tag.endswith("}t") or t.tag == "t")
                    else:
                        v_el = next((ch for ch in c_el if ch.tag.endswith("}v") or ch.tag == "v"), None)
                        raw_v = (v_el.text or "") if v_el is not None else ""
                        if ctype == "s" and raw_v.isdigit():
                            si_i = int(raw_v)
                            val = shared[si_i] if 0 <= si_i < len(shared) else raw_v
                        else:
                            val = raw_v
                    row_cells[c_idx] = val
                if max_c >= 0:
                    raw_rows_fb.append([row_cells.get(i, "") for i in range(max_c + 1)])

        total_rows = len(raw_rows_fb)
        clipped = raw_rows_fb[: row_cap + 1]
        headers = clipped[0] if clipped else []
        data_rows = clipped[1:] if len(clipped) > 1 else []
        width = max([len(headers), *(len(r) for r in data_rows)], default=0)
        headers = headers + [f"Cột {i + 1}" for i in range(len(headers), width)]
        norm_rows = [r + [""] * (width - len(r)) for r in data_rows]
        return {
            "format": "xlsx",
            "sheets": sheet_names,
            "active_sheet": active,
            "headers": headers,
            "rows": norm_rows,
            "total_rows": max(0, total_rows - 1),
            "truncated": total_rows > row_cap + 1,
        }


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

    # Fallback thuần Python stdlib tạo tệp OOXML `.xlsx` hợp lệ 100%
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
        all_rows: List[List[str]] = []
        if headers:
            all_rows.append([str(h) for h in headers])
        all_rows.extend([[str(c) for c in r] for r in rows])

        xml_rows: List[str] = []
        for r_i, row_vals in enumerate(all_rows, start=1):
            c_xml: List[str] = []
            for c_i, cell_val in enumerate(row_vals, start=1):
                ref = f"{_col_index_to_letters(c_i)}{r_i}"
                c_xml.append(f'<c r="{ref}" t="inlineStr"><is><t>{html_escape(cell_val)}</t></is></c>')
            xml_rows.append(f'<row r="{r_i}">{"".join(c_xml)}</row>')

        sheet_xml_files[f"xl/worksheets/sheet{idx}.xml"] = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            f'<sheetData>{"".join(xml_rows)}</sheetData>'
            "</worksheet>"
        )

    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        f'{"".join(content_overrides)}'
        "</Types>"
    )
    root_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
        'Target="xl/workbook.xml"/>'
        "</Relationships>"
    )
    workbook_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        f'<sheets>{"".join(wb_sheets_xml)}</sheets>'
        "</workbook>"
    )
    workbook_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        f'{"".join(wb_rels_xml)}'
        "</Relationships>"
    )

    with zipfile.ZipFile(out_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types)
        zf.writestr("_rels/.rels", root_rels)
        zf.writestr("xl/workbook.xml", workbook_xml)
        zf.writestr("xl/_rels/workbook.xml.rels", workbook_rels)
        for fname, xbody in sheet_xml_files.items():
            zf.writestr(fname, xbody)


def _read_csv_table(path: Path, *, ext: str = ".csv", max_rows: int = 500) -> Dict[str, Any]:
    raw_bytes = path.read_bytes()[:MAX_EDIT_TEXT_BYTES]
    text, enc = fr.decode_bytes_smart(raw_bytes)
    delim = "\t" if ext == ".tsv" else ","
    if ext != ".tsv" and text:
        try:
            dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t|")
            delim = dialect.delimiter
        except Exception:
            delim = ","
    reader = csv.reader(io.StringIO(text), delimiter=delim)
    all_rows = list(reader)
    row_cap = max(1, min(MAX_TABLE_ROWS, int(max_rows)))
    headers = [str(c) for c in all_rows[0][:MAX_TABLE_COLS]] if all_rows else []
    data_rows = [[str(c) for c in r[:MAX_TABLE_COLS]] for r in all_rows[1 : row_cap + 1]]
    width = max([len(headers), *(len(r) for r in data_rows)], default=0)
    headers = headers + [f"Cột {i + 1}" for i in range(len(headers), width)]
    norm_rows = [r + [""] * (width - len(r)) for r in data_rows]
    return {
        "format": "tsv" if ext == ".tsv" else "csv",
        "delimiter": delim,
        "encoding": enc,
        "raw_text": text,
        "sheets": ["Bảng chính"],
        "active_sheet": "Bảng chính",
        "headers": headers,
        "rows": norm_rows,
        "total_rows": max(0, len(all_rows) - 1),
        "truncated": len(all_rows) > row_cap + 1,
    }


def _read_docx_as_markdown(path: Path) -> Dict[str, Any]:
    """Đọc tệp Word `.docx` sang Markdown có cấu trúc (Heading 1–4, Đoạn văn, Danh sách, Bảng biểu) để chỉnh sửa trực tiếp."""
    lines: List[str] = []
    outline: List[Dict[str, Any]] = []
    meta: Dict[str, Any] = {}
    para_count = 0
    table_count = 0

    with zipfile.ZipFile(path, "r") as zf:
        core_meta, app_meta = fr._parse_ooxml_core_and_app(zf)
        meta.update(core_meta)
        meta.update(app_meta)
        if "word/document.xml" not in zf.namelist():
            raise ValueError("Tệp `.docx` không chứa `word/document.xml` hợp lệ.")
        root = ET.fromstring(zf.read("word/document.xml"))
        body = next((el for el in root if el.tag.endswith("}body") or el.tag == "body"), None)
        if body is None:
            body = root

        for child in body:
            lname = fr._xml_local_name(child.tag)
            if lname == "p":
                pstyle = ""
                is_list = False
                for ppr in child:
                    if fr._xml_local_name(ppr.tag) == "pPr":
                        for sub in ppr:
                            sl = fr._xml_local_name(sub.tag)
                            if sl == "pStyle":
                                pstyle = next(iter(sub.attrib.values()), "")
                            elif sl == "numPr":
                                is_list = True
                run_parts: List[str] = []
                for sub in child:
                    if fr._xml_local_name(sub.tag) == "r":
                        r_txt = "".join(t.text or "" for t in sub.iter() if fr._xml_local_name(t.tag) == "t")
                        if not r_txt:
                            continue
                        is_bold = False
                        is_italic = False
                        for rpr in sub:
                            if fr._xml_local_name(rpr.tag) == "rPr":
                                for prop in rpr:
                                    pl = fr._xml_local_name(prop.tag)
                                    if pl == "b":
                                        is_bold = True
                                    elif pl == "i":
                                        is_italic = True
                        if is_bold and is_italic:
                            run_parts.append(f"***{r_txt}***")
                        elif is_bold:
                            run_parts.append(f"**{r_txt}**")
                        elif is_italic:
                            run_parts.append(f"*{r_txt}*")
                        else:
                            run_parts.append(r_txt)
                    elif fr._xml_local_name(sub.tag) == "hyperlink":
                        h_txt = "".join(t.text or "" for t in sub.iter() if fr._xml_local_name(t.tag) == "t")
                        if h_txt:
                            run_parts.append(h_txt)
                text = "".join(run_parts).strip()
                if not text:
                    continue
                para_count += 1
                low_style = pstyle.lower()
                hm = re.search(r"(?:heading|tieu\s*de|title)\s*([1-4])?", low_style)
                if "title" in low_style and not re.search(r"\d", low_style):
                    lvl = 1
                    clean_h = text.strip("* ")
                    lines.append(f"# {clean_h}")
                    outline.append({"level": lvl, "title": clean_h, "line": len(lines)})
                elif hm and ("heading" in low_style or "tieu" in low_style):
                    lvl = int(hm.group(1) or "1")
                    clean_h = text.strip("* ")
                    lines.append(f"{'#' * lvl} {clean_h}")
                    outline.append({"level": lvl, "title": clean_h, "line": len(lines)})
                elif is_list or "list" in low_style:
                    lines.append(f"- {text}")
                else:
                    lines.append(text)
                lines.append("")
            elif lname == "tbl":
                table_count += 1
                t_rows: List[List[str]] = []
                for tr in child:
                    if fr._xml_local_name(tr.tag) != "tr":
                        continue
                    row_cells: List[str] = []
                    for tc in tr:
                        if fr._xml_local_name(tc.tag) != "tc":
                            continue
                        cell_txt = " ".join(
                            "".join(t.text or "" for t in p.iter() if fr._xml_local_name(t.tag) == "t").strip()
                            for p in tc
                            if fr._xml_local_name(p.tag) == "p"
                        ).strip()
                        row_cells.append(cell_txt.replace("|", "\\|"))
                    if row_cells:
                        t_rows.append(row_cells)
                if t_rows:
                    w = max(len(r) for r in t_rows)
                    hdr = t_rows[0] + [""] * (w - len(t_rows[0]))
                    lines.append("| " + " | ".join(hdr) + " |")
                    lines.append("| " + " | ".join(["---"] * w) + " |")
                    for r in t_rows[1:]:
                        padded = r + [""] * (w - len(r))
                        lines.append("| " + " | ".join(padded) + " |")
                    lines.append("")

    md_text = "\n".join(lines).strip() + ("\n" if lines else "")
    meta["paragraphs"] = para_count
    meta["tables"] = table_count
    return {"markdown": md_text, "outline": outline, "metadata": meta}


def _write_markdown_to_docx(md_text: str, out_path: Path, *, title: str = "", preset: str = "academic_vn") -> Dict[str, Any]:
    from karius_academic_system.studio.builders.docx_builder import build_docx, verify_docx
    from karius_academic_system.studio.core.ir import CanonicalDocument

    eff_preset = preset if preset in {"academic_vn", "report", "transcript", "minimal"} else "academic_vn"
    doc = CanonicalDocument.from_markdown(md_text or "", title=title or out_path.stem)
    build_docx(doc, out_path, preset=eff_preset, include_cover=False, include_toc=False)
    ver = verify_docx(out_path)
    return {"preset": eff_preset, "verified": bool(ver.get("ok")), "verify_detail": ver}


class _PlainXHTMLParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.parts: List[str] = []
        self._skip = 0
        self.first_heading = ""
        self._in_h = False
        self._h_buf: List[str] = []

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        t = tag.lower()
        if t in {"script", "style"}:
            self._skip += 1
        elif t in {"h1", "h2", "h3", "h4"}:
            self.parts.append("\n\n")
            self._in_h = True
            self._h_buf = []
        elif t in {"p", "div", "li", "tr", "br", "blockquote"}:
            self.parts.append("\n" if t == "br" else "\n\n")

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in {"script", "style"} and self._skip > 0:
            self._skip -= 1
        elif t in {"h1", "h2", "h3", "h4"}:
            if not self.first_heading:
                cand = " ".join("".join(self._h_buf).split()).strip()
                if cand:
                    self.first_heading = cand[:120]
            self._in_h = False

    def handle_data(self, data: str) -> None:
        if self._skip > 0:
            return
        if self._in_h:
            self._h_buf.append(data)
        self.parts.append(data)

    def get_text(self) -> str:
        raw = "".join(self.parts)
        return re.sub(r"\n{3,}", "\n\n", raw).strip()


def _read_epub_chapters(path: Path, *, chapter: int = 1) -> Dict[str, Any]:
    """Đọc sách EPUB phân trang theo từng chương kèm Mục lục."""
    chapters: List[Dict[str, Any]] = []
    meta: Dict[str, Any] = {}
    with zipfile.ZipFile(path, "r") as zf:
        names = zf.namelist()
        opf_path = ""
        if "META-INF/container.xml" in names:
            croot = ET.fromstring(zf.read("META-INF/container.xml"))
            for el in croot.iter():
                if fr._xml_local_name(el.tag) == "rootfile":
                    opf_path = el.attrib.get("full-path", "")
                    break
        if not opf_path:
            opf_path = next((n for n in names if n.lower().endswith(".opf")), "")

        spine_files: List[str] = []
        if opf_path and opf_path in names:
            opf_dir = str(Path(opf_path).parent).replace("\\", "/")
            opf_dir = "" if opf_dir == "." else opf_dir
            opf_meta, manifest, spine = fr._parse_opf_xml(zf.read(opf_path))
            meta.update(opf_meta)
            for idref in spine:
                href = manifest.get(idref, "")
                if not href:
                    continue
                full = f"{opf_dir}/{href}".lstrip("/") if opf_dir else href
                if full in names:
                    spine_files.append(full)
        if not spine_files:
            spine_files = sorted(n for n in names if n.lower().endswith((".xhtml", ".html", ".htm")))

        for idx, sf in enumerate(spine_files, start=1):
            try:
                raw_html = zf.read(sf)
                decoded, _ = fr.decode_bytes_smart(raw_html)
                parser = _PlainXHTMLParser()
                parser.feed(decoded)
                txt = parser.get_text()
                if not txt:
                    continue
                ch_title = parser.first_heading or Path(sf).stem or f"Chương {idx}"
                chapters.append({"index": len(chapters) + 1, "title": ch_title, "href": sf, "text": txt})
            except Exception:
                continue

    total = len(chapters)
    cur_idx = max(1, min(total, int(chapter))) if total else 1
    active = chapters[cur_idx - 1] if total else {"index": 1, "title": path.stem, "text": ""}
    return {
        "page": cur_idx,
        "page_count": max(1, total),
        "page_title": active["title"],
        "text": active["text"],
        "outline": [{"level": 1, "title": c["title"], "page": c["index"]} for c in chapters],
        "metadata": meta,
        "all_chapters": chapters,
    }


def _read_pptx_slides(path: Path, *, slide: int = 1) -> Dict[str, Any]:
    slides: List[Dict[str, Any]] = []
    meta: Dict[str, Any] = {}
    with zipfile.ZipFile(path, "r") as zf:
        core_m, app_m = fr._parse_ooxml_core_and_app(zf)
        meta.update(core_m)
        meta.update(app_m)
        slide_files = sorted(
            [n for n in zf.namelist() if re.match(r"^ppt/slides/slide(\d+)\.xml$", n)],
            key=lambda x: int(re.search(r"slide(\d+)\.xml$", x).group(1)),  # type: ignore[union-attr]
        )
        for idx, sf in enumerate(slide_files, start=1):
            root = ET.fromstring(zf.read(sf))
            paras: List[str] = []
            for p_el in root.iter():
                if fr._xml_local_name(p_el.tag) == "p":
                    ptxt = "".join(t.text or "" for t in p_el.iter() if fr._xml_local_name(t.tag) == "t").strip()
                    if ptxt:
                        paras.append(ptxt)
            stitle = paras[0][:100] if paras else f"Slide {idx}"
            slides.append({"index": idx, "title": stitle, "text": "\n\n".join(paras)})

    total = len(slides)
    cur_idx = max(1, min(total, int(slide))) if total else 1
    active = slides[cur_idx - 1] if total else {"index": 1, "title": "Slide 1", "text": ""}
    return {
        "page": cur_idx,
        "page_count": max(1, total),
        "page_title": active["title"],
        "text": active["text"],
        "outline": [{"level": 1, "title": f"Slide {s['index']}: {s['title']}", "page": s["index"]} for s in slides],
        "metadata": meta,
        "all_slides": slides,
    }


def _read_pdf_page(path: Path, *, page: int = 1) -> Dict[str, Any]:
    """Trích văn bản từng trang PDF (ưu tiên PyMuPDF, fallback `file_reader.read_pdf_file`)."""
    try:
        import fitz  # type: ignore

        doc = fitz.open(str(path))
        try:
            total = max(1, len(doc))
            cur = max(1, min(total, int(page)))
            page_txt = doc[cur - 1].get_text("text") if len(doc) >= cur else ""
            toc = doc.get_toc(simple=True) or []
            outline = [{"level": int(lvl), "title": str(ttl), "page": int(pg)} for lvl, ttl, pg in toc[:80]]
            meta = dict(doc.metadata or {})
            meta["pages"] = len(doc)
            return {
                "page": cur,
                "page_count": total,
                "page_title": f"Trang {cur}/{total}",
                "text": page_txt.strip(),
                "outline": outline,
                "metadata": meta,
            }
        finally:
            doc.close()
    except Exception:
        pass

    rec = fr.read_pdf_file(path, max_pages=30, enable_ocr=False)
    raw_text = str(rec.get("text") or "")
    pages = [p.strip() for p in raw_text.split("\f")] if "\f" in raw_text else [raw_text.strip()]
    meta = dict(rec.get("metadata") or {})
    total = max(int(meta.get("pages") or len(pages) or 1), len(pages))
    cur = max(1, min(total, int(page)))
    page_txt = pages[cur - 1] if cur <= len(pages) else ""
    outline_raw = rec.get("outline") or []
    fallback_outline: List[Dict[str, Any]] = []
    for o in outline_raw[:60]:
        if isinstance(o, dict):
            fallback_outline.append({"level": int(o.get("level") or 1), "title": str(o.get("title") or ""), "page": int(o.get("page") or 1)})
        else:
            fallback_outline.append({"level": 1, "title": str(o), "page": 1})
    return {
        "page": cur,
        "page_count": total,
        "page_title": f"Trang {cur}/{total}",
        "text": page_txt,
        "outline": fallback_outline,
        "metadata": meta,
    }


def _read_archive_entries(path: Path, *, inner_path: str = "") -> Dict[str, Any]:
    entries: List[Dict[str, Any]] = []
    inner_content = ""
    inner_encoding = ""
    ext = path.suffix.lower()

    if ext == ".zip" and zipfile.is_zipfile(path):
        with zipfile.ZipFile(path, "r") as zf:
            for info in zf.infolist()[:500]:
                entries.append(
                    {
                        "name": info.filename,
                        "size": int(info.file_size),
                        "compressed_size": int(info.compress_size),
                        "is_dir": info.is_dir(),
                    }
                )
            if inner_path and inner_path in zf.namelist():
                raw = zf.read(inner_path)[:512 * 1024]
                inner_content, inner_encoding = fr.decode_bytes_smart(raw)
    elif tarfile.is_tarfile(path):
        with tarfile.open(path, "r:*") as tf:
            for m in tf.getmembers()[:500]:
                entries.append(
                    {
                        "name": m.name,
                        "size": int(m.size),
                        "compressed_size": int(m.size),
                        "is_dir": m.isdir(),
                    }
                )
            if inner_path:
                try:
                    member = tf.getmember(inner_path)
                    fobj = tf.extractfile(member)
                    if fobj is not None:
                        inner_content, inner_encoding = fr.decode_bytes_smart(fobj.read(512 * 1024))
                except Exception:
                    pass

    return {
        "entries": entries,
        "total_entries": len(entries),
        "inner_path": inner_path,
        "inner_content": inner_content,
        "inner_encoding": inner_encoding,
    }


def _hex_dump(raw: bytes, max_bytes: int = 2048) -> str:
    chunk = raw[:max_bytes]
    lines: List[str] = []
    for off in range(0, len(chunk), 16):
        part = chunk[off : off + 16]
        hex_part = " ".join(f"{b:02x}" for b in part)
        ascii_part = "".join(chr(b) if 32 <= b < 127 else "." for b in part)
        lines.append(f"{off:08x}  {hex_part:<47}  |{ascii_part}|")
    return "\n".join(lines)


# ============================================================================
# 2. KIỂM TRA CÚ PHÁP & ĐỊNH DẠNG (JSON, XML, PYTHON, CSV, YAML)
# ============================================================================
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


# ============================================================================
# 3. SNAPSHOT LỊCH SỬ PHIÊN BẢN & GHI NGUYÊN TỬ
# ============================================================================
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
            (
                rev_id,
                target.item_id,
                target.rel_path,
                sha,
                len(old_bytes),
                target.mime_type,
                encoding,
                str(snap_path),
                summary[:240],
                diff_preview[:MAX_DIFF_PREVIEW_CHARS],
                now,
            ),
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

    # Cloud backend: lưu tạm rồi đẩy bằng update/upload
    target.local_path.parent.mkdir(parents=True, exist_ok=True)
    target.local_path.write_bytes(new_bytes)
    drv = sc.create_backend()
    if target.item_id:
        drv.update(target.item_id, target.local_path, mime_type=target.mime_type)
        return target.item_id
    new_id = drv.upload(target.local_path, target.parent_id or sc.ROOT_ID, mime_type=target.mime_type)
    target.item_id = new_id
    return new_id


def _post_write_index_sync(target: _ResolvedTarget, new_bytes: bytes, extracted_text: str = "") -> str:
    """Cập nhật tức thì bản ghi `items`, `documents`, `doc_chunks`/FTS5 & Second Brain sau khi lưu tệp."""
    now = now_utc_iso()
    root_name = sc.ROOT_NAME or (target.vault_root.name if target.vault_root else "Kho")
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
                (
                    target.item_id,
                    full_parent,
                    target.name,
                    sc.strip_accents(target.name).lower(),
                    target.mime_type,
                    len(new_bytes),
                    now,
                ),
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
            try:
                fr.index_text_into_db(target.item_id, extracted_text, db=db)
            except Exception:
                pass
        return doc_uid


# ============================================================================
# 4. PUBLIC API — ĐỌC, TẠO, LƯU, DIFF, TÌM/THAY THẾ, LỊCH SỬ & CHUYỂN ĐỔI
# ============================================================================
def open_file_document(
    *,
    item_id: str = "",
    path: str = "",
    page: int = 1,
    sheet: str = "",
    inner_path: str = "",
    max_rows: int = 500,
) -> Dict[str, Any]:
    """Mở & đọc toàn diện bất kỳ tệp nào trong kho KAS (đa định dạng + phân trang + metadata + sha256)."""
    target = _resolve_vault_target(item_id=item_id, path=path, must_exist=True)
    raw_bytes = target.local_path.read_bytes()
    size = len(raw_bytes)
    sha = _sha256_bytes(raw_bytes)
    mode, editable = _detect_editor_mode(target.ext, target.mime_type, raw_bytes[:4096])
    cat, _ = classify_item(target.name, target.mime_type, is_folder=False)
    mtime = ""
    try:
        st = target.local_path.stat()
        import datetime as _dt

        mtime = _dt.datetime.fromtimestamp(st.st_mtime, tz=_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    except Exception:
        mtime = now_utc_iso()

    with StorageDB() as db:
        doc_uid = db.ensure_doc_uid(target.item_id)
        rev_count = int(
            db._conn.execute(
                "SELECT COUNT(*) AS c FROM file_revisions WHERE rel_path = ? OR item_id = ?",
                (target.rel_path, target.item_id),
            ).fetchone()["c"]
        )

    raw_url = f"/api/explorer/raw?id={urllib.parse.quote(target.item_id, safe='')}" if target.is_local else ""
    out: Dict[str, Any] = {
        "ok": True,
        "item_id": target.item_id,
        "doc_uid": doc_uid,
        "name": target.name,
        "path": target.rel_path,
        "ext": target.ext,
        "mime_type": target.mime_type,
        "category": cat,
        "source_kind": target.source_kind,
        "mode": mode,
        "language": LANGUAGE_BY_EXT.get(target.ext, "plaintext"),
        "editable": editable,
        "size": size,
        "size_human": sc.human_size(size),
        "modified_time": mtime,
        "sha256": sha,
        "encoding": "utf-8",
        "line_ending": "LF",
        "revisions_count": rev_count,
        "raw_url": raw_url,
        "content": "",
        "outline": [],
        "metadata": {},
        "stats": {},
    }

    if mode in {"markdown", "code", "structured"}:
        truncated = size > MAX_EDIT_TEXT_BYTES
        decoded, enc = fr.decode_bytes_smart(raw_bytes[:MAX_EDIT_TEXT_BYTES])
        out["content"] = decoded
        out["encoding"] = enc
        out["line_ending"] = _detect_line_ending(decoded)
        out["truncated"] = truncated
        if truncated:
            out["editable"] = False
        out["stats"] = fr.compute_text_stats(decoded)
        out["metadata"]["lines"] = decoded.count("\n") + 1
        if mode == "markdown":
            out["outline"] = [
                {"level": len(m.group(1)), "title": m.group(2).strip(), "line": decoded[: m.start()].count("\n") + 1}
                for m in _HEADING_MD_RE.finditer(decoded)
            ]
            out["metadata"]["wikilinks"] = list(dict.fromkeys(m.group(1).strip() for m in _WIKILINK_RE.finditer(decoded)))[:60]
        elif mode == "structured":
            val = validate_and_format_content(decoded, ext=target.ext, action="validate")
            out["validation"] = {"valid": val.get("valid", True), "message": val.get("message", ""), "error": val.get("error", "")}
        return out

    if mode == "table":
        if target.ext == ".xlsx":
            tbl = _read_xlsx_sheets(target.local_path, sheet_name=sheet, max_rows=max_rows)
            out["table"] = tbl
            out["metadata"]["sheets"] = tbl["sheets"]
            out["metadata"]["total_rows"] = tbl["total_rows"]
        else:
            tbl = _read_csv_table(target.local_path, ext=target.ext, max_rows=max_rows)
            out["table"] = {k: v for k, v in tbl.items() if k != "raw_text"}
            out["content"] = tbl["raw_text"]
            out["encoding"] = tbl["encoding"]
            out["line_ending"] = _detect_line_ending(tbl["raw_text"])
            out["metadata"]["delimiter"] = tbl["delimiter"]
            out["metadata"]["total_rows"] = tbl["total_rows"]
        return out

    if mode == "docx":
        dx = _read_docx_as_markdown(target.local_path)
        out["content"] = dx["markdown"]
        out["outline"] = dx["outline"]
        out["metadata"] = dx["metadata"]
        out["stats"] = fr.compute_text_stats(dx["markdown"])
        out["docx_presets"] = ["academic_vn", "report", "transcript", "minimal"]
        return out

    if mode == "pdf":
        pd = _read_pdf_page(target.local_path, page=page)
        out["page"] = pd["page"]
        out["page_count"] = pd["page_count"]
        out["page_title"] = pd["page_title"]
        out["content"] = pd["text"]
        out["outline"] = pd["outline"]
        out["metadata"] = pd["metadata"]
        return out

    if mode == "ebook":
        if target.ext == ".epub":
            ep = _read_epub_chapters(target.local_path, chapter=page)
            out["page"] = ep["page"]
            out["page_count"] = ep["page_count"]
            out["page_title"] = ep["page_title"]
            out["content"] = ep["text"]
            out["outline"] = ep["outline"]
            out["metadata"] = ep["metadata"]
        else:
            rec = fr.read_mobi_file(target.local_path)
            txt = str(rec.get("text") or "")
            out["page"] = 1
            out["page_count"] = 1
            out["page_title"] = target.name
            out["content"] = txt[:200000]
            out["metadata"] = rec.get("metadata", {})
        return out

    if mode == "pptx":
        px = _read_pptx_slides(target.local_path, slide=page)
        out["page"] = px["page"]
        out["page_count"] = px["page_count"]
        out["page_title"] = px["page_title"]
        out["content"] = px["text"]
        out["outline"] = px["outline"]
        out["metadata"] = px["metadata"]
        return out

    if mode == "image":
        try:
            rec = fr.read_image_file(target.local_path, enable_ocr=False)
            out["metadata"] = rec.get("metadata", {})
        except Exception:
            pass
        if target.ext == ".svg":
            decoded, enc = fr.decode_bytes_smart(raw_bytes[:MAX_EDIT_TEXT_BYTES])
            out["content"] = decoded
            out["encoding"] = enc
        return out

    if mode in {"audio", "video"}:
        try:
            rec = fr.read_media_file(target.local_path)
            out["metadata"] = rec.get("metadata", {})
        except Exception:
            pass
        return out

    if mode == "archive":
        out["archive"] = _read_archive_entries(target.local_path, inner_path=inner_path)
        return out

    # Nhị phân: hiển thị Hex Dump an toàn
    out["hex_dump"] = _hex_dump(raw_bytes, max_bytes=2048)
    out["metadata"]["sha256"] = sha
    return out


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
    """Tạo tệp tin mới trong kho (hỗ trợ `.md`, `.txt`, `.json`, `.yaml`, `.csv`, `.tsv`, `.xlsx`, `.docx`, code...) kèm Undo Journal."""
    norm_rel = normalize_rel_path(rel_path)
    if not norm_rel:
        raise ValueError("Đường dẫn tệp mới không được để trống.")
    filename = norm_rel.rsplit("/", 1)[-1]
    _validate_entry_name(filename)

    target = _resolve_vault_target(path=norm_rel, must_exist=False)
    if target.is_local and target.local_path.exists() and not overwrite:
        raise FileExistsError(f"Tệp đã tồn tại: `{norm_rel}` (dùng `overwrite=True` nếu muốn ghi đè).")

    eff_content = content
    if eff_content is None and template:
        tpl = next((t for t in FILE_TEMPLATES if t["id"] == template.strip().lower()), None)
        if tpl:
            eff_content = str(tpl["content"])
    if eff_content is None:
        eff_content = ""

    extracted_for_fts = eff_content
    ext = target.ext

    if ext == ".docx":
        with tempfile.TemporaryDirectory() as td:
            tmp_docx = Path(td) / target.name
            _write_markdown_to_docx(eff_content or f"# {target.local_path.stem}\n", tmp_docx, title=target.local_path.stem, preset=docx_preset)
            new_bytes = tmp_docx.read_bytes()
    elif ext == ".xlsx":
        hdrs = [str(h) for h in headers] if headers is not None else []
        rws = [[str(c) for c in r] for r in rows] if rows is not None else []
        if not hdrs and not rws and eff_content:
            parsed_csv = list(csv.reader(io.StringIO(eff_content)))
            if parsed_csv:
                hdrs = parsed_csv[0]
                rws = parsed_csv[1:]
        with tempfile.TemporaryDirectory() as td:
            tmp_xlsx = Path(td) / target.name
            _write_xlsx_sheets(tmp_xlsx, {"Sheet1": (hdrs, rws)})
            new_bytes = tmp_xlsx.read_bytes()
        extracted_for_fts = "\n".join(["\t".join(hdrs), *("\t".join(r) for r in rws)])
    elif ext in {".csv", ".tsv"} and (headers is not None or rows is not None):
        delim = "\t" if ext == ".tsv" else ","
        buf = io.StringIO()
        w = csv.writer(buf, delimiter=delim, lineterminator="\n")
        if headers:
            w.writerow([str(h) for h in headers])
        for r in rows or []:
            w.writerow([str(c) for c in r])
        eff_content = buf.getvalue()
        new_bytes = eff_content.encode("utf-8")
        extracted_for_fts = eff_content
    else:
        new_bytes = eff_content.encode("utf-8")

    new_id = _atomic_write_target(target, new_bytes)
    doc_uid = _post_write_index_sync(target, new_bytes, extracted_text=extracted_for_fts)

    with StorageDB() as db:
        undo_bid = db.record_undo_batch(
            "file_create",
            [
                UndoAction(
                    op="file_create",
                    item_id=new_id,
                    new_name=target.name,
                    path=target.rel_path,
                    extra={"local_path": str(target.local_path) if target.is_local else "", "mime_type": target.mime_type},
                )
            ],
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
    """Lưu chỉnh sửa tệp an toàn (Kiểm tra xung đột SHA-256 → Snapshot → Ghi nguyên tử → Undo Journal → Cập nhật FTS5)."""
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

    diff_preview = ""
    extracted_for_fts = ""
    enc = "utf-8"

    if mode == "docx":
        old_md = _read_docx_as_markdown(target.local_path)["markdown"]
        new_md = content if content is not None else old_md
        diff_lines = list(
            difflib.unified_diff(
                old_md.splitlines(keepends=True),
                new_md.splitlines(keepends=True),
                fromfile=f"a/{target.rel_path}",
                tofile=f"b/{target.rel_path}",
                n=2,
            )
        )
        diff_preview = "".join(diff_lines)[:MAX_DIFF_PREVIEW_CHARS]
        with tempfile.TemporaryDirectory() as td:
            tmp_docx = Path(td) / target.name
            dx_res = _write_markdown_to_docx(new_md, tmp_docx, title=target.local_path.stem, preset=docx_preset)
            if not dx_res["verified"]:
                raise RuntimeError("Kiểm định toàn vẹn OOXML `.docx` thất bại.")
            new_bytes = tmp_docx.read_bytes()
        extracted_for_fts = new_md
    elif mode == "table" and target.ext == ".xlsx":
        # Giữ nguyên các sheet khác trong workbook, cập nhật sheet đang chỉnh sửa
        cur_meta = _read_xlsx_sheets(target.local_path, sheet_name=sheet_name, max_rows=MAX_TABLE_ROWS)
        sheets_map: Dict[str, Tuple[List[str], List[List[str]]]] = {}
        for s_nm in cur_meta["sheets"]:
            s_data = _read_xlsx_sheets(target.local_path, sheet_name=s_nm, max_rows=MAX_TABLE_ROWS)
            sheets_map[s_nm] = (s_data["headers"], s_data["rows"])
        active_s = sheet_name or cur_meta["active_sheet"] or "Sheet1"
        new_hdrs = [str(h) for h in headers] if headers is not None else sheets_map.get(active_s, ([], []))[0]
        new_rows = [[str(c) for c in r] for r in rows] if rows is not None else sheets_map.get(active_s, ([], []))[1]
        old_csv = "\n".join([",".join(sheets_map.get(active_s, ([], []))[0]), *(",".join(r) for r in sheets_map.get(active_s, ([], []))[1])])
        new_csv = "\n".join([",".join(new_hdrs), *(",".join(r) for r in new_rows)])
        diff_preview = "".join(difflib.unified_diff(old_csv.splitlines(True), new_csv.splitlines(True), fromfile=f"a/{active_s}", tofile=f"b/{active_s}", n=2))[:MAX_DIFF_PREVIEW_CHARS]
        sheets_map[active_s] = (new_hdrs, new_rows)
        with tempfile.TemporaryDirectory() as td:
            tmp_xlsx = Path(td) / target.name
            _write_xlsx_sheets(tmp_xlsx, sheets_map)
            new_bytes = tmp_xlsx.read_bytes()
        extracted_for_fts = new_csv
    elif mode == "table" and target.ext in {".csv", ".tsv"} and (headers is not None or rows is not None):
        old_txt, enc = fr.decode_bytes_smart(old_bytes)
        delim = "\t" if target.ext == ".tsv" else ","
        buf = io.StringIO()
        w = csv.writer(buf, delimiter=delim, lineterminator="\n")
        if headers is not None:
            w.writerow([str(h) for h in headers])
        for r in rows or []:
            w.writerow([str(c) for c in r])
        new_txt = _apply_line_ending(buf.getvalue(), line_ending, _detect_line_ending(old_txt))
        diff_preview = "".join(difflib.unified_diff(old_txt.splitlines(True), new_txt.splitlines(True), fromfile=f"a/{target.rel_path}", tofile=f"b/{target.rel_path}", n=2))[:MAX_DIFF_PREVIEW_CHARS]
        new_bytes = new_txt.encode("utf-8")
        extracted_for_fts = new_txt
    else:
        if content is None:
            raise ValueError("Thiếu nội dung `content` để lưu.")
        old_txt, enc = fr.decode_bytes_smart(old_bytes)
        orig_le = _detect_line_ending(old_txt)
        new_txt = _apply_line_ending(content, line_ending, orig_le)
        diff_preview = "".join(
            difflib.unified_diff(
                old_txt.splitlines(keepends=True),
                new_txt.splitlines(keepends=True),
                fromfile=f"a/{target.rel_path}",
                tofile=f"b/{target.rel_path}",
                n=2,
            )
        )[:MAX_DIFF_PREVIEW_CHARS]
        new_bytes = new_txt.encode("utf-8")
        extracted_for_fts = new_txt

    new_sha = _sha256_bytes(new_bytes)
    if new_sha == cur_sha:
        return {
            "ok": True,
            "unchanged": True,
            "item_id": target.item_id,
            "path": target.rel_path,
            "sha256": new_sha,
            "size": len(new_bytes),
        }

    with StorageDB() as db:
        snap = _snapshot_revision(
            db,
            target,
            old_bytes,
            summary=summary or f"Lưu chỉnh sửa {target.name}",
            diff_preview=diff_preview,
            encoding=enc,
        )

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
                    extra={
                        "snapshot_path": snap["snapshot_path"],
                        "rev_id": snap["rev_id"],
                        "local_path": str(target.local_path) if target.is_local else "",
                        "mime_type": target.mime_type,
                    },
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

    matches: List[Dict[str, Any]] = []
    cap = max(1, min(500, int(limit)))
    mode, _ = _detect_editor_mode(target.ext, target.mime_type, target.local_path.read_bytes()[:4096])

    if mode == "ebook" and target.ext == ".epub":
        ep = _read_epub_chapters(target.local_path, chapter=1)
        for ch in ep["all_chapters"]:
            for m in pat.finditer(ch["text"]):
                s = max(0, m.start() - 60)
                e = min(len(ch["text"]), m.end() + 90)
                matches.append({"locator": f"Chương {ch['index']}: {ch['title']}", "page": ch["index"], "snippet": ch["text"][s:e].replace("\n", " ")})
                if len(matches) >= cap:
                    break
            if len(matches) >= cap:
                break
        return {"ok": True, "query": q, "count": len(matches), "matches": matches}

    if mode == "pptx":
        px = _read_pptx_slides(target.local_path, slide=1)
        for sl in px["all_slides"]:
            for m in pat.finditer(sl["text"]):
                s = max(0, m.start() - 60)
                e = min(len(sl["text"]), m.end() + 90)
                matches.append({"locator": f"Slide {sl['index']}", "page": sl["index"], "snippet": sl["text"][s:e].replace("\n", " ")})
                if len(matches) >= cap:
                    break
            if len(matches) >= cap:
                break
        return {"ok": True, "query": q, "count": len(matches), "matches": matches}

    if mode == "pdf":
        rec = fr.read_pdf_file(target.local_path, max_pages=100, enable_ocr=False)
        pages = str(rec.get("text") or "").split("\f")
        for p_idx, ptxt in enumerate(pages, start=1):
            for m in pat.finditer(ptxt):
                s = max(0, m.start() - 60)
                e = min(len(ptxt), m.end() + 90)
                matches.append({"locator": f"Trang {p_idx}", "page": p_idx, "snippet": ptxt[s:e].replace("\n", " ")})
                if len(matches) >= cap:
                    break
            if len(matches) >= cap:
                break
        return {"ok": True, "query": q, "count": len(matches), "matches": matches}

    # Văn bản / Markdown / Code / DOCX / CSV / XLSX
    if mode == "docx":
        text = _read_docx_as_markdown(target.local_path)["markdown"]
    elif mode == "table" and target.ext == ".xlsx":
        tb = _read_xlsx_sheets(target.local_path, max_rows=MAX_TABLE_ROWS)
        text = "\n".join(["\t".join(tb["headers"]), *("\t".join(r) for r in tb["rows"])])
    else:
        text, _ = fr.decode_bytes_smart(target.local_path.read_bytes()[:MAX_EDIT_TEXT_BYTES])

    for ln_no, line in enumerate(text.splitlines(), start=1):
        for m in pat.finditer(line):
            matches.append(
                {
                    "line": ln_no,
                    "col": m.start() + 1,
                    "match": m.group(0),
                    "locator": f"Dòng {ln_no}:{m.start() + 1}",
                    "snippet": line.strip()[:220],
                }
            )
            if len(matches) >= cap:
                break
        if len(matches) >= cap:
            break

    return {"ok": True, "query": q, "count": len(matches), "matches": matches}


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


def list_file_revisions(*, item_id: str = "", path: str = "", limit: int = 50) -> Dict[str, Any]:
    """Liệt kê lịch sử các phiên bản sao lưu (Snapshots) của 1 tệp."""
    rel = normalize_rel_path(path) if path else ""
    iid = str(item_id or "").strip()
    if iid.startswith("loc:") and not rel:
        rel = normalize_rel_path(iid[4:])
    with StorageDB() as db:
        if rel or iid:
            rows = db._conn.execute(
                "SELECT rev_id, item_id, rel_path, sha256, size_bytes, mime_type, encoding, snapshot_path, summary, diff_preview, created_at "
                "FROM file_revisions WHERE rel_path = ? OR item_id = ? ORDER BY created_at DESC LIMIT ?",
                (rel, iid, max(1, min(200, int(limit)))),
            ).fetchall()
        else:
            rows = db._conn.execute(
                "SELECT rev_id, item_id, rel_path, sha256, size_bytes, mime_type, encoding, snapshot_path, summary, diff_preview, created_at "
                "FROM file_revisions ORDER BY created_at DESC LIMIT ?",
                (max(1, min(200, int(limit))),),
            ).fetchall()
    items = [
        {
            "rev_id": r["rev_id"],
            "item_id": r["item_id"],
            "rel_path": r["rel_path"],
            "sha256": r["sha256"],
            "size_bytes": int(r["size_bytes"] or 0),
            "size_human": sc.human_size(int(r["size_bytes"] or 0)),
            "summary": r["summary"],
            "diff_preview": r["diff_preview"],
            "created_at": r["created_at"],
            "snapshot_exists": Path(str(r["snapshot_path"])).is_file(),
        }
        for r in rows
    ]
    return {"ok": True, "count": len(items), "revisions": items}


def get_file_revision(rev_id: str) -> Dict[str, Any]:
    with StorageDB() as db:
        row = db._conn.execute("SELECT * FROM file_revisions WHERE rev_id = ?", (rev_id,)).fetchone()
    if not row:
        return {"ok": False, "error": f"Không tìm thấy phiên bản `{rev_id}`."}
    snap_p = Path(str(row["snapshot_path"]))
    preview_txt = ""
    if snap_p.is_file():
        if snap_p.suffix.lower() == ".docx":
            preview_txt = _read_docx_as_markdown(snap_p)["markdown"]
        else:
            raw = snap_p.read_bytes()[:256 * 1024]
            if b"\x00" not in raw[:2048]:
                preview_txt, _ = fr.decode_bytes_smart(raw)
    return {
        "ok": True,
        "revision": {
            "rev_id": row["rev_id"],
            "item_id": row["item_id"],
            "rel_path": row["rel_path"],
            "sha256": row["sha256"],
            "size_bytes": int(row["size_bytes"] or 0),
            "summary": row["summary"],
            "diff_preview": row["diff_preview"],
            "created_at": row["created_at"],
            "content_preview": preview_txt,
        },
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
        extracted, _ = fr.decode_bytes_smart(restore_bytes[:512 * 1024])
    _post_write_index_sync(target, restore_bytes, extracted_text=extracted)
    return {
        "ok": True,
        "restored_from": rev_id,
        "path": target.rel_path,
        "item_id": target.item_id,
        "size": len(restore_bytes),
        "sha256": _sha256_bytes(restore_bytes),
    }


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


def list_recent_files(limit: int = 25) -> Dict[str, Any]:
    """Lấy danh sách các tệp vừa chỉnh sửa gần đây nhất trong File Studio + kho hiện tại."""
    cap = max(1, min(100, int(limit)))
    seen: set[str] = set()
    recent: List[Dict[str, Any]] = []
    with StorageDB() as db:
        rev_rows = db._conn.execute(
            "SELECT item_id, rel_path, MAX(created_at) AS last_edit, COUNT(*) AS rev_cnt "
            "FROM file_revisions GROUP BY rel_path ORDER BY last_edit DESC LIMIT ?",
            (cap,),
        ).fetchall()
        for r in rev_rows:
            rp = str(r["rel_path"])
            if rp and rp not in seen:
                seen.add(rp)
                recent.append(
                    {
                        "item_id": r["item_id"],
                        "path": rp,
                        "name": Path(rp).name,
                        "ext": Path(rp).suffix.lower(),
                        "last_edit": r["last_edit"],
                        "revisions_count": int(r["rev_cnt"]),
                        "source": "edited",
                    }
                )
        if len(recent) < cap:
            root_row = db._conn.execute("SELECT path FROM folders WHERE depth = 0 LIMIT 1").fetchone()
            db_root = root_row["path"] if root_row else (sc.ROOT_NAME or "")
            item_rows = db._conn.execute(
                "SELECT id, name, parent_path, mime_type, size, modified_time FROM items "
                "WHERE mime_type != ? ORDER BY modified_time DESC LIMIT ?",
                (sc.FOLDER_MIME, cap * 2),
            ).fetchall()
            for ir in item_rows:
                rel_p = normalize_rel_path(ir["parent_path"], root_name=db_root)
                rp = f"{rel_p}/{ir['name']}" if rel_p else ir["name"]
                if rp in seen:
                    continue
                seen.add(rp)
                recent.append(
                    {
                        "item_id": ir["id"],
                        "path": rp,
                        "name": ir["name"],
                        "ext": Path(str(ir["name"])).suffix.lower(),
                        "last_edit": ir["modified_time"] or "",
                        "revisions_count": 0,
                        "source": "vault",
                    }
                )
                if len(recent) >= cap:
                    break
    return {"ok": True, "count": len(recent), "files": recent}


# ============================================================================
# 5. CLI `kas file` / `kas tep`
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

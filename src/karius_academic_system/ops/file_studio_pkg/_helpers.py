"""Constants, templates, and vault target resolution helpers for KAS File Studio."""

from __future__ import annotations

import hashlib
import mimetypes
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from karius_academic_system import core as sc
from karius_academic_system.core.context import VaultContext
from karius_academic_system.core.local_fs import make_local_id
from karius_academic_system.ops.explorer import _is_active_local_vault, normalize_rel_path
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
    ".txt", ".log", ".py", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx",
    ".html", ".htm", ".css", ".scss", ".sql", ".sh", ".bash", ".ps1", ".bat", ".cmd",
    ".java", ".kt", ".go", ".rs", ".c", ".h", ".cpp", ".hpp", ".cs", ".rb", ".php", ".r",
    ".tex", ".bib", ".srt", ".vtt", ".rst", ".org", ".gitignore", ".editorconfig", ".dockerfile",
}

LANGUAGE_BY_EXT: Dict[str, str] = {
    ".md": "markdown", ".markdown": "markdown", ".py": "python", ".js": "javascript",
    ".mjs": "javascript", ".ts": "typescript", ".tsx": "typescript", ".jsx": "javascript",
    ".html": "html", ".htm": "html", ".css": "css", ".json": "json", ".canvas": "json",
    ".yaml": "yaml", ".yml": "yaml", ".toml": "toml", ".xml": "xml", ".svg": "xml",
    ".sql": "sql", ".sh": "shell", ".ps1": "powershell", ".bat": "batch", ".cmd": "batch",
    ".java": "java", ".kt": "kotlin", ".go": "go", ".rs": "rust", ".c": "c", ".cpp": "cpp",
    ".tex": "latex", ".bib": "bibtex", ".csv": "csv", ".tsv": "tsv", ".ini": "ini", ".txt": "plaintext",
}

FILE_TEMPLATES: List[Dict[str, Any]] = [
    {
        "id": "markdown",
        "name": "Ghi chú Markdown (.md)",
        "ext": ".md",
        "default_name": "Ghi_Chu_Moi.md",
        "content": (
            "---\ntype: permanent\ntags: [hoc-thuat]\n---\n\n"
            "# Tiêu đề Tài liệu\n\n## 1. Tóm tắt chính\n- Luận điểm cốt lõi...\n\n"
            "## 2. Liên kết Tri thức\n- related:: [[Chủ Đề Liên Quan]]\n"
        ),
    },
    {
        "id": "docx",
        "name": "Tài liệu Word chuẩn học thuật (.docx)",
        "ext": ".docx",
        "default_name": "Tai_Lieu_Moi.docx",
        "content": (
            "# Tiêu đề Tài liệu Học thuật\n\n## 1. Đặt vấn đề\nNội dung mở đầu và mục tiêu nghiên cứu.\n\n"
            "## 2. Kết quả & Thảo luận\n- Điểm phân tích thứ nhất.\n- Điểm phân tích thứ hai.\n\n"
            "| Tiêu chí | Mô tả | Ghi chú |\n| --- | --- | --- |\n| Mục 1 | Giá trị mẫu | Đạt chuẩn |\n"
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
            "@book{kant1781critique,\n  author    = {Immanuel Kant},\n"
            "  title     = {Critique of Pure Reason},\n  year      = {1781},\n  publisher = {Riga}\n}\n"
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

_EXT_MODE_TABLE: Tuple[Tuple[set[str], str, bool], ...] = (
    (MARKDOWN_EXTS, "markdown", True),
    (STRUCTURED_EXTS, "structured", True),
    (TABLE_EXTS, "table", True),
    (DOCX_EXTS, "docx", True),
    (PDF_EXTS, "pdf", False),
    (EBOOK_EXTS, "ebook", False),
    (PPTX_EXTS, "pptx", False),
    (AUDIO_EXTS, "audio", False),
    (VIDEO_EXTS, "video", False),
    (ARCHIVE_EXTS, "archive", False),
)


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
    return "CRLF" if "\r\n" in text else "LF"


def _apply_line_ending(text: str, mode: str, original_ending: str = "LF") -> str:
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    eff = original_ending if (mode or "preserve").lower() == "preserve" else mode.upper()
    return normalized.replace("\n", "\r\n") if eff == "CRLF" else normalized


def _detect_editor_mode(ext: str, mime: str, raw_sample: bytes = b"") -> Tuple[str, bool]:
    """Xác định chế độ đọc/chỉnh sửa `(mode, editable)` dựa trên phần mở rộng & nội dung."""
    e = (ext or "").lower()
    for exts, mode, editable in _EXT_MODE_TABLE:
        if e in exts:
            return mode, editable
    if e in IMAGE_EXTS:
        return ("image", e == ".svg")
    if e in CODE_TEXT_EXTS or (mime or "").startswith("text/"):
        return "code", True
    if raw_sample and b"\x00" not in raw_sample[:4096]:
        try:
            raw_sample[:4096].decode("utf-8")
            return "code", True
        except UnicodeDecodeError:
            pass
    return "binary", False


def _resolve_local_vault_target(root: Path, raw_id: str, raw_path: str, *, must_exist: bool) -> _ResolvedTarget:
    rel = ""
    if raw_id.startswith("loc:"):
        rel = normalize_rel_path(raw_id[4:])
    elif raw_path:
        rel = normalize_rel_path(raw_path)
    elif raw_id:
        with StorageDB() as db:
            row = db._conn.execute("SELECT parent_path, name FROM items WHERE id = ?", (raw_id,)).fetchone()
        if row:
            root_name = VaultContext.active().name or root.name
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
    return _ResolvedTarget(
        is_local=True,
        source_kind="local",
        item_id=make_local_id(root, target),
        rel_path=rel,
        name=sc.nfc(target.name),
        ext=target.suffix.lower(),
        mime_type=mime or "application/octet-stream",
        local_path=target,
        vault_root=root,
        parent_id=make_local_id(root, target.parent),
        cloud_working_copy=False,
    )


def _lookup_cloud_row(raw_id: str, raw_path: str) -> Tuple[Any, str, str]:
    eff_ctx = VaultContext.active()
    with StorageDB() as db:
        root_row = db._conn.execute("SELECT path FROM folders WHERE depth = 0 LIMIT 1").fetchone()
        db_root = root_row["path"] if root_row else (eff_ctx.name or "")
        row = None
        if raw_id:
            row = db._conn.execute("SELECT id, parent_path, name, mime_type FROM items WHERE id = ?", (raw_id,)).fetchone()
        elif raw_path:
            norm_rel = normalize_rel_path(raw_path, root_name=db_root)
            full_p = f"{db_root}/{norm_rel}" if norm_rel else db_root
            parent_p = full_p.rsplit("/", 1)[0] if "/" in full_p else db_root
            nm = full_p.rsplit("/", 1)[-1]
            row = db._conn.execute(
                "SELECT id, parent_path, name, mime_type FROM items WHERE parent_path = ? AND name = ?",
                (parent_p, nm),
            ).fetchone()
        parent_folder_id = eff_ctx.root_id or ""
        if row:
            pf = db._conn.execute("SELECT id FROM folders WHERE path = ?", (row["parent_path"],)).fetchone()
            if pf:
                parent_folder_id = str(pf["id"])
    return row, db_root, parent_folder_id


def _resolve_cloud_vault_target(raw_id: str, raw_path: str, *, must_exist: bool) -> _ResolvedTarget:
    vc = sc.active_vault()
    skind = vc.source_kind if vc else "gdrive"
    row, db_root, parent_folder_id = _lookup_cloud_row(raw_id, raw_path)

    if not row:
        if must_exist:
            raise FileNotFoundError(f"Không tìm thấy tệp trong kho `{skind}`: `{raw_id or raw_path}`")
        norm_rel = normalize_rel_path(raw_path)
        if not norm_rel:
            raise ValueError("Cần cung cấp đường dẫn tệp `path` khi tạo tệp mới.")
        nm = norm_rel.rsplit("/", 1)[-1]
        _validate_entry_name(nm)
        mime, _ = mimetypes.guess_type(nm)
        work = _cloud_cache_dir() / f"new_{new_doc_uid()[-12:]}_{nm}"
        return _ResolvedTarget(
            is_local=False,
            source_kind=skind,
            item_id="",
            rel_path=norm_rel,
            name=nm,
            ext=Path(nm).suffix.lower(),
            mime_type=mime or "application/octet-stream",
            local_path=work,
            parent_id=VaultContext.active().root_id or "",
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
        return _resolve_local_vault_target(root, raw_id, raw_path, must_exist=must_exist)
    return _resolve_cloud_vault_target(raw_id, raw_path, must_exist=must_exist)

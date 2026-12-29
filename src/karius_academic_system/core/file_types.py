"""Single Canonical Source of Truth for File Extension Categories & MIME Types (`core/file_types.py`).

Zero external dependencies (Python standard library only).
"""

from __future__ import annotations

import mimetypes
from pathlib import Path
from typing import Dict, FrozenSet

ACADEMIC_DOC_EXTS: FrozenSet[str] = frozenset(
    {
        ".pdf",
        ".docx",
        ".doc",
        ".odt",
        ".rtf",
        ".pptx",
        ".ppt",
        ".odp",
        ".xlsx",
        ".xls",
        ".ods",
        ".epub",
        ".djvu",
        ".tex",
        ".bib",
        ".md",
        ".markdown",
        ".txt",
        ".csv",
        ".tsv",
        ".html",
        ".htm",
        ".xhtml",
        ".mhtml",
        ".mht",
        ".rss",
        ".atom",
        ".eml",
        ".rst",
    }
)

AUDIO_EXTS: FrozenSet[str] = frozenset(
    {
        ".mp3",
        ".m4a",
        ".m4b",
        ".wav",
        ".flac",
        ".aac",
        ".ogg",
        ".wma",
        ".opus",
        ".aiff",
        ".amr",
        ".mka",
        ".weba",
    }
)

IMAGE_EXTS: FrozenSet[str] = frozenset(
    {
        ".png",
        ".jpg",
        ".jpeg",
        ".webp",
        ".gif",
        ".bmp",
        ".tif",
        ".tiff",
        ".heic",
        ".heif",
        ".avif",
        ".svg",
        ".ico",
    }
)

TEXT_CODE_EXTS: FrozenSet[str] = frozenset(
    {
        ".py",
        ".js",
        ".jsx",
        ".ts",
        ".tsx",
        ".c",
        ".cc",
        ".cpp",
        ".h",
        ".hpp",
        ".cs",
        ".java",
        ".go",
        ".rs",
        ".php",
        ".rb",
        ".swift",
        ".kt",
        ".sql",
        ".sh",
        ".bash",
        ".ps1",
        ".bat",
        ".css",
        ".scss",
        ".lua",
        ".r",
        ".dart",
        ".json",
        ".jsonl",
        ".xml",
        ".yaml",
        ".yml",
        ".toml",
        ".ini",
        ".cfg",
        ".conf",
        ".log",
        ".env",
    }
)

_VIDEO_EXTS: FrozenSet[str] = frozenset({".mp4", ".mkv", ".mov", ".avi", ".webm", ".m4v", ".ts", ".flv", ".wmv"})
_SUBTITLE_EXTS: FrozenSet[str] = frozenset({".srt", ".vtt"})
_ARCHIVE_EXTS: FrozenSet[str] = frozenset({".zip", ".tar", ".gz", ".tgz", ".bz2", ".xz", ".7z", ".rar"})

EXT_CATEGORY_MAP: Dict[str, str] = {
    # Documents
    ".pdf": "document",
    ".docx": "document",
    ".doc": "document",
    ".odt": "document",
    ".rtf": "document",
    ".tex": "document",
    ".bib": "document",
    ".rst": "document",
    # Spreadsheets
    ".xlsx": "spreadsheet",
    ".xls": "spreadsheet",
    ".ods": "spreadsheet",
    ".csv": "spreadsheet",
    ".tsv": "spreadsheet",
    # Presentations
    ".pptx": "presentation",
    ".ppt": "presentation",
    ".odp": "presentation",
    # Ebooks
    ".epub": "ebook",
    ".djvu": "ebook",
    # Markdown & plain text
    ".md": "markdown",
    ".markdown": "markdown",
    ".txt": "text",
    # Web & feeds
    ".html": "web",
    ".htm": "web",
    ".xhtml": "web",
    ".mhtml": "web",
    ".mht": "web",
    ".rss": "web",
    ".atom": "web",
    # Email
    ".eml": "email",
    # Subtitles
    **{ext: "subtitle" for ext in _SUBTITLE_EXTS},
    # Audio
    **{ext: "audio" for ext in AUDIO_EXTS},
    # Image
    **{ext: "image" for ext in IMAGE_EXTS},
    # Video
    **{ext: "video" for ext in _VIDEO_EXTS},
    # Code & structured data
    **{
        ext: ("data" if ext in {".json", ".jsonl", ".xml", ".yaml", ".yml", ".toml", ".ini", ".cfg", ".conf", ".log", ".env"} else "code")
        for ext in TEXT_CODE_EXTS
    },
    # Archives
    **{ext: "archive" for ext in _ARCHIVE_EXTS},
}

_CANONICAL_MIME_MAP: Dict[str, str] = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".doc": "application/msword",
    ".odt": "application/vnd.oasis.opendocument.text",
    ".rtf": "application/rtf",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ".ppt": "application/vnd.ms-powerpoint",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".xls": "application/vnd.ms-excel",
    ".epub": "application/epub+zip",
    ".md": "text/markdown",
    ".markdown": "text/markdown",
    ".txt": "text/plain",
    ".csv": "text/csv",
    ".tsv": "text/tab-separated-values",
    ".html": "text/html",
    ".htm": "text/html",
    ".xhtml": "application/xhtml+xml",
    ".mhtml": "multipart/related",
    ".mht": "multipart/related",
    ".rss": "application/rss+xml",
    ".atom": "application/atom+xml",
    ".eml": "message/rfc822",
    ".tex": "application/x-tex",
    ".bib": "application/x-bibtex",
    ".json": "application/json",
    ".jsonl": "application/x-ndjson",
    ".xml": "application/xml",
    ".yaml": "application/yaml",
    ".yml": "application/yaml",
    ".toml": "application/toml",
    ".srt": "application/x-subrip",
    ".vtt": "text/vtt",
    ".mp3": "audio/mpeg",
    ".m4a": "audio/mp4",
    ".m4b": "audio/mp4",
    ".wav": "audio/wav",
    ".flac": "audio/flac",
    ".aac": "audio/aac",
    ".ogg": "audio/ogg",
    ".opus": "audio/opus",
    ".weba": "audio/webm",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
    ".bmp": "image/bmp",
    ".tif": "image/tiff",
    ".tiff": "image/tiff",
    ".heic": "image/heic",
    ".heif": "image/heif",
    ".avif": "image/avif",
    ".svg": "image/svg+xml",
    ".ico": "image/x-icon",
    ".mp4": "video/mp4",
    ".mkv": "video/x-matroska",
    ".mov": "video/quicktime",
    ".webm": "video/webm",
    ".zip": "application/zip",
    ".py": "text/x-python",
    ".js": "text/javascript",
    ".ts": "text/typescript",
}


def _normalize_ext(name_or_ext: str) -> str:
    raw = str(name_or_ext or "").strip()
    if not raw:
        return ""
    if "/" not in raw and "\\" not in raw:
        if raw.startswith(".") and "." not in raw[1:]:
            return raw.lower()
        if "." not in raw:
            return f".{raw.lower()}"
    return Path(raw).suffix.lower()


def classify_extension(name_or_ext: str) -> str:
    """Classify a file name, path, or extension into its canonical KAS category."""
    ext = _normalize_ext(name_or_ext)
    return EXT_CATEGORY_MAP.get(ext, "other")


def guess_mime_type(name_or_ext: str) -> str:
    """Return a deterministic MIME type for a file name, path, or extension."""
    ext = _normalize_ext(name_or_ext)
    if not ext:
        return "application/octet-stream"
    if ext in _CANONICAL_MIME_MAP:
        return _CANONICAL_MIME_MAP[ext]
    mt, _ = mimetypes.guess_type(f"file{ext}")
    return mt or "application/octet-stream"


__all__ = [
    "ACADEMIC_DOC_EXTS",
    "AUDIO_EXTS",
    "EXT_CATEGORY_MAP",
    "IMAGE_EXTS",
    "TEXT_CODE_EXTS",
    "classify_extension",
    "guess_mime_type",
]

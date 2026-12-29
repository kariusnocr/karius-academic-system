"""Text, HTML, CSV, JSON, LaTeX, Media, Archive readers, structure-aware chunking & cache helpers (L2)."""

from __future__ import annotations

import csv
import io
import json
import re
import shutil
import subprocess
import zipfile
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from karius_academic_system import core as sc
from karius_academic_system.store.fts import build_formula_fts_tokens

MAX_CACHED_TEXT_CHARS = 300_000
MAX_PREVIEW_CHARS = 1_500

GOOGLE_DOC_MIME = "application/vnd.google-apps.document"
GOOGLE_SHEET_MIME = "application/vnd.google-apps.spreadsheet"
GOOGLE_SLIDE_MIME = "application/vnd.google-apps.presentation"

TEXT_EXTENSIONS = {
    "md", "txt", "csv", "tsv", "html", "htm", "json", "py", "js", "yaml", "yml",
    "ini", "cfg", "toml", "sh", "sql", "xml", "css", "tex", "log", "rst",
}
IMAGE_EXTENSIONS = {"jpg", "jpeg", "png", "webp", "gif", "bmp", "tif", "tiff"}
AUDIO_EXTENSIONS = {"mp3", "wav", "flac", "m4a", "aac", "ogg", "wma"}
VIDEO_EXTENSIONS = {"mp4", "mov", "mkv", "avi", "webm", "flv", "wmv"}
ARCHIVE_EXTENSIONS = {"zip", "rar", "7z", "tar", "gz", "bz2"}
EBOOK_MOBI_EXTENSIONS = {"mobi", "azw", "azw3", "prc"}
OLE_EXTENSIONS = {"doc", "xls", "ppt"}

COMPATIBLE_MAGIC_FAMILIES: Dict[str, Set[str]] = {
    "pdf": {"pdf"}, "docx": {"docx", "zip"}, "pptx": {"pptx", "zip"}, "xlsx": {"xlsx", "zip"},
    "epub": {"epub", "zip"}, "zip": {"zip", "docx", "pptx", "xlsx", "epub"}, "rar": {"rar"}, "7z": {"7z"},
    "doc": {"ole", "docx", "rtf", "text"}, "xls": {"ole", "xlsx", "text"}, "ppt": {"ole", "pptx"},
    "mobi": {"mobi"}, "azw": {"mobi"}, "azw3": {"mobi"}, "prc": {"mobi"},
    "fb2": {"xml", "text"}, "djvu": {"djvu"}, "rtf": {"rtf", "text"},
    "jpg": {"jpg"}, "jpeg": {"jpg"}, "png": {"png"}, "gif": {"gif"}, "webp": {"webp"},
    "mp3": {"mp3", "audio"}, "wav": {"wav", "audio"}, "mp4": {"mp4", "video"}, "mov": {"mp4", "video"},
    "m4a": {"mp4", "audio"}, "ts": {"ts", "video", "text"},
}

_HEADING_LINE_RE = re.compile(
    r"^(#{1,4}\s+.+|(?:chương|phần|mục|bài|chapter|section|part)\s+[\dIVXLC]+.*)$",
    re.IGNORECASE,
)


class _HTMLTextExtractor(HTMLParser):
    """Lightweight stdlib HTML/XHTML text and heading extractor."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._skip_depth = 0
        self._in_title = False
        self._curr_heading: Optional[str] = None
        self._heading_buf: List[str] = []
        self.title = ""
        self.meta: Dict[str, str] = {}
        self.headings: List[str] = []
        self.chunks: List[str] = []

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        t = tag.lower()
        if t in {"script", "style", "noscript", "svg"}:
            self._skip_depth += 1
        elif t == "title":
            self._in_title = True
        elif t in {"h1", "h2", "h3"}:
            self._curr_heading, self._heading_buf = t, []
        elif t in {"p", "div", "br", "li", "tr", "section", "article", "blockquote"}:
            self.chunks.append("\n")
        elif t == "meta":
            ad = {k.lower(): (v or "") for k, v in attrs if k}
            name = (ad.get("name") or ad.get("property") or "").lower()
            content = ad.get("content", "").strip()
            if name and content:
                self.meta[name] = content

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in {"script", "style", "noscript", "svg"} and self._skip_depth > 0:
            self._skip_depth -= 1
        elif t == "title":
            self._in_title = False
        elif t in {"h1", "h2", "h3"} and self._curr_heading == t:
            h = _clean_whitespace(" ".join(self._heading_buf))
            if h and h not in self.headings and len(self.headings) < 40:
                self.headings.append(h)
            self._curr_heading, self._heading_buf = None, []
            self.chunks.append("\n")
        elif t in {"p", "div", "li", "tr", "td", "th"}:
            self.chunks.append(" ")

    def handle_data(self, data: str) -> None:
        if self._skip_depth > 0:
            return
        if self._in_title and not self.title:
            self.title = _clean_whitespace(data)
        if self._curr_heading is not None:
            self._heading_buf.append(data)
        self.chunks.append(data)

    def get_text(self) -> str:
        return "\n".join(ln for raw in "".join(self.chunks).splitlines() if (ln := _clean_whitespace(raw)))


def _xml_local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def _clean_whitespace(text: str) -> str:
    return re.sub(r"[ \t\r\f\v]+", " ", (text or "")).strip()


def _normalize_extracted_text(text: str) -> str:
    if not text:
        return ""
    text = sc.nfc(text.replace("\x00", " ").replace("\r\n", "\n").replace("\r", "\n"))
    compact: List[str] = []
    blank_run = 0
    for raw in text.splitlines():
        ln = re.sub(r"[ \t\f\v]+", " ", raw).strip()
        if not ln:
            blank_run += 1
            if blank_run <= 1 and compact:
                compact.append("")
        else:
            blank_run = 0
            compact.append(ln)
    return "\n".join(compact).strip()


def compute_text_stats(text: str, extra: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    norm = text or ""
    out: Dict[str, Any] = {
        "char_count": len(norm),
        "word_count": len(re.findall(r"\w+", norm, flags=re.UNICODE)),
        "line_count": sum(1 for ln in norm.splitlines() if ln.strip()),
    }
    if extra:
        out.update({k: v for k, v in extra.items() if v is not None})
    return out


def _res(status: str, *, metadata: Optional[Dict[str, Any]] = None, stats: Optional[Dict[str, Any]] = None, outline: Optional[List[str]] = None, text: str = "", flags: Optional[List[str]] = None, error: Optional[str] = None) -> Dict[str, Any]:
    out: Dict[str, Any] = {"status": status, "metadata": metadata or {}, "stats": stats if stats is not None else compute_text_stats(text), "outline": outline or [], "text": text, "flags": flags or []}
    if error is not None:
        out["error"] = error
    return out


def _err(error: Any = None, *, status: str = "tep_hong", metadata: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    return _res(status, metadata=metadata, flags=[status], error=str(error) if error is not None else None)


def decode_bytes_smart(raw: bytes) -> Tuple[str, str]:
    """Decode bytes into NFC Unicode using KAS multilingual decoder."""
    from karius_academic_system.foundation.multilingual import decode_bytes_smart as _multi_decode

    return _multi_decode(raw)


def _detect_zip_magic(path: Path) -> str:
    try:
        with zipfile.ZipFile(path, "r") as zf:
            names = set(zf.namelist())
            for marker, fmt in (("word/document.xml", "docx"), ("ppt/presentation.xml", "pptx"), ("xl/workbook.xml", "xlsx"), ("META-INF/container.xml", "epub")):
                if marker in names:
                    return fmt
            if ("mimetype" in names and "epub" in zf.read("mimetype").decode("ascii", errors="ignore")) or any(n.lower().endswith(".opf") for n in names):
                return "epub"
    except Exception:
        pass
    return "zip"


def detect_magic_format(path: Path) -> str:
    """Detect actual file format from header magic bytes."""
    try:
        with open(path, "rb") as f:
            head = f.read(4096)
    except OSError:
        return "unknown"
    if not head:
        return "empty"
    if head.startswith(b"%PDF-") or b"%PDF-1." in head[:1024]:
        return "pdf"
    if head.startswith((b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08")):
        return _detect_zip_magic(path)
    if head.startswith(b"AT&TFORM") and b"DJV" in head[:20]:
        return "djvu"
    for prefix, fmt in (
        (b"Rar!\x1a\x07", "rar"), (b"7z\xbc\xaf\x27\x1c", "7z"), (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1", "ole"),
        (b"\x89PNG\r\n\x1a\n", "png"), (b"\xff\xd8\xff", "jpg"), (b"GIF87a", "gif"), (b"GIF89a", "gif"), (b"{\\rtf", "rtf"),
    ):
        if head.startswith(prefix):
            return fmt
    if head.startswith(b"RIFF") and head[8:12] in (b"WEBP", b"WAVE"):
        return "webp" if head[8:12] == b"WEBP" else "wav"
    if head.startswith(b"ID3") or (len(head) >= 2 and head[0] == 0xFF and (head[1] & 0xE0) == 0xE0):
        return "mp3"
    if len(head) >= 12 and head[4:8] == b"ftyp":
        return "mp4"
    if len(head) >= 68 and head[60:68] in (b"BOOKMOBI", b"TEXtREAd"):
        return "mobi"
    if len(head) >= 564 and head[0] == head[188] == head[376] == 0x47:
        return "ts"
    return "text" if b"\x00" not in head[:512] else "binary"


def check_format_mismatch(ext: str, magic_fmt: str) -> bool:
    ext = (ext or "").lower().lstrip(".")
    if not ext or magic_fmt in {"unknown", "empty", "binary"}:
        return False
    allowed = COMPATIBLE_MAGIC_FAMILIES.get(ext)
    if allowed is not None:
        return magic_fmt not in allowed
    return (ext in TEXT_EXTENSIONS or ext == "opf") and magic_fmt != "text"


def extract_csv_rows(raw_bytes: bytes, *, ext: str = ".csv") -> Dict[str, Any]:
    norm_ext = (ext or ".csv").lower().lstrip(".")
    text, encoding = decode_bytes_smart(raw_bytes)
    delim = "\t" if norm_ext == "tsv" else ","
    if norm_ext != "tsv" and text:
        try:
            delim = csv.Sniffer().sniff(text[:4096], delimiters=",;\t|").delimiter
        except Exception:
            delim = ","
    return {"encoding": encoding, "delimiter": delim, "raw_text": text, "rows": list(csv.reader(io.StringIO(text), delimiter=delim))}


def _parse_markdown_outline(text: str, meta: Dict[str, Any]) -> List[str]:
    if m_fm := re.match(r"^---\s*\n(.*?)\n---\s*\n", text, flags=re.DOTALL):
        for ln in m_fm.group(1).splitlines():
            if ":" in ln:
                k, v = ln.split(":", 1)
                if (kl := k.strip().lower()) in {"title", "author", "tags", "date", "category"} and (vc := v.strip().strip("\"'")):
                    meta[kl] = vc
    outline = [_clean_whitespace(m.group(2)) for ln in text.splitlines() if (m := re.match(r"^(#{1,3})\s+(.+)$", ln.strip())) and _clean_whitespace(m.group(2))][:40]
    if not meta.get("title") and outline:
        meta["title"] = outline[0]
    return outline


def _parse_latex_outline(text: str, meta: Dict[str, Any]) -> List[str]:
    if m_t := re.search(r"\\title\{([^}]+)\}", text):
        meta["title"] = _clean_whitespace(m_t.group(1))
    if m_a := re.search(r"\\author\{([^}]+)\}", text):
        meta["author"] = _clean_whitespace(m_a.group(1))
    return [_clean_whitespace(m.group(2)) for m in re.finditer(r"\\(chapter|section|subsection)\*?\{([^}]+)\}", text) if _clean_whitespace(m.group(2))][:40]


def read_text_like_file(path: Path, ext: str) -> Dict[str, Any]:
    """Read MD, TXT, CSV, TSV, JSON, HTML, LaTeX, and source code files."""
    try:
        raw = path.read_bytes()
    except OSError as e:
        return _err(e)
    ext = (ext or "").lower().lstrip(".")
    if ext in {"csv", "tsv"}:
        parsed = extract_csv_rows(raw, ext=ext)
        rows = parsed["rows"]
        header = [c.strip() for c in rows[0]] if rows else []
        norm = _normalize_extracted_text("\n".join(" | ".join(c.strip() for c in r if c.strip()) for r in rows[:250]))
        return _res("ok" if norm else "tep_rong", metadata={"encoding": parsed["encoding"]}, stats=compute_text_stats(norm, {"rows": len(rows), "columns": len(header)}), outline=[h for h in header if h][:30], text=norm, flags=[] if norm else ["tep_rong"])
    text, encoding = decode_bytes_smart(raw)
    meta: Dict[str, Any] = {"encoding": encoding}
    outline: List[str] = []
    if ext in {"html", "htm"}:
        p = _HTMLTextExtractor()
        p.feed(text)
        if p.title:
            meta["title"] = p.title
        meta.update({k: p.meta[k] for k in ("author", "description", "keywords") if k in p.meta})
        outline, norm = p.headings, _normalize_extracted_text(p.get_text())
    elif ext == "json":
        try:
            obj = json.loads(text)
            if isinstance(obj, dict):
                outline = [str(k) for k in list(obj.keys())[:30]]
                meta.update(json_type="object", key_count=len(obj))
            elif isinstance(obj, list):
                meta.update(json_type="array", item_count=len(obj))
            norm = _normalize_extracted_text(text[:MAX_CACHED_TEXT_CHARS])
        except json.JSONDecodeError as e:
            return _res("tep_hong", metadata=meta, stats=compute_text_stats(text), text=_normalize_extracted_text(text[:10_000]), flags=["tep_hong"], error=f"JSON không hợp lệ: {e}")
    elif ext == "md":
        outline, norm = _parse_markdown_outline(text, meta), _normalize_extracted_text(text)
    elif ext == "tex":
        outline, norm = _parse_latex_outline(text, meta), _normalize_extracted_text(text)
    else:
        if ext in {"py", "ts", "js", "sh"}:
            outline = [f"{m.group(1)} {m.group(2)}" for ln in text.splitlines() if (m := re.match(r"^\s*(def|class|function|async\s+def|export\s+function|export\s+class)\s+([A-Za-z_][A-Za-z0-9_]*)", ln))][:50]
        norm = _normalize_extracted_text(text)
    return _res("ok" if norm else "tep_rong", metadata=meta, outline=outline, text=norm, flags=[] if norm else ["tep_rong"])


def read_ole_legacy_file(path: Path) -> Dict[str, Any]:
    try:
        raw = path.read_bytes()
    except OSError as e:
        return _err(e)
    if not raw.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"):
        return read_text_like_file(path, "txt")
    chunks = [
        s for m in re.finditer(rb"(?:[\x20-\x7e\r\n\t]\x00|[\x00-\xff][\x01-\x02\x1e-\x20]){8,}", raw)
        if len(s := m.group(0).decode("utf-16-le", errors="ignore").strip()) >= 8 and not s.startswith(("Root Entry", "WordDocument", "SummaryInformation", "DocumentSummary"))
    ]
    chunks.extend(
        s for m in re.finditer(rb"[\x20-\x7e\r\n\t]{16,}", raw)
        if not any(k in (s := m.group(0).decode("latin-1", errors="ignore").strip()) for k in ("Root Entry", "Microsoft", "Normal.dot", "Times New Roman", "Arial", "Calibri", "MSWordDoc"))
        and sum(c.isalpha() for c in s) >= len(s) * 0.55
    )
    norm_text = _normalize_extracted_text("\n".join(chunks[:400]))
    return _res("ok" if norm_text else "tep_rong", text=norm_text, flags=[] if norm_text else ["tep_rong"])


def read_image_file(path: Path, enable_ocr: bool = False) -> Dict[str, Any]:
    meta: Dict[str, Any] = {}
    stats: Dict[str, Any] = {}
    flags: List[str] = []
    text = ""
    try:
        from PIL import ExifTags, Image  # type: ignore

        with Image.open(path) as img:
            stats["width"], stats["height"] = img.size
            meta.update(image_format=img.format or "", color_mode=img.mode or "")
            if exif_fn := getattr(img, "getexif", None):
                tmap = {ExifTags.TAGS.get(k, str(k)): v for k, v in exif_fn().items()}
                for sk, dk in (("ImageDescription", "title"), ("Artist", "author"), ("DateTimeOriginal", "created"), ("DateTime", "modified"), ("Make", "camera_make"), ("Model", "camera_model")):
                    if tmap.get(sk):
                        meta[dk] = str(tmap[sk]).strip()
    except Exception as e:
        return _err(e)

    if enable_ocr and shutil.which("tesseract"):
        try:
            proc = subprocess.run(["tesseract", str(path), "stdout", "-l", "vie+eng"], capture_output=True, text=True, timeout=35)
            if proc.returncode == 0 and (norm_o := _normalize_extracted_text(proc.stdout or "")):
                text = norm_o
                flags.append("da_ocr")
        except Exception:
            pass
    summary = text or f"Ảnh {meta.get('image_format', '')} {stats.get('width', 0)}x{stats.get('height', 0)} ({meta.get('color_mode', '')})".strip()
    return _res("ok", metadata=meta, stats=compute_text_stats(text, stats), text=summary, flags=flags)


def _probe_ffprobe_media(path: Path) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    meta: Dict[str, Any] = {}
    extra: Dict[str, Any] = {}
    tag_map = {"title": "title", "artist": "author", "album_artist": "author", "author": "author", "album": "album", "genre": "subject", "date": "date", "year": "date", "creation_time": "date"}
    if not shutil.which("ffprobe"):
        return meta, extra
    try:
        proc = subprocess.run(["ffprobe", "-v", "quiet", "-print_format", "json", "-show_format", "-show_streams", str(path)], capture_output=True, text=True, timeout=30)
        if proc.returncode != 0 or not proc.stdout.strip():
            return meta, extra
        info = json.loads(proc.stdout)
        fmt = info.get("format") or {}
        if fmt.get("duration"):
            extra["duration_sec"] = round(float(fmt["duration"]), 2)
        if fmt.get("bit_rate") and str(fmt["bit_rate"]).isdigit():
            extra["bitrate_kbps"] = round(int(fmt["bit_rate"]) / 1000)
        for k, v in (fmt.get("tags") or {}).items():
            if (kl := k.lower()) in tag_map and (val := str(v).strip()):
                meta[tag_map[kl]] = val
        for st in info.get("streams") or []:
            ct, cn = st.get("codec_type"), st.get("codec_name", "")
            if ct == "video" and "video_codec" not in extra:
                extra["video_codec"] = cn
                if st.get("width") and st.get("height"):
                    extra["width"], extra["height"] = int(st["width"]), int(st["height"])
            elif ct == "audio" and "audio_codec" not in extra:
                extra["audio_codec"] = cn
                if st.get("sample_rate") and str(st["sample_rate"]).isdigit():
                    extra["sample_rate"] = int(st["sample_rate"])
    except Exception:
        pass
    return meta, extra


def read_media_file(path: Path) -> Dict[str, Any]:
    meta, extra = _probe_ffprobe_media(path)
    try:
        raw = path.read_bytes()
        if len(raw) >= 128 and raw[-128:-125] == b"TAG":
            for sl, k in ((slice(-125, -95), "title"), (slice(-95, -65), "author"), (slice(-65, -35), "album")):
                if val := raw[sl].rstrip(b"\x00 ").decode("utf-8", errors="ignore").strip():
                    meta.setdefault(k, val)
    except Exception:
        pass
    if not extra and not meta:
        return _err()
    text = "\n".join(f"{k}: {v}" for k, v in {**meta, **extra}.items() if v is not None)
    return _res("ok", metadata=meta, stats=compute_text_stats(text, extra), outline=[meta["title"]] if meta.get("title") else [], text=text)


def extract_zip_entries(path: Path, *, max_entries: int = 500, deep_test: bool = False, inner_path: str = "", max_inner_bytes: int = 512 * 1024) -> Dict[str, Any]:
    entries: List[Dict[str, Any]] = []
    file_names: List[str] = []
    uncompressed = 0
    encrypted = corrupted = False
    inner_content = inner_encoding = ""
    with zipfile.ZipFile(path, "r") as zf:
        infolist = zf.infolist()
        for info in infolist:
            if not info.is_dir():
                file_names.append(info.filename)
                uncompressed += int(info.file_size or 0)
            encrypted = encrypted or bool(info.flag_bits & 0x1)
        entries = [{"name": i.filename, "size": int(i.file_size or 0), "compressed_size": int(i.compress_size or 0), "is_dir": i.is_dir()} for i in infolist[: max(1, int(max_entries))]]
        if deep_test and not encrypted and zf.testzip() is not None:
            corrupted = True
        if inner_path and inner_path in zf.namelist():
            inner_content, inner_encoding = decode_bytes_smart(zf.read(inner_path)[:max_inner_bytes])
    return {"entries": entries, "file_names": file_names, "uncompressed_bytes": uncompressed, "encrypted": encrypted, "corrupted": corrupted, "inner_path": inner_path, "inner_content": inner_content, "inner_encoding": inner_encoding}


def _read_7z_entries(path: Path, deep_test: bool) -> Tuple[List[str], int, bool, bool]:
    entries: List[str] = []
    uncompressed, encrypted, corrupted = 0, False, False
    try:
        proc = subprocess.run(["7z", "l", "-slt", str(path)], capture_output=True, text=True, timeout=45)
        if proc.returncode != 0:
            return [], 0, False, True
        curr_p, is_dir = "", False
        for ln in (x.strip() for x in proc.stdout.splitlines()):
            if ln.startswith("Path = "):
                curr_p, is_dir = ln[7:].strip(), False
            elif ln.startswith("Folder = +"):
                is_dir = True
            elif ln.startswith("Size = ") and not is_dir:
                if (val := ln[7:].strip()).isdigit():
                    uncompressed += int(val)
                if curr_p and curr_p != str(path):
                    entries.append(curr_p)
            elif ln.startswith("Encrypted = +"):
                encrypted = True
        if deep_test and not encrypted and subprocess.run(["7z", "t", str(path)], capture_output=True, text=True, timeout=60).returncode != 0:
            corrupted = True
    except Exception:
        corrupted = True
    return entries, uncompressed, encrypted, corrupted


def read_archive_file(path: Path, ext: str, deep_test: bool = False) -> Dict[str, Any]:
    ext = (ext or "").lower().lstrip(".")
    if ext == "zip" or detect_magic_format(path) == "zip":
        try:
            zr = extract_zip_entries(path, max_entries=500, deep_test=deep_test)
            entries, uncompressed, encrypted, corrupted = list(zr["file_names"]), int(zr["uncompressed_bytes"]), bool(zr["encrypted"]), bool(zr["corrupted"])
        except Exception as e:
            return _err(e)
    elif shutil.which("7z"):
        entries, uncompressed, encrypted, corrupted = _read_7z_entries(path, deep_test)
    else:
        return _err()

    flags = [*([ "co_mat_khau"] if encrypted else []), *(["tep_hong"] if corrupted else [])]
    ext_counts: Dict[str, int] = {}
    for entry in entries:
        if sub_ext := sc.split_ext(Path(entry).name)[1].lower():
            ext_counts[sub_ext] = ext_counts.get(sub_ext, 0) + 1
    top_exts = ", ".join(f".{k} ({v})" for k, v in sorted(ext_counts.items(), key=lambda x: -x[1])[:8])
    text = "\n".join(entries[:500])
    status = "tep_hong" if corrupted else ("co_mat_khau" if encrypted else "ok")
    return _res(status, metadata={"top_extensions": top_exts} if top_exts else {}, stats=compute_text_stats(text, {"archive_entries": len(entries), "uncompressed_bytes": uncompressed, "encrypted": encrypted}), outline=entries[:25], text=text, flags=flags)


def _split_atomic_blocks(page_text: str) -> List[str]:
    """Split a page into atomic units keeping headings, pipe tables, and `$$...$$` equations unbroken."""
    lines = (page_text or "").splitlines()
    blocks: List[str] = []
    buf: List[str] = []
    i, n = 0, len(lines)

    def _flush() -> None:
        if buf:
            txt = "\n".join(buf).strip()
            if txt:
                blocks.append(txt)
            buf.clear()

    while i < n:
        ln = lines[i]
        stripped = ln.strip()
        if not stripped:
            _flush()
            i += 1
            continue
        if stripped.startswith(("$$", r"\[")):
            _flush()
            end_tok = "$$" if stripped.startswith("$$") else r"\]"
            eq_lines = [ln]
            if not (stripped.endswith(end_tok) and len(stripped) > len(end_tok) * 2):
                i += 1
                while i < n:
                    eq_lines.append(lines[i])
                    if lines[i].strip().endswith(end_tok):
                        break
                    i += 1
            blocks.append("\n".join(eq_lines).strip())
            i += 1
            continue
        if "|" in stripped and i + 1 < n and re.match(r"^\s*\|?[\s:\-]+\|[\s:\-|]*$", lines[i + 1]):
            _flush()
            tbl = [ln, lines[i + 1]]
            i += 2
            while i < n and "|" in lines[i] and lines[i].strip():
                tbl.append(lines[i])
                i += 1
            blocks.append("\n".join(tbl).strip())
            continue
        if len(stripped) <= 100 and _HEADING_LINE_RE.match(stripped):
            _flush()
            blocks.append(stripped)
            i += 1
            continue
        buf.append(ln)
        i += 1
    _flush()
    return blocks


def _flush_structure_buf(
    out: List[Tuple[int, str, str, str]],
    pno: int,
    heading: str,
    buf: List[str],
) -> int:
    if buf:
        body = "\n\n".join(buf)
        loc = f"page:{pno}" if pno > 0 else (f"sec:{heading[:40]}" if heading else "")
        out.append((pno, heading, body, loc))
        buf.clear()
    return 0


def split_structure_aware_chunks(text: str, *, target_chars: int = 1200, max_chunks: int = 500) -> List[Tuple[int, str, str, str]]:
    """L2 structure-aware chunker preserving headings, tables, and `$$...$$` display equations."""
    pages = (text or "").split("\f")
    multi_page = len(pages) > 1
    out: List[Tuple[int, str, str, str]] = []
    for p_idx, page in enumerate(pages, 1):
        pno = p_idx if multi_page else 0
        heading = ""
        buf: List[str] = []
        size = 0

        for blk in _split_atomic_blocks(page):
            first = blk.splitlines()[0].strip()
            is_atomic = blk.startswith(("$$", r"\[")) or ("\n|" in blk or blk.startswith("|"))
            if len(first) <= 100 and _HEADING_LINE_RE.match(first):
                size = _flush_structure_buf(out, pno, heading, buf)
                heading = first.lstrip("# ").strip()
            if is_atomic and size > 0 and size + len(blk) > target_chars:
                size = _flush_structure_buf(out, pno, heading, buf)
            buf.append(blk)
            size += len(blk)
            if size >= target_chars:
                size = _flush_structure_buf(out, pno, heading, buf)
        _flush_structure_buf(out, pno, heading, buf)
        if len(out) >= max_chunks:
            break
    return out[:max_chunks]


def cache_record_path(file_id: str) -> Path:
    return sc.content_cache_dir() / "records" / f"{re.sub(r'[^A-Za-z0-9_-]', '_', file_id)}.json"


def cache_text_path(file_id: str) -> Path:
    return sc.content_cache_dir() / "text" / f"{re.sub(r'[^A-Za-z0-9_-]', '_', file_id)}.txt"


def load_cached_record(file_id: str, modified_time: Optional[str] = None, include_text: bool = False) -> Optional[Dict[str, Any]]:
    rec = sc.read_json(cache_record_path(file_id))
    if not isinstance(rec, dict) or (modified_time and rec.get("modifiedTime") and rec.get("modifiedTime") != modified_time):
        return None
    if include_text:
        tp = cache_text_path(file_id)
        rec["text"] = tp.read_text(encoding="utf-8") if tp.exists() else rec.get("text_preview", "")
    return rec


def index_text_into_db(file_id: str, text: str, record: Optional[Dict[str, Any]] = None, db: Any = None) -> bool:
    """Index extracted text into SQLite WAL with structure-aware chunks & `formula_tokens` (pure L2)."""
    try:
        from karius_academic_system.store.sqlite_store import StorageDB

        own = db is None
        handle = db if db is not None else StorageDB()
        try:
            if (text or "").strip():
                rec = record or {}
                _ = build_formula_fts_tokens(text[:4096])
                handle.upsert_doc_chunks(
                    file_id, text,
                    modified_time=str(rec["modifiedTime"]) if rec.get("modifiedTime") else None,
                    sha256=str(rec.get("sha256", "") or ""),
                    chunks=split_structure_aware_chunks(text),
                )
            else:
                handle.delete_doc_chunks(file_id)
        finally:
            if own:
                handle.close()
        return True
    except Exception:
        return False


def save_cached_record(record: Dict[str, Any], text: str = "") -> Dict[str, Any]:
    fid = record["id"]
    clean = {k: v for k, v in record.items() if k != "text"}
    trimmed = (text or "")[:MAX_CACHED_TEXT_CHARS]
    clean["text_preview"] = trimmed[:MAX_PREVIEW_CHARS]
    sc.write_json(cache_record_path(fid), clean)
    cache_text_path(fid).write_text(trimmed, encoding="utf-8")
    index_text_into_db(fid, trimmed, clean)
    return clean


def iter_cached_records(branch: Optional[str] = None, include_text: bool = False, index: Optional[dict] = None) -> List[Dict[str, Any]]:
    nb = sc.normalize_branch(branch)
    prefix = nb.rstrip("/") + "/" if nb else ""
    id_to_entry: Dict[str, Tuple[str, dict]] = sc.build_id_map(index)[1] if index else {}
    out: List[Dict[str, Any]] = []
    for p in sorted((sc.content_cache_dir() / "records").glob("*.json")):
        rec = sc.read_json(p)
        if not isinstance(rec, dict) or not rec.get("id"):
            continue
        fid = rec["id"]
        if fid in id_to_entry:
            pp, item = id_to_entry[fid]
            rec.update(parent_path=pp, name=item.get("name", rec.get("name", "")), path=f"{pp}/{item.get('name', rec.get('name', ''))}")
        pval = rec.get("path") or rec.get("parent_path") or ""
        if nb and not (pval == nb or pval.startswith(prefix)):
            continue
        if include_text:
            tp = cache_text_path(fid)
            rec["text"] = tp.read_text(encoding="utf-8") if tp.exists() else rec.get("text_preview", "")
        out.append(rec)
    return out


def backfill_content_index(db: Any = None) -> Dict[str, int]:
    from karius_academic_system.store.sqlite_store import StorageDB

    own = db is None
    handle = db if db is not None else StorageDB()
    done = skipped = 0
    try:
        for rec in iter_cached_records(include_text=True):
            txt = rec.get("text") or ""
            if txt.strip() and index_text_into_db(rec["id"], txt, rec, db=handle):
                done += 1
            else:
                skipped += 1
    finally:
        if own:
            handle.close()
    return {"indexed": done, "skipped": skipped}


def cache_stats(index: Optional[dict] = None) -> Dict[str, Any]:
    recs = iter_cached_records(include_text=False, index=index)
    by_status: Dict[str, int] = {}
    by_ext: Dict[str, int] = {}
    by_flag: Dict[str, int] = {}
    words = chars = 0
    for r in recs:
        st, ex = r.get("status", "ok"), r.get("ext") or "(không đuôi)"
        by_status[st] = by_status.get(st, 0) + 1
        by_ext[ex] = by_ext.get(ex, 0) + 1
        for fl in r.get("flags", []):
            by_flag[fl] = by_flag.get(fl, 0) + 1
        so = r.get("stats") or {}
        words += int(so.get("word_count") or 0)
        chars += int(so.get("char_count") or 0)
    return {"total_cached": len(recs), "total_words": words, "total_chars": chars, "by_status": by_status, "by_ext": by_ext, "by_flag": by_flag}

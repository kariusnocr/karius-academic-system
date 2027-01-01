"""Unified Multimodal Ingestor (`universal_ingestor.py`, L3, `<= 500 LOC`, `CC <= 18`)."""

from __future__ import annotations

import email
import email.policy
import hashlib
import json
import re
import stat
import tempfile
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple, Union

from karius_academic_system.core.file_types import AUDIO_EXTS as AUDIO_EXTENSIONS
from karius_academic_system.core.file_types import IMAGE_EXTS as IMAGE_EXTENSIONS
from karius_academic_system.foundation.multilingual import decode_bytes_smart
from karius_academic_system.media.readers.ebooks import extract_rtf_plain_text
from karius_academic_system.studio.audio.transcriber import probe_audio_file, transcribe_audio_file
from karius_academic_system.studio.core.ir import BlockType, CanonicalDocument, DocBlock, DocumentMetadata
from karius_academic_system.studio.ingestors.web_ingestor import (
    extract_web_content,
    ingest_web_to_canonical,
    is_web_url,
)
from karius_academic_system.studio.vision.vision_llm import VisionLLMClient

CODE_EXTENSIONS = frozenset({
    ".py", ".js", ".jsx", ".ts", ".tsx", ".c", ".cc", ".cpp", ".h", ".hpp", ".cs", ".java",
    ".go", ".rs", ".php", ".rb", ".swift", ".kt", ".sql", ".sh", ".bash", ".ps1", ".bat",
    ".css", ".scss", ".lua", ".r", ".dart",
})
STRUCTURED_TEXT_EXTENSIONS = frozenset({".yaml", ".yml", ".toml", ".ini", ".cfg", ".conf", ".log", ".env", ".tex", ".bib", ".rst"})
WEB_FILE_EXTENSIONS = frozenset({".html", ".htm", ".xhtml", ".mhtml", ".mht", ".rss", ".atom"})

_CHECKPOINT_KEYS = frozenset({
    "doc_id", "checkpoint_version", "kss_checkpoint", "kas_checkpoint", "canonical_document",
    "envelope", "pipeline_stage", "segments", "frames", "scenes",
    "completeness_audit", "anatomical_progression", "video_report",
})

_DIRECT_EXT_KINDS: Dict[str, str] = {
    ".mhtml": "web_mhtml", ".mht": "web_mhtml", ".rss": "web_feed", ".atom": "web_feed",
    ".html": "html", ".htm": "html", ".xhtml": "html",
    ".srt": "subtitle", ".vtt": "subtitle", ".svg": "svg",
    ".rtf": "rtf", ".eml": "eml", ".md": "markdown", ".markdown": "markdown",
    ".csv": "csv", ".tsv": "csv", ".pdf": "pdf",
    ".docx": "docx", ".pptx": "pptx", ".xlsx": "xlsx", ".epub": "epub",
}


@dataclass
class TimeROI:
    """Time Region of Interest for audio/video sources."""

    start_sec: Optional[float] = None
    end_sec: Optional[float] = None

    def __post_init__(self) -> None:
        if self.start_sec is not None:
            self.start_sec = float(self.start_sec)
            if self.start_sec < 0.0:
                raise ValueError(f"start_sec phải >= 0, nhận được: {self.start_sec}")
        if self.end_sec is not None:
            self.end_sec = float(self.end_sec)
            if self.end_sec < 0.0:
                raise ValueError(f"end_sec phải >= 0, nhận được: {self.end_sec}")
        if self.start_sec is not None and self.end_sec is not None and self.end_sec <= self.start_sec:
            raise ValueError(f"end_sec ({self.end_sec}) phải lớn hơn nghiêm ngặt start_sec ({self.start_sec}).")

    @property
    def duration_sec(self) -> Optional[float]:
        return round(self.end_sec - self.start_sec, 6) if (self.start_sec is not None and self.end_sec is not None) else None

    @property
    def is_active(self) -> bool:
        return self.start_sec is not None or self.end_sec is not None

    def to_dict(self) -> Dict[str, Any]:
        return {"start_sec": self.start_sec, "end_sec": self.end_sec, "duration_sec": self.duration_sec}

    @classmethod
    def from_dict(cls, data: Optional[Dict[str, Any]]) -> Optional["TimeROI"]:
        return cls(start_sec=data.get("start_sec"), end_sec=data.get("end_sec")) if data else None


def load_checkpoint_json(path: Union[str, Path], *, max_bytes: int = 50 * 1024 * 1024) -> Dict[str, Any]:
    """Safely load and validate a `.json` checkpoint file."""
    p = Path(path).expanduser().resolve()
    if not p.is_file():
        raise FileNotFoundError(f"Không tìm thấy tệp checkpoint JSON: {p}")
    size = p.stat().st_size
    if size > max_bytes:
        raise ValueError(f"Tệp checkpoint vượt giới hạn dung lượng cho phép ({size} > {max_bytes} bytes).")
    raw_bytes = p.read_bytes()
    text, encoding = decode_bytes_smart(raw_bytes)
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Tệp JSON không hợp lệ tại `{p.name}`: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"Tệp checkpoint JSON phải có đối tượng gốc dạng dict, nhận được: {type(data).__name__}.")
    keys = set(data.keys())
    return {
        "path": str(p), "encoding": encoding, "size_bytes": size,
        "sha256": hashlib.sha256(raw_bytes).hexdigest(),
        "is_checkpoint": ({"doc_id", "blocks", "metadata"} <= keys) or bool(keys & _CHECKPOINT_KEYS),
        "payload": data,
    }


@dataclass
class UniversalProcessResult:
    """Unified multimodal processing summary."""

    source: str
    detected_kind: str
    title: str
    doc_id: str
    word_count: int
    block_count: int
    media_summary: Dict[str, Any] = field(default_factory=dict)
    preview: str = ""
    warnings: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


class ArchiveSecurityError(ValueError):
    """Raised when an archive violates Zip-Slip, symlink, Zip-Bomb, or max-depth security limits."""


_XML_ROOT_TAG_RE = re.compile(r"<\s*([A-Za-z_][\w:.-]*)(?:\s|>|/)")
_XML_PROLOG_STRIP_RE = re.compile(r"(?:<\?[\s\S]*?\?>|<!--[\s\S]*?-->|<!DOCTYPE[^>]*>)", re.IGNORECASE)


def _sniff_xml_kind(p: Path) -> str:
    if not p.is_file():
        return "xml"
    try:
        head = p.read_bytes()[:4096].decode("utf-8", errors="ignore")
    except OSError:
        return "xml"
    cleaned = _XML_PROLOG_STRIP_RE.sub("", head).lstrip()
    m_root = _XML_ROOT_TAG_RE.match(cleaned)
    root_name = m_root.group(1).rsplit(":", 1)[-1].lower() if m_root else ""
    if root_name in {"rss", "feed"}:
        return "web_feed"
    if root_name in {"article", "pmc-articleset"}:
        return "jats_xml"
    if root_name in {"tei", "teicorpus"}:
        return "tei_xml"
    return "xml"


def _inspect_ambiguous_ext(p: Path, ext: str) -> str:
    if ext == ".xml":
        return _sniff_xml_kind(p)
    if ext == ".json":
        if p.is_file():
            try:
                data = json.loads(p.read_text(encoding="utf-8", errors="replace"))
                if isinstance(data, dict) and {"doc_id", "blocks", "metadata"} <= set(data.keys()):
                    return "kas_ir_json"
            except Exception:
                pass
        return "json"
    if ext == ".zip" and p.is_file():
        try:
            with zipfile.ZipFile(p, "r") as zf:
                names = set(zf.namelist())
                for marker, k in (("word/document.xml", "docx"), ("ppt/presentation.xml", "pptx"), ("xl/workbook.xml", "xlsx"), ("META-INF/container.xml", "epub")):
                    if marker in names:
                        return k
        except Exception:
            pass
    return "zip_archive"


def detect_universal_kind(source: str | Path) -> str:
    """Detect source kind across web URLs, audio, images, documents, email, code, and archives."""
    raw = str(source or "").strip()
    if is_web_url(raw):
        return "web_url"
    p = Path(raw)
    if p.is_dir():
        return "image_folder" if any(f.is_file() and f.suffix.lower() in IMAGE_EXTENSIONS for f in p.iterdir()) else "folder"
    ext = p.suffix.lower()
    if ext in _DIRECT_EXT_KINDS:
        return _DIRECT_EXT_KINDS[ext]
    if ext in AUDIO_EXTENSIONS:
        return "audio"
    if ext in IMAGE_EXTENSIONS:
        return "image"
    if ext in {".xml", ".json", ".zip"}:
        return _inspect_ambiguous_ext(p, ext)
    if ext in CODE_EXTENSIONS:
        return "code"
    if ext in STRUCTURED_TEXT_EXTENSIONS:
        return "structured_text"
    return "txt"


def extract_rtf_text(raw_rtf: str) -> str:
    """Decode plain text from an RTF string (delegates to L2 `media.readers.ebooks.extract_rtf_plain_text`)."""
    return extract_rtf_plain_text(raw_rtf)


def extract_svg_text(svg_path: Path) -> Tuple[str, List[str]]:
    """Extract `<title>`, `<desc>`, and `<text>` nodes from an `.svg` vector image."""
    raw = svg_path.read_text(encoding="utf-8", errors="replace")
    title, texts = "", []
    try:
        for el in ET.fromstring(raw.encode("utf-8", errors="replace")).iter():
            local = el.tag.rsplit("}", 1)[-1].lower()
            content = " ".join("".join(el.itertext()).split()).strip()
            if not content:
                continue
            if local == "title" and not title:
                title = content
            elif local in {"desc", "text"}:
                texts.append(content)
    except ET.ParseError:
        pass
    return title or svg_path.stem, list(dict.fromkeys(texts))


def _extract_eml_parts(msg: Any) -> Tuple[List[str], List[str], List[str]]:
    plain_parts: List[str] = []
    html_parts: List[str] = []
    attachments: List[str] = []
    parts = list(msg.walk()) if msg.is_multipart() else [msg]
    for part in parts:
        if msg.is_multipart() and part.is_multipart():
            continue
        disp, fname = str(part.get_content_disposition() or "").lower(), part.get_filename()
        if disp == "attachment" or fname:
            attachments.append(str(fname or part.get_content_type()))
            continue
        payload = part.get_payload(decode=True)
        if not isinstance(payload, (bytes, bytearray)):
            continue
        decoded = payload.decode(part.get_content_charset() or "utf-8", errors="replace").strip()
        if not decoded:
            continue
        if part.get_content_type() == "text/plain":
            plain_parts.append(decoded)
        elif part.get_content_type() == "text/html":
            html_parts.append(decoded)
    return plain_parts, html_parts, attachments


def extract_eml_to_document(eml_path: Path, *, title: str = "") -> CanonicalDocument:
    """Convert `.eml` email into `CanonicalDocument`."""
    msg = email.message_from_bytes(eml_path.read_bytes(), policy=email.policy.default)
    subj, sender, to_addr, date_hdr = (str(msg.get(k) or "").strip() for k in ("Subject", "From", "To", "Date"))
    blocks: List[DocBlock] = []
    if hdr_text := " · ".join(x for x in (f"Từ: {sender}" if sender else "", f"Đến: {to_addr}" if to_addr else "", f"Ngày: {date_hdr}" if date_hdr else "") if x):
        blocks.append(DocBlock(BlockType.CALLOUT, callout_kind="note", text=hdr_text))
    plain_parts, html_parts, attachments = _extract_eml_parts(msg)
    if plain_parts:
        blocks.extend(DocBlock(BlockType.PARAGRAPH, text=p.strip()) for p in re.split(r"\r?\n\s*\r?\n", "\n\n".join(plain_parts)) if p.strip())
    elif html_parts:
        blocks.extend(extract_web_content("\n".join(html_parts), strip_chrome=False)[0].blocks)
    if attachments:
        blocks.append(DocBlock(BlockType.HEADING_2, text="Tệp đính kèm"))
        blocks.extend(DocBlock(BlockType.LIST_ITEM, text=att) for att in attachments)
    return CanonicalDocument(
        metadata=DocumentMetadata(title=title or subj or eml_path.stem, authors=[sender] if sender else [], source_path=str(eml_path), source_type="eml", pipeline_used="ingestors:eml", extra={"email_from": sender, "email_to": to_addr, "email_date": date_hdr, "attachments": attachments}),
        blocks=blocks,
    )


def _is_safe_zip_member(name: str) -> bool:
    if not name or "\x00" in name:
        return False
    norm = name.replace("\\", "/")
    parts = [seg for seg in norm.split("/") if seg]
    return not (
        norm.startswith("/")
        or ".." in parts
        or (parts and ":" in parts[0])
    )


def _is_zip_symlink(info: zipfile.ZipInfo) -> bool:
    mode = (info.external_attr >> 16) & 0o170000
    return stat.S_ISLNK(mode)


def _resolve_safe_dest(dest_root: Path, member_name: str) -> Path:
    if not _is_safe_zip_member(member_name):
        raise ArchiveSecurityError(f"Zip-Slip path traversal rejected: {member_name!r}")
    rel = Path(*[seg for seg in member_name.replace("\\", "/").split("/") if seg and seg != "."])
    target = (dest_root / rel).resolve()
    if not target.is_relative_to(dest_root):
        raise ArchiveSecurityError(f"Zip-Slip target escapes destination directory: {member_name!r}")
    cur = target.parent
    while cur != dest_root and cur.is_relative_to(dest_root):
        if cur.is_symlink():
            raise ArchiveSecurityError(f"Symlink directory encountered in extraction path: {cur}")
        cur = cur.parent
    return target


def _stream_zip_entry(
    zf: zipfile.ZipFile, info: zipfile.ZipInfo, target: Path, state: Dict[str, int],
    *, max_total_bytes: int, max_ratio: float,
) -> None:
    if info.file_size > 0 and (info.file_size / float(max(info.compress_size, 1))) > max_ratio:
        raise ArchiveSecurityError(f"Zip-Bomb compression ratio exceeded on {info.filename!r}.")
    if state["total_bytes"] + info.file_size > max_total_bytes:
        raise ArchiveSecurityError(f"Archive cumulative size exceeds limit ({max_total_bytes} bytes).")
    target.parent.mkdir(parents=True, exist_ok=True)
    written = 0
    try:
        with zf.open(info, "r") as src, target.open("wb") as dst:
            while chunk := src.read(65536):
                written += len(chunk)
                state["total_bytes"] += len(chunk)
                if state["total_bytes"] > max_total_bytes:
                    raise ArchiveSecurityError(f"Archive decompressed stream exceeds limit ({max_total_bytes} bytes).")
                if written > 0 and (written / float(max(info.compress_size, 1))) > max_ratio:
                    raise ArchiveSecurityError(f"Zip-Bomb streaming ratio exceeded on {info.filename!r}.")
                outer_sz = state.get("outer_archive_bytes", 0)
                if outer_sz > 0 and state["total_bytes"] > 65536 and (state["total_bytes"] / float(outer_sz)) > max_ratio:
                    raise ArchiveSecurityError(f"Zip-Bomb cumulative archive ratio exceeded on {info.filename!r}.")
                dst.write(chunk)
    except Exception:
        if target.exists():
            target.unlink(missing_ok=True)
        raise


def _extract_zip_recursive(
    zip_path: Path, dest_root: Path, current_dir: Path, depth: int, state: Dict[str, int],
    extracted: List[Path], *, max_depth: int, max_files: int, max_total_bytes: int, max_ratio: float,
) -> None:
    if depth > max_depth:
        raise ArchiveSecurityError(f"Archive nesting depth {depth} exceeds max_depth={max_depth}.")
    with zipfile.ZipFile(zip_path, "r") as zf:
        for info in zf.infolist():
            if _is_zip_symlink(info):
                raise ArchiveSecurityError(f"Symlink entry forbidden in archive: {info.filename!r}")
            target = _resolve_safe_dest(current_dir, info.filename)
            if not target.is_relative_to(dest_root):
                raise ArchiveSecurityError(f"Zip-Slip target escapes sandbox root: {info.filename!r}")
            if info.is_dir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            state["file_count"] += 1
            if state["file_count"] > max_files:
                raise ArchiveSecurityError(f"Archive file count exceeds max_files={max_files}.")
            _stream_zip_entry(zf, info, target, state, max_total_bytes=max_total_bytes, max_ratio=max_ratio)
            if target.suffix.lower() == ".zip":
                if depth + 1 > max_depth:
                    target.unlink(missing_ok=True)
                    raise ArchiveSecurityError(f"Nested archive depth {depth + 1} exceeds max_depth={max_depth}.")
                nested_dir = (target.parent / f"{target.stem}_nested_{state['file_count']}").resolve()
                if not nested_dir.is_relative_to(dest_root):
                    raise ArchiveSecurityError("Nested extraction directory escapes sandbox root.")
                nested_dir.mkdir(parents=True, exist_ok=True)
                _extract_zip_recursive(
                    target, dest_root, nested_dir, depth + 1, state, extracted,
                    max_depth=max_depth, max_files=max_files, max_total_bytes=max_total_bytes, max_ratio=max_ratio,
                )
            else:
                extracted.append(target)


def safe_extract_archive(
    archive_path: Union[str, Path], dest_dir: Union[str, Path], *,
    max_depth: int = 3, max_files: int = 500, max_total_bytes: int = 100 * 1024 * 1024, max_ratio: float = 100.0,
) -> List[Path]:
    """Recursively extract a `.zip` archive inside a sandbox with Zip-Slip, symlink, Zip-Bomb & depth guards."""
    src = Path(archive_path).expanduser().resolve()
    if not src.is_file():
        raise FileNotFoundError(f"Archive not found: {src}")
    dest_root = Path(dest_dir).expanduser().resolve()
    dest_root.mkdir(parents=True, exist_ok=True)
    state: Dict[str, int] = {"file_count": 0, "total_bytes": 0, "outer_archive_bytes": max(src.stat().st_size, 1)}
    extracted: List[Path] = []
    _extract_zip_recursive(
        src, dest_root, dest_root, 0, state, extracted,
        max_depth=max_depth, max_files=max_files, max_total_bytes=max_total_bytes, max_ratio=max_ratio,
    )
    return extracted


def _ingest_archive_file_bytes(label: str, raw: bytes, blocks: List[DocBlock]) -> None:
    ext = Path(label).suffix.lower()
    blocks.append(DocBlock(BlockType.HEADING_2, text=label))
    if ext in {".txt", ".md", ".markdown", ".csv", ".tsv", ".json", ".xml", ".yaml", ".yml", ".toml", ".log"} or ext in CODE_EXTENSIONS:
        txt = raw.decode("utf-8", errors="replace").strip()
        if ext in CODE_EXTENSIONS or ext in {".json", ".xml", ".yaml", ".yml", ".toml"}:
            blocks.append(DocBlock(BlockType.CODE, text=txt, language=ext.lstrip(".")))
        else:
            blocks.extend(DocBlock(BlockType.PARAGRAPH, text=p.strip()) for p in re.split(r"\r?\n\s*\r?\n", txt) if p.strip())
    elif ext in {".html", ".htm"}:
        blocks.extend(extract_web_content(raw.decode("utf-8", errors="replace"), strip_chrome=True)[0].blocks)
    elif ext == ".rtf" and (rtf_txt := extract_rtf_text(raw.decode("latin-1", errors="replace"))):
        blocks.append(DocBlock(BlockType.PARAGRAPH, text=rtf_txt))
    else:
        blocks.append(DocBlock(BlockType.CALLOUT, callout_kind="note", text=f"Tệp nhị phân trong kho nén: `{label}` ({len(raw)} bytes)."))


def _read_zip_entry_bounded(zf: zipfile.ZipFile, info: zipfile.ZipInfo, remaining_bytes: int, max_ratio: float) -> bytes:
    """Stream-read a ZIP entry in 64 KB chunks enforcing per-entry ratio and cumulative byte cap."""
    comp_sz = float(max(info.compress_size, 1))
    if info.file_size > 0 and (info.file_size / comp_sz) > max_ratio:
        raise ArchiveSecurityError(f"tỷ lệ nén bất thường (zip-bomb): {info.filename}")
    if info.file_size > remaining_bytes:
        raise ArchiveSecurityError(f"vượt giới hạn dung lượng đọc: {info.filename}")
    chunks, written = [], 0
    with zf.open(info, "r") as src:
        while chunk := src.read(65536):
            written += len(chunk)
            if written > remaining_bytes:
                raise ArchiveSecurityError(f"luồng giải nén vượt giới hạn dung lượng: {info.filename}")
            if (written / comp_sz) > max_ratio:
                raise ArchiveSecurityError(f"tỷ lệ giải nén thực tế vượt ngưỡng (zip-bomb): {info.filename}")
            chunks.append(chunk)
    return b"".join(chunks)


def _ingest_nested_zip_bytes(
    name: str, raw: bytes, blocks: List[DocBlock], processed: List[str], warnings: List[str], *,
    total_read: int, max_entries: int, max_total_bytes: int, max_depth: int, max_ratio: float,
) -> int:
    remaining = max_total_bytes - total_read
    if remaining <= 0:
        warnings.append(f"Bỏ qua kho nén lồng `{name}` do đã chạm giới hạn dung lượng đọc ({max_total_bytes} bytes).")
        return total_read
    with tempfile.TemporaryDirectory(prefix="kas_nested_zip_") as tmp_s:
        nested_zip = Path(tmp_s) / "nested.zip"
        nested_zip.write_bytes(raw)
        try:
            nested_files = safe_extract_archive(
                nested_zip, Path(tmp_s) / "out",
                max_depth=max(0, max_depth - 1), max_files=max(1, max_entries - len(processed)),
                max_total_bytes=remaining, max_ratio=max_ratio,
            )
        except ArchiveSecurityError as exc:
            warnings.append(f"Từ chối kho nén lồng `{name}`: {exc}")
            return total_read
        out_root = (Path(tmp_s) / "out").resolve()
        for nf in nested_files:
            if len(processed) >= max_entries:
                break
            nf_bytes = nf.read_bytes()
            if total_read + len(nf_bytes) > max_total_bytes:
                warnings.append(f"Bỏ qua `{nf.name}` trong `{name}` do vượt giới hạn dung lượng đọc ({max_total_bytes} bytes).")
                break
            total_read += len(nf_bytes)
            rel_lbl = f"{name}!/{nf.resolve().relative_to(out_root).as_posix()}"
            processed.append(rel_lbl)
            _ingest_archive_file_bytes(rel_lbl, nf_bytes, blocks)
    return total_read


def extract_zip_archive_to_document(
    zip_path: Path, *, title: str = "", max_entries: int = 50,
    max_total_bytes: int = 25 * 1024 * 1024, max_depth: int = 3, max_ratio: float = 100.0,
) -> Tuple[CanonicalDocument, List[str]]:
    """Safely inspect `.zip` archives (including nested `.zip` via `safe_extract_archive`) with zip-slip & zip-bomb guards."""
    blocks: List[DocBlock] = []
    warnings: List[str] = []
    processed: List[str] = []
    total_read = 0
    with zipfile.ZipFile(zip_path, "r") as zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            if not _is_safe_zip_member(info.filename) or _is_zip_symlink(info):
                warnings.append(f"Bỏ qua mục không an toàn (zip-slip): {info.filename}")
                continue
            if len(processed) >= max_entries:
                warnings.append(f"Đạt ngưỡng tối đa {max_entries} tệp đọc từ kho nén.")
                break
            try:
                raw = _read_zip_entry_bounded(zf, info, max(0, max_total_bytes - total_read), max_ratio)
            except (ArchiveSecurityError, zipfile.BadZipFile) as exc:
                warnings.append(f"Bỏ qua `{info.filename}` ({exc}).")
                continue
            total_read += len(raw)
            if Path(info.filename).suffix.lower() == ".zip":
                total_read = _ingest_nested_zip_bytes(
                    info.filename, raw, blocks, processed, warnings, total_read=total_read,
                    max_entries=max_entries, max_total_bytes=max_total_bytes, max_depth=max_depth, max_ratio=max_ratio,
                )
                continue
            processed.append(info.filename)
            _ingest_archive_file_bytes(info.filename, raw, blocks)
    doc = CanonicalDocument(
        metadata=DocumentMetadata(
            title=title or f"Kho nén: {zip_path.stem}", source_path=str(zip_path),
            source_type="zip_archive", pipeline_used="ingestors:zip_archive",
            extra={"archive_entries": processed, "archive_entry_count": len(processed)},
        ),
        blocks=blocks,
    )
    return doc, warnings


def _make_process_result(doc: CanonicalDocument, source: str, kind: str, media_summary: Optional[Dict[str, Any]] = None, warnings: Optional[List[str]] = None) -> Tuple[CanonicalDocument, UniversalProcessResult]:
    return doc, UniversalProcessResult(source, kind, doc.metadata.title, doc.doc_id, doc.word_count(), len(doc.blocks), media_summary or {}, doc.plain_text()[:1500], list(warnings or []))


def _process_image_source(p: Path, title: str, enable_ocr: bool, enable_vision_llm: bool, vision_client: Optional[VisionLLMClient]) -> Tuple[CanonicalDocument, UniversalProcessResult]:
    sz = p.stat().st_size if p.is_file() else 0
    if enable_ocr or enable_vision_llm:
        from karius_academic_system.studio.vision.ocr import ocr_image_to_document

        doc, ocr_pages = ocr_image_to_document(p, title=title or p.stem, engine="vision_llm" if (enable_vision_llm and not enable_ocr) else "auto", vision_client=vision_client)
        return _make_process_result(doc, str(p), "image", {"image": {"name": p.name, "size_bytes": sz, "ocr_pages": len(ocr_pages)}})
    doc = CanonicalDocument(metadata=DocumentMetadata(title=title or p.stem, source_path=str(p), source_type="image", pipeline_used="ingestors:image"), blocks=[DocBlock(BlockType.CALLOUT, callout_kind="note", text=f"Ảnh {p.name} ({sz} bytes).")])
    return _make_process_result(doc, str(p), "image", {"image": {"name": p.name, "ext": p.suffix.lower(), "size_bytes": sz}})


def process_universal_content(
    source: Optional[str | Path] = None,
    *,
    raw_text: str = "",
    title: str = "",
    enable_vision_llm: bool = False,
    enable_ocr: bool = False,
    allow_private_hosts: bool = False,
    web_transport: Optional[Callable[[str, Dict[str, str], int], Tuple[int, str, Dict[str, str], bytes]]] = None,
    vision_client: Optional[VisionLLMClient] = None,
    work_dir: Optional[Path] = None,
) -> Tuple[CanonicalDocument, UniversalProcessResult]:
    """Process any source (Web, Image, Audio, Text, Email, Code, ZIP, Office) into `CanonicalDocument`."""
    if raw_text and not source:
        doc = CanonicalDocument.from_markdown(raw_text, title=title or "Văn bản trực tiếp", source_path="<raw_text>")
        doc.metadata.source_type, doc.metadata.pipeline_used = "raw_text", "ingestors:universal_raw_text"
        return _make_process_result(doc, "<raw_text>", "raw_text")
    if not source:
        raise ValueError("Cần cung cấp `source` (đường dẫn tệp hoặc URL web) hoặc `raw_text`.")

    kind, src_str = detect_universal_kind(source), str(source).strip()
    if kind in {"web_url", "html", "web_mhtml", "web_feed"}:
        doc, web_res = ingest_web_to_canonical(src_str, title=title, allow_private_hosts=allow_private_hosts, transport=web_transport)
        return _make_process_result(doc, src_str, web_res.kind, {"kind": web_res.kind, "canonical_url": web_res.canonical_url, "links_count": len(web_res.links), "images_count": len(web_res.images), "media_embeds_count": len(web_res.media_embeds), "feed_entries_count": len(web_res.feed_entries), "opengraph": web_res.opengraph}, web_res.warnings)

    p = Path(src_str).expanduser().resolve()
    if kind == "svg":
        svg_title, svg_texts = extract_svg_text(p)
        doc = CanonicalDocument(metadata=DocumentMetadata(title=title or svg_title, source_path=str(p), source_type="svg", pipeline_used="ingestors:svg"), blocks=[DocBlock(BlockType.PARAGRAPH, text=t) for t in svg_texts])
        return _make_process_result(doc, str(p), "svg", {"svg_text_nodes": len(svg_texts)})
    if kind == "image":
        return _process_image_source(p, title, enable_ocr, enable_vision_llm, vision_client)
    if kind in {"audio", "subtitle"}:
        audio_meta = probe_audio_file(p).to_dict() if kind == "audio" else {}
        doc, tr = transcribe_audio_file(p, title=title, vision_client=vision_client)
        return _make_process_result(doc, str(p), kind, {"audio": audio_meta, "transcription": tr.to_dict()}, tr.warnings)
    if kind == "rtf":
        txt = extract_rtf_text(p.read_bytes().decode("latin-1", errors="replace"))
        doc = CanonicalDocument(metadata=DocumentMetadata(title=title or p.stem, source_path=str(p), source_type="rtf", pipeline_used="ingestors:rtf"), blocks=[DocBlock(BlockType.PARAGRAPH, text=pr.strip()) for pr in re.split(r"\n\s*\n", txt) if pr.strip()])
        return _make_process_result(doc, str(p), kind)
    if kind == "eml":
        return _make_process_result(extract_eml_to_document(p, title=title), str(p), kind)
    if kind == "zip_archive":
        doc, z_warns = extract_zip_archive_to_document(p, title=title)
        return _make_process_result(doc, str(p), kind, warnings=z_warns)
    if kind in {"code", "structured_text", "xml", "json"}:
        doc = CanonicalDocument(metadata=DocumentMetadata(title=title or p.name, source_path=str(p), source_type=kind, pipeline_used=f"ingestors:{kind}"), blocks=[DocBlock(BlockType.CODE, text=p.read_text(encoding="utf-8", errors="replace").strip(), language=p.suffix.lower().lstrip(".") or kind)])
        return _make_process_result(doc, str(p), kind)

    from karius_academic_system.studio.pipelines.studio import ingest_to_canonical

    doc, det_kind = ingest_to_canonical(p, title=title, work_dir=work_dir or Path(tempfile.mkdtemp(prefix="kas_univ_")), vision_client=vision_client)
    return _make_process_result(doc, str(p), det_kind)


__all__ = [
    "ArchiveSecurityError", "CODE_EXTENSIONS", "STRUCTURED_TEXT_EXTENSIONS", "TimeROI", "UniversalProcessResult",
    "WEB_FILE_EXTENSIONS", "detect_universal_kind", "extract_eml_to_document",
    "extract_rtf_text", "extract_svg_text", "extract_zip_archive_to_document",
    "load_checkpoint_json", "process_universal_content", "safe_extract_archive",
]

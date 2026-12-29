"""Unified Multimodal Ingestor (`universal_ingestor.py`, L3, `<= 500 LOC`, `CC <= 18`)."""

from __future__ import annotations

import email
import email.policy
import hashlib
import json
import re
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


def _inspect_ambiguous_ext(p: Path, ext: str) -> str:
    if ext == ".xml":
        if p.is_file():
            try:
                head = p.read_text(encoding="utf-8", errors="ignore")[:512].lower()
                if "<rss" in head or "<feed" in head:
                    return "web_feed"
            except OSError:
                pass
        return "xml"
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
    norm = name.replace("\\", "/")
    return not (norm.startswith(("/", "../")) or "/../" in norm or norm == ".." or ":" in norm.split("/", 1)[0])


def extract_zip_archive_to_document(zip_path: Path, *, title: str = "", max_entries: int = 50, max_total_bytes: int = 25 * 1024 * 1024) -> Tuple[CanonicalDocument, List[str]]:
    """Safely inspect `.zip` archives with zip-slip & size guards."""
    blocks: List[DocBlock] = []
    warnings: List[str] = []
    processed: List[str] = []
    total_read = 0
    with zipfile.ZipFile(zip_path, "r") as zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            if not _is_safe_zip_member(info.filename):
                warnings.append(f"Bỏ qua mục không an toàn (zip-slip): {info.filename}")
                continue
            if len(processed) >= max_entries:
                warnings.append(f"Đạt ngưỡng tối đa {max_entries} tệp đọc từ kho nén.")
                break
            if total_read + info.file_size > max_total_bytes:
                warnings.append(f"Bỏ qua `{info.filename}` do vượt giới hạn dung lượng đọc ({max_total_bytes} bytes).")
                continue
            ext, raw = Path(info.filename).suffix.lower(), zf.read(info)
            total_read += len(raw)
            processed.append(info.filename)
            blocks.append(DocBlock(BlockType.HEADING_2, text=info.filename))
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
                blocks.append(DocBlock(BlockType.CALLOUT, callout_kind="note", text=f"Tệp nhị phân trong kho nén: `{info.filename}` ({len(raw)} bytes)."))
    doc = CanonicalDocument(metadata=DocumentMetadata(title=title or f"Kho nén: {zip_path.stem}", source_path=str(zip_path), source_type="zip_archive", pipeline_used="ingestors:zip_archive", extra={"archive_entries": processed, "archive_entry_count": len(processed)}), blocks=blocks)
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
    "CODE_EXTENSIONS", "STRUCTURED_TEXT_EXTENSIONS", "TimeROI", "UniversalProcessResult",
    "WEB_FILE_EXTENSIONS", "detect_universal_kind", "extract_eml_to_document",
    "extract_rtf_text", "extract_svg_text", "extract_zip_archive_to_document",
    "load_checkpoint_json", "process_universal_content",
]

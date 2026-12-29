"""Master Pipeline Orchestrator for KAS Digitizer Studio (`studio.py`, L3).

Delegates DOCX/PPTX/EPUB/XLSX parsing to L2 `media.readers`, supports optional SQLite
vault registration (`register_in_vault=True`), and keeps every function `CC <= 18`.
"""

from __future__ import annotations

import csv
import hashlib
import json
import mimetypes
import re
import zipfile
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from karius_academic_system.core.file_types import AUDIO_EXTS as AUDIO_EXTENSIONS
from karius_academic_system.core.file_types import IMAGE_EXTS as IMAGE_EXTENSIONS
from karius_academic_system.media.readers.ebooks import extract_epub_chapters
from karius_academic_system.media.readers.ooxml import (
    extract_docx_structured,
    extract_pptx_slides,
    extract_xlsx_workbook,
)
from karius_academic_system.studio.audio.transcriber import transcribe_audio_file
from karius_academic_system.studio.builders import export_document
from karius_academic_system.studio.core.ir import (
    BlockType,
    CanonicalDocument,
    DocBlock,
    DocumentMetadata,
    MediaAsset,
    QAReport,
    TableData,
)
from karius_academic_system.studio.core.normalizer import normalize_document, normalize_v6_filename
from karius_academic_system.studio.ingestors.universal_ingestor import (
    CODE_EXTENSIONS,
    STRUCTURED_TEXT_EXTENSIONS,
    detect_universal_kind,
    extract_eml_to_document,
    extract_rtf_text,
    extract_svg_text,
    extract_zip_archive_to_document,
)
from karius_academic_system.studio.ingestors.web_ingestor import ingest_web_to_canonical, is_web_url
from karius_academic_system.studio.pipelines.qa import audit_canonical_document
from karius_academic_system.studio.vision.htr import estimate_handwriting_probability, recognize_handwriting
from karius_academic_system.studio.vision.ocr import ocr_image_to_document, ocr_pdf_to_document
from karius_academic_system.studio.vision.vision_llm import VisionLLMClient

_EXT_KIND_MAP: Dict[str, str] = {
    ".srt": "subtitle", ".vtt": "subtitle", ".svg": "svg",
    ".md": "markdown", ".markdown": "markdown",
    ".html": "html", ".htm": "html", ".xhtml": "html",
    ".mhtml": "web_mhtml", ".mht": "web_mhtml",
    ".rss": "web_feed", ".atom": "web_feed",
    ".rtf": "rtf", ".eml": "eml", ".csv": "csv", ".tsv": "csv", ".pdf": "pdf",
}


@dataclass
class StudioPipelineResult:
    """End-to-end result of digitization -> normalization -> QA -> multi-format export."""

    source_path: str
    detected_kind: str
    doc_id: str
    title: str
    ir_json_path: str = ""
    outputs: Dict[str, str] = field(default_factory=dict)
    qa_report: Optional[QAReport] = None
    normalization_fixes: int = 0
    second_brain_report: Optional[Dict[str, Any]] = None
    vault_registration: Optional[Dict[str, Any]] = None

    def to_dict(self) -> Dict[str, Any]:
        return {**asdict(self), "qa_report": self.qa_report.to_dict() if self.qa_report else None}


def _detect_zip_kind(p: Path) -> str:
    try:
        with zipfile.ZipFile(p, "r") as zf:
            names = set(zf.namelist())
            for marker, kind in (
                ("word/document.xml", "docx"),
                ("ppt/presentation.xml", "pptx"),
                ("xl/workbook.xml", "xlsx"),
                ("META-INF/container.xml", "epub"),
            ):
                if marker in names:
                    return kind
            return "zip_archive"
    except Exception:
        return "txt"


def detect_input_kind(path: Path | str) -> str:
    """Detect input source kind from URL, extension, and magic bytes."""
    if isinstance(path, str) and is_web_url(path):
        return "web_url"
    p = Path(path)
    if p.is_dir():
        has_imgs = any(f.is_file() and f.suffix.lower() in IMAGE_EXTENSIONS for f in p.iterdir())
        return "image_folder" if has_imgs else "folder"

    ext = p.suffix.lower()
    if ext in _EXT_KIND_MAP:
        return _EXT_KIND_MAP[ext]
    if ext in AUDIO_EXTENSIONS:
        return "audio"
    if ext in IMAGE_EXTENSIONS:
        return "image"
    if ext in {".xml", ".json"}:
        return detect_universal_kind(p)
    if ext in CODE_EXTENSIONS:
        return "code"
    if ext in STRUCTURED_TEXT_EXTENSIONS:
        return "structured_text"
    try:
        head = p.read_bytes()[:2048]
    except OSError:
        return "txt"
    if head.startswith(b"%PDF-"):
        return "pdf"
    if head.startswith((b"PK\x03\x04", b"PK\x05\x06")):
        return _detect_zip_kind(p)
    return "txt"


def _ingest_docx(path: Path, title: str, work_dir: Optional[Path]) -> CanonicalDocument:
    parsed = extract_docx_structured(path)
    doc = CanonicalDocument.from_markdown(parsed.get("markdown") or "\n\n".join(parsed.get("paragraphs") or []), title=title or parsed.get("metadata", {}).get("title") or path.stem, source_path=str(path))
    doc.metadata.source_type = "docx"
    if work_dir is not None:
        try:
            with zipfile.ZipFile(path, "r") as zf:
                media_dir = work_dir / "docx_media"
                idx_m = 0
                for n in sorted(zf.namelist()):
                    if n.startswith("word/media/") and n.lower().endswith((".png", ".jpg", ".jpeg")):
                        media_dir.mkdir(parents=True, exist_ok=True)
                        dest_m = media_dir / Path(n).name
                        dest_m.write_bytes(zf.read(n))
                        idx_m += 1
                        doc.blocks.append(DocBlock(BlockType.MEDIA, media_asset=MediaAsset(f"docx_img_{idx_m}", "figure", image_path=str(dest_m), caption=dest_m.stem)))
        except Exception:
            pass
    return doc


def _ingest_pptx(path: Path, title: str) -> CanonicalDocument:
    parsed = extract_pptx_slides(path)
    blocks: List[DocBlock] = []
    for sl in parsed.get("slides") or []:
        idx = int(sl.get("index") or 1)
        blocks.append(DocBlock(BlockType.HEADING_2, text=f"Slide {idx}", source_page_start=idx, source_page_end=idx))
        blocks.extend(
            DocBlock(BlockType.PARAGRAPH, text=str(ln).strip(), source_page_start=idx, source_page_end=idx)
            for ln in (sl.get("lines") or [])
            if str(ln).strip()
        )
    return CanonicalDocument(metadata=DocumentMetadata(title=title or path.stem, source_path=str(path), source_type="pptx"), blocks=blocks)


def _ingest_epub(path: Path, title: str) -> CanonicalDocument:
    parsed = extract_epub_chapters(path, max_chapters=200)
    blocks: List[DocBlock] = []
    for ch in parsed.get("chapters") or []:
        if ch_t := str(ch.get("title") or "").strip():
            blocks.append(DocBlock(BlockType.HEADING_1, text=ch_t))
        blocks.extend(
            DocBlock(BlockType.PARAGRAPH, text=p_clean)
            for para in re.split(r"\n\s*\n", str(ch.get("text") or ""))
            if (p_clean := para.strip())
        )
    meta = parsed.get("metadata") or {}
    return CanonicalDocument(metadata=DocumentMetadata(title=title or meta.get("title") or path.stem, source_path=str(path), source_type="epub"), blocks=blocks)


def _ingest_xlsx(path: Path, title: str) -> CanonicalDocument:
    parsed = extract_xlsx_workbook(path, max_rows=2000, prefer_openpyxl=False)
    blocks: List[DocBlock] = []
    for s_idx, sname in enumerate(parsed.get("sheets") or [], 1):
        blocks.append(DocBlock(BlockType.HEADING_1, text=sname))
        rows = [r for r in (parsed.get("sheets_raw") or {}).get(sname, []) if any(str(c).strip() for c in r)]
        if rows:
            blocks.append(DocBlock(BlockType.TABLE, table_data=TableData(f"sheet_{s_idx}", rows)))
    return CanonicalDocument(metadata=DocumentMetadata(title=title or path.stem, source_path=str(path), source_type="xlsx"), blocks=blocks)


def _ingest_office_or_text(path: Path, kind: str, title: str, work_dir: Optional[Path] = None) -> CanonicalDocument:
    if kind == "kas_ir_json":
        doc = CanonicalDocument.load(path)
        if title:
            doc.metadata.title = title
        return doc
    if kind == "markdown":
        return CanonicalDocument.from_markdown(path.read_text(encoding="utf-8", errors="replace"), title=title, source_path=str(path))
    if kind in {"html", "web_mhtml", "web_feed"}:
        return ingest_web_to_canonical(path, title=title)[0]
    if kind == "rtf":
        txt_rtf = extract_rtf_text(path.read_bytes().decode("latin-1", errors="replace"))
        return CanonicalDocument(metadata=DocumentMetadata(title=title or path.stem, source_path=str(path), source_type="rtf"), blocks=[DocBlock(BlockType.PARAGRAPH, text=p.strip()) for p in re.split(r"\n\s*\n", txt_rtf) if p.strip()])
    if kind == "eml":
        return extract_eml_to_document(path, title=title)
    if kind == "svg":
        svg_title, svg_texts = extract_svg_text(path)
        return CanonicalDocument(metadata=DocumentMetadata(title=title or svg_title, source_path=str(path), source_type="svg"), blocks=[DocBlock(BlockType.PARAGRAPH, text=t) for t in svg_texts])
    if kind == "zip_archive":
        return extract_zip_archive_to_document(path, title=title)[0]
    if kind in {"code", "structured_text", "xml", "json"}:
        return CanonicalDocument(metadata=DocumentMetadata(title=title or path.name, source_path=str(path), source_type=kind), blocks=[DocBlock(BlockType.CODE, text=path.read_text(encoding="utf-8", errors="replace").strip(), language=path.suffix.lower().lstrip(".") or kind)])
    if kind == "csv":
        rows = [r for r in csv.reader(path.read_text(encoding="utf-8", errors="replace").splitlines(), delimiter="\t" if path.suffix.lower() == ".tsv" else ",") if any(c.strip() for c in r)]
        blocks = [DocBlock(BlockType.TABLE, table_data=TableData("csv_1", rows, caption=path.stem))] if rows else []
        return CanonicalDocument(metadata=DocumentMetadata(title=title or path.stem, source_path=str(path), source_type="csv"), blocks=blocks)
    if kind == "docx":
        return _ingest_docx(path, title, work_dir)
    if kind == "pptx":
        return _ingest_pptx(path, title)
    if kind == "epub":
        return _ingest_epub(path, title)
    if kind == "xlsx":
        return _ingest_xlsx(path, title)
    return CanonicalDocument.from_markdown(path.read_text(encoding="utf-8", errors="replace"), title=title or path.stem, source_path=str(path))


def ingest_to_canonical(
    source_path: Path | str,
    *,
    title: str = "",
    force_mode: str = "auto",
    engine: str = "auto",
    subtitle_path: Optional[Path] = None,
    work_dir: Optional[Path] = None,
    page_from: int = 1,
    page_to: Optional[int] = None,
    auto_deskew: bool = True,
    hybrid_verify: bool = False,
    extract_figures: bool = False,
    max_workers: int = 2,
    progress_callback: Optional[Callable[[int, int, str], None]] = None,
    vision_client: Optional[VisionLLMClient] = None,
    allow_private_hosts: bool = False,
) -> Tuple[CanonicalDocument, str]:
    """Ingest any file or web URL into `(CanonicalDocument, detected_kind)`."""
    _ = subtitle_path
    if isinstance(source_path, str) and is_web_url(source_path):
        doc_web, web_res = ingest_web_to_canonical(source_path, title=title, allow_private_hosts=allow_private_hosts)
        return doc_web, web_res.kind

    p = Path(source_path).resolve()
    kind = detect_input_kind(p)
    figs_dir = (Path(work_dir) / "figures") if (extract_figures and work_dir is not None) else None
    ocr_kw: Dict[str, Any] = dict(title=title, engine=engine, auto_deskew=auto_deskew, extract_figures_dir=figs_dir, hybrid_verify=hybrid_verify, max_workers=max_workers, progress_callback=progress_callback, vision_client=vision_client)

    if force_mode == "htr" or (force_mode == "auto" and kind == "image" and estimate_handwriting_probability(p) >= 0.72):
        return recognize_handwriting(p, title=title, engine=engine, work_dir=work_dir, vision_client=vision_client)[0], "handwriting"
    if force_mode == "asr" or (force_mode == "auto" and kind in {"audio", "subtitle"}):
        return transcribe_audio_file(p, title=title, engine=engine, vision_client=vision_client)[0], ("audio" if force_mode == "asr" else kind)
    if force_mode == "ocr" or kind in {"pdf", "image", "image_folder"}:
        if kind == "pdf":
            return ocr_pdf_to_document(p, page_from=page_from, page_to=page_to, **ocr_kw)[0], kind
        return ocr_image_to_document(p, **ocr_kw)[0], kind
    return _ingest_office_or_text(p, kind, title, work_dir=work_dir), kind


def _register_pipeline_outputs_in_vault(
    doc: CanonicalDocument,
    outputs: Dict[str, str],
    ir_path: Path,
    *,
    vault_db: Any = None,
    parent_path: str = "KAS_Studio",
) -> Dict[str, Any]:
    """Register digitized output artifact and full text chunks into SQLite WAL (pure L2 store)."""
    try:
        from karius_academic_system.core.utils import now_utc_iso
        from karius_academic_system.store.sqlite_store import StorageDB

        primary_path = next((Path(outputs[k]) for k in ("docx", "pdf", "md", "html") if k in outputs and Path(outputs[k]).is_file()), ir_path)
        raw_bytes = primary_path.read_bytes() if primary_path.is_file() else b""
        sha = hashlib.sha256(raw_bytes).hexdigest() if raw_bytes else ""
        item_id = f"studio:{doc.doc_id}"
        mime = mimetypes.guess_type(str(primary_path))[0] or "application/octet-stream"
        own = vault_db is None
        db = vault_db if vault_db is not None else StorageDB()
        try:
            db.upsert_item_delta({"id": item_id, "name": primary_path.name, "mimeType": mime, "size": len(raw_bytes), "modifiedTime": now_utc_iso(), "local_path": str(primary_path)}, parent_path or "KAS_Studio")
            chunk_res = db.upsert_doc_chunks(item_id, doc.plain_text(), size=len(raw_bytes), sha256=sha, language=doc.metadata.language or "vi")
            return {"ok": True, "item_id": item_id, "doc_uid": chunk_res.get("doc_uid", ""), "chunks": chunk_res.get("chunks", 0), "registered_path": str(primary_path)}
        finally:
            if own:
                db.close()
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def run_studio_pipeline(
    source_path: Path | str,
    output_dir: Path,
    *,
    formats: Sequence[str] = ("docx", "pdf", "md"),
    title: str = "",
    authors: Optional[List[str]] = None,
    force_mode: str = "auto",
    engine: str = "auto",
    docx_preset: str = "academic_vn",
    pptx_theme: str = "academic_navy",
    latex_template: str = "article_vn",
    header_text: str = "",
    footer_text: str = "",
    watermark: str = "",
    citations: Optional[Sequence[str]] = None,
    auto_deskew: bool = True,
    hybrid_verify: bool = False,
    extract_figures: bool = False,
    page_from: int = 1,
    page_to: Optional[int] = None,
    max_workers: int = 2,
    progress_callback: Optional[Callable[[int, int, str], None]] = None,
    subtitle_path: Optional[Path] = None,
    vision_client: Optional[VisionLLMClient] = None,
    allow_private_hosts: bool = False,
    register_in_vault: bool = False,
    vault_db: Any = None,
    vault_parent_path: str = "KAS_Studio",
) -> StudioPipelineResult:
    """Execute end-to-end digitization -> normalization -> export -> QA -> optional vault SQLite registration."""
    is_url = isinstance(source_path, str) and is_web_url(source_path)
    src_obj: Path | str = str(source_path).strip() if is_url else Path(source_path).resolve()
    src_stem = "web_page" if is_url else Path(src_obj).stem
    out_dir = Path(output_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    if progress_callback:
        progress_callback(1, 5, f"Đang số hóa nguồn: {str(src_obj) if is_url else Path(src_obj).name}")

    doc, kind = ingest_to_canonical(
        src_obj, title=title, force_mode=force_mode, engine=engine, subtitle_path=subtitle_path,
        work_dir=out_dir / "_work", page_from=page_from, page_to=page_to, auto_deskew=auto_deskew,
        hybrid_verify=hybrid_verify, extract_figures=extract_figures, max_workers=max_workers,
        progress_callback=progress_callback, vision_client=vision_client, allow_private_hosts=allow_private_hosts,
    )
    if authors:
        doc.metadata.authors = list(authors)
    if citations:
        doc.metadata.extra["citations"] = [str(c).strip() for c in citations if str(c).strip()]

    if progress_callback:
        progress_callback(2, 5, "Đang chuẩn hóa Unicode, chính tả tiếng Việt & Từ điển cá nhân")
    doc, norm_rep = normalize_document(doc, mode="auto")
    base_name = normalize_v6_filename(doc.metadata.title or src_stem, max_len=80)
    ir_path = doc.save(out_dir / f"{base_name}.kasdoc.json")

    if progress_callback:
        progress_callback(3, 5, f"Đang xây dựng {len(formats)} định dạng đầu ra")
    outputs: Dict[str, str] = {}
    artifact_paths: List[Path] = []
    for fmt in formats:
        f_clean = fmt.lower().lstrip(".")
        dest = (out_dir / f"{base_name}_SecondBrain") if f_clean in {"second_brain", "brain", "obsidian"} else (out_dir / f"{base_name}.{f_clean}")
        opts: Dict[str, Any] = {"header_text": header_text, "footer_text": footer_text, "watermark": watermark, "citations": citations}
        if f_clean == "docx":
            opts["preset"] = docx_preset
        elif f_clean == "pptx":
            opts["theme"] = pptx_theme
        elif f_clean in {"tex", "latex"}:
            opts["latex_template"] = latex_template
        built = export_document(doc, dest, fmt=f_clean, **opts)
        outputs[f_clean] = str(built)
        artifact_paths.append(built)

    if progress_callback:
        progress_callback(4, 5, "Đang kiểm định chất lượng QA & toàn vẹn đầu ra")
    qa = audit_canonical_document(doc, artifact_paths=artifact_paths, orthographic_fixes=norm_rep.total_fixes, sample_repairs=norm_rep.sample_repairs)
    (out_dir / f"{base_name}.qa.json").write_text(json.dumps(qa.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")

    vault_reg = _register_pipeline_outputs_in_vault(doc, outputs, ir_path, vault_db=vault_db, parent_path=vault_parent_path) if register_in_vault else None
    if progress_callback:
        progress_callback(5, 5, f"Hoàn tất — Điểm QA {qa.score}/100")

    return StudioPipelineResult(
        source_path=str(src_obj), detected_kind=kind, doc_id=doc.doc_id, title=doc.metadata.title,
        ir_json_path=str(ir_path), outputs=outputs, qa_report=qa, normalization_fixes=norm_rep.total_fixes,
        vault_registration=vault_reg,
    )

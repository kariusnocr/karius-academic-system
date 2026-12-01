"""Bộ điều phối Pipeline Tổng thể của KAS Digitizer Studio (`studio.py`).

Tự động định tuyến mọi định dạng đầu vào → Số hóa (OCR / HTR / ASR / Video Lecture-to-Notes / Office Parser)
→ Chuẩn hóa (`CanonicalDocument`) → Kiểm định QA → Xuất bản đồng thời sang Word (`.docx`),
PDF (`.pdf`), PowerPoint (`.pptx`), Markdown (`.md`), HTML (`.html`), Phụ đề (`.srt`/`.vtt`), JSON IR.
"""

from __future__ import annotations

import csv
import json
import re
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import asdict, dataclass, field
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from karius_academic_system.studio.audio.processor import AUDIO_EXTENSIONS
from karius_academic_system.studio.audio.transcriber import transcribe_audio_file
from karius_academic_system.studio.builders import export_document
from karius_academic_system.studio.core.ir import (
    BlockType,
    CanonicalDocument,
    DocBlock,
    DocumentMetadata,
    QAReport,
    TableData,
)
from karius_academic_system.studio.core.normalizer import normalize_document, normalize_v6_filename
from karius_academic_system.studio.media.image_analyzer import IMAGE_EXTENSIONS
from karius_academic_system.studio.media.video_analyzer import VIDEO_EXTENSIONS, video_to_lecture_document
from karius_academic_system.studio.pipelines.qa import audit_canonical_document
from karius_academic_system.studio.vision.htr import estimate_handwriting_probability, recognize_handwriting
from karius_academic_system.studio.vision.ocr import ocr_image_to_document, ocr_pdf_to_document
from karius_academic_system.studio.vision.vision_llm import VisionLLMClient


@dataclass
class StudioPipelineResult:
    """Kết quả chạy trọn gói quy trình số hóa → chuẩn hóa → QA → xuất bản đa định dạng."""

    source_path: str
    detected_kind: str
    doc_id: str
    title: str
    ir_json_path: str = ""
    outputs: Dict[str, str] = field(default_factory=dict)
    qa_report: Optional[QAReport] = None
    normalization_fixes: int = 0

    def to_dict(self) -> Dict[str, Any]:
        return {
            **asdict(self),
            "qa_report": self.qa_report.to_dict() if self.qa_report else None,
        }


def detect_input_kind(path: Path) -> str:
    """Nhận diện tự động loại nguồn đầu vào bằng magic bytes + phần mở rộng."""
    p = Path(path)
    if p.is_dir():
        imgs = [f for f in p.iterdir() if f.is_file() and f.suffix.lower() in IMAGE_EXTENSIONS]
        if imgs:
            return "image_folder"
        return "folder"

    ext = p.suffix.lower()
    if ext in AUDIO_EXTENSIONS:
        return "audio"
    if ext in VIDEO_EXTENSIONS:
        return "video"
    if ext in {".srt", ".vtt"}:
        return "subtitle"
    if ext in IMAGE_EXTENSIONS:
        return "image"
    if ext in {".md", ".markdown"}:
        return "markdown"
    if ext in {".html", ".htm"}:
        return "html"
    if ext in {".csv", ".tsv"}:
        return "csv"
    if ext == ".json":
        return "kas_ir_json"
    if ext == ".pdf":
        return "pdf"

    try:
        head = p.read_bytes()[:2048]
    except OSError:
        return "txt"

    if head.startswith(b"%PDF-"):
        return "pdf"
    if head.startswith((b"PK\x03\x04", b"PK\x05\x06")):
        try:
            with zipfile.ZipFile(p, "r") as zf:
                names = set(zf.namelist())
                if "word/document.xml" in names:
                    return "docx"
                if "ppt/presentation.xml" in names:
                    return "pptx"
                if "xl/workbook.xml" in names:
                    return "xlsx"
                if "META-INF/container.xml" in names:
                    return "epub"
        except Exception:
            pass
    return "txt"


def _xml_local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


class _SimpleHTMLParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.blocks: List[DocBlock] = []
        self._tag: Optional[str] = None
        self._buf: List[str] = []
        self._skip = 0

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        t = tag.lower()
        if t in {"script", "style"}:
            self._skip += 1
        elif self._skip == 0 and t in {"h1", "h2", "h3", "h4", "p", "li", "blockquote"}:
            self._flush()
            self._tag = t

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in {"script", "style"} and self._skip > 0:
            self._skip -= 1
        elif self._skip == 0 and t == self._tag:
            self._flush()

    def handle_data(self, data: str) -> None:
        if self._skip == 0 and self._tag:
            self._buf.append(data)

    def _flush(self) -> None:
        if not self._tag:
            return
        txt = " ".join("".join(self._buf).split())
        t = self._tag
        self._tag = None
        self._buf.clear()
        if not txt:
            return
        bmap = {"h1": BlockType.HEADING_1, "h2": BlockType.HEADING_2, "h3": BlockType.HEADING_3, "h4": BlockType.HEADING_4, "li": BlockType.LIST_ITEM, "blockquote": BlockType.BLOCKQUOTE}
        self.blocks.append(DocBlock(block_type=bmap.get(t, BlockType.PARAGRAPH), text=txt))


def _ingest_office_or_text(path: Path, kind: str, title: str) -> CanonicalDocument:
    blocks: List[DocBlock] = []
    if kind == "kas_ir_json":
        doc = CanonicalDocument.load(path)
        if title:
            doc.metadata.title = title
        return doc

    if kind == "markdown":
        return CanonicalDocument.from_markdown(path.read_text(encoding="utf-8", errors="replace"), title=title, source_path=str(path))

    if kind == "html":
        hp = _SimpleHTMLParser()
        hp.feed(path.read_text(encoding="utf-8", errors="replace"))
        return CanonicalDocument(
            metadata=DocumentMetadata(title=title or path.stem, source_path=str(path), source_type="html"),
            blocks=hp.blocks,
        )

    if kind == "csv":
        raw = path.read_text(encoding="utf-8", errors="replace")
        delim = "\t" if path.suffix.lower() == ".tsv" else ","
        rows = [r for r in csv.reader(raw.splitlines(), delimiter=delim) if any(c.strip() for c in r)]
        if rows:
            blocks.append(DocBlock(block_type=BlockType.TABLE, table_data=TableData(table_id="csv_1", rows=rows, caption=path.stem)))
        return CanonicalDocument(metadata=DocumentMetadata(title=title or path.stem, source_path=str(path), source_type="csv"), blocks=blocks)

    if kind == "docx":
        with zipfile.ZipFile(path, "r") as zf:
            if "word/document.xml" in zf.namelist():
                root = ET.fromstring(zf.read("word/document.xml"))
                body = next((el for el in root if _xml_local(el.tag) == "body"), root)
                for child in body:
                    lt = _xml_local(child.tag)
                    if lt == "p":
                        style = ""
                        parts: List[str] = []
                        for sub in child.iter():
                            sn = _xml_local(sub.tag)
                            if sn == "pStyle":
                                for k, v in sub.attrib.items():
                                    if _xml_local(k) == "val":
                                        style = v.lower()
                            elif sn == "t" and sub.text:
                                parts.append(sub.text)
                        txt = "".join(parts).strip()
                        if txt:
                            bt = (
                                BlockType.HEADING_1
                                if "heading1" in style or "heading 1" in style
                                else (
                                    BlockType.HEADING_2
                                    if "heading2" in style or "heading 2" in style
                                    else (BlockType.HEADING_3 if "heading3" in style or "heading 3" in style else BlockType.PARAGRAPH)
                                )
                            )
                            blocks.append(DocBlock(block_type=bt, text=txt))
                    elif lt == "tbl":
                        rows_data: List[List[str]] = []
                        for tr in child:
                            if _xml_local(tr.tag) == "tr":
                                r_cells = []
                                for tc in tr:
                                    if _xml_local(tc.tag) == "tc":
                                        ct = " ".join("".join(t.text for t in p.iter() if _xml_local(t.tag) == "t" and t.text).strip() for p in tc if _xml_local(p.tag) == "p").strip()
                                        r_cells.append(ct)
                                if any(r_cells):
                                    rows_data.append(r_cells)
                        if rows_data:
                            blocks.append(DocBlock(block_type=BlockType.TABLE, table_data=TableData(table_id=f"tbl_{len(blocks) + 1}", rows=rows_data)))
        return CanonicalDocument(metadata=DocumentMetadata(title=title or path.stem, source_path=str(path), source_type="docx"), blocks=blocks)

    if kind == "pptx":
        with zipfile.ZipFile(path, "r") as zf:
            slide_names = sorted(
                [n for n in zf.namelist() if re.match(r"^ppt/slides/slide\d+\.xml$", n)],
                key=lambda s: int(re.search(r"(\d+)\.xml$", s).group(1)),  # type: ignore[union-attr]
            )
            for idx, sn in enumerate(slide_names, 1):
                blocks.append(DocBlock(block_type=BlockType.HEADING_2, text=f"Slide {idx}", source_page_start=idx, source_page_end=idx))
                root = ET.fromstring(zf.read(sn))
                for p_el in root.iter():
                    if _xml_local(p_el.tag) == "p":
                        txt = "".join(t.text for t in p_el.iter() if _xml_local(t.tag) == "t" and t.text).strip()
                        if txt:
                            blocks.append(DocBlock(block_type=BlockType.PARAGRAPH, text=txt, source_page_start=idx, source_page_end=idx))
        return CanonicalDocument(metadata=DocumentMetadata(title=title or path.stem, source_path=str(path), source_type="pptx"), blocks=blocks)

    if kind == "epub":
        with zipfile.ZipFile(path, "r") as zf:
            for name in sorted(n for n in zf.namelist() if n.lower().endswith((".xhtml", ".html", ".htm"))):
                hp = _SimpleHTMLParser()
                hp.feed(zf.read(name).decode("utf-8", errors="replace"))
                blocks.extend(hp.blocks)
        return CanonicalDocument(metadata=DocumentMetadata(title=title or path.stem, source_path=str(path), source_type="epub"), blocks=blocks)

    if kind == "xlsx":
        try:
            import openpyxl  # type: ignore

            wb = openpyxl.load_workbook(str(path), data_only=True)
            for s_idx, sname in enumerate(wb.sheetnames, 1):
                ws = wb[sname]
                blocks.append(DocBlock(block_type=BlockType.HEADING_1, text=sname))
                rows = [["" if v is None else str(v).strip() for v in r] for r in ws.iter_rows(values_only=True)]
                rows = [r for r in rows if any(r)]
                if rows:
                    blocks.append(DocBlock(block_type=BlockType.TABLE, table_data=TableData(table_id=f"sheet_{s_idx}", rows=rows)))
        except ImportError:
            blocks.append(DocBlock(block_type=BlockType.PARAGRAPH, text="Cần cài `openpyxl` để đọc tệp Excel .xlsx."))
        return CanonicalDocument(metadata=DocumentMetadata(title=title or path.stem, source_path=str(path), source_type="xlsx"), blocks=blocks)

    # Fallback: plain text
    return CanonicalDocument.from_markdown(path.read_text(encoding="utf-8", errors="replace"), title=title or path.stem, source_path=str(path))


def ingest_to_canonical(
    source_path: Path,
    *,
    title: str = "",
    force_mode: str = "auto",  # auto | ocr | htr | asr | lecture
    engine: str = "auto",
    subtitle_path: Optional[Path] = None,
    work_dir: Optional[Path] = None,
    vision_client: Optional[VisionLLMClient] = None,
) -> Tuple[CanonicalDocument, str]:
    """Chuyển đổi bất kỳ tệp nguồn nào sang `CanonicalDocument` và trả về `(doc, detected_kind)`."""
    p = Path(source_path).resolve()
    kind = detect_input_kind(p)

    if force_mode == "htr":
        doc, _ = recognize_handwriting(p, title=title, engine=engine, work_dir=work_dir, vision_client=vision_client)
        return doc, "handwriting"
    if force_mode == "ocr":
        if kind == "pdf":
            doc, _ = ocr_pdf_to_document(p, title=title, engine=engine, vision_client=vision_client)
        else:
            doc, _ = ocr_image_to_document(p, title=title, engine=engine, vision_client=vision_client)
        return doc, kind
    if force_mode == "asr":
        doc, _ = transcribe_audio_file(p, title=title, engine=engine, vision_client=vision_client)
        return doc, "audio"
    if force_mode == "lecture":
        doc, _ = video_to_lecture_document(p, title=title, work_dir=work_dir, subtitle_path=subtitle_path, asr_engine=engine)
        return doc, "video"

    # Auto-route thông minh
    if kind == "pdf":
        doc, _ = ocr_pdf_to_document(p, title=title, engine=engine, vision_client=vision_client)
        return doc, kind
    if kind == "image":
        hw_p = estimate_handwriting_probability(p)
        if hw_p >= 0.72:
            doc, _ = recognize_handwriting(p, title=title, engine=engine, work_dir=work_dir, vision_client=vision_client)
            return doc, "handwriting"
        doc, _ = ocr_image_to_document(p, title=title, engine=engine, vision_client=vision_client)
        return doc, kind
    if kind == "image_folder":
        doc, _ = ocr_image_to_document(p, title=title, engine=engine, vision_client=vision_client)
        return doc, kind
    if kind in {"audio", "subtitle"}:
        doc, _ = transcribe_audio_file(p, title=title, engine=engine, vision_client=vision_client)
        return doc, kind
    if kind == "video":
        doc, _ = video_to_lecture_document(p, title=title, work_dir=work_dir, subtitle_path=subtitle_path, asr_engine=engine)
        return doc, kind

    return _ingest_office_or_text(p, kind, title), kind


def run_studio_pipeline(
    source_path: Path,
    output_dir: Path,
    *,
    formats: Sequence[str] = ("docx", "pdf", "pptx", "md"),
    title: str = "",
    authors: Optional[List[str]] = None,
    force_mode: str = "auto",
    engine: str = "auto",
    docx_preset: str = "academic_vn",
    pptx_theme: str = "academic_navy",
    subtitle_path: Optional[Path] = None,
    vision_client: Optional[VisionLLMClient] = None,
) -> StudioPipelineResult:
    """Thực thi quy trình khép kín: Số hóa → Chuẩn hóa → Xuất đa định dạng → Kiểm định QA."""
    src = Path(source_path).resolve()
    out_dir = Path(output_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    doc, kind = ingest_to_canonical(
        src,
        title=title,
        force_mode=force_mode,
        engine=engine,
        subtitle_path=subtitle_path,
        work_dir=out_dir / "_work",
        vision_client=vision_client,
    )
    if authors:
        doc.metadata.authors = list(authors)

    doc, norm_rep = normalize_document(doc, mode="auto")

    base_name = normalize_v6_filename(doc.metadata.title or src.stem, max_len=80)
    ir_path = doc.save(out_dir / f"{base_name}.kasdoc.json")

    outputs: Dict[str, str] = {}
    artifact_paths: List[Path] = []
    for fmt in formats:
        f_clean = fmt.lower().lstrip(".")
        dest = out_dir / f"{base_name}.{f_clean}"
        opts: Dict[str, Any] = {}
        if f_clean == "docx":
            opts["preset"] = docx_preset
        elif f_clean == "pptx":
            opts["theme"] = pptx_theme
        built = export_document(doc, dest, fmt=f_clean, **opts)
        outputs[f_clean] = str(built)
        artifact_paths.append(built)

    qa = audit_canonical_document(
        doc,
        artifact_paths=artifact_paths,
        orthographic_fixes=norm_rep.total_fixes,
        sample_repairs=norm_rep.sample_repairs,
    )
    (out_dir / f"{base_name}.qa.json").write_text(json.dumps(qa.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")

    return StudioPipelineResult(
        source_path=str(src),
        detected_kind=kind,
        doc_id=doc.doc_id,
        title=doc.metadata.title,
        ir_json_path=str(ir_path),
        outputs=outputs,
        qa_report=qa,
        normalization_fixes=norm_rep.total_fixes,
    )

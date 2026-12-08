"""Bộ điều phối Pipeline Tổng thể của KAS Digitizer Studio (`studio.py`).

Tự động định tuyến mọi định dạng đầu vào → Số hóa (OCR / HTR / ASR / Video Lecture-to-Notes / Office & HTML Parser)
→ Chuẩn hóa (`CanonicalDocument` + `PersonalLexicon`) → Kiểm định QA → Xuất bản đồng thời sang Word (`.docx`),
PDF (`.pdf`), PowerPoint (`.pptx`), EPUB 3 (`.epub`), LaTeX (`.tex`), Markdown (`.md`), HTML (`.html`),
Phụ đề (`.srt`/`.vtt`), JSON IR & KAS Second Brain (MOC + Wikilinks + FSRS + JSON Canvas 1.0).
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
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from karius_academic_system.studio.audio.processor import AUDIO_EXTENSIONS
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
    """Phân tích HTML/XHTML bảo toàn tiêu đề, đoạn văn, danh sách, trích dẫn, bảng `<table>` và hình ảnh `<img>`."""

    def __init__(self, base_dir: Optional[Path] = None) -> None:
        super().__init__(convert_charrefs=True)
        self.base_dir = base_dir
        self.blocks: List[DocBlock] = []
        self._tag: Optional[str] = None
        self._buf: List[str] = []
        self._skip = 0
        self._in_table = False
        self._table_rows: List[List[str]] = []
        self._cur_row: List[str] = []
        self._in_cell = False
        self._cell_buf: List[str] = []
        self._tbl_cnt = 0
        self._img_cnt = 0

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        t = tag.lower()
        attr_map = {k.lower(): (v or "") for k, v in attrs}
        if t in {"script", "style"}:
            self._skip += 1
            return
        if self._skip > 0:
            return
        if t == "table":
            self._flush()
            self._in_table = True
            self._table_rows = []
            return
        if self._in_table:
            if t == "tr":
                self._cur_row = []
            elif t in {"td", "th"}:
                self._in_cell = True
                self._cell_buf = []
            return
        if t == "img":
            src = attr_map.get("src", "").strip()
            alt = attr_map.get("alt", "").strip()
            if src:
                img_path = src
                if self.base_dir is not None and not Path(src).is_absolute():
                    cand = (self.base_dir / src).resolve()
                    if cand.is_file():
                        img_path = str(cand)
                self._img_cnt += 1
                self.blocks.append(
                    DocBlock(
                        block_type=BlockType.MEDIA,
                        media_asset=MediaAsset(
                            asset_id=f"html_img_{self._img_cnt}",
                            kind="figure",
                            image_path=img_path,
                            caption=alt,
                            alt_text=alt,
                        ),
                    )
                )
            return
        if t in {"h1", "h2", "h3", "h4", "p", "li", "blockquote", "pre"}:
            self._flush()
            self._tag = t

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in {"script", "style"} and self._skip > 0:
            self._skip -= 1
            return
        if self._skip > 0:
            return
        if self._in_table:
            if t in {"td", "th"} and self._in_cell:
                self._cur_row.append(" ".join("".join(self._cell_buf).split()))
                self._cell_buf = []
                self._in_cell = False
            elif t == "tr":
                if any(c.strip() for c in self._cur_row):
                    self._table_rows.append(list(self._cur_row))
                self._cur_row = []
            elif t == "table":
                self._in_table = False
                if self._table_rows:
                    self._tbl_cnt += 1
                    self.blocks.append(
                        DocBlock(
                            block_type=BlockType.TABLE,
                            table_data=TableData(table_id=f"html_tbl_{self._tbl_cnt}", rows=list(self._table_rows)),
                        )
                    )
                self._table_rows = []
            return
        if t == self._tag:
            self._flush()

    def handle_data(self, data: str) -> None:
        if self._skip > 0:
            return
        if self._in_table and self._in_cell:
            self._cell_buf.append(data)
        elif self._tag:
            self._buf.append(data)

    def _flush(self) -> None:
        if not self._tag:
            return
        raw = "".join(self._buf)
        txt = raw.strip() if self._tag == "pre" else " ".join(raw.split())
        t = self._tag
        self._tag = None
        self._buf.clear()
        if not txt:
            return
        bmap = {
            "h1": BlockType.HEADING_1,
            "h2": BlockType.HEADING_2,
            "h3": BlockType.HEADING_3,
            "h4": BlockType.HEADING_4,
            "li": BlockType.LIST_ITEM,
            "blockquote": BlockType.BLOCKQUOTE,
            "pre": BlockType.CODE,
        }
        self.blocks.append(DocBlock(block_type=bmap.get(t, BlockType.PARAGRAPH), text=txt))


def _ingest_office_or_text(path: Path, kind: str, title: str, work_dir: Optional[Path] = None) -> CanonicalDocument:
    blocks: List[DocBlock] = []
    if kind == "kas_ir_json":
        doc = CanonicalDocument.load(path)
        if title:
            doc.metadata.title = title
        return doc

    if kind == "markdown":
        return CanonicalDocument.from_markdown(path.read_text(encoding="utf-8", errors="replace"), title=title, source_path=str(path))

    if kind == "html":
        hp = _SimpleHTMLParser(base_dir=path.parent)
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
            names = set(zf.namelist())
            media_dir = (work_dir / "docx_media") if work_dir else None
            extracted_imgs: List[Path] = []
            if media_dir is not None:
                for n in sorted(names):
                    if n.startswith("word/media/") and n.lower().endswith((".png", ".jpg", ".jpeg")):
                        media_dir.mkdir(parents=True, exist_ok=True)
                        dest_m = media_dir / Path(n).name
                        dest_m.write_bytes(zf.read(n))
                        extracted_imgs.append(dest_m)
            if "word/document.xml" in names:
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
            for idx_m, img_p in enumerate(extracted_imgs, 1):
                blocks.append(
                    DocBlock(
                        block_type=BlockType.MEDIA,
                        media_asset=MediaAsset(asset_id=f"docx_img_{idx_m}", kind="figure", image_path=str(img_p), caption=img_p.stem),
                    )
                )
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
            for name in sorted(n for n in zf.namelist() if n.lower().endswith((".xhtml", ".html", ".htm")) and not n.endswith("nav.xhtml")):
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

    return CanonicalDocument.from_markdown(path.read_text(encoding="utf-8", errors="replace"), title=title or path.stem, source_path=str(path))


def ingest_to_canonical(
    source_path: Path,
    *,
    title: str = "",
    force_mode: str = "auto",  # auto | ocr | htr | asr | lecture
    engine: str = "auto",
    subtitle_path: Optional[Path] = None,
    work_dir: Optional[Path] = None,
    page_from: int = 1,
    page_to: Optional[int] = None,
    start_sec: Optional[float] = None,
    end_sec: Optional[float] = None,
    preserve_verbatim: bool = False,
    auto_deskew: bool = True,
    hybrid_verify: bool = False,
    extract_figures: bool = False,
    max_workers: int = 2,
    progress_callback: Optional[Callable[[int, int, str], None]] = None,
    vision_client: Optional[VisionLLMClient] = None,
) -> Tuple[CanonicalDocument, str]:
    """Chuyển đổi bất kỳ tệp nguồn nào sang `CanonicalDocument` và trả về `(doc, detected_kind)`."""
    p = Path(source_path).resolve()
    kind = detect_input_kind(p)
    figs_dir = (Path(work_dir) / "figures") if (extract_figures and work_dir is not None) else None

    if force_mode == "htr":
        doc, _ = recognize_handwriting(p, title=title, engine=engine, work_dir=work_dir, vision_client=vision_client)
        return doc, "handwriting"
    if force_mode == "ocr":
        if kind == "pdf":
            doc, _ = ocr_pdf_to_document(
                p,
                title=title,
                engine=engine,
                page_from=page_from,
                page_to=page_to,
                auto_deskew=auto_deskew,
                extract_figures_dir=figs_dir,
                hybrid_verify=hybrid_verify,
                max_workers=max_workers,
                progress_callback=progress_callback,
                vision_client=vision_client,
            )
        else:
            doc, _ = ocr_image_to_document(
                p,
                title=title,
                engine=engine,
                auto_deskew=auto_deskew,
                extract_figures_dir=figs_dir,
                hybrid_verify=hybrid_verify,
                max_workers=max_workers,
                progress_callback=progress_callback,
                vision_client=vision_client,
            )
        return doc, kind
    if force_mode == "asr":
        doc, _ = transcribe_audio_file(
            p,
            title=title,
            engine=engine,
            vision_client=vision_client,
            start_sec=start_sec,
            end_sec=end_sec,
            preserve_verbatim=preserve_verbatim,
        )
        return doc, "audio"
    if force_mode == "lecture":
        doc, _ = video_to_lecture_document(p, title=title, work_dir=work_dir, subtitle_path=subtitle_path, asr_engine=engine)
        return doc, "video"

    # Auto-route thông minh
    if kind == "pdf":
        doc, _ = ocr_pdf_to_document(
            p,
            title=title,
            engine=engine,
            page_from=page_from,
            page_to=page_to,
            auto_deskew=auto_deskew,
            extract_figures_dir=figs_dir,
            hybrid_verify=hybrid_verify,
            max_workers=max_workers,
            progress_callback=progress_callback,
            vision_client=vision_client,
        )
        return doc, kind
    if kind == "image":
        hw_p = estimate_handwriting_probability(p)
        if hw_p >= 0.72:
            doc, _ = recognize_handwriting(p, title=title, engine=engine, work_dir=work_dir, vision_client=vision_client)
            return doc, "handwriting"
        doc, _ = ocr_image_to_document(
            p,
            title=title,
            engine=engine,
            auto_deskew=auto_deskew,
            extract_figures_dir=figs_dir,
            hybrid_verify=hybrid_verify,
            max_workers=max_workers,
            progress_callback=progress_callback,
            vision_client=vision_client,
        )
        return doc, kind
    if kind == "image_folder":
        doc, _ = ocr_image_to_document(
            p,
            title=title,
            engine=engine,
            auto_deskew=auto_deskew,
            extract_figures_dir=figs_dir,
            hybrid_verify=hybrid_verify,
            max_workers=max_workers,
            progress_callback=progress_callback,
            vision_client=vision_client,
        )
        return doc, kind
    if kind in {"audio", "subtitle"}:
        doc, _ = transcribe_audio_file(
            p,
            title=title,
            engine=engine,
            vision_client=vision_client,
            start_sec=start_sec,
            end_sec=end_sec,
            preserve_verbatim=preserve_verbatim,
        )
        return doc, kind
    if kind == "video":
        doc, _ = video_to_lecture_document(p, title=title, work_dir=work_dir, subtitle_path=subtitle_path, asr_engine=engine)
        return doc, kind

    return _ingest_office_or_text(p, kind, title, work_dir=work_dir), kind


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
    start_sec: Optional[float] = None,
    end_sec: Optional[float] = None,
    preserve_verbatim: bool = False,
    max_workers: int = 2,
    progress_callback: Optional[Callable[[int, int, str], None]] = None,
    subtitle_path: Optional[Path] = None,
    vision_client: Optional[VisionLLMClient] = None,
) -> StudioPipelineResult:
    """Thực thi quy trình khép kín: Số hóa → Chuẩn hóa → Xuất đa định dạng → Kiểm định QA."""
    src = Path(source_path).resolve()
    out_dir = Path(output_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    if progress_callback:
        progress_callback(1, 5, f"Đang số hóa nguồn: {src.name}")

    doc, kind = ingest_to_canonical(
        src,
        title=title,
        force_mode=force_mode,
        engine=engine,
        subtitle_path=subtitle_path,
        work_dir=out_dir / "_work",
        page_from=page_from,
        page_to=page_to,
        start_sec=start_sec,
        end_sec=end_sec,
        preserve_verbatim=preserve_verbatim,
        auto_deskew=auto_deskew,
        hybrid_verify=hybrid_verify,
        extract_figures=extract_figures,
        max_workers=max_workers,
        progress_callback=progress_callback,
        vision_client=vision_client,
    )
    if authors:
        doc.metadata.authors = list(authors)
    if citations:
        doc.metadata.extra["citations"] = [str(c).strip() for c in citations if str(c).strip()]

    if progress_callback:
        progress_callback(2, 5, "Đang chuẩn hóa Unicode, chính tả tiếng Việt & Từ điển cá nhân")

    doc, norm_rep = normalize_document(doc, mode="auto", preserve_verbatim=preserve_verbatim)

    base_name = normalize_v6_filename(doc.metadata.title or src.stem, max_len=80)
    ir_path = doc.save(out_dir / f"{base_name}.kasdoc.json")

    if progress_callback:
        progress_callback(3, 5, f"Đang xây dựng {len(formats)} định dạng đầu ra")

    outputs: Dict[str, str] = {}
    artifact_paths: List[Path] = []
    for fmt in formats:
        f_clean = fmt.lower().lstrip(".")
        if f_clean in {"second_brain", "brain", "obsidian"}:
            dest = out_dir / f"{base_name}_SecondBrain"
        else:
            dest = out_dir / f"{base_name}.{f_clean}"
        opts: Dict[str, Any] = {
            "header_text": header_text,
            "footer_text": footer_text,
            "watermark": watermark,
            "citations": citations,
        }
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

    qa = audit_canonical_document(
        doc,
        artifact_paths=artifact_paths,
        orthographic_fixes=norm_rep.total_fixes,
        sample_repairs=norm_rep.sample_repairs,
    )
    (out_dir / f"{base_name}.qa.json").write_text(json.dumps(qa.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")

    if progress_callback:
        progress_callback(5, 5, f"Hoàn tất — Điểm QA {qa.score}/100")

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

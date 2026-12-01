"""Canonical Document IR v2 (`ir.py`) — Mô hình trung gian thống nhất cho toàn bộ hệ thống KAS Digitizer Studio.

Mọi đầu vào (PDF scan/native, Ảnh chụp, Chữ viết tay HTR, Ghi âm ASR, Video bài giảng,
DOCX, PPTX, XLSX, EPUB, HTML, Markdown, CSV, TXT, hay JSON IR từ KAS `digitizer`/`textlayer`)
đều được chuẩn hóa về `CanonicalDocument` trước khi kiểm định QA và xuất bản sang
Word (`.docx`), PDF (`.pdf`), PowerPoint (`.pptx`), Markdown (`.md`), HTML (`.html`), SRT/VTT.
"""

from __future__ import annotations

import json
import re
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


class BlockType:
    """Tập hằng số loại khối nội dung chuẩn hóa trong Canonical IR v2."""

    HEADING_1 = "heading_1"
    HEADING_2 = "heading_2"
    HEADING_3 = "heading_3"
    HEADING_4 = "heading_4"
    PARAGRAPH = "paragraph"
    LIST_ITEM = "list_item"
    NUMBERED_ITEM = "numbered_item"
    BLOCKQUOTE = "blockquote"
    CALLOUT = "callout"
    CODE = "code"
    EQUATION = "equation"
    TABLE = "table"
    MEDIA = "media"
    FOOTNOTE = "footnote"
    TRANSCRIPT_TURN = "transcript_turn"
    SLIDE_BREAK = "slide_break"
    PAGE_BREAK = "page_break"
    DIVIDER = "divider"
    CENTER_NOTE = "center_note"

    HEADING_TYPES = frozenset({HEADING_1, HEADING_2, HEADING_3, HEADING_4})


@dataclass
class InlineRun:
    """Một đoạn văn bản định dạng nội dòng (in đậm, nghiêng, gạch chân, mã nguồn, chỉ số, liên kết)."""

    text: str
    bold: bool = False
    italic: bool = False
    underline: bool = False
    code: bool = False
    superscript: bool = False
    subscript: bool = False
    color: str = ""
    hyperlink: str = ""
    footnote_ref: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class MediaAsset:
    """Phương tiện hình ảnh / sơ đồ / ảnh slide / ảnh trang viết tay gắn với tài liệu."""

    asset_id: str
    kind: str = "figure"  # cover | figure | diagram | slide | handwriting | chart | table_snapshot | emblem
    source_page: int = 1
    image_path: str = ""
    width_px: int = 0
    height_px: int = 0
    bbox: Optional[List[int]] = None
    caption: str = ""
    alt_text: str = ""
    ocr_inside_text: str = ""
    timestamp_sec: Optional[float] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class TableData:
    """Dữ liệu bảng biểu có cấu trúc để xuất bảng gốc trong Word, PDF, PowerPoint, Markdown, HTML."""

    table_id: str
    rows: List[List[str]]
    source_page: int = 1
    caption: str = ""
    has_header: bool = True
    col_widths_ratio: List[float] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class FootnoteItem:
    """Mục chú thích chân trang gắn định danh rõ ràng để kiểm định không mồ côi."""

    footnote_id: str
    text: str
    source_page: int = 1
    printed_page: Optional[int] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class TranscriptSegment:
    """Một phân đoạn gỡ băng âm thanh/video kèm mốc thời gian, người nói và liên kết slide."""

    start_sec: float
    end_sec: float
    text: str
    speaker: str = ""
    confidence: float = 100.0
    language: str = ""
    slide_asset_id: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class SlideHint:
    """Gợi ý trình bày khi kết xuất khối hoặc nhóm khối sang PowerPoint (`.pptx`)."""

    layout: str = "auto"  # auto | title | section | bullets | two_column | image_focus | table | quote | summary
    speaker_notes: str = ""
    section_title: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class DocBlock:
    """Một khối nội dung chuẩn hóa trong `CanonicalDocument`."""

    block_type: str = BlockType.PARAGRAPH
    text: str = ""
    runs: List[InlineRun] = field(default_factory=list)
    source_page_start: int = 1
    source_page_end: int = 1
    printed_page_start: Optional[int] = None
    bold: bool = False
    italic: bool = False
    callout_kind: str = "note"  # note | tip | important | warning | caution
    language: str = ""  # dùng cho code block hoặc ngôn ngữ đoạn
    speaker: str = ""
    timestamp_start: Optional[float] = None
    timestamp_end: Optional[float] = None
    media_asset: Optional[MediaAsset] = None
    table_data: Optional[TableData] = None
    footnote_id: str = ""
    slide_hint: Optional[SlideHint] = None
    confidence_avg: float = 100.0
    needs_review: bool = False
    review_reason: str = ""
    metadata: Dict[str, Any] = field(default_factory=dict)

    def plain_text(self) -> str:
        if self.runs:
            return "".join(r.text for r in self.runs)
        if self.text:
            return self.text
        if self.table_data:
            return "\n".join(" | ".join(r) for r in self.table_data.rows)
        if self.media_asset and self.media_asset.caption:
            return self.media_asset.caption
        return ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "DocBlock":
        d = dict(data)
        raw_runs = d.pop("runs", None) or []
        raw_media = d.pop("media_asset", None)
        raw_table = d.pop("table_data", None)
        raw_hint = d.pop("slide_hint", None)
        known = {f.name for f in cls.__dataclass_fields__.values()}
        filtered = {k: v for k, v in d.items() if k in known}
        return cls(
            **filtered,
            runs=[InlineRun(**r) if isinstance(r, dict) else r for r in raw_runs],
            media_asset=MediaAsset(**raw_media) if isinstance(raw_media, dict) else raw_media,
            table_data=TableData(**raw_table) if isinstance(raw_table, dict) else raw_table,
            slide_hint=SlideHint(**raw_hint) if isinstance(raw_hint, dict) else raw_hint,
        )


@dataclass
class DocumentMetadata:
    """Siêu dữ liệu học thuật & kỹ thuật chuẩn hóa cho tài liệu."""

    title: str = "Tài liệu KAS"
    subtitle: str = ""
    authors: List[str] = field(default_factory=list)
    organization: str = ""
    publisher: str = ""
    date: str = ""
    language: str = "vi"
    source_path: str = ""
    source_type: str = "unknown"  # pdf_scanned | pdf_native | image | handwriting | audio | video | docx | markdown | ...
    pipeline_used: str = ""
    keywords: List[str] = field(default_factory=list)
    tags: List[str] = field(default_factory=list)
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    extra: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class QAReport:
    """Báo cáo kiểm định chất lượng và toàn vẹn cho tài liệu đã số hóa / xuất bản."""

    doc_id: str
    score: float = 100.0
    passed: bool = True
    block_count: int = 0
    heading_count: int = 0
    paragraph_count: int = 0
    table_count: int = 0
    media_count: int = 0
    footnote_count: int = 0
    transcript_segment_count: int = 0
    word_count: int = 0
    char_count: int = 0
    avg_confidence: float = 100.0
    low_confidence_blocks: int = 0
    needs_review_count: int = 0
    orthographic_fixes: int = 0
    vietnamese_diacritic_ratio: float = 0.0
    orphan_footnotes: List[str] = field(default_factory=list)
    missing_media_files: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    sample_repairs: List[Dict[str, str]] = field(default_factory=list)
    artifact_checks: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class CanonicalDocument:
    """Tài liệu trung gian chuẩn hóa (Canonical Document IR v2) của KAS Digitizer Studio."""

    schema_version: str = "kas.ir.v2"
    doc_id: str = field(default_factory=lambda: f"kasdoc_{uuid.uuid4().hex[:12]}")
    metadata: DocumentMetadata = field(default_factory=DocumentMetadata)
    blocks: List[DocBlock] = field(default_factory=list)
    footnotes: List[FootnoteItem] = field(default_factory=list)
    transcript_segments: List[TranscriptSegment] = field(default_factory=list)
    qa_report: Optional[QAReport] = None

    def plain_text(self) -> str:
        parts = [b.plain_text().strip() for b in self.blocks if b.plain_text().strip()]
        return "\n\n".join(parts)

    def word_count(self) -> int:
        return len(re.findall(r"\w+", self.plain_text(), flags=re.UNICODE))

    def char_count(self) -> int:
        return len(self.plain_text())

    def toc_entries(self) -> List[Dict[str, Any]]:
        level_map = {
            BlockType.HEADING_1: 1,
            BlockType.HEADING_2: 2,
            BlockType.HEADING_3: 3,
            BlockType.HEADING_4: 4,
        }
        out: List[Dict[str, Any]] = []
        for idx, b in enumerate(self.blocks):
            lvl = level_map.get(b.block_type)
            if lvl is not None and b.plain_text().strip():
                out.append(
                    {
                        "index": idx,
                        "level": lvl,
                        "title": b.plain_text().strip(),
                        "source_page": b.source_page_start,
                        "printed_page": b.printed_page_start,
                    }
                )
        return out

    def to_dict(self) -> Dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "doc_id": self.doc_id,
            "metadata": self.metadata.to_dict(),
            "blocks": [b.to_dict() for b in self.blocks],
            "footnotes": [f.to_dict() for f in self.footnotes],
            "transcript_segments": [s.to_dict() for s in self.transcript_segments],
            "qa_report": self.qa_report.to_dict() if self.qa_report else None,
        }

    def to_json(self, indent: int = 2) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, indent=indent)

    def save(self, path: Path) -> Path:
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(self.to_json(indent=2), encoding="utf-8")
        return p

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "CanonicalDocument":
        meta_raw = data.get("metadata") or {}
        meta_known = {f.name for f in DocumentMetadata.__dataclass_fields__.values()}
        meta = DocumentMetadata(**{k: v for k, v in meta_raw.items() if k in meta_known})
        blocks = [DocBlock.from_dict(b) for b in (data.get("blocks") or [])]
        footnotes = [FootnoteItem(**f) for f in (data.get("footnotes") or []) if isinstance(f, dict)]
        segs = [TranscriptSegment(**s) for s in (data.get("transcript_segments") or []) if isinstance(s, dict)]
        qa_raw = data.get("qa_report")
        qa = QAReport(**qa_raw) if isinstance(qa_raw, dict) else None
        return cls(
            schema_version=str(data.get("schema_version") or "kas.ir.v2"),
            doc_id=str(data.get("doc_id") or f"kasdoc_{uuid.uuid4().hex[:12]}"),
            metadata=meta,
            blocks=blocks,
            footnotes=footnotes,
            transcript_segments=segs,
            qa_report=qa,
        )

    @classmethod
    def from_json(cls, raw_json: str) -> "CanonicalDocument":
        parsed = json.loads(raw_json)
        if isinstance(parsed, list):
            return cls.from_kas_legacy_blocks(parsed)
        if isinstance(parsed, dict) and "schema_version" not in parsed and "blocks" in parsed:
            # Tương thích tệp unit_*.json của PR #33 `textlayer`
            return cls.from_textlayer_unit(parsed)
        return cls.from_dict(parsed)

    @classmethod
    def load(cls, path: Path) -> "CanonicalDocument":
        return cls.from_json(Path(path).read_text(encoding="utf-8"))

    # ------------------------------------------------------------------
    # Chuyển đổi tương thích 2 chiều với KAS legacy `digitizer` & `textlayer`
    # ------------------------------------------------------------------

    def to_kas_legacy_blocks(self) -> List[Dict[str, Any]]:
        """Xuất danh sách dict tương thích 100% với `karius_academic_system.digitizer.models.DocumentBlock`."""
        allowed = {
            "heading_1",
            "heading_2",
            "heading_3",
            "paragraph",
            "list_item",
            "blockquote",
            "center_note",
            "divider",
            "footnote",
            "media",
            "table",
        }
        out: List[Dict[str, Any]] = []
        for b in self.blocks:
            bt = b.block_type
            if bt == BlockType.HEADING_4:
                bt = BlockType.HEADING_3
            elif bt in {BlockType.NUMBERED_ITEM}:
                bt = BlockType.LIST_ITEM
            elif bt in {BlockType.CALLOUT, BlockType.CODE, BlockType.EQUATION, BlockType.TRANSCRIPT_TURN}:
                bt = BlockType.PARAGRAPH
            elif bt in {BlockType.SLIDE_BREAK, BlockType.PAGE_BREAK}:
                bt = BlockType.DIVIDER
            if bt not in allowed:
                bt = BlockType.PARAGRAPH
            entry: Dict[str, Any] = {
                "block_type": bt,
                "text": b.plain_text(),
                "source_page_start": b.source_page_start,
                "source_page_end": b.source_page_end,
                "printed_page_start": b.printed_page_start,
                "italic": b.italic,
                "bold": b.bold,
                "media_asset": None,
                "table_data": None,
                "confidence_avg": b.confidence_avg,
            }
            if b.media_asset is not None:
                entry["media_asset"] = {
                    "asset_id": b.media_asset.asset_id,
                    "kind": b.media_asset.kind,
                    "source_page": b.media_asset.source_page,
                    "image_path": b.media_asset.image_path,
                    "width_px": b.media_asset.width_px,
                    "height_px": b.media_asset.height_px,
                    "bbox": b.media_asset.bbox,
                    "caption": b.media_asset.caption,
                    "ocr_inside_text": b.media_asset.ocr_inside_text,
                }
            if b.table_data is not None:
                entry["table_data"] = {
                    "table_id": b.table_data.table_id,
                    "source_page": b.table_data.source_page,
                    "rows": b.table_data.rows,
                    "caption": b.table_data.caption,
                    "has_header": b.table_data.has_header,
                }
            out.append(entry)
        return out

    @classmethod
    def from_kas_legacy_blocks(
        cls,
        legacy_blocks: List[Dict[str, Any]],
        *,
        title: str = "Tài liệu KAS",
        authors: Optional[List[str]] = None,
    ) -> "CanonicalDocument":
        """Nạp trực tiếp từ danh sách `*_blocks.json` của KAS `digitizer`."""
        blocks = [DocBlock.from_dict(b) for b in legacy_blocks if isinstance(b, dict)]
        return cls(
            metadata=DocumentMetadata(
                title=title,
                authors=list(authors or []),
                source_type="kas_legacy_blocks",
            ),
            blocks=blocks,
        )

    @classmethod
    def from_textlayer_unit(cls, payload: Dict[str, Any]) -> "CanonicalDocument":
        """Nạp tương thích tệp `unit_*.json` của PR #33 (`kas so-hoa textlayer`)."""
        title = str(payload.get("title") or payload.get("unit_title") or "Tài liệu Textlayer")
        blocks: List[DocBlock] = []
        footnotes: List[FootnoteItem] = []

        for raw in payload.get("blocks") or []:
            if not isinstance(raw, dict):
                continue
            btype = str(raw.get("type") or raw.get("block_type") or BlockType.PARAGRAPH).lower()
            lvl = raw.get("level")
            if btype == "heading":
                btype = f"heading_{min(4, max(1, int(lvl or 1)))}"
            elif btype in {"h1", "h2", "h3", "h4"}:
                btype = f"heading_{btype[1]}"
            elif btype == "quote":
                btype = BlockType.BLOCKQUOTE
            elif btype == "image":
                btype = BlockType.MEDIA

            runs: List[InlineRun] = []
            for r in raw.get("runs") or []:
                if isinstance(r, dict) and r.get("text"):
                    runs.append(
                        InlineRun(
                            text=str(r.get("text") or ""),
                            bold=bool(r.get("bold", False)),
                            italic=bool(r.get("italic", False)),
                            underline=bool(r.get("underline", False)),
                            superscript=bool(r.get("sup", r.get("superscript", False))),
                            subscript=bool(r.get("sub", r.get("subscript", False))),
                            footnote_ref=str(r.get("fn_ref") or r.get("footnote_ref") or ""),
                        )
                    )

            text_val = str(raw.get("text") or "")
            if not text_val and runs:
                text_val = "".join(r.text for r in runs)

            media_obj: Optional[MediaAsset] = None
            if btype == BlockType.MEDIA or raw.get("image_path") or raw.get("path"):
                img_p = str(raw.get("image_path") or raw.get("path") or "")
                if img_p:
                    btype = BlockType.MEDIA
                    media_obj = MediaAsset(
                        asset_id=str(raw.get("id") or f"tl_img_{len(blocks) + 1}"),
                        kind=str(raw.get("kind") or "figure"),
                        source_page=int(raw.get("page") or raw.get("source_page_start") or 1),
                        image_path=img_p,
                        caption=str(raw.get("caption") or ""),
                    )

            tbl_obj: Optional[TableData] = None
            if btype == BlockType.TABLE and raw.get("rows"):
                tbl_obj = TableData(
                    table_id=str(raw.get("id") or f"tl_tbl_{len(blocks) + 1}"),
                    source_page=int(raw.get("page") or 1),
                    rows=[[str(c) for c in row] for row in raw.get("rows") or []],
                    caption=str(raw.get("caption") or ""),
                )

            blocks.append(
                DocBlock(
                    block_type=btype,
                    text=text_val,
                    runs=runs,
                    source_page_start=int(raw.get("page") or raw.get("source_page_start") or 1),
                    source_page_end=int(raw.get("page_end") or raw.get("source_page_end") or raw.get("page") or 1),
                    printed_page_start=raw.get("book_page") or raw.get("printed_page_start"),
                    media_asset=media_obj,
                    table_data=tbl_obj,
                )
            )

        for fn_id, fn_text in (payload.get("footnotes") or {}).items() if isinstance(payload.get("footnotes"), dict) else []:
            footnotes.append(FootnoteItem(footnote_id=str(fn_id), text=str(fn_text)))

        return cls(
            metadata=DocumentMetadata(title=title, source_type="kas_textlayer_ir"),
            blocks=blocks,
            footnotes=footnotes,
        )

    @classmethod
    def from_markdown(
        cls,
        md_text: str,
        *,
        title: str = "",
        authors: Optional[List[str]] = None,
        source_path: str = "",
    ) -> "CanonicalDocument":
        """Phân tích Markdown giàu cấu trúc (heading, inline bold/italic/code, bảng, callout, công thức, ảnh) sang `CanonicalDocument`."""
        lines = (md_text or "").replace("\r\n", "\n").split("\n")
        blocks: List[DocBlock] = []
        footnotes: List[FootnoteItem] = []
        meta = DocumentMetadata(title=title, authors=list(authors or []), source_path=source_path, source_type="markdown")

        # Đọc YAML frontmatter nếu có
        idx = 0
        if lines and lines[0].strip() == "---":
            end_fm = -1
            for k in range(1, min(len(lines), 40)):
                if lines[k].strip() == "---":
                    end_fm = k
                    break
            if end_fm > 0:
                for fm_ln in lines[1:end_fm]:
                    if ":" in fm_ln:
                        k_name, v_val = fm_ln.split(":", 1)
                        k_clean = k_name.strip().lower()
                        v_clean = v_val.strip().strip('"').strip("'")
                        if k_clean == "title" and not meta.title:
                            meta.title = v_clean
                        elif k_clean == "subtitle":
                            meta.subtitle = v_clean
                        elif k_clean in {"author", "authors"} and v_clean and not meta.authors:
                            meta.authors = [a.strip() for a in v_clean.strip("[]").split(",") if a.strip()]
                        elif k_clean == "date":
                            meta.date = v_clean
                        elif k_clean == "publisher":
                            meta.publisher = v_clean
                        elif k_clean == "language":
                            meta.language = v_clean
                idx = end_fm + 1

        n = len(lines)
        para_buf: List[str] = []

        def flush_para() -> None:
            if not para_buf:
                return
            joined = " ".join(x.strip() for x in para_buf if x.strip())
            para_buf.clear()
            if joined:
                runs = parse_inline_markdown(joined)
                blocks.append(DocBlock(block_type=BlockType.PARAGRAPH, text="".join(r.text for r in runs), runs=runs))

        while idx < n:
            raw = lines[idx]
            s = raw.strip()

            if not s:
                flush_para()
                idx += 1
                continue

            # Fenced code block
            if s.startswith("```"):
                flush_para()
                lang = s[3:].strip()
                code_lines: List[str] = []
                idx += 1
                while idx < n and not lines[idx].strip().startswith("```"):
                    code_lines.append(lines[idx])
                    idx += 1
                idx += 1
                blocks.append(DocBlock(block_type=BlockType.CODE, text="\n".join(code_lines), language=lang))
                continue

            # Display math block $$...$$
            if s.startswith("$$"):
                flush_para()
                if s.endswith("$$") and len(s) > 4:
                    blocks.append(DocBlock(block_type=BlockType.EQUATION, text=s[2:-2].strip()))
                    idx += 1
                    continue
                eq_lines: List[str] = []
                idx += 1
                while idx < n and not lines[idx].strip().startswith("$$"):
                    eq_lines.append(lines[idx])
                    idx += 1
                idx += 1
                blocks.append(DocBlock(block_type=BlockType.EQUATION, text="\n".join(eq_lines).strip()))
                continue

            # Footnote definition [^1]: ...
            m_fn = re.match(r"^\[\^([^\]]+)\]:\s*(.+)$", s)
            if m_fn:
                flush_para()
                fn_id, fn_txt = m_fn.group(1).strip(), m_fn.group(2).strip()
                footnotes.append(FootnoteItem(footnote_id=fn_id, text=fn_txt))
                blocks.append(DocBlock(block_type=BlockType.FOOTNOTE, text=fn_txt, footnote_id=fn_id))
                idx += 1
                continue

            # Headings # .. ####
            m_h = re.match(r"^(#{1,4})\s+(.+)$", s)
            if m_h:
                flush_para()
                lvl = len(m_h.group(1))
                htxt = m_h.group(2).strip()
                if lvl == 1 and not meta.title:
                    meta.title = htxt
                blocks.append(DocBlock(block_type=f"heading_{lvl}", text=htxt))
                idx += 1
                continue

            # Horizontal divider / slide break
            if re.match(r"^(\*\s*\*\s*\*|---|___)$", s):
                flush_para()
                blocks.append(DocBlock(block_type=BlockType.DIVIDER, text="* * *"))
                idx += 1
                continue

            # Standalone image ![caption](path)
            m_img = re.match(r"^!\[([^\]]*)\]\(([^)]+)\)$", s)
            if m_img:
                flush_para()
                cap, img_p = m_img.group(1).strip(), m_img.group(2).strip()
                blocks.append(
                    DocBlock(
                        block_type=BlockType.MEDIA,
                        media_asset=MediaAsset(
                            asset_id=f"md_img_{len(blocks) + 1}",
                            kind="figure",
                            image_path=img_p,
                            caption=cap,
                            alt_text=cap,
                        ),
                    )
                )
                idx += 1
                continue

            # Markdown table
            if "|" in s and idx + 1 < n and re.match(r"^\s*\|?[\s:\-]+\|[\s:\-|]*$", lines[idx + 1]):
                flush_para()
                rows: List[List[str]] = []

                def _split_row(line_str: str) -> List[str]:
                    t = line_str.strip().strip("|")
                    return [c.strip() for c in t.split("|")]

                rows.append(_split_row(s))
                idx += 2  # bỏ qua dòng phân cách ---
                while idx < n and "|" in lines[idx] and lines[idx].strip():
                    rows.append(_split_row(lines[idx]))
                    idx += 1
                blocks.append(
                    DocBlock(
                        block_type=BlockType.TABLE,
                        table_data=TableData(table_id=f"md_tbl_{len(blocks) + 1}", rows=rows, has_header=True),
                    )
                )
                continue

            # Callout (> [!NOTE] ...) or Blockquote (> ...)
            if s.startswith(">"):
                flush_para()
                m_co = re.match(r"^>\s*\[!(NOTE|TIP|IMPORTANT|WARNING|CAUTION)\]\s*(.*)$", s, re.I)
                if m_co:
                    kind = m_co.group(1).lower()
                    co_lines = [m_co.group(2).strip()] if m_co.group(2).strip() else []
                    idx += 1
                    while idx < n and lines[idx].strip().startswith(">"):
                        co_lines.append(lines[idx].strip()[1:].strip())
                        idx += 1
                    blocks.append(
                        DocBlock(
                            block_type=BlockType.CALLOUT,
                            callout_kind=kind,
                            text=" ".join(x for x in co_lines if x),
                        )
                    )
                    continue
                q_lines = [s[1:].strip()]
                idx += 1
                while idx < n and lines[idx].strip().startswith(">"):
                    q_lines.append(lines[idx].strip()[1:].strip())
                    idx += 1
                blocks.append(DocBlock(block_type=BlockType.BLOCKQUOTE, text=" ".join(x for x in q_lines if x), italic=True))
                continue

            # Bullet list item
            m_li = re.match(r"^[-*•]\s+(.+)$", s)
            if m_li:
                flush_para()
                runs = parse_inline_markdown(m_li.group(1).strip())
                blocks.append(DocBlock(block_type=BlockType.LIST_ITEM, text="".join(r.text for r in runs), runs=runs))
                idx += 1
                continue

            # Numbered list item
            m_ol = re.match(r"^(\d+[\.\)])\s+(.+)$", s)
            if m_ol:
                flush_para()
                runs = parse_inline_markdown(f"{m_ol.group(1)} {m_ol.group(2).strip()}")
                blocks.append(DocBlock(block_type=BlockType.NUMBERED_ITEM, text="".join(r.text for r in runs), runs=runs))
                idx += 1
                continue

            para_buf.append(s)
            idx += 1

        flush_para()
        if not meta.title:
            meta.title = Path(source_path).stem if source_path else "Tài liệu KAS"
        return cls(metadata=meta, blocks=blocks, footnotes=footnotes)


_INLINE_TOKEN_RE = re.compile(
    r"(\*\*[^*]+\*\*|__[^_]+__|`[^`]+`|\*[^*]+\*|_[^_]+_|\[\^[^\]]+\]|\[[^\]]+\]\([^)]+\))"
)


def parse_inline_markdown(text: str) -> List[InlineRun]:
    """Phân tích định dạng nội dòng Markdown (`**đậm**`, `*nghiêng*`, `` `code` ``, `[text](url)`, `[^fn]`)."""
    if not text:
        return []
    runs: List[InlineRun] = []
    pos = 0
    for m in _INLINE_TOKEN_RE.finditer(text):
        if m.start() > pos:
            runs.append(InlineRun(text=text[pos : m.start()]))
        tok = m.group(0)
        if (tok.startswith("**") and tok.endswith("**")) or (tok.startswith("__") and tok.endswith("__")):
            runs.append(InlineRun(text=tok[2:-2], bold=True))
        elif tok.startswith("`") and tok.endswith("`"):
            runs.append(InlineRun(text=tok[1:-1], code=True))
        elif (tok.startswith("*") and tok.endswith("*")) or (tok.startswith("_") and tok.endswith("_")):
            runs.append(InlineRun(text=tok[1:-1], italic=True))
        elif tok.startswith("[^") and tok.endswith("]"):
            fid = tok[2:-1].strip()
            runs.append(InlineRun(text=f"[{fid}]", superscript=True, footnote_ref=fid))
        elif tok.startswith("[") and "](" in tok and tok.endswith(")"):
            mid = tok.index("](")
            lbl = tok[1:mid]
            url = tok[mid + 2 : -1]
            runs.append(InlineRun(text=lbl, underline=True, color="1155CC", hyperlink=url))
        else:
            runs.append(InlineRun(text=tok))
        pos = m.end()
    if pos < len(text):
        runs.append(InlineRun(text=text[pos:]))
    return runs or [InlineRun(text=text)]


def format_timestamp(sec: float, *, srt: bool = False, vtt: bool = False) -> str:
    """Định dạng giây sang mốc thời gian chuẩn (`MM:SS`, `HH:MM:SS`, SRT `HH:MM:SS,mmm`, VTT `HH:MM:SS.mmm`)."""
    s_total = max(0.0, float(sec))
    whole = int(s_total)
    ms = int(round((s_total - whole) * 1000))
    if ms >= 1000:
        whole += 1
        ms = 0
    h, rem = divmod(whole, 3600)
    m, s = divmod(rem, 60)
    if srt:
        return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"
    if vtt:
        return f"{h:02d}:{m:02d}:{s:02d}.{ms:03d}"
    return f"{h:02d}:{m:02d}:{s:02d}" if h > 0 else f"{m:02d}:{s:02d}"


def infer_slide_breaks(blocks: List[DocBlock]) -> List[Tuple[str, List[DocBlock]]]:
    """Gom nhóm danh sách `DocBlock` thành các phần logic phục vụ phân trang slide PowerPoint."""
    sections: List[Tuple[str, List[DocBlock]]] = []
    curr_title = ""
    curr_items: List[DocBlock] = []
    for b in blocks:
        if b.block_type in {BlockType.HEADING_1, BlockType.HEADING_2, BlockType.SLIDE_BREAK}:
            if curr_title or curr_items:
                sections.append((curr_title, curr_items))
            curr_title = b.plain_text().strip() if b.block_type != BlockType.SLIDE_BREAK else ""
            curr_items = []
        else:
            curr_items.append(b)
    if curr_title or curr_items:
        sections.append((curr_title, curr_items))
    return sections

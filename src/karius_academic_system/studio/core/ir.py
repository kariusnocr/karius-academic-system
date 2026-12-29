"""Canonical Document IR v2 & Canonical IR v2.2.0 Adapter (`ir.py`) — KAS Digitizer Studio."""

from __future__ import annotations

import json
import re
import uuid
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Type, TypeVar


class BlockType:
    """Standardized content block type constants in Canonical IR v2."""

    HEADING_1, HEADING_2, HEADING_3, HEADING_4 = "heading_1", "heading_2", "heading_3", "heading_4"
    PARAGRAPH, LIST_ITEM, NUMBERED_ITEM = "paragraph", "list_item", "numbered_item"
    BLOCKQUOTE, CALLOUT, CODE, EQUATION = "blockquote", "callout", "code", "equation"
    TABLE, MEDIA, FOOTNOTE, TRANSCRIPT_TURN = "table", "media", "footnote", "transcript_turn"
    SLIDE_BREAK, PAGE_BREAK, DIVIDER, CENTER_NOTE = "slide_break", "page_break", "divider", "center_note"
    HEADING_TYPES = frozenset({HEADING_1, HEADING_2, HEADING_3, HEADING_4})


class _DictMixin:
    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)  # type: ignore[call-overload]


_T = TypeVar("_T")


def _from_known_fields(cls: Type[_T], raw: Any) -> Optional[_T]:
    if isinstance(raw, cls):
        return raw
    if not isinstance(raw, dict):
        return None
    known = {f.name for f in cls.__dataclass_fields__.values()}  # type: ignore[attr-defined]
    return cls(**{k: v for k, v in raw.items() if k in known})


@dataclass
class FormulaData(_DictMixin):
    """Structured scientific formula payload (math, physics, chemistry)."""

    raw: str
    latex: str = ""
    mathml: str = ""
    unicode_pretty: str = ""
    domain: str = "math"
    equation_number: str = ""
    si_units: List[str] = field(default_factory=list)
    source_crop_path: str = ""
    qa_status: str = "verified"


@dataclass
class InlineRun(_DictMixin):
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
    latex: str = ""
    math_kind: str = ""


@dataclass
class MediaAsset(_DictMixin):
    asset_id: str
    kind: str = "figure"
    source_page: int = 1
    image_path: str = ""
    width_px: int = 0
    height_px: int = 0
    bbox: Optional[List[int]] = None
    caption: str = ""
    alt_text: str = ""
    ocr_inside_text: str = ""
    timestamp_sec: Optional[float] = None


@dataclass
class TableData(_DictMixin):
    table_id: str
    rows: List[List[str]]
    source_page: int = 1
    caption: str = ""
    has_header: bool = True
    col_widths_ratio: List[float] = field(default_factory=list)


@dataclass
class FootnoteItem(_DictMixin):
    footnote_id: str
    text: str
    source_page: int = 1
    printed_page: Optional[int] = None


@dataclass
class TranscriptSegment(_DictMixin):
    start_sec: float
    end_sec: float
    text: str
    speaker: str = ""
    confidence: float = 100.0
    language: str = ""
    slide_asset_id: str = ""


@dataclass
class SlideHint(_DictMixin):
    layout: str = "auto"
    speaker_notes: str = ""
    section_title: str = ""


@dataclass
class DocBlock(_DictMixin):
    block_type: str = BlockType.PARAGRAPH
    text: str = ""
    runs: List[InlineRun] = field(default_factory=list)
    source_page_start: int = 1
    source_page_end: int = 1
    printed_page_start: Optional[int] = None
    bold: bool = False
    italic: bool = False
    callout_kind: str = "note"
    language: str = ""
    speaker: str = ""
    timestamp_start: Optional[float] = None
    timestamp_end: Optional[float] = None
    media_asset: Optional[MediaAsset] = None
    table_data: Optional[TableData] = None
    formula_data: Optional[FormulaData] = None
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
        if self.formula_data:
            return self.formula_data.unicode_pretty or self.formula_data.latex or self.formula_data.raw
        if self.table_data:
            return "\n".join(" | ".join(r) for r in self.table_data.rows)
        return self.media_asset.caption if (self.media_asset and self.media_asset.caption) else ""

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "DocBlock":
        d = dict(data)
        raw_runs, raw_media, raw_table = d.pop("runs", None) or [], d.pop("media_asset", None), d.pop("table_data", None)
        raw_formula, raw_hint = d.pop("formula_data", None), d.pop("slide_hint", None)
        known = {f.name for f in cls.__dataclass_fields__.values()}
        return cls(**{k: v for k, v in d.items() if k in known}, runs=[b for r in raw_runs if (b := _from_known_fields(InlineRun, r)) is not None], media_asset=_from_known_fields(MediaAsset, raw_media), table_data=_from_known_fields(TableData, raw_table), formula_data=_from_known_fields(FormulaData, raw_formula), slide_hint=_from_known_fields(SlideHint, raw_hint))


@dataclass
class DocumentMetadata(_DictMixin):
    title: str = "Tài liệu KAS"
    subtitle: str = ""
    authors: List[str] = field(default_factory=list)
    organization: str = ""
    publisher: str = ""
    date: str = ""
    language: str = "vi"
    source_path: str = ""
    source_type: str = "unknown"
    pipeline_used: str = ""
    keywords: List[str] = field(default_factory=list)
    tags: List[str] = field(default_factory=list)
    created_at: str = field(default_factory=lambda: datetime.now(UTC).isoformat())
    extra: Dict[str, Any] = field(default_factory=dict)


@dataclass
class QAReport(_DictMixin):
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


def _parse_md_frontmatter(lines: List[str], meta: DocumentMetadata) -> int:
    if not lines or lines[0].strip() != "---":
        return 0
    end_fm = next((k for k in range(1, min(len(lines), 40)) if lines[k].strip() == "---"), -1)
    if end_fm <= 0:
        return 0
    for fm_ln in lines[1:end_fm]:
        if ":" not in fm_ln:
            continue
        kn, vv = (x.strip() for x in fm_ln.split(":", 1))
        kc, vc = kn.lower(), vv.strip("\"'")
        if kc == "title" and not meta.title:
            meta.title = vc
        elif kc == "subtitle":
            meta.subtitle = vc
        elif kc in {"author", "authors"} and vc and not meta.authors:
            meta.authors = [a.strip() for a in vc.strip("[]").split(",") if a.strip()]
        elif kc in {"date", "publisher", "language"}:
            setattr(meta, kc, vc)
    return end_fm + 1


def _consume_delimited(lines: List[str], idx: int, open_tok: str, close_tok: str) -> Tuple[str, int]:
    s = lines[idx].strip()
    if s.endswith(close_tok) and len(s) > len(open_tok) + len(close_tok):
        return s[len(open_tok) : -len(close_tok)].strip(), idx + 1
    first_rest = s[len(open_tok) :].strip()
    inner: List[str] = [first_rest] if first_rest else []
    idx += 1
    n = len(lines)
    while idx < n and not lines[idx].strip().startswith(close_tok):
        inner.append(lines[idx])
        idx += 1
    return "\n".join(inner).strip(), min(n, idx + 1)


def _consume_table(lines: List[str], idx: int, tbl_num: int) -> Tuple[DocBlock, int]:
    rows = [[c.strip() for c in lines[idx].strip().strip("|").split("|")]]
    idx += 2
    n = len(lines)
    while idx < n and "|" in lines[idx] and lines[idx].strip():
        rows.append([c.strip() for c in lines[idx].strip().strip("|").split("|")])
        idx += 1
    return DocBlock(block_type=BlockType.TABLE, table_data=TableData(table_id=f"md_tbl_{tbl_num}", rows=rows, has_header=True)), idx


def _consume_blockquote(lines: List[str], idx: int) -> Tuple[DocBlock, int]:
    s = lines[idx].strip()
    m_co = re.match(r"^>\s*\[!(NOTE|TIP|IMPORTANT|WARNING|CAUTION)\]\s*(.*)$", s, re.I)
    q_lines = [m_co.group(2).strip()] if (m_co and m_co.group(2).strip()) else ([] if m_co else [s[1:].strip()])
    idx += 1
    n = len(lines)
    while idx < n and lines[idx].strip().startswith(">"):
        q_lines.append(lines[idx].strip()[1:].strip())
        idx += 1
    joined = " ".join(x for x in q_lines if x)
    if m_co:
        return DocBlock(block_type=BlockType.CALLOUT, callout_kind=m_co.group(1).lower(), text=joined), idx
    return DocBlock(block_type=BlockType.BLOCKQUOTE, text=joined, italic=True), idx


def _try_parse_single_line_md(s: str, meta: DocumentMetadata, blocks: List[DocBlock], footnotes: List[FootnoteItem]) -> Optional[DocBlock]:
    if m_fn := re.match(r"^\[\^([^\]]+)\]:\s*(.+)$", s):
        fid, ftxt = m_fn.group(1).strip(), m_fn.group(2).strip()
        footnotes.append(FootnoteItem(footnote_id=fid, text=ftxt))
        return DocBlock(block_type=BlockType.FOOTNOTE, text=ftxt, footnote_id=fid)
    if m_h := re.match(r"^(#{1,4})\s+(.+)$", s):
        lvl, htxt = len(m_h.group(1)), m_h.group(2).strip()
        if lvl == 1 and not meta.title:
            meta.title = htxt
        return DocBlock(block_type=f"heading_{lvl}", text=htxt)
    if re.match(r"^(\*\s*\*\s*\*|---|___)$", s):
        return DocBlock(block_type=BlockType.DIVIDER, text="* * *")
    if m_img := re.match(r"^!\[([^\]]*)\]\(([^)]+)\)$", s):
        cap, ip = m_img.group(1).strip(), m_img.group(2).strip()
        return DocBlock(block_type=BlockType.MEDIA, media_asset=MediaAsset(asset_id=f"md_img_{len(blocks) + 1}", kind="figure", image_path=ip, caption=cap, alt_text=cap))
    if m_li := re.match(r"^[-*•]\s+(.+)$", s):
        runs = parse_inline_markdown(m_li.group(1).strip())
        return DocBlock(block_type=BlockType.LIST_ITEM, text="".join(r.text for r in runs), runs=runs)
    if m_ol := re.match(r"^(\d+[.)])\s+(.+)$", s):
        runs = parse_inline_markdown(f"{m_ol.group(1)} {m_ol.group(2).strip()}")
        return DocBlock(block_type=BlockType.NUMBERED_ITEM, text="".join(r.text for r in runs), runs=runs)
    return None


def _make_equation_block(raw_eq: str, latex_eq: str) -> DocBlock:
    return DocBlock(block_type=BlockType.EQUATION, text=latex_eq, formula_data=FormulaData(raw=raw_eq, latex=latex_eq, domain="chemistry" if r"\ce{" in latex_eq else "math"))


def _try_consume_multiline_md(lines: List[str], idx: int, blocks: List[DocBlock]) -> Optional[Tuple[DocBlock, int]]:
    s, n = lines[idx].strip(), len(lines)
    if s.startswith("```"):
        lang, code_lines, idx = s[3:].strip(), [], idx + 1
        while idx < n and not lines[idx].strip().startswith("```"):
            code_lines.append(lines[idx])
            idx += 1
        return DocBlock(block_type=BlockType.CODE, text="\n".join(code_lines), language=lang), min(n, idx + 1)
    if s.startswith("$$"):
        eq_body, next_idx = _consume_delimited(lines, idx, "$$", "$$")
        return _make_equation_block(f"$${eq_body}$$", eq_body), next_idx
    if s.startswith(r"\["):
        eq_body, next_idx = _consume_delimited(lines, idx, r"\[", r"\]")
        return _make_equation_block(rf"\[{eq_body}\]", eq_body), next_idx
    if "|" in s and idx + 1 < n and re.match(r"^\s*\|?[\s:\-]+\|[\s:\-|]*$", lines[idx + 1]):
        return _consume_table(lines, idx, len(blocks) + 1)
    return _consume_blockquote(lines, idx) if s.startswith(">") else None


@dataclass
class CanonicalDocument:
    """Standardized Canonical Document IR v2 for KAS Digitizer Studio."""

    schema_version: str = "kas.ir.v2"
    doc_id: str = field(default_factory=lambda: f"kasdoc_{uuid.uuid4().hex[:12]}")
    metadata: DocumentMetadata = field(default_factory=DocumentMetadata)
    blocks: List[DocBlock] = field(default_factory=list)
    footnotes: List[FootnoteItem] = field(default_factory=list)
    transcript_segments: List[TranscriptSegment] = field(default_factory=list)
    qa_report: Optional[QAReport] = None

    def plain_text(self) -> str:
        return "\n\n".join(t for b in self.blocks if (t := b.plain_text().strip()))

    def word_count(self) -> int:
        return len(re.findall(r"\w+", self.plain_text(), flags=re.UNICODE))

    def char_count(self) -> int:
        return len(self.plain_text())

    def toc_entries(self) -> List[Dict[str, Any]]:
        lvls = {BlockType.HEADING_1: 1, BlockType.HEADING_2: 2, BlockType.HEADING_3: 3, BlockType.HEADING_4: 4}
        return [
            {"index": i, "level": lvls[b.block_type], "title": t, "source_page": b.source_page_start, "printed_page": b.printed_page_start}
            for i, b in enumerate(self.blocks) if b.block_type in lvls and (t := b.plain_text().strip())
        ]

    def to_dict(self) -> Dict[str, Any]:
        return {"schema_version": self.schema_version, "doc_id": self.doc_id, "metadata": self.metadata.to_dict(), "blocks": [b.to_dict() for b in self.blocks], "footnotes": [f.to_dict() for f in self.footnotes], "transcript_segments": [s.to_dict() for s in self.transcript_segments], "qa_report": self.qa_report.to_dict() if self.qa_report else None}

    def to_json(self, indent: int = 2) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, indent=indent)

    def save(self, path: Path) -> Path:
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(self.to_json(indent=2), encoding="utf-8")
        return p

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "CanonicalDocument":
        meta_raw, mk = data.get("metadata") or {}, {f.name for f in DocumentMetadata.__dataclass_fields__.values()}
        return cls(schema_version=str(data.get("schema_version") or "kas.ir.v2"), doc_id=str(data.get("doc_id") or f"kasdoc_{uuid.uuid4().hex[:12]}"), metadata=DocumentMetadata(**{k: v for k, v in meta_raw.items() if k in mk}), blocks=[DocBlock.from_dict(b) for b in (data.get("blocks") or [])], footnotes=[FootnoteItem(**f) for f in (data.get("footnotes") or []) if isinstance(f, dict)], transcript_segments=[TranscriptSegment(**s) for s in (data.get("transcript_segments") or []) if isinstance(s, dict)], qa_report=QAReport(**data["qa_report"]) if isinstance(data.get("qa_report"), dict) else None)

    @classmethod
    def from_json(cls, raw_json: str) -> "CanonicalDocument":
        parsed = json.loads(raw_json)
        if isinstance(parsed, list):
            return cls.from_kas_legacy_blocks(parsed)
        return cls.from_textlayer_unit(parsed) if (isinstance(parsed, dict) and "schema_version" not in parsed and "blocks" in parsed) else cls.from_dict(parsed)

    @classmethod
    def load(cls, path: Path) -> "CanonicalDocument":
        return cls.from_json(Path(path).read_text(encoding="utf-8"))

    def to_kas_legacy_blocks(self) -> List[Dict[str, Any]]:
        allowed = {"heading_1", "heading_2", "heading_3", "paragraph", "list_item", "blockquote", "center_note", "divider", "footnote", "media", "table"}
        remap = {BlockType.HEADING_4: BlockType.HEADING_3, BlockType.NUMBERED_ITEM: BlockType.LIST_ITEM, BlockType.CALLOUT: BlockType.PARAGRAPH, BlockType.CODE: BlockType.PARAGRAPH, BlockType.EQUATION: BlockType.PARAGRAPH, BlockType.TRANSCRIPT_TURN: BlockType.PARAGRAPH, BlockType.SLIDE_BREAK: BlockType.DIVIDER, BlockType.PAGE_BREAK: BlockType.DIVIDER}
        out: List[Dict[str, Any]] = []
        for b in self.blocks:
            bt, m, t = remap.get(b.block_type, b.block_type), b.media_asset, b.table_data
            out.append({"block_type": bt if bt in allowed else BlockType.PARAGRAPH, "text": b.plain_text(), "source_page_start": b.source_page_start, "source_page_end": b.source_page_end, "printed_page_start": b.printed_page_start, "italic": b.italic, "bold": b.bold, "confidence_avg": b.confidence_avg, "media_asset": {"asset_id": m.asset_id, "kind": m.kind, "source_page": m.source_page, "image_path": m.image_path, "width_px": m.width_px, "height_px": m.height_px, "bbox": m.bbox, "caption": m.caption, "ocr_inside_text": m.ocr_inside_text} if m else None, "table_data": {"table_id": t.table_id, "source_page": t.source_page, "rows": t.rows, "caption": t.caption, "has_header": t.has_header} if t else None})
        return out

    @classmethod
    def from_kas_legacy_blocks(cls, legacy_blocks: List[Dict[str, Any]], *, title: str = "Tài liệu KAS", authors: Optional[List[str]] = None) -> "CanonicalDocument":
        return cls(metadata=DocumentMetadata(title=title, authors=list(authors or []), source_type="kas_legacy_blocks"), blocks=[DocBlock.from_dict(b) for b in legacy_blocks if isinstance(b, dict)])

    @classmethod
    def from_textlayer_unit(cls, payload: Dict[str, Any]) -> "CanonicalDocument":
        title = str(payload.get("title") or payload.get("unit_title") or "Tài liệu Textlayer")
        blocks: List[DocBlock] = []
        for raw in payload.get("blocks") or []:
            if not isinstance(raw, dict):
                continue
            bt = str(raw.get("type") or raw.get("block_type") or BlockType.PARAGRAPH).lower()
            if bt == "heading":
                bt = f"heading_{min(4, max(1, int(raw.get('level') or 1)))}"
            elif bt in {"h1", "h2", "h3", "h4"}:
                bt = f"heading_{bt[1]}"
            elif bt in {"quote", "image"}:
                bt = BlockType.BLOCKQUOTE if bt == "quote" else BlockType.MEDIA
            runs = [
                InlineRun(text=str(r.get("text") or ""), bold=bool(r.get("bold")), italic=bool(r.get("italic")), underline=bool(r.get("underline")), superscript=bool(r.get("sup", r.get("superscript"))), subscript=bool(r.get("sub", r.get("subscript"))), footnote_ref=str(r.get("fn_ref") or r.get("footnote_ref") or ""), latex=str(r.get("latex") or ""), math_kind=str(r.get("math_kind") or ""))
                for r in (raw.get("runs") or []) if isinstance(r, dict) and r.get("text")
            ]
            img_p = str(raw.get("image_path") or raw.get("path") or "")
            media_obj = MediaAsset(asset_id=str(raw.get("id") or f"tl_img_{len(blocks) + 1}"), kind=str(raw.get("kind") or "figure"), source_page=int(raw.get("page") or raw.get("source_page_start") or 1), image_path=img_p, caption=str(raw.get("caption") or "")) if (bt == BlockType.MEDIA or img_p) and img_p else None
            bt = BlockType.MEDIA if media_obj else bt
            tbl_obj = TableData(table_id=str(raw.get("id") or f"tl_tbl_{len(blocks) + 1}"), source_page=int(raw.get("page") or 1), rows=[[str(c) for c in row] for row in (raw.get("rows") or [])], caption=str(raw.get("caption") or "")) if bt == BlockType.TABLE and raw.get("rows") else None
            blocks.append(DocBlock(block_type=bt, text=str(raw.get("text") or "") or "".join(r.text for r in runs), runs=runs, source_page_start=int(raw.get("page") or raw.get("source_page_start") or 1), source_page_end=int(raw.get("page_end") or raw.get("source_page_end") or raw.get("page") or 1), printed_page_start=raw.get("book_page") or raw.get("printed_page_start"), media_asset=media_obj, table_data=tbl_obj))
        fn_raw = payload.get("footnotes")
        footnotes = [FootnoteItem(footnote_id=str(k), text=str(v)) for k, v in fn_raw.items()] if isinstance(fn_raw, dict) else []
        return cls(metadata=DocumentMetadata(title=title, source_type="kas_textlayer_ir"), blocks=blocks, footnotes=footnotes)

    @classmethod
    def from_markdown(cls, md_text: str, *, title: str = "", authors: Optional[List[str]] = None, source_path: str = "") -> "CanonicalDocument":
        lines = (md_text or "").replace("\r\n", "\n").split("\n")
        blocks: List[DocBlock] = []
        footnotes: List[FootnoteItem] = []
        meta = DocumentMetadata(title=title, authors=list(authors or []), source_path=source_path, source_type="markdown")
        idx, n = _parse_md_frontmatter(lines, meta), len(lines)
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
            s = lines[idx].strip()
            if not s:
                flush_para()
                idx += 1
            elif (multi := _try_consume_multiline_md(lines, idx, blocks)) is not None:
                flush_para()
                blocks.append(multi[0])
                idx = multi[1]
            elif (single := _try_parse_single_line_md(s, meta, blocks, footnotes)) is not None:
                flush_para()
                blocks.append(single)
                idx += 1
            else:
                para_buf.append(s)
                idx += 1
        flush_para()
        if not meta.title:
            meta.title = Path(source_path).stem if source_path else "Tài liệu KAS"
        return cls(metadata=meta, blocks=blocks, footnotes=footnotes)


_INLINE_TOKEN_RE = re.compile(
    r"(`[^`]+`|\\ce\{(?:[^{}]|\{[^{}]*\})*\}|\\\((?:[^\\]|\\(?!\)))+?\\\)"
    r"|(?<!\\)(?<!\$)\$(?!\$)(?!\s)(?:\\\$|[^$\n])+?(?<!\s)(?<!\\)\$(?!\$)(?!\d)"
    r"|\*\*[^*]+\*\*|__[^_]+__|\*[^*]+\*|_[^_]+_|\[\^[^\]]+\]|\[[^\]]+\]\([^)]+\))"
)


def _token_to_inline_run(tok: str) -> InlineRun:
    if tok.startswith("`") and tok.endswith("`"):
        return InlineRun(text=tok[1:-1], code=True)
    if tok.startswith(r"\ce{") and tok.endswith("}"):
        return InlineRun(text=tok, latex=tok, math_kind="chemistry")
    if (tok.startswith(r"\(") and tok.endswith(r"\)")) or (tok.startswith("$") and tok.endswith("$") and len(tok) >= 3):
        inner = (tok[2:-2] if tok.startswith(r"\(") else tok[1:-1]).strip()
        return InlineRun(text=tok, latex=inner, math_kind="chemistry" if r"\ce{" in inner else "inline_math")
    if (tok.startswith("**") and tok.endswith("**")) or (tok.startswith("__") and tok.endswith("__")):
        return InlineRun(text=tok[2:-2], bold=True)
    if (tok.startswith("*") and tok.endswith("*")) or (tok.startswith("_") and tok.endswith("_")):
        return InlineRun(text=tok[1:-1], italic=True)
    if tok.startswith("[^") and tok.endswith("]"):
        fid = tok[2:-1].strip()
        return InlineRun(text=f"[{fid}]", superscript=True, footnote_ref=fid)
    if tok.startswith("[") and "](" in tok and tok.endswith(")"):
        mid = tok.index("](")
        return InlineRun(text=tok[1:mid], underline=True, color="1155CC", hyperlink=tok[mid + 2 : -1])
    return InlineRun(text=tok)


def parse_inline_markdown(text: str) -> List[InlineRun]:
    if not text:
        return []
    runs: List[InlineRun] = []
    pos = 0
    for m in _INLINE_TOKEN_RE.finditer(text):
        if m.start() > pos:
            runs.append(InlineRun(text=text[pos : m.start()]))
        runs.append(_token_to_inline_run(m.group(0)))
        pos = m.end()
    if pos < len(text):
        runs.append(InlineRun(text=text[pos:]))
    return runs or [InlineRun(text=text)]


def format_timestamp(sec: float, *, srt: bool = False, vtt: bool = False) -> str:
    s_total = max(0.0, float(sec))
    whole, ms = int(s_total), int(round((s_total - int(s_total)) * 1000))
    if ms >= 1000:
        whole, ms = whole + 1, 0
    h, rem = divmod(whole, 3600)
    m, s = divmod(rem, 60)
    if srt or vtt:
        return f"{h:02d}:{m:02d}:{s:02d}{',' if srt else '.'}{ms:03d}"
    return f"{h:02d}:{m:02d}:{s:02d}" if h > 0 else f"{m:02d}:{s:02d}"


def infer_slide_breaks(blocks: List[DocBlock]) -> List[Tuple[str, List[DocBlock]]]:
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


IR_V22_VERSION = "2.2.0"
_PY_TO_V22_BLOCK_TYPE: Dict[str, str] = {
    BlockType.HEADING_1: "heading", BlockType.HEADING_2: "heading", BlockType.HEADING_3: "heading", BlockType.HEADING_4: "heading",
    BlockType.PARAGRAPH: "paragraph", BlockType.LIST_ITEM: "list_item", BlockType.NUMBERED_ITEM: "list_item",
    BlockType.BLOCKQUOTE: "paragraph", BlockType.CALLOUT: "paragraph", BlockType.CODE: "other", BlockType.TABLE: "table",
    BlockType.MEDIA: "figure", BlockType.EQUATION: "equation", BlockType.FOOTNOTE: "footnote", BlockType.TRANSCRIPT_TURN: "transcript",
}
_V22_TO_PY_BLOCK_TYPE: Dict[str, str] = {
    "title": BlockType.HEADING_1, "heading": BlockType.HEADING_2, "paragraph": BlockType.PARAGRAPH, "list": BlockType.LIST_ITEM,
    "list_item": BlockType.LIST_ITEM, "table": BlockType.TABLE, "figure": BlockType.MEDIA, "caption": BlockType.PARAGRAPH,
    "equation": BlockType.EQUATION, "footnote": BlockType.FOOTNOTE, "endnote": BlockType.FOOTNOTE, "transcript": BlockType.TRANSCRIPT_TURN,
}
_HEADING_BY_LVL = {1: BlockType.HEADING_1, 2: BlockType.HEADING_2, 3: BlockType.HEADING_3, 4: BlockType.HEADING_4}


def _map_source_media_type(source_type: str) -> str:
    st = (source_type or "").lower()
    if "pdf" in st:
        return "application/pdf"
    if st in {"image", "handwriting", "scan"}:
        return "image"
    return st if st in {"audio", "video"} else ("text" if st in {"markdown", "text", "txt"} else "other")


def canonical_document_to_ir_v22(doc: CanonicalDocument, *, asset_sha256: Optional[str] = None, size_bytes: Optional[int] = None, page_count: Optional[int] = None) -> Dict[str, Any]:
    """Convert Python `CanonicalDocument` into a schema-compliant Canonical IR v2.2.0 dict."""
    asset_id, lang, engine = "asset-1", doc.metadata.language or "vi", doc.metadata.pipeline_used or "kas_studio_python"
    source_asset: Dict[str, Any] = {"asset_id": asset_id, "media_type": _map_source_media_type(doc.metadata.source_type), "name": Path(doc.metadata.source_path).name if doc.metadata.source_path else f"{doc.doc_id}.bin", "language_hints": [lang], "script_hints": ["Latn"], **{k: v for k, v in (("sha256", asset_sha256), ("uri", doc.metadata.source_path or None), ("size_bytes", size_bytes), ("page_count", page_count)) if v is not None}}
    units_by_page: Dict[int, List[Dict[str, Any]]] = {}
    for idx, b in enumerate(doc.blocks):
        p_idx, norm, conf = max(0, (b.source_page_start or 1) - 1), b.plain_text(), float(b.confidence_avg)
        prob = max(0.0, min(1.0, conf / 100.0 if conf > 1.0 else conf))
        prov: Dict[str, Any] = {"asset_id": asset_id, "page_index": p_idx, "engine": engine, "unit_id": f"unit-p{p_idx + 1}", **({"printed_page_label": str(b.printed_page_start)} if b.printed_page_start is not None else {}), **({"start_ms": int(round(b.timestamp_start * 1000))} if b.timestamp_start is not None else {}), **({"end_ms": int(round(b.timestamp_end * 1000))} if b.timestamp_end is not None else {})}
        ir_blk: Dict[str, Any] = {"block_id": f"blk-{idx + 1}", "block_type": _PY_TO_V22_BLOCK_TYPE.get(b.block_type, "paragraph"), "reading_order": idx, "text_raw": str(b.metadata.get("text_raw", norm)), "text_normalized": norm, "language": b.language or lang, "provenance": prov, "review_status": "flagged" if b.needs_review else "unreviewed", "confidence": {"raw_score": conf, "score_scale": "0_100" if conf > 1.0 else "0_1", "calibrated_probability": round(prob, 6), "engine": engine}}
        if b.table_data is not None:
            ir_blk["structure"] = {"kind": "table", "table_id": b.table_data.table_id, "has_header": b.table_data.has_header, "rows": [list(r) for r in b.table_data.rows], "caption": b.table_data.caption}
        elif b.formula_data is not None:
            ir_blk["structure"] = {"kind": "formula", **b.formula_data.to_dict()}
        elif b.block_type in BlockType.HEADING_TYPES:
            ir_blk["structure"] = {"heading_level": int(b.block_type.split("_")[-1])}
        units_by_page.setdefault(p_idx, []).append(ir_blk)
    utype = "audio_segment" if doc.metadata.source_type == "audio" else "page"
    return {"ir_version": IR_V22_VERSION, "document_id": doc.doc_id, "created_at": doc.metadata.created_at, "metadata": {"title": doc.metadata.title, "authors": list(doc.metadata.authors), "language": lang, "publisher": doc.metadata.publisher or None, "source_type": doc.metadata.source_type, "pipeline_used": doc.metadata.pipeline_used}, "source_assets": [source_asset], "content": [{"unit_id": f"unit-p{p + 1}", "unit_type": utype, "page_index": p, "blocks": units_by_page.get(p, [])} for p in (sorted(units_by_page) or [0])], "review_events": [], "warnings": list(doc.qa_report.warnings) if doc.qa_report else [], "extensions": {"legacy_schema": doc.schema_version}, "language_profile": {"primary_language": lang, "languages_present": [lang], "scripts_present": ["Latn"], "script_status": "observed", "writing_direction": "horizontal_ltr", "conversion_applied": False}}


def ir_v22_to_canonical_document(payload: Dict[str, Any]) -> CanonicalDocument:
    """Convert a Canonical IR v2.2.0 dict back into a Python `CanonicalDocument`."""
    meta_raw, assets, lp = payload.get("metadata") or {}, payload.get("source_assets") or [], payload.get("language_profile") or {}
    fa = assets[0] if assets else {}
    metadata = DocumentMetadata(
        title=str(meta_raw.get("title") or "Tài liệu KAS"), authors=[str(a) for a in (meta_raw.get("authors") or [])],
        publisher=str(meta_raw.get("publisher") or ""), language=str(lp.get("primary_language") or meta_raw.get("language") or "vi"),
        source_path=str(fa.get("uri") or fa.get("name") or ""), source_type=str(meta_raw.get("source_type") or fa.get("media_type") or "unknown"),
        pipeline_used=str(meta_raw.get("pipeline_used") or "canonical_ir_v22"), created_at=str(payload.get("created_at") or ""),
    )
    blocks: List[DocBlock] = []
    for unit in payload.get("content") or []:
        up = int(unit.get("page_index") or 0) + 1
        for b in unit.get("blocks") or []:
            bt, st = _V22_TO_PY_BLOCK_TYPE.get(str(b.get("block_type") or "paragraph"), BlockType.PARAGRAPH), b.get("structure") or {}
            if b.get("block_type") == "heading" and isinstance(st, dict):
                bt = _HEADING_BY_LVL.get(int(st.get("heading_level") or 2), BlockType.HEADING_2)
            tbl = TableData(table_id=str(st.get("table_id") or b.get("block_id") or "tbl-1"), rows=[[str(c) for c in r] for r in (st.get("rows") or [])], source_page=up, caption=str(st.get("caption") or ""), has_header=bool(st.get("has_header", True))) if isinstance(st, dict) and st.get("kind") == "table" else None
            fd = _from_known_fields(FormulaData, st) if isinstance(st, dict) and st.get("kind") == "formula" else None
            prob, prov = (b.get("confidence") or {}).get("calibrated_probability"), b.get("provenance") or {}
            s_ms, e_ms, tn, tr = prov.get("start_ms"), prov.get("end_ms"), b.get("text_normalized"), b.get("text_raw")
            blocks.append(DocBlock(block_type=bt, text=str(tn if tn is not None else (tr or "")), source_page_start=up, source_page_end=up, language=str(b.get("language") or ""), timestamp_start=float(s_ms) / 1000.0 if isinstance(s_ms, (int, float)) else None, timestamp_end=float(e_ms) / 1000.0 if isinstance(e_ms, (int, float)) else None, table_data=tbl, formula_data=fd, confidence_avg=float(prob) * 100.0 if isinstance(prob, (int, float)) else 100.0, needs_review=str(b.get("review_status") or "") == "flagged", metadata={"block_id": b.get("block_id"), "text_raw": tr}))
    return CanonicalDocument(schema_version="kas.ir.v2", doc_id=str(payload.get("document_id") or "kasdoc_imported"), metadata=metadata, blocks=blocks)


def validate_ir_v22_dict(payload: Dict[str, Any]) -> Tuple[bool, List[str]]:
    """Dependency-free structural validator for Canonical IR v2.2.0 documents."""
    errors: List[str] = []
    if payload.get("ir_version") != IR_V22_VERSION:
        errors.append(f"ir_version must be '{IR_V22_VERSION}', got {payload.get('ir_version')!r}")
    errors.extend(f"missing required field: {req}" for req in ("document_id", "created_at", "source_assets", "content") if req not in payload)
    assets = payload.get("source_assets")
    if not isinstance(assets, list) or not assets:
        errors.append("source_assets must be a non-empty list")
    else:
        for i, a in enumerate(assets):
            errors.extend(f"source_assets[{i}] missing required '{k}'" for k in ("asset_id", "media_type", "name") if not isinstance(a, dict) or not a.get(k))
    content = payload.get("content")
    if not isinstance(content, list):
        errors.append("content must be a list")
    else:
        for ui, unit in enumerate(content):
            if not isinstance(unit, dict) or not unit.get("unit_id") or not isinstance(unit.get("blocks"), list):
                errors.append(f"content[{ui}] invalid contentUnit structure")
                continue
            for bi, blk in enumerate(unit["blocks"]):
                errors.extend(f"content[{ui}].blocks[{bi}] missing '{k}'" for k in ("block_id", "block_type", "reading_order", "provenance") if not isinstance(blk, dict) or k not in blk)
                prov = blk.get("provenance") if isinstance(blk, dict) else None
                if not isinstance(prov, dict) or not prov.get("asset_id"):
                    errors.append(f"content[{ui}].blocks[{bi}].provenance missing 'asset_id'")
    return (not errors, errors)

"""Canonical Document IR v2 Dataclass Primitives (`_ir_types.py`, L3)."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from typing import Any, Dict, List, Optional, Type, TypeVar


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

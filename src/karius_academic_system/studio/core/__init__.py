"""Tầng lõi của KAS Digitizer Studio: Canonical Document IR, Engine Registry & Text Normalizer."""

from __future__ import annotations

from karius_academic_system.studio.core.engines import detect_all_engines, find_cli_tool, find_unicode_ttf_font
from karius_academic_system.studio.core.ir import (
    BlockType,
    CanonicalDocument,
    DocBlock,
    DocumentMetadata,
    FootnoteItem,
    InlineRun,
    MediaAsset,
    QAReport,
    SlideHint,
    TableData,
    TranscriptSegment,
)
from karius_academic_system.studio.core.normalizer import (
    NormalizationReport,
    PersonalLexicon,
    get_default_lexicon_path,
    normalize_document,
    normalize_text,
    normalize_v6_filename,
    strip_accents,
)

__all__ = [
    "BlockType",
    "CanonicalDocument",
    "DocBlock",
    "DocumentMetadata",
    "FootnoteItem",
    "InlineRun",
    "MediaAsset",
    "NormalizationReport",
    "PersonalLexicon",
    "QAReport",
    "SlideHint",
    "TableData",
    "TranscriptSegment",
    "detect_all_engines",
    "find_cli_tool",
    "find_unicode_ttf_font",
    "get_default_lexicon_path",
    "normalize_document",
    "normalize_text",
    "normalize_v6_filename",
    "strip_accents",
]

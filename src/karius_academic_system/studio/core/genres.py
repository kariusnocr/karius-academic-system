"""Universal 8 Academic Content Genre Profiles & Classifier (`studio/core/genres.py`, L3)."""

from __future__ import annotations

import re
from dataclasses import dataclass
from types import MappingProxyType
from typing import Dict, Literal, Mapping, Optional, Pattern

from karius_academic_system.studio.core.ir import BlockType, CanonicalDocument

ContentGenre = Literal[
    "stem_paper_thesis",
    "humanities_monograph",
    "textbook_courseware",
    "legal_administrative",
    "literary_archival_poetry",
    "tabular_dataset_report",
    "code_notebook_spec",
    "multimedia_transcript_dossier",
]


@dataclass(frozen=True)
class ContentGenreProfile:
    """Immutable processing profile governing normalization, translation, export, and QA."""

    genre: ContentGenre
    preserve_hard_linebreaks: bool = False
    archival_diplomatic: bool = False
    protect_formulas_strict: bool = True
    protect_code_blocks_strict: bool = True
    bind_footnotes_strict: bool = True
    preserve_legal_hierarchy: bool = False
    default_docx_preset: str = "academic_vn"
    default_latex_template: str = "article_vn"
    anonymize_pii_default: bool = False


CONTENT_GENRE_PROFILES: Mapping[ContentGenre, ContentGenreProfile] = MappingProxyType({
    "stem_paper_thesis": ContentGenreProfile("stem_paper_thesis", default_docx_preset="academic_vn", default_latex_template="ieee_vn"),
    "humanities_monograph": ContentGenreProfile("humanities_monograph", archival_diplomatic=True, default_docx_preset="academic_vn", default_latex_template="thesis_vn"),
    "textbook_courseware": ContentGenreProfile("textbook_courseware", default_docx_preset="academic_vn", default_latex_template="report_vn"),
    "legal_administrative": ContentGenreProfile("legal_administrative", preserve_hard_linebreaks=True, preserve_legal_hierarchy=True, default_docx_preset="legal_vn", default_latex_template="report_vn"),
    "literary_archival_poetry": ContentGenreProfile("literary_archival_poetry", preserve_hard_linebreaks=True, archival_diplomatic=True, protect_formulas_strict=False, default_docx_preset="academic_vn", default_latex_template="article_vn"),
    "tabular_dataset_report": ContentGenreProfile("tabular_dataset_report", bind_footnotes_strict=False, default_docx_preset="academic_vn", default_latex_template="report_vn"),
    "code_notebook_spec": ContentGenreProfile("code_notebook_spec", preserve_hard_linebreaks=True, bind_footnotes_strict=False, default_docx_preset="academic_vn", default_latex_template="article_vn"),
    "multimedia_transcript_dossier": ContentGenreProfile("multimedia_transcript_dossier", bind_footnotes_strict=False, default_docx_preset="academic_vn", default_latex_template="report_vn", anonymize_pii_default=True),
})

_DIRECT_KIND_GENRE: Mapping[str, ContentGenre] = MappingProxyType({
    "audio": "multimedia_transcript_dossier", "audio_transcript": "multimedia_transcript_dossier",
    "video": "multimedia_transcript_dossier", "subtitle": "multimedia_transcript_dossier",
    "web_feed": "multimedia_transcript_dossier", "zip_archive": "multimedia_transcript_dossier",
    "xlsx": "tabular_dataset_report", "ods": "tabular_dataset_report", "xls": "tabular_dataset_report",
    "csv": "tabular_dataset_report", "tsv": "tabular_dataset_report", "tabular": "tabular_dataset_report",
    "ipynb": "code_notebook_spec", "code": "code_notebook_spec", "json": "code_notebook_spec",
    "xml": "code_notebook_spec", "structured_text": "code_notebook_spec",
    "pptx": "textbook_courseware", "odp": "textbook_courseware", "ppt": "textbook_courseware", "slides": "textbook_courseware",
    "eml": "literary_archival_poetry", "handwriting": "literary_archival_poetry",
})

_LEGAL_RE: Pattern[str] = re.compile(
    r"(?:\bNghị\s+định\b|\bThông\s+tư\b|\bLuật\s+số\b|\bQuyết\s+định\b|\bĐiều\s+\d+\.?|"
    r"\bKhoản\s+\d+|\bChương\s+[IVX\d]+\b|NĐ-CP|QH\d+|CỘNG\s+HÒA\s+XÃ\s+HỘI|"
    r"\bArticle\s+\d+\b|\bDecree\b|\bStatute\b|\bWhereas\b)",
    re.IGNORECASE,
)
_STEM_RE: Pattern[str] = re.compile(
    r"(?:\bAbstract\b|\bTheorem\b|\bProof\b|\bLemma\b|\bCorollary\b|\bEquation\b|"
    r"\bĐịnh\s+lý\b|\bChứng\s+minh\b|\bPhương\s+trình\b|\\frac|\\sum|\\int|\\ce\{|"
    r"\\begin\{(?:equation|align)\}|\bdoi:\s*10\.|\barXiv:\s*\d)",
    re.IGNORECASE,
)
_TEXTBOOK_RE: Pattern[str] = re.compile(
    r"(?:\bĐịnh\s+nghĩa\b|\bVí\s+dụ\b|\bBài\s+tập\b|\bĐề\s+cương\b|\bGiáo\s+trình\b|"
    r"\bDefinition\b|\bExample\b|\bExercise\b|\bSyllabus\b|\bLearning\s+Objectives\b)",
    re.IGNORECASE,
)
_LITERARY_RE: Pattern[str] = re.compile(
    r"(?:\bBài\s+thơ\b|\bKhổ\s+thơ\b|\bKịch\s+bản\b|\bBản\s+thảo\b|\bHồi\s+[IVX\d]+\b|"
    r"\bPoem\b|\bStanza\b|\bSonnet\b|\bManuscript\b|\bAct\s+[IVX\d]+\b|\bScene\s+\d+\b)",
    re.IGNORECASE,
)
_HUMANITIES_RE: Pattern[str] = re.compile(
    r"(?:\bChuyên\s+khảo\b|\bLịch\s+sử\b|\bTriết\s+học\b|\bNhân\s+học\b|\bHán[\s-]Việt\b|"
    r"\bHán\s+Nôm\b|\bSử\s+ký\b|\bMonograph\b|\bHistoriography\b|\bPhilology\b|\bHermeneutics\b)",
    re.IGNORECASE,
)
_CODE_SPEC_RE: Pattern[str] = re.compile(
    r"(?:\bOpenAPI\b|\bHTTP/1\.1\b|\bRFC\s+\d{3,4}\b|\bEndpoint\b|\bdef\s+\w+\(|\bclass\s+\w+\()",
    re.IGNORECASE,
)


def _block_stats(doc: CanonicalDocument) -> Dict[str, int]:
    stats = {
        "total": len(doc.blocks), "tables": 0, "codes": 0, "equations": 0, "inline_math": 0,
        "callouts": 0, "footnotes": len(doc.footnotes), "blockquotes": 0, "transcripts": len(doc.transcript_segments),
        "slide_hints": 0, "needs_review": 0, "short_lines": 0, "paras": 0,
    }
    for b in doc.blocks:
        bt = b.block_type
        stats["tables"] += int(bt == BlockType.TABLE)
        stats["codes"] += int(bt == BlockType.CODE)
        stats["equations"] += int(bt == BlockType.EQUATION)
        stats["inline_math"] += int(any(bool(r.latex) for r in b.runs))
        stats["callouts"] += int(bt == BlockType.CALLOUT)
        stats["footnotes"] += int(bt == BlockType.FOOTNOTE)
        stats["blockquotes"] += int(bt == BlockType.BLOCKQUOTE)
        stats["transcripts"] += int(bt == BlockType.TRANSCRIPT_TURN)
        stats["slide_hints"] += int(b.slide_hint is not None)
        stats["needs_review"] += int(bool(b.needs_review))
        if bt == BlockType.PARAGRAPH:
            stats["paras"] += 1
            lines = [ln.strip() for ln in b.plain_text().splitlines() if ln.strip()]
            stats["short_lines"] += int(len(lines) >= 3 and sum(len(ln) for ln in lines) / len(lines) <= 52)
    return stats


def classify_content_genre(doc: CanonicalDocument, *, source_kind: str = "") -> ContentGenre:
    """Classify a `CanonicalDocument` into one of the 8 canonical academic content genres."""
    kind = (source_kind or doc.metadata.source_type or "").strip().lower()
    if kind in _DIRECT_KIND_GENRE:
        return _DIRECT_KIND_GENRE[kind]

    st = _block_stats(doc)
    if st["transcripts"] > 0:
        return "multimedia_transcript_dossier"
    total = max(1, st["total"])
    text = f"{doc.metadata.title}\n{doc.plain_text()}"

    if len(_LEGAL_RE.findall(text)) >= 2:
        return "legal_administrative"
    if st["tables"] / total >= 0.5 or (st["tables"] >= 2 and st["tables"] >= total * 0.4):
        return "tabular_dataset_report"
    if st["codes"] / total >= 0.4 or (st["codes"] >= 2 and st["codes"] > st["equations"]) or len(_CODE_SPEC_RE.findall(text)) >= 2:
        return "code_notebook_spec"
    if kind in {"latex", "tex", "bibtex", "bib"} or st["equations"] >= 1 or st["inline_math"] >= 2 or len(_STEM_RE.findall(text)) >= 2:
        return "stem_paper_thesis"
    if st["slide_hints"] >= 1 or st["callouts"] >= 2 or len(_TEXTBOOK_RE.findall(text)) >= 2:
        return "textbook_courseware"
    short_para_poem = st["paras"] >= 4 and all(len(b.plain_text().strip()) <= 52 for b in doc.blocks if b.block_type == BlockType.PARAGRAPH)
    if st["short_lines"] >= 1 or short_para_poem or (st["needs_review"] / total >= 0.3) or len(_LITERARY_RE.findall(text)) >= 1:
        return "literary_archival_poetry"
    if st["footnotes"] >= 2 or st["blockquotes"] >= 2 or len(_HUMANITIES_RE.findall(text)) >= 1:
        return "humanities_monograph"
    return "stem_paper_thesis"


def resolve_content_genre_profile(
    genre: str = "auto", doc: Optional[CanonicalDocument] = None, source_kind: str = ""
) -> ContentGenreProfile:
    """Resolve an explicit content genre or auto-classify a document into its `ContentGenreProfile`."""
    raw = str(genre or "auto").strip().lower()
    if raw in CONTENT_GENRE_PROFILES:
        return CONTENT_GENRE_PROFILES[raw]  # type: ignore[index]
    if raw in {"", "auto"}:
        if doc is not None:
            return CONTENT_GENRE_PROFILES[classify_content_genre(doc, source_kind=source_kind)]
        sk = source_kind.strip().lower()
        return CONTENT_GENRE_PROFILES[_DIRECT_KIND_GENRE[sk]] if sk in _DIRECT_KIND_GENRE else CONTENT_GENRE_PROFILES["stem_paper_thesis"]
    raise ValueError(f"Unsupported content genre '{genre}'. Valid genres: {', '.join(CONTENT_GENRE_PROFILES)}")


__all__ = [
    "CONTENT_GENRE_PROFILES",
    "ContentGenre",
    "ContentGenreProfile",
    "classify_content_genre",
    "resolve_content_genre_profile",
]

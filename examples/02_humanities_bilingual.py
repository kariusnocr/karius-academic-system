#!/usr/bin/env python3
"""Cookbook 02: Humanities Monograph Genre, AcademicGlossary Locking & Bilingual IR Translation."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Mapping

from karius_academic_system.studio.builders.markup_builder import build_markdown
from karius_academic_system.studio.core.genres import resolve_content_genre_profile
from karius_academic_system.studio.core.ir import (
    BlockType,
    CanonicalDocument,
    DocBlock,
    DocumentMetadata,
    FootnoteItem,
)
from karius_academic_system.studio.core.translator import AcademicGlossary, translate_document


class _OfflineDemoTranslator:
    """Deterministic offline translator backend for cookbook demonstration (0 network calls)."""

    name = "offline_demo"

    def translate_text(
        self,
        text: str,
        *,
        source_lang: str,
        target_lang: str,
        glossary_hints: Mapping[str, str] | None = None,
    ) -> str:
        _ = (source_lang, target_lang)
        translated = (
            text.replace("Historiography examines primary archival sources", "Sử học nghiên cứu các nguồn tư liệu lưu trữ gốc")
            .replace("with strict philology", "với phương pháp ngữ văn học chặt chẽ")
        )
        for src, dst in (glossary_hints or {}).items():
            translated = translated.replace(src, dst)
        return translated


def main() -> int:
    doc = CanonicalDocument(
        metadata=DocumentMetadata(
            title="Monograph on Archival Historiography",
            authors=["Tran Thi B"],
            language="en",
            source_type="markdown",
        ),
        blocks=[
            DocBlock(block_type=BlockType.HEADING_1, text="Chapter 1. Historiography and Philology"),
            DocBlock(
                block_type=BlockType.PARAGRAPH,
                text="Historiography examines primary archival sources with strict philology[^fn1].",
            ),
            DocBlock(
                block_type=BlockType.BLOCKQUOTE,
                text="Archival preservation requires faithful transmission of manuscripts[^fn2].",
            ),
        ],
        footnotes=[
            FootnoteItem(footnote_id="fn1", text="Imperial Archive Catalog, Vol. IV."),
            FootnoteItem(footnote_id="fn2", text="See Han-Nom diplomatic transcription standards."),
        ],
    )
    profile = resolve_content_genre_profile("auto", doc=doc)
    glossary = AcademicGlossary(
        source_lang="en",
        target_lang="vi",
        domain="humanities",
        terms={"Historiography": "Sử học", "philology": "ngữ văn học"},
    )
    bilingual_doc, qa = translate_document(
        doc,
        source_lang="en",
        target_lang="vi",
        backend=_OfflineDemoTranslator(),
        mode="bilingual_side_by_side",
        glossary=glossary,
    )

    with tempfile.TemporaryDirectory(prefix="kas_ex02_") as tmp:
        out_md = Path(tmp) / "humanities_bilingual.md"
        build_markdown(bilingual_doc, out_md)
        md_bytes = out_md.stat().st_size

    summary = {
        "example": "02_humanities_bilingual",
        "genre": profile.genre,
        "bind_footnotes_strict": profile.bind_footnotes_strict,
        "translation_qa_passed": qa.passed,
        "glossary_compliance": qa.glossary_compliance_rate,
        "output_md_bytes": md_bytes,
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if qa.passed else 1


if __name__ == "__main__":
    raise SystemExit(main())

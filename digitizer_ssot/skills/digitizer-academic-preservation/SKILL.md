---
name: digitizer-academic-preservation
version: 2.2.0
description: Academic structure preservation for KAS Digitizer Studio. Invoke as a focused specialist during multimodal academic digitization.
---


# Academic Preservation

## Purpose
Preserve scholarly structure and source traceability during digitization and export.

## Preserve where present
- Title page, author/editor, edition, publisher, publication year, ISBN/DOI.
- Table of contents, chapter/section hierarchy and printed page labels.
- In-text citations, quotations and citation markers.
- Footnotes/endnotes and their anchors.
- Bibliography/reference entries and ordering.
- Tables, captions, figures, equations and numbering.
- Appendices, indexes, glossaries and marginal annotations.
- Original language, spelling variants and transliteration.

## Citation fidelity
- Do not infer missing author, year, page or DOI.
- Keep citation text exactly as extracted unless an approved correction is recorded.
- Preserve a locator back to the source page and, where possible, bounding box.
- Distinguish citation extraction from bibliographic metadata enrichment.
- Any external metadata enrichment must be marked as externally sourced and must not overwrite source transcription.

## Tables and equations
- Preserve cell relationships, row/column spans and reading order where possible.
- If reconstruction is uncertain, attach the original image/crop and mark the structure as unverified.
- Never fabricate equation symbols or table values to make a layout look complete.

## Chinese-language academic texts
- Preserve Simplified/Traditional script as printed, including mixed-script passages.
- Preserve Chinese author names, courtesy names, pen names, original titles and bibliography order.
- Distinguish modern Chinese, Classical Chinese, quotations and editorial punctuation.
- Keep pinyin, Wade–Giles, Zhuyin, translations and glosses in separate layers.
- Preserve vertical layout, variant characters, page locators, footnotes and citation anchors.
- Do not infer missing metadata or modernize historical terminology.

## Historical and philosophical texts
- Preserve archaic spelling, Sino-Vietnamese terms, transliterations and variant names.
- Do not modernize terminology or silently normalize quotations.
- Keep editorial notes distinct from source content.

## Export
- Ensure footnotes remain anchored, headings are hierarchical and bibliography entries are not merged into body text.
- If a target format cannot represent a feature faithfully, disclose the loss and retain the canonical IR/source image.

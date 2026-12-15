---
name: intelligence-document-understanding
description: Interpret document hierarchy, semantic units, structure and cross-references without losing source layout.
---
# Document Understanding
1. Preserve physical structure (pages, columns, boxes, slides) separately from logical structure (chapters, sections, arguments, appendices).
2. Segment into semantic units: title, abstract, heading, paragraph, quotation, list, table, figure, caption, footnote, reference, equation, code block and metadata.
3. Build parent-child hierarchy and reading order with source locators.
4. Detect repeated headers/footers, running titles and page artifacts without deleting raw text.
5. Identify cross-references ("see Table 2", "Chapter IV", "Figure 3") and resolve only when target evidence exists.
6. Distinguish authorial text from editorial notes, annotations, OCR overlays and marginalia.
7. Do not infer argument structure from headings alone; inspect content and preserve ambiguity.
8. Store segmentation confidence and review status where supported.

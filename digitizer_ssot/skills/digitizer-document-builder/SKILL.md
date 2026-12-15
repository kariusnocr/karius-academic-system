---
name: digitizer-document-builder
version: 2.2.0
description: Document builders for KAS Digitizer Studio. Invoke as a focused specialist during multimodal academic digitization.
---


# Document Builder

## Purpose
Build requested outputs from validated Portable IR without re-running extraction.

## Supported targets described by v1
DOCX, PDF, PPTX, EPUB, LaTeX (`.tex`/`.bib`), Markdown, HTML, SRT/VTT and Second Brain package.

## Pre-build checks
- Validate IR schema and quality release status.
- Confirm requested formats and output directory.
- Check required builder dependencies and fonts.
- Confirm treatment of unresolved review items.
- Confirm whether layout fidelity or editable/reflowable output is prioritized.

## Build rules
- Use deterministic options where possible.
- Preserve heading hierarchy, tables, figures, captions, footnotes and citations.
- Embed or reference media safely; avoid broken external paths.
- Keep source page locators in metadata or notes when target format supports it.
- Do not silently omit unsupported structures; emit a build warning.
- Do not overwrite existing output without explicit authorization.

## Post-build validation
- Confirm file exists and is non-empty.
- Reopen/parse output using an appropriate validator.
- Check page/slide/chapter counts and Unicode rendering.
- Check links, footnote anchors, images, tables and bibliography.
- Record builder version, options, IR hash and validation status.

## Report
Report each artifact independently as passed, warning, failed or unverified.

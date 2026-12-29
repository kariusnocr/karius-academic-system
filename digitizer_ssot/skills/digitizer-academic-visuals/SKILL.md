---
name: digitizer-academic-visuals
description: Generate publication-grade APA 7th academic tables, Mermaid and pure-Python SVG vector diagrams, and zero-dependency Unicode/SVG quantitative charts with source provenance.
---
# Academic Visuals: APA 7th Tables, Vector Diagrams & Charts (Canonical IR 1.0.0)

## 1. Mission & Zero-Dependency Standard
Produce publication-ready academic tables, structured diagrams, and quantitative charts directly from Canonical IR `1.0.0` data using **100% pure-Python standard library** generators (no mandatory browser headless engines, Graphviz binaries, or AGPL plotting stacks).

## 2. APA 7th Edition Academic Tables
1. Follow APA 7th publication formatting:
   - Explicit table number (`Table N`) and italicized descriptive title above the table.
   - **Horizontal rules only** (top border, header bottom border, table bottom border; zero vertical column borders).
   - Automatic alignment: text columns left-aligned, numeric/percentage/p-value columns right- or decimal-aligned.
   - Structured notes below the table (`Note.` general, specific, and probability notes).
2. Support deterministic multi-format emission: clean Markdown (GFM), semantic HTML5 with CSS classes, and Word OOXML `.docx` tables (Times New Roman 10-11pt).
3. Never round, alter, or fabricate source numbers; keep `block_id` / provenance links to source data.

## 3. Mermaid & Pure-Python SVG Vector Diagrams
1. Support core scholarly diagram families:
   - Flowcharts / process pipelines (`flowchart TD` / `flowchart LR`)
   - Architecture & layered system diagrams (DAGs, component maps)
   - Sequence / protocol interaction diagrams
   - Concept maps & knowledge-graph neighborhood subgraphs
2. Emit **valid Mermaid source** (quoting labels with parentheses/brackets, avoiding raw HTML tags) AND **standalone pure-Python SVG vector graphics** with crisp typography, balanced padding, directional arrowheads, and WCAG-friendly contrast.
3. Validate SVG XML well-formedness (`xml.etree.ElementTree.fromstring`) and escape all node labels safely (`xml.sax.saxutils.escape`).

## 4. Pure-Python Unicode & SVG Charts
1. Generate quantitative summary charts directly from tabular or benchmark series:
   - Horizontal and vertical bar charts (Unicode block-element bars for terminal/Markdown + scalable SVG for HTML/PDF/DOCX)
   - Sparklines and trend indicators for longitudinal metrics
   - Comparison matrices and distribution summaries
2. Include exact numeric labels, units, axis scales, and legends so every chart remains self-explanatory in monochrome print and screen readers.

## 5. Verification & Provenance
1. Check every visual artifact for: non-empty data series, matching row/column lengths, escaped XML/HTML entities, intact scientific/SI units (NFC-safe), and explicit source caption/citation.
2. Embed generated visuals in Canonical IR `1.0.0` as `table` or `media` blocks with `alt_text`, `caption`, and provenance metadata.

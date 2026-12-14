---
name: source-office-files
description: Extract and preserve word-processing, spreadsheet, presentation and office-suite files.
---
# Office File Sources
## Word-processing
Preserve heading hierarchy, paragraphs, styles, tables, footnotes/endnotes, comments, tracked changes, hyperlinks, headers/footers and section breaks where supported. Do not silently accept tracked changes.

## Spreadsheets
Inventory workbook sheets, hidden sheets, named ranges, formulas, cached values, merged cells, filters, validations, comments, charts and external links. Keep formula text distinct from calculated value. Do not recalculate or update external links without authorization.

## Presentations
Preserve slide order, titles, text boxes, speaker notes, comments, tables, charts, images, alt text and master/layout context. Keep slide number as a stable locator.

## General
Inspect macros and embedded objects as untrusted; never execute them. Record unsupported features. Do not flatten a rich document into plain text if structure matters. Validate exports in a separate open/read pass.

---
name: digitizer-tables-formulas
description: Extract complex tables, forms, equations and scientific notation while preserving structure and units.
---
# Tables, Forms and Equations

## Tables
1. Detect table bounds, orientation, header rows/columns, merged cells, footnotes and continuation across pages.
2. Preserve cell coordinates and reading order. Keep empty cells distinct from missing/unreadable cells.
3. Record row/column spans, nested headers, units, decimal conventions and repeated headers.
4. Preserve raw cell text separately from normalized values. Never infer a missing value from neighboring rows.
5. For multi-page tables, record continuation links and repeated-header status.
6. Validate row/column counts, header associations, totals only when calculation is explicitly requested, and units.

## Forms
Preserve field label, field value, checkbox state, handwritten/printed distinction, confidence and source locator. An unchecked box is not equivalent to an unreadable box.

## Equations
1. Retain a source crop for every complex equation when possible.
2. Extract LaTeX/MathML only when the symbols and grouping are supported by visual evidence.
3. Preserve superscripts, subscripts, fractions, roots, matrices, Greek letters, operators and equation numbering.
4. Do not simplify, solve, rearrange or correct an equation unless separately requested.
5. Flag visually ambiguous symbols and request review.

## Validation
Check table geometry against text representation, units, sign/decimal placement, equation symbol coverage, numbering and source-image alignment. A visually plausible output is not proof of correct extraction.

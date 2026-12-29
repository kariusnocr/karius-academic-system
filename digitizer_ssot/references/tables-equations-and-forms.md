# Tables, Equations and Forms

## Structural fidelity
A table is a grid with semantic relationships, not merely text separated by tabs. Preserve row/column coordinates, merged cells, headers, units, footnotes, empty cells and continuation across pages.

## Numerical integrity
Check decimal separators, thousands separators, negative signs, percentages, currencies, dates, scientific notation and units. Do not silently convert locale conventions.

## Equations
Retain image evidence. Preserve grouping, operators, superscripts/subscripts, matrices, numbering and alignment. Treat LaTeX as a representation that needs validation, not as ground truth.

## Forms
Separate field labels from values. Record checked, unchecked, partially marked and unreadable states distinctly. Preserve handwriting vs printed text.

## Minimum QA
Compare extracted structure to rendered source; inspect high-risk values; verify table dimensions and equation numbering; keep uncertainty linked to exact source regions.

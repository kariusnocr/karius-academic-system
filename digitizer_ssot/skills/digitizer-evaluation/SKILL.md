---
name: digitizer-evaluation
description: Evaluate digitization quality using documented ground truth, sampling, error taxonomy and regression tests.
---
# Evaluation and Benchmarking

## Evaluation principles
- Separate observed quality from engine confidence.
- Do not claim accuracy without ground truth and a reproducible comparison method.
- Report sample size, selection method, language/script, document type, page conditions and evaluation date.
- Keep benchmark data representative and permissioned.

## Metrics
Choose only metrics appropriate to the task:
- Character Error Rate (CER) and Word Error Rate (WER) for transcription, with tokenization rules stated.
- Field exact-match and normalized match for forms.
- Cell-level accuracy and structural alignment for tables.
- Equation symbol/structure review for mathematical content; avoid a single simplistic accuracy score.
- Page/region coverage and reading-order correctness for layout.
- Citation-field completeness and locator correctness for academic documents.
- Redaction verification coverage for privacy workflows.

## Method
1. Establish human-verified reference text/structure.
2. Define normalization before scoring (Unicode normalization, whitespace, punctuation, case, tokenization).
3. Sample by page type and difficulty, not only clean pages.
4. Compute metrics with the denominator and exclusions documented.
5. Inspect error categories: omission, insertion, substitution, segmentation, ordering, layout, diacritics, numerals, tables, equations and metadata.
6. Compare systems only on the same inputs, references and normalization rules.
7. Preserve benchmark version and raw results for regression testing.

## Reporting
Use ranges or per-document distributions when a single average hides difficult cases. State limitations and confidence intervals only when statistically justified. Never extrapolate a small convenience sample to an entire collection without qualification.

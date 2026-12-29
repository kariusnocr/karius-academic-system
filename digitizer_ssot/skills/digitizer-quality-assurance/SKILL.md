---
name: digitizer-quality-assurance
version: 2.2.0
description: Quality assurance and review for KAS Digitizer Studio. Invoke as a focused specialist during multimodal academic digitization.
---


# Document QA

## Purpose
Evaluate extraction quality, create review queues and apply approved corrections.

## Quality dimensions
- Coverage: expected pages/segments represented.
- Structural fidelity: reading order, headings, columns, tables, figures and equations.
- Text fidelity: character/word error measures when ground truth exists.
- Linguistic integrity: Unicode NFC, broken diacritics, suspicious token patterns.
- Provenance: every extracted block traceable to source.
- Academic fidelity: citations, footnotes, bibliography and page locators retained.
- Export integrity: output opens and retains required structure.

## Confidence semantics
Keep separate:
- `raw_score`: engine-provided score.
- `score_scale`: documented scale/range.
- `engine`: engine and version.
- `calibrated_probability`: only when calibration is empirically validated for the relevant language/domain.
- `review_status`: unreviewed, flagged, approved, corrected or rejected.

Never invent a confidence score. Missing confidence is `null`, not 1.0.

## Review queue
For each item show:
- Stable item ID and source locator.
- Source crop/page reference if available.
- Raw extraction.
- Proposed correction (optional).
- Reason for flag.
- Engine and confidence metadata.
- Impact level: low, medium or high.
- Decision: accept, edit, reject suggestion, defer.

High-impact items include names, dates, amounts, quotations, legal clauses, formulas, citations and negation. Require human review when uncertain.

## Chinese/CJK-specific QA
- Check CJK glyph coverage, missing glyph boxes, replacement characters and mojibake.
- Avoid blanket NFKC normalization; preserve variant/historical characters.
- Check Chinese punctuation and full-width/half-width forms without global replacement.
- Validate segmentation separately from source transcription.
- Verify vertical reading order against page images.
- Keep pinyin/romanization aligned to exact source spans and mark generated readings as derived.
- Treat script conversion and context-sensitive terms as reviewable transformations.

## Applying corrections
- Do not apply a correction until the user or authorized reviewer approves it.
- Preserve raw text and append a correction event.
- Do not turn a local correction into a global lexicon rule without separate approval.
- Re-run validation after changes.

## Release decision
Return `pass`, `pass_with_warnings`, `needs_review` or `fail`. Never collapse warnings into a pass.

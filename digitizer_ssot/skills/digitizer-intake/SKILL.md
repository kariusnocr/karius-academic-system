---
name: digitizer-intake
version: 2.2.0
description: Intake and media profiling for KAS Digitizer Studio. Invoke as a focused specialist during multimodal academic digitization.
---


# Document Intake

## Purpose
Inventory source assets, identify modality and quality risks, and select the least destructive extraction route.

## Procedure
1. Confirm exact source assets; do not infer hidden files from a folder name.
2. Record file name, media type, byte size, page/frame count or duration, encryption and source hash when supported.
3. For PDFs, test whether a text layer exists and whether it is usable. Prefer embedded text extraction when reliable; use OCR for image-only or defective regions.
4. Profile representative pages/frames. Inspect skew, blur, contrast, resolution, columns, tables, formulas, handwriting, mixed languages and duplicates.
5. Detect language as a hint, not a substitute for source verification.
6. Recommend OCR/HTR/ASR or a hybrid route with reasons and known limitations.
7. For long jobs, estimate resource needs and recommend checkpointed units.

## Output
Return an intake manifest with `asset_id`, source locator, media type, dimensions/duration, page count, hash (if available), language hints, detected risks, chosen route and confidence in the route.

## Guardrails
- Never modify source assets.
- Do not discard duplicate-looking pages automatically; mark suspected duplicates for review.
- Do not claim a scan is readable without inspecting representative content.
- Do not send content to external services without authorization.

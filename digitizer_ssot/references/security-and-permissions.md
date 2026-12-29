# Security and Permission Standard

## Data classification
Treat personal, legal, medical, financial, unpublished research and institutional documents as potentially sensitive unless clearly public.

## Processing location
Before external OCR/VLM/ASR:
- Identify whether processing is local or remote.
- Name the external service/provider if known.
- Disclose relevant transfer and retention implications when available.
- Obtain user authorization when content leaves the local environment.

## Least privilege
Use separate capabilities for:
- source-read
- temp-write
- canonical-write
- review-apply
- lexicon-write
- output-write
- external-publish

Do not infer these capabilities from a broad access label.

## Safe file handling
- Treat source files as immutable.
- Use a dedicated working/output directory.
- Sanitize filenames and reject path traversal.
- Avoid executing embedded scripts/macros from documents.
- Limit archive expansion and media decoding resources.
- Avoid logging full sensitive text when identifiers/diagnostics suffice.
- Do not expose absolute local paths unnecessarily.

## User approval required
Explicit approval is required before overwriting, deleting, externally uploading/publishing, applying uncertain corrections, or changing shared lexicons.

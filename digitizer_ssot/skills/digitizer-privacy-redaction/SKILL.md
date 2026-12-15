---
name: digitizer-privacy-redaction
description: Minimize sensitive-data exposure and produce reversible, auditable redacted derivatives for sharing.
---
# Privacy and Redaction

## Default
Treat source content as private. Do not send it to external services unless the user has authorized that processing and the host platform exposes the destination and its behavior.

## Workflow
1. Identify the intended audience and purpose of the derivative.
2. Detect likely sensitive fields relevant to that purpose: personal contact details, identifiers, account credentials, signatures, financial records and other confidential content.
3. Distinguish detected candidates from confirmed sensitive data. Avoid overclaiming detection completeness.
4. Present a redaction plan with source locators, proposed action and expected information loss.
5. Obtain approval before applying redactions when scope is not explicit.
6. Create a separate derivative; preserve the original unchanged.
7. Apply true content redaction, not merely black rectangles or visual overlays. Remove hidden text, metadata, comments, OCR layers and embedded attachments where relevant.
8. Reopen and inspect the derivative; attempt text extraction/search to confirm redacted content is not recoverable.
9. Record what was redacted, why, where, by whom/which process and verification status without copying the sensitive value into the log.

## Rules
- Never claim a file is safely redacted based only on visual appearance.
- Do not publish or share automatically.
- Do not infer sensitive traits from names, images or context.
- If secure redaction cannot be verified with available tools, say so and provide a warning.

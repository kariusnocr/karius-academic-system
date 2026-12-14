---
name: source-archives-email
description: Safely inspect compressed archives, email messages, mailboxes and attachment collections.
---
# Archives and Email
## Archives
1. List archive entries before extraction; record paths, sizes, compression ratios and nesting.
2. Reject or quarantine absolute paths, `..` traversal, symlinks escaping the destination, suspiciously large expansion ratios and executable payloads.
3. Apply file-count, depth, total-size and time limits.
4. Preserve archive path as provenance for every extracted child.
5. Do not execute scripts or binaries. Treat nested archives as untrusted and inspect recursively within limits.

## Email
Preserve message ID, thread headers, sender/recipient fields, sent time/timezone, subject, body alternatives, quoted history, attachment names and attachment hashes when available.
Treat sender names and display headers as unverified claims. Avoid exposing addresses or private content in public outputs unless requested.
Do not open remote tracking pixels or external links automatically. Do not send, forward, delete or alter messages.

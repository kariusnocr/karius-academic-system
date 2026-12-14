# Knowledge Engine Contract

## Data layers
1. Source assets: immutable originals and retrieval metadata.
2. Extraction artifacts: OCR, transcript, parsed tables and layout.
3. Canonical records: normalized IR with source locators.
4. Knowledge units: entities, claims, evidence and relations.
5. Indexes: lexical, metadata, vector and graph indexes.
6. Derived outputs: summaries, reports and exports.

## Provenance requirements
Every derived claim should link to one or more evidence units and source locators. Store transformation version, timestamp, method and confidence. Distinguish direct quotation, paraphrase, inference and hypothesis.

## Retrieval contract
Return query, filters, retrieval methods, ranked results, source locator, matched passage and known limitations. Apply authorization filters before retrieval and before returning snippets.

## Conflict model
Classify conflicts as factual, temporal, definitional, scope, measurement, jurisdictional or apparent. Do not resolve conflicts by majority vote alone. Explain which evidence is stronger and why, or leave unresolved.

## Update protocol
Fingerprint → detect delta → parse changed source → map affected knowledge units → update indexes → invalidate dependent outputs → run consistency checks → publish change report. Preserve prior versions.

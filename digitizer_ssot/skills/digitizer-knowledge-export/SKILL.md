---
name: digitizer-knowledge-export
version: 2.2.0
description: Second Brain export for KAS Digitizer Studio. Invoke as a focused specialist during multimodal academic digitization.
---


# Second Brain Export

## Purpose
Transform verified digitized material into navigable study assets without confusing generated learning aids with source transcription.

## Export components
- MOC/index note.
- Chapter and section notes with stable wikilinks.
- Source metadata and page locators.
- Optional glossary and concept index.
- Optional flashcards/FSRS data.
- Optional Canvas or study-guide package when supported.

## Rules
1. Preserve source text and generated summaries as separate content types.
2. Every note derived from a source passage should retain a source locator.
3. Label AI-generated summaries, questions and flashcards as generated.
4. Do not invent quotations or page references.
5. Deduplicate by stable source/block IDs, not title similarity alone.
6. Do not publish to a shared vault or remote destination without explicit approval.
7. Hand off to `kas-hybrid-rag-study` for indexing, retrieval, literature matrices and synthesis.

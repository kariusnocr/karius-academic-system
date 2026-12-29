---
name: digitizer-multilingual-translation
description: Structure-preserving Canonical IR translation with formula/citation locking, domain AcademicGlossary enforcement, three bilingual output modes, and TranslationQA.
---
# Multilingual Structure-Preserving IR Translation (Canonical IR 1.0.0)

## 1. Mission & Scope
Translate academic documents in Canonical IR `1.0.0` across 100+ languages and 16 scripts while preserving 100% of block structure, headings, tables, footnotes, citations, hyperlinks, timestamps, code blocks, and scientific formulas.

## 2. Pre-Translation Structural & Formula Locking
Before sending any text segment to a translation backend:
1. Keep non-translatable blocks verbatim (`code`, `equation`, `divider`, `page_break`, `slide_break`).
2. Lock all scientific formulas (`$...$`, `$$...$$`, `\(...\)`, `\[...\]`, `\ce{...}`, `<math>...</math>`) into collision-free `<<KAS_FORMULA_NNNN>>` placeholders.
3. Lock structural tokens (inline code `` `...` ``, wikilinks `[[...]]`, citations `[@...]`, footnote markers `[^...]`, timestamps `[HH:MM:SS]`, numeric citations `[1-3]`, and URLs) into `<<KAS_LOCK_NNNN>>` placeholders.
4. Preserve NFC scientific glyphs (`H₂O`, `x²`, `ℝ`, `m·s⁻²`) with zero global `NFKC` corruption.

## 3. Domain AcademicGlossary Locking
1. Load or accept an `AcademicGlossary` (`source_lang`, `target_lang`, `domain`, `terms`).
2. Apply **longest-match non-overlapping term lookup** per block and pass matched `glossary_hints` to the backend.
3. Post-translation, enforce glossary terminology (`glossary.enforce`) whenever untranslated source terms leak into target prose and compute `glossary_compliance_rate`.

## 4. Zero-Leak Backend Routing
1. **Host-AI Packet Mode (default):** Emit a structured translation packet (`build_host_ai_packet`) so the connected AI platform (Antigravity, Codex, Claude, Cursor, Gemini) translates locked items locally without extra API keys, then reconstruct via `apply_translated_packet`.
2. **Offline Local Backends:** Support local `Ollama` (`127.0.0.1` / `localhost` loopback only) and offline `Argos Translate` (`argostranslate`).
3. **Opt-In External Backends:** Cloud OpenAI-compatible translation endpoints require explicit user opt-in; never transmit private vault data silently.

## 5. Three Output Modes
Assemble translated `CanonicalDocument` deliverables in one of three canonical modes:
- `translated_only`: Clean target-language document preserving exact heading hierarchy, tables, equations, and footnotes.
- `bilingual_interlinear`: Alternating source and translated blocks tagged with `bilingual_role` (`source` / `translation`) and `lang`, keeping equations/code un-duplicated.
- `bilingual_side_by_side`: Two-column aligned source/target tables (headers in source and target languages) for parallel scholarly review and DOCX/PDF/Markdown export.

## 6. TranslationQA Verification Gate
Every translated document MUST emit a `TranslationQA` report verifying:
- `block_preservation_ratio >= 0.95` (zero dropped sections or silent summarization).
- `formula_lock_intact == true` and `locked_tokens_missing == []` (all `<<KAS_FORMULA_NNNN>>` and `<<KAS_LOCK_NNNN>>` restored).
- `untranslated_blocks == []` (no blank or skipped translatable items).
- `glossary_compliance_rate >= 0.80` when domain glossary terms apply.

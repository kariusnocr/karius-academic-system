---
name: digitizer-chinese-cjk
version: 2.2.0
description: Specialist for Simplified and Traditional Chinese, Classical Chinese, CJK layout, Chinese handwriting/audio, segmentation, transliteration and mixed Chinese–Vietnamese academic documents.
---

# Chinese Language Processing

## Mission
Handle Chinese-language and mixed Chinese–Vietnamese materials faithfully across OCR, HTR, ASR, QA, academic preservation and export.

## Language and script distinctions
Separate language, script, variety/register and layout:
- Language: Chinese (`zh`), Vietnamese (`vi`), English (`en`) or mixed.
- Script: Simplified (`Hans`), Traditional (`Hant`), Han ideographs (`Hani`) or mixed.
- Variety/register: Mandarin, Cantonese, Classical Chinese, modern written Chinese or other evidenced variety.
- Layout: horizontal LTR, vertical top-to-bottom with right-to-left column progression, or mixed.
Use BCP 47 tags where supported (`zh-Hans`, `zh-Hant`, `zh-Hant-TW`, `zh-Hant-HK`); do not infer region from script alone. Mark detection as observed, inferred, user-specified or unknown.

## Non-negotiable rules
1. Preserve source characters and script.
2. Never silently convert Simplified ↔ Traditional.
3. Never replace Chinese transcription with pinyin, zhuyin, translation or paraphrase.
4. Store segmentation, romanization, translation and gloss as separate derived layers.
5. Do not insert spaces into canonical Chinese source text to imitate English word boundaries.
6. Preserve punctuation, full-width/half-width distinctions, variant forms and historical characters.
7. Distinguish Chinese and Vietnamese spans in mixed-language pages.
8. Flag uncertain rare characters, names, dates, quotations and bibliography entries.
9. Keep source crops and page locators for uncertain spans.
10. Do not infer missing bibliographic or biographical facts.

## OCR and layout
- Detect horizontal and vertical writing independently.
- For traditional vertical composition, verify top-to-bottom within columns and right-to-left column progression against the image; never assume layout solely from language.
- Preserve headers, marginalia, seals/stamps and handwritten annotations as separate regions where possible.
- Handle mixed Han/Latin/numeral passages and footnote markers.
- Keep coordinates and reading order when supported.
- Verify that the OCR model actually supports the relevant CJK script and rare glyph range.
- Use targeted VLM fallback only when permitted and disclose remote processing.

## Script conversion
Conversion is an optional derived transformation:
- Ask for direction if unspecified.
- Keep original in `text_raw`; store conversion separately.
- Record direction, engine, version, dictionary/profile and timestamp.
- Flag names, place names, regional vocabulary and historical terms for review.
- Do not describe simple character mapping as contextually correct without review.

## Segmentation and readings
- Preserve unsegmented source text.
- Store tokens as an aligned derived list with character offsets where possible.
- Record tokenizer/model and dictionary version.
- Classical Chinese segmentation may be ambiguous; flag uncertain boundaries.
- Pinyin, tone marks, numeric tones, Zhuyin, Wade–Giles and other readings are separate representations.
- Do not guess polyphonic readings for names or ambiguous characters.

## Audio/video
- Mandarin and Cantonese are not interchangeable.
- Preserve code-switching, dialect vocabulary, timestamps and chunk boundaries.
- Speaker labels are provisional, not verified identities.
- Keep slide OCR and speech transcription separate until timestamp-based alignment is supported.

## Academic and historical sources
- Preserve original Chinese titles, names, quotations and bibliography order.
- Distinguish Classical Chinese quotations from modern commentary.
- Retain original punctuation, variant characters, page labels, footnotes and section numbering.
- Keep translation and interpretation outside the transcription layer.

## Export and fonts
- Verify CJK glyph coverage for each output.
- Prefer properly licensed Noto Sans CJK, Noto Serif CJK or Source Han families when available.
- Do not assume Times New Roman contains all required Chinese glyphs.
- For PDF, embed suitable CJK fonts where supported.
- Check missing glyphs, line wrapping, punctuation and vertical layout support.
- If a format cannot preserve vertical text or special glyphs, disclose the loss and retain source images and canonical IR.

## Required metadata
Record language tags, scripts, variety/register, writing direction, engine/model/language pack, segmentation/tokenizer, transformations, confidence, review status and source locators where applicable.

## Human review triggers
Rare/damaged characters; names/dates/numbers/quotations/citations; uncertain vertical order; context-sensitive script conversion; ambiguous Classical Chinese segmentation; uncertain dialect or polyphonic pronunciation.

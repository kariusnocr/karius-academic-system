---
name: digitizer-language-forensics
description: Identify and preserve multilingual, mixed-script, historical and transliterated source text during digitization.
---
# Language Forensics

## Purpose
Handle multilingual text without flattening language, script, historical spelling or transliteration distinctions.

## Procedure
1. Identify language and script at document, page, region and block levels where possible. Permit mixed-language blocks.
2. Distinguish language from script: e.g. Vietnamese in Latin script, Chinese in Han characters, Japanese mixed scripts, Arabic language in Arabic script.
3. Record uncertain identifications as alternatives; do not force a single label.
4. Preserve original code points and raw strings. Apply Unicode NFC only when safe and record the transformation. Do not blanket-apply NFKC/NFKD.
5. Keep source text, normalized text, transliteration, translation and editorial reconstruction in separate fields/layers.
6. Preserve diacritics, tone marks, punctuation, variant glyphs, historic forms and line breaks when meaningful.
7. For Hán-Nôm or classical materials, distinguish modern Chinese, Literary/Classical Chinese, Sino-Vietnamese readings, Nôm characters and editorial annotations. Never infer a character solely from a Sino-Vietnamese reading.
8. For transliteration, name the system (e.g. Pinyin, Jyutping, Hepburn, quốc ngữ transcription) and preserve tone/diacritic information.
9. Keep language-specific segmentation; do not apply whitespace tokenization to scripts where it is inappropriate.
10. Flag OCR confusions between visually similar characters, diacritics, punctuation and numeral forms.

## Output metadata
For each relevant block, preserve `language`, `script`, `writing_system`, `transliteration_system` when applicable, `direction`, `normalization_applied`, `language_identification_confidence` and `editorial_status` when the IR supports them. If not, use a linked metadata sidecar rather than inventing schema fields.

## Review triggers
- multiple plausible Han/Nôm readings;
- Vietnamese tone marks or diacritics are uncertain;
- simplified/traditional conversion is requested;
- historical orthography is modernized;
- language boundary or speaker language is uncertain.

## Prohibitions
Never silently convert scripts, simplify traditional characters, modernize historical spelling, expand abbreviations, reconstruct missing characters or translate the source in place.

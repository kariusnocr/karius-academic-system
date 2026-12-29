# Multilingual and Historical Script Handling

## Core distinctions
Language, script, writing system, transliteration and translation are separate concepts. A block may contain multiple languages or scripts. Store the finest reliable classification and allow `unknown` or `mixed`.

## Vietnamese and Hán-Nôm
- Preserve Vietnamese diacritics and tone marks exactly in the raw layer.
- Distinguish quốc ngữ text, Hán văn, Nôm characters, Sino-Vietnamese readings, modern annotations and editorial restorations.
- Do not convert a Sino-Vietnamese reading back into a Han/Nôm character without direct evidence.
- For historical sources, preserve variant spellings and punctuation; modernization belongs in a separate editorial layer.

## Chinese and CJK
Use `chinese-language-profile.md` and the `digitizer-chinese-cjk` skill. Distinguish Simplified, Traditional and Classical Chinese; Mandarin and Cantonese audio; vertical and horizontal layout; ruby/furigana and mixed CJK/Latin content.

## Other scripts
Respect right-to-left direction, combining marks, ligatures, vowel signs, abugida segmentation and script-specific punctuation. Preserve original glyph sequences and document any normalization.

## Safe normalization
Prefer NFC when appropriate. NFKC may collapse compatibility distinctions and must not be applied globally. Store original text and transformation logs whenever code points change.

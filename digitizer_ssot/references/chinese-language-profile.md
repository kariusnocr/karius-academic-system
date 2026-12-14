# Chinese and CJK Language Profile

## Scope
Simplified Chinese, Traditional Chinese, Classical Chinese, mixed Chinese–Vietnamese/English content, CJK typography and Chinese speech.

## Language/script profiles
| Profile | Tag example | Notes |
|---|---|---|
| Simplified Chinese | `zh-Hans` | Preserve simplified source glyphs |
| Traditional Chinese | `zh-Hant` | Preserve traditional source glyphs |
| Traditional, Hong Kong context | `zh-Hant-HK` | Region must be evidenced/user-specified |
| Traditional, Taiwan context | `zh-Hant-TW` | Region must be evidenced/user-specified |
| Mixed Chinese/Vietnamese | separate span tags | Do not force one language per page |
| Classical Chinese | `zh` + register metadata | Classical is a register, not a script code |

## Unicode
- NFC may be used where it does not erase source distinctions.
- Do not blanket-apply NFKC to source text.
- Preserve variation selectors and rare/extension characters when supported.
- Flag replacement character `�`, tofu boxes and mojibake.
- Retain original code points where exact transcription matters.

## Punctuation and layout
Preserve `，。！？；：、「」『』（）《》〈〉…`; distinguish full-width/half-width forms. Do not globally replace punctuation with ASCII. Verify vertical layout from the page image.

## Segmentation
Canonical transcription retains source spacing and punctuation. Tokenization is derived, with offsets and model provenance. Classical Chinese segmentation may be ambiguous.

## Audio
Mandarin and Cantonese are not interchangeable. Preserve code-switching and dialect words. If the engine only supports Mandarin, disclose it and do not relabel Cantonese speech.

## Fonts and export
Check glyph coverage for simplified/traditional forms, rare characters, punctuation, line wrapping, vertical layout and copy/paste. Use licensed CJK fonts and embed where supported.

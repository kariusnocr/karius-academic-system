# Source Capability Matrix

| Source family | Detect/inspect | Extract | Structure to preserve | Typical locator | Common failure |
|---|---|---|---|---|---|
| Web/URL | URL, redirects, metadata | DOM/rendered text | headings, links, tables | URL + section | login, dynamic content |
| PDF | signature, metadata, text layer | text/OCR | layout, notes, figures | page + region | scan, encryption |
| EPUB/e-book | package, spine, nav | XHTML/text | chapter, footnotes, images | chapter + anchor | DRM, malformed package |
| DOCX/RTF | metadata, styles | paragraphs/tables | headings, comments, footnotes | section + paragraph | unsupported revisions |
| XLSX/CSV | sheets, schema, formulas | cells/records | types, formulas, merged cells | sheet + cell/row | formulas not calculated |
| PPTX | slide count, masters | slide text/images | order, notes, charts | slide + shape | embedded media |
| Image/scan | dimensions, EXIF | OCR/HTR/VLM | coordinates, regions | image + bbox | blur, glare |
| Audio | codec, duration | ASR | speakers, timestamps | time range | noise, overlap |
| Video | codec, frame rate | subtitles, ASR, keyframes | timeline and sync | timestamp + frame | sampling gaps |
| Archive | entry listing | safe extraction | parent path, hierarchy | archive path | traversal, bomb |
| Email | headers, attachments | body/thread | headers, MIME parts | message ID | encoding, quoted chains |
| Repository | tree, manifests | static source read | modules, symbols, deps | path + lines + commit | generated/ignored files |
| Structured data | schema/types | parser/query | keys, nulls, units | record/key/row | malformed data |
| Research | metadata/version | article/reference parse | citations, sections | DOI + page | metadata mismatch |
| Cloud connector | permissions, item metadata | native read/download | item ID/version/path | connector ID | stale/partial access |

## Capability status
For every job mark each relevant capability:
- `available`: confirmed in current session.
- `unavailable`: known absent or denied.
- `unknown`: not tested or not exposed.

Never infer support from file extension, platform reputation or past sessions.

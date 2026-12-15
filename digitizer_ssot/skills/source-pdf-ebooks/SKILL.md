---
name: source-pdf-ebooks
description: Intake PDF and ebook sources with page, chapter, section and annotation preservation.
---
# PDF and E-book Sources
1. Inspect file signature, metadata, page count, encryption and text-layer availability.
2. For born-digital PDFs, extract embedded text first; compare representative rendered pages for reading order and missing glyphs.
3. For scans, render pages and use layout-aware OCR; preserve page image and bounding boxes when available.
4. For EPUB, parse package manifest, spine order, navigation, metadata, footnotes, images and CSS semantics. Preserve chapter/section locators.
5. For MOBI/AZW or proprietary formats, proceed only if the host has a legitimate parser; do not bypass DRM.
6. Preserve page labels separately from physical page indices; retain printed pagination where visible.
7. Record bookmarks, annotations and highlights only when requested and accessible.
8. Detect missing, duplicated, rotated, blank and out-of-order pages.
9. Keep headers/footers distinct from body text when possible.
10. Verify generated exports by reopening them and checking page count, text and fonts.

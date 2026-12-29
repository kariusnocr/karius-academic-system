---
name: digitizer-multimodal-extraction
version: 2.2.0
description: Multimodal extraction for KAS Digitizer Studio. Invoke as a focused specialist during multimodal academic digitization.
---


# Multimodal Extraction

## Purpose
Extract text and structure from print, handwriting, audio and video while preserving raw outputs and source locators.

## Printed OCR
- Prefer embedded PDF text when quality is verified.
- Apply deskew, orientation detection and layout segmentation before recognition where supported.
- Detect columns and preserve reading order.
- Keep page boundaries, paragraph boundaries and bounding boxes when available.
- Use VLM fallback only for targeted difficult regions (dense tables, equations, degraded scans) and disclose external processing.
- Retain raw OCR text and engine metadata.

## Handwriting HTR
- Detect page lines/regions and remove ruled lines only on a working copy.
- Preserve line/word segmentation and coordinates where available.
- Treat handwriting recognition as provisional.
- Always route low-confidence names, numbers, symbols and ambiguous words to human review.

## Audio ASR
- Inspect duration, sample rate, channels and language hints.
- Use VAD/chunking with overlap sufficient to avoid cutting words.
- Preserve timestamps and segment IDs.
- Use speaker diarization only when supported and useful; speaker labels are hypotheses, not identity claims.
- Preserve disfluencies when verbatim transcription is requested.

## Video and slide extraction
- Extract audio and process as ASR.
- Sample keyframes using scene/slide changes or bounded intervals.
- OCR slide text and retain frame timestamps.
- Do not claim slide/audio alignment unless timestamps support it.

## Chinese and CJK extraction
- Detect Simplified (`Hans`), Traditional (`Hant`), mixed script and Classical Chinese as separate hypotheses.
- Preserve source script; never convert Simplified/Traditional automatically.
- Preserve horizontal/vertical layout, column order, mixed Latin/CJK text and Chinese punctuation.
- Keep Chinese word segmentation as a derived layer; do not insert spaces into source text.
- Flag rare characters, names, dates, classical quotations and book titles for review when uncertain.
- For HTR, preserve line/column order and mark output provisional.
- For audio, distinguish Mandarin, Cantonese and other varieties only when supported; preserve dialect words and timestamps.
- Keep original Chinese separate from pinyin, zhuyin, translation and gloss.

## Output
Return raw extraction plus structured blocks, engine/version/configuration, locators, confidence fields and warnings. Do not perform meaning-changing corrections in this stage.

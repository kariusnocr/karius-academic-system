# KAS Digitizer Studio Rolling Audio, ADTS AAC & Word `standard_vn_12` Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Upgrade KAS Digitizer Studio with pure-Python ADTS AAC inspection/slicing, silence-aware rolling audio unit lifecycle (with post-transcription split/merge, unit confirmation gates, and lossless master merging), strict verbatim text normalization, and a pure-black Times New Roman 12pt auto-numbered Word `.docx` preset (`standard_vn_12`) — then execute unit-by-unit verbatim digitization of the ~118.9-minute Google Drive lecture recording.

**Architecture:** All KAS upgrades stay pure-Python stdlib (0 mandatory C-extensions) inside `src/karius_academic_system/studio/` so Windows 11 SAC and Android APK compatibility remain intact. Audio units are planned on natural silence boundaries (`SpeechInterval`), transcribed verbatim unit-by-unit via multimodal listening of 3–4 minute silence-sliced sub-chunks, persisted via `StudioProjectManager.record_unit_document()` into `.kasdoc.json` + `standard_vn_12` `.docx`, uploaded to a new Google Drive folder, and paused for explicit user confirmation after every unit before final master assembly.

**Tech Stack:** Python 3.11+ stdlib (`zipfile`, `xml.etree.ElementTree`, `struct`, `subprocess`, `dataclasses`, `unicodedata`, `re`), `ffmpeg` (optional CLI for `silencedetect`), `gdrive` CLI, `pytest`, `ruff`, `mypy`.

**Spec:** `docs/superpowers/specs/2026-12-07-rolling-audio-digitization-and-docx-vn12-design.md`

## Global Constraints

- Zero mandatory C-extension dependencies in `src/karius_academic_system/studio/` (Windows 11 SAC & Android APK safe).
- 100% of `src/` MUST pass `mypy src` with 0 errors and `ruff check src tests packaging` with 0 errors.
- `python3 packaging/sync_version.py --check` MUST pass `[OK]` (version remains `3.0.0`, `versionCode 30000`; `README.md` untouched).
- Full backward compatibility for existing DOCX presets (`academic_vn`, `report`, `transcript`, `minimal`) and existing `studio_project.json` files.
- Every generated `.docx` MUST pass `verify_docx()` and `audit_canonical_document()`; under `standard_vn_12`, body font is `Times New Roman`, size `12.0pt`, color `#000000` throughout, alignment `both`, multi-level auto-numbered headings (`word/numbering.xml`), and auto-numbered TOC + dynamic Word TOC field.
- Verbatim content preservation: 0 summarization, 0 dropped spoken words/characters (`char_retention_ratio == 1.0` on content blocks during master merge).
- Interactive confirmation gate: stop and wait for user confirmation after each digitized lecture unit and before final master assembly.

## Review Focus

- Truncated trailing ADTS frame or non-ADTS binary file passed to `inspect_adts_aac` / `slice_adts_aac`: must return `None` on non-ADTS inputs and never hang/crash on truncated tails (pinned in Task 1).
- `ffmpeg silencedetect` with silence at `t=0`, trailing silence without `silence_end`, or a single uninterrupted `SpeechInterval` longer than `max_chunk_sec`: must emit accurate complement `SpeechInterval`s and sub-split oversized intervals cleanly (pinned in Task 1).
- Heading text already containing a manual numeric prefix (e.g., `"1. Giới thiệu"`, `"2.1. Mục tiêu"`) or XML-special characters (`&`, `<`, `>`) rendered under `standard_vn_12`: must strip duplicate heading numbers without mangling year prefixes like `"2026 — Tổng kết"` and escape XML cleanly (pinned in Task 2).
- Multi-run `DocBlock` containing mid-sentence lowercase italic foreign terms and an on-disk default `PersonalLexicon`: `preserve_verbatim=True` must bypass on-disk default lexicon, OCR regexes, filler/stutter deletion, and capitalization; non-verbatim ASR mode must not capitalize `run_idx > 0` runs (pinned in Task 3).
- Mixed-state `merge_units` (`completed` + `pending`), `split_audio_unit` preserving untouched confirmed neighbors' `item_id`s, and `merge_project_documents(..., require_all_confirmed=True)` rejecting unconfirmed projects cleanly without mutating saved state (pinned in Task 4).

---

## File Structure

- **Modify:** `src/karius_academic_system/studio/audio/processor.py` — Pure-Python ADTS AAC inspection/slicing, `silencedetect` `SpeechInterval` parser, oversized interval splitting, `output_format` support in `slice_audio_chunks`.
- **Modify:** `src/karius_academic_system/studio/builders/docx_builder.py` — `standard_vn_12` theme, `word/numbering.xml` multi-level auto-numbering, auto-numbered hybrid TOC, pure-black monochrome rendering, extended `verify_docx()`.
- **Modify:** `src/karius_academic_system/studio/core/normalizer.py` — Zero-width removal in `normalize_v6_filename()`, `preserve_verbatim=True` strict technical-only normalization, multi-run capitalization bug fix.
- **Modify:** `src/karius_academic_system/studio/audio/transcriber.py` — Optional `start_sec` / `end_sec` slicing + timestamp offset shifting + `preserve_verbatim` passthrough in `transcribe_audio_file()`.
- **Modify:** `src/karius_academic_system/studio/pipelines/studio.py` — Pass `start_sec`, `end_sec`, `preserve_verbatim` through `ingest_to_canonical()` and `run_studio_pipeline()`.
- **Modify:** `src/karius_academic_system/studio/pipelines/project.py` — `rolling_audio` project lifecycle (`create_rolling_audio_project`, `slice_unit_audio`, `record_unit_document`, `confirm_unit`, post-transcription `split_audio_unit` / `merge_units`, `step_by_step` gating, metadata-preserving & framing-aware `merge_project_documents` with 100% content char retention audit).
- **Modify:** `src/karius_academic_system/studio/cli.py` — New CLI subcommands (`rolling-audio`, `slice-unit`, `record-unit`, `confirm-unit`, `split-unit`, `merge-units`, `merge-project`) and `standard_vn_12` preset support.
- **Create:** `tests/test_studio_rolling_audio_vn12.py` — Comprehensive TDD unit & integration suite covering Tasks 1–5 and all 5 Review Focus items.

---

### Task 1: Pure-Python ADTS AAC Support & Silence-Aware Chunking (`processor.py`)

**Files:**
- Modify: `src/karius_academic_system/studio/audio/processor.py:25-531`
- Create: `tests/test_studio_rolling_audio_vn12.py`

**Interfaces:**
- Consumes: `SpeechInterval`, `AudioAnalysisResult`, `find_cli_tool` in `studio/audio/processor.py`.
- Produces:
  - `AUDIO_EXTENSIONS` containing `".aac"`.
  - `inspect_adts_aac(path: Path) -> Optional[Dict[str, Any]]` returning `{"frame_count": int, "sample_rate_hz": int, "channels": int, "duration_sec": float, "bitrate_kbps": int, "codec": "aac_adts", "skipped_bytes": int}` or `None`.
  - `slice_adts_aac(source_path: Path, chunk_ranges: List[Tuple[float, float]], out_dir: Path) -> List[Tuple[float, Path]]`.
  - `parse_silencedetect_intervals(stderr_text: str, total_duration_sec: float, *, min_speech_sec: float = 0.25) -> List[SpeechInterval]`.
  - Updated `analyze_audio_file(path: Path) -> AudioAnalysisResult` populating `speech_intervals` for non-WAV via `silencedetect` and falling back to `inspect_adts_aac`.
  - Updated `plan_audio_chunks(speech_intervals: List[SpeechInterval], total_duration_sec: float, *, max_chunk_sec: float = 300.0) -> List[Tuple[float, float]]` sub-splitting any single interval longer than `max_chunk_sec`.
  - Updated `slice_audio_chunks(source_path: Path, chunk_ranges: List[Tuple[float, float]], out_dir: Path, *, output_format: str = "wav") -> List[Tuple[float, Path]]`.

- [ ] **Step 1: Create feature branch and write failing tests for Task 1**

Create branch `feat/studio-rolling-audio-vn12` (commit design doc & plan first or alongside). Write helper `_make_synthetic_adts(num_frames, sr_idx=3, channels=2, payload_len=16)` and tests in `tests/test_studio_rolling_audio_vn12.py`:
- `test_adts_inspect_and_slice_pure_python`: builds a 250-frame 48 kHz stereo ADTS file (`~5.33s`), asserts `inspect_adts_aac` returns `frame_count == 250`, `sample_rate_hz == 48000`, `channels == 2`, `codec == "aac_adts"`, `abs(duration_sec - 5.33) < 0.05`, `skipped_bytes == 0`; slices `[(0.0, 2.5), (2.5, 5.33)]` via `slice_audio_chunks(..., output_format="aac")` and asserts two `.aac` files exist and total inspected frames equal 250.
- `test_adts_non_adts_and_truncated_tail`: asserts `inspect_adts_aac` returns `None` for MP4 `ftyp` bytes, and parses valid prefix frames while reporting `skipped_bytes > 0` when trailing bytes are truncated.
- `test_silencedetect_edge_boundaries_and_oversized_interval`: parses synthetic `ffmpeg silencedetect` stderr with leading silence (`silence_start: 0`, `silence_end: 2.0`), mid silence (`10.0..12.0`), and trailing unclosed `silence_start: 58.0` on a `60.0s` audio; asserts `parse_silencedetect_intervals` returns `[(2.0, 10.0), (12.0, 58.0)]`; then asserts `plan_audio_chunks([SpeechInterval(0.0, 1000.0)], 1000.0, max_chunk_sec=300.0)` returns chunks where every chunk `(en - st) <= 300.01` and covers `(0.0, 1000.0)`.

- [ ] **Step 2: Run tests to verify failure**

Run: `pytest tests/test_studio_rolling_audio_vn12.py -v`
Expected: FAIL with `ImportError` (`inspect_adts_aac`, `parse_silencedetect_intervals` not defined).

- [ ] **Step 3: Implement ADTS AAC inspector/slicer and `silencedetect` interval builder in `src/karius_academic_system/studio/audio/processor.py`**

Implement:
- Add `".aac"` to `AUDIO_EXTENSIONS`.
- `inspect_adts_aac(path: Path) -> Optional[Dict[str, Any]]`: check initial syncword `0xFF` + `(b1 & 0xF0) == 0xF0`, parse 13-bit frame length, sample rate table (`[96000, 88200, 64000, 48000, 44100, 32000, 24000, 22050, 16000, 12000, 11025, 8000, 7350]`), channel config, verify at least 2 valid frames (or 1 exact full-file frame) to reject false positives, compute `duration_sec = round(frames * 1024.0 / sr, 2)`.
- `slice_adts_aac(source_path: Path, chunk_ranges: List[Tuple[float, float]], out_dir: Path) -> List[Tuple[float, Path]]`: build frame byte-offset table once, slice exact `[f_start:f_end]` frames per `(st, en)` into `chunk_{idx:03d}.aac`.
- `parse_silencedetect_intervals(stderr_text: str, total_duration_sec: float, *, min_speech_sec: float = 0.25) -> List[SpeechInterval]`: scan `silence_start:` and `silence_end:` in chronological order and invert into speech segments clamped to `[0.0, total_duration_sec]`.
- Wire `inspect_adts_aac` fallback and `parse_silencedetect_intervals` inside `analyze_audio_file()`, handle oversized single intervals in `plan_audio_chunks()`, and add `output_format: str = "wav"` handling to `slice_audio_chunks()` (preferring `slice_adts_aac` when `output_format == "aac"` and input is ADTS, or when `ffmpeg` is absent and input is ADTS).

- [ ] **Step 4: Run Task 1 tests, ruff, and mypy**

Run: `pytest tests/test_studio_rolling_audio_vn12.py -v && ruff check src/karius_academic_system/studio/audio/processor.py tests/test_studio_rolling_audio_vn12.py && mypy src/karius_academic_system/studio/audio/processor.py`
Expected: PASS (0 errors).

- [ ] **Step 5: Commit Task 1**

```bash
git add src/karius_academic_system/studio/audio/processor.py tests/test_studio_rolling_audio_vn12.py
git commit -m "feat(studio): add pure-Python ADTS AAC parser/slicer and ffmpeg silencedetect speech intervals"
```

---

### Task 2: Word `.docx` Preset `standard_vn_12` with Auto-Numbered Headings & TOC (`docx_builder.py`)

**Files:**
- Modify: `src/karius_academic_system/studio/builders/docx_builder.py:39-936`
- Modify: `tests/test_studio_rolling_audio_vn12.py`

**Interfaces:**
- Consumes: `CanonicalDocument`, `DocBlock`, `BlockType`, `InlineRun`, `TableData`, `MediaAsset`, `FootnoteItem` from `studio/core/ir.py`.
- Produces:
  - `DOCX_THEMES["standard_vn_12"]`: `DocxTheme` with `font_body="Times New Roman"`, `body_size_pt=12.0`, `text_hex="000000"`, `primary_hex="000000"`, `secondary_hex="000000"`, `accent_hex="000000"`, `muted_hex="000000"`, `auto_number_headings=True`, `heading_sizes_pt=(14.0, 13.0, 12.5, 12.0)`, `margin_left_dxa=1701`, `margin_right_dxa=1134`, `margin_top_dxa=1134`, `margin_bottom_dxa=1134`, `transcript_ts_code=False`, `callout_monochrome=True`.
  - `_numbering_xml() -> str` generating OOXML `word/numbering.xml` (`abstractNumId="1"`, `numId="1"`, levels 0–3: `%1.`, `%1.%2.`, `%1.%2.%3.`, `%1.%2.%3.%4.`).
  - Extended `verify_docx(docx_path: Path) -> Dict[str, Any]` adding keys `has_numbering: bool`, `heading_count: int`, `fonts_used: List[str]`, `colors_used: List[str]`.

- [ ] **Step 1: Write failing tests for Task 2 in `tests/test_studio_rolling_audio_vn12.py`**

Add tests:
- `test_standard_vn_12_docx_black_tnr12_justified_numbering_and_toc`: builds a `CanonicalDocument` containing `HEADING_1`, `HEADING_2`, `HEADING_3`, `HEADING_4`, `PARAGRAPH`, `TRANSCRIPT_TURN`, `CALLOUT`, `LIST_ITEM`, `BLOCKQUOTE`, `TABLE`, and `FOOTNOTE` using `build_docx(..., preset="standard_vn_12")`; inspects `verify_docx(out)` and asserts:
  - `chk["ok"] is True` and `chk["has_numbering"] is True` and `chk["heading_count"] == 4`
  - `chk["fonts_used"] == ["Times New Roman"]`
  - `chk["colors_used"] == ["000000"]`
  - `word/numbering.xml` exists in ZIP and defines `%1.`, `%1.%2.`, `%1.%2.%3.`, `%1.%2.%3.%4.`
  - `word/styles.xml` binds `Heading1`..`Heading4` to `<w:numId w:val="1"/>` and Normal `w:sz w:val="24"` (12pt) and `w:jc w:val="both"`
  - `word/document.xml` contains auto-numbered TOC entries (`1.`, `1.1.`, `1.1.1.`, `1.1.1.1.`), dynamic `TOC \o "1-4" \h \z \u` field, and `TRANSCRIPT_TURN` paragraphs with `w:jc w:val="both"` and no colored/Consolas timestamp shading.
- `test_standard_vn_12_strips_duplicate_heading_numbers_and_escapes_xml`: passes headings `"1. Giới thiệu & Tổng quan"`, `"1.1. Phạm vi <A & B>"`, `"2026 — Định hướng"` under `preset="standard_vn_12"`; asserts rendered heading text strips `"1. "` and `"1.1. "` (preventing `"1. 1. ..."`) while preserving `"2026 — Định hướng"` and producing valid well-formed XML.
- `test_legacy_presets_unchanged`: builds with `preset="academic_vn"` and asserts `chk["ok"] is True` and `chk["has_numbering"] is False` (full backward compatibility).

- [ ] **Step 2: Run tests to verify failure**

Run: `pytest tests/test_studio_rolling_audio_vn12.py -k "standard_vn_12 or legacy_presets" -v`
Expected: FAIL (`standard_vn_12` falls back to `academic_vn`, `has_numbering` missing).

- [ ] **Step 3: Implement `standard_vn_12`, `word/numbering.xml`, auto-numbered TOC, and extended `verify_docx()` in `src/karius_academic_system/studio/builders/docx_builder.py`**

Implement:
- Extend `DocxTheme` with backward-compatible defaults (`text_hex="111111"`, `auto_number_headings=False`, `heading_sizes_pt=(16.0, 14.0, 13.0, 12.5)`, `h1_align="left"`, `transcript_ts_code=True`, `callout_monochrome=False`) and set `h1_align="center"` on `academic_vn`.
- Add `DOCX_THEMES["standard_vn_12"]` matching exact spec values.
- Add `_strip_leading_heading_number(title: str) -> str` (strips `^\s*\d+(?:\.\d+)*\.\s+` only, preserving years/dashes like `"2026 — ..."`).
- Add `_numbering_xml(font_body: str) -> str` generating multi-level decimal numbering (`numId="1"`, `ilvl` 0..3) in `Times New Roman`, bold, `#000000`.
- Update `_styles_xml(theme)` to use `theme.text_hex`, `theme.heading_sizes_pt`, `theme.h1_align`, and emit `<w:numPr>` on `Heading1`..`Heading4` when `theme.auto_number_headings` is `True`.
- Update `_hybrid_toc_xml(doc, theme)` to compute hierarchical counters `[c1, c2, c3, c4]` and render `Times New Roman` `12pt` `#000000` TOC table + `TOC \o "1-4" \h \z \u` when `auto_number_headings=True`.
- Ensure all body/transcript/callout/blockquote/list/table/cover/header/footer XML uses `theme.text_hex` / `theme.muted_hex` (no hardcoded `"111111"`, `"334155"`, `"1E293B"` when theme overrides) and `align="both"` for `CALLOUT` and `TRANSCRIPT_TURN` under `standard_vn_12`.
- Wire `word/numbering.xml`, `rIdNumbering`, and `ContentTypes` override inside `build_docx()` when `theme.auto_number_headings` is `True`.
- Extend `verify_docx()` to collect `has_numbering`, `heading_count`, sorted unique `fonts_used`, and sorted unique `colors_used` from `word/document.xml`.

- [ ] **Step 4: Run Task 2 tests, existing digitizer/v290 tests, ruff, and mypy**

Run: `pytest tests/test_studio_rolling_audio_vn12.py tests/test_digitizer.py tests/test_v290_digitizer_studio_complete.py -q && ruff check src/karius_academic_system/studio/builders/docx_builder.py && mypy src/karius_academic_system/studio/builders/docx_builder.py`
Expected: PASS (0 errors).

- [ ] **Step 5: Commit Task 2**

```bash
git add src/karius_academic_system/studio/builders/docx_builder.py tests/test_studio_rolling_audio_vn12.py
git commit -m "feat(studio): add standard_vn_12 pure-black TNR 12pt DOCX preset with OOXML auto-numbering"
```

---

### Task 3: Filename Zero-Width Sanitizer, Strict `preserve_verbatim`, and Multi-Run Casing Fix (`normalizer.py`)

**Files:**
- Modify: `src/karius_academic_system/studio/core/normalizer.py:381-640`
- Modify: `tests/test_studio_rolling_audio_vn12.py`

**Interfaces:**
- Consumes: `CanonicalDocument`, `DocBlock`, `InlineRun`, `PersonalLexicon` in `studio/core/normalizer.py`.
- Produces:
  - `normalize_text(..., preserve_verbatim: bool = False, capitalize_start: bool = True) -> Tuple[str, Dict[str, int]]`.
  - `normalize_document(..., preserve_verbatim: bool = False) -> Tuple[CanonicalDocument, NormalizationReport]`.
  - Updated `normalize_v6_filename(...)` stripping `[\ufeff\u200b-\u200d\u2060]`.

- [ ] **Step 1: Write failing tests for Task 3 in `tests/test_studio_rolling_audio_vn12.py`**

Add tests:
- `test_normalize_v6_filename_strips_zero_width`: passes `"19.06, 2 thg 12\u200b"` and asserts `"\u200b" not in normalize_v6_filename(...)` and result equals `"19.06, 2 thg 12"`.
- `test_preserve_verbatim_ignores_default_lexicon_and_preserves_mid_sentence_runs`:
  - Creates a temporary `KAS_DATA_DIR` containing `studio/personal_lexicon.json` with rule `{"bài giảng": "BÀI_GIẢNG_SỬA"}` (using `monkeypatch.setenv`).
  - Builds a `CanonicalDocument` (`source_type="audio_transcript"`) containing a `TRANSCRIPT_TURN` with filler + stutter + OCR-pattern text (`"ừm và và vấn để bài giảng"`) and a multi-run `PARAGRAPH` with `[InlineRun("khái niệm "), InlineRun("phồn thực", italic=True), InlineRun(" trong văn hóa")]`.
  - Calls `normalize_document(doc, preserve_verbatim=True)` and asserts: `"ừm"`, `"và và"`, `"vấn để"`, `"bài giảng"` remain untouched verbatim (no lexicon auto-load, no filler/stutter/OCR rewrite), zero-width `\u200b` is removed, and `"phồn thực"` stays lowercase.
  - Builds a second multi-run `PARAGRAPH` and calls `normalize_document(doc2, mode="asr", preserve_verbatim=False, use_default_lexicon=False)`: asserts first run is capitalized (`"Khái niệm "`) while second and third runs stay lowercase (`"phồn thực"`, `" trong văn hóa"`).

- [ ] **Step 2: Run tests to verify failure**

Run: `pytest tests/test_studio_rolling_audio_vn12.py -k "zero_width or preserve_verbatim" -v`
Expected: FAIL (`TypeError: unexpected keyword argument 'preserve_verbatim'` and `\u200b` still in filename).

- [ ] **Step 3: Implement fixes in `src/karius_academic_system/studio/core/normalizer.py`**

Implement:
- Strip `[\ufeff\u200b-\u200d\u2060]` inside `normalize_v6_filename()`.
- Add `preserve_verbatim: bool = False` and `capitalize_start: bool = True` to `normalize_text()`. When `preserve_verbatim=True`: skip `_BROKEN_COMMA_RX`, `VIETNAMESE_OCR_FIXES`, `_ASR_FILLER_RX`, `_STUTTER_RX`, and auto-capitalization; still apply NFC, control/zero-width removal, `map_symbol_pua`, `dehyphenate_lines`, whitespace/punctuation spacing, and any explicitly passed `lexicon` / `custom_replacements`.
- Add `preserve_verbatim: bool = False` to `normalize_document()`: when `preserve_verbatim=True`, do NOT auto-load default on-disk `PersonalLexicon` (`eff_lex = lexicon`), and pass `preserve_verbatim=True` down to `normalize_text()`.
- Fix multi-run loop in `normalize_document()`: pass `capitalize_start=(idx == 0)` to `normalize_text()` so non-first runs are never auto-capitalized.

- [ ] **Step 4: Run Task 3 tests, ruff, and mypy**

Run: `pytest tests/test_studio_rolling_audio_vn12.py -v && ruff check src/karius_academic_system/studio/core/normalizer.py && mypy src/karius_academic_system/studio/core/normalizer.py`
Expected: PASS (0 errors).

- [ ] **Step 5: Commit Task 3**

```bash
git add src/karius_academic_system/studio/core/normalizer.py tests/test_studio_rolling_audio_vn12.py
git commit -m "fix(studio): strip zero-width chars, add strict preserve_verbatim mode, and fix multi-run casing"
```

---

### Task 4: Time-Windowed Audio Pipeline & Rolling Audio Lifecycle (`transcriber.py`, `studio.py`, `project.py`)

**Files:**
- Modify: `src/karius_academic_system/studio/audio/transcriber.py:391-554`
- Modify: `src/karius_academic_system/studio/pipelines/studio.py:377-607`
- Modify: `src/karius_academic_system/studio/pipelines/project.py:87-685`
- Modify: `tests/test_studio_rolling_audio_vn12.py`

**Interfaces:**
- Consumes: `analyze_audio_file`, `plan_audio_chunks`, `slice_audio_chunks` (Task 1); `DOCX_THEMES["standard_vn_12"]`, `build_docx`, `verify_docx` (Task 2); `normalize_document(..., preserve_verbatim=...)` (Task 3).
- Produces:
  - `transcribe_audio_file(..., start_sec: Optional[float] = None, end_sec: Optional[float] = None, preserve_verbatim: bool = False)` slicing `[start_sec, end_sec]` and shifting output segment timestamps by `+start_sec`.
  - `ingest_to_canonical(..., start_sec: Optional[float] = None, end_sec: Optional[float] = None, preserve_verbatim: bool = False)` and `run_studio_pipeline(..., start_sec: Optional[float] = None, end_sec: Optional[float] = None, preserve_verbatim: bool = False)`.
  - `StudioTaskItem` fields: `start_sec: Optional[float] = None`, `end_sec: Optional[float] = None`, `confirmed: bool = False`, `char_count: int = 0`.
  - `StudioProject.progress_summary()` including `"awaiting_confirmation": int`.
  - `StudioProjectManager.create_rolling_audio_project(name: str, source_path: Path, *, max_unit_sec: float = 900.0, output_dir: Optional[Path] = None, formats: Sequence[str] = ("docx", "json"), engine: str = "auto", docx_preset: str = "standard_vn_12", drive_folder_id: str = "") -> StudioProject`.
  - `StudioProjectManager.slice_unit_audio(project_id: str, item_id: str, *, max_subchunk_sec: float = 240.0, output_format: str = "aac", out_dir: Optional[Path] = None) -> List[Dict[str, Any]]`.
  - `StudioProjectManager.record_unit_document(project_id: str, item_id: str, doc: CanonicalDocument, *, preserve_verbatim: bool = True, upload_to_drive: bool = False, drive_units_folder_id: str = "") -> Dict[str, Any]`.
  - `StudioProjectManager.confirm_unit(project_id: str, item_id: str) -> StudioProject`.
  - `StudioProjectManager.split_audio_unit(project_id: str, item_id: str, split_at_sec: float) -> StudioProject`.
  - Updated `StudioProjectManager.merge_units(project_id: str, item_id_a: str, item_id_b: str) -> StudioProject` handling both pending and post-transcription units cleanly.
  - Updated `StudioProjectManager.run_project(..., step_by_step: bool = False)` pausing after 1 unit in `awaiting_confirmation` when `step_by_step=True`.
  - Updated `StudioProjectManager.merge_project_documents(project: StudioProject, *, formats: Optional[Sequence[str]] = None, require_all_confirmed: bool = False, add_unit_headings: bool = True, metadata_override: Optional[DocumentMetadata] = None) -> Dict[str, Any]` propagating shared metadata, stripping `unit_only` / `continuation_heading` blocks, and returning `content_chars_master`, `content_chars_units_sum`, `char_retention_ratio`, `raw_total_chars`.

- [ ] **Step 1: Write failing tests for Task 4 in `tests/test_studio_rolling_audio_vn12.py`**

Add tests:
- `test_rolling_audio_full_lifecycle_confirm_and_lossless_merge`:
  - Creates a synthetic ADTS file (~12s), calls `mgr.create_rolling_audio_project("Bai Giang Test", adts_p, max_unit_sec=6.0)` -> asserts 2 units (`unit_01`, `unit_02`) with `start_sec`/`end_sec` and `docx_preset == "standard_vn_12"`.
  - Calls `mgr.slice_unit_audio(proj.project_id, "unit_01", max_subchunk_sec=3.0, output_format="aac")` -> asserts 2 `.aac` sub-chunk files with offsets.
  - Records `CanonicalDocument` for `unit_01` (with `authors=["GV A"]`, `organization="ĐHQGHN"`, `unit_only` callout, `HEADING_1`, `TRANSCRIPT_TURN`) and `unit_02` (with `continuation_heading=True` `HEADING_1`, `unit_only` callout, `TRANSCRIPT_TURN`) via `record_unit_document(...)`.
  - Asserts `progress_summary()["awaiting_confirmation"] == 2` and `pending == 0`.
  - Calls `confirm_unit` on both -> `completed == 2`, `confirmed == True`.
  - Calls `merge_project_documents(proj, require_all_confirmed=True, add_unit_headings=False)` -> asserts `res["char_retention_ratio"] == 1.0`, `res["content_chars_master"] == res["content_chars_units_sum"]`, master `.docx` passes `verify_docx()` with `has_numbering is True` and `colors_used == ["000000"]`, master `CanonicalDocument` omits `unit_only` & `continuation_heading` blocks and preserves `authors == ["GV A"]` & `organization == "ĐHQGHN"`.
- `test_post_transcription_split_and_merge_preserve_ir_and_stable_ids`:
  - Creates 3-unit project, records & confirms `unit_01`, records `unit_02` (with turns at `t=6.0s` and `t=9.5s`) and `unit_03` (`pending`).
  - Calls `split_audio_unit(pid, "unit_02", split_at_sec=8.0)`: asserts `unit_01` keeps `item_id == "unit_01"` and `status == "completed"`, `unit_02` splits into `unit_02a` and `unit_02b` (both `awaiting_confirmation`), both have regenerated `.docx` files, `unit_02b` carries continuation `HEADING_1` (`metadata["continuation_heading"] == True`), and total content chars across `unit_02a` + `unit_02b` equals original `unit_02` content chars.
  - Calls `merge_units(pid, "unit_02a", "unit_02b")`: asserts both IRs merge back losslessly without duplicate continuation heading.
- `test_mixed_state_merge_rejected_and_unconfirmed_master_merge_blocked`:
  - Attempts `merge_units` on a `completed` unit and an adjacent `pending` unit -> asserts `ValueError` and checkpoint unchanged.
  - Attempts `merge_project_documents(proj, require_all_confirmed=True)` while a unit is still `awaiting_confirmation` -> asserts `ValueError` mentioning the unconfirmed `item_id`.
- `test_run_project_step_by_step_and_time_window_offset`:
  - Calls `mgr.run_project(pid, step_by_step=True)` on a 2-unit `rolling_audio` project (using `engine="vad_only"` or mock) -> asserts only `unit_01` runs, ends in `status="awaiting_confirmation"`, `unit_02` stays `pending`, and running `transcribe_audio_file(..., start_sec=5.0, end_sec=10.0, engine="vad_only")` produces segments with `start_sec >= 5.0`.

- [ ] **Step 2: Run tests to verify failure**

Run: `pytest tests/test_studio_rolling_audio_vn12.py -k "rolling_audio or split_and_merge or mixed_state or step_by_step" -v`
Expected: FAIL (`AttributeError: 'StudioProjectManager' object has no attribute 'create_rolling_audio_project'`).

- [ ] **Step 3: Implement Task 4 across `transcriber.py`, `studio.py`, and `project.py`**

Implement:
- `transcriber.py`: add optional `start_sec`, `end_sec`, `preserve_verbatim` to `transcribe_audio_file()`; when window is provided, slice `[start_sec, end_sec]` before transcription, shift all returned segment `start_sec`/`end_sec` by `+window_start`, and pass `preserve_verbatim` into `normalize_document()`.
- `studio.py`: pass `start_sec`, `end_sec`, `preserve_verbatim` through `ingest_to_canonical()` and `run_studio_pipeline()`.
- `project.py`:
  - Extend `StudioTaskItem` (`start_sec`, `end_sec`, `confirmed`, `char_count`) and `StudioProject.progress_summary()` (`awaiting_confirmation`).
  - Add `create_rolling_audio_project`, `slice_unit_audio`, `record_unit_document`, `confirm_unit`, `split_audio_unit`.
  - Upgrade `merge_units` for both `start_sec`/`end_sec` and `page_from`/`page_to`, supporting pending+pending and transcribed+transcribed while rejecting mixed states.
  - Upgrade `run_project` with `step_by_step: bool = False` and passing `start_sec`/`end_sec` for audio units.
  - Upgrade `merge_project_documents` with `require_all_confirmed`, `add_unit_headings`, `metadata_override`, framing-block filtering (`unit_only` / `continuation_heading`), and content character retention audit (`content_chars_master`, `content_chars_units_sum`, `char_retention_ratio`, `raw_total_chars`).

- [ ] **Step 4: Run Task 4 tests, existing tests, ruff, and mypy**

Run: `pytest tests/test_studio_rolling_audio_vn12.py tests/test_v290_digitizer_studio_complete.py -q && ruff check src/karius_academic_system/studio && mypy src/karius_academic_system/studio`
Expected: PASS (0 errors).

- [ ] **Step 5: Commit Task 4**

```bash
git add src/karius_academic_system/studio/audio/transcriber.py src/karius_academic_system/studio/pipelines/studio.py src/karius_academic_system/studio/pipelines/project.py tests/test_studio_rolling_audio_vn12.py
git commit -m "feat(studio): add rolling_audio lifecycle with confirmation gates, lossless split/merge, and char retention audit"
```

---

### Task 5: Studio CLI Commands & Full KAS Quality Verification (`cli.py`)

**Files:**
- Modify: `src/karius_academic_system/studio/cli.py:259-545`
- Modify: `tests/test_studio_rolling_audio_vn12.py`

**Interfaces:**
- Consumes: `StudioProjectManager` methods from Task 4, `DOCX_THEMES` from Task 2, `ingest_to_canonical` from `studio/pipelines/studio.py`.
- Produces: CLI subcommands on `kas studio`:
  - `rolling-audio` (`cuon-chieu-am-thanh`): `input`, `--title`, `--out-dir`, `--max-unit-sec` (default `900`), `--formats` (default `docx,json`), `--preset` (default `standard_vn_12`), `--engine`, `--drive-folder-id`, `--plan-only`, `--auto-continue`.
  - `slice-unit` (`cat-don-vi`): `project_id`, `item_id`, `--max-subchunk-sec` (default `240`), `--output-format` (default `aac`), `--out-dir`.
  - `record-unit` (`ghi-nhan-don-vi`): `project_id`, `item_id`, `doc_input`, `--no-verbatim`, `--upload-drive`, `--drive-units-folder-id`.
  - `confirm-unit` (`xac-nhan-don-vi`): `project_id`, `item_id`.
  - `split-unit` (`chia-don-vi`): `project_id`, `item_id`, `--at-page` / `--at-sec`.
  - `merge-units` (`gop-don-vi`): `project_id`, `item_id_a`, `item_id_b`.
  - `merge-project` (`tong-hop-du-an`): `project_id`, `--formats`, `--require-confirmed`, `--no-unit-headings`.

- [ ] **Step 1: Write failing CLI tests in `tests/test_studio_rolling_audio_vn12.py`**

Add `test_cli_rolling_audio_end_to_end` using `main([...])` with isolated `KAS_DATA_DIR`:
- Runs `rolling-audio <adts> --plan-only --max-unit-sec 6 --preset standard_vn_12` -> exit 0, JSON contains `project_id` and 2 items.
- Runs `slice-unit <pid> unit_01 --max-subchunk-sec 3` -> exit 0, JSON lists sliced `.aac` files.
- Runs `record-unit <pid> unit_01 <md_or_ir_file>` and `record-unit <pid> unit_02 <md_or_ir_file>` -> exit 0, status `awaiting_confirmation`.
- Runs `confirm-unit <pid> unit_01` and `confirm-unit <pid> unit_02` -> exit 0, status `completed`.
- Runs `merge-project <pid> --require-confirmed --no-unit-headings` -> exit 0, `char_retention_ratio == 1.0`.

- [ ] **Step 2: Run CLI test to verify failure**

Run: `pytest tests/test_studio_rolling_audio_vn12.py::test_cli_rolling_audio_end_to_end -v`
Expected: FAIL (`invalid choice: 'rolling-audio'`).

- [ ] **Step 3: Implement CLI subcommands in `src/karius_academic_system/studio/cli.py`**

Add command handlers `_cmd_rolling_audio`, `_cmd_slice_unit`, `_cmd_record_unit`, `_cmd_confirm_unit`, `_cmd_split_unit`, `_cmd_merge_units`, `_cmd_merge_project` and register parsers in `build_parser()`. Ensure `--preset` automatically picks up `standard_vn_12` from `sorted(DOCX_THEMES.keys())`.

- [ ] **Step 4: Run full KAS verification suite**

Run:
```bash
pytest tests/test_studio_rolling_audio_vn12.py -v
uv run --with pytest --with pillow --with openpyxl pytest tests/test_studio_rolling_audio_vn12.py tests/test_v290_digitizer_studio_complete.py tests/test_digitizer.py -q
ruff check src tests packaging
mypy src
python3 packaging/sync_version.py --check
```
Expected: All tests PASS, 0 ruff errors, 0 mypy errors across 100% of `src/`, `[OK]` from `sync_version.py`.

- [ ] **Step 5: Commit Task 5**

```bash
git add src/karius_academic_system/studio/cli.py tests/test_studio_rolling_audio_vn12.py
git commit -m "feat(studio): expose rolling-audio lifecycle subcommands in kas studio CLI"
```

---

### Task 6: Live Lecture Digitization Bootstrap & Unit 01 Execution (Interactive Checkpoint Flow)

**Files:**
- Local workspace: `/tmp/kas_lecture_work/` (checkpoint JSON, sliced `.aac` sub-chunks, unit `.kasdoc.json`, unit `.docx`)
- Google Drive target: new subfolder inside `Số hóa bài giảng/` (`1uo64VOcikKgqPqPZs7tKZ7bjqGLvXqpK`) with `01_Don_Vi_Noi_Dung_DOCX/`, `02_Ban_Tong_Hop_Hoan_Chinh/`, `03_Ma_Nguon_Chuong_Trinh_Con/`

**Interfaces:**
- Consumes: `analyze_audio_file`, `StudioProjectManager`, `initialize_project_drive_folders`, `upload_or_update_drive_file`, `verify_docx`, `audit_canonical_document` (Tasks 1–5).

- [ ] **Step 1: Install `ffmpeg` and run silence analysis on `/tmp/source_audio.m4a`**

Run: `sudo apt-get update -qq && sudo apt-get install -y -qq ffmpeg && ffmpeg -version | head -n 1`
Then initialize the `rolling_audio` project via `StudioProjectManager.create_rolling_audio_project(..., max_unit_sec=900.0, formats=("docx", "json"), docx_preset="standard_vn_12")` on `/tmp/source_audio.m4a`, producing ~8 silence-aligned units covering `00:00:00` → `01:58:52`.

- [ ] **Step 2: Slice Unit 01 into ~3–4 minute silence-aligned `.aac` sub-chunks and transcribe Unit 01 verbatim**

Call `slice_unit_audio(pid, "unit_01", max_subchunk_sec=240.0, output_format="aac")`. Listen to every sub-chunk sequentially via `view_file`, transcribing 100% verbatim with `[HH:MM:SS]` timestamps, exact speaker labels (`Giảng viên:`, `Sinh viên (...):`), multilingual terms preserved, and logical heading hierarchy (`H1`/`H2`/`H3`). Identify exact course/lecture title from the opening minutes.

- [ ] **Step 3: Initialize Google Drive output folder, export Unit 01 `.docx` (`standard_vn_12`), verify QA, upload, and STOP for user confirmation**

Call `initialize_project_drive_folders("1uo64VOcikKgqPqPZs7tKZ7bjqGLvXqpK", <course_folder_name>)`, then `record_unit_document(pid, "unit_01", doc_u1, preserve_verbatim=True, upload_to_drive=True, drive_units_folder_id=folders["units_id"])`.
Bookmark the Drive folder/file URL artifact (`UserFacing: true`).
Present the full Unit 01 report (time range, headings, exact char/word/turn counts, QA score, `verify_docx` result, Drive link) plus the full 8-unit plan table, and **STOP and wait for user confirmation** before processing Unit 02 (and repeat the confirmation gate after every subsequent unit until final confirmation triggers `merge_project_documents(..., require_all_confirmed=True, add_unit_headings=False)` + upload of master `.docx` and KAS source zip).

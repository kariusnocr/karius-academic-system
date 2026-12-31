# Platform-Neutral Tool Interface Contract

## Purpose
Define behaviors the agent needs without prescribing tool names, APIs, protocols or vendors.

## Logical operations

| Operation | Input concept | Output concept | Side effect |
|---|---|---|---|
| inspect asset | asset reference | metadata, type, size, access | none |
| read asset | asset reference, bounded range | bytes/text/rendered content | none |
| preflight probe | source reference, explicit args, saved profile | probe summary, predicted genre, `2-5` enum-locked questions (`PreflightQuestionnaire`) | none |
| preflight elicit | `PreflightQuestionnaire` | user-selected `option_id` values compiled to pipeline options | none |
| classify genre | `CanonicalDocument` or source hint | `ContentGenre` (8 genres) or `AudioGenre` (6 genres) profile | none |
| render media | asset, page/time/region | image/audio/video view | temporary output |
| extract text | asset/region, language hints | text blocks, order, locators, engine metadata | job artifacts |
| transcribe audio | audio range, `AudioGenreProfile`, language (`auto` / ISO-639-1) | segments, timestamps, detected language, speaker roles, confidence, `needs_review` | job artifacts |
| web distill | URL, `WebBrowseOptions` (`outline`/`read_section`/`follow_link`/`search_academic`) | distilled Markdown/outline, numbered links, token count, IPI flags | optional cache write |
| estimate budget | text/source, `TokenBudgetPolicy` (`verbosity`, `max_context_tokens`, `max_session_tokens`) | estimated tokens, compact payload, circuit-breaker status | optional local ledger write |
| write artifact | path/name, bytes/content | confirmed output reference | file creation |
| validate IR | IR object/file, schema | errors/warnings/report | none |
| checkpoint job | job state | durable checkpoint reference | persistent write |
| review item | source + candidate | approved/rejected/edit/defer decision | review event |
| build document | validated IR, format/options | artifact reference and structural QA verification | file creation |

## Adapter rules
- Discover host tools and their schemas before calling them.
- Map exact host tool names to these logical operations in an adapter note.
- Pass only arguments accepted by the host tool schema.
- Preserve tool-returned paths and identifiers exactly.
- Never fabricate a successful result.
- If no tool exists for an operation, mark it unavailable and use a safe fallback or stop.

## Preflight Multiple-Choice Contract (v1.1.0)
- **Single-turn constraint:** Emit at most `5` questions (`content_genre`/`audio_genre`, `lang_translate`, `output_formats`, `engine_tier`, `privacy_post`) in one structured payload.
- **Static enum lock:** Every `question_id` and `option_id` MUST belong to a static contract allowlist; file contents MUST NEVER generate dynamic options or elevate privileges.
- **Channel portability:** The same `PreflightQuestionnaire` structure maps to MCP `elicitation/create` (flat JSON Schema), AI Host native choice UI / shorthand (`1A 2D 3A,B` or `OK`), interactive CLI, and saved named profiles.
- **Safe defaults:** `allow_cloud_egress=true`, `allow_web_egress=true`, and destructive `dry_run=false` MUST NEVER be marked `recommended=true`.

## Web-to-Markdown Distillation Contract (v1.1.0)
- Default `allow_web_egress=false` (explicit opt-in required).
- Validate every redirect hop against private/loopback/link-local IP ranges (Redirect-SSRF protection) and enforce `max_redirects <= 5`.
- Prefer `web_cache`, `/llms.txt`, and W1 scholarly APIs (`openalex`, `arxiv`, `crossref`, `europepmc`, `wikipedia`) before full HTML fetches.
- Strip hidden DOM elements (`display:none`, `visibility:hidden`, `opacity:0`, `font-size:0`, `aria-hidden="true"`) prior to Markdown distillation, scan for Indirect Prompt Injection (IPI), and fence all returned web text as untrusted data.
- Enforce `max_tokens` truncation and support `outline` -> `read_section` / `focus_query` Zoom-In navigation.

## Content & Audio Genre Contract (v1.1.0)
- **8 Content Genres:** `stem_paper_thesis`, `humanities_monograph`, `textbook_courseware`, `legal_administrative`, `literary_archival_poetry`, `tabular_dataset_report`, `code_notebook_spec`, `multimedia_transcript_dossier`.
- **6 Audio Genres:** `lecture`, `seminar_qa`, `interview_fieldwork`, `conference_panel`, `podcast_audiobook`, `oral_history_archival` (supporting `99+` languages, per-segment language detection, code-switching, optional PII anonymization, and low-confidence `needs_review` flagging).

## Token Budget & FinOps Contract (v1.1.0)
- Support `verbosity` modes (`compact`, `standard`, `full`) with `compact` recommended by default for agent tool responses.
- Bound returned context with `max_context_tokens` and `max_tool_output_tokens`, returning stable URI handles when payloads are truncated.
- Preserve deterministic key ordering (`prefix_stable_ordering=true`) to maximize host prompt-cache reuse.
- Support optional `max_session_tokens` circuit breaking and `offline_only=true` zero-cloud-token execution.

## Suggested adapter metadata
An adapter may document:
- host/platform name and version;
- actual tool identifiers and schemas;
- supported file types and size limits;
- local vs remote processing;
- language/model coverage;
- output location and permission model;
- known limitations and tested version/date.

Adapters are optional. The core skill pack must remain usable without them.

## Additional optional capabilities in 2.3 / v1.1.0
- `language.identify`: identify language/script at document, region or block level.
- `genre.classify`: infer one of the 8 `ContentGenre` or 6 `AudioGenre` profiles.
- `preflight.probe`: fast read-only source probe (`< 150 ms`, 0 LLM tokens) and enum-locked `PreflightQuestionnaire` builder (`preflight.build`).
- `web.browse`: SSRF-safe, hidden-DOM-filtered W0/W1 web-to-Markdown distillation (`outline`, `read_section`, `follow_link`, `search_academic`, `web.distill`) under a strict token cap.
- `token.budget`: estimate token counts, compress tool responses, pack 3-stage zoom-in context, and enforce session token ceilings.
- `table.extract`: return cells, coordinates, spans, headers and units.
- `formula.extract`: return math markup with source evidence.
- `privacy.inspect`: identify candidate sensitive regions.
- `privacy.redact`: create and verify a redacted derivative.
- `evaluation.score`: compare extraction to approved ground truth using documented normalization.

These are logical capability labels only. Map them to actual host tools; never call them by name unless the host exposes a matching tool.

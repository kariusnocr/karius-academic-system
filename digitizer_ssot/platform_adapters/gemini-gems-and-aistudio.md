# Platform Adapter: Google Gemini (Gems, AI Studio, Gemini CLI & File Upload)

- **Priority:** P0 (Primary Channel 2 & Channel 4 target per ADR-016 & ADR-019)
- **Recommended Editions:** `Compact` (`8 skills` — Gems / tight file limit) or `Advanced` (`20 skills` with progressive loading — AI Studio / Gemini CLI)
- **Prompt Modes:** `KAS-Lite.txt` (Gem system instruction ≤2,000 chars) + attached `KAS_Master_Prompt_v1.4.0.md` or `KAS_Agent_Starter_Bundle_v1.4.0.zip`
- **Gemini CLI MCP:** `python3 python_mcp_hub/connect.py install --platform gemini-cli` (`~/.gemini/settings.json`)

## Capability Mapping
| Logical operation | Gemini Host Mechanism | Constraints & Fallback |
| :--- | :--- | :--- |
| inspect asset | Multimodal file attachment (PDF, image, audio, video, Google Drive link) | Large books >100 pages: chunk by TOC into units (`unit_01..unit_NN`) |
| extract text / HTR / ASR | Native Gemini multimodal vision & audio understanding | Enforce Faithful Preservation (`FPR >= 99%`); mark uncertain handwriting `[?guess]` |
| adaptive obstacle diagnostics | 9-code obstacle diagnostics (`<= 3` materially distinct strategies) | Separate technical errors (`TECHNICAL_FILE_LIMIT`) from missing context or host limits; never fabricate uninspected content |
| run helper subprogram | Gemini Code Execution / Python sandbox (when enabled) | If sandbox unavailable, emit clean runnable Python subprogram block for user to save |
| preserve source snapshot | Emit `04_source_code_snapshot/` files in output ZIP or structured code blocks | Strip secrets/personal paths with `SnapshotRedactor`; respect `excluded_from_self_evolution` |

## Setup Checklist
1. Paste `dist/digitizer_releases/prompts/text/KAS-Lite.txt` into Gem Instructions (or `KAS-Faithful-Standard.txt` in AI Studio System Instructions).
2. Attach `KAS_Master_Prompt_v1.4.0.docx` / `.md` or `kas-digitizer-studio-compact-1.4.0.zip` as Gem Knowledge.
3. Attach source files (PDF/scan/audio) and confirm token budget + unit plan before full generation.

# Platform Adapter: Google Gemini (Gems, AI Studio & File Upload)

- **Priority:** P0 (Primary Channel 2 & Channel 4 target per ADR-016 & ADR-017)
- **Recommended Editions:** `Compact` (8 skills — Gems / tight file limit) or `Advanced` (98 skills with progressive loading — AI Studio / Workspace)
- **Prompt Modes:** `KAS-Lite.txt` (Gem system instruction ≤2,000 chars) + attached `KAS_Master_Prompt_v1.3.1.md` or `KAS_Agent_Starter_Bundle_v1.3.1.zip`

## Capability Mapping
| Logical operation | Gemini Host Mechanism | Constraints & Fallback |
| :--- | :--- | :--- |
| inspect asset | Multimodal file attachment (PDF, image, audio, video, Google Drive link) | Large books >100 pages: chunk by TOC into units (`unit_01..unit_NN`) |
| extract text / HTR / ASR | Native Gemini multimodal vision & audio understanding | Enforce Faithful Preservation (`FPR >= 99%`); mark uncertain handwriting `[?guess]` |
| adaptive obstacle & media v2.0 | 9-code obstacle diagnostics (`<= 3` materially distinct strategies) + 6 Stage 2 fail-closed gates | Never assume explicitness from `18+` label; keep `adult_labeled` media `LOCAL_ONLY` unless explicitly consented for Stage-2-passed medical/artistic study |
| run helper subprogram | Gemini Code Execution / Python sandbox (when enabled) | If sandbox unavailable, emit clean runnable Python subprogram block for user to save |
| preserve source snapshot | Emit `04_source_code_snapshot/` files in output ZIP or structured code blocks | Strip secrets/personal paths; exclude `adult_labeled` media from `05_evolution_packet/` |

## Setup Checklist
1. Paste `dist/digitizer_releases/prompts/text/KAS-Lite.txt` into Gem Instructions (or `KAS-Faithful-Standard.txt` in AI Studio System Instructions).
2. Attach `KAS_Master_Prompt_v1.3.1.docx` / `.md` or `kas-digitizer-studio-compact-1.3.1.zip` as Gem Knowledge.
3. Attach source files (PDF/scan/audio) and confirm token budget + unit plan before full generation.

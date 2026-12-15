# Platform Adapter: OpenAI ChatGPT (Custom GPTs, Projects, Code Interpreter & Actions)

- **Priority:** P1 (Channel 2 & Channel 4 target per ADR-016 & ADR-017)
- **Recommended Editions:** `Compact` (8 skills — Custom GPT ≤20 knowledge files) or `Advanced` (97 skills — ChatGPT Projects / Codex)
- **Prompt Modes:** `KAS-Faithful-Standard.txt` (Instructions) + `KAS_Agent_Starter_Bundle_v1.3.0.zip` (Knowledge/Upload)

## Capability Mapping
| Logical operation | ChatGPT Host Mechanism | Constraints & Fallback |
| :--- | :--- | :--- |
| inspect & chunk source | Code Interpreter (`python` sandbox) + Vision | Extract `kas_project_bootstrap.py` from Starter Bundle to initialize `KAS-Project-Archive v1.0` |
| extract text / tables | Vision + `pypdf`/`pdfplumber`/Tesseract inside sandbox | Escalate low-confidence pages/handwriting to Vision; verify `FPR` with `kas_project_bootstrap.py check-fpr` |
| adaptive & media v2.0 | 9 obstacle codes, `<= 3` distinct strategies, Stage 2 fail-closed gates + 4 scholarly profiles (`5A/5B/5C/5D`) | Separate `TECHNICAL_FILE_LIMIT` from `PLATFORM_BOUNDARY`; report exact `coverage_ratio`; never bypass host policies |
| build deliverables | Python sandbox (`python-docx`, `python-pptx`, ReportLab/LibreOffice) | Enforce Times New Roman 12pt black justified, 10-11pt tables/captions, auto TOC & footnotes |
| preserve source snapshot | `python kas_project_bootstrap.py snapshot ...` | Redact secrets; exclude `adult_labeled` media from `05_evolution_packet/` |
| local KAS bridge (opt-in) | Custom GPT Action via `openapi-kas-digitizer-action.yaml` (`v1.3.0`) | Opt-in only over authenticated HTTPS tunnel; read-only by default (`ADR-004`) |

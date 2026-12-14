# Platform Adapter: OpenAI ChatGPT (Custom GPTs, Projects, Code Interpreter & Actions)

- **Priority:** P1 (Channel 2 & Channel 4 target per ADR-016)
- **Recommended Editions:** `Compact` (Custom GPT ≤20 knowledge files) or `Normal` (ChatGPT Projects / Codex)
- **Prompt Modes:** `KAS-Faithful-Standard.txt` (Instructions) + `KAS_Agent_Starter_Bundle_v1.2.0.zip` (Knowledge/Upload)

## Capability Mapping
| Logical operation | ChatGPT Host Mechanism | Constraints & Fallback |
| :--- | :--- | :--- |
| inspect & chunk source | Code Interpreter (`python` sandbox) + Vision | Extract `kas_project_bootstrap.py` from Starter Bundle to initialize `KAS-Project-Archive v1.0` |
| extract text / tables | Vision + `pypdf`/`pdfplumber`/Tesseract inside sandbox | Escalate low-confidence pages/handwriting to Vision; verify `FPR` with `kas_project_bootstrap.py check-fpr` |
| build deliverables | Python sandbox (`python-docx`, `python-pptx`, ReportLab/LibreOffice) | Enforce Times New Roman 12pt black justified, 10-11pt tables/captions, auto TOC & footnotes |
| preserve source snapshot | `python kas_project_bootstrap.py snapshot ...` | Bundle `02_outputs/` + `03_qa_reports/` + `04_source_code_snapshot/` + `05_evolution_packet/` into downloadable ZIP |
| local KAS bridge (opt-in) | Custom GPT Action via `openapi-kas-digitizer-action.yaml` | Opt-in only over authenticated HTTPS tunnel; read-only by default (`ADR-004`) |

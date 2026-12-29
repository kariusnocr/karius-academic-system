# Platform Adapter: OpenAI ChatGPT & Codex (Custom GPTs, Projects, Codex CLI/Cloud & Actions)

- **Priority:** P0/P1 (Channel 2 & Channel 4 target per ADR-016 & ADR-019)
- **Recommended Editions:** `Compact` (`8 skills` — Custom GPT ≤20 knowledge files) or `Advanced` (`20 skills` — ChatGPT Projects / OpenAI Codex)
- **Codex MCP Setup:** `python3 python_mcp_hub/connect.py install --platform codex` (`~/.codex/config.toml` atomic TOML merge) or `--platform codex-project` (`.codex/config.toml`)
- **Prompt Modes:** `KAS-Faithful-Standard.txt` (Instructions) + `KAS_Agent_Starter_Bundle_v1.4.0.zip` (Knowledge/Upload)

## Capability Mapping
| Logical operation | ChatGPT / Codex Host Mechanism | Constraints & Fallback |
| :--- | :--- | :--- |
| inspect & chunk source | Codex workspace / Code Interpreter (`python` sandbox) + Vision | Extract `kas_project_bootstrap.py` from Starter Bundle to initialize `KAS-Project-Archive v1.0` |
| extract text / tables | Vision + `pypdf`/`pdfplumber`/Tesseract inside sandbox | Escalate low-confidence pages/handwriting to Vision; verify `FPR` with `kas_project_bootstrap.py check-fpr` |
| adaptive diagnostics | 9 obstacle codes, `<= 3` distinct strategies, honest coverage accounting | Separate `TECHNICAL_FILE_LIMIT` from `PLATFORM_BOUNDARY`; report exact `coverage_ratio`; never bypass host policies |
| build deliverables | Python sandbox (`python-docx`, `python-pptx`, ReportLab/LibreOffice) | Enforce Times New Roman 12pt black justified, 10-11pt tables/captions, auto TOC & footnotes |
| preserve source snapshot | `python kas_project_bootstrap.py snapshot ...` | Redact secrets via `SnapshotRedactor`; respect `excluded_from_self_evolution` |
| local KAS bridge (opt-in) | Custom GPT Action via `openapi-kas-digitizer-action.yaml` (`v1.4.0`) | Opt-in only over authenticated HTTPS tunnel; read-only by default (`ADR-004`) |

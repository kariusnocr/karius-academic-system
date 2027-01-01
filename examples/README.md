# KAS v2.0.x Cookbook & Runnable Examples

Four self-contained, offline-runnable Pure-Python examples demonstrating the core workflows of **Karius Academic System (KAS v2.0.x)**. Every script runs inside an isolated temporary directory without modifying your vault or requiring network access.

## Prerequisites

```bash
python -m pip install -e .
```

## Examples

| # | Script | Workflow Demonstrated |
| --- | --- | --- |
| 1 | `examples/01_stem_omml_thesis.py` | STEM paper/thesis genre classification, NFC-safe formula masking, bidirectional LaTeX -> Word OMML & HTML5 MathML, FormulaQA, and `.docx` export with native `<m:oMath>` |
| 2 | `examples/02_humanities_bilingual.py` | Humanities monograph genre, `AcademicGlossary` longest-match locking, structure-preserving bilingual side-by-side IR translation, and Markdown export |
| 3 | `examples/03_multilingual_audio_preflight.py` | Adaptive Preflight Multiple-Choice Protocol (`< 150 ms`), shorthand parsing (`1A 2D`), MCP Elicitation JSON Schema, and 6 Multilingual Audio Genre profiles (`interview_fieldwork`, `conference_panel`) |
| 4 | `examples/04_zotero_web_token_budget.py` | Read-only Zotero 7 EAV bridge import (`dry_run=True`), offline HTML-to-Markdown distillation with Hidden-DOM IPI stripping, and 8-Layer `TokenBudgetPolicy` / `TokenLedger` compression |

## Run All Examples

```bash
python examples/01_stem_omml_thesis.py
python examples/02_humanities_bilingual.py
python examples/03_multilingual_audio_preflight.py
python examples/04_zotero_web_token_budget.py
```

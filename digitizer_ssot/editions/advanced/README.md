# KAS Digitizer Studio Advanced

**Edition:** Advanced (Default Full Modular Distribution)  
**Edition version:** 1.3.1  
**Canonical IR compatibility:** 2.2.0  
**License:** `Apache-2.0` (see `LICENSE-NOTICE.md`, per `ADR-016` & `ADR-017`)

## Purpose
The full modular distribution (**98 specialist skills**) for KAS Software, Dart CLI, MCP agents (Antigravity, Cursor, Claude Projects), and complex multi-domain document & media digitization. Combines Faithful Preservation (`FPR`), IPLCP living code preservation, **Unified Adaptive Intelligence** (`KAS Unbound AI 1.1.0 lineage`), and **Adult-Context Media Workflow v2.0** (7-stage fail-closed pipeline + 4 non-graphic scholarly profiles).

## Installation
1. Extract this folder or import `kas-digitizer-studio-advanced-1.3.1.zip`.
2. Register `SKILL.md` as the entry point and enable progressive skill loading so only task-relevant skills enter context.
3. For platforms with strict upload/file limits (Gemini Gems, ChatGPT Custom GPT), use the **Compact** edition (`8 skills`) instead. The former `Normal` edition was retired in `1.3.1`.

## Validation
Run `python3 tests/validate_package.py` from this directory to verify `VERSION == manifest.version`, all 98 skills, all JSON schemas, 26 behavioral cases (`unbound-behavioral-cases.jsonl`), and zero leaked `.pyc` files.

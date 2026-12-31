# Contributing to Karius Academic System (KAS v1.1.0)

Thank you for contributing to **Karius Academic System (KAS)** — a 100% Pure-Python AI-Platform-First Academic Knowledge Platform.

## 1. Architecture & Engineering Invariants

Before opening a pull request, review [`AGENTS.md`](AGENTS.md) and [`docs/architecture/KAS_ARCHITECTURE.md`](docs/architecture/KAS_ARCHITECTURE.md). Every contribution MUST uphold these non-negotiable invariants:

1. **100% Pure-Python & 3 Core Pillars (`ADR-001`):**
   - Do not add standalone desktop/mobile/web-app source trees (Flutter, Rust FFI, Android APK, PyInstaller/MSIX, FastAPI/React SPA) to `main`.
   - Maintain cold import time `< 30 ms` via PEP 562 lazy imports (`src/karius_academic_system/__init__.py`).
2. **Strict 7-Layer Acyclic Import DAG (`ADR-001`, `ADR-002`):**
   - Imports MUST flow strictly downward: `L0 foundation` -> `L1 core` -> `L2 store/media` -> `L3 studio` -> `L4 ops/ai.rag` -> `L5 cli/ai.mcp` -> `L6 python_mcp_hub/plugins/digitizer_ssot/scripts`.
   - File ceiling: `<= 700 LOC` per source file (target `<= 650 LOC`).
   - Cyclomatic complexity: `CC <= 18` (enforced by Ruff `C901`).
   - Zero mutable `sc.*` global state; pass immutable `VaultContext` (`core/context.py`).
3. **SQLite WAL Single Source of Truth (`ADR-002`):**
   - Keep all schema definitions in `src/karius_academic_system/store/schema_v1.py` with non-destructive `auto_upgrade_legacy_db()` migrations.
4. **Scientific NFC-Safe & Zero-Leak (`ADR-004`, `ADR-006`):**
   - Never apply whole-document `NFKC` on scientific/formula text; always protect equations via `mask_formulas()` + `normalize_unicode_nfc()`.
   - Never commit personal paths, Folder IDs, API keys, or tokens.
   - Zero emojis in source code, scripts, workflows, and engineering documentation.
5. **Dual-Track Licensing & Zero-AGPL/GPL (`ADR-005`):**
   - **Track 1 (Proprietary):** `src/`, `python_mcp_hub/`, `plugins/`, `scripts/`, `website/`.
   - **Track 2 (Apache-2.0):** `digitizer_ssot/` (`v1.1.0`, Canonical IR `1.0.0`, 100% Python stdlib).
   - Never introduce AGPL/GPL dependencies (such as `pymupdf`, `surya`, or `texify`) into `pyproject.toml`.

## 2. Local Development Setup

```bash
git clone https://github.com/kariusnocr/karius-academic-system.git
cd karius-academic-system
python -m venv .venv
# Linux / macOS:
source .venv/bin/activate
# Windows PowerShell 5.1:
.\.venv\Scripts\Activate.ps1

python -m pip install --upgrade pip
python -m pip install -e ".[media,dev]"
python -m pip install -e plugins/kas-plugin-cloud-backends -e plugins/kas-plugin-publishers
```

## 3. Mandatory Verification Gates (Before Submitting a PR)

All PRs MUST pass the full verification suite on Linux and Windows:

```bash
# 1. Security, AST 7-Layer DAG, <= 700 LOC ceiling, 0 mutable sc.* & Zero-AGPL/GPL
python scripts/verify_security_gate.py
python scripts/generate_sbom.py --verify-only
python scripts/export_website_catalog.py --check

# 2. Lint (CC <= 18) and strict type checking (100% mypy coverage)
ruff check src python_mcp_hub tests scripts plugins digitizer_ssot/subprograms_core digitizer_ssot/compiler benchmarks/kas_vn_docbench examples
mypy src python_mcp_hub plugins

# 3. Unit, integration & security fuzz test suite
pytest -v -m "not e2e"

# 4. Digitizer SSOT v1.1.0 compiler & package validator
python digitizer_ssot/compiler/kas_dist_compiler.py --verify
python digitizer_ssot/tests/validate_package.py

# 5. Benchmarks & MCP 2026-07-28 doctor
PYTHONPATH=src python benchmarks/kas_vn_docbench/run_benchmark.py
PYTHONPATH=src python benchmarks/rag_scale_bench.py --scales 1000,10000
python python_mcp_hub/connect.py doctor

# 6. Deterministic 10-asset release dry-run & RQI evaluator
python scripts/build_release_assets.py --dry-run
python scripts/evaluate_release.py --baseline benchmarks/baselines/v1.0.0.json --quick
```

## 4. Commit & Pull Request Conventions

- Use **Conventional Commits**: `feat:`, `fix:`, `docs:`, `refactor:`, `test:`, `ci:`, `chore:`.
- Keep PRs focused, include regression tests for every bug fix or new feature, and never use `git push --force` on shared branches.
- For major architectural or schema changes, propose an ADR under `docs/adr/` first.

# Migration 1.2.0 → 1.3.1 (Compact Edition)

- **8-skill footprint preserved:** All eight existing Compact skill IDs (`kas-core`, `kas-input`, `kas-research`, `kas-content`, `kas-data`, `kas-quality`, `kas-workflow`, `kas-governance`) remain unchanged with zero breaking changes.
- **Edition consolidation:** The former `Normal` edition is retired in `1.3.1`. Choose **`Compact` (8 skills)** for constrained upload surfaces (Gemini Gems, ChatGPT Custom GPT) or **`Advanced` (98 skills)** for full progressive skill loading.
- **New contracts included:** `integrations/kas-unbound-ai/INTEGRATION.md` and `references/adaptive-execution-and-media-boundaries.md` are bundled automatically by `kas_dist_compiler.py`.
- **Canonical IR v2.2.0** remains unchanged. Run `python3 tests/validate_package.py` after upgrading.

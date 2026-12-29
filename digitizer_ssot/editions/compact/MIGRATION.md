# Migration Guide — KAS Digitizer Studio Compact (`v1.0.0` Genesis)

- Compact preserves its strict **8-skill ceiling** (`kas-core`, `kas-input`, `kas-research`, `kas-content`, `kas-data`, `kas-quality`, `kas-workflow`, `kas-governance`) for platforms with file-count limits such as Gemini Gems and ChatGPT Custom GPTs.
- **Bundled contracts:** `integrations/adaptive-intelligence/INTEGRATION.md` and `references/adaptive-execution-and-media-boundaries.md` are automatically packaged by `kas_dist_compiler.py`.
- Re-verify any package with `python3 tests/validate_package.py`.

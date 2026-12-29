# Rule 03 — MCP `2026-07-28`, Multi-Platform AI Connectors & SSOT (`ADR-003`, `ADR-005`)

1. **Supported AI Platforms:** Keep first-class auto-discovery and atomic config merge (`.bak` backup + temp-file `os.replace`) for **Antigravity**, **OpenAI Codex** (TOML via `tomllib`), **Claude Code** (user `~/.claude.json` & project `.mcp.json`), **Claude Desktop**, **Cursor**, **Gemini CLI**, and **Windsurf**.
2. **Zero-Bypass 3-Layer MCP Defense (`ADR-003`):**
   - Default policy MUST remain `read_only`.
   - Every tool payload touching vault or experience content MUST wrap untrusted data in `<untrusted_vault_data>` and run 10-language + BiDi IPI detection with automatic session downgrade to `read_only`.
   - Streamable HTTP `/mcp` MUST bind to `127.0.0.1` only, validate Bearer tokens with `hmac.compare_digest`, reject `Origin: null` and non-loopback origins with `403`, and return empty `204 No Content` for notifications.
3. **Experience Resource & SSOT Discipline (`ADR-005`, `ADR-006`):** Expose sanitized lessons via MCP Resource `kas://experience/lessons` (`kas_experience_manage`). Edit skills/schemas/prompts only in `digitizer_ssot/` (`v1.0.0` / IR `1.0.0`) and verify with `python3 digitizer_ssot/compiler/kas_dist_compiler.py --verify` + `PYTHONPATH=src python3 benchmarks/kas_vn_docbench/run_benchmark.py`.

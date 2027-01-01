# KAS Plugin SDK Template & Authoring Guide (Plugin API v2.2)

Karius Academic System discovers plugins via standard Python entry points (`importlib.metadata.entry_points(group="kas.plugins")`) and optional local drop-in scripts under `~/.config/kas/plugins/`.

Plugin API `v2.2` (`KAS v2.0.0`) adds the 9th hook `register_mcp_apps()` for read-only MCP Apps sidecars while maintaining 100% backward compatibility with all existing Plugin API `v2.1` plugins (`KasPlugin.register_mcp_apps()` defaults to returning `[]`).

## 1. Plugin API v2.2 -- The 9 Standard Hooks

Subclass `karius_academic_system.core.plugins.KasPlugin` and override only the hooks your plugin implements:

| # | Hook Method | Return Type | Purpose |
| --- | --- | --- | --- |
| 1 | `register_file_parsers()` | `dict[str, Callable[[Path], str]]` | Map file extensions (`".custom"`) to pure-Python text extractors |
| 2 | `register_smart_rules()` | `list[dict[str, Any]]` | Add classification / automation rules to Smart Rules Engine |
| 3 | `register_mcp_tools()` | `list[dict[str, Any]]` | Expose MCP `2026-07-28` tools with full annotations (`readOnlyHint`, `destructiveHint`, `idempotentHint`, `openWorldHint`) |
| 4 | `register_backends()` | `dict[str, Callable[..., Any]]` | Register custom storage backends (see `kas-plugin-cloud-backends`) |
| 5 | `register_ingestors()` | `dict[str, Callable[..., Any]]` | Register custom source ingestors into `CanonicalDocument` |
| 6 | `register_rag_rerankers()` | `dict[str, Callable[..., Any]]` | Plug custom rerankers into Hybrid RAG v2 / GraphRAG |
| 7 | `register_translators()` | `dict[str, Any]` | Add structure-preserving multilingual IR translation backends |
| 8 | `register_visual_renderers()` | `dict[str, Any]` | Add academic diagram, chart, or document renderers |
| 9 | `register_mcp_apps()` | `list[McpAppDescriptor]` | Register read-only MCP Apps sidecars (`ui://kas/plugin/<slug>/<app_id>`) |

### `McpAppDescriptor` Contract

```python
@dataclass(frozen=True)
class McpAppDescriptor:
    app_uri: str           # Must start with "ui://" (recommended: "ui://kas/plugin/<slug>/<app_id>")
    title: str             # Non-empty human-readable panel title
    html_bundle_path: Path # Existing static .html file (no symlinks, no ".." path traversal)
    read_only: bool = True # Must be True; writable apps are rejected by PluginRegistry
    description: str = ""
    mime_type: str = "text/html+mcp"
```

## 2. Minimal Project Layout

```text
kas-plugin-example/
  pyproject.toml
  kas_plugin_example/
    __init__.py
    plugin.py
    assets/
      summary_panel.html
  tests/
    test_plugin.py
```

## 3. `pyproject.toml` Template

```toml
[build-system]
requires = ["setuptools>=77.0", "wheel"]
build-backend = "setuptools.build_meta"

[project]
name = "kas-plugin-example"
version = "2.0.0"
description = "Example KAS Plugin API v2.2 extension"
requires-python = ">=3.11"
dependencies = [
  "karius-academic-system>=2.0.0",
]

[project.entry-points."kas.plugins"]
kas-example = "kas_plugin_example.plugin:create_plugin"

[tool.setuptools.packages.find]
where = ["."]
include = ["kas_plugin_example*"]

[tool.setuptools.package-data]
kas_plugin_example = ["assets/*.html"]
```

## 4. `kas_plugin_example/plugin.py` Template

```python
from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Dict, List

from karius_academic_system.core.plugins import KasPlugin, McpAppDescriptor

_ASSETS_DIR = Path(__file__).resolve().parent / "assets"


def _parse_bibnote(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")


def _handle_example_status(_args: Dict[str, Any]) -> Dict[str, Any]:
    return {"ok": True, "plugin": "kas-example", "api_spec": "2.2"}


class ExampleKasPlugin(KasPlugin):
    name: str = "kas-example"
    version: str = "2.0.0"
    description: str = "Minimal template plugin demonstrating KAS Plugin API v2.2."
    author: str = "your-handle"

    def register_file_parsers(self) -> Dict[str, Callable[[Path], str]]:
        return {".bibnote": _parse_bibnote}

    def register_mcp_tools(self) -> List[Dict[str, Any]]:
        return [
            {
                "name": "kas_example_status",
                "description": "Return health and capability metadata for the example plugin.",
                "inputSchema": {
                    "type": "object",
                    "properties": {},
                    "additionalProperties": False,
                },
                "annotations": {
                    "title": "Example Plugin Status",
                    "readOnlyHint": True,
                    "destructiveHint": False,
                    "idempotentHint": True,
                    "openWorldHint": False,
                },
                "handler": _handle_example_status,
            }
        ]

    def register_mcp_apps(self) -> List[McpAppDescriptor]:
        return [
            McpAppDescriptor(
                app_uri="ui://kas/plugin/kas-example/summary",
                title="Example Summary Sidecar",
                html_bundle_path=_ASSETS_DIR / "summary_panel.html",
                read_only=True,
                description="Read-only academic inspection panel provided by kas-example.",
            )
        ]


def create_plugin() -> ExampleKasPlugin:
    return ExampleKasPlugin()
```

## 5. Read-Only MCP Apps Sidecar Security Rules

`PluginRegistry.collect_mcp_apps()` enforces strict security boundaries on every returned `McpAppDescriptor`:

1. **`ui://` URI scheme required:** `app_uri` MUST start with `ui://` (recommended format: `ui://kas/plugin/<slug>/<app_id>`), MUST contain no whitespace, control characters, or `..` segments. `http://`, `https://`, `file://`, and `javascript:` URIs are rejected.
2. **Strictly read-only (`read_only=True`):** Descriptors with `read_only=False` (or non-boolean values) are unconditionally rejected. MCP Apps sidecars must never mutate vault files or trigger write endpoints.
3. **Static local `.html` bundle only:** `html_bundle_path` MUST point to an existing regular `.html` file without `..` path traversal segments or symlink indirection.
4. **Strict Content-Security-Policy (CSP):** Every bundled `.html` file MUST embed a strict CSP `<meta>` header locking down network and active content, including `connect-src 'none'`:
   ```html
   <meta http-equiv="Content-Security-Policy"
         content="default-src 'none'; style-src 'unsafe-inline'; img-src data:; connect-src 'none'; form-action 'none'; frame-ancestors 'none'">
   ```
   Do not load external CDNs, fonts, trackers, or inline network calls (`fetch`, `XMLHttpRequest`, `WebSocket`, `EventSource`).
5. **Fault isolation & deduplication:** Exceptions raised inside `register_mcp_apps()` are caught per plugin so a faulty plugin never breaks other plugins. Duplicate `app_uri` registrations are deduplicated (first active plugin wins).

## 6. Verified Community Plugin Catalog Submission Checklist

To be listed in the KAS Verified Community Plugin Catalog, a plugin package MUST satisfy all checks below:

1. **Package naming & entry point:** Package name follows `kas-plugin-<slug>` and registers under `[project.entry-points."kas.plugins"]`.
2. **Zero AGPL/GPL dependencies:** License is permissive (`MIT`, `BSD-3-Clause`, `Apache-2.0`) with zero `AGPL`/`GPL` transitive dependencies (never depend on `pymupdf`, `surya`, or similar copyleft packages).
3. **Zero hardcoded secrets & zero unconsented egress:** No embedded tokens, API keys, local paths, or background telemetry; any remote network call must be explicitly opt-in by the user.
4. **Strict security & path containment:** Every MCP tool declares `readOnlyHint`, `destructiveHint`, `idempotentHint`, and `openWorldHint`, validates file paths via `VaultRootJail`, and every MCP App sidecar obeys Section 5 (`ui://`, `read_only=True`, `connect-src 'none'`).
5. **Code quality & architectural ceilings:**
   - Cyclomatic complexity `CC <= 12` per function (`ruff check --select C901`).
   - Clean static typing (`mypy` with 0 errors) and zero lint warnings (`ruff check`).
   - No mutable module-level global state (accept explicit paths or `VaultContext`).
   - Pure-Python implementation compatible with Python `>= 3.11` on Linux and Windows.
6. **Backward compatibility & verification:** Passes `kas plugins list`, `kas plugins doctor`, and full `pytest` suite:

```bash
python -m pip install -e .
kas plugins list
kas plugins doctor
python -m ruff check .
python -m pytest -v
```

Reference implementations in this repository:
- `plugins/kas-plugin-cloud-backends/` (WebDAV, S3, Cloudflare R2, rclone backends)
- `plugins/kas-plugin-publishers/` (EPUB 3.3, PPTX OOXML, Academic LaTeX/BibTeX publishers)

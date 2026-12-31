# KAS Plugin SDK Template & Authoring Guide (Plugin API v2.1)

Karius Academic System discovers plugins via standard Python entry points (`importlib.metadata.entry_points(group="kas.plugins")`) and optional local drop-in scripts under `~/.config/kas/plugins/`.

## 1. Plugin API v2.1 — The 8 Standard Hooks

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

## 2. Minimal Project Layout

```text
kas-plugin-example/
  pyproject.toml
  kas_plugin_example/
    __init__.py
    plugin.py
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
version = "1.1.0"
description = "Example KAS Plugin API v2.1 extension"
requires-python = ">=3.11"
dependencies = [
  "karius-academic-system>=1.1.0",
]

[project.entry-points."kas.plugins"]
kas-example = "kas_plugin_example.plugin:create_plugin"

[tool.setuptools.packages.find]
where = ["."]
include = ["kas_plugin_example*"]
```

## 4. `kas_plugin_example/plugin.py` Template

```python
from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Dict, List

from karius_academic_system.core.plugins import KasPlugin


def _parse_bibnote(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")


def _handle_example_status(_args: Dict[str, Any]) -> Dict[str, Any]:
    return {"ok": True, "plugin": "kas-example", "api_spec": "2.1"}


class ExampleKasPlugin(KasPlugin):
    name: str = "kas-example"
    version: str = "1.1.0"
    description: str = "Minimal template plugin demonstrating KAS Plugin API v2.1."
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


def create_plugin() -> ExampleKasPlugin:
    return ExampleKasPlugin()
```

## 5. Security, Licensing & Verification Checklist

1. **Zero AGPL/GPL dependencies:** Keep your plugin permissive (`MIT`, `BSD`, `Apache-2.0`) or explicitly documented; never pull `pymupdf` or other AGPL packages into KAS core.
2. **MCP `2026-07-28` annotations:** Every tool returned by `register_mcp_tools()` MUST declare `readOnlyHint`, `destructiveHint`, `idempotentHint`, and `openWorldHint`, and validate all file paths through `VaultRootJail` when accessing vault files.
3. **No mutable global state:** Accept explicit paths or `VaultContext` instances instead of mutating module globals.
4. **Verify installation locally:**

```bash
python -m pip install -e .
kas plugins list
kas plugins doctor
python -m pytest -v
```

Reference implementations in this repository:
- `plugins/kas-plugin-cloud-backends/` (WebDAV, S3, Cloudflare R2, rclone backends)
- `plugins/kas-plugin-publishers/` (EPUB 3.3, PPTX OOXML, Academic LaTeX/BibTeX publishers)

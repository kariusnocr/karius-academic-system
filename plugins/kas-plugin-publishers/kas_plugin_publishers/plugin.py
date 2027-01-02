"""Entry point plugin `kas-publishers` cho Karius Academic System (KAS)."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Dict, List

from karius_academic_system.ai.tool_domains._shared import _resolve_tool_path
from karius_academic_system.core.plugins import KasPlugin
from kas_plugin_publishers.epub_builder import build_epub, verify_epub
from kas_plugin_publishers.latex_builder import LATEX_TEMPLATES, build_latex, verify_latex
from kas_plugin_publishers.odt_builder import build_odt, verify_odt
from kas_plugin_publishers.pptx_builder import PPTX_THEMES, build_pptx, verify_pptx


def _handle_publishers_info(_args: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "ok": True,
        "formats": ["epub", "pptx", "latex", "odt"],
        "pptx_themes": sorted(PPTX_THEMES.keys()),
        "latex_templates": list(LATEX_TEMPLATES),
    }


def _handle_publishers_verify(args: Dict[str, Any]) -> Dict[str, Any]:
    raw_path = str(args.get("path") or "").strip()
    if not raw_path:
        return {"ok": False, "error": "Thiếu tham số `path`."}
    p = _resolve_tool_path(raw_path)
    fmt = str(args.get("format") or p.suffix.lstrip(".")).strip().lower()
    if fmt == "epub":
        return verify_epub(p)
    if fmt == "pptx":
        return verify_pptx(p)
    if fmt in {"tex", "latex"}:
        return verify_latex(p)
    if fmt == "odt":
        return verify_odt(p)
    return {"ok": False, "error": f"Định dạng không được hỗ trợ để kiểm định: `{fmt}`"}


class PublishersPlugin(KasPlugin):
    """Plugin xuất bản tài liệu thuần Python cho Digitizer Studio: EPUB 3.3, PPTX 16:9 OOXML và LaTeX/BibTeX."""

    name: str = "kas-publishers"
    version: str = "2.0.2"
    description: str = (
        "Pure-Python academic publishers (EPUB 3.3 OCF, PowerPoint PPTX PresentationML, "
        "Vietnamese Academic LaTeX/BibTeX, OpenDocument ODT) for KAS Digitizer Studio."
    )
    author: str = "kariusnocr"

    def builders(self) -> Dict[str, Callable[..., Path]]:
        """Trả về ánh xạ hàm dựng `{format: build_fn}` cho EPUB, PPTX, LaTeX và ODT."""
        return {
            "epub": build_epub,
            "pptx": build_pptx,
            "latex": build_latex,
            "odt": build_odt,
        }

    def register_mcp_tools(self) -> List[Dict[str, Any]]:
        ro_hints = {
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        }
        return [
            {
                "name": "kas_publishers_info",
                "description": "Liệt kê các định dạng xuất bản, theme PowerPoint và mẫu LaTeX mà plugin hỗ trợ.",
                "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
                "annotations": ro_hints,
                "handler": _handle_publishers_info,
            },
            {
                "name": "kas_publishers_verify",
                "description": "Kiểm định tính toàn vẹn cấu trúc tệp xuất bản `.epub`, `.pptx` hoặc `.tex`.",
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "path": {"type": "string", "description": "Đường dẫn tệp đầu ra cần kiểm định."},
                        "format": {
                            "type": "string",
                            "enum": ["epub", "pptx", "latex", "tex", "odt"],
                            "description": "Định dạng tường minh (mặc định suy từ phần mở rộng tệp).",
                        },
                    },
                    "required": ["path"],
                    "additionalProperties": False,
                },
                "annotations": ro_hints,
                "handler": _handle_publishers_verify,
            },
        ]


def create_plugin() -> PublishersPlugin:
    return PublishersPlugin()

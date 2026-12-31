"""KAS Optional Plugin: Pure-Python Document Publishers (EPUB 3.3, PPTX OOXML, Academic LaTeX/BibTeX)."""

from __future__ import annotations

from kas_plugin_publishers.epub_builder import build_epub, verify_epub
from kas_plugin_publishers.latex_builder import LATEX_TEMPLATES, build_latex, verify_latex
from kas_plugin_publishers.odt_builder import build_odt, verify_odt
from kas_plugin_publishers.plugin import PublishersPlugin, create_plugin
from kas_plugin_publishers.pptx_builder import PPTX_THEMES, PptxTheme, build_pptx, verify_pptx

__version__ = "1.3.0"

__all__ = [
    "LATEX_TEMPLATES",
    "PPTX_THEMES",
    "PptxTheme",
    "PublishersPlugin",
    "__version__",
    "build_epub",
    "build_latex",
    "build_odt",
    "build_pptx",
    "create_plugin",
    "verify_epub",
    "verify_latex",
    "verify_odt",
    "verify_pptx",
]

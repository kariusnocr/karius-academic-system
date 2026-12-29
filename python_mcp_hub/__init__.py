"""Dedicated Python AI-Agent & MCP 2026-07-28 Hub for Karius Academic System (KAS).

Reuses 100% of the legacy Python core (`src/karius_academic_system/`) — all 50 MCP tools,
Digitizer Studio (OCR/HTR/ASR/DOCX/PDF/EPUB/LaTeX), File Studio, Second Brain, Hybrid RAG,
and Multi-Vault — packaged as a clean, plug-and-play Python hub for Antigravity, Claude Code,
Claude Desktop, and Cursor.
"""

from __future__ import annotations

import sys
from pathlib import Path

HUB_DIR = Path(__file__).resolve().parent
REPO_ROOT = HUB_DIR.parent
SRC_DIR = REPO_ROOT / "src"


def bootstrap_legacy_python_path() -> Path:
    """Ensure `src/karius_academic_system` is importable without requiring `pip install`."""
    if SRC_DIR.is_dir():
        src_str = str(SRC_DIR)
        if src_str not in sys.path:
            sys.path.insert(0, src_str)
    return SRC_DIR

"""KAS Digitizer Studio — Hệ thống Số hóa, Đa miền, Xuất bản Kép & Xây dựng Tài liệu (nạp lười PEP 562)."""

from __future__ import annotations

import importlib
from typing import TYPE_CHECKING, Any, Dict

from karius_academic_system import __version__ as __version__

if TYPE_CHECKING:
    from karius_academic_system.studio.builders import (
        SUPPORTED_EXPORT_FORMATS,
        build_docx,
        build_epub,
        build_latex,
        build_pdf,
        build_pptx,
        export_document,
        export_to_second_brain,
    )
    from karius_academic_system.studio.core.engines import detect_all_engines
    from karius_academic_system.studio.core.ir import (
        BlockType,
        CanonicalDocument,
        DocBlock,
        DocumentMetadata,
        FootnoteItem,
        InlineRun,
        MediaAsset,
        QAReport,
        SlideHint,
        TableData,
        TranscriptSegment,
    )
    from karius_academic_system.studio.core.normalizer import PersonalLexicon
    from karius_academic_system.studio.pipelines.project import (
        StudioProject,
        StudioProjectManager,
        StudioTaskItem,
    )

_STUDIO_EXPORTS: Dict[str, str] = {
    "SUPPORTED_EXPORT_FORMATS": "karius_academic_system.studio.builders",
    "build_docx": "karius_academic_system.studio.builders",
    "build_epub": "karius_academic_system.studio.builders",
    "build_latex": "karius_academic_system.studio.builders",
    "build_pdf": "karius_academic_system.studio.builders",
    "build_pptx": "karius_academic_system.studio.builders",
    "export_document": "karius_academic_system.studio.builders",
    "export_to_second_brain": "karius_academic_system.studio.builders",
    "detect_all_engines": "karius_academic_system.studio.core.engines",
    "BlockType": "karius_academic_system.studio.core.ir",
    "CanonicalDocument": "karius_academic_system.studio.core.ir",
    "DocBlock": "karius_academic_system.studio.core.ir",
    "DocumentMetadata": "karius_academic_system.studio.core.ir",
    "FootnoteItem": "karius_academic_system.studio.core.ir",
    "InlineRun": "karius_academic_system.studio.core.ir",
    "MediaAsset": "karius_academic_system.studio.core.ir",
    "QAReport": "karius_academic_system.studio.core.ir",
    "SlideHint": "karius_academic_system.studio.core.ir",
    "TableData": "karius_academic_system.studio.core.ir",
    "TranscriptSegment": "karius_academic_system.studio.core.ir",
    "PersonalLexicon": "karius_academic_system.studio.core.normalizer",
    "StudioProject": "karius_academic_system.studio.pipelines.project",
    "StudioProjectManager": "karius_academic_system.studio.pipelines.project",
    "StudioTaskItem": "karius_academic_system.studio.pipelines.project",
}


def __getattr__(name: str) -> Any:
    mod_name = _STUDIO_EXPORTS.get(name)
    if mod_name is not None:
        mod = importlib.import_module(mod_name)
        val = getattr(mod, name)
        globals()[name] = val
        return val
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = [
    "BlockType",
    "CanonicalDocument",
    "DocBlock",
    "DocumentMetadata",
    "FootnoteItem",
    "InlineRun",
    "MediaAsset",
    "PersonalLexicon",
    "QAReport",
    "SUPPORTED_EXPORT_FORMATS",
    "SlideHint",
    "StudioProject",
    "StudioProjectManager",
    "StudioTaskItem",
    "TableData",
    "TranscriptSegment",
    "__version__",
    "build_docx",
    "build_epub",
    "build_latex",
    "build_pdf",
    "build_pptx",
    "detect_all_engines",
    "export_document",
    "export_to_second_brain",
]

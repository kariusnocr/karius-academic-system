"""Tầng Điều phối Pipeline, Quản lý Dự án Hàng loạt/Cuốn chiếu & Kiểm định QA của KAS Digitizer Studio (nạp lười PEP 562)."""

from __future__ import annotations

import importlib
from typing import TYPE_CHECKING, Any, Dict

if TYPE_CHECKING:
    from karius_academic_system.studio.pipelines.project import (
        StudioProject,
        StudioProjectManager,
        StudioTaskItem,
        get_studio_projects_root,
    )
    from karius_academic_system.studio.pipelines.qa import audit_canonical_document
    from karius_academic_system.studio.pipelines.studio import (
        StudioPipelineResult,
        detect_input_kind,
        ingest_to_canonical,
        run_studio_pipeline,
    )

_EXPORTS: Dict[str, str] = {
    "StudioProject": "karius_academic_system.studio.pipelines.project",
    "StudioProjectManager": "karius_academic_system.studio.pipelines.project",
    "StudioTaskItem": "karius_academic_system.studio.pipelines.project",
    "get_studio_projects_root": "karius_academic_system.studio.pipelines.project",
    "audit_canonical_document": "karius_academic_system.studio.pipelines.qa",
    "StudioPipelineResult": "karius_academic_system.studio.pipelines.studio",
    "detect_input_kind": "karius_academic_system.studio.pipelines.studio",
    "ingest_to_canonical": "karius_academic_system.studio.pipelines.studio",
    "run_studio_pipeline": "karius_academic_system.studio.pipelines.studio",
}


def __getattr__(name: str) -> Any:
    mod_name = _EXPORTS.get(name)
    if mod_name is not None:
        mod = importlib.import_module(mod_name)
        val = getattr(mod, name)
        globals()[name] = val
        return val
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = [
    "StudioPipelineResult",
    "StudioProject",
    "StudioProjectManager",
    "StudioTaskItem",
    "audit_canonical_document",
    "detect_input_kind",
    "get_studio_projects_root",
    "ingest_to_canonical",
    "run_studio_pipeline",
]

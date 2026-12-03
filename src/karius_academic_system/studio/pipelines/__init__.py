"""Tầng Điều phối Pipeline, Quản lý Dự án Hàng loạt/Cuốn chiếu & Kiểm định QA của KAS Digitizer Studio."""

from __future__ import annotations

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

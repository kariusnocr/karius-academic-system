"""Tầng Điều phối Pipeline & Kiểm định Chất lượng (QA Auditor) của KAS Digitizer Studio."""

from __future__ import annotations

from karius_academic_system.studio.pipelines.qa import audit_canonical_document
from karius_academic_system.studio.pipelines.studio import (
    StudioPipelineResult,
    detect_input_kind,
    ingest_to_canonical,
    run_studio_pipeline,
)

__all__ = [
    "StudioPipelineResult",
    "audit_canonical_document",
    "detect_input_kind",
    "ingest_to_canonical",
    "run_studio_pipeline",
]

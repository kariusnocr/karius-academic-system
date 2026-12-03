"""Lớp tương thích ngược chuẩn hóa văn bản OCR (`digitizer/text_normalizer.py`) ủy quyền cho `studio/core/normalizer.py`."""

from __future__ import annotations

from typing import Dict, List, Optional, Tuple

from karius_academic_system.studio.core.normalizer import (
    VIETNAMESE_OCR_FIXES as CONTEXTUAL_OCR_PHRASE_FIXES,
)
from karius_academic_system.studio.core.normalizer import (
    normalize_text,
    strip_accents,
)

__all__ = ["CONTEXTUAL_OCR_PHRASE_FIXES", "strip_accents", "normalize_text_block"]


def normalize_text_block(
    text: str,
    *,
    is_heading: bool = False,
    audit_log: Optional[List[Dict[str, str]]] = None,
) -> Tuple[str, int]:
    """Chuẩn hoá văn bản sau OCR qua bộ chuẩn hóa trung tâm `studio.core.normalizer.normalize_text`."""
    if not text:
        return "", 0
    norm, stats = normalize_text(
        text,
        mode="ocr",
        is_heading=is_heading,
        audit_log=audit_log,
    )
    return norm, int(stats.get("total", 0))

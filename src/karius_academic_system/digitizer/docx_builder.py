"""Bộ dựng tệp Word `.docx` tương thích ngược `digitizer/docx_builder.py` — ủy quyền 100% cho `studio/builders/docx_builder.py` (IR v2).

Loại bỏ hoàn toàn bộ sinh XML OOXML trùng lặp; toàn bộ tài liệu đơn vị và bản tổng hợp đều đi qua
một nguồn chân lý duy nhất `CanonicalDocument` (`kas.ir.v2`) + `studio.builders.docx_builder.build_docx()`.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import List

from karius_academic_system.digitizer.models import (
    ContentUnit,
    DocumentBlock,
    PipelineManifest,
)
from karius_academic_system.studio.builders.docx_builder import build_docx
from karius_academic_system.studio.core.ir import CanonicalDocument


def _blocks_to_canonical_doc(
    manifest: PipelineManifest,
    blocks: List[DocumentBlock],
    *,
    subtitle: str = "",
) -> CanonicalDocument:
    authors = [manifest.document_authors] if manifest.document_authors else []
    doc = CanonicalDocument.from_kas_legacy_blocks(
        [b.to_dict() for b in blocks],
        title=manifest.document_title or "Tài liệu KAS",
        authors=authors,
    )
    doc.metadata.subtitle = subtitle
    doc.metadata.publisher = manifest.publisher_info or ""
    doc.metadata.source_path = manifest.source_profile.source_path
    doc.metadata.source_type = "digitizer_rolling_book"
    doc.metadata.pipeline_used = "digitizer_studio_ir_v2"
    return doc


def build_unit_docx(
    manifest: PipelineManifest,
    unit: ContentUnit,
    blocks: List[DocumentBlock],
    output_docx: Path,
) -> Path:
    """Tạo tệp Word `.docx` hoàn chỉnh cho một đơn vị nội dung độc lập thông qua lõi Studio IR v2."""
    span = f"Phạm vi tệp nguồn: Trang PDF {unit.pdf_page_start}–{unit.pdf_page_end}"
    if unit.printed_page_start and unit.printed_page_end:
        span += f" (Trang sách in: {unit.printed_page_start}–{unit.printed_page_end})"
    subtitle_parts = [p for p in (unit.title, unit.subtitle, span) if p]
    doc = _blocks_to_canonical_doc(manifest, blocks, subtitle=" · ".join(subtitle_parts))
    return build_docx(
        doc,
        Path(output_docx),
        preset="academic_vn",
        include_cover=True,
        include_toc=True,
        header_text=f"{manifest.document_title} — {unit.title}",
    )


def assemble_master_docx(
    manifest: PipelineManifest,
    output_master_docx: Path,
) -> Path:
    """Tổng hợp tất cả các đơn vị nội dung đã hoàn thành thành một bản tài liệu Word hoàn chỉnh duy nhất qua Studio IR v2."""
    raw_all: List[dict] = []
    for unit in sorted(manifest.units, key=lambda u: u.order):
        if not unit.output_json_blocks_path or not Path(unit.output_json_blocks_path).exists():
            raise FileNotFoundError(f"Chưa có dữ liệu khối đã xử lý cho {unit.unit_id}")
        raw_list = json.loads(Path(unit.output_json_blocks_path).read_text(encoding="utf-8"))
        if isinstance(raw_list, list):
            raw_all.extend(item for item in raw_list if isinstance(item, dict))

    authors = [manifest.document_authors] if manifest.document_authors else []
    doc = CanonicalDocument.from_kas_legacy_blocks(
        raw_all,
        title=manifest.document_title or "Tài liệu KAS",
        authors=authors,
    )
    doc.metadata.publisher = manifest.publisher_info or ""
    doc.metadata.source_path = manifest.source_profile.source_path
    doc.metadata.source_type = "digitizer_rolling_book"
    doc.metadata.pipeline_used = "digitizer_studio_ir_v2"
    return build_docx(
        doc,
        Path(output_master_docx),
        preset="academic_vn",
        include_cover=True,
        include_toc=True,
        page_break_on_h1=True,
        header_text=manifest.document_title,
    )

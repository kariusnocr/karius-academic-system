"""Bidirectional adapter between Python `CanonicalDocument` (`kas.ir.v2`) and Canonical IR v2.2.0 (`ADR-016`).

Ensures 100% schema parity with `digitizer_ssot/schemas/digitizer-ir-v2.2.schema.json`
and Dart `packages/kas_digitizer/lib/src/canonical_ir_v22.dart`.
"""

from __future__ import annotations

import pathlib
from typing import Any, Dict, List, Optional, Tuple

from karius_academic_system.studio.core.ir import (
    BlockType,
    CanonicalDocument,
    DocBlock,
    DocumentMetadata,
    TableData,
)

IR_V22_VERSION = "2.2.0"

_PY_TO_V22_BLOCK_TYPE: Dict[str, str] = {
    BlockType.HEADING_1: "heading",
    BlockType.HEADING_2: "heading",
    BlockType.HEADING_3: "heading",
    BlockType.HEADING_4: "heading",
    BlockType.PARAGRAPH: "paragraph",
    BlockType.LIST_ITEM: "list_item",
    BlockType.NUMBERED_ITEM: "list_item",
    BlockType.BLOCKQUOTE: "paragraph",
    BlockType.CALLOUT: "paragraph",
    BlockType.CODE: "other",
    BlockType.TABLE: "table",
    BlockType.MEDIA: "figure",
    BlockType.EQUATION: "equation",
    BlockType.FOOTNOTE: "footnote",
    BlockType.TRANSCRIPT_TURN: "transcript",
}

_V22_TO_PY_BLOCK_TYPE: Dict[str, str] = {
    "title": BlockType.HEADING_1,
    "heading": BlockType.HEADING_2,
    "paragraph": BlockType.PARAGRAPH,
    "list": BlockType.LIST_ITEM,
    "list_item": BlockType.LIST_ITEM,
    "table": BlockType.TABLE,
    "figure": BlockType.MEDIA,
    "caption": BlockType.PARAGRAPH,
    "equation": BlockType.EQUATION,
    "footnote": BlockType.FOOTNOTE,
    "endnote": BlockType.FOOTNOTE,
    "transcript": BlockType.TRANSCRIPT_TURN,
}


def _map_source_media_type(source_type: str) -> str:
    st = (source_type or "").lower()
    if "pdf" in st:
        return "application/pdf"
    if st in {"image", "handwriting", "scan"}:
        return "image"
    if st == "audio":
        return "audio"
    if st == "video":
        return "video"
    if st in {"markdown", "text", "txt"}:
        return "text"
    return "other"


def canonical_document_to_ir_v22(
    doc: CanonicalDocument,
    *,
    asset_sha256: Optional[str] = None,
    size_bytes: Optional[int] = None,
    page_count: Optional[int] = None,
) -> Dict[str, Any]:
    """Convert Python `CanonicalDocument` into a schema-compliant Canonical IR v2.2.0 dict."""
    asset_id = "asset-1"
    src_name = pathlib.Path(doc.metadata.source_path).name if doc.metadata.source_path else f"{doc.doc_id}.bin"
    lang = doc.metadata.language or "vi"

    source_asset: Dict[str, Any] = {
        "asset_id": asset_id,
        "media_type": _map_source_media_type(doc.metadata.source_type),
        "name": src_name,
        "language_hints": [lang],
        "script_hints": ["Latn"],
    }
    if asset_sha256:
        source_asset["sha256"] = asset_sha256
    if doc.metadata.source_path:
        source_asset["uri"] = doc.metadata.source_path
    if size_bytes is not None:
        source_asset["size_bytes"] = size_bytes
    if page_count is not None:
        source_asset["page_count"] = page_count

    # Group blocks by zero-indexed page for clean contentUnit provenance.
    units_by_page: Dict[int, List[Dict[str, Any]]] = {}
    for idx, block in enumerate(doc.blocks):
        page_idx = max(0, (block.source_page_start or 1) - 1)
        block_type = _PY_TO_V22_BLOCK_TYPE.get(block.block_type, "paragraph")
        raw_text = str(block.metadata.get("text_raw", block.plain_text()))
        norm_text = block.plain_text()
        prob = max(0.0, min(1.0, float(block.confidence_avg) / 100.0 if block.confidence_avg > 1.0 else float(block.confidence_avg)))

        provenance: Dict[str, Any] = {
            "asset_id": asset_id,
            "page_index": page_idx,
            "engine": doc.metadata.pipeline_used or "kas_studio_python",
            "unit_id": f"unit-p{page_idx + 1}",
        }
        if block.printed_page_start is not None:
            provenance["printed_page_label"] = str(block.printed_page_start)
        if block.timestamp_start is not None:
            provenance["start_ms"] = int(round(block.timestamp_start * 1000))
        if block.timestamp_end is not None:
            provenance["end_ms"] = int(round(block.timestamp_end * 1000))

        structure: Optional[Dict[str, Any]] = None
        if block.table_data is not None:
            structure = {
                "kind": "table",
                "table_id": block.table_data.table_id,
                "has_header": block.table_data.has_header,
                "rows": [list(r) for r in block.table_data.rows],
                "caption": block.table_data.caption,
            }
        elif block.block_type in {BlockType.HEADING_1, BlockType.HEADING_2, BlockType.HEADING_3, BlockType.HEADING_4}:
            structure = {"heading_level": int(block.block_type.split("_")[-1])}

        ir_block: Dict[str, Any] = {
            "block_id": f"blk-{idx + 1}",
            "block_type": block_type,
            "reading_order": idx,
            "text_raw": raw_text,
            "text_normalized": norm_text,
            "language": block.language or lang,
            "confidence": {
                "raw_score": float(block.confidence_avg),
                "score_scale": "0_100" if block.confidence_avg > 1.0 else "0_1",
                "calibrated_probability": round(prob, 6),
                "engine": doc.metadata.pipeline_used or "kas_studio_python",
            },
            "provenance": provenance,
            "review_status": "flagged" if block.needs_review else "unreviewed",
        }
        if structure is not None:
            ir_block["structure"] = structure

        units_by_page.setdefault(page_idx, []).append(ir_block)

    unit_type = "audio_segment" if doc.metadata.source_type == "audio" else "page"
    content_units: List[Dict[str, Any]] = []
    for page_idx in sorted(units_by_page.keys()) or [0]:
        content_units.append(
            {
                "unit_id": f"unit-p{page_idx + 1}",
                "unit_type": unit_type,
                "page_index": page_idx,
                "blocks": units_by_page.get(page_idx, []),
            }
        )

    return {
        "ir_version": IR_V22_VERSION,
        "document_id": doc.doc_id,
        "created_at": doc.metadata.created_at,
        "metadata": {
            "title": doc.metadata.title,
            "authors": list(doc.metadata.authors),
            "language": lang,
            "publisher": doc.metadata.publisher or None,
            "source_type": doc.metadata.source_type,
            "pipeline_used": doc.metadata.pipeline_used,
        },
        "source_assets": [source_asset],
        "content": content_units,
        "review_events": [],
        "warnings": list(doc.qa_report.warnings) if doc.qa_report else [],
        "extensions": {"legacy_schema": doc.schema_version},
        "language_profile": {
            "primary_language": lang,
            "languages_present": [lang],
            "scripts_present": ["Latn"],
            "script_status": "observed",
            "writing_direction": "horizontal_ltr",
            "conversion_applied": False,
        },
    }


def ir_v22_to_canonical_document(payload: Dict[str, Any]) -> CanonicalDocument:
    """Convert a Canonical IR v2.2.0 dict back into a Python `CanonicalDocument`."""
    meta_raw = payload.get("metadata") or {}
    assets = payload.get("source_assets") or []
    first_asset = assets[0] if assets else {}
    lang_profile = payload.get("language_profile") or {}

    metadata = DocumentMetadata(
        title=str(meta_raw.get("title") or "Tài liệu KAS"),
        authors=[str(a) for a in (meta_raw.get("authors") or [])],
        publisher=str(meta_raw.get("publisher") or ""),
        language=str(lang_profile.get("primary_language") or meta_raw.get("language") or "vi"),
        source_path=str(first_asset.get("uri") or first_asset.get("name") or ""),
        source_type=str(meta_raw.get("source_type") or first_asset.get("media_type") or "unknown"),
        pipeline_used=str(meta_raw.get("pipeline_used") or "canonical_ir_v22"),
        created_at=str(payload.get("created_at") or ""),
    )

    blocks: List[DocBlock] = []
    for unit in payload.get("content") or []:
        unit_page = int(unit.get("page_index") or 0) + 1
        for b in unit.get("blocks") or []:
            btype = _V22_TO_PY_BLOCK_TYPE.get(str(b.get("block_type") or "paragraph"), BlockType.PARAGRAPH)
            struct = b.get("structure") or {}
            if b.get("block_type") == "heading" and isinstance(struct, dict):
                lvl = int(struct.get("heading_level") or 2)
                btype = {
                    1: BlockType.HEADING_1,
                    2: BlockType.HEADING_2,
                    3: BlockType.HEADING_3,
                    4: BlockType.HEADING_4,
                }.get(lvl, BlockType.HEADING_2)

            table_data: Optional[TableData] = None
            if isinstance(struct, dict) and struct.get("kind") == "table":
                table_data = TableData(
                    table_id=str(struct.get("table_id") or b.get("block_id") or "tbl-1"),
                    rows=[[str(c) for c in r] for r in (struct.get("rows") or [])],
                    source_page=unit_page,
                    caption=str(struct.get("caption") or ""),
                    has_header=bool(struct.get("has_header", True)),
                )

            conf = b.get("confidence") or {}
            prob = conf.get("calibrated_probability")
            conf_100 = float(prob) * 100.0 if isinstance(prob, (int, float)) else 100.0
            prov = b.get("provenance") or {}
            start_ms = prov.get("start_ms")
            end_ms = prov.get("end_ms")
            text_norm = b.get("text_normalized")
            text_raw = b.get("text_raw")
            effective = str(text_norm if text_norm is not None else (text_raw or ""))

            blocks.append(
                DocBlock(
                    block_type=btype,
                    text=effective,
                    source_page_start=unit_page,
                    source_page_end=unit_page,
                    language=str(b.get("language") or ""),
                    timestamp_start=float(start_ms) / 1000.0 if isinstance(start_ms, (int, float)) else None,
                    timestamp_end=float(end_ms) / 1000.0 if isinstance(end_ms, (int, float)) else None,
                    table_data=table_data,
                    confidence_avg=conf_100,
                    needs_review=str(b.get("review_status") or "") == "flagged",
                    metadata={"block_id": b.get("block_id"), "text_raw": text_raw},
                )
            )

    return CanonicalDocument(
        schema_version="kas.ir.v2",
        doc_id=str(payload.get("document_id") or "kasdoc_imported"),
        metadata=metadata,
        blocks=blocks,
    )


def validate_ir_v22_dict(payload: Dict[str, Any]) -> Tuple[bool, List[str]]:
    """Dependency-free structural validator for Canonical IR v2.2.0 documents."""
    errors: List[str] = []
    if payload.get("ir_version") != IR_V22_VERSION:
        errors.append(f"ir_version must be '{IR_V22_VERSION}', got {payload.get('ir_version')!r}")
    for req in ("document_id", "created_at", "source_assets", "content"):
        if req not in payload:
            errors.append(f"missing required field: {req}")
    assets = payload.get("source_assets")
    if not isinstance(assets, list) or not assets:
        errors.append("source_assets must be a non-empty list")
    else:
        for i, a in enumerate(assets):
            for k in ("asset_id", "media_type", "name"):
                if not isinstance(a, dict) or not a.get(k):
                    errors.append(f"source_assets[{i}] missing required '{k}'")
    content = payload.get("content")
    if not isinstance(content, list):
        errors.append("content must be a list")
    else:
        for ui, unit in enumerate(content):
            if not isinstance(unit, dict) or not unit.get("unit_id") or not isinstance(unit.get("blocks"), list):
                errors.append(f"content[{ui}] invalid contentUnit structure")
                continue
            for bi, blk in enumerate(unit["blocks"]):
                for k in ("block_id", "block_type", "reading_order", "provenance"):
                    if not isinstance(blk, dict) or k not in blk:
                        errors.append(f"content[{ui}].blocks[{bi}] missing '{k}'")
                prov = blk.get("provenance") if isinstance(blk, dict) else None
                if not isinstance(prov, dict) or not prov.get("asset_id"):
                    errors.append(f"content[{ui}].blocks[{bi}].provenance missing 'asset_id'")
    return (len(errors) == 0, errors)

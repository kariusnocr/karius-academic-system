"""Cầu nối Hợp nhất phân hệ `digitizer/` cũ ↔ `studio/` (Canonical Document IR v2) (`studio_bridge.py`).

Giữ nguyên 100% tương thích ngược cho `kas so-hoa` / `kas-digitizer`, đồng thời cho phép:
1. Chuyển đổi tức thì bất kỳ dự án `digitizer/manifest.json` nào sang `StudioProject` có checkpoint v2.
2. Nạp tệp khối đơn vị `unit_XX_blocks.json` thành `CanonicalDocument` v2 chuẩn hóa.
3. Xuất toàn tập sách cuốn chiếu đã số hóa sang toàn bộ định dạng hiện đại của Studio v2:
   Word (`.docx`), PDF Unicode (`.pdf`), EPUB 3 (`.epub`), LaTeX (`.tex`), PowerPoint (`.pptx`),
   Markdown/HTML và gói **KAS Second Brain** (MOC + Wikilinks + FSRS Flashcards + JSON Canvas 1.0).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from karius_academic_system.digitizer.toc_planner import load_manifest
from karius_academic_system.studio.builders import export_document
from karius_academic_system.studio.core.ir import BlockType, CanonicalDocument, DocBlock, DocumentMetadata
from karius_academic_system.studio.core.normalizer import normalize_v6_filename
from karius_academic_system.studio.pipelines.project import StudioProject, StudioProjectManager, StudioTaskItem
from karius_academic_system.studio.pipelines.qa import audit_canonical_document


def load_digitizer_unit_as_canonical(
    blocks_json_path: Path,
    *,
    title: str = "",
    authors: Optional[List[str]] = None,
) -> CanonicalDocument:
    """Đọc tệp `unit_XX_blocks.json` của `digitizer/` thành `CanonicalDocument` (kas.ir.v2)."""
    p = Path(blocks_json_path).resolve()
    raw = json.loads(p.read_text(encoding="utf-8"))
    if isinstance(raw, dict) and raw.get("schema_version") == "kas.ir.v2":
        doc = CanonicalDocument.from_dict(raw)
        if title:
            doc.metadata.title = title
        return doc
    blocks_list = raw if isinstance(raw, list) else []
    doc = CanonicalDocument.from_kas_legacy_blocks(blocks_list, title=title or p.stem)
    doc.metadata.authors = list(authors or [])
    doc.metadata.source_path = str(p)
    doc.metadata.source_type = "digitizer_legacy_unit"
    doc.metadata.pipeline_used = "digitizer_bridge"
    return doc


def manifest_to_studio_project(
    manifest_path: Path,
    *,
    manager: Optional[StudioProjectManager] = None,
    formats: Sequence[str] = ("docx", "pdf", "epub", "md"),
) -> StudioProject:
    """Chuyển đổi `digitizer/manifest.json` sang `StudioProject` thống nhất (bảo toàn tiến độ đơn vị đã xong)."""
    mp = Path(manifest_path).resolve()
    manifest = load_manifest(mp)
    mgr = manager or StudioProjectManager()

    items: List[StudioTaskItem] = []
    for u in manifest.units:
        done = u.status == "confirmed" and bool(u.output_json_blocks_path) and Path(u.output_json_blocks_path).is_file()
        ir_path = ""
        if done and u.output_json_blocks_path:
            ir_doc = load_digitizer_unit_as_canonical(
                Path(u.output_json_blocks_path),
                title=u.title,
                authors=[manifest.document_authors] if manifest.document_authors else [],
            )
            ir_dest = mp.parent / "studio_ir" / f"{u.unit_id}.kasdoc.json"
            ir_path = str(ir_doc.save(ir_dest))
        items.append(
            StudioTaskItem(
                item_id=u.unit_id,
                order=u.order,
                title=u.title,
                source_path=manifest.source_profile.source_path,
                kind="pdf" if manifest.source_profile.detected_format.startswith("pdf") else "auto",
                mode="ocr" if manifest.source_profile.detected_format.startswith("pdf") else "auto",
                page_from=u.pdf_page_start,
                page_to=u.pdf_page_end,
                status="completed" if done else "pending",
                ir_json_path=ir_path,
                outputs={"docx": u.output_docx_path} if u.output_docx_path else {},
                word_count=int(u.qa_report.word_count) if u.qa_report else 0,
                drive_url=u.drive_web_url or "",
            )
        )

    proj = StudioProject(
        project_id=f"book_{manifest.project_id[:36]}",
        name=manifest.document_title or mp.parent.name,
        project_type="rolling_book",
        work_dir=str(mp.parent),
        output_dir=str(mp.parent / "outputs" / "studio"),
        formats=[f.strip().lower() for f in formats if f.strip()],
        drive_folder_id=manifest.drive_units_folder_id or "",
        status="completed" if all(it.status == "completed" for it in items) else "created",
        items=items,
    )
    mgr.save_project(proj)
    return proj


def export_digitizer_manifest_multiformat(
    manifest_path: Path,
    output_dir: Path,
    *,
    formats: Sequence[str] = ("docx", "pdf", "epub", "tex", "pptx", "md", "second_brain"),
    watermark: str = "",
) -> Dict[str, Any]:
    """Hợp nhất toàn bộ đơn vị từ `digitizer/manifest.json` sang `CanonicalDocument` v2 và xuất đa định dạng."""
    mp = Path(manifest_path).resolve()
    manifest = load_manifest(mp)
    out_dir = Path(output_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    all_blocks: List[DocBlock] = []
    units_loaded = 0
    for u in sorted(manifest.units, key=lambda x: x.order):
        if not u.output_json_blocks_path or not Path(u.output_json_blocks_path).is_file():
            continue
        sub = load_digitizer_unit_as_canonical(Path(u.output_json_blocks_path), title=u.title)
        units_loaded += 1
        if len(manifest.units) > 1:
            all_blocks.append(DocBlock(block_type=BlockType.HEADING_1, text=u.title))
        all_blocks.extend(sub.blocks)

    doc = CanonicalDocument(
        metadata=DocumentMetadata(
            title=manifest.document_title or mp.parent.name,
            authors=[manifest.document_authors] if manifest.document_authors else [],
            publisher=manifest.publisher_info or "",
            source_path=manifest.source_profile.source_path,
            source_type="digitizer_rolling_book",
            pipeline_used="digitizer_studio_bridge",
        ),
        blocks=all_blocks,
    )
    base_name = normalize_v6_filename(doc.metadata.title, max_len=72)
    ir_path = doc.save(out_dir / f"{base_name}.kasdoc.json")

    outputs: Dict[str, str] = {}
    artifacts: List[Path] = []
    for fmt in formats:
        fc = fmt.lower().lstrip(".")
        dest = (out_dir / f"{base_name}_SecondBrain") if fc in {"second_brain", "brain", "obsidian"} else (out_dir / f"{base_name}.{fc}")
        built = export_document(doc, dest, fmt=fc, watermark=watermark)
        outputs[fc] = str(built)
        artifacts.append(built)

    qa = audit_canonical_document(doc, artifact_paths=artifacts)
    return {
        "ok": True,
        "units_loaded": units_loaded,
        "ir_json_path": str(ir_path),
        "outputs": outputs,
        "qa": qa.to_dict(),
    }

"""Stage 3A Academic Multi-Format Exporter & Automated Structural Gate from Canonical IR v2.2 (R4 / ADR-016).

Consumes Canonical IR v2.2.0 directly and produces publication-grade, AGPL-free deliverables:
  - `.docx` (`kas_academic_12pt`: Times New Roman 12pt black justified, 10–11pt tables/footnotes,
    Heading outline levels, Auto TOC, Footnotes, APA/IEEE/TCVN References, and automatic
    Dual-Track Original-vs-Cleaned Comparison Table Appendix).
  - `.pdf` (100% AGPL-free via pure built-in PDF writer; no PyMuPDF dependency).
  - `.pptx` (16:9 structured deck with full verbatim preservation in Speaker Notes).
  - `.md` (Obsidian/KAS Second Brain Markdown with YAML frontmatter).
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
import zipfile
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from karius_academic_system.studio.builders.docx_builder import build_docx, verify_docx
from karius_academic_system.studio.builders.markup_builder import build_markdown
from karius_academic_system.studio.builders.pdf_builder import build_pdf, verify_pdf
from karius_academic_system.studio.builders.pptx_builder import build_pptx, verify_pptx
from karius_academic_system.studio.core.ir import BlockType, CanonicalDocument, DocBlock, SlideHint, TableData
from karius_academic_system.studio.core.ir_v22 import ir_v22_to_canonical_document, validate_ir_v22_dict


@dataclass
class Academic3AExportReport:
    ok: bool
    output_dir: str
    formats_requested: List[str]
    artifacts: Dict[str, str] = field(default_factory=dict)
    verifications: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    provenance_appendix_rows: int = 0
    warnings: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def _extract_dual_track_comparison_rows(ir_v22: Dict[str, Any]) -> List[List[str]]:
    """Build Original-vs-Cleaned Comparison Table rows from Dual-Track IR v2.2 transformations."""
    rows: List[List[str]] = [["Mã khối", "Nguyên văn (Raw)", "Chuẩn hóa (Canonical)", "Xử lý nhiễu & Nguồn gốc"]]
    for unit in ir_v22.get("content") or []:
        for blk in unit.get("blocks") or []:
            raw = str(blk.get("text_raw") or "").strip()
            norm = str(blk.get("text_normalized") or "").strip()
            txs = (blk.get("provenance") or {}).get("transformations") or []
            if raw and norm and (raw != norm or txs):
                tx_summary = "; ".join(str(t.get("details") or t.get("name") or "") for t in txs[:3]) or "Chuẩn hóa tự động"
                rows.append([str(blk.get("block_id") or ""), raw[:220], norm[:220], tx_summary[:220]])
    return rows if len(rows) > 1 else []


def _enrich_canonical_doc_for_3a(
    ir_v22: Dict[str, Any],
    *,
    include_provenance_appendix: bool = True,
) -> tuple[CanonicalDocument, int]:
    doc = ir_v22_to_canonical_document(ir_v22)
    for blk in doc.blocks:
        if blk.block_type in {
            BlockType.PARAGRAPH,
            BlockType.LIST_ITEM,
            BlockType.NUMBERED_ITEM,
            BlockType.EQUATION,
            BlockType.CODE,
        }:
            txt = blk.plain_text().strip()
            if txt and blk.slide_hint is None:
                blk.slide_hint = SlideHint(speaker_notes=txt)
    appendix_rows = 0
    if include_provenance_appendix:
        comp_rows = _extract_dual_track_comparison_rows(ir_v22)
        if comp_rows:
            appendix_rows = len(comp_rows) - 1
            doc.blocks.append(
                DocBlock(
                    block_type=BlockType.HEADING_1,
                    text="Phụ lục Đối chiếu Nguyên văn & Làm sạch Nhiễu",
                )
            )
            doc.blocks.append(
                DocBlock(
                    block_type=BlockType.TABLE,
                    table_data=TableData(
                        table_id="tbl_provenance_diff",
                        rows=comp_rows,
                        caption="Bảng đối chiếu nguyên văn, xử lý nhiễu và truy xuất nguồn gốc (Canonical IR v2.2.0).",
                        has_header=True,
                    ),
                )
            )
    return doc, appendix_rows


def audit_docx_academic_formatting(docx_path: Path) -> Dict[str, Any]:
    """Verify OOXML structural validity + Times New Roman 12pt + justified alignment."""
    base = verify_docx(docx_path)
    if not base.get("ok"):
        return base
    with zipfile.ZipFile(docx_path, "r") as zf:
        doc_xml = zf.read("word/document.xml").decode("utf-8", errors="replace")
        styles_xml = zf.read("word/styles.xml").decode("utf-8", errors="replace")
        root = ET.fromstring(doc_xml.encode("utf-8"))
        has_tnr = "Times New Roman" in doc_xml or "Times New Roman" in styles_xml
        has_12pt = 'w:val="24"' in doc_xml or 'w:val="24"' in styles_xml
        has_justified = 'w:val="both"' in doc_xml or 'w:val="both"' in styles_xml
        has_toc_field = "TOC " in doc_xml or "MỤC LỤC" in doc_xml.upper()
        para_count = sum(1 for el in root.iter() if el.tag.endswith("}p"))
    formatting_ok = bool(has_tnr and has_12pt and has_justified and para_count > 0)
    return {
        **base,
        "ok": bool(base.get("ok")) and formatting_ok,
        "has_times_new_roman": has_tnr,
        "has_12pt_body": has_12pt,
        "has_justified_alignment": has_justified,
        "has_toc": has_toc_field,
    }


def export_academic_3a_bundle(
    ir_v22: Dict[str, Any],
    output_dir: Path,
    *,
    base_name: str = "tai_lieu_chuan_hoa",
    formats: Sequence[str] = ("docx", "pdf", "pptx", "md"),
    docx_preset: str = "kas_academic_12pt",
    citations: Optional[Sequence[str]] = None,
    include_provenance_appendix: bool = True,
) -> Academic3AExportReport:
    """Export validated Canonical IR v2.2 into `.docx`, `.pdf`, `.pptx`, and `.md` with automated QA gates."""
    ok_ir, ir_errs = validate_ir_v22_dict(ir_v22)
    out_root = Path(output_dir)
    out_root.mkdir(parents=True, exist_ok=True)
    req_formats = [f.strip().lower().lstrip(".") for f in formats if f.strip()]
    if not ok_ir:
        return Academic3AExportReport(
            ok=False,
            output_dir=str(out_root),
            formats_requested=req_formats,
            warnings=[f"Invalid Canonical IR v2.2: {'; '.join(ir_errs)}"],
        )

    doc, appendix_rows = _enrich_canonical_doc_for_3a(
        ir_v22,
        include_provenance_appendix=include_provenance_appendix,
    )
    default_citations = list(citations or [])
    if not default_citations:
        assets = ir_v22.get("source_assets") or []
        src_name = str(assets[0].get("name") or "Tài liệu nguồn") if assets else "Tài liệu nguồn"
        default_citations = [
            f"{doc.metadata.title} — Nguồn gốc số hóa: {src_name} (Canonical IR v2.2.0, KAS Digitizer Studio).",
        ]

    artifacts: Dict[str, str] = {}
    verifications: Dict[str, Dict[str, Any]] = {}
    warnings: List[str] = []
    all_ok = True

    for fmt in req_formats:
        if fmt == "docx":
            p = build_docx(
                doc,
                out_root / f"{base_name}.docx",
                preset=docx_preset,
                include_cover=True,
                include_toc=True,
                citations=default_citations,
            )
            artifacts["docx"] = str(p)
            v = audit_docx_academic_formatting(p)
            verifications["docx"] = v
            if not v.get("ok"):
                all_ok = False
                warnings.append(f"DOCX audit failed: {v}")
        elif fmt == "pdf":
            p = build_pdf(
                doc,
                out_root / f"{base_name}.pdf",
                engine="pure",
                include_cover=True,
                include_toc=True,
                citations=default_citations,
            )
            artifacts["pdf"] = str(p)
            v = verify_pdf(p)
            verifications["pdf"] = v
            if not v.get("ok"):
                all_ok = False
                warnings.append(f"PDF audit failed: {v}")
        elif fmt == "pptx":
            p = build_pptx(doc, out_root / f"{base_name}.pptx", theme="academic_navy")
            artifacts["pptx"] = str(p)
            v = verify_pptx(p)
            verifications["pptx"] = v
            if not v.get("ok"):
                all_ok = False
                warnings.append(f"PPTX audit failed: {v}")
        elif fmt in {"md", "markdown"}:
            p = build_markdown(doc, out_root / f"{base_name}.md")
            artifacts["md"] = str(p)
            size = p.stat().st_size if p.is_file() else 0
            v = {"ok": size > 0, "size_bytes": size}
            verifications["md"] = v
            if not v["ok"]:
                all_ok = False
                warnings.append("Markdown output is empty")
        else:
            warnings.append(f"Unsupported Stage 3A format skipped: {fmt}")

    return Academic3AExportReport(
        ok=all_ok and bool(artifacts),
        output_dir=str(out_root),
        formats_requested=req_formats,
        artifacts=artifacts,
        verifications=verifications,
        provenance_appendix_rows=appendix_rows,
        warnings=warnings,
    )

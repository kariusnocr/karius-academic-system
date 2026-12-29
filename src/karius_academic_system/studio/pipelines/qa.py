"""Bộ Kiểm định Chất lượng & Toàn vẹn Tài liệu Đa phương thức (`qa.py`).

Kiểm tra:
- Thống kê cấu trúc (số khối, đề mục, đoạn văn, bảng, hình ảnh, chú thích, phân đoạn lời giảng, từ, ký tự).
- Tỷ lệ chữ tiếng Việt có dấu (phát hiện sớm trường hợp mất dấu sau OCR/PDF).
- Chú thích chân trang mồ côi / tham chiếu chú thích bị đứt.
- Kiểm tra sự tồn tại thực tế của mọi tệp hình ảnh tham chiếu (`MediaAsset`).
- Đếm các khối có độ tin cậy thấp (`< 65%`) hoặc cần hậu kiểm (`needs_review`).
- Kiểm định toàn vẹn tệp đầu ra `.docx`, `.pdf`, `.pptx` (XML well-formedness, xref/EOF, Unicode font).
- Chấm điểm sức khỏe 0–100 & kết luận đạt/cần rà soát.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from karius_academic_system.studio.builders import get_optional_publisher_verifier
from karius_academic_system.studio.builders.docx_builder import verify_docx
from karius_academic_system.studio.builders.pdf_builder import verify_pdf
from karius_academic_system.studio.core.ir import BlockType, CanonicalDocument, QAReport

_VI_DIACRITIC_RE = re.compile(r"[àáảãạăắằẳẵặâấầẩẫậđèéẻẽẹêếềểễệìíỉĩịòóỏõọôốồổỗộơớờởỡợùúủũụưứừửữựỳýỷỹỵ]", re.I)


_PARA_LIKE_BLOCKS = {
    BlockType.PARAGRAPH,
    BlockType.LIST_ITEM,
    BlockType.NUMBERED_ITEM,
    BlockType.BLOCKQUOTE,
    BlockType.CALLOUT,
    BlockType.TRANSCRIPT_TURN,
}


def _tally_document_blocks(doc: CanonicalDocument) -> Dict[str, Any]:
    counts = {"heading": 0, "para": 0, "tbl": 0, "media": 0, "fn": 0, "low_conf": 0, "needs_review": 0}
    confs: List[float] = []
    missing_media: List[str] = []
    referenced_fn_ids: set[str] = set()
    defined_fn_ids: set[str] = {f.footnote_id for f in doc.footnotes if f.footnote_id}

    for b in doc.blocks:
        bt = b.block_type
        if bt in BlockType.HEADING_TYPES:
            counts["heading"] += 1
        elif bt in _PARA_LIKE_BLOCKS:
            counts["para"] += 1
        elif bt == BlockType.TABLE:
            counts["tbl"] += 1
        elif bt == BlockType.MEDIA:
            counts["media"] += 1
            if b.media_asset and b.media_asset.image_path and not Path(b.media_asset.image_path).is_file():
                missing_media.append(b.media_asset.image_path)
        elif bt == BlockType.FOOTNOTE:
            counts["fn"] += 1
            if b.footnote_id:
                defined_fn_ids.add(b.footnote_id)

        referenced_fn_ids.update(r.footnote_ref for r in b.runs if r.footnote_ref)
        confs.append(float(b.confidence_avg))
        counts["low_conf"] += int(b.confidence_avg < 65.0)
        counts["needs_review"] += int(bool(b.needs_review))

    orphan_fn = sorted((defined_fn_ids - referenced_fn_ids) | (referenced_fn_ids - defined_fn_ids)) if referenced_fn_ids else []
    return {**counts, "confs": confs, "missing_media": missing_media, "orphan_footnotes": orphan_fn}


def _verify_qa_artifacts(artifact_paths: Optional[Sequence[Path]], warnings: List[str]) -> tuple[Dict[str, Any], int]:
    artifact_checks: Dict[str, Any] = {}
    failed_artifacts = 0
    for ap in artifact_paths or []:
        p = Path(ap)
        ext = p.suffix.lower()
        if ext == ".docx":
            chk = verify_docx(p)
        elif ext == ".pdf":
            chk = verify_pdf(p)
        elif ext in {".pptx", ".epub", ".tex"} and (opt_verifier := get_optional_publisher_verifier(ext)) is not None:
            chk = opt_verifier(p)
        else:
            chk = {"ok": p.is_file() and p.stat().st_size > 0, "size_bytes": p.stat().st_size if p.is_file() else 0}
        artifact_checks[p.name] = chk
        if not chk.get("ok"):
            failed_artifacts += 1
            warnings.append(f"Tệp xuất bản lỗi cấu trúc: {p.name} ({chk.get('error', 'unknown')})")
    return artifact_checks, failed_artifacts


def audit_canonical_document(
    doc: CanonicalDocument,
    *,
    artifact_paths: Optional[Sequence[Path]] = None,
    orthographic_fixes: int = 0,
    sample_repairs: Optional[List[Dict[str, str]]] = None,
) -> QAReport:
    """Chạy kiểm định chất lượng toàn diện cho một `CanonicalDocument` và các tệp xuất bản đi kèm."""
    warnings: List[str] = []
    tally = _tally_document_blocks(doc)
    confs: List[float] = tally["confs"]
    missing_media: List[str] = tally["missing_media"]
    orphan_footnotes: List[str] = tally["orphan_footnotes"]
    low_conf: int = tally["low_conf"]
    needs_review: int = tally["needs_review"]

    full_txt = doc.plain_text()
    letters = [c for c in full_txt if c.isalpha()]
    vi_chars = len(_VI_DIACRITIC_RE.findall(full_txt))
    vi_ratio = round(vi_chars / float(max(1, len(letters))), 4)

    artifact_checks, failed_artifacts = _verify_qa_artifacts(artifact_paths, warnings)

    score = 100.0
    if not doc.blocks:
        score -= 60.0
        warnings.append("Tài liệu chưa có khối nội dung nào.")
    if missing_media:
        score -= min(20.0, len(missing_media) * 5.0)
        warnings.append(f"Thiếu {len(missing_media)} tệp ảnh tham chiếu trên đĩa.")
    if orphan_footnotes:
        score -= min(10.0, len(orphan_footnotes) * 2.5)
        warnings.append(f"Phát hiện {len(orphan_footnotes)} chú thích chưa khớp tham chiếu: {', '.join(orphan_footnotes[:5])}")
    if low_conf > 0:
        score -= min(20.0, low_conf * 2.0)
        warnings.append(f"Có {low_conf} khối độ tin cậy nhận dạng thấp (<65%).")
    if needs_review > 0:
        score -= min(15.0, needs_review * 1.5)
        warnings.append(f"Có {needs_review} khối được đánh dấu cần người dùng hậu kiểm (HTR/OCR).")
    if failed_artifacts > 0:
        score -= failed_artifacts * 25.0

    score = round(max(0.0, min(100.0, score)), 2)
    avg_conf = round(sum(confs) / max(1, len(confs)), 2) if confs else 100.0

    report = QAReport(
        doc_id=doc.doc_id,
        score=score,
        passed=(score >= 70.0 and failed_artifacts == 0 and bool(doc.blocks)),
        block_count=len(doc.blocks),
        heading_count=tally["heading"],
        paragraph_count=tally["para"],
        table_count=tally["tbl"],
        media_count=tally["media"],
        footnote_count=max(len(doc.footnotes), tally["fn"]),
        transcript_segment_count=len(doc.transcript_segments),
        word_count=doc.word_count(),
        char_count=doc.char_count(),
        avg_confidence=avg_conf,
        low_confidence_blocks=low_conf,
        needs_review_count=needs_review,
        orthographic_fixes=orthographic_fixes,
        vietnamese_diacritic_ratio=vi_ratio,
        orphan_footnotes=orphan_footnotes,
        missing_media_files=missing_media,
        warnings=warnings,
        sample_repairs=list(sample_repairs or [])[:30],
        artifact_checks=artifact_checks,
    )
    doc.qa_report = report
    return report

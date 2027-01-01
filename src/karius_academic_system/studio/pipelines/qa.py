"""Quality & Structural Integrity Auditor for KAS Digitizer Studio (`qa.py`, L3)."""

from __future__ import annotations

import importlib
import json
import re
import unicodedata
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence

from karius_academic_system.studio.builders import get_optional_publisher_verifier
from karius_academic_system.studio.builders.docx_builder import verify_docx
from karius_academic_system.studio.builders.pdf_builder import verify_pdf
from karius_academic_system.studio.core.ir import BlockType, CanonicalDocument, QAReport
from karius_academic_system.studio.pipelines._qa_verifiers import (
    _read_utf8_nonempty,
    verify_bibtex,
    verify_csl_json,
    verify_csv,
    verify_html,
    verify_kasdoc,
    verify_markdown,
    verify_ris,
    verify_srt,
    verify_subtitles,
    verify_svg,
    verify_tsv,
    verify_vtt,
)

_VI_DIACRITIC_RE = re.compile(r"[àáảãạăắằẳẵặâấầẩẫậđèéẻẽẹêếềểễệìíỉĩịòóỏõọôốồổỗộơớờởỡợùúủũụưứừửữựỳýỷỹỵ]", re.I)
_PARA_LIKE_BLOCKS = {BlockType.PARAGRAPH, BlockType.LIST_ITEM, BlockType.NUMBERED_ITEM, BlockType.BLOCKQUOTE, BlockType.CALLOUT, BlockType.TRANSCRIPT_TURN}
_ODT_MIMETYPE = "application/vnd.oasis.opendocument.text"
_EPUB_MIMETYPE = "application/epub+zip"


def verify_pdf_a(path: Path) -> Dict[str, Any]:
    """Verify PDF/A structural validity plus embedded XMP PDF/A identification (`pdfaid:part` & `pdfaid:conformance`)."""
    base = verify_pdf(path)
    if not base.get("ok"):
        return {**base, "is_pdf_a": False, "error": base.get("error") or "Invalid base PDF structure."}
    raw = Path(path).read_bytes()
    has_meta = b"/Type /Metadata" in raw or b"xpacket" in raw
    has_part = bool(re.search(rb"pdfaid:part\s*>\s*[1-4]\s*<", raw))
    has_conf = bool(re.search(rb"pdfaid:conformance\s*>\s*[ABU]\s*<", raw, re.IGNORECASE))
    errors = [m for bad, m in ((not has_meta, "Missing XMP /Metadata stream."), (not has_part, "Missing pdfaid:part."), (not has_conf, "Missing pdfaid:conformance.")) if bad]
    res: Dict[str, Any] = {**base, "ok": not errors, "is_pdf_a": not errors, "has_xmp_metadata": has_meta, "has_pdfaid_part": has_part, "has_pdfaid_conformance": has_conf, "errors": errors}
    return res if not errors else {**res, "error": "; ".join(errors)}


def _check_zip_mimetype(zf: zipfile.ZipFile, infos: List[zipfile.ZipInfo], label: str, mimetype: str) -> List[str]:
    if not mimetype:
        return []
    if not infos or infos[0].filename != "mimetype" or infos[0].compress_type != zipfile.ZIP_STORED:
        return [f"First ZIP entry in {label} must be uncompressed 'mimetype'."]
    if zf.read("mimetype").decode("ascii", errors="replace").strip() != mimetype:
        return [f"Invalid {label} mimetype."]
    return []


def _check_zip_xml_member(zf: zipfile.ZipFile, name: str, label: str, check_nfc: bool) -> List[str]:
    txt = zf.read(name).decode("utf-8")
    ET.fromstring(txt.encode("utf-8"))
    if check_nfc and not unicodedata.is_normalized("NFC", txt):
        return [f"{label} entry {name} is not Unicode NFC normalized."]
    return []


def _verify_zip_xml(
    path: Path,
    label: str,
    required_xml: Sequence[str],
    *,
    mimetype: str = "",
    pattern_xml: str = "",
    nfc_parts: Sequence[str] = (),
) -> Dict[str, Any]:
    p = Path(path)
    if not p.is_file() or p.stat().st_size == 0:
        return {"ok": False, "error": f"Missing or empty {label} file: {p}"}
    errors: List[str] = []
    matched_count = 0
    try:
        with zipfile.ZipFile(p, "r") as zf:
            infos = zf.infolist()
            names = {i.filename for i in infos}
            errors.extend(_check_zip_mimetype(zf, infos, label, mimetype))
            for req in required_xml:
                if req not in names:
                    errors.append(f"Missing required {label} entry: {req}")
                else:
                    errors.extend(_check_zip_xml_member(zf, req, label, req in nfc_parts))
            if pattern_xml:
                matched = sorted(n for n in names if re.fullmatch(pattern_xml, n))
                matched_count = len(matched)
                if not matched:
                    errors.append(f"No matching XML entries ({pattern_xml}) in {label}.")
                for mname in matched:
                    errors.extend(_check_zip_xml_member(zf, mname, label, "*" in nfc_parts))
    except (zipfile.BadZipFile, ET.ParseError, UnicodeDecodeError) as exc:
        return {"ok": False, "error": f"Invalid {label} archive: {exc}"}
    res: Dict[str, Any] = {"ok": not errors, "size_bytes": p.stat().st_size, "matched_parts": matched_count, "errors": errors}
    return res if not errors else {**res, "error": "; ".join(errors)}


def verify_odt(path: Path) -> Dict[str, Any]:
    """Verify `.odt` OpenDocument ZIP structure, uncompressed mimetype, XML well-formedness, and NFC safety."""
    try:
        fn = getattr(importlib.import_module("kas_plugin_publishers.odt_builder"), "verify_odt", None)
        if callable(fn):
            return dict(fn(path))
    except ImportError:
        pass
    return _verify_zip_xml(path, "ODT", ("META-INF/manifest.xml", "content.xml", "styles.xml"), mimetype=_ODT_MIMETYPE, nfc_parts=("content.xml",))


def verify_pptx(path: Path) -> Dict[str, Any]:
    """Verify `.pptx` OOXML structure via `kas-plugin-publishers` or stdlib ZIP/XML fallback."""
    if (opt := get_optional_publisher_verifier("pptx")) is not None:
        return opt(path)
    return _verify_zip_xml(path, "PPTX", ("[Content_Types].xml", "ppt/presentation.xml"), pattern_xml=r"ppt/slides/slide\d+\.xml")


def verify_epub(path: Path) -> Dict[str, Any]:
    """Verify `.epub` OCF structure via `kas-plugin-publishers` or stdlib ZIP/XML fallback."""
    if (opt := get_optional_publisher_verifier("epub")) is not None:
        return opt(path)
    return _verify_zip_xml(path, "EPUB", ("META-INF/container.xml",), mimetype=_EPUB_MIMETYPE)


def verify_latex(path: Path) -> Dict[str, Any]:
    """Verify `.tex` LaTeX syntax, balanced environments, and NFC safety."""
    if (opt := get_optional_publisher_verifier("latex")) is not None:
        return opt(path)
    raw, size, err = _read_utf8_nonempty(path, "LaTeX")
    if err is not None or raw is None:
        return err or {"ok": False, "error": "Failed to read LaTeX file."}
    begins, ends = re.findall(r"\\begin\{([^}]+)\}", raw), re.findall(r"\\end\{([^}]+)\}", raw)
    ok = r"\documentclass" in raw and r"\begin{document}" in raw and r"\end{document}" in raw and len(begins) == len(ends) and unicodedata.is_normalized("NFC", raw)
    return {"ok": ok, "size_bytes": size, "environments": len(begins), "balanced": len(begins) == len(ends)}


def verify_xlsx(path: Path) -> Dict[str, Any]:
    """Verify `.xlsx` OOXML ZIP structure, XML well-formedness, worksheet presence, and NFC safety."""
    res = _verify_zip_xml(path, "XLSX", ("[Content_Types].xml", "_rels/.rels", "xl/workbook.xml"), pattern_xml=r"xl/worksheets/sheet\d+\.xml", nfc_parts=("*",))
    return {**res, "sheet_count": res.get("matched_parts", 0)}


OUTPUT_VERIFIERS: Dict[str, Callable[[Path], Dict[str, Any]]] = {
    "docx": verify_docx,
    "pdf": verify_pdf,
    "pdf_a": verify_pdf_a,
    "pptx": verify_pptx,
    "odt": verify_odt,
    "md": verify_markdown,
    "html": verify_html,
    "latex": verify_latex,
    "epub": verify_epub,
    "srt": verify_srt,
    "vtt": verify_vtt,
    "xlsx": verify_xlsx,
    "csv": verify_csv,
    "tsv": verify_tsv,
    "bib": verify_bibtex,
    "ris": verify_ris,
    "csl_json": verify_csl_json,
    "kasdoc": verify_kasdoc,
    "svg": verify_svg,
}

_FORMAT_ALIASES: Dict[str, str] = {
    "markdown": "md", "htm": "html", "xhtml": "html", "tex": "latex",
    "bibtex": "bib", "csl": "csl_json", "pdfa": "pdf_a", "kasdoc.json": "kasdoc",
}


def _detect_verifier_format(p: Path, fmt: str) -> str:
    resolved = (fmt or "auto").strip().lower().lstrip(".")
    if resolved not in {"", "auto"}:
        return _FORMAT_ALIASES.get(resolved, resolved)
    if p.is_dir():
        return "second_brain"
    lower_name = p.name.lower()
    if lower_name.endswith((".pdfa.pdf", "_pdfa.pdf")):
        return "pdf_a"
    if lower_name.endswith(".csl.json"):
        return "csl_json"
    if lower_name.endswith(".kasdoc.json"):
        return "kasdoc"
    ext = p.suffix.lower().lstrip(".")
    return _FORMAT_ALIASES.get(ext, ext)


def verify_output_artifact(path: Path, *, fmt: str = "auto") -> Dict[str, Any]:
    """Unified dispatcher verifying any exported KAS output artifact across all 16+ canonical formats."""
    p = Path(path)
    resolved = _detect_verifier_format(p, fmt)
    if resolved in OUTPUT_VERIFIERS:
        return OUTPUT_VERIFIERS[resolved](p)
    if resolved == "json":
        raw, size, err = _read_utf8_nonempty(p, "JSON")
        if err is not None or raw is None:
            return err or {"ok": False, "error": "JSON không hợp lệ"}
        try:
            json.loads(raw)
            return {"ok": True, "size_bytes": size}
        except Exception as exc:
            return {"ok": False, "size_bytes": size, "error": f"JSON không hợp lệ: {exc}"}
    if resolved == "second_brain" or p.is_dir():
        return {"ok": bool(mds := list(p.glob("*.md"))), "md_files": len(mds)} if p.is_dir() else {"ok": False, "error": f"Không tồn tại thư mục Second Brain: {p}"}
    return {"ok": p.is_file() and p.stat().st_size > 0, "size_bytes": p.stat().st_size if p.is_file() else 0}


def _tally_document_blocks(doc: CanonicalDocument) -> Dict[str, Any]:
    counts = {"heading": 0, "para": 0, "tbl": 0, "media": 0, "fn": 0, "low_conf": 0, "needs_review": 0}
    confs: List[float] = []
    missing_media: List[str] = []
    ref_fn: set[str] = set()
    def_fn: set[str] = {f.footnote_id for f in doc.footnotes if f.footnote_id}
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
                def_fn.add(b.footnote_id)
        ref_fn.update(r.footnote_ref for r in b.runs if r.footnote_ref)
        confs.append(float(b.confidence_avg))
        counts["low_conf"] += int(b.confidence_avg < 65.0)
        counts["needs_review"] += int(bool(b.needs_review))
    orphan_fn = sorted((def_fn - ref_fn) | (ref_fn - def_fn)) if ref_fn else []
    return {**counts, "confs": confs, "missing_media": missing_media, "orphan_footnotes": orphan_fn}


def _verify_qa_artifacts(artifact_paths: Optional[Sequence[Path]], warnings: List[str]) -> tuple[Dict[str, Any], int]:
    checks: Dict[str, Any] = {}
    failed = 0
    for ap in artifact_paths or []:
        p = Path(ap)
        chk = verify_output_artifact(p)
        checks[p.name] = chk
        if not chk.get("ok"):
            failed += 1
            warnings.append(f"Tệp xuất bản lỗi cấu trúc: {p.name} ({chk.get('error', 'unknown')})")
    return checks, failed


def audit_canonical_document(
    doc: CanonicalDocument,
    *,
    artifact_paths: Optional[Sequence[Path]] = None,
    orthographic_fixes: int = 0,
    sample_repairs: Optional[List[Dict[str, str]]] = None,
) -> QAReport:
    """Run comprehensive quality & output artifact verification for a `CanonicalDocument`."""
    warnings: List[str] = []
    tally = _tally_document_blocks(doc)
    confs, missing_media, orphan_fn = tally["confs"], tally["missing_media"], tally["orphan_footnotes"]
    low_conf, needs_review = tally["low_conf"], tally["needs_review"]
    full_txt = doc.plain_text()
    letters = [c for c in full_txt if c.isalpha()]
    vi_ratio = round(len(_VI_DIACRITIC_RE.findall(full_txt)) / float(max(1, len(letters))), 4)
    artifact_checks, failed_artifacts = _verify_qa_artifacts(artifact_paths, warnings)

    score = 100.0
    if not doc.blocks:
        score -= 60.0
        warnings.append("Tài liệu chưa có khối nội dung nào.")
    if missing_media:
        score -= min(20.0, len(missing_media) * 5.0)
        warnings.append(f"Thiếu {len(missing_media)} tệp ảnh tham chiếu trên đĩa.")
    if orphan_fn:
        score -= min(10.0, len(orphan_fn) * 2.5)
        warnings.append(f"Phát hiện {len(orphan_fn)} chú thích chưa khớp tham chiếu: {', '.join(orphan_fn[:5])}")
    if low_conf > 0:
        score -= min(20.0, low_conf * 2.0)
        warnings.append(f"Có {low_conf} khối độ tin cậy nhận dạng thấp (<65%).")
    if needs_review > 0:
        score -= min(15.0, needs_review * 1.5)
        warnings.append(f"Có {needs_review} khối được đánh dấu cần người dùng hậu kiểm (HTR/OCR).")
    if failed_artifacts > 0:
        score -= failed_artifacts * 25.0

    score = round(max(0.0, min(100.0, score)), 2)
    report = QAReport(
        doc_id=doc.doc_id, score=score, passed=(score >= 70.0 and failed_artifacts == 0 and bool(doc.blocks)),
        block_count=len(doc.blocks), heading_count=tally["heading"], paragraph_count=tally["para"],
        table_count=tally["tbl"], media_count=tally["media"], footnote_count=max(len(doc.footnotes), tally["fn"]),
        transcript_segment_count=len(doc.transcript_segments), word_count=doc.word_count(), char_count=doc.char_count(),
        avg_confidence=round(sum(confs) / max(1, len(confs)), 2) if confs else 100.0,
        low_confidence_blocks=low_conf, needs_review_count=needs_review, orthographic_fixes=orthographic_fixes,
        vietnamese_diacritic_ratio=vi_ratio, orphan_footnotes=orphan_fn, missing_media_files=missing_media,
        warnings=warnings, sample_repairs=list(sample_repairs or [])[:30], artifact_checks=artifact_checks,
    )
    doc.qa_report = report
    return report


__all__ = [
    "OUTPUT_VERIFIERS", "audit_canonical_document", "verify_bibtex", "verify_csv",
    "verify_csl_json", "verify_docx", "verify_epub", "verify_html", "verify_kasdoc",
    "verify_latex", "verify_markdown", "verify_odt", "verify_output_artifact",
    "verify_pdf", "verify_pdf_a", "verify_pptx", "verify_ris", "verify_srt",
    "verify_subtitles", "verify_svg", "verify_tsv", "verify_vtt", "verify_xlsx",
]

"""Quality & Structural Integrity Auditor for KAS Digitizer Studio (`qa.py`, L3)."""

from __future__ import annotations

import json
import re
import unicodedata
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from karius_academic_system.studio.builders import get_optional_publisher_verifier
from karius_academic_system.studio.builders.docx_builder import verify_docx
from karius_academic_system.studio.builders.pdf_builder import verify_pdf
from karius_academic_system.studio.core.ir import BlockType, CanonicalDocument, QAReport

_VI_DIACRITIC_RE = re.compile(r"[àáảãạăắằẳẵặâấầẩẫậđèéẻẽẹêếềểễệìíỉĩịòóỏõọôốồổỗộơớờởỡợùúủũụưứừửữựỳýỷỹỵ]", re.I)
_PARA_LIKE_BLOCKS = {BlockType.PARAGRAPH, BlockType.LIST_ITEM, BlockType.NUMBERED_ITEM, BlockType.BLOCKQUOTE, BlockType.CALLOUT, BlockType.TRANSCRIPT_TURN}
_HTML_VOID = frozenset({"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"})
_HTML_SEMANTIC = frozenset({"header", "nav", "main", "article", "section", "aside", "footer", "figure", "figcaption", "h1", "h2", "h3", "h4", "h5", "h6"})
_YAML_LINE_RE = re.compile(r"^(?:#.*|[A-Za-z0-9_.-]+\s*:.*|-\s+.*|\s+.*)$")
_SUB_TS_RE = re.compile(r"^(\d{1,2}:\d{2}:\d{2}[.,]\d{3}|\d{2}:\d{2}[.,]\d{3})\s*-->\s*(\d{1,2}:\d{2}:\d{2}[.,]\d{3}|\d{2}:\d{2}[.,]\d{3})(?:\s+.*)?$")


def _read_utf8_nonempty(path: Path, label: str) -> Tuple[Optional[str], int, Optional[Dict[str, Any]]]:
    p = Path(path)
    if not p.is_file():
        return None, 0, {"ok": False, "error": f"Không tồn tại tệp: {p}"}
    size = p.stat().st_size
    if size == 0:
        return None, 0, {"ok": False, "size_bytes": 0, "error": f"Tệp {label} rỗng."}
    try:
        return p.read_bytes().decode("utf-8"), size, None
    except UnicodeDecodeError as exc:
        return None, size, {"ok": False, "size_bytes": size, "error": f"Lỗi mã hóa UTF-8: {exc}"}


class _HTMLAuditParser(HTMLParser):
    def __init__(self, base_dir: Path) -> None:
        super().__init__(convert_charrefs=True)
        self.base_dir, self.tag_count, self.math_elements = base_dir, 0, 0
        self.stack: List[str] = []
        self.has_lang, self.has_title, self._in_title, self.has_semantic_or_aria = False, False, False, False
        self.broken_local_images: List[str] = []
        self.errors: List[str] = []

    def handle_starttag(self, tag: str, attrs: List[tuple[str, Optional[str]]]) -> None:
        t = tag.lower()
        self.tag_count += 1
        am = {k.lower(): (v or "") for k, v in attrs}
        self.has_lang = self.has_lang or (t == "html" and bool(am.get("lang", "").strip()))
        self._in_title = True if t == "title" else self._in_title
        self.math_elements += int(t == "math")
        if t in _HTML_SEMANTIC or "role" in am or any(k.startswith("aria-") for k in am):
            self.has_semantic_or_aria = True
        if t == "img" and (src := am.get("src", "").strip()) and not src.lower().startswith(("http://", "https://", "data:", "#", "//")) and not (self.base_dir / src).is_file() and not Path(src).is_file():
            self.broken_local_images.append(src)
        if t not in _HTML_VOID:
            self.stack.append(t)

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        self._in_title = False if t == "title" else self._in_title
        if t in _HTML_VOID:
            return
        if t in self.stack:
            while self.stack and self.stack[-1] != t:
                self.stack.pop()
            if self.stack:
                self.stack.pop()
        else:
            self.errors.append(f"Thẻ đóng không khớp: </{t}>")

    def handle_data(self, data: str) -> None:
        if self._in_title and data.strip():
            self.has_title = True


def verify_html(path: Path) -> Dict[str, Any]:
    """Verify HTML5 structure, `lang`, semantic/ARIA markup, MathML, and local image links."""
    raw, size, err = _read_utf8_nonempty(path, "HTML")
    if err is not None or raw is None:
        return err or {"ok": False, "error": "Lỗi đọc HTML"}
    parser = _HTMLAuditParser(Path(path).parent)
    try:
        parser.feed(raw)
        parser.close()
    except Exception as exc:
        return {"ok": False, "size_bytes": size, "error": f"Lỗi phân tích HTML: {exc}"}
    errors = list(parser.errors)
    if parser.tag_count == 0:
        errors.append("Không tìm thấy thẻ HTML hợp lệ.")
    if not parser.has_lang:
        errors.append("Thiếu thuộc tính lang trên thẻ <html>.")
    if parser.broken_local_images:
        errors.append(f"Thiếu {len(parser.broken_local_images)} ảnh cục bộ tham chiếu.")
    if parser.stack:
        errors.append(f"Thẻ chưa đóng: {', '.join(parser.stack[-4:])}")
    res: Dict[str, Any] = {
        "ok": not errors, "size_bytes": size, "has_lang": parser.has_lang, "has_title": parser.has_title,
        "has_semantic_or_aria": parser.has_semantic_or_aria, "math_elements": parser.math_elements,
        "broken_local_images": parser.broken_local_images, "errors": errors,
    }
    return res if not errors else {**res, "error": "; ".join(errors)}


def verify_markdown(path: Path) -> Dict[str, Any]:
    """Verify Markdown UTF-8 NFC normalization, YAML frontmatter syntax, and balanced code/math fences."""
    text, size, err = _read_utf8_nonempty(path, "Markdown")
    if err is not None or text is None:
        return err or {"ok": False, "error": "Lỗi đọc Markdown"}
    errors: List[str] = []
    is_nfc = unicodedata.is_normalized("NFC", text)
    if not is_nfc:
        errors.append("Văn bản Markdown chưa đạt chuẩn Unicode NFC.")
    lines = text.replace("\r\n", "\n").split("\n")
    has_fm, start_idx = False, 0
    if lines and lines[0].strip() == "---":
        end_fm = next((i for i in range(1, len(lines)) if lines[i].strip() == "---"), -1)
        if end_fm < 0:
            errors.append("YAML frontmatter mở '---' nhưng chưa đóng.")
        else:
            has_fm, start_idx = True, end_fm + 1
            if bad_fm := [ln for ln in lines[1:end_fm] if ln.strip() and not _YAML_LINE_RE.match(ln)]:
                errors.append(f"Dòng YAML frontmatter không hợp lệ: {bad_fm[0][:60]}")
    in_fence, fence_tok, math_markers = False, "", 0
    for ln in lines[start_idx:]:
        s = ln.strip()
        if s.startswith(("```", "~~~")):
            tok = s[:3]
            in_fence, fence_tok = (True, tok) if not in_fence else ((False, "") if tok == fence_tok else (in_fence, fence_tok))
        elif not in_fence:
            math_markers += len(re.findall(r"(?<!\\)\$\$", ln))
    bal_code, bal_math = not in_fence, (math_markers % 2 == 0)
    if not bal_code:
        errors.append("Khối mã nguồn (``` / ~~~) chưa đóng cân bằng.")
    if not bal_math:
        errors.append("Dấu công thức khối $$ không cân bằng.")
    res: Dict[str, Any] = {
        "ok": not errors, "size_bytes": size, "is_nfc": is_nfc, "has_frontmatter": has_fm,
        "balanced_code_fences": bal_code, "balanced_display_math": bal_math, "errors": errors,
    }
    return res if not errors else {**res, "error": "; ".join(errors)}


def _sub_ts_to_sec(raw: str) -> float:
    parts = raw.strip().replace(",", ".").split(":")
    return (int(parts[0]) * 3600 + int(parts[1]) * 60 + float(parts[2])) if len(parts) == 3 else (int(parts[0]) * 60 + float(parts[1]))


def verify_subtitles(path: Path) -> Dict[str, Any]:
    """Verify `.srt` / `.vtt` timestamp syntax, monotonic ordering (`start <= end`), and non-empty cues."""
    raw, size, err = _read_utf8_nonempty(path, "phụ đề")
    if err is not None or raw is None:
        return err or {"ok": False, "error": "Lỗi đọc phụ đề"}
    text = raw.lstrip("\ufeff")
    is_vtt = Path(path).suffix.lower() == ".vtt" or text.lstrip().upper().startswith("WEBVTT")
    errors: List[str] = []
    if is_vtt and not text.lstrip().upper().startswith("WEBVTT"):
        errors.append("Tệp WebVTT phải bắt đầu bằng tiêu đề WEBVTT.")
    cues, empty_cues, non_mono, inverted, prev_st = 0, 0, 0, 0, -1.0
    for blk in re.split(r"\r?\n\s*\r?\n", text.strip()):
        lines = [ln.strip() for ln in blk.splitlines() if ln.strip()]
        if not lines or lines[0].upper().startswith(("WEBVTT", "NOTE", "STYLE")):
            continue
        ts_i = next((i for i, ln in enumerate(lines) if "-->" in ln), -1)
        m_ts = _SUB_TS_RE.match(lines[ts_i]) if ts_i >= 0 else None
        if not m_ts:
            errors.append(f"Cú pháp mốc thời gian không hợp lệ: {lines[max(0, ts_i)][:50]}")
            continue
        cues += 1
        st, en = _sub_ts_to_sec(m_ts.group(1)), _sub_ts_to_sec(m_ts.group(2))
        inverted += int(st > en)
        non_mono += int(prev_st >= 0.0 and st < prev_st)
        prev_st = st
        empty_cues += int(not " ".join(lines[ts_i + 1 :]).strip())
    for cond, msg in (
        (cues == 0, "Không có cue phụ đề hợp lệ nào."),
        (inverted > 0, f"Phát hiện {inverted} cue có thời gian bắt đầu lớn hơn kết thúc."),
        (non_mono > 0, f"Phát hiện {non_mono} cue không đơn điệu theo thời gian."),
        (empty_cues > 0, f"Phát hiện {empty_cues} cue rỗng nội dung."),
    ):
        if cond:
            errors.append(msg)
    res: Dict[str, Any] = {
        "ok": not errors, "size_bytes": size, "format": "vtt" if is_vtt else "srt", "cue_count": cues,
        "empty_cues": empty_cues, "non_monotonic_cues": non_mono, "inverted_cues": inverted, "errors": errors,
    }
    return res if not errors else {**res, "error": "; ".join(errors)}


def verify_svg(path: Path) -> Dict[str, Any]:
    """Verify SVG XML well-formedness, `viewBox`, and accessibility (`<title>` or `role='img'`/`aria-*`)."""
    p = Path(path)
    if not p.is_file():
        return {"ok": False, "error": f"Không tồn tại tệp: {p}"}
    size = p.stat().st_size
    if size == 0:
        return {"ok": False, "size_bytes": 0, "error": "Tệp SVG rỗng."}
    try:
        root = ET.fromstring(p.read_bytes())
    except ET.ParseError as exc:
        return {"ok": False, "size_bytes": size, "error": f"Lỗi cú pháp XML SVG: {exc}"}
    root_local = root.tag.rsplit("}", 1)[-1].lower()
    has_vb = bool(root.attrib.get("viewBox", "").strip())
    has_title = any(el.tag.rsplit("}", 1)[-1].lower() == "title" and "".join(el.itertext()).strip() for el in root.iter())
    has_aria = root.attrib.get("role", "").lower() == "img" or bool(root.attrib.get("aria-label") or root.attrib.get("aria-labelledby"))
    errors = [
        msg for bad, msg in (
            (root_local != "svg", f"Phần tử gốc phải là <svg>, nhận được <{root_local}>."),
            (not has_vb, "Thiếu thuộc tính viewBox trên phần tử <svg>."),
            (not (has_title or has_aria), "Thiếu thẻ tiếp cận <title> hoặc role='img'/aria-label trên SVG."),
        ) if bad
    ]
    res: Dict[str, Any] = {"ok": not errors, "size_bytes": size, "has_viewbox": has_vb, "has_title": has_title, "has_aria": has_aria, "errors": errors}
    return res if not errors else {**res, "error": "; ".join(errors)}


def verify_output_artifact(path: Path, *, fmt: str = "auto") -> Dict[str, Any]:
    """Unified dispatcher verifying any exported KAS output artifact by format or extension."""
    p = Path(path)
    resolved = (fmt or "auto").strip().lower().lstrip(".")
    if resolved in {"", "auto"}:
        resolved = "second_brain" if p.is_dir() else p.suffix.lower().lstrip(".")
    direct = {"docx": verify_docx, "pdf": verify_pdf, "html": verify_html, "htm": verify_html, "xhtml": verify_html, "md": verify_markdown, "markdown": verify_markdown, "srt": verify_subtitles, "vtt": verify_subtitles, "svg": verify_svg}
    if resolved in direct:
        return direct[resolved](p)
    if resolved in {"pptx", "epub", "tex", "latex"} and (opt := get_optional_publisher_verifier(".tex" if resolved == "latex" else f".{resolved}")) is not None:
        return opt(p)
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
    "audit_canonical_document", "verify_html", "verify_markdown",
    "verify_output_artifact", "verify_subtitles", "verify_svg",
]

"""Quality & Structural Integrity Auditor for KAS Digitizer Studio (`qa.py`, L3)."""

from __future__ import annotations

import csv
import importlib
import io
import json
import re
import unicodedata
import xml.etree.ElementTree as ET
import zipfile
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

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
_BIB_ENTRY_RE = re.compile(r"@([A-Za-z]+)\s*\{\s*([^,\s{}]+)\s*,")
_RIS_LINE_RE = re.compile(r"^[A-Z0-9]{2}  -(?: |$)")
_ODT_MIMETYPE = "application/vnd.oasis.opendocument.text"
_EPUB_MIMETYPE = "application/epub+zip"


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


def _verify_sub_variant(path: Path, expected: str) -> Dict[str, Any]:
    res = verify_subtitles(path)
    if not res.get("ok"):
        return res
    raw = Path(path).read_bytes().decode("utf-8", errors="replace")
    is_nfc = unicodedata.is_normalized("NFC", raw)
    errors = list(res.get("errors") or [])
    if expected == "srt" and res.get("format") == "vtt":
        errors.append("Expected SRT format, got WebVTT header.")
    if expected == "vtt" and not raw.lstrip("\ufeff").lstrip().upper().startswith("WEBVTT"):
        errors.append("Missing WEBVTT header.")
    if not is_nfc:
        errors.append(f"{expected.upper()} file is not Unicode NFC normalized.")
    out = {**res, "format": expected, "is_nfc": is_nfc, "ok": not errors, "errors": errors}
    return out if not errors else {**out, "error": "; ".join(errors)}


def verify_srt(path: Path) -> Dict[str, Any]:
    """Verify `.srt` subtitle structure, timestamps, and Unicode NFC normalization."""
    return _verify_sub_variant(path, "srt")


def verify_vtt(path: Path) -> Dict[str, Any]:
    """Verify `.vtt` WebVTT header, timestamps, and Unicode NFC normalization."""
    return _verify_sub_variant(path, "vtt")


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
            if mimetype:
                if not infos or infos[0].filename != "mimetype" or infos[0].compress_type != zipfile.ZIP_STORED:
                    errors.append(f"First ZIP entry in {label} must be uncompressed 'mimetype'.")
                elif zf.read("mimetype").decode("ascii", errors="replace").strip() != mimetype:
                    errors.append(f"Invalid {label} mimetype.")
            for req in required_xml:
                if req not in names:
                    errors.append(f"Missing required {label} entry: {req}")
                    continue
                txt = zf.read(req).decode("utf-8")
                ET.fromstring(txt.encode("utf-8"))
                if req in nfc_parts and not unicodedata.is_normalized("NFC", txt):
                    errors.append(f"{label} entry {req} is not Unicode NFC normalized.")
            if pattern_xml:
                matched = sorted(n for n in names if re.fullmatch(pattern_xml, n))
                matched_count = len(matched)
                if not matched:
                    errors.append(f"No matching XML entries ({pattern_xml}) in {label}.")
                for mname in matched:
                    txt = zf.read(mname).decode("utf-8")
                    ET.fromstring(txt.encode("utf-8"))
                    if "*" in nfc_parts and not unicodedata.is_normalized("NFC", txt):
                        errors.append(f"{label} entry {mname} is not Unicode NFC normalized.")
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


def _verify_delimited(path: Path, *, delimiter: str, label: str) -> Dict[str, Any]:
    p = Path(path)
    if not p.is_file() or p.stat().st_size == 0:
        return {"ok": False, "error": f"Missing or empty {label} file: {p}"}
    raw_bytes = p.read_bytes()
    has_bom = raw_bytes.startswith(b"\xef\xbb\xbf")
    try:
        text = raw_bytes.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        return {"ok": False, "size_bytes": len(raw_bytes), "error": f"Invalid UTF-8 in {label}: {exc}"}
    is_nfc = unicodedata.is_normalized("NFC", text)
    rows = [r for r in csv.reader(io.StringIO(text), delimiter=delimiter) if any(c.strip() for c in r)]
    errors = [m for bad, m in ((not has_bom, f"Missing UTF-8 BOM in {label}."), (not is_nfc, f"{label} is not NFC."), (not rows, f"{label} has no rows.")) if bad]
    res: Dict[str, Any] = {"ok": not errors, "size_bytes": len(raw_bytes), "has_utf8_bom": has_bom, "is_nfc": is_nfc, "row_count": len(rows), "errors": errors}
    return res if not errors else {**res, "error": "; ".join(errors)}


def verify_csv(path: Path) -> Dict[str, Any]:
    """Verify UTF-8 BOM `.csv` syntax, non-empty rows, and Unicode NFC normalization."""
    return _verify_delimited(path, delimiter=",", label="CSV")


def verify_tsv(path: Path) -> Dict[str, Any]:
    """Verify UTF-8 BOM `.tsv` syntax, non-empty rows, and Unicode NFC normalization."""
    return _verify_delimited(path, delimiter="\t", label="TSV")


def verify_bibtex(path: Path) -> Dict[str, Any]:
    """Verify `.bib` BibTeX syntax (`@type{key, ...}`), balanced braces, and NFC safety."""
    raw, size, err = _read_utf8_nonempty(path, "BibTeX")
    if err is not None or raw is None:
        return err or {"ok": False, "error": "Failed to read BibTeX file."}
    entries = _BIB_ENTRY_RE.findall(raw)
    depth, unbalanced, i, n = 0, False, 0, len(raw)
    while i < n:
        if raw[i] == "\\" and i + 1 < n:
            i += 2
            continue
        depth += 1 if raw[i] == "{" else (-1 if raw[i] == "}" else 0)
        if depth < 0:
            unbalanced = True
            break
        i += 1
    balanced, is_nfc = (not unbalanced and depth == 0), unicodedata.is_normalized("NFC", raw)
    errors = [m for bad, m in ((not entries, "No valid BibTeX entry."), (not balanced, "Unbalanced braces."), (not is_nfc, "BibTeX is not NFC.")) if bad]
    res: Dict[str, Any] = {"ok": not errors, "size_bytes": size, "entry_count": len(entries), "balanced_braces": balanced, "is_nfc": is_nfc, "errors": errors}
    return res if not errors else {**res, "error": "; ".join(errors)}


def verify_ris(path: Path) -> Dict[str, Any]:
    """Verify `.ris` record tags (`TY  - ...` / `ER  - `) and Unicode NFC safety."""
    raw, size, err = _read_utf8_nonempty(path, "RIS")
    if err is not None or raw is None:
        return err or {"ok": False, "error": "Failed to read RIS file."}
    lines = [ln for ln in raw.splitlines() if ln.strip()]
    bad = [ln for ln in lines if not _RIS_LINE_RE.match(ln)]
    ty_cnt, er_cnt = sum(1 for ln in lines if ln.startswith("TY  - ")), sum(1 for ln in lines if ln.startswith("ER  -"))
    is_nfc = unicodedata.is_normalized("NFC", raw)
    errors = [m for cond, m in ((ty_cnt == 0, "Missing TY  - tag."), (ty_cnt != er_cnt, "Mismatched TY/ER count."), (bool(bad), f"Malformed RIS line: {bad[0][:50]}" if bad else ""), (not is_nfc, "RIS is not NFC.")) if cond]
    res: Dict[str, Any] = {"ok": not errors, "size_bytes": size, "record_count": ty_cnt, "is_nfc": is_nfc, "errors": errors}
    return res if not errors else {**res, "error": "; ".join(errors)}


def verify_csl_json(path: Path) -> Dict[str, Any]:
    """Verify `.csl.json` array structure (`id`, `type`) and Unicode NFC safety."""
    raw, size, err = _read_utf8_nonempty(path, "CSL-JSON")
    if err is not None or raw is None:
        return err or {"ok": False, "error": "Failed to read CSL-JSON file."}
    is_nfc = unicodedata.is_normalized("NFC", raw)
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        return {"ok": False, "size_bytes": size, "error": f"Invalid JSON: {exc}"}
    errors: List[str] = []
    if not isinstance(data, list) or not data:
        errors.append("CSL-JSON root must be a non-empty array.")
    elif any(not isinstance(it, dict) or not it.get("id") or not it.get("type") for it in data):
        errors.append("CSL-JSON item missing required 'id' or 'type'.")
    if not is_nfc:
        errors.append("CSL-JSON is not NFC.")
    res: Dict[str, Any] = {"ok": not errors, "size_bytes": size, "item_count": len(data) if isinstance(data, list) else 0, "is_nfc": is_nfc, "errors": errors}
    return res if not errors else {**res, "error": "; ".join(errors)}


def verify_kasdoc(path: Path) -> Dict[str, Any]:
    """Verify `.kasdoc.json` Canonical Document IR structure and Unicode NFC safety."""
    raw, size, err = _read_utf8_nonempty(path, "KASDoc IR JSON")
    if err is not None or raw is None:
        return err or {"ok": False, "error": "Failed to read KASDoc JSON."}
    is_nfc = unicodedata.is_normalized("NFC", raw)
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        return {"ok": False, "size_bytes": size, "error": f"Invalid JSON: {exc}"}
    errors: List[str] = []
    if not isinstance(data, dict) or not ({"doc_id", "metadata", "blocks"} <= set(data.keys()) or {"ir_version", "document_id", "content"} <= set(data.keys())):
        errors.append("Missing required KASDoc IR fields.")
    if not is_nfc:
        errors.append("KASDoc JSON is not NFC.")
    res: Dict[str, Any] = {"ok": not errors, "size_bytes": size, "is_nfc": is_nfc, "errors": errors}
    return res if not errors else {**res, "error": "; ".join(errors)}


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

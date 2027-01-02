"""PDF Reader (`pypdfium2` Apache-2.0/BSD primary, optional MIT Docling/MarkItDown adapters, CLI & pure-Python fallback) — L2."""

from __future__ import annotations

import contextlib
import re
import shutil
import subprocess
import tempfile
import zlib
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple, Union

from karius_academic_system.media.readers.text import (
    _normalize_extracted_text,
    _res,
    compute_text_stats,
)

_CID_TOKEN_RE = re.compile(r"\(cid:\d+\)")
_MATH_SYMBOL_RE = re.compile(
    r"[∫∑∏√∂∇±≤≥≠≈∞∀∃∈∉⊂⊃∪∩→⇒⇔α-ωΑ-Ω]"
    r"|\\(?:frac|sqrt|sum|int|prod|alpha|beta|gamma|theta|lambda|sigma|partial|nabla|begin|ce)\b"
)
_TABLE_LINE_RE = re.compile(r"(?:\|[^|\n]+\|)|(?:\S+\t\S+\t\S+)|(?:\S+\s{3,}\S+\s{3,}\S+)")
_ROUTE_BACKEND_MAP: Dict[str, str] = {
    "text": "native_text",
    "ocr": "tesseract",
    "vlm": "granite_docling",
    "htr": "htr",
}


def extract_with_docling(path: Path) -> Optional[str]:
    """Optional lazy MIT `docling` adapter returning Markdown if installed, else `None`."""
    try:
        from docling.document_converter import DocumentConverter  # type: ignore[import-not-found]

        converter = DocumentConverter()
        result = converter.convert(str(path))
        doc = getattr(result, "document", None)
        if doc is not None and hasattr(doc, "export_to_markdown"):
            md = str(doc.export_to_markdown() or "").strip()
            return md or None
    except Exception:
        return None
    return None


def extract_with_markitdown(path: Path) -> Optional[str]:
    """Optional lazy MIT `markitdown` adapter returning Markdown if installed, else `None`."""
    try:
        from markitdown import MarkItDown  # type: ignore[import-not-found]

        md = MarkItDown()
        result = md.convert(str(path))
        txt = str(getattr(result, "text_content", "") or "").strip()
        return txt or None
    except Exception:
        return None
    return None


def _extract_with_pypdfium2(path: Path, max_pages: int = 40) -> Optional[Tuple[Dict[str, Any], int, str]]:
    """Extract PDF text using permissive `pypdfium2` (Apache-2.0/BSD) when available."""
    try:
        import pypdfium2 as pdfium  # type: ignore[import-not-found]

        doc = pdfium.PdfDocument(str(path))
        try:
            total = len(doc)
            cap = min(total, max_pages) if max_pages > 0 else total
            page_texts: List[str] = []
            for idx in range(cap):
                page = doc[idx]
                tp = page.get_textpage()
                try:
                    page_texts.append((tp.get_text_range() or "").strip())
                finally:
                    tp.close()
                    page.close()
            meta: Dict[str, Any] = {}
            try:
                raw_meta = doc.get_metadata_dict() or {}
                for src_k, dst_k in (("Title", "title"), ("Author", "author"), ("Subject", "subject"), ("Keywords", "keywords")):
                    if val := str(raw_meta.get(src_k) or "").strip():
                        meta[dst_k] = val
            except Exception:
                pass
            return meta, total, "\f".join(page_texts)
        finally:
            doc.close()
    except Exception:
        return None


def _parse_pdf_fallback(path: Path) -> Tuple[Dict[str, Any], int, bool, str]:
    raw = path.read_bytes()
    encrypted = bool(re.search(rb"/Encrypt\b", raw))
    pages = len(re.findall(rb"/Type\s*/Page\b", raw))
    if pages == 0 and (m_cnt := re.findall(rb"/Count\s+(\d+)", raw)):
        pages = max(int(x) for x in m_cnt)

    def _dec(b: bytes) -> str:
        if b.startswith(b"\xfe\xff"):
            return b[2:].decode("utf-16-be", errors="replace").strip()
        if b.startswith(b"\xff\xfe"):
            return b[2:].decode("utf-16-le", errors="replace").strip()
        return b.decode("utf-8", errors="replace").strip()

    meta: Dict[str, Any] = {}
    for key, label in ((b"Title", "title"), (b"Author", "author"), (b"Subject", "subject"), (b"Keywords", "keywords")):
        if (m := re.search(rb"/" + key + rb"\s*\(([^()\\]*(?:\\.[^()\\]*)*)\)", raw)) and (
            s := _dec(re.sub(rb"\\([()\\])", rb"\1", m.group(1)))
        ):
            meta[label] = s

    chunks: List[str] = []
    streams = re.findall(rb"stream\r?\n(.*?)\r?\nendstream", raw, flags=re.DOTALL)
    for st in (streams[:80] if streams else [raw]):
        buf = st
        if b"BT" not in buf:
            with contextlib.suppress(Exception):
                buf = zlib.decompress(st)
        if b"BT" in buf:
            chunks.extend(
                _dec(re.sub(rb"\\([()\\])", rb"\1", m.group(1)))
                for m in re.finditer(rb"\(([^()\\]*(?:\\.[^()\\]*)*)\)\s*Tj", buf)
            )
            for m in re.finditer(rb"\[(.*?)\]\s*TJ", buf, flags=re.DOTALL):
                parts = [re.sub(rb"\\([()\\])", rb"\1", p) for p in re.findall(rb"\(([^()\\]*(?:\\.[^()\\]*)*)\)", m.group(1))]
                if parts:
                    chunks.append("".join(_dec(p) for p in parts))
    return meta, max(pages, 1 if chunks else 0), encrypted, "\n".join(chunks)


_PDFINFO_KEYS = {
    "title": "title", "author": "author", "subject": "subject", "keywords": "keywords",
    "creator": "creator", "producer": "producer", "creationdate": "created",
}


def _parse_pdfinfo_stdout(stdout: str) -> Tuple[Dict[str, Any], int, bool]:
    meta: Dict[str, Any] = {}
    pages, encrypted = 0, False
    for line in stdout.splitlines():
        if ":" not in line:
            continue
        k, v = (x.strip() for x in line.split(":", 1))
        kl = k.lower()
        if not v:
            continue
        if kl in _PDFINFO_KEYS:
            meta[_PDFINFO_KEYS[kl]] = v
        elif kl == "pages" and v.isdigit():
            pages = int(v)
        elif kl == "encrypted" and v.lower().startswith("yes"):
            encrypted = True
    return meta, pages, encrypted


def _probe_poppler_pdf(path: Path, max_pages: int) -> Tuple[Dict[str, Any], int, bool, str, bool, List[str]]:
    meta: Dict[str, Any] = {}
    flags: List[str] = []
    pages, encrypted, text, used_poppler = 0, False, "", False
    resolved_path = str(Path(path).resolve())
    if shutil.which("pdfinfo"):
        with contextlib.suppress(Exception):
            proc = subprocess.run(["pdfinfo", resolved_path], capture_output=True, text=True, timeout=30)
            if proc.returncode == 0:
                used_poppler = True
                meta, pages, encrypted = _parse_pdfinfo_stdout(proc.stdout)
            elif any(tok in (proc.stderr or "").lower() for tok in ("incorrect password", "encrypted")):
                encrypted = True
                flags.append("co_mat_khau")
    if shutil.which("pdftotext") and "co_mat_khau" not in flags:
        with contextlib.suppress(Exception):
            cmd = ["pdftotext", "-enc", "UTF-8", "-q", *(["-l", str(max_pages)] if max_pages > 0 else []), resolved_path, "-"]
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
            if proc.returncode == 0:
                used_poppler, text = True, proc.stdout or ""
            elif any(tok in (proc.stderr or "").lower() for tok in ("password", "encrypted")):
                encrypted = True
                flags.append("co_mat_khau")
    return meta, pages, encrypted, text, used_poppler, flags


def _ocr_pdf_pages(path: Path, max_ocr_pages: int = 5) -> str:
    if not (shutil.which("pdftoppm") and shutil.which("tesseract")):
        return ""
    tmp_dir = Path(tempfile.mkdtemp(prefix="kas_pdf_ocr_"))
    try:
        subprocess.run(
            ["pdftoppm", "-png", "-r", "150", "-f", "1", "-l", str(max_ocr_pages), str(Path(path).resolve()), str((tmp_dir / "pg").resolve())],
            capture_output=True, timeout=90, check=False,
        )
        chunks: List[str] = []
        for img in sorted(tmp_dir.glob("pg*.png")):
            proc = subprocess.run(["tesseract", str(img.resolve()), "stdout", "-l", "vie+eng"], capture_output=True, text=True, timeout=45)
            if proc.returncode == 0 and proc.stdout:
                chunks.append(proc.stdout)
        return "\n".join(chunks)
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def _extract_pdf_outline(norm_text: str) -> List[str]:
    outline: List[str] = []
    for ln in norm_text.splitlines()[:120]:
        if 4 <= len(ln) <= 100 and (
            re.match(r"^(CHƯƠNG|PHẦN|MỤC|BÀI|CHAPTER|PART|SECTION|[IVXLC]+\.)\b", ln, re.I)
            or (ln.isupper() and len(ln.split()) >= 2)
        ) and ln not in outline and len(outline) < 25:
            outline.append(ln)
    return outline


def read_pdf_file(path: Path, max_pages: int = 40, enable_ocr: bool = False, ocr_pages: int = 5) -> Dict[str, Any]:
    """Read PDF via `pypdfium2`, poppler CLI, optional MIT adapters, pure-Python fallback, and optional OCR."""
    meta, pages, encrypted, text, used_native, flags = _probe_poppler_pdf(path, max_pages)

    if not text.strip() and "co_mat_khau" not in flags and (pdfium_res := _extract_with_pypdfium2(path, max_pages=max_pages)):
        p_meta, p_pages, p_text = pdfium_res
        for k, v in p_meta.items():
            meta.setdefault(k, v)
        pages = pages or p_pages
        text = p_text
        used_native = True

    if not (used_native and text.strip() and pages > 0):
        fb_meta, fb_pages, fb_enc, fb_text = _parse_pdf_fallback(path)
        for k, v in fb_meta.items():
            meta.setdefault(k, v)
        pages = pages or fb_pages
        encrypted = encrypted or fb_enc
        if not text.strip() and fb_text.strip():
            text = fb_text
    if encrypted and not text.strip() and "co_mat_khau" not in flags:
        flags.append("co_mat_khau")

    norm_text = _normalize_extracted_text(text)
    sampled = min(pages, max_pages) if (pages > 0 and max_pages > 0) else max(pages, 1)
    if pages > 0 and (len(norm_text) / max(1, sampled)) < 45 and "co_mat_khau" not in flags:
        flags.append("can_ocr")
        if enable_ocr and (ocr_text := _ocr_pdf_pages(path, max_ocr_pages=min(ocr_pages, max(1, pages))).strip()):
            norm_text = _normalize_extracted_text(ocr_text)
            flags.append("da_ocr")

    if "co_mat_khau" in flags:
        status = "co_mat_khau"
    elif pages == 0 and not norm_text and not used_native:
        status = "tep_hong"
        flags.append("tep_hong")
    elif "can_ocr" in flags and "da_ocr" not in flags:
        status = "can_ocr"
    else:
        status = "ok"

    meta["page_routing"] = _route_from_extracted_text(text, max(pages, 1 if norm_text else 0), max_pages=max_pages)
    return _res(
        status,
        metadata=meta,
        stats=compute_text_stats(norm_text, {"pages": pages, "encrypted": encrypted}),
        outline=_extract_pdf_outline(norm_text),
        text=norm_text,
        flags=flags,
    )


read_pdf = read_pdf_file


def _compute_text_quality_metrics(text: str) -> Tuple[int, float, float, int, int]:
    """Compute `(text_chars, garbled_ratio, printable_ratio, math_hits, table_lines)` in O(N) pure Python."""
    stripped = (text or "").strip()
    if not stripped:
        return 0, 0.0, 1.0, 0, 0
    total = len(stripped)
    cid_chars = sum(len(m.group(0)) for m in _CID_TOKEN_RE.finditer(stripped))
    bad_chars = 0
    printable_chars = 0
    for ch in stripped:
        code = ord(ch)
        is_ws = ch in "\n\r\t\f "
        is_pua = 0xE000 <= code <= 0xF8FF
        is_ctrl = (code < 32 and not is_ws) or code == 127
        if ch == "\ufffd" or is_ctrl or is_pua:
            bad_chars += 1
        if ch.isprintable() or is_ws:
            printable_chars += 1
    garbled = min(1.0, (bad_chars + cid_chars) / max(1, total))
    printable = printable_chars / max(1, total)
    math_hits = len(_MATH_SYMBOL_RE.findall(stripped))
    table_lines = sum(1 for ln in stripped.splitlines() if _TABLE_LINE_RE.search(ln))
    return total, garbled, printable, math_hits, table_lines


def _detect_htr_reason(info: Mapping[str, Any], text_chars: int, text_threshold: int) -> Optional[str]:
    if bool(info.get("is_handwritten") or info.get("htr_hint") or info.get("user_htr_flag")):
        return "explicit_htr_hint"
    reg = info.get("stroke_regularity")
    if reg is not None and float(reg) < 0.45:
        return "low_stroke_regularity"
    freehand = int(info.get("freehand_drawings") or info.get("stroke_count") or 0)
    if freehand >= 15 and text_chars < text_threshold:
        return "dense_freehand_drawings"
    return None


def _detect_vlm_reason(
    info: Mapping[str, Any],
    *,
    text_chars: int,
    image_count: int,
    math_hits: int,
    table_lines: int,
    has_math_hints: bool,
    text_threshold: int,
) -> Optional[str]:
    columns = int(info.get("column_count") or info.get("columns") or 1)
    tables = int(info.get("table_count") or info.get("tables") or 0)
    formula_count = int(info.get("formula_count") or 0)
    math_density = float(info.get("math_density") or 0.0)
    fig_ratio = float(info.get("figure_area_ratio") or 0.0)

    if columns >= 2:
        return "multi_column_layout"
    if tables >= 1 or bool(info.get("has_tables")) or table_lines >= 3:
        return "dense_tables"
    if formula_count >= 3 or math_density >= 0.08 or math_hits >= 5 or (has_math_hints and image_count >= 1):
        return "heavy_mathematical_equations"
    if (image_count >= 2 and 0 < text_chars < text_threshold * 3) or (fig_ratio >= 0.35 and text_chars > 0):
        return "mixed_figures_and_sparse_text"
    return None


def classify_pdf_page(
    page_info: Mapping[str, Any],
    *,
    text_threshold: int = 80,
    garbled_threshold: float = 0.20,
    printable_threshold: float = 0.80,
) -> Dict[str, Any]:
    """Deterministically classify a single PDF page into `text`, `ocr`, `vlm`, or `htr`."""
    page_number = int(page_info.get("page_number") or page_info.get("page") or 1)
    raw_text = str(page_info.get("text") or "")
    calc_chars, calc_garbled, calc_printable, math_hits, table_lines = _compute_text_quality_metrics(raw_text)

    text_chars = int(page_info["text_chars"]) if page_info.get("text_chars") is not None else (
        int(page_info["text_len"]) if page_info.get("text_len") is not None else calc_chars
    )
    garbled_ratio = float(page_info["garbled_ratio"]) if page_info.get("garbled_ratio") is not None else calc_garbled
    printable_ratio = float(page_info["printable_ratio"]) if page_info.get("printable_ratio") is not None else calc_printable
    image_count = int(page_info.get("image_count") or 0)
    has_math_hints = bool(
        page_info.get("has_math_hints")
        if page_info.get("has_math_hints") is not None
        else (math_hits >= 2 or int(page_info.get("formula_count") or 0) >= 1 or float(page_info.get("math_density") or 0.0) >= 0.05)
    )

    if htr_reason := _detect_htr_reason(page_info, text_chars, text_threshold):
        route, reason = "htr", htr_reason
    elif vlm_reason := _detect_vlm_reason(
        page_info,
        text_chars=text_chars,
        image_count=image_count,
        math_hits=math_hits,
        table_lines=table_lines,
        has_math_hints=has_math_hints,
        text_threshold=text_threshold,
    ):
        route, reason = "vlm", vlm_reason
    elif text_chars >= text_threshold and garbled_ratio < garbled_threshold and printable_ratio >= printable_threshold:
        route, reason = "text", "clean_native_text_layer"
    elif garbled_ratio >= garbled_threshold or printable_ratio < printable_threshold:
        route, reason = "ocr", "garbled_or_unprintable_text_layer"
    else:
        route, reason = "ocr", "scanned_or_low_text_page"

    return {
        "page_number": page_number,
        "route": route,
        "reason": reason,
        "recommended_backend": _ROUTE_BACKEND_MAP[route],
        "text_chars": text_chars,
        "image_count": image_count,
        "garbled_ratio": round(garbled_ratio, 4),
        "printable_ratio": round(printable_ratio, 4),
        "has_math_hints": has_math_hints,
    }


def _decode_pdf_stream_text(buf: bytes) -> str:
    def _dec(b: bytes) -> str:
        if b.startswith(b"\xfe\xff"):
            return b[2:].decode("utf-16-be", errors="replace").strip()
        if b.startswith(b"\xff\xfe"):
            return b[2:].decode("utf-16-le", errors="replace").strip()
        return b.decode("utf-8", errors="replace").strip()

    chunks: List[str] = []
    if b"BT" in buf:
        chunks.extend(
            _dec(re.sub(rb"\\([()\\])", rb"\1", m.group(1)))
            for m in re.finditer(rb"\(([^()\\]*(?:\\.[^()\\]*)*)\)\s*Tj", buf)
        )
        for m in re.finditer(rb"\[(.*?)\]\s*TJ", buf, flags=re.DOTALL):
            parts = [re.sub(rb"\\([()\\])", rb"\1", p) for p in re.findall(rb"\(([^()\\]*(?:\\.[^()\\]*)*)\)", m.group(1))]
            if parts:
                chunks.append("".join(_dec(p) for p in parts))
    return "\n".join(chunks)


def _inspect_pdf_pages_pure_python(path: Path, max_pages: int) -> List[Dict[str, Any]]:
    raw = path.read_bytes()
    obj_streams: Dict[int, bytes] = {}
    for m in re.finditer(rb"(\d+)\s+0\s+obj\b(.*?)endobj", raw, flags=re.DOTALL):
        obj_num = int(m.group(1))
        body = m.group(2)
        sm = re.search(rb"stream\r?\n(.*?)\r?\nendstream", body, flags=re.DOTALL)
        if sm:
            buf = sm.group(1)
            if b"BT" not in buf and b"Do" not in buf:
                with contextlib.suppress(Exception):
                    buf = zlib.decompress(buf)
            obj_streams[obj_num] = buf

    page_objs = [
        m.group(2)
        for m in re.finditer(rb"(\d+)\s+0\s+obj\b(.*?)endobj", raw, flags=re.DOTALL)
        if re.search(rb"/Type\s*/Page\b", m.group(2)) and not re.search(rb"/Type\s*/Pages\b", m.group(2))
    ]
    if not page_objs:
        _, fb_pages, _, fb_text = _parse_pdf_fallback(path)
        count = max(1, min(fb_pages or 1, max_pages if max_pages > 0 else max(fb_pages, 1)))
        parts = fb_text.split("\f") if "\f" in fb_text else [fb_text]
        return [{"page_number": i + 1, "text": parts[i] if i < len(parts) else "", "image_count": 0} for i in range(count)]

    cap = min(len(page_objs), max_pages) if max_pages > 0 else len(page_objs)
    metrics: List[Dict[str, Any]] = []
    for idx, pbody in enumerate(page_objs[:cap], start=1):
        refs = [int(r) for r in re.findall(rb"/Contents\s+(\d+)\s+0\s+R", pbody)]
        if not refs and (arr_m := re.search(rb"/Contents\s*\[([^\]]+)\]", pbody)):
            refs = [int(r) for r in re.findall(rb"(\d+)\s+0\s+R", arr_m.group(1))]
        stream_buf = b"\n".join(obj_streams.get(r, b"") for r in refs)
        img_draws = len(re.findall(rb"/Im\w*\s+Do\b", stream_buf))
        if img_draws == 0:
            img_draws = len(re.findall(rb"/XObject\b", pbody))
        metrics.append({"page_number": idx, "text": _decode_pdf_stream_text(stream_buf), "image_count": img_draws})
    return metrics


def _extract_page_metrics_from_pdf(path: Path, max_pages: int) -> List[Dict[str, Any]]:
    try:
        import pypdfium2 as pdfium  # type: ignore[import-not-found]

        doc = pdfium.PdfDocument(str(path))
        try:
            cap = min(len(doc), max_pages) if max_pages > 0 else len(doc)
            out: List[Dict[str, Any]] = []
            for idx in range(cap):
                pg = doc[idx]
                tp = pg.get_textpage()
                try:
                    txt = (tp.get_text_range() or "").strip()
                finally:
                    tp.close()
                img_cnt = 0
                with contextlib.suppress(Exception):
                    img_cnt = sum(1 for obj in pg.get_objects() if getattr(obj, "type", 0) == 3)
                pg.close()
                out.append({"page_number": idx + 1, "text": txt, "image_count": img_cnt})
            return out
        finally:
            doc.close()
    except Exception:
        pass
    return _inspect_pdf_pages_pure_python(path, max_pages=max_pages)


def _aggregate_routing_manifest(manifest: List[Dict[str, Any]], source_path: str = "") -> Dict[str, Any]:
    counts: Dict[str, int] = {"text": 0, "ocr": 0, "vlm": 0, "htr": 0}
    for entry in manifest:
        route = str(entry.get("route") or "ocr")
        counts[route] = counts.get(route, 0) + 1
    total = len(manifest)
    skipped_ratio = round(counts["text"] / total, 4) if total > 0 else 0.0
    return {
        "source_path": source_path,
        "total_pages": total,
        "pages": manifest,
        "page_counts_by_route": counts,
        "ocr_skipped_ratio": skipped_ratio,
        "estimated_token_savings_pct": round(skipped_ratio * 100.0, 2),
    }


def _route_from_extracted_text(raw_text: str, page_count: int, *, max_pages: int = 40) -> Dict[str, Any]:
    parts = raw_text.split("\f") if "\f" in raw_text else ([raw_text] if raw_text else [])
    if parts and parts[-1] == "" and len(parts) > max(page_count, 1):
        parts = parts[:-1]
    total = max(page_count, len(parts))
    cap = min(total, max_pages) if max_pages > 0 else total
    manifest = [
        classify_pdf_page({"page_number": idx + 1, "text": parts[idx] if idx < len(parts) else ""})
        for idx in range(cap)
    ]
    return _aggregate_routing_manifest(manifest)


def route_pdf_pages(
    pdf_path: Optional[Union[Path, str]] = None,
    *,
    pages_info: Optional[Sequence[Mapping[str, Any]]] = None,
    max_pages: int = 40,
    text_threshold: int = 80,
    garbled_threshold: float = 0.20,
    printable_threshold: float = 0.80,
    htr_pages: Optional[Sequence[int]] = None,
    force_htr: bool = False,
) -> Dict[str, Any]:
    """Classify every page of a PDF (or page metrics fixture) and return per-page manifest + token savings stats."""
    if pages_info is not None:
        raw_pages = [dict(p) for p in pages_info]
        source_str = str(pdf_path) if pdf_path is not None else ""
    elif pdf_path is not None:
        src = Path(pdf_path)
        raw_pages = _extract_page_metrics_from_pdf(src, max_pages=max_pages)
        source_str = str(src)
    else:
        raise ValueError("Provide either `pdf_path` or `pages_info` to `route_pdf_pages()`.")

    htr_set = {int(p) for p in (htr_pages or ())}
    manifest: List[Dict[str, Any]] = []
    for idx, pinfo in enumerate(raw_pages, start=1):
        pnum = int(pinfo.get("page_number") or pinfo.get("page") or idx)
        enriched = {**pinfo, "page_number": pnum}
        if force_htr or pnum in htr_set:
            enriched["user_htr_flag"] = True
        manifest.append(
            classify_pdf_page(
                enriched,
                text_threshold=text_threshold,
                garbled_threshold=garbled_threshold,
                printable_threshold=printable_threshold,
            )
        )
    return _aggregate_routing_manifest(manifest, source_path=source_str)


def extract_pdf_page(path: Path, *, page: int = 1, max_pages: int = 30) -> Dict[str, Any]:
    """Extract a single PDF page (uses permissive `pypdfium2` if installed, else `read_pdf_file`)."""
    try:
        import pypdfium2 as pdfium  # type: ignore[import-not-found]

        doc = pdfium.PdfDocument(str(path))
        try:
            total = max(1, len(doc))
            cur = max(1, min(total, int(page)))
            pg = doc[cur - 1]
            tp = pg.get_textpage()
            try:
                page_text = (tp.get_text_range() or "").strip()
            finally:
                tp.close()
                pg.close()
            meta = {"pages": len(doc)}
            return {"page": cur, "page_count": total, "page_title": f"Trang {cur}/{total}", "text": page_text, "outline": [], "metadata": meta}
        finally:
            doc.close()
    except Exception:
        pass

    rec = read_pdf_file(path, max_pages=max_pages, enable_ocr=False)
    raw = str(rec.get("text") or "")
    pages = [p.strip() for p in raw.split("\f")] if "\f" in raw else [raw.strip()]
    meta = dict(rec.get("metadata") or {})
    total = max(int(meta.get("pages") or len(pages) or 1), len(pages))
    cur = max(1, min(total, int(page)))
    fb_outline = [
        {"level": int(o.get("level") or 1), "title": str(o.get("title") or ""), "page": int(o.get("page") or 1)}
        if isinstance(o, dict) else {"level": 1, "title": str(o), "page": 1}
        for o in (rec.get("outline") or [])[:60]
    ]
    return {"page": cur, "page_count": total, "page_title": f"Trang {cur}/{total}", "text": pages[cur - 1] if cur <= len(pages) else "", "outline": fb_outline, "metadata": meta}

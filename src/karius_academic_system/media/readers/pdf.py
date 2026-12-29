"""PDF Reader (`pypdfium2` Apache-2.0/BSD primary, optional MIT Docling/MarkItDown adapters, CLI & pure-Python fallback) — L2."""

from __future__ import annotations

import contextlib
import re
import shutil
import subprocess
import tempfile
import zlib
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from karius_academic_system.media.readers.text import (
    _normalize_extracted_text,
    _res,
    compute_text_stats,
)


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


def _probe_poppler_pdf(path: Path, max_pages: int) -> Tuple[Dict[str, Any], int, bool, str, bool, List[str]]:
    meta: Dict[str, Any] = {}
    flags: List[str] = []
    pages, encrypted, text, used_poppler = 0, False, "", False
    keys = {"title": "title", "author": "author", "subject": "subject", "keywords": "keywords", "creator": "creator", "producer": "producer", "creationdate": "created"}
    if shutil.which("pdfinfo"):
        try:
            proc = subprocess.run(["pdfinfo", str(path)], capture_output=True, text=True, timeout=30)
            if proc.returncode == 0:
                used_poppler = True
                for line in proc.stdout.splitlines():
                    if ":" not in line:
                        continue
                    k, v = (x.strip() for x in line.split(":", 1))
                    kl = k.lower()
                    if not v:
                        continue
                    if kl in keys:
                        meta[keys[kl]] = v
                    elif kl == "pages" and v.isdigit():
                        pages = int(v)
                    elif kl == "encrypted" and v.lower().startswith("yes"):
                        encrypted = True
            elif any(tok in (proc.stderr or "").lower() for tok in ("incorrect password", "encrypted")):
                encrypted = True
                flags.append("co_mat_khau")
        except Exception:
            pass
    if shutil.which("pdftotext") and "co_mat_khau" not in flags:
        try:
            cmd = ["pdftotext", "-enc", "UTF-8", "-q", *(["-l", str(max_pages)] if max_pages > 0 else []), str(path), "-"]
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
            if proc.returncode == 0:
                used_poppler, text = True, proc.stdout or ""
            elif any(tok in (proc.stderr or "").lower() for tok in ("password", "encrypted")):
                encrypted = True
                flags.append("co_mat_khau")
        except Exception:
            pass
    return meta, pages, encrypted, text, used_poppler, flags


def _ocr_pdf_pages(path: Path, max_ocr_pages: int = 5) -> str:
    if not (shutil.which("pdftoppm") and shutil.which("tesseract")):
        return ""
    tmp_dir = Path(tempfile.mkdtemp(prefix="kas_pdf_ocr_"))
    try:
        subprocess.run(["pdftoppm", "-png", "-r", "150", "-f", "1", "-l", str(max_ocr_pages), str(path), str(tmp_dir / "pg")], capture_output=True, timeout=90, check=False)
        chunks: List[str] = []
        for img in sorted(tmp_dir.glob("pg*.png")):
            proc = subprocess.run(["tesseract", str(img), "stdout", "-l", "vie+eng"], capture_output=True, text=True, timeout=45)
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
    return _res(
        status,
        metadata=meta,
        stats=compute_text_stats(norm_text, {"pages": pages, "encrypted": encrypted}),
        outline=_extract_pdf_outline(norm_text),
        text=norm_text,
        flags=flags,
    )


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

"""Kiểm định độc lập mức đầy đủ nội dung: PDF nguồn ↔ `.docx` (từng trang, chú thích, bảng, ảnh)."""

from __future__ import annotations

import collections
import re
import unicodedata
import zipfile
from pathlib import Path
from typing import Any, Dict, List

from lxml import etree

_W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_NS = {"w": _W}
_WORD_RE = re.compile(r"\w+", re.UNICODE)
HEADER_Y = 68.0  # bỏ đầu trang chạy (running header) và số trang


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFC", s).lower().replace("⁄", "/").replace("\u00ad", "")
    return re.sub(r"_{3,}|\.{4,}", " ", s)


def _words(s: str) -> List[str]:
    s = _norm(s)
    s = re.sub(r"([^\W\d_])(\d+[a-z]?)\b", r"\1 \2", s)  # số chú thích dính chữ: "nhỏ103"
    return _WORD_RE.findall(s)


def _xml_text(data: bytes) -> str:
    root = etree.fromstring(data)
    return " ".join("".join(p.itertext()) for p in root.iter(f"{{{_W}}}p"))


def audit_docx_vs_pdf(pdf_path: Path, docx_path: Path, page_from: int = 1, page_to: int | None = None,
                      min_4gram: float = 0.85) -> Dict[str, Any]:
    """Trả về báo cáo: recall từ vựng, trang nghi vấn (4-gram), chú thích mồ côi, bảng, ảnh."""
    import pymupdf

    with zipfile.ZipFile(docx_path) as z:
        doc_xml = z.read("word/document.xml")
        fn_xml = z.read("word/footnotes.xml") if "word/footnotes.xml" in z.namelist() else b""
        media = [(n, z.getinfo(n).file_size) for n in z.namelist() if n.startswith("word/media/")]
    droot = etree.fromstring(doc_xml)
    refs = {e.get(f"{{{_W}}}id") for e in droot.iter(f"{{{_W}}}footnoteReference")}
    fids: set = set()
    if fn_xml:
        froot = etree.fromstring(fn_xml)
        fids = {f.get(f"{{{_W}}}id") for f in froot.iter(f"{{{_W}}}footnote")
                if f.get(f"{{{_W}}}type") not in ("separator", "continuationSeparator")}
    mw = _words(_xml_text(doc_xml) + " " + (_xml_text(fn_xml) if fn_xml else ""))
    mset = collections.Counter(mw)
    grams = {tuple(mw[i:i + 4]) for i in range(len(mw) - 3)}

    pdf = pymupdf.open(str(pdf_path))
    last = page_to or pdf.page_count
    pdf_counter: collections.Counter = collections.Counter()
    zero_text: List[int] = []
    low: List[Dict[str, Any]] = []
    total = 0
    for pno in range(page_from, last + 1):
        page = pdf[pno - 1]
        text = "\n".join(b[4] for b in page.get_text("blocks") if b[1] >= HEADER_Y)
        ws = _words(text)
        if not ws:
            zero_text.append(pno)
            continue
        total += len(ws)
        pdf_counter.update(ws)
        if len(ws) >= 8:
            hit = sum(1 for i in range(len(ws) - 3) if tuple(ws[i:i + 4]) in grams) / (len(ws) - 3)
        else:
            hit = sum(1 for w in ws if w in mset) / len(ws)
        if hit < min_4gram:
            low.append({"page": pno, "words": len(ws), "recall": round(hit, 3), "head": " ".join(ws[:10])})
    deficit = sum(max(0, c - mset.get(w, 0)) for w, c in pdf_counter.items())
    return {
        "pdf_pages_checked": last - page_from + 1,
        "zero_text_pages": zero_text,
        "pdf_words": total,
        "docx_words": len(mw),
        "multiset_deficit": deficit,
        "multiset_deficit_pct": round(100 * deficit / max(1, total), 3),
        "low_recall_pages": low,
        "footnotes": len(fids),
        "footnote_refs": len(refs),
        "orphan_footnotes": sorted(fids - refs),
        "dangling_refs": sorted(refs - fids),
        "tables": len(list(droot.iter(f"{{{_W}}}tbl"))),
        "media_files": len(media),
        "empty_media": [n for n, sz in media if sz == 0],
    }

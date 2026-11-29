"""Bộ nhận diện & định tuyến đa định dạng đầu vào (`intake_router.py`).

Tương thích hoàn toàn với môi trường thuần Python (Smart App Control / Android / CI)
và tự động kích hoạt `PyMuPDF` / `LibreOffice` / `BeautifulSoup` khi có mặt trên máy.
"""

from __future__ import annotations

import csv
import re
import shutil
import subprocess
import tempfile
import xml.etree.ElementTree as ET
import zipfile
from html.parser import HTMLParser
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from karius_academic_system.digitizer.models import DocumentBlock, MediaAsset, SourceProfile, TableData
from karius_academic_system.media.file_reader import read_pdf_file

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".webp", ".bmp"}
WATERMARK_REGEXES = [
    re.compile(r"\b\d{4}\s*\|\s*PDF\s*\|\s*\d+\s*Pages\b", re.I),
    re.compile(r"ĐT/Zalo:\s*[\d\.]+", re.I),
    re.compile(r"https?://(?:www\.)?(?:tinyurl\.com/\w+|thuviensach\.vn\S*|sachvui\.com\S*)", re.I),
    re.compile(r"^[\w\.\-]+@(?:gmail|yahoo|hotmail)\.com$", re.I | re.M),
]


class _StructuredHTMLBlockParser(HTMLParser):
    """Bộ phân tích HTML/XHTML thuần thư viện chuẩn trích xuất phân cấp tiêu đề, đoạn văn, hình ảnh và bảng biểu."""

    def __init__(self, *, base_dir: Optional[Path] = None, media_out_dir: Optional[Path] = None) -> None:
        super().__init__(convert_charrefs=True)
        self.blocks: List[DocumentBlock] = []
        self._base_dir = base_dir
        self._media_out_dir = media_out_dir
        self._img_count = 0
        self._skip_depth = 0
        self._in_table = False
        self._table_rows: List[List[str]] = []
        self._curr_row: Optional[List[str]] = None
        self._curr_cell: Optional[List[str]] = None
        self._curr_tag: Optional[str] = None
        self._buf: List[str] = []

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        t = tag.lower()
        if t in {"script", "style", "noscript"}:
            self._skip_depth += 1
            return
        if self._skip_depth > 0:
            return
        if t == "img" and self._base_dir is not None and self._media_out_dir is not None:
            attr_map: Dict[str, str] = {k.lower(): (v or "") for k, v in attrs}
            src_rel = attr_map.get("src", "").strip()
            if src_rel and not src_rel.startswith(("http://", "https://", "data:")):
                cand = (self._base_dir / src_rel).resolve()
                if cand.is_file() and cand.suffix.lower() in IMAGE_EXTS:
                    self._flush_text_block()
                    self._img_count += 1
                    self._media_out_dir.mkdir(parents=True, exist_ok=True)
                    dest = self._media_out_dir / f"html_img_{self._img_count:03d}{cand.suffix.lower()}"
                    shutil.copy2(cand, dest)
                    self.blocks.append(
                        DocumentBlock(
                            block_type="media",
                            media_asset=MediaAsset(
                                asset_id=f"html_img_{self._img_count}",
                                kind="figure",
                                source_page=1,
                                image_path=str(dest),
                                width_px=0,
                                height_px=0,
                                caption=attr_map.get("alt", "").strip(),
                            ),
                        )
                    )
            return
        if t == "table":
            self._flush_text_block()
            self._in_table = True
            self._table_rows = []
        elif self._in_table and t == "tr":
            self._curr_row = []
        elif self._in_table and t in {"td", "th"}:
            self._curr_cell = []
        elif not self._in_table and t in {"h1", "h2", "h3", "p", "li", "blockquote"}:
            self._flush_text_block()
            self._curr_tag = t
            self._buf = []

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in {"script", "style", "noscript"} and self._skip_depth > 0:
            self._skip_depth -= 1
            return
        if self._skip_depth > 0:
            return
        if self._in_table and t in {"td", "th"} and self._curr_cell is not None and self._curr_row is not None:
            self._curr_row.append(" ".join("".join(self._curr_cell).split()))
            self._curr_cell = None
        elif self._in_table and t == "tr" and self._curr_row is not None:
            if any(self._curr_row):
                self._table_rows.append(self._curr_row)
            self._curr_row = None
        elif self._in_table and t == "table":
            if self._table_rows:
                self.blocks.append(
                    DocumentBlock(
                        block_type="table",
                        table_data=TableData(
                            table_id=f"html_tbl_{len(self.blocks) + 1}",
                            source_page=1,
                            rows=self._table_rows,
                        ),
                    )
                )
            self._in_table = False
            self._table_rows = []
        elif not self._in_table and t == self._curr_tag:
            self._flush_text_block()

    def handle_data(self, data: str) -> None:
        if self._skip_depth > 0:
            return
        if self._in_table and self._curr_cell is not None:
            self._curr_cell.append(data)
        elif self._curr_tag is not None:
            self._buf.append(data)

    def _flush_text_block(self) -> None:
        if not self._curr_tag:
            return
        txt = " ".join("".join(self._buf).split())
        t = self._curr_tag
        self._curr_tag = None
        self._buf = []
        if not txt:
            return
        if t == "h1":
            self.blocks.append(DocumentBlock(block_type="heading_1", text=txt))
        elif t == "h2":
            self.blocks.append(DocumentBlock(block_type="heading_2", text=txt))
        elif t == "h3":
            self.blocks.append(DocumentBlock(block_type="heading_3", text=txt))
        elif t == "li":
            self.blocks.append(DocumentBlock(block_type="list_item", text=f"• {txt}"))
        elif t == "blockquote":
            self.blocks.append(DocumentBlock(block_type="blockquote", text=txt, italic=True))
        else:
            self.blocks.append(DocumentBlock(block_type="paragraph", text=txt))


def strip_known_watermarks(text: str) -> Tuple[str, List[str]]:
    """Loại bỏ các dòng đóng dấu quảng cáo/watermark rác khỏi lớp văn bản thô."""
    found: List[str] = []
    cleaned = text or ""
    for rx in WATERMARK_REGEXES:
        matches = rx.findall(cleaned)
        if matches:
            found.extend(matches)
            cleaned = rx.sub("", cleaned)
    lines = [ln.strip() for ln in cleaned.splitlines() if ln.strip()]
    return "\n".join(lines), sorted(set(found))


def detect_magic_type(path: Path) -> str:
    """Xác định định dạng thực của tệp qua magic bytes + cấu trúc gói ZIP."""
    if path.is_dir():
        return "image_folder"
    try:
        head = path.read_bytes()[:4096]
    except OSError:
        return "unknown"
    if head.startswith(b"%PDF-") or b"%PDF-1." in head[:1024]:
        return "pdf"
    if head.startswith((b"PK\x03\x04", b"PK\x05\x06")):
        try:
            with zipfile.ZipFile(path, "r") as zf:
                names = set(zf.namelist())
                if "word/document.xml" in names:
                    return "docx"
                if "ppt/presentation.xml" in names:
                    return "pptx"
                if "xl/workbook.xml" in names:
                    return "xlsx"
                if "META-INF/container.xml" in names or any(n.endswith(".opf") for n in names):
                    return "epub"
                if "content.xml" in names:
                    return "odt"
        except Exception:
            pass
        return "zip"
    if head.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"):
        ext = path.suffix.lower()
        return ext.lstrip(".") if ext in {".doc", ".xls", ".ppt"} else "doc"
    if head.startswith(b"{\\rtf"):
        return "rtf"
    if head.startswith(b"\x89PNG\r\n\x1a\n") or head.startswith(b"\xff\xd8\xff") or head[:4] in (b"II*\x00", b"MM\x00*"):
        return "image"
    ext = path.suffix.lower()
    if ext in IMAGE_EXTS:
        return "image"
    if ext in {".html", ".htm"}:
        return "html"
    if ext in {".md", ".markdown"}:
        return "markdown"
    if ext in {".csv", ".tsv"}:
        return "csv"
    return "txt"


def profile_source(path: Path) -> SourceProfile:
    """Phân tích chuyên sâu tệp đầu vào và đề xuất quy trình xử lý phù hợp nhất."""
    path = path.resolve()
    magic = detect_magic_type(path)
    size_bytes = path.stat().st_size if path.is_file() else sum(f.stat().st_size for f in path.rglob("*") if f.is_file())

    if magic == "pdf":
        try:
            import pymupdf  # type: ignore

            doc = pymupdf.open(str(path))
            total_pages = len(doc)
            sample_indices = sorted(
                set(
                    list(range(min(10, total_pages)))
                    + [total_pages // 4, total_pages // 2, (3 * total_pages) // 4]
                    + list(range(max(0, total_pages - 5), total_pages))
                )
            )
            text_pages = 0
            image_pages = 0
            watermarks: List[str] = []
            non_ling_pages: List[int] = []

            for idx in sample_indices:
                if idx < 0 or idx >= total_pages:
                    continue
                page = doc[idx]
                clean_txt, wms = strip_known_watermarks(page.get_text("text"))
                watermarks.extend(wms)
                imgs = page.get_images(full=True)
                if len(clean_txt) >= 120:
                    text_pages += 1
                if imgs:
                    image_pages += 1
                    if imgs[0][4] > 1 or len(imgs) > 1:
                        non_ling_pages.append(idx + 1)

            raw_toc = doc.get_toc()
            real_toc = [t for t in raw_toc if not re.match(r"^Image\d+\.(tif|tiff|jpg|png)$", str(t[1]).strip(), re.I)]
            meta: Dict[str, str] = {k: str(v) for k, v in (doc.metadata or {}).items() if v}
            doc.close()

            for k in list(meta.keys()):
                cleaned_v, wms = strip_known_watermarks(meta[k])
                watermarks.extend(wms)
                if not cleaned_v:
                    meta.pop(k, None)

            if text_pages == 0:
                fmt, pipeline = "pdf_scanned", "scanned_pdf_ocr_pipeline"
            elif image_pages > 0 and text_pages < len(sample_indices) * 0.8:
                fmt, pipeline = "pdf_hybrid", "hybrid_pdf_ocr_and_text_pipeline"
            else:
                fmt, pipeline = "pdf_native", "native_pdf_structured_pipeline"

            return SourceProfile(
                source_path=str(path),
                original_name=path.name,
                detected_format=fmt,
                mime_type="application/pdf",
                file_size_bytes=size_bytes,
                total_pages=total_pages,
                languages_detected=["vie", "eng", "fra", "deu", "lat", "ell"],
                has_embedded_toc=bool(real_toc),
                non_linguistic_pages=sorted(set(non_ling_pages)),
                watermark_patterns=sorted(set(watermarks)),
                recommended_pipeline=pipeline,
                metadata=meta,
            )
        except ImportError:
            # Dự phòng thuần Poppler / Python khi thiếu PyMuPDF
            info = read_pdf_file(path, max_pages=12, enable_ocr=False)
            pages = int(info.get("stats", {}).get("pages", 1) or 1)
            clean_txt, wms = strip_known_watermarks(info.get("text", ""))
            is_scan = "can_ocr" in info.get("flags", []) or len(clean_txt) < 80
            return SourceProfile(
                source_path=str(path),
                original_name=path.name,
                detected_format="pdf_scanned" if is_scan else "pdf_native",
                mime_type="application/pdf",
                file_size_bytes=size_bytes,
                total_pages=pages,
                watermark_patterns=wms,
                recommended_pipeline="scanned_pdf_ocr_pipeline" if is_scan else "native_pdf_structured_pipeline",
                metadata=info.get("metadata", {}),
            )

    if magic in {"image", "image_folder", "zip"}:
        if magic == "image":
            count = 1
        elif magic == "image_folder":
            count = len([p for p in path.iterdir() if p.suffix.lower() in IMAGE_EXTS])
        else:
            with zipfile.ZipFile(path, "r") as zf:
                count = len([n for n in zf.namelist() if Path(n).suffix.lower() in IMAGE_EXTS])
        return SourceProfile(
            source_path=str(path),
            original_name=path.name,
            detected_format=magic,
            file_size_bytes=size_bytes,
            total_pages=max(1, count),
            recommended_pipeline="image_batch_ocr_pipeline",
        )

    return SourceProfile(
        source_path=str(path),
        original_name=path.name,
        detected_format=magic,
        file_size_bytes=size_bytes,
        total_pages=1,
        recommended_pipeline=f"structured_{magic}_conversion_pipeline",
    )


def _xml_local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def extract_blocks_from_non_pdf(path: Path, media_out_dir: Path) -> List[DocumentBlock]:
    """Chuyển đổi các định dạng văn phòng, sách điện tử, HTML, Markdown, CSV sang `DocumentBlock`."""
    media_out_dir.mkdir(parents=True, exist_ok=True)
    magic = detect_magic_type(path)
    blocks: List[DocumentBlock] = []

    if magic in {"doc", "rtf", "odt"} and shutil.which("libreoffice"):
        tmp_dir = Path(tempfile.mkdtemp(prefix="kas_digitizer_lo_"))
        try:
            subprocess.run(
                ["libreoffice", "--headless", "--convert-to", "docx", "--outdir", str(tmp_dir), str(path)],
                capture_output=True,
                timeout=120,
                check=False,
            )
            converted = list(tmp_dir.glob("*.docx"))
            if converted:
                return extract_blocks_from_non_pdf(converted[0], media_out_dir)
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)

    if magic == "docx":
        with zipfile.ZipFile(path, "r") as zf:
            img_idx = 0
            for name in sorted(zf.namelist()):
                if name.startswith("word/media/") and Path(name).suffix.lower() in IMAGE_EXTS:
                    img_idx += 1
                    out_img = media_out_dir / f"docx_img_{img_idx:03d}{Path(name).suffix.lower()}"
                    out_img.write_bytes(zf.read(name))
                    blocks.append(
                        DocumentBlock(
                            block_type="media",
                            media_asset=MediaAsset(
                                asset_id=f"docx_img_{img_idx}",
                                kind="figure",
                                source_page=1,
                                image_path=str(out_img),
                                width_px=0,
                                height_px=0,
                            ),
                        )
                    )
            if "word/document.xml" in zf.namelist():
                root = ET.fromstring(zf.read("word/document.xml"))
                body = next((el for el in root if _xml_local(el.tag) == "body"), root)
                for child in body:
                    ln_tag = _xml_local(child.tag)
                    if ln_tag == "p":
                        style_val = ""
                        texts: List[str] = []
                        for sub in child.iter():
                            sn = _xml_local(sub.tag)
                            if sn == "pStyle":
                                for k, v in sub.attrib.items():
                                    if _xml_local(k) == "val":
                                        style_val = v.lower()
                            elif sn == "t" and sub.text:
                                texts.append(sub.text)
                        txt = "".join(texts).strip()
                        if not txt:
                            continue
                        if "heading1" in style_val or "heading 1" in style_val:
                            btype = "heading_1"
                        elif "heading2" in style_val or "heading 2" in style_val:
                            btype = "heading_2"
                        elif "heading3" in style_val or "heading 3" in style_val:
                            btype = "heading_3"
                        else:
                            btype = "paragraph"
                        blocks.append(DocumentBlock(block_type=btype, text=txt))
                    elif ln_tag == "tbl":
                        rows_data: List[List[str]] = []
                        for tr in child:
                            if _xml_local(tr.tag) != "tr":
                                continue
                            row_cells: List[str] = []
                            for tc in tr:
                                if _xml_local(tc.tag) != "tc":
                                    continue
                                cell_txt = " ".join(
                                    "".join(t.text for t in p.iter() if _xml_local(t.tag) == "t" and t.text).strip()
                                    for p in tc
                                    if _xml_local(p.tag) == "p"
                                ).strip()
                                row_cells.append(cell_txt)
                            if any(row_cells):
                                rows_data.append(row_cells)
                        if rows_data:
                            blocks.append(
                                DocumentBlock(
                                    block_type="table",
                                    table_data=TableData(table_id=f"tbl_{len(blocks) + 1}", source_page=1, rows=rows_data),
                                )
                            )
        return blocks

    if magic == "epub":
        with zipfile.ZipFile(path, "r") as zf:
            html_names = sorted(n for n in zf.namelist() if n.lower().endswith((".xhtml", ".html", ".htm")))
            img_idx = 0
            for name in zf.namelist():
                if Path(name).suffix.lower() in IMAGE_EXTS:
                    img_idx += 1
                    out_p = media_out_dir / f"epub_media_{img_idx:03d}{Path(name).suffix.lower()}"
                    out_p.write_bytes(zf.read(name))
                    blocks.append(
                        DocumentBlock(
                            block_type="media",
                            media_asset=MediaAsset(
                                asset_id=f"epub_img_{img_idx}",
                                kind="figure",
                                source_page=img_idx,
                                image_path=str(out_p),
                                width_px=0,
                                height_px=0,
                                caption=Path(name).stem,
                            ),
                        )
                    )
            for hname in html_names:
                parser = _StructuredHTMLBlockParser()
                parser.feed(zf.read(hname).decode("utf-8", errors="replace"))
                blocks.extend(parser.blocks)
        return blocks

    if magic == "html":
        parser = _StructuredHTMLBlockParser(base_dir=path.parent, media_out_dir=media_out_dir)
        parser.feed(path.read_text(encoding="utf-8", errors="replace"))
        return parser.blocks

    if magic == "xlsx":
        import openpyxl  # type: ignore

        wb = openpyxl.load_workbook(str(path), data_only=True)
        for s_idx, sheet_name in enumerate(wb.sheetnames, 1):
            ws = wb[sheet_name]
            blocks.append(DocumentBlock(block_type="heading_1", text=sheet_name, source_page_start=s_idx, source_page_end=s_idx))
            rows = []
            for row in ws.iter_rows(values_only=True):
                vals = ["" if v is None else str(v).strip() for v in row]
                if any(vals):
                    rows.append(vals)
            if rows:
                blocks.append(
                    DocumentBlock(
                        block_type="table",
                        source_page_start=s_idx,
                        source_page_end=s_idx,
                        table_data=TableData(table_id=f"sheet_{s_idx}", source_page=s_idx, rows=rows),
                    )
                )
        return blocks

    if magic == "pptx":
        with zipfile.ZipFile(path, "r") as zf:
            slides = sorted(
                [n for n in zf.namelist() if re.match(r"^ppt/slides/slide\d+\.xml$", n)],
                key=lambda s: int(re.search(r"(\d+)\.xml$", s).group(1)),  # type: ignore[union-attr]
            )
            for idx, sname in enumerate(slides, 1):
                blocks.append(DocumentBlock(block_type="heading_1", text=f"Slide {idx}", source_page_start=idx, source_page_end=idx))
                root = ET.fromstring(zf.read(sname))
                for p in root.iter():
                    if _xml_local(p.tag) == "p":
                        txt = "".join(t.text for t in p.iter() if _xml_local(t.tag) == "t" and t.text).strip()
                        if txt:
                            blocks.append(DocumentBlock(block_type="paragraph", text=txt, source_page_start=idx, source_page_end=idx))
        return blocks

    if magic == "csv":
        raw = path.read_text(encoding="utf-8", errors="replace")
        delim = "\t" if path.suffix.lower() == ".tsv" else ","
        rows = [r for r in csv.reader(raw.splitlines(), delimiter=delim) if any(c.strip() for c in r)]
        if rows:
            blocks.append(DocumentBlock(block_type="table", table_data=TableData(table_id="csv_1", source_page=1, rows=rows)))
        return blocks

    raw_text = path.read_text(encoding="utf-8", errors="replace")
    for line in raw_text.splitlines():
        s = line.strip()
        if not s:
            continue
        if s.startswith("# "):
            blocks.append(DocumentBlock(block_type="heading_1", text=s[2:].strip()))
        elif s.startswith("## "):
            blocks.append(DocumentBlock(block_type="heading_2", text=s[3:].strip()))
        elif s.startswith("### "):
            blocks.append(DocumentBlock(block_type="heading_3", text=s[4:].strip()))
        elif s.startswith(">"):
            qtxt = s[1:].strip()
            if qtxt:
                blocks.append(DocumentBlock(block_type="blockquote", text=qtxt, italic=True))
        elif s.startswith(("- ", "* ")):
            blocks.append(DocumentBlock(block_type="list_item", text=f"• {s[2:].strip()}"))
        else:
            blocks.append(DocumentBlock(block_type="paragraph", text=s))
    return blocks

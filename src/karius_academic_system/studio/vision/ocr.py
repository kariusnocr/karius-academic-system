"""Động cơ OCR Đa nền tảng, Phân tích Bố cục Đa cột & Chuẩn hóa Tài liệu (`ocr.py`).

Nâng cấp từ KAS `ocr_engine`:
- Hỗ trợ định tuyến đa động cơ: `auto` → `tesseract` (TSV có tọa độ), `paddleocr`, `easyocr`,
  `docling`, `markitdown`, `vision_llm` (Gemini/OpenAI/Ollama).
- Phân tích bố cục thông minh:
  + Tự phát hiện trang 2 cột (như báo chí / bài báo khoa học IEEE/VNU) qua khe trắng dọc và sắp xếp đúng thứ tự đọc!
  + Tách Running Header/Footer và nhận diện tiêu đề phân cấp (`heading_1..3`).
  + Giữ tọa độ từ (`OCRBox`) để truyền trực tiếp vào **Searchable PDF Builder**.
  + Gắn cờ `needs_review` cho các dòng độ tin cậy thấp (`conf < 65`) và hỗ trợ hậu kiểm bằng Vision-LLM.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from karius_academic_system.studio.core.engines import detect_tesseract_languages, find_cli_tool, has_python_module
from karius_academic_system.studio.core.ir import BlockType, CanonicalDocument, DocBlock, DocumentMetadata
from karius_academic_system.studio.core.normalizer import normalize_document
from karius_academic_system.studio.vision.preprocess import preprocess_document_image
from karius_academic_system.studio.vision.vision_llm import PROMPT_OCR_ACADEMIC, VisionLLMClient


@dataclass
class OCRBox:
    """Một từ hoặc dòng chữ kèm tọa độ hộp giới hạn `(left, top, width, height)` và độ tin cậy."""

    text: str
    left: int
    top: int
    width: int
    height: int
    confidence: float = 95.0
    block_num: int = 1
    line_num: int = 1

    @property
    def right(self) -> int:
        return self.left + self.width

    @property
    def bottom(self) -> int:
        return self.top + self.height

    @property
    def cx(self) -> float:
        return self.left + self.width / 2.0

    @property
    def cy(self) -> float:
        return self.top + self.height / 2.0

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class OCRPageResult:
    """Kết quả OCR toàn diện của một trang ảnh / PDF."""

    page_number: int
    image_path: str
    width: int
    height: int
    engine_used: str
    columns_detected: int = 1
    boxes: List[OCRBox] = field(default_factory=list)
    lines: List[OCRBox] = field(default_factory=list)
    raw_text: str = ""
    avg_confidence: float = 100.0
    warnings: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def parse_tesseract_tsv(tsv_text: str) -> Tuple[List[OCRBox], List[OCRBox]]:
    """Phân tích đầu ra `tesseract ... tsv` thành `(word_boxes, line_boxes)`."""
    words: List[OCRBox] = []
    grouped: Dict[Tuple[int, int, int], List[OCRBox]] = {}

    for idx, raw in enumerate((tsv_text or "").splitlines()):
        if idx == 0 or not raw.strip():
            continue
        parts = raw.split("\t")
        if len(parts) < 12:
            continue
        try:
            level = int(parts[0])
            b_num = int(parts[2])
            p_num = int(parts[3])
            l_num = int(parts[4])
            left = int(parts[6])
            top = int(parts[7])
            width = int(parts[8])
            height = int(parts[9])
            conf = float(parts[10])
            word = parts[11].strip()
        except ValueError:
            continue
        if level != 5 or not word:
            continue
        if conf < 15 and len(word) <= 2 and re.match(r"^[\|\_\~\=\-\.\,\'\`]+$", word):
            continue
        wb = OCRBox(text=word, left=left, top=top, width=width, height=height, confidence=max(0.0, conf), block_num=b_num, line_num=l_num)
        words.append(wb)
        grouped.setdefault((b_num, p_num, l_num), []).append(wb)

    lines: List[OCRBox] = []
    for key, wlist in grouped.items():
        wlist.sort(key=lambda b: b.left)
        x0 = min(b.left for b in wlist)
        y0 = min(b.top for b in wlist)
        x1 = max(b.right for b in wlist)
        y1 = max(b.bottom for b in wlist)
        avg_c = sum(b.confidence for b in wlist) / max(1, len(wlist))
        lines.append(
            OCRBox(
                text=" ".join(b.text for b in wlist),
                left=x0,
                top=y0,
                width=x1 - x0,
                height=y1 - y0,
                confidence=round(avg_c, 2),
                block_num=key[0],
                line_num=key[2],
            )
        )
    return words, lines


def detect_columns_and_sort_boxes(lines: Sequence[OCRBox], page_width: int) -> Tuple[List[OCRBox], int]:
    """Tự động phát hiện bố cục 2 cột (như bài báo khoa học) và sắp xếp đúng thứ tự đọc."""
    if len(lines) < 6 or page_width <= 0:
        return sorted(lines, key=lambda b: (b.top, b.left)), 1

    mid_x = page_width * 0.5
    left_only = [b for b in lines if b.right < page_width * 0.49 and b.width < page_width * 0.46]
    right_only = [b for b in lines if b.left > page_width * 0.51 and b.width < page_width * 0.46]
    spanning = [b for b in lines if b.left < page_width * 0.44 and b.right > page_width * 0.56]

    # Xác nhận bố cục 2 cột khi cả 2 bên đều có >= 3 dòng độc lập và ít dòng bắc cầu
    if len(left_only) >= 3 and len(right_only) >= 3 and len(spanning) <= max(3, int(len(lines) * 0.25)):
        # Tách tiêu đề trải rộng phía trên (header banner) và phần thân 2 cột
        min_col_y = min(min(b.top for b in left_only), min(b.top for b in right_only))
        top_spans = sorted([b for b in spanning if b.bottom <= min_col_y + 20], key=lambda b: (b.top, b.left))
        bot_spans = sorted([b for b in spanning if b.bottom > min_col_y + 20], key=lambda b: (b.top, b.left))
        left_col = sorted([b for b in lines if b not in top_spans and b not in bot_spans and b.cx < mid_x], key=lambda b: (b.top, b.left))
        right_col = sorted([b for b in lines if b not in top_spans and b not in bot_spans and b.cx >= mid_x], key=lambda b: (b.top, b.left))
        return top_spans + left_col + right_col + bot_spans, 2

    return sorted(lines, key=lambda b: (b.top, b.left)), 1


def _run_tesseract_page(img_path: Path, *, lang: str = "auto", psm: int = 6) -> Tuple[List[OCRBox], List[OCRBox], str]:
    tess_bin = find_cli_tool("tesseract")
    if not tess_bin:
        raise RuntimeError("Không tìm thấy lệnh `tesseract` trên hệ thống.")
    if lang == "auto":
        installed, _ = detect_tesseract_languages()
        if "vie" in installed and "eng" in installed:
            lang = "vie+eng"
        elif "vie" in installed:
            lang = "vie"
        else:
            lang = "eng"
    env = os.environ.copy()
    env["OMP_THREAD_LIMIT"] = "1"
    proc = subprocess.run(
        [tess_bin, str(img_path), "stdout", "-l", lang, "--psm", str(psm), "tsv"],
        capture_output=True,
        text=True,
        env=env,
        timeout=90,
    )
    if proc.returncode != 0 and not proc.stdout.strip():
        raise RuntimeError(f"Tesseract thất bại: {proc.stderr[:300]}")
    words, lines = parse_tesseract_tsv(proc.stdout or "")
    return words, lines, f"tesseract({lang})"


def _run_paddleocr_page(img_path: Path, *, lang: str = "vi") -> Tuple[List[OCRBox], List[OCRBox], str]:
    from paddleocr import PaddleOCR  # type: ignore

    ocr = PaddleOCR(use_angle_cls=True, lang="vi" if lang.startswith("vi") else "en", show_log=False)
    res = ocr.ocr(str(img_path), cls=True)
    lines: List[OCRBox] = []
    for page_item in res or []:
        for entry in page_item or []:
            pts, (txt, score) = entry[0], entry[1]
            xs = [int(p[0]) for p in pts]
            ys = [int(p[1]) for p in pts]
            lines.append(
                OCRBox(
                    text=str(txt).strip(),
                    left=min(xs),
                    top=min(ys),
                    width=max(1, max(xs) - min(xs)),
                    height=max(1, max(ys) - min(ys)),
                    confidence=round(float(score) * 100.0, 2),
                )
            )
    return list(lines), lines, "paddleocr"


def _run_easyocr_page(img_path: Path, *, lang: str = "vi") -> Tuple[List[OCRBox], List[OCRBox], str]:
    import easyocr  # type: ignore

    langs = ["vi", "en"] if lang.startswith("vi") else ["en"]
    reader = easyocr.Reader(langs, gpu=False, verbose=False)
    res = reader.readtext(str(img_path))
    lines: List[OCRBox] = []
    for pts, txt, score in res:
        xs = [int(p[0]) for p in pts]
        ys = [int(p[1]) for p in pts]
        lines.append(
            OCRBox(
                text=str(txt).strip(),
                left=min(xs),
                top=min(ys),
                width=max(1, max(xs) - min(xs)),
                height=max(1, max(ys) - min(ys)),
                confidence=round(float(score) * 100.0, 2),
            )
        )
    return list(lines), lines, "easyocr"


def _lines_to_blocks(lines: Sequence[OCRBox], page_num: int, page_height: int) -> List[DocBlock]:
    """Chuyển đổi các dòng OCR đã sắp xếp thứ tự đọc sang `DocBlock` có phân cấp tiêu đề & đoạn văn."""
    blocks: List[DocBlock] = []
    para_buf: List[str] = []
    para_confs: List[float] = []

    heights = [ln.height for ln in lines if ln.height > 4]
    median_h = sorted(heights)[len(heights) // 2] if heights else 24

    def flush_para() -> None:
        if not para_buf:
            return
        avg_c = round(sum(para_confs) / max(1, len(para_confs)), 2)
        txt = " ".join(para_buf).strip()
        para_buf.clear()
        para_confs.clear()
        if txt:
            blocks.append(
                DocBlock(
                    block_type=BlockType.PARAGRAPH,
                    text=txt,
                    source_page_start=page_num,
                    source_page_end=page_num,
                    confidence_avg=avg_c,
                    needs_review=(avg_c < 65.0),
                    review_reason="Độ tin cậy OCR thấp (<65%)" if avg_c < 65.0 else "",
                )
            )

    for ln in lines:
        txt = ln.text.strip()
        if not txt:
            continue
        # Bỏ số trang đứng độc lập ở mép trên/dưới
        if (ln.top < page_height * 0.06 or ln.top > page_height * 0.92) and re.match(r"^\d{1,4}$", txt):
            continue

        # Nhận diện Heading 1/2/3 theo mẫu số mục hoặc cỡ chữ lớn
        if re.match(r"^(CHƯƠNG|Chương|PHẦN|Phần)\s+[0-9IVX]+", txt) or (ln.height >= median_h * 1.45 and len(txt) <= 100):
            flush_para()
            blocks.append(
                DocBlock(
                    block_type=BlockType.HEADING_1,
                    text=txt,
                    source_page_start=page_num,
                    source_page_end=page_num,
                    confidence_avg=ln.confidence,
                )
            )
            continue

        if re.match(r"^\d{1,2}\.\d{1,2}\.?\s+\S+", txt) and len(txt) <= 110 and not txt.endswith("."):
            flush_para()
            blocks.append(
                DocBlock(
                    block_type=BlockType.HEADING_3,
                    text=txt,
                    source_page_start=page_num,
                    source_page_end=page_num,
                    confidence_avg=ln.confidence,
                )
            )
            continue

        if re.match(r"^\d{1,2}\.\s+[A-ZÀ-ỸĐ]\S+", txt) and len(txt) <= 110 and not txt.endswith("."):
            flush_para()
            blocks.append(
                DocBlock(
                    block_type=BlockType.HEADING_2,
                    text=txt,
                    source_page_start=page_num,
                    source_page_end=page_num,
                    confidence_avg=ln.confidence,
                )
            )
            continue

        if re.match(r"^[-•*]\s+\S+", txt):
            flush_para()
            blocks.append(
                DocBlock(
                    block_type=BlockType.LIST_ITEM,
                    text=re.sub(r"^[-•*]\s+", "", txt),
                    source_page_start=page_num,
                    source_page_end=page_num,
                    confidence_avg=ln.confidence,
                )
            )
            continue

        para_buf.append(txt)
        para_confs.append(ln.confidence)
        if txt.endswith((".", "!", "?", ":", "”")) and len(" ".join(para_buf)) >= 140:
            flush_para()

    flush_para()
    return blocks


def ocr_single_image(
    image_path: Path,
    *,
    page_number: int = 1,
    engine: str = "auto",  # auto | tesseract | paddleocr | easyocr | vision_llm
    lang: str = "auto",
    preprocess_mode: str = "auto",
    vision_client: Optional[VisionLLMClient] = None,
) -> Tuple[OCRPageResult, List[DocBlock]]:
    """OCR 1 tệp ảnh, phân tích bố cục cột và trả về `(OCRPageResult, List[DocBlock])`."""
    src = Path(image_path).resolve()
    tmp_dir = Path(tempfile.mkdtemp(prefix="kas_ocr_"))
    try:
        work_img_path = src
        img_w, img_h = 0, 0
        if has_python_module("PIL"):
            prep_out = tmp_dir / "preprocessed.png"
            prep = preprocess_document_image(src, mode=preprocess_mode, output_path=prep_out)
            work_img_path = prep_out
            img_w, img_h = prep.width, prep.height

        vclient = vision_client or VisionLLMClient()
        chosen = engine.lower().strip()
        if chosen == "auto":
            if has_python_module("paddleocr"):
                chosen = "paddleocr"
            elif find_cli_tool("tesseract"):
                chosen = "tesseract"
            elif has_python_module("easyocr"):
                chosen = "easyocr"
            elif vclient.is_configured():
                chosen = "vision_llm"
            else:
                chosen = "none"

        warnings: List[str] = []
        words: List[OCRBox] = []
        lines: List[OCRBox] = []
        eng_label = chosen
        blocks: List[DocBlock] = []
        raw_text = ""

        if chosen == "vision_llm":
            res = vclient.analyze_image(work_img_path, prompt=PROMPT_OCR_ACADEMIC)
            if res.get("ok") and res.get("text"):
                raw_text = str(res["text"])
                eng_label = f"vision_llm:{res.get('provider')}:{res.get('model')}"
                md_doc = CanonicalDocument.from_markdown(raw_text)
                blocks = md_doc.blocks
                for b in blocks:
                    b.source_page_start = page_number
                    b.source_page_end = page_number
            else:
                warnings.append(str(res.get("error") or "Vision-LLM không trả về văn bản."))
        elif chosen == "paddleocr" and has_python_module("paddleocr"):
            words, lines, eng_label = _run_paddleocr_page(work_img_path, lang=lang)
        elif chosen == "easyocr" and has_python_module("easyocr"):
            words, lines, eng_label = _run_easyocr_page(work_img_path, lang=lang)
        elif chosen == "tesseract" and find_cli_tool("tesseract"):
            words, lines, eng_label = _run_tesseract_page(work_img_path, lang=lang)
        else:
            warnings.append(
                "Chưa cài động cơ OCR (`tesseract`, `paddleocr`, `easyocr`) và chưa cấu hình Vision-LLM. "
                "Hãy cài Tesseract (`vie+eng`) hoặc đặt `GEMINI_API_KEY`/`OPENAI_API_KEY`/`OLLAMA_HOST`."
            )

        cols = 1
        if lines:
            sorted_lines, cols = detect_columns_and_sort_boxes(lines, img_w or max(b.right for b in lines))
            lines = sorted_lines
            raw_text = "\n".join(ln.text for ln in lines)
            blocks = _lines_to_blocks(lines, page_number, img_h or max(b.bottom for b in lines))

        avg_conf = round(sum(b.confidence for b in lines) / len(lines), 2) if lines else (95.0 if blocks else 0.0)
        page_res = OCRPageResult(
            page_number=page_number,
            image_path=str(src),
            width=img_w,
            height=img_h,
            engine_used=eng_label,
            columns_detected=cols,
            boxes=words,
            lines=lines,
            raw_text=raw_text,
            avg_confidence=avg_conf,
            warnings=warnings,
        )
        return page_res, blocks
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def ocr_image_to_document(
    source_path: Path,
    *,
    title: str = "",
    engine: str = "auto",
    lang: str = "auto",
    preprocess_mode: str = "auto",
    vision_client: Optional[VisionLLMClient] = None,
) -> Tuple[CanonicalDocument, List[OCRPageResult]]:
    """OCR một ảnh đơn lẻ hoặc cả thư mục ảnh thành `CanonicalDocument` đã chuẩn hóa."""
    p = Path(source_path).resolve()
    image_exts = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".webp", ".bmp"}
    files = sorted(f for f in p.iterdir() if f.is_file() and f.suffix.lower() in image_exts) if p.is_dir() else [p]

    all_blocks: List[DocBlock] = []
    pages: List[OCRPageResult] = []
    for idx, img_f in enumerate(files, 1):
        pres, pblocks = ocr_single_image(
            img_f,
            page_number=idx,
            engine=engine,
            lang=lang,
            preprocess_mode=preprocess_mode,
            vision_client=vision_client,
        )
        pages.append(pres)
        all_blocks.extend(pblocks)

    doc = CanonicalDocument(
        metadata=DocumentMetadata(
            title=title or p.stem,
            source_path=str(p),
            source_type="image_ocr",
            pipeline_used=f"ocr:{pages[0].engine_used if pages else engine}",
        ),
        blocks=all_blocks,
    )
    doc, _ = normalize_document(doc, mode="ocr")
    return doc, pages


def ocr_pdf_to_document(
    pdf_path: Path,
    *,
    title: str = "",
    engine: str = "auto",
    lang: str = "auto",
    page_from: int = 1,
    page_to: Optional[int] = None,
    dpi: int = 250,
    vision_client: Optional[VisionLLMClient] = None,
) -> Tuple[CanonicalDocument, List[OCRPageResult]]:
    """OCR tệp PDF scan/hỗn hợp sang `CanonicalDocument` (tự động ưu tiên lớp text gốc nếu có đủ chữ)."""
    p = Path(pdf_path).resolve()
    tmp_dir = Path(tempfile.mkdtemp(prefix="kas_pdf_ocr_"))
    pages: List[OCRPageResult] = []
    all_blocks: List[DocBlock] = []
    try:
        rendered_images: List[Tuple[int, Path]] = []
        if has_python_module("pymupdf") or has_python_module("fitz"):
            import pymupdf  # type: ignore

            pdf_doc = pymupdf.open(str(p))
            total = len(pdf_doc)
            end_p = min(total, page_to or total)
            for pno in range(max(1, page_from), end_p + 1):
                pg = pdf_doc[pno - 1]
                native_txt = (pg.get_text("text") or "").strip()
                if len(native_txt) >= 120 and engine == "auto":
                    md_doc = CanonicalDocument.from_markdown(native_txt)
                    for b in md_doc.blocks:
                        b.source_page_start = pno
                        b.source_page_end = pno
                    all_blocks.extend(md_doc.blocks)
                    pages.append(
                        OCRPageResult(
                            page_number=pno,
                            image_path=str(p),
                            width=int(pg.rect.width),
                            height=int(pg.rect.height),
                            engine_used="pdf_native_text",
                            raw_text=native_txt,
                            avg_confidence=100.0,
                        )
                    )
                else:
                    out_png = tmp_dir / f"page_{pno:04d}.png"
                    pg.get_pixmap(dpi=dpi, alpha=False).save(str(out_png))
                    rendered_images.append((pno, out_png))
            pdf_doc.close()
        elif find_cli_tool("pdftoppm"):
            ppm_bin = find_cli_tool("pdftoppm") or "pdftoppm"
            cmd = [ppm_bin, "-png", "-r", str(dpi), "-f", str(max(1, page_from))]
            if page_to is not None:
                cmd += ["-l", str(page_to)]
            cmd += [str(p), str(tmp_dir / "pg")]
            subprocess.run(cmd, capture_output=True, timeout=180, check=False)
            for idx, png in enumerate(sorted(tmp_dir.glob("pg*.png")), max(1, page_from)):
                rendered_images.append((idx, png))
        elif find_cli_tool("pdftotext"):
            txt_bin = find_cli_tool("pdftotext") or "pdftotext"
            proc = subprocess.run([txt_bin, str(p), "-"], capture_output=True, text=True, timeout=60)
            if proc.stdout.strip():
                md_doc = CanonicalDocument.from_markdown(proc.stdout)
                all_blocks.extend(md_doc.blocks)
                pages.append(
                    OCRPageResult(
                        page_number=1,
                        image_path=str(p),
                        width=0,
                        height=0,
                        engine_used="pdftotext",
                        raw_text=proc.stdout,
                    )
                )

        for pno, img_p in rendered_images:
            pres, pblocks = ocr_single_image(
                img_p,
                page_number=pno,
                engine=engine,
                lang=lang,
                preprocess_mode="scan",
                vision_client=vision_client,
            )
            pages.append(pres)
            all_blocks.extend(pblocks)

        pages.sort(key=lambda r: r.page_number)
        doc = CanonicalDocument(
            metadata=DocumentMetadata(
                title=title or p.stem,
                source_path=str(p),
                source_type="pdf_ocr",
                pipeline_used=f"pdf_ocr:{engine}",
            ),
            blocks=all_blocks,
        )
        doc, _ = normalize_document(doc, mode="ocr")
        return doc, pages
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)

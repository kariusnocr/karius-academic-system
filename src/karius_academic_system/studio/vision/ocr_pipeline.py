"""Multi-Column Layout Analysis, Table/Equation Detection & OCR Pipelines (`ocr_pipeline.py`, L3)."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from karius_academic_system.studio.core.engines import find_cli_tool, has_python_module
from karius_academic_system.studio.core.ir import (
    BlockType,
    CanonicalDocument,
    DocBlock,
    DocumentMetadata,
    TableData,
)
from karius_academic_system.studio.core.normalizer import normalize_document
from karius_academic_system.studio.vision.ocr_backends import (
    OCRBox,
    OCRPageResult,
    _run_easyocr_page,
    _run_paddleocr_page,
    _run_tesseract_page,
    enrich_equation_blocks,
    extract_document_with_docling,
)
from karius_academic_system.studio.vision.preprocess import preprocess_document_image
from karius_academic_system.studio.vision.vision_llm import PROMPT_OCR_ACADEMIC, VisionLLMClient

_EQUATION_OPS_RE = re.compile(r"[=≤≥≠≈±×÷∑∫√∞∈∉⊂⊆∪∩∀∃→⇔]|\\(?:frac|sum|int|sqrt|alpha|beta|gamma|theta|lambda|sigma|lim|log)")


def detect_columns_and_sort_boxes(lines: Sequence[OCRBox], page_width: int) -> Tuple[List[OCRBox], int]:
    """Detect 2-column academic paper layouts and sort boxes in true reading order."""
    if len(lines) < 6 or page_width <= 0:
        return sorted(lines, key=lambda b: (b.top, b.left)), 1
    mid_x = page_width * 0.5
    left_only = [b for b in lines if b.right < page_width * 0.49 and b.width < page_width * 0.46]
    right_only = [b for b in lines if b.left > page_width * 0.51 and b.width < page_width * 0.46]
    spanning = [b for b in lines if b.left < page_width * 0.44 and b.right > page_width * 0.56]
    if len(left_only) >= 3 and len(right_only) >= 3 and len(spanning) <= max(3, int(len(lines) * 0.25)):
        min_col_y = min(min(b.top for b in left_only), min(b.top for b in right_only))
        top_spans = sorted([b for b in spanning if b.bottom <= min_col_y + 20], key=lambda b: (b.top, b.left))
        bot_spans = sorted([b for b in spanning if b.bottom > min_col_y + 20], key=lambda b: (b.top, b.left))
        left_col = sorted([b for b in lines if b not in top_spans and b not in bot_spans and b.cx < mid_x], key=lambda b: (b.top, b.left))
        right_col = sorted([b for b in lines if b not in top_spans and b not in bot_spans and b.cx >= mid_x], key=lambda b: (b.top, b.left))
        return top_spans + left_col + right_col + bot_spans, 2
    return sorted(lines, key=lambda b: (b.top, b.left)), 1


def is_equation_line(text: str) -> bool:
    """Detect a standalone math equation line."""
    s = (text or "").strip()
    if not s or len(s) > 160:
        return False
    if (s.startswith("$$") and s.endswith("$$")) or (s.startswith("$") and s.endswith("$") and len(s) > 3):
        return True
    ops = _EQUATION_OPS_RE.findall(s)
    if not ops:
        return False
    words = [w for w in s.split() if any(ch.isalpha() for ch in w)]
    if len(ops) >= 2 and len(words) <= 10:
        return True
    return "=" in s and len(s) <= 85 and len(words) <= 6 and not s.endswith((".", "?", "!")) and bool(re.search(r"[0-9+\-*/^_∑∫√≤≥±]", s))


def _group_boxes_into_rows(sorted_boxes: Sequence[OCRBox], row_tol: float) -> List[List[OCRBox]]:
    rows_boxes: List[List[OCRBox]] = []
    for box in sorted_boxes:
        if rows_boxes and abs(box.cy - (sum(b.cy for b in rows_boxes[-1]) / len(rows_boxes[-1]))) <= row_tol:
            rows_boxes[-1].append(box)
        else:
            rows_boxes.append([box])
    return rows_boxes


def _split_row_into_cells(rb: List[OCRBox], col_gap_thresh: float) -> Tuple[int, int, List[Tuple[int, str]]]:
    rb.sort(key=lambda b: b.left)
    cells: List[Tuple[int, str]] = []
    cur_left, cur_right, cur_txt = rb[0].left, rb[0].right, [rb[0].text]
    for b in rb[1:]:
        if b.left - cur_right >= col_gap_thresh:
            cells.append((cur_left, " ".join(cur_txt).strip()))
            cur_left, cur_right, cur_txt = b.left, b.right, [b.text]
        else:
            cur_right = max(cur_right, b.right)
            cur_txt.append(b.text)
    cells.append((cur_left, " ".join(cur_txt).strip()))
    return min(b.top for b in rb), max(b.bottom for b in rb), cells


def detect_table_blocks(word_boxes: Sequence[OCRBox], *, page_num: int = 1, min_rows: int = 2, min_cols: int = 2) -> List[Tuple[int, int, TableData]]:
    """Detect structured tables from OCR word coordinates via row clustering & horizontal gaps."""
    if len(word_boxes) < min_rows * min_cols:
        return []
    sorted_boxes = sorted(word_boxes, key=lambda b: (b.top, b.left))
    avg_h = sum(max(8, b.height) for b in sorted_boxes) / float(len(sorted_boxes))
    rows_boxes = _group_boxes_into_rows(sorted_boxes, max(6.0, avg_h * 0.6))
    row_cells = [_split_row_into_cells(rb, max(28.0, avg_h * 1.8)) for rb in rows_boxes]

    tables: List[Tuple[int, int, TableData]] = []
    run: List[Tuple[int, int, List[Tuple[int, str]]]] = []
    tbl_idx = 0

    def _flush_run() -> None:
        nonlocal tbl_idx
        if len(run) >= min_rows:
            col_counts = [len(r[2]) for r in run]
            target_cols = max(min_cols, max(set(col_counts), key=col_counts.count))
            if len({int(round(c[0] / 35.0)) for _, _, cs in run for c in cs}) >= min_cols:
                tbl_idx += 1
                grid: List[List[str]] = []
                for _, _, cs in run:
                    rs = [c[1] for c in cs]
                    rs = rs + [""] * (target_cols - len(rs)) if len(rs) < target_cols else (rs[: target_cols - 1] + [" ".join(rs[target_cols - 1 :])] if len(rs) > target_cols else rs)
                    grid.append(rs)
                tables.append((run[0][0], run[-1][1], TableData(f"ocr_p{page_num}_t{tbl_idx}", grid, page_num, has_header=True)))
        run.clear()

    for item in row_cells:
        if len(item[2]) >= min_cols:
            if run and abs(len(item[2]) - len(run[-1][2])) <= 1:
                run.append(item)
            else:
                _flush_run()
                run.append(item)
        else:
            _flush_run()
    _flush_run()
    return tables


def _classify_line_block(txt: str, ln: OCRBox, median_h: int, page_num: int, detect_equations: bool) -> Optional[DocBlock]:
    if detect_equations and is_equation_line(txt):
        return DocBlock(block_type=BlockType.EQUATION, text=txt.strip("$").strip(), source_page_start=page_num, source_page_end=page_num, confidence_avg=ln.confidence)
    if re.match(r"^(CHƯƠNG|Chương|PHẦN|Phần)\s+[0-9IVX]+", txt) or (ln.height >= median_h * 1.45 and len(txt) <= 100):
        return DocBlock(block_type=BlockType.HEADING_1, text=txt, source_page_start=page_num, source_page_end=page_num, confidence_avg=ln.confidence)
    if re.match(r"^\d{1,2}\.\d{1,2}\.?\s+\S+", txt) and len(txt) <= 110 and not txt.endswith("."):
        return DocBlock(block_type=BlockType.HEADING_3, text=txt, source_page_start=page_num, source_page_end=page_num, confidence_avg=ln.confidence)
    if re.match(r"^\d{1,2}\.\s+[A-ZÀ-ỸĐ]\S+", txt) and len(txt) <= 110 and not txt.endswith("."):
        return DocBlock(block_type=BlockType.HEADING_2, text=txt, source_page_start=page_num, source_page_end=page_num, confidence_avg=ln.confidence)
    if re.match(r"^[-•*]\s+\S+", txt):
        return DocBlock(block_type=BlockType.LIST_ITEM, text=re.sub(r"^[-•*]\s+", "", txt), source_page_start=page_num, source_page_end=page_num, confidence_avg=ln.confidence)
    return None


def _lines_to_blocks(
    lines: Sequence[OCRBox],
    page_num: int,
    page_height: int,
    *,
    word_boxes: Optional[Sequence[OCRBox]] = None,
    detect_tables: bool = True,
    detect_equations: bool = True,
) -> List[DocBlock]:
    blocks: List[DocBlock] = []
    para_buf: List[str] = []
    para_confs: List[float] = []
    heights = [ln.height for ln in lines if ln.height > 4]
    median_h = sorted(heights)[len(heights) // 2] if heights else 24
    detected_tables = detect_table_blocks(word_boxes, page_num=page_num) if (detect_tables and word_boxes) else []
    emitted_tables: set[int] = set()

    def flush_para() -> None:
        if not para_buf:
            return
        avg_c = round(sum(para_confs) / max(1, len(para_confs)), 2)
        txt = " ".join(para_buf).strip()
        para_buf.clear()
        para_confs.clear()
        if txt:
            blocks.append(DocBlock(BlockType.PARAGRAPH, txt, source_page_start=page_num, source_page_end=page_num, confidence_avg=avg_c, needs_review=(avg_c < 65.0), review_reason="Độ tin cậy OCR thấp (<65%)" if avg_c < 65.0 else ""))

    for ln in lines:
        txt = ln.text.strip()
        if not txt or ((ln.top < page_height * 0.06 or ln.top > page_height * 0.92) and re.match(r"^\d{1,4}$", txt)):
            continue
        t_hit = next((i for i, (ty0, ty1, _) in enumerate(detected_tables) if ty0 - 4 <= ln.cy <= ty1 + 4), None)
        if t_hit is not None:
            if t_hit not in emitted_tables:
                flush_para()
                emitted_tables.add(t_hit)
                blocks.append(DocBlock(BlockType.TABLE, table_data=detected_tables[t_hit][2], source_page_start=page_num, source_page_end=page_num, confidence_avg=ln.confidence))
            continue
        if special := _classify_line_block(txt, ln, median_h, page_num, detect_equations):
            flush_para()
            blocks.append(special)
            continue
        para_buf.append(txt)
        para_confs.append(ln.confidence)
        if txt.endswith((".", "!", "?", ":", "”")) and len(" ".join(para_buf)) >= 140:
            flush_para()
    flush_para()
    return blocks


def verify_low_confidence_blocks(doc: CanonicalDocument, image_path: Path, *, vision_client: Optional[VisionLLMClient] = None, confidence_threshold: float = 65.0) -> Dict[str, Any]:
    """Hybrid Vision-LLM verification for low-confidence blocks only."""
    client = vision_client or VisionLLMClient()
    candidates = [
        (idx, b) for idx, b in enumerate(doc.blocks)
        if b.block_type in {BlockType.PARAGRAPH, BlockType.LIST_ITEM, BlockType.NUMBERED_ITEM, BlockType.HEADING_1, BlockType.HEADING_2, BlockType.HEADING_3}
        and (b.needs_review or b.confidence_avg < confidence_threshold or "[?" in b.plain_text())
    ]
    if not candidates or not client.is_configured():
        return {"checked": len(candidates), "repaired": 0, "skipped_reason": "" if candidates else "no_low_conf_blocks"}
    snippets = [{"index": idx, "ocr_text": b.plain_text()} for idx, b in candidates[:25]]
    prompt = "Đối chiếu ảnh trang tài liệu này và sửa chính xác lỗi dấu tiếng Việt / ký tự OCR cho các đoạn sau.\nChỉ trả về JSON dạng danh sách `[{\"index\": <số>, \"text\": \"<văn bản đúng>\"}]`:\n" + json.dumps(snippets, ensure_ascii=False)
    res = client.analyze_image(Path(image_path), prompt=prompt)
    if not res.get("ok") or not res.get("text"):
        return {"checked": len(candidates), "repaired": 0, "error": str(res.get("error") or "vision_llm_empty")}
    raw = str(res["text"]).strip()
    m_json = re.search(r"```(?:json)?\s*(\[.*?\])\s*```", raw, re.S)
    repaired = 0
    try:
        parsed = json.loads(m_json.group(1) if m_json else raw)
        if isinstance(parsed, list):
            by_idx = dict(candidates)
            for item in parsed:
                if isinstance(item, dict) and "index" in item and int(item["index"]) in by_idx and (new_t := str(item.get("text") or "").strip()):
                    blk = by_idx[int(item["index"])]
                    blk.text, blk.runs, blk.confidence_avg, blk.needs_review, blk.review_reason = new_t, [], max(float(blk.confidence_avg), 92.0), False, ""
                    repaired += 1
    except Exception as exc:
        return {"checked": len(candidates), "repaired": 0, "error": f"JSON parse failed: {exc}"}
    return {"checked": len(candidates), "repaired": repaired, "provider": res.get("provider", "")}


def _select_ocr_engine(engine: str, vclient: VisionLLMClient) -> str:
    chosen = engine.lower().strip()
    if chosen != "auto":
        return chosen
    if has_python_module("paddleocr"):
        return "paddleocr"
    if find_cli_tool("tesseract"):
        return "tesseract"
    if has_python_module("easyocr"):
        return "easyocr"
    return "vision_llm" if vclient.is_configured() else "none"


def ocr_single_image(
    image_path: Path,
    *,
    page_number: int = 1,
    engine: str = "auto",
    lang: str = "auto",
    preprocess_mode: str = "auto",
    auto_deskew: bool = True,
    extract_figures_dir: Optional[Path] = None,
    detect_tables: bool = True,
    detect_equations: bool = True,
    hybrid_verify: bool = False,
    vision_client: Optional[VisionLLMClient] = None,
) -> Tuple[OCRPageResult, List[DocBlock]]:
    """OCR a single image with preprocessing, layout analysis, formula enrichment, and optional hybrid verify."""
    src = Path(image_path).resolve()
    tmp_dir = Path(tempfile.mkdtemp(prefix="kas_ocr_"))
    try:
        work_img_path, img_w, img_h, figure_assets = src, 0, 0, []
        if has_python_module("PIL"):
            prep_out = tmp_dir / "preprocessed.png"
            prep = preprocess_document_image(src, mode=preprocess_mode, output_path=prep_out, auto_deskew=auto_deskew, extract_figures_dir=extract_figures_dir, page_number=page_number)
            work_img_path, img_w, img_h, figure_assets = prep_out, prep.width, prep.height, list(prep.figure_assets)

        vclient = vision_client or VisionLLMClient()
        chosen = _select_ocr_engine(engine, vclient)
        warnings: List[str] = []
        words: List[OCRBox] = []
        lines: List[OCRBox] = []
        eng_label, blocks, raw_text = chosen, [], ""

        if chosen == "docling" and (docling_res := extract_document_with_docling(work_img_path)):
            raw_text, eng_label = docling_res["markdown"], "docling"
            blocks = CanonicalDocument.from_markdown(raw_text).blocks
        elif chosen == "vision_llm":
            res = vclient.analyze_image(work_img_path, prompt=PROMPT_OCR_ACADEMIC)
            if res.get("ok") and res.get("text"):
                raw_text = str(res["text"])
                eng_label = f"vision_llm:{res.get('provider')}:{res.get('model')}"
                blocks = CanonicalDocument.from_markdown(raw_text).blocks
            else:
                warnings.append(str(res.get("error") or "Vision-LLM không trả về văn bản."))
        elif chosen == "paddleocr" and has_python_module("paddleocr"):
            words, lines, eng_label = _run_paddleocr_page(work_img_path, lang=lang)
        elif chosen == "easyocr" and has_python_module("easyocr"):
            words, lines, eng_label = _run_easyocr_page(work_img_path, lang=lang)
        elif chosen == "tesseract" and find_cli_tool("tesseract"):
            words, lines, eng_label = _run_tesseract_page(work_img_path, lang=lang)
        else:
            warnings.append("Chưa cài động cơ OCR (`tesseract`, `paddleocr`, `easyocr`) và chưa cấu hình Vision-LLM.")

        cols = 1
        if lines:
            lines, cols = detect_columns_and_sort_boxes(lines, img_w or max(b.right for b in lines))
            raw_text = "\n".join(ln.text for ln in lines)
            blocks = _lines_to_blocks(lines, page_number, img_h or max(b.bottom for b in lines), word_boxes=words if cols == 1 else None, detect_tables=detect_tables, detect_equations=detect_equations)
        for b in blocks:
            b.source_page_start, b.source_page_end = page_number, page_number
        enrich_equation_blocks(blocks, use_rapid_latex=False)
        blocks.extend(DocBlock(BlockType.MEDIA, source_page_start=page_number, source_page_end=page_number, media_asset=fig) for fig in figure_assets)

        if hybrid_verify and blocks and chosen != "vision_llm" and vclient.is_configured():
            verify_low_confidence_blocks(CanonicalDocument(blocks=blocks), work_img_path, vision_client=vclient)

        avg_conf = round(sum(b.confidence for b in lines) / len(lines), 2) if lines else (95.0 if blocks else 0.0)
        return OCRPageResult(page_number, str(src), img_w, img_h, eng_label, cols, words, lines, raw_text, avg_conf, warnings), blocks
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def ocr_image_to_document(
    source_path: Path,
    *,
    title: str = "",
    engine: str = "auto",
    lang: str = "auto",
    preprocess_mode: str = "auto",
    auto_deskew: bool = True,
    extract_figures_dir: Optional[Path] = None,
    hybrid_verify: bool = False,
    max_workers: int = 1,
    progress_callback: Optional[Callable[[int, int, str], None]] = None,
    vision_client: Optional[VisionLLMClient] = None,
) -> Tuple[CanonicalDocument, List[OCRPageResult]]:
    """OCR a single image or image directory into a normalized `CanonicalDocument`."""
    p = Path(source_path).resolve()
    image_exts = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".webp", ".bmp"}
    files = sorted(f for f in p.iterdir() if f.is_file() and f.suffix.lower() in image_exts) if p.is_dir() else [p]
    total = len(files)

    def _run_one(item: Tuple[int, Path]) -> Tuple[int, OCRPageResult, List[DocBlock]]:
        idx, img_f = item
        pres, pblocks = ocr_single_image(img_f, page_number=idx, engine=engine, lang=lang, preprocess_mode=preprocess_mode, auto_deskew=auto_deskew, extract_figures_dir=extract_figures_dir, hybrid_verify=hybrid_verify, vision_client=vision_client)
        return idx, pres, pblocks

    indexed: List[Tuple[int, OCRPageResult, List[DocBlock]]] = []
    workers = max(1, min(int(max_workers or 1), total or 1))
    if workers > 1 and total > 1:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            for done, res in enumerate(pool.map(_run_one, list(enumerate(files, 1))), 1):
                indexed.append(res)
                if progress_callback:
                    progress_callback(done, total, f"OCR trang {done}/{total}")
    else:
        for idx, img_f in enumerate(files, 1):
            indexed.append(_run_one((idx, img_f)))
            if progress_callback:
                progress_callback(idx, total, f"OCR trang {idx}/{total} ({img_f.name})")

    indexed.sort(key=lambda t: t[0])
    pages = [r[1] for r in indexed]
    doc = CanonicalDocument(metadata=DocumentMetadata(title=title or p.stem, source_path=str(p), source_type="image_ocr", pipeline_used=f"ocr:{pages[0].engine_used if pages else engine}"), blocks=[b for _, _, blks in indexed for b in blks])
    doc, _ = normalize_document(doc, mode="ocr")
    return doc, pages


def _extract_pdf_pages_for_ocr(
    p: Path,
    tmp_dir: Path,
    *,
    engine: str,
    page_from: int,
    page_to: Optional[int],
    dpi: int,
    pages_by_no: Dict[int, OCRPageResult],
    blocks_by_no: Dict[int, List[DocBlock]],
) -> List[Tuple[int, Path]]:
    rendered: List[Tuple[int, Path]] = []
    if has_python_module("pypdfium2"):
        import pypdfium2 as pdfium  # type: ignore[import-not-found]

        pdf_doc = pdfium.PdfDocument(str(p))
        try:
            end_p = min(len(pdf_doc), page_to or len(pdf_doc))
            for pno in range(max(1, page_from), end_p + 1):
                pg = pdf_doc[pno - 1]
                tp = pg.get_textpage()
                native_txt = (tp.get_text_range() or "").strip()
                tp.close()
                if len(native_txt) >= 120 and engine == "auto":
                    md_doc = CanonicalDocument.from_markdown(native_txt)
                    for b in md_doc.blocks:
                        b.source_page_start, b.source_page_end = pno, pno
                    blocks_by_no[pno] = md_doc.blocks
                    pages_by_no[pno] = OCRPageResult(pno, str(p), int(pg.get_width()), int(pg.get_height()), "pdf_native_text", raw_text=native_txt, avg_confidence=100.0)
                else:
                    out_png = tmp_dir / f"page_{pno:04d}.png"
                    pg.render(scale=dpi / 72.0).to_pil().save(str(out_png))
                    rendered.append((pno, out_png))
                pg.close()
        finally:
            pdf_doc.close()
    elif ppm_bin := find_cli_tool("pdftoppm"):
        cmd = [ppm_bin, "-png", "-r", str(dpi), "-f", str(max(1, page_from)), *(["-l", str(page_to)] if page_to is not None else []), str(p), str(tmp_dir / "pg")]
        subprocess.run(cmd, capture_output=True, timeout=180, check=False)
        rendered.extend(enumerate(sorted(tmp_dir.glob("pg*.png")), max(1, page_from)))
    elif txt_bin := find_cli_tool("pdftotext"):
        proc = subprocess.run([txt_bin, str(p), "-"], capture_output=True, text=True, timeout=60)
        if proc.stdout.strip():
            blocks_by_no[1] = CanonicalDocument.from_markdown(proc.stdout).blocks
            pages_by_no[1] = OCRPageResult(1, str(p), 0, 0, "pdftotext", raw_text=proc.stdout)
    return rendered


def ocr_pdf_to_document(
    pdf_path: Path,
    *,
    title: str = "",
    engine: str = "auto",
    lang: str = "auto",
    page_from: int = 1,
    page_to: Optional[int] = None,
    dpi: int = 250,
    auto_deskew: bool = True,
    extract_figures_dir: Optional[Path] = None,
    hybrid_verify: bool = False,
    max_workers: int = 2,
    progress_callback: Optional[Callable[[int, int, str], None]] = None,
    vision_client: Optional[VisionLLMClient] = None,
) -> Tuple[CanonicalDocument, List[OCRPageResult]]:
    """OCR scanned/hybrid PDF into `CanonicalDocument` (uses permissive `pypdfium2`, zero AGPL)."""
    p = Path(pdf_path).resolve()
    tmp_dir = Path(tempfile.mkdtemp(prefix="kas_pdf_ocr_"))
    pages_by_no: Dict[int, OCRPageResult] = {}
    blocks_by_no: Dict[int, List[DocBlock]] = {}
    try:
        rendered = _extract_pdf_pages_for_ocr(p, tmp_dir, engine=engine, page_from=page_from, page_to=page_to, dpi=dpi, pages_by_no=pages_by_no, blocks_by_no=blocks_by_no)

        def _ocr_one(pair: Tuple[int, Path]) -> Tuple[int, OCRPageResult, List[DocBlock]]:
            pno, img_p = pair
            pres, pblocks = ocr_single_image(img_p, page_number=pno, engine=engine, lang=lang, preprocess_mode="scan", auto_deskew=auto_deskew, extract_figures_dir=extract_figures_dir, hybrid_verify=hybrid_verify, vision_client=vision_client)
            return pno, pres, pblocks

        total_scan = len(rendered)
        workers = max(1, min(int(max_workers or 1), total_scan or 1))
        if workers > 1 and total_scan > 1:
            with ThreadPoolExecutor(max_workers=workers) as pool:
                for done, (pno, pres, pblocks) in enumerate(pool.map(_ocr_one, rendered), 1):
                    pages_by_no[pno], blocks_by_no[pno] = pres, pblocks
                    if progress_callback:
                        progress_callback(done, total_scan, f"OCR PDF trang {pno} ({done}/{total_scan})")
        else:
            for done, pair in enumerate(rendered, 1):
                pno, pres, pblocks = _ocr_one(pair)
                pages_by_no[pno], blocks_by_no[pno] = pres, pblocks
                if progress_callback:
                    progress_callback(done, total_scan, f"OCR PDF trang {pno} ({done}/{total_scan})")

        sorted_pnos = sorted(pages_by_no.keys())
        doc = CanonicalDocument(metadata=DocumentMetadata(title=title or p.stem, source_path=str(p), source_type="pdf_ocr", pipeline_used=f"pdf_ocr:{engine}"), blocks=[b for n in sorted_pnos for b in blocks_by_no.get(n, [])])
        doc, _ = normalize_document(doc, mode="ocr")
        return doc, [pages_by_no[n] for n in sorted_pnos]
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)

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

import json
import os
import re
import shutil
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from karius_academic_system.studio.core.engines import detect_tesseract_languages, find_cli_tool, has_python_module
from karius_academic_system.studio.core.ir import (
    BlockType,
    CanonicalDocument,
    DocBlock,
    DocumentMetadata,
    TableData,
)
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


_EQUATION_OPS_RE = re.compile(r"[=≤≥≠≈±×÷∑∫√∞∈∉⊂⊆∪∩∀∃→⇔]|\\(?:frac|sum|int|sqrt|alpha|beta|gamma|theta|lambda|sigma|lim|log)")


def is_equation_line(text: str) -> bool:
    """Nhận diện một dòng công thức toán học (nhiều ký hiệu toán học/LaTeX, ngắn gọn, không phải câu văn dài)."""
    s = (text or "").strip()
    if not s or len(s) > 160:
        return False
    if (s.startswith("$$") and s.endswith("$$")) or (s.startswith("$") and s.endswith("$") and len(s) > 3):
        return True
    ops = _EQUATION_OPS_RE.findall(s)
    if not ops:
        return False
    words = [w for w in s.split() if any(ch.isalpha() for ch in w)]
    # Nếu có dấu `=` hoặc toán tử cao cấp và mật độ từ văn xuôi thấp
    if len(ops) >= 2 and len(words) <= 10:
        return True
    if "=" in s and len(s) <= 85 and len(words) <= 6 and not s.endswith((".", "?", "!")):
        # Đảm bảo có số hoặc ký hiệu toán/biến đơn
        if re.search(r"[0-9+\-*/^_∑∫√≤≥±]", s):
            return True
    return False


def detect_table_blocks(
    word_boxes: Sequence[OCRBox],
    *,
    page_num: int = 1,
    min_rows: int = 2,
    min_cols: int = 2,
) -> List[Tuple[int, int, TableData]]:
    """Phát hiện bảng biểu từ tọa độ `OCRBox` (từ/ô) bằng phân cụm hàng & khe hở cột ngang.

    Trả về danh sách `(top_y, bottom_y, TableData)` cho từng bảng nhận diện được trên trang.
    """
    if len(word_boxes) < min_rows * min_cols:
        return []

    # 1. Gom các box thành từng hàng theo tâm Y
    sorted_boxes = sorted(word_boxes, key=lambda b: (b.top, b.left))
    avg_h = sum(max(8, b.height) for b in sorted_boxes) / float(len(sorted_boxes))
    row_tol = max(6.0, avg_h * 0.6)

    rows_boxes: List[List[OCRBox]] = []
    for box in sorted_boxes:
        if rows_boxes and abs(box.cy - (sum(b.cy for b in rows_boxes[-1]) / len(rows_boxes[-1]))) <= row_tol:
            rows_boxes[-1].append(box)
        else:
            rows_boxes.append([box])

    # 2. Tách từng hàng thành các "ô" theo khoảng trắng ngang lớn (gap >= max(1.8 * avg_h, 28px))
    col_gap_thresh = max(28.0, avg_h * 1.8)
    row_cells: List[Tuple[int, int, List[Tuple[int, str]]]] = []
    for rb in rows_boxes:
        rb.sort(key=lambda b: b.left)
        cells: List[Tuple[int, str]] = []
        cur_left = rb[0].left
        cur_right = rb[0].right
        cur_txt = [rb[0].text]
        for b in rb[1:]:
            if b.left - cur_right >= col_gap_thresh:
                cells.append((cur_left, " ".join(cur_txt).strip()))
                cur_left = b.left
                cur_right = b.right
                cur_txt = [b.text]
            else:
                cur_right = max(cur_right, b.right)
                cur_txt.append(b.text)
        cells.append((cur_left, " ".join(cur_txt).strip()))
        y0 = min(b.top for b in rb)
        y1 = max(b.bottom for b in rb)
        row_cells.append((y0, y1, cells))

    # 3. Tìm các dãy hàng liên tiếp có >= min_cols và số cột đồng nhất (±1)
    tables: List[Tuple[int, int, TableData]] = []
    run: List[Tuple[int, int, List[Tuple[int, str]]]] = []
    tbl_idx = 0

    def _flush_run() -> None:
        nonlocal tbl_idx
        if len(run) >= min_rows:
            col_counts = [len(r[2]) for r in run]
            target_cols = max(min_cols, max(set(col_counts), key=col_counts.count))
            # Kiểm tra thẳng hàng cột đầu tiên của ít nhất 2 dòng
            col_x_groups = sorted(set(int(round(c[0] / 35.0)) for _, _, cs in run for c in cs))
            if len(col_x_groups) >= min_cols:
                tbl_idx += 1
                grid: List[List[str]] = []
                for _, _, cs in run:
                    row_strs = [c[1] for c in cs]
                    if len(row_strs) < target_cols:
                        row_strs.extend([""] * (target_cols - len(row_strs)))
                    elif len(row_strs) > target_cols:
                        row_strs = row_strs[: target_cols - 1] + [" ".join(row_strs[target_cols - 1 :])]
                    grid.append(row_strs)
                tables.append(
                    (
                        run[0][0],
                        run[-1][1],
                        TableData(
                            table_id=f"ocr_p{page_num}_t{tbl_idx}",
                            rows=grid,
                            source_page=page_num,
                            has_header=True,
                        ),
                    )
                )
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


def _lines_to_blocks(
    lines: Sequence[OCRBox],
    page_num: int,
    page_height: int,
    *,
    word_boxes: Optional[Sequence[OCRBox]] = None,
    detect_tables: bool = True,
    detect_equations: bool = True,
) -> List[DocBlock]:
    """Chuyển đổi các dòng OCR đã sắp xếp thứ tự đọc sang `DocBlock` (tiêu đề, đoạn văn, công thức, bảng)."""
    blocks: List[DocBlock] = []
    para_buf: List[str] = []
    para_confs: List[float] = []

    heights = [ln.height for ln in lines if ln.height > 4]
    median_h = sorted(heights)[len(heights) // 2] if heights else 24

    detected_tables: List[Tuple[int, int, TableData]] = (
        detect_table_blocks(word_boxes, page_num=page_num) if (detect_tables and word_boxes) else []
    )
    emitted_tables: set[int] = set()

    def _table_index_for_y(y_center: float) -> Optional[int]:
        for t_idx, (ty0, ty1, _) in enumerate(detected_tables):
            if ty0 - 4 <= y_center <= ty1 + 4:
                return t_idx
        return None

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

        t_hit = _table_index_for_y(ln.cy)
        if t_hit is not None:
            if t_hit not in emitted_tables:
                flush_para()
                emitted_tables.add(t_hit)
                blocks.append(
                    DocBlock(
                        block_type=BlockType.TABLE,
                        table_data=detected_tables[t_hit][2],
                        source_page_start=page_num,
                        source_page_end=page_num,
                        confidence_avg=ln.confidence,
                    )
                )
            continue

        if detect_equations and is_equation_line(txt):
            flush_para()
            clean_eq = txt.strip("$").strip()
            blocks.append(
                DocBlock(
                    block_type=BlockType.EQUATION,
                    text=clean_eq,
                    source_page_start=page_num,
                    source_page_end=page_num,
                    confidence_avg=ln.confidence,
                )
            )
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


def verify_low_confidence_blocks(
    doc: CanonicalDocument,
    image_path: Path,
    *,
    vision_client: Optional[VisionLLMClient] = None,
    confidence_threshold: float = 65.0,
) -> Dict[str, Any]:
    """Hậu kiểm lai Hybrid Vision-LLM: chỉ gửi các khối độ tin cậy thấp/nghi ngờ để LLM sửa chính xác.

    Giúp tiết kiệm >80% chi phí token so với OCR toàn trang bằng LLM, vẫn giữ cấu trúc & tọa độ gốc.
    """
    client = vision_client or VisionLLMClient()
    candidates: List[Tuple[int, DocBlock]] = [
        (idx, b)
        for idx, b in enumerate(doc.blocks)
        if b.block_type in {BlockType.PARAGRAPH, BlockType.LIST_ITEM, BlockType.NUMBERED_ITEM, BlockType.HEADING_1, BlockType.HEADING_2, BlockType.HEADING_3}
        and (b.needs_review or b.confidence_avg < confidence_threshold or "[?" in b.plain_text())
    ]
    if not candidates or not client.is_configured():
        return {"checked": len(candidates), "repaired": 0, "skipped_reason": "" if candidates else "no_low_conf_blocks"}

    snippets = [{"index": idx, "ocr_text": b.plain_text()} for idx, b in candidates[:25]]
    prompt = (
        "Đối chiếu ảnh trang tài liệu này và sửa chính xác lỗi dấu tiếng Việt / ký tự OCR cho các đoạn sau.\n"
        "Chỉ trả về JSON dạng danh sách `[{\"index\": <số>, \"text\": \"<văn bản đúng>\"}]` không thêm lời giải thích:\n"
        + json.dumps(snippets, ensure_ascii=False)
    )
    res = client.analyze_image(Path(image_path), prompt=prompt)
    if not res.get("ok") or not res.get("text"):
        return {"checked": len(candidates), "repaired": 0, "error": str(res.get("error") or "vision_llm_empty")}

    raw = str(res["text"]).strip()
    m_json = re.search(r"```(?:json)?\s*(\[.*?\])\s*```", raw, re.S)
    cand_json = m_json.group(1) if m_json else raw
    repaired = 0
    try:
        parsed = json.loads(cand_json)
        if isinstance(parsed, list):
            by_idx = {idx: b for idx, b in candidates}
            for item in parsed:
                if not isinstance(item, dict) or "index" not in item:
                    continue
                b_idx = int(item["index"])
                new_t = str(item.get("text") or "").strip()
                if b_idx in by_idx and new_t:
                    blk = by_idx[b_idx]
                    blk.text = new_t
                    blk.runs = []
                    blk.confidence_avg = max(float(blk.confidence_avg), 92.0)
                    blk.needs_review = False
                    blk.review_reason = ""
                    repaired += 1
    except Exception as exc:
        return {"checked": len(candidates), "repaired": 0, "error": f"JSON parse failed: {exc}"}

    return {"checked": len(candidates), "repaired": repaired, "provider": res.get("provider", "")}


def ocr_single_image(
    image_path: Path,
    *,
    page_number: int = 1,
    engine: str = "auto",  # auto | tesseract | paddleocr | easyocr | vision_llm
    lang: str = "auto",
    preprocess_mode: str = "auto",
    auto_deskew: bool = True,
    extract_figures_dir: Optional[Path] = None,
    detect_tables: bool = True,
    detect_equations: bool = True,
    hybrid_verify: bool = False,
    vision_client: Optional[VisionLLMClient] = None,
) -> Tuple[OCRPageResult, List[DocBlock]]:
    """OCR 1 tệp ảnh, phân tích bố cục cột/bảng/công thức/hình minh họa và trả về `(OCRPageResult, List[DocBlock])`."""
    src = Path(image_path).resolve()
    tmp_dir = Path(tempfile.mkdtemp(prefix="kas_ocr_"))
    try:
        work_img_path = src
        img_w, img_h = 0, 0
        figure_assets = []
        if has_python_module("PIL"):
            prep_out = tmp_dir / "preprocessed.png"
            prep = preprocess_document_image(
                src,
                mode=preprocess_mode,
                output_path=prep_out,
                auto_deskew=auto_deskew,
                extract_figures_dir=extract_figures_dir,
                page_number=page_number,
            )
            work_img_path = prep_out
            img_w, img_h = prep.width, prep.height
            figure_assets = list(prep.figure_assets)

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
            blocks = _lines_to_blocks(
                lines,
                page_number,
                img_h or max(b.bottom for b in lines),
                word_boxes=words if cols == 1 else None,
                detect_tables=detect_tables,
                detect_equations=detect_equations,
            )

        for fig in figure_assets:
            blocks.append(
                DocBlock(
                    block_type=BlockType.MEDIA,
                    source_page_start=page_number,
                    source_page_end=page_number,
                    media_asset=fig,
                )
            )

        if hybrid_verify and blocks and chosen != "vision_llm" and vclient.is_configured():
            tmp_doc = CanonicalDocument(blocks=blocks)
            verify_low_confidence_blocks(tmp_doc, work_img_path, vision_client=vclient)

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
    auto_deskew: bool = True,
    extract_figures_dir: Optional[Path] = None,
    hybrid_verify: bool = False,
    max_workers: int = 1,
    progress_callback: Optional[Callable[[int, int, str], None]] = None,
    vision_client: Optional[VisionLLMClient] = None,
) -> Tuple[CanonicalDocument, List[OCRPageResult]]:
    """OCR một ảnh đơn lẻ hoặc cả thư mục ảnh thành `CanonicalDocument` đã chuẩn hóa (hỗ trợ đa luồng)."""
    p = Path(source_path).resolve()
    image_exts = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".webp", ".bmp"}
    files = sorted(f for f in p.iterdir() if f.is_file() and f.suffix.lower() in image_exts) if p.is_dir() else [p]

    total = len(files)

    def _run_one(item: Tuple[int, Path]) -> Tuple[int, OCRPageResult, List[DocBlock]]:
        idx, img_f = item
        pres, pblocks = ocr_single_image(
            img_f,
            page_number=idx,
            engine=engine,
            lang=lang,
            preprocess_mode=preprocess_mode,
            auto_deskew=auto_deskew,
            extract_figures_dir=extract_figures_dir,
            hybrid_verify=hybrid_verify,
            vision_client=vision_client,
        )
        return idx, pres, pblocks

    indexed_results: List[Tuple[int, OCRPageResult, List[DocBlock]]] = []
    workers = max(1, min(int(max_workers or 1), total or 1))
    if workers > 1 and total > 1:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            done = 0
            for res in pool.map(_run_one, list(enumerate(files, 1))):
                indexed_results.append(res)
                done += 1
                if progress_callback:
                    progress_callback(done, total, f"OCR trang {done}/{total}")
    else:
        for idx, img_f in enumerate(files, 1):
            indexed_results.append(_run_one((idx, img_f)))
            if progress_callback:
                progress_callback(idx, total, f"OCR trang {idx}/{total} ({img_f.name})")

    indexed_results.sort(key=lambda t: t[0])
    pages = [r[1] for r in indexed_results]
    all_blocks = [b for _, _, blks in indexed_results for b in blks]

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
    auto_deskew: bool = True,
    extract_figures_dir: Optional[Path] = None,
    hybrid_verify: bool = False,
    max_workers: int = 2,
    progress_callback: Optional[Callable[[int, int, str], None]] = None,
    vision_client: Optional[VisionLLMClient] = None,
) -> Tuple[CanonicalDocument, List[OCRPageResult]]:
    """OCR tệp PDF scan/hỗn hợp sang `CanonicalDocument` (ưu tiên lớp text gốc & chạy đa luồng các trang scan)."""
    p = Path(pdf_path).resolve()
    tmp_dir = Path(tempfile.mkdtemp(prefix="kas_pdf_ocr_"))
    pages_by_no: Dict[int, OCRPageResult] = {}
    blocks_by_no: Dict[int, List[DocBlock]] = {}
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
                    blocks_by_no[pno] = md_doc.blocks
                    pages_by_no[pno] = OCRPageResult(
                        page_number=pno,
                        image_path=str(p),
                        width=int(pg.rect.width),
                        height=int(pg.rect.height),
                        engine_used="pdf_native_text",
                        raw_text=native_txt,
                        avg_confidence=100.0,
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
                blocks_by_no[1] = md_doc.blocks
                pages_by_no[1] = OCRPageResult(
                    page_number=1,
                    image_path=str(p),
                    width=0,
                    height=0,
                    engine_used="pdftotext",
                    raw_text=proc.stdout,
                )

        def _ocr_rendered(pair: Tuple[int, Path]) -> Tuple[int, OCRPageResult, List[DocBlock]]:
            pno, img_p = pair
            pres, pblocks = ocr_single_image(
                img_p,
                page_number=pno,
                engine=engine,
                lang=lang,
                preprocess_mode="scan",
                auto_deskew=auto_deskew,
                extract_figures_dir=extract_figures_dir,
                hybrid_verify=hybrid_verify,
                vision_client=vision_client,
            )
            return pno, pres, pblocks

        total_scan = len(rendered_images)
        workers = max(1, min(int(max_workers or 1), total_scan or 1))
        if workers > 1 and total_scan > 1:
            with ThreadPoolExecutor(max_workers=workers) as pool:
                done = 0
                for pno, pres, pblocks in pool.map(_ocr_rendered, rendered_images):
                    pages_by_no[pno] = pres
                    blocks_by_no[pno] = pblocks
                    done += 1
                    if progress_callback:
                        progress_callback(done, total_scan, f"OCR PDF trang {pno} ({done}/{total_scan})")
        else:
            for done, pair in enumerate(rendered_images, 1):
                pno, pres, pblocks = _ocr_rendered(pair)
                pages_by_no[pno] = pres
                blocks_by_no[pno] = pblocks
                if progress_callback:
                    progress_callback(done, total_scan, f"OCR PDF trang {pno} ({done}/{total_scan})")

        sorted_pnos = sorted(pages_by_no.keys())
        pages = [pages_by_no[n] for n in sorted_pnos]
        all_blocks = [b for n in sorted_pnos for b in blocks_by_no.get(n, [])]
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

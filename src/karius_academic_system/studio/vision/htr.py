"""Động cơ Nhận dạng Chữ Viết Tay — HTR (Handwritten Text Recognition) (`htr.py`).

Quy trình chuyên biệt cho vở ghi chép, bản thảo, đơn từ, bài tập và ghi chú viết tay tiếng Việt / Anh:
1. Đánh giá xác suất chữ viết tay (`estimate_handwriting_probability`) dựa trên đặc trưng màu mực,
   đường kẻ vở và độ biến thiên nét chữ.
2. Tiền xử lý chuyên biệt HTR: khử bóng chụp điện thoại, **tẩy dòng kẻ ngang/ô ly**, làm nổi nét bút bi/bút mực.
3. Tách từng dòng chữ viết tay (`segment_handwriting_lines`) để cắt vùng gửi vào động cơ HTR.
4. Định tuyến đa động cơ:
   - `vision_llm` (Gemini / OpenAI / Ollama Vision — độ chính xác cao nhất với chữ viết tay tiếng Việt có dấu).
   - `trocr` (`microsoft/trocr-base-handwritten` hoặc checkpoint HTR tiếng Việt cục bộ chạy trên từng dòng đã cắt).
   - `paddleocr` / `tesseract` dự phòng.
   - `review_prep`: ngay cả khi máy chưa cài model HTR hay API key, vẫn hoàn thành tiền xử lý + tách dòng +
     xuất hàng đợi rà soát (`review_queue`) để tích hợp hoặc số hóa tiếp không lỗi.
5. Tự động phát hiện từ mờ `[?từ_phỏng_đoán]` và dòng độ tin cậy thấp để đưa vào `review_queue`.
"""

from __future__ import annotations

import re
import shutil
import tempfile
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from karius_academic_system.studio.core.engines import find_cli_tool, has_python_module
from karius_academic_system.studio.core.ir import BlockType, CanonicalDocument, DocBlock, DocumentMetadata, MediaAsset
from karius_academic_system.studio.core.normalizer import normalize_document
from karius_academic_system.studio.vision.ocr import _run_paddleocr_page, _run_tesseract_page
from karius_academic_system.studio.vision.preprocess import preprocess_document_image
from karius_academic_system.studio.vision.vision_llm import PROMPT_HTR_VIETNAMESE, VisionLLMClient

_UNCERTAIN_TOKEN_RE = re.compile(r"\[\?[^\]]+\]")


@dataclass
class HTRLineResult:
    """Kết quả nhận dạng 1 dòng chữ viết tay."""

    line_index: int
    bbox: Tuple[int, int, int, int]
    text: str
    confidence: float = 0.0
    uncertain_tokens: List[str] = field(default_factory=list)
    needs_review: bool = False
    crop_path: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class HTRPageResult:
    """Kết quả HTR trọn vẹn 1 trang viết tay kèm hàng đợi rà soát các từ mờ."""

    page_number: int
    source_path: str
    engine_used: str
    handwriting_probability: float
    ruled_lines_removed: int
    lines: List[HTRLineResult] = field(default_factory=list)
    full_text: str = ""
    avg_confidence: float = 0.0
    review_queue: List[Dict[str, Any]] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def estimate_handwriting_probability(image_path: Path) -> float:
    """Ước lượng xác suất (0.0 → 1.0) ảnh chứa chữ viết tay dựa trên mực màu xanh/tím, dòng kẻ và độ đồng đều dòng."""
    if not has_python_module("PIL"):
        return 0.5
    from PIL import Image  # type: ignore

    with Image.open(image_path) as raw:
        im = raw.convert("RGB")
        # Thu nhỏ để phân tích nhanh O(1)
        im.thumbnail((400, 400))
        w, h = im.size
        px: Any = im.load()
        if px is None:
            return 0.5

        blue_ink_px = 0
        dark_px = 0
        row_dark_counts: List[int] = []
        for y in range(h):
            rc = 0
            for x in range(w):
                r, g, b = px[x, y]
                lum = (r * 299 + g * 587 + b * 114) // 1000
                if lum < 170:
                    dark_px += 1
                    rc += 1
                    # Bút bi xanh / mực tím có kênh B vượt trội hơn R rõ rệt
                    if b - r >= 22 and b > 60:
                        blue_ink_px += 1
            row_dark_counts.append(rc)

    score = 0.25
    if dark_px > 20:
        blue_ratio = blue_ink_px / float(dark_px)
        if blue_ratio >= 0.12:
            score += 0.45
        elif blue_ratio >= 0.04:
            score += 0.25

    # Phát hiện dải đường kẻ ngang đều đặn (đặc trưng vở viết tay)
    ruled_like_rows = sum(1 for c in row_dark_counts if c > w * 0.52)
    if ruled_like_rows >= 4:
        score += 0.22

    # Độ biến thiên chiều cao hàng chứa chữ (chữ viết tay biến thiên lớn hơn chữ in đều)
    active = [c for c in row_dark_counts if c > max(2, int(w * 0.015))]
    if len(active) >= 10:
        mean_a = sum(active) / float(len(active))
        var_a = sum((c - mean_a) ** 2 for c in active) / float(len(active))
        cv = (var_a ** 0.5) / max(1.0, mean_a)
        if cv > 0.55:
            score += 0.15

    return round(min(0.99, max(0.05, score)), 3)


def _run_trocr_on_crops(crop_paths: List[Path], model_name: str = "microsoft/trocr-base-handwritten") -> List[Tuple[str, float]]:
    from PIL import Image  # type: ignore
    from transformers import TrOCRProcessor, VisionEncoderDecoderModel  # type: ignore

    processor = TrOCRProcessor.from_pretrained(model_name)
    model = VisionEncoderDecoderModel.from_pretrained(model_name)
    results: List[Tuple[str, float]] = []
    for cp in crop_paths:
        with Image.open(cp) as im:
            rgb = im.convert("RGB")
        pixel_values = processor(images=rgb, return_tensors="pt").pixel_values
        generated_ids = model.generate(pixel_values, max_new_tokens=96)
        txt = processor.batch_decode(generated_ids, skip_special_tokens=True)[0].strip()
        results.append((txt, 82.0 if txt else 0.0))
    return results


def recognize_handwriting(
    source_path: Path,
    *,
    title: str = "",
    engine: str = "auto",  # auto | vision_llm | trocr | paddleocr | tesseract
    trocr_model: str = "microsoft/trocr-base-handwritten",
    work_dir: Optional[Path] = None,
    embed_page_images: bool = False,
    vision_client: Optional[VisionLLMClient] = None,
) -> Tuple[CanonicalDocument, List[HTRPageResult]]:
    """Nhận dạng chữ viết tay cho 1 ảnh hoặc thư mục nhiều trang vở → `CanonicalDocument` + báo cáo HTR."""
    p = Path(source_path).resolve()
    image_exts = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".webp", ".bmp"}
    files = sorted(f for f in p.iterdir() if f.is_file() and f.suffix.lower() in image_exts) if p.is_dir() else [p]

    vclient = vision_client or VisionLLMClient()
    chosen = engine.lower().strip()
    if chosen == "auto":
        if vclient.is_configured():
            chosen = "vision_llm"
        elif has_python_module("transformers") and has_python_module("torch"):
            chosen = "trocr"
        elif has_python_module("paddleocr"):
            chosen = "paddleocr"
        elif find_cli_tool("tesseract"):
            chosen = "tesseract"
        else:
            chosen = "review_prep"

    all_blocks: List[DocBlock] = []
    page_results: List[HTRPageResult] = []
    cleanup_tmp = work_dir is None
    eff_work = Path(work_dir).resolve() if work_dir else Path(tempfile.mkdtemp(prefix="kas_htr_"))
    eff_work.mkdir(parents=True, exist_ok=True)

    try:
        for p_idx, img_f in enumerate(files, 1):
            hw_prob = estimate_handwriting_probability(img_f)
            prep_png = eff_work / f"page_{p_idx:03d}_clean.png"
            prep = preprocess_document_image(img_f, mode="handwriting", output_path=prep_png, segment_lines=True)

            crop_paths: List[Path] = []
            if prep.enhanced_image is not None:
                for l_idx, box in enumerate(prep.line_boxes, 1):
                    crop_p = eff_work / f"page_{p_idx:03d}_line_{l_idx:03d}.png"
                    prep.enhanced_image.crop(box).save(crop_p, format="PNG")
                    crop_paths.append(crop_p)

            warnings: List[str] = []
            htr_lines: List[HTRLineResult] = []
            full_text = ""
            eng_used = chosen

            if chosen == "vision_llm":
                res = vclient.analyze_image(prep_png, prompt=PROMPT_HTR_VIETNAMESE)
                if res.get("ok") and res.get("text"):
                    full_text = str(res["text"]).strip()
                    eng_used = f"vision_llm:{res.get('provider')}:{res.get('model')}"
                    for l_idx, raw_ln in enumerate(full_text.splitlines(), 1):
                        s = raw_ln.strip()
                        if not s:
                            continue
                        unc = _UNCERTAIN_TOKEN_RE.findall(s)
                        bbox = prep.line_boxes[l_idx - 1] if l_idx - 1 < len(prep.line_boxes) else (0, 0, prep.width, prep.height)
                        htr_lines.append(
                            HTRLineResult(
                                line_index=l_idx,
                                bbox=bbox,
                                text=s,
                                confidence=70.0 if unc else 90.0,
                                uncertain_tokens=unc,
                                needs_review=bool(unc),
                            )
                        )
                else:
                    warnings.append(str(res.get("error") or "Vision-LLM HTR không trả về văn bản."))

            elif chosen == "trocr" and has_python_module("transformers") and has_python_module("torch") and crop_paths:
                eng_used = f"trocr:{trocr_model}"
                decoded = _run_trocr_on_crops(crop_paths, model_name=trocr_model)
                for l_idx, ((txt, conf), box, cp) in enumerate(zip(decoded, prep.line_boxes, crop_paths), 1):
                    htr_lines.append(
                        HTRLineResult(
                            line_index=l_idx,
                            bbox=box,
                            text=txt,
                            confidence=conf,
                            needs_review=(conf < 75.0 or not txt),
                            crop_path=str(cp),
                        )
                    )
                full_text = "\n".join(x.text for x in htr_lines if x.text)

            elif chosen == "paddleocr" and has_python_module("paddleocr"):
                _, lines, eng_used = _run_paddleocr_page(prep_png, lang="vi")
                for l_idx, lb in enumerate(lines, 1):
                    htr_lines.append(
                        HTRLineResult(
                            line_index=l_idx,
                            bbox=(lb.left, lb.top, lb.right, lb.bottom),
                            text=lb.text,
                            confidence=lb.confidence,
                            needs_review=(lb.confidence < 75.0),
                        )
                    )
                full_text = "\n".join(x.text for x in htr_lines if x.text)

            elif chosen == "tesseract" and find_cli_tool("tesseract"):
                _, lines, eng_used = _run_tesseract_page(prep_png, lang="auto", psm=6)
                for l_idx, lb in enumerate(lines, 1):
                    htr_lines.append(
                        HTRLineResult(
                            line_index=l_idx,
                            bbox=(lb.left, lb.top, lb.right, lb.bottom),
                            text=lb.text,
                            confidence=lb.confidence,
                            needs_review=(lb.confidence < 75.0),
                        )
                    )
                full_text = "\n".join(x.text for x in htr_lines if x.text)

            else:
                eng_used = "review_prep"
                warnings.append(
                    f"Đã tiền xử lý vở viết tay (tẩy {prep.ruled_lines_removed} dòng kẻ, tách {len(prep.line_boxes)} dòng chữ), "
                    "nhưng chưa có động cơ HTR (`GEMINI_API_KEY`/`OPENAI_API_KEY`/`OLLAMA_HOST`, `transformers+torch` TrOCR hoặc `tesseract`)."
                )
                for l_idx, (box, cp) in enumerate(zip(prep.line_boxes, crop_paths), 1):
                    htr_lines.append(
                        HTRLineResult(
                            line_index=l_idx,
                            bbox=box,
                            text=f"[?Dòng viết tay #{l_idx} cần HTR]",
                            confidence=0.0,
                            uncertain_tokens=[f"[?Dòng viết tay #{l_idx} cần HTR]"],
                            needs_review=True,
                            crop_path=str(cp),
                        )
                    )

            review_queue = [
                {
                    "page": p_idx,
                    "line": ln.line_index,
                    "text": ln.text,
                    "confidence": ln.confidence,
                    "uncertain_tokens": ln.uncertain_tokens,
                    "bbox": list(ln.bbox),
                }
                for ln in htr_lines
                if ln.needs_review
            ]
            avg_c = round(sum(x.confidence for x in htr_lines) / len(htr_lines), 2) if htr_lines else 0.0

            page_results.append(
                HTRPageResult(
                    page_number=p_idx,
                    source_path=str(img_f),
                    engine_used=eng_used,
                    handwriting_probability=hw_prob,
                    ruled_lines_removed=prep.ruled_lines_removed,
                    lines=htr_lines,
                    full_text=full_text,
                    avg_confidence=avg_c,
                    review_queue=review_queue,
                    warnings=warnings,
                )
            )

            if len(files) > 1:
                all_blocks.append(
                    DocBlock(
                        block_type=BlockType.HEADING_2,
                        text=f"Trang viết tay {p_idx} ({img_f.name})",
                        source_page_start=p_idx,
                        source_page_end=p_idx,
                    )
                )
            if embed_page_images:
                all_blocks.append(
                    DocBlock(
                        block_type=BlockType.MEDIA,
                        source_page_start=p_idx,
                        source_page_end=p_idx,
                        media_asset=MediaAsset(
                            asset_id=f"htr_page_{p_idx}",
                            kind="handwriting",
                            source_page=p_idx,
                            image_path=str(img_f),
                            width_px=prep.width,
                            height_px=prep.height,
                            caption=f"Ảnh bản viết tay trang {p_idx}",
                        ),
                    )
                )

            for ln in htr_lines:
                if not ln.text:
                    continue
                btype = BlockType.LIST_ITEM if re.match(r"^[-•*+]\s+", ln.text) else BlockType.PARAGRAPH
                clean_t = re.sub(r"^[-•*+]\s+", "", ln.text) if btype == BlockType.LIST_ITEM else ln.text
                all_blocks.append(
                    DocBlock(
                        block_type=btype,
                        text=clean_t,
                        source_page_start=p_idx,
                        source_page_end=p_idx,
                        confidence_avg=ln.confidence,
                        needs_review=ln.needs_review,
                        review_reason=("Chứa từ viết tay nghi ngờ cần rà soát" if ln.uncertain_tokens else ("Độ tin cậy HTR thấp" if ln.needs_review else "")),
                    )
                )

        doc = CanonicalDocument(
            metadata=DocumentMetadata(
                title=title or f"Bản số hóa chữ viết tay — {p.stem}",
                source_path=str(p),
                source_type="handwriting_htr",
                pipeline_used=f"htr:{page_results[0].engine_used if page_results else chosen}",
                extra={"total_review_items": sum(len(r.review_queue) for r in page_results)},
            ),
            blocks=all_blocks,
        )
        doc, _ = normalize_document(doc, mode="htr")
        return doc, page_results
    finally:
        if cleanup_tmp:
            shutil.rmtree(eff_work, ignore_errors=True)


def extract_review_queue(doc: CanonicalDocument, *, confidence_threshold: float = 75.0) -> List[Dict[str, Any]]:
    """Trích xuất toàn bộ danh sách khối cần hậu kiểm (`needs_review`, từ mờ `[?...]`, hoặc độ tin cậy thấp)."""
    queue: List[Dict[str, Any]] = []
    for idx, blk in enumerate(doc.blocks):
        txt = blk.plain_text()
        uncertain = _UNCERTAIN_TOKEN_RE.findall(txt)
        if blk.needs_review or uncertain or blk.confidence_avg < confidence_threshold:
            queue.append(
                {
                    "block_index": idx,
                    "block_type": blk.block_type,
                    "page": blk.source_page_start,
                    "text": txt,
                    "confidence": round(float(blk.confidence_avg), 2),
                    "uncertain_tokens": uncertain,
                    "needs_review": bool(blk.needs_review or uncertain or blk.confidence_avg < confidence_threshold),
                    "review_reason": blk.review_reason
                    or ("Chứa từ mờ cần rà soát" if uncertain else f"Độ tin cậy thấp ({blk.confidence_avg:.1f}%)"),
                }
            )
    return queue


def apply_review_corrections(
    doc: CanonicalDocument,
    corrections: Any,
    *,
    lexicon: Optional[Any] = None,
    learn_lexicon: bool = True,
    re_normalize: bool = False,
) -> Dict[str, Any]:
    """Áp dụng bản chỉnh sửa hậu kiểm từ người dùng vào `CanonicalDocument` và tự học vào `PersonalLexicon`.

    `corrections` chấp nhận:
    - `dict`: `{block_index: new_text}` (chấp nhận cả khóa chuỗi `"3"` hoặc số `3`)
    - `list`: `[{"block_index": 3, "text": "văn bản đã sửa", "resolved": True}, ...]`
    """
    from karius_academic_system.studio.core.normalizer import PersonalLexicon

    items: List[Tuple[int, str, bool]] = []
    if isinstance(corrections, dict):
        for k, v in corrections.items():
            try:
                items.append((int(k), str(v), True))
            except (TypeError, ValueError):
                continue
    elif isinstance(corrections, list):
        for entry in corrections:
            if not isinstance(entry, dict):
                continue
            raw_idx = entry.get("block_index")
            if raw_idx is None:
                continue
            try:
                b_idx = int(raw_idx)
            except (TypeError, ValueError):
                continue
            items.append((b_idx, str(entry.get("text") or ""), bool(entry.get("resolved", True))))

    eff_lex: Optional[PersonalLexicon] = None
    if learn_lexicon:
        eff_lex = lexicon if isinstance(lexicon, PersonalLexicon) else PersonalLexicon()

    applied = 0
    learned = 0
    skipped = 0
    for b_idx, new_txt, resolved in items:
        if b_idx < 0 or b_idx >= len(doc.blocks):
            skipped += 1
            continue
        blk = doc.blocks[b_idx]
        old_txt = blk.plain_text()
        cleaned = new_txt.strip()
        if cleaned:
            blk.text = cleaned
            blk.runs = []
            if eff_lex is not None and old_txt != cleaned:
                learned += eff_lex.learn_from_review_pair(old_txt, cleaned, save=False)
        still_uncertain = bool(_UNCERTAIN_TOKEN_RE.search(blk.plain_text()))
        if resolved and not still_uncertain:
            blk.needs_review = False
            blk.review_reason = ""
            blk.confidence_avg = 100.0
        else:
            blk.needs_review = True
        applied += 1

    if eff_lex is not None and learned > 0:
        eff_lex.save()

    if re_normalize:
        normalize_document(doc, mode="htr", lexicon=eff_lex)

    remaining = extract_review_queue(doc)
    doc.metadata.extra["total_review_items"] = len(remaining)
    return {
        "applied": applied,
        "skipped": skipped,
        "lexicon_learned": learned,
        "remaining_review_items": len(remaining),
        "review_queue": remaining,
    }

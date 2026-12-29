"""Handwritten Text Recognition (HTR) Engine (`studio/vision/htr.py`).

Specialized pipeline for handwritten notebooks, manuscripts, forms, and Vietnamese/English notes:
1. Estimate handwriting probability (`estimate_handwriting_probability`) from ink color, ruled lines, and stroke variance.
2. Preprocess handwritten pages (shadow removal, ruled-line suppression, ink contrast enhancement).
3. Segment handwritten lines into crop regions.
4. Route across engines: `vision_llm`, `trocr`, `paddleocr`, `tesseract`, or `review_prep` fallback.
5. Flag uncertain `[?token]` spans and low-confidence lines into `review_queue` with `PersonalLexicon` feedback loop.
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
_IMAGE_EXTS = frozenset({".png", ".jpg", ".jpeg", ".tif", ".tiff", ".webp", ".bmp"})


@dataclass
class HTRLineResult:
    """Recognition result for a single handwritten line."""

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
    """Complete HTR page result including review queue for uncertain tokens."""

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
    """Estimate probability (0.0 .. 1.0) that an image contains handwriting."""
    if not has_python_module("PIL"):
        return 0.5
    from PIL import Image  # type: ignore

    with Image.open(image_path) as raw:
        im = raw.convert("RGB")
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
                if (r * 299 + g * 587 + b * 114) // 1000 < 170:
                    dark_px += 1
                    rc += 1
                    if b - r >= 22 and b > 60:
                        blue_ink_px += 1
            row_dark_counts.append(rc)

    score = 0.25
    if dark_px > 20:
        blue_ratio = blue_ink_px / float(dark_px)
        score += 0.45 if blue_ratio >= 0.12 else (0.25 if blue_ratio >= 0.04 else 0.0)

    if sum(1 for c in row_dark_counts if c > w * 0.52) >= 4:
        score += 0.22

    active = [c for c in row_dark_counts if c > max(2, int(w * 0.015))]
    if len(active) >= 10:
        mean_a = sum(active) / float(len(active))
        var_a = sum((c - mean_a) ** 2 for c in active) / float(len(active))
        if (var_a ** 0.5) / max(1.0, mean_a) > 0.55:
            score += 0.15

    return round(min(0.99, max(0.05, score)), 3)


def _run_trocr_on_crops(
    crop_paths: List[Path], model_name: str = "microsoft/trocr-base-handwritten"
) -> List[Tuple[str, float]]:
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


def _select_htr_engine(engine: str, vclient: VisionLLMClient) -> str:
    chosen = engine.lower().strip()
    if chosen != "auto":
        return chosen
    if vclient.is_configured():
        return "vision_llm"
    if has_python_module("transformers") and has_python_module("torch"):
        return "trocr"
    if has_python_module("paddleocr"):
        return "paddleocr"
    if find_cli_tool("tesseract"):
        return "tesseract"
    return "review_prep"


def _crop_page_lines(prep: Any, eff_work: Path, p_idx: int) -> List[Path]:
    crop_paths: List[Path] = []
    if prep.enhanced_image is None:
        return crop_paths
    for l_idx, box in enumerate(prep.line_boxes, 1):
        crop_p = eff_work / f"page_{p_idx:03d}_line_{l_idx:03d}.png"
        prep.enhanced_image.crop(box).save(crop_p, format="PNG")
        crop_paths.append(crop_p)
    return crop_paths


def _run_vision_llm_lines(prep: Any, prep_png: Path, vclient: VisionLLMClient) -> Tuple[List[HTRLineResult], str, str, List[str]]:
    res = vclient.analyze_image(prep_png, prompt=PROMPT_HTR_VIETNAMESE)
    if not (res.get("ok") and res.get("text")):
        return [], "", "vision_llm", [str(res.get("error") or "Vision-LLM HTR returned no text.")]
    full_text = str(res["text"]).strip()
    eng_used = f"vision_llm:{res.get('provider')}:{res.get('model')}"
    lines: List[HTRLineResult] = []
    for l_idx, raw_ln in enumerate(full_text.splitlines(), 1):
        s = raw_ln.strip()
        if not s:
            continue
        unc = _UNCERTAIN_TOKEN_RE.findall(s)
        bbox = prep.line_boxes[l_idx - 1] if l_idx - 1 < len(prep.line_boxes) else (0, 0, prep.width, prep.height)
        lines.append(
            HTRLineResult(
                line_index=l_idx,
                bbox=bbox,
                text=s,
                confidence=70.0 if unc else 90.0,
                uncertain_tokens=unc,
                needs_review=bool(unc),
            )
        )
    return lines, full_text, eng_used, []


def _recognize_page_lines(
    chosen: str,
    prep: Any,
    prep_png: Path,
    crop_paths: List[Path],
    vclient: VisionLLMClient,
    trocr_model: str,
) -> Tuple[List[HTRLineResult], str, str, List[str]]:
    if chosen == "vision_llm":
        return _run_vision_llm_lines(prep, prep_png, vclient)
    if chosen == "trocr" and has_python_module("transformers") and has_python_module("torch") and crop_paths:
        decoded = _run_trocr_on_crops(crop_paths, model_name=trocr_model)
        lines = [
            HTRLineResult(
                line_index=l_idx,
                bbox=box,
                text=txt,
                confidence=conf,
                needs_review=(conf < 75.0 or not txt),
                crop_path=str(cp),
            )
            for l_idx, ((txt, conf), box, cp) in enumerate(zip(decoded, prep.line_boxes, crop_paths, strict=False), 1)
        ]
        return lines, "\n".join(x.text for x in lines if x.text), f"trocr:{trocr_model}", []
    if chosen == "paddleocr" and has_python_module("paddleocr"):
        _, ocr_lines, eng_used = _run_paddleocr_page(prep_png, lang="vi")
        lines = [
            HTRLineResult(
                line_index=l_idx,
                bbox=(lb.left, lb.top, lb.right, lb.bottom),
                text=lb.text,
                confidence=lb.confidence,
                needs_review=(lb.confidence < 75.0),
            )
            for l_idx, lb in enumerate(ocr_lines, 1)
        ]
        return lines, "\n".join(x.text for x in lines if x.text), eng_used, []
    if chosen == "tesseract" and find_cli_tool("tesseract"):
        _, ocr_lines, eng_used = _run_tesseract_page(prep_png, lang="auto", psm=6)
        lines = [
            HTRLineResult(
                line_index=l_idx,
                bbox=(lb.left, lb.top, lb.right, lb.bottom),
                text=lb.text,
                confidence=lb.confidence,
                needs_review=(lb.confidence < 75.0),
            )
            for l_idx, lb in enumerate(ocr_lines, 1)
        ]
        return lines, "\n".join(x.text for x in lines if x.text), eng_used, []

    warnings = [
        f"Preprocessed handwriting page (removed {prep.ruled_lines_removed} ruled lines, segmented {len(prep.line_boxes)} lines), "
        "but no HTR engine is configured (`GEMINI_API_KEY`/`OPENAI_API_KEY`/`OLLAMA_HOST`, `transformers+torch` TrOCR, or `tesseract`)."
    ]
    lines = [
        HTRLineResult(
            line_index=l_idx,
            bbox=box,
            text=f"[?Dòng viết tay #{l_idx} cần HTR]",
            confidence=0.0,
            uncertain_tokens=[f"[?Dòng viết tay #{l_idx} cần HTR]"],
            needs_review=True,
            crop_path=str(cp),
        )
        for l_idx, (box, cp) in enumerate(zip(prep.line_boxes, crop_paths, strict=False), 1)
    ]
    return lines, "", "review_prep", warnings


def _append_page_blocks(
    all_blocks: List[DocBlock],
    *,
    p_idx: int,
    img_f: Path,
    prep: Any,
    htr_lines: List[HTRLineResult],
    multi_page: bool,
    embed_page_images: bool,
) -> None:
    if multi_page:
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
        is_list = bool(re.match(r"^[-•*+]\s+", ln.text))
        clean_t = re.sub(r"^[-•*+]\s+", "", ln.text) if is_list else ln.text
        reason = (
            "Chứa từ viết tay nghi ngờ cần rà soát"
            if ln.uncertain_tokens
            else ("Độ tin cậy HTR thấp" if ln.needs_review else "")
        )
        all_blocks.append(
            DocBlock(
                block_type=BlockType.LIST_ITEM if is_list else BlockType.PARAGRAPH,
                text=clean_t,
                source_page_start=p_idx,
                source_page_end=p_idx,
                confidence_avg=ln.confidence,
                needs_review=ln.needs_review,
                review_reason=reason,
            )
        )


def recognize_handwriting(
    source_path: Path,
    *,
    title: str = "",
    engine: str = "auto",
    trocr_model: str = "microsoft/trocr-base-handwritten",
    work_dir: Optional[Path] = None,
    embed_page_images: bool = False,
    vision_client: Optional[VisionLLMClient] = None,
) -> Tuple[CanonicalDocument, List[HTRPageResult]]:
    """Recognize handwriting from one image or a folder of notebook pages into `CanonicalDocument` + HTR report."""
    p = Path(source_path).resolve()
    files = sorted(f for f in p.iterdir() if f.is_file() and f.suffix.lower() in _IMAGE_EXTS) if p.is_dir() else [p]
    vclient = vision_client or VisionLLMClient()
    chosen = _select_htr_engine(engine, vclient)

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
            crop_paths = _crop_page_lines(prep, eff_work, p_idx)
            htr_lines, full_text, eng_used, warnings = _recognize_page_lines(
                chosen, prep, prep_png, crop_paths, vclient, trocr_model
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
            _append_page_blocks(
                all_blocks,
                p_idx=p_idx,
                img_f=img_f,
                prep=prep,
                htr_lines=htr_lines,
                multi_page=len(files) > 1,
                embed_page_images=embed_page_images,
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
    """Extract all blocks requiring human review (`needs_review`, `[?...]` tokens, or low confidence)."""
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
                    "needs_review": True,
                    "review_reason": blk.review_reason
                    or ("Chứa từ mờ cần rà soát" if uncertain else f"Độ tin cậy thấp ({blk.confidence_avg:.1f}%)"),
                }
            )
    return queue


def _parse_correction_items(corrections: Any) -> List[Tuple[int, str, bool]]:
    items: List[Tuple[int, str, bool]] = []
    if isinstance(corrections, dict):
        for k, v in corrections.items():
            try:
                items.append((int(k), str(v), True))
            except (TypeError, ValueError):
                continue
    elif isinstance(corrections, list):
        for entry in corrections:
            if not isinstance(entry, dict) or entry.get("block_index") is None:
                continue
            try:
                b_idx = int(entry["block_index"])
            except (TypeError, ValueError):
                continue
            items.append((b_idx, str(entry.get("text") or ""), bool(entry.get("resolved", True))))
    return items


def apply_review_corrections(
    doc: CanonicalDocument,
    corrections: Any,
    *,
    lexicon: Optional[Any] = None,
    learn_lexicon: bool = True,
    re_normalize: bool = False,
) -> Dict[str, Any]:
    """Apply user review corrections to `CanonicalDocument` and learn pairs into `PersonalLexicon`."""
    from karius_academic_system.studio.core.normalizer import PersonalLexicon

    eff_lex: Optional[PersonalLexicon] = None
    if learn_lexicon:
        eff_lex = lexicon if isinstance(lexicon, PersonalLexicon) else PersonalLexicon()

    applied = learned = skipped = 0
    for b_idx, new_txt, resolved in _parse_correction_items(corrections):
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

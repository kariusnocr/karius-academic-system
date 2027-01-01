"""Confidence-Gated Hybrid Perception Engine for KAS Digitizer Studio (R2 / ADR-016).

Implements the 3-tier cascading perception architecture validated by the R0 baseline:
  - Tier 0 (`tier0_digital`): AGPL-free PDF text layer extraction + legacy TCVN3 detection.
  - Tier 1 (`tier1_local_ocr`): Local OCR/HTR with Vietnamese diacritic ratio & confidence scoring
    plus non-verbal media region classification (preserving original provenance).
  - Tier 2 (`tier2_vlm_crop_escalation`): Targeted crop-level Vision-LLM escalation ONLY when
    confidence < tau (default 0.78), vi_diacritic_ratio < 0.16 (e.g. handwritten takenotes),
    or complex equations/tables are detected — strictly gated by Zero-Silent-Egress (ADR-004).
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from karius_academic_system.studio.vision.vision_llm import (
    PROMPT_HTR_VIETNAMESE,
    PROMPT_OCR_ACADEMIC,
    VisionLLMClient,
    VisionLLMConfig,
)

_VI_DIACRITIC_RE = re.compile(
    r"[àáạảãâầấậẩẫăằắặẳẵèéẹẻẽêềếệểễìíịỉĩòóọỏõôồốộổỗơờớợởỡùúụủũưừứựửữỳýỵỷỹđ"
    r"ÀÁẠẢÃÂẦẤẬẨẪĂẰẮẶẲẴÈÉẸẺẼÊỀẾỆỂỄÌÍỊỈĨÒÓỌỎÕÔỒỐỘỔỖƠỜỚỢỞỠÙÚỤỦŨƯỪỨỰỬỮỲÝỴỶỸĐ]"
)
_FORMULA_CUE_RE = re.compile(r"(?:\\(?:frac|int|sum|sqrt|lim|alpha|beta)|[∫∑√∞≠≤≥±×÷∂∇]|(?:\b[fFgG]\(x\)\s*=))")
_TCVN3_CHAR_MAP: Dict[str, str] = {
    "µ": "à",
    "¸": "á",
    "¶": "ả",
    "·": "ã",
    "¹": "ạ",
    "¨": "ă",
    "»": "ằ",
    "¾": "ắ",
    "¼": "ẳ",
    "½": "ẵ",
    "Æ": "ặ",
    "©": "â",
    "Ç": "ầ",
    "Ê": "ấ",
    "È": "ẩ",
    "É": "ẫ",
    "Ë": "ậ",
    "®": "đ",
    "§": "Đ",
    "Ì": "è",
    "Ð": "é",
    "Î": "ẻ",
    "Ï": "ẽ",
    "Ñ": "ẹ",
    "ª": "ê",
    "Ò": "ề",
    "Õ": "ế",
    "Ó": "ể",
    "Ô": "ễ",
    "Ö": "ệ",
    "×": "ì",
    "Ý": "í",
    "Ø": "ỉ",
    "Ü": "ĩ",
    "Þ": "ị",
    "ß": "ò",
    "ã": "ó",
    "á": "ỏ",
    "â": "õ",
    "ä": "ọ",
    "«": "ô",
    "å": "ồ",
    "è": "ố",
    "æ": "ổ",
    "ç": "ỗ",
    "é": "ộ",
    "¬": "ơ",
    "ê": "ờ",
    "í": "ớ",
    "ë": "ở",
    "ì": "ỡ",
    "î": "ợ",
    "ï": "ù",
    "ó": "ú",
    "ñ": "ủ",
    "ò": "ũ",
    "ô": "ụ",
    "­": "ư",
    "õ": "ừ",
    "ø": "ứ",
    "ö": "ử",
    "÷": "ữ",
    "ù": "ự",
    "ú": "ỳ",
    "ý": "ý",
    "û": "ỷ",
    "ü": "ỹ",
    "þ": "ỵ",
}
_TCVN3_SUSPECT_RE = re.compile(r"[µ¸¶·¹¨»¾¼½Æ©ÇÊÈÉË®§ÌÐÎÏÑªÒÕÓÔÖ×ÝØÜÞßãáâä«åèæçé¬êíëìîïóñòôõøö÷ùúýûüþ]")


def compute_vietnamese_diacritic_ratio(text: str) -> float:
    letters = [ch for ch in text if ch.isalpha()]
    if not letters:
        return 0.0
    return round(len(_VI_DIACRITIC_RE.findall(text)) / len(letters), 4)


def detect_and_convert_tcvn3(text: str) -> Tuple[str, bool]:
    """Detect legacy TCVN3/ABC Vietnamese encoding anomalies and convert to Unicode NFC."""
    if not text or len(text) < 24:
        return unicodedata.normalize("NFC", text), False
    vi_ratio = compute_vietnamese_diacritic_ratio(text)
    suspect_hits = len(_TCVN3_SUSPECT_RE.findall(text))
    if vi_ratio >= 0.10 or suspect_hits < max(4, int(len(text) * 0.03)):
        return unicodedata.normalize("NFC", text), False
    converted = "".join(_TCVN3_CHAR_MAP.get(ch, ch) for ch in text)
    converted_nfc = unicodedata.normalize("NFC", converted)
    if compute_vietnamese_diacritic_ratio(converted_nfc) > vi_ratio + 0.05:
        return converted_nfc, True
    return unicodedata.normalize("NFC", text), False


@dataclass
class PerceptionThresholds:
    """Empirical R0/R2 thresholds governing local-first vs targeted VLM escalation."""

    min_confidence: float = 0.78
    min_vi_diacritic_ratio: float = 0.16
    min_chars_for_vi_check: int = 40
    handwriting_prob_threshold: float = 0.55
    escalate_equations: bool = True
    escalate_complex_tables: bool = True


@dataclass
class PerceptionRegion:
    """A single page, crop, or block evaluated by the Confidence-Gated Router."""

    region_id: str
    page_index: int
    text: str
    confidence: float  # normalized 0.0 .. 1.0
    source_tier: str = "tier1_local_ocr"  # tier0_digital | tier1_local_ocr | tier2_vlm_crop
    bbox: Optional[List[float]] = None  # [x0, y0, x1, y1]
    crop_path: Optional[str] = None
    handwriting_probability: float = 0.0
    has_complex_table: bool = False
    media_kind: str = "text"  # text | handwriting | equation | table_image | chart | diagram | figure
    language: str = "vi"
    provenance_preserved: bool = True

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class EscalationDecision:
    region_id: str
    should_escalate: bool
    reasons: List[str] = field(default_factory=list)
    recommended_prompt_kind: str = "ocr_academic"  # ocr_academic | htr_vietnamese | media_analysis
    estimated_crop_tokens: int = 0
    vi_diacritic_ratio: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class HybridPerceptionReport:
    total_regions: int
    tier0_kept: int
    tier1_kept: int
    escalated_count: int
    flagged_offline_count: int
    escalation_rate: float
    full_page_vlm_tokens_baseline: int
    actual_vlm_tokens_used: int
    vision_token_savings_ratio: float
    tcvn3_conversions: int = 0
    decisions: List[EscalationDecision] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "total_regions": self.total_regions,
            "tier0_kept": self.tier0_kept,
            "tier1_kept": self.tier1_kept,
            "escalated_count": self.escalated_count,
            "flagged_offline_count": self.flagged_offline_count,
            "escalation_rate": round(self.escalation_rate, 4),
            "full_page_vlm_tokens_baseline": self.full_page_vlm_tokens_baseline,
            "actual_vlm_tokens_used": self.actual_vlm_tokens_used,
            "vision_token_savings_ratio": round(self.vision_token_savings_ratio, 4),
            "tcvn3_conversions": self.tcvn3_conversions,
            "decisions": [d.to_dict() for d in self.decisions],
            "warnings": list(self.warnings),
        }


def classify_non_verbal_media(
    *,
    width: int,
    height: int,
    ocr_chars: int,
    handwriting_prob: float = 0.0,
    has_grid_lines: bool = False,
    caption_hint: str = "",
) -> str:
    """Classify non-verbal visual regions so original provenance images are kept alongside structured extraction."""
    low_cap = caption_hint.lower()
    if any(k in low_cap for k in ("biểu đồ", "chart", "đồ thị", "graph", "histogram")):
        return "chart"
    if any(k in low_cap for k in ("sơ đồ", "diagram", "lưu đồ", "flowchart", "mind map", "kiến trúc")):
        return "diagram"
    if has_grid_lines or any(k in low_cap for k in ("bảng", "table")):
        return "table_image"
    if handwriting_prob >= 0.55:
        return "handwriting"
    area = max(1, width * height)
    text_density = ocr_chars / (area / 10000.0)
    if text_density < 0.8:
        return "figure"
    return "text"


def _evaluate_tier0_escalation(
    region: PerceptionRegion,
    th: PerceptionThresholds,
    txt: str,
    vi_ratio: float,
) -> EscalationDecision:
    reasons: List[str] = []
    if th.escalate_equations and _FORMULA_CUE_RE.search(txt) and region.confidence < th.min_confidence:
        reasons.append("equation_low_conf")
    if th.escalate_complex_tables and region.has_complex_table and region.confidence < th.min_confidence:
        reasons.append("complex_table_low_conf")
    return EscalationDecision(
        region_id=region.region_id,
        should_escalate=bool(reasons),
        reasons=reasons,
        recommended_prompt_kind="ocr_academic",
        estimated_crop_tokens=320 if reasons else 0,
        vi_diacritic_ratio=vi_ratio,
    )


def evaluate_region_escalation(
    region: PerceptionRegion,
    *,
    thresholds: Optional[PerceptionThresholds] = None,
) -> EscalationDecision:
    """Decide deterministically whether a region requires Tier-2 targeted VLM crop escalation."""
    th = thresholds or PerceptionThresholds()
    txt = (region.text or "").strip()
    vi_ratio = compute_vietnamese_diacritic_ratio(txt)

    # Clean Tier-0 digital text stays at 0 vision tokens unless it contains broken equations/tables.
    if region.source_tier == "tier0_digital":
        return _evaluate_tier0_escalation(region, th, txt, vi_ratio)

    reasons: List[str] = []
    if region.confidence < th.min_confidence:
        reasons.append(f"low_confidence({region.confidence:.2f}<{th.min_confidence:.2f})")

    if (
        region.language.lower().startswith("vi")
        and len(txt) >= th.min_chars_for_vi_check
        and vi_ratio < th.min_vi_diacritic_ratio
    ):
        reasons.append(f"low_vi_diacritics({vi_ratio:.3f}<{th.min_vi_diacritic_ratio:.2f})")

    if region.handwriting_probability >= th.handwriting_prob_threshold or region.media_kind == "handwriting":
        reasons.append(f"handwriting_detected({region.handwriting_probability:.2f})")

    if th.escalate_equations and (region.media_kind == "equation" or _FORMULA_CUE_RE.search(txt)) and region.confidence < 0.90:
        reasons.append("equation_region")

    if th.escalate_complex_tables and (region.has_complex_table or region.media_kind == "table_image"):
        reasons.append("complex_table_region")

    if region.media_kind in {"chart", "diagram"}:
        reasons.append(f"non_verbal_{region.media_kind}")

    prompt_kind = "htr_vietnamese" if any("handwriting" in r for r in reasons) else (
        "media_analysis" if region.media_kind in {"chart", "diagram"} else "ocr_academic"
    )
    # Crop-level VLM escalation costs ~280-420 tokens vs ~900 tokens for sending an entire scanned page.
    crop_tokens = (420 if region.media_kind in {"handwriting", "chart", "diagram"} else 300) if reasons else 0

    return EscalationDecision(
        region_id=region.region_id,
        should_escalate=bool(reasons),
        reasons=reasons,
        recommended_prompt_kind=prompt_kind,
        estimated_crop_tokens=crop_tokens,
        vi_diacritic_ratio=vi_ratio,
    )


def run_confidence_gated_perception(
    regions: Sequence[PerceptionRegion],
    *,
    thresholds: Optional[PerceptionThresholds] = None,
    allow_cloud_egress: bool = False,
    vision_client: Optional[VisionLLMClient] = None,
    crop_resolver: Optional[Callable[[PerceptionRegion], Optional[Path]]] = None,
    full_page_vlm_cost_per_region: int = 900,
) -> Tuple[List[PerceptionRegion], HybridPerceptionReport]:
    """Execute Tier-0/1/2 Confidence-Gated Perception with Zero-Silent-Egress enforcement."""
    th = thresholds or PerceptionThresholds()
    client = vision_client or VisionLLMClient(VisionLLMConfig(provider="auto", allow_cloud_egress=allow_cloud_egress))
    can_call_vlm = client.is_configured()

    updated: List[PerceptionRegion] = []
    decisions: List[EscalationDecision] = []
    warnings: List[str] = []

    tier0_kept = 0
    tier1_kept = 0
    escalated_count = 0
    flagged_offline = 0
    actual_vlm_tokens = 0
    tcvn3_conversions = 0

    for reg in regions:
        norm_text, converted = detect_and_convert_tcvn3(reg.text)
        if converted:
            tcvn3_conversions += 1
        cur = PerceptionRegion(**{**reg.to_dict(), "text": norm_text})
        dec = evaluate_region_escalation(cur, thresholds=th)
        decisions.append(dec)

        if not dec.should_escalate:
            if cur.source_tier == "tier0_digital":
                tier0_kept += 1
            else:
                tier1_kept += 1
            updated.append(cur)
            continue

        # Escalation needed: resolve crop image & verify egress/provider permission.
        crop_file: Optional[Path] = None
        if crop_resolver is not None:
            crop_file = crop_resolver(cur)
        elif cur.crop_path:
            p = Path(cur.crop_path)
            if p.is_file():
                crop_file = p

        if can_call_vlm and crop_file is not None and crop_file.is_file():
            prompt = PROMPT_HTR_VIETNAMESE if dec.recommended_prompt_kind == "htr_vietnamese" else PROMPT_OCR_ACADEMIC
            res = client.analyze_image(crop_file, prompt=prompt)
            if res.get("ok") and str(res.get("text") or "").strip():
                cur.text = unicodedata.normalize("NFC", str(res["text"]).strip())
                cur.source_tier = "tier2_vlm_crop"
                cur.confidence = max(cur.confidence, 0.93)
                escalated_count += 1
                actual_vlm_tokens += dec.estimated_crop_tokens
                updated.append(cur)
                continue
            warnings.append(f"Region {cur.region_id}: VLM escalation fallback ({res.get('error', 'empty')})")

        flagged_offline += 1
        if not can_call_vlm and not allow_cloud_egress:
            warnings.append(
                f"Region {cur.region_id} flagged for review ({', '.join(dec.reasons)}); "
                "VLM cloud escalation blocked by Zero-Silent-Egress default."
            )
        updated.append(cur)

    total = len(regions)
    baseline_tokens = max(1, total * full_page_vlm_cost_per_region)
    savings = max(0.0, 1.0 - (actual_vlm_tokens / baseline_tokens)) if total > 0 else 1.0
    esc_rate = (escalated_count / total) if total > 0 else 0.0

    report = HybridPerceptionReport(
        total_regions=total,
        tier0_kept=tier0_kept,
        tier1_kept=tier1_kept,
        escalated_count=escalated_count,
        flagged_offline_count=flagged_offline,
        escalation_rate=esc_rate,
        full_page_vlm_tokens_baseline=total * full_page_vlm_cost_per_region,
        actual_vlm_tokens_used=actual_vlm_tokens,
        vision_token_savings_ratio=savings,
        tcvn3_conversions=tcvn3_conversions,
        decisions=decisions,
        warnings=warnings,
    )
    return updated, report

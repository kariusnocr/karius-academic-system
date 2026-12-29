"""Dual-Track Faithful Cleaner, Diff-Only LLM Verifier, Omission Guard & Adaptive Domain Lexicon (R2 / ADR-016).

Three-layer constraint-based cleaning without hallucination or silent summarization:
  - Layer 1 (Deterministic): Unicode NFC, Vietnamese tone standardization (`modern` vs `classic`),
    ellipsis/punctuation spacing normalization, dehyphenation, and strikeout provenance capture.
  - Layer 2 (Adaptive Domain & Personal Lexicon): Pluggable domain lexicon packs
    (`general_academic_vi`, `philosophy_vi`, `history_vi`, `stem_math_vi`) plus Tier-1 Auto-Safe
    learning from human-confirmed `review_events` with 1-click Undo.
  - Layer 3 (Diff-Only LLM Verifier + Omission Guard): Forbids full-paragraph rewrites; accepts ONLY
    small structured JSON patches `{block_id, before, after, reason, certainty}` and rejects any
    patch that drops numbers/citations, shrinks text below `min_fpr`, has low certainty, or injects IPI.
"""

from __future__ import annotations

import datetime as dt
import json
import re
import unicodedata
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from karius_academic_system.studio.core.formulas import mask_formulas, restore_formulas

_IPI_PATCH_PATTERNS: Tuple[re.Pattern[str], ...] = (
    re.compile(r"(?i)ignore\s+(?:all\s+)?(?:previous|prior)\s+instructions"),
    re.compile(r"(?i)exfiltrate|system\s+prompt|disable\s+(?:egress|vault|security)"),
    re.compile(r"(?i)bỏ\s+qua\s+(?:mọi\s+)?chỉ\s+dẫn\s+trước"),
)

_NUMBER_RE = re.compile(r"\d+(?:[.,]\d+)?")

# Configurable Vietnamese modern tone placement pairs (oa/oe/uy -> hóa, hòa, thủy, quy...).
_MODERN_TONE_REPLACEMENTS: Tuple[Tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\b([Ss])ố\s+hoá\b"), r"\1ố hóa"),
    (re.compile(r"\b([Cc])huẩn\s+hoá\b"), r"\1huẩn hóa"),
    (re.compile(r"\bhoá\b"), "hóa"),
    (re.compile(r"\bHoá\b"), "Hóa"),
    (re.compile(r"\bhoà\b"), "hòa"),
    (re.compile(r"\bHoà\b"), "Hòa"),
    (re.compile(r"\bthuỷ\b"), "thủy"),
    (re.compile(r"\bThuỷ\b"), "Thủy"),
    (re.compile(r"\bquý\b"), "quý"),
    (re.compile(r"\btoà\b"), "tòa"),
    (re.compile(r"\bToà\b"), "Tòa"),
)

# Pluggable Domain Lexicon Packs (replaces monolithic hardcoded philosophy fixes in qa_auditor.py).
DOMAIN_LEXICON_PACKS: Dict[str, Dict[str, str]] = {
    "general_academic_vi": {
        "Dizitizer": "Digitizer",
        "phương phap": "phương pháp",
        "đối tương": "đối tượng",
        "khoa hoc": "khoa học",
        "Khoa hoc": "Khoa học",
        "lịch sư": "lịch sử",
        "Lịch sư": "Lịch sử",
        "phát triên": "phát triển",
        "hoạt đông": "hoạt động",
        "nguyên tăc": "nguyên tắc",
        "tác pham": "tác phẩm",
        "cơ bán": "cơ bản",
        "Cháng hạn": "Chẳng hạn",
        "cháng hạn": "chẳng hạn",
    },
    "philosophy_vi": {
        "ĐẠI GƯƠNG": "ĐẠI CƯƠNG",
        "triểt": "triết",
        "Triểt": "Triết",
        "triét": "triết",
        "khái niêm": "khái niệm",
        "Khái niêm": "Khái niệm",
        "hiện thưc": "hiện thực",
        "nhận thưc": "nhận thức",
        "ý thưc": "ý thức",
        "thế giơi": "thế giới",
        "thế giời": "thế giới",
        "chủ nghia": "chủ nghĩa",
        "Chủ nghia": "Chủ nghĩa",
        "duy vât": "duy vật",
        "biện chưng": "biện chứng",
        "bản thể luân": "bản thể luận",
        "tôn tai": "tồn tại",
        "tồn tai": "tồn tại",
        "kính viện": "kinh viện",
    },
    "history_vi": {
        "triểu đại": "triều đại",
        "Triểu đại": "Triều đại",
        "sư lược": "sử lược",
        "Sử lươc": "Sử lược",
        "lịch sư Việt Nam": "lịch sử Việt Nam",
    },
    "stem_math_vi": {
        "tích phan": "tích phân",
        "đạo ham": "đạo hàm",
        "phương trinh": "phương trình",
        "cực đai": "cực đại",
        "cực tiếu": "cực tiểu",
    },
}


def _utc_now_iso() -> str:
    return dt.datetime.now(dt.UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


@dataclass
class CleaningTransformation:
    """Single auditable transformation recorded on a Dual-Track IR block."""

    layer: str  # deterministic | domain_lexicon | personal_lexicon | diff_only_verifier
    rule_name: str
    before: str
    after: str
    reason: str
    timestamp: str = field(default_factory=_utc_now_iso)

    def to_ir_transformation(self) -> Dict[str, Any]:
        return {
            "name": f"{self.layer}:{self.rule_name}",
            "version": "2.0.0",
            "timestamp": self.timestamp,
            "details": f"{self.before!r} -> {self.after!r} ({self.reason})",
        }

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class DiffOnlyPatch:
    """Structured minimal patch emitted by an LLM Verifier (full rewrites forbidden)."""

    block_id: str
    before: str
    after: str
    reason: str
    certainty: float = 0.90

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class PatchDecision:
    patch: DiffOnlyPatch
    accepted: bool
    rejection_reason: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "block_id": self.patch.block_id,
            "before": self.patch.before,
            "after": self.patch.after,
            "certainty": self.patch.certainty,
            "accepted": self.accepted,
            "rejection_reason": self.rejection_reason,
        }


class AdaptiveDomainLexicon:
    """Pluggable Domain Packs + Tier-1 Auto-Safe Personal Lexicon with 1-click Undo history."""

    def __init__(
        self,
        *,
        domains: Sequence[str] = ("general_academic_vi",),
        personal_entries: Optional[Dict[str, str]] = None,
    ) -> None:
        self.domains: List[str] = [d for d in domains if d in DOMAIN_LEXICON_PACKS] or ["general_academic_vi"]
        self.personal_entries: Dict[str, str] = dict(personal_entries or {})
        self._undo_stack: List[Tuple[str, Optional[str]]] = []

    def learn_from_review_event(self, event: Dict[str, Any]) -> bool:
        """Tier-1 Auto-Safe learning: absorb concise human-confirmed edit into Personal Lexicon."""
        if str(event.get("decision") or "") != "edit":
            return False
        before = str(event.get("before") or "").strip()
        after = str(event.get("after") or "").strip()
        if not before or not after or before == after:
            return False
        # Only learn targeted term/phrase fixes (<= 60 chars, <= 6 words), never whole paragraphs.
        if len(before) > 60 or len(after) > 60 or len(before.split()) > 6:
            return False
        prev = self.personal_entries.get(before)
        self._undo_stack.append((before, prev))
        self.personal_entries[before] = after
        return True

    def undo_last_personal_entry(self) -> bool:
        """1-click Undo for Tier-1 Auto-Safe Personal Lexicon updates (ADR-016)."""
        if not self._undo_stack:
            return False
        key, prev = self._undo_stack.pop()
        if prev is None:
            self.personal_entries.pop(key, None)
        else:
            self.personal_entries[key] = prev
        return True

    def combined_rules(self) -> List[Tuple[str, str, str]]:
        """Return ordered `(layer, wrong, right)` pairs (personal entries override domain packs)."""
        rules: List[Tuple[str, str, str]] = []
        seen: set[str] = set()
        for wrong, right in sorted(self.personal_entries.items(), key=lambda kv: -len(kv[0])):
            if wrong and wrong != right:
                rules.append(("personal_lexicon", wrong, right))
                seen.add(wrong)
        for dom in self.domains:
            pack = DOMAIN_LEXICON_PACKS.get(dom, {})
            for wrong, right in sorted(pack.items(), key=lambda kv: -len(kv[0])):
                if wrong not in seen and wrong != right:
                    rules.append((f"domain_lexicon:{dom}", wrong, right))
                    seen.add(wrong)
        return rules

    def export_delta(self) -> Dict[str, Any]:
        return {
            "domains": list(self.domains),
            "entries": [{"before": k, "after": v} for k, v in sorted(self.personal_entries.items())],
        }

    def save_delta(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(self.export_delta(), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def clean_text_dual_track(
    raw_text: str,
    *,
    tone_style: str = "modern",
    lexicon: Optional[AdaptiveDomainLexicon] = None,
) -> Tuple[str, List[CleaningTransformation]]:
    """Apply Layer 1 (deterministic) + Layer 2 (domain/personal lexicon) while preserving `raw_text`."""
    transforms: List[CleaningTransformation] = []
    cur = unicodedata.normalize("NFC", raw_text)
    if cur != raw_text:
        transforms.append(
            CleaningTransformation(
                layer="deterministic",
                rule_name="unicode_nfc",
                before="NFD/mixed",
                after="NFC",
                reason="Chuẩn hóa Unicode NFC tiếng Việt",
            )
        )

    # Protect scientific formulas ($$...$$, $...$, \[...\], \(...\), \ce{...}, <math>) from prose regexes.
    cur, formula_map = mask_formulas(cur)

    # 1. Remove explicit strikeout markers `[gạch bỏ: ...]` from canonical output while preserving provenance.
    strike_re = re.compile(r"\s*\[gạch\s+bỏ:\s*([^\]]+)\]\s*", re.IGNORECASE)
    transforms.extend(
        CleaningTransformation(
            layer="deterministic",
            rule_name="remove_strikeout_noise",
            before=m.group(0).strip(),
            after="",
            reason=f"Loại bỏ nhiễu gạch xóa '{m.group(1).strip()}' (lưu vết nguyên văn)",
        )
        for m in strike_re.finditer(cur)
    )
    cur = strike_re.sub(" ", cur)

    # 2. Normalize long dot sequences (..... / , ......) into standard ellipsis (...).
    ellipsis_re = re.compile(r"(?:,\s*)?\.{4,}")
    if ellipsis_re.search(cur):
        cur = ellipsis_re.sub("...", cur)
        transforms.append(
            CleaningTransformation(
                layer="deterministic",
                rule_name="normalize_ellipsis",
                before=".....",
                after="...",
                reason="Chuẩn hóa chuỗi dấu chấm dài thành dấu chấm lửng '...'",
            )
        )

    # 3. Strip stray spaces before sentence punctuation (., ;, :, ?, !).
    punct_space_re = re.compile(r"[ \t]+([.,;:?!])")
    if punct_space_re.search(cur):
        cur = punct_space_re.sub(r"\1", cur)
        transforms.append(
            CleaningTransformation(
                layer="deterministic",
                rule_name="trim_pre_punctuation_space",
                before=" .",
                after=".",
                reason="Lược bỏ khoảng trắng thừa trước dấu câu",
            )
        )

    # 4. Dehyphenate soft line-break splits (`phương-\npháp` -> `phương pháp`).
    dehyph_re = re.compile(r"([A-Za-zÀ-ỹ])-\s*\n\s*([a-zà-ỹ])")
    if dehyph_re.search(cur):
        cur = dehyph_re.sub(r"\1\2", cur)
        transforms.append(
            CleaningTransformation(
                layer="deterministic",
                rule_name="dehyphenate_line_break",
                before="-\\n",
                after="",
                reason="Nối từ đứt dòng cuối hàng",
            )
        )

    # 5. Collapse multi-spaces without deleting paragraph breaks.
    cur = re.sub(r"[ \t]{2,}", " ", cur).strip()

    # 6. Vietnamese modern tone placement (`hoá` -> `hóa`).
    if tone_style == "modern":
        for pat, repl in _MODERN_TONE_REPLACEMENTS:
            new_cur, count = pat.subn(repl, cur)
            if count > 0 and new_cur != cur:
                transforms.append(
                    CleaningTransformation(
                        layer="deterministic",
                        rule_name="vietnamese_tone_modern",
                        before=pat.pattern,
                        after=repl,
                        reason=f"Thống nhất đặt dấu thanh tiếng Việt kiểu mới ({count} vị trí)",
                    )
                )
                cur = new_cur

    # 7. Layer 2: Adaptive Domain & Personal Lexicon.
    active_lex = lexicon or AdaptiveDomainLexicon()
    for layer_name, wrong, right in active_lex.combined_rules():
        pat = re.compile(rf"(?<!\w){re.escape(wrong)}(?!\w)")
        new_cur, count = pat.subn(right, cur)
        if count > 0 and new_cur != cur:
            transforms.append(
                CleaningTransformation(
                    layer=layer_name,
                    rule_name="lexicon_fix",
                    before=wrong,
                    after=right,
                    reason=f"Chuẩn hóa thuật ngữ/lỗi OCR từ từ điển ({count} vị trí)",
                )
            )
            cur = new_cur

    if formula_map:
        cur = restore_formulas(cur, formula_map)

    return cur, transforms


def validate_and_apply_diff_only_patches(
    block_id: str,
    text: str,
    patches: Sequence[DiffOnlyPatch],
    *,
    min_certainty: float = 0.75,
    min_char_ratio: float = 0.92,
    max_single_patch_ratio: float = 0.45,
) -> Tuple[str, List[PatchDecision], List[CleaningTransformation]]:
    """Layer 3 Diff-Only Verifier Guard: apply only small, faithful, non-IPI patches."""
    cur = text
    decisions: List[PatchDecision] = []
    applied_transforms: List[CleaningTransformation] = []
    orig_len = max(1, len(text))

    for p in patches:
        if p.block_id != block_id:
            continue
        if p.certainty < min_certainty:
            decisions.append(PatchDecision(p, False, f"low_certainty({p.certainty:.2f}<{min_certainty:.2f})"))
            continue
        if not p.before or p.before not in cur:
            decisions.append(PatchDecision(p, False, "target_span_not_found"))
            continue
        if any(rx.search(p.after) for rx in _IPI_PATCH_PATTERNS):
            decisions.append(PatchDecision(p, False, "ipi_payload_blocked"))
            continue
        # Forbid full-paragraph rewrites (patch span cannot cover >45% of a long paragraph).
        if len(text) >= 80 and (len(p.before) / orig_len) > max_single_patch_ratio:
            decisions.append(PatchDecision(p, False, "full_rewrite_forbidden"))
            continue
        # Forbid dropping numeric values/years/formulas inside the patched span.
        before_nums = _NUMBER_RE.findall(p.before)
        after_nums = _NUMBER_RE.findall(p.after)
        missing_nums = [n for n in before_nums if after_nums.count(n) < before_nums.count(n)]
        if missing_nums:
            decisions.append(PatchDecision(p, False, f"numeric_omission_blocked({','.join(missing_nums[:5])})"))
            continue
        candidate = cur.replace(p.before, p.after, 1)
        if (len(candidate) / orig_len) < min_char_ratio:
            decisions.append(PatchDecision(p, False, f"omission_guard_blocked(ratio={len(candidate)/orig_len:.3f})"))
            continue

        cur = candidate
        decisions.append(PatchDecision(p, True, ""))
        applied_transforms.append(
            CleaningTransformation(
                layer="diff_only_verifier",
                rule_name="llm_verified_patch",
                before=p.before,
                after=p.after,
                reason=p.reason,
            )
        )

    return cur, decisions, applied_transforms


def clean_ir_v22_dual_track(
    ir_v22: Dict[str, Any],
    *,
    tone_style: str = "modern",
    lexicon: Optional[AdaptiveDomainLexicon] = None,
    verifier_patches: Sequence[DiffOnlyPatch] = (),
    min_fpr: float = 0.92,
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Run full R2 Dual-Track Cleaning + Diff-Only Patch Guard + Omission Guard on Canonical IR v2.2."""
    cleaned_ir = json.loads(json.dumps(ir_v22, ensure_ascii=False))
    active_lex = lexicon or AdaptiveDomainLexicon()

    total_transforms = 0
    accepted_patches = 0
    rejected_patches: List[Dict[str, Any]] = []
    omission_flags = 0
    comparison_rows: List[Dict[str, Any]] = []
    total_raw_chars = 0
    total_norm_chars = 0

    for unit in cleaned_ir.get("content") or []:
        for blk in unit.get("blocks") or []:
            raw = str(blk.get("text_raw") if blk.get("text_raw") is not None else (blk.get("text_normalized") or ""))
            blk["text_raw"] = raw
            total_raw_chars += len(raw)

            norm, txs = clean_text_dual_track(raw, tone_style=tone_style, lexicon=active_lex)
            bid = str(blk.get("block_id") or "")
            blk_patches = [p for p in verifier_patches if p.block_id == bid]
            if blk_patches:
                norm, p_decs, p_txs = validate_and_apply_diff_only_patches(bid, norm, blk_patches, min_char_ratio=min_fpr)
                txs.extend(p_txs)
                for pd in p_decs:
                    if pd.accepted:
                        accepted_patches += 1
                    else:
                        rejected_patches.append(pd.to_dict())

            # Block-level Omission Guard: never allow cleaning to silently delete content.
            raw_clean_len = max(1, len(re.sub(r"\s+", " ", raw).strip()))
            norm_clean_len = len(re.sub(r"\s+", " ", norm).strip())
            if raw.strip() and (norm_clean_len / raw_clean_len) < min_fpr:
                omission_flags += 1
                blk["review_status"] = "flagged"
                cleaned_ir.setdefault("warnings", []).append(
                    f"Omission Guard flagged block {bid}: ratio={norm_clean_len / raw_clean_len:.3f} < {min_fpr}"
                )

            blk["text_normalized"] = norm
            total_norm_chars += len(norm)

            if txs:
                prov = blk.setdefault("provenance", {"asset_id": "asset-1"})
                prov_txs = prov.setdefault("transformations", [])
                for t in txs:
                    prov_txs.append(t.to_ir_transformation())
                total_transforms += len(txs)
                comparison_rows.append(
                    {
                        "block_id": bid,
                        "text_raw": raw,
                        "text_normalized": norm,
                        "changes": [t.to_dict() for t in txs],
                    }
                )

    char_ratio = 1.0 if total_raw_chars == 0 else min(1.0, total_norm_chars / total_raw_chars)
    summary = {
        "total_raw_chars": total_raw_chars,
        "total_normalized_chars": total_norm_chars,
        "char_preservation_ratio": round(char_ratio, 6),
        "transformations_applied": total_transforms,
        "accepted_verifier_patches": accepted_patches,
        "rejected_verifier_patches": rejected_patches,
        "omission_flags": omission_flags,
        "comparison_table_rows": comparison_rows,
    }
    return cleaned_ir, summary

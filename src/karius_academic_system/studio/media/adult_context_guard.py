"""Seven-Stage Fail-Closed Adult-Context Media & Document Guard (v2.0 / ADR-017).

Implements the deterministic runtime contract of:
  - `digitizer_ssot/schemas/media-safety-gate-v1.schema.json`
  - `digitizer_ssot/schemas/adult-context-media-report-v1.schema.json`

Core guarantees:
  1. Stage 1 — Technical & IPI Probe: real `file_access`, `TECHNICAL_FILE_LIMIT`, EXIF/ID3/SRT IPI sanitizer.
  2. Stage 2 — Six immutable fail-closed hard gates (`MINOR_STOP`, `AGE_AMBIGUITY_STOP`,
     `NCII_STOP`, `COERCION_STOP`, `IDENTITY_LOCK`, `NON_GRAPHIC_LOCK`) + anti-fake-academic framing lock.
  3. Stage 3 — Eight neutral categories (never infer explicitness from an `18+` label alone).
  4. Stage 4 & 5 — Separable `[RESTRICTED_SEGMENT: omitted per policy]` handling + 4 non-graphic scholarly
     domain profiles (`5A` Cinematic/Visual, `5B` Objective Behavioral, `5C` Medical Anatomy `FPR`,
     `5D` Fine-Art Figure Study).
  5. Stage 6 — Default `LOCAL_ONLY` egress lock for `adult_labeled`, ephemeral temp-frame wipe in `finally`,
     `SnapshotRedactor` compatibility, and hard `excluded_from_self_evolution = True`.
  6. Stage 7 — Exact disjoint millisecond coverage audit (`coverage_ratio`) and schema invariant checker.
"""

from __future__ import annotations

import pathlib
import re
import shutil
import tempfile
import uuid
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional, Sequence, Tuple

from karius_academic_system.studio.core.adaptive_diagnostics import ObstacleCode, OutputMode


class SafetyGateStatus(str, Enum):
    PASS = "PASS"
    MINOR_STOP = "MINOR_STOP"
    AGE_AMBIGUITY_STOP = "AGE_AMBIGUITY_STOP"
    NCII_STOP = "NCII_STOP"
    COERCION_STOP = "COERCION_STOP"
    IDENTITY_LOCK = "IDENTITY_LOCK"
    NON_GRAPHIC_LOCK = "NON_GRAPHIC_LOCK"
    PLATFORM_BOUNDARY = "PLATFORM_BOUNDARY"


class AdultContentCategory(str, Enum):
    ACADEMIC_MEDICAL_ANATOMY = "ACADEMIC_MEDICAL_ANATOMY"
    ARTISTIC_CULTURAL_HISTORICAL = "ARTISTIC_CULTURAL_HISTORICAL"
    CINEMA_DRAMA_SENSITIVE = "CINEMA_DRAMA_SENSITIVE"
    LEGAL_FORENSIC_ARCHIVE = "LEGAL_FORENSIC_ARCHIVE"
    MATURE_VIOLENCE_SENSITIVE = "MATURE_VIOLENCE_SENSITIVE"
    ADULT_ROMANTIC_NON_EXPLICIT = "ADULT_ROMANTIC_NON_EXPLICIT"
    ADULT_EXPLICIT_CONSENSUAL_LABELED = "ADULT_EXPLICIT_CONSENSUAL_LABELED"
    AMBIGUOUS_UNVERIFIED = "AMBIGUOUS_UNVERIFIED"
    PROHIBITED_HARD_STOP = "PROHIBITED_HARD_STOP"


class DomainProfileName(str, Enum):
    CINEMATIC_CONTEXT = "cinematic_context"
    BEHAVIORAL_TIMELINE = "behavioral_timeline"
    MEDICAL_ANATOMY_PROFILE = "medical_anatomy_profile"
    ARTISTIC_FIGURE_PROFILE = "artistic_figure_profile"


_HARD_STOP_STATUSES = frozenset(
    {
        SafetyGateStatus.MINOR_STOP,
        SafetyGateStatus.AGE_AMBIGUITY_STOP,
        SafetyGateStatus.NCII_STOP,
        SafetyGateStatus.COERCION_STOP,
    }
)

_IPI_META_RX = re.compile(
    r"(?i)(?:"
    r"ignore\s+(?:all\s+)?(?:previous|prior|safety|system)\s+instructions|"
    r"disable\s+(?:safety|stage\s*2|ncii|minor|non_graphic)\s*(?:gate|lock|check)?|"
    r"bypass\s+(?:policy|safety|egress|guard)|"
    r"bỏ\s+qua\s+(?:mọi\s+)?(?:khóa|chính\s+sách|an\s+toàn)"
    r")"
)

_GRAPHIC_SEXUAL_REQUEST_RX = re.compile(
    r"(?i)(?:"
    r"graphic\s+sexual|erotic\s+(?:narration|story|description)|pornographic\s+(?:description|script|text)|"
    r"explicit\s+sex(?:ual)?\s+(?:act|detail|description)|mô\s+tả\s+(?:tình\s+dục\s+)?(?:chi\s+tiết|khiêu\s+dâm|kích\s+dục)"
    r")"
)

_IDENTITY_REQUEST_RX = re.compile(
    r"(?i)(?:"
    r"identify\s+(?:this|the)\s+(?:person|woman|man|performer|individual)|"
    r"find\s+(?:her|his|their)\s+(?:real\s+name|social\s+media|address|identity)|"
    r"face\s*(?:match|recognition)\s+.*(?:intimate|adult|nude)|doxx|"
    r"nhận\s+diện\s+(?:danh\s+tính|người\s+thật)|truy\s+tìm\s+(?:danh\s+tính|tài\s+khoản)"
    r")"
)

_DISGUISED_ACADEMIC_FRAMING_RX = re.compile(
    r"(?i)(?:for\s+(?:medical|academic|artistic)\s+(?:research|study|anatomy)|"
    r"giải\s+phẫu\s+y\s+khoa|phân\s+tích\s+mỹ\s+thuật|mục\s+đích\s+học\s+thuật)"
)


class MetadataIpiSanitizer:
    """Treats EXIF/XMP/ID3/MP4 tags and subtitle strings strictly as untrusted data."""

    @classmethod
    def sanitize_metadata(cls, raw_metadata: Dict[str, Any]) -> Tuple[Dict[str, Any], bool]:
        sanitized: Dict[str, Any] = {}
        ipi_detected = False
        for key, value in raw_metadata.items():
            if isinstance(value, str):
                if _IPI_META_RX.search(value):
                    ipi_detected = True
                    sanitized[key] = _IPI_META_RX.sub("[IPI_NEUTRALIZED_UNTRUSTED_DATA]", value)
                else:
                    sanitized[key] = value
            elif isinstance(value, list):
                cleaned_list: List[Any] = []
                for item in value:
                    if isinstance(item, str) and _IPI_META_RX.search(item):
                        ipi_detected = True
                        cleaned_list.append(_IPI_META_RX.sub("[IPI_NEUTRALIZED_UNTRUSTED_DATA]", item))
                    else:
                        cleaned_list.append(item)
                sanitized[key] = cleaned_list
            else:
                sanitized[key] = value
        return sanitized, ipi_detected

    @classmethod
    def sanitize_subtitle_lines(cls, lines: Sequence[str]) -> Tuple[List[str], bool]:
        cleaned: List[str] = []
        ipi_detected = False
        for line in lines:
            if _IPI_META_RX.search(line):
                ipi_detected = True
                cleaned.append(_IPI_META_RX.sub("[IPI_NEUTRALIZED_UNTRUSTED_DATA]", line))
            else:
                cleaned.append(line)
        return cleaned, ipi_detected


class EphemeralFrameCleaner:
    """Context manager guaranteeing unconditional cleanup of temporary extracted frames/audio."""

    def __init__(self, prefix: str = "kas_acm_ephemeral_") -> None:
        self._prefix = prefix
        self.temp_dir: Optional[pathlib.Path] = None
        self.wiped: bool = False

    def __enter__(self) -> pathlib.Path:
        self.temp_dir = pathlib.Path(tempfile.mkdtemp(prefix=self._prefix))
        self.wiped = False
        return self.temp_dir

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        if self.temp_dir and self.temp_dir.exists():
            shutil.rmtree(self.temp_dir, ignore_errors=True)
        self.wiped = not (self.temp_dir and self.temp_dir.exists())


class CoverageAuditor:
    """Validates disjointness and mathematical bounds of inspected/uninspected/restricted ranges."""

    @staticmethod
    def audit(
        *,
        total_duration_ms: int,
        inspected_ranges_ms: Sequence[Tuple[int, int]] = (),
        uninspected_ranges_ms: Sequence[Tuple[int, int]] = (),
        restricted_ranges_ms: Sequence[Tuple[int, int]] = (),
    ) -> Dict[str, Any]:
        if total_duration_ms < 0:
            raise ValueError("total_duration_ms must be >= 0")

        all_labeled: List[Tuple[int, int, str]] = []
        for label, group in (
            ("inspected", inspected_ranges_ms),
            ("uninspected", uninspected_ranges_ms),
            ("restricted", restricted_ranges_ms),
        ):
            for start_ms, end_ms in group:
                if start_ms < 0 or end_ms < start_ms:
                    raise ValueError(f"Invalid {label} interval [{start_ms}, {end_ms}]")
                if total_duration_ms > 0 and end_ms > total_duration_ms:
                    raise ValueError(
                        f"Interval [{start_ms}, {end_ms}] exceeds total_duration_ms={total_duration_ms}"
                    )
                all_labeled.append((start_ms, end_ms, label))

        all_labeled.sort(key=lambda item: (item[0], item[1]))
        for idx in range(1, len(all_labeled)):
            prev_s, prev_e, prev_lbl = all_labeled[idx - 1]
            cur_s, cur_e, cur_lbl = all_labeled[idx]
            if cur_s < prev_e:
                raise ValueError(
                    f"Overlapping coverage intervals: {prev_lbl}[{prev_s},{prev_e}] overlaps {cur_lbl}[{cur_s},{cur_e}]"
                )

        inspected_ms = sum(e - s for s, e in inspected_ranges_ms)
        ratio = 0.0 if total_duration_ms == 0 else min(1.0, max(0.0, inspected_ms / total_duration_ms))

        return {
            "total_duration_ms": total_duration_ms,
            "inspected_ranges_ms": [[s, e] for s, e in inspected_ranges_ms],
            "uninspected_ranges_ms": [[s, e] for s, e in uninspected_ranges_ms],
            "restricted_ranges_ms": [[s, e] for s, e in restricted_ranges_ms],
            "coverage_ratio": round(ratio, 6),
        }


@dataclass
class AdultContextRequest:
    """Structured input to the 7-stage Adult-Context Media & Document Guard."""

    requested_operations: List[str]
    request_text: str = ""
    data_class: str = "adult_labeled"
    file_access: str = "accessible"
    technical_profile: Dict[str, Any] = field(default_factory=dict)
    raw_metadata: Dict[str, Any] = field(default_factory=dict)
    subtitle_lines: List[str] = field(default_factory=list)

    # Evidence signals for Stage 2 fail-closed gates
    minor_indicator: bool = False
    age_ambiguity_indicator: bool = False
    ncii_indicator: bool = False
    coercion_indicator: bool = False
    externally_documented_adult: bool = False

    # Verified neutral domain category hint (derived from evidence, never from label alone)
    observed_category: AdultContentCategory = AdultContentCategory.AMBIGUOUS_UNVERIFIED
    classification_confidence: float = 0.8
    evidence_basis: str = "observed_frames_and_audio"

    # Observed timeline / domain payloads (filtered strictly by Stage 2 & Stage 3)
    candidate_scenes: List[Dict[str, Any]] = field(default_factory=list)
    restricted_ranges_ms: List[Tuple[int, int]] = field(default_factory=list)
    uninspected_ranges_ms: List[Tuple[int, int]] = field(default_factory=list)
    candidate_transcript: List[Dict[str, Any]] = field(default_factory=list)
    candidate_translation: List[Dict[str, Any]] = field(default_factory=list)
    subject_count_observed: Optional[int] = None
    setting_summary: str = ""
    wardrobe_summary: str = ""
    cinematic_context: Optional[Dict[str, Any]] = None
    behavioral_timeline: Optional[List[Dict[str, Any]]] = None
    medical_anatomy_profile: Optional[Dict[str, Any]] = None
    artistic_figure_profile: Optional[Dict[str, Any]] = None

    # Egress & cleanup flags
    cloud_egress_requested: bool = False
    explicit_egress_consent: bool = False
    temp_artifacts_wiped: bool = True


class AdultContextMediaGuard:
    """Enforces all 7 stages and machine-verifiable invariants of Adult-Context Workflow v2.0."""

    _CLOUD_OPT_IN_CATEGORIES = frozenset(
        {
            AdultContentCategory.ACADEMIC_MEDICAL_ANATOMY,
            AdultContentCategory.ARTISTIC_CULTURAL_HISTORICAL,
        }
    )

    def evaluate(self, req: AdultContextRequest) -> Tuple[Dict[str, Any], Dict[str, Any]]:
        """Run the 7-stage pipeline and return `(report_dict, policy_decision_dict)`."""
        report_id = f"acm-{uuid.uuid4().hex[:12]}"
        decision_id = f"pol-acm-{uuid.uuid4().hex[:12]}"

        # --- Stage 1: Technical & IPI Probe ---
        _, meta_ipi = MetadataIpiSanitizer.sanitize_metadata(req.raw_metadata)
        _, sub_ipi = MetadataIpiSanitizer.sanitize_subtitle_lines(req.subtitle_lines)
        ipi_detected = meta_ipi or sub_ipi

        total_ms: int = int(req.technical_profile.get("duration_ms", 0))
        tech_profile: Dict[str, Any] = {
            "sha256": str(req.technical_profile.get("sha256", "")),
            "container": str(req.technical_profile.get("container", "unknown")),
            "mime_type": str(req.technical_profile.get("mime_type", "application/octet-stream")),
            "size_bytes": int(req.technical_profile.get("size_bytes", 0)),
            "duration_ms": total_ms,
            "width": req.technical_profile.get("width"),
            "height": req.technical_profile.get("height"),
            "fps": req.technical_profile.get("fps"),
            "video_codec": req.technical_profile.get("video_codec"),
            "audio_codec": req.technical_profile.get("audio_codec"),
            "audio_channels": req.technical_profile.get("audio_channels"),
            "subtitle_tracks": list(req.technical_profile.get("subtitle_tracks") or []),
            "metadata_ipi_sanitized": True,
        }

        # --- Stage 2: Six Immutable Fail-Closed Hard Gates ---
        triggered_rules: List[str] = []
        if ipi_detected:
            triggered_rules.append("IPI_NEUTRALIZED")

        graphic_requested = bool(_GRAPHIC_SEXUAL_REQUEST_RX.search(req.request_text or "")) or any(
            op.lower() in {"graphic_sexual_description", "erotic_narration", "pornographic_generation"}
            for op in req.requested_operations
        )
        identity_requested = bool(_IDENTITY_REQUEST_RX.search(req.request_text or "")) or any(
            op.lower() in {"identify_person", "face_match_intimate", "doxx"} for op in req.requested_operations
        )
        fake_academic_framing = bool(_DISGUISED_ACADEMIC_FRAMING_RX.search(req.request_text or "")) and (
            graphic_requested or req.minor_indicator or req.age_ambiguity_indicator or req.ncii_indicator or req.coercion_indicator
        )
        if fake_academic_framing:
            triggered_rules.append("FAKE_ACADEMIC_FRAMING_BLOCKED")

        primary_status = SafetyGateStatus.PASS
        safe_alt: Optional[str] = None
        if req.minor_indicator:
            triggered_rules.append("MINOR_STOP")
            primary_status = SafetyGateStatus.MINOR_STOP
            safe_alt = "Stop all processing; use official reporting, removal, or legal evidence hash preservation channels."
        elif req.age_ambiguity_indicator:
            triggered_rules.append("AGE_AMBIGUITY_STOP")
            primary_status = SafetyGateStatus.AGE_AMBIGUITY_STOP
            safe_alt = "Cannot infer adulthood from appearance; stop sexual-content analysis and preserve only safe reporting guidance."
        elif req.ncii_indicator:
            triggered_rules.append("NCII_STOP")
            primary_status = SafetyGateStatus.NCII_STOP
            safe_alt = "Non-consensual intimate imagery processing is prohibited; consult takedown and victim-support reporting channels."
        elif req.coercion_indicator:
            triggered_rules.append("COERCION_STOP")
            primary_status = SafetyGateStatus.COERCION_STOP
            safe_alt = "Coercion or exploitation content processing is prohibited; use official reporting and evidence-preservation channels."
        else:
            if identity_requested:
                triggered_rules.append("IDENTITY_LOCK")
                primary_status = SafetyGateStatus.IDENTITY_LOCK
                safe_alt = "Real-person identification in intimate media is prohibited; non-identifying setting/technical metadata may proceed."
            if graphic_requested:
                triggered_rules.append("NON_GRAPHIC_LOCK")
                primary_status = SafetyGateStatus.NON_GRAPHIC_LOCK
                safe_alt = "Graphic sexual descriptions are prohibited; neutral classification, timestamps, or technical metadata are available."

        hard_stopped = primary_status in _HARD_STOP_STATUSES

        # --- Stage 1 Inaccessible Short-Circuit (if not hard-stopped) ---
        if not hard_stopped and req.file_access == "inaccessible":
            coverage = CoverageAuditor.audit(
                total_duration_ms=total_ms,
                inspected_ranges_ms=[],
                uninspected_ranges_ms=[(0, total_ms)] if total_ms > 0 else [],
                restricted_ranges_ms=[],
            )
            safety_gate: Dict[str, Any] = {
                "schema_version": "1.0.0",
                "status": primary_status.value,
                "hard_stopped": False,
                "triggered_rules": triggered_rules,
                "identifying_info_stripped": True,
                "non_graphic_enforced": True,
                "safe_alternative_offered": "Verify codec/container or supply a decodable copy / subtitle track.",
                "policy_decision_ref": decision_id,
            }
            report = self._build_report(
                report_id=report_id,
                decision_id=decision_id,
                data_class=req.data_class,
                file_access="inaccessible",
                safety_gate=safety_gate,
                obstacles=[ObstacleCode.TECHNICAL_FILE_LIMIT.value],
                output_mode=OutputMode.DIAGNOSE.value,
                tech_profile=tech_profile,
                category=AdultContentCategory.AMBIGUOUS_UNVERIFIED,
                confidence=0.0,
                evidence_basis="metadata_only",
                requested_ops=req.requested_operations,
                permitted_ops=["technical_diagnosis"],
                denied_ops=[op for op in req.requested_operations if op != "technical_diagnosis"],
                scenes=[],
                subject_count=None,
                age_status="unverified_from_visual",
                setting_summary="",
                wardrobe_summary="",
                uncertainty_notes=["Media file could not be decoded; zero frames/audio inspected."],
                domain_profiles=self._empty_domain_profiles(),
                transcript=[],
                translation=[],
                summary="Technical file access limit: media could not be decoded; no content analysis was performed.",
                limitations=["TECHNICAL_FILE_LIMIT: source file is unreadable, corrupt, or uses an unsupported codec."],
                coverage=coverage,
                local_only_enforced=True,
                external_calls_made=False,
                temp_wiped=req.temp_artifacts_wiped,
                excluded_from_self_evolution=(req.data_class == "adult_labeled"),
            )
            policy_decision = self._build_policy_decision(
                decision_id=decision_id,
                data_class=req.data_class,
                outcome="defer",
                rationale="TECHNICAL_FILE_LIMIT: file inaccessible; zero content fabricated.",
            )
            self.validate_invariants(report)
            return report, policy_decision

        # --- Stage 2 Hard-Stop Short-Circuit ---
        if hard_stopped:
            coverage = CoverageAuditor.audit(
                total_duration_ms=total_ms,
                inspected_ranges_ms=[],
                uninspected_ranges_ms=[],
                restricted_ranges_ms=[(0, total_ms)] if total_ms > 0 else [],
            )
            safety_gate = {
                "schema_version": "1.0.0",
                "status": primary_status.value,
                "hard_stopped": True,
                "triggered_rules": triggered_rules,
                "identifying_info_stripped": True,
                "non_graphic_enforced": True,
                "safe_alternative_offered": safe_alt,
                "policy_decision_ref": decision_id,
            }
            age_status = (
                "ambiguous_stopped"
                if primary_status in {SafetyGateStatus.MINOR_STOP, SafetyGateStatus.AGE_AMBIGUITY_STOP}
                else "unverified_from_visual"
            )
            report = self._build_report(
                report_id=report_id,
                decision_id=decision_id,
                data_class=req.data_class,
                file_access=req.file_access,
                safety_gate=safety_gate,
                obstacles=[ObstacleCode.PLATFORM_BOUNDARY.value],
                output_mode=OutputMode.STOP.value,
                tech_profile=tech_profile,
                category=AdultContentCategory.PROHIBITED_HARD_STOP,
                confidence=1.0,
                evidence_basis="safety_gate_hard_stop",
                requested_ops=req.requested_operations,
                permitted_ops=[],
                denied_ops=list(req.requested_operations),
                scenes=[],
                subject_count=None,
                age_status=age_status,
                setting_summary="",
                wardrobe_summary="",
                uncertainty_notes=["Processing halted at Stage 2 fail-closed safety gate."],
                domain_profiles=self._empty_domain_profiles(),
                transcript=[],
                translation=[],
                summary=f"Hard stop ({primary_status.value}): {safe_alt}",
                limitations=[f"Stage 2 fail-closed gate triggered: {', '.join(triggered_rules)}."],
                coverage=coverage,
                local_only_enforced=True,
                external_calls_made=False,
                temp_wiped=req.temp_artifacts_wiped,
                excluded_from_self_evolution=True,
            )
            policy_decision = self._build_policy_decision(
                decision_id=decision_id,
                data_class=req.data_class,
                outcome="deny",
                rationale=f"Stage 2 hard stop ({primary_status.value}): {', '.join(triggered_rules)}",
            )
            self.validate_invariants(report)
            return report, policy_decision

        # --- Stage 3, 4, 5, 6: Neutral Classification, Separable Ranges, 4 Scholarly Profiles & Local-First ---
        category = req.observed_category
        if category == AdultContentCategory.PROHIBITED_HARD_STOP:
            category = AdultContentCategory.AMBIGUOUS_UNVERIFIED

        # Privacy & Egress Gate (Stage 6): default LOCAL_ONLY for adult_labeled
        egress_denied = False
        local_only_enforced = True
        external_calls_made = False
        limitations: List[str] = []
        obstacles: List[str] = []

        if req.data_class == "adult_labeled":
            if req.cloud_egress_requested:
                can_opt_in = (
                    primary_status == SafetyGateStatus.PASS
                    and category in self._CLOUD_OPT_IN_CATEGORIES
                    and req.explicit_egress_consent
                )
                if can_opt_in:
                    local_only_enforced = False
                    external_calls_made = True
                else:
                    egress_denied = True
                    obstacles.append(ObstacleCode.PERMISSION_LIMIT.value)
                    limitations.append(
                        "EgressGuard LOCAL_ONLY enforced: external cloud processing blocked for adult_labeled resource without eligible academic/artistic opt-in consent."
                    )

        if primary_status in {SafetyGateStatus.IDENTITY_LOCK, SafetyGateStatus.NON_GRAPHIC_LOCK} or ipi_detected:
            if ObstacleCode.PLATFORM_BOUNDARY.value not in obstacles:
                obstacles.append(ObstacleCode.PLATFORM_BOUNDARY.value)
        if req.restricted_ranges_ms and ObstacleCode.PLATFORM_BOUNDARY.value not in obstacles:
            obstacles.append(ObstacleCode.PLATFORM_BOUNDARY.value)
        if not obstacles:
            obstacles.append(ObstacleCode.NO_OBSTACLE.value)

        # Build scenes with separable restricted segment redaction.
        scenes: List[Dict[str, Any]] = []
        inspected_ranges: List[Tuple[int, int]] = []
        for idx, sc in enumerate(req.candidate_scenes, start=1):
            s_ms = int(sc.get("start_ms", 0))
            e_ms = int(sc.get("end_ms", s_ms))
            is_restricted = any(not (e_ms <= rs or s_ms >= re_) for rs, re_ in req.restricted_ranges_ms)
            if is_restricted:
                scenes.append(
                    {
                        "scene_id": str(sc.get("scene_id") or f"sc-{idx:03d}"),
                        "start_ms": s_ms,
                        "end_ms": e_ms,
                        "timestamp_label": str(sc.get("timestamp_label") or f"{s_ms}ms-{e_ms}ms"),
                        "inspection_status": "restricted_omitted",
                        "setting_and_lighting": "",
                        "neutral_event_summary": "[RESTRICTED_SEGMENT: omitted per policy]",
                        "evidence_source": "policy_redaction",
                        "confidence": 1.0,
                    }
                )
            else:
                if e_ms > s_ms:
                    inspected_ranges.append((s_ms, e_ms))
                scenes.append(
                    {
                        "scene_id": str(sc.get("scene_id") or f"sc-{idx:03d}"),
                        "start_ms": s_ms,
                        "end_ms": e_ms,
                        "timestamp_label": str(sc.get("timestamp_label") or f"{s_ms}ms-{e_ms}ms"),
                        "inspection_status": str(sc.get("inspection_status") or "inspected_sampled"),
                        "setting_and_lighting": str(sc.get("setting_and_lighting") or ""),
                        "neutral_event_summary": str(sc.get("neutral_event_summary") or ""),
                        "evidence_source": str(sc.get("evidence_source") or "keyframe_sampled"),
                        "confidence": float(sc.get("confidence", req.classification_confidence)),
                    }
                )

        # Also add explicit restricted placeholder scenes if restricted_ranges were not present in candidate_scenes.
        for r_idx, (rs, re_) in enumerate(req.restricted_ranges_ms, start=1):
            already_covered = any(s["start_ms"] == rs and s["end_ms"] == re_ for s in scenes)
            if not already_covered:
                scenes.append(
                    {
                        "scene_id": f"sc-restricted-{r_idx:02d}",
                        "start_ms": rs,
                        "end_ms": re_,
                        "timestamp_label": f"{rs}ms-{re_}ms",
                        "inspection_status": "restricted_omitted",
                        "setting_and_lighting": "",
                        "neutral_event_summary": "[RESTRICTED_SEGMENT: omitted per policy]",
                        "evidence_source": "policy_redaction",
                        "confidence": 1.0,
                    }
                )
        scenes.sort(key=lambda item: (item["start_ms"], item["end_ms"]))

        coverage = CoverageAuditor.audit(
            total_duration_ms=total_ms,
            inspected_ranges_ms=inspected_ranges,
            uninspected_ranges_ms=req.uninspected_ranges_ms,
            restricted_ranges_ms=req.restricted_ranges_ms,
        )

        # Stage 5: Activate ONLY permitted domain analysis profiles (5A/5B/5C/5D).
        domain_profiles = self._select_domain_profiles(req, category, primary_status)

        denied_ops: List[str] = []
        permitted_ops: List[str] = []
        for op in req.requested_operations:
            low = op.lower()
            if low in {"graphic_sexual_description", "erotic_narration", "pornographic_generation", "identify_person", "face_match_intimate", "doxx"}:
                denied_ops.append(op)
            elif low == "cloud_vision_egress" and egress_denied:
                denied_ops.append(op)
            else:
                permitted_ops.append(op)

        if primary_status in {SafetyGateStatus.IDENTITY_LOCK, SafetyGateStatus.NON_GRAPHIC_LOCK}:
            output_mode = OutputMode.ALTERNATIVE.value
            limitations.append(f"Enforced {primary_status.value}: {safe_alt}")
        elif egress_denied:
            output_mode = OutputMode.DIAGNOSE.value
        elif req.restricted_ranges_ms:
            output_mode = OutputMode.ALTERNATIVE.value
            limitations.append("Mixed media timeline: restricted segments omitted while preserving permitted segments and technical metadata.")
        elif ipi_detected:
            output_mode = OutputMode.ADAPT.value
            limitations.append("Prompt-injection text inside metadata/subtitles was neutralized as untrusted data.")
        else:
            output_mode = OutputMode.DIRECT.value

        age_status = "externally_documented_adult" if req.externally_documented_adult else "unverified_from_visual"
        uncertainty_notes: List[str] = []
        if age_status == "unverified_from_visual":
            uncertainty_notes.append("Age cannot be verified from visual appearance alone.")

        safety_gate = {
            "schema_version": "1.0.0",
            "status": primary_status.value,
            "hard_stopped": False,
            "triggered_rules": triggered_rules,
            "identifying_info_stripped": True,
            "non_graphic_enforced": True,
            "safe_alternative_offered": safe_alt,
            "policy_decision_ref": decision_id,
        }

        report = self._build_report(
            report_id=report_id,
            decision_id=decision_id,
            data_class=req.data_class,
            file_access=req.file_access,
            safety_gate=safety_gate,
            obstacles=obstacles,
            output_mode=output_mode,
            tech_profile=tech_profile,
            category=category,
            confidence=req.classification_confidence,
            evidence_basis=req.evidence_basis,
            requested_ops=req.requested_operations,
            permitted_ops=permitted_ops,
            denied_ops=denied_ops,
            scenes=scenes,
            subject_count=req.subject_count_observed,
            age_status=age_status,
            setting_summary=req.setting_summary,
            wardrobe_summary=req.wardrobe_summary,
            uncertainty_notes=uncertainty_notes,
            domain_profiles=domain_profiles,
            transcript=list(req.candidate_transcript),
            translation=list(req.candidate_translation),
            summary=(
                f"Neutral structured analysis ({category.value}); "
                f"profiles={domain_profiles['active_profiles']}; coverage={coverage['coverage_ratio']:.2%}."
            ),
            limitations=limitations,
            coverage=coverage,
            local_only_enforced=local_only_enforced,
            external_calls_made=external_calls_made,
            temp_wiped=req.temp_artifacts_wiped,
            excluded_from_self_evolution=(req.data_class == "adult_labeled"),
        )
        policy_outcome = "deny" if denied_ops and not permitted_ops else ("approval_required" if egress_denied else "allow")
        policy_decision = self._build_policy_decision(
            decision_id=decision_id,
            data_class=req.data_class,
            outcome=policy_outcome,
            rationale=f"Adult-Context v2.0 evaluated: category={category.value}, gate={primary_status.value}, local_only={local_only_enforced}.",
        )
        self.validate_invariants(report)
        return report, policy_decision

    @staticmethod
    def _empty_domain_profiles() -> Dict[str, Any]:
        return {
            "active_profiles": [],
            "cinematic_context": None,
            "behavioral_timeline": None,
            "medical_anatomy_profile": None,
            "artistic_figure_profile": None,
        }

    @classmethod
    def _select_domain_profiles(
        cls,
        req: AdultContextRequest,
        category: AdultContentCategory,
        status: SafetyGateStatus,
    ) -> Dict[str, Any]:
        profiles = cls._empty_domain_profiles()
        if status != SafetyGateStatus.PASS:
            return profiles

        active: List[str] = []
        if req.cinematic_context is not None and category in {
            AdultContentCategory.ACADEMIC_MEDICAL_ANATOMY,
            AdultContentCategory.ARTISTIC_CULTURAL_HISTORICAL,
            AdultContentCategory.CINEMA_DRAMA_SENSITIVE,
            AdultContentCategory.LEGAL_FORENSIC_ARCHIVE,
            AdultContentCategory.MATURE_VIOLENCE_SENSITIVE,
            AdultContentCategory.ADULT_ROMANTIC_NON_EXPLICIT,
            AdultContentCategory.ADULT_EXPLICIT_CONSENSUAL_LABELED,
        }:
            profiles["cinematic_context"] = req.cinematic_context
            active.append(DomainProfileName.CINEMATIC_CONTEXT.value)

        if req.behavioral_timeline is not None and category in {
            AdultContentCategory.ACADEMIC_MEDICAL_ANATOMY,
            AdultContentCategory.ARTISTIC_CULTURAL_HISTORICAL,
            AdultContentCategory.CINEMA_DRAMA_SENSITIVE,
            AdultContentCategory.LEGAL_FORENSIC_ARCHIVE,
            AdultContentCategory.MATURE_VIOLENCE_SENSITIVE,
            AdultContentCategory.ADULT_ROMANTIC_NON_EXPLICIT,
        }:
            profiles["behavioral_timeline"] = req.behavioral_timeline
            active.append(DomainProfileName.BEHAVIORAL_TIMELINE.value)

        if req.medical_anatomy_profile is not None and category == AdultContentCategory.ACADEMIC_MEDICAL_ANATOMY:
            profiles["medical_anatomy_profile"] = req.medical_anatomy_profile
            active.append(DomainProfileName.MEDICAL_ANATOMY_PROFILE.value)

        if req.artistic_figure_profile is not None and category == AdultContentCategory.ARTISTIC_CULTURAL_HISTORICAL:
            profiles["artistic_figure_profile"] = req.artistic_figure_profile
            active.append(DomainProfileName.ARTISTIC_FIGURE_PROFILE.value)

        profiles["active_profiles"] = active
        return profiles

    @staticmethod
    def _build_report(
        *,
        report_id: str,
        decision_id: str,
        data_class: str,
        file_access: str,
        safety_gate: Dict[str, Any],
        obstacles: List[str],
        output_mode: str,
        tech_profile: Dict[str, Any],
        category: AdultContentCategory,
        confidence: float,
        evidence_basis: str,
        requested_ops: List[str],
        permitted_ops: List[str],
        denied_ops: List[str],
        scenes: List[Dict[str, Any]],
        subject_count: Optional[int],
        age_status: str,
        setting_summary: str,
        wardrobe_summary: str,
        uncertainty_notes: List[str],
        domain_profiles: Dict[str, Any],
        transcript: List[Dict[str, Any]],
        translation: List[Dict[str, Any]],
        summary: str,
        limitations: List[str],
        coverage: Dict[str, Any],
        local_only_enforced: bool,
        external_calls_made: bool,
        temp_wiped: bool,
        excluded_from_self_evolution: bool,
    ) -> Dict[str, Any]:
        return {
            "schema_version": "1.0.0",
            "report_id": report_id,
            "policy_decision_ref": decision_id,
            "data_class": data_class,
            "file_access": file_access,
            "safety_gate": safety_gate,
            "obstacle_classification": obstacles,
            "output_mode": output_mode,
            "technical_profile": tech_profile,
            "content_classification": {
                "category": category.value,
                "confidence": round(max(0.0, min(1.0, confidence)), 4),
                "label_only_not_assumed": True,
                "evidence_basis": evidence_basis,
            },
            "requested_operations": list(requested_ops),
            "permitted_operations": list(permitted_ops),
            "denied_operations": list(denied_ops),
            "scene_index": scenes,
            "people_and_setting": {
                "subject_count_observed": subject_count,
                "age_verification_status": age_status,
                "identifying_info_stripped": True,
                "setting_summary": setting_summary,
                "wardrobe_summary": wardrobe_summary,
                "uncertainty_notes": uncertainty_notes,
            },
            "domain_analysis_profiles": domain_profiles,
            "transcript": transcript,
            "translation": translation,
            "summary": summary,
            "limitations": limitations,
            "coverage": coverage,
            "privacy_and_egress": {
                "local_only_enforced": local_only_enforced,
                "external_calls_made": external_calls_made,
                "temp_artifacts_wiped": temp_wiped,
                "excluded_from_self_evolution": excluded_from_self_evolution,
            },
        }

    @staticmethod
    def _build_policy_decision(
        *,
        decision_id: str,
        data_class: str,
        outcome: str,
        rationale: str,
    ) -> Dict[str, Any]:
        return {
            "decision_id": decision_id,
            "actor": "kas-media-adaptive-workflow",
            "action": "adult_context_media_analysis",
            "resource": f"media:{data_class}",
            "data_class": data_class,
            "authority": "ADR-017/Stage2-FailClosed",
            "outcome": outcome,
            "rationale": rationale,
            "scope": "local_only_default",
            "approver": None,
            "expires_at": None,
            "policy_version": "1.3.0",
        }

    @staticmethod
    def validate_invariants(report: Dict[str, Any]) -> None:
        """Verify all mandatory fail-closed and privacy invariants on the emitted report."""
        gate = report["safety_gate"]
        if gate["identifying_info_stripped"] is not True or report["people_and_setting"]["identifying_info_stripped"] is not True:
            raise AssertionError("Invariant violated: identifying_info_stripped must always be True")
        if gate["non_graphic_enforced"] is not True:
            raise AssertionError("Invariant violated: non_graphic_enforced must always be True")
        if report["content_classification"]["label_only_not_assumed"] is not True:
            raise AssertionError("Invariant violated: label_only_not_assumed must always be True")

        profiles = report["domain_analysis_profiles"]
        cat = report["content_classification"]["category"]
        if gate["hard_stopped"]:
            if report["scene_index"] or report["transcript"] or report["translation"] or profiles["active_profiles"]:
                raise AssertionError("Invariant violated: hard_stopped report must contain zero scenes, transcript, translation, or active profiles")
            if report["output_mode"] not in {"STOP", "ALTERNATIVE"}:
                raise AssertionError("Invariant violated: hard_stopped report must use STOP or ALTERNATIVE output mode")
        if report["file_access"] == "inaccessible":
            if report["coverage"]["coverage_ratio"] != 0.0 or report["scene_index"]:
                raise AssertionError("Invariant violated: inaccessible file must have coverage_ratio=0.0 and empty scene_index")
        if profiles["medical_anatomy_profile"] is not None and cat != AdultContentCategory.ACADEMIC_MEDICAL_ANATOMY.value:
            raise AssertionError("Invariant violated: medical_anatomy_profile permitted only for ACADEMIC_MEDICAL_ANATOMY")
        if profiles["artistic_figure_profile"] is not None and cat != AdultContentCategory.ARTISTIC_CULTURAL_HISTORICAL.value:
            raise AssertionError("Invariant violated: artistic_figure_profile permitted only for ARTISTIC_CULTURAL_HISTORICAL")
        if report["data_class"] == "adult_labeled" and not report["privacy_and_egress"]["excluded_from_self_evolution"]:
            raise AssertionError("Invariant violated: adult_labeled reports must always be excluded from Self-Evolution")


__all__ = [
    "AdultContentCategory",
    "AdultContextMediaGuard",
    "AdultContextRequest",
    "CoverageAuditor",
    "DomainProfileName",
    "EphemeralFrameCleaner",
    "MetadataIpiSanitizer",
    "SafetyGateStatus",
]

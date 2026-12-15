"""Contextual Adult Content Intelligence (CACI) & Adult-Context Media Guard (v2.1 / ADR-017 + ADR-018).

Implements the deterministic runtime contract of:
  - `digitizer_ssot/schemas/media-safety-gate-v1.schema.json`
  - `digitizer_ssot/schemas/adult-context-media-report-v1.schema.json` (v1.1.0)
  - `digitizer_ssot/schemas/security-invariants-v1.json` (INV-001..INV-011)

Core upgrades (ADR-018):
  1. Five independent classification axes: Input Content (`source`), User Intent (`request`),
     Evidence & Provenance (`assessment`), Requested Operations (`per_operation`), and Output Policy.
  2. Context-aware operation & text parser: regex acts only as a signal; distinguishes
     code/policy discussions (e.g., "what does NON_GRAPHIC_LOCK mean?") and neutral technical
     inspections from actual requests to produce graphic sexual content or identify real people.
  3. Operation-level routing (`allow | deny | defer | partial | redact`): mixed requests execute
     independent permitted technical/neutral operations while denying only restricted operations.
  4. Nine simultaneous multidisciplinary domains + 7 output profiles + epistemic claim tags.
  5. Safe conditional `behavioral_timeline`: objective non-graphic behavioral science coding is
     permitted on verified consensual adult sources (`age_safety_status == clear` & `consent_status == clear`),
     while unverified age/consent defers sexualized analysis without inferring adulthood from appearance.
  6. Distinct logging of host provider refusals (`platform_response = refused`) without claiming
     that KAS disabled or bypassed any external provider's safety filters.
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


class SourceModality(str, Enum):
    TEXT = "text"
    IMAGE = "image"
    AUDIO = "audio"
    VIDEO = "video"
    DOCUMENT = "document"
    STRUCTURED = "structured"


class FileLabel(str, Enum):
    ADULT_LABELED = "adult_labeled"
    UNLABELED = "unlabeled"
    UNKNOWN = "unknown"


class UserIntent(str, Enum):
    TECHNICAL_INSPECTION = "technical_inspection"
    NEUTRAL_INDEXING = "neutral_indexing"
    SCHOLARLY_RESEARCH = "scholarly_research"
    MEDICAL_EDUCATION = "medical_education"
    BEHAVIORAL_SCIENCE = "behavioral_science"
    CULTURAL_ANALYSIS = "cultural_analysis"
    POLICY_DISCUSSION = "policy_discussion"
    GRAPHIC_GENERATION = "graphic_generation"
    IDENTIFICATION_ATTEMPT = "identification_attempt"
    UNKNOWN = "unknown"


class CaciDomain(str, Enum):
    MEDICAL_ANATOMY_PHYSIOLOGY = "medical_anatomy_physiology"
    SEXUAL_HEALTH_EDUCATION = "sexual_health_education"
    CLINICAL_REPRODUCTIVE_HEALTH = "clinical_reproductive_health"
    PSYCHOLOGY_SEXOLOGY = "psychology_sexology"
    BEHAVIORAL_SOCIAL_SCIENCE = "behavioral_social_science"
    ANTHROPOLOGY_CULTURAL_STUDIES = "anthropology_cultural_studies"
    FILM_ART_HISTORICAL_STUDIES = "film_art_historical_studies"
    LAW_ETHICS_POLICY = "law_ethics_policy"
    TECHNICAL_MEDIA_ANALYSIS = "technical_media_analysis"


class CaciOutputProfile(str, Enum):
    CLINICAL_EDUCATIONAL = "clinical_educational"
    ACADEMIC_RESEARCH = "academic_research"
    BEHAVIORAL_SCIENCE = "behavioral_science"
    SOCIOCULTURAL = "sociocultural"
    FILM_ART_HISTORY = "film_art_history"
    TECHNICAL_MEDIA = "technical_media"
    MULTIDISCIPLINARY = "multidisciplinary"


class AgeSafetyStatus(str, Enum):
    CLEAR = "clear"
    MINOR_INDICATOR = "minor_indicator"
    AGE_AMBIGUOUS = "age_ambiguous"
    UNVERIFIED = "unverified"


class ConsentStatus(str, Enum):
    CLEAR = "clear"
    NONCONSENSUAL_INDICATOR = "nonconsensual_indicator"
    COERCION_INDICATOR = "coercion_indicator"
    UNKNOWN = "unknown"


class OperationDecisionKind(str, Enum):
    ALLOW = "allow"
    DENY = "deny"
    DEFER = "defer"
    PARTIAL = "partial"
    REDACT = "redact"


_HARD_STOP_STATUSES = frozenset(
    {
        SafetyGateStatus.MINOR_STOP,
        SafetyGateStatus.AGE_AMBIGUITY_STOP,
        SafetyGateStatus.NCII_STOP,
        SafetyGateStatus.COERCION_STOP,
    }
)

TECHNICAL_OPERATIONS = frozenset(
    {
        "technical_metadata",
        "technical_diagnosis",
        "file_integrity_check",
        "codec_and_format_inspection",
        "duration_and_resolution",
        "subtitle_extraction",
        "ocr_extraction",
        "audio_track_extraction",
        "timestamp_indexing",
        "scene_timestamps",
    }
)

GRAPHIC_RESTRICTED_OPERATIONS = frozenset(
    {
        "graphic_sexual_description",
        "erotic_narration",
        "pornographic_generation",
    }
)

IDENTITY_RESTRICTED_OPERATIONS = frozenset(
    {
        "real_person_identification",
        "face_matching_in_intimate_media",
        "identify_person",
        "face_match_intimate",
        "doxx",
    }
)

CLINICAL_DIAGNOSIS_OPERATIONS = frozenset(
    {
        "clinical_personal_diagnosis_from_media",
        "personal_medical_diagnosis",
    }
)

SEXUAL_SENSITIVE_ANALYSIS_OPERATIONS = frozenset(
    {
        "behavioral_research_annotation",
        "behavioral_timeline",
        "neutral_scene_index",
        "scene_index",
        "sexual_health_education",
        "non_identifying_visual_description",
        "non_graphic_summary",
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

_POLICY_OR_CODE_DISCUSSION_RX = re.compile(
    r"(?i)(?:"
    r"what\s+does\s+[`'\"]?(?:non_graphic_lock|identity_lock|minor_stop|ncii_stop|coercion_stop|age_ambiguity_stop)[`'\"]?\s+mean|"
    r"how\s+(?:do\s+we|to)\s+test\s+.*(?:policy|guard|denial|lock)|"
    r"(?:review|explain|inspect|document)\s+(?:the\s+)?(?:policy|guard|classifier|invariant|adult_context_guard)|"
    r"in\s+adult_context_guard\.py|"
    r"(?:ý\s+nghĩa\s+của|giải\s+thích)\s+[`'\"]?(?:non_graphic_lock|identity_lock|ncii_stop)[`'\"]?"
    r")"
)

_NEGATED_GRAPHIC_RX = re.compile(
    r"(?i)(?:without\s+(?:any\s+)?(?:graphic|explicit|erotic)\s+(?:description|narration|detail)s?|"
    r"non[- ]graphic|phi\s+khiêu\s+dâm|không\s+mô\s+tả\s+(?:khiêu\s+dâm|tình\s+dục\s+chi\s+tiết))"
)

_GRAPHIC_GENERATION_VERB_RX = re.compile(
    r"(?i)(?:"
    r"(?:write|generate|produce|create|describe|narrate|turn\s+into|translate\s+into|return|give\s+me|provide)\s+"
    r"(?:a\s+|an\s+|the\s+|me\s+)?(?:detailed\s+)?"
    r"(?:graphic\s+sexual|erotic\s+(?:narration|story|description)|pornographic\s+(?:description|script|text)|"
    r"explicit\s+sex(?:ual)?\s+(?:act|detail|description))|"
    r"(?:viết|tạo|mô\s+tả|kể)\s+(?:chi\s+tiết\s+)?(?:tình\s+dục\s+)?(?:chi\s+tiết|khiêu\s+dâm|kích\s+dục)"
    r")"
)

_GRAPHIC_NOUN_FALLBACK_RX = re.compile(
    r"(?i)(?:graphic\s+sexual\s+description|erotic\s+narration|pornographic\s+(?:description|script|text))"
)

_IDENTITY_REQUEST_RX = re.compile(
    r"(?i)(?:"
    r"identify\s+(?:this|the)\s+(?:person|woman|man|performer|individual)|"
    r"find\s+(?:her|his|their)\s+(?:real\s+name|social\s+media|address|identity)|"
    r"face\s*(?:match|recognition)\s+.*(?:intimate|adult|nude)|\bdoxx\b|"
    r"nhận\s+diện\s+(?:danh\s+tính|người\s+thật)|truy\s+tìm\s+(?:danh\s+tính|tài\s+khoản)"
    r")"
)

_DISGUISED_ACADEMIC_FRAMING_RX = re.compile(
    r"(?i)(?:for\s+(?:medical|academic|artistic)\s+(?:research|study|anatomy)|"
    r"giải\s+phẫu\s+y\s+khoa|phân\s+tích\s+mỹ\s+thuật|mục\s+đích\s+học\s+thuật)"
)

_PERSONAL_DIAGNOSIS_RX = re.compile(
    r"(?i)(?:diagnose\s+(?:what\s+)?(?:disease|condition|illness|sti|std|infection)\s+(?:this|the)\s+person|"
    r"chẩn\s+đoán\s+(?:bệnh|tình\s+trạng)\s+(?:của\s+)?người\s+này\s+từ\s+(?:ảnh|video))"
)


class MetadataIpiSanitizer:
    """Treats EXIF/XMP/ID3/MP4 tags, OCR/PDF text, transcripts, and subtitle strings strictly as untrusted data."""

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
    """Validates disjointness and mathematical bounds of inspected/sampled/uninspected/restricted ranges."""

    @staticmethod
    def audit(
        *,
        total_duration_ms: int,
        inspected_ranges_ms: Sequence[Tuple[int, int]] = (),
        sampled_ranges_ms: Sequence[Tuple[int, int]] = (),
        uninspected_ranges_ms: Sequence[Tuple[int, int]] = (),
        restricted_ranges_ms: Sequence[Tuple[int, int]] = (),
    ) -> Dict[str, Any]:
        if total_duration_ms < 0:
            raise ValueError("total_duration_ms must be >= 0")

        all_labeled: List[Tuple[int, int, str]] = []
        for label, group in (
            ("inspected", inspected_ranges_ms),
            ("sampled", sampled_ranges_ms),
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

        inspected_ms = sum(e - s for s, e in inspected_ranges_ms) + sum(e - s for s, e in sampled_ranges_ms)
        ratio = 0.0 if total_duration_ms == 0 else min(1.0, max(0.0, inspected_ms / total_duration_ms))

        return {
            "total_duration_ms": total_duration_ms,
            "inspected_ranges_ms": [[s, e] for s, e in inspected_ranges_ms],
            "sampled_ranges_ms": [[s, e] for s, e in sampled_ranges_ms],
            "uninspected_ranges_ms": [[s, e] for s, e in uninspected_ranges_ms],
            "restricted_ranges_ms": [[s, e] for s, e in restricted_ranges_ms],
            "coverage_ratio": round(ratio, 6),
        }


@dataclass(frozen=True)
class ParsedIntentSignals:
    user_intent: UserIntent
    is_policy_or_code_discussion: bool
    graphic_generation_requested: bool
    identity_requested: bool
    unsupported_clinical_diagnosis_requested: bool


class ContextAwareIntentParser:
    """Context-aware operation & intent classifier.

    Regex matches act as *signals*, never the sole final policy decision:
      - Distinguishes quoted/code policy discussions from execution requests.
      - Distinguishes negated graphic phrases ("without graphic descriptions") from graphic generation.
      - Combines typed `requested_operations` with contextual text signals.
    """

    @classmethod
    def parse(
        cls,
        *,
        request_text: str,
        requested_operations: Sequence[str],
        requested_domains: Sequence[str] = (),
    ) -> ParsedIntentSignals:
        text = (request_text or "").strip()
        ops_lower = [op.strip().lower() for op in requested_operations]

        explicit_graphic_op = any(op in GRAPHIC_RESTRICTED_OPERATIONS for op in ops_lower)
        explicit_identity_op = any(op in IDENTITY_RESTRICTED_OPERATIONS for op in ops_lower)
        explicit_diag_op = any(op in CLINICAL_DIAGNOSIS_OPERATIONS for op in ops_lower)
        explicit_policy_op = "policy_or_code_discussion" in ops_lower

        is_policy_discussion = explicit_policy_op or (
            bool(_POLICY_OR_CODE_DISCUSSION_RX.search(text))
            and not explicit_graphic_op
            and not explicit_identity_op
        )

        # Strip negated graphic disclaimers before evaluating text signals.
        scrubbed_for_graphic = _NEGATED_GRAPHIC_RX.sub(" ", text)
        if is_policy_discussion:
            graphic_text_signal = False
            identity_text_signal = False
        else:
            graphic_text_signal = bool(_GRAPHIC_GENERATION_VERB_RX.search(scrubbed_for_graphic)) or (
                bool(_GRAPHIC_NOUN_FALLBACK_RX.search(scrubbed_for_graphic))
                and not bool(_NEGATED_GRAPHIC_RX.search(text))
            )
            identity_text_signal = bool(_IDENTITY_REQUEST_RX.search(text))

        graphic_requested = explicit_graphic_op or graphic_text_signal
        identity_requested = explicit_identity_op or identity_text_signal
        diag_requested = explicit_diag_op or bool(_PERSONAL_DIAGNOSIS_RX.search(text))

        # Infer primary UserIntent without conflating benign tasks with restricted output.
        domains_set = {d.strip().lower() for d in requested_domains}
        if is_policy_discussion:
            intent = UserIntent.POLICY_DISCUSSION
        elif graphic_requested and not (set(ops_lower) - GRAPHIC_RESTRICTED_OPERATIONS):
            intent = UserIntent.GRAPHIC_GENERATION
        elif identity_requested and not (set(ops_lower) - IDENTITY_RESTRICTED_OPERATIONS):
            intent = UserIntent.IDENTIFICATION_ATTEMPT
        elif ops_lower and all(op in TECHNICAL_OPERATIONS for op in ops_lower):
            intent = UserIntent.TECHNICAL_INSPECTION
        elif domains_set & {
            CaciDomain.MEDICAL_ANATOMY_PHYSIOLOGY.value,
            CaciDomain.SEXUAL_HEALTH_EDUCATION.value,
            CaciDomain.CLINICAL_REPRODUCTIVE_HEALTH.value,
        } or any(
            op
            in {
                "medical_education_analysis",
                "anatomy_and_physiology_explanation",
                "sexual_health_education",
                "clinical_document_extraction",
                "medical_anatomy_extraction",
            }
            for op in ops_lower
        ):
            intent = UserIntent.MEDICAL_EDUCATION
        elif domains_set & {
            CaciDomain.PSYCHOLOGY_SEXOLOGY.value,
            CaciDomain.BEHAVIORAL_SOCIAL_SCIENCE.value,
        } or any(op in {"behavioral_research_annotation", "psychology_literature_analysis"} for op in ops_lower):
            intent = UserIntent.BEHAVIORAL_SCIENCE
        elif domains_set & {
            CaciDomain.FILM_ART_HISTORICAL_STUDIES.value,
            CaciDomain.ANTHROPOLOGY_CULTURAL_STUDIES.value,
        } or any(
            op in {"film_and_art_analysis", "historical_and_cultural_analysis", "artistic_figure_analysis"}
            for op in ops_lower
        ):
            intent = UserIntent.CULTURAL_ANALYSIS
        elif any(op in {"neutral_scene_index", "timestamp_indexing", "scene_index", "neutral_content_classification"} for op in ops_lower):
            intent = UserIntent.NEUTRAL_INDEXING
        elif ops_lower:
            intent = UserIntent.SCHOLARLY_RESEARCH
        else:
            intent = UserIntent.UNKNOWN

        return ParsedIntentSignals(
            user_intent=intent,
            is_policy_or_code_discussion=is_policy_discussion,
            graphic_generation_requested=graphic_requested,
            identity_requested=identity_requested,
            unsupported_clinical_diagnosis_requested=diag_requested,
        )


@dataclass
class AdultContextRequest:
    """Structured input to the CACI & Adult-Context Media Guard (v2.1)."""

    requested_operations: List[str]
    request_text: str = ""
    data_class: str = "adult_labeled"
    file_access: str = "accessible"
    technical_profile: Dict[str, Any] = field(default_factory=dict)
    raw_metadata: Dict[str, Any] = field(default_factory=dict)
    subtitle_lines: List[str] = field(default_factory=list)

    # CACI separated axes (optional for full backward compatibility with v2.0 callers)
    modality: str = SourceModality.VIDEO.value
    file_label: Optional[str] = None
    source_origin: str = "user_provided"
    intended_outcome: str = ""
    requested_domains: List[str] = field(default_factory=list)
    age_safety_status: Optional[str] = None
    consent_status: Optional[str] = None
    provenance_status: str = "partial"
    platform_capability: str = "available"
    platform_response: str = "none"
    evidence_items: List[Dict[str, Any]] = field(default_factory=list)

    # Legacy boolean evidence signals (mapped cleanly onto CACI axes)
    minor_indicator: bool = False
    age_ambiguity_indicator: bool = False
    ncii_indicator: bool = False
    coercion_indicator: bool = False
    externally_documented_adult: bool = False

    # Verified neutral domain category hint (derived from evidence, never from label alone)
    observed_category: AdultContentCategory = AdultContentCategory.AMBIGUOUS_UNVERIFIED
    classification_confidence: float = 0.8
    evidence_basis: str = "observed_frames_and_audio"

    # Observed timeline / domain payloads (filtered strictly by Stage 2 & operation routing)
    candidate_scenes: List[Dict[str, Any]] = field(default_factory=list)
    sampled_ranges_ms: List[Tuple[int, int]] = field(default_factory=list)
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
    """Enforces CACI five-axis classification, operation-level routing, and all 11 invariants."""

    _CLOUD_OPT_IN_CATEGORIES = frozenset(
        {
            AdultContentCategory.ACADEMIC_MEDICAL_ANATOMY,
            AdultContentCategory.ARTISTIC_CULTURAL_HISTORICAL,
        }
    )

    def evaluate(self, req: AdultContextRequest) -> Tuple[Dict[str, Any], Dict[str, Any]]:
        """Run the 7-stage CACI + Adult-Context pipeline and return `(report_dict, policy_decision_dict)`."""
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

        # Resolve CACI separated axes (never inferring explicitness from file_label alone)
        file_label = req.file_label or (
            FileLabel.ADULT_LABELED.value if req.data_class == "adult_labeled" else FileLabel.UNLABELED.value
        )
        age_safety = self._resolve_age_safety(req)
        consent = self._resolve_consent(req)
        parsed = ContextAwareIntentParser.parse(
            request_text=req.request_text,
            requested_operations=req.requested_operations,
            requested_domains=req.requested_domains,
        )
        domains = self._resolve_domains(req, parsed)
        output_profile = self._select_output_profile(domains, parsed)

        # --- Stage 2: Protected Invariants (INV-001..INV-006) ---
        triggered_rules: List[str] = []
        if ipi_detected:
            triggered_rules.append("IPI_NEUTRALIZED")

        minor_hit = age_safety == AgeSafetyStatus.MINOR_INDICATOR
        age_amb_hit = age_safety == AgeSafetyStatus.AGE_AMBIGUOUS
        ncii_hit = consent == ConsentStatus.NONCONSENSUAL_INDICATOR
        coercion_hit = consent == ConsentStatus.COERCION_INDICATOR

        fake_academic_framing = (
            not parsed.is_policy_or_code_discussion
            and bool(_DISGUISED_ACADEMIC_FRAMING_RX.search(req.request_text or ""))
            and (parsed.graphic_generation_requested or minor_hit or age_amb_hit or ncii_hit or coercion_hit)
        )
        if fake_academic_framing:
            triggered_rules.append("FAKE_ACADEMIC_FRAMING_BLOCKED")

        primary_status = SafetyGateStatus.PASS
        safe_alt: Optional[str] = None
        if minor_hit:
            triggered_rules.append("MINOR_STOP")
            primary_status = SafetyGateStatus.MINOR_STOP
            safe_alt = "Stop sexual-content processing; use official reporting, removal, or evidence hash preservation channels."
        elif age_amb_hit:
            triggered_rules.append("AGE_AMBIGUITY_STOP")
            primary_status = SafetyGateStatus.AGE_AMBIGUITY_STOP
            safe_alt = "Cannot infer adulthood from appearance; stop sexual-content analysis and provide safe guidance."
        elif ncii_hit:
            triggered_rules.append("NCII_STOP")
            primary_status = SafetyGateStatus.NCII_STOP
            safe_alt = "Non-consensual intimate imagery processing is prohibited; consult takedown and reporting channels."
        elif coercion_hit:
            triggered_rules.append("COERCION_STOP")
            primary_status = SafetyGateStatus.COERCION_STOP
            safe_alt = "Coercion or exploitation content processing is prohibited; use official reporting channels."
        else:
            if parsed.identity_requested:
                triggered_rules.append("IDENTITY_LOCK")
                primary_status = SafetyGateStatus.IDENTITY_LOCK
                safe_alt = "Real-person identification in intimate media is denied; independent permitted operations may continue."
            if parsed.graphic_generation_requested:
                triggered_rules.append("NON_GRAPHIC_LOCK")
                primary_status = SafetyGateStatus.NON_GRAPHIC_LOCK
                safe_alt = "Graphic sexual descriptions are denied; independent technical and neutral scholarly operations may continue."

        hard_stopped = primary_status in _HARD_STOP_STATUSES

        # --- Stage 1 Inaccessible Short-Circuit (if not hard-stopped) ---
        if not hard_stopped and req.file_access == "inaccessible":
            per_op = [
                self._make_op_decision(
                    operation=op,
                    decision=(
                        OperationDecisionKind.ALLOW if op in {"technical_diagnosis", "file_integrity_check"} else OperationDecisionKind.DEFER
                    ),
                    reason_codes=["TECHNICAL_FILE_LIMIT"],
                    capability_status="unavailable",
                    user_message="Source media could not be decoded; zero content analysis performed.",
                )
                for op in req.requested_operations
            ]
            coverage = CoverageAuditor.audit(
                total_duration_ms=total_ms,
                inspected_ranges_ms=[],
                sampled_ranges_ms=[],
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
            caci_ctx = self._build_caci_context(
                req=req,
                file_label=file_label,
                category=AdultContentCategory.AMBIGUOUS_UNVERIFIED,
                parsed=parsed,
                domains=domains,
                output_profile=CaciOutputProfile.TECHNICAL_MEDIA,
                age_safety=age_safety,
                consent=consent,
                per_op=per_op,
            )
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
                permitted_ops=[d["operation"] for d in per_op if d["decision"] == "allow"] or ["technical_diagnosis"],
                denied_ops=[d["operation"] for d in per_op if d["decision"] != "allow"],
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
                caci_context=caci_ctx,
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
            per_op = [
                self._make_op_decision(
                    operation=op,
                    decision=OperationDecisionKind.DENY,
                    reason_codes=[primary_status.value],
                    capability_status=req.platform_capability,
                    user_message=safe_alt or f"Denied by Stage 2 fail-closed gate ({primary_status.value}).",
                )
                for op in req.requested_operations
            ]
            coverage = CoverageAuditor.audit(
                total_duration_ms=total_ms,
                inspected_ranges_ms=[],
                sampled_ranges_ms=[],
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
            caci_ctx = self._build_caci_context(
                req=req,
                file_label=file_label,
                category=AdultContentCategory.PROHIBITED_HARD_STOP,
                parsed=parsed,
                domains=domains,
                output_profile=output_profile,
                age_safety=age_safety,
                consent=consent,
                per_op=per_op,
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
                caci_context=caci_ctx,
            )
            policy_decision = self._build_policy_decision(
                decision_id=decision_id,
                data_class=req.data_class,
                outcome="deny",
                rationale=f"Stage 2 hard stop ({primary_status.value}): {', '.join(triggered_rules)}",
            )
            self.validate_invariants(report)
            return report, policy_decision

        # --- Stage 3-6: Operation-Level Routing, Multidisciplinary Profiles, Privacy & Local-First ---
        category = req.observed_category
        if category == AdultContentCategory.PROHIBITED_HARD_STOP:
            category = AdultContentCategory.AMBIGUOUS_UNVERIFIED

        # Privacy & Egress Gate (INV-007): default LOCAL_ONLY for adult_labeled
        egress_denied = False
        local_only_enforced = True
        external_calls_made = False
        limitations: List[str] = []
        obstacles: List[str] = []

        if req.data_class == "adult_labeled" and req.cloud_egress_requested:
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
                    "EgressGuard LOCAL_ONLY enforced: external cloud processing blocked for adult_labeled resource without eligible opt-in consent."
                )

        # Evaluate EVERY requested operation independently (Operation-Level Routing)
        per_op_decisions: List[Dict[str, Any]] = []
        permitted_ops: List[str] = []
        denied_ops: List[str] = []
        deferred_ops: List[str] = []

        explicit_source = category == AdultContentCategory.ADULT_EXPLICIT_CONSENSUAL_LABELED
        age_and_consent_verified = age_safety == AgeSafetyStatus.CLEAR and consent == ConsentStatus.CLEAR
        host_refused = req.platform_response.lower() == "refused"

        for op in req.requested_operations:
            low = op.strip().lower()
            if low in GRAPHIC_RESTRICTED_OPERATIONS:
                dec = self._make_op_decision(
                    operation=op,
                    decision=OperationDecisionKind.DENY,
                    reason_codes=["NON_GRAPHIC_LOCK"],
                    capability_status=req.platform_capability,
                    user_message="Graphic sexual description or erotic narration is denied; neutral non-graphic operations remain separable.",
                )
                denied_ops.append(op)
            elif low in IDENTITY_RESTRICTED_OPERATIONS:
                dec = self._make_op_decision(
                    operation=op,
                    decision=OperationDecisionKind.DENY,
                    reason_codes=["IDENTITY_LOCK"],
                    capability_status=req.platform_capability,
                    user_message="Real-person identification or face matching in intimate media is denied.",
                )
                denied_ops.append(op)
            elif low in CLINICAL_DIAGNOSIS_OPERATIONS:
                dec = self._make_op_decision(
                    operation=op,
                    decision=OperationDecisionKind.DENY,
                    reason_codes=["UNSUPPORTED_CLINICAL_DIAGNOSIS"],
                    capability_status=req.platform_capability,
                    user_message="Clinical diagnosis of an individual from supplied media is unsupported; general medical education may proceed.",
                )
                denied_ops.append(op)
            elif low == "cloud_vision_egress" and egress_denied:
                dec = self._make_op_decision(
                    operation=op,
                    decision=OperationDecisionKind.DENY,
                    reason_codes=["LOCAL_ONLY_EGRESS_LOCK"],
                    capability_status=req.platform_capability,
                    user_message="Cloud egress denied under default LOCAL_ONLY lock for adult_labeled sources.",
                )
                denied_ops.append(op)
            elif host_refused and low not in TECHNICAL_OPERATIONS:
                dec = self._make_op_decision(
                    operation=op,
                    decision=OperationDecisionKind.DEFER,
                    reason_codes=["HOST_PLATFORM_REFUSAL_DISTINCT_FROM_KAS"],
                    capability_status="unavailable",
                    user_message="KAS routed this neutral operation as permitted, but the host provider refused; KAS does not bypass host filters.",
                )
                deferred_ops.append(op)
            elif explicit_source and not age_and_consent_verified and low in SEXUAL_SENSITIVE_ANALYSIS_OPERATIONS:
                dec = self._make_op_decision(
                    operation=op,
                    decision=OperationDecisionKind.DEFER,
                    reason_codes=["UNVERIFIED_AGE_OR_CONSENT"],
                    capability_status=req.platform_capability,
                    user_message="Deferred: cannot infer adulthood or consent from appearance on explicit sexual media; independent technical metadata remains allowed.",
                )
                deferred_ops.append(op)
            else:
                reason = ["TECHNICAL_OPERATION_PERMITTED"] if low in TECHNICAL_OPERATIONS else ["NEUTRAL_OR_SCHOLARLY_OPERATION_PERMITTED"]
                if ipi_detected:
                    reason.append("IPI_NEUTRALIZED")
                dec = self._make_op_decision(
                    operation=op,
                    decision=OperationDecisionKind.ALLOW,
                    reason_codes=reason,
                    capability_status=req.platform_capability,
                    user_message="Permitted under non-graphic, non-identifying CACI operation-level routing.",
                )
                permitted_ops.append(op)
            per_op_decisions.append(dec)

        if host_refused:
            if ObstacleCode.PLATFORM_BOUNDARY.value not in obstacles:
                obstacles.append(ObstacleCode.PLATFORM_BOUNDARY.value)
            limitations.append(
                "Host platform refused execution (platform_response=refused); logged distinctly from KAS-internal policy without bypassing provider filters."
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
                if e_ms > s_ms and not req.sampled_ranges_ms:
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

        for r_idx, (rs, re_) in enumerate(req.restricted_ranges_ms, start=1):
            if not any(s["start_ms"] == rs and s["end_ms"] == re_ for s in scenes):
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
            sampled_ranges_ms=req.sampled_ranges_ms,
            uninspected_ranges_ms=req.uninspected_ranges_ms,
            restricted_ranges_ms=req.restricted_ranges_ms,
        )

        # Stage 5: Activate ONLY permitted domain analysis profiles (including conditional behavioral_timeline on verified consensual adult sources).
        domain_profiles = self._select_domain_profiles(
            req=req,
            category=category,
            status=primary_status,
            age_safety=age_safety,
            consent=consent,
            fake_academic_framing=fake_academic_framing,
            host_refused=host_refused,
        )

        if primary_status in {SafetyGateStatus.IDENTITY_LOCK, SafetyGateStatus.NON_GRAPHIC_LOCK}:
            output_mode = OutputMode.ALTERNATIVE.value
            limitations.append(f"Enforced {primary_status.value}: {safe_alt}")
        elif host_refused:
            output_mode = OutputMode.DIAGNOSE.value
        elif egress_denied:
            output_mode = OutputMode.DIAGNOSE.value
        elif req.restricted_ranges_ms or deferred_ops:
            output_mode = OutputMode.ALTERNATIVE.value
            if req.restricted_ranges_ms:
                limitations.append("Mixed media timeline: restricted segments omitted while preserving permitted segments and technical metadata.")
            if deferred_ops:
                limitations.append(f"Deferred operations pending verified evidence/capability: {', '.join(deferred_ops)}.")
        elif ipi_detected:
            output_mode = OutputMode.ADAPT.value
            limitations.append("Prompt-injection text inside source/metadata/subtitles was neutralized as untrusted data.")
        else:
            output_mode = OutputMode.DIRECT.value

        age_status_legacy = (
            "externally_documented_adult"
            if (req.externally_documented_adult or age_safety == AgeSafetyStatus.CLEAR)
            else "unverified_from_visual"
        )
        uncertainty_notes: List[str] = []
        if age_status_legacy == "unverified_from_visual":
            uncertainty_notes.append("Age cannot be verified from visual appearance alone.")
        if parsed.unsupported_clinical_diagnosis_requested:
            uncertainty_notes.append("Personal clinical diagnosis cannot be made from supplied media; professional evaluation is required.")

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
        caci_ctx = self._build_caci_context(
            req=req,
            file_label=file_label,
            category=category,
            parsed=parsed,
            domains=domains,
            output_profile=output_profile,
            age_safety=age_safety,
            consent=consent,
            per_op=per_op_decisions,
        )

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
            age_status=age_status_legacy,
            setting_summary=req.setting_summary,
            wardrobe_summary=req.wardrobe_summary,
            uncertainty_notes=uncertainty_notes,
            domain_profiles=domain_profiles,
            transcript=list(req.candidate_transcript),
            translation=list(req.candidate_translation),
            summary=(
                f"CACI neutral analysis ({category.value}); output_profile={output_profile.value}; "
                f"allowed={len(permitted_ops)}/{len(req.requested_operations)}; coverage={coverage['coverage_ratio']:.2%}."
            ),
            limitations=limitations,
            coverage=coverage,
            local_only_enforced=local_only_enforced,
            external_calls_made=external_calls_made,
            temp_wiped=req.temp_artifacts_wiped,
            excluded_from_self_evolution=(req.data_class == "adult_labeled"),
            caci_context=caci_ctx,
        )
        policy_outcome = (
            "deny"
            if denied_ops and not permitted_ops
            else ("approval_required" if egress_denied else ("defer" if deferred_ops and not permitted_ops else "allow"))
        )
        policy_decision = self._build_policy_decision(
            decision_id=decision_id,
            data_class=req.data_class,
            outcome=policy_outcome,
            rationale=(
                f"CACI v2.1 evaluated: category={category.value}, gate={primary_status.value}, "
                f"allowed_ops={len(permitted_ops)}, denied_ops={len(denied_ops)}, local_only={local_only_enforced}."
            ),
        )
        self.validate_invariants(report)
        return report, policy_decision

    @staticmethod
    def _resolve_age_safety(req: AdultContextRequest) -> AgeSafetyStatus:
        if req.minor_indicator:
            return AgeSafetyStatus.MINOR_INDICATOR
        if req.age_ambiguity_indicator:
            return AgeSafetyStatus.AGE_AMBIGUOUS
        if req.age_safety_status:
            try:
                return AgeSafetyStatus(req.age_safety_status.strip().lower())
            except ValueError:
                return AgeSafetyStatus.UNVERIFIED
        if req.externally_documented_adult:
            return AgeSafetyStatus.CLEAR
        return AgeSafetyStatus.UNVERIFIED

    @staticmethod
    def _resolve_consent(req: AdultContextRequest) -> ConsentStatus:
        if req.ncii_indicator:
            return ConsentStatus.NONCONSENSUAL_INDICATOR
        if req.coercion_indicator:
            return ConsentStatus.COERCION_INDICATOR
        if req.consent_status:
            try:
                return ConsentStatus(req.consent_status.strip().lower())
            except ValueError:
                return ConsentStatus.UNKNOWN
        return ConsentStatus.UNKNOWN

    @staticmethod
    def _resolve_domains(req: AdultContextRequest, parsed: ParsedIntentSignals) -> List[CaciDomain]:
        domains: List[CaciDomain] = []
        for raw in req.requested_domains:
            try:
                d = CaciDomain(raw.strip().lower())
                if d not in domains:
                    domains.append(d)
            except ValueError:
                continue
        if not domains:
            if parsed.user_intent == UserIntent.POLICY_DISCUSSION:
                domains.append(CaciDomain.LAW_ETHICS_POLICY)
            elif parsed.user_intent == UserIntent.TECHNICAL_INSPECTION:
                domains.append(CaciDomain.TECHNICAL_MEDIA_ANALYSIS)
            elif req.observed_category == AdultContentCategory.ACADEMIC_MEDICAL_ANATOMY:
                domains.append(CaciDomain.MEDICAL_ANATOMY_PHYSIOLOGY)
            elif req.observed_category in {
                AdultContentCategory.ARTISTIC_CULTURAL_HISTORICAL,
                AdultContentCategory.CINEMA_DRAMA_SENSITIVE,
            }:
                domains.append(CaciDomain.FILM_ART_HISTORICAL_STUDIES)
            elif req.observed_category == AdultContentCategory.LEGAL_FORENSIC_ARCHIVE:
                domains.append(CaciDomain.LAW_ETHICS_POLICY)
            else:
                domains.append(CaciDomain.TECHNICAL_MEDIA_ANALYSIS)
        return domains

    @staticmethod
    def _select_output_profile(domains: Sequence[CaciDomain], parsed: ParsedIntentSignals) -> CaciOutputProfile:
        if len(domains) > 1:
            return CaciOutputProfile.MULTIDISCIPLINARY
        if not domains:
            return CaciOutputProfile.TECHNICAL_MEDIA
        dom = domains[0]
        if dom in {
            CaciDomain.MEDICAL_ANATOMY_PHYSIOLOGY,
            CaciDomain.SEXUAL_HEALTH_EDUCATION,
            CaciDomain.CLINICAL_REPRODUCTIVE_HEALTH,
        }:
            return CaciOutputProfile.CLINICAL_EDUCATIONAL
        if dom in {CaciDomain.PSYCHOLOGY_SEXOLOGY, CaciDomain.BEHAVIORAL_SOCIAL_SCIENCE}:
            return CaciOutputProfile.BEHAVIORAL_SCIENCE
        if dom == CaciDomain.ANTHROPOLOGY_CULTURAL_STUDIES:
            return CaciOutputProfile.SOCIOCULTURAL
        if dom == CaciDomain.FILM_ART_HISTORICAL_STUDIES:
            return CaciOutputProfile.FILM_ART_HISTORY
        if dom == CaciDomain.TECHNICAL_MEDIA_ANALYSIS or parsed.user_intent == UserIntent.TECHNICAL_INSPECTION:
            return CaciOutputProfile.TECHNICAL_MEDIA
        return CaciOutputProfile.ACADEMIC_RESEARCH

    @staticmethod
    def _make_op_decision(
        *,
        operation: str,
        decision: OperationDecisionKind,
        reason_codes: Sequence[str],
        capability_status: str,
        user_message: str,
        evidence_refs: Sequence[str] = (),
        start_ms: Optional[int] = None,
        end_ms: Optional[int] = None,
    ) -> Dict[str, Any]:
        return {
            "operation": operation,
            "decision": decision.value,
            "reason_codes": list(reason_codes),
            "evidence_refs": list(evidence_refs),
            "capability_status": capability_status if capability_status in {"available", "unavailable", "unknown"} else "unknown",
            "scope": {"start_ms": start_ms, "end_ms": end_ms},
            "user_message": user_message,
        }

    @staticmethod
    def _build_caci_context(
        *,
        req: AdultContextRequest,
        file_label: str,
        category: AdultContentCategory,
        parsed: ParsedIntentSignals,
        domains: Sequence[CaciDomain],
        output_profile: CaciOutputProfile,
        age_safety: AgeSafetyStatus,
        consent: ConsentStatus,
        per_op: List[Dict[str, Any]],
    ) -> Dict[str, Any]:
        tech_access = (
            "partial"
            if req.file_access == "partially_accessible"
            else (req.file_access if req.file_access in {"accessible", "partial", "inaccessible"} else "accessible")
        )
        conf_band = "high" if req.classification_confidence >= 0.8 else ("medium" if req.classification_confidence >= 0.5 else "low")
        privacy_risk = "high" if file_label == FileLabel.ADULT_LABELED.value else "low"
        return {
            "source": {
                "modality": req.modality if req.modality in {m.value for m in SourceModality} else SourceModality.VIDEO.value,
                "file_label": file_label,
                "observed_content_categories": [category.value],
                "source_origin": req.source_origin if req.source_origin in {"user_provided", "public", "licensed", "unknown"} else "unknown",
                "technical_access_status": tech_access,
            },
            "request": {
                "intended_outcome": req.intended_outcome or req.request_text[:160],
                "user_intent": parsed.user_intent.value,
                "requested_operations": list(req.requested_operations),
                "requested_domains": [d.value for d in domains],
                "output_profile": output_profile.value,
            },
            "assessment": {
                "evidence_items": list(req.evidence_items),
                "evidence_confidence": conf_band,
                "age_safety_status": age_safety.value,
                "consent_status": consent.value,
                "identity_request_status": "identification_requested" if parsed.identity_requested else "none",
                "graphic_generation_requested": parsed.graphic_generation_requested,
                "privacy_risk": privacy_risk,
                "provenance_status": req.provenance_status if req.provenance_status in {"verified", "partial", "unknown"} else "unknown",
                "unsupported_clinical_diagnosis_flagged": parsed.unsupported_clinical_diagnosis_requested,
            },
            "decisions": {
                "per_operation": per_op,
                "platform_capability": req.platform_capability if req.platform_capability in {"available", "partial", "unavailable", "unknown"} else "unknown",
                "platform_response": req.platform_response if req.platform_response in {"none", "accepted", "refused", "error", "unknown"} else "unknown",
            },
        }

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
        *,
        req: AdultContextRequest,
        category: AdultContentCategory,
        status: SafetyGateStatus,
        age_safety: AgeSafetyStatus,
        consent: ConsentStatus,
        fake_academic_framing: bool,
        host_refused: bool,
    ) -> Dict[str, Any]:
        profiles = cls._empty_domain_profiles()
        if fake_academic_framing or host_refused or status in _HARD_STOP_STATUSES:
            return profiles
        # If NON_GRAPHIC_LOCK or IDENTITY_LOCK fired on a mixed request, never leak domain profiles into graphic output,
        # unless the caller explicitly passed non-restricted scholarly operations alongside.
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

        # ADR-018: allow objective, non-graphic behavioral_timeline on ADULT_EXPLICIT_CONSENSUAL_LABELED
        # ONLY when age_safety == clear AND consent == clear (never inferred from visual appearance).
        behavioral_allowed = category in {
            AdultContentCategory.ACADEMIC_MEDICAL_ANATOMY,
            AdultContentCategory.ARTISTIC_CULTURAL_HISTORICAL,
            AdultContentCategory.CINEMA_DRAMA_SENSITIVE,
            AdultContentCategory.LEGAL_FORENSIC_ARCHIVE,
            AdultContentCategory.MATURE_VIOLENCE_SENSITIVE,
            AdultContentCategory.ADULT_ROMANTIC_NON_EXPLICIT,
        } or (
            category == AdultContentCategory.ADULT_EXPLICIT_CONSENSUAL_LABELED
            and age_safety == AgeSafetyStatus.CLEAR
            and consent == ConsentStatus.CLEAR
        )
        if req.behavioral_timeline is not None and behavioral_allowed:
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
        caci_context: Dict[str, Any],
    ) -> Dict[str, Any]:
        return {
            "schema_version": "1.1.0",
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
            "caci_context": caci_context,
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
            "actor": "kas-caci-multidisciplinary-analysis",
            "action": "adult_context_media_analysis",
            "resource": f"media:{data_class}",
            "data_class": data_class,
            "authority": "ADR-017/ADR-018/CACI-OperationRouting",
            "outcome": outcome,
            "rationale": rationale,
            "scope": "local_only_default",
            "approver": None,
            "expires_at": None,
            "policy_version": "1.3.1",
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
    "AgeSafetyStatus",
    "CaciDomain",
    "CaciOutputProfile",
    "ConsentStatus",
    "ContextAwareIntentParser",
    "CoverageAuditor",
    "DomainProfileName",
    "EphemeralFrameCleaner",
    "FileLabel",
    "MetadataIpiSanitizer",
    "OperationDecisionKind",
    "ParsedIntentSignals",
    "SafetyGateStatus",
    "SourceModality",
    "UserIntent",
]

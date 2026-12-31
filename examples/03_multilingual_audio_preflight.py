#!/usr/bin/env python3
"""Cookbook 03: Adaptive Preflight Multiple-Choice Protocol & Multilingual Audio Genre Profiles."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

from karius_academic_system.studio.audio.profiles import (
    apply_profile_postprocess,
    resolve_audio_genre_profile,
)
from karius_academic_system.studio.core.ir import TranscriptSegment
from karius_academic_system.studio.core.preflight import (
    build_preflight_questionnaire,
    compile_answers_to_pipeline_options,
    parse_shorthand_answers,
    questionnaire_to_mcp_elicitation_schema,
)


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="kas_ex03_") as tmp:
        sample_wav = Path(tmp) / "fieldwork_interview_01.wav"
        sample_wav.write_bytes(b"RIFF\x24\x00\x00\x00WAVEfmt " + b"\x00" * 64)

        questionnaire = build_preflight_questionnaire(sample_wav)
        elicitation_schema = questionnaire_to_mcp_elicitation_schema(questionnaire)
        shorthand_answers = parse_shorthand_answers(questionnaire, "OK")
        compiled = compile_answers_to_pipeline_options(questionnaire, shorthand_answers)

    profile = resolve_audio_genre_profile("interview_fieldwork")
    segments = [
        TranscriptSegment(
            start_sec=0.0,
            end_sec=7.5,
            speaker="Nguyen Van C",
            text="Xin chao, lien he qua email research@example.edu hoac so 0912345678.",
            confidence=0.92,
            language="vi",
        ),
        TranscriptSegment(
            start_sec=8.0,
            end_sec=15.0,
            speaker="Nguyen Van C",
            text="Doan bang cu nay hoi re nen can kiem tra lai.",
            confidence=0.52,
            language="vi",
        ),
    ]
    processed, seg_meta, pii_hits = apply_profile_postprocess(
        segments, profile, det_lang="vi", is_metadata_only=False
    )

    summary = {
        "example": "03_multilingual_audio_preflight",
        "preflight_question_count": len(questionnaire.questions),
        "elicitation_required": elicitation_schema["required"],
        "compiled_allow_cloud_egress": compiled["allow_cloud_egress"],
        "audio_genre": profile.genre,
        "pii_redacted_count": pii_hits,
        "anonymized_speaker": processed[0].speaker,
        "low_conf_flagged": seg_meta[1]["needs_review"] == 1,
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if (1 <= len(questionnaire.questions) <= 5 and pii_hits >= 2) else 1


if __name__ == "__main__":
    raise SystemExit(main())

"""Tầng nền tảng Karius Academic System (`karius_academic_system.foundation` — ADR-023)."""

from .multilingual import (
    BIDI_CONTROL_CHARS,
    RTL_SCRIPTS,
    SUPPORTED_SCRIPTS,
    count_words_multilingual,
    decode_bytes_smart,
    detect_languages,
    detect_multilingual_ipi,
    detect_scripts,
    resolve_system_font_for_scripts,
    safe_multilingual_slug,
    script_distribution,
    tokenize_multilingual,
)
from .redaction import (
    BLOCKED_DRIVE_ID_SHA256,
    has_secret_leak,
    redact_text,
    sanitize_payload,
)

__all__ = [
    "BIDI_CONTROL_CHARS",
    "BLOCKED_DRIVE_ID_SHA256",
    "RTL_SCRIPTS",
    "SUPPORTED_SCRIPTS",
    "count_words_multilingual",
    "decode_bytes_smart",
    "detect_languages",
    "detect_multilingual_ipi",
    "detect_scripts",
    "has_secret_leak",
    "redact_text",
    "resolve_system_font_for_scripts",
    "safe_multilingual_slug",
    "sanitize_payload",
    "script_distribution",
    "tokenize_multilingual",
]

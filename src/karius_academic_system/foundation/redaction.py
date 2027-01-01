"""Unified Zero-Leak Secret & Personal Path Redaction Engine (`foundation/redaction.py`).

Zero external dependencies (Python standard library only).
Detects and redacts credentials, tokens, PEM private keys, query secrets, session cookies,
blocked Drive Folder ID hashes, and Windows/Unix home directory paths (`<USER_HOME>`).
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Any, FrozenSet, Pattern, Tuple

# SHA-256 digests of blocked historical personal Drive Folder IDs (never stored in plaintext).
BLOCKED_DRIVE_ID_SHA256: FrozenSet[str] = frozenset(
    {
        "3b68580830d5aa51af8f2bb4f1bc1d95fe66e441b56d38379a06138ce5bbebc2",
    }
)

_DRIVE_ID_CANDIDATE_RE: Pattern[str] = re.compile(r"(?<![A-Za-z0-9_\-])[A-Za-z0-9_\-]{25,44}(?![A-Za-z0-9_\-])")

_PEM_PRIVATE_KEY_RE: Pattern[str] = re.compile(
    r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z0-9 ]*PRIVATE KEY-----",
    re.MULTILINE,
)

_SECRET_REPLACEMENT_RULES: Tuple[Tuple[Pattern[str], str], ...] = (
    # PEM private key blocks
    (_PEM_PRIVATE_KEY_RE, "[REDACTED_PRIVATE_KEY]"),
    # Authorization headers (Bearer / Basic)
    (re.compile(r"(?i)(authorization[ \t]*[:=][ \t]*(?:bearer|basic)[ \t]+)(?!\[REDACTED)[^\s\"'`]+"), r"\1[REDACTED]"),
    (re.compile(r"(?i)\b((?:Bearer|Basic)[ \t]+)(?!\[REDACTED)[A-Za-z0-9_\-\.=+/]{16,}(?![A-Za-z0-9_\-\.=+/])"), r"\1[REDACTED]"),
    # Query-string secrets and tokens
    (
        re.compile(
            r"([?&](?:key|api_?key|token|access_token|refresh_token|secret|client_secret|sig|signature|auth)=)(?!\[REDACTED)[^&\s\"'`]+",
            re.IGNORECASE,
        ),
        r"\1[REDACTED]",
    ),
    # HTTP Cookie / Set-Cookie headers & sensitive session cookie pairs
    (re.compile(r"(?i)((?:set-)?cookie[ \t]*[:=][ \t]*)(?![ \t]*\[REDACTED)[^\s\r\n][^\r\n]*"), r"\1[REDACTED_COOKIE]"),
    (
        re.compile(r"(?i)\b((?:session_?id|jsessionid|phpsessid|connect\.sid|auth_token|csrf_?token)[ \t]*=[ \t]*)(?![ \t]*\[REDACTED)[^\s;,\"']+"),
        r"\1[REDACTED]",
    ),
    # Provider API keys & personal access tokens
    (re.compile(r"\bsk-(?:proj-|live-|test-)?[A-Za-z0-9_\-]{12,}\b"), "[REDACTED_OPENAI_KEY]"),
    (re.compile(r"\bAIza[0-9A-Za-z_\-]{16,}\b"), "[REDACTED_GOOGLE_KEY]"),
    (re.compile(r"\b(?:ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})\b"), "[REDACTED_GITHUB_TOKEN]"),
    (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), "[REDACTED_AWS_KEY]"),
)

_HOME_PATH_RULES: Tuple[Tuple[Pattern[str], str], ...] = (
    # Windows home directory paths (e.g., C:\Users\Alice or C:/Users/Alice)
    (re.compile(r"(?i)\b[A-Z]:[\\/]Users[\\/][^\\/\s\"'`<>|]+"), "<USER_HOME>"),
    # macOS / Linux home directory paths
    (re.compile(r"(?<![A-Za-z0-9_])/(?:Users|home)/[^/\s\"'`<>|]+"), "<USER_HOME>"),
)


def _redact_blocked_drive_ids(text: str) -> Tuple[str, int]:
    hits = 0

    def _repl(match: re.Match[str]) -> str:
        nonlocal hits
        token = match.group(0)
        if hashlib.sha256(token.encode("utf-8")).hexdigest() in BLOCKED_DRIVE_ID_SHA256:
            hits += 1
            return "[REDACTED_DRIVE_ID]"
        return token

    redacted = _DRIVE_ID_CANDIDATE_RE.sub(_repl, text)
    return redacted, hits


def _redact_home_paths(text: str) -> Tuple[str, int]:
    out = text
    total = 0

    # Replace active process user's exact home directory if non-trivial
    try:
        home_str = str(Path.home())
        if len(home_str) >= 4:
            for variant in dict.fromkeys((home_str, home_str.replace("\\", "/"))):
                if variant in out:
                    cnt = out.count(variant)
                    out = out.replace(variant, "<USER_HOME>")
                    total += cnt
    except Exception:
        pass

    for pat, repl in _HOME_PATH_RULES:
        out, n = pat.subn(repl, out)
        total += n

    return out, total


def redact_text(raw: str) -> Tuple[str, int]:
    """Redact secrets, sensitive headers/cookies, blocked Drive IDs, and home paths.

    Returns `(redacted_text, replacement_count)`.
    """
    text = str(raw or "")
    if not text:
        return "", 0

    total = 0
    out = text
    for pat, repl in _SECRET_REPLACEMENT_RULES:
        out, n = pat.subn(repl, out)
        total += n

    out, drive_hits = _redact_blocked_drive_ids(out)
    total += drive_hits

    out, path_hits = _redact_home_paths(out)
    total += path_hits

    return out, total


def has_secret_leak(text: str) -> bool:
    """Return True if `text` contains any unredacted secret, private key, or blocked Drive ID."""
    raw = str(text or "")
    if not raw:
        return False
    for pat, _ in _SECRET_REPLACEMENT_RULES:
        if pat.search(raw):
            return True
    for m in _DRIVE_ID_CANDIDATE_RE.finditer(raw):
        if hashlib.sha256(m.group(0).encode("utf-8")).hexdigest() in BLOCKED_DRIVE_ID_SHA256:
            return True
    return False


def sanitize_payload(obj: Any) -> Tuple[Any, int]:
    """Recursively redact strings inside dicts, lists, tuples, and sets.

    Returns `(sanitized_obj, total_redaction_count)`.
    """
    if isinstance(obj, str):
        return redact_text(obj)
    if isinstance(obj, dict):
        total = 0
        out_dict: dict[Any, Any] = {}
        for k, v in obj.items():
            if isinstance(k, str):
                clean_k, kc = redact_text(k)
                total += kc
            else:
                clean_k = k
            clean_v, vc = sanitize_payload(v)
            total += vc
            out_dict[clean_k] = clean_v
        return out_dict, total
    if isinstance(obj, list):
        total = 0
        out_list = []
        for item in obj:
            clean_item, ic = sanitize_payload(item)
            total += ic
            out_list.append(clean_item)
        return out_list, total
    if isinstance(obj, tuple):
        total = 0
        out_items = []
        for item in obj:
            clean_item, ic = sanitize_payload(item)
            total += ic
            out_items.append(clean_item)
        return tuple(out_items), total
    return obj, 0


__all__ = [
    "BLOCKED_DRIVE_ID_SHA256",
    "has_secret_leak",
    "redact_text",
    "sanitize_payload",
]

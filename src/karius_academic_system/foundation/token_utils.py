"""Stdlib-only Multilingual Token Estimator & Budget Truncation (`foundation/token_utils.py`, L0)."""

from __future__ import annotations

import math
import unicodedata
from typing import Final

_VI_DIACRITICS: Final[frozenset[str]] = frozenset(
    "ăâđêôơưĂÂĐÊÔƠƯàáảãạằắẳẵặầấẩẫậèéẻẽẹềếểễệìíỉĩịòóỏõọồốổỗộờớởỡợùúủũụừứửữựỳýỷỹỵ"
    "ÀÁẢÃẠẰẮẲẴẶẦẤẨẪẬÈÉẺẼẸỀẾỂỄỆÌÍỈĨỊÒÓỎÕỌỒỐỔỖỘỜỚỞỠỢÙÚỦŨỤỪỨỬỮỰỲÝỶỸỴ"
)
_HINT_DIVISORS: Final[dict[str, float]] = {"cjk": 1.35, "vi": 2.6, "code": 3.4, "latin": 4.0}


def _is_cjk(cp: int) -> bool:
    return (0x3040 <= cp <= 0x30FF) or (0x3400 <= cp <= 0x4DBF) or (0x4E00 <= cp <= 0x9FFF) or (0xAC00 <= cp <= 0xD7AF) or (0xF900 <= cp <= 0xFAFF) or (0x20000 <= cp <= 0x2A6DF)


def estimate_tokens(text: str, *, script_hint: str = "auto") -> int:
    """Estimate BPE token count offline across Latin, Vietnamese diacritics, CJK, and code."""
    raw = str(text or "")
    if not raw or not raw.strip():
        return 0
    nfc = unicodedata.normalize("NFC", raw)
    if (div := _HINT_DIVISORS.get(str(script_hint or "auto").strip().lower())) is not None:
        return max(1, math.ceil(len(nfc) / div))
    cjk = vi = other = ws = 0
    for ch in nfc:
        if ch.isspace():
            ws += 1
        elif _is_cjk(ord(ch)):
            cjk += 1
        elif ch in _VI_DIACRITICS:
            vi += 1
        else:
            other += 1
    return max(1, math.ceil((cjk * 0.78) + (vi * 0.52) + (other * 0.25) + (ws * 0.08)))


def truncate_to_token_budget(text: str, max_tokens: int, *, suffix: str = "...") -> str:
    """Trim `text` cleanly near a word/line boundary to stay within `max_tokens`."""
    raw, budget = str(text or ""), max(1, int(max_tokens))
    est = estimate_tokens(raw)
    if est <= budget:
        return raw
    target = max(16, int(len(raw) * (budget / float(max(1, est))) * 0.92))
    clipped = raw[:target]
    brk = max(clipped.rfind("\n"), clipped.rfind(". "), clipped.rfind(" "))
    if brk >= int(target * 0.6):
        clipped = clipped[:brk]
    return clipped.rstrip() + suffix


__all__ = ["estimate_tokens", "truncate_to_token_budget"]

#!/usr/bin/env python3
"""Unicode, SymbolMT/PUA, and multilingual scholarly text normalization utilities."""

from __future__ import annotations

import json
import re
import unicodedata
from pathlib import Path
from typing import Dict, List, Optional, Tuple

# Standard Adobe Symbol / SymbolMT Private Use Area (U+F020..U+F0FF) -> Unicode mapping.
# Reference: Unicode Consortium Adobe Symbol encoding table.
SYMBOL_PUA_MAP: Dict[int, str] = {
    0xF020: " ",
    0xF021: "!",
    0xF022: "∀",
    0xF023: "#",
    0xF024: "∃",
    0xF025: "%",
    0xF026: "&",
    0xF027: "∋",
    0xF028: "(",
    0xF029: ")",
    0xF02A: "∗",  # asterisk operator (often '*' in footnotes/math)
    0xF02B: "+",
    0xF02C: ",",
    0xF02D: "−",
    0xF02E: ".",
    0xF02F: "/",
    0xF030: "0",
    0xF031: "1",
    0xF032: "2",
    0xF033: "3",
    0xF034: "4",
    0xF035: "5",
    0xF036: "6",
    0xF037: "7",
    0xF038: "8",
    0xF039: "9",
    0xF03A: ":",
    0xF03B: ";",
    0xF03C: "<",
    0xF03D: "=",
    0xF03E: ">",
    0xF03F: "?",
    0xF040: "≅",
    0xF041: "Α",
    0xF042: "Β",
    0xF043: "Χ",
    0xF044: "Δ",
    0xF045: "Ε",
    0xF046: "Φ",
    0xF047: "Γ",
    0xF048: "Η",
    0xF049: "Ι",
    0xF04A: "ϑ",
    0xF04B: "Κ",
    0xF04C: "Λ",
    0xF04D: "Μ",
    0xF04E: "Ν",
    0xF04F: "Ο",
    0xF050: "Π",
    0xF051: "Θ",
    0xF052: "Ρ",
    0xF053: "Σ",
    0xF054: "Τ",
    0xF055: "Υ",
    0xF056: "ς",
    0xF057: "Ω",
    0xF058: "Ξ",
    0xF059: "Ψ",
    0xF05A: "Ζ",
    0xF05B: "[",
    0xF05C: "∴",
    0xF05D: "]",
    0xF05E: "⊥",
    0xF05F: "_",
    0xF061: "α",
    0xF062: "β",
    0xF063: "χ",
    0xF064: "δ",
    0xF065: "ε",
    0xF066: "φ",
    0xF067: "γ",
    0xF068: "η",
    0xF069: "ι",
    0xF06A: "ϕ",
    0xF06B: "κ",
    0xF06C: "λ",
    0xF06D: "μ",
    0xF06E: "ν",
    0xF06F: "ο",
    0xF070: "π",
    0xF071: "θ",
    0xF072: "ρ",
    0xF073: "σ",
    0xF074: "τ",
    0xF075: "υ",
    0xF076: "ϖ",
    0xF077: "ω",
    0xF078: "ξ",
    0xF079: "ψ",
    0xF07A: "ζ",
    0xF07B: "{",
    0xF07C: "|",
    0xF07D: "}",
    0xF07E: "∼",
    0xF0A3: "≤",
    0xF0A4: "⁄",
    0xF0A5: "∞",
    0xF0A7: "♣",
    0xF0AB: "↔",
    0xF0AC: "←",
    0xF0AD: "↑",
    0xF0AE: "→",
    0xF0AF: "↓",
    0xF0B0: "°",
    0xF0B1: "±",
    0xF0B3: "≥",
    0xF0B4: "×",
    0xF0B5: "∝",
    0xF0B6: "∂",
    0xF0B7: "•",
    0xF0B8: "÷",
    0xF0B9: "≠",
    0xF0BA: "≡",
    0xF0BB: "≈",
    0xF0BC: "…",
    0xF0D6: "√",
    0xF0D7: "⋅",
    0xF0D8: "¬",
}

# TCVN3 (ABC) -> Unicode mapping for any legacy .VnTime / .Vn* fallback spans
TCVN3_MAP: Dict[str, str] = {
    "µ": "à", "¸": "á", "¶": "ả", "·": "ã", "¹": "ạ",
    "¨": "ă", "»": "ằ", "¾": "ắ", "¼": "ẳ", "½": "ẵ", "Æ": "ặ",
    "©": "â", "Ç": "ầ", "Ê": "ấ", "È": "ẩ", "É": "ẫ", "Ë": "ậ",
    "®": "đ", "§": "Đ",
    "Ì": "è", "Ð": "é", "Î": "ẻ", "Ï": "ẽ", "Ñ": "ẹ",
    "ª": "ê", "Ò": "ề", "Õ": "ế", "Ó": "ể", "Ô": "ễ", "Ö": "ệ",
    "×": "ì", "Ý": "í", "Ø": "ỉ", "Ü": "ĩ", "Þ": "ị",
    "ß": "ò", "ã": "ó", "á": "ỏ", "â": "õ", "ä": "ọ",
    "«": "ô", "å": "ồ", "è": "ố", "æ": "ổ", "ç": "ỗ", "é": "ộ",
    "¬": "ơ", "ê": "ờ", "í": "ớ", "ë": "ở", "ì": "ỡ", "î": "ợ",
    "ï": "ù", "ó": "ú", "ñ": "ủ", "ò": "ũ", "ô": "ụ",
    "­": "ư", "õ": "ừ", "ø": "ứ", "ö": "ử", "÷": "ữ", "ù": "ự",
    "ú": "ỳ", "ý": "ý", "û": "ỷ", "ü": "ỹ", "þ": "ỵ",
    "¡": "Ă", "¢": "Â", "£": "Ê", "¤": "Ô", "¥": "Ơ", "¦": "Ư",
}


def decode_symbol_pua(text: str, font_name: str = "") -> str:
    """Decode SymbolMT Private Use Area characters to standard Unicode."""
    out: List[str] = []
    for ch in text:
        cp = ord(ch)
        if cp in SYMBOL_PUA_MAP:
            mapped = SYMBOL_PUA_MAP[cp]
            # In Vietnamese text, U+F02A in SymbolMT is typically '*'
            if cp == 0xF02A:
                mapped = "*"
            out.append(mapped)
        elif 0xE000 <= cp <= 0xF8FF:
            # Fallback: try low byte if Adobe Symbol range
            low = cp - 0xF000
            if 0x20 <= low <= 0x7E:
                out.append(chr(low))
            else:
                out.append(ch)
        else:
            out.append(ch)
    return "".join(out)


def decode_tcvn3(text: str) -> str:
    """Convert TCVN3 encoded string (from .VnTime etc.) to Unicode NFC."""
    return "".join(TCVN3_MAP.get(ch, ch) for ch in text)


def normalize_span_text(text: str, font_name: str = "") -> str:
    """Normalize a single PDF span's text without altering semantic content."""
    if not text:
        return ""
    if any(tag in font_name for tag in (".VnTime", ".VnArial", ".VnCentury", ".Vn")):
        # Only decode if non-ASCII chars exist
        if any(ord(c) > 127 for c in text):
            text = decode_tcvn3(text)
    if "Symbol" in font_name or any(0xE000 <= ord(c) <= 0xF8FF for c in text):
        text = decode_symbol_pua(text, font_name)
    # Normalize Unicode to NFC and replace non-breaking spaces / soft control chars
    text = unicodedata.normalize("NFC", text)
    text = text.replace("\u00a0", " ").replace("\ufeff", "")
    return text


def load_multilingual_overrides(path: Optional[Path]) -> Dict[int, List[Tuple[str, str]]]:
    """Load page-scoped verified scholarly fixes (e.g., broken Ancient Greek/SymbolMT quotes)."""
    if not path or not path.exists():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    by_page: Dict[int, List[Tuple[str, str]]] = {}
    for entry in data.get("replacements", []):
        pno = int(entry["page"])
        by_page.setdefault(pno, []).append((entry["old"], entry["new"]))
    return by_page


def apply_page_overrides(text: str, page_no: int, overrides: Dict[int, List[Tuple[str, str]]]) -> Tuple[str, int]:
    """Apply verified page-specific replacements and return (updated_text, applied_count)."""
    applied = 0
    for old, new in overrides.get(page_no, []):
        if old in text:
            text = text.replace(old, new)
            applied += 1
    return text, applied


def clean_inline_spaces(text: str) -> str:
    """Collapse internal multiple spaces cleanly while preserving leading/trailing single space semantics."""
    return re.sub(r"[ \t]{2,}", " ", text)

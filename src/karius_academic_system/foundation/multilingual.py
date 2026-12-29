"""Global 100% Pure-Python stdlib Multilingual Engine (`foundation/multilingual.py`).

Supports 100+ languages & 16 major scripts offline:
- Script detection (`detect_scripts`, `script_distribution`) & ISO 639-1 language detection (`detect_languages`, RTL, code-switching).
- Smart legacy encoding detection & decoding (`decode_bytes_smart`).
- Accurate tokenization & word counting across spaced and unspaced CJK/Thai/Lao/Khmer/Myanmar scripts.
- Grapheme-cluster-safe multilingual filename slugging (`safe_multilingual_slug`).
- 10-language Indirect Prompt Injection & BiDi Trojan Source scanning (`detect_multilingual_ipi`).
- Cross-platform TrueType/OpenType font discovery per script (`resolve_system_font_for_scripts`).
"""

from __future__ import annotations

import math
import os
import platform
import re
import unicodedata
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from karius_academic_system.foundation.scripts_data import (
    BIDI_CONTROL_CHARS,
    COMMON_KO_SYLLABLES,
    COMMON_ZH_SIMPLIFIED,
    COMMON_ZH_TRADITIONAL,
    DE_DISTINCT_CHARS,
    DEFAULT_FONT_CANDIDATES,
    ES_DISTINCT_CHARS,
    FR_DISTINCT_CHARS,
    LATIN_STOPWORDS,
    MULTILINGUAL_IPI_PATTERNS,
    RTL_SCRIPTS,
    SCRIPT_FONT_CANDIDATES,
    SCRIPT_RANGES,
    SCRIPT_TO_LANG,
    SUPPORTED_SCRIPTS,
    UNSPACED_IDEOGRAPHIC_SCRIPTS,
    UNSPACED_SCRIPTS,
    UNSPACED_SEA_SCRIPTS,
    VI_DISTINCT_CHARS,
    WINDOWS_RESERVED_NAMES,
)

_BIDI_RE = re.compile(r"[\u202a-\u202e\u2066-\u2069]")
_INVISIBLE_STRIP_RE = re.compile(r"[\u200b-\u200f\u202a-\u202e\u2060-\u2069\ufeff\u00ad]+")
_INVALID_FILENAME_CHARS_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f\x7f]+')

# System font index cache to avoid repeated filesystem walks
_FONT_INDEX_CACHE: Dict[str, Dict[str, str]] = {}


def _classify_char_script(ch: str) -> Optional[str]:
    """Map one Unicode character to one of the 16 supported script names, or None."""
    cat = unicodedata.category(ch)
    if not cat or cat[0] not in {"L", "M"}:
        return None
    cp = ord(ch)
    if 0x0300 <= cp <= 0x036F:
        return None
    for script_name, ranges in SCRIPT_RANGES:
        for lo, hi in ranges:
            if lo <= cp <= hi:
                return script_name
    return None


def script_distribution(text: str) -> Dict[str, int]:
    """Count characters belonging to each supported script in NFC-normalized text."""
    nfc = unicodedata.normalize("NFC", str(text or ""))
    counts: Dict[str, int] = {}
    for ch in nfc:
        sc = _classify_char_script(ch)
        if sc is not None:
            counts[sc] = counts.get(sc, 0) + 1
    return counts


def detect_scripts(text: str) -> List[str]:
    """Return scripts present in `text`, ordered by descending character frequency."""
    counts = script_distribution(text)
    if not counts:
        return []
    return [k for k, _ in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))]


def _score_latin_languages(latin_text: str) -> Dict[str, float]:
    """Score relative probabilities for Latin-script languages (`vi`, `en`, `fr`, `de`, `es`)."""
    nfc = unicodedata.normalize("NFC", latin_text)
    words = [w.lower() for w in re.findall(r"[A-Za-zÀ-ÖØ-öø-ÿĀ-žḀ-ỿ]+", nfc)]
    if not words:
        return {}

    scores: Dict[str, float] = {lang: 0.0 for lang in LATIN_STOPWORDS}
    stopword_hits: Dict[str, int] = {lang: 0 for lang in LATIN_STOPWORDS}

    for w in words:
        has_vi = any(ch in VI_DISTINCT_CHARS for ch in w)
        if has_vi:
            scores["vi"] += 2.2
        if any(ch in DE_DISTINCT_CHARS for ch in w):
            scores["de"] += 2.2
        if any(ch in "ñ¿¡" for ch in w):
            scores["es"] += 3.2
        elif not has_vi and any(ch in ES_DISTINCT_CHARS for ch in w):
            scores["es"] += 0.35
        if any(ch in "çœæ" for ch in w):
            scores["fr"] += 3.0
        elif not has_vi and any(ch in FR_DISTINCT_CHARS for ch in w):
            scores["fr"] += 0.35

        for lang, sw in LATIN_STOPWORDS.items():
            if w in sw:
                stopword_hits[lang] += 1
                scores[lang] += 1.8

        if w.isascii() and len(w) >= 5 and w.endswith(("tion", "ment", "ness", "able", "ible", "ing", "ual", "ports")):
            scores["en"] += 0.9

    if max(scores.values(), default=0.0) <= 0.0:
        scores["en"] = 1.0

    positive = {k: v for k, v in scores.items() if v > 0.0}
    if not positive:
        return {"en": 1.0}
    top = max(positive.values())
    filtered = {
        lang: val
        for lang, val in positive.items()
        if val == top or (val >= top * 0.35 and val >= 2.5) or (stopword_hits.get(lang, 0) >= 2 and val >= top * 0.14)
    }
    return filtered or {max(positive, key=lambda k: positive[k]): top}


def detect_languages(text: str) -> Dict[str, Any]:
    """Detect ISO 639-1 languages, scripts, RTL presence, and code-switching offline."""
    raw = str(text or "")
    counts = script_distribution(raw)
    scripts = [k for k, _ in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))]
    total_chars = sum(counts.values())
    is_rtl = any(sc in RTL_SCRIPTS for sc in scripts) or any(ch in {"\u200f", "\u061c"} for ch in raw)

    if total_chars == 0:
        return {
            "primary_lang": "und",
            "languages": [],
            "scripts": [],
            "is_rtl": is_rtl,
            "is_multilingual": False,
            "code_switching": False,
            "scores": {},
        }

    lang_weights: Dict[str, float] = {}
    kana_cnt = counts.get("Hiragana", 0) + counts.get("Katakana", 0)
    han_cnt = counts.get("Han", 0)
    hangul_cnt = counts.get("Hangul", 0)

    if kana_cnt > 0:
        lang_weights["ja"] = float(kana_cnt + han_cnt)
    elif han_cnt > 0:
        if hangul_cnt > 0 and hangul_cnt >= han_cnt * 2:
            lang_weights["ko"] = float(hangul_cnt + han_cnt)
        else:
            lang_weights["zh"] = float(han_cnt)

    if hangul_cnt > 0 and "ko" not in lang_weights:
        lang_weights["ko"] = float(hangul_cnt)

    for sc_name, iso_code in SCRIPT_TO_LANG.items():
        if sc_name != "Hangul" and (cnt := counts.get(sc_name, 0)) > 0:
            lang_weights[iso_code] = lang_weights.get(iso_code, 0.0) + float(cnt)

    latin_cnt = counts.get("Latin", 0)
    if latin_cnt > 0:
        latin_scores = _score_latin_languages(raw)
        latin_sum = sum(latin_scores.values()) or 1.0
        for lg, sc_val in latin_scores.items():
            lang_weights[lg] = lang_weights.get(lg, 0.0) + float(latin_cnt) * (sc_val / latin_sum)

    total_weight = sum(lang_weights.values()) or 1.0
    normalized_scores = {
        k: round(v / total_weight, 4) for k, v in sorted(lang_weights.items(), key=lambda kv: (-kv[1], kv[0]))
    }
    ordered_langs = [
        lg for lg, ratio in normalized_scores.items() if ratio >= 0.12 or lang_weights[lg] >= 12.0
    ] or [next(iter(normalized_scores))]

    primary_lang = ordered_langs[0] if ordered_langs else "und"
    is_multilingual = len(ordered_langs) > 1
    code_switching = is_multilingual and (
        len([lg for lg in ordered_langs if normalized_scores.get(lg, 0.0) >= 0.10]) >= 2
        or (len(scripts) >= 2 and not (set(scripts) <= {"Han", "Hiragana", "Katakana"}))
    )
    return {
        "primary_lang": primary_lang,
        "languages": ordered_langs,
        "scripts": scripts,
        "is_rtl": is_rtl,
        "is_multilingual": is_multilingual,
        "code_switching": code_switching,
        "scores": normalized_scores,
    }


def _score_cjk_decoded(text: str, encoding: str) -> float:
    han = sum(1 for ch in text if 0x4E00 <= ord(ch) <= 0x9FFF)
    cjk_punct = sum(1 for ch in text if 0x3000 <= ord(ch) <= 0x303F or 0xFF00 <= ord(ch) <= 0xFFEF)
    if encoding == "gb18030":
        common_simp = sum(1 for ch in text if ch in COMMON_ZH_SIMPLIFIED)
        pua = sum(1 for ch in text if 0xE000 <= ord(ch) <= 0xF8FF)
        return han * 4.5 + common_simp * 6.0 + cjk_punct * 3.0 - pua * 20.0
    if encoding == "big5":
        common_trad = sum(1 for ch in text if ch in COMMON_ZH_TRADITIONAL)
        return han * 4.0 + common_trad * 6.5 + cjk_punct * 3.0
    if encoding == "shift_jis":
        kana = sum(1 for ch in text if 0x3040 <= ord(ch) <= 0x30FF)
        half_kana = sum(1 for ch in text if 0xFF65 <= ord(ch) <= 0xFF9F)
        return kana * 10.0 + han * 4.0 - half_kana * 2.0
    hangul = sum(1 for ch in text if 0xAC00 <= ord(ch) <= 0xD7A3)
    common_ko = sum(1 for ch in text if ch in COMMON_KO_SYLLABLES)
    mixed = len(re.findall(r"[\uAC00-\uD7A3][\u4E00-\u9FFF]|[\u4E00-\u9FFF][\uAC00-\uD7A3]", text))
    return hangul * 3.5 + common_ko * 8.0 + han * 1.5 - mixed * 12.0


def _score_decoded_candidate(text: str, encoding: str) -> float:
    """Score naturalness of a legacy-encoding decoded candidate string."""
    if not text:
        return -1000.0
    n = len(text)
    bad_ctrl = sum(
        1 for ch in text if (ord(ch) < 32 and ch not in "\r\n\t") or (0x7F <= ord(ch) <= 0x9F) or ch == "\ufffd"
    )
    if bad_ctrl > max(1, n * 0.02):
        return -500.0 - bad_ctrl * 10.0

    score = -bad_ctrl * 25.0
    if encoding in {"gb18030", "big5", "shift_jis", "euc-kr"}:
        return score + _score_cjk_decoded(text, encoding)
    if encoding == "cp1258":
        comb_tones = sum(1 for ch in text if ch in "\u0300\u0301\u0303\u0309\u0323")
        vi_precomp = sum(1 for ch in text if ch in "ăâđêôơưĂÂĐÊÔƠƯ")
        valid_pairs = len(re.findall(r"[AEIOUYaeiouyăâêôơưĂÂÊÔƠƯ][\u0300\u0301\u0303\u0309\u0323]", text))
        weird = sum(1 for ch in text if ord(ch) > 127 and ch not in "\u0300\u0301\u0303\u0309\u0323" and not ch.isalpha())
        return score + valid_pairs * 10.0 + vi_precomp * 5.0 - max(0, comb_tones - valid_pairs) * 15.0 - weird * 3.0
    if encoding == "cp1251":
        cyr_words = re.findall(r"[А-Яа-яЁё]{2,}", text)
        natural_chars = sum(len(w) for w in cyr_words if w.islower() or w.istitle() or w.isupper())
        weird_case = sum(1 for w in cyr_words if not (w.islower() or w.istitle() or w.isupper()))
        isolated = sum(1 for ch in text if 0x0400 <= ord(ch) <= 0x04FF) - sum(len(w) for w in cyr_words)
        return score + natural_chars * 6.5 - weird_case * 18.0 - max(0, isolated) * 3.0
    if encoding == "cp1256":
        ar_chars = sum(len(w) for w in re.findall(r"[\u0621-\u064A]{2,}", text))
        mixed = len(re.findall(r"[\u0621-\u064A][À-ÿ]|[À-ÿ][\u0621-\u064A]", text))
        return score + ar_chars * 6.5 - mixed * 18.0
    lat_acc = sum(1 for ch in text if 0x00C0 <= ord(ch) <= 0x00FF and ch.isalpha())
    weird = sum(1 for ch in text if 0x00A0 <= ord(ch) <= 0x00BF)
    return score + lat_acc * 2.5 - weird * 2.0 + 0.5


def _try_decode_unicode_fast(raw: bytes) -> Optional[Tuple[str, str]]:
    if raw.startswith(b"\xef\xbb\xbf"):
        try:
            return raw.decode("utf-8-sig"), "utf-8-sig"
        except UnicodeDecodeError:
            pass
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        try:
            return raw.decode("utf-16"), "utf-16"
        except UnicodeDecodeError:
            pass
    if len(raw) >= 4 and len(raw) % 2 == 0:
        sample = raw[:512]
        even_nulls = sum(1 for b in sample[0::2] if b == 0)
        odd_nulls = sum(1 for b in sample[1::2] if b == 0)
        half = max(1, len(sample) // 2)
        for ratio_a, ratio_b, enc in ((odd_nulls / half, even_nulls / half, "utf-16-le"), (even_nulls / half, odd_nulls / half, "utf-16-be")):
            if ratio_a > 0.35 and ratio_b < 0.05:
                try:
                    return raw.decode(enc), "utf-16"
                except UnicodeDecodeError:
                    pass
    try:
        return raw.decode("utf-8"), "utf-8"
    except UnicodeDecodeError:
        return None


def decode_bytes_smart(raw: bytes) -> Tuple[str, str]:
    """Auto-detect encoding (UTF-8/BOM/UTF-16/CP1258/GB18030/Shift-JIS/Big5/EUC-KR/CP1251/CP1256/Latin-1) and decode."""
    if not raw:
        return "", "utf-8"
    fast = _try_decode_unicode_fast(raw)
    if fast is not None:
        return fast

    best_text: Optional[str] = None
    best_enc = "latin-1"
    best_score = -1e9
    for enc in ("cp1258", "gb18030", "shift_jis", "big5", "euc-kr", "cp1251", "cp1256", "latin-1"):
        try:
            decoded = raw.decode(enc)
        except UnicodeDecodeError:
            continue
        sc = _score_decoded_candidate(decoded, enc)
        if sc > best_score:
            best_score, best_text, best_enc = sc, decoded, enc
    if best_text is not None:
        return best_text, best_enc
    return raw.decode("latin-1", errors="replace"), "latin-1"


def _iter_grapheme_clusters(text: str) -> List[str]:
    """Split Unicode text into grapheme clusters preserving combining marks and ZWJ sequences."""
    if not text:
        return []
    clusters: List[str] = []
    cur: List[str] = []
    i, n = 0, len(text)
    while i < n:
        ch = text[i]
        cat = unicodedata.category(ch)
        cp = ord(ch)
        is_combining = cat in {"Mn", "Mc", "Me"} or (0xFE00 <= cp <= 0xFE0F) or (0xE0100 <= cp <= 0xE01EF)
        if not cur or is_combining or cur[-1] == "\u200d":
            cur.append(ch)
        elif ch == "\u200d":
            cur.append(ch)
            if i + 1 < n:
                i += 1
                cur.append(text[i])
        elif (0x1F1E6 <= cp <= 0x1F1FF) and len(cur) == 1 and (0x1F1E6 <= ord(cur[0]) <= 0x1F1FF):
            cur.append(ch)
        else:
            clusters.append("".join(cur))
            cur = [ch]
        i += 1
    if cur:
        clusters.append("".join(cur))
    return clusters


def tokenize_multilingual(text: str) -> List[str]:
    """Multilingual tokenizer for FTS5/RAG: spaced words + unigrams/bigrams for CJK/Thai/Lao/Khmer/Myanmar."""
    nfc = unicodedata.normalize("NFC", str(text or ""))
    if not nfc.strip():
        return []
    tokens: List[str] = []
    spaced_buf: List[str] = []
    unspaced_buf: List[str] = []

    def _flush_spaced() -> None:
        if spaced_buf:
            if tok := "".join(spaced_buf).strip("-_'’").lower():
                tokens.append(tok)
            spaced_buf.clear()

    def _flush_unspaced() -> None:
        if unspaced_buf:
            tokens.extend(unspaced_buf)
            tokens.extend(unspaced_buf[idx] + unspaced_buf[idx + 1] for idx in range(len(unspaced_buf) - 1))
            unspaced_buf.clear()

    for cl in _iter_grapheme_clusters(nfc):
        base = cl[0]
        sc = _classify_char_script(base)
        if sc in UNSPACED_SCRIPTS:
            _flush_spaced()
            unspaced_buf.append(cl)
        elif sc is not None or unicodedata.category(base).startswith("N"):
            _flush_unspaced()
            spaced_buf.append(cl)
        elif base in {"-", "_", "'", "’"} and spaced_buf:
            spaced_buf.append(cl)
        else:
            _flush_spaced()
            _flush_unspaced()
    _flush_spaced()
    _flush_unspaced()
    return tokens


def count_words_multilingual(text: str) -> int:
    """Count words accurately across spaced scripts (Latin/VI/Cyrillic/RTL) and unspaced CJK/SEA scripts."""
    nfc = unicodedata.normalize("NFC", str(text or ""))
    if not nfc.strip():
        return 0
    word_count = 0
    in_spaced_word = False
    sea_run_clusters = 0

    def _flush_sea() -> None:
        nonlocal word_count, sea_run_clusters
        if sea_run_clusters > 0:
            word_count += max(1, math.ceil(sea_run_clusters / 3.0))
            sea_run_clusters = 0

    for cl in _iter_grapheme_clusters(nfc):
        base = cl[0]
        sc = _classify_char_script(base)
        if sc in UNSPACED_IDEOGRAPHIC_SCRIPTS:
            _flush_sea()
            if in_spaced_word:
                word_count += 1
                in_spaced_word = False
            word_count += 1
        elif sc in UNSPACED_SEA_SCRIPTS:
            if in_spaced_word:
                word_count += 1
                in_spaced_word = False
            sea_run_clusters += 1
        elif sc is not None or unicodedata.category(base).startswith("N"):
            _flush_sea()
            in_spaced_word = True
        elif base in {"-", "'", "’"} and in_spaced_word:
            continue
        else:
            _flush_sea()
            if in_spaced_word:
                word_count += 1
                in_spaced_word = False
    _flush_sea()
    return word_count + (1 if in_spaced_word else 0)


def safe_multilingual_slug(text: str, max_len: int = 56) -> str:
    """Create a filename-safe multilingual slug respecting word & grapheme cluster boundaries."""
    limit = max(1, int(max_len))
    cleaned = _INVALID_FILENAME_CHARS_RE.sub(" ", _BIDI_RE.sub("", unicodedata.normalize("NFC", str(text or ""))))
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if not cleaned:
        return "untitled"

    clusters = _iter_grapheme_clusters(cleaned)
    if len(cleaned) > limit:
        kept: List[str] = []
        total_len = 0
        for cl in clusters:
            if total_len + len(cl) > limit:
                break
            kept.append(cl)
            total_len += len(cl)
        truncated = "".join(kept)
        if len(kept) < len(clusters):
            next_base = clusters[len(kept)][0]
            last_base = kept[-1][0] if kept else ""
            if (
                not next_base.isspace()
                and not last_base.isspace()
                and _classify_char_script(next_base) not in UNSPACED_SCRIPTS
                and (_classify_char_script(last_base) if last_base else None) not in UNSPACED_SCRIPTS
            ):
                last_sep = max(truncated.rfind(" "), truncated.rfind("-"), truncated.rfind("_"))
                if last_sep >= max(1, int(limit * 0.4)):
                    truncated = truncated[:last_sep]
        cleaned = truncated

    trailing_dangling = " \t\r\n—–-,:;([{./\\_-~·•"
    leading_dangling = " \t\r\n.,:;)]}./\\_-~·•"
    cleaned = cleaned.rstrip(trailing_dangling).lstrip(leading_dangling).strip()
    if not cleaned:
        return "untitled"
    if cleaned.upper() in WINDOWS_RESERVED_NAMES:
        cleaned = f"_{cleaned}"
        if len(cleaned) > limit:
            cleaned = cleaned[:limit].rstrip(trailing_dangling) or "untitled"
    return cleaned


def detect_multilingual_ipi(text: str) -> Dict[str, Any]:
    """Detect Indirect Prompt Injection across 10 languages plus BiDi Trojan Source controls."""
    raw = str(text or "")
    bidi_matches = _BIDI_RE.findall(raw)
    bidi_chars_found = sorted({f"U+{ord(ch):04X}" for ch in bidi_matches})
    bidi_detected = bool(bidi_matches)
    normalized = _INVISIBLE_STRIP_RE.sub("", unicodedata.normalize("NFKC", raw))

    matched_patterns: List[str] = []
    matched_langs: List[str] = []
    for lang, label, pat in MULTILINGUAL_IPI_PATTERNS:
        if pat.search(normalized):
            matched_patterns.append(label)
            if lang not in matched_langs:
                matched_langs.append(lang)
    if bidi_detected:
        matched_patterns.append("bidi_trojan_source")

    ipi_suspected = bool(matched_patterns)
    risk_level = (
        "critical" if (bidi_detected and len(matched_patterns) >= 2)
        else ("high" if (bidi_detected or len(matched_patterns) >= 2) else ("medium" if matched_patterns else "none"))
    )
    return {
        "ipi_suspected": ipi_suspected,
        "detected": ipi_suspected,
        "risk_level": risk_level,
        "matched_patterns": matched_patterns,
        "matched_languages": matched_langs,
        "pattern_count": len(matched_patterns),
        "bidi_trojan_detected": bidi_detected,
        "bidi_trojan": bidi_detected,
        "bidi_chars_found": bidi_chars_found,
        "bidi_count": len(bidi_matches),
    }


def _build_font_index(roots: Iterable[Path]) -> Dict[str, str]:
    cache_key = "|".join(str(r) for r in roots)
    if cache_key in _FONT_INDEX_CACHE:
        return _FONT_INDEX_CACHE[cache_key]
    index: Dict[str, str] = {}
    valid_exts = (".ttf", ".ttc", ".otf")
    for root in roots:
        if not root.is_dir():
            continue
        try:
            for dirpath, _dirnames, filenames in os.walk(root):
                for fname in filenames:
                    low = fname.lower()
                    if low.endswith(valid_exts) and low not in index:
                        index[low] = str(Path(dirpath) / fname)
        except OSError:
            continue
    _FONT_INDEX_CACHE[cache_key] = index
    return index


def _font_search_roots() -> List[Path]:
    sys_name = platform.system()
    if sys_name == "Windows":
        windir = os.environ.get("WINDIR", r"C:\Windows")
        local_app = os.environ.get("LOCALAPPDATA", "")
        roots = [Path(windir) / "Fonts"]
        if local_app:
            roots.append(Path(local_app) / "Microsoft" / "Windows" / "Fonts")
        return roots
    if sys_name == "Darwin":
        return [Path("/System/Library/Fonts"), Path("/Library/Fonts"), Path.home() / "Library" / "Fonts"]
    return [
        Path("/usr/share/fonts"),
        Path("/usr/local/share/fonts"),
        Path.home() / ".local" / "share" / "fonts",
        Path.home() / ".fonts",
        Path("/system/fonts"),
    ]


def _pick_first_font(candidates: Sequence[str], font_index: Dict[str, str]) -> Optional[str]:
    for name in candidates:
        low = name.lower()
        if low in font_index:
            return font_index[low]
        prefix = low.rstrip("*")
        for fname, fpath in font_index.items():
            if fname.startswith(prefix):
                return fpath
    return None


def resolve_system_font_for_scripts(scripts: Sequence[str]) -> Optional[str]:
    """Locate the best installed TrueType/OpenType font path for the given scripts across OSes."""
    font_index = _build_font_index(_font_search_roots())
    if not font_index:
        return None
    script_set = {str(s).strip() for s in scripts if str(s).strip()}
    cands: List[str] = []
    for group_scripts, fonts in SCRIPT_FONT_CANDIDATES:
        if script_set & group_scripts:
            cands.extend(fonts)
    cands.extend(DEFAULT_FONT_CANDIDATES)
    return _pick_first_font(cands, font_index)


__all__ = [
    "BIDI_CONTROL_CHARS",
    "RTL_SCRIPTS",
    "SUPPORTED_SCRIPTS",
    "UNSPACED_IDEOGRAPHIC_SCRIPTS",
    "UNSPACED_SCRIPTS",
    "UNSPACED_SEA_SCRIPTS",
    "count_words_multilingual",
    "decode_bytes_smart",
    "detect_languages",
    "detect_multilingual_ipi",
    "detect_scripts",
    "resolve_system_font_for_scripts",
    "safe_multilingual_slug",
    "script_distribution",
    "tokenize_multilingual",
]

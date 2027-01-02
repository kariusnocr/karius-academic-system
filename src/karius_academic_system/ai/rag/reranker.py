"""Stage 2 Reranker: Vietnamese NFC fidelity + ColBERT-style Late-Interaction MaxSim + KG weights + Ollama & Plugin hooks (`ai/rag/reranker.py`)."""

from __future__ import annotations

import math
import re
import unicodedata
from typing import Any, Callable, Dict, FrozenSet, List, Mapping, NamedTuple, Optional, Sequence, Set, Tuple

from karius_academic_system import core as sc
from karius_academic_system.ai.rag.embedder import _NON_SPACE_SCRIPT_RE, _STOPWORDS_NFC, _dispatch_post_json, _tokenize_ascii, _tokenize_nfc
from karius_academic_system.foundation.multilingual import tokenize_multilingual
from karius_academic_system.ops.kg.weights import KG_RELATION_WEIGHTS, get_relation_weight
from karius_academic_system.store.sqlite_store import StorageDB

DEFAULT_OLLAMA_RERANKER_MODEL = "bge-reranker-v2-m3"

_LATEX_TO_UNICODE: Dict[str, str] = {
    r"\alpha": "α", r"\beta": "β", r"\gamma": "γ", r"\delta": "δ", r"\epsilon": "ε", r"\varepsilon": "ε", r"\zeta": "ζ", r"\eta": "η",
    r"\theta": "θ", r"\vartheta": "θ", r"\iota": "ι", r"\kappa": "κ", r"\lambda": "λ", r"\mu": "μ", r"\nu": "ν", r"\xi": "ξ",
    r"\pi": "π", r"\rho": "ρ", r"\sigma": "σ", r"\tau": "τ", r"\upsilon": "υ", r"\phi": "φ", r"\varphi": "φ", r"\chi": "χ", r"\psi": "ψ", r"\omega": "ω",
    r"\Gamma": "Γ", r"\Delta": "Δ", r"\Theta": "Θ", r"\Lambda": "Λ", r"\Xi": "Ξ", r"\Pi": "Π", r"\Sigma": "Σ", r"\Phi": "Φ", r"\Psi": "Ψ", r"\Omega": "Ω",
    r"\hbar": "ℏ", r"\nabla": "∇", r"\partial": "∂", r"\sum": "∑", r"\int": "∫", r"\iint": "∬", r"\iiint": "∭", r"\oint": "∮", r"\prod": "∏", r"\infty": "∞",
    r"\pm": "±", r"\mp": "∓", r"\times": "×", r"\cdot": "·", r"\div": "÷", r"\leq": "≤", r"\le": "≤", r"\geq": "≥", r"\ge": "≥", r"\neq": "≠", r"\ne": "≠",
    r"\approx": "≈", r"\equiv": "≡", r"\propto": "∝", r"\to": "→", r"\rightarrow": "→", r"\Rightarrow": "⇒", r"\leftrightarrow": "↔", r"\Leftrightarrow": "⇔",
    r"\in": "∈", r"\notin": "∉", r"\subset": "⊂", r"\supset": "⊃", r"\cup": "∪", r"\cap": "∩", r"\forall": "∀", r"\exists": "∃", r"\sqrt": "√", r"\degree": "°", r"\angstrom": "Å",
}
_UNICODE_MATH_CHARS: FrozenSet[str] = frozenset(_LATEX_TO_UNICODE.values()) | frozenset({"⋅", "µ"})
_LATEX_LAYOUT_MACROS: FrozenSet[str] = frozenset({
    r"\mathbf", r"\boldsymbol", r"\mathrm", r"\mathit", r"\mathcal", r"\mathbb", r"\text", r"\vec",
    r"\hat", r"\bar", r"\tilde", r"\left", r"\right", r"\begin", r"\end", r"\ce", r"\displaystyle", r"\limits",
})
_SUP_TO_ASCII = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻", "0123456789+-")
_SUB_TO_ASCII = str.maketrans("₀₁₂₃₄₅₆₇₈₉₊₋", "0123456789+-")

DEFAULT_BILINGUAL_GLOSSARY: Dict[str, Tuple[str, ...]] = {
    "phương trình": ("equation", "equations"), "lượng tử": ("quantum",), "ma trận": ("matrix", "matrices"),
    "đạo hàm": ("derivative", "derivatives"), "tích phân": ("integral", "integrals"), "xác suất": ("probability",),
    "đồ thị tri thức": ("knowledge graph", "knowledge graphs"), "trích dẫn": ("citation", "citations"),
    "ngữ nghĩa": ("semantic", "semantics"), "năng lượng": ("energy",), "hàm sóng": ("wavefunction", "wave function"),
    "nhiệt động lực học": ("thermodynamics", "thermodynamic"), "mạng nơ-ron": ("neural network", "neural networks"),
    "điện từ": ("electromagnetic", "electromagnetism"), "tương đối": ("relativity", "relativistic"),
    "giải tích": ("calculus", "analysis"), "tối ưu hóa": ("optimization",), "đại số tuyến tính": ("linear algebra",),
    "cơ học": ("mechanics",), "hóa học": ("chemistry", "chemical"), "vật lý": ("physics", "physical"),
    "nhiệt độ": ("temperature",), "vận tốc": ("velocity",), "gia tốc": ("acceleration",),
}

_REGEX_EXTRACTORS: Tuple[Tuple[re.Pattern[str], str, int, bool], ...] = (
    (re.compile(r"\\begin\{([A-Za-z*]+)\}"), "formula", 0, True),
    (re.compile(r"\\ce\{([^{}]+)\}"), "formula", 0, True),
    (re.compile(r"\\(?:mathbf|boldsymbol|vec|hat|bar|tilde|mathrm|mathit|mathcal|mathbb|text)\{([^{}]+)\}"), "formula", 1, True),
    (re.compile(r"(?<![A-Za-z0-9])([A-Za-zα-ωΑ-Ω][A-Za-z0-9_]*)\s*=\s*([A-Za-z0-9α-ωΑ-Ω^_{}()/*+\-·²³¹⁰⁻⁺₀₁₂₃₄₅₆₇₈₉]+)"), "formula", 0, False),
    (re.compile(r"(?<![A-Za-z0-9\\])([A-Za-zµμΩÅ°]+(?:[⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻]+|\^[-+]?\d+)?(?:[/·⋅][A-Za-zµμΩÅ°]+(?:[⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻]+|\^[-+]?\d+)?)+)(?![A-Za-z0-9])"), "si_unit", 1, True),
    (re.compile(r"(?<![A-Za-z0-9\\])(?=[A-Za-z0-9₀₁₂₃₄₅₆₇₈₉]*[₀₁₂₃₄₅₆₇₈₉\d])(?:[A-Z][a-z]?[₀₁₂₃₄₅₆₇₈₉\d]*)+(?:[⁺⁻])?(?![A-Za-z0-9])"), "si_unit", 0, True),
    (re.compile(r"(?<![A-Za-z0-9\\])[A-Za-zµμΩÅ]+[⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻]+(?![A-Za-z0-9])"), "si_unit", 0, True),
)
_LATEX_MACRO_RE = re.compile(r"\\[A-Za-z]+")
_CHEM_SUB_RE = _REGEX_EXTRACTORS[5][0]
_MATH_VAR_RE = re.compile(
    r"(?:(?<=[∇∂∑∫·⋅×=±≤≥≠≈→⇒∈√^_])|(?<=[∇∂∑∫·⋅×=±≤≥≠≈→⇒∈√^_]\s))([A-Za-z])(?![A-Za-z0-9])"
    r"|(?<![A-Za-z0-9\\])([A-Za-z])(?=\s*[=·⋅×^_])"
)
_WORD_NFC_RE = re.compile(r"[^\W_]+(?:-[^\W_]+)*", re.UNICODE)
_UNIT_FACTOR_RE = re.compile(r"^([A-Za-zµμΩÅ°]+)(?:\^([-+]?\d+)|([⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻]+))?$")
_KIND_WEIGHTS: Dict[str, float] = {"formula": 2.2, "si_unit": 1.9, "phrase": 2.0, "term": 1.0}


class _SciToken(NamedTuple):
    text: str
    kind: str
    canon: str
    ascii_fold: str
    pos: int
    phrase_group: int = -1


def _build_bidirectional_glossary(extra: Optional[Mapping[str, Any]] = None) -> Tuple[Dict[str, FrozenSet[str]], Tuple[Tuple[str, str], ...]]:
    """Build NFC-safe bidirectional cross-lingual glossary lookup and multi-word phrase pairs."""
    raw_map: Dict[str, Set[str]] = {}

    def _add(a: str, b: str) -> None:
        na, nb = unicodedata.normalize("NFC", a).strip().lower(), unicodedata.normalize("NFC", b).strip().lower()
        if na and nb and na != nb:
            raw_map.setdefault(na, set()).add(nb)
            raw_map.setdefault(nb, set()).add(na)

    for src, targets in DEFAULT_BILINGUAL_GLOSSARY.items():
        for tgt in targets:
            _add(src, tgt)
    for src, val in (extra or {}).items():
        items = [val] if isinstance(val, str) else list(val) if isinstance(val, (list, tuple, set, frozenset)) else []
        for tgt in items:
            _add(str(src), str(tgt))
    frozen = {k: frozenset(v) for k, v in raw_map.items()}
    phrases = tuple((k, sc.strip_accents(k)) for k in sorted((k for k in frozen if " " in k or "-" in k), key=len, reverse=True))
    return frozen, phrases


_DEFAULT_GLOSSARY_MAP, _DEFAULT_GLOSSARY_PHRASES = _build_bidirectional_glossary()


def _parse_unit_factors(segment: str, sign: int, counts: Dict[str, int]) -> bool:
    for part in (p.strip() for p in re.split(r"[·⋅*]", segment) if p.strip()):
        m = _UNIT_FACTOR_RE.match(part)
        if not m:
            return False
        base = m.group(1).replace("µ", "μ").lower()
        exp_str = m.group(2) if m.group(2) is not None else (m.group(3).translate(_SUP_TO_ASCII) if m.group(3) else "1")
        counts[base] = counts.get(base, 0) + (sign * int(exp_str))
    return True


def _canonical_si_unit(raw: str) -> str:
    norm = raw.replace("⋅", "·").replace("µ", "μ").strip()
    parts = norm.split("/")
    counts: Dict[str, int] = {}
    if len(parts) <= 2 and _parse_unit_factors(parts[0], 1, counts) and (len(parts) == 1 or _parse_unit_factors(parts[1], -1, counts)):
        items = sorted((k, v) for k, v in counts.items() if v != 0)
        if items:
            return "si:" + "*".join(f"{k}^{v}" for k, v in items)
    return norm.translate(_SUP_TO_ASCII).translate(_SUB_TO_ASCII).lower()


_WS_RE = re.compile(r"\s+")
_EQ_STRIP_RE = re.compile(r"[\s^_{}]")


def _canonical_formula_key(raw: str, kind: str) -> str:
    if raw in _LATEX_TO_UNICODE:
        return _LATEX_TO_UNICODE[raw]
    if raw in {"⋅", "µ"}:
        return "·" if raw == "⋅" else "μ"
    if raw.startswith(r"\begin{") and raw.endswith("}"):
        return f"env:{raw[7:-1].lower()}"
    if raw.startswith(r"\ce{") and raw.endswith("}"):
        return f"chem:{_WS_RE.sub('', raw[4:-1]).translate(_SUB_TO_ASCII).translate(_SUP_TO_ASCII).lower()}"
    if kind == "si_unit":
        if not any(s in raw for s in ("/", "·", "⋅")) and _CHEM_SUB_RE.fullmatch(raw):
            return f"chem:{raw.translate(_SUB_TO_ASCII).translate(_SUP_TO_ASCII).lower()}"
        return _canonical_si_unit(raw)
    if kind == "formula" and "=" in raw:
        return f"eq:{_EQ_STRIP_RE.sub('', raw).translate(_SUP_TO_ASCII).translate(_SUB_TO_ASCII).lower()}"
    return raw.lower()


def _span_inside(spans: Sequence[Tuple[int, int]], s: int, e: int) -> bool:
    return any(cs <= s and e <= ce for cs, ce in spans)


def _collect_regex_formula_tokens(nfc_text: str, push_fn: Callable[[str, str, int], None], captured: List[Tuple[int, int]], word_blocked: List[Tuple[int, int]]) -> None:
    has_bs, has_eq, is_ascii = "\\" in nfc_text, "=" in nfc_text, nfc_text.isascii()
    for idx_r, (pat, kind, grp, exclusive) in enumerate(_REGEX_EXTRACTORS):
        if (idx_r < 3 and not has_bs) or (idx_r == 3 and not has_eq) or (idx_r == 6 and is_ascii):
            continue
        for m in pat.finditer(nfc_text):
            s, e = m.start(), m.end()
            if _span_inside(captured, s, e) or (kind == "si_unit" and _span_inside(word_blocked, s, e)):
                continue
            push_fn(m.group(grp), kind, m.start(grp))
            word_blocked.append((s, e))
            if exclusive:
                captured.append((s, e))


def _extract_formula_and_unit_tokens(nfc_text: str) -> Tuple[List[_SciToken], List[Tuple[int, int]]]:
    tokens: List[_SciToken] = []
    seen: Set[Tuple[int, str]] = set()
    captured: List[Tuple[int, int]] = []
    word_blocked: List[Tuple[int, int]] = []

    def _push(raw: str, kind: str, pos: int) -> None:
        raw = raw.strip()
        if raw and (pos, raw) not in seen:
            seen.add((pos, raw))
            tokens.append(_SciToken(raw, kind, _canonical_formula_key(raw, kind), sc.strip_accents(raw).lower(), pos))

    _collect_regex_formula_tokens(nfc_text, _push, captured, word_blocked)
    has_bs, has_eq, is_ascii = "\\" in nfc_text, "=" in nfc_text, nfc_text.isascii()
    for m in (_LATEX_MACRO_RE.finditer(nfc_text) if has_bs else ()):
        if m.group(0) not in _LATEX_LAYOUT_MACROS and not _span_inside(captured, m.start(), m.end()):
            _push(m.group(0), "formula", m.start())
    for idx, ch in (() if is_ascii else enumerate(nfc_text)):
        if ch in _UNICODE_MATH_CHARS and not _span_inside(captured, idx, idx + 1):
            _push(ch, "formula", idx)
    if has_eq or not is_ascii or "^" in nfc_text or "_" in nfc_text:
        for m in _MATH_VAR_RE.finditer(nfc_text):
            if not _span_inside(captured, m.start(), m.end()):
                _push(m.group(1) or m.group(2) or "", "formula", m.start())
    return tokens, word_blocked


def _extract_phrase_tokens(lower_nfc: str, glossary_phrases: Sequence[Tuple[str, str]]) -> Tuple[List[_SciToken], List[Tuple[int, int, int]]]:
    lower_ascii = lower_nfc if lower_nfc.isascii() else sc.strip_accents(lower_nfc)
    out: List[_SciToken] = []
    spans: List[Tuple[int, int, int]] = []
    for phrase, p_ascii in glossary_phrases:
        start = lower_nfc.find(phrase)
        if start >= 0:
            gid = len(spans)
            spans.append((start, start + len(phrase), gid))
            out.append(_SciToken(phrase, "phrase", phrase, p_ascii, start, gid))
        elif p_ascii != phrase and (a_start := lower_ascii.find(p_ascii)) >= 0:
            gid = len(spans)
            raw_slice = lower_nfc[a_start : a_start + len(p_ascii)]
            spans.append((a_start, a_start + len(p_ascii), gid))
            out.append(_SciToken(raw_slice, "phrase", raw_slice, p_ascii, a_start, gid))
    return out, spans


def _append_non_space_tokens(lower_nfc: str, tokens: List[_SciToken], seen_word_pos: Set[Tuple[int, str]]) -> None:
    cursor_by_tok: Dict[str, int] = {}
    for mtok in tokenize_multilingual(lower_nfc):
        if not mtok or mtok in _STOPWORDS_NFC or not _NON_SPACE_SCRIPT_RE.search(mtok):
            continue
        pos = lower_nfc.find(mtok, cursor_by_tok.get(mtok, 0))
        pos = max(0, lower_nfc.find(mtok)) if pos < 0 else pos
        cursor_by_tok[mtok] = pos + 1
        if (pos, mtok) not in seen_word_pos:
            seen_word_pos.add((pos, mtok))
            tokens.append(_SciToken(mtok, "term", mtok, sc.strip_accents(mtok), pos, -1))


def tokenize_scientific_terms(text: str, *, glossary_phrases: Sequence[Tuple[str, str]] = _DEFAULT_GLOSSARY_PHRASES) -> List[_SciToken]:
    """NFC-safe tokenizer for STEM formulas, SI units, Greek/LaTeX symbols, and bilingual VN-EN terms."""
    nfc_text = unicodedata.normalize("NFC", text or "")
    if not nfc_text.strip():
        return []
    tokens, captured = _extract_formula_and_unit_tokens(nfc_text)
    lower_nfc = nfc_text.lower()
    p_tokens, phrase_spans = _extract_phrase_tokens(lower_nfc, glossary_phrases)
    tokens.extend(p_tokens)
    seen_word_pos: Set[Tuple[int, str]] = set()
    for m in _WORD_NFC_RE.finditer(lower_nfc):
        if (m.start() > 0 and nfc_text[m.start() - 1] == "\\") or any(cs <= m.start() and m.end() <= ce for cs, ce in captured):
            continue
        word = m.group(0)
        if len(word) < 2 or word in _STOPWORDS_NFC or any(ch in _UNICODE_MATH_CHARS for ch in word):
            continue
        gid = next((pg for ps, pe, pg in phrase_spans if ps <= m.start() and m.end() <= pe), -1)
        tokens.append(_SciToken(word, "term", word, sc.strip_accents(word), m.start(), gid))
        seen_word_pos.add((m.start(), word))
    if _NON_SPACE_SCRIPT_RE.search(lower_nfc):
        _append_non_space_tokens(lower_nfc, tokens, seen_word_pos)
    tokens.sort(key=lambda t: (t.pos, 0 if t.kind != "term" else 1))
    return [_SciToken(t.text, t.kind, t.canon, t.ascii_fold, idx, t.phrase_group) for idx, t in enumerate(tokens)]


def _char_trigrams(word: str) -> FrozenSet[str]:
    return frozenset(word[i : i + 3] for i in range(len(word) - 2)) if len(word) >= 3 else frozenset()


class _DocTokenIndex:
    """Fast O(1) lookup index for document tokens during MaxSim scoring."""

    __slots__ = ("ascii_pos", "canon_pos", "exact_pos", "trigrams", "words_for_jaccard")

    def __init__(self, tokens: Sequence[_SciToken]) -> None:
        self.exact_pos: Dict[str, List[int]] = {}
        self.canon_pos: Dict[str, List[int]] = {}
        self.ascii_pos: Dict[str, List[int]] = {}
        self.words_for_jaccard: Dict[str, int] = {}
        self.trigrams: Optional[List[Tuple[str, FrozenSet[str], int]]] = None
        for tok in tokens:
            self.exact_pos.setdefault(tok.text if tok.kind == "formula" else tok.text.lower(), []).append(tok.pos)
            self.canon_pos.setdefault(tok.canon, []).append(tok.pos)
            if tok.ascii_fold:
                self.ascii_pos.setdefault(tok.ascii_fold, []).append(tok.pos)
            if tok.kind == "term" and len(tok.ascii_fold) >= 4:
                self.words_for_jaccard.setdefault(tok.ascii_fold, tok.pos)

    def max_trigram_jaccard(self, q_ascii: str) -> Tuple[float, List[int]]:
        if len(q_ascii) < 4 or not self.words_for_jaccard:
            return 0.0, []
        if self.trigrams is None:
            self.trigrams = [(w, _char_trigrams(w), pos) for w, pos in self.words_for_jaccard.items()]
        q_tri, q_len = _char_trigrams(q_ascii), len(q_ascii)
        best_sim, best_pos = 0.0, -1
        for d_word, d_tri, d_pos in self.trigrams:
            if abs(len(d_word) - q_len) > 4:
                continue
            inter = len(q_tri & d_tri)
            if inter:
                jacc = inter / (len(q_tri) + len(d_tri) - inter)
                if jacc > best_sim:
                    best_sim, best_pos = jacc, d_pos
        return (min(0.84, best_sim), [best_pos]) if best_sim >= 0.65 else (0.0, [])


def _match_single_token(qt: _SciToken, doc_idx: _DocTokenIndex, glossary_map: Mapping[str, FrozenSet[str]]) -> Tuple[float, List[int]]:
    exact_key = qt.text if qt.kind == "formula" else qt.text.lower()
    if exact_key in doc_idx.exact_pos:
        return 1.0, doc_idx.exact_pos[exact_key]
    if qt.canon in doc_idx.canon_pos:
        return 0.96, doc_idx.canon_pos[qt.canon]
    for tr in glossary_map.get(qt.text.lower()) or glossary_map.get(qt.ascii_fold) or ():
        if tr in doc_idx.exact_pos:
            return 0.92, doc_idx.exact_pos[tr]
        tr_ascii = sc.strip_accents(tr)
        if tr_ascii in doc_idx.ascii_pos:
            return 0.92, doc_idx.ascii_pos[tr_ascii]
    if qt.kind in {"term", "phrase"} and len(qt.ascii_fold) >= 2 and qt.ascii_fold in doc_idx.ascii_pos:
        return 0.85, doc_idx.ascii_pos[qt.ascii_fold]
    return doc_idx.max_trigram_jaccard(qt.ascii_fold) if (qt.kind == "term" and len(qt.ascii_fold) >= 4) else (0.0, [])


def _compute_proximity_bonus(matched_pos_lists: Sequence[Sequence[int]], total_query_tokens: int) -> float:
    if len(matched_pos_lists) < 2 or total_query_tokens <= 1:
        return 0.0
    gaps = [
        min(abs(pa - pb) for pa in matched_pos_lists[i][:8] for pb in matched_pos_lists[i + 1][:8])
        for i in range(len(matched_pos_lists) - 1)
    ]
    avg_gap = sum(gaps) / len(gaps)
    return 0.0 if avg_gap > 12.0 else 0.08 * (1.0 - avg_gap / 13.0) * min(1.0, len(matched_pos_lists) / total_query_tokens)


def _score_tokens_maxsim(q_tokens: Sequence[_SciToken], doc_idx: _DocTokenIndex, glossary_map: Mapping[str, FrozenSet[str]], idf_map: Optional[Mapping[str, float]] = None) -> Tuple[float, List[str]]:
    if not q_tokens:
        return 0.0, []
    matches = [_match_single_token(qt, doc_idx, glossary_map) for qt in q_tokens]
    phrase_best = {
        qt.phrase_group: m for qt, m in zip(q_tokens, matches, strict=False)
        if qt.kind == "phrase" and qt.phrase_group >= 0 and m[0] >= 0.90
    }
    w_sum = tot_w = 0.0
    matched_pos: List[List[int]] = []
    matched_terms: List[str] = []
    seen_terms: Set[str] = set()
    for qt, (sim, positions) in zip(q_tokens, matches, strict=False):
        if qt.kind == "term" and qt.phrase_group in phrase_best and phrase_best[qt.phrase_group][0] > sim:
            sim, positions = phrase_best[qt.phrase_group]
        base_w = 1.3 if (qt.kind == "term" and (len(qt.text) >= 6 or any(c.isdigit() or c == "-" for c in qt.text))) else _KIND_WEIGHTS.get(qt.kind, 1.0)
        w = base_w * (idf_map.get(qt.canon, 1.0) if idf_map else 1.0)
        w_sum += w * sim
        tot_w += w
        if sim >= 0.80 and positions:
            matched_pos.append(positions)
        if sim >= 0.85 and qt.text not in seen_terms:
            seen_terms.add(qt.text)
            matched_terms.append(qt.text)
    avg_sim = (w_sum / tot_w) if tot_w > 0.0 else 0.0
    return min(1.0, avg_sim + _compute_proximity_bonus(matched_pos, len(q_tokens))), matched_terms


def late_interaction_score(query: str, text: str, *, bilingual_glossary: Optional[Mapping[str, Any]] = None) -> float:
    """Compute ColBERT-style Late-Interaction MaxSim score in `[0.0, 1.0]` for STEM formulas & bilingual terms."""
    glossary_map, phrases = _build_bidirectional_glossary(bilingual_glossary) if bilingual_glossary else (_DEFAULT_GLOSSARY_MAP, _DEFAULT_GLOSSARY_PHRASES)
    q_tokens = tokenize_scientific_terms(query, glossary_phrases=phrases)
    d_tokens = tokenize_scientific_terms(text, glossary_phrases=phrases) if q_tokens else []
    if not q_tokens or not d_tokens:
        return 0.0
    score, _ = _score_tokens_maxsim(q_tokens, _DocTokenIndex(d_tokens), glossary_map)
    return round(score, 6)


def _extract_candidate_text(cand: Mapping[str, Any], text_key: str) -> str:
    primary = str(cand.get(text_key) or "")
    title = f"{cand.get('name', '')} {cand.get('heading', '')}".strip()
    if primary:
        return f"{title}\n{primary}" if (title and text_key in {"text_content", "snippet"}) else primary
    fallback = str(cand.get("text_content") or cand.get("snippet") or cand.get("text") or "")
    return f"{title}\n{fallback}".strip() if title else fallback


def late_interaction_rerank(
    query: str, candidates: Sequence[Dict[str, Any]], *, top_k: Optional[int] = None,
    text_key: str = "text", score_key: str = "score", alpha: float = 0.45, bilingual_glossary: Optional[Mapping[str, Any]] = None,
) -> List[Dict[str, Any]]:
    """Rerank candidates using ColBERT-style Late-Interaction MaxSim blended with normalized base retrieval score."""
    if not candidates:
        return []
    eff_alpha = max(0.0, min(1.0, float(alpha)))
    glossary_map, phrases = _build_bidirectional_glossary(bilingual_glossary) if bilingual_glossary else (_DEFAULT_GLOSSARY_MAP, _DEFAULT_GLOSSARY_PHRASES)
    q_tokens = tokenize_scientific_terms(query, glossary_phrases=phrases)
    doc_indices: List[_DocTokenIndex] = []
    df_counts: Dict[str, int] = {}
    base_scores: List[float] = []
    for cand in candidates:
        d_idx = _DocTokenIndex(tokenize_scientific_terms(_extract_candidate_text(cand, text_key), glossary_phrases=phrases))
        doc_indices.append(d_idx)
        for ck in d_idx.canon_pos:
            df_counts[ck] = df_counts.get(ck, 0) + 1
        raw_sc = cand.get(score_key)
        base_scores.append(float((cand.get("rerank_score", cand.get("rrf_score", 0.0)) if raw_sc is None else raw_sc) or 0.0))
    n_docs, min_b, max_b = len(candidates), min(base_scores), max(base_scores)
    span_b = max_b - min_b
    idf_map = {qt.canon: 1.0 + 0.35 * math.log((n_docs + 1.0) / (df_counts.get(qt.canon, 0) + 1.0)) for qt in q_tokens}
    reranked: List[Tuple[float, float, float, Dict[str, Any]]] = []
    for cand, d_idx, b_score in zip(candidates, doc_indices, base_scores, strict=False):
        item = dict(cand)
        maxsim, matched_terms = _score_tokens_maxsim(q_tokens, d_idx, glossary_map, idf_map)
        norm_base = ((b_score - min_b) / span_b) if span_b > 1e-12 else (0.5 if max_b > 0.0 else 0.0)
        blended = (1.0 - eff_alpha) * norm_base + eff_alpha * maxsim
        item.setdefault("base_score", round(b_score, 6))
        item["late_interaction_score"], item["matched_formula_terms"], item[score_key] = round(maxsim, 6), matched_terms, round(blended, 6)
        if "rerank_score" in item and score_key != "rerank_score":
            item["rerank_score"] = round(blended, 6)
        prev_rr = str(item.get("reranker_used") or "").strip()
        item["reranker_used"] = f"{prev_rr}+late_interaction" if (prev_rr and "late_interaction" not in prev_rr) else (prev_rr or "late_interaction")
        reranked.append((blended, maxsim, b_score, item))
    reranked.sort(key=lambda r: (r[0], r[1], r[2]), reverse=True)
    ordered = [r[3] for r in reranked]
    return ordered[: max(0, int(top_k))] if top_k is not None else ordered


def _load_kg_degree_map(handle: StorageDB, doc_keys: Set[str]) -> Dict[str, float]:
    """Compute weighted Knowledge Graph degree for candidate documents using canonical `KG_RELATION_WEIGHTS`."""
    if not doc_keys:
        return {}
    try:
        with handle._lock:
            rows = handle._conn.execute("SELECT source_id, target_id, relation, weight FROM knowledge_links").fetchall()
    except Exception:
        return {}
    degrees: Dict[str, float] = {}
    default_w = KG_RELATION_WEIGHTS.get("wikilink", 0.8)
    for r in rows:
        sid, tid = str(r["source_id"] or ""), str(r["target_id"] or "")
        w = float(r["weight"] or 1.0) * get_relation_weight(str(r["relation"] or "wikilink").lower(), default=default_w)
        if sid in doc_keys:
            degrees[sid] = degrees.get(sid, 0.0) + w
        if tid in doc_keys:
            degrees[tid] = degrees.get(tid, 0.0) + w
    return degrees


def _ollama_rerank_scores(query: str, hits: Sequence[Dict[str, Any]], *, model: str = DEFAULT_OLLAMA_RERANKER_MODEL, base_url: str = "http://localhost:11434", timeout: int = 15) -> Optional[List[float]]:
    """Optional local Ollama reranker hook (`bge-reranker-v2-m3`); returns `None` when unreachable."""
    if not hits:
        return []
    docs = [f"{h.get('name', '')} {h.get('heading', '')}\n{str(h.get('text_content') or h.get('snippet') or '')[:1200]}" for h in hits]
    try:
        resp = _dispatch_post_json(f"{base_url.rstrip('/')}/api/rerank", {"model": model, "query": query, "documents": docs}, timeout=timeout)
        results = resp.get("results")
        if isinstance(results, list) and results:
            scores = [0.0] * len(hits)
            for item in results:
                if 0 <= (idx := int(item.get("index", -1))) < len(scores):
                    scores[idx] = float(item.get("relevance_score", item.get("score", 0.0)))
            return scores
    except Exception:
        pass
    return None


def _collect_plugin_rerankers() -> Dict[str, Callable[..., Any]]:
    """Dynamically load plugin rerankers registered via `PluginRegistry.register_rag_rerankers()` / `get_rag_rerankers()`."""
    out: Dict[str, Callable[..., Any]] = {}
    try:
        from karius_academic_system.core.plugins import get_plugin_registry

        reg = get_plugin_registry()
        getter = getattr(reg, "get_rag_rerankers", None)
        if not callable(getter):
            return out
        raw = getter()
        if isinstance(raw, dict):
            for name, fn in raw.items():
                if callable(fn):
                    out[str(name).strip()] = fn
        elif isinstance(raw, (list, tuple)):
            for idx, entry in enumerate(raw):
                if callable(entry):
                    out[getattr(entry, "__name__", f"plugin_reranker_{idx}")] = entry
                elif isinstance(entry, dict) and callable(entry.get("handler")):
                    out[str(entry.get("name") or f"plugin_reranker_{idx}")] = entry["handler"]
    except Exception:
        return out
    return out


def _compute_phrase_boost(q_nfc: str, q_ascii: str, has_diacritics: bool, full_nfc: str, full_ascii: str, title_nfc: str, title_ascii: str) -> float:
    if len(q_nfc) >= 3 and q_nfc in full_nfc:
        return 0.025 + (0.010 if q_nfc in title_nfc else 0.0)
    if len(q_ascii) >= 3 and q_ascii in full_ascii:
        return (0.012 if not has_diacritics else 0.004) + (0.005 if q_ascii in title_ascii else 0.0)
    return 0.0


def _compute_diacritic_boost(has_diacritics: bool, q_nfc_set: Set[str], q_ascii_set: Set[str], q_nfc_bigrams: Set[str], full_nfc: str) -> float:
    doc_nfc_tokens = _tokenize_nfc(full_nfc)
    doc_ascii_tokens = _tokenize_ascii(full_nfc)
    if has_diacritics and q_nfc_set:
        nfc_cov = len(q_nfc_set & set(doc_nfc_tokens)) / len(q_nfc_set)
        ascii_cov = len(q_ascii_set & set(doc_ascii_tokens)) / max(1, len(q_ascii_set))
        bi_cov = (
            len(q_nfc_bigrams & {f"{doc_nfc_tokens[i]}_{doc_nfc_tokens[i + 1]}" for i in range(len(doc_nfc_tokens) - 1)}) / len(q_nfc_bigrams)
            if (q_nfc_bigrams and len(doc_nfc_tokens) >= 2) else 0.0
        )
        return (0.022 * nfc_cov) + (0.015 * bi_cov) - (0.018 * max(0.0, ascii_cov - nfc_cov))
    return (0.014 * (len(q_ascii_set & set(doc_ascii_tokens)) / len(q_ascii_set))) if q_ascii_set else 0.0


def _apply_plugin_rerankers(query: str, reranked: List[Dict[str, Any]], reranker: Optional[str], reranker_mode: str) -> List[Dict[str, Any]]:
    plugin_rerankers = _collect_plugin_rerankers()
    if not plugin_rerankers:
        return reranked
    chosen: List[Tuple[str, Callable[..., Any]]] = []
    if reranker and reranker in plugin_rerankers:
        chosen.append((reranker, plugin_rerankers[reranker]))
    elif not reranker or reranker_mode in {"auto", "plugin", "vietnamese_deterministic"}:
        chosen.extend(plugin_rerankers.items())
    for pname, pfn in chosen:
        try:
            out = pfn(query, reranked)
            if isinstance(out, list) and len(out) == len(reranked) and all(isinstance(x, dict) for x in out):
                reranked = out
                for item in reranked:
                    item["reranker_used"] = f"plugin:{pname}"
                    item.setdefault("rerank_score", item.get("rrf_score", 0.0))
        except Exception:
            continue
    return reranked


def rerank_hits(
    query: str, hits: Sequence[Dict[str, Any]], *, db: Optional[StorageDB] = None,
    reranker: Optional[str] = None, ollama_base_url: str = "http://localhost:11434",
) -> List[Dict[str, Any]]:
    """Stage 2 Reranker: phrase match + Vietnamese NFC fidelity + KG weights + Ollama & Plugin hooks."""
    if not hits:
        return []
    q_nfc = sc.nfc(query or "").strip().lower()
    q_ascii = sc.strip_accents(q_nfc).lower()
    has_diacritics = q_nfc != q_ascii
    q_nfc_tokens = _tokenize_nfc(q_nfc)
    q_nfc_set, q_ascii_set = set(q_nfc_tokens), set(_tokenize_ascii(q_nfc))
    q_nfc_bigrams = {f"{q_nfc_tokens[i]}_{q_nfc_tokens[i + 1]}" for i in range(len(q_nfc_tokens) - 1)}
    kg_degrees = _load_kg_degree_map(db, {str(k) for h in hits for k in (h.get("doc_uid"), h.get("item_id")) if k}) if db is not None else {}
    reranker_mode = str(reranker or "vietnamese_deterministic").strip().lower()
    reranked: List[Dict[str, Any]] = []
    for raw_hit in hits:
        item = dict(raw_hit)
        stage1 = float(item.get("rrf_score") or 0.0)
        body = str(item.get("text_content") or item.get("snippet") or "")
        title_str = f"{item.get('name', '')} {item.get('heading', '')}".strip()
        full_nfc, title_nfc = sc.nfc(f"{title_str}\n{body}").lower(), sc.nfc(title_str).lower()
        full_ascii, title_ascii = sc.strip_accents(full_nfc).lower(), sc.strip_accents(title_nfc).lower()
        p_boost = _compute_phrase_boost(q_nfc, q_ascii, has_diacritics, full_nfc, full_ascii, title_nfc, title_ascii)
        d_boost = _compute_diacritic_boost(has_diacritics, q_nfc_set, q_ascii_set, q_nfc_bigrams, full_nfc)
        kg_raw = max(kg_degrees.get(str(item.get("doc_uid") or ""), 0.0), kg_degrees.get(str(item.get("item_id") or ""), 0.0))
        kg_boost = min(0.012, 0.004 * math.log1p(kg_raw)) if kg_raw > 0.0 else 0.0
        item["stage1_score"] = round(stage1, 6)
        item["rerank_score"] = round(stage1 + p_boost + d_boost + kg_boost, 6)
        item["reranker_used"] = "vietnamese_deterministic"
        reranked.append(item)

    if reranker_mode in {"ollama", "bge-reranker-v2-m3"} or reranker_mode.startswith("ollama:"):
        mdl_name = (reranker_mode.split(":", 1)[1].strip() if reranker_mode.startswith("ollama:") else DEFAULT_OLLAMA_RERANKER_MODEL) or DEFAULT_OLLAMA_RERANKER_MODEL
        ol_scores = _ollama_rerank_scores(query, reranked, model=mdl_name, base_url=ollama_base_url)
        if ol_scores is not None and len(ol_scores) == len(reranked):
            for item, oscore in zip(reranked, ol_scores, strict=False):
                item["rerank_score"] = round(float(oscore) * 0.7 + float(item["rerank_score"]) * 0.3, 6)
                item["ollama_rerank_score"] = round(float(oscore), 6)
                item["reranker_used"] = f"ollama:{mdl_name}"

    reranked.sort(key=lambda r: (r["rerank_score"], r.get("cosine", 0.0)), reverse=True)
    return _apply_plugin_rerankers(query, reranked, reranker, reranker_mode)

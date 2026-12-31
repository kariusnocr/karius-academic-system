"""Monotonic Slide-to-Transcript Alignment & Study Notes Formatting (`studio/audio/slide_align.py`, L3)."""

from __future__ import annotations

import contextlib
import math
import re
import unicodedata
from collections import Counter
from collections.abc import Mapping, MutableMapping, Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Tuple, Union

from karius_academic_system.media.readers.ooxml import extract_pptx_slides
from karius_academic_system.media.readers.pdf import extract_pdf_page, read_pdf_file
from karius_academic_system.studio.audio.profiles import format_hms_plain
from karius_academic_system.studio.core.ir import TranscriptSegment

_LATIN_WORD_RE = re.compile(r"[A-Za-z0-9\u00C0-\u024F\u1E00-\u1EFF\u0400-\u04FF]+")
_CJK_RUN_RE = re.compile(r"[\u3040-\u30FF\u4E00-\u9FFF\uAC00-\uD7AF]+")
_MD_HEADING_RE = re.compile(r"^\s*#{1,6}\s+(.+?)\s*$")
_MD_SLIDE_SEP_RE = re.compile(r"(?m)^\s*---\s*$")
_YAML_KV_RE = re.compile(r"^[A-Za-z0-9_.-]+\s*:")

_STOPWORDS = frozenset({
    "the", "and", "for", "with", "this", "that", "from", "are", "was", "were", "have", "has", "had",
    "not", "but", "can", "will", "all", "one", "two", "our", "out", "use", "into", "about", "more",
    "also", "then", "than", "they", "them", "their", "there", "here", "when", "where", "what", "which",
    "how", "why", "who", "you", "your", "today", "now", "next", "let", "slide", "section", "part",
    "của", "và", "là", "các", "trong", "cho", "với", "một", "những", "được", "không", "này", "khi",
    "từ", "để", "về", "như", "theo", "có", "đã", "sẽ", "bằng", "trên", "dưới", "hay", "hoặc", "tại",
    "sau", "trước", "đó", "thì", "rằng", "bởi", "vì", "nên", "ta", "chúng", "tôi", "hôm", "nay", "sang",
})


@dataclass
class SlideAnchor:
    """Compact lexical anchor representing one presentation slide."""

    slide_index: int
    title: str
    keywords: List[str] = field(default_factory=list)
    text_excerpt: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def _nfc(text: str) -> str:
    return unicodedata.normalize("NFC", str(text or ""))


def _fold_ascii(token: str) -> str:
    decomposed = unicodedata.normalize("NFD", token.replace("đ", "d").replace("Đ", "D"))
    return "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn").lower()


def _tokenize_unigrams(text: str) -> List[str]:
    norm = _nfc(text).lower()
    tokens: List[str] = [tok for tok in _LATIN_WORD_RE.findall(norm) if len(tok) >= 2 and tok not in _STOPWORDS]
    for run in _CJK_RUN_RE.findall(norm):
        if len(run) <= 2:
            tokens.append(run)
        else:
            tokens.extend(run[i : i + 2] for i in range(len(run) - 1))
    return tokens


def _tokenize_with_bigrams(text: str) -> List[str]:
    unigrams = _tokenize_unigrams(text)
    bigrams = [f"{unigrams[i]} {unigrams[i + 1]}" for i in range(len(unigrams) - 1)]
    return unigrams + bigrams


def _extract_keywords(title: str, body: str, *, max_keywords: int = 16) -> List[str]:
    scores: Dict[str, float] = {}
    for tok in _tokenize_unigrams(title):
        scores[tok] = scores.get(tok, 0.0) + 2.5
    for tok in _tokenize_unigrams(body):
        scores[tok] = scores.get(tok, 0.0) + 1.0
    ranked = sorted(scores.items(), key=lambda kv: (-kv[1], -len(kv[0]), kv[0]))
    return [tok for tok, _ in ranked[:max_keywords]]


def _clean_excerpt(text: str, max_chars: int = 400) -> str:
    cleaned = re.sub(r"[ \t]+", " ", _nfc(text)).strip()
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned[:max_chars].strip()


def _make_anchor(slide_index: int, lines: Sequence[str]) -> SlideAnchor:
    cleaned_lines = [_nfc(ln).strip() for ln in lines if _nfc(ln).strip()]
    title = f"Slide {slide_index}"
    for ln in cleaned_lines:
        if m := _MD_HEADING_RE.match(ln):
            title = m.group(1).strip()
            break
    else:
        if cleaned_lines:
            title = re.sub(r"^[#*\-\s]+", "", cleaned_lines[0]).strip()[:120] or f"Slide {slide_index}"
    body = "\n".join(cleaned_lines)
    return SlideAnchor(
        slide_index=slide_index,
        title=_nfc(title),
        keywords=_extract_keywords(title, body),
        text_excerpt=_clean_excerpt(body),
    )


def _strip_yaml_frontmatter(raw: str) -> str:
    lines = raw.replace("\r\n", "\n").split("\n")
    if not lines or lines[0].strip() != "---":
        return raw
    for idx in range(1, min(len(lines), 40)):
        if lines[idx].strip() == "---":
            block = [ln.strip() for ln in lines[1:idx] if ln.strip()]
            if block and all(_YAML_KV_RE.match(ln) for ln in block):
                return "\n".join(lines[idx + 1 :])
            return raw
    return raw


def _extract_markdown_anchors(path: Path) -> List[SlideAnchor]:
    raw = _strip_yaml_frontmatter(path.read_text(encoding="utf-8", errors="replace"))
    chunks = [chunk.strip() for chunk in _MD_SLIDE_SEP_RE.split(raw) if chunk.strip()]
    return [_make_anchor(idx, chunk.splitlines()) for idx, chunk in enumerate(chunks, 1)]


def _extract_pptx_anchors(path: Path) -> List[SlideAnchor]:
    parsed = extract_pptx_slides(path)
    anchors: List[SlideAnchor] = []
    for sl in parsed.get("slides") or []:
        idx = int(sl.get("index") or (len(anchors) + 1))
        lines = [str(ln) for ln in (sl.get("lines") or []) if str(ln).strip()]
        anchor = _make_anchor(idx, lines)
        raw_title = _nfc(str(sl.get("title") or "")).strip()
        if raw_title:
            anchor.title = raw_title
            anchor.keywords = _extract_keywords(raw_title, anchor.text_excerpt)
        anchors.append(anchor)
    return anchors


def _extract_pdf_anchors(path: Path, max_pages: int = 120) -> List[SlideAnchor]:
    rec = read_pdf_file(path, max_pages=max_pages, enable_ocr=False)
    raw_text = str(rec.get("text") or "")
    total_pages = int((rec.get("stats") or {}).get("pages") or 0)
    if "\f" in raw_text:
        page_texts = [pg.strip() for pg in raw_text.split("\f")]
    elif total_pages > 1:
        cap = min(total_pages, max_pages)
        page_texts = [str(extract_pdf_page(path, page=pg, max_pages=cap).get("text") or "").strip() for pg in range(1, cap + 1)]
    else:
        page_texts = [raw_text.strip()] if raw_text.strip() else []
    return [_make_anchor(idx, txt.splitlines()) for idx, txt in enumerate(page_texts, 1) if txt]


def extract_slides_summary(slides_path: Path) -> List[SlideAnchor]:
    """Extract slide summaries as `SlideAnchor` records from `.pptx`, `.pdf`, or `.md` decks."""
    p = Path(slides_path).resolve()
    if not p.is_file():
        raise FileNotFoundError(f"Slide deck file not found: {p}")
    ext = p.suffix.lower()
    if ext == ".pptx":
        return _extract_pptx_anchors(p)
    if ext == ".pdf":
        return _extract_pdf_anchors(p)
    if ext in {".md", ".markdown", ".txt"}:
        return _extract_markdown_anchors(p)
    raise ValueError(f"Unsupported slide deck format '{ext}'. Supported: .pptx, .pdf, .md")


def _seg_field(seg: Any, key: str, default: Any = "") -> Any:
    return seg.get(key, default) if isinstance(seg, Mapping) else getattr(seg, key, default)


def _set_seg_slide_index(seg: Any, slide_index: int) -> None:
    if isinstance(seg, MutableMapping):
        seg["slide_index"] = slide_index
        return
    if hasattr(seg, "slide_asset_id"):
        seg.slide_asset_id = f"slide_{slide_index}"
    with contextlib.suppress(Exception):
        seg.slide_index = slide_index


def _build_slide_vectors(
    slides: Sequence[SlideAnchor],
) -> Tuple[List[Dict[str, float]], List[float], Dict[str, float], List[Dict[str, str]]]:
    raw_tfs: List[Dict[str, float]] = []
    folded_maps: List[Dict[str, str]] = []
    df: Counter[str] = Counter()

    for sl in slides:
        tf: Dict[str, float] = {}
        fmap: Dict[str, str] = {}
        for tok in _tokenize_with_bigrams(sl.title):
            tf[tok] = tf.get(tok, 0.0) + 2.5
            fmap.setdefault(_fold_ascii(tok), tok)
        for kw in sl.keywords:
            for tok in _tokenize_unigrams(kw):
                tf[tok] = tf.get(tok, 0.0) + 1.8
                fmap.setdefault(_fold_ascii(tok), tok)
        for tok in _tokenize_with_bigrams(sl.text_excerpt):
            tf[tok] = tf.get(tok, 0.0) + 1.0
            fmap.setdefault(_fold_ascii(tok), tok)
        raw_tfs.append(tf)
        folded_maps.append(fmap)
        for tok in tf:
            df[tok] += 1

    n_slides = len(slides)
    idf = {tok: math.log((n_slides + 1.0) / (cnt + 1.0)) + 1.0 for tok, cnt in df.items()}
    vectors: List[Dict[str, float]] = []
    norms: List[float] = []
    for tf in raw_tfs:
        vec = {tok: w * idf.get(tok, 1.0) for tok, w in tf.items()}
        norm = math.sqrt(sum(v * v for v in vec.values())) or 1.0
        vectors.append(vec)
        norms.append(norm)
    return vectors, norms, idf, folded_maps


def _score_segment_against_slide(
    seg_counts: Counter[str],
    slide_vec: Dict[str, float],
    slide_norm: float,
    idf: Dict[str, float],
    folded_map: Dict[str, str],
    slide_kw_set: frozenset[str],
) -> Tuple[float, List[str]]:
    if not seg_counts or not slide_vec:
        return 0.0, []
    seg_vec = {tok: float(cnt) * idf.get(tok, 1.0) for tok, cnt in seg_counts.items()}
    seg_norm = math.sqrt(sum(v * v for v in seg_vec.values())) or 1.0
    dot = 0.0
    matched: List[str] = []
    seen: set[str] = set()
    for tok, sw in seg_vec.items():
        if tok in slide_vec:
            dot += sw * slide_vec[tok]
            base_tok = tok.split()[0] if " " not in tok else tok
            if base_tok not in seen:
                seen.add(base_tok)
                matched.append(base_tok)
        elif (canon := folded_map.get(_fold_ascii(tok))) and canon in slide_vec:
            dot += 0.55 * sw * slide_vec[canon]
            if canon not in seen:
                seen.add(canon)
                matched.append(canon)
    cosine = dot / (seg_norm * slide_norm)
    kw_hits = sum(1 for tok in seen if tok in slide_kw_set)
    kw_bonus = 0.22 * (kw_hits / max(1, len(slide_kw_set))) if slide_kw_set else 0.0
    return min(1.0, cosine + kw_bonus), matched


def _monotonic_dp_path(lex_matrix: List[List[float]]) -> List[int]:
    m, k_cnt = len(lex_matrix), len(lex_matrix[0])
    if k_cnt == 1:
        return [0] * m

    def _prior(i: int, k: int) -> float:
        p_seg = i / max(1, m - 1)
        p_sld = k / max(1, k_cnt - 1)
        return 0.04 * max(0.0, 1.0 - abs(p_seg - p_sld))

    dp = [[float("-inf")] * k_cnt for _ in range(m)]
    back = [[0] * k_cnt for _ in range(m)]
    for k in range(k_cnt):
        dp[0][k] = lex_matrix[0][k] + _prior(0, k) - (0.04 * k)
    for i in range(1, m):
        for k in range(k_cnt):
            best_val = float("-inf")
            best_prev = 0
            for prev_k in range(k + 1):
                jump = k - prev_k
                pen = 0.0 if jump == 0 else (0.015 if jump == 1 else 0.055 * jump)
                cand = dp[i - 1][prev_k] - pen
                if cand > best_val:
                    best_val = cand
                    best_prev = prev_k
            dp[i][k] = best_val + lex_matrix[i][k] + _prior(i, k)
            back[i][k] = best_prev

    last_k = max(range(k_cnt), key=lambda k: dp[m - 1][k])
    path = [0] * m
    cur = last_k
    for i in range(m - 1, -1, -1):
        path[i] = cur
        cur = back[i][cur]
    return path


def align_slides_to_transcript(
    segments: Sequence[Union[Dict[str, Any], TranscriptSegment]],
    slides: Sequence[SlideAnchor],
) -> List[Dict[str, Any]]:
    """Monotonically align presentation slides to transcript segments via TF-IDF overlap DP."""
    if not segments or not slides:
        return []
    vectors, norms, idf, folded_maps = _build_slide_vectors(slides)
    kw_sets = [frozenset(tok for kw in sl.keywords for tok in _tokenize_unigrams(kw)) for sl in slides]

    lex_matrix: List[List[float]] = []
    matched_matrix: List[List[List[str]]] = []
    for seg in segments:
        seg_text = str(_seg_field(seg, "text", "") or "")
        seg_counts = Counter(_tokenize_with_bigrams(seg_text))
        row_scores: List[float] = []
        row_terms: List[List[str]] = []
        for k in range(len(slides)):
            sc, terms = _score_segment_against_slide(seg_counts, vectors[k], norms[k], idf, folded_maps[k], kw_sets[k])
            row_scores.append(sc)
            row_terms.append(terms)
        lex_matrix.append(row_scores)
        matched_matrix.append(row_terms)

    path = _monotonic_dp_path(lex_matrix)
    grouped: Dict[int, List[int]] = {}
    for seg_i, s_pos in enumerate(path):
        _set_seg_slide_index(segments[seg_i], slides[s_pos].slide_index)
        grouped.setdefault(s_pos, []).append(seg_i)

    alignments: List[Dict[str, Any]] = []
    for s_pos in sorted(grouped):
        seg_idxs = grouped[s_pos]
        sl = slides[s_pos]
        start_sec = float(_seg_field(segments[seg_idxs[0]], "start_sec", 0.0) or 0.0)
        end_sec = float(_seg_field(segments[seg_idxs[-1]], "end_sec", start_sec) or start_sec)
        seg_scores = [lex_matrix[i][s_pos] for i in seg_idxs]
        conf = (0.6 * max(seg_scores) + 0.4 * (sum(seg_scores) / len(seg_scores))) if seg_scores else 0.0
        term_counts: Counter[str] = Counter()
        for i in seg_idxs:
            for t in matched_matrix[i][s_pos]:
                term_counts[t] += 1
        top_terms = [t for t, _ in term_counts.most_common(12)]
        alignments.append({
            "slide_index": sl.slide_index,
            "title": sl.title,
            "start_sec": round(start_sec, 3),
            "end_sec": round(max(end_sec, start_sec), 3),
            "timestamp_hhmmss": format_hms_plain(start_sec),
            "confidence": round(min(1.0, max(0.0, conf)), 4),
            "matched_terms": top_terms,
            "segment_indices": seg_idxs,
        })
    return alignments


def format_slide_aligned_markdown(
    alignments: Sequence[Mapping[str, Any]],
    segments: Sequence[Any],
) -> str:
    """Format slide-aligned transcript records as structured study notes with `[HH:MM:SS] Slide N: <title>` anchors."""
    if not alignments:
        return ""
    lines: List[str] = []
    for al in alignments:
        ts = str(al.get("timestamp_hhmmss") or format_hms_plain(float(al.get("start_sec") or 0.0)))
        s_idx = int(al.get("slide_index") or 1)
        title = _nfc(str(al.get("title") or f"Slide {s_idx}")).strip()
        lines.append(f"## [{ts}] Slide {s_idx}: {title}")
        matched = [str(t) for t in (al.get("matched_terms") or []) if str(t).strip()]
        if matched:
            lines.append(f"- **Keywords:** {', '.join(matched)}")
        lines.append("")
        for seg_i in al.get("segment_indices") or []:
            if not (0 <= int(seg_i) < len(segments)):
                continue
            seg = segments[int(seg_i)]
            seg_ts = format_hms_plain(float(_seg_field(seg, "start_sec", 0.0) or 0.0))
            txt = _nfc(str(_seg_field(seg, "text", "") or "")).strip()
            spk = _nfc(str(_seg_field(seg, "speaker_label", "") or _seg_field(seg, "speaker", "") or "")).strip()
            spk_prefix = f"**{spk}:** " if spk else ""
            lines.append(f"- `[{seg_ts}]` {spk_prefix}{txt}")
            if tr_txt := _nfc(str(_seg_field(seg, "translated_text", "") or "")).strip():
                lines.append(f"  - *{tr_txt}*")
        lines.append("")
    return "\n".join(lines).strip() + "\n"


def align_transcript_with_slides_file(
    segments: Sequence[Union[Dict[str, Any], TranscriptSegment]],
    slides_path: Path,
) -> Tuple[List[Dict[str, Any]], str]:
    """Load slide deck, align monotonically to transcript segments, and render study notes Markdown."""
    slides = extract_slides_summary(slides_path)
    alignments = align_slides_to_transcript(segments, slides)
    return alignments, format_slide_aligned_markdown(alignments, segments)


__all__ = [
    "SlideAnchor",
    "align_slides_to_transcript",
    "align_transcript_with_slides_file",
    "extract_slides_summary",
    "format_slide_aligned_markdown",
]

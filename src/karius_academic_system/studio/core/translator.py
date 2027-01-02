"""Multilingual Academic IR Translator (`translator.py`) — Structure-Preserving, TM-Cached & Context-Aware."""

from __future__ import annotations

import copy
import json
import re
import sqlite3
import unicodedata
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple, Union, cast

from karius_academic_system.store.tm_repo import (
    compute_glossary_hash,
    extract_context_window,
    lookup_translation,
    open_tm_connection,
    upsert_translation,
    verify_translation,
)
from karius_academic_system.studio.core._translator_backends import (
    _LOOPBACK_HOSTS,
    ArgosBackend,
    HostAIBackend,
    OllamaBackend,
    OpenAICompatBackend,
    TranslationBackend,
    _build_sampling_translation_request,
    _extract_sampling_translations,
    _fence_sampling_data,
    create_translation_backend,
)
from karius_academic_system.studio.core.formulas import extract_formulas_from_text, mask_formulas, restore_formulas, validate_formula
from karius_academic_system.studio.core.ir import BlockType, CanonicalDocument, DocBlock, FootnoteItem, TableData, parse_inline_markdown

_NON_TRANSLATABLE_TYPES = frozenset({BlockType.CODE, BlockType.EQUATION, BlockType.DIVIDER, BlockType.PAGE_BREAK, BlockType.SLIDE_BREAK})
_STRUCTURAL_LOCK_RE = re.compile(
    r"(`[^`]+`|\[\[[^\]]+\]\]|\[@[^\]]+\]|\[\^[^\]]+\]|\[\d{1,2}:\d{2}(?::\d{2})?(?:[.,]\d{1,3})?\]"
    r"|\[\d+(?:\s*[-,]\s*\d+)*\]|https?://[^\s<>)\"']+)"
)
_EXISTING_LOCK_RE = re.compile(r"<<KAS_LOCK_(\d{4,})>>")
VALID_OUTPUT_MODES = frozenset({"translated_only", "bilingual_interlinear", "bilingual_side_by_side"})
_OUTPUT_MODE_ALIASES: Dict[str, str] = {"translate_only": "translated_only"}


def _normalize_output_mode(mode: str) -> str:
    raw = str(mode or "translated_only").strip()
    norm = _OUTPUT_MODE_ALIASES.get(raw, raw)
    if norm not in VALID_OUTPUT_MODES:
        raise ValueError(f"Unsupported translation mode {mode!r}; expected one of {sorted(VALID_OUTPUT_MODES)}")
    return norm


def _block_translatable_markdown(blk: DocBlock) -> str:
    """Serialize `blk.runs` into Markdown so inline formulas, code, URLs, styles & footnotes are locked/preserved."""
    if not blk.runs:
        return blk.plain_text().strip()
    parts: List[str] = []
    for run in blk.runs:
        if run.footnote_ref:
            parts.append(f"[^{run.footnote_ref}]")
        elif run.latex:
            lx = run.latex.strip()
            has_delims = (lx.startswith("$") and lx.endswith("$")) or (lx.startswith(r"\(") and lx.endswith(r"\)"))
            parts.append(lx if has_delims else f"${lx}$")
        elif run.code:
            parts.append(f"`{run.text}`")
        elif run.hyperlink:
            parts.append(f"[{run.text}]({run.hyperlink})")
        elif run.bold:
            parts.append(f"**{run.text}**")
        elif run.italic:
            parts.append(f"*{run.text}*")
        else:
            parts.append(run.text)
    return "".join(parts).strip()


@dataclass
class AcademicGlossary:
    """Domain-specific academic terminology glossary with longest-match enforcement."""

    terms: Dict[str, str] = field(default_factory=dict)
    source_lang: str = "en"
    target_lang: str = "vi"
    domain: str = "general"
    case_sensitive: bool = False

    @classmethod
    def load(cls, path: Path) -> "AcademicGlossary":
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
        if isinstance(raw, dict) and isinstance(raw.get("terms"), dict):
            return cls(
                terms={str(k): str(v) for k, v in raw["terms"].items()},
                source_lang=str(raw.get("source_lang") or "en"), target_lang=str(raw.get("target_lang") or "vi"),
                domain=str(raw.get("domain") or "general"), case_sensitive=bool(raw.get("case_sensitive", False)),
            )
        if isinstance(raw, dict):
            return cls(terms={str(k): str(v) for k, v in raw.items() if isinstance(v, str)})
        raise ValueError("Invalid glossary JSON structure")

    def save(self, path: Path) -> Path:
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        payload = {"source_lang": self.source_lang, "target_lang": self.target_lang, "domain": self.domain, "case_sensitive": self.case_sensitive, "terms": dict(sorted(self.terms.items()))}
        p.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return p

    def _compile_term(self, term: str) -> re.Pattern[str]:
        flags = 0 if self.case_sensitive else re.IGNORECASE
        left, right = (r"(?<!\w)" if term and term[0].isalnum() else ""), (r"(?!\w)" if term and term[-1].isalnum() else "")
        return re.compile(f"{left}{re.escape(term)}{right}", flags)

    def matched_terms(self, text: str) -> Dict[str, str]:
        """Longest-match lookup of glossary entries present in `text` (non-overlapping)."""
        if not text or not self.terms:
            return {}
        matched: Dict[str, str] = {}
        occupied: List[Tuple[int, int]] = []
        for src in sorted(self.terms, key=len, reverse=True):
            if not src:
                continue
            for m in self._compile_term(src).finditer(text):
                s, e = m.span()
                if any(not (e <= os_ or s >= oe_) for os_, oe_ in occupied):
                    continue
                occupied.append((s, e))
                matched[src] = self.terms[src]
                break
        return matched

    def enforce(self, source_text: str, translated_text: str) -> Tuple[str, List[str]]:
        """Enforce longest-match target terminology if untranslated source terms leaked through."""
        hints = self.matched_terms(source_text)
        if not hints or not translated_text:
            return translated_text, []
        out, applied = translated_text, []
        for src, dst in sorted(hints.items(), key=lambda kv: -len(kv[0])):
            if not dst or src.lower() == dst.lower() or self._compile_term(dst).search(out):
                continue
            new_out, cnt = self._compile_term(src).subn(dst, out)
            if cnt > 0:
                out = new_out
                applied.append(f"{src} -> {dst}")
        return out, applied

    def compliance_rate(self, source_text: str, translated_text: str) -> float:
        hints = self.matched_terms(source_text)
        if not hints:
            return 1.0
        hits = sum(1 for dst in hints.values() if dst and self._compile_term(dst).search(translated_text or ""))
        return round(hits / len(hints), 6)


@dataclass
class TranslationQA:
    """Automated quality audit and TM reuse metrics for translated CanonicalDocument output."""

    block_preservation_ratio: float
    formula_lock_intact: bool
    untranslated_blocks: List[str] = field(default_factory=list)
    glossary_compliance_rate: float = 1.0
    locked_tokens_missing: List[str] = field(default_factory=list)
    passed: bool = True
    tm_hits: int = 0
    tm_misses: int = 0
    tm_hit_rate: float = 0.0
    context_terms_carried: int = 0

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def lock_translatable_text(text: str) -> Tuple[str, Dict[str, str], Dict[str, str]]:
    """NFC-normalize and lock formulas, wikilinks, citations, URLs, timestamps, and inline code."""
    if not text:
        return "", {}, {}
    masked, formula_map = mask_formulas(unicodedata.normalize("NFC", text))
    counter = max((int(m.group(1)) for m in _EXISTING_LOCK_RE.finditer(masked)), default=0)
    lock_map: Dict[str, str] = {}

    def _repl(m: re.Match[str]) -> str:
        nonlocal counter
        counter += 1
        tok = f"<<KAS_LOCK_{counter:04d}>>"
        lock_map[tok] = m.group(0)
        return tok

    return _STRUCTURAL_LOCK_RE.sub(_repl, masked), formula_map, lock_map


def unlock_translatable_text(text: str, formula_map: Dict[str, str], lock_map: Dict[str, str]) -> Tuple[str, List[str], List[str]]:
    """Restore structural and formula locks (NFC-safe) and report any missing placeholder tokens."""
    missing_f = [tok for tok in formula_map if tok not in text]
    missing_l = [tok for tok in lock_map if tok not in text]
    out = unicodedata.normalize("NFC", text)
    for tok, orig in lock_map.items():
        out = out.replace(tok, orig)
    return restore_formulas(out, formula_map), missing_f, missing_l


def build_context_window(
    prev_pairs: Sequence[Tuple[str, str]],
    glossary: Optional[Union[AcademicGlossary, Mapping[str, str]]] = None,
    max_terms: int = 12,
    *,
    max_sentences: int = 2,
    max_chars: int = 480,
) -> Dict[str, Any]:
    """Build a compact, injection-safe cross-paragraph consistency window from prior `(src, dst)` pairs."""
    matched: Optional[Dict[str, str]] = None
    if prev_pairs and glossary:
        g_obj = glossary if isinstance(glossary, AcademicGlossary) else AcademicGlossary(terms={str(k): str(v) for k, v in glossary.items()})
        matched = g_obj.matched_terms(" ".join(s for s, _ in prev_pairs[-6:] if s))
    return extract_context_window(prev_pairs, matched, max_terms=max_terms, max_sentences=max_sentences, max_chars=max_chars)


def _make_packet_item(
    block_id: str, kind: str, block_type: str, raw_text: str, glossary: Optional[AcademicGlossary],
    locks_store: Dict[str, Dict[str, Dict[str, str]]],
) -> Dict[str, Any]:
    locked, f_map, l_map = lock_translatable_text(raw_text)
    locks_store[block_id] = {"formulas": f_map, "locks": l_map}
    return {
        "block_id": block_id, "kind": kind, "block_type": block_type, "source_text": raw_text, "locked_text": locked,
        "glossary_hints": glossary.matched_terms(locked) if glossary else {},
        "formula_tokens": list(f_map.keys()), "lock_tokens": list(l_map.keys()), "translated_text": "",
    }


def build_host_ai_packet(
    doc: CanonicalDocument, *, source_lang: str, target_lang: str, glossary: Optional[AcademicGlossary] = None
) -> Dict[str, Any]:
    """Emit a compact structured JSON translation packet preserving IR structure & formula locks."""
    items: List[Dict[str, Any]] = []
    locks_store: Dict[str, Dict[str, Dict[str, str]]] = {}
    if doc.metadata.title.strip():
        items.append(_make_packet_item("meta:title", "metadata", "title", doc.metadata.title, glossary, locks_store))
    for idx, blk in enumerate(doc.blocks):
        bid = f"blk-{idx}"
        if blk.block_type in _NON_TRANSLATABLE_TYPES:
            continue
        if blk.block_type == BlockType.TABLE and blk.table_data is not None:
            if blk.table_data.caption.strip():
                items.append(_make_packet_item(f"{bid}:caption", "table_caption", blk.block_type, blk.table_data.caption, glossary, locks_store))
            for r_i, row in enumerate(blk.table_data.rows):
                for c_i, cell in enumerate(row):
                    if cell.strip():
                        items.append(_make_packet_item(f"{bid}:r{r_i}c{c_i}", "table_cell", blk.block_type, cell, glossary, locks_store))
            continue
        if blk.block_type == BlockType.MEDIA and blk.media_asset is not None:
            if blk.media_asset.caption.strip():
                items.append(_make_packet_item(f"{bid}:caption", "media_caption", blk.block_type, blk.media_asset.caption, glossary, locks_store))
            continue
        if txt := _block_translatable_markdown(blk):
            items.append(_make_packet_item(bid, "block", blk.block_type, txt, glossary, locks_store))
    items.extend(
        _make_packet_item(f"fn:{fn.footnote_id}", "footnote", BlockType.FOOTNOTE, fn.text, glossary, locks_store)
        for fn in doc.footnotes if fn.text.strip()
    )
    return {
        "schema_version": "kas.translation_packet.v1", "doc_id": doc.doc_id, "source_lang": source_lang,
        "target_lang": target_lang, "glossary": dict(glossary.terms) if glossary else {}, "items": items, "_locks": locks_store,
    }


def _reconstruct_translated_block(orig: DocBlock, idx: int, restored: Dict[str, str], target_lang: str) -> DocBlock:
    bid, nb = f"blk-{idx}", copy.deepcopy(orig)
    if orig.block_type in _NON_TRANSLATABLE_TYPES:
        return nb
    nb.language = target_lang
    if orig.block_type == BlockType.TABLE and nb.table_data is not None:
        nb.table_data.caption = restored.get(f"{bid}:caption", nb.table_data.caption)
        nb.table_data.rows = [[restored.get(f"{bid}:r{r_i}c{c_i}", cell) for c_i, cell in enumerate(row)] for r_i, row in enumerate(nb.table_data.rows)]
        return nb
    if orig.block_type == BlockType.MEDIA and nb.media_asset is not None:
        nb.media_asset.caption = restored.get(f"{bid}:caption", nb.media_asset.caption)
        return nb
    if bid in restored:
        nb.text = restored[bid]
        nb.runs = parse_inline_markdown(nb.text) if orig.runs else []
    return nb


def _build_side_by_side_blocks(orig_blocks: List[DocBlock], trans_blocks: List[DocBlock], source_lang: str, target_lang: str) -> List[DocBlock]:
    out: List[DocBlock] = []
    pair_rows: List[List[str]] = []
    tbl_counter = 0

    def flush_pairs() -> None:
        nonlocal tbl_counter
        if not pair_rows:
            return
        tbl_counter += 1
        td = TableData(table_id=f"bilingual_sbs_{tbl_counter}", rows=[[f"Original ({source_lang})", f"Translation ({target_lang})"], *pair_rows], has_header=True, col_widths_ratio=[0.5, 0.5])
        out.append(DocBlock(block_type=BlockType.TABLE, table_data=td, metadata={"bilingual_layout": "side_by_side"}))
        pair_rows.clear()

    standalone = _NON_TRANSLATABLE_TYPES | BlockType.HEADING_TYPES | {BlockType.TABLE, BlockType.MEDIA}
    for ob, tb in zip(orig_blocks, trans_blocks, strict=False):
        if ob.block_type in standalone:
            flush_pairs()
            if ob.block_type in BlockType.HEADING_TYPES:
                hb = copy.deepcopy(tb)
                hb.text, hb.runs = f"{ob.plain_text().strip()} | {tb.plain_text().strip()}", []
                out.append(hb)
            else:
                out.extend([copy.deepcopy(ob), copy.deepcopy(tb)] if ob.block_type == BlockType.TABLE else [copy.deepcopy(tb)])
        else:
            pair_rows.append([ob.plain_text().strip(), tb.plain_text().strip()])
    flush_pairs()
    return out


def build_translated_document(
    original_doc: CanonicalDocument, translated_blocks: List[DocBlock], translated_footnotes: List[FootnoteItem], *,
    source_lang: str, target_lang: str, mode: str = "translated_only", translated_title: str = "",
) -> CanonicalDocument:
    """Assemble final `CanonicalDocument` in `translated_only`, `bilingual_interlinear`, or `bilingual_side_by_side` mode."""
    mode = _normalize_output_mode(mode)
    meta = copy.deepcopy(original_doc.metadata)
    meta.language = target_lang if mode == "translated_only" else f"{source_lang}+{target_lang}"
    if translated_title:
        meta.title = translated_title if mode == "translated_only" else f"{original_doc.metadata.title} | {translated_title}"
    meta.extra = {**meta.extra, "translation_source_lang": source_lang, "translation_target_lang": target_lang, "translation_mode": mode}

    if mode == "translated_only":
        blocks, footnotes = translated_blocks, translated_footnotes
    elif mode == "bilingual_interlinear":
        blocks = []
        for ob, tb in zip(original_doc.blocks, translated_blocks, strict=False):
            if ob.block_type in _NON_TRANSLATABLE_TYPES:
                blocks.append(copy.deepcopy(ob))
                continue
            src_b, dst_b = copy.deepcopy(ob), copy.deepcopy(tb)
            src_b.metadata = {**src_b.metadata, "bilingual_role": "source", "lang": source_lang}
            dst_b.metadata = {**dst_b.metadata, "bilingual_role": "translation", "lang": target_lang}
            blocks.extend([src_b, dst_b])
        footnotes = [FootnoteItem(footnote_id=o.footnote_id, text=f"{o.text} // {t.text}", source_page=o.source_page, printed_page=o.printed_page) for o, t in zip(original_doc.footnotes, translated_footnotes, strict=False)]
    else:
        blocks, footnotes = _build_side_by_side_blocks(original_doc.blocks, translated_blocks, source_lang, target_lang), translated_footnotes

    return CanonicalDocument(schema_version=original_doc.schema_version, doc_id=f"{original_doc.doc_id}_{target_lang}", metadata=meta, blocks=blocks, footnotes=footnotes, transcript_segments=copy.deepcopy(original_doc.transcript_segments))


def apply_translated_packet(
    doc: CanonicalDocument, packet: Dict[str, Any], *, mode: str = "translated_only", glossary: Optional[AcademicGlossary] = None
) -> Tuple[CanonicalDocument, TranslationQA]:
    """Reconstruct a `CanonicalDocument` from a filled Host-AI / backend translation packet + run QA."""
    mode = _normalize_output_mode(mode)
    source_lang, target_lang = str(packet.get("source_lang") or doc.metadata.language or "en"), str(packet.get("target_lang") or "vi")
    active_glossary = glossary
    if active_glossary is None and isinstance(packet.get("glossary"), dict) and packet["glossary"]:
        active_glossary = AcademicGlossary(terms=dict(packet["glossary"]), source_lang=source_lang, target_lang=target_lang)

    locks_store, restored_map = packet.get("_locks") or {}, {}
    untranslated, missing_f, missing_l, glossary_scores = [], [], [], []
    for item in packet.get("items") or []:
        bid, src_text, tr_raw = str(item.get("block_id") or ""), str(item.get("source_text") or ""), str(item.get("translated_text") or "").strip()
        if not tr_raw:
            untranslated.append(bid)
            restored_map[bid] = src_text
            continue
        lk = locks_store.get(bid) or {}
        f_map, l_map = lk.get("formulas") or {}, lk.get("locks") or {}
        locked_src = str(item.get("locked_text") or "")
        if not locked_src and src_text:
            locked_src, fb_f, fb_l = lock_translatable_text(src_text)
            if not f_map and not l_map:
                f_map, l_map = fb_f, fb_l
        elif not f_map and not l_map and src_text:
            _, f_map, l_map = lock_translatable_text(src_text)
        translated_locked = tr_raw
        if active_glossary is not None:
            translated_locked, _ = active_glossary.enforce(locked_src, translated_locked)
            if active_glossary.matched_terms(locked_src):
                glossary_scores.append(active_glossary.compliance_rate(locked_src, translated_locked))
        unlocked, mf, ml = unlock_translatable_text(translated_locked, f_map, l_map)
        missing_f.extend(mf)
        missing_l.extend(ml)
        restored_map[bid] = unlocked

    trans_blocks = [_reconstruct_translated_block(b, i, restored_map, target_lang) for i, b in enumerate(doc.blocks)]
    trans_footnotes = [FootnoteItem(footnote_id=fn.footnote_id, text=restored_map.get(f"fn:{fn.footnote_id}", fn.text), source_page=fn.source_page, printed_page=fn.printed_page) for fn in doc.footnotes]
    out_doc = build_translated_document(doc, trans_blocks, trans_footnotes, source_lang=source_lang, target_lang=target_lang, mode=mode, translated_title=restored_map.get("meta:title", ""))
    preserved_ratio = round(min(1.0, len(trans_blocks) / max(1, len(doc.blocks))), 6)
    formula_ok, glossary_rate = not missing_f, (round(sum(glossary_scores) / len(glossary_scores), 6) if glossary_scores else 1.0)
    qa = TranslationQA(
        block_preservation_ratio=preserved_ratio, formula_lock_intact=formula_ok, untranslated_blocks=untranslated,
        glossary_compliance_rate=glossary_rate, locked_tokens_missing=missing_f + missing_l,
        passed=preserved_ratio >= 0.95 and formula_ok and not missing_l and not untranslated and glossary_rate >= 0.80,
    )
    return out_doc, qa


def _run_formula_qa_on_document(doc: CanonicalDocument) -> List[str]:
    issues: List[str] = []
    for idx, blk in enumerate(doc.blocks):
        if blk.block_type == BlockType.EQUATION and blk.formula_data is not None and blk.formula_data.latex:
            chk = validate_formula(blk.formula_data.latex)
            if not chk.valid:
                issues.append(f"blk-{idx}:{','.join(chk.issues)}")
            continue
        for f_item in extract_formulas_from_text(blk.plain_text()):
            chk = validate_formula(f_item.latex)
            if not chk.valid:
                issues.append(f"blk-{idx}:{','.join(chk.issues)}")
    return issues


def _attach_tm_metrics(out_doc: CanonicalDocument, qa: TranslationQA, *, tm_hits: int, tm_misses: int, context_terms_carried: int) -> None:
    total = tm_hits + tm_misses
    hit_rate = round(tm_hits / total, 6) if total > 0 else 0.0
    qa.tm_hits, qa.tm_misses, qa.tm_hit_rate, qa.context_terms_carried = tm_hits, tm_misses, hit_rate, context_terms_carried
    out_doc.metadata.extra.update({"tm_hits": tm_hits, "tm_misses": tm_misses, "tm_hit_rate": hit_rate, "context_terms_carried": context_terms_carried})


def _prefill_packet_from_tm(
    packet: Dict[str, Any], conn: Optional[sqlite3.Connection], *,
    source_lang: str, target_lang: str, glossary_hash: str, verified_only: bool, verify_tm: bool,
) -> Tuple[int, List[Dict[str, Any]], List[Tuple[str, str]]]:
    if conn is None:
        return 0, list(packet["items"]), []
    hits, misses, prev_pairs = 0, [], []
    for item in packet["items"]:
        hit = lookup_translation(conn, item["locked_text"], source_lang, target_lang, glossary_hash, verified_only=verified_only)
        if hit is not None:
            item["translated_text"], item["tm_hit"] = hit["translated_text"], True
            hits += 1
            if verify_tm and not hit["verified"]:
                verify_translation(conn, hit["source_sha256"], source_lang, target_lang, glossary_hash, verified=True)
            prev_pairs.append((item["source_text"], hit["translated_text"]))
        else:
            misses.append(item)
    return hits, misses, prev_pairs


def _locks_intact(item: Mapping[str, Any], translated: str) -> bool:
    """Return True iff `translated` is non-empty and preserves every formula and structural lock token."""
    if not translated.strip():
        return False
    return all(tok in translated for tok in (item.get("formula_tokens") or ())) and all(
        tok in translated for tok in (item.get("lock_tokens") or ())
    )


def _translate_items_with_backend(
    packet: Dict[str, Any], backend: TranslationBackend, conn: Optional[sqlite3.Connection], *,
    source_lang: str, target_lang: str, glossary: Optional[AcademicGlossary], glossary_hash: str,
    verify_tm: bool, max_context_terms: int,
) -> Tuple[int, int, int]:
    tm_hits, tm_misses, prev_pairs, carried_keys = 0, 0, [], set()
    eng_name = getattr(backend, "name", "local")
    for item in packet["items"]:
        if item.get("tm_hit") and item.get("translated_text"):
            tm_hits += 1
            prev_pairs.append((item["source_text"], item["translated_text"]))
            continue
        tm_misses += 1
        ctx_win = build_context_window(prev_pairs, glossary, max_terms=max_context_terms)
        carried_keys.update(ctx_win["terms"].keys())
        merged_hints = {**ctx_win["terms"], **(item.get("glossary_hints") or {})}
        if getattr(backend, "supports_context_window", False) and ctx_win["hint_text"]:
            translated = str(cast(Any, backend).translate_text(
                item["locked_text"], source_lang=source_lang, target_lang=target_lang, glossary_hints=merged_hints, context_hint=ctx_win["hint_text"]
            ))
        else:
            translated = backend.translate_text(item["locked_text"], source_lang=source_lang, target_lang=target_lang, glossary_hints=merged_hints)
        item["translated_text"] = translated
        if conn is not None and _locks_intact(item, translated):
            upsert_translation(conn, item["locked_text"], translated, source_lang, target_lang, glossary_hash, engine=eng_name, verified=verify_tm)
        prev_pairs.append((item["source_text"], translated))
    return tm_hits, tm_misses, len(carried_keys)


def _try_sampling_with_tm(
    doc: CanonicalDocument, packet: Dict[str, Any], conn: Optional[sqlite3.Connection], *,
    sampling_fn: Callable[[Dict[str, Any]], Any], source_lang: str, target_lang: str, mode: str,
    glossary: Optional[AcademicGlossary], glossary_hash: str, verify_tm: bool,
    tm_hits: int, miss_items: List[Dict[str, Any]], prev_pairs: List[Tuple[str, str]], max_context_terms: int,
) -> Optional[Tuple[CanonicalDocument, TranslationQA]]:
    ctx_win: Dict[str, Any] = build_context_window(prev_pairs, glossary, max_terms=max_context_terms) if prev_pairs else {"term_count": 0, "hint_text": ""}
    if miss_items:
        req = _build_sampling_translation_request(packet, items_override=miss_items, context_hint=str(ctx_win["hint_text"]))
        try:
            tr_map = _extract_sampling_translations(sampling_fn(req))
        except Exception:
            tr_map = None
        if not tr_map:
            return None
        for item in miss_items:
            if item["block_id"] in tr_map:
                translated = tr_map[item["block_id"]]
                item["translated_text"] = translated
                if conn is not None and _locks_intact(item, translated):
                    upsert_translation(conn, item["locked_text"], translated, source_lang, target_lang, glossary_hash, engine="mcp_sampling", verified=verify_tm)
    out_doc, qa = apply_translated_packet(doc, packet, mode=mode, glossary=glossary)
    if formula_issues := _run_formula_qa_on_document(out_doc):
        qa.formula_lock_intact, qa.passed = False, False
        qa.locked_tokens_missing.extend(formula_issues)
    _attach_tm_metrics(out_doc, qa, tm_hits=tm_hits, tm_misses=len(miss_items), context_terms_carried=int(ctx_win["term_count"]))
    out_doc.metadata.extra["translation_transport"] = "translation_memory" if (tm_hits > 0 and not miss_items) else "mcp_sampling"
    return out_doc, qa


def translate_document(
    doc: CanonicalDocument, *, source_lang: str, target_lang: str, backend: Optional[TranslationBackend] = None,
    mode: str = "translated_only", glossary: Optional[AcademicGlossary] = None, via_sampling: bool = False,
    sampling_fn: Optional[Callable[[Dict[str, Any]], Any]] = None, tm_conn: Optional[sqlite3.Connection] = None,
    tm_db_path: Optional[Union[Path, str]] = None, use_tm: bool = True, verify_tm: bool = False,
    tm_verified_only: bool = False, max_context_terms: int = 12,
) -> Tuple[CanonicalDocument, TranslationQA]:
    """Translate a `CanonicalDocument` end-to-end with SQLite O(1) TM cache & cross-paragraph context window."""
    mode = _normalize_output_mode(mode)
    packet, g_hash = build_host_ai_packet(doc, source_lang=source_lang, target_lang=target_lang, glossary=glossary), compute_glossary_hash(glossary.terms if glossary else None)
    with open_tm_connection(tm_conn, tm_db_path, use_tm=use_tm) as active_conn:
        tm_hits, miss_items, prev_pairs = _prefill_packet_from_tm(packet, active_conn, source_lang=source_lang, target_lang=target_lang, glossary_hash=g_hash, verified_only=tm_verified_only, verify_tm=verify_tm)
        if via_sampling and callable(sampling_fn) and (res := _try_sampling_with_tm(doc, packet, active_conn, sampling_fn=sampling_fn, source_lang=source_lang, target_lang=target_lang, mode=mode, glossary=glossary, glossary_hash=g_hash, verify_tm=verify_tm, tm_hits=tm_hits, miss_items=miss_items, prev_pairs=prev_pairs, max_context_terms=max_context_terms)) is not None:
            return res
        if backend is not None and not (isinstance(backend, HostAIBackend) and backend._callback is None):
            hits, misses, carried = _translate_items_with_backend(packet, backend, active_conn, source_lang=source_lang, target_lang=target_lang, glossary=glossary, glossary_hash=g_hash, verify_tm=verify_tm, max_context_terms=max_context_terms)
            out_doc, qa = apply_translated_packet(doc, packet, mode=mode, glossary=glossary)
            _attach_tm_metrics(out_doc, qa, tm_hits=hits, tm_misses=misses, context_terms_carried=carried)
            out_doc.metadata.extra["translation_transport"] = "translation_memory" if (hits > 0 and misses == 0) else getattr(backend, "name", "backend")
            return out_doc, qa
        out_doc, qa = apply_translated_packet(doc, packet, mode=mode, glossary=glossary)
        _attach_tm_metrics(out_doc, qa, tm_hits=tm_hits, tm_misses=len(miss_items), context_terms_carried=0)
        out_doc.metadata.extra.update({"translation_transport": "translation_memory" if (tm_hits > 0 and not miss_items) else "two_step_packet_fallback", "sampling_fallback": bool(via_sampling), "translation_packet": packet})
        return out_doc, qa


__all__ = [
    "VALID_OUTPUT_MODES", "AcademicGlossary", "ArgosBackend", "HostAIBackend", "OllamaBackend",
    "OpenAICompatBackend", "TranslationBackend", "TranslationQA", "_LOOPBACK_HOSTS",
    "_build_sampling_translation_request", "_extract_sampling_translations", "_fence_sampling_data",
    "apply_translated_packet", "build_context_window", "build_host_ai_packet",
    "build_translated_document", "create_translation_backend", "lock_translatable_text",
    "translate_document", "unlock_translatable_text",
]

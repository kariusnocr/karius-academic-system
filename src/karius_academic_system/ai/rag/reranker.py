"""Stage 2 Reranker: Vietnamese NFC fidelity + canonical KG weights + Ollama & Plugin hooks (`ai/rag/reranker.py`)."""

from __future__ import annotations

import math
from typing import Any, Callable, Dict, List, Optional, Sequence, Set, Tuple

from karius_academic_system import core as sc
from karius_academic_system.ai.rag.embedder import _dispatch_post_json, _tokenize_ascii, _tokenize_nfc
from karius_academic_system.ops.kg.weights import KG_RELATION_WEIGHTS, get_relation_weight
from karius_academic_system.store.sqlite_store import StorageDB

DEFAULT_OLLAMA_RERANKER_MODEL = "bge-reranker-v2-m3"


def _load_kg_degree_map(handle: StorageDB, doc_keys: Set[str]) -> Dict[str, float]:
    """Compute weighted Knowledge Graph degree for candidate documents using canonical `KG_RELATION_WEIGHTS`."""
    if not doc_keys:
        return {}
    degrees: Dict[str, float] = {}
    try:
        with handle._lock:
            rows = handle._conn.execute("SELECT source_id, target_id, relation, weight FROM knowledge_links").fetchall()
    except Exception:
        return {}

    for r in rows:
        sid = str(r["source_id"] or "")
        tid = str(r["target_id"] or "")
        rel = str(r["relation"] or "wikilink").lower()
        w = float(r["weight"] or 1.0) * get_relation_weight(rel, default=KG_RELATION_WEIGHTS.get("wikilink", 0.8))
        if sid in doc_keys:
            degrees[sid] = degrees.get(sid, 0.0) + w
        if tid in doc_keys:
            degrees[tid] = degrees.get(tid, 0.0) + w
    return degrees


def _ollama_rerank_scores(
    query: str,
    hits: Sequence[Dict[str, Any]],
    *,
    model: str = DEFAULT_OLLAMA_RERANKER_MODEL,
    base_url: str = "http://localhost:11434",
    timeout: int = 15,
) -> Optional[List[float]]:
    """Optional local Ollama reranker hook (`bge-reranker-v2-m3`); returns `None` when unreachable."""
    if not hits:
        return []
    url = base_url.rstrip("/")
    docs = [
        f"{h.get('name', '')} {h.get('heading', '')}\n{str(h.get('text_content') or h.get('snippet') or '')[:1200]}"
        for h in hits
    ]
    try:
        resp = _dispatch_post_json(f"{url}/api/rerank", {"model": model, "query": query, "documents": docs}, timeout=timeout)
        results = resp.get("results")
        if isinstance(results, list) and results:
            scores = [0.0] * len(hits)
            for item in results:
                idx = int(item.get("index", -1))
                if 0 <= idx < len(scores):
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


def _compute_diacritic_boost(
    has_diacritics: bool,
    q_nfc_set: Set[str],
    q_ascii_set: Set[str],
    q_nfc_bigrams: Set[str],
    full_nfc: str,
) -> float:
    doc_nfc_tokens = _tokenize_nfc(full_nfc)
    doc_ascii_tokens = _tokenize_ascii(full_nfc)
    if has_diacritics and q_nfc_set:
        nfc_cov = len(q_nfc_set & set(doc_nfc_tokens)) / len(q_nfc_set)
        ascii_cov = len(q_ascii_set & set(doc_ascii_tokens)) / max(1, len(q_ascii_set))
        bi_cov = 0.0
        if q_nfc_bigrams and len(doc_nfc_tokens) >= 2:
            doc_bigrams = {f"{doc_nfc_tokens[i]}_{doc_nfc_tokens[i + 1]}" for i in range(len(doc_nfc_tokens) - 1)}
            bi_cov = len(q_nfc_bigrams & doc_bigrams) / len(q_nfc_bigrams)
        mismatch = max(0.0, ascii_cov - nfc_cov)
        return (0.022 * nfc_cov) + (0.015 * bi_cov) - (0.018 * mismatch)
    if q_ascii_set:
        return 0.014 * (len(q_ascii_set & set(doc_ascii_tokens)) / len(q_ascii_set))
    return 0.0


def _apply_plugin_rerankers(
    query: str,
    reranked: List[Dict[str, Any]],
    reranker: Optional[str],
    reranker_mode: str,
) -> List[Dict[str, Any]]:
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
    query: str,
    hits: Sequence[Dict[str, Any]],
    *,
    db: Optional[StorageDB] = None,
    reranker: Optional[str] = None,
    ollama_base_url: str = "http://localhost:11434",
) -> List[Dict[str, Any]]:
    """Stage 2 Reranker: phrase match + Vietnamese NFC fidelity + KG weights + Ollama & Plugin hooks."""
    if not hits:
        return []

    q_nfc = sc.nfc(query or "").strip().lower()
    q_ascii = sc.strip_accents(q_nfc).lower()
    has_diacritics = q_nfc != q_ascii
    q_nfc_tokens = _tokenize_nfc(q_nfc)
    q_nfc_set = set(q_nfc_tokens)
    q_ascii_set = set(_tokenize_ascii(q_nfc))
    q_nfc_bigrams = {f"{q_nfc_tokens[i]}_{q_nfc_tokens[i + 1]}" for i in range(len(q_nfc_tokens) - 1)}

    kg_degrees: Dict[str, float] = {}
    if db is not None:
        doc_keys = {str(k) for h in hits for k in (h.get("doc_uid"), h.get("item_id")) if k}
        kg_degrees = _load_kg_degree_map(db, doc_keys)

    reranker_mode = str(reranker or "vietnamese_deterministic").strip().lower()
    reranked: List[Dict[str, Any]] = []
    for raw_hit in hits:
        item = dict(raw_hit)
        stage1 = float(item.get("rrf_score") or 0.0)
        body = str(item.get("text_content") or item.get("snippet") or "")
        title_str = f"{item.get('name', '')} {item.get('heading', '')}".strip()
        full_nfc = sc.nfc(f"{title_str}\n{body}").lower()
        full_ascii = sc.strip_accents(full_nfc).lower()
        title_nfc = sc.nfc(title_str).lower()
        title_ascii = sc.strip_accents(title_nfc).lower()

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

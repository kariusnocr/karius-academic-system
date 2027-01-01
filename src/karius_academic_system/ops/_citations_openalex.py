"""OpenAlex 50-DOI batch fetch and citation graph sync helpers for `ops/citations.py`."""

from __future__ import annotations

import inspect
import json
import sqlite3
import urllib.parse
from typing import Any, Callable, Dict, List, Optional, Sequence, Set

from karius_academic_system import __version__
from karius_academic_system.store.citation_repo import (
    batch_upsert_citation_edges,
    citation_graph_stats,
    ensure_citation_edges_table,
    normalize_doi,
)

OPENALEX_BATCH_SIZE = 50
_UA = f"KariusAcademicSystem/{__version__} (+https://github.com/kariusnocr/karius-academic-system)"


def _invoke_openalex_fetcher(
    fetcher: Callable[..., Any], url: str, headers: Dict[str, str],
) -> Dict[str, Any]:
    params = inspect.signature(fetcher).parameters
    accepts_two = len(params) >= 2 or any(p.kind == inspect.Parameter.VAR_POSITIONAL for p in params.values())
    raw = fetcher(url, headers) if accepts_two else fetcher(url)
    if isinstance(raw, (bytes, bytearray)):
        return dict(json.loads(raw.decode("utf-8")))
    if isinstance(raw, str):
        return dict(json.loads(raw))
    return dict(raw) if isinstance(raw, dict) else {}


def fetch_openalex_batch(
    dois: Sequence[str],
    *,
    allow_network: bool = False,
    mailto: str = "",
    fetcher: Optional[Callable[..., Any]] = None,
    timeout: int = 20,
    http_get_bytes: Optional[Callable[..., bytes]] = None,
) -> Dict[str, Any]:
    """Opt-in OpenAlex 50-DOI batch fetch (`filter=doi:d1|d2|...&per-page=50`) with Polite Pool `mailto`."""
    clean_dois: List[str] = []
    seen: Set[str] = set()
    for raw in dois:
        d = normalize_doi(raw)
        if d and d not in seen:
            seen.add(d)
            clean_dois.append(d)
    if fetcher is None and not allow_network:
        return {
            "ok": False,
            "opt_in_required": True,
            "network_blocked": True,
            "notice": "OpenAlex network fetch is disabled by default (Zero-Leak policy). Pass allow_network=True to opt in.",
            "requested_dois": len(clean_dois),
            "batches": 0,
            "works": [],
        }
    mail = (mailto or "").strip()
    headers = {"User-Agent": f"{_UA} (mailto:{mail})" if mail else _UA, "Accept": "application/json"}
    works: List[Dict[str, Any]] = []
    batches = 0
    for start in range(0, len(clean_dois), OPENALEX_BATCH_SIZE):
        chunk = clean_dois[start : start + OPENALEX_BATCH_SIZE]
        params: Dict[str, str] = {"filter": f"doi:{'|'.join(chunk)}", "per-page": str(OPENALEX_BATCH_SIZE)}
        if mail:
            params["mailto"] = mail
        url = f"https://api.openalex.org/works?{urllib.parse.urlencode(params, safe=':|/')}"
        if fetcher is not None:
            payload = _invoke_openalex_fetcher(fetcher, url, headers)
        else:
            if http_get_bytes is None:
                raise RuntimeError("http_get_bytes callable is required for network OpenAlex fetch.")
            payload = json.loads(http_get_bytes(url, headers=headers, timeout=timeout).decode("utf-8"))
        batches += 1
        batch_works = payload.get("results") or []
        if isinstance(batch_works, list):
            works.extend(w for w in batch_works if isinstance(w, dict))
    return {"ok": True, "opt_in_required": False, "requested_dois": len(clean_dois), "batches": batches, "works": works}


def _resolve_ref_target(raw_ref: str, oa_to_doi: Dict[str, str]) -> str:
    ref = str(raw_ref or "").strip()
    if not ref:
        return ""
    low = ref.lower()
    if low.startswith(("10.", "https://doi.org/", "http://doi.org/", "doi:")):
        return normalize_doi(ref)
    short = ref.rsplit("/", 1)[-1].strip().upper()
    return oa_to_doi.get(low) or oa_to_doi.get(short) or (f"openalex:{short.lower()}" if short else "")


def sync_citation_graph_from_openalex(
    conn: sqlite3.Connection,
    dois: Sequence[str],
    *,
    allow_network: bool = False,
    mailto: str = "",
    fetcher: Optional[Callable[..., Any]] = None,
    timeout: int = 20,
    http_get_bytes: Optional[Callable[..., bytes]] = None,
) -> Dict[str, Any]:
    """Fetch OpenAlex works in 50-DOI batches and persist directed `cites` edges into `citation_edges`."""
    ensure_citation_edges_table(conn)
    res = fetch_openalex_batch(
        dois,
        allow_network=allow_network,
        mailto=mailto,
        fetcher=fetcher,
        timeout=timeout,
        http_get_bytes=http_get_bytes,
    )
    if not res.get("ok"):
        return {**res, "edges_upserted": 0}
    works: List[Dict[str, Any]] = res["works"]
    oa_to_doi: Dict[str, str] = {}
    for w in works:
        w_doi, oa_id = normalize_doi(str(w.get("doi") or "")), str(w.get("id") or "").strip()
        if w_doi and oa_id:
            oa_to_doi[oa_id.lower()] = w_doi
            oa_to_doi[oa_id.rsplit("/", 1)[-1].upper()] = w_doi
    edges: List[Dict[str, Any]] = []
    for w in works:
        src_doi = normalize_doi(str(w.get("doi") or ""))
        if not src_doi:
            continue
        oa_id = str(w.get("id") or "").strip()
        meta = {
            "title": str(w.get("display_name") or w.get("title") or ""),
            "publication_year": int(w.get("publication_year") or 0),
            "cited_by_count": int(w.get("cited_by_count") or 0),
        }
        for raw_ref in (*list(w.get("referenced_work_dois") or []), *list(w.get("referenced_works") or [])):
            dst = _resolve_ref_target(str(raw_ref), oa_to_doi)
            if dst and dst != src_doi:
                edges.append({
                    "src_doi": src_doi,
                    "dst_doi": dst,
                    "relation_type": "cites",
                    "openalex_id": oa_id,
                    "weight": 1.0,
                    "metadata": meta,
                })
    written = batch_upsert_citation_edges(conn, edges)
    return {"ok": True, "batches": res["batches"], "works_fetched": len(works), "edges_upserted": written, "stats": citation_graph_stats(conn)}


__all__ = [
    "OPENALEX_BATCH_SIZE",
    "_UA",
    "_invoke_openalex_fetcher",
    "_resolve_ref_target",
    "fetch_openalex_batch",
    "sync_citation_graph_from_openalex",
]

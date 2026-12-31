"""Tiered Academic Web Browsing (W0 `/llms.txt` + Static HTML, W1 Scholar APIs) (`scholar_search.py`, L3)."""

from __future__ import annotations

import json
import re
import urllib.parse
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from karius_academic_system.foundation.multilingual import detect_multilingual_ipi
from karius_academic_system.foundation.token_utils import estimate_tokens, truncate_to_token_budget
from karius_academic_system.studio.core.ir import CanonicalDocument
from karius_academic_system.studio.ingestors.web.crawl import normalize_canonical_url
from karius_academic_system.studio.ingestors.web.fetch import (
    DEFAULT_MAX_REDIRECTS,
    DEFAULT_MAX_WEB_BYTES,
    WebTransport,
    fetch_web_url,
    is_web_url,
)
from karius_academic_system.studio.ingestors.web.parser import (
    WebExtractionResult,
    _split_doc_sections,
    build_web_outline,
    extract_focused_markdown,
    extract_web_content,
)

SUPPORTED_ACADEMIC_PROVIDERS: Tuple[str, ...] = ("openalex", "arxiv", "crossref", "europepmc", "wikipedia")
_MD_LINK_RE = re.compile(r"\[([^\]]{1,120})\]\((https?://[^)\s]+)\)")


@dataclass(frozen=True)
class WebBrowseOptions:
    """Configuration for safe, token-budgeted W0/W1 web browsing."""

    allow_web_egress: bool = False
    allow_private_hosts: bool = False
    respect_robots: bool = True
    prefer_llms_txt: bool = True
    use_cache: bool = True
    cache_ttl_sec: int = 86400
    max_tokens: int = 2000
    max_bytes: int = DEFAULT_MAX_WEB_BYTES
    max_redirects: int = DEFAULT_MAX_REDIRECTS
    timeout_sec: int = 20
    allowed_domains: Tuple[str, ...] = ()
    denied_domains: Tuple[str, ...] = ()
    strip_chrome: bool = True


@dataclass
class WebPageOutline:
    """Structured token-efficient page outline returned by `browse_web_page`."""

    url: str
    canonical_url: str
    title: str
    description: str = ""
    fetched_via: str = "static_w0"
    cached: bool = False
    estimated_tokens: int = 0
    hidden_nodes_stripped: int = 0
    sections: List[Dict[str, Any]] = field(default_factory=list)
    links: List[Dict[str, str]] = field(default_factory=list)
    ipi_flagged: bool = False
    ipi_patterns: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def _try_llms_txt(clean_url: str, opts: WebBrowseOptions, transport: Optional[WebTransport]) -> Optional[Tuple[CanonicalDocument, WebExtractionResult, str, Dict[str, str]]]:
    if not opts.prefer_llms_txt:
        return None
    parsed = urllib.parse.urlparse(clean_url)
    pl = (parsed.path or "/").lower()
    if pl not in {"", "/", "/docs", "/docs/", "/llms.txt", "/llms-full.txt"} and not pl.endswith("/llms.txt"):
        return None
    llms_url = clean_url if pl.endswith(("/llms.txt", "/llms-full.txt")) else f"{parsed.scheme}://{parsed.netloc}/llms.txt"
    try:
        fetched = fetch_web_url(llms_url, timeout_sec=min(12, opts.timeout_sec), max_bytes=min(opts.max_bytes, 2 * 1024 * 1024), allow_private_hosts=opts.allow_private_hosts, max_redirects=opts.max_redirects, allowed_domains=opts.allowed_domains or None, denied_domains=opts.denied_domains or None, respect_robots=False, transport=transport)
    except Exception:
        return None
    body = fetched.text.strip()
    if fetched.status_code != 200 or not body or "<html" in body[:300].lower() or "text/html" in fetched.content_type.lower():
        return None
    doc = CanonicalDocument.from_markdown(body, title="", source_path=fetched.final_url)
    links = [{"text": m.group(1).strip(), "href": m.group(2).strip()} for m in _MD_LINK_RE.finditer(body)]
    plain = doc.plain_text()
    res = WebExtractionResult(fetched.final_url, "llms_txt", doc.metadata.title or parsed.netloc, fetched.final_url, links=links, word_count=len(plain.split()), plain_text=plain)
    return doc, res, "llms_txt_w0", fetched.headers


def _hydrate_cached_page(row: Dict[str, Any], canon_req: str, fallback_via: str) -> Tuple[CanonicalDocument, WebExtractionResult, Dict[str, Any]]:
    doc = CanonicalDocument.from_markdown(str(row.get("markdown_text") or ""), title=str(row.get("title") or ""), source_path=canon_req)
    outline = dict(row.get("outline") or {})
    links = [{"text": x.get("text", ""), "href": x.get("href", "")} for x in (outline.get("links") or []) if isinstance(x, dict)]
    res = WebExtractionResult(canon_req, "web_cache", str(row.get("title") or doc.metadata.title), canon_req, links=links, word_count=len(doc.plain_text().split()), plain_text=doc.plain_text(), hidden_nodes_stripped=int(outline.get("hidden_nodes_stripped") or 0))
    return doc, res, outline or build_web_outline(doc, res, fetched_via=str(row.get("fetched_via") or fallback_via))


def _load_or_fetch_page(url: str, opts: WebBrowseOptions, *, db: Optional[Any], transport: Optional[WebTransport]) -> Tuple[CanonicalDocument, WebExtractionResult, Dict[str, Any], bool]:
    clean_url = str(url or "").strip()
    if not is_web_url(clean_url):
        raise ValueError(f"URL không hợp lệ: `{clean_url}`")
    canon_req = normalize_canonical_url(clean_url)
    cached_row = db.get_web_cache(canon_req, include_expired=True) if (db is not None and opts.use_cache) else None
    if cached_row is not None and not cached_row.get("expired"):
        doc, res, outline = _hydrate_cached_page(cached_row, canon_req, "static_w0")
        return doc, res, outline, True
    if not opts.allow_web_egress and transport is None:
        raise PermissionError("Web egress đang tắt mặc định (`allow_web_egress=False`). Hãy bật `allow_web_egress=True` hoặc dùng cache cục bộ.")
    if (llms_hit := _try_llms_txt(clean_url, opts, transport)) is not None:
        doc, res, fetched_via, resp_headers = llms_hit
    else:
        etag = str(cached_row.get("etag") or "") if cached_row else ""
        fetched = fetch_web_url(clean_url, timeout_sec=opts.timeout_sec, max_bytes=opts.max_bytes, allow_private_hosts=opts.allow_private_hosts, max_redirects=opts.max_redirects, allowed_domains=opts.allowed_domains or None, denied_domains=opts.denied_domains or None, etag=etag, respect_robots=opts.respect_robots, transport=transport)
        if fetched.not_modified and cached_row is not None:
            doc, res, outline = _hydrate_cached_page(cached_row, canon_req, "etag_304_cache")
            return doc, res, outline, True
        doc, res = extract_web_content(fetched.text, base_url=fetched.final_url, content_type=fetched.content_type, strip_chrome=opts.strip_chrome)
        fetched_via, resp_headers = "static_w0", fetched.headers
    outline = build_web_outline(doc, res, fetched_via=fetched_via)
    full_md = extract_focused_markdown(doc, max_tokens=max(opts.max_tokens * 4, 8000))
    if db is not None and opts.use_cache:
        db.upsert_web_cache(canon_req, title=str(outline.get("title") or res.title), outline=outline, markdown_text=full_md, etag=resp_headers.get("etag", ""), last_modified=resp_headers.get("last-modified", ""), content_type=resp_headers.get("content-type", ""), fetched_via=fetched_via, token_count=int(outline.get("estimated_tokens") or 0), ttl_sec=opts.cache_ttl_sec)
    return doc, res, outline, False


def browse_web_page(
    url: str, opts: Optional[WebBrowseOptions] = None, *, action: str = "outline", section_id: str = "",
    link_id: str = "", focus_query: str = "", save_path: Optional[Path] = None, db: Optional[Any] = None, transport: Optional[WebTransport] = None,
) -> Dict[str, Any]:
    """Browse a web page in W0 stages: outline, read_section, follow_link, search_in_page, save_to_vault."""
    eff_opts, act = opts or WebBrowseOptions(), str(action or "outline").strip().lower()
    doc, res, outline, was_cached = _load_or_fetch_page(url, eff_opts, db=db, transport=transport)
    ipi = detect_multilingual_ipi(res.plain_text or doc.plain_text())
    po = WebPageOutline(
        url=str(url).strip(), canonical_url=str(outline.get("canonical_url") or res.canonical_url or url),
        title=str(outline.get("title") or res.title), description=str(outline.get("description") or ""),
        fetched_via=str(outline.get("fetched_via") or "static_w0"), cached=was_cached,
        estimated_tokens=int(outline.get("estimated_tokens") or 0),
        hidden_nodes_stripped=int(outline.get("hidden_nodes_stripped") or res.hidden_nodes_stripped),
        sections=list(outline.get("sections") or []), links=list(outline.get("links") or []),
        ipi_flagged=bool(ipi.get("ipi_suspected")), ipi_patterns=list(ipi.get("matched_patterns") or []),
    )
    if act == "outline":
        return {"ok": True, "action": "outline", "outline": po.to_dict(), "ipi_check": ipi}
    if act == "read_section":
        secs, wanted = _split_doc_sections(doc), str(section_id or "").strip().lower()
        picked = next((s for i, s in enumerate(secs, 1) if (not wanted and i == 1) or str(s.get("section_id") or "").lower() == wanted or str(i) == wanted), None)
        if picked is None:
            return {"ok": False, "action": act, "error": f"Không tìm thấy mục `{section_id}`.", "available_sections": [s["section_id"] for s in secs]}
        md = truncate_to_token_budget(str(picked.get("markdown") or ""), eff_opts.max_tokens, suffix="\n[... truncated]")
        return {"ok": True, "action": act, "url": po.canonical_url, "section_id": picked["section_id"], "heading": picked["heading"], "token_count": estimate_tokens(md), "markdown": md, "cached": was_cached, "ipi_check": detect_multilingual_ipi(md)}
    if act == "follow_link":
        w_lk = str(link_id or "").strip().lower()
        href = next((str(lk.get("href") or "").strip() for i, lk in enumerate(po.links, 1) if str(lk.get("link_id") or "").lower() == w_lk or str(i) == w_lk), "")
        if not href:
            return {"ok": False, "action": act, "error": f"Không tìm thấy liên kết `{link_id}`.", "links_count": len(po.links)}
        followed = browse_web_page(href, eff_opts, action="outline", db=db, transport=transport)
        return {"ok": bool(followed.get("ok")), "action": act, "from_url": po.canonical_url, "followed_link_id": link_id, "target_url": href, **{k: v for k, v in followed.items() if k not in {"ok", "action"}}}
    if act == "search_in_page":
        focused = extract_focused_markdown(doc, focus_query=focus_query, max_tokens=eff_opts.max_tokens)
        return {"ok": True, "action": act, "url": po.canonical_url, "focus_query": focus_query, "token_count": estimate_tokens(focused), "markdown": focused, "cached": was_cached, "ipi_check": detect_multilingual_ipi(focused)}
    if act == "save_to_vault":
        focused = extract_focused_markdown(doc, focus_query=focus_query, max_tokens=eff_opts.max_tokens)
        content = f"---\ntitle: \"{po.title.replace(chr(34), chr(39))}\"\nsource_url: \"{po.canonical_url}\"\nfetched_via: \"{po.fetched_via}\"\nfetched_at: \"{datetime.now(UTC).isoformat()}\"\n---\n\n{focused}\n"
        saved = ""
        if save_path is not None:
            dest = Path(save_path).expanduser().resolve()
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(content, encoding="utf-8")
            saved = str(dest)
        return {"ok": True, "action": act, "saved_path": saved, "token_count": estimate_tokens(content), "outline": po.to_dict(), "ipi_check": ipi}
    return {"ok": False, "action": act, "error": f"Hành động không hợp lệ: `{act}`."}


def _reconstruct_openalex_abstract(inv_idx: Any) -> str:
    if not isinstance(inv_idx, dict):
        return ""
    pairs = sorted((pos, str(word)) for word, poss in inv_idx.items() if isinstance(poss, list) for pos in poss if isinstance(pos, int))
    return " ".join(w for _, w in pairs)[:1200]


def _query_openalex(q: str, limit: int, timeout: int, tr: Optional[WebTransport]) -> List[Dict[str, Any]]:
    data = json.loads(fetch_web_url(f"https://api.openalex.org/works?search={urllib.parse.quote_plus(q)}&per-page={limit}", timeout_sec=timeout, respect_robots=False, transport=tr).text or "{}")
    return [
        {"provider": "openalex", "title": str(w.get("display_name") or w.get("title") or "").strip(), "authors": [a for a in (str(((x.get("author") or {}).get("display_name")) or "").strip() for x in (w.get("authorships") or []) if isinstance(x, dict)) if a][:8], "year": int(w.get("publication_year") or 0), "doi": str(w.get("doi") or "").replace("https://doi.org/", "").strip(), "venue": str((((w.get("primary_location") or {}).get("source") or {}).get("display_name")) or "").strip(), "url": str(((w.get("open_access") or {}).get("oa_url")) or w.get("id") or "").strip(), "cited_by_count": int(w.get("cited_by_count") or 0), "abstract": _reconstruct_openalex_abstract(w.get("abstract_inverted_index"))}
        for w in (data.get("results") or []) if isinstance(w, dict)
    ]


def _query_arxiv(q: str, limit: int, timeout: int, tr: Optional[WebTransport]) -> List[Dict[str, Any]]:
    txt = fetch_web_url(f"https://export.arxiv.org/api/query?search_query=all:{urllib.parse.quote_plus(q)}&max_results={limit}", timeout_sec=timeout, respect_robots=False, transport=tr).text or "<feed/>"
    root, ns = ET.fromstring(txt.strip().encode("utf-8", errors="replace")), "{http://www.w3.org/2005/Atom}"
    return [
        {"provider": "arxiv", "title": " ".join((e.findtext(f"{ns}title") or "").split()), "authors": [n for n in (" ".join((a.findtext(f"{ns}name") or "").split()) for a in e.findall(f"{ns}author")) if n][:8], "year": int(pub[:4]) if len(pub := (e.findtext(f"{ns}published") or "").strip()) >= 4 and pub[:4].isdigit() else 0, "doi": "", "arxiv_id": raw_id.rsplit("/abs/", 1)[-1] if "/abs/" in (raw_id := (e.findtext(f"{ns}id") or "").strip()) else raw_id, "venue": "arXiv", "url": raw_id, "abstract": " ".join((e.findtext(f"{ns}summary") or "").split())[:1200]}
        for e in root.findall(f"{ns}entry")
    ]


def _query_crossref(q: str, limit: int, timeout: int, tr: Optional[WebTransport]) -> List[Dict[str, Any]]:
    items = ((json.loads(fetch_web_url(f"https://api.crossref.org/works?query={urllib.parse.quote_plus(q)}&rows={limit}", timeout_sec=timeout, respect_robots=False, transport=tr).text or "{}")).get("message") or {}).get("items") or []
    return [
        {"provider": "crossref", "title": str((it.get("title") or [""])[0] or "").strip(), "authors": [f"{a.get('given', '')} {a.get('family', '')}".strip() for a in (it.get("author") or []) if isinstance(a, dict)][:8], "year": int(dp[0]) if (dp := (((it.get("published") or it.get("issued") or {}).get("date-parts")) or [[0]])[0]) and str(dp[0]).isdigit() else 0, "doi": str(it.get("DOI") or "").strip(), "venue": str((it.get("container-title") or [""])[0] or "").strip(), "url": str(it.get("URL") or "").strip(), "abstract": ""}
        for it in items if isinstance(it, dict)
    ]


def _query_europepmc(q: str, limit: int, timeout: int, tr: Optional[WebTransport]) -> List[Dict[str, Any]]:
    items = ((json.loads(fetch_web_url(f"https://www.ebi.ac.uk/europepmc/webservices/rest/search?query={urllib.parse.quote_plus(q)}&pageSize={limit}&format=json", timeout_sec=timeout, respect_robots=False, transport=tr).text or "{}")).get("resultList") or {}).get("result") or []
    return [
        {"provider": "europepmc", "title": str(it.get("title") or "").strip(), "authors": [a.strip() for a in str(it.get("authorString") or "").split(",") if a.strip()][:8], "year": int(it["pubYear"]) if str(it.get("pubYear") or "").isdigit() else 0, "doi": str(it.get("doi") or "").strip(), "venue": str(it.get("journalTitle") or "").strip(), "url": f"https://europepmc.org/article/{it.get('source', 'MED')}/{it.get('id', '')}" if it.get("id") else "", "abstract": str(it.get("abstractText") or "")[:1200]}
        for it in items if isinstance(it, dict)
    ]


def _query_wikipedia(q: str, limit: int, timeout: int, tr: Optional[WebTransport]) -> List[Dict[str, Any]]:
    items = ((json.loads(fetch_web_url(f"https://en.wikipedia.org/w/api.php?action=query&list=search&srsearch={urllib.parse.quote_plus(q)}&srlimit={limit}&format=json", timeout_sec=timeout, respect_robots=False, transport=tr).text or "{}")).get("query") or {}).get("search") or []
    return [
        {"provider": "wikipedia", "title": str(it.get("title") or "").strip(), "authors": [], "year": 0, "doi": "", "venue": "Wikipedia", "url": f"https://en.wikipedia.org/wiki/{urllib.parse.quote(str(it.get('title') or '').replace(' ', '_'))}", "abstract": re.sub(r"<[^>]+>", "", str(it.get("snippet") or "")).strip()}
        for it in items if isinstance(it, dict)
    ]


_PROVIDER_DISPATCH: Dict[str, Callable[[str, int, int, Optional[WebTransport]], List[Dict[str, Any]]]] = {
    "openalex": _query_openalex, "arxiv": _query_arxiv, "crossref": _query_crossref, "europepmc": _query_europepmc, "wikipedia": _query_wikipedia,
}


def search_academic_web(
    query: str, *, providers: Sequence[str] = ("openalex", "arxiv"), limit: int = 10,
    allow_web_egress: bool = False, timeout_sec: int = 20, transport: Optional[WebTransport] = None,
) -> Dict[str, Any]:
    """W1 structured academic API search (OpenAlex, arXiv, Crossref, Europe PMC, Wikipedia) with opt-in egress guard."""
    clean_q = str(query or "").strip()
    if not clean_q:
        raise ValueError("`query` không được để trống khi tìm kiếm học thuật.")
    if not allow_web_egress and transport is None:
        raise PermissionError("Tìm kiếm web học thuật đang tắt mặc định (`allow_web_egress=False`). Hãy truyền `allow_web_egress=True` để bật.")
    eff_limit = max(1, min(50, int(limit)))
    chosen = [p.strip().lower() for p in providers if str(p or "").strip().lower() in _PROVIDER_DISPATCH] or ["openalex", "arxiv"]
    results, errors, seen = [], [], set()
    for prov in chosen:
        try:
            for item in _PROVIDER_DISPATCH[prov](clean_q, eff_limit, timeout_sec, transport):
                dk = (item.get("doi") or "").lower().strip() or re.sub(r"\W+", "", str(item.get("title") or "").lower())
                if dk and dk in seen:
                    continue
                if dk:
                    seen.add(dk)
                results.append(item)
        except Exception as exc:
            errors.append({"provider": prov, "error": str(exc)})
    return {"ok": True, "query": clean_q, "providers": chosen, "count": len(results), "results": results[: eff_limit * len(chosen)], "errors": errors}


__all__ = ["SUPPORTED_ACADEMIC_PROVIDERS", "WebBrowseOptions", "WebPageOutline", "browse_web_page", "search_academic_web"]

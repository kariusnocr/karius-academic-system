"""Canonical URL Normalization, Sitemap/RSS Discovery & SHA-256 Deduplicated Crawler (`web/crawl.py`, L3)."""

from __future__ import annotations

import collections
import hashlib
import re
import time
import urllib.parse
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from typing import Any, Callable, Deque, Dict, List, Optional, Sequence, Set, Tuple

from karius_academic_system.studio.core.ir import CanonicalDocument
from karius_academic_system.studio.ingestors.web.fetch import DEFAULT_MAX_WEB_BYTES, fetch_web_url, is_web_url
from karius_academic_system.studio.ingestors.web.parser import WebExtractionResult, extract_web_content

_TRACKING_QUERY_PARAMS = frozenset(
    {"fbclid", "gclid", "dclid", "msclkid", "mc_cid", "mc_eid", "ref", "ref_src", "spm", "igshid"}
)


def normalize_canonical_url(url: str) -> str:
    """Normalize a URL for deduplication (strip fragments, default ports, and UTM/tracking params)."""
    raw = str(url or "").strip()
    if not raw:
        return ""
    parsed = urllib.parse.urlsplit(raw)
    scheme, host = (parsed.scheme or "https").lower(), (parsed.hostname or "").lower()
    if not host:
        return raw
    port = parsed.port
    if (scheme == "http" and port == 80) or (scheme == "https" and port == 443):
        port = None
    netloc = f"{host}:{port}" if port else host
    path = re.sub(r"/{2,}", "/", parsed.path or "/")
    if len(path) > 1 and path.endswith("/"):
        path = path.rstrip("/")
    clean_q = sorted(
        (k, v) for k, v in urllib.parse.parse_qsl(parsed.query, keep_blank_values=False)
        if not k.lower().startswith("utm_") and k.lower() not in _TRACKING_QUERY_PARAMS
    )
    return urllib.parse.urlunsplit((scheme, netloc, path, urllib.parse.urlencode(clean_q, doseq=True), ""))


def parse_sitemap_xml(xml_text: str) -> Tuple[List[str], List[str]]:
    """Parse XML `sitemap.xml` (`<urlset>` or `<sitemapindex>`) into `(page_urls, child_sitemaps)`."""
    page_urls: List[str] = []
    child_sitemaps: List[str] = []
    try:
        root = ET.fromstring((xml_text or "").strip().encode("utf-8", errors="replace"))
    except ET.ParseError:
        return page_urls, child_sitemaps
    local_root = root.tag.rsplit("}", 1)[-1].lower()
    target = child_sitemaps if local_root == "sitemapindex" else (page_urls if local_root == "urlset" else None)
    if target is not None:
        for el in root.iter():
            if el.tag.rsplit("}", 1)[-1].lower() == "loc" and el.text:
                loc = el.text.strip()
                if is_web_url(loc) and loc not in target:
                    target.append(loc)
    return page_urls, child_sitemaps


def _looks_like_sitemap(url: str, body: str, content_type: str = "") -> bool:
    head = (body or "")[:1200].lower()
    if "<urlset" in head or "<sitemapindex" in head:
        return True
    ct = (content_type or "").lower()
    return ("xml" in ct or url.lower().endswith(".xml")) and ("<loc>" in head and ("<url>" in head or "<sitemap>" in head))


def _content_sha256(plain_text: str) -> str:
    return hashlib.sha256(re.sub(r"\s+", " ", (plain_text or "").strip()).encode("utf-8")).hexdigest()


@dataclass
class WebCrawlItem:
    requested_url: str
    canonical_url: str
    source_kind: str = "web_html"
    title: str = ""
    content_sha256: str = ""
    word_count: int = 0
    status: str = "ok"
    error: str = ""
    document: Optional[CanonicalDocument] = None
    extraction: Optional[WebExtractionResult] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "requested_url": self.requested_url, "canonical_url": self.canonical_url, "source_kind": self.source_kind,
            "title": self.title, "content_sha256": self.content_sha256, "word_count": self.word_count,
            "status": self.status, "error": self.error,
        }


@dataclass
class WebCrawlReport:
    seed_urls: List[str] = field(default_factory=list)
    discovered_urls: List[str] = field(default_factory=list)
    fetched_count: int = 0
    unique_count: int = 0
    duplicate_url_count: int = 0
    duplicate_content_count: int = 0
    error_count: int = 0
    items: List[WebCrawlItem] = field(default_factory=list)
    documents: List[CanonicalDocument] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "seed_urls": list(self.seed_urls), "discovered_urls": list(self.discovered_urls),
            "fetched_count": self.fetched_count, "unique_count": self.unique_count,
            "duplicate_url_count": self.duplicate_url_count, "duplicate_content_count": self.duplicate_content_count,
            "error_count": self.error_count, "items": [it.to_dict() for it in self.items], "warnings": list(self.warnings),
        }


def _enqueue_sitemap_urls(
    raw_url: str, final_url: str, body: str, sm_depth: int, max_sitemap_depth: int,
    queue: Deque[Tuple[str, int]], seen_urls: Set[str], report: WebCrawlReport,
) -> None:
    page_locs, child_sms = parse_sitemap_xml(body)
    if sm_depth < max_sitemap_depth:
        for sm_u in child_sms:
            if normalize_canonical_url(sm_u) not in seen_urls:
                report.discovered_urls.append(sm_u)
                queue.append((sm_u, sm_depth + 1))
    for pg_u in page_locs:
        if normalize_canonical_url(pg_u) not in seen_urls:
            report.discovered_urls.append(pg_u)
            queue.append((pg_u, sm_depth))
    report.items.append(WebCrawlItem(raw_url, normalize_canonical_url(final_url), "sitemap", f"Sitemap ({len(page_locs)} URLs, {len(child_sms)} child sitemaps)", status="sitemap_expanded"))


def _try_expand_feed(raw_url: str, final_url: str, res: WebExtractionResult, sm_depth: int, queue: Deque[Tuple[str, int]], seen_urls: Set[str], report: WebCrawlReport) -> bool:
    added = 0
    for ent in res.feed_entries:
        link_u = (ent.get("link") or "").strip()
        if is_web_url(link_u) and normalize_canonical_url(link_u) not in seen_urls:
            report.discovered_urls.append(link_u)
            queue.append((link_u, sm_depth))
            added += 1
    if added > 0:
        report.items.append(WebCrawlItem(raw_url, normalize_canonical_url(final_url), res.kind, res.title, word_count=res.word_count, status="feed_expanded", extraction=res))
        return True
    return False


def crawl_web_sources(
    urls: Sequence[str] | str,
    *,
    max_pages: int = 50,
    delay_sec: float = 0.5,
    expand_sitemaps: bool = True,
    expand_feeds: bool = True,
    max_sitemap_depth: int = 2,
    strip_chrome: bool = True,
    timeout_sec: int = 25,
    max_bytes: int = DEFAULT_MAX_WEB_BYTES,
    allow_private_hosts: bool = False,
    transport: Optional[Callable[[str, Dict[str, str], int], Tuple[int, str, Dict[str, str], bytes]]] = None,
    sleep_fn: Optional[Callable[[float], None]] = None,
) -> WebCrawlReport:
    """Batch-crawl URLs with sitemap/RSS discovery, SSRF guard, polite delay & SHA-256 deduplication."""
    seeds = [urls.strip()] if isinstance(urls, str) else [str(u).strip() for u in urls if str(u).strip()]
    cap, eff_delay, eff_sleep = max(1, int(max_pages)), max(0.0, float(delay_sec)), (sleep_fn or time.sleep)
    report = WebCrawlReport(seed_urls=list(seeds))
    queue: Deque[Tuple[str, int]] = collections.deque((u, 0) for u in seeds)
    seen_urls: Set[str] = set()
    seen_hashes: Dict[str, str] = {}
    network_calls = 0

    while queue and report.unique_count < cap:
        raw_url, sm_depth = queue.popleft()
        if not is_web_url(raw_url):
            report.error_count += 1
            report.items.append(WebCrawlItem(raw_url, "", status="error", error=f"URL không hợp lệ: `{raw_url}`"))
            continue
        norm_req = normalize_canonical_url(raw_url)
        if norm_req in seen_urls:
            report.duplicate_url_count += 1
            report.items.append(WebCrawlItem(raw_url, norm_req, status="duplicate_url"))
            continue
        seen_urls.add(norm_req)

        if network_calls > 0 and eff_delay > 0.0:
            eff_sleep(eff_delay)
        network_calls += 1
        try:
            fetched = fetch_web_url(raw_url, timeout_sec=timeout_sec, max_bytes=max_bytes, allow_private_hosts=allow_private_hosts, transport=transport)
        except Exception as exc:
            report.error_count += 1
            report.warnings.append(f"Lỗi tải `{raw_url}`: {exc}")
            report.items.append(WebCrawlItem(raw_url, norm_req, status="error", error=str(exc)))
            continue

        report.fetched_count += 1
        if expand_sitemaps and _looks_like_sitemap(fetched.final_url, fetched.text, fetched.content_type):
            _enqueue_sitemap_urls(raw_url, fetched.final_url, fetched.text, sm_depth, max_sitemap_depth, queue, seen_urls, report)
            continue

        doc, res = extract_web_content(fetched.text, base_url=fetched.final_url, content_type=fetched.content_type, strip_chrome=strip_chrome)
        if expand_feeds and res.kind in {"rss_feed", "atom_feed"} and res.feed_entries and _try_expand_feed(raw_url, fetched.final_url, res, sm_depth, queue, seen_urls, report):
            continue

        canon_url = normalize_canonical_url(res.canonical_url or fetched.final_url or raw_url)
        if canon_url != norm_req and canon_url in seen_urls:
            report.duplicate_url_count += 1
            report.items.append(WebCrawlItem(raw_url, canon_url, res.kind, res.title, status="duplicate_url"))
            continue
        seen_urls.add(canon_url)

        c_hash = _content_sha256(res.plain_text)
        if c_hash in seen_hashes and res.plain_text.strip():
            report.duplicate_content_count += 1
            report.items.append(WebCrawlItem(raw_url, canon_url, res.kind, res.title, c_hash, res.word_count, status="duplicate_content"))
            continue
        seen_hashes[c_hash] = canon_url
        doc.metadata.extra["canonical_url_normalized"], doc.metadata.extra["content_sha256"] = canon_url, c_hash
        report.unique_count += 1
        report.documents.append(doc)
        report.items.append(WebCrawlItem(raw_url, canon_url, res.kind, res.title, c_hash, res.word_count, status="ok", document=doc, extraction=res))
    return report

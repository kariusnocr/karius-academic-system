"""Thin Compatibility Shim (`< 80 LOC`, L3) re-exporting `studio.ingestors.web`."""

from __future__ import annotations

from karius_academic_system.studio.ingestors.web import (
    DEFAULT_MAX_WEB_BYTES,
    DEFAULT_USER_AGENT,
    WebCrawlItem,
    WebCrawlReport,
    WebExtractionResult,
    WebFetchResult,
    crawl_web_sources,
    extract_web_content,
    fetch_web_url,
    ingest_web_to_canonical,
    is_web_url,
    normalize_canonical_url,
    parse_sitemap_xml,
)

__all__ = [
    "DEFAULT_MAX_WEB_BYTES",
    "DEFAULT_USER_AGENT",
    "WebCrawlItem",
    "WebCrawlReport",
    "WebExtractionResult",
    "WebFetchResult",
    "crawl_web_sources",
    "extract_web_content",
    "fetch_web_url",
    "ingest_web_to_canonical",
    "is_web_url",
    "normalize_canonical_url",
    "parse_sitemap_xml",
]

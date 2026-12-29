"""Modular Web Ingestor Package (`studio/ingestors/web/`, L3)."""

from __future__ import annotations

from karius_academic_system.studio.ingestors.web.crawl import (
    WebCrawlItem,
    WebCrawlReport,
    crawl_web_sources,
    normalize_canonical_url,
    parse_sitemap_xml,
)
from karius_academic_system.studio.ingestors.web.fetch import (
    DEFAULT_MAX_WEB_BYTES,
    DEFAULT_USER_AGENT,
    WebFetchResult,
    fetch_web_url,
    is_web_url,
)
from karius_academic_system.studio.ingestors.web.parser import (
    WebExtractionResult,
    extract_web_content,
    ingest_web_to_canonical,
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

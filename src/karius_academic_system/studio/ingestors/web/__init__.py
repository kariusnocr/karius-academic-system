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
    DEFAULT_MAX_REDIRECTS,
    DEFAULT_MAX_WEB_BYTES,
    DEFAULT_USER_AGENT,
    WebFetchResult,
    check_robots_allowed,
    fetch_web_url,
    is_web_url,
)
from karius_academic_system.studio.ingestors.web.parser import (
    WebExtractionResult,
    build_web_outline,
    extract_focused_markdown,
    extract_web_content,
    ingest_web_to_canonical,
)
from karius_academic_system.studio.ingestors.web.scholar_search import (
    SUPPORTED_ACADEMIC_PROVIDERS,
    WebBrowseOptions,
    WebPageOutline,
    browse_web_page,
    search_academic_web,
)

__all__ = [
    "DEFAULT_MAX_REDIRECTS",
    "DEFAULT_MAX_WEB_BYTES",
    "DEFAULT_USER_AGENT",
    "SUPPORTED_ACADEMIC_PROVIDERS",
    "WebBrowseOptions",
    "WebCrawlItem",
    "WebCrawlReport",
    "WebExtractionResult",
    "WebFetchResult",
    "WebPageOutline",
    "browse_web_page",
    "build_web_outline",
    "check_robots_allowed",
    "crawl_web_sources",
    "extract_focused_markdown",
    "extract_web_content",
    "fetch_web_url",
    "ingest_web_to_canonical",
    "is_web_url",
    "normalize_canonical_url",
    "parse_sitemap_xml",
    "search_academic_web",
]

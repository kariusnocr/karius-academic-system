"""SQLite `web_cache` Repository & Mixin (`store/web_cache_repo.py`, L2)."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
import urllib.parse
from datetime import UTC, datetime, timedelta
from typing import Any, Dict, Optional

from karius_academic_system.core.utils import now_utc_iso


def url_cache_hash(canonical_url: str) -> str:
    """Return canonical SHA-256 hex digest key for a web URL."""
    return hashlib.sha256(str(canonical_url or "").strip().encode("utf-8")).hexdigest()


def _hydrate_web_cache_row(row: sqlite3.Row, *, now_iso: str) -> Dict[str, Any]:
    d = dict(row)
    try:
        parsed = json.loads(str(d.get("outline_json") or "{}"))
        d["outline"] = parsed if isinstance(parsed, dict) else {}
    except Exception:
        d["outline"] = {}
    d["token_count"] = int(d.get("token_count") or 0)
    exp = str(d.get("expires_at") or "").strip()
    d["expired"] = bool(exp and exp < now_iso)
    return d


def get_web_cache(
    conn: sqlite3.Connection, lock: threading.RLock, url_or_hash: str, *, include_expired: bool = False
) -> Optional[Dict[str, Any]]:
    """Fetch a cached web page entry by canonical URL or SHA-256 hash."""
    raw = str(url_or_hash or "").strip()
    if not raw:
        return None
    key = raw if (len(raw) == 64 and all(c in "0123456789abcdef" for c in raw.lower())) else url_cache_hash(raw)
    now_iso = now_utc_iso()
    with lock:
        row = conn.execute(
            "SELECT url_hash, canonical_url, domain, etag, last_modified, content_type, fetched_via, "
            "title, outline_json, markdown_text, token_count, fetched_at, expires_at "
            "FROM web_cache WHERE url_hash = ? LIMIT 1",
            (key,),
        ).fetchone()
    if not row:
        return None
    hydrated = _hydrate_web_cache_row(row, now_iso=now_iso)
    return None if (hydrated["expired"] and not include_expired) else hydrated


def upsert_web_cache(
    conn: sqlite3.Connection, lock: threading.RLock, canonical_url: str, *, title: str = "",
    outline: Optional[Dict[str, Any]] = None, markdown_text: str = "", etag: str = "",
    last_modified: str = "", content_type: str = "", fetched_via: str = "static_w0",
    token_count: int = 0, ttl_sec: int = 86400,
) -> Dict[str, Any]:
    """Insert or update a `web_cache` entry with TTL expiration."""
    clean_url = str(canonical_url or "").strip()
    if not clean_url:
        raise ValueError("`canonical_url` must not be empty when caching web content.")
    key = url_cache_hash(clean_url)
    domain = (urllib.parse.urlsplit(clean_url).hostname or "").lower()
    now_dt = datetime.now(UTC)
    fetched_at = now_dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    expires_at = (
        (now_dt + timedelta(seconds=max(0, int(ttl_sec)))).strftime("%Y-%m-%dT%H:%M:%SZ")
        if int(ttl_sec) > 0
        else ""
    )
    outline_json = json.dumps(outline or {}, ensure_ascii=False, sort_keys=True)
    tok_cnt = max(0, int(token_count))
    with lock:
        conn.execute(
            "INSERT INTO web_cache(url_hash, canonical_url, domain, etag, last_modified, content_type, "
            "fetched_via, title, outline_json, markdown_text, token_count, fetched_at, expires_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(url_hash) DO UPDATE SET canonical_url=excluded.canonical_url, domain=excluded.domain, "
            "etag=excluded.etag, last_modified=excluded.last_modified, content_type=excluded.content_type, "
            "fetched_via=excluded.fetched_via, title=excluded.title, outline_json=excluded.outline_json, "
            "markdown_text=excluded.markdown_text, token_count=excluded.token_count, "
            "fetched_at=excluded.fetched_at, expires_at=excluded.expires_at",
            (key, clean_url, domain, str(etag or ""), str(last_modified or ""), str(content_type or ""),
             str(fetched_via or "static_w0"), str(title or ""), outline_json, str(markdown_text or ""), tok_cnt, fetched_at, expires_at),
        )
        conn.commit()
    return {
        "url_hash": key, "canonical_url": clean_url, "domain": domain, "etag": str(etag or ""),
        "last_modified": str(last_modified or ""), "content_type": str(content_type or ""),
        "fetched_via": str(fetched_via or "static_w0"), "title": str(title or ""), "outline": dict(outline or {}),
        "markdown_text": str(markdown_text or ""), "token_count": tok_cnt, "fetched_at": fetched_at,
        "expires_at": expires_at, "expired": False,
    }


def purge_expired_web_cache(conn: sqlite3.Connection, lock: threading.RLock, *, now_iso: Optional[str] = None) -> int:
    """Delete expired `web_cache` entries and return the number of rows purged."""
    cutoff = str(now_iso or now_utc_iso()).strip()
    with lock:
        cur = conn.execute("DELETE FROM web_cache WHERE expires_at != '' AND expires_at < ?", (cutoff,))
        conn.commit()
        return max(0, int(cur.rowcount or 0))


class WebCacheRepoMixin:
    """StorageDB mixin delegating `web_cache` CRUD operations to `web_cache_repo`."""

    _conn: sqlite3.Connection
    _lock: threading.RLock

    def get_web_cache(self, url_or_hash: str, *, include_expired: bool = False) -> Optional[Dict[str, Any]]:
        return get_web_cache(self._conn, self._lock, url_or_hash, include_expired=include_expired)

    def upsert_web_cache(
        self, canonical_url: str, *, title: str = "", outline: Optional[Dict[str, Any]] = None,
        markdown_text: str = "", etag: str = "", last_modified: str = "", content_type: str = "",
        fetched_via: str = "static_w0", token_count: int = 0, ttl_sec: int = 86400,
    ) -> Dict[str, Any]:
        return upsert_web_cache(
            self._conn, self._lock, canonical_url, title=title, outline=outline, markdown_text=markdown_text,
            etag=etag, last_modified=last_modified, content_type=content_type, fetched_via=fetched_via,
            token_count=token_count, ttl_sec=ttl_sec,
        )

    def purge_expired_web_cache(self, *, now_iso: Optional[str] = None) -> int:
        return purge_expired_web_cache(self._conn, self._lock, now_iso=now_iso)


__all__ = ["WebCacheRepoMixin", "get_web_cache", "purge_expired_web_cache", "upsert_web_cache", "url_cache_hash"]

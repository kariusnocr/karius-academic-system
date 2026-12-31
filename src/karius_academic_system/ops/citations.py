"""Quản lý Thư mục & Trích dẫn Học thuật (DOI / ISBN / arXiv -> CrossRef, OpenAlex, OpenLibrary, arXiv; BibTeX/RIS/CSL/APA7/IEEE/Chicago + Auto-Linking `cites`/`part_of`)."""

from __future__ import annotations

import inspect
import json
import re
import sqlite3
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from typing import Any, Callable, Dict, List, Optional, Sequence, Set, Tuple

from karius_academic_system import APP_SHORT, __version__
from karius_academic_system import core as sc
from karius_academic_system.core.naming_rules import get_active_naming_rules, preview_naming
from karius_academic_system.core.utils import now_utc_iso
from karius_academic_system.ops.kg.weights import get_relation_weight
from karius_academic_system.store.academic_store import AcademicStore
from karius_academic_system.store.citation_repo import (
    batch_upsert_citation_edges,
    citation_graph_stats,
    ensure_citation_edges_table,
    normalize_doi,
)
from karius_academic_system.store.sqlite_store import StorageDB
from karius_academic_system.studio.visuals.tables import (
    build_literature_review_matrix,
    export_literature_matrix,
)

OPENALEX_BATCH_SIZE = 50

_DOI_RE = re.compile(r"\b(10\.\d{4,9}/[-._;()/:A-Za-z0-9]+)\b")
_ARXIV_RE = re.compile(r"(?:arXiv\s*[:/]\s*|arxiv\.org/(?:abs|pdf)/)(\d{4}\.\d{4,5}(?:v\d+)?|[a-z-]+(?:\.[A-Z]{2})?/\d{7})", re.I)
_ISBN_CAND_RE = re.compile(r"(?:ISBN(?:-1[03])?\s*[:#]?\s*)?((?:97[89][-\s]?)?(?:\d[-\s]?){9}[\dXx])\b")
_CITE_REF_RE = re.compile(r"(?:\\cite[a-z]*\{([^}]+)\}|\[@([A-Za-z0-9_.:-]+)\])")
_UA = f"KariusAcademicSystem/{__version__} (+https://github.com/kariusnocr/karius-academic-system)"


def is_valid_isbn10(digits: str) -> bool:
    if len(digits) != 10 or not digits[:9].isdigit():
        return False
    total = sum((10 - i) * int(ch) for i, ch in enumerate(digits[:9]))
    last = 10 if digits[9].upper() == "X" else (int(digits[9]) if digits[9].isdigit() else -1)
    return last >= 0 and (total + last) % 11 == 0


def is_valid_isbn13(digits: str) -> bool:
    if len(digits) != 13 or not digits.isdigit() or not digits.startswith(("978", "979")):
        return False
    total = sum((1 if i % 2 == 0 else 3) * int(ch) for i, ch in enumerate(digits[:12]))
    check = (10 - (total % 10)) % 10
    return check == int(digits[12])


def extract_identifiers(text: str) -> Dict[str, List[str]]:
    """Tự quét DOI, ISBN-10/13 (có kiểm chứng checksum) và arXiv ID từ văn bản hoặc tên tệp."""
    raw = text or ""
    dois: List[str] = []
    for m in _DOI_RE.finditer(raw):
        d = m.group(1).rstrip(".,;)]}")
        if d not in dois:
            dois.append(d)

    arxivs: List[str] = []
    for m in _ARXIV_RE.finditer(raw):
        aid = m.group(1).strip()
        if aid not in arxivs:
            arxivs.append(aid)

    isbns: List[str] = []
    for m in _ISBN_CAND_RE.finditer(raw):
        cleaned = re.sub(r"[^0-9Xx]", "", m.group(1)).upper()
        if ((len(cleaned) == 13 and is_valid_isbn13(cleaned)) or (len(cleaned) == 10 and is_valid_isbn10(cleaned))) and cleaned not in isbns:
            isbns.append(cleaned)

    return {"doi": dois, "isbn": isbns, "arxiv_id": arxivs}


def _http_get_bytes(url: str, *, accept: str = "application/json", timeout: int = 15, headers: Optional[Dict[str, str]] = None) -> bytes:
    req_headers = {"User-Agent": _UA, "Accept": accept}
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(url, headers=req_headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read()
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"HTTP {exc.code} khi tra cứu {url}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Lỗi kết nối tới {url}: {exc.reason}") from exc


def generate_citekey(authors: Sequence[str], year: int, title: str) -> str:
    """Sinh khóa trích dẫn ngắn chuẩn BibTeX (`<họ_tác_giả><năm><từ_đầu_nhan_đề>`, vd: `kant1781phe`)."""
    first_author = str(authors[0]) if authors else "anon"
    if "," in first_author:
        surname = first_author.split(",", 1)[0].strip()
    else:
        parts = first_author.strip().split()
        surname = parts[-1] if parts else "anon"
    surname_slug = re.sub(r"[^a-z0-9]", "", sc.strip_accents(surname).lower()) or "anon"
    yr = str(int(year)) if year and int(year) > 0 else "nd"
    words = [w for w in re.findall(r"[a-z0-9]+", sc.strip_accents(title or "").lower()) if len(w) >= 3]
    kw = words[0][:12] if words else "work"
    return f"{surname_slug}{yr}{kw}"


def _normalize_citation(raw: Dict[str, Any]) -> Dict[str, Any]:
    authors = [sc.nfc(str(a)).strip() for a in (raw.get("authors") or []) if str(a).strip()]
    title = sc.nfc(str(raw.get("title") or "")).strip()
    year = int(raw.get("year") or 0)
    cite_key = str(raw.get("cite_key") or "").strip() or generate_citekey(authors, year, title)
    cit = {
        "cite_key": cite_key,
        "doi": str(raw.get("doi") or "").strip(),
        "isbn": str(raw.get("isbn") or "").strip(),
        "arxiv_id": str(raw.get("arxiv_id") or "").strip(),
        "title": title,
        "authors": authors,
        "year": year,
        "venue": sc.nfc(str(raw.get("venue") or "")).strip(),
        "publisher": sc.nfc(str(raw.get("publisher") or "")).strip(),
        "url": str(raw.get("url") or "").strip(),
        "source_api": str(raw.get("source_api") or "").strip(),
    }
    cit["bibtex_raw"] = str(raw.get("bibtex_raw") or "").strip() or format_bibtex(cit)
    return cit


def lookup_crossref(doi: str, *, timeout: int = 15) -> Dict[str, Any]:
    """Tra cứu siêu dữ liệu bài báo/sách miễn phí qua CrossRef REST API."""
    clean = doi.strip()
    data = json.loads(_http_get_bytes(f"https://api.crossref.org/works/{urllib.parse.quote(clean, safe='')}", timeout=timeout).decode("utf-8"))
    msg = data.get("message") or {}
    titles = msg.get("title") or []
    authors = []
    for a in msg.get("author") or []:
        given = str(a.get("given") or "").strip()
        family = str(a.get("family") or "").strip()
        full = f"{given} {family}".strip() if (given or family) else str(a.get("name") or "").strip()
        if full:
            authors.append(full)
    year = 0
    for key in ("published-print", "published-online", "issued", "created"):
        parts = ((msg.get(key) or {}).get("date-parts") or [[]])[0]
        if parts and str(parts[0]).isdigit():
            year = int(parts[0])
            break
    venue_list = msg.get("container-title") or []
    return _normalize_citation({"doi": clean, "title": titles[0] if titles else "", "authors": authors, "year": year, "venue": venue_list[0] if venue_list else "", "publisher": str(msg.get("publisher") or ""), "url": str(msg.get("URL") or f"https://doi.org/{clean}"), "source_api": "crossref"})


def lookup_openalex(doi_or_query: str, *, timeout: int = 15) -> Dict[str, Any]:
    """Tra cứu siêu dữ liệu học thuật mở qua OpenAlex API."""
    q = doi_or_query.strip()
    if q.startswith("10."):
        url = f"https://api.openalex.org/works/https://doi.org/{urllib.parse.quote(q, safe='')}"
        work = json.loads(_http_get_bytes(url, timeout=timeout).decode("utf-8"))
    else:
        url = f"https://api.openalex.org/works?search={urllib.parse.quote(q)}&per-page=1"
        res = json.loads(_http_get_bytes(url, timeout=timeout).decode("utf-8"))
        works = res.get("results") or []
        if not works:
            raise KeyError(f"Không tìm thấy tác phẩm trên OpenAlex: `{q}`")
        work = works[0]
    authors = [str((au.get("author") or {}).get("display_name") or "").strip() for au in (work.get("authorships") or [])]
    doi_val = str(work.get("doi") or "").replace("https://doi.org/", "").strip()
    venue = str(((work.get("primary_location") or {}).get("source") or {}).get("display_name") or "")
    return _normalize_citation({"doi": doi_val, "title": str(work.get("display_name") or work.get("title") or ""), "authors": authors, "year": int(work.get("publication_year") or 0), "venue": venue, "url": str(work.get("id") or ""), "source_api": "openalex"})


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
    dois: Sequence[str], *, allow_network: bool = False, mailto: str = "",
    fetcher: Optional[Callable[..., Any]] = None, timeout: int = 20,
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
            "ok": False, "opt_in_required": True, "network_blocked": True,
            "notice": "OpenAlex network fetch is disabled by default (Zero-Leak policy). Pass allow_network=True to opt in.",
            "requested_dois": len(clean_dois), "batches": 0, "works": [],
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
        payload = _invoke_openalex_fetcher(fetcher, url, headers) if fetcher is not None else json.loads(_http_get_bytes(url, headers=headers, timeout=timeout).decode("utf-8"))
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
    conn: sqlite3.Connection, dois: Sequence[str], *, allow_network: bool = False,
    mailto: str = "", fetcher: Optional[Callable[..., Any]] = None, timeout: int = 20,
) -> Dict[str, Any]:
    """Fetch OpenAlex works in 50-DOI batches and persist directed `cites` edges into `citation_edges`."""
    ensure_citation_edges_table(conn)
    res = fetch_openalex_batch(dois, allow_network=allow_network, mailto=mailto, fetcher=fetcher, timeout=timeout)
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
        meta = {"title": str(w.get("display_name") or w.get("title") or ""), "publication_year": int(w.get("publication_year") or 0), "cited_by_count": int(w.get("cited_by_count") or 0)}
        for raw_ref in (*list(w.get("referenced_work_dois") or []), *list(w.get("referenced_works") or [])):
            dst = _resolve_ref_target(str(raw_ref), oa_to_doi)
            if dst and dst != src_doi:
                edges.append({"src_doi": src_doi, "dst_doi": dst, "relation_type": "cites", "openalex_id": oa_id, "weight": 1.0, "metadata": meta})
    written = batch_upsert_citation_edges(conn, edges)
    return {"ok": True, "batches": res["batches"], "works_fetched": len(works), "edges_upserted": written, "stats": citation_graph_stats(conn)}


def lookup_openlibrary(isbn: str, *, timeout: int = 15) -> Dict[str, Any]:
    """Tra cứu siêu dữ liệu sách qua OpenLibrary API theo ISBN-10/13."""
    clean = re.sub(r"[^0-9Xx]", "", isbn).upper()
    url = f"https://openlibrary.org/api/books?bibkeys=ISBN:{clean}&format=json&jscmd=data"
    raw = json.loads(_http_get_bytes(url, timeout=timeout).decode("utf-8"))
    rec = raw.get(f"ISBN:{clean}")
    if not isinstance(rec, dict):
        raise KeyError(f"Không tìm thấy sách trên OpenLibrary cho ISBN `{clean}`.")
    authors = [str(a.get("name") or "").strip() for a in (rec.get("authors") or []) if a.get("name")]
    pub_date = str(rec.get("publish_date") or "")
    m_yr = re.search(r"\b(1[5-9]\d{2}|20\d{2})\b", pub_date)
    pubs = [str(p.get("name") or "").strip() for p in (rec.get("publishers") or []) if p.get("name")]
    return _normalize_citation({"isbn": clean, "title": str(rec.get("title") or ""), "authors": authors, "year": int(m_yr.group(1)) if m_yr else 0, "publisher": pubs[0] if pubs else "", "url": str(rec.get("url") or f"https://openlibrary.org/isbn/{clean}"), "source_api": "openlibrary"})


def lookup_arxiv(arxiv_id: str, *, timeout: int = 15) -> Dict[str, Any]:
    """Tra cứu bản thảo khoa học qua arXiv Atom XML API."""
    clean = re.sub(r"^arXiv:", "", arxiv_id.strip(), flags=re.I)
    xml_bytes = _http_get_bytes(
        f"https://export.arxiv.org/api/query?id_list={urllib.parse.quote(clean)}",
        accept="application/atom+xml",
        timeout=timeout,
    )
    root = ET.fromstring(xml_bytes)
    ns = {"a": "http://www.w3.org/2005/Atom"}
    entry = root.find("a:entry", ns)
    if entry is None:
        raise KeyError(f"Không tìm thấy bài báo arXiv `{clean}`.")
    title = re.sub(r"\s+", " ", (entry.findtext("a:title", default="", namespaces=ns) or "")).strip()
    authors = [(el.findtext("a:name", default="", namespaces=ns) or "").strip() for el in entry.findall("a:author", ns)]
    pub = entry.findtext("a:published", default="", namespaces=ns) or ""
    year = int(pub[:4]) if len(pub) >= 4 and pub[:4].isdigit() else 0
    return _normalize_citation({"arxiv_id": clean, "title": title, "authors": authors, "year": year, "venue": "arXiv preprint", "url": f"https://arxiv.org/abs/{clean}", "source_api": "arxiv"})


def _extract_cite_keys(text: str) -> List[str]:
    out: List[str] = []
    for m in _CITE_REF_RE.finditer(text or ""):
        raw = m.group(1) or m.group(2) or ""
        for part in raw.split(","):
            ck = part.strip().lower()
            if ck and ck not in out:
                out.append(ck)
    return out


def _collect_citation_index(db: StorageDB) -> Tuple[Dict[str, str], Dict[str, Dict[str, Any]]]:
    id_to_doc: Dict[str, str] = {}
    cit_by_doc: Dict[str, Dict[str, Any]] = {}
    with db._lock:
        rows = db._conn.execute(
            "SELECT doc_uid, cite_key, doi, isbn, arxiv_id, title FROM citations"
        ).fetchall()
    for r in rows:
        uid = str(r["doc_uid"])
        rec = dict(r)
        cit_by_doc[uid] = rec
        for field in ("doi", "arxiv_id", "isbn", "cite_key"):
            val = str(rec.get(field) or "").strip().lower()
            if val:
                id_to_doc.setdefault(val, uid)
    return id_to_doc, cit_by_doc


def _collect_doc_citation_edges(src_uid: str, text_blob: str, own_cit: Optional[Dict[str, Any]], id_to_doc: Dict[str, str], now: str) -> List[Tuple[Any, ...]]:
    weight = get_relation_weight("cites")
    own_ids = {str(own_cit.get(k) or "").strip().lower() for k in ("doi", "arxiv_id", "isbn", "cite_key") if own_cit and str(own_cit.get(k) or "").strip()}
    ids, c_keys = extract_identifiers(text_blob), _extract_cite_keys(text_blob)
    edges: List[Tuple[Any, ...]] = []
    seen: Set[Tuple[str, str]] = set()

    def _add(tk: str, tid: str, raw_ref: str, snippet: str) -> None:
        if not tid or (tk == "doc" and tid == src_uid) or (tk, tid) in seen:
            return
        seen.add((tk, tid))
        edges.append(("doc", src_uid, tk, tid, raw_ref, "", "", "cites", snippet[:320], weight, 0, now, now))

    for raw_ref in (*ids["doi"], *ids["arxiv_id"], *ids["isbn"]):
        norm = raw_ref.strip().lower()
        if norm in own_ids:
            continue
        target_uid = id_to_doc.get(norm)
        if target_uid and target_uid != src_uid:
            _add("doc", target_uid, raw_ref, f"Trích dẫn tài liệu {raw_ref}")
        else:
            _add("unresolved", norm, raw_ref, f"Trích dẫn ngoài kho {raw_ref}")

    for ck in c_keys:
        if ck not in own_ids:
            target_uid = id_to_doc.get(ck)
            if target_uid and target_uid != src_uid:
                _add("doc", target_uid, ck, f"Trích dẫn khóa {ck}")

    if own_cit and not any(e[2] == "doc" for e in edges):
        ref_key = str(own_cit.get("doi") or own_cit.get("arxiv_id") or own_cit.get("isbn") or own_cit.get("cite_key") or "").strip()
        if ref_key:
            label = str(own_cit.get("title") or ref_key)
            _add("citation", ref_key.lower(), label, f"Siêu dữ liệu trích dẫn: {label}")
    return edges


_INSERT_KLINK_SQL = (
    "INSERT INTO knowledge_links(source_kind, source_id, target_kind, target_id, target_raw, target_heading, "
    "alias_text, relation, context_snippet, weight, is_manual, created_at, updated_at) "
    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
)


def sync_citation_links(doc_uid_or_item_id: Optional[str] = None, *, db: Optional[StorageDB] = None) -> Dict[str, Any]:
    """Phát sinh và đồng bộ các cạnh `cites` vào `knowledge_links` từ bảng `citations` và trích dẫn trong `doc_chunks`."""
    own_db, eff_db = db is None, db or StorageDB()
    try:
        astore = AcademicStore(eff_db)
        target_uid = astore.resolve_doc_uid(str(doc_uid_or_item_id).strip()) if (doc_uid_or_item_id and str(doc_uid_or_item_id).strip()) else ""
        id_to_doc, cit_by_doc = _collect_citation_index(eff_db)
        with eff_db._lock:
            chunk_rows = eff_db._conn.execute("SELECT doc_uid, text_content FROM doc_chunks WHERE doc_uid != ''").fetchall()
        doc_texts: Dict[str, List[str]] = {}
        for cr in chunk_rows:
            doc_texts.setdefault(str(cr["doc_uid"]), []).append(str(cr["text_content"] or ""))
        candidate_uids = sorted(set(cit_by_doc.keys()) | set(doc_texts.keys()) | ({target_uid} if target_uid else set()))
        now, total_edges = now_utc_iso(), 0
        with eff_db._lock:
            for uid in candidate_uids:
                new_edges = _collect_doc_citation_edges(uid, "\n".join(doc_texts.get(uid, [])), cit_by_doc.get(uid), id_to_doc, now)
                eff_db._conn.execute("DELETE FROM knowledge_links WHERE source_kind = 'doc' AND source_id = ? AND relation = 'cites' AND is_manual = 0", (uid,))
                if new_edges:
                    eff_db._conn.executemany(_INSERT_KLINK_SQL, new_edges)
                    total_edges += len(new_edges)
            eff_db._conn.commit()
        return {"ok": True, "synced_docs": len(candidate_uids), "cites_edges": total_edges}
    finally:
        if own_db:
            eff_db.close()


def sync_collection_links(col_id: Optional[str] = None, *, db: Optional[StorageDB] = None) -> Dict[str, Any]:
    """Phát sinh các cạnh `part_of` trong `knowledge_links` từ `collection_items` (`doc:<uid>` -> `collection:<col_id>`)."""
    own_db, eff_db = db is None, db or StorageDB()
    try:
        now, weight, clean_cid = now_utc_iso(), get_relation_weight("part_of"), str(col_id or "").strip()
        with eff_db._lock:
            if clean_cid:
                eff_db._conn.execute("DELETE FROM knowledge_links WHERE target_kind = 'collection' AND target_id = ? AND relation = 'part_of' AND is_manual = 0", (clean_cid,))
                rows = eff_db._conn.execute("SELECT ci.col_id, ci.doc_uid, c.name FROM collection_items ci JOIN collections c ON c.col_id = ci.col_id WHERE ci.col_id = ?", (clean_cid,)).fetchall()
            else:
                eff_db._conn.execute("DELETE FROM knowledge_links WHERE target_kind = 'collection' AND relation = 'part_of' AND is_manual = 0")
                rows = eff_db._conn.execute("SELECT ci.col_id, ci.doc_uid, c.name FROM collection_items ci JOIN collections c ON c.col_id = ci.col_id").fetchall()
            edges = [("doc", str(r["doc_uid"]), "collection", str(r["col_id"]), str(r["name"] or r["col_id"]), "", "", "part_of", f"Thuộc bộ sưu tập {r['name']}", weight, 0, now, now) for r in rows if str(r["doc_uid"] or "").strip() and str(r["col_id"] or "").strip()]
            if edges:
                eff_db._conn.executemany(_INSERT_KLINK_SQL, edges)
            eff_db._conn.commit()
        return {"ok": True, "part_of_edges": len(edges), "col_id": clean_cid}
    finally:
        if own_db:
            eff_db.close()


def save_citation(doc_uid_or_item_id: str, citation: Dict[str, Any], *, db: Optional[StorageDB] = None) -> Dict[str, Any]:
    """Lưu trích dẫn cho tài liệu và tự động đồng bộ cạnh `cites` vào `knowledge_links`."""
    own_db, eff_db = db is None, db or StorageDB()
    try:
        saved = AcademicStore(eff_db).upsert_citation(doc_uid_or_item_id, _normalize_citation(citation))
        return {"ok": True, "citation": saved, "sync": sync_citation_links(saved["doc_uid"], db=eff_db)}
    finally:
        if own_db:
            eff_db.close()


def resolve_citation(*, doi: str = "", isbn: str = "", arxiv_id: str = "", text: str = "", save_for: str = "", db: Optional[StorageDB] = None) -> Dict[str, Any]:
    """Tự trích xuất DOI/ISBN/arXiv từ văn bản (nếu có) và tra cứu CrossRef -> OpenAlex -> OpenLibrary -> arXiv."""
    ids = extract_identifiers(text) if text else {"doi": [], "isbn": [], "arxiv_id": []}
    eff_doi = (doi or (ids["doi"][0] if ids["doi"] else "")).strip()
    eff_isbn = (isbn or (ids["isbn"][0] if ids["isbn"] else "")).strip()
    eff_arxiv = (arxiv_id or (ids["arxiv_id"][0] if ids["arxiv_id"] else "")).strip()
    errors: List[str] = []
    cit: Optional[Dict[str, Any]] = None

    if eff_doi:
        for fn in (lookup_crossref, lookup_openalex):
            try:
                cit = fn(eff_doi)
                break
            except Exception as exc:
                errors.append(str(exc))
    if cit is None and eff_isbn:
        try:
            cit = lookup_openlibrary(eff_isbn)
        except Exception as exc:
            errors.append(str(exc))
    if cit is None and eff_arxiv:
        try:
            cit = lookup_arxiv(eff_arxiv)
        except Exception as exc:
            errors.append(str(exc))

    if cit is not None:
        out: Dict[str, Any] = {"ok": True, "identifiers": ids, "citation": cit}
        if save_for:
            sv = save_citation(save_for, cit, db=db)
            out["saved"] = sv["citation"]
            out["sync"] = sv["sync"]
        return out

    return {
        "ok": False,
        "identifiers": ids,
        "error": "; ".join(errors) if errors else "Không tìm thấy DOI, ISBN hoặc arXiv ID hợp lệ để tra cứu.",
    }


# -- Định dạng xuất BibTeX, RIS, CSL-JSON, APA 7, IEEE, Chicago ------------
def format_bibtex(cit: Dict[str, Any]) -> str:
    etype = "book" if (cit.get("isbn") and not cit.get("venue")) else "article"
    key = cit.get("cite_key") or generate_citekey(cit.get("authors") or [], int(cit.get("year") or 0), str(cit.get("title") or ""))
    authors_str = " and ".join(cit.get("authors") or [])
    fields = [
        ("title", f"{{{cit.get('title', '')}}}"),
        ("author", f"{{{authors_str}}}") if authors_str else None,
        ("year", f"{{{cit['year']}}}") if cit.get("year") else None,
        ("journal" if etype == "article" else "booktitle", f"{{{cit['venue']}}}") if cit.get("venue") else None,
        ("publisher", f"{{{cit['publisher']}}}") if cit.get("publisher") else None,
        ("doi", f"{{{cit['doi']}}}") if cit.get("doi") else None,
        ("isbn", f"{{{cit['isbn']}}}") if cit.get("isbn") else None,
        ("eprint", f"{{{cit['arxiv_id']}}}") if cit.get("arxiv_id") else None,
        ("url", f"{{{cit['url']}}}") if cit.get("url") else None,
    ]
    body = ",\n".join(f"  {k} = {v}" for item in fields if item for k, v in [item])
    return f"@{etype}{{{key},\n{body}\n}}"


def format_ris(cit: Dict[str, Any]) -> str:
    ty = "BOOK" if (cit.get("isbn") and not cit.get("venue")) else "JOUR"
    lines = [f"TY  - {ty}", f"TI  - {cit.get('title', '')}"]
    lines.extend(f"AU  - {au}" for au in (cit.get("authors") or []))
    for code, key in (("PY", "year"), ("JO", "venue"), ("PB", "publisher"), ("DO", "doi"), ("SN", "isbn"), ("UR", "url")):
        if cit.get(key):
            lines.append(f"{code}  - {cit[key]}")
    lines.append("ER  - ")
    return "\n".join(lines)


def format_csl_json(cit: Dict[str, Any]) -> Dict[str, Any]:
    csl_authors = []
    for a in cit.get("authors") or []:
        if "," in a:
            fam, giv = [x.strip() for x in a.split(",", 1)]
        else:
            parts = a.split()
            fam = parts[-1] if parts else a
            giv = " ".join(parts[:-1])
        csl_authors.append({"family": fam, "given": giv})
    out: Dict[str, Any] = {
        "id": cit.get("cite_key") or cit.get("doc_uid") or "ref",
        "type": "book" if (cit.get("isbn") and not cit.get("venue")) else "article-journal",
        "title": cit.get("title", ""),
        "author": csl_authors,
    }
    if cit.get("year"):
        out["issued"] = {"date-parts": [[int(cit["year"])]]}
    for out_k, src_k in (("container-title", "venue"), ("publisher", "publisher"), ("DOI", "doi"), ("ISBN", "isbn"), ("URL", "url")):
        if cit.get(src_k):
            out[out_k] = cit[src_k]
    return out


def format_apa7(cit: Dict[str, Any]) -> str:
    authors = cit.get("authors") or ["Khuyết danh"]
    au_str = ", ".join(authors[:-1]) + f", & {authors[-1]}" if len(authors) > 1 else authors[0]
    yr = f"({cit['year']})" if cit.get("year") else "(n.d.)"
    venue = f" *{cit['venue']}*." if cit.get("venue") else (f" {cit['publisher']}." if cit.get("publisher") else "")
    doi = f" https://doi.org/{cit['doi']}" if cit.get("doi") else (f" {cit['url']}" if cit.get("url") else "")
    return f"{au_str} {yr}. {cit.get('title', '')}.{venue}{doi}".strip()


def format_ieee(cit: Dict[str, Any]) -> str:
    authors = ", ".join(cit.get("authors") or ["Khuyết danh"])
    venue = f", *{cit['venue']}*" if cit.get("venue") else ""
    yr = f", {cit['year']}" if cit.get("year") else ""
    doi = f", doi: {cit['doi']}" if cit.get("doi") else ""
    return f'{authors}, "{cit.get("title", "")}"{venue}{yr}{doi}.'


def format_chicago(cit: Dict[str, Any]) -> str:
    authors = ", ".join(cit.get("authors") or ["Khuyết danh"])
    venue = f" *{cit['venue']}*" if cit.get("venue") else (f" {cit['publisher']}" if cit.get("publisher") else "")
    yr = f" ({cit['year']})" if cit.get("year") else ""
    return f'{authors}. "{cit.get("title", "")}."{venue}{yr}.'


def export_citations(citations: Sequence[Dict[str, Any]], fmt: str = "bibtex") -> str:
    f = (fmt or "bibtex").strip().lower()
    if f in {"bib", "bibtex"}:
        return "\n\n".join(c.get("bibtex_raw") or format_bibtex(c) for c in citations)
    if f == "ris":
        return "\n\n".join(format_ris(c) for c in citations)
    if f in {"csl", "csl-json", "json"}:
        return json.dumps([format_csl_json(c) for c in citations], ensure_ascii=False, indent=2)
    if f in {"apa", "apa7"}:
        return "\n".join(format_apa7(c) for c in citations)
    if f == "ieee":
        return "\n".join(f"[{i}] {format_ieee(c)}" for i, c in enumerate(citations, start=1))
    if f == "chicago":
        return "\n".join(format_chicago(c) for c in citations)
    raise ValueError(f"Định dạng xuất trích dẫn không hỗ trợ: `{fmt}` (hợp lệ: bibtex, ris, csl, apa, ieee, chicago)")


def render_citation_filename(
    cit: Dict[str, Any],
    *,
    template: str = "{title} - {author}, {year}",
    ext: str = ".pdf",
    apply_active_rules: bool = True,
) -> Dict[str, Any]:
    """Liên kết biến `{author}`, `{year}`, `{title}`, `{venue}`, `{citekey}` vào quy tắc đặt tên KAS."""
    authors = cit.get("authors") or []
    first_author = authors[0] if authors else "Khuyết Danh"
    values = {
        "author": first_author,
        "year": str(cit.get("year") or ""),
        "title": str(cit.get("title") or "Tài Liệu"),
        "venue": str(cit.get("venue") or cit.get("publisher") or ""),
        "citekey": str(cit.get("cite_key") or ""),
    }
    raw_stem = re.sub(r"\s{2,}", " ", re.sub(r"[,\-\s]+$", "", template.format(**values)).strip())
    clean_ext = ext if ext.startswith(".") else (f".{ext}" if ext else "")
    candidate = f"{raw_stem}{clean_ext}"
    if apply_active_rules:
        rules, _ = get_active_naming_rules()
        prev = preview_naming(candidate, is_folder=False, rules=rules)
        return {"candidate": candidate, "suggested": prev["suggested"], "compliant": prev["compliant"], "preset": prev["preset"]}
    return {"candidate": candidate, "suggested": candidate, "compliant": True, "preset": ""}


def main(argv: Optional[List[str]] = None) -> int:
    import argparse

    ap = argparse.ArgumentParser(prog="kas trich-dan", description=f"{APP_SHORT} — Tra cứu DOI/ISBN/arXiv & xuất trích dẫn học thuật.")
    sub = ap.add_subparsers(dest="sub", required=True)

    p_lk = sub.add_parser("lookup", help="Tra cứu siêu dữ liệu qua CrossRef / OpenAlex / OpenLibrary / arXiv")
    p_lk.add_argument("--doi", default="")
    p_lk.add_argument("--isbn", default="")
    p_lk.add_argument("--arxiv", default="")
    p_lk.add_argument("--text", default="", help="Đoạn văn bản có chứa DOI/ISBN/arXiv")
    p_lk.add_argument("--save-for", default="", help="Lưu trích dẫn này gắn với doc_uid/item_id trong SQLite")

    p_ex = sub.add_parser("export", help="Xuất danh mục trích dẫn đã lưu trong kho")
    p_ex.add_argument("--format", choices=["bibtex", "ris", "csl", "apa", "ieee", "chicago"], default="bibtex")
    args = ap.parse_args(argv)

    if args.sub == "lookup":
        res = resolve_citation(doi=args.doi, isbn=args.isbn, arxiv_id=args.arxiv, text=args.text, save_for=args.save_for)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res.get("ok") else 1

    if args.sub == "export":
        with AcademicStore() as astore:
            cits = astore.list_citations()
        print(export_citations(cits, fmt=args.format))
        return 0
    return 0


__all__ = [
    "OPENALEX_BATCH_SIZE", "build_literature_review_matrix", "export_citations", "export_literature_matrix",
    "extract_identifiers", "fetch_openalex_batch", "format_apa7", "format_bibtex", "format_chicago",
    "format_csl_json", "format_ieee", "format_ris", "generate_citekey", "is_valid_isbn10", "is_valid_isbn13",
    "lookup_arxiv", "lookup_crossref", "lookup_openalex", "lookup_openlibrary", "main",
    "render_citation_filename", "resolve_citation", "save_citation", "sync_citation_graph_from_openalex",
    "sync_citation_links", "sync_collection_links",
]

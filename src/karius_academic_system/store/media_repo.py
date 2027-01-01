"""Schema v10 repository (`media_segments`, `document_tags` v10, `embedding_spaces`, `chunk_vectors_v2`)."""

from __future__ import annotations

import json
import sqlite3
import threading
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple, Union

from karius_academic_system.core.utils import nfc, now_utc_iso, strip_accents


def format_hms_timestamp(seconds: float) -> str:
    """Format seconds into canonical `[HH:MM:SS]` timestamp label."""
    total = max(0, int(round(float(seconds or 0.0))))
    hrs, rem = divmod(total, 3600)
    mins, secs = divmod(rem, 60)
    return f"[{hrs:02d}:{mins:02d}:{secs:02d}]"


def normalize_tag_value(tag: str) -> str:
    """Normalize tag string to NFC lowercase slash-separated hierarchy."""
    raw = nfc(str(tag or "")).replace("\\", "/").strip().lower()
    if not raw:
        return ""
    return "/".join(p.strip() for p in raw.split("/") if p.strip())[:128]


def _normalize_confidence_01(value: Any, default: float = 1.0) -> float:
    if value is None:
        return default
    try:
        raw = float(value)
    except (TypeError, ValueError):
        return default
    if raw > 1.0:
        raw = raw / 100.0
    return round(max(0.0, min(1.0, raw)), 4)


def _hydrate_segment_row(row: sqlite3.Row) -> Dict[str, Any]:
    d = dict(row)
    try:
        parsed = json.loads(str(d.get("anatomy_json") or "{}"))
        d["anatomy"] = parsed if isinstance(parsed, dict) else {}
    except Exception:
        d["anatomy"] = {}
    d["start_sec"] = float(d.get("start_sec") or 0.0)
    d["end_sec"] = float(d.get("end_sec") or 0.0)
    d["segment_idx"] = int(d.get("segment_idx") or 0)
    d["detected_language"] = str(d.get("detected_language") or "")
    d["genre_profile"] = str(d.get("genre_profile") or "lecture")
    d["speaker_role"] = str(d.get("speaker_role") or "")
    d["confidence"] = _normalize_confidence_01(d.get("confidence"), default=1.0)
    d["needs_review"] = int(d.get("needs_review") or 0)
    d["timestamp_label"] = format_hms_timestamp(d["start_sec"])
    return d


# -- 1. Media Segments ------------------------------------------------------
def upsert_media_segments(
    conn: sqlite3.Connection, lock: threading.RLock, file_id: str, segments: Sequence[Dict[str, Any]], *, replace: bool = True
) -> Dict[str, Any]:
    fid = str(file_id or "").strip()
    if not fid:
        raise ValueError("`file_id` không được để trống khi lưu `media_segments`.")
    now = now_utc_iso()
    rows_to_write: List[Tuple[str, int, float, float, str, str, str, str, str, str, str, str, float, int]] = []
    for default_idx, seg in enumerate(segments):
        seg_idx = int(seg.get("segment_idx", default_idx))
        start_sec = float(seg.get("start_sec", 0.0) or 0.0)
        end_sec = max(start_sec, float(seg.get("end_sec", start_sec) or start_sec))
        raw_anatomy = seg.get("anatomy_json") if seg.get("anatomy_json") is not None else seg.get("anatomy")
        anatomy_dict: Dict[str, Any] = {}
        if isinstance(raw_anatomy, str):
            anatomy_json = raw_anatomy.strip() or "{}"
            try:
                parsed_a = json.loads(anatomy_json)
                if isinstance(parsed_a, dict):
                    anatomy_dict = parsed_a
            except Exception:
                pass
        elif raw_anatomy is not None:
            anatomy_json = json.dumps(raw_anatomy, ensure_ascii=False)
            if isinstance(raw_anatomy, dict):
                anatomy_dict = raw_anatomy
        else:
            anatomy_json = "{}"
        det_lang = str(seg.get("detected_language") or anatomy_dict.get("detected_language") or anatomy_dict.get("language") or "").strip()
        genre_prof = str(seg.get("genre_profile") or anatomy_dict.get("genre_profile") or "lecture").strip() or "lecture"
        spk_role = nfc(str(seg.get("speaker_role") or anatomy_dict.get("speaker_role") or anatomy_dict.get("speaker") or "").strip())
        conf_raw = seg.get("confidence") if seg.get("confidence") is not None else anatomy_dict.get("confidence")
        confidence = _normalize_confidence_01(conf_raw, default=1.0)
        needs_rev = 1 if (seg.get("needs_review") or anatomy_dict.get("needs_review")) else 0
        rows_to_write.append((
            fid, seg_idx, start_sec, end_sec, nfc(str(seg.get("transcript") or "")),
            nfc(str(seg.get("visual_summary") or "")), anatomy_json,
            str(seg.get("keyframe_relpath") or ""), str(seg.get("created_at") or now),
            det_lang, genre_prof, spk_role, confidence, needs_rev,
        ))

    with lock:
        cur = conn.cursor()
        cur.execute("BEGIN")
        try:
            if replace:
                cur.execute("DELETE FROM media_segments WHERE file_id = ?", (fid,))
            for row in rows_to_write:
                cur.execute(
                    "INSERT INTO media_segments(file_id, segment_idx, start_sec, end_sec, transcript, visual_summary, "
                    "anatomy_json, keyframe_relpath, created_at, detected_language, genre_profile, speaker_role, "
                    "confidence, needs_review) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
                    "ON CONFLICT(file_id, segment_idx) DO UPDATE SET start_sec=excluded.start_sec, end_sec=excluded.end_sec, "
                    "transcript=excluded.transcript, visual_summary=excluded.visual_summary, anatomy_json=excluded.anatomy_json, "
                    "keyframe_relpath=excluded.keyframe_relpath, created_at=excluded.created_at, "
                    "detected_language=excluded.detected_language, genre_profile=excluded.genre_profile, "
                    "speaker_role=excluded.speaker_role, confidence=excluded.confidence, needs_review=excluded.needs_review",
                    row,
                )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
    return {"ok": True, "file_id": fid, "count": len(rows_to_write)}


def get_media_segments(
    conn: sqlite3.Connection,
    lock: threading.RLock,
    file_id: str,
    *,
    start_sec: Optional[float] = None,
    end_sec: Optional[float] = None,
    detected_language: Optional[str] = None,
    genre_profile: Optional[str] = None,
    needs_review: Optional[bool] = None,
    limit: int = 500,
) -> List[Dict[str, Any]]:
    fid = str(file_id or "").strip()
    if not fid:
        return []
    sql = (
        "SELECT id, file_id, segment_idx, start_sec, end_sec, transcript, visual_summary, "
        "anatomy_json, keyframe_relpath, created_at, detected_language, genre_profile, "
        "speaker_role, confidence, needs_review FROM media_segments WHERE file_id = ?"
    )
    params: List[Any] = [fid]
    if start_sec is not None:
        sql += " AND end_sec >= ?"
        params.append(float(start_sec))
    if end_sec is not None:
        sql += " AND start_sec <= ?"
        params.append(float(end_sec))
    if detected_language:
        sql += " AND detected_language = ?"
        params.append(str(detected_language).strip())
    if genre_profile:
        sql += " AND genre_profile = ?"
        params.append(str(genre_profile).strip())
    if needs_review is not None:
        sql += " AND needs_review = ?"
        params.append(1 if needs_review else 0)
    sql += " ORDER BY segment_idx ASC, start_sec ASC LIMIT ?"
    params.append(max(1, int(limit)))
    with lock:
        rows = conn.execute(sql, params).fetchall()
    return [_hydrate_segment_row(r) for r in rows]


def _score_media_segment_rows(
    rows: Sequence[sqlite3.Row],
    q_nfc: str,
    q_ascii: str,
    tokens_nfc: List[str],
    tokens_ascii: List[str],
    limit: int,
) -> List[Dict[str, Any]]:
    has_diacritics = q_nfc != q_ascii
    scored: List[Tuple[float, Dict[str, Any]]] = []
    for r in rows:
        item = _hydrate_segment_row(r)
        comb_nfc = nfc(f"{item['transcript']} {item['visual_summary']} {item['anatomy_json']}".strip()).lower()
        comb_ascii = strip_accents(comb_nfc).lower()
        ascii_words = set("".join(ch if ch.isalnum() else " " for ch in comb_ascii).split())
        nfc_words = set("".join(ch if ch.isalnum() else " " for ch in comb_nfc).split())
        ascii_hits = sum(1 for t in tokens_ascii if t in ascii_words)
        nfc_hits = sum(1 for t in tokens_nfc if t in nfc_words)
        if ascii_hits == 0 and nfc_hits == 0:
            continue
        score = ascii_hits / max(1, len(tokens_ascii))
        if has_diacritics:
            score += (nfc_hits / max(1, len(tokens_nfc))) * 1.4
        if q_nfc in comb_nfc:
            score += 1.25
        elif q_ascii in comb_ascii:
            score += 0.6
        item["score"] = round(score, 6)
        scored.append((score, item))
    scored.sort(key=lambda pair: (pair[0], -pair[1]["start_sec"]), reverse=True)
    return [item for _, item in scored[: max(1, int(limit))]]


def search_media_segments(
    conn: sqlite3.Connection,
    lock: threading.RLock,
    query: str,
    *,
    file_id: Optional[str] = None,
    file_ids: Optional[Sequence[str]] = None,
    detected_language: Optional[str] = None,
    genre_profile: Optional[str] = None,
    needs_review: Optional[bool] = None,
    limit: int = 30,
) -> List[Dict[str, Any]]:
    q_raw = nfc(str(query or "")).strip()
    if not q_raw:
        return []
    q_nfc = q_raw.lower()
    q_ascii = strip_accents(q_nfc).lower()
    tokens_ascii = [t for t in "".join(ch if ch.isalnum() else " " for ch in q_ascii).split() if len(t) >= 2]
    tokens_nfc = [t for t in "".join(ch if ch.isalnum() else " " for ch in q_nfc).split() if len(t) >= 2]
    if not tokens_ascii and not tokens_nfc:
        tokens_ascii, tokens_nfc = ([q_ascii] if q_ascii else []), ([q_nfc] if q_nfc else [])

    sql = (
        "SELECT m.id, m.file_id, m.segment_idx, m.start_sec, m.end_sec, m.transcript, m.visual_summary, "
        "m.anatomy_json, m.keyframe_relpath, m.created_at, m.detected_language, m.genre_profile, "
        "m.speaker_role, m.confidence, m.needs_review, COALESCE(i.name, m.file_id) AS name, "
        "COALESCE(i.parent_path, '') AS parent_path, COALESCE(i.mime_type, '') AS mime_type "
        "FROM media_segments m LEFT JOIN items i ON i.id = m.file_id WHERE 1=1"
    )
    params: List[Any] = []
    if file_id:
        sql += " AND m.file_id = ?"
        params.append(str(file_id).strip())
    if file_ids is not None:
        clean_fids = [str(f).strip() for f in file_ids if str(f).strip()]
        if not clean_fids:
            return []
        sql += f" AND m.file_id IN ({','.join('?' for _ in clean_fids)})"
        params.extend(clean_fids)
    if detected_language:
        sql += " AND m.detected_language = ?"
        params.append(str(detected_language).strip())
    if genre_profile:
        sql += " AND m.genre_profile = ?"
        params.append(str(genre_profile).strip())
    if needs_review is not None:
        sql += " AND m.needs_review = ?"
        params.append(1 if needs_review else 0)
    with lock:
        rows = conn.execute(sql, params).fetchall()
    return _score_media_segment_rows(rows, q_nfc, q_ascii, tokens_nfc, tokens_ascii, limit)


# -- 2. Document Tags v10 ---------------------------------------------------
def set_document_tags(
    conn: sqlite3.Connection, lock: threading.RLock, file_id: str, tags: Sequence[Union[str, Dict[str, Any]]],
    *, source: str = "auto", confidence: float = 1.0, replace: bool = False,
) -> List[Dict[str, Any]]:
    fid = str(file_id or "").strip()
    if not fid:
        raise ValueError("`file_id` không được để trống khi gắn thẻ.")
    default_source = str(source or "auto").strip().lower() or "auto"
    default_conf = max(0.0, min(1.0, float(confidence)))
    now = now_utc_iso()
    entries: List[Tuple[str, str, str, float, str]] = []
    for raw in tags:
        if isinstance(raw, dict):
            tname = normalize_tag_value(str(raw.get("tag") or raw.get("name") or ""))
            src = str(raw.get("source") or default_source).strip().lower() or default_source
            conf = max(0.0, min(1.0, float(raw.get("confidence", default_conf))))
            created = str(raw.get("created_at") or now)
        else:
            tname, src, conf, created = normalize_tag_value(str(raw)), default_source, default_conf, now
        if tname:
            entries.append((fid, tname, src, conf, created))

    with lock:
        cur = conn.cursor()
        cur.execute("BEGIN")
        try:
            if replace:
                if source:
                    cur.execute("DELETE FROM document_tags WHERE file_id = ? AND source = ? AND tag != ''", (fid, default_source))
                else:
                    cur.execute("DELETE FROM document_tags WHERE file_id = ? AND tag != ''", (fid,))
            for entry in entries:
                cur.execute(
                    "INSERT INTO document_tags(doc_uid, tag_id, file_id, tag, source, confidence, created_at) "
                    "VALUES ('', NULL, ?, ?, ?, ?, ?) "
                    "ON CONFLICT(file_id, tag, source) WHERE file_id != '' AND tag != '' "
                    "DO UPDATE SET confidence = excluded.confidence, created_at = excluded.created_at",
                    entry,
                )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
    return get_document_tags(conn, lock, fid)


def get_document_tags(
    conn: sqlite3.Connection, lock: threading.RLock, file_id: str, *, source: Optional[str] = None, include_legacy: bool = True
) -> List[Dict[str, Any]]:
    fid = str(file_id or "").strip()
    if not fid:
        return []
    out: Dict[Tuple[str, str], Dict[str, Any]] = {}
    with lock:
        sql_v10 = "SELECT file_id, tag, source, confidence, created_at FROM document_tags WHERE file_id = ? AND tag != ''"
        params_v10: List[Any] = [fid]
        if source:
            sql_v10 += " AND source = ?"
            params_v10.append(str(source).strip().lower())
        for r in conn.execute(sql_v10, params_v10).fetchall():
            if t := normalize_tag_value(str(r["tag"])):
                s = str(r["source"] or "auto")
                out[(t, s)] = {
                    "file_id": str(r["file_id"]), "tag": t, "source": s,
                    "confidence": float(r["confidence"] if r["confidence"] is not None else 1.0),
                    "created_at": str(r["created_at"] or ""),
                }
        if include_legacy:
            doc_row = conn.execute("SELECT doc_uid, item_id FROM documents WHERE item_id = ? OR doc_uid = ? LIMIT 1", (fid, fid)).fetchone()
            uid = str(doc_row["doc_uid"]) if doc_row else fid
            for lr in conn.execute(
                "SELECT t.name AS tag_name, dt.created_at FROM document_tags dt JOIN tags t ON t.tag_id = dt.tag_id WHERE dt.doc_uid = ?",
                (uid,),
            ).fetchall():
                t = normalize_tag_value(str(lr["tag_name"]))
                if source and str(source).strip().lower() != "legacy":
                    continue
                if t and (t, "legacy") not in out:
                    out[(t, "legacy")] = {
                        "file_id": str(doc_row["item_id"]) if doc_row else fid, "tag": t, "source": "legacy",
                        "confidence": 1.0, "created_at": str(lr["created_at"] or ""),
                    }
    return sorted(out.values(), key=lambda x: (x["tag"], x["source"]))


def _collect_all_file_tags_map(
    conn: sqlite3.Connection, lock: threading.RLock, *, source: Optional[str] = None, min_confidence: float = 0.0
) -> Dict[str, Set[str]]:
    file_tags: Dict[str, Set[str]] = {}
    src_filter = str(source).strip().lower() if source else None
    min_conf = float(min_confidence or 0.0)
    with lock:
        sql_v10 = "SELECT file_id, tag FROM document_tags WHERE file_id != '' AND tag != '' AND confidence >= ?"
        params: List[Any] = [min_conf]
        if src_filter:
            sql_v10 += " AND source = ?"
            params.append(src_filter)
        for r in conn.execute(sql_v10, params).fetchall():
            if t := normalize_tag_value(str(r["tag"])):
                file_tags.setdefault(str(r["file_id"]), set()).add(t)
        if (src_filter is None or src_filter == "legacy") and min_conf <= 1.0:
            for r in conn.execute(
                "SELECT COALESCE(d.item_id, dt.doc_uid) AS eff_fid, t.name AS tag_name "
                "FROM document_tags dt JOIN tags t ON t.tag_id = dt.tag_id LEFT JOIN documents d ON d.doc_uid = dt.doc_uid "
                "WHERE dt.doc_uid != ''"
            ).fetchall():
                eff_fid, t = str(r["eff_fid"] or "").strip(), normalize_tag_value(str(r["tag_name"]))
                if eff_fid and t:
                    file_tags.setdefault(eff_fid, set()).add(t)
    return file_tags


def _tag_matches(file_tag_set: Set[str], target_tag: str) -> bool:
    return target_tag in file_tag_set or any(ft.startswith(target_tag + "/") for ft in file_tag_set)


def find_files_by_tags(
    conn: sqlite3.Connection, lock: threading.RLock, tags: Optional[Sequence[str]] = None,
    *, exclude_tags: Optional[Sequence[str]] = None, match_all: bool = False, source: Optional[str] = None, min_confidence: float = 0.0,
) -> List[str]:
    inc = [normalize_tag_value(t) for t in (tags or []) if normalize_tag_value(t)]
    exc = [normalize_tag_value(t) for t in (exclude_tags or []) if normalize_tag_value(t)]
    file_tags = _collect_all_file_tags_map(conn, lock, source=source, min_confidence=min_confidence)
    matched: List[str] = []
    for fid, ftags in file_tags.items():
        if inc and not (all(_tag_matches(ftags, t) for t in inc) if match_all else any(_tag_matches(ftags, t) for t in inc)):
            continue
        if exc and any(_tag_matches(ftags, t) for t in exc):
            continue
        matched.append(fid)
    return sorted(matched)


def get_tags_for_files(
    conn: sqlite3.Connection, lock: threading.RLock, file_ids: Iterable[str]
) -> Dict[str, List[str]]:
    """Batched `WHERE file_id IN (...)` unified v4+v10 tag lookup (zero full-table scan)."""
    wanted = list(dict.fromkeys(str(fid).strip() for fid in file_ids if str(fid).strip()))
    if not wanted:
        return {}
    buckets: Dict[str, Set[str]] = {fid: set() for fid in wanted}
    with lock:
        for start in range(0, len(wanted), 450):
            batch = wanted[start : start + 450]
            ph = ",".join("?" for _ in batch)
            for r in conn.execute(f"SELECT file_id, tag FROM document_tags WHERE file_id IN ({ph}) AND tag != ''", batch).fetchall():
                if (t := normalize_tag_value(str(r["tag"]))) and str(r["file_id"]) in buckets:
                    buckets[str(r["file_id"])].add(t)
            for r in conn.execute(
                f"SELECT COALESCE(d.item_id, dt.doc_uid) AS eff_fid, dt.doc_uid, t.name AS tag_name "
                "FROM document_tags dt JOIN tags t ON t.tag_id = dt.tag_id LEFT JOIN documents d ON d.doc_uid = dt.doc_uid "
                f"WHERE dt.tag_id IS NOT NULL AND (d.item_id IN ({ph}) OR dt.doc_uid IN ({ph}))",
                [*batch, *batch],
            ).fetchall():
                t = normalize_tag_value(str(r["tag_name"]))
                if not t:
                    continue
                for k in (str(r["eff_fid"] or ""), str(r["doc_uid"] or "")):
                    if k in buckets:
                        buckets[k].add(t)
    return {fid: sorted(buckets[fid]) for fid in wanted}


# -- 3. Embedding Spaces & Multi-Space Vectors ------------------------------
def register_embedding_space(
    conn: sqlite3.Connection, lock: threading.RLock, space_id: str, *, provider: str, model: str, dim: int, active: bool = False
) -> Dict[str, Any]:
    sid = str(space_id or "").strip()
    if not sid:
        raise ValueError("`space_id` không được để trống.")
    dim_i = int(dim)
    if dim_i <= 0:
        raise ValueError(f"`dim` phải là số nguyên dương, nhận được {dim}.")
    now = now_utc_iso()
    with lock:
        cur = conn.cursor()
        cur.execute("BEGIN")
        try:
            if active:
                cur.execute("UPDATE embedding_spaces SET active = 0 WHERE space_id != ?", (sid,))
            cur.execute(
                "INSERT INTO embedding_spaces(space_id, provider, model, dim, active, created_at) VALUES (?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(space_id) DO UPDATE SET provider=excluded.provider, model=excluded.model, dim=excluded.dim, "
                "active=CASE WHEN ? = 1 THEN 1 ELSE embedding_spaces.active END",
                (sid, str(provider or "").strip(), str(model or "").strip(), dim_i, 1 if active else 0, now, 1 if active else 0),
            )
            conn.commit()
            row = cur.execute("SELECT space_id, provider, model, dim, active, created_at FROM embedding_spaces WHERE space_id = ?", (sid,)).fetchone()
        except Exception:
            conn.rollback()
            raise
    out = dict(row)
    out["active"], out["dim"] = bool(out["active"]), int(out["dim"])
    return out


def list_embedding_spaces(conn: sqlite3.Connection, lock: threading.RLock) -> List[Dict[str, Any]]:
    with lock:
        rows = conn.execute(
            "SELECT s.space_id, s.provider, s.model, s.dim, s.active, s.created_at, COUNT(v.chunk_id) AS vector_count "
            "FROM embedding_spaces s LEFT JOIN chunk_vectors_v2 v ON v.space_id = s.space_id "
            "GROUP BY s.space_id ORDER BY s.active DESC, s.created_at ASC, s.space_id ASC"
        ).fetchall()
    return [
        {**dict(r), "active": bool(r["active"]), "dim": int(r["dim"]), "vector_count": int(r["vector_count"] or 0)}
        for r in rows
    ]


def get_active_embedding_space(conn: sqlite3.Connection, lock: threading.RLock) -> Optional[Dict[str, Any]]:
    with lock:
        row = conn.execute(
            "SELECT s.space_id, s.provider, s.model, s.dim, s.active, s.created_at, "
            "(SELECT COUNT(*) FROM chunk_vectors_v2 v WHERE v.space_id = s.space_id) AS vector_count "
            "FROM embedding_spaces s WHERE s.active = 1 ORDER BY s.created_at DESC LIMIT 1"
        ).fetchone()
    if not row:
        return None
    return {**dict(row), "active": True, "dim": int(row["dim"]), "vector_count": int(row["vector_count"] or 0)}


def upsert_chunk_vector_for_space(
    conn: sqlite3.Connection, lock: threading.RLock, chunk_id: int, space_id: str, vector: bytes, *, dim: Optional[int] = None, chunk_sha256: str = ""
) -> bool:
    sid = str(space_id or "").strip()
    if not sid or not vector:
        return False
    raw = bytes(vector)
    eff_dim = int(dim) if dim is not None and int(dim) > 0 else (len(raw) // 4)
    if eff_dim <= 0:
        return False
    with lock:
        conn.execute(
            "INSERT INTO chunk_vectors_v2(chunk_id, space_id, dim, vector, chunk_sha256, updated_at) VALUES (?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(chunk_id, space_id) DO UPDATE SET dim=excluded.dim, vector=excluded.vector, "
            "chunk_sha256=excluded.chunk_sha256, updated_at=excluded.updated_at",
            (int(chunk_id), sid, eff_dim, sqlite3.Binary(raw), str(chunk_sha256 or ""), now_utc_iso()),
        )
        conn.commit()
    return True


def upsert_chunk_vectors_for_space(
    conn: sqlite3.Connection, lock: threading.RLock, space_id: str, updates: Sequence[Tuple[int, bytes, str]], *, dim: Optional[int] = None
) -> int:
    sid = str(space_id or "").strip()
    if not sid or not updates:
        return 0
    now = now_utc_iso()
    rows = []
    for cid, blob, sha in updates:
        raw = bytes(blob)
        eff_dim = int(dim) if dim is not None and int(dim) > 0 else (len(raw) // 4)
        if eff_dim > 0:
            rows.append((int(cid), sid, eff_dim, sqlite3.Binary(raw), str(sha or ""), now))
    if not rows:
        return 0
    with lock:
        conn.executemany(
            "INSERT INTO chunk_vectors_v2(chunk_id, space_id, dim, vector, chunk_sha256, updated_at) VALUES (?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(chunk_id, space_id) DO UPDATE SET dim=excluded.dim, vector=excluded.vector, "
            "chunk_sha256=excluded.chunk_sha256, updated_at=excluded.updated_at",
            rows,
        )
        conn.commit()
    return len(rows)


def get_chunk_vectors_for_space(
    conn: sqlite3.Connection, lock: threading.RLock, space_id: str, *, branch: Optional[str] = None, item_ids: Optional[Sequence[str]] = None
) -> List[Dict[str, Any]]:
    sid = str(space_id or "").strip()
    if not sid:
        return []
    params: List[Any] = [sid]
    if branch:
        sql = (
            "SELECT v.chunk_id, v.space_id, v.dim, v.vector, v.chunk_sha256, v.updated_at "
            "FROM chunk_vectors_v2 v JOIN doc_chunks c ON c.chunk_id = v.chunk_id JOIN items i ON i.id = c.item_id "
            "WHERE v.space_id = ? AND (i.parent_path = ? OR i.parent_path LIKE ?)"
        )
        params.extend([branch, branch.rstrip("/") + "/%"])
    elif item_ids is not None:
        sql = "SELECT v.chunk_id, v.space_id, v.dim, v.vector, v.chunk_sha256, v.updated_at FROM chunk_vectors_v2 v JOIN doc_chunks c ON c.chunk_id = v.chunk_id WHERE v.space_id = ?"
    else:
        sql = "SELECT v.chunk_id, v.space_id, v.dim, v.vector, v.chunk_sha256, v.updated_at FROM chunk_vectors_v2 v WHERE v.space_id = ?"
    if item_ids is not None:
        clean_ids = [str(x).strip() for x in item_ids if str(x).strip()]
        if not clean_ids:
            return []
        ph = ",".join("?" for _ in clean_ids)
        sql += f" AND (c.item_id IN ({ph}) OR c.doc_uid IN ({ph}))"
        params.extend(clean_ids)
        params.extend(clean_ids)
    sql += " ORDER BY v.chunk_id ASC"
    with lock:
        rows = conn.execute(sql, params).fetchall()
    return [dict(r) for r in rows]


__all__ = [
    "find_files_by_tags", "format_hms_timestamp", "get_active_embedding_space",
    "get_chunk_vectors_for_space", "get_document_tags", "get_media_segments",
    "get_tags_for_files", "list_embedding_spaces", "normalize_tag_value",
    "register_embedding_space", "search_media_segments", "set_document_tags",
    "upsert_chunk_vector_for_space", "upsert_chunk_vectors_for_space", "upsert_media_segments",
]

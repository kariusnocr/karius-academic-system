"""Động cơ Đồng bộ Hội tụ Nhật ký Thao tác HLC/CRDT (`sync/hlc_crdt.py`) cho SQLite WAL Schema v9 (ADR-03).

Kiến trúc thuần thư viện chuẩn Python (0 phụ thuộc C-extension, tương thích 100% Windows 11 SAC-Safe & Android Chaquopy):
- **Đồng hồ Lôgic Lai (Hybrid Logical Clock — HLC)** `(hlc_wall_ms, hlc_logical, device_id)` theo Kulkarni et al. (2014):
  bảo toàn thứ tự nhân quả toàn phần ngay cả khi đồng hồ vật lý giữa Windows và Android lệch hàng trăm giây.
- **Hợp nhất Đại số CRDT bảo đảm Tính hội tụ mạnh cuối cùng (SEC)** theo Shapiro et al. (2011):
  + `gset_append`: nhật ký bất biến chỉ thêm (`flashcard_reviews`, `file_revisions`) kèm tái tính toán FSRS tiền định.
  + `lww_register`: thanh ghi thắng sau cùng theo HLC kèm **Bia mộ (`is_deleted = 1`)** ngăn hồi sinh bản ghi đã xóa
    (`annotations`, `notes` đủ 16 cột + `notes_fts`, `collections`, `collection_items`, `knowledge_links`, `canvas_boards`, `flashcards`).
- **Đồng bộ Delta gia tăng theo mốc ngang hàng (`sync_peer_watermarks`)** & nén nhật ký an toàn (`compact_oplog`).
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import time
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence, Tuple

from karius_academic_system.core.utils import now_utc_iso, strip_accents
from karius_academic_system.store.sqlite_store import StorageDB

SUPPORTED_ENTITY_TYPES = frozenset(
    {
        "annotation",
        "note",
        "collection",
        "collection_item",
        "knowledge_link",
        "canvas_board",
        "flashcard",
        "flashcard_review",
        "file_revision",
    }
)


@dataclass(frozen=True, order=True)
class HLCTimestamp:
    """Nhãn thời gian Đồng hồ Lôgic Lai có thứ tự toàn phần `(wall_ms, logical, device_id)`."""

    wall_ms: int
    logical: int
    device_id: str

    def as_tuple(self) -> Tuple[int, int, str]:
        return (self.wall_ms, self.logical, self.device_id)


class HybridLogicalClock:
    """Bộ phát sinh Đồng hồ Lôgic Lai (Kulkarni et al., 2014) chống sai lệch đồng hồ vật lý giữa PC & Android."""

    def __init__(self, device_id: str, *, wall_ms: int = 0, logical: int = 0) -> None:
        dev = str(device_id or "").strip()
        if not dev:
            raise ValueError("`device_id` không được để trống cho HybridLogicalClock.")
        self.device_id = dev
        self.wall_ms = int(wall_ms)
        self.logical = int(logical)

    @staticmethod
    def _now_ms(override_ms: Optional[int] = None) -> int:
        return int(override_ms) if override_ms is not None else int(time.time() * 1000)

    def tick(self, *, now_ms: Optional[int] = None) -> HLCTimestamp:
        """Tạo mốc HLC mới cho một sự kiện cục bộ (luôn tăng nghiêm ngặt)."""
        pt = self._now_ms(now_ms)
        l_old = self.wall_ms
        l_new = max(l_old, pt)
        c_new = (self.logical + 1) if l_new == l_old else 0
        self.wall_ms = l_new
        self.logical = c_new
        return HLCTimestamp(l_new, c_new, self.device_id)

    def receive(self, remote_wall_ms: int, remote_logical: int, *, now_ms: Optional[int] = None) -> HLCTimestamp:
        """Cập nhật HLC cục bộ khi tiếp nhận sự kiện từ thiết bị ngang hàng (bảo toàn quan hệ nhân quả `e1 → e2`)."""
        pt = self._now_ms(now_ms)
        l_old = self.wall_ms
        m_l = int(remote_wall_ms)
        m_c = int(remote_logical)
        l_new = max(l_old, m_l, pt)
        if l_new == l_old == m_l:
            c_new = max(self.logical, m_c) + 1
        elif l_new == l_old:
            c_new = self.logical + 1
        elif l_new == m_l:
            c_new = m_c + 1
        else:
            c_new = 0
        self.wall_ms = l_new
        self.logical = c_new
        return HLCTimestamp(l_new, c_new, self.device_id)


def _deterministic_op_id(
    hlc_wall_ms: int,
    hlc_logical: int,
    device_id: str,
    entity_type: str,
    entity_id: str,
    is_deleted: int,
    payload_json: str,
) -> str:
    raw = f"{hlc_wall_ms}|{hlc_logical}|{device_id}|{entity_type}|{entity_id}|{is_deleted}|{payload_json}"
    return "op_" + hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


def _sync_note_fts_row(conn: Any, note_id: str, title: str, aliases_json: str, tags_json: str, body_md: str) -> None:
    try:
        al = json.loads(aliases_json or "[]")
        al_txt = " ".join(str(x) for x in al if x) if isinstance(al, list) else ""
    except Exception:
        al_txt = ""
    try:
        tg = json.loads(tags_json or "[]")
        tg_txt = " ".join(str(x) for x in tg if x) if isinstance(tg, list) else ""
    except Exception:
        tg_txt = ""
    conn.execute("DELETE FROM notes_fts WHERE note_id = ?", (note_id,))
    conn.execute(
        "INSERT INTO notes_fts(note_id, title, title_ascii, aliases, tags, body_ascii) VALUES (?, ?, ?, ?, ?, ?)",
        (note_id, title, strip_accents(title).lower(), al_txt, tg_txt, strip_accents(body_md).lower()),
    )


class SyncOplogEngine:
    """Bộ điều phối nhật ký thao tác bất biến `sync_oplog` (SQLite WAL Schema v9) bảo đảm hội tụ SEC 100%."""

    def __init__(self, db: StorageDB, device_id: str) -> None:
        self.db = db
        self.device_id = str(device_id or "").strip() or "kas-device"
        self.clock = self._load_clock()

    def _load_clock(self) -> HybridLogicalClock:
        with self.db._lock:
            row = self.db._conn.execute(
                "SELECT hlc_wall_ms, hlc_logical FROM sync_oplog "
                "ORDER BY hlc_wall_ms DESC, hlc_logical DESC LIMIT 1"
            ).fetchone()
        if row is not None:
            return HybridLogicalClock(self.device_id, wall_ms=int(row["hlc_wall_ms"]), logical=int(row["hlc_logical"]))
        return HybridLogicalClock(self.device_id)

    def append_op(
        self,
        entity_type: str,
        entity_id: str,
        payload: Optional[Dict[str, Any]] = None,
        *,
        merge_strategy: str = "lww_register",
        is_deleted: bool = False,
        now_ms: Optional[int] = None,
        apply_materialized: bool = True,
    ) -> Dict[str, Any]:
        """Ghi một thao tác cục bộ gắn nhãn HLC vào `sync_oplog` và tùy chọn hiện thực hóa ngay lên bảng đích."""
        etype = str(entity_type or "").strip().lower()
        eid = str(entity_id or "").strip()
        if etype not in SUPPORTED_ENTITY_TYPES:
            raise ValueError(f"Loại thực thể không hỗ trợ: `{etype}`")
        if not eid:
            raise ValueError("`entity_id` không được để trống.")

        strat = "gset_append" if (merge_strategy == "gset_append" or etype in {"flashcard_review", "file_revision"}) else "lww_register"
        ts = self.clock.tick(now_ms=now_ms)
        del_flag = 1 if is_deleted else 0
        payload_json = json.dumps(payload or {}, ensure_ascii=False, sort_keys=True)
        op_id = _deterministic_op_id(ts.wall_ms, ts.logical, ts.device_id, etype, eid, del_flag, payload_json)
        created = now_utc_iso()

        op_row: Dict[str, Any] = {
            "op_id": op_id,
            "hlc_wall_ms": ts.wall_ms,
            "hlc_logical": ts.logical,
            "device_id": ts.device_id,
            "entity_type": etype,
            "entity_id": eid,
            "merge_strategy": strat,
            "is_deleted": del_flag,
            "payload_json": payload_json,
            "schema_rev": 9,
            "created_at": created,
        }
        with self.db._lock:
            self.db._conn.execute(
                "INSERT OR IGNORE INTO sync_oplog("
                "op_id, hlc_wall_ms, hlc_logical, device_id, entity_type, entity_id, "
                "merge_strategy, is_deleted, payload_json, schema_rev, created_at"
                ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    op_id,
                    ts.wall_ms,
                    ts.logical,
                    ts.device_id,
                    etype,
                    eid,
                    strat,
                    del_flag,
                    payload_json,
                    9,
                    created,
                ),
            )
            if apply_materialized:
                self._materialize_entity(etype, eid)
            self.db._conn.commit()
        return op_row

    def export_delta_since(self, peer_id: str = "", *, limit: int = 5000) -> Dict[str, Any]:
        """Xuất đúng lô delta thao tác mới hơn mốc `sync_peer_watermarks` của thiết bị ngang hàng."""
        pid = str(peer_id or "").strip()
        last_w, last_l, last_d = 0, 0, ""
        with self.db._lock:
            if pid:
                wm = self.db._conn.execute(
                    "SELECT last_hlc_wall_ms, last_hlc_logical, last_device_id FROM sync_peer_watermarks WHERE peer_id = ?",
                    (pid,),
                ).fetchone()
                if wm is not None:
                    last_w = int(wm["last_hlc_wall_ms"] or 0)
                    last_l = int(wm["last_hlc_logical"] or 0)
                    last_d = str(wm["last_device_id"] or "")

            rows = self.db._conn.execute(
                "SELECT op_id, hlc_wall_ms, hlc_logical, device_id, entity_type, entity_id, "
                "merge_strategy, is_deleted, payload_json, schema_rev, created_at "
                "FROM sync_oplog "
                "WHERE (hlc_wall_ms > ?) "
                "   OR (hlc_wall_ms = ? AND hlc_logical > ?) "
                "   OR (hlc_wall_ms = ? AND hlc_logical = ? AND device_id > ?) "
                "ORDER BY hlc_wall_ms ASC, hlc_logical ASC, device_id ASC LIMIT ?",
                (last_w, last_w, last_l, last_w, last_l, last_d, max(1, int(limit))),
            ).fetchall()

        ops = [dict(r) for r in rows]
        return {
            "ok": True,
            "schema_version": 9,
            "source_device_id": self.device_id,
            "peer_id": pid,
            "count": len(ops),
            "ops": ops,
        }

    def apply_remote_ops(
        self,
        ops: Sequence[Dict[str, Any]],
        *,
        peer_id: str = "",
        now_ms: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Áp dụng giao hoán – kết hợp – lũy đẳng lô thao tác từ thiết bị khác và hiện thực hóa trạng thái thắng cuộc."""
        inserted = 0
        duplicates = 0
        touched_entities: List[Tuple[str, str]] = []
        seen_entities: set[Tuple[str, str]] = set()
        max_hlc: Tuple[int, int, str] = (0, 0, "")

        with self.db._lock:
            for raw in ops:
                etype = str(raw.get("entity_type") or "").strip().lower()
                eid = str(raw.get("entity_id") or "").strip()
                if etype not in SUPPORTED_ENTITY_TYPES or not eid:
                    continue
                wall_ms = int(raw.get("hlc_wall_ms") or 0)
                logical = int(raw.get("hlc_logical") or 0)
                dev_id = str(raw.get("device_id") or "")
                del_flag = 1 if int(raw.get("is_deleted") or 0) else 0
                strat = str(raw.get("merge_strategy") or ("gset_append" if etype in {"flashcard_review", "file_revision"} else "lww_register"))
                pjson = str(raw.get("payload_json") or "{}")
                op_id = str(raw.get("op_id") or "").strip() or _deterministic_op_id(
                    wall_ms, logical, dev_id, etype, eid, del_flag, pjson
                )
                created = str(raw.get("created_at") or now_utc_iso())

                self.clock.receive(wall_ms, logical, now_ms=now_ms)
                cur = self.db._conn.execute(
                    "INSERT OR IGNORE INTO sync_oplog("
                    "op_id, hlc_wall_ms, hlc_logical, device_id, entity_type, entity_id, "
                    "merge_strategy, is_deleted, payload_json, schema_rev, created_at"
                    ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (op_id, wall_ms, logical, dev_id, etype, eid, strat, del_flag, pjson, int(raw.get("schema_rev") or 9), created),
                )
                if cur.rowcount > 0:
                    inserted += 1
                else:
                    duplicates += 1

                if (wall_ms, logical, dev_id) > max_hlc:
                    max_hlc = (wall_ms, logical, dev_id)
                key = (etype, eid)
                if key not in seen_entities:
                    seen_entities.add(key)
                    touched_entities.append(key)

            # Hiện thực hóa theo thứ tự phụ thuộc khóa ngoại (collections/flashcards trước collection_items/reviews)
            order_rank = {
                "collection": 0,
                "flashcard": 0,
                "note": 1,
                "annotation": 1,
                "canvas_board": 1,
                "knowledge_link": 2,
                "collection_item": 2,
                "flashcard_review": 3,
                "file_revision": 3,
            }
            touched_entities.sort(key=lambda pair: (order_rank.get(pair[0], 5), pair[1]))
            replayed_cards: set[str] = set()
            for etype, eid in touched_entities:
                card_to_replay = self._materialize_entity(etype, eid)
                if card_to_replay:
                    replayed_cards.add(card_to_replay)

            for card_id in sorted(replayed_cards):
                self._replay_flashcard_fsrs_state(card_id)

            pid = str(peer_id or "").strip()
            if pid and max_hlc > (0, 0, ""):
                old_wm = self.db._conn.execute(
                    "SELECT last_hlc_wall_ms, last_hlc_logical, last_device_id FROM sync_peer_watermarks WHERE peer_id = ?",
                    (pid,),
                ).fetchone()
                old_tuple = (
                    (int(old_wm["last_hlc_wall_ms"]), int(old_wm["last_hlc_logical"]), str(old_wm["last_device_id"]))
                    if old_wm is not None
                    else (0, 0, "")
                )
                best = max(old_tuple, max_hlc)
                self.db._conn.execute(
                    "INSERT INTO sync_peer_watermarks(peer_id, last_hlc_wall_ms, last_hlc_logical, last_device_id, updated_at) "
                    "VALUES (?, ?, ?, ?, ?) "
                    "ON CONFLICT(peer_id) DO UPDATE SET last_hlc_wall_ms=excluded.last_hlc_wall_ms, "
                    "last_hlc_logical=excluded.last_hlc_logical, last_device_id=excluded.last_device_id, updated_at=excluded.updated_at",
                    (pid, best[0], best[1], best[2], now_utc_iso()),
                )

            self.db._conn.commit()

        return {
            "ok": True,
            "inserted_ops": inserted,
            "duplicate_ops": duplicates,
            "materialized_entities": len(touched_entities),
            "fsrs_replayed_cards": len(replayed_cards),
            "clock": {"wall_ms": self.clock.wall_ms, "logical": self.clock.logical, "device_id": self.device_id},
        }

    def _mat_flashcard_review(self, conn: Any, eid: str) -> Optional[str]:
        rows = conn.execute(
            "SELECT payload_json, created_at FROM sync_oplog "
            "WHERE entity_type = 'flashcard_review' AND entity_id = ? AND is_deleted = 0 "
            "ORDER BY hlc_wall_ms ASC, hlc_logical ASC, device_id ASC",
            (eid,),
        ).fetchall()
        affected_card: Optional[str] = None
        for r in rows:
            p = json.loads(r["payload_json"] or "{}")
            cid = str(p.get("card_id") or "").strip()
            rating = int(p.get("rating") or 0)
            rev_at = str(p.get("reviewed_at") or r["created_at"] or "")
            if not (cid and rating > 0 and rev_at):
                continue
            if conn.execute("SELECT 1 FROM flashcards WHERE card_id = ?", (cid,)).fetchone() is None:
                continue
            dup = conn.execute(
                "SELECT 1 FROM flashcard_reviews WHERE card_id = ? AND rating = ? AND reviewed_at = ?",
                (cid, rating, rev_at),
            ).fetchone()
            if dup is None:
                conn.execute(
                    "INSERT INTO flashcard_reviews(card_id, rating, prev_state, next_state, scheduled_days, reviewed_at) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    (
                        cid,
                        rating,
                        str(p.get("prev_state") or ""),
                        str(p.get("next_state") or ""),
                        float(p.get("scheduled_days") or 0.0),
                        rev_at,
                    ),
                )
            affected_card = cid
        return affected_card

    @staticmethod
    def _mat_annotation(conn: Any, eid: str, is_del: bool, p: Dict[str, Any], ts_iso: str) -> None:
        if is_del:
            conn.execute("DELETE FROM annotations WHERE ann_id = ?", (eid,))
            return
        conn.execute(
            "INSERT INTO annotations(ann_id, doc_uid, item_id, locator, quote_text, note_md, color, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(ann_id) DO UPDATE SET doc_uid=excluded.doc_uid, item_id=excluded.item_id, "
            "locator=excluded.locator, quote_text=excluded.quote_text, note_md=excluded.note_md, "
            "color=excluded.color, updated_at=excluded.updated_at",
            (
                eid,
                str(p.get("doc_uid") or ""),
                str(p.get("item_id") or ""),
                str(p.get("locator") or ""),
                str(p.get("quote_text") or ""),
                str(p.get("note_md") or ""),
                str(p.get("color") or "yellow"),
                str(p.get("created_at") or ts_iso),
                ts_iso,
            ),
        )

    @staticmethod
    def _mat_note(conn: Any, eid: str, is_del: bool, p: Dict[str, Any], ts_iso: str) -> None:
        if is_del:
            conn.execute("DELETE FROM notes WHERE note_id = ?", (eid,))
            conn.execute("DELETE FROM notes_fts WHERE note_id = ?", (eid,))
            return
        title = str(p.get("title") or "")
        body_md = str(p.get("body_md") or "")
        aliases_json = str(p.get("aliases_json") or "[]")
        tags_json = str(p.get("tags_json") or "[]")
        raw_wc = p.get("word_count")
        word_count = int(raw_wc) if raw_wc is not None else len(body_md.split())
        conn.execute(
            "INSERT INTO notes("
            "note_id, doc_uid, title, body_md, links_json, obsidian_rel_path, created_at, updated_at, "
            "note_type, aliases_json, tags_json, properties_json, folder_path, word_count, is_pinned, daily_date"
            ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(note_id) DO UPDATE SET doc_uid=excluded.doc_uid, title=excluded.title, body_md=excluded.body_md, "
            "links_json=excluded.links_json, obsidian_rel_path=excluded.obsidian_rel_path, updated_at=excluded.updated_at, "
            "note_type=excluded.note_type, aliases_json=excluded.aliases_json, tags_json=excluded.tags_json, "
            "properties_json=excluded.properties_json, folder_path=excluded.folder_path, word_count=excluded.word_count, "
            "is_pinned=excluded.is_pinned, daily_date=excluded.daily_date",
            (
                eid,
                str(p.get("doc_uid") or ""),
                title,
                body_md,
                str(p.get("links_json") or "[]"),
                str(p.get("obsidian_rel_path") or ""),
                str(p.get("created_at") or ts_iso),
                ts_iso,
                str(p.get("note_type") or "permanent"),
                aliases_json,
                tags_json,
                str(p.get("properties_json") or "{}"),
                str(p.get("folder_path") or ""),
                word_count,
                int(p.get("is_pinned") or 0),
                str(p.get("daily_date") or ""),
            ),
        )
        _sync_note_fts_row(conn, eid, title, aliases_json, tags_json, body_md)

    @staticmethod
    def _mat_collection(conn: Any, eid: str, is_del: bool, p: Dict[str, Any], ts_iso: str) -> None:
        if is_del:
            conn.execute("DELETE FROM collections WHERE col_id = ?", (eid,))
            return
        conn.execute(
            "INSERT INTO collections(col_id, name, description, filter_json, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(col_id) DO UPDATE SET name=excluded.name, description=excluded.description, "
            "filter_json=excluded.filter_json, updated_at=excluded.updated_at",
            (
                eid,
                str(p.get("name") or ""),
                str(p.get("description") or ""),
                str(p.get("filter_json") or "{}"),
                str(p.get("created_at") or ts_iso),
                ts_iso,
            ),
        )

    @staticmethod
    def _mat_collection_item(conn: Any, eid: str, is_del: bool, p: Dict[str, Any], ts_iso: str) -> None:
        col_id = str(p.get("col_id") or (eid.split(":", 1)[0] if ":" in eid else ""))
        doc_uid = str(p.get("doc_uid") or (eid.split(":", 1)[1] if ":" in eid else ""))
        if not (col_id and doc_uid):
            return
        if is_del:
            conn.execute("DELETE FROM collection_items WHERE col_id = ? AND doc_uid = ?", (col_id, doc_uid))
            return
        if conn.execute("SELECT 1 FROM collections WHERE col_id = ?", (col_id,)).fetchone() is not None:
            conn.execute(
                "INSERT OR IGNORE INTO collection_items(col_id, doc_uid, added_at) VALUES (?, ?, ?)",
                (col_id, doc_uid, str(p.get("added_at") or ts_iso)),
            )

    @staticmethod
    def _mat_knowledge_link(conn: Any, _eid: str, is_del: bool, p: Dict[str, Any], ts_iso: str) -> None:
        sk = str(p.get("source_kind") or "")
        sid = str(p.get("source_id") or "")
        tk = str(p.get("target_kind") or "")
        tgt = str(p.get("target_id") or "")
        traw = str(p.get("target_raw") or "")
        rel = str(p.get("relation") or "wikilink")
        if not (sk and sid and tk):
            return
        if is_del:
            conn.execute(
                "DELETE FROM knowledge_links WHERE source_kind = ? AND source_id = ? AND target_kind = ? AND target_id = ? AND target_raw = ? AND relation = ?",
                (sk, sid, tk, tgt, traw, rel),
            )
            return
        cur = conn.execute(
            "SELECT link_id FROM knowledge_links WHERE source_kind = ? AND source_id = ? AND target_kind = ? AND target_id = ? AND target_raw = ? AND relation = ?",
            (sk, sid, tk, tgt, traw, rel),
        ).fetchone()
        raw_w = p.get("weight")
        w_val = float(raw_w) if raw_w is not None else 1.0
        if cur is None:
            conn.execute(
                "INSERT INTO knowledge_links(source_kind, source_id, target_kind, target_id, target_raw, target_heading, alias_text, relation, context_snippet, weight, is_manual, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    sk,
                    sid,
                    tk,
                    tgt,
                    traw,
                    str(p.get("target_heading") or ""),
                    str(p.get("alias_text") or ""),
                    rel,
                    str(p.get("context_snippet") or ""),
                    w_val,
                    int(p.get("is_manual") or 0),
                    str(p.get("created_at") or ts_iso),
                    ts_iso,
                ),
            )
        else:
            conn.execute(
                "UPDATE knowledge_links SET target_heading = ?, alias_text = ?, context_snippet = ?, weight = ?, is_manual = ?, updated_at = ? WHERE link_id = ?",
                (
                    str(p.get("target_heading") or ""),
                    str(p.get("alias_text") or ""),
                    str(p.get("context_snippet") or ""),
                    w_val,
                    int(p.get("is_manual") or 0),
                    ts_iso,
                    int(cur["link_id"]),
                ),
            )

    @staticmethod
    def _mat_canvas_board(conn: Any, eid: str, is_del: bool, p: Dict[str, Any], ts_iso: str) -> None:
        if is_del:
            conn.execute("DELETE FROM canvas_boards WHERE canvas_id = ?", (eid,))
            return
        conn.execute(
            "INSERT INTO canvas_boards(canvas_id, title, description, nodes_json, edges_json, viewport_json, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(canvas_id) DO UPDATE SET title=excluded.title, description=excluded.description, "
            "nodes_json=excluded.nodes_json, edges_json=excluded.edges_json, viewport_json=excluded.viewport_json, updated_at=excluded.updated_at",
            (
                eid,
                str(p.get("title") or ""),
                str(p.get("description") or ""),
                str(p.get("nodes_json") or "[]"),
                str(p.get("edges_json") or "[]"),
                str(p.get("viewport_json") or "{}"),
                str(p.get("created_at") or ts_iso),
                ts_iso,
            ),
        )

    @staticmethod
    def _mat_flashcard(conn: Any, eid: str, is_del: bool, p: Dict[str, Any], ts_iso: str) -> None:
        if is_del:
            conn.execute("DELETE FROM flashcards WHERE card_id = ?", (eid,))
            return
        raw_diff = p.get("difficulty")
        diff_val = float(raw_diff) if raw_diff is not None else 5.0
        conn.execute(
            "INSERT INTO flashcards("
            "card_id, source_kind, source_id, deck, card_type, front_md, back_md, tags_json, "
            "stability, difficulty, elapsed_days, scheduled_days, reps, lapses, state, due_at, "
            "last_review_at, suspended, created_at, updated_at"
            ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(card_id) DO UPDATE SET source_kind=excluded.source_kind, source_id=excluded.source_id, "
            "deck=excluded.deck, card_type=excluded.card_type, front_md=excluded.front_md, back_md=excluded.back_md, "
            "tags_json=excluded.tags_json, stability=excluded.stability, difficulty=excluded.difficulty, "
            "elapsed_days=excluded.elapsed_days, scheduled_days=excluded.scheduled_days, reps=excluded.reps, "
            "lapses=excluded.lapses, state=excluded.state, due_at=excluded.due_at, last_review_at=excluded.last_review_at, "
            "suspended=excluded.suspended, updated_at=excluded.updated_at",
            (
                eid,
                str(p.get("source_kind") or "manual"),
                str(p.get("source_id") or ""),
                str(p.get("deck") or "Mặc định"),
                str(p.get("card_type") or "qa"),
                str(p.get("front_md") or ""),
                str(p.get("back_md") or ""),
                str(p.get("tags_json") or "[]"),
                float(p.get("stability") or 0.0),
                diff_val,
                float(p.get("elapsed_days") or 0.0),
                float(p.get("scheduled_days") or 0.0),
                int(p.get("reps") or 0),
                int(p.get("lapses") or 0),
                str(p.get("state") or "new"),
                str(p.get("due_at") or ""),
                str(p.get("last_review_at") or ""),
                int(p.get("suspended") or 0),
                str(p.get("created_at") or ts_iso),
                ts_iso,
            ),
        )

    @staticmethod
    def _mat_file_revision(conn: Any, eid: str, is_del: bool, p: Dict[str, Any], ts_iso: str) -> None:
        if is_del:
            return
        conn.execute(
            "INSERT OR IGNORE INTO file_revisions(rev_id, item_id, rel_path, sha256, size_bytes, mime_type, encoding, snapshot_path, summary, diff_preview, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                eid,
                str(p.get("item_id") or ""),
                str(p.get("rel_path") or ""),
                str(p.get("sha256") or ""),
                int(p.get("size_bytes") or 0),
                str(p.get("mime_type") or ""),
                str(p.get("encoding") or "utf-8"),
                str(p.get("snapshot_path") or ""),
                str(p.get("summary") or ""),
                str(p.get("diff_preview") or ""),
                str(p.get("created_at") or ts_iso),
            ),
        )

    def _materialize_entity(self, etype: str, eid: str) -> Optional[str]:
        """Hiện thực hóa trạng thái thắng cuộc của một thực thể từ toàn bộ lịch sử `sync_oplog` (bất biến theo thứ tự nhận)."""
        conn = self.db._conn
        if etype == "flashcard_review":
            return self._mat_flashcard_review(conn, eid)

        win = conn.execute(
            "SELECT is_deleted, payload_json, created_at FROM sync_oplog "
            "WHERE entity_type = ? AND entity_id = ? "
            "ORDER BY hlc_wall_ms DESC, hlc_logical DESC, device_id DESC LIMIT 1",
            (etype, eid),
        ).fetchone()
        if win is None:
            return None

        is_del = bool(win["is_deleted"])
        p = json.loads(win["payload_json"] or "{}")
        ts_iso = str(p.get("updated_at") or win["created_at"] or now_utc_iso())
        handlers = {
            "annotation": self._mat_annotation,
            "note": self._mat_note,
            "collection": self._mat_collection,
            "collection_item": self._mat_collection_item,
            "knowledge_link": self._mat_knowledge_link,
            "canvas_board": self._mat_canvas_board,
            "flashcard": self._mat_flashcard,
            "file_revision": self._mat_file_revision,
        }
        handler = handlers.get(etype)
        if handler is not None:
            handler(conn, eid, is_del, p, ts_iso)
        return None

    def _replay_flashcard_fsrs_state(self, card_id: str) -> None:
        """Tái tính toán tiền định trạng thái FSRS v4.5 từ chuỗi `flashcard_reviews` G-Set (đảm bảo hội tụ trên mọi thiết bị)."""
        from karius_academic_system.ops.spaced_repetition import fsrs_schedule

        conn = self.db._conn
        revs = conn.execute(
            "SELECT rating, reviewed_at FROM flashcard_reviews WHERE card_id = ? ORDER BY reviewed_at ASC, review_id ASC",
            (card_id,),
        ).fetchall()
        if not revs:
            return
        state: Dict[str, Any] = {
            "stability": 0.0,
            "difficulty": 5.0,
            "elapsed_days": 0.0,
            "scheduled_days": 0.0,
            "reps": 0,
            "lapses": 0,
            "state": "new",
            "due_at": "",
            "last_review_at": "",
        }
        for rv in revs:
            try:
                rev_dt = dt.datetime.fromisoformat(str(rv["reviewed_at"]).replace("Z", "+00:00"))
            except ValueError:
                rev_dt = dt.datetime.now(dt.timezone.utc)
            state = fsrs_schedule(state, int(rv["rating"]), now=rev_dt)

        conn.execute(
            "UPDATE flashcards SET stability = ?, difficulty = ?, elapsed_days = ?, scheduled_days = ?, "
            "reps = ?, lapses = ?, state = ?, due_at = ?, last_review_at = ?, updated_at = ? WHERE card_id = ?",
            (
                state["stability"],
                state["difficulty"],
                state["elapsed_days"],
                state["scheduled_days"],
                state["reps"],
                state["lapses"],
                state["state"],
                state["due_at"],
                state["last_review_at"],
                str(state["last_review_at"] or now_utc_iso()),
                card_id,
            ),
        )

    def compact_oplog(self, *, keep_tombstone_days: int = 90) -> Dict[str, int]:
        """Nén nhật ký `sync_oplog`: loại bỏ các bản ghi LWW cũ đã bị ghi đè nhưng bảo toàn bản thắng cuộc và bia mộ trong cửa sổ an toàn."""
        cutoff_ms = int((time.time() - max(1, int(keep_tombstone_days)) * 86400) * 1000)
        removed_superseded = 0
        removed_old_tombstones = 0
        with self.db._lock:
            lww_pairs = self.db._conn.execute(
                "SELECT DISTINCT entity_type, entity_id FROM sync_oplog WHERE merge_strategy != 'gset_append'"
            ).fetchall()
            for r in lww_pairs:
                et, ei = str(r["entity_type"]), str(r["entity_id"])
                win = self.db._conn.execute(
                    "SELECT op_id, is_deleted, hlc_wall_ms FROM sync_oplog "
                    "WHERE entity_type = ? AND entity_id = ? "
                    "ORDER BY hlc_wall_ms DESC, hlc_logical DESC, device_id DESC LIMIT 1",
                    (et, ei),
                ).fetchone()
                if win is None:
                    continue
                cur = self.db._conn.execute(
                    "DELETE FROM sync_oplog WHERE entity_type = ? AND entity_id = ? AND op_id != ?",
                    (et, ei, str(win["op_id"])),
                )
                removed_superseded += max(0, cur.rowcount)
                if int(win["is_deleted"]) == 1 and int(win["hlc_wall_ms"]) < cutoff_ms:
                    cur2 = self.db._conn.execute("DELETE FROM sync_oplog WHERE op_id = ?", (str(win["op_id"]),))
                    removed_old_tombstones += max(0, cur2.rowcount)
            self.db._conn.commit()
        return {
            "removed_superseded": removed_superseded,
            "removed_old_tombstones": removed_old_tombstones,
        }

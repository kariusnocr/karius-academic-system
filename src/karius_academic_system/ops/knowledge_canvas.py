"""Knowledge Canvas không gian tương thích chuẩn Obsidian JSON Canvas 1.0 — KAS v2.7.0.

Cho phép sắp xếp trực quan thẻ ghi chú, tài liệu kho, nhóm chủ đề (group), văn bản tự do và liên kết
trên bảng vô hạn, sinh trực tiếp từ Đồ thị Tri thức (Global/Local Graph) và xuất/nhập tệp `.canvas` mở thẳng trên Obsidian.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from karius_academic_system.core.utils import nfc, now_utc_iso
from karius_academic_system.ops.knowledge_graph import KnowledgeGraphEngine
from karius_academic_system.store.sqlite_store import StorageDB, new_doc_uid

VALID_CANVAS_NODE_TYPES = ("text", "file", "link", "group")
VALID_CANVAS_SIDES = ("top", "right", "bottom", "left")

# Bảng màu chuẩn JSON Canvas 1.0 (1..6) hoặc mã hex
_COLOR_BY_NOTE_TYPE: Dict[str, str] = {
    "moc": "3",         # Amber / Gold
    "document": "4",    # Green / Emerald
    "literature": "5",  # Cyan / Teal
    "daily": "2",       # Orange
    "permanent": "5",   # Cerulean
    "concept": "5",
    "fleeting": "1",
    "unresolved": "1",
}


def _sanitize_nodes(nodes: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    seen: set[str] = set()
    for idx, raw in enumerate(nodes or []):
        if not isinstance(raw, dict):
            continue
        nid = str(raw.get("id") or f"cn_{idx + 1}_{new_doc_uid()[:6]}").strip()
        if not nid or nid in seen:
            continue
        seen.add(nid)
        ntype = str(raw.get("type") or "text").strip().lower()
        if ntype not in VALID_CANVAS_NODE_TYPES:
            ntype = "text"
        item: Dict[str, Any] = {
            "id": nid,
            "type": ntype,
            "x": round(float(raw.get("x") or 0), 1),
            "y": round(float(raw.get("y") or 0), 1),
            "width": max(120, int(raw.get("width") or 260)),
            "height": max(64, int(raw.get("height") or 130)),
        }
        if raw.get("color"):
            item["color"] = str(raw["color"])[:24]
        if ntype == "text":
            item["text"] = nfc(str(raw.get("text") or ""))
        elif ntype == "file":
            item["file"] = nfc(str(raw.get("file") or ""))
            if raw.get("subpath"):
                item["subpath"] = nfc(str(raw["subpath"]))
        elif ntype == "link":
            item["url"] = str(raw.get("url") or "")
        elif ntype == "group":
            item["label"] = nfc(str(raw.get("label") or "Nhóm chủ đề"))
        # Siêu dữ liệu KAS mở rộng (tương thích ngược JSON Canvas 1.0)
        for extra in ("kas_kind", "kas_id", "title"):
            if raw.get(extra):
                item[extra] = nfc(str(raw[extra]))
        out.append(item)
    return out


def _sanitize_edges(edges: Sequence[Dict[str, Any]], valid_node_ids: set[str]) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    seen: set[str] = set()
    for idx, raw in enumerate(edges or []):
        if not isinstance(raw, dict):
            continue
        frm = str(raw.get("fromNode") or "").strip()
        to = str(raw.get("toNode") or "").strip()
        if not frm or not to or frm == to:
            continue
        if valid_node_ids and (frm not in valid_node_ids or to not in valid_node_ids):
            continue
        eid = str(raw.get("id") or f"ce_{idx + 1}_{new_doc_uid()[:6]}").strip()
        if eid in seen:
            continue
        seen.add(eid)
        edge: Dict[str, Any] = {"id": eid, "fromNode": frm, "toNode": to}
        f_side = str(raw.get("fromSide") or "").strip().lower()
        t_side = str(raw.get("toSide") or "").strip().lower()
        if f_side in VALID_CANVAS_SIDES:
            edge["fromSide"] = f_side
        if t_side in VALID_CANVAS_SIDES:
            edge["toSide"] = t_side
        if raw.get("label"):
            edge["label"] = nfc(str(raw["label"]))[:80]
        if raw.get("color"):
            edge["color"] = str(raw["color"])[:24]
        out.append(edge)
    return out


class KnowledgeCanvasEngine:
    """Quản lý các bảng Knowledge Canvas không gian (chuẩn JSON Canvas 1.0 của Obsidian) trên SQLite v7."""

    def __init__(self, db: Optional[StorageDB] = None) -> None:
        self._own = db is None
        self.db = db or StorageDB()

    def close(self) -> None:
        if self._own:
            self.db.close()

    def __enter__(self) -> "KnowledgeCanvasEngine":
        return self

    def __exit__(self, *args: Any) -> None:
        self.close()

    def _hydrate(self, row: Any) -> Dict[str, Any]:
        d = dict(row)
        try:
            d["nodes"] = json.loads(d.pop("nodes_json", "[]") or "[]")
        except Exception:
            d["nodes"] = []
        try:
            d["edges"] = json.loads(d.pop("edges_json", "[]") or "[]")
        except Exception:
            d["edges"] = []
        try:
            d["viewport"] = json.loads(d.pop("viewport_json", "{}") or "{}")
        except Exception:
            d["viewport"] = {}
        d["node_count"] = len(d["nodes"])
        d["edge_count"] = len(d["edges"])
        return d

    def list_boards(self, limit: int = 100) -> List[Dict[str, Any]]:
        with self.db._lock:
            rows = self.db._conn.execute(
                "SELECT * FROM canvas_boards ORDER BY updated_at DESC LIMIT ?",
                (max(1, min(500, int(limit))),),
            ).fetchall()
        return [self._hydrate(r) for r in rows]

    def get_board(self, canvas_id: str) -> Optional[Dict[str, Any]]:
        cid = str(canvas_id or "").strip()
        if not cid:
            return None
        with self.db._lock:
            row = self.db._conn.execute("SELECT * FROM canvas_boards WHERE canvas_id = ?", (cid,)).fetchone()
        return self._hydrate(row) if row else None

    def upsert_board(
        self,
        title: str,
        *,
        description: str = "",
        nodes: Optional[Sequence[Dict[str, Any]]] = None,
        edges: Optional[Sequence[Dict[str, Any]]] = None,
        viewport: Optional[Dict[str, Any]] = None,
        canvas_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        cid = str(canvas_id or "").strip() or f"canvas_{new_doc_uid()[:14]}"
        clean_title = nfc(title or "Bảng Tư Duy Mới").strip()[:160]
        clean_nodes = _sanitize_nodes(nodes or [])
        valid_ids = {n["id"] for n in clean_nodes}
        clean_edges = _sanitize_edges(edges or [], valid_ids)
        vp = viewport if isinstance(viewport, dict) else {"x": 0, "y": 0, "zoom": 1}
        now = now_utc_iso()

        with self.db._lock:
            old = self.db._conn.execute("SELECT created_at FROM canvas_boards WHERE canvas_id = ?", (cid,)).fetchone()
            created = old["created_at"] if old else now
            self.db._conn.execute(
                "INSERT INTO canvas_boards(canvas_id, title, description, nodes_json, edges_json, viewport_json, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(canvas_id) DO UPDATE SET "
                "title=excluded.title, description=excluded.description, nodes_json=excluded.nodes_json, "
                "edges_json=excluded.edges_json, viewport_json=excluded.viewport_json, updated_at=excluded.updated_at",
                (
                    cid,
                    clean_title,
                    nfc(description or "")[:400],
                    json.dumps(clean_nodes, ensure_ascii=False),
                    json.dumps(clean_edges, ensure_ascii=False),
                    json.dumps(vp, ensure_ascii=False),
                    created,
                    now,
                ),
            )
            self.db._conn.commit()
        return self.get_board(cid) or {"canvas_id": cid, "title": clean_title}

    def delete_board(self, canvas_id: str) -> bool:
        with self.db._lock:
            cur = self.db._conn.execute("DELETE FROM canvas_boards WHERE canvas_id = ?", (canvas_id,))
            self.db._conn.commit()
        return cur.rowcount > 0

    def create_board_from_graph(
        self,
        title: str = "",
        *,
        center: str = "",
        depth: int = 2,
        tag: str = "",
        max_nodes: int = 28,
    ) -> Dict[str, Any]:
        """Khởi tạo ngay một bảng Knowledge Canvas không gian từ Đồ thị Tri thức (Global/Local Graph)."""
        kg = KnowledgeGraphEngine(self.db)
        g = kg.build_graph(
            center=center,
            depth=depth,
            tag=tag,
            include_docs=True,
            include_notes=True,
            include_unresolved=False,
            max_nodes=max(4, min(60, int(max_nodes))),
        )
        gnodes = g.get("nodes") or []
        gedges = g.get("edges") or []

        # Xếp các thẻ trên lưới xoắn ốc/vòng tròn đồng tâm thoáng mắt (không chồng đè)
        n_total = len(gnodes)
        canvas_nodes: List[Dict[str, Any]] = []
        id_map: Dict[str, str] = {}
        cols = max(1, math.ceil(math.sqrt(max(1, n_total))))
        for idx, gn in enumerate(gnodes):
            cn_id = f"cn_{idx + 1}"
            id_map[gn["id"]] = cn_id
            col = idx % cols
            row = idx // cols
            x = col * 330 - (cols * 330) / 2
            y = row * 210 - ((n_total / cols) * 210) / 2
            if gn.get("is_center"):
                x, y = -130.0, -70.0
            label = str(gn.get("label") or gn["raw_id"])
            kind = str(gn.get("kind") or "note")
            nt = str(gn.get("note_type") or "permanent")
            tags_str = " ".join(f"#{t}" for t in (gn.get("tags") or [])[:4])
            body_preview = f"**{label}**\n\n`{nt}` · ↗ {gn.get('out_degree', 0)} · ↙ {gn.get('in_degree', 0)}"
            if tags_str:
                body_preview += f"\n\n{tags_str}"

            node_entry: Dict[str, Any] = {
                "id": cn_id,
                "type": "file" if kind == "doc" else "text",
                "x": round(x, 1),
                "y": round(y, 1),
                "width": 265,
                "height": 140,
                "color": _COLOR_BY_NOTE_TYPE.get(nt, "5"),
                "title": label,
                "kas_kind": kind,
                "kas_id": str(gn.get("raw_id") or ""),
            }
            if kind == "doc":
                parent = str(gn.get("parent_path") or "").strip("/")
                node_entry["file"] = f"{parent}/{label}" if parent else label
            else:
                node_entry["text"] = body_preview
            canvas_nodes.append(node_entry)

        canvas_edges: List[Dict[str, Any]] = []
        for idx, ge in enumerate(gedges):
            u = id_map.get(ge["source"])
            v = id_map.get(ge["target"])
            if not u or not v:
                continue
            rel = str(ge.get("relation") or "wikilink")
            canvas_edges.append(
                {
                    "id": f"ce_{idx + 1}",
                    "fromNode": u,
                    "toNode": v,
                    "fromSide": "right",
                    "toSide": "left",
                    "label": "" if rel == "wikilink" else rel,
                }
            )

        board_title = nfc(title).strip() or f"Canvas — {tag or center or 'Mạng Tri Thức'}"
        board = self.upsert_board(
            board_title,
            description=f"Khởi tạo từ Đồ thị Tri thức ({len(canvas_nodes)} thẻ · {len(canvas_edges)} mũi tên).",
            nodes=canvas_nodes,
            edges=canvas_edges,
        )
        return {"ok": True, "board": board}

    def export_json_canvas(self, canvas_id: str) -> Dict[str, Any]:
        """Xuất chuẩn JSON Canvas 1.0 thuần (mở trực tiếp trong Obsidian `.canvas`)."""
        board = self.get_board(canvas_id)
        if not board:
            return {"ok": False, "error": f"Không tìm thấy bảng Canvas `{canvas_id}`."}
        # Chuẩn hóa bỏ trường nội bộ để tương thích 100% đặc tả JSON Canvas 1.0
        spec_nodes: List[Dict[str, Any]] = []
        for n in board["nodes"]:
            clean = {k: v for k, v in n.items() if k in {"id", "type", "x", "y", "width", "height", "color", "text", "file", "subpath", "url", "label"}}
            spec_nodes.append(clean)
        spec_edges: List[Dict[str, Any]] = []
        for e in board["edges"]:
            clean = {k: v for k, v in e.items() if k in {"id", "fromNode", "fromSide", "fromEnd", "toNode", "toSide", "toEnd", "color", "label"}}
            spec_edges.append(clean)
        payload = {"nodes": spec_nodes, "edges": spec_edges}
        safe_name = "".join(c if c.isalnum() or c in " -_" else "_" for c in board["title"]).strip()[:80] or "kas_board"
        return {
            "ok": True,
            "canvas_id": board["canvas_id"],
            "filename": f"{safe_name}.canvas",
            "json_canvas": payload,
            "raw_json": json.dumps(payload, ensure_ascii=False, indent=2),
        }

    def import_json_canvas(
        self,
        *,
        data: Optional[Dict[str, Any]] = None,
        file_path: Optional[Path] = None,
        title: str = "",
    ) -> Dict[str, Any]:
        """Nhập tệp `.canvas` chuẩn JSON Canvas 1.0 từ Obsidian vào KAS."""
        parsed: Optional[Dict[str, Any]] = data
        inferred_title = title
        if parsed is None and file_path is not None:
            p = Path(file_path).expanduser().resolve()
            if not p.is_file():
                return {"ok": False, "error": f"Không tìm thấy tệp Canvas: `{p}`."}
            parsed = json.loads(p.read_text(encoding="utf-8"))
            if not inferred_title:
                inferred_title = p.stem
        if not isinstance(parsed, dict):
            return {"ok": False, "error": "Dữ liệu JSON Canvas không hợp lệ (cần đối tượng chứa `nodes` và `edges`)."}
        raw_nodes = parsed.get("nodes")
        raw_edges = parsed.get("edges")
        nodes: List[Dict[str, Any]] = raw_nodes if isinstance(raw_nodes, list) else []
        edges: List[Dict[str, Any]] = raw_edges if isinstance(raw_edges, list) else []
        board = self.upsert_board(
            inferred_title or "Obsidian Canvas Nhập Vào",
            description=f"Nhập từ chuẩn JSON Canvas 1.0 ({len(nodes)} thẻ · {len(edges)} cạnh).",
            nodes=nodes,
            edges=edges,
        )
        return {"ok": True, "board": board}

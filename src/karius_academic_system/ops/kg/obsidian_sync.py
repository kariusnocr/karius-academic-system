"""Đồng bộ 2 chiều Obsidian Vault, `.base` (Obsidian Bases), `.canvas` (JSON Canvas 1.0), Đổi tên cập nhật Wikilinks, Unlinked Mentions, Auto-MOC & Rebuild Graph (KAS)."""

from __future__ import annotations

import contextlib
import copy
import hashlib
import json
import re
from collections import defaultdict
from pathlib import Path
from typing import TYPE_CHECKING, Any, Dict, List, Optional, Sequence, Set, Tuple, Union

from karius_academic_system import core as sc
from karius_academic_system.core.utils import nfc, now_utc_iso
from karius_academic_system.ops.kg import parser as _kgp
from karius_academic_system.store.academic_store import AcademicStore
from karius_academic_system.store.sqlite_store import StorageDB

_YAML_SPECIAL_RE = re.compile(r"[:#\[\]{},&*?|\-<>=!%@`'\n\r\"]")
_YAML_NUM_RE = re.compile(r"^-?(?:0|[1-9]\d*)(?:\.\d+)?$")
_VALID_CANVAS_NODE_TYPES = frozenset({"text", "file", "link", "group"})
_BASE_KNOWN_KEYS = frozenset({"filters", "formulas", "properties", "summaries", "views"})
_CANVAS_KNOWN_NODE_KEYS = frozenset({"id", "type", "x", "y", "width", "height", "color", "text", "file", "subpath", "url", "label", "background", "backgroundStyle"})
_CANVAS_KNOWN_EDGE_KEYS = frozenset({"id", "fromNode", "fromSide", "fromEnd", "toNode", "toSide", "toEnd", "color", "label"})
_DEFAULT_KAS_BASE_PROPERTIES: Dict[str, Dict[str, Any]] = {
    "file.name": {"displayName": "Document"}, "note.type": {"displayName": "Type"},
    "note.status": {"displayName": "Reading Status"}, "note.cite_key": {"displayName": "Cite Key"}, "note.tags": {"displayName": "Tags"},
}
_DEFAULT_KAS_BASE_VIEWS: List[Dict[str, Any]] = [
    {"type": "table", "name": "KAS Library", "order": ["file.name", "note.type", "note.status", "note.cite_key", "note.tags"]},
    {"type": "cards", "name": "KAS Reading Queue", "order": ["file.name", "note.status", "note.cite_key"]},
]


# -- Minimal Pure-Python YAML Subset Parser & Serializer (for .base files) --
def _iter_unquoted(text: str) -> List[Tuple[int, str, int]]:
    out, in_s, in_d, esc, depth = [], False, False, False, 0
    for idx, ch in enumerate(text):
        if esc:
            esc = False
        elif ch == "\\" and in_d:
            esc = True
        elif ch == "'" and not in_d:
            in_s = not in_s
        elif ch == '"' and not in_s:
            in_d = not in_d
        elif not in_s and not in_d:
            depth = depth + 1 if ch in "[{" else (max(0, depth - 1) if ch in "]}" else depth)
            out.append((idx, ch, depth))
    return out


def _strip_yaml_comment(line: str) -> str:
    return next((line[:idx].rstrip() for idx, ch, _ in _iter_unquoted(line) if ch == "#" and (idx == 0 or line[idx - 1].isspace())), line.rstrip())


def _split_yaml_flow(inner: str) -> List[str]:
    cuts = [idx for idx, ch, d in _iter_unquoted(inner) if ch == "," and d == 0]
    return [seg for prev, c in zip((0, *(x + 1 for x in cuts)), (*cuts, len(inner)), strict=True) if (seg := inner[prev:c].strip())]


def _split_yaml_kv(text: str) -> Optional[Tuple[str, str]]:
    for idx, ch, d in _iter_unquoted(text):
        if ch == ":" and d == 0 and (idx + 1 == len(text) or text[idx + 1].isspace()):
            k = text[:idx].strip()
            return (str(_parse_yaml_val(k)) if len(k) >= 2 and k[0] == k[-1] and k[0] in "\"'" else k), text[idx + 1 :].strip()
    return None


def _parse_yaml_val(raw: str) -> Any:
    val = raw.strip()
    if not val or val in {"null", "Null", "NULL", "~"}:
        return None
    if val in {"true", "True", "TRUE", "false", "False", "FALSE"}:
        return val.lower() == "true"
    if len(val) >= 2 and val[0] == "'" and val[-1] == "'":
        return val[1:-1].replace("''", "'")
    if len(val) >= 2 and val[0] == '"' and val[-1] == '"':
        with contextlib.suppress(json.JSONDecodeError):
            return json.loads(val)
        return val[1:-1]
    if val.startswith("[") and val.endswith("]"):
        return [_parse_yaml_val(p) for p in _split_yaml_flow(val[1:-1].strip())] if val[1:-1].strip() else []
    if val.startswith("{") and val.endswith("}"):
        return {kv[0]: _parse_yaml_val(kv[1]) for p in _split_yaml_flow(val[1:-1].strip()) if (kv := _split_yaml_kv(p))}
    return (float(val) if "." in val else int(val)) if _YAML_NUM_RE.match(val) else val


def _parse_yaml_seq(lines: List[Tuple[int, str]], idx: int, base_indent: int) -> Tuple[List[Any], int]:
    items: List[Any] = []
    n = len(lines)
    while idx < n and lines[idx][0] >= base_indent and (lines[idx][1] == "-" or lines[idx][1].startswith("- ")):
        indent, text = lines[idx]
        rest, idx = text[1:].strip(), idx + 1
        if not rest:
            val, idx = _parse_yaml_node(lines, idx, lines[idx][0]) if (idx < n and lines[idx][0] > indent) else (None, idx)
            items.append(val)
        elif (kv := _split_yaml_kv(rest)) is None:
            items.append(_parse_yaml_val(rest))
        else:
            k, v_str = kv
            v_obj, idx = (_parse_yaml_val(v_str), idx) if v_str else (_parse_yaml_node(lines, idx, lines[idx][0]) if (idx < n and lines[idx][0] > indent) else (None, idx))
            entry: Dict[str, Any] = {k: v_obj}
            if idx < n and lines[idx][0] > indent:
                extra, idx = _parse_yaml_map(lines, idx, lines[idx][0])
                entry.update(extra)
            items.append(entry)
    return items, idx


def _parse_yaml_map(lines: List[Tuple[int, str]], idx: int, base_indent: int) -> Tuple[Dict[str, Any], int]:
    out: Dict[str, Any] = {}
    n = len(lines)
    while idx < n and lines[idx][0] == base_indent and not (lines[idx][1] == "-" or lines[idx][1].startswith("- ")):
        indent, text = lines[idx]
        kv = _split_yaml_kv(text)
        idx += 1
        if kv is not None:
            k, v_str = kv
            out[k], idx = (_parse_yaml_val(v_str), idx) if v_str else (_parse_yaml_node(lines, idx, lines[idx][0]) if (idx < n and lines[idx][0] > indent) else (None, idx))
    return out, idx


def _parse_yaml_node(lines: List[Tuple[int, str]], idx: int, base_indent: int) -> Tuple[Any, int]:
    if idx >= len(lines):
        return {}, idx
    t = lines[idx][1]
    return _parse_yaml_seq(lines, idx, base_indent) if (t == "-" or t.startswith("- ")) else _parse_yaml_map(lines, idx, base_indent)


def _yaml_quote_scalar(val: Any) -> str:
    if val is None or isinstance(val, (bool, int, float)):
        return "null" if val is None else (str(val).lower() if isinstance(val, bool) else str(val))
    text = str(val)
    if not text:
        return '""'
    if text == text.strip() and text.lower() not in {"true", "false", "null", "~", "yes", "no"} and not _YAML_NUM_RE.match(text) and not _YAML_SPECIAL_RE.search(text):
        return text
    return ("'" + text.replace("'", "''") + "'") if ('"' in text and "\n" not in text and "\r" not in text) else json.dumps(text, ensure_ascii=False)


def _dump_yaml_lines(obj: Any, indent: int = 0) -> List[str]:
    pad = " " * indent
    if isinstance(obj, dict):
        if not obj:
            return [f"{pad}{{}}"]
        out: List[str] = []
        for k, v in obj.items():
            ks = str(k) if (str(k) and not _YAML_SPECIAL_RE.search(str(k)) and str(k) == str(k).strip()) else _yaml_quote_scalar(str(k))
            if isinstance(v, (dict, list)) and v:
                out.extend([f"{pad}{ks}:", *_dump_yaml_lines(v, indent + 2)])
            else:
                out.append(f"{pad}{ks}: {'{}' if isinstance(v, dict) else ('[]' if isinstance(v, list) else _yaml_quote_scalar(v))}")
        return out
    if isinstance(obj, list):
        if not obj:
            return [f"{pad}[]"]
        out = []
        for item in obj:
            if isinstance(item, dict) and item:
                sub = _dump_yaml_lines(item, indent + 2)
                out.extend([f"{pad}- {sub[0].lstrip()}", *sub[1:]])
            elif isinstance(item, list) and item:
                out.extend([f"{pad}-", *_dump_yaml_lines(item, indent + 2)])
            else:
                out.append(f"{pad}- {_yaml_quote_scalar(item)}")
        return out
    return [f"{pad}{_yaml_quote_scalar(obj)}"]


def _read_source_text(source: Union[Path, str]) -> str:
    if isinstance(source, Path):
        return source.read_text(encoding="utf-8", errors="replace") if source.is_file() else ""
    raw_str = str(source or "")
    p = Path(raw_str) if ("\n" not in raw_str and "\r" not in raw_str and raw_str.strip()) else None
    return p.read_text(encoding="utf-8", errors="replace") if (p is not None and p.is_file()) else raw_str


# -- Obsidian `.base` (Obsidian Bases) Bidirectional Sync -------------------
def parse_obsidian_base(source: Union[Path, str]) -> Dict[str, Any]:
    """Parse an Obsidian Bases `.base` YAML file or raw YAML text, preserving all custom fields."""
    prepared = [(len(c) - len(c.lstrip(" ")), c.lstrip(" ")) for ln in nfc(_read_source_text(source)).splitlines() if (c := _strip_yaml_comment(ln)).strip()]
    if not prepared:
        return {}
    parsed, _ = _parse_yaml_node(prepared, 0, prepared[0][0])
    return parsed if isinstance(parsed, dict) else {"value": parsed}


def _merge_base_view(existing: Dict[str, Any], incoming: Dict[str, Any]) -> Tuple[Dict[str, Any], bool]:
    merged, changed = copy.deepcopy(existing), False
    for k, v in incoming.items():
        if k == "order" and isinstance(v, list):
            cur = list(merged.get("order") or []) if isinstance(merged.get("order"), list) else []
            for col in v:
                if col not in cur:
                    cur.append(col)
                    changed = True
            merged["order"] = cur
        elif k not in merged:
            merged[k], changed = copy.deepcopy(v), True
    return merged, changed


def sync_obsidian_base(
    base_path: Union[Path, str], *, kas_properties: Optional[Dict[str, Dict[str, Any]]] = None,
    kas_views: Optional[Sequence[Dict[str, Any]]] = None, kas_formulas: Optional[Dict[str, str]] = None,
    kas_filters: Optional[Any] = None, write: bool = True,
) -> Dict[str, Any]:
    """Bidirectional non-destructive sync for Obsidian Bases `.base` YAML files."""
    target = Path(base_path).expanduser()
    existing = parse_obsidian_base(target) if target.is_file() else {}
    merged: Dict[str, Any] = copy.deepcopy(existing)
    preserved_custom_keys = [k for k in existing if k not in _BASE_KNOWN_KEYS]
    user_formulas = dict(existing.get("formulas") or {}) if isinstance(existing.get("formulas"), dict) else {}
    user_props = dict(existing.get("properties") or {}) if isinstance(existing.get("properties"), dict) else {}
    user_filters = copy.deepcopy(existing.get("filters")) if "filters" in existing else None

    if kas_filters is not None and "filters" not in merged:
        merged["filters"] = copy.deepcopy(kas_filters)
    if kas_formulas:
        merged["formulas"] = {**copy.deepcopy(kas_formulas), **copy.deepcopy(user_formulas)}

    props_src = kas_properties if kas_properties is not None else _DEFAULT_KAS_BASE_PROPERTIES
    props_out: Dict[str, Any] = copy.deepcopy(user_props)
    for pk, pval in props_src.items():
        if pk not in props_out:
            props_out[pk] = copy.deepcopy(pval)
        elif isinstance(props_out[pk], dict) and isinstance(pval, dict):
            for sk, sv in pval.items():
                props_out[pk].setdefault(sk, copy.deepcopy(sv))
    if props_out:
        merged["properties"] = props_out

    views_src = list(kas_views) if kas_views is not None else copy.deepcopy(_DEFAULT_KAS_BASE_VIEWS)
    existing_views = [copy.deepcopy(v) for v in (existing.get("views") or []) if isinstance(v, dict)]
    kas_vnames = {_kgp.normalize_key(str(v.get("name") or "")) for v in views_src if v.get("name")}
    user_custom_views = [v for v in existing_views if _kgp.normalize_key(str(v.get("name") or "")) not in kas_vnames]
    by_name = {_kgp.normalize_key(str(v.get("name") or "")): idx for idx, v in enumerate(existing_views) if v.get("name")}
    added_views, updated_views = [], []
    for kv in views_src:
        vname, vkey = str(kv.get("name") or "").strip(), _kgp.normalize_key(str(kv.get("name") or ""))
        if vkey in by_name:
            existing_views[by_name[vkey]], changed = _merge_base_view(existing_views[by_name[vkey]], kv)
            if changed:
                updated_views.append(vname)
        else:
            existing_views.append(copy.deepcopy(kv))
            added_views.append(vname)
    merged["views"] = existing_views

    rendered = "\n".join(_dump_yaml_lines(merged, 0)) + "\n"
    if write:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(rendered, encoding="utf-8")
    return {
        "ok": True, "path": str(target), "data": merged, "added_views": added_views, "updated_views": updated_views,
        "preserved_custom_keys": preserved_custom_keys, "yaml": rendered,
        "imported_user_edits": {"filters": user_filters, "formulas": user_formulas, "custom_views": user_custom_views, "custom_properties": {k: v for k, v in user_props.items() if k not in props_src}},
    }


# -- JSON Canvas 1.0 (`.canvas`) Bidirectional Sync -------------------------
def _canvas_hex_id(seed: str, taken: Set[str]) -> str:
    salt = 0
    while (cand := hashlib.sha256(f"{seed}:{salt}".encode()).hexdigest()[:16]) in taken:
        salt += 1
    taken.add(cand)
    return cand


def parse_obsidian_canvas(source: Union[Path, str]) -> Dict[str, Any]:
    """Parse an Obsidian JSON Canvas 1.0 `.canvas` file or JSON string, preserving all custom fields."""
    raw = _read_source_text(source)
    parsed = json.loads(raw) if raw.strip() else {}
    data: Dict[str, Any] = parsed if isinstance(parsed, dict) else {}
    data.setdefault("nodes", [])
    data.setdefault("edges", [])
    return data


def _make_canvas_node(raw: Dict[str, Any], taken_ids: Set[str], slot_idx: int) -> Dict[str, Any]:
    ntype = str(raw.get("type") or ("file" if raw.get("file") else ("link" if raw.get("url") else "text")))
    ntype = ntype if ntype in _VALID_CANVAS_NODE_TYPES else "text"
    req_id = str(raw.get("id") or "").strip()
    nid = req_id if (req_id and req_id not in taken_ids) else _canvas_hex_id(req_id or str(raw.get("file") or raw.get("text") or slot_idx), taken_ids)
    taken_ids.add(nid)
    out: Dict[str, Any] = {"id": nid, "type": ntype, "x": int(raw.get("x", (slot_idx % 4) * 420)), "y": int(raw.get("y", (slot_idx // 4) * 280)), "width": int(raw.get("width", 340)), "height": int(raw.get("height", 180))}
    if ntype == "file":
        out["file"] = nfc(str(raw.get("file") or raw.get("title") or nid))
    elif ntype == "link":
        out["url"] = str(raw.get("url") or "")
    elif ntype == "group" and raw.get("label"):
        out["label"] = nfc(str(raw["label"]))
    elif ntype == "text":
        out["text"] = nfc(str(raw.get("text") or raw.get("title") or nid))
    out.update({k: copy.deepcopy(v) for k, v in raw.items() if k not in out and v is not None})
    return out


def _merge_canvas_nodes(cur_nodes: List[Dict[str, Any]], incoming_nodes: Sequence[Dict[str, Any]], taken_ids: Set[str]) -> Tuple[Dict[str, str], List[Dict[str, Any]], List[Dict[str, Any]], Set[int]]:
    by_id: Dict[str, int] = {}
    by_file: Dict[str, int] = {}
    by_url: Dict[str, int] = {}
    for idx, n in enumerate(cur_nodes):
        for kf in ("id", "kas_id"):
            if val := str(n.get(kf) or ""):
                by_id.setdefault(val, idx)
        if fp := str(n.get("file") or "").strip():
            by_file[_kgp.normalize_key(fp)] = idx
        if u := str(n.get("url") or "").strip():
            by_url[u.lower()] = idx
    id_map: Dict[str, str] = {}
    added, updated, matched = [], [], set()
    for kn in incoming_nodes:
        raw_id = str(kn.get("id") or "").strip()
        match_idx: Optional[int] = by_id.get(raw_id) if raw_id else None
        if match_idx is None and (fp := _kgp.normalize_key(str(kn.get("file") or ""))):
            match_idx = by_file.get(fp)
        if match_idx is None and (u := str(kn.get("url") or "").strip().lower()):
            match_idx = by_url.get(u)
        if match_idx is not None:
            matched.add(match_idx)
            en = cur_nodes[match_idx]
            if raw_id:
                id_map[raw_id] = str(en["id"])
            updated.append({k: en.get(k) for k in ("id", "type", "x", "y", "width", "height", "color")})
        else:
            created = _make_canvas_node(kn, taken_ids, len(cur_nodes))
            cur_nodes.append(created)
            new_pos = len(cur_nodes) - 1
            matched.add(new_pos)
            by_id[created["id"]] = new_pos
            if raw_id:
                id_map[raw_id] = created["id"]
            added.append(created)
    return id_map, added, updated, matched


def _merge_canvas_edges(cur_nodes: Sequence[Dict[str, Any]], cur_edges: List[Dict[str, Any]], incoming_links: Sequence[Dict[str, Any]], id_map: Dict[str, str], taken_ids: Set[str]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    node_lookup = {str(n["id"]): n for n in cur_nodes if n.get("id")}
    kas_pairs: Set[Tuple[str, str]] = set()
    exported: List[Dict[str, Any]] = []
    existing_pairs = {(str(e.get("fromNode") or ""), str(e.get("toNode") or "")) for e in cur_edges}

    for kl in incoming_links:
        src_k, dst_k = str(kl.get("fromNode") or kl.get("source") or "").strip(), str(kl.get("toNode") or kl.get("target") or "").strip()
        src, dst = id_map.get(src_k, src_k), id_map.get(dst_k, dst_k)
        if src not in node_lookup or dst not in node_lookup or src == dst:
            continue
        kas_pairs.add((src, dst))
        if (src, dst) not in existing_pairs:
            lbl = str(kl.get("label") or kl.get("relation") or "").strip()
            eobj: Dict[str, Any] = {"id": _canvas_hex_id(f"edge:{src}->{dst}:{lbl}", taken_ids), "fromNode": src, "toNode": dst, "toEnd": str(kl.get("toEnd") or "arrow")}
            if lbl:
                eobj["label"] = nfc(lbl)
            if col := str(kl.get("color") or "").strip():
                eobj["color"] = col
            cur_edges.append(eobj)
            existing_pairs.add((src, dst))
            exported.append(eobj)

    imported = [
        {"id": str(ce.get("id") or ""), "fromNode": pair[0], "toNode": pair[1],
         "from_ref": str(node_lookup[pair[0]].get("file") or node_lookup[pair[0]].get("text") or node_lookup[pair[0]].get("label") or pair[0]),
         "to_ref": str(node_lookup[pair[1]].get("file") or node_lookup[pair[1]].get("text") or node_lookup[pair[1]].get("label") or pair[1]),
         "label": str(ce.get("label") or ""), "relation": str(ce.get("label") or "related"), "color": ce.get("color")}
        for ce in cur_edges
        if (pair := (str(ce.get("fromNode") or ""), str(ce.get("toNode") or "")))[0] in node_lookup and pair[1] in node_lookup and pair not in kas_pairs
    ]
    return imported, exported


def sync_obsidian_canvas(canvas_path: Union[Path, str], *, nodes: Optional[Sequence[Dict[str, Any]]] = None, links: Optional[Sequence[Dict[str, Any]]] = None, write: bool = True) -> Dict[str, Any]:
    """Bidirectional non-destructive sync for JSON Canvas 1.0 `.canvas` files."""
    target = Path(canvas_path).expanduser()
    existing = parse_obsidian_canvas(target) if target.is_file() else {"nodes": [], "edges": []}
    merged = copy.deepcopy(existing)
    cur_nodes = [n for n in merged.get("nodes", []) if isinstance(n, dict)]
    cur_edges = [e for e in merged.get("edges", []) if isinstance(e, dict)]

    taken_ids: Set[str] = ({str(n.get("id") or "") for n in cur_nodes} | {str(e.get("id") or "") for e in cur_edges}) - {""}
    preserved = {k for k in existing if k not in {"nodes", "edges"}}
    for n in cur_nodes:
        preserved.update(k for k in n if k not in _CANVAS_KNOWN_NODE_KEYS)
    for e in cur_edges:
        preserved.update(k for k in e if k not in _CANVAS_KNOWN_EDGE_KEYS)

    id_map, added_nodes, updated_nodes, matched = _merge_canvas_nodes(cur_nodes, list(nodes or []), taken_ids)
    added_edges, exported_edges = _merge_canvas_edges(cur_nodes, cur_edges, list(links or []), id_map, taken_ids)
    merged["nodes"], merged["edges"] = cur_nodes, cur_edges
    if write:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(merged, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {
        "ok": True, "path": str(target), "canvas": merged, "added_nodes": added_nodes, "updated_nodes": updated_nodes,
        "added_edges": added_edges, "exported_edges": exported_edges, "preserved_custom_fields": sorted(preserved),
        "preserved_groups": [n for n in cur_nodes if n.get("type") == "group"],
        "preserved_user_nodes": [n for idx, n in enumerate(cur_nodes) if idx not in matched],
    }


class KGObsidianSyncMixin:
    """Mixin đồng bộ Obsidian Vault 2 chiều, đổi tên an toàn, phát hiện/chuyển đổi đề cập chưa liên kết & tự sinh MOC."""

    db: StorageDB
    astore: AcademicStore

    if TYPE_CHECKING:
        def get_note(self, note_id_or_title: str) -> Optional[Dict[str, Any]]: ...
        def upsert_note(self, title: str, body_md: str, *, doc_uid_or_item_id: str = "", note_type: str = "", aliases: Optional[Sequence[str]] = None, tags: Optional[Sequence[str]] = None, properties: Optional[Dict[str, Any]] = None, folder_path: str = "", is_pinned: Optional[bool] = None, daily_date: str = "", obsidian_rel_path: str = "", note_id: Optional[str] = None) -> Dict[str, Any]: ...
        def list_notes(self, *, note_type: str = "", tag: str = "", q: str = "", pinned_only: bool = False, doc_uid_or_item_id: str = "", folder_path: str = "", limit: int = 200) -> List[Dict[str, Any]]: ...
        def _build_resolution_maps(self) -> Dict[str, Any]: ...
        def _sync_note_fts(self, note_id: str, title: str, aliases: Sequence[str], tags: Sequence[str], body_md: str) -> None: ...
        def sync_note_links(self, note_id: str, *, maps: Optional[Dict[str, Any]] = None) -> int: ...
        def sync_annotation_links(self, ann_id: Optional[str] = None, *, maps: Optional[Dict[str, Any]] = None) -> int: ...
        def build_graph(self, *, center: str = "", depth: int = 2, include_docs: bool = True, include_notes: bool = True, include_tags: bool = False, include_unresolved: bool = True, include_semantic: bool = False, note_type: str = "", tag: str = "", q: str = "", max_nodes: int = 350) -> Dict[str, Any]: ...

    def rename_note(self, note_id_or_title: str, new_title: str) -> Dict[str, Any]:
        """Đổi tên ghi chú an toàn kiểu Obsidian: tự động cập nhật mọi `[[Tên Cũ]]` -> `[[Tên Mới]]` trên toàn bộ ghi chú."""
        clean_new = nfc(new_title or "").strip()[:160]
        if not clean_new:
            raise ValueError("Tiêu đề mới không được để trống.")
        if not (cur := self.get_note(note_id_or_title)):
            raise KeyError(f"Không tìm thấy ghi chú `{note_id_or_title}`.")
        nid, old_title = str(cur["note_id"]), str(cur["title"])
        if old_title == clean_new:
            return {"ok": True, "note": cur, "old_title": old_title, "new_title": clean_new, "updated_notes_count": 0, "updated_note_ids": []}
        now, updated_ids, total_replacements = now_utc_iso(), [], 0
        with self.db._lock:
            self.db._conn.execute("UPDATE notes SET title = ?, updated_at = ? WHERE note_id = ?", (clean_new, now, nid))
            for r in self.db._conn.execute("SELECT note_id, title, body_md, aliases_json, tags_json FROM notes").fetchall():
                new_body, cnt = _kgp._rewrite_wikilinks_on_rename(str(r["body_md"] or ""), old_title, clean_new)
                if cnt > 0:
                    parsed = _kgp.parse_markdown_knowledge(new_body)
                    self.db._conn.execute("UPDATE notes SET body_md = ?, links_json = ?, word_count = ?, updated_at = ? WHERE note_id = ?", (new_body, json.dumps(parsed["links"], ensure_ascii=False), parsed["word_count"], now, r["note_id"]))
                    updated_ids.append(str(r["note_id"]))
                    total_replacements += cnt
            self.db._conn.commit()
        maps = self._build_resolution_maps()
        for affected in [nid, *updated_ids]:
            with self.db._lock:
                ar = self.db._conn.execute("SELECT note_id, title, body_md, aliases_json, tags_json FROM notes WHERE note_id = ?", (affected,)).fetchone()
            if ar:
                self._sync_note_fts(str(ar["note_id"]), str(ar["title"]), json.loads(ar["aliases_json"] or "[]"), json.loads(ar["tags_json"] or "[]"), str(ar["body_md"] or ""))
                self.sync_note_links(str(ar["note_id"]), maps=maps)
        return {"ok": True, "note": self.get_note(nid), "old_title": old_title, "new_title": clean_new, "updated_notes_count": len(updated_ids), "total_replacements": total_replacements, "updated_note_ids": updated_ids}

    @staticmethod
    def _mask_wikilinks_view(body_text: str) -> str:
        masked = _kgp._mask_code_preserve_offsets(body_text)
        chars = list(masked)
        for wm in _kgp._WIKILINK_FULL_RE.finditer(masked):
            for idx in range(wm.start(), wm.end()):
                if chars[idx] != "\n":
                    chars[idx] = " "
        return "".join(chars)

    def _collect_mention_terms(self, kind: str, node_id: str) -> Tuple[List[str], str]:
        terms: List[str] = []
        if kind == "note":
            with self.db._lock:
                r = self.db._conn.execute("SELECT title, aliases_json FROM notes WHERE note_id = ?", (node_id,)).fetchone()
            if not r:
                return [], node_id
            terms.append(str(r["title"]))
            with contextlib.suppress(Exception):
                terms.extend(str(a) for a in json.loads(r["aliases_json"] or "[]"))
            return [t.strip() for t in terms if len(t.strip()) >= 3], node_id
        if kind == "doc" and (doc := self.db.get_document(node_id)):
            if stem := Path(str(doc.get("name") or "")).stem:
                terms.append(stem)
            if (cit := self.astore.get_citation(str(doc.get("doc_uid") or node_id))) and cit.get("cite_key"):
                terms.append(str(cit["cite_key"]))
            return [t.strip() for t in terms if len(t.strip()) >= 3], ""
        return [], ""

    def find_unlinked_mentions(self, kind: str, node_id: str, limit: int = 25) -> List[Dict[str, Any]]:
        """Tìm các ghi chú có nhắc tới tiêu đề/bí danh của nút hiện tại nhưng chưa đặt trong `[[...]]`."""
        clean_terms, exclude_note_id = self._collect_mention_terms(kind, node_id)
        if not clean_terms:
            return []
        term_pats = [(term, re.compile(r"(?<!\w)" + re.escape(term) + r"(?!\w)", re.IGNORECASE)) for term in clean_terms]
        with self.db._lock:
            notes = self.db._conn.execute("SELECT note_id, title, body_md, updated_at FROM notes").fetchall()
        mentions: List[Dict[str, Any]] = []
        for nr in notes:
            if str(nr["note_id"]) == exclude_note_id or not (body := nfc(str(nr["body_md"] or ""))):
                continue
            _, body_no_fm = _kgp.parse_yaml_frontmatter(body)
            unlinked_view = self._mask_wikilinks_view(body_no_fm)
            for term, pat in term_pats:
                if found := pat.search(unlinked_view):
                    mentions.append({"source_note_id": str(nr["note_id"]), "source_title": str(nr["title"]), "matched_term": term, "context_snippet": _kgp._extract_snippet(body_no_fm, found.start(), found.end())[:280], "updated_at": str(nr["updated_at"])})
                    break
            if len(mentions) >= limit:
                break
        return mentions

    def convert_unlinked_mention(self, source_note_id: str, target_title: str, *, matched_term: str = "") -> Dict[str, Any]:
        """Chuyển đổi 1 đề cập chưa liên kết trong `source_note_id` thành `[[Target]]` (hoặc `[[Target|Term]]`)."""
        with self.db._lock:
            row = self.db._conn.execute("SELECT * FROM notes WHERE note_id = ?", (source_note_id,)).fetchone()
        if not row:
            raise KeyError(f"Không tìm thấy ghi chú nguồn `{source_note_id}`.")
        body = nfc(str(row["body_md"] or ""))
        term, target_clean = nfc(matched_term or target_title).strip(), nfc(target_title).strip()
        if not term or not target_clean:
            raise ValueError("Thiếu từ khóa cần chuyển thành liên kết.")
        fm_match = _kgp._FRONTMATTER_RE.match(body)
        offset = fm_match.end() if fm_match else 0
        body_part = body[offset:]
        m = re.compile(r"(?<!\w)" + re.escape(term) + r"(?!\w)", re.IGNORECASE).search(self._mask_wikilinks_view(body_part))
        if not m:
            return {"ok": False, "error": f"Không tìm thấy đề cập chưa liên kết `{term}` trong ghi chú `{row['title']}`."}
        orig_slice = body_part[m.start() : m.end()]
        replacement = f"[[{target_clean}]]" if _kgp.normalize_key(orig_slice) == _kgp.normalize_key(target_clean) else f"[[{target_clean}|{orig_slice}]]"
        updated = self.upsert_note(str(row["title"]), body[:offset] + body_part[: m.start()] + replacement + body_part[m.end() :], doc_uid_or_item_id=str(row["doc_uid"] or ""), note_type=str(row["note_type"] or ""), note_id=source_note_id)
        return {"ok": True, "replacement": replacement, "note": updated}

    def generate_moc_note(self, title: str, *, tag: str = "", branch: str = "", topic: str = "", save: bool = True) -> Dict[str, Any]:
        """Tự động tổng hợp Bản đồ Tri thức (Map of Content -- MOC) gom mọi ghi chú & tài liệu cùng chủ đề/thẻ/nhánh."""
        clean_title = nfc(title or "").strip() or f"MOC — {tag or branch or topic or 'Tổng Hợp'}"
        if not clean_title.upper().startswith("MOC"):
            clean_title = f"MOC — {clean_title}"
        notes = self.list_notes(tag=tag, q=topic, limit=120)
        docs = self.astore.bases_view(branch=branch or None, tag=tag or None, limit=120).get("items", [])
        if topic.strip():
            tn = _kgp.normalize_key(topic)
            docs = [d for d in docs if tn in _kgp.normalize_key(d.get("name", "")) or tn in _kgp.normalize_key(d.get("parent_path", ""))]
        moc_tags = ["second-brain/moc"] + ([_kgp.normalize_tag_name(tag)] if tag.strip() else [])
        lines = ["---", "type: moc", f"tags: [{', '.join(moc_tags)}]", "---", "", f"Bản đồ tri thức tổng hợp tự động cho **{clean_title}** (`{len(notes)}` ghi chú · `{len(docs)}` tài liệu).", ""]
        if notes:
            lines.append(f"## Ghi chú liên quan ({len(notes)})")
            by_nt: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
            for n in notes:
                if _kgp.normalize_key(n["title"]) != _kgp.normalize_key(clean_title):
                    by_nt[n.get("note_type") or "permanent"].append(n)
            for nt, group in sorted(by_nt.items()):
                lines.extend([f"### Nhóm `{nt}`", *(f"- part_of:: [[{n['title']}]]" for n in group[:40]), ""])
        if docs:
            lines.append(f"## Tài liệu kho ({len(docs)})")
            for d in docs[:50]:
                stem, ck = Path(str(d.get("name") or "")).stem or str(d.get("name") or ""), d.get("cite_key")
                lines.append(f"- references:: [[{stem}]]{f' (`{ck}`)' if ck else ''} — `{d.get('parent_path') or '/'}`")
            lines.append("")
        body_md = "\n".join(lines).strip() + "\n"
        if not save:
            return {"ok": True, "saved": False, "title": clean_title, "body_md": body_md, "note_count": len(notes), "doc_count": len(docs)}
        return {"ok": True, "saved": True, "note": self.upsert_note(clean_title, body_md, note_type="moc", tags=moc_tags, folder_path="MOC"), "note_count": len(notes), "doc_count": len(docs)}

    def rebuild_graph(self, *, scan_vault_md: bool = False) -> Dict[str, Any]:
        """Quét lại toàn bộ Ghi chú, Highlight (và tùy chọn tệp `.md` trong kho cục bộ) để tái lập `knowledge_links` & `notes_fts`."""
        imported_md = 0
        if scan_vault_md and (act := sc.active_vault()) and act.source_kind == "local" and (root := Path(act.root)).is_dir():
            skip_dirs = {".git", ".obsidian", ".kas_quarantine", "__pycache__", "node_modules"}
            for md_file in root.rglob("*.md"):
                if any(part in skip_dirs for part in md_file.parts):
                    continue
                with contextlib.suppress(OSError):
                    rel, folder = md_file.relative_to(root).as_posix(), md_file.parent.relative_to(root).as_posix()
                    with self.db._lock:
                        existing = self.db._conn.execute("SELECT note_id FROM notes WHERE obsidian_rel_path = ? OR LOWER(title) = LOWER(?) LIMIT 1", (rel, md_file.stem)).fetchone()
                    self.upsert_note(md_file.stem, md_file.read_text(encoding="utf-8", errors="replace"), folder_path="" if folder == "." else folder, obsidian_rel_path=rel, note_id=str(existing["note_id"]) if existing else None)
                    imported_md += 1
        maps, note_edges = self._build_resolution_maps(), 0
        with self.db._lock:
            all_notes = self.db._conn.execute("SELECT note_id, title, body_md, aliases_json, tags_json FROM notes").fetchall()
        for nr in all_notes:
            self._sync_note_fts(str(nr["note_id"]), str(nr["title"]), json.loads(nr["aliases_json"] or "[]"), json.loads(nr["tags_json"] or "[]"), str(nr["body_md"] or ""))
            note_edges += self.sync_note_links(str(nr["note_id"]), maps=maps)
        return {"ok": True, "notes_indexed": len(all_notes), "imported_vault_md": imported_md, "note_edges": note_edges, "annotation_edges": self.sync_annotation_links(maps=maps)}

    def export_obsidian_vault(self, out_dir: Path, *, include_doc_digests: bool = True) -> Dict[str, Any]:
        """Xuất toàn bộ Second Brain KAS (ghi chú + frontmatter + backlinks + đồ thị JSON) sang thư mục Obsidian Vault."""
        from karius_academic_system.ops.reader_notes import _safe_md_filename, export_document_annotations_markdown

        root = Path(out_dir).expanduser().resolve()
        root.mkdir(parents=True, exist_ok=True)
        written: List[str] = []
        for n in self.list_notes(limit=1000):
            full = self.get_note(n["note_id"]) or n
            sub = str(full.get("folder_path") or "").strip("/")
            target_dir = (root / sub) if sub else root
            target_dir.mkdir(parents=True, exist_ok=True)
            p, raw_body = target_dir / _safe_md_filename(full["title"]), str(full.get("body_md") or "").strip()
            if not _kgp._FRONTMATTER_RE.match(raw_body):
                fm_lines = ["---", f'note_id: "{full["note_id"]}"', f'type: "{full.get("note_type", "permanent")}"']
                fm_lines.extend(line for cond, line in ((full.get("doc_uid"), f'doc_uid: "{full.get("doc_uid")}"'), (full.get("aliases"), "aliases: [" + ", ".join(f'"{a}"' for a in (full.get("aliases") or [])) + "]"), (full.get("tags"), "tags: [" + ", ".join(full.get("tags") or []) + "]")) if cond)
                content = "\n".join([*fm_lines, f'updated_at: "{full.get("updated_at", "")}"', "---\n"]) + f"# {full['title']}\n\n{raw_body}\n"
            else:
                content = raw_body + "\n"
            if (backlinks := full.get("backlinks") or []) and "## Liên kết ngược (Backlinks)" not in content:
                content += "\n## Liên kết ngược (Backlinks)\n" + "\n".join(f"- [[{b['title']}]] (`{b.get('relation', 'wikilink')}`)" for b in backlinks) + "\n"
            p.write_text(content, encoding="utf-8")
            written.append(str(p))
        if include_doc_digests:
            with self.db._lock:
                ann_docs = [r["doc_uid"] for r in self.db._conn.execute("SELECT DISTINCT doc_uid FROM annotations WHERE doc_uid != ''").fetchall()]
            if ann_docs:
                dig_dir = root / "Highlights"
                dig_dir.mkdir(parents=True, exist_ok=True)
                for uid in ann_docs:
                    if (digest := export_document_annotations_markdown(uid)).get("ok"):
                        dp = dig_dir / digest["filename"]
                        dp.write_text(digest["markdown"], encoding="utf-8")
                        written.append(str(dp))
        meta_file = root / ".kas_knowledge_graph.json"
        meta_file.write_text(json.dumps(self.build_graph(include_docs=True, include_notes=True, include_unresolved=True), ensure_ascii=False, indent=2), encoding="utf-8")
        written.append(str(meta_file))
        return {"ok": True, "obsidian_dir": str(root), "written_count": len(written), "files": written}

    def import_obsidian_vault(self, src_dir: Path) -> Dict[str, Any]:
        """Nhập một thư mục Obsidian Vault (`.md` + frontmatter + `[[Wikilinks]]` + `#tags`) vào Second Brain KAS."""
        root = Path(src_dir).expanduser().resolve()
        if not root.is_dir():
            return {"ok": False, "error": f"Không tìm thấy thư mục Obsidian: `{root}`."}
        skip_dirs = {".obsidian", ".git", ".trash", ".kas_quarantine"}
        imported_ids: List[str] = []
        for p in sorted(root.rglob("*.md")):
            if any(part in skip_dirs for part in p.parts):
                continue
            rel, folder = p.relative_to(root).as_posix(), p.parent.relative_to(root).as_posix()
            body = p.read_text(encoding="utf-8", errors="replace")
            fm, _ = _kgp.parse_yaml_frontmatter(body)
            title = str(fm.get("title") or p.stem).strip()
            with self.db._lock:
                existing = self.db._conn.execute("SELECT note_id FROM notes WHERE obsidian_rel_path = ? OR LOWER(title) = LOWER(?) LIMIT 1", (rel, title)).fetchone()
            nid = str(existing["note_id"]) if existing else (str(fm.get("note_id") or "").strip() or None)
            imported_ids.append(str(self.upsert_note(title, body, folder_path="" if folder == "." else folder, obsidian_rel_path=rel, note_id=nid)["note_id"]))
        return {"ok": True, "source_dir": str(root), "imported_count": len(imported_ids), "note_ids": imported_ids, "graph": self.rebuild_graph(scan_vault_md=False)}


__all__ = ["KGObsidianSyncMixin", "parse_obsidian_base", "parse_obsidian_canvas", "sync_obsidian_base", "sync_obsidian_canvas"]

"""Obsidian `.base` (YAML subset) and `.canvas` (JSON Canvas 1.0) bidirectional sync helpers (`ops/kg/_obsidian_formats.py`)."""

from __future__ import annotations

import contextlib
import copy
import hashlib
import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple, Union

from karius_academic_system.core.utils import nfc
from karius_academic_system.ops.kg import parser as _kgp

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


def _is_yaml_seq_line(text: str) -> bool:
    return text == "-" or text.startswith("- ")


def _has_nested_yaml_value(lines: List[Tuple[int, str]], idx: int, parent_indent: int) -> bool:
    return idx < len(lines) and (
        lines[idx][0] > parent_indent
        or (lines[idx][0] == parent_indent and _is_yaml_seq_line(lines[idx][1]))
    )


def _parse_yaml_seq(lines: List[Tuple[int, str]], idx: int, base_indent: int) -> Tuple[List[Any], int]:
    items: List[Any] = []
    n = len(lines)
    while idx < n and lines[idx][0] >= base_indent and _is_yaml_seq_line(lines[idx][1]):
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
    while idx < n and lines[idx][0] == base_indent and not _is_yaml_seq_line(lines[idx][1]):
        indent, text = lines[idx]
        kv = _split_yaml_kv(text)
        idx += 1
        if kv is not None:
            k, v_str = kv
            out[k], idx = (_parse_yaml_val(v_str), idx) if v_str else (_parse_yaml_node(lines, idx, lines[idx][0]) if _has_nested_yaml_value(lines, idx, indent) else (None, idx))
    return out, idx


def _parse_yaml_node(lines: List[Tuple[int, str]], idx: int, base_indent: int) -> Tuple[Any, int]:
    if idx >= len(lines):
        return {}, idx
    return _parse_yaml_seq(lines, idx, base_indent) if _is_yaml_seq_line(lines[idx][1]) else _parse_yaml_map(lines, idx, base_indent)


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
        with contextlib.suppress(OSError):
            if source.is_file():
                return source.read_text(encoding="utf-8", errors="replace")
        return ""
    raw_str = str(source or "")
    if "\n" not in raw_str and "\r" not in raw_str and raw_str.strip():
        p = Path(raw_str)
        with contextlib.suppress(OSError):
            if p.is_file():
                return p.read_text(encoding="utf-8", errors="replace")
    return raw_str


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
    kas_keys: Set[Tuple[str, str, str]] = set()
    exported: List[Dict[str, Any]] = []
    existing_keys: Set[Tuple[str, str, str]] = {
        (str(e.get("fromNode") or ""), str(e.get("toNode") or ""), nfc(str(e.get("label") or "")).strip().lower())
        for e in cur_edges
    }

    for kl in incoming_links:
        src_k, dst_k = str(kl.get("fromNode") or kl.get("source") or "").strip(), str(kl.get("toNode") or kl.get("target") or "").strip()
        src, dst = id_map.get(src_k, src_k), id_map.get(dst_k, dst_k)
        if src not in node_lookup or dst not in node_lookup or src == dst:
            continue
        lbl = str(kl.get("label") or kl.get("relation") or "").strip()
        edge_key = (src, dst, nfc(lbl).strip().lower())
        kas_keys.add(edge_key)
        if edge_key not in existing_keys:
            eobj: Dict[str, Any] = {"id": _canvas_hex_id(f"edge:{src}->{dst}:{lbl}", taken_ids), "fromNode": src, "toNode": dst, "toEnd": str(kl.get("toEnd") or "arrow")}
            if lbl:
                eobj["label"] = nfc(lbl)
            if col := str(kl.get("color") or "").strip():
                eobj["color"] = col
            cur_edges.append(eobj)
            existing_keys.add(edge_key)
            exported.append(eobj)

    imported = [
        {"id": str(ce.get("id") or ""), "fromNode": key[0], "toNode": key[1],
         "from_ref": str(node_lookup[key[0]].get("file") or node_lookup[key[0]].get("text") or node_lookup[key[0]].get("label") or key[0]),
         "to_ref": str(node_lookup[key[1]].get("file") or node_lookup[key[1]].get("text") or node_lookup[key[1]].get("label") or key[1]),
         "label": str(ce.get("label") or ""), "relation": str(ce.get("label") or "related"), "color": ce.get("color")}
        for ce in cur_edges
        if (key := (str(ce.get("fromNode") or ""), str(ce.get("toNode") or ""), nfc(str(ce.get("label") or "")).strip().lower()))[0] in node_lookup and key[1] in node_lookup and key not in kas_keys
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


__all__ = [
    "parse_obsidian_base",
    "parse_obsidian_canvas",
    "sync_obsidian_base",
    "sync_obsidian_canvas",
]

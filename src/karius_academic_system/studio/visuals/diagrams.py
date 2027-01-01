"""Pure-Python Mermaid + Standalone Vector SVG Academic Diagrams (`diagrams.py`).

Supports 7 academic diagram types (`flowchart`, `mindmap`, `timeline`, `knowledge_graph`,
`sequenceDiagram`, `erDiagram`, `gantt`) with Unicode width estimation (Vietnamese/CJK/Latin),
dual `paper`/`ink` themes, Okabe-Ito colorblind-safe accents, and optional Pillow PNG export.
"""

from __future__ import annotations

import math
from collections import deque
from pathlib import Path
from typing import Any, Dict, List, Mapping, Sequence, Tuple
from xml.sax.saxutils import escape as xml_escape

from karius_academic_system.studio.visuals._diagrams_mermaid import (
    BRANCH_COLORS,
    DIAGRAM_THEMES,
    EDGE_STYLES,
    FONT_STACK,
    SUPPORTED_DIAGRAM_TYPES,
    DiagramEdge,
    DiagramNode,
    DiagramSpec,
    _estimate_text_width,
    _node_box_size,
    _normalize_diagram_kind,
    _wrap_label,
    parse_mermaid_spec,
    render_diagram_mermaid,
    validate_mermaid_syntax,
)


def _svg_text(x: float, y: float, text: str, *, fill: str, size: float = 11.5, anchor: str = "middle", bold: bool = False) -> str:
    fw = ' font-weight="bold"' if bold else ""
    return f'<text x="{x:.1f}" y="{y:.1f}" fill="{fill}" font-family="{FONT_STACK}" font-size="{size:.1f}" text-anchor="{anchor}"{fw}>{xml_escape(text)}</text>'


def _svg_text_lines(x: float, y: float, lines: Sequence[str], *, fill: str, font_size: float = 13.0, bold: bool = False) -> str:
    lh, start_y, fw = font_size + 4.0, y - (len(lines) - 1) * (font_size + 4.0) / 2.0 + font_size * 0.35, (' font-weight="bold"' if bold else "")
    tspans = "".join(f'<tspan x="{x:.1f}" y="{start_y + i * lh:.1f}">{xml_escape(ln)}</tspan>' for i, ln in enumerate(lines))
    return f'<text fill="{fill}" font-family="{FONT_STACK}" font-size="{font_size:.1f}" text-anchor="middle"{fw}>{tspans}</text>'


def _svg_header(w: float, h: float, title: str, pal: Dict[str, str], extra_defs: str = "", desc: str = "") -> List[str]:
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" role="img" viewBox="0 0 {w:.0f} {h:.0f}" width="{w:.0f}" height="{h:.0f}">',
        f"<title>{xml_escape(title or 'KAS Academic Diagram')}</title><desc>{xml_escape(desc or title or 'KAS Academic Diagram')}</desc>",
        f'<defs><marker id="kas-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M 0 1 L 10 5 L 0 9 z" fill="{pal["edge"]}"/></marker>{extra_defs}</defs>',
        f'<rect width="{w:.0f}" height="{h:.0f}" fill="{pal["bg"]}"/>',
    ]
    return [*parts, _svg_text(w / 2.0, 30.0, title, fill=pal["fg"], size=17.0, bold=True)] if title else parts


def _flowchart_layers(nodes: Sequence[DiagramNode], edges: Sequence[DiagramEdge]) -> Dict[int, List[DiagramNode]]:
    indeg = {n.id: 0 for n in nodes}
    adj: Dict[str, List[str]] = {n.id: [] for n in nodes}
    for e in edges:
        if e.source in adj and e.target in indeg:
            adj[e.source].append(e.target)
            indeg[e.target] += 1
    q: deque[str] = deque([n.id for n in nodes if indeg[n.id] == 0] or [nodes[0].id])
    layer: Dict[str, int] = dict.fromkeys(q, 0)
    while q:
        u = q.popleft()
        for v in adj.get(u, []):
            if v not in layer or (layer[u] + 1 > layer[v] and layer[u] + 1 < len(nodes)):
                layer[v] = layer[u] + 1
                q.append(v)
    by_layer: Dict[int, List[DiagramNode]] = {}
    for n in nodes:
        by_layer.setdefault(layer.get(n.id, 0), []).append(n)
    return by_layer


def _flowchart_layout(by_layer: Dict[int, List[DiagramNode]], sizes: Dict[str, Tuple[float, float, List[str]]], is_td: bool, top_pad: float) -> Tuple[Dict[str, Tuple[float, float]], float, float]:
    pos: Dict[str, Tuple[float, float]] = {}
    if not is_td:
        cur_x, max_y = 40.0, top_pad + 80.0
        for lvl in sorted(by_layer):
            col = by_layer[lvl]
            col_w, cur_y = max(sizes[n.id][0] for n in col), top_pad
            for n in col:
                pos[n.id], cur_y = (cur_x + col_w / 2.0, cur_y + sizes[n.id][1] / 2.0), cur_y + sizes[n.id][1] + 34.0
            max_y, cur_x = max(max_y, cur_y + 10.0), cur_x + col_w + 72.0
        return pos, max(420.0, cur_x), max(200.0, max_y)
    cur_y, max_x = top_pad, 420.0
    for lvl in sorted(by_layer):
        row = by_layer[lvl]
        row_h, cur_x = max(sizes[n.id][1] for n in row), 40.0
        for n in row:
            pos[n.id], cur_x = (cur_x + sizes[n.id][0] / 2.0, cur_y + row_h / 2.0), cur_x + sizes[n.id][0] + 42.0
        max_x, cur_y = max(max_x, cur_x + 20.0), cur_y + row_h + 56.0
    return pos, max_x, max(220.0, cur_y)


def _dash_attr(dash: str) -> str:
    return f' stroke-dasharray="{dash}"' if dash else ""


def _render_flowchart_svg(spec: DiagramSpec, pal: Dict[str, str]) -> str:
    if not spec.nodes:
        return "\n".join([*_svg_header(420, 140, spec.title, pal), f'<text x="210" y="80" fill="{pal["muted"]}" font-family="{FONT_STACK}" font-size="13" text-anchor="middle">Empty diagram</text></svg>'])
    is_td = spec.direction.upper() in {"TD", "TB"}
    sizes = {n.id: _node_box_size(n.label) for n in spec.nodes}
    pos, total_w, total_h = _flowchart_layout(_flowchart_layers(spec.nodes, spec.edges), sizes, is_td, 58.0 if spec.title else 30.0)
    parts = _svg_header(total_w, total_h, spec.title, pal)
    for e in spec.edges:
        if e.source not in pos or e.target not in pos:
            continue
        (sx, sy), (tx, ty), (sw, sh, _), (tw, th, _) = pos[e.source], pos[e.target], sizes[e.source], sizes[e.target]
        x1, y1 = (sx, sy + sh / 2.0) if is_td else (sx + sw / 2.0, sy)
        x2, y2 = (tx, ty - th / 2.0) if is_td else (tx - tw / 2.0, ty)
        d = f"M {x1:.1f} {y1:.1f} C {x1:.1f} {(y1 + y2) / 2:.1f}, {x2:.1f} {(y1 + y2) / 2:.1f}, {x2:.1f} {y2:.1f}" if is_td else f"M {x1:.1f} {y1:.1f} C {(x1 + x2) / 2:.1f} {y1:.1f}, {(x1 + x2) / 2:.1f} {y2:.1f}, {x2:.1f} {y2:.1f}"
        parts.append(f'<path d="{d}" fill="none" stroke="{pal["edge"]}" stroke-width="1.8"{_dash_attr("6,3" if e.kind == "contradicts" else "")} marker-end="url(#kas-arrow)"/>')
        if e.label:
            mx, my, lw = (x1 + x2) / 2.0, (y1 + y2) / 2.0 - 6.0, _estimate_text_width(e.label, 11.0) + 10.0
            parts.extend([f'<rect x="{mx - lw / 2:.1f}" y="{my - 11:.1f}" width="{lw:.1f}" height="16" rx="4" fill="{pal["badge_bg"]}"/>', f'<text x="{mx:.1f}" y="{my + 1:.1f}" fill="{pal["muted"]}" font-family="{FONT_STACK}" font-size="11" text-anchor="middle">{xml_escape(e.label)}</text>'])
    for n in spec.nodes:
        (cx, cy), (w, h, lines) = pos[n.id], sizes[n.id]
        rx = "16" if n.shape == "rounded" else "6"
        parts.extend([f'<rect x="{cx - w / 2:.1f}" y="{cy - h / 2:.1f}" width="{w:.1f}" height="{h:.1f}" rx="{rx}" fill="{pal["node_fill"]}" stroke="{pal["node_stroke"]}" stroke-width="1.6"/>', _svg_text_lines(cx, cy, lines, fill=pal["fg"])])
    return "\n".join([*parts, "</svg>"])


def _render_mindmap_svg(spec: DiagramSpec, pal: Dict[str, str]) -> str:
    node_map = {n.id: n for n in spec.nodes}
    children: Dict[str, List[str]] = {n.id: [] for n in spec.nodes}
    targets = {e.target for e in spec.edges}
    for e in spec.edges:
        if e.source in children and e.target in node_map:
            children[e.source].append(e.target)
    root_id = next((n.id for n in spec.nodes if n.id not in targets), spec.nodes[0].id)
    lvl1, sizes = children.get(root_id, []), {n.id: _node_box_size(n.label, font_size=12.5, min_w=96.0, max_w=190.0) for n in spec.nodes}

    def subtree_h(nid: str, seen: set[str]) -> float:
        seen.add(nid)
        kids = [k for k in children.get(nid, []) if k not in seen]
        return max(sizes[nid][1] + 18.0, sum(subtree_h(k, seen) for k in kids)) if kids else sizes[nid][1] + 18.0

    right_ids, left_ids, total_w = lvl1[::2], lvl1[1::2], 940.0
    total_h = max(260.0, max(sum(subtree_h(k, {root_id}) for k in right_ids) or 90.0, sum(subtree_h(k, {root_id}) for k in left_ids) or 90.0) + 110.0)
    cx, cy = total_w / 2.0, total_h / 2.0 + (15.0 if spec.title else 0.0)
    pos, bcol = {root_id: (cx, cy)}, {root_id: pal["root_stroke"]}
    for ids, sign in ((right_ids, 1.0), (left_ids, -1.0)):
        cur_y = cy - sum(subtree_h(k, {root_id}) for k in ids) / 2.0
        for idx, bid in enumerate(ids):
            col, sh = BRANCH_COLORS[idx % len(BRANCH_COLORS)], subtree_h(bid, {root_id})
            bx, by = cx + sign * 210.0, cur_y + sh / 2.0
            pos[bid], bcol[bid], ky = (bx, by), col, cur_y
            for kid in [k for k in children.get(bid, []) if k not in pos]:
                kh = sizes[kid][1] + 16.0
                pos[kid], bcol[kid], ky = (bx + sign * 195.0, ky + kh / 2.0), col, ky + kh
            cur_y += sh
    parts = _svg_header(total_w, total_h, spec.title, pal)
    for e in spec.edges:
        if e.source in pos and e.target in pos:
            (x1, y1), (x2, y2) = pos[e.source], pos[e.target]
            mx = (x1 + x2) / 2.0
            parts.append(f'<path d="M {x1:.1f} {y1:.1f} C {mx:.1f} {y1:.1f}, {mx:.1f} {y2:.1f}, {x2:.1f} {y2:.1f}" fill="none" stroke="{bcol.get(e.target, pal["edge"])}" stroke-width="2.0"/>')
    for nid, (nx, ny) in pos.items():
        w, h, lines, is_root = *sizes[nid], nid == root_id
        parts.extend([f'<rect x="{nx - w / 2:.1f}" y="{ny - h / 2:.1f}" width="{w:.1f}" height="{h:.1f}" rx="14" fill="{pal["root_fill"] if is_root else pal["node_fill"]}" stroke="{bcol.get(nid, pal["node_stroke"])}" stroke-width="{2.2 if is_root else 1.5}"/>', _svg_text_lines(nx, ny, lines, fill=pal["fg"], font_size=13.5 if is_root else 12.0, bold=is_root)])
    return "\n".join([*parts, "</svg>"])


def _render_timeline_svg(spec: DiagramSpec, pal: Dict[str, str]) -> str:
    n = len(spec.nodes)
    step = max(165.0, min(220.0, 920.0 / max(1, n)))
    total_w, total_h, axis_y = max(560.0, step * n + 100.0), 340.0, 185.0
    parts = [*_svg_header(total_w, total_h, spec.title, pal), f'<line x1="50" y1="{axis_y:.1f}" x2="{total_w - 50:.1f}" y2="{axis_y:.1f}" stroke="{pal["axis"]}" stroke-width="2.5"/>']
    for i, node in enumerate(spec.nodes):
        cx, above, col = 50.0 + step * (i + 0.5), i % 2 == 0, BRANCH_COLORS[i % len(BRANCH_COLORS)]
        period, (w, h, lines) = str(node.meta.get("date") or node.group or f"T{i + 1}"), _node_box_size(node.label, font_size=12.0, min_w=120.0, max_w=step - 16.0)
        card_y = axis_y - 44.0 - h if above else axis_y + 44.0
        parts.extend([f'<line x1="{cx:.1f}" y1="{axis_y:.1f}" x2="{cx:.1f}" y2="{card_y + h if above else card_y:.1f}" stroke="{col}" stroke-width="1.6"/>', f'<circle cx="{cx:.1f}" cy="{axis_y:.1f}" r="7" fill="{col}" stroke="{pal["bg"]}" stroke-width="2"/>', _svg_text(cx, axis_y + 24.0 if above else axis_y - 14.0, period, fill=pal["fg"], bold=True), f'<rect x="{cx - w / 2:.1f}" y="{card_y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="8" fill="{pal["card_fill"]}" stroke="{col}" stroke-width="1.5"/>', _svg_text_lines(cx, card_y + h / 2.0, lines, fill=pal["fg"], font_size=12.0)])
    return "\n".join([*parts, "</svg>"])


def _render_knowledge_graph_svg(spec: DiagramSpec, pal: Dict[str, str]) -> str:
    total_w, total_h, cx, cy = 880.0, 560.0, 440.0, 265.0
    ordered = sorted(spec.nodes, key=lambda n: (n.group, n.id))
    g_idx = {g: i for i, g in enumerate(sorted({n.group for n in ordered}))}
    pos = {n.id: (cx + 300.0 * math.cos(2.0 * math.pi * i / len(ordered) - math.pi / 2.0), cy + 175.0 * math.sin(2.0 * math.pi * i / len(ordered) - math.pi / 2.0)) for i, n in enumerate(ordered)}
    extra_defs = "".join(f'<marker id="kg-arrow-{k}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M 0 1 L 10 5 L 0 9 z" fill="{col}"/></marker>' for k, (col, _, _) in EDGE_STYLES.items())
    parts, sizes, used_kinds = _svg_header(total_w, total_h, spec.title, pal, extra_defs=extra_defs), {n.id: _node_box_size(n.label, font_size=12.0, min_w=96.0, max_w=168.0) for n in ordered}, []
    for e in spec.edges:
        if e.source not in pos or e.target not in pos:
            continue
        k = e.kind if e.kind in EDGE_STYLES else "default"
        if k not in used_kinds:
            used_kinds.append(k)
        (col, dash, _), (x1, y1), (x2, y2) = EDGE_STYLES[k], pos[e.source], pos[e.target]
        dist = math.hypot(x2 - x1, y2 - y1) or 1.0
        ux, uy = (x2 - x1) / dist, (y2 - y1) / dist
        sx, sy, tx, ty = x1 + ux * 46.0, y1 + uy * 24.0, x2 - ux * 46.0, y2 - uy * 24.0
        parts.append(f'<line x1="{sx:.1f}" y1="{sy:.1f}" x2="{tx:.1f}" y2="{ty:.1f}" stroke="{col}" stroke-width="{max(1.2, min(4.0, 1.2 + float(e.weight) * 0.6)):.1f}"{_dash_attr(dash)} marker-end="url(#kg-arrow-{k})"/>')
        if elbl := (e.label or (k if k != "default" else "")):
            parts.append(_svg_text((sx + tx) / 2.0, (sy + ty) / 2.0 - 5.0, elbl, fill=col, size=10.5))
    for n in ordered:
        (nx, ny), (w, h, lines) = pos[n.id], sizes[n.id]
        stroke = BRANCH_COLORS[g_idx[n.group] % len(BRANCH_COLORS)] if n.group else pal["node_stroke"]
        parts.extend([f'<rect x="{nx - w / 2:.1f}" y="{ny - h / 2:.1f}" width="{w:.1f}" height="{h:.1f}" rx="12" fill="{pal["node_fill"]}" stroke="{stroke}" stroke-width="1.8"/>', _svg_text_lines(nx, ny, lines, fill=pal["fg"], font_size=12.0)])
    lx, ly = 110.0, total_h - 32.0
    parts.append(_svg_text(48.0, ly, "Legend:", fill=pal["muted"], anchor="start", bold=True))
    for k in (used_kinds or ["cites", "supports", "contradicts", "part_of", "annotates"]):
        col, dash, lbl = EDGE_STYLES[k]
        parts.extend([f'<line x1="{lx:.1f}" y1="{ly - 4:.1f}" x2="{lx + 24:.1f}" y2="{ly - 4:.1f}" stroke="{col}" stroke-width="2.2"{_dash_attr(dash)}/>', _svg_text(lx + 30.0, ly, lbl, fill=pal["fg"], size=11.0, anchor="start")])
        lx += 56.0 + _estimate_text_width(lbl, 11.0)
    return "\n".join([*parts, "</svg>"])


def _render_sequence_svg(spec: DiagramSpec, pal: Dict[str, str]) -> str:
    col_w, top_y, msg_h, header_h = max(145.0, min(200.0, 820.0 / max(1, len(spec.nodes)))), 58.0 if spec.title else 28.0, 46.0, 40.0
    total_w, total_h = max(460.0, col_w * len(spec.nodes) + 60.0), max(240.0, top_y + header_h + max(1, len(spec.edges)) * msg_h + 64.0)
    parts, px = _svg_header(total_w, total_h, spec.title, pal, desc=f"Sequence diagram ({len(spec.nodes)} participants, {len(spec.edges)} messages)"), {}
    for i, n in enumerate(spec.nodes):
        cx, col = 30.0 + col_w * (i + 0.5), BRANCH_COLORS[i % len(BRANCH_COLORS)]
        px[n.id], bw = cx, min(col_w - 16.0, max(100.0, _estimate_text_width(n.label, 12.5) + 24.0))
        parts.extend([f'<line x1="{cx:.1f}" y1="{top_y + header_h:.1f}" x2="{cx:.1f}" y2="{total_h - 24:.1f}" stroke="{pal["muted"]}" stroke-width="1.4" stroke-dasharray="5,4"/>', f'<rect x="{cx - bw / 2:.1f}" y="{top_y:.1f}" width="{bw:.1f}" height="{header_h:.1f}" rx="6" fill="{pal["node_fill"]}" stroke="{col}" stroke-width="1.8"/>', _svg_text_lines(cx, top_y + header_h / 2.0, [n.label], fill=pal["fg"], font_size=12.5, bold=True)])
    for i, e in enumerate(spec.edges):
        if e.source not in px or e.target not in px:
            continue
        x1, x2, y = px[e.source], px[e.target], top_y + header_h + 32.0 + i * msg_h
        dash = _dash_attr("6,3" if e.kind in {"async", "reply", "dashed"} else "")
        parts.append(f'<path d="M {x1:.1f} {y - 8:.1f} H {x1 + 36:.1f} V {y + 10:.1f} H {x1:.1f}" fill="none" stroke="{pal["edge"]}" stroke-width="1.6"{dash} marker-end="url(#kas-arrow)"/>' if abs(x1 - x2) < 1.0 else f'<line x1="{x1:.1f}" y1="{y:.1f}" x2="{x2:.1f}" y2="{y:.1f}" stroke="{pal["edge"]}" stroke-width="1.6"{dash} marker-end="url(#kas-arrow)"/>')
        if e.label:
            parts.append(_svg_text((x1 + x2) / 2.0, y - 7.0, e.label, fill=pal["fg"]))
    return "\n".join([*parts, "</svg>"])


def _render_er_svg(spec: DiagramSpec, pal: Dict[str, str]) -> str:
    cols = max(1, min(3, math.ceil(math.sqrt(len(spec.nodes)))))
    rows, card_w, gap_x, gap_y, top_y = math.ceil(len(spec.nodes) / cols), 220.0, 74.0, 62.0, 60.0 if spec.title else 30.0
    heights = [48.0 + max(1, len(n.meta.get("attributes") or [])) * 19.0 for n in spec.nodes]
    row_h = max(heights, default=84.0)
    total_w, total_h = max(520.0, 96.0 + cols * card_w + (cols - 1) * gap_x), max(240.0, top_y + rows * row_h + (rows - 1) * gap_y + 40.0)
    parts = _svg_header(total_w, total_h, spec.title, pal, desc=f"ER diagram ({len(spec.nodes)} entities, {len(spec.edges)} relations)")
    centers = {n.id: (48.0 + (i % cols) * (card_w + gap_x) + card_w / 2.0, top_y + (i // cols) * (row_h + gap_y) + heights[i] / 2.0) for i, n in enumerate(spec.nodes)}
    for e in spec.edges:
        if e.source in centers and e.target in centers:
            (x1, y1), (x2, y2) = centers[e.source], centers[e.target]
            lbl = f"{e.kind} {e.label}".strip() if "--" in e.kind else (e.label or "relates")
            parts.extend([f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" stroke="{pal["edge"]}" stroke-width="1.8"/>', _svg_text((x1 + x2) / 2.0, (y1 + y2) / 2.0 - 6.0, lbl, fill=pal["muted"], size=11.0)])
    for i, n in enumerate(spec.nodes):
        r, c = divmod(i, cols)
        x, y, h, col = 48.0 + c * (card_w + gap_x), top_y + r * (row_h + gap_y), heights[i], BRANCH_COLORS[i % len(BRANCH_COLORS)]
        parts.extend([f'<rect x="{x:.1f}" y="{y:.1f}" width="{card_w:.1f}" height="{h:.1f}" rx="6" fill="{pal["card_fill"]}" stroke="{col}" stroke-width="1.8"/>', f'<rect x="{x:.1f}" y="{y:.1f}" width="{card_w:.1f}" height="30" rx="6" fill="{col}"/>', _svg_text(x + card_w / 2.0, y + 20.0, n.label, fill="#FFFFFF", size=12.5, bold=True), *(_svg_text(x + 12.0, y + 49.0 + ai * 19.0, str(attr), fill=pal["fg"], anchor="start") for ai, attr in enumerate(n.meta.get("attributes") or ["id (PK)"]))])
    return "\n".join([*parts, "</svg>"])


def _render_gantt_svg(spec: DiagramSpec, pal: Dict[str, str]) -> str:
    ml, mr, top_y, row_h = 200.0, 44.0, 62.0 if spec.title else 34.0, 36.0
    spans = [(float(n.meta.get("start", i * 3)), float(n.meta.get("start", i * 3)) + max(1.0, float(n.meta.get("duration", 4)))) for i, n in enumerate(spec.nodes)]
    max_t, total_w, total_h = max((e for _, e in spans), default=10.0), 880.0, max(220.0, top_y + len(spec.nodes) * row_h + 52.0)
    pw = total_w - ml - mr
    parts = _svg_header(total_w, total_h, spec.title, pal, desc=f"Gantt schedule ({len(spec.nodes)} tasks)")
    sec_colors: Dict[str, str] = {}
    for tick in range(6):
        tx = ml + (tick / 5.0) * pw
        parts.extend([f'<line x1="{tx:.1f}" y1="{top_y:.1f}" x2="{tx:.1f}" y2="{top_y + len(spec.nodes) * row_h:.1f}" stroke="{pal["muted"]}" stroke-opacity="0.3" stroke-dasharray="3,3"/>', _svg_text(tx, top_y + len(spec.nodes) * row_h + 18.0, f"T{int(round(max_t * tick / 5.0))}", fill=pal["muted"], size=11.0)])
    for i, n in enumerate(spec.nodes):
        col, (st, end) = sec_colors.setdefault(n.group or "Tasks", BRANCH_COLORS[len(sec_colors) % len(BRANCH_COLORS)]), spans[i]
        by, bx, bw = top_y + i * row_h + 6.0, ml + (st / max_t) * pw, max(16.0, ((end - st) / max_t) * pw)
        parts.extend([_svg_text(ml - 10.0, by + 16.0, n.label, fill=pal["fg"], size=12.0, anchor="end"), f'<rect x="{bx:.1f}" y="{by:.1f}" width="{bw:.1f}" height="22" rx="4" fill="{col}"/>'])
    return "\n".join([*parts, "</svg>"])


def render_diagram_svg(spec: DiagramSpec) -> str:
    """Render a standalone valid SVG XML diagram for any supported `DiagramSpec`."""
    pal = DIAGRAM_THEMES.get(spec.theme, DIAGRAM_THEMES["paper"])
    if not spec.nodes:
        return _render_flowchart_svg(spec, pal)
    renderers = {"mindmap": _render_mindmap_svg, "timeline": _render_timeline_svg, "knowledge_graph": _render_knowledge_graph_svg, "sequenceDiagram": _render_sequence_svg, "erDiagram": _render_er_svg, "gantt": _render_gantt_svg}
    return renderers.get(_normalize_diagram_kind(spec.kind), _render_flowchart_svg)(spec, pal)


def _coerce_spec(spec: DiagramSpec | Mapping[str, Any] | str) -> DiagramSpec:
    return spec if isinstance(spec, DiagramSpec) else (parse_mermaid_spec(spec) if isinstance(spec, str) else DiagramSpec.from_dict(spec))


def render_diagram(spec: DiagramSpec | Mapping[str, Any] | str) -> Dict[str, str]:
    """Return dual output (`mermaid` source + standalone `svg` XML) for a diagram spec."""
    dspec = _coerce_spec(spec)
    return {"kind": dspec.kind, "title": dspec.title, "theme": dspec.theme, "mermaid": render_diagram_mermaid(dspec), "svg": render_diagram_svg(dspec)}


def _rasterize_diagram_png(spec: DiagramSpec, out_path: Path) -> Tuple[int, int]:
    try:
        from PIL import Image, ImageDraw
    except ImportError as exc:
        raise RuntimeError("Pillow is required for PNG diagram export (pip install Pillow).") from exc
    pal, w, h, n = DIAGRAM_THEMES.get(spec.theme, DIAGRAM_THEMES["paper"]), 900, 520, max(1, len(spec.nodes))
    img = Image.new("RGB", (w, h), pal["bg"])
    draw = ImageDraw.Draw(img)
    if spec.title:
        draw.text((24, 16), spec.title, fill=pal["fg"])
    coords = {nd.id: (int(w / 2 + 280 * math.cos(2 * math.pi * i / n - math.pi / 2)), int(h / 2 + 150 * math.sin(2 * math.pi * i / n - math.pi / 2))) if n > 1 else (w // 2, h // 2) for i, nd in enumerate(spec.nodes)}
    for e in spec.edges:
        if e.source in coords and e.target in coords:
            draw.line([coords[e.source], coords[e.target]], fill=EDGE_STYLES.get(e.kind, EDGE_STYLES["default"])[0], width=2)
    for nd in spec.nodes:
        nx, ny = coords[nd.id]
        draw.rounded_rectangle([nx - 68, ny - 20, nx + 68, ny + 20], radius=8, fill=pal["node_fill"], outline=pal["node_stroke"], width=2)
        draw.text((nx - 58, ny - 7), nd.label[:18], fill=pal["fg"])
    img.save(out_path, format="PNG")
    return w, h


def export_diagram(spec: DiagramSpec | Mapping[str, Any] | str, output_path: Path, *, fmt: str = "svg") -> Dict[str, Any]:
    """Export a diagram to `svg`, `mmd`/`mermaid`, or optional `png` via Pillow."""
    dspec, out, f = _coerce_spec(spec), Path(output_path), fmt.lower().strip()
    out.parent.mkdir(parents=True, exist_ok=True)
    if f in {"svg", "mmd", "mermaid"}:
        out.write_text(render_diagram_svg(dspec) if f == "svg" else render_diagram_mermaid(dspec), encoding="utf-8")
        return {"path": str(out), "format": "svg" if f == "svg" else "mermaid", "kind": dspec.kind, "bytes": out.stat().st_size}
    if f == "png":
        w, h = _rasterize_diagram_png(dspec, out)
        return {"path": str(out), "format": "png", "kind": dspec.kind, "width": w, "height": h, "bytes": out.stat().st_size}
    raise ValueError(f"Unsupported diagram export format: {fmt!r}")


__all__ = [
    "BRANCH_COLORS", "DIAGRAM_THEMES", "EDGE_STYLES", "FONT_STACK", "SUPPORTED_DIAGRAM_TYPES",
    "DiagramEdge", "DiagramNode", "DiagramSpec", "_estimate_text_width", "_node_box_size",
    "_wrap_label", "export_diagram", "parse_mermaid_spec", "render_diagram",
    "render_diagram_mermaid", "render_diagram_svg", "validate_mermaid_syntax",
]

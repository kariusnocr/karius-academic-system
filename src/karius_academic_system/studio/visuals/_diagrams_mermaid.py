"""Diagram Data Model, Mermaid Parser/Validator & Mermaid Emitter (`_diagrams_mermaid.py`, L3)."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any, Dict, List, Mapping, Optional, Tuple

FONT_STACK = "'DejaVu Sans', 'Segoe UI', 'Noto Sans', Arial, sans-serif"
SUPPORTED_DIAGRAM_TYPES: Tuple[str, ...] = ("flowchart", "mindmap", "timeline", "knowledge_graph", "sequenceDiagram", "erDiagram", "gantt")
_DIAGRAM_KIND_ALIASES: Dict[str, str] = {
    "flowchart": "flowchart", "graph": "flowchart", "mindmap": "mindmap", "timeline": "timeline",
    "knowledge_graph": "knowledge_graph", "kg": "knowledge_graph", "sequencediagram": "sequenceDiagram",
    "sequence": "sequenceDiagram", "erdiagram": "erDiagram", "er": "erDiagram", "gantt": "gantt",
}
DIAGRAM_THEMES: Dict[str, Dict[str, str]] = {
    "paper": {"bg": "#FFFFFF", "fg": "#0F172A", "muted": "#475569", "node_fill": "#F8FAFC", "node_stroke": "#334155", "root_fill": "#EFF6FF", "root_stroke": "#0072B2", "edge": "#475569", "badge_bg": "#FFFFFF", "card_fill": "#F8FAFC", "axis": "#334155"},
    "ink": {"bg": "#0F172A", "fg": "#F1F5F9", "muted": "#CBD5E1", "node_fill": "#1E293B", "node_stroke": "#94A3B8", "root_fill": "#1E3A8A", "root_stroke": "#56B4E9", "edge": "#94A3B8", "badge_bg": "#0F172A", "card_fill": "#1E293B", "axis": "#94A3B8"},
}
EDGE_STYLES: Dict[str, Tuple[str, str, str]] = {
    "cites": ("#0072B2", "", "cites"), "supports": ("#009E73", "", "supports"), "contradicts": ("#D55E00", "6,3", "contradicts"),
    "part_of": ("#CC79A7", "", "part_of"), "annotates": ("#E69F00", "3,3", "annotates"), "default": ("#475569", "", "related"),
}
BRANCH_COLORS = ("#0072B2", "#009E73", "#E69F00", "#CC79A7", "#D55E00", "#56B4E9")
_UNQUOTED_BRACKET_RE = re.compile(r"([A-Za-z0-9_]+)\[([^\"\]\n]+)\]")
_BROKEN_ARROW_RE = re.compile(r"(?:^|\s)(?:->|<-|-->\s*$|^\s*-->|==>\s*$)")
_SEQ_MSG_RE = re.compile(r"^([A-Za-z0-9_\-]+?)\s*(-->>|->>|-->|->|--x|-x)\s*([A-Za-z0-9_\-]+)\s*:\s*(.*)$")
_ER_REL_RE = re.compile(r"^([A-Za-z0-9_\-]+)\s+([|o}][|o{](?:--|\.\.)[|o}][|o{])\s+([A-Za-z0-9_\-]+)\s*:\s*(.*)$")


def _normalize_diagram_kind(kind: str) -> str:
    return _DIAGRAM_KIND_ALIASES.get(str(kind or "flowchart").strip().lower(), str(kind or "flowchart").strip())


@dataclass
class DiagramNode:
    id: str
    label: str
    group: str = ""
    shape: str = "rect"
    meta: Dict[str, Any] = field(default_factory=dict)


@dataclass
class DiagramEdge:
    source: str
    target: str
    label: str = ""
    kind: str = "default"
    weight: float = 1.0


@dataclass
class DiagramSpec:
    kind: str = "flowchart"
    title: str = ""
    direction: str = "LR"
    nodes: List[DiagramNode] = field(default_factory=list)
    edges: List[DiagramEdge] = field(default_factory=list)
    theme: str = "paper"

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> DiagramSpec:
        nodes = [n if isinstance(n, DiagramNode) else DiagramNode(id=str(n.get("id") or f"n{i + 1}"), label=str(n.get("label") or n.get("id") or f"Node {i + 1}"), group=str(n.get("group") or ""), shape=str(n.get("shape") or "rect"), meta=dict(n.get("meta") or {})) for i, n in enumerate(data.get("nodes") or [])]
        edges = [e if isinstance(e, DiagramEdge) else DiagramEdge(source=str(e.get("source") or ""), target=str(e.get("target") or ""), label=str(e.get("label") or ""), kind=str(e.get("kind") or "default"), weight=float(e.get("weight") or 1.0)) for e in (data.get("edges") or [])]
        return cls(kind=_normalize_diagram_kind(str(data.get("kind") or "flowchart")), title=str(data.get("title") or ""), direction=str(data.get("direction") or "LR").upper(), nodes=nodes, edges=edges, theme=str(data.get("theme") or "paper").lower())


def _estimate_text_width(text: str, font_size: float = 13.0) -> float:
    return sum(0.0 if unicodedata.combining(c) else (font_size if unicodedata.east_asian_width(c) in {"W", "F"} else (0.36 * font_size if c in "il1.,:;'|! " else (0.80 * font_size if c in "WMmw@" else 0.58 * font_size))) for c in text)


def _wrap_label(text: str, max_width: float = 180.0, font_size: float = 13.0) -> List[str]:
    words = text.split()
    if not words:
        return [""]
    lines, cur = [], words[0]
    for w in words[1:]:
        if _estimate_text_width(f"{cur} {w}", font_size) <= max_width:
            cur = f"{cur} {w}"
        else:
            lines.append(cur)
            cur = w
    return [*lines, cur]


def _node_box_size(label: str, font_size: float = 13.0, min_w: float = 110.0, max_w: float = 220.0) -> Tuple[float, float, List[str]]:
    lines = _wrap_label(label, max_width=max_w - 24.0, font_size=font_size)
    return max(min_w, min(max_w, max((_estimate_text_width(ln, font_size) for ln in lines), default=40.0) + 28.0)), max(42.0, len(lines) * (font_size + 5.0) + 18.0), lines


def _detect_mermaid_kind(head: str) -> str:
    if re.match(r"^(?:flowchart|graph)\s+(?:LR|TD|TB|RL|BT)\b", head, re.IGNORECASE):
        return "flowchart"
    return next((k for p, k in (("mindmap", "mindmap"), ("timeline", "timeline"), ("sequencediagram", "sequenceDiagram"), ("erdiagram", "erDiagram"), ("gantt", "gantt")) if head.lower().startswith(p)), "unknown")


def _validate_flowchart_line(idx: int, s: str) -> List[str]:
    errs = [f"Line {idx}: unquoted parentheses/brackets in node label {m.group(0)!r}; wrap label in double quotes" for m in _UNQUOTED_BRACKET_RE.finditer(s) if any(ch in m.group(2) for ch in "()[]{}")]
    if _BROKEN_ARROW_RE.search(s) and "-->" not in s.replace("->", ""):
        errs.append(f"Line {idx}: broken or incomplete arrow syntax in {s!r}")
    elif re.search(r"(?:-->|-.->|==>)\s*$", s) or re.match(r"^(?:-->|-.->|==>)", s):
        errs.append(f"Line {idx}: dangling arrow missing source or target in {s!r}")
    if s.count('"') % 2 != 0:
        errs.append(f"Line {idx}: unbalanced double quotes in {s!r}")
    return errs


def validate_mermaid_syntax(mermaid_src: str) -> Dict[str, Any]:
    """Validate Mermaid diagram syntax across all supported diagram kinds."""
    lines = [ln.rstrip() for ln in (mermaid_src or "").replace("\r\n", "\n").split("\n") if ln.strip() and not ln.strip().startswith("%%")]
    if not lines:
        return {"valid": False, "kind": "unknown", "errors": ["Empty Mermaid source"], "warnings": [], "node_count": 0, "edge_count": 0}
    head = lines[0].strip()
    kind = _detect_mermaid_kind(head)
    errors: List[str] = [f"Unsupported or invalid Mermaid header on line 1: {head!r}"] if kind == "unknown" else []
    if kind == "flowchart":
        for idx, ln in enumerate(lines[1:], start=2):
            errors.extend(_validate_flowchart_line(idx, ln.strip()))
    elif kind == "erDiagram" and sum(ln.count("{") - ln.count("}") for ln in lines[1:] if not _ER_REL_RE.match(ln.strip())) != 0:
        errors.append("Unbalanced curly braces in erDiagram entity block")
    spec = parse_mermaid_spec(mermaid_src) if kind != "unknown" else DiagramSpec(kind=kind)
    if not spec.nodes:
        errors.append("Diagram contains no nodes")
    return {"valid": not errors, "kind": kind, "errors": errors, "warnings": [], "node_count": len(spec.nodes), "edge_count": len(spec.edges)}


def _parse_node_token(tok: str) -> Tuple[str, Optional[str], str]:
    s = tok.strip()
    pats = ((r'^([A-Za-z0-9_\-]+)\["([^"]+)"\]$', "rect"), (r"^([A-Za-z0-9_\-]+)\[([^\]]+)\]$", "rect"), (r'^([A-Za-z0-9_\-]+)\("([^"]+)"\)$', "rounded"), (r"^([A-Za-z0-9_\-]+)\(([^)]+)\)$", "rounded"), (r'^([A-Za-z0-9_\-]+)\{"([^"]+)"\}$', "diamond"), (r"^([A-Za-z0-9_\-]+)\{([^}]+)\}$", "diamond"))
    for pat, shape in pats:
        if m := re.match(pat, s):
            return m.group(1), m.group(2).strip(), shape
    if m_id := re.match(r"^([A-Za-z0-9_\-]+)$", s):
        return m_id.group(1), None, "rect"
    return re.sub(r"[^A-Za-z0-9_]", "_", s)[:24] or "node", s.strip('"'), "rect"


def _parse_flowchart_mermaid(lines: List[str], direction: str, title: str, theme: str) -> DiagramSpec:
    nodes, edges, arrow_re = {}, [], re.compile(r"^(.*?)\s*(-->|-.->|==>)\s*(?:\|\"?([^|\"]+)\"?\|\s*)?(.*)$")

    def ensure(tok: str) -> str:
        nid, lbl, shape = _parse_node_token(tok)
        if nid not in nodes:
            nodes[nid] = DiagramNode(id=nid, label=lbl or nid, shape=shape)
        elif lbl and nodes[nid].label == nid:
            nodes[nid].label, nodes[nid].shape = lbl, shape
        return nid

    for ln in lines[1:]:
        s = ln.strip()
        if not s or s.startswith(("classDef ", "class ", "style ", "subgraph ", "end")):
            continue
        if (m := arrow_re.match(s)) and m.group(1).strip() and m.group(4).strip():
            src, dst, lbl = ensure(m.group(1)), ensure(m.group(4)), (m.group(3) or "").strip()
            edges.append(DiagramEdge(source=src, target=dst, label=lbl, kind=lbl.lower() if lbl.lower() in EDGE_STYLES else ("contradicts" if m.group(2) == "-.->" else "default")))
        elif not re.search(r"(-->|-.->|==>)", s):
            ensure(s)
    return DiagramSpec(kind="flowchart", title=title, direction=direction, nodes=list(nodes.values()), edges=edges, theme=theme)


def _parse_mindmap_mermaid(raw_lines: List[str], title: str, theme: str) -> DiagramSpec:
    nodes: List[DiagramNode] = []
    edges: List[DiagramEdge] = []
    stack: List[Tuple[int, str]] = []
    for raw in raw_lines[1:]:
        if not raw.strip() or raw.strip().startswith("%%"):
            continue
        indent, nid = len(raw) - len(raw.lstrip(" \t")), f"m{len(nodes) + 1}"
        nodes.append(DiagramNode(id=nid, label=raw.strip().strip('()[]"'), shape="rounded"))
        while stack and stack[-1][0] >= indent:
            stack.pop()
        if stack:
            edges.append(DiagramEdge(source=stack[-1][1], target=nid))
        stack.append((indent, nid))
    return DiagramSpec(kind="mindmap", title=title, direction="LR", nodes=nodes, edges=edges, theme=theme)


def _parse_timeline_mermaid(raw_lines: List[str], title: str, theme: str) -> DiagramSpec:
    nodes: List[DiagramNode] = []
    edges: List[DiagramEdge] = []
    inferred_title = title
    for raw in raw_lines[1:]:
        s = raw.strip()
        if s.lower().startswith("title "):
            inferred_title = inferred_title or s[6:].strip()
        elif ":" in s and not s.startswith("%%") and not s.lower().startswith("section "):
            period, desc = (p.strip() for p in s.split(":", 1))
            nid = f"t{len(nodes) + 1}"
            nodes.append(DiagramNode(id=nid, label=desc, group=period, meta={"date": period}))
            if len(nodes) > 1:
                edges.append(DiagramEdge(source=nodes[-2].id, target=nid))
    return DiagramSpec(kind="timeline", title=inferred_title, direction="LR", nodes=nodes, edges=edges, theme=theme)


def _parse_sequence_mermaid(raw_lines: List[str], title: str, theme: str) -> DiagramSpec:
    nodes: Dict[str, DiagramNode] = {}
    edges: List[DiagramEdge] = []
    for raw in raw_lines[1:]:
        s = raw.strip()
        if not s or s.startswith(("%%", "Note ", "alt ", "else", "end", "loop ", "opt ")):
            continue
        if m_p := re.match(r"^(?:participant|actor)\s+([A-Za-z0-9_\-]+)(?:\s+as\s+(.+))?$", s, re.IGNORECASE):
            nodes[m_p.group(1)] = DiagramNode(id=m_p.group(1), label=(m_p.group(2) or m_p.group(1)).strip())
        elif m_e := _SEQ_MSG_RE.match(s):
            src, arrow, dst, msg = m_e.group(1), m_e.group(2), m_e.group(3), m_e.group(4).strip()
            nodes.setdefault(src, DiagramNode(id=src, label=src))
            nodes.setdefault(dst, DiagramNode(id=dst, label=dst))
            edges.append(DiagramEdge(source=src, target=dst, label=msg, kind="async" if arrow.startswith("--") else "sync"))
    return DiagramSpec(kind="sequenceDiagram", title=title, nodes=list(nodes.values()), edges=edges, theme=theme)


def _parse_er_mermaid(raw_lines: List[str], title: str, theme: str) -> DiagramSpec:
    nodes: Dict[str, DiagramNode] = {}
    edges: List[DiagramEdge] = []
    cur_ent: Optional[str] = None
    for raw in raw_lines[1:]:
        s = raw.strip()
        if not s or s.startswith("%%"):
            continue
        if cur_ent is not None:
            if s.startswith("}"):
                cur_ent = None
            else:
                nodes[cur_ent].meta.setdefault("attributes", []).append(s)
        elif m_blk := re.match(r"^([A-Za-z0-9_\-]+)\s*\{\s*$", s):
            cur_ent = m_blk.group(1)
            nodes.setdefault(cur_ent, DiagramNode(id=cur_ent, label=cur_ent, meta={"attributes": []}))
        elif m_rel := _ER_REL_RE.match(s):
            src, card, dst, lbl = m_rel.group(1), m_rel.group(2), m_rel.group(3), m_rel.group(4).strip().strip('"')
            nodes.setdefault(src, DiagramNode(id=src, label=src, meta={"attributes": []}))
            nodes.setdefault(dst, DiagramNode(id=dst, label=dst, meta={"attributes": []}))
            edges.append(DiagramEdge(source=src, target=dst, label=lbl, kind=card))
    return DiagramSpec(kind="erDiagram", title=title, nodes=list(nodes.values()), edges=edges, theme=theme)


def _parse_gantt_mermaid(raw_lines: List[str], title: str, theme: str) -> DiagramSpec:
    nodes: List[DiagramNode] = []
    inferred_title, section = title, "Schedule"
    for raw in raw_lines[1:]:
        s, low = raw.strip(), raw.strip().lower()
        if low.startswith("title "):
            inferred_title = inferred_title or s[6:].strip()
        elif low.startswith("section "):
            section = s[8:].strip()
        elif ":" in s and not s.startswith("%%") and not low.startswith(("dateformat ", "axisformat ", "excludes ")):
            name, spec_part = (p.strip() for p in s.split(":", 1))
            dur = next((int(m.group(1)) for t in spec_part.split(",") if (m := re.match(r"^(\d+)[dwmh]?$", t.strip()))), 5)
            nodes.append(DiagramNode(id=f"g{len(nodes) + 1}", label=name, group=section, meta={"start": len(nodes) * 3, "duration": max(1, dur), "raw": spec_part}))
    return DiagramSpec(kind="gantt", title=inferred_title, nodes=nodes, edges=[], theme=theme)


def parse_mermaid_spec(mermaid_src: str, *, title: str = "", theme: str = "paper") -> DiagramSpec:
    """Parse Mermaid flowchart, mindmap, timeline, sequenceDiagram, erDiagram, or gantt into `DiagramSpec`."""
    extracted_title, clean_lines = title, []
    for ln in (mermaid_src or "").replace("\r\n", "\n").split("\n"):
        if not ln.strip():
            continue
        if ln.strip().startswith("%%"):
            if (m_t := re.match(r"^%%\s*title\s*:\s*(.+)$", ln.strip(), re.IGNORECASE)) and not extracted_title:
                extracted_title = m_t.group(1).strip()
            continue
        clean_lines.append(ln.rstrip())
    if not clean_lines:
        return DiagramSpec(kind="flowchart", title=extracted_title, theme=theme)
    head = clean_lines[0].strip()
    if m_fc := re.match(r"^(?:flowchart|graph)\s+(LR|TD|TB|RL|BT)\b", head, re.IGNORECASE):
        return _parse_flowchart_mermaid(clean_lines, "TD" if m_fc.group(1).upper() in {"TD", "TB"} else "LR", extracted_title, theme)
    kind = _detect_mermaid_kind(head)
    parsers = {"mindmap": _parse_mindmap_mermaid, "timeline": _parse_timeline_mermaid, "sequenceDiagram": _parse_sequence_mermaid, "erDiagram": _parse_er_mermaid, "gantt": _parse_gantt_mermaid}
    if kind in parsers:
        return parsers[kind](clean_lines, extracted_title, theme)
    return DiagramSpec(kind="flowchart", title=extracted_title, theme=theme)


def _mmd_safe(s: str) -> str:
    return s.replace('"', "'")


def _mmd_mindmap(spec: DiagramSpec) -> str:
    lines: List[str] = ["mindmap"]
    children: Dict[str, List[str]] = {}
    node_map = {n.id: n for n in spec.nodes}
    for e in spec.edges:
        children.setdefault(e.source, []).append(e.target)
    targets = {e.target for e in spec.edges}
    roots = [n.id for n in spec.nodes if n.id not in targets] or ([spec.nodes[0].id] if spec.nodes else [])
    visited: set[str] = set()

    def emit(nid: str, depth: int) -> None:
        if nid in visited or nid not in node_map:
            return
        visited.add(nid)
        lbl = _mmd_safe(node_map[nid].label)
        lines.append(("  " * (depth + 1)) + (f"({lbl})" if depth == 0 else lbl))
        for ch in children.get(nid, []):
            emit(ch, depth + 1)

    for r in roots:
        emit(r, 0)
    return "\n".join(lines)


def _mmd_er(spec: DiagramSpec) -> str:
    lines = [*([f"%% title: {_mmd_safe(spec.title)}"] if spec.title else []), "erDiagram"]
    for n in spec.nodes:
        attrs = n.meta.get("attributes") or []
        lines.append(f"    {n.id} {{" + (("\n" + "\n".join(f"        {_mmd_safe(str(a))}" for a in attrs) + "\n    }") if attrs else " }"))
    lines.extend(f'    {e.source} {e.kind if "--" in e.kind else "||--o{"} {e.target} : "{_mmd_safe(e.label or "relates")}"' for e in spec.edges)
    return "\n".join(lines)


def _mmd_gantt(spec: DiagramSpec) -> str:
    lines, cur_sec = ["gantt", *([f"    title {_mmd_safe(spec.title)}"] if spec.title else []), "    dateFormat YYYY-MM-DD"], None
    for i, n in enumerate(spec.nodes):
        sec = n.group or "Tasks"
        if sec != cur_sec:
            lines.append(f"    section {_mmd_safe(sec)}")
            cur_sec = sec
        dur = str(n.meta.get("duration") or "5d")
        lines.append(f"    {_mmd_safe(n.label)} :{n.id}, {n.meta.get('start_date') or f'2026-01-{min(28, 1 + i * 3):02d}'}, {dur if dur[-1:].isalpha() else f'{dur}d'}")
    return "\n".join(lines)


def _mmd_flowchart(spec: DiagramSpec) -> str:
    lines = [*([f"%% title: {_mmd_safe(spec.title)}"] if spec.title else []), f"flowchart {'TD' if spec.direction.upper() in {'TD', 'TB'} else 'LR'}", *(f'    {n.id}["{_mmd_safe(n.label)}"]' for n in spec.nodes)]
    for e in spec.edges:
        arrow, lbl = "-.->" if e.kind == "contradicts" else "-->", e.label or (e.kind if e.kind != "default" else "")
        lines.append(f'    {e.source} {arrow}|"{_mmd_safe(lbl)}"| {e.target}' if lbl else f"    {e.source} {arrow} {e.target}")
    return "\n".join(lines)


def render_diagram_mermaid(spec: DiagramSpec) -> str:
    """Generate clean, syntax-safe Mermaid source code for any supported `DiagramSpec`."""
    kind = _normalize_diagram_kind(spec.kind)
    if kind == "timeline":
        return "\n".join(["timeline", *([f"    title {_mmd_safe(spec.title)}"] if spec.title else []), *(f"    {_mmd_safe(str(n.meta.get('date') or n.group or n.id))} : {_mmd_safe(n.label)}" for n in spec.nodes)])
    if kind == "sequenceDiagram":
        return "\n".join([*([f"%% title: {_mmd_safe(spec.title)}"] if spec.title else []), "sequenceDiagram", *(f"    participant {n.id} as {_mmd_safe(n.label)}" for n in spec.nodes), *(f"    {e.source}{'-->>' if e.kind in {'async', 'reply', 'dashed'} else '->>'}{e.target}: {_mmd_safe(e.label or e.kind)}" for e in spec.edges)])
    return {"mindmap": _mmd_mindmap, "erDiagram": _mmd_er, "gantt": _mmd_gantt}.get(kind, _mmd_flowchart)(spec)

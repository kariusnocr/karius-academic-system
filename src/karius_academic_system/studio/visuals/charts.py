"""Pure-Python Unicode SVG + Optional Pillow PNG Scientific Charts (`charts.py`).

Supports `bar`, `grouped_bar`, `horizontal_bar`, `line`, `scatter` (with pure-Python
OLS linear regression + Pearson r / R^2), and `heatmap` (M x N matrix + colorbar).
Zero matplotlib, zero headless browser, zero AGPL/GPL.
"""

from __future__ import annotations

import math
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Mapping, Sequence, Tuple
from xml.sax.saxutils import escape as xml_escape

FONT_STACK = "'DejaVu Sans', 'Segoe UI', 'Noto Sans', Arial, sans-serif"
CHART_PALETTE = ("#2563EB", "#D97706", "#059669", "#DC2626", "#7C3AED", "#0891B2", "#BE185D", "#4B5563")
CHART_THEMES: Dict[str, Dict[str, str]] = {
    "paper": {"bg": "#FFFFFF", "fg": "#0F172A", "muted": "#475569", "grid": "#E2E8F0", "axis": "#334155", "badge_bg": "#F8FAFC", "badge_stroke": "#CBD5E1"},
    "ink": {"bg": "#0F172A", "fg": "#F1F5F9", "muted": "#94A3B8", "grid": "#334155", "axis": "#94A3B8", "badge_bg": "#1E293B", "badge_stroke": "#475569"},
}


@dataclass
class ChartSeries:
    name: str
    values: List[float] = field(default_factory=list)
    points: List[Tuple[float, float]] = field(default_factory=list)
    color: str = ""


@dataclass
class ChartSpec:
    kind: str = "bar"
    title: str = ""
    x_label: str = ""
    y_label: str = ""
    labels: List[str] = field(default_factory=list)
    row_labels: List[str] = field(default_factory=list)
    series: List[ChartSeries] = field(default_factory=list)
    matrix: List[List[float]] = field(default_factory=list)
    theme: str = "paper"
    width: int = 800
    height: int = 500
    show_values: bool = True
    show_regression: bool = True

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> ChartSpec:
        series = [
            s if isinstance(s, ChartSeries) else ChartSeries(
                name=str(s.get("name") or f"Series {i + 1}"),
                values=[float(v) for v in (s.get("values") or [])],
                points=[(float(p[0]), float(p[1])) for p in (s.get("points") or [])],
                color=str(s.get("color") or ""),
            )
            for i, s in enumerate(data.get("series") or []) if isinstance(s, (ChartSeries, Mapping))
        ]
        return cls(
            kind=str(data.get("kind") or "bar").lower(), title=str(data.get("title") or ""),
            x_label=str(data.get("x_label") or ""), y_label=str(data.get("y_label") or ""),
            labels=[str(x) for x in (data.get("labels") or [])], row_labels=[str(x) for x in (data.get("row_labels") or [])],
            series=series, matrix=[[float(v) for v in row] for row in (data.get("matrix") or [])],
            theme=str(data.get("theme") or "paper").lower(), width=int(data.get("width") or 800),
            height=int(data.get("height") or 500), show_values=bool(data.get("show_values", True)),
            show_regression=bool(data.get("show_regression", True)),
        )


def compute_ols_regression(points: Sequence[Tuple[float, float]]) -> Dict[str, float]:
    """Compute exact pure-Python OLS linear regression slope, intercept, Pearson r, and R^2."""
    n = len(points)
    if n < 2:
        return {"n": float(n), "slope": 0.0, "intercept": points[0][1] if n == 1 else 0.0, "r": 0.0, "r_squared": 0.0}
    xs, ys = [float(p[0]) for p in points], [float(p[1]) for p in points]
    mx, my = sum(xs) / n, sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    syy = sum((y - my) ** 2 for y in ys)
    sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys, strict=True))
    if sxx == 0.0:
        return {"n": float(n), "slope": 0.0, "intercept": my, "r": 0.0, "r_squared": 0.0}
    slope = sxy / sxx
    r = max(-1.0, min(1.0, (sxy / math.sqrt(sxx * syy)) if syy > 0.0 else 0.0))
    return {"n": float(n), "slope": slope, "intercept": my - slope * mx, "r": r, "r_squared": r * r}


def _text_px(text: str, font_size: float = 12.0) -> float:
    return sum(
        0.0 if unicodedata.combining(ch) else ((1.0 if unicodedata.east_asian_width(ch) in {"W", "F"} else 0.58) * font_size)
        for ch in text
    )


def _nice_ticks(vmin: float, vmax: float, count: int = 5) -> Tuple[float, float, List[float]]:
    if vmax < vmin:
        vmin, vmax = vmax, vmin
    if math.isclose(vmin, vmax):
        pad = abs(vmin) * 0.2 if vmin != 0 else 1.0
        vmin, vmax = vmin - pad, vmax + pad
    raw_step = (vmax - vmin) / max(1, count)
    mag = 10.0 ** math.floor(math.log10(raw_step))
    norm = raw_step / mag
    step = (1.0 if norm <= 1.0 else (2.0 if norm <= 2.0 else (5.0 if norm <= 5.0 else 10.0))) * mag
    lo, hi = math.floor(vmin / step) * step, math.ceil(vmax / step) * step
    ticks: List[float] = []
    cur = lo
    while cur <= hi + step * 1e-6 and len(ticks) < 20:
        ticks.append(0.0 if abs(cur) < step * 1e-9 else round(cur, 8))
        cur += step
    return lo, hi, ticks


def _fmt_num(val: float) -> str:
    return str(int(round(val))) if abs(val - round(val)) < 1e-6 else f"{val:.2f}".rstrip("0").rstrip(".")


def _series_color(series: ChartSeries, idx: int) -> str:
    return series.color or CHART_PALETTE[idx % len(CHART_PALETTE)]


def _svg_open(spec: ChartSpec, pal: Dict[str, str]) -> List[str]:
    w, h = spec.width, spec.height
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}">',
        f"<title>{xml_escape(spec.title or 'KAS Scientific Chart')}</title>",
        f'<rect width="{w}" height="{h}" fill="{pal["bg"]}"/>',
    ]
    if spec.title:
        out.append(f'<text x="{w / 2:.1f}" y="30" fill="{pal["fg"]}" font-family="{FONT_STACK}" font-size="16" font-weight="bold" text-anchor="middle">{xml_escape(spec.title)}</text>')
    return out


def _svg_legend(series: Sequence[ChartSeries], x: float, y: float, pal: Dict[str, str]) -> List[str]:
    if len(series) <= 1:
        return []
    out: List[str] = []
    cx = x
    for idx, s in enumerate(series):
        out.append(f'<rect x="{cx:.1f}" y="{y - 9:.1f}" width="12" height="12" rx="2" fill="{_series_color(s, idx)}"/>')
        out.append(f'<text x="{cx + 17:.1f}" y="{y + 1:.1f}" fill="{pal["fg"]}" font-family="{FONT_STACK}" font-size="11.5">{xml_escape(s.name)}</text>')
        cx += 42.0 + _text_px(s.name, 11.5)
    return out


def _svg_axis_labels(spec: ChartSpec, ml: float, mr: float, mt: float, mb: float, pal: Dict[str, str]) -> List[str]:
    out: List[str] = []
    if spec.x_label:
        out.append(f'<text x="{ml + (spec.width - ml - mr) / 2:.1f}" y="{spec.height - 14:.1f}" fill="{pal["muted"]}" font-family="{FONT_STACK}" font-size="12" text-anchor="middle">{xml_escape(spec.x_label)}</text>')
    if spec.y_label:
        cy = mt + (spec.height - mt - mb) / 2.0
        out.append(f'<text x="18" y="{cy:.1f}" fill="{pal["muted"]}" font-family="{FONT_STACK}" font-size="12" text-anchor="middle" transform="rotate(-90 18 {cy:.1f})">{xml_escape(spec.y_label)}</text>')
    return out


def _marker_svg(cx: float, cy: float, color: str, shape_idx: int) -> str:
    m = shape_idx % 4
    if m == 0:
        return f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="4.2" fill="{color}"/>'
    if m == 1:
        return f'<rect x="{cx - 3.8:.1f}" y="{cy - 3.8:.1f}" width="7.6" height="7.6" fill="{color}"/>'
    if m == 2:
        return f'<polygon points="{cx:.1f},{cy - 5:.1f} {cx + 5:.1f},{cy:.1f} {cx:.1f},{cy + 5:.1f} {cx - 5:.1f},{cy:.1f}" fill="{color}"/>'
    return f'<polygon points="{cx:.1f},{cy - 5:.1f} {cx + 4.8:.1f},{cy + 4:.1f} {cx - 4.8:.1f},{cy + 4:.1f}" fill="{color}"/>'


def _render_bar_svg(spec: ChartSpec, pal: Dict[str, str]) -> str:
    parts = _svg_open(spec, pal)
    series = spec.series or [ChartSeries(name="Value", values=[])]
    all_vals = [v for s in series for v in s.values] or [0.0, 1.0]
    lo, hi, ticks = _nice_ticks(min(0.0, min(all_vals)), max(0.0, max(all_vals)))
    ml, mr, mt, mb = 72.0, 30.0, (74.0 if len(series) > 1 else 54.0) if spec.title else 40.0, 68.0 if spec.x_label else 48.0
    pw, ph = spec.width - ml - mr, spec.height - mt - mb
    scale_y = lambda v: mt + ph - ((v - lo) / (hi - lo)) * ph  # noqa: E731
    for t in ticks:
        ty = scale_y(t)
        parts.append(f'<line x1="{ml:.1f}" y1="{ty:.1f}" x2="{ml + pw:.1f}" y2="{ty:.1f}" stroke="{pal["grid"]}" stroke-dasharray="3,3"/>')
        parts.append(f'<text x="{ml - 8:.1f}" y="{ty + 4:.1f}" fill="{pal["muted"]}" font-family="{FONT_STACK}" font-size="11" text-anchor="end">{xml_escape(_fmt_num(t))}</text>')
    y0 = scale_y(0.0)
    parts.append(f'<line x1="{ml:.1f}" y1="{mt:.1f}" x2="{ml:.1f}" y2="{mt + ph:.1f}" stroke="{pal["axis"]}" stroke-width="1.4"/>')
    parts.append(f'<line x1="{ml:.1f}" y1="{y0:.1f}" x2="{ml + pw:.1f}" y2="{y0:.1f}" stroke="{pal["axis"]}" stroke-width="1.4"/>')
    ncat = max(len(spec.labels), max((len(s.values) for s in series), default=0), 1)
    cat_w = pw / ncat
    bar_w = min(46.0, (cat_w * 0.76) / max(1, len(series)))
    for ci in range(ncat):
        lbl = spec.labels[ci] if ci < len(spec.labels) else f"C{ci + 1}"
        gx = ml + ci * cat_w + (cat_w - bar_w * len(series)) / 2.0
        parts.append(f'<text x="{ml + (ci + 0.5) * cat_w:.1f}" y="{mt + ph + 18:.1f}" fill="{pal["fg"]}" font-family="{FONT_STACK}" font-size="11.5" text-anchor="middle">{xml_escape(lbl)}</text>')
        for si, s in enumerate(series):
            if ci >= len(s.values):
                continue
            val, bx = s.values[ci], gx + si * bar_w
            yv = scale_y(val)
            top, bh = min(y0, yv), max(1.0, abs(y0 - yv))
            parts.append(f'<rect x="{bx:.1f}" y="{top:.1f}" width="{bar_w - 2:.1f}" height="{bh:.1f}" rx="2" fill="{_series_color(s, si)}"/>')
            if spec.show_values:
                parts.append(f'<text x="{bx + (bar_w - 2) / 2:.1f}" y="{top - 5.0 if val >= 0 else top + bh + 12.0:.1f}" fill="{pal["muted"]}" font-family="{FONT_STACK}" font-size="10.5" text-anchor="middle">{xml_escape(_fmt_num(val))}</text>')
    parts.extend([*_svg_legend(series, ml, mt - 18.0, pal), *_svg_axis_labels(spec, ml, mr, mt, mb, pal), "</svg>"])
    return "\n".join(parts)


def _render_horizontal_bar_svg(spec: ChartSpec, pal: Dict[str, str]) -> str:
    parts = _svg_open(spec, pal)
    series = spec.series or [ChartSeries(name="Value", values=[])]
    all_vals = [v for s in series for v in s.values] or [0.0, 1.0]
    lo, hi, ticks = _nice_ticks(min(0.0, min(all_vals)), max(0.0, max(all_vals)))
    ml = min(220.0, max(84.0, max((_text_px(lbl, 11.5) for lbl in spec.labels), default=50.0) + 22.0))
    mr, mt, mb = 52.0, (70.0 if len(series) > 1 else 52.0), (56.0 if spec.x_label else 40.0)
    pw, ph = spec.width - ml - mr, spec.height - mt - mb
    scale_x = lambda v: ml + ((v - lo) / (hi - lo)) * pw  # noqa: E731
    for t in ticks:
        tx = scale_x(t)
        parts.append(f'<line x1="{tx:.1f}" y1="{mt:.1f}" x2="{tx:.1f}" y2="{mt + ph:.1f}" stroke="{pal["grid"]}" stroke-dasharray="3,3"/>')
        parts.append(f'<text x="{tx:.1f}" y="{mt + ph + 16:.1f}" fill="{pal["muted"]}" font-family="{FONT_STACK}" font-size="11" text-anchor="middle">{xml_escape(_fmt_num(t))}</text>')
    x0 = scale_x(0.0)
    parts.append(f'<line x1="{x0:.1f}" y1="{mt:.1f}" x2="{x0:.1f}" y2="{mt + ph:.1f}" stroke="{pal["axis"]}" stroke-width="1.4"/>')
    parts.append(f'<line x1="{ml:.1f}" y1="{mt + ph:.1f}" x2="{ml + pw:.1f}" y2="{mt + ph:.1f}" stroke="{pal["axis"]}" stroke-width="1.4"/>')
    ncat = max(len(spec.labels), max((len(s.values) for s in series), default=0), 1)
    cat_h = ph / ncat
    bar_h = min(32.0, (cat_h * 0.74) / max(1, len(series)))
    for ci in range(ncat):
        lbl = spec.labels[ci] if ci < len(spec.labels) else f"C{ci + 1}"
        gy = mt + ci * cat_h + (cat_h - bar_h * len(series)) / 2.0
        parts.append(f'<text x="{ml - 8:.1f}" y="{mt + (ci + 0.5) * cat_h + 4:.1f}" fill="{pal["fg"]}" font-family="{FONT_STACK}" font-size="11.5" text-anchor="end">{xml_escape(lbl)}</text>')
        for si, s in enumerate(series):
            if ci >= len(s.values):
                continue
            val, by = s.values[ci], gy + si * bar_h
            xv = scale_x(val)
            left, bw = min(x0, xv), max(1.0, abs(xv - x0))
            parts.append(f'<rect x="{left:.1f}" y="{by:.1f}" width="{bw:.1f}" height="{bar_h - 2:.1f}" rx="2" fill="{_series_color(s, si)}"/>')
            if spec.show_values:
                parts.append(f'<text x="{left + bw + 6:.1f}" y="{by + bar_h * 0.65:.1f}" fill="{pal["muted"]}" font-family="{FONT_STACK}" font-size="10.5">{xml_escape(_fmt_num(val))}</text>')
    parts.extend([*_svg_legend(series, ml, mt - 18.0, pal), *_svg_axis_labels(spec, ml, mr, mt, mb, pal), "</svg>"])
    return "\n".join(parts)


def _render_line_svg(spec: ChartSpec, pal: Dict[str, str]) -> str:
    parts = _svg_open(spec, pal)
    series = spec.series or [ChartSeries(name="Series 1", values=[])]
    all_vals = [v for s in series for v in s.values] or [0.0, 1.0]
    lo, hi, ticks = _nice_ticks(min(all_vals), max(all_vals))
    ml, mr, mt, mb = 72.0, 32.0, (74.0 if len(series) > 1 else 54.0) if spec.title else 40.0, 68.0 if spec.x_label else 48.0
    pw, ph = spec.width - ml - mr, spec.height - mt - mb
    scale_y = lambda v: mt + ph - ((v - lo) / (hi - lo)) * ph  # noqa: E731
    for t in ticks:
        ty = scale_y(t)
        parts.append(f'<line x1="{ml:.1f}" y1="{ty:.1f}" x2="{ml + pw:.1f}" y2="{ty:.1f}" stroke="{pal["grid"]}" stroke-dasharray="3,3"/>')
        parts.append(f'<text x="{ml - 8:.1f}" y="{ty + 4:.1f}" fill="{pal["muted"]}" font-family="{FONT_STACK}" font-size="11" text-anchor="end">{xml_escape(_fmt_num(t))}</text>')
    parts.append(f'<line x1="{ml:.1f}" y1="{mt:.1f}" x2="{ml:.1f}" y2="{mt + ph:.1f}" stroke="{pal["axis"]}" stroke-width="1.4"/>')
    parts.append(f'<line x1="{ml:.1f}" y1="{mt + ph:.1f}" x2="{ml + pw:.1f}" y2="{mt + ph:.1f}" stroke="{pal["axis"]}" stroke-width="1.4"/>')
    npts = max(len(spec.labels), max((len(s.values) for s in series), default=0), 1)
    step_x = pw / max(1, npts - 1) if npts > 1 else pw / 2.0
    for i in range(npts):
        x = ml + (i * step_x if npts > 1 else pw / 2.0)
        lbl = spec.labels[i] if i < len(spec.labels) else str(i + 1)
        parts.append(f'<text x="{x:.1f}" y="{mt + ph + 18:.1f}" fill="{pal["fg"]}" font-family="{FONT_STACK}" font-size="11.5" text-anchor="middle">{xml_escape(lbl)}</text>')
    for si, s in enumerate(series):
        col = _series_color(s, si)
        coords = [(ml + (i * step_x if npts > 1 else pw / 2.0), scale_y(v)) for i, v in enumerate(s.values)]
        if len(coords) >= 2:
            parts.append(f'<polyline points="{" ".join(f"{x:.1f},{y:.1f}" for x, y in coords)}" fill="none" stroke="{col}" stroke-width="2.2"/>')
        parts.extend(_marker_svg(x, y, col, si) for x, y in coords)
    parts.extend([*_svg_legend(series, ml, mt - 18.0, pal), *_svg_axis_labels(spec, ml, mr, mt, mb, pal), "</svg>"])
    return "\n".join(parts)


def _render_scatter_svg(spec: ChartSpec, pal: Dict[str, str]) -> str:
    parts = _svg_open(spec, pal)
    series = spec.series or []
    all_pts = [p for s in series for p in s.points] or [(0.0, 0.0), (1.0, 1.0)]
    x_lo, x_hi, x_ticks = _nice_ticks(min(p[0] for p in all_pts), max(p[0] for p in all_pts))
    y_lo, y_hi, y_ticks = _nice_ticks(min(p[1] for p in all_pts), max(p[1] for p in all_pts))
    ml, mr, mt, mb = 72.0, 34.0, (74.0 if len(series) > 1 else 54.0) if spec.title else 40.0, 68.0 if spec.x_label else 48.0
    pw, ph = spec.width - ml - mr, spec.height - mt - mb
    sx = lambda x: ml + ((x - x_lo) / (x_hi - x_lo)) * pw  # noqa: E731
    sy = lambda y: mt + ph - ((y - y_lo) / (y_hi - y_lo)) * ph  # noqa: E731
    for t in y_ticks:
        ty = sy(t)
        parts.append(f'<line x1="{ml:.1f}" y1="{ty:.1f}" x2="{ml + pw:.1f}" y2="{ty:.1f}" stroke="{pal["grid"]}" stroke-dasharray="3,3"/>')
        parts.append(f'<text x="{ml - 8:.1f}" y="{ty + 4:.1f}" fill="{pal["muted"]}" font-family="{FONT_STACK}" font-size="11" text-anchor="end">{xml_escape(_fmt_num(t))}</text>')
    for t in x_ticks:
        tx = sx(t)
        parts.append(f'<line x1="{tx:.1f}" y1="{mt:.1f}" x2="{tx:.1f}" y2="{mt + ph:.1f}" stroke="{pal["grid"]}" stroke-dasharray="3,3"/>')
        parts.append(f'<text x="{tx:.1f}" y="{mt + ph + 16:.1f}" fill="{pal["muted"]}" font-family="{FONT_STACK}" font-size="11" text-anchor="middle">{xml_escape(_fmt_num(t))}</text>')
    parts.append(f'<line x1="{ml:.1f}" y1="{mt:.1f}" x2="{ml:.1f}" y2="{mt + ph:.1f}" stroke="{pal["axis"]}" stroke-width="1.4"/>')
    parts.append(f'<line x1="{ml:.1f}" y1="{mt + ph:.1f}" x2="{ml + pw:.1f}" y2="{mt + ph:.1f}" stroke="{pal["axis"]}" stroke-width="1.4"/>')
    for si, s in enumerate(series):
        col = _series_color(s, si)
        parts.extend(_marker_svg(sx(px), sy(py), col, si) for px, py in s.points)
    if spec.show_regression and len(all_pts) >= 2:
        st = compute_ols_regression(all_pts)
        m, b = st["slope"], st["intercept"]
        y1, y2 = max(y_lo, min(y_hi, m * x_lo + b)), max(y_lo, min(y_hi, m * x_hi + b))
        parts.append(f'<line x1="{sx(x_lo):.1f}" y1="{sy(y1):.1f}" x2="{sx(x_hi):.1f}" y2="{sy(y2):.1f}" stroke="#DC2626" stroke-width="2.0" stroke-dasharray="6,4"/>')
        eq_txt = f"y = {m:.3f}x {'+' if b >= 0 else '-'} {abs(b):.3f}"
        stat_txt = f"r = {st['r']:.4f}, R^2 = {st['r_squared']:.4f}"
        bw = max(_text_px(eq_txt, 11.0), _text_px(stat_txt, 11.0)) + 20.0
        bx, by = ml + pw - bw - 10.0, mt + 10.0
        parts.append(f'<rect x="{bx:.1f}" y="{by:.1f}" width="{bw:.1f}" height="42" rx="6" fill="{pal["badge_bg"]}" stroke="{pal["badge_stroke"]}"/>')
        parts.append(f'<text x="{bx + 10:.1f}" y="{by + 17:.1f}" fill="{pal["fg"]}" font-family="{FONT_STACK}" font-size="11">{xml_escape(eq_txt)}</text>')
        parts.append(f'<text x="{bx + 10:.1f}" y="{by + 33:.1f}" fill="{pal["muted"]}" font-family="{FONT_STACK}" font-size="11">{xml_escape(stat_txt)}</text>')
    parts.extend([*_svg_legend(series, ml, mt - 18.0, pal), *_svg_axis_labels(spec, ml, mr, mt, mb, pal), "</svg>"])
    return "\n".join(parts)


def _heat_color(norm: float, dark: bool) -> Tuple[str, str]:
    t = max(0.0, min(1.0, norm))
    r, g, b = (
        (int(round(30 + 26 * t)), int(round(41 + 148 * t)), int(round(59 + 189 * t)))
        if dark else (int(round(239 - 210 * t)), int(round(246 - 168 * t)), int(round(255 - 39 * t)))
    )
    return f"#{r:02X}{g:02X}{b:02X}", ("#0F172A" if (0.299 * r + 0.587 * g + 0.114 * b) > 145 else "#FFFFFF")


def _render_heatmap_svg(spec: ChartSpec, pal: Dict[str, str]) -> str:
    parts = _svg_open(spec, pal)
    mat = spec.matrix or [[0.0]]
    nrows, ncols = len(mat), max((len(r) for r in mat), default=1)
    flat = [v for r in mat for v in r] or [0.0, 1.0]
    vmin, vmax = min(flat), max(flat)
    span = (vmax - vmin) or 1.0
    row_lbls = spec.row_labels or [f"R{i + 1}" for i in range(nrows)]
    col_lbls = spec.labels or [f"C{i + 1}" for i in range(ncols)]
    ml = min(200.0, max(72.0, max((_text_px(r, 11.5) for r in row_lbls), default=40.0) + 20.0))
    mr, mt, mb = 92.0, (58.0 if spec.title else 36.0), (66.0 if spec.x_label else 48.0)
    pw, ph = spec.width - ml - mr, spec.height - mt - mb
    cw, ch, is_dark = pw / max(1, ncols), ph / max(1, nrows), spec.theme == "ink"
    for ri, row in enumerate(mat):
        parts.append(f'<text x="{ml - 8:.1f}" y="{mt + (ri + 0.5) * ch + 4:.1f}" fill="{pal["fg"]}" font-family="{FONT_STACK}" font-size="11.5" text-anchor="end">{xml_escape(row_lbls[ri] if ri < len(row_lbls) else f"R{ri + 1}")}</text>')
        for ci in range(ncols):
            val = row[ci] if ci < len(row) else 0.0
            fill, txt_col = _heat_color((val - vmin) / span, is_dark)
            x, y = ml + ci * cw, mt + ri * ch
            parts.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{cw - 1.5:.1f}" height="{ch - 1.5:.1f}" rx="2" fill="{fill}"/>')
            if spec.show_values:
                parts.append(f'<text x="{x + cw / 2:.1f}" y="{y + ch / 2 + 4:.1f}" fill="{txt_col}" font-family="{FONT_STACK}" font-size="11" text-anchor="middle">{xml_escape(_fmt_num(val))}</text>')
    for ci in range(ncols):
        parts.append(f'<text x="{ml + (ci + 0.5) * cw:.1f}" y="{mt + ph + 18:.1f}" fill="{pal["fg"]}" font-family="{FONT_STACK}" font-size="11.5" text-anchor="middle">{xml_escape(col_lbls[ci] if ci < len(col_lbls) else f"C{ci + 1}")}</text>')
    cb_x, cb_w, steps = ml + pw + 18.0, 16.0, 20
    sh = ph / steps
    for i in range(steps):
        fill, _ = _heat_color(1.0 - i / max(1, steps - 1), is_dark)
        parts.append(f'<rect x="{cb_x:.1f}" y="{mt + i * sh:.1f}" width="{cb_w:.1f}" height="{sh + 0.6:.1f}" fill="{fill}"/>')
    parts.append(f'<rect x="{cb_x:.1f}" y="{mt:.1f}" width="{cb_w:.1f}" height="{ph:.1f}" fill="none" stroke="{pal["axis"]}" stroke-width="1"/>')
    for frac, val in ((0.0, vmax), (0.5, (vmin + vmax) / 2.0), (1.0, vmin)):
        parts.append(f'<text x="{cb_x + cb_w + 6:.1f}" y="{mt + frac * ph + 4:.1f}" fill="{pal["muted"]}" font-family="{FONT_STACK}" font-size="10.5">{xml_escape(_fmt_num(val))}</text>')
    parts.extend([*_svg_axis_labels(spec, ml, mr, mt, mb, pal), "</svg>"])
    return "\n".join(parts)


def render_chart_svg(spec: ChartSpec | Mapping[str, Any]) -> str:
    """Render any supported scientific `ChartSpec` to well-formed standalone SVG XML."""
    cspec = spec if isinstance(spec, ChartSpec) else ChartSpec.from_dict(spec)
    pal = CHART_THEMES.get(cspec.theme, CHART_THEMES["paper"])
    k = cspec.kind.lower()
    if k in {"bar", "grouped_bar"}:
        return _render_bar_svg(cspec, pal)
    if k == "horizontal_bar":
        return _render_horizontal_bar_svg(cspec, pal)
    if k == "line":
        return _render_line_svg(cspec, pal)
    if k == "scatter":
        return _render_scatter_svg(cspec, pal)
    if k == "heatmap":
        return _render_heatmap_svg(cspec, pal)
    raise ValueError(f"Unsupported chart kind: {cspec.kind!r}")


def _rasterize_chart_png(spec: ChartSpec, out_path: Path) -> Tuple[int, int]:
    try:
        from PIL import Image, ImageDraw
    except ImportError as exc:
        raise RuntimeError("Pillow is required for PNG chart export (pip install Pillow).") from exc
    pal = CHART_THEMES.get(spec.theme, CHART_THEMES["paper"])
    img = Image.new("RGB", (spec.width, spec.height), pal["bg"])
    draw = ImageDraw.Draw(img)
    if spec.title:
        draw.text((24, 14), spec.title, fill=pal["fg"])
    ml, mt, pw, ph = 60, 50, spec.width - 90, spec.height - 100
    draw.rectangle([ml, mt, ml + pw, mt + ph], outline=pal["axis"], width=1)
    if spec.kind == "heatmap" and spec.matrix:
        flat = [v for r in spec.matrix for v in r] or [0.0, 1.0]
        vmin, span = min(flat), (max(flat) - min(flat)) or 1.0
        cw, ch = pw / max(1, max(len(r) for r in spec.matrix)), ph / max(1, len(spec.matrix))
        for ri, row in enumerate(spec.matrix):
            for ci, val in enumerate(row):
                fill, _ = _heat_color((val - vmin) / span, spec.theme == "ink")
                draw.rectangle([ml + ci * cw, mt + ri * ch, ml + (ci + 1) * cw - 1, mt + (ri + 1) * ch - 1], fill=fill)
    elif spec.kind == "scatter" and spec.series:
        pts = [p for s in spec.series for p in s.points] or [(0.0, 0.0), (1.0, 1.0)]
        x0, xr = min(p[0] for p in pts), (max(p[0] for p in pts) - min(p[0] for p in pts)) or 1.0
        y0, yr = min(p[1] for p in pts), (max(p[1] for p in pts) - min(p[1] for p in pts)) or 1.0
        for si, s in enumerate(spec.series):
            col = _series_color(s, si)
            for px, py in s.points:
                cx, cy = ml + ((px - x0) / xr) * pw, mt + ph - ((py - y0) / yr) * ph
                draw.ellipse([cx - 4, cy - 4, cx + 4, cy + 4], fill=col)
    elif spec.series:
        hi = max(max((v for s in spec.series for v in s.values), default=1.0), 1.0)
        ncat = max((len(s.values) for s in spec.series), default=1)
        bw = max(6.0, (pw / max(1, ncat)) * 0.6 / max(1, len(spec.series)))
        for si, s in enumerate(spec.series):
            col = _series_color(s, si)
            for ci, val in enumerate(s.values):
                bx, bh = ml + ci * (pw / max(1, ncat)) + si * bw + 6, max(1.0, (max(0.0, val) / hi) * ph)
                draw.rectangle([bx, mt + ph - bh, bx + bw - 2, mt + ph], fill=col)
    img.save(out_path, format="PNG")
    return spec.width, spec.height


def export_chart(spec: ChartSpec | Mapping[str, Any], output_path: Path, *, fmt: str = "svg") -> Dict[str, Any]:
    """Export a scientific chart to `svg` or optional `png` via Pillow."""
    cspec, out, f = spec if isinstance(spec, ChartSpec) else ChartSpec.from_dict(spec), Path(output_path), fmt.lower().strip()
    out.parent.mkdir(parents=True, exist_ok=True)
    stats = compute_ols_regression([p for s in cspec.series for p in s.points]) if cspec.kind == "scatter" else {}
    if f == "svg":
        out.write_text(render_chart_svg(cspec), encoding="utf-8")
        return {"path": str(out), "format": "svg", "kind": cspec.kind, "width": cspec.width, "height": cspec.height, "bytes": out.stat().st_size, "stats": stats}
    if f == "png":
        w, h = _rasterize_chart_png(cspec, out)
        return {"path": str(out), "format": "png", "kind": cspec.kind, "width": w, "height": h, "bytes": out.stat().st_size, "stats": stats}
    raise ValueError(f"Unsupported chart export format: {fmt!r}")

"""Pure-Python Unicode SVG + Optional Pillow PNG Scientific Charts (`charts.py`).

Supports 10 scientific chart types (`bar`, `grouped_bar`, `horizontal_bar`, `stacked_bar`,
`line`, `scatter` with pure-Python OLS linear regression + Pearson r / R^2, `heatmap`,
`box_plot`, `error_bar`, and `forest_plot`) using the Okabe-Ito colorblind-safe palette,
valid accessible SVG XML (`<title>`, `<desc>`), and zero matplotlib / zero AGPL/GPL.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Mapping, Tuple
from xml.sax.saxutils import escape as xml_escape

from karius_academic_system.studio.visuals._charts_core import (
    _CHART_KIND_ALIASES,
    CHART_PALETTE,
    CHART_THEMES,
    FONT_STACK,
    OKABE_ITO_PALETTE,
    SUPPORTED_CHART_TYPES,
    ChartSeries,
    ChartSpec,
    _box_stats,
    _fmt_num,
    _heat_color,
    _marker_svg,
    _nice_ticks,
    _series_color,
    _std_margins,
    _svg_axis_labels,
    _svg_legend,
    _svg_open,
    _svg_y_grid,
    _text_px,
    compute_ols_regression,
)


def _render_bar_svg(spec: ChartSpec, pal: Dict[str, str]) -> str:
    parts = _svg_open(spec, pal)
    series = spec.series or [ChartSeries(name="Value", values=[])]
    all_vals = [v for s in series for v in s.values] or [0.0, 1.0]
    lo, hi, ticks = _nice_ticks(min(0.0, min(all_vals)), max(0.0, max(all_vals)))
    ml, mr, mt, mb, pw, ph = _std_margins(spec, len(series) > 1)
    scale_y = lambda v: mt + ph - ((v - lo) / (hi - lo)) * ph  # noqa: E731
    parts.extend(_svg_y_grid(ticks, ml, pw, scale_y, pal))
    y0 = scale_y(0.0)
    parts.extend([f'<line x1="{ml:.1f}" y1="{mt:.1f}" x2="{ml:.1f}" y2="{mt + ph:.1f}" stroke="{pal["axis"]}" stroke-width="1.4"/>', f'<line x1="{ml:.1f}" y1="{y0:.1f}" x2="{ml + pw:.1f}" y2="{y0:.1f}" stroke="{pal["axis"]}" stroke-width="1.4"/>'])
    ncat = max(len(spec.labels), max((len(s.values) for s in series), default=0), 1)
    cat_w, bar_w = pw / ncat, min(46.0, ((pw / ncat) * 0.76) / max(1, len(series)))
    for ci in range(ncat):
        lbl = spec.labels[ci] if ci < len(spec.labels) else f"C{ci + 1}"
        gx = ml + ci * cat_w + (cat_w - bar_w * len(series)) / 2.0
        parts.append(f'<text x="{ml + (ci + 0.5) * cat_w:.1f}" y="{mt + ph + 18:.1f}" fill="{pal["fg"]}" font-family="{FONT_STACK}" font-size="11.5" text-anchor="middle">{xml_escape(lbl)}</text>')
        for si, s in enumerate(series):
            if ci >= len(s.values):
                continue
            val, bx, yv = s.values[ci], gx + si * bar_w, scale_y(s.values[ci])
            top, bh = min(y0, yv), max(1.0, abs(y0 - yv))
            parts.append(f'<rect x="{bx:.1f}" y="{top:.1f}" width="{bar_w - 2:.1f}" height="{bh:.1f}" rx="2" fill="{_series_color(s, si)}"/>')
            if spec.show_values:
                parts.append(f'<text x="{bx + (bar_w - 2) / 2:.1f}" y="{top - 5.0 if val >= 0 else top + bh + 12.0:.1f}" fill="{pal["muted"]}" font-family="{FONT_STACK}" font-size="10.5" text-anchor="middle">{xml_escape(_fmt_num(val))}</text>')
    return "\n".join([*parts, *_svg_legend(series, ml, mt - 18.0, pal), *_svg_axis_labels(spec, ml, mr, mt, mb, pal), "</svg>"])


def _render_stacked_bar_svg(spec: ChartSpec, pal: Dict[str, str]) -> str:
    parts = _svg_open(spec, pal)
    series = spec.series or [ChartSeries(name="Value", values=[])]
    ncat = max(len(spec.labels), max((len(s.values) for s in series), default=0), 1)
    pos_totals = [sum(s.values[ci] for s in series if ci < len(s.values) and s.values[ci] > 0) for ci in range(ncat)]
    neg_totals = [sum(s.values[ci] for s in series if ci < len(s.values) and s.values[ci] < 0) for ci in range(ncat)]
    lo, hi, ticks = _nice_ticks(min(0.0, min(neg_totals, default=0.0)), max(1.0, max(pos_totals, default=1.0)))
    ml, mr, mt, mb, pw, ph = _std_margins(spec, len(series) > 1)
    scale_y = lambda v: mt + ph - ((v - lo) / (hi - lo)) * ph  # noqa: E731
    parts.extend(_svg_y_grid(ticks, ml, pw, scale_y, pal))
    y0 = scale_y(0.0)
    parts.extend([f'<line x1="{ml:.1f}" y1="{mt:.1f}" x2="{ml:.1f}" y2="{mt + ph:.1f}" stroke="{pal["axis"]}" stroke-width="1.4"/>', f'<line x1="{ml:.1f}" y1="{y0:.1f}" x2="{ml + pw:.1f}" y2="{y0:.1f}" stroke="{pal["axis"]}" stroke-width="1.4"/>'])
    cat_w, bar_w = pw / ncat, min(56.0, (pw / ncat) * 0.62)
    for ci in range(ncat):
        lbl = spec.labels[ci] if ci < len(spec.labels) else f"C{ci + 1}"
        bx, pos_acc, neg_acc = ml + ci * cat_w + (cat_w - bar_w) / 2.0, 0.0, 0.0
        parts.append(f'<text x="{ml + (ci + 0.5) * cat_w:.1f}" y="{mt + ph + 18:.1f}" fill="{pal["fg"]}" font-family="{FONT_STACK}" font-size="11.5" text-anchor="middle">{xml_escape(lbl)}</text>')
        for si, s in enumerate(series):
            if ci >= len(s.values) or s.values[ci] == 0.0:
                continue
            val = s.values[ci]
            if val >= 0:
                y_top, y_bot, pos_acc = scale_y(pos_acc + val), scale_y(pos_acc), pos_acc + val
            else:
                y_top, y_bot, neg_acc = scale_y(neg_acc), scale_y(neg_acc + val), neg_acc + val
            parts.append(f'<rect x="{bx:.1f}" y="{y_top:.1f}" width="{bar_w:.1f}" height="{max(1.0, y_bot - y_top):.1f}" fill="{_series_color(s, si)}"/>')
        if spec.show_values and pos_acc > 0:
            parts.append(f'<text x="{bx + bar_w / 2:.1f}" y="{scale_y(pos_acc) - 5.0:.1f}" fill="{pal["muted"]}" font-family="{FONT_STACK}" font-size="10.5" text-anchor="middle">{xml_escape(_fmt_num(pos_acc))}</text>')
    return "\n".join([*parts, *_svg_legend(series, ml, mt - 18.0, pal), *_svg_axis_labels(spec, ml, mr, mt, mb, pal), "</svg>"])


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
        parts.extend([f'<line x1="{tx:.1f}" y1="{mt:.1f}" x2="{tx:.1f}" y2="{mt + ph:.1f}" stroke="{pal["grid"]}" stroke-dasharray="3,3"/>', f'<text x="{tx:.1f}" y="{mt + ph + 16:.1f}" fill="{pal["muted"]}" font-family="{FONT_STACK}" font-size="11" text-anchor="middle">{xml_escape(_fmt_num(t))}</text>'])
    x0 = scale_x(0.0)
    parts.extend([f'<line x1="{x0:.1f}" y1="{mt:.1f}" x2="{x0:.1f}" y2="{mt + ph:.1f}" stroke="{pal["axis"]}" stroke-width="1.4"/>', f'<line x1="{ml:.1f}" y1="{mt + ph:.1f}" x2="{ml + pw:.1f}" y2="{mt + ph:.1f}" stroke="{pal["axis"]}" stroke-width="1.4"/>'])
    ncat = max(len(spec.labels), max((len(s.values) for s in series), default=0), 1)
    cat_h, bar_h = ph / ncat, min(32.0, ((ph / ncat) * 0.74) / max(1, len(series)))
    for ci in range(ncat):
        lbl = spec.labels[ci] if ci < len(spec.labels) else f"C{ci + 1}"
        gy = mt + ci * cat_h + (cat_h - bar_h * len(series)) / 2.0
        parts.append(f'<text x="{ml - 8:.1f}" y="{mt + (ci + 0.5) * cat_h + 4:.1f}" fill="{pal["fg"]}" font-family="{FONT_STACK}" font-size="11.5" text-anchor="end">{xml_escape(lbl)}</text>')
        for si, s in enumerate(series):
            if ci >= len(s.values):
                continue
            val, by, xv = s.values[ci], gy + si * bar_h, scale_x(s.values[ci])
            left, bw = min(x0, xv), max(1.0, abs(xv - x0))
            parts.append(f'<rect x="{left:.1f}" y="{by:.1f}" width="{bw:.1f}" height="{bar_h - 2:.1f}" rx="2" fill="{_series_color(s, si)}"/>')
            if spec.show_values:
                parts.append(f'<text x="{left + bw + 6:.1f}" y="{by + bar_h * 0.65:.1f}" fill="{pal["muted"]}" font-family="{FONT_STACK}" font-size="10.5">{xml_escape(_fmt_num(val))}</text>')
    return "\n".join([*parts, *_svg_legend(series, ml, mt - 18.0, pal), *_svg_axis_labels(spec, ml, mr, mt, mb, pal), "</svg>"])


def _render_line_svg(spec: ChartSpec, pal: Dict[str, str]) -> str:
    parts = _svg_open(spec, pal)
    series = spec.series or [ChartSeries(name="Series 1", values=[])]
    all_vals = [v for s in series for v in s.values] or [0.0, 1.0]
    lo, hi, ticks = _nice_ticks(min(all_vals), max(all_vals))
    ml, mr, mt, mb, pw, ph = _std_margins(spec, len(series) > 1)
    scale_y = lambda v: mt + ph - ((v - lo) / (hi - lo)) * ph  # noqa: E731
    parts.extend(_svg_y_grid(ticks, ml, pw, scale_y, pal))
    parts.extend([f'<line x1="{ml:.1f}" y1="{mt:.1f}" x2="{ml:.1f}" y2="{mt + ph:.1f}" stroke="{pal["axis"]}" stroke-width="1.4"/>', f'<line x1="{ml:.1f}" y1="{mt + ph:.1f}" x2="{ml + pw:.1f}" y2="{mt + ph:.1f}" stroke="{pal["axis"]}" stroke-width="1.4"/>'])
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
    return "\n".join([*parts, *_svg_legend(series, ml, mt - 18.0, pal), *_svg_axis_labels(spec, ml, mr, mt, mb, pal), "</svg>"])


def _render_scatter_svg(spec: ChartSpec, pal: Dict[str, str]) -> str:
    parts = _svg_open(spec, pal)
    series = spec.series or []
    all_pts = [p for s in series for p in s.points] or [(0.0, 0.0), (1.0, 1.0)]
    x_lo, x_hi, x_ticks = _nice_ticks(min(p[0] for p in all_pts), max(p[0] for p in all_pts))
    y_lo, y_hi, y_ticks = _nice_ticks(min(p[1] for p in all_pts), max(p[1] for p in all_pts))
    ml, mr, mt, mb, pw, ph = _std_margins(spec, len(series) > 1)
    sx = lambda x: ml + ((x - x_lo) / (x_hi - x_lo)) * pw  # noqa: E731
    sy = lambda y: mt + ph - ((y - y_lo) / (y_hi - y_lo)) * ph  # noqa: E731
    parts.extend(_svg_y_grid(y_ticks, ml, pw, sy, pal))
    for t in x_ticks:
        tx = sx(t)
        parts.extend([f'<line x1="{tx:.1f}" y1="{mt:.1f}" x2="{tx:.1f}" y2="{mt + ph:.1f}" stroke="{pal["grid"]}" stroke-dasharray="3,3"/>', f'<text x="{tx:.1f}" y="{mt + ph + 16:.1f}" fill="{pal["muted"]}" font-family="{FONT_STACK}" font-size="11" text-anchor="middle">{xml_escape(_fmt_num(t))}</text>'])
    parts.extend([f'<line x1="{ml:.1f}" y1="{mt:.1f}" x2="{ml:.1f}" y2="{mt + ph:.1f}" stroke="{pal["axis"]}" stroke-width="1.4"/>', f'<line x1="{ml:.1f}" y1="{mt + ph:.1f}" x2="{ml + pw:.1f}" y2="{mt + ph:.1f}" stroke="{pal["axis"]}" stroke-width="1.4"/>'])
    for si, s in enumerate(series):
        col = _series_color(s, si)
        parts.extend(_marker_svg(sx(px), sy(py), col, si) for px, py in s.points)
    if spec.show_regression and len(all_pts) >= 2:
        st = compute_ols_regression(all_pts)
        m, b = st["slope"], st["intercept"]
        y1, y2 = max(y_lo, min(y_hi, m * x_lo + b)), max(y_lo, min(y_hi, m * x_hi + b))
        parts.append(f'<line x1="{sx(x_lo):.1f}" y1="{sy(y1):.1f}" x2="{sx(x_hi):.1f}" y2="{sy(y2):.1f}" stroke="#D55E00" stroke-width="2.0" stroke-dasharray="6,4"/>')
        eq_txt, stat_txt = f"y = {m:.3f}x {'+' if b >= 0 else '-'} {abs(b):.3f}", f"r = {st['r']:.4f}, R^2 = {st['r_squared']:.4f}"
        bw = max(_text_px(eq_txt, 11.0), _text_px(stat_txt, 11.0)) + 20.0
        bx, by = ml + pw - bw - 10.0, mt + 10.0
        parts.extend([f'<rect x="{bx:.1f}" y="{by:.1f}" width="{bw:.1f}" height="42" rx="6" fill="{pal["badge_bg"]}" stroke="{pal["badge_stroke"]}"/>', f'<text x="{bx + 10:.1f}" y="{by + 17:.1f}" fill="{pal["fg"]}" font-family="{FONT_STACK}" font-size="11">{xml_escape(eq_txt)}</text>', f'<text x="{bx + 10:.1f}" y="{by + 33:.1f}" fill="{pal["muted"]}" font-family="{FONT_STACK}" font-size="11">{xml_escape(stat_txt)}</text>'])
    return "\n".join([*parts, *_svg_legend(series, ml, mt - 18.0, pal), *_svg_axis_labels(spec, ml, mr, mt, mb, pal), "</svg>"])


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
    pw, ph, is_dark = spec.width - ml - mr, spec.height - mt - mb, spec.theme == "ink"
    cw, ch = pw / max(1, ncols), ph / max(1, nrows)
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
    return "\n".join([*parts, *_svg_axis_labels(spec, ml, mr, mt, mb, pal), "</svg>"])


def _render_box_plot_svg(spec: ChartSpec, pal: Dict[str, str]) -> str:
    series = spec.series or [ChartSeries(name="Group 1", values=[0.0, 1.0])]
    parts = _svg_open(spec, pal, desc=f"Box plot ({len(series)} groups)")
    all_vals = [v for s in series for v in s.values] or [0.0, 1.0]
    lo, hi, ticks = _nice_ticks(min(all_vals), max(all_vals))
    ml, mr, mt, mb, pw, ph = _std_margins(spec, False)
    sy = lambda v: mt + ph - ((v - lo) / (hi - lo)) * ph  # noqa: E731
    parts.extend(_svg_y_grid(ticks, ml, pw, sy, pal))
    parts.extend([f'<line x1="{ml:.1f}" y1="{mt:.1f}" x2="{ml:.1f}" y2="{mt + ph:.1f}" stroke="{pal["axis"]}" stroke-width="1.4"/>', f'<line x1="{ml:.1f}" y1="{mt + ph:.1f}" x2="{ml + pw:.1f}" y2="{mt + ph:.1f}" stroke="{pal["axis"]}" stroke-width="1.4"/>'])
    slot_w, box_w = pw / max(1, len(series)), min(54.0, (pw / max(1, len(series))) * 0.48)
    for idx, s in enumerate(series):
        cx, col = ml + (idx + 0.5) * slot_w, _series_color(s, idx)
        w_lo, q1, med, q3, w_hi, outliers = _box_stats(s.values)
        lbl = spec.labels[idx] if idx < len(spec.labels) else s.name
        y_wlo, y_q1, y_med, y_q3, y_whi = sy(w_lo), sy(q1), sy(med), sy(q3), sy(w_hi)
        parts.extend([
            f'<line x1="{cx:.1f}" y1="{y_whi:.1f}" x2="{cx:.1f}" y2="{y_wlo:.1f}" stroke="{col}" stroke-width="1.8"/>',
            f'<line x1="{cx - box_w * 0.3:.1f}" y1="{y_whi:.1f}" x2="{cx + box_w * 0.3:.1f}" y2="{y_whi:.1f}" stroke="{col}" stroke-width="1.8"/>',
            f'<line x1="{cx - box_w * 0.3:.1f}" y1="{y_wlo:.1f}" x2="{cx + box_w * 0.3:.1f}" y2="{y_wlo:.1f}" stroke="{col}" stroke-width="1.8"/>',
            f'<rect x="{cx - box_w / 2:.1f}" y="{y_q3:.1f}" width="{box_w:.1f}" height="{max(2.0, y_q1 - y_q3):.1f}" rx="2" fill="{col}" fill-opacity="0.28" stroke="{col}" stroke-width="2.0"/>',
            f'<line x1="{cx - box_w / 2:.1f}" y1="{y_med:.1f}" x2="{cx + box_w / 2:.1f}" y2="{y_med:.1f}" stroke="{pal["fg"]}" stroke-width="2.4"/>',
            f'<text x="{cx:.1f}" y="{mt + ph + 18:.1f}" fill="{pal["fg"]}" font-family="{FONT_STACK}" font-size="11.5" text-anchor="middle">{xml_escape(lbl)}</text>',
            *(f'<circle cx="{cx:.1f}" cy="{sy(ov):.1f}" r="3.4" fill="none" stroke="{col}" stroke-width="1.6"/>' for ov in outliers),
        ])
    return "\n".join([*parts, *_svg_axis_labels(spec, ml, mr, mt, mb, pal), "</svg>"])


def _series_bounds(s: ChartSeries, idx: int) -> Tuple[float, float, float]:
    val = s.values[idx]
    if idx < len(s.ci_low) and idx < len(s.ci_high):
        return val, s.ci_low[idx], s.ci_high[idx]
    err = abs(s.errors[idx]) if idx < len(s.errors) else 0.0
    return val, val - err, val + err


def _render_error_bar_svg(spec: ChartSpec, pal: Dict[str, str]) -> str:
    series = spec.series or [ChartSeries(name="Mean", values=[0.0], errors=[0.0])]
    parts = _svg_open(spec, pal, desc=f"Error bar chart ({len(series)} series)")
    extrema = [b for s in series for i in range(len(s.values)) for b in _series_bounds(s, i)] or [0.0, 1.0]
    lo, hi, ticks = _nice_ticks(min(extrema), max(extrema))
    ml, mr, mt, mb, pw, ph = _std_margins(spec, len(series) > 1)
    sy = lambda v: mt + ph - ((v - lo) / (hi - lo)) * ph  # noqa: E731
    parts.extend(_svg_y_grid(ticks, ml, pw, sy, pal))
    parts.extend([f'<line x1="{ml:.1f}" y1="{mt:.1f}" x2="{ml:.1f}" y2="{mt + ph:.1f}" stroke="{pal["axis"]}" stroke-width="1.4"/>', f'<line x1="{ml:.1f}" y1="{mt + ph:.1f}" x2="{ml + pw:.1f}" y2="{mt + ph:.1f}" stroke="{pal["axis"]}" stroke-width="1.4"/>'])
    ncat = max(len(spec.labels), max((len(s.values) for s in series), default=0), 1)
    cat_w = pw / ncat
    for ci in range(ncat):
        lbl = spec.labels[ci] if ci < len(spec.labels) else f"C{ci + 1}"
        parts.append(f'<text x="{ml + (ci + 0.5) * cat_w:.1f}" y="{mt + ph + 18:.1f}" fill="{pal["fg"]}" font-family="{FONT_STACK}" font-size="11.5" text-anchor="middle">{xml_escape(lbl)}</text>')
        for si, s in enumerate(series):
            if ci >= len(s.values):
                continue
            val, b_lo, b_hi = _series_bounds(s, ci)
            offset = (si - (len(series) - 1) / 2.0) * min(22.0, cat_w * 0.28)
            cx, col, y_lo, y_hi, y_v = ml + (ci + 0.5) * cat_w + offset, _series_color(s, si), sy(b_lo), sy(b_hi), sy(val)
            parts.extend([
                f'<line x1="{cx:.1f}" y1="{y_hi:.1f}" x2="{cx:.1f}" y2="{y_lo:.1f}" stroke="{col}" stroke-width="1.8"/>',
                f'<line x1="{cx - 6:.1f}" y1="{y_hi:.1f}" x2="{cx + 6:.1f}" y2="{y_hi:.1f}" stroke="{col}" stroke-width="1.8"/>',
                f'<line x1="{cx - 6:.1f}" y1="{y_lo:.1f}" x2="{cx + 6:.1f}" y2="{y_lo:.1f}" stroke="{col}" stroke-width="1.8"/>',
                _marker_svg(cx, y_v, col, si),
            ])
    return "\n".join([*parts, *_svg_legend(series, ml, mt - 18.0, pal), *_svg_axis_labels(spec, ml, mr, mt, mb, pal), "</svg>"])


def _forest_rows(spec: ChartSpec) -> List[Tuple[str, float, float, float, float]]:
    if not spec.series:
        return [("Study 1", 0.0, -0.5, 0.5, 1.0)]
    if len(spec.series) == 1 or len(spec.series[0].values) > 1:
        s = spec.series[0]
        return [
            (spec.labels[i] if i < len(spec.labels) else f"Study {i + 1}", *_series_bounds(s, i), s.weights[i] if i < len(s.weights) else 1.0)
            for i in range(len(s.values))
        ]
    return [
        (spec.labels[i] if i < len(spec.labels) else s.name, *(_series_bounds(s, 0) if s.values else (0.0, 0.0, 0.0)), s.weights[0] if s.weights else 1.0)
        for i, s in enumerate(spec.series)
    ]


def _render_forest_plot_svg(spec: ChartSpec, pal: Dict[str, str]) -> str:
    rows = _forest_rows(spec)
    ref_val = 0.0 if spec.reference_value is None else spec.reference_value
    parts = _svg_open(spec, pal, desc=f"Meta-analysis forest plot ({len(rows)} studies)")
    all_x = [ref_val, *(v for _, est, lo, hi, _ in rows for v in (est, lo, hi))]
    x_lo, x_hi, ticks = _nice_ticks(min(all_x), max(all_x))
    ml = min(220.0, max(110.0, max((_text_px(r[0], 11.5) for r in rows), default=60.0) + 24.0))
    mr, mt, mb = 148.0, (58.0 if spec.title else 36.0), (58.0 if spec.x_label else 42.0)
    pw, ph = max(180.0, spec.width - ml - mr), max(120.0, spec.height - mt - mb)
    sx = lambda v: ml + ((v - x_lo) / (x_hi - x_lo)) * pw  # noqa: E731
    for t in ticks:
        tx = sx(t)
        parts.extend([f'<line x1="{tx:.1f}" y1="{mt:.1f}" x2="{tx:.1f}" y2="{mt + ph:.1f}" stroke="{pal["grid"]}" stroke-dasharray="3,3"/>', f'<text x="{tx:.1f}" y="{mt + ph + 16:.1f}" fill="{pal["muted"]}" font-family="{FONT_STACK}" font-size="11" text-anchor="middle">{xml_escape(_fmt_num(t))}</text>'])
    x_ref = sx(ref_val)
    parts.extend([
        f'<line x1="{x_ref:.1f}" y1="{mt:.1f}" x2="{x_ref:.1f}" y2="{mt + ph:.1f}" stroke="#D55E00" stroke-width="1.6" stroke-dasharray="5,4"/>',
        f'<line x1="{ml:.1f}" y1="{mt + ph:.1f}" x2="{ml + pw:.1f}" y2="{mt + ph:.1f}" stroke="{pal["axis"]}" stroke-width="1.4"/>',
    ])
    max_w, row_h = max((abs(r[4]) for r in rows), default=1.0) or 1.0, ph / max(1, len(rows))
    for i, (lbl, est, ci_l, ci_h, wt) in enumerate(rows):
        cy, x_l, x_e, x_h = mt + (i + 0.5) * row_h, sx(ci_l), sx(est), sx(ci_h)
        is_pooled = lbl.lower().startswith(("overall", "pooled", "summary"))
        col = "#009E73" if is_pooled else OKABE_ITO_PALETTE[0]
        fw = ' font-weight="bold"' if is_pooled else ""
        parts.append(f'<text x="{ml - 10:.1f}" y="{cy + 4:.1f}" fill="{pal["fg"]}" font-family="{FONT_STACK}" font-size="11.5" text-anchor="end"{fw}>{xml_escape(lbl)}</text>')
        if is_pooled:
            parts.append(f'<polygon points="{x_l:.1f},{cy:.1f} {x_e:.1f},{cy - 7:.1f} {x_h:.1f},{cy:.1f} {x_e:.1f},{cy + 7:.1f}" fill="{col}" stroke="{pal["fg"]}" stroke-width="1.2"/>')
        else:
            sz = 6.0 + 6.0 * max(0.2, min(1.0, abs(wt) / max_w))
            parts.extend([
                f'<line x1="{x_l:.1f}" y1="{cy:.1f}" x2="{x_h:.1f}" y2="{cy:.1f}" stroke="{col}" stroke-width="1.8"/>',
                f'<line x1="{x_l:.1f}" y1="{cy - 4:.1f}" x2="{x_l:.1f}" y2="{cy + 4:.1f}" stroke="{col}" stroke-width="1.5"/>',
                f'<line x1="{x_h:.1f}" y1="{cy - 4:.1f}" x2="{x_h:.1f}" y2="{cy + 4:.1f}" stroke="{col}" stroke-width="1.5"/>',
                f'<rect x="{x_e - sz / 2:.1f}" y="{cy - sz / 2:.1f}" width="{sz:.1f}" height="{sz:.1f}" fill="{col}"/>',
            ])
        if spec.show_values:
            parts.append(f'<text x="{ml + pw + 10:.1f}" y="{cy + 4:.1f}" fill="{pal["muted"]}" font-family="{FONT_STACK}" font-size="10.5">{xml_escape(f"{_fmt_num(est)} [{_fmt_num(ci_l)}, {_fmt_num(ci_h)}]")}</text>')
    return "\n".join([*parts, *_svg_axis_labels(spec, ml, mr, mt, mb, pal), "</svg>"])


def render_chart_svg(spec: ChartSpec | Mapping[str, Any]) -> str:
    """Render any supported scientific `ChartSpec` to well-formed standalone SVG XML."""
    cspec = spec if isinstance(spec, ChartSpec) else ChartSpec.from_dict(spec)
    pal = CHART_THEMES.get(cspec.theme, CHART_THEMES["paper"])
    k = _CHART_KIND_ALIASES.get(cspec.kind.lower().strip(), cspec.kind.lower().strip())
    renderers = {
        "bar": _render_bar_svg, "grouped_bar": _render_bar_svg, "horizontal_bar": _render_horizontal_bar_svg,
        "stacked_bar": _render_stacked_bar_svg, "line": _render_line_svg, "scatter": _render_scatter_svg,
        "heatmap": _render_heatmap_svg, "box_plot": _render_box_plot_svg, "error_bar": _render_error_bar_svg,
        "forest_plot": _render_forest_plot_svg,
    }
    if k not in renderers:
        raise ValueError(f"Unsupported chart kind: {cspec.kind!r}")
    return renderers[k](cspec, pal)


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


__all__ = [
    "CHART_PALETTE", "CHART_THEMES", "FONT_STACK", "OKABE_ITO_PALETTE", "SUPPORTED_CHART_TYPES",
    "ChartSeries", "ChartSpec", "compute_ols_regression", "export_chart", "render_chart_svg",
]

"""Scientific Chart Spec, Statistics & SVG Primitives (`_charts_core.py`, L3)."""

from __future__ import annotations

import math
import unicodedata
from dataclasses import dataclass, field
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple
from xml.sax.saxutils import escape as xml_escape

FONT_STACK = "'DejaVu Sans', 'Segoe UI', 'Noto Sans', Arial, sans-serif"
OKABE_ITO_PALETTE: Tuple[str, ...] = (
    "#0072B2", "#E69F00", "#009E73", "#CC79A7",
    "#56B4E9", "#D55E00", "#F0E442", "#000000",
)
CHART_PALETTE: Tuple[str, ...] = OKABE_ITO_PALETTE
SUPPORTED_CHART_TYPES: Tuple[str, ...] = (
    "bar", "grouped_bar", "horizontal_bar", "stacked_bar", "line",
    "scatter", "heatmap", "box_plot", "error_bar", "forest_plot",
)
_CHART_KIND_ALIASES: Dict[str, str] = {
    "bar": "bar", "grouped_bar": "grouped_bar", "horizontal_bar": "horizontal_bar",
    "stacked_bar": "stacked_bar", "stackedbar": "stacked_bar", "line": "line",
    "scatter": "scatter", "heatmap": "heatmap", "box_plot": "box_plot",
    "boxplot": "box_plot", "error_bar": "error_bar", "errorbar": "error_bar",
    "forest_plot": "forest_plot", "forestplot": "forest_plot",
}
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
    errors: List[float] = field(default_factory=list)
    ci_low: List[float] = field(default_factory=list)
    ci_high: List[float] = field(default_factory=list)
    weights: List[float] = field(default_factory=list)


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
    reference_value: Optional[float] = None

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> ChartSpec:
        raw_kind = str(data.get("kind") or "bar").strip().lower()
        kind = _CHART_KIND_ALIASES.get(raw_kind, raw_kind)
        labels = [str(x) for x in (data.get("labels") or [])]
        series: List[ChartSeries] = []
        for i, s in enumerate(data.get("series") or []):
            if isinstance(s, ChartSeries):
                series.append(s)
            elif isinstance(s, Mapping):
                raw_vals = s.get("values")
                vals = raw_vals if isinstance(raw_vals, Sequence) and not isinstance(raw_vals, (str, bytes)) else (s.get("samples") or [])
                series.append(ChartSeries(
                    name=str(s.get("name") or f"Series {i + 1}"),
                    values=[float(v) for v in vals],
                    points=[(float(p[0]), float(p[1])) for p in (s.get("points") or [])],
                    color=str(s.get("color") or ""),
                    errors=[float(v) for v in (s.get("errors") or [])],
                    ci_low=[float(v) for v in (s.get("ci_low") or s.get("lower") or [])],
                    ci_high=[float(v) for v in (s.get("ci_high") or s.get("upper") or [])],
                    weights=[float(v) for v in (s.get("weights") or [])],
                ))
        studies = data.get("studies")
        if not series and isinstance(studies, Sequence) and not isinstance(studies, (str, bytes)):
            st_lbls, ests, lows, highs, wts = [], [], [], [], []
            for idx, st in enumerate(studies):
                if not isinstance(st, Mapping):
                    continue
                st_lbls.append(str(st.get("label") or st.get("name") or f"Study {idx + 1}"))
                est = float(st.get("effect", st.get("estimate", st.get("value", 0.0))))
                ests.append(est)
                lows.append(float(st.get("ci_low", st.get("lower", est))))
                highs.append(float(st.get("ci_high", st.get("upper", est))))
                wts.append(float(st.get("weight", 1.0)))
            if ests:
                labels = labels or st_lbls
                series = [ChartSeries(name="Effect", values=ests, ci_low=lows, ci_high=highs, weights=wts)]
        ref_raw = data.get("reference_value", data.get("null_value"))
        return cls(
            kind=kind, title=str(data.get("title") or ""), x_label=str(data.get("x_label") or ""),
            y_label=str(data.get("y_label") or ""), labels=labels,
            row_labels=[str(x) for x in (data.get("row_labels") or [])], series=series,
            matrix=[[float(v) for v in row] for row in (data.get("matrix") or [])],
            theme=str(data.get("theme") or "paper").lower(), width=int(data.get("width") or 800),
            height=int(data.get("height") or 500), show_values=bool(data.get("show_values", True)),
            show_regression=bool(data.get("show_regression", True)),
            reference_value=float(ref_raw) if ref_raw is not None else None,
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
    return sum(0.0 if unicodedata.combining(ch) else ((1.0 if unicodedata.east_asian_width(ch) in {"W", "F"} else 0.58) * font_size) for ch in text)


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
    return series.color or OKABE_ITO_PALETTE[idx % len(OKABE_ITO_PALETTE)]


def _percentile(sorted_vals: Sequence[float], p: float) -> float:
    if not sorted_vals:
        return 0.0
    if len(sorted_vals) == 1:
        return float(sorted_vals[0])
    pos = (len(sorted_vals) - 1) * p
    lo = int(math.floor(pos))
    hi = min(len(sorted_vals) - 1, lo + 1)
    return float(sorted_vals[lo]) + (pos - lo) * (float(sorted_vals[hi]) - float(sorted_vals[lo]))


def _box_stats(values: Sequence[float]) -> Tuple[float, float, float, float, float, List[float]]:
    sv = sorted(float(v) for v in values) if values else [0.0]
    q1, med, q3 = _percentile(sv, 0.25), _percentile(sv, 0.50), _percentile(sv, 0.75)
    iqr = q3 - q1
    lo_fence, hi_fence = q1 - 1.5 * iqr, q3 + 1.5 * iqr
    inliers = [v for v in sv if lo_fence <= v <= hi_fence] or sv
    outliers = [v for v in sv if v < lo_fence or v > hi_fence]
    return min(inliers), q1, med, q3, max(inliers), outliers


def _svg_open(spec: ChartSpec, pal: Dict[str, str], desc: str = "") -> List[str]:
    w, h = spec.width, spec.height
    title_txt = spec.title or "KAS Scientific Chart"
    desc_txt = desc or f"{spec.kind} scientific chart: {title_txt}"
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" role="img" viewBox="0 0 {w} {h}" width="{w}" height="{h}">',
        f"<title>{xml_escape(title_txt)}</title>",
        f"<desc>{xml_escape(desc_txt)}</desc>",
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


def _svg_y_grid(ticks: Sequence[float], ml: float, pw: float, scale_y: Any, pal: Dict[str, str]) -> List[str]:
    out: List[str] = []
    for t in ticks:
        ty = scale_y(t)
        out.append(f'<line x1="{ml:.1f}" y1="{ty:.1f}" x2="{ml + pw:.1f}" y2="{ty:.1f}" stroke="{pal["grid"]}" stroke-dasharray="3,3"/>')
        out.append(f'<text x="{ml - 8:.1f}" y="{ty + 4:.1f}" fill="{pal["muted"]}" font-family="{FONT_STACK}" font-size="11" text-anchor="end">{xml_escape(_fmt_num(t))}</text>')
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


def _std_margins(spec: ChartSpec, multi_series: bool) -> Tuple[float, float, float, float, float, float]:
    ml, mr = 72.0, 32.0
    mt = (74.0 if multi_series else 54.0) if spec.title else 40.0
    mb = 68.0 if spec.x_label else 48.0
    return ml, mr, mt, mb, spec.width - ml - mr, spec.height - mt - mb


def _heat_color(norm: float, dark: bool) -> Tuple[str, str]:
    t = max(0.0, min(1.0, norm))
    r, g, b = ((int(round(30 + 26 * t)), int(round(41 + 148 * t)), int(round(59 + 189 * t))) if dark else (int(round(239 - 210 * t)), int(round(246 - 168 * t)), int(round(255 - 39 * t))))
    return f"#{r:02X}{g:02X}{b:02X}", ("#0F172A" if (0.299 * r + 0.587 * g + 0.114 * b) > 145 else "#FFFFFF")

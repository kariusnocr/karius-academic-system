"""SI Dimensional & Unit Consistency Checker — BIPM 9th Edition (`_formula_si.py`, L3).

Base vector order: (M, L, T, I, Theta, N, J).
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

DimVec = Tuple[int, int, int, int, int, int, int]

_NONSTANDARD_SI: Dict[str, str] = {
    "Kg": "kg", "KG": "kg", "kgs": "kg", "Km": "km", "KM": "km", "kms": "km",
    "KHz": "kHz", "KHZ": "kHz", "khz": "kHz", "MHZ": "MHz", "mhz": "MHz", "GHZ": "GHz", "ghz": "GHz", "hz": "Hz",
    "kpa": "kPa", "mpa": "MPa", "gpa": "GPa",
    "sec": "s", "secs": "s", "Sec": "s", "Secs": "s", "msec": "ms",
    "gms": "g", "gm": "g", "grms": "g", "cc": "cm³", "mps": "m/s", "kph": "km/h", "kmph": "km/h",
}
_NONSTANDARD_RE = re.compile(
    r"(?<![A-Za-z0-9_\\])(\d+(?:\.\d+)?)\s*(" + "|".join(re.escape(k) for k in sorted(_NONSTANDARD_SI, key=len, reverse=True)) + r")(?![A-Za-z0-9_])"
)
_AMBIGUOUS_MHZ_RE = re.compile(r"(?<![A-Za-z0-9_\\])(\d+(?:\.\d+)?)\s*(mHz)(?![A-Za-z0-9_])")
_MISSING_SPACE_UNIT_RE = re.compile(
    r"(?<![A-Za-z0-9_\\^])(\d+(?:\.\d+)?)"
    r"(m/s\^?2|m/s²|m/s|km/h|m·s⁻[¹²³]|mol/L|kJ/mol|g/mol|kg/m³|g/cm³"
    r"|kg|mg|μg|µg|ng|km|cm|mm|nm|pm|mL|GHz|MHz|kHz|Hz|GPa|MPa|kPa|Pa"
    r"|kJ|MJ|mJ|kW|MW|mW|kV|mV|mA|μA|µA|mmol|mol|ms|μs|µs|ns|kΩ|MΩ|μm|µm|eV|keV|MeV|GeV|Ω|Å"
    r"|[mgNJWVAKTFHC]|s)(?![A-Za-z0-9_°])"
)

_SI_DIM_GROUPS: Tuple[Tuple[DimVec, Tuple[str, ...]], ...] = (
    ((1, 0, 0, 0, 0, 0, 0), ("kg", "g", "mg", "μg", "µg", "ng", "t")),
    ((0, 1, 0, 0, 0, 0, 0), ("m", "km", "cm", "mm", "μm", "µm", "nm", "pm", "Å")),
    ((0, 0, 1, 0, 0, 0, 0), ("s", "ms", "μs", "µs", "ns", "min", "h")),
    ((0, 0, 0, 1, 0, 0, 0), ("A", "mA", "μA", "µA")),
    ((0, 0, 0, 0, 1, 0, 0), ("K", "°C")),
    ((0, 0, 0, 0, 0, 1, 0), ("mol", "mmol")),
    ((0, 0, 0, 0, 0, 0, 1), ("cd",)),
    ((0, 0, -1, 0, 0, 0, 0), ("Hz", "kHz", "MHz", "GHz", "mHz")),
    ((1, 1, -2, 0, 0, 0, 0), ("N", "kN")),
    ((1, -1, -2, 0, 0, 0, 0), ("Pa", "kPa", "MPa", "GPa")),
    ((1, 2, -2, 0, 0, 0, 0), ("J", "kJ", "MJ", "eV", "keV", "MeV", "GeV")),
    ((1, 2, -3, 0, 0, 0, 0), ("W", "kW", "MW", "mW")),
    ((0, 0, 1, 1, 0, 0, 0), ("C",)),
    ((1, 2, -3, -1, 0, 0, 0), ("V", "kV", "mV")),
    ((1, 2, -3, -2, 0, 0, 0), ("Ω", "kΩ", "MΩ")),
    ((-1, -2, 4, 2, 0, 0, 0), ("F",)),
    ((1, 2, -2, -2, 0, 0, 0), ("H",)),
    ((1, 0, -2, -1, 0, 0, 0), ("T",)),
    ((1, 2, -2, -1, 0, 0, 0), ("Wb",)),
    ((0, 3, 0, 0, 0, 0, 0), ("L", "mL")),
)
_SI_BASE_DIMS: Dict[str, DimVec] = {u: dim for dim, units in _SI_DIM_GROUPS for u in units}
_SUP_DIGITS = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹⁻⁺", "0123456789-+")
_UNIT_ATOM_RE = re.compile(r"^([A-Za-z°μµΩÅ]+)(?:\^\{?([+-]?\d+)\}?|([⁰¹²³⁴⁵⁶⁷⁸⁹⁻⁺]+))?$")
_QTY_UNIT_PAT = r"(?:[A-Za-z°μµΩÅ]+(?:\^\{?[+-]?\d+\}?|[⁰¹²³⁴⁵⁶⁷⁸⁹⁻⁺]+)?(?:[·*/][A-Za-z°μµΩÅ]+(?:\^\{?[+-]?\d+\}?|[⁰¹²³⁴⁵⁶⁷⁸⁹⁻⁺]+)?)*)"
_QTY_RE = re.compile(rf"(?<![A-Za-z0-9_])(\d+(?:\.\d+)?)\s*({_QTY_UNIT_PAT})(?![A-Za-z0-9_])")
_ADD_QTY_RE = re.compile(
    rf"(?<![A-Za-z0-9_*/·×])(\d+(?:\.\d+)?)\s*({_QTY_UNIT_PAT})\s*([+-])\s*(\d+(?:\.\d+)?)\s*({_QTY_UNIT_PAT})(?![A-Za-z0-9_*/·×])"
)
_EQ_EXPR_PAT = rf"(?:\d+(?:\.\d+)?\s*{_QTY_UNIT_PAT}(?:\s*[*/·×+-]\s*\d+(?:\.\d+)?\s*{_QTY_UNIT_PAT})*)"
_EQ_SPAN_RE = re.compile(rf"(?<![A-Za-z0-9_=<>!])({_EQ_EXPR_PAT})\s*=\s*({_EQ_EXPR_PAT})(?![A-Za-z0-9_=])")


def _dim_combine(a: DimVec, b: DimVec, sign: int = 1) -> DimVec:
    return (a[0] + sign * b[0], a[1] + sign * b[1], a[2] + sign * b[2], a[3] + sign * b[3], a[4] + sign * b[4], a[5] + sign * b[5], a[6] + sign * b[6])


def _dim_scale(a: DimVec, power: int) -> DimVec:
    return (a[0] * power, a[1] * power, a[2] * power, a[3] * power, a[4] * power, a[5] * power, a[6] * power)


def _parse_unit_dim(unit_str: str) -> Optional[DimVec]:
    parts = re.split(r"([*/·])", unit_str.strip())
    acc: DimVec = (0, 0, 0, 0, 0, 0, 0)
    sign, seen = 1, False
    for tok in parts:
        if not tok:
            continue
        if tok in {"*", "·", "/"}:
            sign = -1 if tok == "/" else 1
            continue
        m = _UNIT_ATOM_RE.match(tok)
        if not m or (base_d := _SI_BASE_DIMS.get(m.group(1))) is None:
            return None
        exp_raw = m.group(2) or (m.group(3).translate(_SUP_DIGITS) if m.group(3) else "1")
        try:
            exp = int(exp_raw)
        except ValueError:
            return None
        acc, seen = _dim_combine(acc, _dim_scale(base_d, exp), sign), True
    return acc if seen else None


def _eval_side_dim(expr: str) -> Tuple[Optional[DimVec], bool]:
    terms = [t.strip() for t in re.split(r"(?<=\S)\s+[+-]\s+(?=\S)", expr.strip()) if t.strip()]
    if not terms:
        return None, False
    dims: List[DimVec] = []
    for term in terms:
        cur: Optional[DimVec] = None
        sign = 1
        for ftok in (tok for tok in re.split(r"(?:\s+([*/·×])\s+|\s*([*/·×])\s*(?=\d))", term) if tok):
            if ftok in {"*", "·", "×", "/"}:
                sign = -1 if ftok == "/" else 1
                continue
            mq = _QTY_RE.fullmatch(ftok.strip())
            ud = _parse_unit_dim(mq.group(2)) if mq else _parse_unit_dim(ftok.strip())
            if ud is None:
                return None, False
            cur = ud if cur is None else _dim_combine(cur, ud, sign)
        if cur is None:
            return None, False
        dims.append(cur)
    return (None, True) if any(d != dims[0] for d in dims[1:]) else (dims[0], False)


def _fmt_dim(d: DimVec) -> str:
    names = ("M", "L", "T", "I", "Theta", "N", "J")
    return " ".join(f"{nm}^{v}" if v != 1 else nm for nm, v in zip(names, d, strict=True) if v != 0) or "1"


def _scan_si_hygiene(text: str, findings: List[Dict[str, Any]]) -> None:
    findings.extend(
        {
            "code": "nonstandard_si_unit", "severity": "warning", "match": m.group(0), "span": (m.start(), m.end()),
            "suggestion": f"{m.group(1)} {_NONSTANDARD_SI[m.group(2)]}",
            "message": f"Non-standard SI unit '{m.group(2)}'; use '{_NONSTANDARD_SI[m.group(2)]}'.",
        }
        for m in _NONSTANDARD_RE.finditer(text)
    )
    findings.extend(
        {
            "code": "ambiguous_si_prefix", "severity": "warning", "match": m.group(0), "span": (m.start(), m.end()),
            "suggestion": f"{m.group(1)} MHz (if megahertz) or {m.group(1)} mHz (if millihertz)",
            "message": "Ambiguous SI frequency prefix 'mHz' (millihertz, 10^-3 Hz) vs 'MHz' (megahertz, 10^6 Hz).",
        }
        for m in _AMBIGUOUS_MHZ_RE.finditer(text)
    )
    findings.extend(
        {
            "code": "missing_unit_space", "severity": "warning", "match": m.group(0), "span": (m.start(), m.end()),
            "suggestion": f"{m.group(1)} {m.group(2)}",
            "message": f"Missing space between numeric value '{m.group(1)}' and SI unit '{m.group(2)}'.",
        }
        for m in _MISSING_SPACE_UNIT_RE.finditer(text)
        if not (m.group(2) == "s" and re.fullmatch(r"(?:1[5-9]\d0|20\d0)", m.group(1)))
    )


def _scan_dimensional_mismatches(text: str, findings: List[Dict[str, Any]]) -> None:
    for m in _ADD_QTY_RE.finditer(text):
        before = text[: m.start()].rstrip()
        after = text[m.end() :].lstrip()
        if (before and before[-1] in "*/·×") or (after and after[0] in "*/·×"):
            continue
        d1, d2 = _parse_unit_dim(m.group(2)), _parse_unit_dim(m.group(5))
        if d1 is not None and d2 is not None and d1 != d2:
            findings.append({
                "code": "dimensional_mismatch", "severity": "error", "match": m.group(0), "span": (m.start(), m.end()),
                "suggestion": f"Ensure both terms share compatible SI dimensions ({_fmt_dim(d1)} vs {_fmt_dim(d2)}).",
                "message": f"Incompatible SI dimensions: '{m.group(2)}' [{_fmt_dim(d1)}] vs '{m.group(5)}' [{_fmt_dim(d2)}].",
            })
    for m in _EQ_SPAN_RE.finditer(text):
        lhs_d, lhs_bad = _eval_side_dim(m.group(1))
        rhs_d, rhs_bad = _eval_side_dim(m.group(2))
        if not lhs_bad and not rhs_bad and lhs_d is not None and rhs_d is not None and lhs_d != rhs_d:
            findings.append({
                "code": "dimensional_mismatch", "severity": "error", "match": m.group(0), "span": (m.start(), m.end()),
                "suggestion": f"Match equation dimensions: LHS [{_fmt_dim(lhs_d)}] != RHS [{_fmt_dim(rhs_d)}].",
                "message": f"Equation dimensional mismatch: '{m.group(1)}' [{_fmt_dim(lhs_d)}] != '{m.group(2)}' [{_fmt_dim(rhs_d)}].",
            })


def check_si_dimensions(text: str) -> List[Dict[str, Any]]:
    """Audit SI unit formatting, ambiguous prefixes, spacing, and dimensional consistency (NFC-safe)."""
    if not text:
        return []
    findings: List[Dict[str, Any]] = []
    _scan_si_hygiene(text, findings)
    _scan_dimensional_mismatches(text, findings)
    seen: set[Tuple[str, Tuple[int, int]]] = set()
    deduped: List[Dict[str, Any]] = []
    for item in sorted(findings, key=lambda x: (x["span"][0], x["code"])):
        key = (str(item["code"]), tuple(item["span"]))
        if key not in seen:
            seen.add(key)
            deduped.append(item)
    return deduped

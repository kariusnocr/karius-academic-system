"""Scientific Formulas, Bidirectional OMML <-> LaTeX <-> MathML, Chemistry, Equation XRefs & NFC-Safe Normalization."""

from __future__ import annotations

import html
import re
import unicodedata
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

from karius_academic_system.studio.core.formula_omml import (
    OMML_NS,
    W_NS,
    AstNode,
    _chem_to_ast,
    _parse_latex_ast,
    check_si_dimensions,
    extract_equation_label,
    latex_to_omml,
    latex_to_omml_xml,
    omml_xml_to_latex,
    sanitize_bookmark_name,
)
from karius_academic_system.studio.core.ir import (
    BlockType,
    CanonicalDocument,
    DocBlock,
    FormulaData,
)

MATHML_NS = "http://www.w3.org/1998/Math/MathML"

__all__ = [
    "MATHML_NS",
    "OMML_NS",
    "W_NS",
    "FormulaQAResult",
    "build_formula_search_tokens",
    "check_si_dimensions",
    "detect_formula_domain",
    "extract_equation_label",
    "extract_formulas_from_text",
    "extract_si_units",
    "latex_to_mathml",
    "latex_to_omml",
    "latex_to_omml_xml",
    "latex_to_unicode_pretty",
    "mask_formulas",
    "normalize_scientific_text",
    "omml_xml_to_latex",
    "resolve_equation_xrefs",
    "resolve_equation_xrefs_in_blocks",
    "restore_formulas",
    "sanitize_bookmark_name",
    "validate_formula",
]

_SUP_MAP = str.maketrans(
    "0123456789+-=()niabcdefghjklmoprstuvwxyzABDEGHIJKLMNOPRTUVW",
    "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁼⁽⁾ⁿⁱᵃᵇᶜᵈᵉᶠᵍʰʲᵏˡᵐᵒᵖʳˢᵗᵘᵛʷˣʸᶻᴬᴮᴰᴱᴳᴴᴵᴶᴷᴸᴹᴺᴼᴾᴿᵀᵁⱽᵂ",
)
_SUB_MAP = str.maketrans("0123456789+-=()aehijklmnoprstuvx", "₀₁₂₃₄₅₆₇₈₉₊₋₌₍₎ₐₑₕᵢⱼₖₗₘₙₒₚᵣₛₜᵤᵥₓ")
_PUA_SCI_MAP: Dict[str, str] = {
    "\uf061": "α", "\uf062": "β", "\uf064": "δ", "\uf06d": "μ", "\uf070": "π", "\uf073": "σ",
    "\uf057": "Ω", "\uf0b1": "±", "\uf0a3": "≤", "\uf0b3": "≥", "\uf0b4": "×", "\uf0b9": "≠", "\uf0bb": "≈",
}
_SAFE_CF = frozenset({"\u200c", "\u200d"})


@dataclass
class FormulaQAResult:
    """Validation report for a LaTeX scientific formula."""

    valid: bool
    issues: List[str] = field(default_factory=list)
    sympy_checked: bool = False
    sympy_ok: Optional[bool] = None
    status: str = "verified"

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def _mathml_script_or_nary(kind: str, base_or_sym: str, sub_n: Any, sup_n: Any) -> str:
    sub_s = f"<mrow>{_ast_to_mathml(sub_n)}</mrow>" if sub_n else ""
    sup_s = f"<mrow>{_ast_to_mathml(sup_n)}</mrow>" if sup_n else ""
    if kind == "script":
        if sub_s and sup_s:
            return f"<msubsup>{base_or_sym}{sub_s}{sup_s}</msubsup>"
        return f"<msup>{base_or_sym}{sup_s}</msup>" if sup_s else f"<msub>{base_or_sym}{sub_s}</msub>"
    if sub_s and sup_s:
        return f"<munderover>{base_or_sym}{sub_s}{sup_s}</munderover>"
    if sub_s:
        return f"<munder>{base_or_sym}{sub_s}</munder>"
    return f"<mover>{base_or_sym}{sup_s}</mover>" if sup_s else base_or_sym


def _mathml_structured_node(node: AstNode) -> str:
    kind = node[0]
    if kind == "frac":
        return f"<mfrac><mrow>{_ast_to_mathml(node[1])}</mrow><mrow>{_ast_to_mathml(node[2])}</mrow></mfrac>"
    if kind == "sqrt":
        body, deg = _ast_to_mathml(node[1]), node[2]
        return f"<mroot><mrow>{body}</mrow><mrow>{_ast_to_mathml(deg)}</mrow></mroot>" if deg else f"<msqrt>{body}</msqrt>"
    if kind in {"script", "nary"}:
        base = _ast_to_mathml([node[1]]) if kind == "script" else f"<mo>{html.escape(node[1])}</mo>"
        return _mathml_script_or_nary(kind, base, node[2], node[3])
    if kind == "prescript":
        pre_sub = f"<mrow>{_ast_to_mathml(node[2])}</mrow>" if node[2] else "<none/>"
        pre_sup = f"<mrow>{_ast_to_mathml(node[3])}</mrow>" if node[3] else "<none/>"
        return f"<mmultiscripts>{_ast_to_mathml([node[1]])}<mprescripts/>{pre_sub}{pre_sup}</mmultiscripts>"
    if kind == "accent":
        return f"<mover><mrow>{_ast_to_mathml(node[2])}</mrow><mo>{html.escape(node[1])}</mo></mover>"
    if kind == "braket":
        beg, end, segs, sep = node[1], node[2], node[3], node[4]
        sep_ml = f"<mo>{html.escape(sep)}</mo>" if sep else ""
        inner = sep_ml.join(f"<mrow>{_ast_to_mathml(s)}</mrow>" for s in segs)
        return f"<mrow><mo>{html.escape(beg)}</mo>{inner}<mo>{html.escape(end)}</mo></mrow>"
    if kind in {"matrix", "eqarr"}:
        trs = "".join(f"<mtr>{''.join(f'<mtd>{_ast_to_mathml(c)}</mtd>' for c in r)}</mtr>" for r in node[1])
        op_c, cl_c = node[2], node[3]
        if op_c or cl_c:
            return f"<mrow><mo>{html.escape(op_c)}</mo><mtable>{trs}</mtable><mo>{html.escape(cl_c)}</mo></mrow>"
        return f"<mtable>{trs}</mtable>"
    return ""


def _mathml_node(node: AstNode) -> str:
    kind = node[0]
    if kind == "num":
        return f"<mn>{html.escape(node[1])}</mn>"
    if kind == "ident":
        return f"<mi>{html.escape(node[1])}</mi>"
    if kind in {"text", "func"}:
        return f'<mi mathvariant="normal">{html.escape(node[1])}</mi>'
    if kind == "op":
        return f"<mo>{html.escape(node[1])}</mo>" if node[1] else ""
    if kind in {"group", "chem"}:
        return f"<mrow>{_ast_to_mathml(node[1] if kind == 'group' else _chem_to_ast(node[1]))}</mrow>"
    return _mathml_structured_node(node)


def _ast_to_mathml(nodes: Sequence[AstNode]) -> str:
    return "".join(_mathml_node(n) for n in nodes)


def latex_to_mathml(latex: str) -> str:
    """Convert LaTeX to MathML (uses MIT `latex2mathml` if installed, else pure-Python fallback)."""
    expr = (latex or "").strip()
    if not expr:
        return f'<math xmlns="{MATHML_NS}"></math>'
    if not any(tok in expr for tok in (r"\ce{", r"\bra", r"\ket", r"\braket", r"\begin{align", r"\begin{cases")):
        try:
            import latex2mathml.converter as _l2m  # type: ignore[import-not-found]

            res = str(_l2m.convert(expr))
            ET.fromstring(res)
            return res
        except Exception:
            pass
    return f'<math xmlns="{MATHML_NS}"><mrow>{_ast_to_mathml(_parse_latex_ast(expr))}</mrow></math>'


def _to_script_unicode(text: str, *, sup: bool) -> str:
    mapped = text.translate(_SUP_MAP if sup else _SUB_MAP)
    if all(ch != orig or ch in " +-=()" for ch, orig in zip(mapped, text, strict=False)) or all(
        ch.isdigit() or ch in "+-()" for ch in text
    ):
        return mapped
    return f"^{text}" if sup else f"_{text}"


def _unicode_structured_node(node: AstNode) -> str:
    kind = node[0]
    if kind == "frac":
        num_s, den_s = _ast_to_unicode(node[1]).strip(), _ast_to_unicode(node[2]).strip()
        return f"{num_s if len(num_s) <= 2 else f'({num_s})'}/{den_s if len(den_s) <= 2 else f'({den_s})'}"
    if kind == "sqrt":
        body_s = _ast_to_unicode(node[1]).strip()
        deg = _to_script_unicode(_ast_to_unicode(node[2]).strip(), sup=True) if node[2] else ""
        return f"{deg}√({body_s})" if len(body_s) > 1 else f"{deg}√{body_s}"
    if kind in {"script", "nary"}:
        base = _ast_to_unicode([node[1]]).strip() if kind == "script" else node[1]
        sub_s = _to_script_unicode(_ast_to_unicode(node[2]).strip(), sup=False) if node[2] else ""
        sup_s = _to_script_unicode(_ast_to_unicode(node[3]).strip(), sup=True) if node[3] else ""
        return f"{base}{sub_s}{sup_s}{' ' if kind == 'nary' else ''}"
    if kind == "prescript":
        sub_s = _to_script_unicode(_ast_to_unicode(node[2]).strip(), sup=False) if node[2] else ""
        sup_s = _to_script_unicode(_ast_to_unicode(node[3]).strip(), sup=True) if node[3] else ""
        return f"{sub_s}{sup_s}{_ast_to_unicode([node[1]]).strip()}"
    if kind == "accent":
        return _ast_to_unicode(node[2]).strip() + node[1]
    if kind == "braket":
        beg, end, segs, sep = node[1], node[2], node[3], node[4]
        return f"{beg}{sep.join(_ast_to_unicode(s).strip() for s in segs)}{end}"
    if kind in {"matrix", "eqarr"}:
        rows_txt = "; ".join(", ".join(_ast_to_unicode(c).strip() for c in r) for r in node[1])
        return f"{{{rows_txt}}}" if node[2] == "{" else f"[{rows_txt}]"
    return ""


def _ast_to_unicode(nodes: Sequence[AstNode]) -> str:
    out: List[str] = []
    spaced_ops = {"=", "+", "→", "←", "⇌", "↔", "≤", "≥", "≠", "≈", "±", "⇒", "⇔", "≡", "∝", "∼", "↦"}
    for node in nodes:
        kind = node[0]
        if kind in {"num", "ident", "text"}:
            out.append(node[1])
        elif kind == "op":
            out.append(f" {node[1]} " if node[1] in spaced_ops else node[1])
        elif kind == "func":
            out.append(f"{node[1]} ")
        elif kind in {"group", "chem"}:
            out.append(_ast_to_unicode(node[1] if kind == "group" else _chem_to_ast(node[1])))
        else:
            out.append(_unicode_structured_node(node))
    return re.sub(r"[ \t]{2,}", " ", "".join(out)).strip()


def latex_to_unicode_pretty(latex: str) -> str:
    r"""Render LaTeX / chemistry `\ce{...}` into clean typographic Unicode for PDF/terminal."""
    expr = (latex or "").strip()
    return _ast_to_unicode(_parse_latex_ast(expr)) if expr else ""


def normalize_scientific_text(text: str) -> str:
    """Strict NFC normalization preserving H₂O, x², ℝ, ℏ, Ω, μm, Å, °C, m·s⁻² (NEVER global NFKC)."""
    if not text:
        return ""
    nfc = unicodedata.normalize("NFC", text)
    out = "".join(_PUA_SCI_MAP.get(ch, ch) for ch in nfc if ch in _SAFE_CF or unicodedata.category(ch) != "Cf")
    out = re.sub(r"(?<!\S)\+/-(?!\S)", "±", out)
    out = re.sub(r"(\d)\s*\+/-\s*(\d)", r"\1 ± \2", out)
    return re.sub(r"(\d)\s*(?:deg\s*C|oC)\b", r"\1 °C", out)


_FORMULA_SPAN_RE = re.compile(
    r"(\$\$[\s\S]+?\$\$|\\\[[\s\S]+?\\\]|<math\b[^>]*>[\s\S]*?</math>|\\\((?:[^\\]|\\(?!\)))+?\\\)"
    r"|(?<!\\)(?<!\$)\$(?!\$)(?!\s)(?:\\\$|[^$\n])+?(?<!\s)(?<!\\)\$(?!\$)(?!\d)|\\ce\{(?:[^{}]|\{[^{}]*\})*\})"
)
_EXISTING_MASK_RE = re.compile(r"<<KAS_FORMULA_(\d{4,})>>")
_SI_COMPOUND_RE = re.compile(
    r"(?:(?<=\d)\s*|\b)(m·s⁻[¹²³]|m/s\^?2|m/s|km/h|mol/L|kJ/mol|g/mol|g/cm³|kg/m³|°C|Å|μm|µm|kΩ|MΩ|Ω"
    r"|(?<=\d)\s*(?:kg|mg|μg|µg|ng|km|cm|mm|nm|pm|GHz|MHz|kHz|Hz|GPa|MPa|kPa|Pa|kJ|MJ|GeV|MeV|keV|eV|kW|MW|mW|mV|kV|mA|μA|mmol|mol|ms|μs|ns)\b"
    r"|(?<=\d)\s*(?:N|J|W|V|A|K|T|F|H|C|S|Pa|Wb|Gy|Sv|Bq|lx|lm)(?=\b|[^A-Za-z]))"
)
_CHEM_HINT_RE = re.compile(r"\\ce\{|\b(?:pH|pKa|mol/L|kJ/mol|H[₂2]O|CO[₂2]|SO[₄4]|NH[₃3]|NaCl|HCl|NaOH|CH[₄4]|O[₂2]|N[₂2])\b|⇌|<=>")
_PHYS_HINT_RE = re.compile(
    r"\\hbar|ℏ|\\nabla|∇|\\vec\{|\\Omega|Ω|°C|m·s⁻|m/s|\\lambda|\\psi|k_B|\\varepsilon_0|\\mu_0|\\bra\{|\\ket\{|\\braket\{|\bE\s*=\s*m\s*c\^?2\b|\bF\s*=\s*m\s*a\b"
)
_ALL_LABELS_RE = re.compile(r"\\label\{([^}]+)\}")
_XREF_RE = re.compile(r"\\(eqref|ref)\{([^}]+)\}")


def mask_formulas(text: str) -> Tuple[str, Dict[str, str]]:
    """Lock all math/chemistry/MathML spans into collision-free `<<KAS_FORMULA_NNNN>>` tokens."""
    if not text:
        return "", {}
    counter = max((int(m.group(1)) for m in _EXISTING_MASK_RE.finditer(text)), default=0)
    mapping: Dict[str, str] = {}

    def _repl(m: re.Match[str]) -> str:
        nonlocal counter
        counter += 1
        tok = f"<<KAS_FORMULA_{counter:04d}>>"
        mapping[tok] = m.group(0)
        return tok

    return _FORMULA_SPAN_RE.sub(_repl, text), mapping


def restore_formulas(text: str, mapping: Dict[str, str]) -> str:
    """Restore masked `<<KAS_FORMULA_NNNN>>` tokens back to original scientific spans."""
    out = text
    for tok, orig in mapping.items():
        out = out.replace(tok, orig)
    return out


def extract_si_units(text: str) -> List[str]:
    """Extract unique SI and physical measurement units from scientific text/formulas."""
    seen: set[str] = set()
    units: List[str] = []
    for m in _SI_COMPOUND_RE.finditer(text or ""):
        u = m.group(1).strip()
        if u and u not in seen:
            seen.add(u)
            units.append(u)
    return units


def detect_formula_domain(expr: str) -> str:
    """Classify a scientific formula as `chemistry`, `physics`, or `math`."""
    if _CHEM_HINT_RE.search(expr or ""):
        return "chemistry"
    return "physics" if (_PHYS_HINT_RE.search(expr or "") or extract_si_units(expr or "")) else "math"


def _strip_delimiters(raw: str) -> str:
    s = raw.strip()
    if (s.startswith("$$") and s.endswith("$$")) or (s.startswith(r"\[") and s.endswith(r"\]")) or (s.startswith(r"\(") and s.endswith(r"\)")):
        return s[2:-2].strip()
    return s[1:-1].strip() if (s.startswith("$") and s.endswith("$") and len(s) >= 2) else s


def _check_delimiter_balance(expr: str) -> List[str]:
    issues, counts, pairs = [], {"{": 0, "(": 0, "[": 0}, {"}": "{", ")": "(", "]": "["}
    i, n = 0, len(expr)
    while i < n:
        ch = expr[i]
        if ch == "\\" and i + 1 < n:
            i += 2
            continue
        if ch in counts:
            counts[ch] += 1
        elif ch in pairs:
            counts[pairs[ch]] -= 1
            if ch == "}" and counts["{"] < 0:
                issues.append("unmatched_closing_brace")
                break
        i += 1
    issues.extend(
        msg
        for cond, msg in (
            (counts["{"] > 0, "unclosed_brace"),
            (counts["("] != 0, "unbalanced_parentheses"),
            (counts["["] != 0, "unbalanced_brackets"),
        )
        if cond
    )
    return issues


def _check_env_and_sympy(expr: str, issues: List[str]) -> Tuple[bool, Optional[bool]]:
    env_stack: List[str] = []
    for m in re.finditer(r"\\(begin|end)\{([^}]+)\}", expr):
        if m.group(1) == "begin":
            env_stack.append(m.group(2))
        elif not env_stack or env_stack[-1] != m.group(2):
            issues.append(f"mismatched_end_env({m.group(2)})")
        else:
            env_stack.pop()
    if env_stack:
        issues.append(f"unclosed_env({','.join(env_stack)})")
    if issues or r"\ce{" in expr or r"\begin{" in expr:
        return False, None
    try:
        from sympy.parsing.latex import parse_latex  # type: ignore[import-not-found]

        parse_latex(expr)
        return True, True
    except ImportError:
        return False, None
    except Exception:
        return True, False


def validate_formula(latex: str) -> FormulaQAResult:
    """Check balanced braces/delimiters, environments, empty denominators, and optional SymPy parse."""
    expr = (latex or "").strip()
    if not expr:
        return FormulaQAResult(valid=False, issues=["empty_formula"], status="error")
    issues = _check_delimiter_balance(expr)
    left_cnt, right_cnt = len(re.findall(r"\\left\b", expr)), len(re.findall(r"\\right\b", expr))
    issues.extend(
        msg
        for cond, msg in (
            (left_cnt != right_cnt, f"unbalanced_left_right({left_cnt}!={right_cnt})"),
            (bool(re.search(r"\\(?:d|t)?frac\{(?:[^{}]|\{[^{}]*\})*\}\s*\{\s*\}", expr)), "empty_denominator"),
            (bool(re.search(r"\\(?:sqrt|ce)\{\s*\}", expr)), "empty_command_argument"),
            (bool(re.search(r"(?<!\\)[\^_]\s*$", expr)), "dangling_script_operator"),
        )
        if cond
    )
    sympy_checked, sympy_ok = _check_env_and_sympy(expr, issues)
    return FormulaQAResult(
        valid=not issues,
        issues=issues,
        sympy_checked=sympy_checked,
        sympy_ok=sympy_ok,
        status="error" if issues else ("warning" if sympy_ok is False else "verified"),
    )


def extract_formulas_from_text(text: str) -> List[FormulaData]:
    """Extract all scientific formulas from Markdown/text into structured `FormulaData` records."""
    results: List[FormulaData] = []
    for m in _FORMULA_SPAN_RE.finditer(text or ""):
        raw = m.group(0)
        if raw.startswith("<math"):
            latex, mathml, pretty, qa_st = "", raw, re.sub(r"<[^>]+>", "", raw).strip(), "verified"
        else:
            latex = _strip_delimiters(raw)
            mathml, pretty, qa_st = latex_to_mathml(latex), latex_to_unicode_pretty(latex), validate_formula(latex).status
        results.append(
            FormulaData(
                raw=raw,
                latex=latex,
                mathml=mathml,
                unicode_pretty=pretty,
                domain=detect_formula_domain(latex or raw),
                si_units=extract_si_units(latex or raw),
                qa_status=qa_st,
            )
        )
    return results


def build_formula_search_tokens(text: str) -> str:
    """Emit dual-index tokens (normalized LaTeX keywords + NFC Unicode symbols + SI units) for SQLite FTS5."""
    tokens, seen = [], set()

    def _add(tok: str) -> None:
        t = unicodedata.normalize("NFC", tok).strip()
        if t and t not in seen:
            seen.add(t)
            tokens.append(t)

    for fd in extract_formulas_from_text(text):
        for tok in (
            *re.findall(r"\\([A-Za-z]+)", fd.latex),
            *re.findall(r"[A-Za-z0-9]+", re.sub(r"\\[A-Za-z]+", " ", fd.latex)),
            *re.findall(r"[^\sA-Za-z0-9\\{}()\[\]^_,.;:]+", fd.unicode_pretty),
            fd.unicode_pretty,
            *fd.si_units,
        ):
            _add(tok)
    for unit in extract_si_units(text):
        _add(unit)
    return " ".join(tokens)


def _replace_xrefs_nfc(text: str, label_map: Dict[str, str]) -> str:
    if not text or not label_map or (r"\eqref{" not in text and r"\ref{" not in text):
        return text
    masked, fmap = mask_formulas(text)

    def _sub(m: re.Match[str]) -> str:
        cmd, lbl = m.group(1), m.group(2).strip()
        num = label_map.get(lbl)
        if not num:
            return m.group(0)
        return num if cmd == "eqref" else num.strip("()")

    resolved = _XREF_RE.sub(_sub, masked)
    return unicodedata.normalize("NFC", restore_formulas(resolved, fmap))


def _register_equation_block(blk: DocBlock, seq: int, label_map: Dict[str, str]) -> int:
    fd = blk.formula_data
    raw_latex = (fd.latex if fd and fd.latex else blk.text or (fd.raw if fd else "")).strip()
    labels = [m.group(1).strip() for m in _ALL_LABELS_RE.finditer(raw_latex) if m.group(1).strip()]
    meta_lbl = str(blk.metadata.get("equation_label") or "").strip()
    if meta_lbl and meta_lbl not in labels:
        labels.insert(0, meta_lbl)
    existing_num = ((fd.equation_number if fd else "") or str(blk.metadata.get("equation_number") or "")).strip()
    if not labels and not existing_num:
        return seq
    if existing_num:
        num_str = existing_num if existing_num.startswith("(") else f"({existing_num})"
        digits = num_str.strip("()")
        seq = max(seq, int(digits)) if digits.isdigit() else seq + 1
    else:
        seq += 1
        num_str = f"({seq})"
    cleaned_latex = _ALL_LABELS_RE.sub("", raw_latex).strip()
    if fd is None:
        blk.formula_data = FormulaData(raw=raw_latex, latex=cleaned_latex, equation_number=num_str, domain=detect_formula_domain(cleaned_latex))
    else:
        fd.latex = cleaned_latex
        fd.equation_number = num_str
    blk.text = cleaned_latex
    blk.metadata["equation_number"] = num_str
    if labels:
        blk.metadata["equation_label"] = labels[0]
        for lbl in labels:
            label_map[lbl] = num_str
    return seq


def resolve_equation_xrefs_in_blocks(blocks: Sequence[DocBlock]) -> Dict[str, str]:
    r"""Scan display equations for `\label{...}`, assign `(1)`, `(2)`, ... and resolve `\eqref`/`\ref` in prose (NFC-safe)."""
    label_map: Dict[str, str] = {}
    seq = 0
    for blk in blocks:
        if blk.block_type == BlockType.EQUATION:
            seq = _register_equation_block(blk, seq, label_map)
    if not label_map:
        return label_map
    for blk in blocks:
        if blk.block_type in {BlockType.CODE, BlockType.EQUATION}:
            continue
        if blk.text:
            blk.text = _replace_xrefs_nfc(blk.text, label_map)
        for run in blk.runs:
            if not run.code and not run.latex and run.text:
                run.text = _replace_xrefs_nfc(run.text, label_map)
        if blk.table_data is not None:
            blk.table_data.caption = _replace_xrefs_nfc(blk.table_data.caption, label_map)
            blk.table_data.rows = [[_replace_xrefs_nfc(c, label_map) for c in row] for row in blk.table_data.rows]
    return label_map


def resolve_equation_xrefs(doc: Union[CanonicalDocument, Sequence[DocBlock]]) -> Dict[str, str]:
    r"""Resolve equation labels and `\eqref`/`\ref` cross-references across a `CanonicalDocument` or block list."""
    if isinstance(doc, CanonicalDocument):
        label_map = resolve_equation_xrefs_in_blocks(doc.blocks)
        if label_map:
            for fn in doc.footnotes:
                fn.text = _replace_xrefs_nfc(fn.text, label_map)
        return label_map
    return resolve_equation_xrefs_in_blocks(doc)

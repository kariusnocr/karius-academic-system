"""Scientific Formulas, Bidirectional OMML <-> LaTeX <-> MathML, Chemistry & NFC-Safe Normalization."""

from __future__ import annotations

import html
import re
import unicodedata
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

from karius_academic_system.studio.core.ir import FormulaData

OMML_NS = "http://schemas.openxmlformats.org/officeDocument/2006/math"
W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
MATHML_NS = "http://www.w3.org/1998/Math/MathML"

_LATEX_SYMBOLS: Dict[str, str] = {
    "alpha": "α", "beta": "β", "gamma": "γ", "delta": "δ", "epsilon": "ϵ", "varepsilon": "ε", "zeta": "ζ", "eta": "η", "theta": "θ", "vartheta": "ϑ", "iota": "ι", "kappa": "κ",
    "lambda": "λ", "mu": "μ", "nu": "ν", "xi": "ξ", "pi": "π", "varpi": "ϖ", "rho": "ρ", "varrho": "ϱ", "sigma": "σ", "varsigma": "ς", "tau": "τ", "upsilon": "υ",
    "phi": "ϕ", "varphi": "φ", "chi": "χ", "psi": "ψ", "omega": "ω", "Gamma": "Γ", "Delta": "Δ", "Theta": "Θ", "Lambda": "Λ", "Xi": "Ξ", "Pi": "Π", "Sigma": "Σ", "Upsilon": "Υ", "Phi": "Φ", "Psi": "Ψ", "Omega": "Ω",
    "pm": "±", "mp": "∓", "times": "×", "div": "÷", "cdot": "·", "ast": "∗", "star": "⋆", "circ": "∘", "bullet": "•", "oplus": "⊕", "otimes": "⊗", "dagger": "†",
    "le": "≤", "leq": "≤", "ge": "≥", "geq": "≥", "ne": "≠", "neq": "≠", "approx": "≈", "equiv": "≡", "sim": "∼", "simeq": "≃", "cong": "≅", "propto": "∝", "ll": "≪", "gg": "≫",
    "subset": "⊂", "subseteq": "⊆", "supset": "⊃", "supseteq": "⊇", "in": "∈", "notin": "∉", "ni": "∋", "cup": "∪", "cap": "∩", "emptyset": "∅", "varnothing": "∅",
    "forall": "∀", "exists": "∃", "neg": "¬", "lnot": "¬", "wedge": "∧", "vee": "∨", "to": "→", "rightarrow": "→", "leftarrow": "←", "leftrightarrow": "↔", "mapsto": "↦",
    "Rightarrow": "⇒", "Leftarrow": "⇐", "Leftrightarrow": "⇔", "rightleftharpoons": "⇌", "infty": "∞", "partial": "∂", "nabla": "∇", "hbar": "ℏ", "ell": "ℓ", "aleph": "ℵ",
    "Re": "ℜ", "Im": "ℑ", "angle": "∠", "perp": "⊥", "parallel": "∥", "degree": "°", "ldots": "…", "cdots": "⋯", "dots": "…", "AA": "Å", "angstrom": "Å", "micro": "μ",
    "sum": "∑", "prod": "∏", "int": "∫", "iint": "∬", "iiint": "∭", "oint": "∮", "bigcup": "⋃", "bigcap": "⋂", "quad": " ", "qquad": "  ", ",": " ", ";": " ", "!": "",
}
_BLACKBOARD: Dict[str, str] = {"R": "ℝ", "N": "ℕ", "Z": "ℤ", "Q": "ℚ", "C": "ℂ", "H": "ℍ", "P": "ℙ", "E": "𝔼"}
_UNICODE_TO_LATEX: Dict[str, str] = {
    **{v: f"\\{k}" for k, v in _LATEX_SYMBOLS.items() if k.isalpha() and len(v) == 1},
    **{v: rf"\mathbb{{{k}}}" for k, v in _BLACKBOARD.items()},
    "μ": r"\mu", "≤": r"\le", "≥": r"\ge", "≠": r"\ne", "→": r"\to", "¬": r"\neg", "∅": r"\emptyset", "°": r"^\circ", "−": "-",
}
_NARY_CHARS: Dict[str, str] = {"sum": "∑", "prod": "∏", "int": "∫", "iint": "∬", "iiint": "∭", "oint": "∮", "bigcup": "⋃", "bigcap": "⋂"}
_NARY_REV: Dict[str, str] = {v: f"\\{k}" for k, v in _NARY_CHARS.items()}
_ACCENTS: Dict[str, str] = {"vec": "\u20d7", "hat": "\u0302", "bar": "\u0304", "tilde": "\u0303", "dot": "\u0307", "ddot": "\u0308", "overline": "\u0305"}
_ACCENT_REV: Dict[str, str] = {"\u20d7": r"\vec", "\u0302": r"\hat", "^": r"\hat", "\u0304": r"\bar", "\u0305": r"\overline", "¯": r"\bar", "\u0303": r"\tilde", "~": r"\tilde", "\u0307": r"\dot", "\u0308": r"\ddot"}
_FUNCS = frozenset({"sin", "cos", "tan", "cot", "sec", "csc", "arcsin", "arccos", "arctan", "sinh", "cosh", "tanh", "log", "ln", "exp", "lim", "sup", "inf", "max", "min", "det", "dim", "ker", "arg", "gcd", "deg"})
_SUP_MAP = str.maketrans("0123456789+-=()niabcdefghjklmoprstuvwxyzABDEGHIJKLMNOPRTUVW", "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁼⁽⁾ⁿⁱᵃᵇᶜᵈᵉᶠᵍʰʲᵏˡᵐᵒᵖʳˢᵗᵘᵛʷˣʸᶻᴬᴮᴰᴱᴳᴴᴵᴶᴷᴸᴹᴺᴼᴾᴿᵀᵁⱽᵂ")
_SUB_MAP = str.maketrans("0123456789+-=()aehijklmnoprstuvx", "₀₁₂₃₄₅₆₇₈₉₊₋₌₍₎ₐₑₕᵢⱼₖₗₘₙₒₚᵣₛₜᵤᵥₓ")
_PUA_SCI_MAP: Dict[str, str] = {"\uf061": "α", "\uf062": "β", "\uf064": "δ", "\uf06d": "μ", "\uf070": "π", "\uf073": "σ", "\uf057": "Ω", "\uf0b1": "±", "\uf0a3": "≤", "\uf0b3": "≥", "\uf0b4": "×", "\uf0b9": "≠", "\uf0bb": "≈"}
_SAFE_CF = frozenset({"\u200c", "\u200d"})
AstNode = Tuple[Any, ...]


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


def _local_tag(el: ET.Element) -> str:
    return el.tag.rsplit("}", 1)[-1] if "}" in el.tag else el.tag


def _omml_child(el: ET.Element, name: str) -> Optional[ET.Element]:
    return next((c for c in el if _local_tag(c) == name), None)


def _omml_val(el: Optional[ET.Element], default: str = "") -> str:
    return default if el is None else (el.attrib.get(f"{{{OMML_NS}}}val") or el.attrib.get("val") or default)


def _unicode_text_to_latex(raw: str) -> str:
    n = len(raw)
    return "".join((cmd + (" " if cmd.startswith("\\") and i + 1 < n and raw[i + 1].isalpha() else "")) if (cmd := _UNICODE_TO_LATEX.get(ch)) else ch for i, ch in enumerate(raw))


def _wrap_script_arg(s: str) -> str:
    st = s.strip()
    return st if len(st) == 1 and st.isalnum() else f"{{{st}}}"


def _omml_children(el: Optional[ET.Element]) -> str:
    return "" if el is None else "".join(_omml_node_to_latex(c) for c in el)


def _omml_nary_to_latex(el: ET.Element) -> str:
    pr = _omml_child(el, "naryPr")
    chr_val = _omml_val(_omml_child(pr, "chr") if pr is not None else None, "∫")
    op = _NARY_REV.get(chr_val, _unicode_text_to_latex(chr_val) or r"\int")
    sub, sup, body = _omml_children(_omml_child(el, "sub")).strip(), _omml_children(_omml_child(el, "sup")).strip(), _omml_children(_omml_child(el, "e")).strip()
    return f"{op}{f'_{_wrap_script_arg(sub)}' if sub else ''}{f'^{_wrap_script_arg(sup)}' if sup else ''}{f' {body}' if body else ''}"


def _omml_node_to_latex(el: ET.Element) -> str:
    tag = _local_tag(el)
    if tag in {"oMathPara", "oMath", "e", "num", "den", "sub", "sup", "deg", "fName", "lim"}:
        return " ".join(p for c in el if (p := _omml_node_to_latex(c))) if tag == "oMathPara" else _omml_children(el)
    if tag == "r":
        return "".join(_unicode_text_to_latex(c.text or "") for c in el if _local_tag(c) == "t")
    if tag == "t":
        return _unicode_text_to_latex(el.text or "")
    if tag == "f":
        return rf"\frac{{{_omml_children(_omml_child(el, 'num')).strip()}}}{{{_omml_children(_omml_child(el, 'den')).strip()}}}"
    if tag == "sSup":
        return f"{_omml_children(_omml_child(el, 'e')).strip()}^{_wrap_script_arg(_omml_children(_omml_child(el, 'sup')))}"
    if tag == "sSub":
        return f"{_omml_children(_omml_child(el, 'e')).strip()}_{_wrap_script_arg(_omml_children(_omml_child(el, 'sub')))}"
    if tag == "sSubSup":
        return f"{_omml_children(_omml_child(el, 'e')).strip()}_{_wrap_script_arg(_omml_children(_omml_child(el, 'sub')))}^{_wrap_script_arg(_omml_children(_omml_child(el, 'sup')))}"
    if tag == "rad":
        deg, body = _omml_children(_omml_child(el, "deg")).strip(), _omml_children(_omml_child(el, "e")).strip()
        return rf"\sqrt[{deg}]{{{body}}}" if deg else rf"\sqrt{{{body}}}"
    if tag == "nary":
        return _omml_nary_to_latex(el)
    if tag == "m":
        rows = [" & ".join(_omml_children(e).strip() for e in mr if _local_tag(e) == "e") for mr in el if _local_tag(mr) == "mr"]
        return r"\begin{matrix} " + r" \\ ".join(rows) + r" \end{matrix}"
    if tag == "d":
        pr = _omml_child(el, "dPr")
        beg, end, sep = _omml_val(_omml_child(pr, "begChr") if pr is not None else None, "("), _omml_val(_omml_child(pr, "endChr") if pr is not None else None, ")"), _omml_val(_omml_child(pr, "sepChr") if pr is not None else None, ",")
        return rf"\left{beg}{f'{sep} '.join(_omml_children(e).strip() for e in el if _local_tag(e) == 'e')}\right{end}"
    if tag == "acc":
        pr = _omml_child(el, "accPr")
        cmd = _ACCENT_REV.get(_omml_val(_omml_child(pr, "chr") if pr is not None else None, "\u0302"), r"\hat")
        return rf"{cmd}{{{_omml_children(_omml_child(el, 'e')).strip()}}}"
    if tag == "bar":
        return rf"\overline{{{_omml_children(_omml_child(el, 'e')).strip()}}}"
    if tag == "func":
        fn, arg = _omml_children(_omml_child(el, "fName")).strip(), _omml_children(_omml_child(el, "e")).strip()
        prefix = ("\\" + fn) if fn in _FUNCS else fn
        return f"{prefix} {arg}".strip()
    return _omml_children(el)


def omml_xml_to_latex(elem_or_xml: Union[ET.Element, str, bytes]) -> str:
    """Convert a Word OOXML `<m:oMath>` / `<m:oMathPara>` element or XML string into clean LaTeX."""
    if isinstance(elem_or_xml, ET.Element):
        root = elem_or_xml
    else:
        raw = (elem_or_xml.decode("utf-8") if isinstance(elem_or_xml, bytes) else str(elem_or_xml)).strip()
        if not raw:
            return ""
        try:
            root = ET.fromstring(raw)
        except ET.ParseError:
            root = ET.fromstring(f'<root xmlns:m="{OMML_NS}" xmlns:w="{W_NS}">{raw}</root>')
    return re.sub(r"[ \t]{2,}", " ", _omml_node_to_latex(root)).strip()


def _read_balanced(src: str, pos: int, open_c: str, close_c: str) -> Tuple[str, int]:
    if pos >= len(src) or src[pos] != open_c:
        return "", pos
    depth, i = 0, pos
    while i < len(src):
        ch = src[i]
        if ch == "\\" and i + 1 < len(src):
            i += 2
            continue
        depth += 1 if ch == open_c else (-1 if ch == close_c else 0)
        if depth == 0:
            return src[pos + 1 : i], i + 1
        i += 1
    return src[pos + 1 :], len(src)


def _skip_ws(src: str, pos: int) -> int:
    while pos < len(src) and src[pos].isspace():
        pos += 1
    return pos


def _read_arg(src: str, pos: int) -> Tuple[List[AstNode], int]:
    pos = _skip_ws(src, pos)
    if pos >= len(src):
        return [], pos
    if src[pos] == "{":
        inner, nxt = _read_balanced(src, pos, "{", "}")
        return _parse_latex_ast(inner), nxt
    node, nxt = _parse_atom(src, pos)
    return ([node] if node is not None else []), nxt


def _parse_begin_env(src: str, pos: int) -> Tuple[AstNode, int]:
    env, i = _read_balanced(src, _skip_ws(src, pos), "{", "}")
    end_tok = rf"\end{{{env}}}"
    end_idx = src.find(end_tok, i)
    body_raw, nxt = (src[i:end_idx], end_idx + len(end_tok)) if end_idx >= 0 else (src[i:], len(src))
    rows = [[_parse_latex_ast(c.strip()) for c in row.split("&")] for row in re.split(r"\\\\", body_raw.strip()) if row.strip()]
    op_c, cl_c = {"pmatrix": ("(", ")"), "bmatrix": ("[", "]"), "vmatrix": ("|", "|"), "Bmatrix": ("{", "}"), "cases": ("{", "")}.get(env, ("", ""))
    return ("matrix", rows, op_c, cl_c), nxt


def _parse_command(src: str, pos: int) -> Tuple[Optional[AstNode], int]:
    n, i = len(src), pos + 1
    if i >= n:
        return None, n
    if not src[i].isalpha():
        sym = _LATEX_SYMBOLS.get(src[i], src[i])
        return (("op", sym) if sym else None), i + 1
    while i < n and src[i].isalpha():
        i += 1
    cmd = src[pos + 1 : i]
    if cmd in {"frac", "dfrac", "tfrac"}:
        num, i = _read_arg(src, i)
        den, i = _read_arg(src, i)
        return ("frac", num, den), i
    if cmd == "sqrt":
        i, deg = _skip_ws(src, i), None
        if i < n and src[i] == "[":
            d_raw, i = _read_balanced(src, i, "[", "]")
            deg = _parse_latex_ast(d_raw)
        body, i = _read_arg(src, i)
        return ("sqrt", body, deg), i
    if cmd == "ce":
        chem_raw, i = _read_balanced(src, _skip_ws(src, i), "{", "}")
        return ("chem", chem_raw.strip()), i
    if cmd in {"text", "mathrm", "textrm", "operatorname", "si", "unit"}:
        txt, i = _read_balanced(src, _skip_ws(src, i), "{", "}")
        return ("text", txt), i
    if cmd == "mathbb":
        txt, i = _read_balanced(src, _skip_ws(src, i), "{", "}")
        return ("ident", "".join(_BLACKBOARD.get(c, c) for c in txt)), i
    if cmd in _ACCENTS:
        body, i = _read_arg(src, i)
        return ("accent", _ACCENTS[cmd], body), i
    if cmd in _NARY_CHARS:
        return ("nary", _NARY_CHARS[cmd], None, None), i
    if cmd in _FUNCS:
        return ("func", cmd), i
    if cmd == "begin":
        return _parse_begin_env(src, i)
    if cmd in {"left", "right"}:
        i = _skip_ws(src, i)
        if i < n:
            dch = src[i + 1] if src[i] == "\\" and i + 1 < n else src[i]
            return ("op", "" if dch == "." else dch), i + (2 if src[i] == "\\" else 1)
        return None, i
    mapped = _LATEX_SYMBOLS.get(cmd)
    return (("ident" if mapped.isalpha() else "op", mapped) if mapped is not None else ("ident", cmd)), i


def _parse_atom(src: str, pos: int) -> Tuple[Optional[AstNode], int]:
    pos, n = _skip_ws(src, pos), len(src)
    if pos >= n:
        return None, n
    ch = src[pos]
    if ch == "\\":
        return _parse_command(src, pos)
    if ch == "{":
        inner, nxt = _read_balanced(src, pos, "{", "}")
        return ("group", _parse_latex_ast(inner)), nxt
    if ch.isdigit():
        j = pos
        while j < n and (src[j].isdigit() or (src[j] == "." and j + 1 < n and src[j + 1].isdigit())):
            j += 1
        return ("num", src[pos:j]), j
    return ("ident" if ch.isalpha() else "op", ch), pos + 1


def _parse_latex_ast(src: str) -> List[AstNode]:
    nodes: List[AstNode] = []
    pos, n = 0, len(src)
    while (pos := _skip_ws(src, pos)) < n:
        atom, pos = _parse_atom(src, pos)
        if atom is None:
            continue
        sub: Optional[List[AstNode]] = None
        sup: Optional[List[AstNode]] = None
        while (p2 := _skip_ws(src, pos)) < n and src[p2] in "_^":
            if src[p2] == "_":
                sub, pos = _read_arg(src, p2 + 1)
            else:
                sup, pos = _read_arg(src, p2 + 1)
        if atom[0] == "nary" and (sub is not None or sup is not None):
            nodes.append(("nary", atom[1], sub, sup))
        elif sub is not None or sup is not None:
            nodes.append(("script", atom, sub, sup))
        else:
            nodes.append(atom)
    return nodes


_CHEM_RE = re.compile(r"(<=>|<->|->|<-|\s+|[+()\[\]]|(?<![A-Za-z0-9)\]])\d+|\^\{[^}]+\}|\^\d*[+-]|\^[0-9a-zA-Z+-]+|_\{[^}]+\}|_\d+|[A-Z][a-z]?|\d+)")
_CHEM_ARROWS = {"->": "→", "<-": "←", "<=>": "⇌", "<->": "↔"}


def _chem_to_ast(expr: str) -> List[AstNode]:
    nodes: List[AstNode] = []
    for m in _CHEM_RE.finditer(expr):
        tok = m.group(0)
        if tok.isspace():
            continue
        if tok in _CHEM_ARROWS:
            nodes.append(("op", _CHEM_ARROWS[tok]))
        elif tok.startswith("^"):
            val = tok[2:-1] if tok.startswith("^{") else tok[1:]
            if nodes and nodes[-1][0] == "script" and nodes[-1][3] is None:
                nodes[-1] = ("script", nodes[-1][1], nodes[-1][2], [("text", val)])
            elif nodes:
                nodes[-1] = ("script", nodes[-1], None, [("text", val)])
            else:
                nodes.append(("text", val))
        elif tok.startswith("_"):
            val = tok[2:-1] if tok.startswith("_{") else tok[1:]
            nodes[-1] = ("script", nodes[-1], [("text", val)], None) if nodes else ("text", val)
        elif tok.isdigit() and nodes and (nodes[-1][0] in {"text", "ident"} or nodes[-1] == ("op", ")")):
            nodes[-1] = ("script", nodes[-1], [("num", tok)], None)
        elif tok.isdigit():
            nodes.append(("num", tok))
        else:
            nodes.append(("op" if tok in "+()[]" else "text", tok))
    return nodes


def _mathml_script_or_nary(kind: str, base_or_sym: str, sub_n: Any, sup_n: Any) -> str:
    sub_s, sup_s = (f"<mrow>{_ast_to_mathml(sub_n)}</mrow>" if sub_n else ""), (f"<mrow>{_ast_to_mathml(sup_n)}</mrow>" if sup_n else "")
    if kind == "script":
        return f"<msubsup>{base_or_sym}{sub_s}{sup_s}</msubsup>" if (sub_s and sup_s) else (f"<msup>{base_or_sym}{sup_s}</msup>" if sup_s else f"<msub>{base_or_sym}{sub_s}</msub>")
    return f"<munderover>{base_or_sym}{sub_s}{sup_s}</munderover>" if (sub_s and sup_s) else (f"<munder>{base_or_sym}{sub_s}</munder>" if sub_s else (f"<mover>{base_or_sym}{sup_s}</mover>" if sup_s else base_or_sym))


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
    if kind == "frac":
        return f"<mfrac><mrow>{_ast_to_mathml(node[1])}</mrow><mrow>{_ast_to_mathml(node[2])}</mrow></mfrac>"
    if kind == "sqrt":
        body, deg = _ast_to_mathml(node[1]), node[2]
        return f"<mroot><mrow>{body}</mrow><mrow>{_ast_to_mathml(deg)}</mrow></mroot>" if deg else f"<msqrt>{body}</msqrt>"
    if kind in {"script", "nary"}:
        base = _ast_to_mathml([node[1]]) if kind == "script" else f"<mo>{html.escape(node[1])}</mo>"
        return _mathml_script_or_nary(kind, base, node[2], node[3])
    if kind == "accent":
        return f"<mover><mrow>{_ast_to_mathml(node[2])}</mrow><mo>{html.escape(node[1])}</mo></mover>"
    if kind == "matrix":
        trs = "".join(f"<mtr>{''.join(f'<mtd>{_ast_to_mathml(c)}</mtd>' for c in r)}</mtr>" for r in node[1])
        op_c, cl_c = node[2], node[3]
        return f"<mrow><mo>{html.escape(op_c)}</mo><mtable>{trs}</mtable><mo>{html.escape(cl_c)}</mo></mrow>" if (op_c or cl_c) else f"<mtable>{trs}</mtable>"
    return ""


def _ast_to_mathml(nodes: Sequence[AstNode]) -> str:
    return "".join(_mathml_node(n) for n in nodes)


def latex_to_mathml(latex: str) -> str:
    """Convert LaTeX to MathML (uses MIT `latex2mathml` if installed, else pure-Python fallback)."""
    expr = (latex or "").strip()
    if not expr:
        return f'<math xmlns="{MATHML_NS}"></math>'
    if r"\ce{" not in expr:
        try:
            import latex2mathml.converter as _l2m  # type: ignore[import-not-found]
            res = str(_l2m.convert(expr))
            ET.fromstring(res)
            return res
        except Exception:
            pass
    return f'<math xmlns="{MATHML_NS}"><mrow>{_ast_to_mathml(_parse_latex_ast(expr))}</mrow></math>'


def _omml_run(text: str) -> str:
    sp = ' xml:space="preserve"' if (text.startswith(" ") or text.endswith(" ")) else ""
    return f"<m:r><m:t{sp}>{html.escape(text)}</m:t></m:r>" if text else ""


def _omml_script(base: str, sub_n: Any, sup_n: Any) -> str:
    if not sub_n and not sup_n:
        return base
    if sub_n and sup_n:
        return f"<m:sSubSup><m:e>{base}</m:e><m:sub>{_ast_to_omml(sub_n)}</m:sub><m:sup>{_ast_to_omml(sup_n)}</m:sup></m:sSubSup>"
    return f"<m:sSup><m:e>{base}</m:e><m:sup>{_ast_to_omml(sup_n)}</m:sup></m:sSup>" if sup_n else f"<m:sSub><m:e>{base}</m:e><m:sub>{_ast_to_omml(sub_n)}</m:sub></m:sSub>"


def _ast_to_omml(nodes: Sequence[AstNode]) -> str:
    parts: List[str] = []
    idx, n = 0, len(nodes)
    while idx < n:
        node = nodes[idx]
        kind = node[0]
        if kind in {"num", "ident", "text", "op"}:
            parts.append(_omml_run(node[1]))
        elif kind == "func":
            arg_xml = _ast_to_omml([nodes[idx + 1]]) if idx + 1 < n else ""
            idx += 1 if arg_xml else 0
            parts.append(f"<m:func><m:fName>{_omml_run(node[1])}</m:fName><m:e>{arg_xml}</m:e></m:func>")
        elif kind in {"group", "chem"}:
            parts.append(_ast_to_omml(node[1] if kind == "group" else _chem_to_ast(node[1])))
        elif kind == "frac":
            parts.append(f"<m:f><m:num>{_ast_to_omml(node[1])}</m:num><m:den>{_ast_to_omml(node[2])}</m:den></m:f>")
        elif kind == "sqrt":
            body_xml, deg = _ast_to_omml(node[1]), node[2]
            parts.append(f"<m:rad><m:deg>{_ast_to_omml(deg)}</m:deg><m:e>{body_xml}</m:e></m:rad>" if deg else f'<m:rad><m:radPr><m:degHide m:val="1"/></m:radPr><m:deg/><m:e>{body_xml}</m:e></m:rad>')
        elif kind == "script":
            parts.append(_omml_script(_ast_to_omml([node[1]]), node[2], node[3]))
        elif kind == "nary":
            sym, sub_n, sup_n = html.escape(node[1]), node[2], node[3]
            body_xml = _ast_to_omml(nodes[idx + 1 :]) if idx + 1 < n else ""
            parts.append(f'<m:nary><m:naryPr><m:chr m:val="{sym}"/></m:naryPr><m:sub>{_ast_to_omml(sub_n) if sub_n else ""}</m:sub><m:sup>{_ast_to_omml(sup_n) if sup_n else ""}</m:sup><m:e>{body_xml}</m:e></m:nary>')
            break
        elif kind == "accent":
            parts.append(f'<m:acc><m:accPr><m:chr m:val="{html.escape(node[1])}"/></m:accPr><m:e>{_ast_to_omml(node[2])}</m:e></m:acc>')
        elif kind == "matrix":
            m_xml = "<m:m>" + "".join(f"<m:mr>{''.join(f'<m:e>{_ast_to_omml(c)}</m:e>' for c in r)}</m:mr>" for r in node[1]) + "</m:m>"
            op_c, cl_c = node[2], node[3]
            parts.append(f'<m:d><m:dPr><m:begChr m:val="{html.escape(op_c)}"/><m:endChr m:val="{html.escape(cl_c)}"/></m:dPr><m:e>{m_xml}</m:e></m:d>' if (op_c or cl_c) else m_xml)
        idx += 1
    return "".join(parts)


def latex_to_omml(latex: str, *, display: bool = False) -> str:
    """Convert LaTeX into valid Word OOXML `<m:oMath>` / `<m:oMathPara>` (pure-Python fallback guaranteed)."""
    expr = (latex or "").strip()
    if expr and r"\ce{" not in expr:
        try:
            import mathml2omml  # type: ignore[import-not-found]
            omml = str(mathml2omml.convert(latex_to_mathml(expr)))
            if f'xmlns:m="{OMML_NS}"' not in omml:
                omml = omml.replace("<m:oMath", f'<m:oMath xmlns:m="{OMML_NS}"', 1)
            if display and "<m:oMathPara" not in omml:
                omml = f'<m:oMathPara xmlns:m="{OMML_NS}">{omml}</m:oMathPara>'
            ET.fromstring(omml)
            return omml
        except Exception:
            pass
    omath = f'<m:oMath xmlns:m="{OMML_NS}">{_ast_to_omml(_parse_latex_ast(expr)) if expr else ""}</m:oMath>'
    return f'<m:oMathPara xmlns:m="{OMML_NS}">{omath}</m:oMathPara>' if display else omath


def _to_script_unicode(text: str, *, sup: bool) -> str:
    mapped = text.translate(_SUP_MAP if sup else _SUB_MAP)
    if all(ch != orig or ch in " +-=()" for ch, orig in zip(mapped, text, strict=False)) or all(ch.isdigit() or ch in "+-()" for ch in text):
        return mapped
    return f"^{text}" if sup else f"_{text}"


def _ast_to_unicode(nodes: Sequence[AstNode]) -> str:
    out: List[str] = []
    for node in nodes:
        kind = node[0]
        if kind in {"num", "ident", "text"}:
            out.append(node[1])
        elif kind == "op":
            out.append(f" {node[1]} " if node[1] in {"=", "+", "→", "←", "⇌", "↔", "≤", "≥", "≠", "≈", "±"} else node[1])
        elif kind == "func":
            out.append(f"{node[1]} ")
        elif kind in {"group", "chem"}:
            out.append(_ast_to_unicode(node[1] if kind == "group" else _chem_to_ast(node[1])))
        elif kind == "frac":
            num_s, den_s = _ast_to_unicode(node[1]).strip(), _ast_to_unicode(node[2]).strip()
            out.append(f"{num_s if len(num_s) <= 2 else f'({num_s})'}/{den_s if len(den_s) <= 2 else f'({den_s})'}")
        elif kind == "sqrt":
            body_s = _ast_to_unicode(node[1]).strip()
            deg = _to_script_unicode(_ast_to_unicode(node[2]).strip(), sup=True) if node[2] else ""
            out.append(f"{deg}√({body_s})" if len(body_s) > 1 else f"{deg}√{body_s}")
        elif kind in {"script", "nary"}:
            base = _ast_to_unicode([node[1]]).strip() if kind == "script" else node[1]
            sub_s = _to_script_unicode(_ast_to_unicode(node[2]).strip(), sup=False) if node[2] else ""
            sup_s = _to_script_unicode(_ast_to_unicode(node[3]).strip(), sup=True) if node[3] else ""
            out.append(f"{base}{sub_s}{sup_s}{' ' if kind == 'nary' else ''}")
        elif kind == "accent":
            out.append(_ast_to_unicode(node[2]).strip() + node[1])
        elif kind == "matrix":
            out.append(f"[{'; '.join(', '.join(_ast_to_unicode(c).strip() for c in r) for r in node[1])}]")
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
_PHYS_HINT_RE = re.compile(r"\\hbar|ℏ|\\nabla|∇|\\vec\{|\\Omega|Ω|°C|m·s⁻|m/s|\\lambda|\\psi|k_B|\\varepsilon_0|\\mu_0|\bE\s*=\s*m\s*c\^?2\b|\bF\s*=\s*m\s*a\b")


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
    issues.extend(msg for cond, msg in ((counts["{"] > 0, "unclosed_brace"), (counts["("] != 0, "unbalanced_parentheses"), (counts["["] != 0, "unbalanced_brackets")) if cond)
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
    issues.extend(msg for cond, msg in (
        (left_cnt != right_cnt, f"unbalanced_left_right({left_cnt}!={right_cnt})"),
        (bool(re.search(r"\\(?:d|t)?frac\{(?:[^{}]|\{[^{}]*\})*\}\s*\{\s*\}", expr)), "empty_denominator"),
        (bool(re.search(r"\\(?:sqrt|ce)\{\s*\}", expr)), "empty_command_argument"),
        (bool(re.search(r"(?<!\\)[\^_]\s*$", expr)), "dangling_script_operator"),
    ) if cond)
    sympy_checked, sympy_ok = _check_env_and_sympy(expr, issues)
    return FormulaQAResult(valid=not issues, issues=issues, sympy_checked=sympy_checked, sympy_ok=sympy_ok, status="error" if issues else ("warning" if sympy_ok is False else "verified"))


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
        results.append(FormulaData(raw=raw, latex=latex, mathml=mathml, unicode_pretty=pretty, domain=detect_formula_domain(latex or raw), si_units=extract_si_units(latex or raw), qa_status=qa_st))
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
        for tok in (*re.findall(r"\\([A-Za-z]+)", fd.latex), *re.findall(r"[A-Za-z0-9]+", re.sub(r"\\[A-Za-z]+", " ", fd.latex)), *re.findall(r"[^\sA-Za-z0-9\\{}()\[\]^_,.;:]+", fd.unicode_pretty), fd.unicode_pretty, *fd.si_units):
            _add(tok)
    for unit in extract_si_units(text):
        _add(unit)
    return " ".join(tokens)

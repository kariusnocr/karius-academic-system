"""OMML v2 XML Emitters, LaTeX AST Parser & SI Dimensional Consistency Checker (`formula_omml.py`) — L3."""

from __future__ import annotations

import html
import re
import xml.etree.ElementTree as ET
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

from karius_academic_system.media.readers.ooxml import OMML_NS, omml_element_to_latex

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"

_LATEX_SYMBOLS: Dict[str, str] = {
    "alpha": "α", "beta": "β", "gamma": "γ", "delta": "δ", "epsilon": "ϵ", "varepsilon": "ε",
    "zeta": "ζ", "eta": "η", "theta": "θ", "vartheta": "ϑ", "iota": "ι", "kappa": "κ",
    "lambda": "λ", "mu": "μ", "nu": "ν", "xi": "ξ", "pi": "π", "varpi": "ϖ", "rho": "ρ",
    "varrho": "ϱ", "sigma": "σ", "varsigma": "ς", "tau": "τ", "upsilon": "υ", "phi": "ϕ",
    "varphi": "φ", "chi": "χ", "psi": "ψ", "omega": "ω",
    "Gamma": "Γ", "Delta": "Δ", "Theta": "Θ", "Lambda": "Λ", "Xi": "Ξ", "Pi": "Π",
    "Sigma": "Σ", "Upsilon": "Υ", "Phi": "Φ", "Psi": "Ψ", "Omega": "Ω",
    "pm": "±", "mp": "∓", "times": "×", "div": "÷", "cdot": "·", "ast": "∗", "star": "⋆",
    "circ": "∘", "bullet": "•", "oplus": "⊕", "otimes": "⊗", "dagger": "†", "ddagger": "‡",
    "le": "≤", "leq": "≤", "ge": "≥", "geq": "≥", "ne": "≠", "neq": "≠", "approx": "≈",
    "equiv": "≡", "sim": "∼", "simeq": "≃", "cong": "≅", "propto": "∝", "ll": "≪", "gg": "≫",
    "subset": "⊂", "subseteq": "⊆", "supset": "⊃", "supseteq": "⊇", "in": "∈", "notin": "∉",
    "ni": "∋", "cup": "∪", "cap": "∩", "emptyset": "∅", "varnothing": "∅",
    "forall": "∀", "exists": "∃", "neg": "¬", "lnot": "¬", "wedge": "∧", "vee": "∨",
    "to": "→", "rightarrow": "→", "leftarrow": "←", "leftrightarrow": "↔", "mapsto": "↦",
    "implies": "⇒", "iff": "⇔", "Rightarrow": "⇒", "Leftarrow": "⇐", "Leftrightarrow": "⇔",
    "rightleftharpoons": "⇌", "infty": "∞", "partial": "∂", "nabla": "∇", "hbar": "ℏ",
    "ell": "ℓ", "aleph": "ℵ", "Re": "ℜ", "Im": "ℑ", "angle": "∠", "perp": "⊥",
    "parallel": "∥", "degree": "°", "ldots": "…", "cdots": "⋯", "dots": "…",
    "langle": "⟨", "rangle": "⟩", "vert": "|", "mid": "|", "Vert": "‖",
    "AA": "Å", "angstrom": "Å", "micro": "μ",
    "sum": "∑", "prod": "∏", "int": "∫", "iint": "∬", "iiint": "∭", "oint": "∮",
    "bigcup": "⋃", "bigcap": "⋂", "quad": " ", "qquad": "  ", ",": " ", ";": " ", "!": "",
}
_BLACKBOARD: Dict[str, str] = {"R": "ℝ", "N": "ℕ", "Z": "ℤ", "Q": "ℚ", "C": "ℂ", "H": "ℍ", "P": "ℙ", "E": "𝔼"}
_NARY_CHARS: Dict[str, str] = {
    "sum": "∑", "prod": "∏", "int": "∫", "iint": "∬", "iiint": "∭", "oint": "∮", "bigcup": "⋃", "bigcap": "⋂",
}
_ACCENTS: Dict[str, str] = {
    "vec": "\u20d7", "hat": "\u0302", "bar": "\u0304", "tilde": "\u0303",
    "dot": "\u0307", "ddot": "\u0308", "overline": "\u0305",
}
_FUNCS = frozenset({
    "sin", "cos", "tan", "cot", "sec", "csc", "arcsin", "arccos", "arctan", "sinh", "cosh", "tanh",
    "log", "ln", "exp", "lim", "sup", "inf", "max", "min", "det", "dim", "ker", "arg", "gcd", "deg",
})
_EQARR_ENVS = frozenset({"align", "align*", "aligned", "eqnarray", "eqnarray*", "gather", "gather*"})
_CASES_ENVS = frozenset({"cases", "dcases"})
_MATRIX_DELIMS: Dict[str, Tuple[str, str]] = {
    "pmatrix": ("(", ")"), "bmatrix": ("[", "]"), "vmatrix": ("|", "|"),
    "Bmatrix": ("{", "}"), "Vmatrix": ("‖", "‖"),
}
_LABEL_RE = re.compile(r"\\label\{([^}]+)\}")
_CHEM_RE = re.compile(
    r"(<=>|<->|->|<-|\s+|[+()\[\]]|(?<![A-Za-z0-9)\]])\d+|\^\{[^}]+\}|\^\d*[+-]"
    r"|\^[0-9a-zA-Z+-]+|_\{[^}]+\}|_\d+|[A-Z][a-z]?|\d+)"
)
_CHEM_ARROWS = {"->": "→", "<-": "←", "<=>": "⇌", "<->": "↔"}

AstNode = Tuple[Any, ...]
DimVec = Tuple[int, int, int, int, int, int, int]


def extract_equation_label(latex: str) -> Tuple[str, str]:
    r"""Extract first `\label{...}` from a LaTeX equation and return `(cleaned_latex, label)`."""
    src = (latex or "").strip()
    m = _LABEL_RE.search(src)
    if not m:
        return src, ""
    return _LABEL_RE.sub("", src).strip(), m.group(1).strip()


def sanitize_bookmark_name(label: str) -> str:
    """Convert a LaTeX equation label (e.g. `eq:energy`) into a valid Word bookmark name (`eq_energy`)."""
    raw = re.sub(r"[^A-Za-z0-9_]+", "_", (label or "").strip()).strip("_")
    if not raw:
        return "eq_ref"
    return (raw if raw[0].isalpha() else f"eq_{raw}")[:40]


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
    return re.sub(r"[ \t]{2,}", " ", omml_element_to_latex(root)).strip()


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


def _split_top_level_pipes(expr: str) -> List[str]:
    parts: List[str] = []
    buf: List[str] = []
    depth, i, n = 0, 0, len(expr)
    while i < n:
        ch = expr[i]
        if ch == "\\" and i + 1 < n:
            j = i + 1
            while j < n and expr[j].isalpha():
                j += 1
            if depth == 0 and expr[i + 1 : j] in {"vert", "mid"}:
                parts.append("".join(buf).strip())
                buf, i = [], j
                continue
            step = max(j, i + 2)
            buf.append(expr[i:step])
            i = step
            continue
        if ch == "{":
            depth += 1
        elif ch == "}" and depth > 0:
            depth -= 1
        elif ch == "|" and depth == 0:
            parts.append("".join(buf).strip())
            buf, i = [], i + 1
            continue
        buf.append(ch)
        i += 1
    parts.append("".join(buf).strip())
    return parts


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
    raw_rows = [r for r in re.split(r"\\\\(?:\s*\[[^\]]*\])?", body_raw.strip()) if r.strip()]
    rows = [[_parse_latex_ast(c.strip()) for c in re.split(r"(?<!\\)&", row)] for row in raw_rows]
    if env in _EQARR_ENVS:
        return ("eqarr", rows, "", ""), nxt
    if env in _CASES_ENVS:
        return ("eqarr", rows, "{", ""), nxt
    op_c, cl_c = _MATRIX_DELIMS.get(env, ("", ""))
    return ("matrix", rows, op_c, cl_c), nxt


def _parse_braket_cmd(cmd: str, src: str, i: int) -> Tuple[AstNode, int]:
    raw, i = _read_balanced(src, _skip_ws(src, i), "{", "}")
    if cmd == "bra":
        return ("braket", "⟨", "|", [_parse_latex_ast(raw)], ""), i
    if cmd == "ket":
        return ("braket", "|", "⟩", [_parse_latex_ast(raw)], ""), i
    segs = _split_top_level_pipes(raw)
    if len(segs) == 1:
        p2 = _skip_ws(src, i)
        if p2 < len(src) and src[p2] == "{":
            raw2, i = _read_balanced(src, p2, "{", "}")
            segs.append(raw2.strip())
    return ("braket", "⟨", "⟩", [_parse_latex_ast(s) for s in segs], "|" if len(segs) > 1 else ""), i


def _parse_structured_command(cmd: str, src: str, i: int) -> Optional[Tuple[Optional[AstNode], int]]:
    if cmd in {"frac", "dfrac", "tfrac"}:
        num, i = _read_arg(src, i)
        den, i = _read_arg(src, i)
        return ("frac", num, den), i
    if cmd == "sqrt":
        i, deg = _skip_ws(src, i), None
        if i < len(src) and src[i] == "[":
            d_raw, i = _read_balanced(src, i, "[", "]")
            deg = _parse_latex_ast(d_raw)
        body, i = _read_arg(src, i)
        return ("sqrt", body, deg), i
    if cmd in {"bra", "ket", "braket"}:
        return _parse_braket_cmd(cmd, src, i)
    if cmd == "ce":
        chem_raw, i = _read_balanced(src, _skip_ws(src, i), "{", "}")
        return ("chem", chem_raw.strip()), i
    if cmd in {"text", "mathrm", "textrm", "operatorname", "si", "unit"}:
        txt, i = _read_balanced(src, _skip_ws(src, i), "{", "}")
        return ("text", txt), i
    if cmd == "mathbb":
        txt, i = _read_balanced(src, _skip_ws(src, i), "{", "}")
        return ("ident", "".join(_BLACKBOARD.get(c, c) for c in txt)), i
    if cmd in {"label", "tag"}:
        _, i = _read_balanced(src, _skip_ws(src, i), "{", "}")
        return None, i
    return (None, i) if cmd in {"notag", "nonumber"} else None


def _parse_lr_delim(src: str, i: int) -> Tuple[Optional[AstNode], int]:
    n, i = len(src), _skip_ws(src, i)
    if i >= n:
        return None, i
    if src[i] == "\\" and i + 1 < n:
        if src[i + 1].isalpha():
            j = i + 1
            while j < n and src[j].isalpha():
                j += 1
            return ("op", _LATEX_SYMBOLS.get(src[i + 1 : j], src[i + 1 : j])), j
        return ("op", src[i + 1]), i + 2
    return ("op", "" if src[i] == "." else src[i]), i + 1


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
    if structured := _parse_structured_command(cmd, src, i):
        return structured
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
        return _parse_lr_delim(src, i)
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


def _fold_prescripts(nodes: List[AstNode]) -> List[AstNode]:
    out: List[AstNode] = []
    i, n = 0, len(nodes)
    while i < n:
        cur = nodes[i]
        is_empty_script = cur[0] == "script" and cur[1] == ("group", []) and (cur[2] is not None or cur[3] is not None)
        can_lead = (not out) or out[-1][0] == "op"
        if is_empty_script and can_lead and i + 1 < n and nodes[i + 1][0] in {"ident", "group", "script", "accent"}:
            out.append(("prescript", nodes[i + 1], cur[2], cur[3]))
            i += 2
            continue
        out.append(cur)
        i += 1
    return out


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
    return _fold_prescripts(nodes)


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


def _omml_run(text: str) -> str:
    sp = ' xml:space="preserve"' if (text.startswith(" ") or text.endswith(" ")) else ""
    return f"<m:r><m:t{sp}>{html.escape(text)}</m:t></m:r>" if text else ""


def _omml_script(base: str, sub_n: Any, sup_n: Any) -> str:
    if not sub_n and not sup_n:
        return base
    if sub_n and sup_n:
        return f"<m:sSubSup><m:e>{base}</m:e><m:sub>{_ast_to_omml(sub_n)}</m:sub><m:sup>{_ast_to_omml(sup_n)}</m:sup></m:sSubSup>"
    if sup_n:
        return f"<m:sSup><m:e>{base}</m:e><m:sup>{_ast_to_omml(sup_n)}</m:sup></m:sSup>"
    return f"<m:sSub><m:e>{base}</m:e><m:sub>{_ast_to_omml(sub_n)}</m:sub></m:sSub>"


def _omml_eqarr(rows: Sequence[Sequence[Sequence[AstNode]]], op_c: str, cl_c: str) -> str:
    aln_tok = "<m:r><m:rPr><m:aln/></m:rPr><m:t/></m:r>"
    row_xml = "".join(f"<m:e>{aln_tok.join(_ast_to_omml(cell) for cell in row)}</m:e>" for row in rows)
    arr_xml = f'<m:eqArr><m:eqArrPr><m:baseJc m:val="center"/></m:eqArrPr>{row_xml}</m:eqArr>'
    if op_c or cl_c:
        return f'<m:d><m:dPr><m:begChr m:val="{html.escape(op_c)}"/><m:endChr m:val="{html.escape(cl_c)}"/></m:dPr><m:e>{arr_xml}</m:e></m:d>'
    return arr_xml


def _omml_complex_node(node: AstNode) -> str:
    kind = node[0]
    if kind == "frac":
        return f"<m:f><m:num>{_ast_to_omml(node[1])}</m:num><m:den>{_ast_to_omml(node[2])}</m:den></m:f>"
    if kind == "sqrt":
        body_xml, deg = _ast_to_omml(node[1]), node[2]
        if deg:
            return f"<m:rad><m:deg>{_ast_to_omml(deg)}</m:deg><m:e>{body_xml}</m:e></m:rad>"
        return f'<m:rad><m:radPr><m:degHide m:val="1"/></m:radPr><m:deg/><m:e>{body_xml}</m:e></m:rad>'
    if kind == "script":
        return _omml_script(_ast_to_omml([node[1]]), node[2], node[3])
    if kind == "prescript":
        sub_xml = _ast_to_omml(node[2]) if node[2] else ""
        sup_xml = _ast_to_omml(node[3]) if node[3] else ""
        return f"<m:sPre><m:sub>{sub_xml}</m:sub><m:sup>{sup_xml}</m:sup><m:e>{_ast_to_omml([node[1]])}</m:e></m:sPre>"
    if kind == "accent":
        return f'<m:acc><m:accPr><m:chr m:val="{html.escape(node[1])}"/></m:accPr><m:e>{_ast_to_omml(node[2])}</m:e></m:acc>'
    if kind == "braket":
        beg, end, segs, sep = node[1], node[2], node[3], node[4]
        sep_pr = f'<m:sepChr m:val="{html.escape(sep)}"/>' if sep else ""
        elems = "".join(f"<m:e>{_ast_to_omml(seg)}</m:e>" for seg in segs)
        return f'<m:d><m:dPr><m:begChr m:val="{html.escape(beg)}"/>{sep_pr}<m:endChr m:val="{html.escape(end)}"/></m:dPr>{elems}</m:d>'
    if kind == "eqarr":
        return _omml_eqarr(node[1], node[2], node[3])
    if kind == "matrix":
        m_xml = "<m:m>" + "".join(f"<m:mr>{''.join(f'<m:e>{_ast_to_omml(c)}</m:e>' for c in r)}</m:mr>" for r in node[1]) + "</m:m>"
        op_c, cl_c = node[2], node[3]
        if op_c or cl_c:
            return f'<m:d><m:dPr><m:begChr m:val="{html.escape(op_c)}"/><m:endChr m:val="{html.escape(cl_c)}"/></m:dPr><m:e>{m_xml}</m:e></m:d>'
        return m_xml
    return ""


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
        elif kind == "nary":
            sym, sub_n, sup_n = html.escape(node[1]), node[2], node[3]
            body_xml = _ast_to_omml(nodes[idx + 1 :]) if idx + 1 < n else ""
            parts.append(
                f'<m:nary><m:naryPr><m:chr m:val="{sym}"/></m:naryPr>'
                f'<m:sub>{_ast_to_omml(sub_n) if sub_n else ""}</m:sub>'
                f'<m:sup>{_ast_to_omml(sup_n) if sup_n else ""}</m:sup><m:e>{body_xml}</m:e></m:nary>'
            )
            break
        else:
            parts.append(_omml_complex_node(node))
        idx += 1
    return "".join(parts)


def latex_to_omml_xml(latex: str, *, display: bool = False) -> str:
    """Convert LaTeX into valid Word OOXML `<m:oMath>` / `<m:oMathPara>` (OMML v2 pure-Python emitter)."""
    expr = (latex or "").strip()
    body = _ast_to_omml(_parse_latex_ast(expr)) if expr else ""
    omath = f'<m:oMath xmlns:m="{OMML_NS}">{body}</m:oMath>'
    return f'<m:oMathPara xmlns:m="{OMML_NS}">{omath}</m:oMathPara>' if display else omath


latex_to_omml = latex_to_omml_xml

# ---------------------------------------------------------------------------
# SI Dimensional & Unit Consistency Checker (BIPM 9th Edition)
# Base vector order: (M, L, T, I, Theta, N, J)
# ---------------------------------------------------------------------------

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
        for ftok in re.split(r"\s+([*/·×])\s+", term):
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

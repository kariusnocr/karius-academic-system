"""OMML v2 XML Emitters, LaTeX AST Parser & SI Dimensional Consistency Checker (`formula_omml.py`) — L3."""

from __future__ import annotations

import html
import re
import xml.etree.ElementTree as ET
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

from karius_academic_system.media.readers.ooxml import OMML_NS, omml_element_to_latex
from karius_academic_system.studio.core._formula_si import DimVec, check_si_dimensions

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
    "forall": "∀", "exists": "∃", "neg": "¬", "lnot": "¬", "land": "∧", "lor": "∨", "wedge": "∧", "vee": "∨",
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
_ILLEGAL_XML_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ufffe\uffff]+")
_CHEM_RE = re.compile(
    r"(<=>|<->|->|<-|\s+|[+()\[\]]|(?<![A-Za-z0-9)\]])\d+|\^\{[^}]+\}|\^\d*[+-]"
    r"|\^[0-9a-zA-Z+-]+|_\{[^}]+\}|_\d+|[A-Z][a-z]?|\d+)"
)
_CHEM_ARROWS = {"->": "→", "<-": "←", "<=>": "⇌", "<->": "↔"}

AstNode = Tuple[Any, ...]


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


_STYLE_UNWRAP_CMDS = frozenset({
    "mathbf", "boldsymbol", "mathcal", "mathit", "textbf", "textit", "mathrm", "mathsf", "mathtt",
})
_LAYOUT_MODIFIER_CMDS = frozenset({"notag", "nonumber", "displaystyle", "textstyle", "limits", "nolimits"})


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
    if cmd in _STYLE_UNWRAP_CMDS:
        body, i = _read_arg(src, i)
        return ("group", body), i
    if cmd in {"text", "textrm", "operatorname", "si", "unit"}:
        txt, i = _read_balanced(src, _skip_ws(src, i), "{", "}")
        return ("text", txt), i
    if cmd == "mathbb":
        txt, i = _read_balanced(src, _skip_ws(src, i), "{", "}")
        return ("ident", "".join(_BLACKBOARD.get(c, c) for c in txt)), i
    if cmd in {"label", "tag"}:
        _, i = _read_balanced(src, _skip_ws(src, i), "{", "}")
        return None, i
    return (None, i) if cmd in _LAYOUT_MODIFIER_CMDS else None


def _parse_lr_delim(cmd: str, src: str, i: int) -> Tuple[Optional[AstNode], int]:
    n, i = len(src), _skip_ws(src, i)
    if i >= n:
        return None, i
    tag = "left_delim" if cmd == "left" else "right_delim"
    if src[i] == "\\" and i + 1 < n:
        if src[i + 1].isalpha():
            j = i + 1
            while j < n and src[j].isalpha():
                j += 1
            return (tag, _LATEX_SYMBOLS.get(src[i + 1 : j], src[i + 1 : j])), j
        return (tag, src[i + 1]), i + 2
    return (tag, "" if src[i] == "." else src[i]), i + 1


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
        return _parse_lr_delim(cmd, src, i)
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


def _skip_script_modifiers(src: str, pos: int) -> int:
    n = len(src)
    while True:
        pos = _skip_ws(src, pos)
        for mod in (r"\limits", r"\nolimits"):
            end = pos + len(mod)
            if src.startswith(mod, pos) and (end >= n or not src[end].isalpha()):
                pos = end
                break
        else:
            return pos


def _fold_delims(nodes: List[AstNode]) -> List[AstNode]:
    """Fold matched `\\left D1 ... \\right D2` pairs into `<m:d>` delimiter nodes."""
    stack: List[Tuple[str, List[AstNode]]] = []
    cur: List[AstNode] = []
    for node in nodes:
        if node[0] == "left_delim":
            stack.append((node[1], cur))
            cur = []
            continue
        is_right = node[0] == "right_delim"
        is_right_script = node[0] == "script" and isinstance(node[1], tuple) and node[1][0] == "right_delim"
        if (is_right or is_right_script) and stack:
            beg, prev = stack.pop()
            end_sym = node[1] if is_right else node[1][1]
            delim_node: AstNode = ("braket", beg, end_sym, [cur], "")
            prev.append(delim_node if is_right else ("script", delim_node, node[2], node[3]))
            cur = prev
        elif is_right:
            if node[1]:
                cur.append(("op", node[1]))
        elif is_right_script:
            base: AstNode = ("op", node[1][1]) if node[1][1] else ("group", [])
            cur.append(("script", base, node[2], node[3]))
        else:
            cur.append(node)
    while stack:
        beg, prev = stack.pop()
        if beg:
            prev.append(("op", beg))
        prev.extend(cur)
        cur = prev
    return cur


def _parse_latex_ast(src: str) -> List[AstNode]:
    nodes: List[AstNode] = []
    pos, n = 0, len(src)
    while (pos := _skip_ws(src, pos)) < n:
        atom, pos = _parse_atom(src, pos)
        if atom is None:
            continue
        sub: Optional[List[AstNode]] = None
        sup: Optional[List[AstNode]] = None
        while (p2 := _skip_script_modifiers(src, pos)) < n and src[p2] in "_^":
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
    return _fold_delims(_fold_prescripts(nodes))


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
    cleaned = _ILLEGAL_XML_RE.sub("", text or "")
    sp = ' xml:space="preserve"' if (cleaned.startswith(" ") or cleaned.endswith(" ")) else ""
    return f"<m:r><m:t{sp}>{html.escape(cleaned)}</m:t></m:r>" if cleaned else ""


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

__all__ = [
    "OMML_NS", "W_NS", "AstNode", "DimVec", "check_si_dimensions",
    "extract_equation_label", "latex_to_omml", "latex_to_omml_xml",
    "omml_xml_to_latex", "sanitize_bookmark_name",
]

---
name: digitizer-tables-formulas
description: Extract complex tables, forms, bidirectional Word OMML/LaTeX/MathML equations, chemistry notation, and SI units with NFC-safe preservation and FormulaQA.
---
# Tables, Forms, Scientific Formulas & Units (Canonical IR 1.0.0)

## 1. Tables
1. Detect table bounds, orientation, header rows/columns, merged cells, footnotes, and multi-page continuation.
2. Preserve cell coordinates and reading order. Keep empty cells distinct from missing/unreadable cells.
3. Record row/column spans, nested headers, units, decimal conventions, and repeated headers.
4. Preserve raw cell text separately from normalized values. Never infer a missing value from neighboring rows.
5. Validate row/column counts, header associations, totals (only when calculation is explicitly requested), and units.

## 2. Forms
Preserve field label, field value, checkbox state, handwritten/printed distinction, confidence, and source locator. An unchecked box is not equivalent to an unreadable box.

## 3. Scientific Equations, Bidirectional OMML & HTML5 MathML
1. Retain a source crop (`source_crop_path`) for every complex equation when visual input is available.
2. Support **bidirectional Word OOXML OMML (`<m:oMath>` / `<m:oMathPara>`) <-> LaTeX** conversion without losing fractions (`m:f`), superscripts/subscripts (`m:sSup`, `m:sSub`, `m:sSubSup`), radicals (`m:rad`), n-ary operators (`m:nary`), matrices (`m:m`), delimiters (`m:d`), accents (`m:acc`), or function names (`m:func`).
3. Emit **HTML5 MathML** (`<math xmlns="http://www.w3.org/1998/Math/MathML">`) alongside LaTeX and readable Unicode pretty-print (`FormulaData`: `raw`, `latex`, `mathml`, `unicode_pretty`, `domain`, `equation_number`, `si_units`, `qa_status`).
4. Do not simplify, solve, rearrange, or alter an equation unless explicitly requested.
5. Flag visually ambiguous symbols with `[?symbol]` and route to review rather than guessing.

## 4. Chemistry & SI Units
1. Preserve chemical formulas, stoichiometry, ionic charges, isotopes, states, and equilibrium arrows using `\ce{...}` notation (e.g., `\ce{SO4^2-}`, `\ce{2H2 + O2 -> 2H2O}`, `\ce{CH3COOH <=> CH3COO- + H+}`).
2. Preserve SI base/derived units, compound dots, negative exponents, and non-ASCII scientific glyphs (`m·s⁻²`, `kJ/mol`, `mol/L`, `g/cm³`, `°C`, `Ω`, `Å`, `μm`, `ℏ`, `ℝ`).
3. Classify formula domain (`math`, `physics`, `chemistry`) and extract `si_units` for FTS5 dual indexing (`formula_tokens`).

## 5. NFC-Safe Scientific Preservation (Zero Global NFKC)
1. **NEVER apply full-text `NFKC` normalization** to scientific text or documents containing formulas, subscripts, superscripts, blackboard bold, or SI units. Global `NFKC` silently corrupts `H₂O -> H2O`, `x² -> x2`, `ℝ -> R`, and `m·s⁻² -> m·s-2`.
2. Always **mask scientific spans first** (`<<KAS_FORMULA_NNNN>>` via `mask_formulas`), apply **Unicode `NFC`** to surrounding prose only, map Private Use Area legacy math font symbols (e.g., Symbol font PUA `\uf061..`) carefully, and restore locked spans verbatim (`restore_formulas`).

## 6. FormulaQA Validation Gate
Run automated `FormulaQA` on every extracted or converted formula before delivery:
- Balanced delimiters (`{}`, `()`, `[]`) and matched `\left` / `\right` pairs.
- Properly nested `\begin{env}` / `\end{env}` environments.
- No empty denominators (`\frac{...}{}`), empty `\sqrt{}` / `\ce{}`, or dangling `^` / `_` operators.
- Optional symbolic parse check via SymPy when available; record `qa_status` (`verified` | `warning` | `error`) in Canonical IR `1.0.0`.

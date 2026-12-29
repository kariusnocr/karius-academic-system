# Changelog — KAS Digitizer Studio Advanced (`digitizer_ssot`)

## 1.0.0 (Genesis)
- Released KAS Digitizer Studio Genesis `v1.0.0` with Canonical IR `1.0.0` (`digitizer-ir-v1.0.schema.json`, 100% backward compatible with legacy `2.3.0` and `2.2.0` schemas).
- Upgraded `digitizer-tables-formulas` with bidirectional Word OMML (`<m:oMath>`), HTML5 MathML, chemistry `\ce{...}`, SI units, NFC-safe preservation (no global NFKC), and `FormulaQA`.
- Added 2 lean Apache-2.0 specialist skills: `digitizer-multilingual-translation` (structure-preserving IR translation, glossary locking, 3 bilingual output modes, `TranslationQA`) and `digitizer-academic-visuals` (APA 7th tables, Mermaid+SVG vector diagrams, pure-Python Unicode/SVG charts), bringing `Advanced` to **23 core specialist skills** while preserving `Compact`'s strict 8-skill budget.
- Synchronized all 4 release compiler channels (`kas_dist_compiler.py --verify`) and KAS-VN-DocBench scientific formula, NFC-safe, and Experience Store Zero-Leak gates.

# Output Format Matrix

| Output family | Formats | Primary use | Validation |
|---|---|---|---|
| Research documents | DOCX, PDF, Markdown, HTML | reports, literature reviews | citations, headings, page count, fonts |
| E-books | EPUB-ready HTML/package | long-form reading | spine, navigation, language, images |
| Office | DOCX, XLSX, PPTX, ODT/ODS/ODP | editable work products | reopen, formulas, slide order |
| Data | CSV, TSV, JSON, JSONL, XML, YAML, Parquet | analysis/interchange | schema, types, row counts |
| Knowledge graph | GraphML, JSON-LD, RDF/Turtle, node/edge CSV | relationships and provenance | IDs, edge integrity, source locators |
| Research references | BibTeX, RIS, CSL JSON | reference managers | metadata completeness |
| Learning | Anki TSV/CSV, quiz, glossary, timeline | study and teaching | answer-source traceability |
| Developer | OpenAPI, JSON Schema, Mermaid, Markdown | technical projects | parser/schema validation |
| Accessible | semantic HTML, tagged PDF if supported, EPUB-ready | accessible publishing | reading order, alt text, tags |
| Package | ZIP plus manifest/checksums | delivery and archival | archive integrity, manifest consistency |

Actual support depends on host tools. Never promise a format solely because it appears in this table.

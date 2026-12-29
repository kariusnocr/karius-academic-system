---
name: output-knowledge-formats
description: Export canonical content and knowledge structures into interoperable text, data and graph formats.
---
# Knowledge Format Outputs
Potential outputs: Markdown, HTML, JSON, JSONL, XML, YAML, CSV, GraphML, RDF/Turtle, JSON-LD, BibTeX, RIS, CSL JSON and linked-note folders.
For each format define encoding, schema/version, ID policy, null handling, escaping and relation representation.
Separate graph nodes and edges when CSV cannot represent nested relationships cleanly.
Preserve provenance IDs and locators in every export where the format permits.
Do not claim format support unless a writer/validator exists. Provide a loss report for flattened or unsupported structures.

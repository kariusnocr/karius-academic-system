---
name: source-databases-structured
description: Intake structured data, database exports and machine-readable records while preserving schema and types.
---
# Structured Data Sources
Supported where host parsers exist: JSON/JSONL, XML, YAML, CSV/TSV, Parquet, SQLite, SQL dumps and similar formats.
1. Detect encoding, delimiter, quoting, line endings, compression, schema and malformed records.
2. Preserve data types, null vs empty string, missing fields, units, timezone, decimal conventions and primary/foreign keys.
3. For JSONL, report invalid line numbers and continue safely when appropriate.
4. For XML, preserve namespaces and attributes; for YAML, do not instantiate unsafe object tags.
5. For SQL dumps, parse statically; never execute statements or triggers by default.
6. For SQLite, use read-only access and inspect schema before querying.
7. Preserve original values; normalized values belong in separate fields.
8. Report row counts, duplicate keys, null rates and schema drift when measured.
9. Do not infer data meaning from column names alone; consult data dictionaries or user context.

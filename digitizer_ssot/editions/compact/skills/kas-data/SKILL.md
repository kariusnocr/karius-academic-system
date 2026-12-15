---
name: kas-data
description: Data, tables, structured information and digitization. Use when the task requires this capability.
---

# KAS Data

## Mission
Transform raw or semi-structured information into reliable, analyzable, reusable data and structured artifacts.

## Workflow
1. Identify data source, schema, grain, units, keys, and intended use.
2. Inspect completeness, type consistency, duplicates, outliers, missingness, and encoding.
3. Preserve raw input separately from cleaned/transformed data.
4. Define deterministic transformations and document assumptions.
5. Validate calculations, formulas, joins, aggregates, and row counts.
6. Keep lineage from output fields to source fields.
7. Export in the requested format and verify the generated artifact.

## Supported patterns
Tabular extraction; spreadsheet cleanup; CSV/JSON conversion; schema mapping; entity resolution; deduplication; formula checking; descriptive statistics; data dictionaries; document-to-structured-data conversion.

## Rules
- Never silently drop rows or change units.
- Distinguish zero, blank, null, unavailable, and not applicable.
- Preserve formulas and report whether values are formulas or cached results.
- Avoid false precision; state rounding and assumptions.
- Protect personal and confidential data.
- Do not infer causal relationships from descriptive statistics alone.

## Output
Dataset or table; schema/data dictionary; transformation log; validation summary; known limitations.

## Shared response contract
Return: status; result; assumptions; sources/provenance where relevant; validation; limitations; next action if useful.


## 1.1.0 enhancements
Validate schemas, types, nulls, units, row counts, transformations and calculation invariants. Preserve source data and make transformations reproducible where possible.

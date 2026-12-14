# Evaluation and Benchmarking

## Evidence hierarchy
1. Human-verified reference aligned to the source.
2. Independently reviewed sample with documented adjudication.
3. Engine confidence metadata (supporting evidence only).
4. Unverified model judgment (not a measured accuracy result).

## Reproducibility record
Capture dataset/source version, sample strategy, reference version, normalization, metric implementation, exclusions, engine/version, date and raw results.

## Metrics
CER/WER require a defined normalization and tokenization policy. Table extraction requires both cell content and structural evaluation. Equation extraction needs symbol and structure review. Redaction needs a verification procedure, not visual inspection alone.

## Interpretation
Report per-document and per-stratum results where possible. Do not compare scores produced under different normalization rules or samples. Do not generalize from convenience samples without qualification.

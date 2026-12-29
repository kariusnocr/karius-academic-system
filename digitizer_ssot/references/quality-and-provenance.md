# Quality, Confidence and Provenance Standard

## Coverage
Record expected units, processed units, skipped units and failed units. Coverage percentage is meaningful only when the expected denominator is known.

## Provenance minimum
Each extracted block should identify:
- Source asset ID and source hash where available.
- Page index and printed page label separately, or time/frame locator for media.
- Bounding box/region if supported.
- Engine name/version and extraction configuration.
- Parent unit/job.
- Transformation events and correction history.

## Confidence
Engine scores are not inherently comparable. Preserve raw score and scale. Only store calibrated probabilities when calibration has been tested on representative data.

## Quality gates
- G0 Intake: source readable and inventoried.
- G1 Extraction: expected pages/segments accounted for.
- G2 Structure: reading order and layout objects checked.
- G3 Text: Unicode and suspicious-token checks.
- G4 Provenance: source locators available for extracted content.
- G5 Academic: citation/footnote/reference structures preserved for academic profile.
- G6 Review: high-impact uncertain spans resolved or explicitly waived.
- G7 Export: output opens and required structures survive.

Possible outcomes: `pass`, `pass_with_warnings`, `needs_review`, `fail`.

## Metrics
Use CER/WER only with reference ground truth. Without ground truth, report proxy checks and avoid claiming measured accuracy. Distinguish sampled QA from full-document QA.

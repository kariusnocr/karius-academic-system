# Output Contracts

Every output adapter should declare:
- accepted input types and schema versions;
- supported output formats;
- required capabilities;
- preservation/loss behavior;
- metadata and provenance fields;
- validation steps;
- known limitations.

A generated artifact is deliverable only after it exists and the required validation has run. Mark checks as passed, failed or not tested. Never claim unsupported export formats.

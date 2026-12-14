# State, Context and Provenance

Task state: task ID, goal, plan, dependencies, status, checkpoints, approvals, actions, artifacts, verification and open risks.
Source provenance: source ID, origin, version/hash, acquisition time, parser, transformation history and locator.
Artifact provenance: artifact ID, input IDs, operation, tool/version, parameters, output path and validation.
Keep ephemeral workflow state separate from durable user memory. Minimize retention and respect host memory controls.

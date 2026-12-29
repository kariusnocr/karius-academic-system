# Sandbox and Release Gates
## Isolation checklist
Separate workspace, test credentials, data, network, filesystem and tool permissions. Disable external side effects by default. Use minimized authorized datasets and mocks where possible.

## Release gates
Static validation → schema validation → dependency review → security review → regression → adversarial tests → compatibility check → human approval → staged rollout → monitoring.

## Rollback
Preserve previous package and manifest, migration instructions, checksums and affected state references. Define rollback triggers before rollout.

## Limitations
A sandbox pass does not prove production security. Host-specific isolation and runtime tests are mandatory.

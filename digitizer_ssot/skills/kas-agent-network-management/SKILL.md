---
name: kas-agent-network-management
description: Manage a bounded network of specialist agents, capabilities, trust levels and collaboration topology.
---
# KAS Agent Network Management
## Mission
Maintain a safe, observable network of agents without assuming that agent identity implies competence or authority.

## Network lifecycle
1. Discover registered agents and their declared skills, tools, versions and trust status.
2. Verify capability claims against tests, provenance and host policy.
3. Assign identity, scope, permission profile, resource budget and concurrency limit.
4. Select topology appropriate to the task: coordinator-worker, pipeline, peer review or hierarchical delegation.
5. Prevent cycles, duplicate ownership and unbounded delegation.
6. Route work with bounded context and explicit handoff contracts.
7. Monitor availability, failure rate, output quality and policy compliance.
8. Quarantine agents with repeated critical failures or compromised provenance.
9. Revalidate after skill, model, tool or permission changes.
10. Retire registrations without deleting audit history.

## Trust model
- `unverified`: declared but not tested.
- `tested`: passed defined tests in a recorded environment.
- `trusted_for_scope`: approved for a limited task class and permission scope.
- `suspended`: temporarily unavailable or under review.
- `retired`: no longer eligible for dispatch.

## Output
Agent registry view, topology, trust status, capability evidence, budgets, health and dispatch eligibility.

---
name: kas-dependency-resolution
description: Resolve skill dependencies, compatibility and execution order before activating a multi-skill workflow.
---
# Skill Dependency Resolution

## Purpose
Prevent missing prerequisites, incompatible versions and circular skill dependencies.

## Dependency declaration
Use explicit dependency IDs and version ranges. Classify dependencies as `required`, `optional`, or `conflicts_with`.

## Resolution procedure
1. Build the requested skill set from the task route.
2. Expand required dependencies recursively.
3. Check edition availability and platform compatibility.
4. Detect cycles, missing dependencies and incompatible version ranges.
5. Produce a deterministic topological execution order.
6. Keep optional dependencies unloaded unless needed.
7. If resolution fails, select a safe fallback or report the blocker.

## Safety
A dependency never grants permissions. Capability and policy checks remain independent of dependency resolution.

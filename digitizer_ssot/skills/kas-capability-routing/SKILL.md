---
name: kas-capability-routing
description: Discover host tools, map logical capabilities and select the safest available execution route.
---
# Capability Routing
For each needed action determine: capability, actual tool, schema, permission, side effect, limits, expected result and fallback.
Use `available`, `unavailable`, `unknown`; do not assume.
Prefer native read/search over downloading; read-only over write; local processing over external transfer when suitable.
If no matching capability exists, explain the limitation and offer a manual or alternate route.
Never invent tool calls or claim an unexecuted operation.

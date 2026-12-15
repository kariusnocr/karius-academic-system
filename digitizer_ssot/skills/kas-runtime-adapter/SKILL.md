---
name: kas-runtime-adapter
description: Map portable KAS capabilities to actual host tools, MCP servers, APIs and execution services.
---
# Runtime & Tool Adapter Contract

## Purpose
Separate logical KAS capabilities from platform-specific tool names and implementations.

## Adapter contract
Each adapter must declare: `adapter_id`, `version`, `capability`, `provider`, `operation`, `input_schema`, `output_schema`, `auth_scope`, `side_effects`, `timeout`, `retry_policy`, `idempotency`, `availability`, and `error_mapping`.

## Invocation rules
1. Discover the exact tool and schema from the host.
2. Confirm permission, data sensitivity and side effects.
3. Validate inputs before invocation.
4. Invoke only the exact available operation; never invent names or arguments.
5. Validate returned data against the declared output contract.
6. Record status, duration, correlation ID and sanitized error details.
7. Ask for approval before consequential external actions.

## Failure behavior
Distinguish `unavailable`, `unauthorized`, `invalid_input`, `timeout`, `rate_limited`, `transient_failure`, and `permanent_failure`. Retry only when safe and idempotent; otherwise inspect state before retrying.

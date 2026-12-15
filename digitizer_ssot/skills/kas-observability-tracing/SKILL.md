---
name: kas-observability-tracing
description: Provide structured traces and operational metrics for skill selection, agent workflows and tool execution.
---
# Execution Observability & Tracing

## Purpose
Make workflow behavior inspectable without exposing secrets or unnecessary personal data.

## Trace events
Capture `trace_id`, `span_id`, `parent_span_id`, `task_id`, `skill_id`, `agent_id`, `event_type`, `status`, `timestamp`, `duration_ms`, `capability`, `tool_ref`, `retry_count`, `policy_decision_ref`, and sanitized `error_code`.

## Minimum events
`task_started`, `skill_selected`, `dependency_resolved`, `skill_loaded`, `tool_invoked`, `approval_requested`, `checkpoint_saved`, `retry_scheduled`, `step_completed`, `task_completed`, `task_blocked`.

## Privacy
Redact credentials, tokens, private payloads and sensitive identifiers. Prefer references and summaries over raw content. Apply retention limits defined by the host.

## Operational review
Use traces to identify repeated failures, unused skills, excessive loading, latency bottlenecks and policy denials. Observability does not authorize additional collection or external transmission.

# Observability Contract
## Correlation
Propagate `trace_id`, `run_id`, `task_id`, `work_unit_id` and parent span across skills, agents and tools.

## Event fields
Timestamp, actor, operation, resource reference, state, outcome, duration, retry, capability version, policy decision and artifact hash where applicable.

## Privacy
Log references and hashes instead of full payloads where possible. Redact credentials and minimize personal/confidential data. Define retention and access. Keep audit logs tamper-evident where host facilities permit.

## Reliability
Monitor success/failure, retries, latency, cost, queue depth, cancellation, recovery and quality. Alert thresholds must be configured by the host, not invented by the skill.

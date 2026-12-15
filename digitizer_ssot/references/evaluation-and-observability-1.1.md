# Evaluation and Observability 1.1

Evaluation layers: static, unit, contract, integration, end-to-end, security and regression. Track task success, source fidelity, completeness, schema validity, policy compliance, tool correctness, recovery, latency and cost when measurable. Synthetic tests are not empirical benchmarks.

Trace events should include trace/span IDs, task/skill/agent identifiers, event type, status, timestamp, duration, capability/tool reference, retry count and sanitized error code. Do not log credentials or raw sensitive payloads. Observability does not grant permission to collect or transmit data.

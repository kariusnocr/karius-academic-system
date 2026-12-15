# Changelog — Advanced

## 1.3.0
- Integrated **Unified Adaptive Intelligence** (`KAS Unbound AI 1.1.0 lineage`) and **Adult-Context Media Workflow v2.0** (`ADR-017`).
- Added 6 specialist skills (`91 -> 97` skills): `kas-restriction-diagnostics`, `kas-adaptive-prompt-engine`, `kas-refusal-recovery`, `kas-media-adaptive-workflow`, `kas-adaptive-strategy-selector`, and `kas-adaptive-execution-evaluation`.
- Added 3 machine-verifiable JSON Schemas (`adaptive-diagnostics-v1`, `media-safety-gate-v1`, `adult-context-media-report-v1`), 2 prompt templates, `integrations/kas-unbound-ai/INTEGRATION.md`, and 26 behavioral test cases (`UBA-001..010` + `ACM-001..016`).
- Added 4 non-graphic scholarly/media analysis profiles (`5A` Cinematic, `5B` Behavioral, `5C` Medical Anatomy `FPR`, `5D` Fine-Art Figure Study) under 6 immutable Stage 2 fail-closed safety gates and default `LOCAL_ONLY` egress lock.
- Retired the former `Normal` edition (`Compact` 8 skills & `Advanced` 97 skills only); unified SSOT portable license under `Apache-2.0`; eliminated leaked `__pycache__/*.pyc` artifacts from release ZIPs.

## 1.2.0
- Synchronized with KAS Digitizer Studio SSOT 1.2.0 (4-channel compiler, IPLCP, Self-Evolution 4-tier engine, Canonical IR v2.2.0).

## 1.1.0
- Added skill registry, progressive loading, runtime adapter contract, dependency resolution and checkpointing.
- Added evaluation harness and observability guidance.
- Added shared registry, adapter and checkpoint schemas/templates.
- Advanced additionally adds explicit agent handoff and skill lifecycle governance.
- Preserved existing Canonical IR v2.2 and existing skill identifiers.

## 1.0.0
- Established the Advanced distribution line from the KAS Digitizer Studio 4.0.0 baseline.

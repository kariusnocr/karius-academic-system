# Migration and Edition Selection (`1.2.0` → `1.3.0`)

## Two Official Editions (from v1.3.0)
- **`Advanced` (`97 skills`, default):** Full modular skill ecosystem with progressive skill loading (saving ≥ 60% prompt tokens), Unified Adaptive Intelligence, and Adult-Context Media Workflow v2.0.
- **`Compact` (`8 skills`):** Self-contained profile for platforms with strict file-count or token limits (Gemini Gems, ChatGPT Custom GPT).
- **Retirement of `Normal` edition:** The former `Normal` edition (`49 skills`) has been retired in `1.3.0` per `ADR-017`. Existing project snapshots or scripts passing `edition="normal"` are automatically mapped to `advanced` with a deprecation warning.

## Migrating from 1.2.0 to 1.3.0
1. Keep Canonical IR `2.2.0` and all 91 existing skill identifiers unchanged (zero breaking changes).
2. Update edition selectors from `normal` to `advanced` (or `compact` on constrained platforms).
3. Adopt the 3 new JSON Schemas (`adaptive-diagnostics-v1`, `media-safety-gate-v1`, `adult-context-media-report-v1`) and verify with `python3 tests/validate_package.py`.
4. Ensure any `adult_labeled` media workflows enforce default `LOCAL_ONLY` egress and `excluded_from_self_evolution = true`.
5. Do not mix files from `Compact` and `Advanced` in the same uploaded skill folder.

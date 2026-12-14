# Operations and Recovery

## Preflight checklist
- Input exists and is readable.
- File type and size are supported.
- Required engines and versions are available.
- Output path is writable.
- Permissions match the planned actions.
- Resource limits and timeouts are set.
- User's requested quality profile and formats are known.

## Failure classes
- `transient`: timeout, temporary service outage, resource contention.
- `input`: corrupt, encrypted, unsupported or malformed source.
- `dependency`: engine or binary missing.
- `permission`: read/write/execute denied.
- `quality`: output structurally or linguistically inadequate.
- `internal`: unexpected worker/orchestrator error.

## Recovery behavior
- Retry only transient failures with bounded backoff.
- Preserve successful units.
- Quarantine failed units and attach diagnostics.
- Verify hashes before resuming.
- Revalidate merged IR after recovery.
- Do not hide partial completion.

## Observability
Each job should expose:
- job ID, state, start/end time and elapsed time.
- source and output counts.
- active engine and worker version.
- processed/failed/skipped units.
- retry counts and last error.
- checkpoint age and integrity.
- quality gate statuses.
- estimated/actual resource usage where available.

## CLI examples from v1 documentation
These are compatibility examples and must be checked against the installed CLI's `--help` output before use:

```bash
kas studio engines
kas studio pipeline input.pdf --out-dir ./outputs --formats docx,pdf,epub
kas studio batch create "BookProject" ./scans --formats docx,epub
kas studio batch run <batch_id> --merge
```

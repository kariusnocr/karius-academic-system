# Migration 1.0.0 → 1.1.0

- Keep the eight existing integrated skill IDs and file layout.
- Apply progressive selection within the integrated skill files; no external loader is required.
- Connect runtime adapters only to verified host tools.
- Persist checkpoints only when the host supports storage; reconcile side effects before resume.
- Run the included structural checks and representative host-driven behavior tests.

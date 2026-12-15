# Migration and edition selection

- Existing 4.0.0 users can adopt Advanced 1.0.0 without changing the underlying skill content model.
- Advanced is the full distribution and is intended for platforms that accept a multi-file skill directory.
- For constrained upload surfaces, install Compact 1.0.0. Compact is a separately authored, self-contained profile and does not require Advanced files at runtime.
- Do not mix files from the two editions in one uploaded skill directory.


## Migrating from 1.0.0 to 1.1.0
1. Keep existing skill IDs and Canonical IR v2.2 consumers unchanged.
2. Add the new registry and adapter metadata to host integrations only after validating actual tool schemas.
3. Adopt progressive loading; retain global governance instructions at all times.
4. For resumable workflows, persist checkpoint references and reconcile side effects before replay.
5. Run static, contract, integration, security and regression suites before deployment.
6. Compact users should update the single entrypoint and the eight integrated skill files; it does not require a runtime service.

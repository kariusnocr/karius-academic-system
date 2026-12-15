# Edition selection and migration

- Choose Normal for balanced, general-purpose work with meaningful specialist depth.
- Choose Advanced for the complete specialist skill ecosystem.
- Choose Compact for platforms with strict upload file-count limits.
- Editions are independent packages; do not merge their skill folders into one installation.
- Canonical IR remains at 2.2.0; this edition split does not require IR migration.


## Migrating from 1.0.0 to 1.1.0
1. Keep existing skill IDs and Canonical IR v2.2 consumers unchanged.
2. Add the new registry and adapter metadata to host integrations only after validating actual tool schemas.
3. Adopt progressive loading; retain global governance instructions at all times.
4. For resumable workflows, persist checkpoint references and reconcile side effects before replay.
5. Run static, contract, integration, security and regression suites before deployment.
6. Compact users should update the single entrypoint and the eight integrated skill files; it does not require a runtime service.

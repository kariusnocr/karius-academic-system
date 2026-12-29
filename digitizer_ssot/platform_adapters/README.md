# Optional Platform Adapters

This folder is intentionally vendor-neutral. Add one adapter per AI platform only when needed.

Each adapter should:
- map real host tool names to the logical operations in `references/tool-interface-contract.md`;
- document exact schemas and permissions;
- record tested host version and limitations;
- contain no assumptions that leak back into the core skill;
- be optional and removable without breaking the core pack.

No platform adapter is required for the base skill to load.

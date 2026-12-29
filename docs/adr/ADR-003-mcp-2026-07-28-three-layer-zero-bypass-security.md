# ADR-003: MCP `2026-07-28` Three-Layer Zero-Bypass Security Defense (`KAS v1.0.0`)

- **Status:** Accepted
- **Date:** 2026-12-29
- **Version:** `1.0.0` (Genesis)
- **Related:** [`docs/architecture/KAS_ARCHITECTURE.md`](../architecture/KAS_ARCHITECTURE.md), `ADR-001`, `ADR-006`

---

## 1. Context

Connecting local academic vaults and external documents directly to autonomous AI agents exposes two major threat surfaces: unintended host filesystem modification or traversal, and Indirect Prompt Injection (IPI) embedded inside untrusted PDFs, web captures, multilingual documents, or BiDi Unicode Trojan text. An HTTP transport can additionally suffer from DNS rebinding, cross-origin attacks, or timing side-channels if improperly bound or authenticated.

## 2. Decision

`python_mcp_hub/server.py` (100% Python stdlib) and `src/karius_academic_system/ai/mcp_security.py` enforce a mandatory **Three-Layer Zero-Bypass Defense** across all MCP `2026-07-28` transports (`stdio` NDJSON/LSP and Streamable HTTP `/mcp`):

1. **Layer 1 — Least-Privilege Policy & Strict Transport Isolation:**
   - Default policy is `KAS_MCP_POLICY=read_only`. Mutating tools require explicit operator opt-in (`scoped_write` or `full_local`).
   - Streamable HTTP `/mcp` binds strictly to `127.0.0.1`, validates Bearer tokens with constant-time `hmac.compare_digest`, rejects `Origin: null` and non-loopback `Origin` headers with HTTP `403`, enforces deterministic `O(1)` LRU session eviction (`OrderedDict`), and returns an empty `204 No Content` for JSON-RPC notifications.
   - No HTTP remote-execution or host shell endpoint (`routes_terminal`, `cli/terminal.py`) may ever exist.
2. **Layer 2 — Filesystem Containment (`VaultRootJail`) & Auditability:**
   - Every local file read, write, move, or revision operation executes through `VaultRootJail` (`core/local_fs.py`), resolving canonical paths and blocking `..` path traversal and symlink escapes outside the active vault root.
   - Every tool invocation, policy denial, and security downgrade is recorded in SQLite `mcp_audit_log`.
   - Long-running operations emit `_meta.progressToken` (`notifications/progress`) and store resumable checkpoints strictly inside `.kas_jobs/` within the jailed vault boundary.
3. **Layer 3 — Untrusted Content Fencing & Multilingual IPI Auto-Downgrade:**
   - All vault document text, web extracts, and experience lessons returned to an AI client are wrapped in `<untrusted_vault_data>` fences.
   - `foundation/multilingual.py` scans returned content for Indirect Prompt Injection patterns across 10 languages plus Unicode BiDi Trojan override characters (`U+202A`..`U+202E`, `U+2066`..`U+2069`).
   - Upon positive IPI detection, the active MCP session automatically downgrades to `read_only` for the remainder of the session and logs a high-severity audit event.

## 3. Consequences

- **Positive:** Safe out-of-the-box connection via `kas connect install --client all` without risking silent file corruption; deterministic defense against cross-origin browser attacks and multilingual prompt injection; zero external web framework dependencies.
- **Constraints:** All new MCP tools (core or plugin) must declare explicit read/write policy classification and route vault text through the shared fencing and IPI guard in `ai/mcp_security.py`. `scripts/verify_security_gate.py` blocks any regression in these invariants.

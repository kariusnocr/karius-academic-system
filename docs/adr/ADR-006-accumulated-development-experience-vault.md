# ADR-006: Accumulated Development Experience Vault (`KAS Experience Store`, `KAS v1.0.0`)

- **Status:** Accepted
- **Date:** 2026-12-29
- **Version:** `1.0.0` (Genesis)
- **Related:** [`docs/architecture/KAS_ARCHITECTURE.md`](../architecture/KAS_ARCHITECTURE.md), `ADR-002`, `ADR-003`

---

## 1. Context

Across long-running software and academic engineering lifecycles, hard-won lessons — root-cause postmortems (such as UUIDv7 prefix collisions, `NFKC` corruption of scientific formulas, Windows `time.monotonic()` LRU edge cases, and PowerShell 5.1 syntax pitfalls), architectural decisions, repeatable playbooks, domain lexicons, and benchmark baselines — are routinely lost between sessions, machines, or clean-slate repository migrations. Storing an active SQLite WAL database directly inside a cloud-synced folder (Google Drive Desktop, OneDrive, Syncthing) also risks file locking and database corruption, while naive synchronization risks leaking secrets or local user paths.

## 2. Decision

`KAS v1.0.0` introduces the **Accumulated Development Experience Vault (`KAS Experience Store`)** as a first-class cross-cutting subsystem (`ops/experience_store.py`, `foundation/redaction.py`, `cli/commands/experience_cmds.py`, `ai/tool_domains/experience.py`):

1. **Portable Five-Category Plain-Text Layout (`KAS_EXPERIENCE_DIR`):**
   - Records are stored strictly as human-readable Markdown files with YAML frontmatter plus a `manifest.json` index across 5 directories:
     - `01_decisions/` — architectural and workflow decisions
     - `02_postmortems/` — verified root causes and permanent fixes
     - `03_playbooks/` — reusable operational and testing procedures
     - `04_lexicons_glossaries/` — personal Vietnamese/scientific lexicons and bilingual `AcademicGlossary` feeds
     - `05_benchmarks/` — verified latency, recall, and DocBench baselines
   - All writes are atomic (`.tmp` -> `os.replace`).
2. **Physical Cache Separation (Zero Cloud WAL Corruption):**
   - `KAS_EXPERIENCE_DIR` contains **only** plain Markdown + YAML + `manifest.json`, making it 100% safe to place directly inside Google Drive Desktop, OneDrive, or Syncthing folders.
   - The search cache `experience_index_<hash>.sqlite` (FTS5 + SHA-256 tracking) always resides in a device-local cache path (`~/.cache/kas/` or `%LOCALAPPDATA%\kas\cache\`) and performs `O(1)` incremental updates whenever file hashes change.
3. **Explicit Cloud Sync & Conflict Preservation (`kas experience sync`):**
   - Reuses `core/drive_factory.py` (Google Drive API v3 and `kas-plugin-cloud-backends`: WebDAV, S3, Cloudflare R2, MinIO, rclone) strictly on explicit user command (Zero Telemetry).
   - Concurrent edits across devices never overwrite data; conflicts are preserved side-by-side as `<id>.conflict-<host>.md`.
4. **Mandatory Zero-Leak Redaction Gate (`foundation/redaction.py`):**
   - Every create, update, export, or sync passes through `ExperienceSanitizer`, which blocks or redacts API keys (`sk-`, `AIza`, `ghp_`, `github_pat_`, `AKIA`), OAuth tokens, Google Drive Folder IDs, and personal OS home/user paths before disk write or egress.
5. **AI-Native Recall via MCP:**
   - Exposed through CLI `kas experience {init,add,search,list,sync,export}`, MCP tool `kas_experience_manage`, and MCP Resource `kas://experience/lessons` (wrapped in `<untrusted_vault_data>` and IPI-scanned per `ADR-003`). Lexicon entries also feed Pillar 2 (`PersonalLexicon` and `AcademicGlossary`).

## 3. Consequences

- **Positive:** Technical memory persists permanently across clean-slate repository resets, machines, and AI agent sessions; zero SQLite lock corruption on cloud drives; guaranteed secret hygiene via the Zero-Leak gate; direct reuse of accumulated lexicons in digitization and translation.
- **Constraints:** No binary or SQLite file may ever be written inside `KAS_EXPERIENCE_DIR`, and no code path may write or synchronize experience records bypassing `ExperienceSanitizer`.

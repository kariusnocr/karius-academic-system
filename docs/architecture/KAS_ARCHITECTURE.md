# Karius Academic System (`KAS v2.0.2`) — System & Source Architecture Blueprint

> **Status:** Authoritative Architecture (`v2.0.2`, built on `v1.0.0` Genesis + `v1.1.0` Hardening + `v1.2.0` Publication Fidelity + `v1.3.0` Associative GraphRAG & Merkle-DAG + `v2.0.0` MCP Apps, OAuth 2.1, Plugin API v2.2 & Clean `schema_v2` + `v2.0.1` Deep-Audit Hardening + `v2.0.2` Round-2 Deep-Audit Hardening)  
> **Repository:** `kariusnocr/karius-academic-system`  
> **Related Governance:** [ADR Index](../adr/README.md) (`ADR-001`..`ADR-010`) · [AGENTS.md](../../AGENTS.md) · [Developer Guide](../DEVELOPER_GUIDE.md)

---

## 1. Five Architectural Invariants

1. **Pure-Python AI-Platform-First (`ADR-001`, `ADR-010`):** The entire platform runs on pure Python 3.11+ with zero standalone desktop/mobile/Web SPA shells (no Flutter/Dart, Rust FFI, Android APK, PyInstaller, or FastAPI SPA in `main`). Interactive visual inspection is served via 4 read-only MCP Apps sidecars (`ui://kas/*`, `text/html+mcp`, CSP & WCAG 2.2 AA). Cold package import remains `< 30 ms` via PEP 562 lazy exports.
2. **Strict 7-Layer Acyclic Import DAG (`L0`..`L6`):** Every module may import only from lower layers or explicitly permitted same-layer peers. Circular imports and hidden module-level mutable globals (`sc.*`) are forbidden; an immutable `VaultContext` (`core/context.py`) is the sole dependency-injection spine.
3. **SQLite WAL Single Source of Truth (`ADR-002`, `ADR-007`, `ADR-008`, `ADR-009`, `ADR-010`):** `schema_v2.py` (clean SQLite WAL omitting 9 retired legacy tables on new vaults while preserving B-tree indexes, 16-script FTS5 + `formula_tokens` dual-index, `chunk_vectors_v2`, additive `media_segments`, `web_cache`, `translation_memory`, `citation_edges`, HippoRAG 2 `kg_triples` & `kg_entity_synonyms`, `merkle_nodes`, unified `document_tags`, and `knowledge_links`) is the unified query plane for Local FS and cloud vaults, paired with lossless `v1.x -> v2.0` `auto_upgrade_legacy_db()` for pre-existing `kas.db` files. Writes perform `O(1)` incremental SQLite deltas; `faceted_search()` executes pure SQL without in-memory full-table dumps or 1,000-row truncation.
4. **Three-Layer Zero-Bypass MCP Security, Opt-In OAuth 2.1 & Zero-Leak / OWASP ASI06 Experience Gate (`ADR-003`, `ADR-006`, `ADR-009`, `ADR-010`):** MCP `2026-07-28` defaults to `read_only`, enforces `VaultRootJail` on all path operations, wraps vault payloads in `<untrusted_vault_data>` with 10-language + BiDi + Hidden-DOM IPI detection and automatic session downgrade, restricts Streamable HTTP `/mcp` to `127.0.0.1` with constant-time `hmac.compare_digest` Bearer auth and `Origin: null` rejection (`403`), and offers an explicitly opt-in **OAuth 2.1 + PKCE (`S256`) + RFC 9728 / RFC 8707** Team Gateway. Every Experience Store write or sync passes through `ExperienceSanitizer` (`foundation/redaction.py`) and OWASP **ASI06** memory poisoning quarantine (`merkle_nodes.is_poisoned_flag = 1`), while `kas://experience/context?topic={topic}&limit={limit}` delivers prompt-cache-optimized filtered context.
5. **Dual-Track Licensing & Zero-AGPL/GPL (`ADR-005`):** Track 1 (`Proprietary`: `src/`, `python_mcp_hub/`, `plugins/`, `scripts/`, `website/`) + Track 2 (`Apache-2.0`: `digitizer_ssot/` `v2.0.2` / Canonical IR `2.0.0`). Optional dependencies are strictly permissive (MIT/Apache-2.0/BSD); copyleft AGPL/GPL packages (`pymupdf`, `surya`, `texify`) are prohibited and blocked in CI.

---

## 2. Macro System Architecture (C4 Component Overview)

```mermaid
flowchart TB
    subgraph Clients["1. Access Channels & AI Platforms"]
        AI["AI Platforms (Antigravity / Codex / Claude / Cursor / Gemini / Windsurf)"]
        CLIUser["Terminal CLI (kas / kas-studio / kas-mcp / kas-connect)"]
        Consumers["Obsidian / Word OMML / PDF / HTML5 MathML / Excel"]
    end

    subgraph Delivery["2. Interface & Distribution Layer"]
        MCPHub["MCP 2026-07-28 Hub (stdio + Loopback HTTP /mcp + .kas_jobs)"]
        CLIDisp["Thin CLI Dispatcher (25 canonical commands)"]
        SSOT["Digitizer SSOT v2.0.2 (Apache-2.0 Skills + Canonical IR 2.0.0 + Compiler)"]
    end

    subgraph Guard["3. Security & Context Spine"]
        Sec["3-Layer MCP Defense (read_only + 10-lang/BiDi IPI Guard + Untrusted Fencing)"]
        Jail["VaultRootJail + ExperienceSanitizer (Zero-Leak Redaction)"]
        Ctx["Immutable VaultContext DI (slug, source_kind, root, db_path, backend, policy)"]
    end

    subgraph CoreDomains["4. Three Core Pillars + Experience Layer"]
        subgraph P1["Pillar 1: Vault Setup, SQLite Explorer, Merkle Sync & RO-Crate"]
            VaultMgr["Vault Registry & Bootstrap (kas vault init, [00]..[07], RO-Crate 1.1 Exit)"]
            Explorer["Vault Explorer v2 (O(1) SQLite Delta + Pure-SQL Faceted Search + HLC Merkle Sync)"]
            FileStudio["File Studio (Safe Read / Edit / SHA-256 Guard / Revisions)"]
        end

        subgraph P2["Pillar 2: Digitization, Formulas, Translation & Visuals"]
            Ingest["Unified Readers & Lecture Audio (PDF / DOCX-OMML / Web / OCR / HTR / Faster-Whisper VAD)"]
            Formula["Scientific Formulas & Special Chars (OMML v2 / MathML / LaTeX / mhchem / SI / NFC-Safe)"]
            Translate["Multilingual IR Translator (16 Scripts / AcademicGlossary / Translation Memory / 3 Bilingual Modes)"]
            Visuals["Academic Visuals+ (APA 7th Tables / 7 SVG+Mermaid Diagrams / 10 Okabe-Ito Charts)"]
            Standardize["Vault Standardizer (Naming V6-V8 / Smart Rules / SHA-256 Dedup / 16+ Output Builders)"]
        end

        subgraph P3["Pillar 3: HippoRAG 2 Knowledge Network & Obsidian Interop"]
            AutoLink["Auto-Linking & HippoRAG 2 Triples (kg_triples + kg_entity_synonyms + OpenAlex citation_edges)"]
            GraphRAG["Unified GraphRAG v2 (2-Tier PPR + Late-Interaction MaxSim Reranker + Vector v2 + Formula FTS5)"]
            Systematize["2-Tier Systematizer & Obsidian .base/.canvas 2-Way Sync + KG SVG Export"]
        end

        subgraph Exp["Cross-Cutting: Accumulated Experience Vault (HLC + Merkle-DAG + ASI06)"]
            ExpStore["Experience Store (Decisions / Postmortems / Playbooks / Lexicons / Benchmarks + kas://experience/context)"]
        end
    end

    subgraph Storage["5. Storage & 2 Official Plugins"]
        SQLite["SQLite WAL (kas.db: Items, FTS5 16-Script + Formula Index, Vectors v2, Media Segments, KG)"]
        LocalFS["Local FS Vault + Sync-Safe Experience Dir (MD+YAML + Device-Local FTS Cache)"]
        Cloud["Google Drive API v3 + kas-plugin-cloud-backends (WebDAV / S3 / R2 / rclone)"]
        PubPlugin["kas-plugin-publishers (EPUB 3.3 / PPTX / LaTeX-BibTeX / ODT)"]
    end

    AI --> MCPHub
    CLIUser --> CLIDisp
    AI -.-> SSOT
    MCPHub --> Sec --> Ctx
    CLIDisp --> Ctx
    Sec --> Jail

    Ctx --> P1
    Ctx --> P2
    Ctx --> P3
    Ctx --> Exp

    P1 <--> SQLite
    P1 <--> LocalFS
    P1 <--> Cloud
    Ingest --> Formula --> Translate --> Visuals --> Standardize
    Standardize --> SQLite
    Standardize --> PubPlugin --> Consumers
    Standardize --> Consumers
    Standardize --> AutoLink
    AutoLink --> GraphRAG --> Systematize
    P3 <--> SQLite
    Systematize -.->|"KG SVG/Mermaid Export"| Visuals
    Systematize --> Consumers
    ExpStore --> Jail
    ExpStore <--> LocalFS
    ExpStore <--> Cloud
    ExpStore -.->|"MCP Resource kas://experience/lessons"| MCPHub
    ExpStore -.->|"Lexicon & Glossary Feed"| Formula
    ExpStore -.->|"Lexicon & Glossary Feed"| Translate
```

---

## 3. End-to-End Dataflows

### 3.1. Document Digitization, Formula Preservation, Translation & Publishing Pipeline

```mermaid
flowchart LR
    Src["Input Sources (PDF / Scan / DOCX / PPTX / Web / Lecture Audio)"] --> Read["Unified Reader / OCR / HTR / Faster-Whisper Silero VAD"]
    Read --> IR["CanonicalDocument IR 1.0.0 (DocBlock + InlineRun.latex + FormulaData + TableData)"]
    IR --> FMask["Formula Engine (OMML->LaTeX + NFC-Safe + mask_formulas Lock)"]
    FMask --> Clean["Dual-Track Faithful Cleaner + PersonalLexicon"]
    Clean --> Trans["Optional IR Translator (host_ai / ollama / argos / opt-in API + AcademicGlossary)"]
    Trans --> Unmask["Restore Formulas + FormulaQA + TranslationQA"]
    Unmask --> Vis["Visuals Engine (APA 7th Tables + SVG/Mermaid Diagrams + 5 SVG/PNG Charts)"]
    Vis --> Build["Multi-Format Builders (DOCX OMML / HTML5 MathML / PDF / MD / XLSX / Publishers Plugin)"]
    Build --> Reg["Vault Registration (Naming V6-V8 + Cached SHA-256 Dedup + O(1) SQLite Delta + media_segments + Dual FTS5)"]
    Reg --> Link["Auto-Link -> Knowledge Graph (cites / annotates / part_of / wikilinks)"]
```

### 3.2. Unified Explorer v2 & GraphRAG v2 Query Pipeline

```mermaid
sequenceDiagram
    participant Client as AI Client / CLI
    participant MCP as MCP Hub + 3-Layer Security
    participant Ctx as VaultContext (Frozen DI)
    participant DB as SQLite WAL (kas.db)
    participant RAG as ai/rag/ + ops/graph_ppr
    participant Fence as Untrusted Fencing + IPI Guard

    Client->>MCP: Call kas_hybrid_search / kas_vault_browse (query, tags, lang, source_kinds, collection_id)
    MCP->>MCP: Enforce Policy (read_only OK) + Resolve VaultContext
    MCP->>Ctx: open_db() (Thread-safe, zero sc.* mutation)
    Ctx->>DB: Pure-SQL Facets (B-tree indexes) + FTS5 (16-Script + formula_tokens)
    Ctx->>DB: Vector Recall (chunk_vectors_v2 / sqlite-vec / NumPy L2 cache)
    DB-->>RAG: Candidate Chunks + Items + Citations + Annotations + Media Timestamps
    RAG->>RAG: RRF Fusion (k=60) + SQLite PPR (KG_RELATION_WEIGHTS) + 2-Stage Reranker
    RAG-->>Fence: Ranked Results & Verified Provenance Locators
    Fence->>Fence: Scan IPI (10 langs + BiDi) & Wrap <untrusted_vault_data>
    alt IPI Detected
        Fence-->>MCP: Auto-Downgrade Session -> read_only + Audit Log
    end
    Fence-->>Client: Bounded Structured JSON Response
```

### 3.3. Accumulated Development Experience Vault Lifecycle

```mermaid
sequenceDiagram
    participant Dev as Developer / AI Agent
    participant Exp as ops/experience_store.py
    participant Gate as ExperienceSanitizer (Zero-Leak)
    participant Local as KAS_EXPERIENCE_DIR (MD+YAML)
    participant Cache as Device-Local SQLite FTS Cache
    participant Cloud as Cloud Backend (Drive / WebDAV / S3 / R2 / rclone / OS Mirror)

    Dev->>Exp: Record Decision / Postmortem / Playbook / Lexicon / Benchmark
    Exp->>Gate: Redact Secrets (sk-/AIza/ghp_/AKIA/DriveID) & Strip OS User Paths
    Gate-->>Exp: Sanitized Markdown + YAML + SHA-256
    Exp->>Local: Atomic Write (.tmp -> os.replace)
    Exp->>Cache: Incremental O(1) FTS5 Update (Outside Cloud Sync Folder)
    opt Explicit Sync (kas experience sync)
        Exp->>Cloud: Compare manifest.json SHA-256 via drive_factory
        alt Concurrent Edit Conflict
            Cloud-->>Local: Write <id>.conflict-<host>.md (Zero Data Loss)
        end
    end
    Dev->>Exp: Startup / MCP Resource Read kas://experience/lessons
    Exp->>Cache: Fast FTS5 Recall by Topic / Module / Error Pattern
    Cache-->>Dev: Sanitized Lessons & Lexicons (Fenced & IPI-Checked)
```

---

## 4. Strict 7-Layer Acyclic Import DAG (`L0`..`L6`)

All code under `src/karius_academic_system/`, `python_mcp_hub/`, `plugins/`, `digitizer_ssot/`, and `scripts/` adheres to a strict downward-only import graph verified by AST analysis in `scripts/verify_security_gate.py`.

```mermaid
flowchart TB
    L6["L6 · Delivery & Ecosystem: python_mcp_hub/, plugins/ (2 plugins), digitizer_ssot/ (v2.0.2), scripts/"]
    L5["L5 · Interface & Orchestration: cli/, ai/mcp_server.py, ai/mcp_apps/, ai/mcp_oauth.py, ai/tool_domains/, ai/tools.py"]
    L4["L4 · Domain Ops & Intelligence: ops/, ai/rag/, ai/naming_ai.py"]
    L3["L3 · Studio Engines: studio/{core, visuals, vision, audio, ingestors/web, builders, pipelines}"]
    L2["L2 · Persistence & Unified Readers: store/ (schema_v2), media/readers/"]
    L1["L1 · Core Platform & Contracts: core/ (VaultContext, vaults, file_types, local_fs, drive/, naming/, plugins v2.2, settings)"]
    L0["L0 · Zero-Dependency Foundation: foundation/ (multilingual, scripts_data, redaction)"]

    L6 --> L5
    L6 --> L4
    L5 --> L4
    L5 --> L3
    L4 --> L3
    L4 --> L2
    L3 --> L2
    L2 --> L1
    L3 --> L1
    L4 --> L1
    L5 --> L1
    L1 --> L0
    L2 --> L0
    L3 --> L0
    L4 --> L0
    L5 --> L0
```

### Layer Boundary Contract

| Layer | Packages / Directories | Allowed Imports | Strictly Forbidden (CI Blocked) |
| :--- | :--- | :--- | :--- |
| **L0** | `foundation/` | Python stdlib only | `core`, `store`, `media`, `studio`, `ops`, `ai`, `cli`, `python_mcp_hub` |
| **L1** | `core/` | Stdlib + `L0` + internal `core` (optional `google-*` in `core/drive/` only) | `store` (except lazy `VaultContext.open_db()`), `studio`, `ops`, `ai`, `cli`, `python_mcp_hub` |
| **L2** | `store/`, `media/` | Stdlib + `L0` + `L1` (optional `pypdfium2`, `sqlite-vec`, `openpyxl`, `docling`, `markitdown`) | `ops`, `ai`, `cli`, `python_mcp_hub`; `store/` must never import `studio/` |
| **L3** | `studio/` | Stdlib + `L0`..`L2` (optional `Pillow`, `faster-whisper`, `latex2mathml`, `mathml2omml`, `sympy`, `argostranslate`) | `ai/mcp_server`, `cli/main`, `python_mcp_hub`; must reuse `media/readers/` and `core/naming/` |
| **L4** | `ops/`, `ai/rag/`, `ai/naming_ai.py` | Stdlib + `L0`..`L3` | `cli/`, `ai/mcp_server`, `python_mcp_hub` |
| **L5** | `cli/`, `ai/mcp_server.py`, `ai/tool_domains/`, `ai/tools.py` | Stdlib + `L0`..`L4` | `python_mcp_hub` (reverse dependency) |
| **L6** | `python_mcp_hub/`, `plugins/`, `scripts/`, `digitizer_ssot/` | Public facades in `L0`..`L5` (`digitizer_ssot/` stays 100% stdlib standalone) | Direct mutations to internal SQLite tables bypassing `store/` |

---

## 5. Module Boundaries & Source Layout

- **File Size & Complexity Discipline:** `0` files `> 600 LOC`; CI hard ceiling `<= 600 LOC`; cyclomatic complexity `CC <= 12`; Ruff rules `E, F, W, I, B, UP, SIM, PERF, PIE, C901`; `mypy` 0 errors across `src/`, `python_mcp_hub/`, and `plugins/`.
- **Single Source per Responsibility:**
  - File classification & MIME mapping: `core/file_types.py`.
  - Document extraction (PDF, DOCX/OMML, PPTX, XLSX, EPUB, Text): `media/readers/{pdf,ooxml,ebooks,text}.py`.
  - Naming rules & catalog profiles: `core/naming/{rules,evaluator,profiles}.py` + `ops/smart_rules.py`.
  - Storage layer: `store/{schema_v2,schema_v1,sqlite_core,items_repo,search_repo,academic_store,media_repo,fts}.py`.
  - Google Drive adapter: `core/drive/{client,mutations,sync_delta}.py`.
  - Hybrid RAG v2: `ai/rag/{chunker,embedder,lexical,fusion,reranker,service}.py`.
  - Knowledge Graph, HippoRAG 2 & Interop: `ops/kg/{weights,algorithms,triples,parser,templates,obsidian_sync}.py`, `ops/merkle_sync.py`, `ops/ro_crate.py`, and `ops/dataview_engine.py`.
  - Studio scientific & visual engines: `studio/core/{ir,formulas,translator,faithful_cleaner,normalizer,engines,unit_orchestrator}.py`, `studio/visuals/{tables,diagrams,charts}.py`, `studio/vision/{preprocess,ocr_backends,ocr_pipeline,htr,hybrid_perception,vision_llm}.py`, `studio/audio/transcriber.py`, `studio/ingestors/web/{fetch,parser,crawl}.py`, `studio/builders/{docx_builder,docx_elements,pdf_builder,pdf_writer,markup_builder,academic_3a_exporter,second_brain_exporter}.py`.
  - CLI thin dispatcher (`< 220 LOC`): `cli/main.py` delegating to `cli/commands/{vault,studio,brain,experience,system}_cmds.py` (25 canonical commands).
  - Official plugins (2 packages): `plugins/kas-plugin-cloud-backends/` and `plugins/kas-plugin-publishers/`.

---

## 6. SQLite WAL Data Model (`schema_v2.py`) & Experience Cache Separation

```mermaid
erDiagram
    FOLDERS ||--o{ ITEMS : "parent_path"
    ITEMS ||--o| DOCUMENTS : "item_id"
    ITEMS ||--o{ MEDIA_SEGMENTS : "file_id (HH:MM:SS)"
    ITEMS ||--o{ DOCUMENT_TAGS : "file_id / lang:*"
    DOCUMENTS ||--o{ DOC_CHUNKS : "doc_uid"
    DOCUMENTS ||--o{ ANNOTATIONS : "doc_uid"
    DOCUMENTS ||--o{ CITATIONS : "doc_uid"
    DOCUMENTS ||--o{ DOCUMENT_TAGS : "doc_uid"
    TAGS ||--o{ DOCUMENT_TAGS : "tag_id"
    COLLECTIONS ||--o{ COLLECTION_ITEMS : "collection_id"
    DOCUMENTS ||--o{ COLLECTION_ITEMS : "doc_uid"
    DOC_CHUNKS ||--o{ CHUNK_VECTORS_V2 : "chunk_id"
    EMBEDDING_SPACES ||--o{ CHUNK_VECTORS_V2 : "space_id"
    NOTES ||--o{ KNOWLEDGE_LINKS : "source_id / target_id"
    DOCUMENTS ||--o{ KNOWLEDGE_LINKS : "doc:uid"
    ANNOTATIONS ||--o{ KNOWLEDGE_LINKS : "annotates"
    CITATIONS ||--o{ KNOWLEDGE_LINKS : "cites"

    ITEMS {
        text id PK
        text parent_path
        text name
        text mime_type
        int size
        text modified_time
    }
    DOCUMENTS {
        text doc_uid PK
        text item_id
        text sha256
        text language
        int formula_count
        text reading_status
        int is_starred
        text content_status
    }
    DOC_CHUNKS {
        int chunk_id PK
        text doc_uid
        text chunk_sha256
        text text
        text formula_tokens
        text embed_model
    }
    MEDIA_SEGMENTS {
        int id PK
        text file_id
        int segment_idx
        real start_sec
        real end_sec
        text transcript
    }
    KNOWLEDGE_LINKS {
        int id PK
        text source_kind
        text source_id
        text target_kind
        text target_id
        text relation
        real weight
    }
```

### Indexing & Physical Separation Rules

1. **Five Required B-Tree Indexes in `schema_v2.py` (`schema_v1.py` compat):**
   - `idx_doc_chunks_doc_uid ON doc_chunks(doc_uid)`
   - `idx_doc_chunks_embed_model ON doc_chunks(embed_model)`
   - `idx_items_parent_name ON items(parent_path, name)`
   - `idx_items_size_mtime ON items(size, modified_time)`
   - `idx_documents_facets ON documents(reading_status, is_starred, content_status)`
2. **Formula Dual-Index in FTS5:** `doc_chunks.formula_tokens` and `chunks_fts` index both normalized LaTeX tokens (`nabla`, `frac`, `H2O`, `mc2`) and NFC Unicode math/SI symbols (`∇`, `∫`, `ℏ`, `Ω`, `H₂O`).
3. **Non-Destructive Legacy Upgrade:** `auto_upgrade_legacy_db()` detects existing pre-Genesis `kas.db` files, creates a backup via SQLite Backup API, applies missing columns/indexes idempotently, and verifies `PRAGMA integrity_check`.
4. **Physical Cache Separation for Experience Store:** Portable records reside solely as plain Markdown + YAML + `manifest.json` under `KAS_EXPERIENCE_DIR` (safe for Google Drive Desktop, OneDrive, Syncthing, WebDAV, S3, R2). The FTS5 index `experience_index_<hash>.sqlite` always lives in a device-local cache directory (`~/.cache/kas/` or `%LOCALAPPDATA%\kas\cache\`) and rebuilds incrementally on `sha256` drift so cloud sync engines never lock or corrupt a WAL database.

---

## 7. Extension Protocols & Plugin API v2.2 (9 Hooks)

```mermaid
classDiagram
    class VaultContext {
        +str slug
        +str source_kind
        +str root
        +Path db_path
        +open_db() StorageDB
        +to_dict() dict
    }

    class StorageBackend {
        <<Protocol>>
        +list_folder(path) list
        +read_bytes(item_id) bytes
        +write_bytes(path, data) dict
        +delta_changes(cursor) dict
    }

    class FormulaProcessor {
        <<Protocol>>
        +extract_omml(xml_elem) FormulaData
        +latex_to_mathml(latex) str
        +latex_to_omml(latex) str
        +normalize_unicode_nfc(text) str
        +validate(formula) FormulaQAResult
    }

    class TranslationBackend {
        <<Protocol>>
        +name str
        +supports_offline bool
        +translate_segments(segments, src, dst, glossary) list
    }

    class VisualRenderer {
        <<Protocol>>
        +render_table_apa7(table_data, fmt) bytes
        +render_diagram_svg(spec) str
        +render_chart_svg(chart_spec) str
    }

    class ExperienceSyncAdapter {
        <<Protocol>>
        +pull_manifest() dict
        +sync_records(local_dir, sanitizer) SyncReport
    }

    class KasPlugin {
        +register_file_parsers() dict
        +register_smart_rules() list
        +register_mcp_tools() list
        +register_backends() dict
        +register_ingestors() dict
        +register_rag_rerankers() dict
        +register_translators() dict
        +register_visual_renderers() dict
        +register_mcp_apps() list
    }

    KasPlugin ..> StorageBackend : registers
    KasPlugin ..> TranslationBackend : registers
    KasPlugin ..> VisualRenderer : registers
    ExperienceSyncAdapter ..> StorageBackend : reuses
```

Plugins register via Python `entry_points(group="kas.plugins")` with full per-plugin error isolation. Adding a new cloud backend, publisher, translator, OCR backend, or visual renderer requires zero modifications to core modules.

---

## 8. Automated CI Architecture Fitness Functions

Every commit and pull request is gated by automated fitness functions enforced via `pyproject.toml`, `scripts/verify_security_gate.py`, and `.github/workflows/ci.yml` across Linux (`Python 3.11/3.12/3.13`) and Windows (`Python 3.12`):

| # | Fitness Function | Mandatory Threshold | Enforced By |
| :-: | :--- | :--- | :--- |
| 1 | **File Size Ceiling (No God-Files)** | `0` files `> 600 LOC`; CI hard ceiling `<= 600 LOC` | `scripts/verify_security_gate.py` |
| 2 | **Complexity & Clean Python 3.11+** | `0` Ruff errors across `E, F, W, I, B, UP, SIM, PERF, PIE, C901` (`max-complexity <= 12`) | `ruff check` + `verify_security_gate.py` |
| 3 | **Static Type Safety** | `0` errors across 100% of `src/`, `python_mcp_hub/`, `plugins/` | `mypy` |
| 4 | **7-Layer Import DAG Check** | `0` upward or cyclic imports across `L0`..`L6`; `0` mutable `sc.*` globals | `scripts/verify_security_gate.py` (AST) |
| 5 | **Startup & Query Latency** | Cold import `< 30 ms`; Explorer delta `< 10 ms`; SQL faceted search `< 15 ms` (50k items); RAG 1k/10k/100k int8 & Evo-Memory Bench PASS | `pytest` + `benchmarks/{rag_scale_bench,evo_memory_bench}.py` |
| 6 | **SSOT & Scientific DocBench** | `kas_dist_compiler.py --verify` PASS (`v2.0.2` / IR `2.0.0`); `KAS-VN-DocBench Real` 100% PASS (incl. OMML v2/LaTeX/SI/NFC) | `kas_dist_compiler.py` + `run_benchmark.py` |
| 7 | **Security, Zero-Leak & Licensing** | `0` hardcoded secrets/Drive IDs; `0` AGPL/GPL deps; MCP 3-layer + 4 MCP Apps CSP/WCAG + Opt-In OAuth 2.1 PASS; Experience Zero-Leak Gate PASS | `verify_security_gate.py` + `generate_sbom.py --verify-only` |
| 8 | **Website & MCP/CLI Contract Parity** | `export_website_catalog.py --check` PASS; `node --check` 100% JS (website + `sidecar_bridge.js`); `connect.py doctor` PASS | `pytest` + `node --check` |

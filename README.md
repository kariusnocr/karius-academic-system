# Karius Academic System (`KAS v2.0.2`)

100% Pure-Python AI-Platform-First Academic Knowledge Platform, MCP `2026-07-28` Hub (`54` Core Tools + `4` Read-Only MCP Apps Sidecars `ui://kas/*` + `kas://experience/context` + Opt-In OAuth 2.1 + PKCE Team Gateway), Clean SQLite `schema_v2` Consolidation, Plugin API `v2.2` (`9` Hooks), HippoRAG 2 Single-File Associative GraphRAG & Late-Interaction MaxSim Reranker, Multi-Device `HLC + Merkle-DAG` Sync with OWASP ASI06 Quarantine, Scientific Formula OMML v2 & 16-Format Digitizer Studio, Obsidian `.base`/`.canvas` 2-Way Sync, FAIR `RO-Crate 1.1` Archival Exit, and Accumulated Experience Vault for **Antigravity**, **OpenAI Codex**, **Claude Code / Desktop**, **Cursor**, **Gemini CLI**, **ChatGPT**, and **Windsurf**.

[Website](https://kariusnocr.github.io/karius-academic-system/) · [Releases](https://github.com/kariusnocr/karius-academic-system/releases) · [Architecture](docs/architecture/KAS_ARCHITECTURE.md) · [Roadmap](docs/ROADMAP.md) · [ADRs](docs/adr/README.md) · [Docs](docs/README.md) · [Governance](AGENTS.md) · [Contributing](CONTRIBUTING.md) · [Security](SECURITY.md)

---

## 1. Quickstart (2 Minutes)

```bash
git clone https://github.com/kariusnocr/karius-academic-system.git
cd karius-academic-system
python3 -m pip install -e .
python3 python_mcp_hub/connect.py install --platform all
python3 python_mcp_hub/connect.py doctor
```

**First vault & scan:**

```bash
kas vault init "$HOME/TaiLieu" --name "Hoc Thuat"
kas quet --tang-cuong
kas doctor
```

---

## 2. Three Core Pillars & Experience Vault

- **Pillar 1 — Vault Setup, Clean SQLite `schema_v2` Explorer, Merkle Sync & FAIR Archival Exit:** `kas vault init` (`[00]..[07]` taxonomy + 4 quarantine dirs), clean SQLite WAL `schema_v2.py` (drops 9 retired legacy tables on new vaults + lossless `v1.x -> v2.0` `auto_upgrade_legacy_db`), Zotero 7 EAV read-only bridge (`kas vault import-zotero`), `kas db snapshot`/`restore`, `O(1)` delta sync, pure-SQL faceted search (no 1,000-row cap), Multi-Vault (Local FS + Google Drive API v3), `HLC + Merkle-DAG` multi-device sync (`kas vault sync-merkle`, `merkle_nodes`), FAIR Data `RO-Crate 1.1` archival exit (`kas vault export-archive --format ro-crate`, `ro-crate-metadata.json` + `manifest-sha256.txt`), and `VaultRootJail` File Studio.
- **Pillar 2 — Digitization, Lecture Audio, Formulas OMML, Translation, Web Research & Visuals:**
  - Unified readers (`pypdfium2` + page-level PDF hybrid router, lazy MIT/Apache `Granite-Docling-258M`/`UniMERNet`, OOXML, ODT/ODS/ODP, JATS/TEI XML, IPYNB, TeX/Bib, Video, TIFF, EPUB, sandboxed anti-zip-bomb ZIP, Web), 8 content genres + 16+ canonical output formats with `16/16` QA verifiers, V6-V8 naming + smart rules + cached SHA-256 dedup, and **Multilingual Audio** (`Faster-Whisper` 99+ languages + 6 genre profiles + optional `SenseVoice` + slide-to-transcript alignment + dual `.srt`/`.vtt` subtitles + `[HH:MM:SS]` additive `media_segments`).
  - **Scientific Formulas & Special Characters:** Bidirectional Word OOXML OMML v2 (`<m:oMath>`, `<m:eqArr>`, 1x3 equation numbering tables + `<w:bookmarkStart>`) / HTML5 MathML / LaTeX, Dirac/tensor, `\ce{}` chemistry, SI dimensional checks, strict **NFC-Safe** handling, `FormulaQA`, and dual FTS5 indexing.
  - **Multilingual Translation, Tiered Web Research & Academic Visuals:** 16-script IR-preserving translator (`AcademicGlossary`, SQLite `translation_memory` + cross-paragraph context window, 4 backends, 3 bilingual layouts), Tiered Web Research (`W0` stdlib / `W1` semantic scholar / `W2` optional `playwright` via `[web-js]` with MHTML/HTML archival snapshots, Redirect-SSRF & Hidden-DOM IPI defense, `web_cache`, `kas_web_research`), 8-Layer Token Optimizer, **APA 7th** tables, `7` dual **Mermaid + SVG** diagrams, and `10` Okabe-Ito (`WCAG 2.2 AA`) **SVG/PNG** charts.
- **Pillar 3 — HippoRAG 2 Knowledge Network, MaxSim Reranker & Obsidian Interop:** End-to-end Auto-Linking (docs, annotations, notes, `cites`, `part_of`), OpenAlex 50-DOI citation graph (`citation_edges` + Literature Review Matrix), single-file SQLite **HippoRAG 2** (`kg_triples`, `kg_entity_synonyms`, Recognition Memory + 2-Tier PPR, `kas brain extract-triples`), pure-Python **Late-Interaction MaxSim** formula/bilingual reranker, Unified GraphRAG v2 (BM25 + `chunk_vectors_v2` int8/float32 + SQLite PPR), bidirectional **Obsidian `.base` / `.canvas`** sync (`kas brain sync-obsidian`), 2-tier systematization audit, and KG SVG/Mermaid export.
- **Accumulated Experience Vault (`KAS Experience Store` + OWASP ASI06):** Portable Markdown+YAML lessons (`01_decisions`..`05_benchmarks`) with Experience Drafts workflow, device-local FTS5 cache, `HLC + Merkle-DAG` multi-device sync (`merkle_nodes`, `.conflict-<host>.md`), Zero-Leak redaction + **OWASP ASI06** poisoning quarantine (`is_poisoned_flag = 1`), `Evo-Memory Bench` (`kas experience bench-evo`), and MCP Resources `kas://experience/lessons` + prompt-cache-optimized `kas://experience/context?topic={topic}&limit={limit}`.
- **MCP `2026-07-28` Three-Layer Defense, 4 Read-Only MCP Apps & Opt-In OAuth 2.1:** `54` core tools (with Sampling, Elicitation, Adaptive Pre-Flight Multiple-Choice Engine & Progressive Disclosure), `4` read-only MCP Apps sidecars (`ui://kas/{kg-explorer,bilingual-reviewer,formula-qa,vault-table}.html`, strict CSP & WCAG 2.2 AA), `read_only` default on loopback `127.0.0.1`, opt-in **OAuth 2.1 + PKCE (`S256`) + RFC 9728 / RFC 8707** Team Gateway, `VaultRootJail`, 10-language + BiDi + Hidden-DOM IPI fencing, resumable `.kas_jobs/`, `<= 600 LOC` file ceiling, `CC <= 12` one-way ratchet, 0 mutable `sc.*` globals, and `< 30 ms` cold import on a strict 7-layer DAG.

---

## 3. Two Official Optional Plugins (`plugins/`, Plugin API v2.2 — 9 Hooks)

Auto-discovered via `kas.plugins` entry points (`file_parsers`, `smart_rules`, `mcp_tools`, `backends`, `ingestors`, `rag_rerankers`, `translators`, `visual_renderers`, `mcp_apps`). Inspect with `kas plugins doctor`.

| Plugin | Scope & Install |
| :--- | :--- |
| `kas-plugin-cloud-backends` | WebDAV, S3 / Cloudflare R2 / MinIO (SigV4), and `rclone` adapters (Pillar 1 + Experience Sync) — `pip install -e plugins/kas-plugin-cloud-backends` |
| `kas-plugin-publishers` | Pure-Python EPUB 3.3, `.pptx`, academic LaTeX / BibTeX, and OpenDocument `.odt` publishing (Pillar 2) — `pip install -e plugins/kas-plugin-publishers` |

---

## 4. Repository Map

```text
karius-academic-system/
├── python_mcp_hub/             # Stdlib MCP 2026-07-28 stdio/HTTP hub & 1-click connect.py
├── src/karius_academic_system/ # 7-layer DAG core (L0..L5: SQLite, Studio, RAG v2, KG, 25 CLI cmds)
├── plugins/                    # 2 official Plugin API v2.2 packages (cloud-backends, publishers)
├── digitizer_ssot/             # Apache-2.0 Digitizer SSOT v2.0.2 (Canonical IR 2.0.0 & compiler)
├── benchmarks/                 # KAS-VN-DocBench Real, rag_scale_bench.py (100k int8) & evo_memory_bench.py
├── scripts/                    # AST DAG + <= 600 LOC + CC <= 12 gate, RQI evaluator, 10-asset builder, SBOM & catalog sync
├── examples/                   # Runnable KAS CLI, MCP, Studio & Plugin SDK examples
├── website/                    # Bilingual VI/EN GitHub Pages site
└── docs/                       # Architecture Blueprint, Roadmap, ADR-001..010, User/Dev/Plugin SDK Guides & V7/V8 Specs
```

---

## 5. Dual-Track Licensing

| Track & Scope | License |
| :--- | :--- |
| **Track 1 — Proprietary** (`src/`, `python_mcp_hub/`, `plugins/`, `scripts/`, `website/`) | All Rights Reserved — [`LICENSE`](LICENSE) |
| **Track 2 — Apache-2.0** (`digitizer_ssot/`: skills, Canonical IR `2.0.0`, compiler) | Apache-2.0 — [`digitizer_ssot/LICENSE`](digitizer_ssot/LICENSE) · [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md) |

---

## 6. Documentation & Quality Gates

- **Architecture, Roadmap & ADRs:** [`docs/architecture/KAS_ARCHITECTURE.md`](docs/architecture/KAS_ARCHITECTURE.md) · [`docs/ROADMAP.md`](docs/ROADMAP.md) · [`docs/adr/README.md`](docs/adr/README.md) (`ADR-001`..`ADR-010`)
- **Guides, SDK & Governance:** [`docs/USER_GUIDE.md`](docs/USER_GUIDE.md) · [`docs/DEVELOPER_GUIDE.md`](docs/DEVELOPER_GUIDE.md) · [`docs/PLUGIN_SDK_TEMPLATE.md`](docs/PLUGIN_SDK_TEMPLATE.md) · [`examples/`](examples/) · [`CONTRIBUTING.md`](CONTRIBUTING.md) · [`SECURITY.md`](SECURITY.md) · [`AGENTS.md`](AGENTS.md)

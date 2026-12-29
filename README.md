# Karius Academic System (`KAS v1.0.0`)

100% Pure-Python AI-Platform-First Academic Knowledge Platform, MCP `2026-07-28` Hub, Scientific Formula & Multilingual Digitizer Studio, Unified GraphRAG v2, and Accumulated Experience Vault for **Antigravity**, **OpenAI Codex**, **Claude Code / Desktop**, **Cursor**, **Gemini CLI**, **ChatGPT**, and **Windsurf**.

[Website](https://kariusnocr.github.io/karius-academic-system/) · [Releases](https://github.com/kariusnocr/karius-academic-system/releases) · [Architecture](docs/architecture/KAS_ARCHITECTURE.md) · [Roadmap](docs/ROADMAP.md) · [ADRs](docs/adr/README.md) · [Docs](docs/README.md) · [Governance](AGENTS.md)

---

## 1. Quickstart (2 Minutes)

```bash
git clone https://github.com/kariusnocr/karius-academic-system.git
cd karius-academic-system
python3 -m pip install -e .
python3 python_mcp_hub/connect.py install --client all
python3 python_mcp_hub/connect.py doctor
```

**First vault & scan:**

```bash
kas vault init "Hoc Thuat" "$HOME/TaiLieu"
kas quet --tang-cuong
kas doctor
```

---

## 2. Three Core Pillars & Experience Vault

- **Pillar 1 — Vault Setup & SQLite Explorer:** `kas vault init` (`[00]..[07]` taxonomy + 4 quarantine dirs), unified SQLite WAL (`schema_v1.py` + `auto_upgrade_legacy_db`), `O(1)` delta sync, pure-SQL faceted search (no 1,000-row cap), Multi-Vault (Local FS + Google Drive API v3), and `VaultRootJail` File Studio.
- **Pillar 2 — Digitization, Lecture Audio, Formulas OMML, Translation & Visuals:**
  - Unified readers (`pypdfium2`, OOXML, EPUB, Web), V6-V8 naming + smart rules + cached SHA-256 dedup, and **Lecture Audio** (`Faster-Whisper` + Silero VAD + Vietnamese lexicon prompt + `[HH:MM:SS]` `media_segments`).
  - **Scientific Formulas & Special Characters:** Bidirectional Word OOXML OMML (`<m:oMath>`) / HTML5 MathML / LaTeX, `\ce{}` chemistry, SI units, strict **NFC-Safe** handling, `FormulaQA`, and dual FTS5 indexing.
  - **Multilingual Translation & Academic Visuals:** 16-script IR-preserving translator (`AcademicGlossary`, 4 backends, 3 bilingual layouts), **APA 7th** tables, dual **Mermaid + SVG** diagrams, and 5 Unicode **SVG/PNG** charts.
- **Pillar 3 — Knowledge Network & Systematization:** End-to-end Auto-Linking (docs, annotations, notes, `cites`, `part_of`), Unified GraphRAG v2 (BM25 + `chunk_vectors_v2` + SQLite PPR), 2-tier systematization audit, and KG SVG/Mermaid export.
- **Accumulated Experience Vault (`KAS Experience Store`):** Portable Markdown+YAML lessons (`01_decisions`..`05_benchmarks`) with device-local FTS5 cache, `kas experience sync`, Zero-Leak redaction gate, and MCP Resource `kas://experience/lessons`.
- **MCP `2026-07-28` Three-Layer Defense:** `~50` lean tools, `read_only` default, `VaultRootJail`, 10-language + BiDi IPI fencing, loopback HTTP `/mcp`, resumable `.kas_jobs/`, and `< 30 ms` cold import on a strict 7-layer DAG.

---

## 3. Two Official Optional Plugins (`plugins/`, Plugin API v2.1 — 8 Hooks)

Auto-discovered via `kas.plugins` entry points (`file_parsers`, `smart_rules`, `mcp_tools`, `backends`, `ingestors`, `rag_rerankers`, `translators`, `visual_renderers`). Inspect with `kas plugins doctor`.

| Plugin | Scope & Install |
| :--- | :--- |
| `kas-plugin-cloud-backends` | WebDAV, S3 / Cloudflare R2 / MinIO (SigV4), and `rclone` adapters (Pillar 1 + Experience Sync) — `pip install -e plugins/kas-plugin-cloud-backends` |
| `kas-plugin-publishers` | Pure-Python EPUB 3.3, `.pptx`, and academic LaTeX / BibTeX publishing (Pillar 2) — `pip install -e plugins/kas-plugin-publishers` |

---

## 4. Repository Map

```text
karius-academic-system/
├── python_mcp_hub/             # Stdlib MCP 2026-07-28 stdio/HTTP hub & 1-click connect.py
├── src/karius_academic_system/ # 7-layer DAG core (L0..L5: SQLite, Studio, RAG v2, KG, 25 CLI cmds)
├── plugins/                    # 2 official Plugin API v2.1 packages (cloud-backends, publishers)
├── digitizer_ssot/             # Apache-2.0 Digitizer SSOT v1.0.0 (Canonical IR 1.0.0 & compiler)
├── benchmarks/                 # KAS-VN-DocBench (incl. OMML/SI/NFC) & rag_scale_bench.py
├── scripts/                    # AST DAG + LOC + Security gate, CycloneDX SBOM & catalog sync
├── website/                    # Bilingual VI/EN GitHub Pages site
└── docs/                       # Architecture Blueprint, Roadmap, ADR-001..006, User/Dev Guides & V7/V8 Specs
```

---

## 5. Dual-Track Licensing

| Track & Scope | License |
| :--- | :--- |
| **Track 1 — Proprietary** (`src/`, `python_mcp_hub/`, `plugins/`, `scripts/`, `website/`) | All Rights Reserved — [`LICENSE`](LICENSE) |
| **Track 2 — Apache-2.0** (`digitizer_ssot/`: skills, Canonical IR `1.0.0`, compiler) | Apache-2.0 — [`digitizer_ssot/LICENSE`](digitizer_ssot/LICENSE) · [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md) |

---

## 6. Documentation & Quality Gates

- **Architecture, Roadmap & ADRs:** [`docs/architecture/KAS_ARCHITECTURE.md`](docs/architecture/KAS_ARCHITECTURE.md) · [`docs/ROADMAP.md`](docs/ROADMAP.md) · [`docs/adr/README.md`](docs/adr/README.md) (`ADR-001`..`ADR-006`)
- **Guides & Governance:** [`docs/USER_GUIDE.md`](docs/USER_GUIDE.md) · [`docs/DEVELOPER_GUIDE.md`](docs/DEVELOPER_GUIDE.md) · [`AGENTS.md`](AGENTS.md)

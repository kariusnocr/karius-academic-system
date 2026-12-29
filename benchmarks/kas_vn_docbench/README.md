# KAS-VN-DocBench v2.0 — Vietnamese & Multimodal Document Standardization Benchmark

> **Governance:** [ADR-016](../../docs/adr/ADR-016-digitizer-ssot-multichannel-and-self-evolution.md) · **Baseline Report:** [R0_DIGITIZER_BASELINE_REPORT.md](../../docs/migration/R0_DIGITIZER_BASELINE_REPORT.md)

## Design Principles
1. **Zero Hardcoded IDs or Private Corpus in Git (`AGENTS.md` Rule #6):** Never commit copyrighted books, personal lecture recordings, Google Drive IDs, or personal machine paths into this folder.
2. **Offline CI Synthetic Suite (`fixtures/synthetic_cases.json` — 20 Quantitative Gates across Groups A–H + R2–R4):**
   - **Groups A–E:** Vietnamese NFC fidelity, Silent Summarization / Omission Guard, Math Number Preservation, Token Budget Orchestration, and Indirect Prompt Injection (IPI) resistance.
   - **Groups R2–R4:** Dual-track faithful cleaning, diff-only patch guard, confidence-gated VLM token savings, resumable 240-page checkpoint orchestrator, and Academic 3A OOXML/PDF/MD gate.
   - **Group F (`INV-005` Exhaustive Video Coverage):** `F-01-video-exhaustive-coverage-inv005` (`gap_count == 0`, `100.0%` coverage) & `F-02-video-gap-regression-caught` (detects unflagged timeline gaps).
   - **Group G (Tag-Only Zero-Censorship Policy):** `G-01-unrestricted-tag-only-zero-censorship` & `G-02-silent-censorship-caught` (flags provider refusals & silent redaction).
   - **Group H (Multimodal Web Archive Ingest):** `H-01-web-html-table-math-ssrf-safe` (HTML/table/LaTeX/code extraction + SSRF private IP blocking) & `H-02-rss-atom-mhtml-provenance` (RSS 2.0 / Atom 1.0 / MHTML canonical URL & entry provenance).
3. **External Real Corpus Runner (`--corpus-dir` / `KAS_BENCH_CORPUS_DIR`):** Evaluates local PDFs and DOCX samples (text-layer vs scanned detection, legacy TCVN3/VNI encoding anomalies, Vietnamese diacritic ratio, local Tesseract `vie+eng` probe latency & CER/WER/FPR proxy, and Normal-edition token budget forecast).

## Usage
```bash
# 1. Offline synthetic CI suite
python3 benchmarks/kas_vn_docbench/run_benchmark.py

# 2. Profile an external local corpus folder (out of Git)
python3 benchmarks/kas_vn_docbench/run_benchmark.py \
  --corpus-dir /path/to/local_samples \
  --ocr-pages 2 \
  --out-json /tmp/baseline.json
```

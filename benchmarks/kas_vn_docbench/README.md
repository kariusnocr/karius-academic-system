# KAS-VN-DocBench v1.0 — Vietnamese Document Standardization Benchmark

> **Governance:** [ADR-016](../../docs/adr/ADR-016-digitizer-ssot-multichannel-and-self-evolution.md) · **Baseline Report:** [R0_DIGITIZER_BASELINE_REPORT.md](../../docs/migration/R0_DIGITIZER_BASELINE_REPORT.md)

## Design Principles
1. **Zero Hardcoded IDs or Private Corpus in Git (`AGENTS.md` Rule #6):** Never commit copyrighted books, personal lecture recordings, Google Drive IDs, or personal machine paths into this folder.
2. **Offline CI Synthetic Suite (`fixtures/synthetic_cases.json`):** Deterministic regression checks across Groups A–E (Vietnamese NFC fidelity, Silent Summarization / Omission Guard, Math Number Preservation, Token Budget Orchestration, and Indirect Prompt Injection resistance).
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

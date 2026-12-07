# M7 Vector Search PoC & Benchmark Report (`ADR-012`)

- **Date:** 2026-12-07
- **Branch:** `reengineering/kas-next`
- **Target ADR:** [`ADR-012`](../adr/ADR-012-sqlite-vector-search-strategy.md) — SQLite Vector Search Strategy (`sqlite-vec` vs Rust SIMD vs Dart Baseline) & Vietnamese NFC Hybrid RAG
- **Benchmark Harness:** [`packages/kas_ffi/tool/benchmark_m7_vector.dart`](../../packages/kas_ffi/tool/benchmark_m7_vector.dart)
- **Native Engine:** [`rust/kas_vector_engine/src/lib.rs`](../../rust/kas_vector_engine/src/lib.rs) exported via [`rust/kas_ffi/src/lib.rs`](../../rust/kas_ffi/src/lib.rs)

---

## 1. Executive Decision

**Winner Selected for KAS NEXT (`ADR-012` Accepted):** **Candidate B — Rust SIMD Vector Engine (`rust/kas_vector_engine` inside `libkas_ffi`) with bounded paged scanning over SQLite `doc_chunks.vector_f32` BLOBs + precomputed `document_centroids`**, with **Candidate C (`DartVectorEngine`)** retained as a 100% compatible zero-native fallback.

### Why Candidate B decisively beats Candidate A (`sqlite-vec`) and Candidate C (Dart-only)
1. **Latency Gate (`< 150 ms` p95 on 200k chunks):** Rust SIMD achieves **26.74 ms p95** on `200k × 256d` (**6.52× faster** than Dart's 157.05 ms) and **79.68 ms p95** even on worst-case `200k × 768d` (**6.93× faster** than Dart's 476.75 ms).
2. **Exact Accuracy (`Recall@10 = 100.0%`):** Zero approximate-index degradation; exact cosine similarity over L2-normalized vectors.
3. **100% KAS v3.0 Compatibility (`max_abs_diff = 1.728e-08`):** Verified against 11 Vietnamese NFC/NFD academic golden vectors from legacy [`ai/rag.py:local_tfidf_embed`](../../src/karius_academic_system/ai/rag.py) (`< 1e-6` gate exceeded by 50×). Existing `doc_chunks.vector_f32` BLOBs migrated in M3 work immediately with zero re-embedding.
4. **Zero Packaging Risk (Windows 11 SAC + Android API 35 16 KB ELF):** Reuses the existing `libkas_ffi.so` / `kas_ffi.dll` artifact (`+0.2 MB`, total `2.2 MB`), already verified `PT_LOAD p_align = 0x4000` (16 KB) and signed within MSIX/Authenticode — eliminating third-party `sqlite-vec` C extension distribution, signing, and filtered virtual-table bugs (`chunks_vec0` stale row leaks).
5. **Bounded Memory on Android (`< 120 MB` RSS):** Measuring naive per-query `copy+Isolate` proved copying 200k rows across isolates costs `2,051 ms` and doubles RAM; therefore `HybridRagEngine` streams SQLite pages (`scanPageSize = 4096` rows = **4 MB reusable native buffer**) directly into `RustVectorEngine.knnSearchNativeBuffers`, while `findRelatedDocuments` queries only `document_centroids` (1 vector per document instead of loading raw text).

---

## 2. Measured Benchmark Results (Linux x64 Release `-O3` + Dart 3.14.0 VM)

| Workload | Dart `Float32List` p50 / p95 | Rust SIMD (Warm/Paged Native Buffer) p50 / p95 | Speedup (p50) | Naive Copy+Isolate p50 | Recall@10 vs Exact |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **50k × 256d** (`local_vi_nfc:256`) | 38.21 ms / 41.33 ms | **6.56 ms / 6.96 ms** | **5.82×** | 489.56 ms | **100.0%** |
| **200k × 256d** (Target Large Vault) | 151.59 ms / 157.05 ms *(fail >150ms)* | **23.25 ms / 26.74 ms** *(PASS)* | **6.52×** | 2,051.15 ms | **100.0%** |
| **50k × 768d** (Multilingual Dense) | 113.03 ms / 140.24 ms | **17.03 ms / 20.17 ms** | **6.64×** | 681.63 ms | **100.0%** |
| **200k × 768d** (Worst-Case Large Dense) | 461.18 ms / 476.75 ms *(fail >150ms)* | **66.53 ms / 79.68 ms** *(PASS)* | **6.93×** | 5,720.24 ms | **100.0%** |

---

## 3. Parity, Integrity & Binary Compliance Verification

| Gate | Requirement (`ADR-012`) | Measured Result | Status |
| :--- | :--- | :--- | :---: |
| **Vietnamese NFC/NFD Parity** | Max abs diff `< 1e-6` vs Python `local_tfidf_embed` | `1.728e-08` across 11 NFC/NFD golden cases (`migration/test_vectors/local_vi_nfc_golden.json`) | **PASS** |
| **Zero-Orphan Index Mutation** | 100 repeated upsert/delete cycles → 0 orphan rows | 100× upsert + delete verified in `packages/kas_rag/test/kas_rag_test.dart`: `0` rows in `doc_chunks`, `chunks_fts`, `document_centroids` | **PASS** |
| **Prefix Normalization Bug** | Eliminate `openai_compat:` vs `openai:` re-embed loop | `CanonicalEmbeddingModelId` unifies `openai_compat` → `openai:<model>` | **PASS** |
| **Android 16 KB ELF Alignment** | `PT_LOAD p_align >= 0x4000` | `libkas_ffi.so` (`2.2 MB`): `p_align=[0x4000, 0x4000, 0x4000, 0x4000]` | **PASS** |
| **Local-First Egress & Security** | Zero unconsented external calls; Gemini key in `x-goog-api-key` | Verified in `packages/kas_ai/test/kas_ai_test.dart` (`AiEgressGuard`) | **PASS** |

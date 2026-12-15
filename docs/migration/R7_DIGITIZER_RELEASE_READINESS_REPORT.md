# KAS Digitizer Studio — R7 Native PoC (`ADR-013` Pha 2) & G6 4-Channel Release Readiness Report

> **Ngày hoàn tất:** 2026-12-15  
> **Phiên bản SSOT:** `1.2.0` (`Apache-2.0`) · **Canonical IR:** `2.2.0` · **Release Ledger ID:** `rel-1.2.0-r7-g6`  
> **Kiến trúc chuẩn:** [`ADR-016`](../adr/ADR-016-digitizer-ssot-multichannel-and-self-evolution.md) · [`ADR-013`](../adr/ADR-013-ocr-asr-strategy.md) · [`ADR-011`](../adr/ADR-011-lan-sync-protocol.md) · [`ADR-008`](../adr/ADR-008-fsrs-4-5-hybrid-scheduler.md)

---

## 1. Tổng kết Lộ trình Nghiên cứu & Phát triển (R0 → R7)

Toàn bộ 8 mốc kỹ thuật của **KAS – Digitizer Studio** đã được triển khai, kiểm thử định lượng, và tích hợp liên tục vào `main`:

| Mốc | Phạm vi & Deliverables cốt lõi | PR / Trạng thái |
| :---: | :--- | :--- |
| **R0** | `ADR-016`, kho SSOT `digitizer_ssot/` (v1.2.0 `Apache-2.0`), trình biên dịch 4 kênh `kas_dist_compiler.py`, Canonical IR v2.2.0 (Dart + Python), `KAS-VN-DocBench` + báo cáo baseline thực nghiệm. | PR #57 · **Merged (`main`)** |
| **R1** | Vá bảo mật `R-06` (`VaultRootJail`) & `R-21` (Zero-Silent-Egress), chuẩn hóa `whisper-cli` + diarization hook, nâng cấp `kas_digitizer_worker.py` lên JSON-RPC v2 + `kas digitizer` CLI + CI gates. | PR #58 · **Merged (`main`)** |
| **R2** | Hybrid Perception 3 tầng (`Tier-0` digital + TCVN3, `Tier-1` local OCR + media classifier, `Tier-2` confidence-gated crop VLM tiết kiệm ≥40% vision tokens), Dual-Track Faithful Cleaner + Adaptive Personal Lexicon + Diff-Only Verifier Patch Guard. | PR #59 · **Merged (`main`)** |
| **R3** | Progressive Skill Runtime (`SkillRegistryLoader` tiết kiệm 67.2% ngữ cảnh Normal / ≥80% Advanced), `plan-graph-v1`, TOC Unit Chunker & Resumable Orchestrator chịu lỗi 240 trang (crash tại unit 12, resume từ unit 13, `FPR = 1.0`). | PR #60 · **Merged (`main`)** |
| **R4** | Stage 3A Multi-Format Exporter (`.docx` Times New Roman 12pt đen căn đều + TOC + Phụ lục đối chiếu nguyên văn, `.pdf` 100% AGPL-free, `.pptx` + Speaker Notes, `.md`) & Stage 3B Study Products (Second Brain + FSRS-4.5 `fsrs_4_5_upstream`, Outline, Bloom Exam Bank, Mermaid/FreeMind Mind Map, Video Script + `.srt`/`.vtt`) với 100% `source_block_ids` provenance. | PR #61 · **Merged (`main`)** |
| **R5** | IPLCP Living Code Explorer (`inspect-project` SHA-256 + tamper/redaction check, `diff-project` unified diff vs SSOT, `replay` tái lập nguyên văn) & 4-Tier Governed Self-Evolution Engine (Tầng 1 1-Click Undo, Tầng 2–4 Sandbox A/B Benchmark + Immutable Security Core Guard + phê duyệt Chủ dự án + Rollback ledger). | PR #62 · **Merged (`main`)** |
| **R6** | Giao diện **Flutter Digitizer Studio** (`apps/kas_app/lib/features/digitizer/`) cho Windows x64 Desktop & Android API 35 Mobile (Intake/Budget, Zero-Silent-Egress, Android LAN Offload `ADR-011`, Side-by-Side Provenance Review, IPLCP Explorer, Self-Evolution Inbox) vượt kiểm định Accessibility WCAG (`androidTapTargetGuideline`, `labeledTapTargetGuideline`, `textContrastGuideline` ở 1.0x & 1.4x trên `360×640`). | PR #63 · **Merged (`main`)** |
| **R7** | Native Rust PoC (`kas_ffi_eval_fpr_batch` panic-safe trong `rust/kas_ffi` + Dart FFI `RustDigitizerFidelityEngine`), benchmark định lượng Rust vs Dart (`ADR-013` Pha 2), xác thực đồng bộ 4 kênh phân phối & cổng phát hành **G6**. | PR #64 · **Hoàn tất** |

---

## 2. Kết quả Benchmark Định lượng — Rust Native FFI vs Pure Dart (`ADR-013` Pha 2)

Chạy trực tiếp bằng `dart run tool/benchmark_r7_digitizer_fpr.dart` trong `packages/kas_ffi/` trên tập 40 đoạn văn bản học thuật tiếng Việt có dấu (1.073 ký tự/đoạn, tổng **42.920 ký tự Unicode**):

| Chỉ số | Pure Dart Baseline | Rust Native FFI (`kas_ffi_eval_fpr_batch`) | Kết luận |
| :--- | :---: | :---: | :--- |
| Thời gian xử lý 40 đoạn (42.920 ký tự) | `708.42 ms` | **`184.71 ms`** | **Nhanh hơn 3.84×** |
| Sai lệch tối đa `|FPR_rust - FPR_dart|` | — | **`0.000000`** | Tương đương toán học 100% |
| An toàn ranh giới FFI (`catch_unwind` + `kas_ffi_string_free`) | N/A | **0 `unwrap()` ở biên FFI** | Đạt chuẩn Rule 03 & G6 |

**Quyết định kỹ thuật (`ADR-013` Pha 2):** Đạt ngưỡng tốc độ (> 3×) và độ chính xác tuyệt đối (`delta = 0.0`), đủ tiêu chuẩn giữ `kas_ffi_eval_fpr_batch` trong lõi Rust đa nền tảng (`Windows x64 MSVC` + `Android arm64-v8a/x86_64` 16 KB ELF aligned) để tăng tốc bước Omission Guard / Replay QA cho tài liệu sách dài hàng trăm trang; các khâu OCR/ASR nặng tiếp tục dùng Python Worker v2 trên Desktop và Android Light OCR / LAN Offload (`ADR-011`) trên di động.

---

## 3. Xác thực Đồng bộ 4 Kênh Phân phối (`kas_dist_compiler.py --verify`)

Biên dịch từ 1 nguồn chân lý duy nhất `digitizer_ssot/` (`v1.2.0`, `Apache-2.0`):

| Kênh phân phối | Sản phẩm biên dịch | Trạng thái xác thực |
| :--- | :--- | :---: |
| **Kênh 1 — Phần mềm KAS & CLI** | `app/kas_app_contract.json` (`sha256: 04c7ef63…`), `packages/kas_digitizer`, `apps/kas_cli`, `apps/kas_app` (`/studio`) | **PASS** |
| **Kênh 2 — Plugin & Skill AI** | `kas-digitizer-studio-{compact,normal,advanced,3-editions}-1.2.0.zip` + Platform Adapters (Gemini, ChatGPT OpenAPI 3.1, Claude, Antigravity, Cursor) | **PASS** |
| **Kênh 3 — Prompt Văn bản** | `KAS-Lite.txt` (1.054 chars), `KAS-Faithful-Standard.txt` (2.412 chars), `KAS-Multimodal-Media.txt` (3.165 chars), `KAS-Orchestrator-MultiAgent.txt` (3.957 chars) | **PASS** |
| **Kênh 4 — Prompt Tệp tin** | `KAS_Master_Prompt_v1.2.0.{md,docx,json}` + `KAS_Agent_Starter_Bundle_v1.2.0.zip` (nhúng sẵn `kas_project_bootstrap.py`) | **PASS** |

---

## 4. Bảng kiểm Cổng Chất lượng Phát hành (Quality Gates G0–G6)

- [x] **G0–G1 (Inventory & Design):** `ADR-016` đã phê duyệt, báo cáo baseline `R0_DIGITIZER_BASELINE_REPORT.md` đầy đủ.
- [x] **G2 (Code Quality):** `cargo fmt --check`, `cargo clippy --all-targets -- -D warnings`, `dart format --set-exit-if-changed`, `dart analyze --fatal-infos`, `flutter analyze`, `ruff check`, `mypy src` (158 files) — **0 lỗi / 0 cảnh báo**.
- [x] **G3 (Functional Parity):** `KAS-VN-DocBench` đạt **21/21 synthetic gates PASS (100%)** bao phủ R0–R5.
- [x] **G4 (Data Integrity & Privacy):** `pytest` R0–R5 + v3.0.1 security **30/30 PASS**; Drift là single-writer SQLite duy nhất (`ADR-005`); `VaultRootJail` (`-32003`), `Zero-Silent-Egress`, `SnapshotRedactor`, và diễn tập Rollback trong `evolution_store/known_good_releases.jsonl` đã kiểm chứng.
- [x] **G5 (Cross-Platform):** CI GitHub Actions xanh liên tiếp trên **Windows x64 + Rust MSVC FFI**, **Android API 35 (`arm64-v8a` + `x86_64`) + 16 KB ELF alignment**, **Android APK v2**, **Windows 11 SAC-Safe PowerShell 5.1**, và **Linux x64 Rust+Dart**.
- [x] **G6 (Release Readiness):** `scripts/verify_g6_security_gate.py` **PASS** (0 hardcoded secrets, 0 telemetry SDKs, Clean Architecture intact, Rust FFI panic-safe, Android permanent `applicationId` `io.github.kariusnocr.kas` & SHA-1 cố định nguyên vẹn, Windows MSIX & legacy `.ps1`/`.cmd` 7-bit ASCII + CRLF nguyên vẹn).

# M11 Parallel Cutover & Rollback Runbook (`KAS NEXT v4.0.0-beta.1`)

- **Date:** 2026-12-07
- **Cutover Strategy:** **Option A — Parallel Cutover with Rollback Window** (approved by Project Owner).
- **Legacy Baseline Preserved:** `src/karius_academic_system/`, SPA/PWA, `packaging/windows/`, `packaging/android/install_android_termux.sh`, and `packaging/sync_version.py --check` (`KAS v3.0.0`, `versionCode 30000`) remain **100% intact** throughout the rollback window.
- **Release Candidate Version:** `4.0.0-beta.1` (`versionCode 40000`, Target Schema `v10`, FFI ABI `v1`).

---

## 1. Pre-Cutover Checklist (Completed)

1. **PR #54 (`fix/m0-critical-security-hotfix` → `main`):** Merge first into `main` so legacy KAS v3.0.x carries all M0 critical security patches (`R-02`, `R-03`, `R-06`).
2. **Quality Gates G0–G6:** Verified green in [`M10_HARDENING_AND_G6_READINESS_REPORT.md`](M10_HARDENING_AND_G6_READINESS_REPORT.md) and live GitHub Actions (`kas-next-ci.yml`).
3. **Architecture Governance:** 15 / 15 ADRs (`ADR-001` .. `ADR-015`) formally `Accepted`.

---

## 2. Safe Database Migration Procedure (Zero Mutation of Legacy `kas.db`)

KAS NEXT never edits your legacy KAS v3.0 `kas.db` in place:

```bash
# 1. Inspect, SHA-256 backup, and migrate legacy v5/v8/v9 DB into a new Target Schema v10 file
kas migrate /path/to/legacy/kas.db /path/to/kas_next/kas_v10.db --backup-dir /path/to/backups

# 2. Verify PRAGMA integrity_check, foreign_key_check, WAL mode, and schema_migrations
kas db-check /path/to/kas_next/kas_v10.db
```

### Data Safety Guarantees
- Source `kas.db` is opened **strictly read-only** (`PRAGMA query_only = ON`) and verified by SHA-256 before and after migration.
- All v3.0 flashcards are tagged `scheduler_version = 'fsrs_kas_legacy_v1'` (100% replay parity); newly created cards use `fsrs_4_5_upstream`.
- All existing `doc_chunks.vector_f32` BLOBs (`local_vi_nfc:256`) work immediately with zero re-embedding (`max_abs_diff = 1.728e-08`).
- Orphan legacy records are preserved in `ConflictReport` rather than silently deleted.

---

## 3. Platform Cutover Steps (`Windows` & `Android`)

### Windows 10/11 (x64)
1. Build & sign via [`packaging/kas_next/windows/build_and_sign_msix.ps1`](../../packaging/kas_next/windows/build_and_sign_msix.ps1) (Microsoft Trusted Signing / Authenticode).
2. Install `kas_app` alongside legacy Python `kas` (side-by-side during rollback window).
3. Configure IDE MCP clients (Antigravity, Cursor, Claude Desktop) using 1-click JSON:
   ```powershell
   kas.exe mcp config --policy read_only
   ```

### Android 8.0–15+ (`arm64-v8a` + `x86_64`)
1. Build release APK signed with the permanent keystore (`KAS_ANDROID_KEYSTORE_*` env vars).
2. Verify both mandatory release gates before distribution:
   ```bash
   python3 scripts/verify_elf_16kb.py app-release.apk
   python3 scripts/verify_android_release_cert.py app-release.apk
   ```
3. Because `applicationId = io.github.kariusnocr.kas`, permanent SHA-1 matches `FF:D4:BA:CE:...`, and `versionCode 40000 > 30000`, Android upgrades smoothly in place.

---

## 4. Rollback Runbook (Instant Zero-Loss Reversion)

If any Critical/High issue surfaces during the rollback window:
1. **Desktop / CLI:** Close KAS NEXT (`kas_app` / `kas`), reopen your untouched legacy `kas.db` in KAS v3.0.0 — or restore the exact pre-migration database bytes via `RollbackManager` using the verified SHA-256 backup in `/path/to/backups`.
2. **Android:** Reinstall the archived `kas-android.apk` (`v3.0.0`, `versionCode 30000`) after backing up the vault directory (note: Android requires uninstalling `40000` before downgrading to `30000`, so vault files stored in SAF/external folder remain safe).
3. **Sync:** Because LAN Sync v2 uses a distinct TLS `/api/sync/v2/*` namespace and immutable `sync_oplog`, rolling back never corrupts v3.0 vault files.

---

## 5. Exit Criteria for Future Phase-2 Legacy Retirement (M11.2)

Legacy `src/karius_academic_system/`, SPA/PWA, and Chaquopy Android build will only be retired in a future owner-approved PR after:
- [ ] Rollback window completes with **0 Critical / 0 High** regressions across Windows x64 and Android API 26–35.
- [ ] At least one signed production release (`v4.0.0`) verified on physical Windows 11 SAC & Android 15 (16 KB page size) hardware.
- [ ] Explicit owner sign-off to execute [`LEGACY_RETIREMENT_PLAN.md`](LEGACY_RETIREMENT_PLAN.md) (retaining `scripts/kas_digitizer_worker.py` for Phase-1 OCR/HTR/ASR and `install_android_termux.sh` in legacy mode per Owner Decision #4).

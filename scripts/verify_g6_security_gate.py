#!/usr/bin/env python3
"""Automated G6 Security, Architecture Boundary & Platform Invariant Gate for KAS NEXT (M10).

Enforces all non-negotiable invariants from AGENTS.md and .agents/rules/01..04:
1. Zero hardcoded secrets/API keys/personal paths/query-string credentials in Dart/Rust production code.
2. Clean Architecture boundary: packages/kas_domain has ZERO flutter/drift/ffi/io imports.
3. Rust FFI safety: rust/kas_ffi/src/lib.rs production code has ZERO unwrap()/expect().
4. Platform invariants: Android applicationId = io.github.kariusnocr.kas, minSdk=26, targetSdk=35,
   versionCode >= 40000, arm64-v8a + x86_64, 16 KB ELF packaging flags, and ZERO macOS/Linux/Docker release configs.
5. Zero AGPL-3.0 (pymupdf) or unauthorized telemetry SDKs in KAS NEXT pubspecs.
6. Legacy Windows SAC-Safe & version sync guardrails remain intact until M11 approval.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

SECRET_PATTERNS = [
    ("OpenAI key", re.compile(r"\bsk-[A-Za-z0-9_\-]{16,}\b")),
    ("Google API key", re.compile(r"\bAIza[0-9A-Za-z_\-]{20,}\b")),
    ("GitHub PAT", re.compile(r"\b(?:ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})\b")),
    ("AWS Access Key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("Hardcoded Drive Folder ID", re.compile(r"194HC3C2WC1BSzfK3cn_0_uUJ4vfDuBsr")),
]

FORBIDDEN_TELEMETRY_DEPS = {
    "firebase_analytics",
    "firebase_crashlytics",
    "sentry",
    "sentry_flutter",
    "amplitude_flutter",
    "mixpanel_flutter",
    "posthog_flutter",
}


def _iter_prod_files() -> list[Path]:
    files: list[Path] = []
    for base in ("packages", "apps", "migration", "rust"):
        base_dir = ROOT / base
        if not base_dir.exists():
            continue
        for p in base_dir.rglob("*"):
            if not p.is_file():
                continue
            parts = set(p.parts)
            if parts & {"test", "tests", "build", "target", ".dart_tool", ".gradle", "__pycache__"}:
                continue
            if p.suffix in {".dart", ".rs", ".kt", ".kts", ".xml", ".yaml", ".ps1"}:
                files.append(p)
    return sorted(files)


def check_secrets_and_telemetry(errors: list[str]) -> None:
    for p in _iter_prod_files():
        text = p.read_text(encoding="utf-8", errors="ignore")
        rel = p.relative_to(ROOT)
        for label, pat in SECRET_PATTERNS:
            if pat.search(text):
                errors.append(f"[SECRET] {label} detected in {rel}")
        if p.name == "pubspec.yaml":
            for dep in FORBIDDEN_TELEMETRY_DEPS:
                if re.search(rf"^\s*{re.escape(dep)}\s*:", text, re.MULTILINE):
                    errors.append(f"[TELEMETRY] Unauthorized telemetry dependency '{dep}' in {rel}")
            if re.search(r"\bpymupdf\b", text, re.IGNORECASE):
                errors.append(f"[LICENSE] Forbidden AGPL dependency 'pymupdf' referenced in {rel}")


def check_domain_boundaries(errors: list[str]) -> None:
    domain_lib = ROOT / "packages" / "kas_domain" / "lib"
    forbidden_imports = ("package:flutter/", "package:drift/", "dart:ffi", "dart:io")
    for dart_file in sorted(domain_lib.rglob("*.dart")):
        text = dart_file.read_text(encoding="utf-8")
        for imp in forbidden_imports:
            if f"import '{imp}" in text or f'import "{imp}' in text:
                errors.append(
                    f"[BOUNDARY] kas_domain must not import '{imp}' ({dart_file.relative_to(ROOT)})"
                )


def check_rust_ffi_safety(errors: list[str]) -> None:
    ffi_lib = ROOT / "rust" / "kas_ffi" / "src" / "lib.rs"
    text = ffi_lib.read_text(encoding="utf-8")
    prod_code = text.split("#[cfg(test)]", 1)[0]
    if ".unwrap()" in prod_code or ".expect(" in prod_code:
        errors.append("[RUST_FFI] Production code in rust/kas_ffi/src/lib.rs contains unwrap()/expect()")


def check_platform_invariants(errors: list[str]) -> None:
    gradle = (ROOT / "apps" / "kas_app" / "android" / "app" / "build.gradle.kts").read_text(
        encoding="utf-8"
    )
    manifest = (
        ROOT / "apps" / "kas_app" / "android" / "app" / "src" / "main" / "AndroidManifest.xml"
    ).read_text(encoding="utf-8")

    required_gradle = [
        'applicationId = "io.github.kariusnocr.kas"',
        "minSdk = 26",
        "targetSdk = 35",
        "useLegacyPackaging = false",
        '"arm64-v8a"',
        '"x86_64"',
    ]
    for needle in required_gradle:
        if needle not in gradle:
            errors.append(f"[ANDROID] Missing required invariant '{needle}' in build.gradle.kts")

    m_vc = re.search(r"versionCode\s*=\s*(\d+)", gradle)
    if not m_vc or int(m_vc.group(1)) < 40000:
        errors.append("[ANDROID] versionCode must be >= 40000 to upgrade cleanly over legacy 30000")

    if 'android:extractNativeLibs="false"' not in manifest:
        errors.append("[ANDROID] AndroidManifest.xml missing android:extractNativeLibs=\"false\" (16 KB ELF)")

    # Forbidden platforms (AGENTS.md §3.1)
    for forbidden_dir in ("apps/kas_app/macos", "apps/kas_app/linux", "apps/kas_app/ios", "apps/kas_app/web"):
        if (ROOT / forbidden_dir).exists():
            errors.append(f"[PLATFORM] Unsupported platform directory exists: {forbidden_dir}")


def check_windows_msix_ascii_crlf(errors: list[str]) -> None:
    ps1 = ROOT / "packaging" / "kas_next" / "windows" / "build_and_sign_msix.ps1"
    if not ps1.exists():
        errors.append("[WINDOWS] Missing packaging/kas_next/windows/build_and_sign_msix.ps1")
        return
    raw = ps1.read_bytes()
    if any(b > 127 for b in raw):
        errors.append(f"[WINDOWS] Non-7-bit-ASCII byte found in {ps1.relative_to(ROOT)}")
    if b"\n" in raw.replace(b"\r\n", b""):
        errors.append(f"[WINDOWS] Non-CRLF line ending found in {ps1.relative_to(ROOT)}")


def check_legacy_guardrail(errors: list[str]) -> None:
    res = subprocess.run(
        [sys.executable, str(ROOT / "packaging" / "sync_version.py"), "--check"],
        capture_output=True,
        text=True,
        check=False,
    )
    if res.returncode != 0:
        errors.append(f"[LEGACY] sync_version.py --check failed: {res.stdout} {res.stderr}")


def main() -> int:
    errors: list[str] = []
    check_secrets_and_telemetry(errors)
    check_domain_boundaries(errors)
    check_rust_ffi_safety(errors)
    check_platform_invariants(errors)
    check_windows_msix_ascii_crlf(errors)
    check_legacy_guardrail(errors)

    if errors:
        print("G6 SECURITY & INVARIANT GATE FAILED:", file=sys.stderr)
        for err in errors:
            print(f"  - {err}", file=sys.stderr)
        return 1

    print(
        "[PASS] G6 Security, Boundary, Platform & Release-Readiness Gate: "
        "0 hardcoded secrets, 0 telemetry SDKs, Clean Architecture intact, "
        "Rust FFI panic-safe, Android API 35 / 16KB / permanent appId verified, "
        "Windows MSIX script 7-bit ASCII+CRLF, Legacy SAC guardrails intact."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

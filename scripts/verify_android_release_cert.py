#!/usr/bin/env python3
"""Verify Android APK signing certificate matches KAS permanent release keystore (AGENTS.md §3.2).

Supports modern APK Signature Scheme v2/v3/v4 via Android SDK `apksigner verify --print-certs`
(required for AGP 8+ with minSdk >= 24) and falls back to `keytool -printcert -jarfile` for v1 JARs.

Permanent Android identity for `io.github.kariusnocr.kas`:
  SHA-1  : FF:D4:BA:CE:3C:48:C1:53:AF:BC:44:B3:AD:FE:6D:5C:31:8B:61:BC
  SHA-256: EC:65:9D:B8:08:53:33:6C:CE:BA:66:46:F2:3F:19:21:D6:2F:12:D3:DB:8B:6C:08:BE:7F:1F:51:14:1E:A0:96
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

EXPECTED_SHA1 = "FF:D4:BA:CE:3C:48:C1:53:AF:BC:44:B3:AD:FE:6D:5C:31:8B:61:BC"
EXPECTED_SHA256 = (
    "EC:65:9D:B8:08:53:33:6C:CE:BA:66:46:F2:3F:19:21:D6:2F:12:D3:DB:8B:6C:08:BE:7F:1F:51:14:1E:A0:96"
)


def _normalize_hex(digest: str) -> str:
    clean = re.sub(r"[^0-9A-Fa-f]", "", digest).upper()
    if len(clean) % 2 != 0 or not clean:
        return ""
    return ":".join(clean[i : i + 2] for i in range(0, len(clean), 2))


def _find_apksigner() -> str | None:
    on_path = shutil.which("apksigner")
    if on_path:
        return on_path
    sdk_root = Path(
        os.environ.get("ANDROID_HOME")
        or os.environ.get("ANDROID_SDK_ROOT")
        or "/usr/local/lib/android/sdk"
    )
    build_tools = sdk_root / "build-tools"
    if build_tools.exists():
        candidates = sorted(build_tools.glob("*/apksigner"))
        if candidates:
            return str(candidates[-1])
    return None


def _extract_digests(apk_path: Path) -> tuple[str, str, str]:
    apksigner = _find_apksigner()
    if apksigner:
        res = subprocess.run(
            [apksigner, "verify", "--print-certs", str(apk_path)],
            capture_output=True,
            text=True,
            check=False,
        )
        if res.returncode == 0:
            out = res.stdout
            m1 = re.search(r"SHA-1 digest:\s*([0-9A-Fa-f:]+)", out)
            m256 = re.search(r"SHA-256 digest:\s*([0-9A-Fa-f:]+)", out)
            if m1 and m256:
                return _normalize_hex(m1.group(1)), _normalize_hex(m256.group(1)), "apksigner (v2/v3)"

    res = subprocess.run(
        ["keytool", "-printcert", "-jarfile", str(apk_path)],
        capture_output=True,
        text=True,
        check=False,
    )
    out = res.stdout
    m1 = re.search(r"SHA1:\s*([0-9A-Fa-f:]+)", out)
    m256 = re.search(r"SHA256:\s*([0-9A-Fa-f:]+)", out)
    return (
        _normalize_hex(m1.group(1)) if m1 else "",
        _normalize_hex(m256.group(1)) if m256 else "",
        "keytool (v1)",
    )


def verify_apk_cert(apk_path: Path) -> int:
    if not apk_path.exists():
        print(f"ERROR: APK not found: {apk_path}", file=sys.stderr)
        return 2

    actual_sha1, actual_sha256, tool = _extract_digests(apk_path)
    if actual_sha1 != EXPECTED_SHA1 or actual_sha256 != EXPECTED_SHA256:
        print(
            f"FAIL: APK certificate does NOT match permanent KAS release keystore (tool={tool})!",
            file=sys.stderr,
        )
        print(f"  Expected SHA-1  : {EXPECTED_SHA1}", file=sys.stderr)
        print(f"  Actual   SHA-1  : {actual_sha1}", file=sys.stderr)
        print(f"  Expected SHA-256: {EXPECTED_SHA256}", file=sys.stderr)
        print(f"  Actual   SHA-256: {actual_sha256}", file=sys.stderr)
        return 1

    print(
        f"[PASS] {apk_path.name}: verified via {tool} — matches permanent KAS Android release certificate (SHA-1 & SHA-256)."
    )
    return 0


def main() -> int:
    if len(sys.argv) != 2:
        print("Usage: python3 scripts/verify_android_release_cert.py <path/to/app-release.apk>", file=sys.stderr)
        return 2
    return verify_apk_cert(Path(sys.argv[1]))


if __name__ == "__main__":
    raise SystemExit(main())

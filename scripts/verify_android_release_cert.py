#!/usr/bin/env python3
"""Verify Android APK signing certificate matches KAS permanent release keystore (AGENTS.md §3.2).

Permanent Android identity for `io.github.kariusnocr.kas`:
  SHA-1  : FF:D4:BA:CE:3C:48:C1:53:AF:BC:44:B3:AD:FE:6D:5C:31:8B:61:BC
  SHA-256: EC:65:9D:B8:08:53:33:6C:CE:BA:66:46:F2:3F:19:21:D6:2F:12:D3:DB:8B:6C:08:BE:7F:1F:51:14:1E:A0:96
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

EXPECTED_SHA1 = "FF:D4:BA:CE:3C:48:C1:53:AF:BC:44:B3:AD:FE:6D:5C:31:8B:61:BC"
EXPECTED_SHA256 = (
    "EC:65:9D:B8:08:53:33:6C:CE:BA:66:46:F2:3F:19:21:D6:2F:12:D3:DB:8B:6C:08:BE:7F:1F:51:14:1E:A0:96"
)


def verify_apk_cert(apk_path: Path) -> int:
    if not apk_path.exists():
        print(f"ERROR: APK not found: {apk_path}", file=sys.stderr)
        return 2

    res = subprocess.run(
        ["keytool", "-printcert", "-jarfile", str(apk_path)],
        capture_output=True,
        text=True,
        check=False,
    )
    if res.returncode != 0:
        print(f"ERROR: keytool failed: {res.stderr}", file=sys.stderr)
        return 1

    out = res.stdout
    sha1_match = re.search(r"SHA1:\s*([0-9A-Fa-f:]+)", out)
    sha256_match = re.search(r"SHA256:\s*([0-9A-Fa-f:]+)", out)
    actual_sha1 = sha1_match.group(1).upper() if sha1_match else ""
    actual_sha256 = sha256_match.group(1).upper() if sha256_match else ""

    if actual_sha1 != EXPECTED_SHA1 or actual_sha256 != EXPECTED_SHA256:
        print("FAIL: APK certificate does NOT match permanent KAS release keystore!", file=sys.stderr)
        print(f"  Expected SHA-1  : {EXPECTED_SHA1}", file=sys.stderr)
        print(f"  Actual   SHA-1  : {actual_sha1}", file=sys.stderr)
        print(f"  Expected SHA-256: {EXPECTED_SHA256}", file=sys.stderr)
        print(f"  Actual   SHA-256: {actual_sha256}", file=sys.stderr)
        return 1

    print(f"[PASS] {apk_path.name}: matches permanent KAS Android release certificate (SHA-1 & SHA-256).")
    return 0


def main() -> int:
    if len(sys.argv) != 2:
        print("Usage: python3 scripts/verify_android_release_cert.py <path/to/app-release.apk>", file=sys.stderr)
        return 2
    return verify_apk_cert(Path(sys.argv[1]))


if __name__ == "__main__":
    raise SystemExit(main())

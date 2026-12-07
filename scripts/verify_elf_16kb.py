#!/usr/bin/env python3
"""Verify 16 KB ELF LOAD segment alignment for Android 15 (targetSdk 35) native libraries.

Usage:
  python3 scripts/verify_elf_16kb.py <path-to-.so-or-.apk-or-dir> [...]

Exits 0 iff every discovered ELF shared object (.so) has all PT_LOAD segments
with p_align >= 16384 (0x4000). Works directly on raw ELF binaries without
requiring external readelf/llvm-readobj binaries.
"""

from __future__ import annotations

import pathlib
import struct
import sys
import zipfile
from typing import Iterable, Tuple

ELF_MAGIC = b"\x7fELF"
PT_LOAD = 1
MIN_ALIGN_BYTES = 16384  # 16 KB (0x4000)


def check_elf_bytes(data: bytes, label: str) -> Tuple[bool, str]:
    if len(data) < 64 or data[:4] != ELF_MAGIC:
        return False, f"{label}: not a valid ELF binary"
    ei_class = data[4]
    ei_data = data[5]
    endian = "<" if ei_data == 1 else ">" if ei_data == 2 else None
    if endian is None:
        return False, f"{label}: unsupported ELF endianness ({ei_data})"

    if ei_class == 2:  # 64-bit ELF (arm64-v8a, x86_64)
        e_phoff = struct.unpack_from(f"{endian}Q", data, 32)[0]
        e_phentsize, e_phnum = struct.unpack_from(f"{endian}HH", data, 54)
        aligns = []
        for idx in range(e_phnum):
            off = e_phoff + idx * e_phentsize
            if off + 56 > len(data):
                return False, f"{label}: truncated program header #{idx}"
            p_type = struct.unpack_from(f"{endian}I", data, off)[0]
            if p_type == PT_LOAD:
                p_align = struct.unpack_from(f"{endian}Q", data, off + 48)[0]
                aligns.append(p_align)
    elif ei_class == 1:  # 32-bit ELF
        e_phoff = struct.unpack_from(f"{endian}I", data, 28)[0]
        e_phentsize, e_phnum = struct.unpack_from(f"{endian}HH", data, 42)
        aligns = []
        for idx in range(e_phnum):
            off = e_phoff + idx * e_phentsize
            if off + 32 > len(data):
                return False, f"{label}: truncated program header #{idx}"
            p_type = struct.unpack_from(f"{endian}I", data, off)[0]
            if p_type == PT_LOAD:
                p_align = struct.unpack_from(f"{endian}I", data, off + 28)[0]
                aligns.append(p_align)
    else:
        return False, f"{label}: unsupported ELF class ({ei_class})"

    if not aligns:
        return False, f"{label}: no PT_LOAD segments found"

    min_align = min(aligns)
    hex_aligns = ", ".join(hex(a) for a in aligns)
    if min_align < MIN_ALIGN_BYTES:
        return (
            False,
            f"FAIL {label}: PT_LOAD p_align=[{hex_aligns}] (< {hex(MIN_ALIGN_BYTES)} / 16 KB)",
        )
    return True, f"PASS {label}: PT_LOAD p_align=[{hex_aligns}] (>= 16 KB)"


def iter_targets(raw_paths: Iterable[str]) -> Iterable[Tuple[str, bytes]]:
    for raw in raw_paths:
        p = pathlib.Path(raw)
        if not p.exists():
            raise FileNotFoundError(f"Path not found: {raw}")
        if p.is_dir():
            for so in sorted(p.rglob("*.so")):
                yield str(so), so.read_bytes()
        elif p.suffix.lower() in {".apk", ".aab", ".zip"}:
            with zipfile.ZipFile(p, "r") as zf:
                for name in sorted(zf.namelist()):
                    if name.endswith(".so"):
                        yield f"{p.name}!/{name}", zf.read(name)
        else:
            yield str(p), p.read_bytes()


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print("Usage: verify_elf_16kb.py <so|apk|dir> [...]", file=sys.stderr)
        return 2

    checked = 0
    failures = 0
    for label, blob in iter_targets(argv[1:]):
        checked += 1
        ok, msg = check_elf_bytes(blob, label)
        print(msg)
        if not ok:
            failures += 1

    if checked == 0:
        print("FAIL: no .so libraries found in provided targets", file=sys.stderr)
        return 1

    print(f"Summary: {checked - failures}/{checked} ELF libraries meet 16 KB page alignment.")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))

#!/usr/bin/env python3
"""Master document compiler: merges all completed unit_XX.json IR files into one unified Word (.docx)."""

from __future__ import annotations

from . import paths as _paths

import argparse
import json
from pathlib import Path
from typing import List

from .docx_builder import build_docx_from_units


def merge_all_units(
    manifest_path: Path,
    units_dir: Path,
    out_docx: Path,
) -> None:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    unit_jsons: List[Path] = []
    missing: List[str] = []
    for u in manifest["units"]:
        jp = units_dir / f"unit_{u['id']}.json"
        if jp.exists():
            unit_jsons.append(jp)
        else:
            missing.append(u["id"])

    if missing:
        raise SystemExit(f"Cannot merge complete volume: missing unit JSONs {missing}")

    build_docx_from_units(
        unit_jsons,
        out_docx,
        doc_title=manifest["book_title"],
        doc_subtitle="Bản số hóa – chuẩn hóa toàn tập từ bản in Nhà xuất bản Chính trị Quốc gia – Sự thật (Hà Nội, 2002)",
        include_toc=True,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Merge all completed unit JSONs into one complete .docx.")
    parser.add_argument("--manifest", type=Path, default=_paths.manifest_path())
    parser.add_argument("--units-dir", type=Path, default=_paths.units_dir())
    parser.add_argument(
        "--out",
        type=Path,
        default=_paths.output_dir() / "Ban_Hoan_Chinh.docx",
    )
    args = parser.parse_args()
    merge_all_units(args.manifest, args.units_dir, args.out)


if __name__ == "__main__":
    main()

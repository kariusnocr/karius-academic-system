"""CLI `kas so-hoa textlayer` — số hóa PDF có lớp chữ → `.docx` (build / qa / merge / audit / units)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import List, Optional

from . import paths as _paths


def _load_manifest(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def cmd_units(args: argparse.Namespace) -> int:
    m = _load_manifest(args.manifest)
    print(f"{m.get('book_title', '')}  —  PDF: {_paths.resolve_source_pdf(m)}")
    for u in m["units"]:
        print(f"  {u['id']}  PDF {u.get('pdf_pages', '?')}  {u['title']}")
    return 0


def cmd_build(args: argparse.Namespace) -> int:
    from .docx_builder import build_docx_from_units

    m = _load_manifest(args.manifest)
    ids = [u["id"] for u in m["units"]] if args.unit == "all" else [args.unit]
    for uid in ids:
        meta = next((u for u in m["units"] if u["id"] == uid), None)
        if meta is None:
            raise SystemExit(f"Không có đơn vị {uid!r} trong manifest.")
        build_docx_from_units(
            [args.units_dir / f"unit_{uid}.json"], args.out_dir / meta["docx_name"],
            doc_title=meta["title"],
            doc_subtitle=f"Bản số hóa – chuẩn hóa từ bản in (Trang gốc: {meta['book_pages']})",
            include_toc=True,
        )
    return 0


def cmd_merge(args: argparse.Namespace) -> int:
    from .merge_units import merge_all_units

    merge_all_units(args.manifest, args.units_dir, args.out)
    return 0


def cmd_qa(args: argparse.Namespace) -> int:
    from . import qa_audit

    argv = ["--manifest", str(args.manifest), "--units-dir", str(args.units_dir), "--out-dir", str(args.out_dir)]
    if args.master:
        argv += ["--master", str(args.master)]
    else:
        argv += ["--unit", args.unit]
    old = sys.argv
    sys.argv = ["qa_audit"] + argv
    try:
        qa_audit.main()
    finally:
        sys.argv = old
    return 0


def cmd_audit(args: argparse.Namespace) -> int:
    from .audit import audit_docx_vs_pdf

    m = _load_manifest(args.manifest)
    pdf = args.pdf or _paths.resolve_source_pdf(m)
    rep = audit_docx_vs_pdf(pdf, args.docx, args.page_from, args.page_to)
    print(json.dumps(rep, ensure_ascii=False, indent=2))
    ok = not rep["orphan_footnotes"] and not rep["dangling_refs"] and not rep["empty_media"]
    return 0 if ok else 1


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="kas so-hoa textlayer", description=__doc__)
    p.add_argument("--profile", default=_paths.DEFAULT_PROFILE, help="Hồ sơ trong <work-dir>/profiles/<tên>/")
    p.add_argument("--manifest", type=Path, default=None)
    p.add_argument("--units-dir", type=Path, default=None)
    p.add_argument("--out-dir", type=Path, default=None)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("units", help="Liệt kê các đơn vị nội dung")
    b = sub.add_parser("build", help="JSON IR → .docx"); b.add_argument("--unit", required=True)
    mg = sub.add_parser("merge", help="Gộp toàn bộ đơn vị → 1 .docx"); mg.add_argument("--out", type=Path)
    q = sub.add_parser("qa", help="QA .docx so với PDF/IR"); q.add_argument("--unit"); q.add_argument("--master", type=Path)
    a = sub.add_parser("audit", help="Kiểm định độc lập PDF ↔ .docx")
    a.add_argument("docx", type=Path); a.add_argument("--pdf", type=Path)
    a.add_argument("--page-from", type=int, default=1); a.add_argument("--page-to", type=int)
    return p


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    prof = args.profile
    args.manifest = args.manifest or _paths.manifest_path(prof)
    args.units_dir = args.units_dir or _paths.units_dir()
    args.out_dir = args.out_dir or _paths.output_dir()
    if args.cmd == "merge" and args.out is None:
        args.out = args.out_dir / "Ban_Hoan_Chinh.docx"
    if args.cmd == "qa" and not (args.unit or args.master):
        raise SystemExit("Cần --unit <ID> hoặc --master <docx>.")
    return {"units": cmd_units, "build": cmd_build, "merge": cmd_merge,
            "qa": cmd_qa, "audit": cmd_audit}[args.cmd](args)


if __name__ == "__main__":
    raise SystemExit(main())

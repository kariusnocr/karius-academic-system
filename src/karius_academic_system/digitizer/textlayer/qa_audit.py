#!/usr/bin/env python3
"""Strict zero-loss QA auditor and LibreOffice visual renderer for generated .docx units."""

from __future__ import annotations

from . import paths as _paths

import argparse
import json
import re
import subprocess
import zipfile
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List

from lxml import etree

W_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def audit_docx(
    docx_path: Path,
    unit_json_path: Path,
    *,
    render_preview_dir: Path | None = None,
    preview_pages: List[int] | None = None,
) -> Dict[str, Any]:
    unit_data = json.loads(unit_json_path.read_text(encoding="utf-8"))
    ir_stats = unit_data["stats"]

    fonts_used: Counter[str] = Counter()
    colors_used: Counter[str] = Counter()
    pua_chars = 0
    fffd_chars = 0
    doc_text_parts: List[str] = []
    fn_text_parts: List[str] = []
    has_toc_field = False
    has_update_fields = False
    heading_counts: Counter[str] = Counter()
    media_files: List[str] = []
    drawing_blip_count = 0
    native_fn_count = 0

    with zipfile.ZipFile(docx_path, "r") as zf:
        names = zf.namelist()
        media_files = [n for n in names if n.startswith("word/media/")]

        # 1. Check settings.xml for updateFields
        if "word/settings.xml" in names:
            s_root = etree.fromstring(zf.read("word/settings.xml"))
            uf = s_root.find(f".//{W_NS}updateFields")
            has_update_fields = uf is not None and uf.get(f"{W_NS}val") in ("true", "1")

        # 2. Audit word/document.xml
        d_root = etree.fromstring(zf.read("word/document.xml"))
        drawing_blip_count = len(d_root.findall(".//{http://schemas.openxmlformats.org/drawingml/2006/main}blip"))
        for instr in d_root.findall(f".//{W_NS}instrText"):
            if instr.text and "TOC " in instr.text:
                has_toc_field = True

        for p in d_root.findall(f".//{W_NS}p"):
            pStyle = p.find(f"{W_NS}pPr/{W_NS}pStyle")
            if pStyle is not None:
                sv = pStyle.get(f"{W_NS}val", "")
                if sv.startswith("Heading"):
                    heading_counts[sv] += 1

        for r in d_root.findall(f".//{W_NS}r"):
            rFonts = r.find(f"{W_NS}rPr/{W_NS}rFonts")
            if rFonts is not None:
                fname = rFonts.get(f"{W_NS}ascii") or rFonts.get(f"{W_NS}hAnsi") or ""
                if fname:
                    fonts_used[fname] += 1
            col = r.find(f"{W_NS}rPr/{W_NS}color")
            if col is not None:
                cv = col.get(f"{W_NS}val") or ""
                if cv:
                    colors_used[cv.upper()] += 1
            for t in r.findall(f"{W_NS}t"):
                if t.text:
                    doc_text_parts.append(t.text)
                    pua_chars += sum(1 for c in t.text if 0xE000 <= ord(c) <= 0xF8FF)
                    fffd_chars += t.text.count("\ufffd")

        # 3. Audit word/footnotes.xml
        if "word/footnotes.xml" in names:
            f_root = etree.fromstring(zf.read("word/footnotes.xml"))
            for fn in f_root.findall(f"{W_NS}footnote"):
                if fn.get(f"{W_NS}type") in ("separator", "continuationSeparator"):
                    continue
                native_fn_count += 1
                for r in fn.findall(f".//{W_NS}r"):
                    rFonts = r.find(f"{W_NS}rPr/{W_NS}rFonts")
                    if rFonts is not None:
                        fname = rFonts.get(f"{W_NS}ascii") or rFonts.get(f"{W_NS}hAnsi") or ""
                        if fname:
                            fonts_used[fname] += 1
                    col = r.find(f"{W_NS}rPr/{W_NS}color")
                    if col is not None:
                        cv = col.get(f"{W_NS}val") or ""
                        if cv:
                            colors_used[cv.upper()] += 1
                    for t in r.findall(f"{W_NS}t"):
                        if t.text:
                            fn_text_parts.append(t.text)
                            pua_chars += sum(1 for c in t.text if 0xE000 <= ord(c) <= 0xF8FF)
                            fffd_chars += t.text.count("\ufffd")

    doc_nonws = len(re.sub(r"\s+", "", "".join(doc_text_parts)))
    fn_nonws = len(re.sub(r"\s+", "", "".join(fn_text_parts)))
    docx_total_nonws = doc_nonws + fn_nonws

    non_tnr_fonts = {k: v for k, v in fonts_used.items() if k != "Times New Roman"}
    non_black_colors = {k: v for k, v in colors_used.items() if k != "000000"}

    # Render via LibreOffice to PDF + sample PNGs if requested
    rendered_pdf_pages = 0
    rendered_pngs: List[str] = []
    if render_preview_dir is not None:
        render_preview_dir.mkdir(parents=True, exist_ok=True)
        subprocess.run(
            [
                "soffice",
                "--headless",
                "--convert-to",
                "pdf",
                "--outdir",
                str(render_preview_dir),
                str(docx_path),
            ],
            check=True,
            capture_output=True,
            text=True,
            timeout=120,
        )
        pdf_out = render_preview_dir / f"{docx_path.stem}.pdf"
        if pdf_out.exists():
            import pymupdf

            with pymupdf.open(str(pdf_out)) as pdoc:
                rendered_pdf_pages = len(pdoc)
                targets = preview_pages or sorted(
                    {1, 2, 3, 5, 8, min(12, rendered_pdf_pages), min(16, rendered_pdf_pages), rendered_pdf_pages}
                )
                for pno in targets:
                    if 1 <= pno <= rendered_pdf_pages:
                        png_path = render_preview_dir / f"preview_p{pno:03d}.png"
                        pdoc[pno - 1].get_pixmap(dpi=130).save(str(png_path))
                        rendered_pngs.append(str(png_path))

    passed = (
        ir_stats["coverage_pct"] >= 99.95
        and docx_total_nonws >= ir_stats["expected_content_nonws_chars"]
        and pua_chars == 0
        and fffd_chars == 0
        and len(non_tnr_fonts) == 0
        and len(non_black_colors) == 0
        and has_toc_field
        and has_update_fields
        and drawing_blip_count == ir_stats["image_count"]
    )

    report = {
        "unit_id": unit_data["unit"]["id"],
        "docx_file": str(docx_path),
        "docx_size_kb": round(docx_path.stat().st_size / 1024.0, 1),
        "passed": passed,
        "ir_coverage_pct": ir_stats["coverage_pct"],
        "ir_expected_nonws_chars": ir_stats["expected_content_nonws_chars"],
        "ir_extracted_nonws_chars": ir_stats["extracted_content_nonws_chars"],
        "docx_body_nonws_chars": doc_nonws,
        "docx_footnotes_nonws_chars": fn_nonws,
        "docx_total_nonws_chars": docx_total_nonws,
        "fonts_used": dict(fonts_used),
        "non_tnr_fonts": non_tnr_fonts,
        "colors_used": dict(colors_used),
        "non_black_colors": non_black_colors,
        "pua_chars": pua_chars,
        "fffd_chars": fffd_chars,
        "has_toc_field": has_toc_field,
        "has_update_fields": has_update_fields,
        "heading_counts": dict(heading_counts),
        "native_footnotes_in_xml": native_fn_count,
        "media_files_count": len(media_files),
        "drawing_blips_count": drawing_blip_count,
        "expected_images_count": ir_stats["image_count"],
        "rendered_pdf_pages": rendered_pdf_pages,
        "rendered_pngs": rendered_pngs,
    }

    report_path = docx_path.with_suffix(".qa.json")
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    status = "PASS" if passed else "FAIL"
    print(f"[QA {status}] {docx_path.name} ({report['docx_size_kb']} KB, {rendered_pdf_pages} A4 pages)")
    print(
        f"  Chars: PDF_expected={ir_stats['expected_content_nonws_chars']:,} | "
        f"IR_cov={ir_stats['coverage_pct']:.3f}% | DOCX_total={docx_total_nonws:,} "
        f"(body={doc_nonws:,}, footnotes={fn_nonws:,})"
    )
    print(
        f"  Style: non_TNR={non_tnr_fonts} | non_black={non_black_colors} | "
        f"PUA={pua_chars} | FFFD={fffd_chars}"
    )
    print(
        f"  Structure: TOC={has_toc_field}/{has_update_fields} | "
        f"Headings={dict(heading_counts)} | Footnotes={native_fn_count} | "
        f"Media={drawing_blip_count}/{ir_stats['image_count']} (unique_files={len(media_files)})"
    )
    return report


def audit_master_docx(
    docx_path: Path,
    unit_json_paths: List[Path],
    *,
    render_preview_dir: Path | None = None,
    preview_pages: List[int] | None = None,
) -> Dict[str, Any]:
    """Run strict zero-loss QA audit on the merged complete-volume .docx against all 12 unit JSON IRs."""
    units_data = [json.loads(p.read_text(encoding="utf-8")) for p in unit_json_paths]
    total_expected = sum(u["stats"]["expected_content_nonws_chars"] for u in units_data)
    total_extracted = sum(u["stats"]["extracted_content_nonws_chars"] for u in units_data)
    total_expected_images = sum(u["stats"]["image_count"] for u in units_data)
    total_ir_footnotes = sum(u["stats"]["footnote_count"] for u in units_data)
    total_ir_tables = sum(u["stats"].get("table_count", 0) for u in units_data)
    total_warnings = sum(len(u["stats"].get("warnings", [])) for u in units_data)
    min_unit_cov = min(u["stats"]["coverage_pct"] for u in units_data)

    fonts_used: Counter[str] = Counter()
    colors_used: Counter[str] = Counter()
    pua_chars = 0
    fffd_chars = 0
    doc_text_parts: List[str] = []
    fn_text_parts: List[str] = []
    has_toc_field = False
    has_update_fields = False
    heading_counts: Counter[str] = Counter()
    media_files: List[str] = []
    drawing_blip_count = 0
    native_fn_count = 0
    table_xml_count = 0

    with zipfile.ZipFile(docx_path, "r") as zf:
        names = zf.namelist()
        media_files = [n for n in names if n.startswith("word/media/")]

        if "word/settings.xml" in names:
            s_root = etree.fromstring(zf.read("word/settings.xml"))
            uf = s_root.find(f".//{W_NS}updateFields")
            has_update_fields = uf is not None and uf.get(f"{W_NS}val") in ("true", "1")

        d_root = etree.fromstring(zf.read("word/document.xml"))
        drawing_blip_count = len(d_root.findall(".//{http://schemas.openxmlformats.org/drawingml/2006/main}blip"))
        table_xml_count = len(d_root.findall(f".//{W_NS}tbl"))
        for instr in d_root.findall(f".//{W_NS}instrText"):
            if instr.text and "TOC " in instr.text:
                has_toc_field = True

        for p in d_root.findall(f".//{W_NS}p"):
            pStyle = p.find(f"{W_NS}pPr/{W_NS}pStyle")
            if pStyle is not None:
                sv = pStyle.get(f"{W_NS}val", "")
                if sv.startswith("Heading"):
                    heading_counts[sv] += 1

        for r in d_root.findall(f".//{W_NS}r"):
            rFonts = r.find(f"{W_NS}rPr/{W_NS}rFonts")
            if rFonts is not None:
                fname = rFonts.get(f"{W_NS}ascii") or rFonts.get(f"{W_NS}hAnsi") or ""
                if fname:
                    fonts_used[fname] += 1
            col = r.find(f"{W_NS}rPr/{W_NS}color")
            if col is not None:
                cv = col.get(f"{W_NS}val") or ""
                if cv:
                    colors_used[cv.upper()] += 1
            for t in r.findall(f"{W_NS}t"):
                if t.text:
                    doc_text_parts.append(t.text)
                    pua_chars += sum(1 for c in t.text if 0xE000 <= ord(c) <= 0xF8FF)
                    fffd_chars += t.text.count("\ufffd")

        if "word/footnotes.xml" in names:
            f_root = etree.fromstring(zf.read("word/footnotes.xml"))
            for fn in f_root.findall(f"{W_NS}footnote"):
                if fn.get(f"{W_NS}type") in ("separator", "continuationSeparator"):
                    continue
                native_fn_count += 1
                for r in fn.findall(f".//{W_NS}r"):
                    rFonts = r.find(f"{W_NS}rPr/{W_NS}rFonts")
                    if rFonts is not None:
                        fname = rFonts.get(f"{W_NS}ascii") or rFonts.get(f"{W_NS}hAnsi") or ""
                        if fname:
                            fonts_used[fname] += 1
                    col = r.find(f"{W_NS}rPr/{W_NS}color")
                    if col is not None:
                        cv = col.get(f"{W_NS}val") or ""
                        if cv:
                            colors_used[cv.upper()] += 1
                    for t in r.findall(f"{W_NS}t"):
                        if t.text:
                            fn_text_parts.append(t.text)
                            pua_chars += sum(1 for c in t.text if 0xE000 <= ord(c) <= 0xF8FF)
                            fffd_chars += t.text.count("\ufffd")

    doc_nonws = len(re.sub(r"\s+", "", "".join(doc_text_parts)))
    fn_nonws = len(re.sub(r"\s+", "", "".join(fn_text_parts)))
    docx_total_nonws = doc_nonws + fn_nonws

    non_tnr_fonts = {k: v for k, v in fonts_used.items() if k != "Times New Roman"}
    non_black_colors = {k: v for k, v in colors_used.items() if k != "000000"}

    rendered_pdf_pages = 0
    rendered_pngs: List[str] = []
    if render_preview_dir is not None:
        render_preview_dir.mkdir(parents=True, exist_ok=True)
        subprocess.run(
            [
                "soffice",
                "--headless",
                "--convert-to",
                "pdf",
                "--outdir",
                str(render_preview_dir),
                str(docx_path),
            ],
            check=True,
            capture_output=True,
            text=True,
            timeout=360,
        )
        pdf_out = render_preview_dir / f"{docx_path.stem}.pdf"
        if pdf_out.exists():
            import pymupdf

            with pymupdf.open(str(pdf_out)) as pdoc:
                rendered_pdf_pages = len(pdoc)
                targets = preview_pages or sorted(
                    {1, 2, 3, 6, 7, rendered_pdf_pages - 1, rendered_pdf_pages}
                )
                for pno in targets:
                    if 1 <= pno <= rendered_pdf_pages:
                        png_path = render_preview_dir / f"master_p{pno:04d}.png"
                        pdoc[pno - 1].get_pixmap(dpi=130).save(str(png_path))
                        rendered_pngs.append(str(png_path))

    passed = (
        min_unit_cov >= 99.95
        and total_warnings == 0
        and docx_total_nonws >= total_expected
        and pua_chars == 0
        and fffd_chars == 0
        and len(non_tnr_fonts) == 0
        and len(non_black_colors) == 0
        and has_toc_field
        and has_update_fields
        and drawing_blip_count == total_expected_images
    )

    report = {
        "unit_id": "MASTER_ALL_12",
        "units_merged": [u["unit"]["id"] for u in units_data],
        "docx_file": str(docx_path),
        "docx_size_kb": round(docx_path.stat().st_size / 1024.0, 1),
        "passed": passed,
        "min_unit_ir_coverage_pct": min_unit_cov,
        "total_warnings": total_warnings,
        "ir_expected_nonws_chars": total_expected,
        "ir_extracted_nonws_chars": total_extracted,
        "docx_body_nonws_chars": doc_nonws,
        "docx_footnotes_nonws_chars": fn_nonws,
        "docx_total_nonws_chars": docx_total_nonws,
        "fonts_used": dict(fonts_used),
        "non_tnr_fonts": non_tnr_fonts,
        "colors_used": dict(colors_used),
        "non_black_colors": non_black_colors,
        "pua_chars": pua_chars,
        "fffd_chars": fffd_chars,
        "has_toc_field": has_toc_field,
        "has_update_fields": has_update_fields,
        "heading_counts": dict(heading_counts),
        "total_headings": sum(heading_counts.values()),
        "native_footnotes_in_xml": native_fn_count,
        "total_ir_footnotes_incl_subnotes": total_ir_footnotes,
        "total_ir_tables": total_ir_tables,
        "total_xml_tables": table_xml_count,
        "media_files_count": len(media_files),
        "drawing_blips_count": drawing_blip_count,
        "expected_images_count": total_expected_images,
        "rendered_pdf_pages": rendered_pdf_pages,
        "rendered_pngs": rendered_pngs,
    }

    report_path = docx_path.with_suffix(".qa.json")
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    status = "PASS" if passed else "FAIL"
    print(f"[MASTER QA {status}] {docx_path.name} ({report['docx_size_kb']} KB, {rendered_pdf_pages} A4 pages)")
    print(
        f"  Chars: PDF_expected={total_expected:,} | Min_unit_cov={min_unit_cov:.3f}% | "
        f"DOCX_total={docx_total_nonws:,} (body={doc_nonws:,}, footnotes={fn_nonws:,})"
    )
    print(
        f"  Style: non_TNR={non_tnr_fonts} | non_black={non_black_colors} | "
        f"PUA={pua_chars} | FFFD={fffd_chars}"
    )
    print(
        f"  Structure: TOC={has_toc_field}/{has_update_fields} | "
        f"Headings={dict(heading_counts)} (total={sum(heading_counts.values())}) | "
        f"NativeFootnotes={native_fn_count} (IR incl. subnotes={total_ir_footnotes}) | "
        f"Tables(IR/XML)={total_ir_tables}/{table_xml_count} | "
        f"Media={drawing_blip_count}/{total_expected_images} (unique_files={len(media_files)})"
    )
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="Run strict QA audit and visual render on generated .docx.")
    parser.add_argument("--manifest", type=Path, default=_paths.manifest_path())
    parser.add_argument("--unit", type=str, default=None)
    parser.add_argument("--master", type=Path, default=None, help="Path to merged master .docx to audit against all 12 units")
    parser.add_argument("--units-dir", type=Path, default=_paths.units_dir())
    parser.add_argument("--out-dir", type=Path, default=_paths.output_dir())
    parser.add_argument("--preview-dir", type=Path, default=None)
    args = parser.parse_args()

    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    if args.master is not None:
        unit_jsons = [args.units_dir / f"unit_{u['id']}.json" for u in manifest["units"]]
        pdir = args.preview_dir or _paths.preview_dir("master")
        audit_master_docx(args.master, unit_jsons, render_preview_dir=pdir)
        return

    if not args.unit:
        raise SystemExit("Provide either --unit <ID> or --master <path>.")

    unit_meta = next((u for u in manifest["units"] if u["id"] == args.unit), None)
    if not unit_meta:
        raise SystemExit(f"Unit {args.unit!r} not found.")

    docx_path = args.out_dir / unit_meta["docx_name"]
    json_path = args.units_dir / f"unit_{args.unit}.json"
    pdir = args.preview_dir or (_paths.preview_dir("") / f"unit_{args.unit}")
    audit_docx(docx_path, json_path, render_preview_dir=pdir)


if __name__ == "__main__":
    main()

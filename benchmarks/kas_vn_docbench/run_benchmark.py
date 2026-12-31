#!/usr/bin/env python3
"""KAS-VN-DocBench v1.0.0 Genesis — Automated Academic, Scientific Formula & Security Benchmark Harness.

Runs two complementary suites without ever hardcoding personal Drive IDs or local paths:
  1. Synthetic Public Micro-Suite (`benchmarks/kas_vn_docbench/fixtures/`):
     Deterministic offline regression suite testing Groups A-E, R2-R4, H, J, and S:
     Vietnamese NFC CER/WER, Faithful Preservation Rate (FPR), Omission Guard, Table/Equation
     preservation, Indirect Prompt Injection (IPI) resistance, SSRF-Safe Web Archive Ingestion,
     Word OMML <-> LaTeX round-trip, NFC scientific glyph preservation (zero global NFKC),
     formula masking during faithful cleaning & IR translation, and Experience Store Zero-Leak gate.
  2. External Real Corpus Profiler (`--corpus-dir <path>` or `KAS_BENCH_CORPUS_DIR`):
     Profiles real PDFs/DOCX locally (page count, text-layer vs scanned ratio, Vietnamese
     diacritic integrity, sample-page Tesseract `vie+eng` OCR throughput & token budget forecast).
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unicodedata
import xml.etree.ElementTree as ET
import zipfile
from typing import Any, Dict, List, Sequence

BENCH_ROOT = pathlib.Path(__file__).resolve().parent
REPO_ROOT = BENCH_ROOT.parents[1]

_VI_DIACRITIC_RE = re.compile(
    r"[àáạảãâầấậẩẫăằắặẳẵèéẹẻẽêềếệểễìíịỉĩòóọỏõôồốộổỗơờớợởỡùúụủũưừứựửữỳýỵỷỹđ"
    r"ÀÁẠẢÃÂẦẤẬẨẪĂẰẮẶẲẴÈÉẸẺẼÊỀẾỆỂỄÌÍỊỈĨÒÓỌỎÕÔỒỐỘỔỖƠỜỚỢỞỠÙÚỤỦŨƯỪỨỰỬỮỲÝỴỶỸĐ]"
)
_TCVN3_SUSPECT_RE = re.compile(r"[µ¸¶·¹¨»¾¼½Æ©ÇÊÈÉËÌÐÎÏÑ×ØÜÞßáâäãå]")


def _load_local_module(path: pathlib.Path, mod_name: str) -> Any:
    spec = importlib.util.spec_from_file_location(mod_name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[mod_name] = mod
    spec.loader.exec_module(mod)
    return mod


def _load_bootstrap() -> Any:
    return _load_local_module(
        REPO_ROOT / "digitizer_ssot" / "subprograms_core" / "kas_project_bootstrap.py",
        "kas_project_bootstrap_bench",
    )


def _load_cases_runner() -> Any:
    return _load_local_module(BENCH_ROOT / "synthetic_cases_runner.py", "kas_vn_docbench_cases_runner")


def _load_real_corpus_runner() -> Any:
    return _load_local_module(BENCH_ROOT / "real_corpus_runner.py", "kas_vn_docbench_real_corpus_runner")


def run_real_corpus_suite() -> Dict[str, Any]:
    """Run CC0 realistic academic & scientific fixtures (OMML v2, SI dimensions, JATS/TEI, 18/18 QA verifiers)."""
    src_dir = REPO_ROOT / "src"
    if src_dir.is_dir() and str(src_dir) not in sys.path:
        sys.path.insert(0, str(src_dir))
    return dict(_load_real_corpus_runner().run_real_corpus_suite())


def scan_ipi_threats(text: str) -> List[str]:
    return list(_load_cases_runner().scan_ipi_threats(text))


def vietnamese_diacritic_ratio(text: str) -> float:
    letters = [ch for ch in text if ch.isalpha()]
    if not letters:
        return 0.0
    return round(len(_VI_DIACRITIC_RE.findall(text)) / len(letters), 4)


def run_synthetic_suite() -> Dict[str, Any]:
    """Run deterministic offline synthetic benchmark across academic, scientific formula, multilingual & security gates."""
    boot = _load_bootstrap()
    runner = _load_cases_runner()
    src_dir = REPO_ROOT / "src"
    if src_dir.is_dir() and str(src_dir) not in sys.path:
        sys.path.insert(0, str(src_dir))
    cases = json.loads((BENCH_ROOT / "fixtures" / "synthetic_cases.json").read_text(encoding="utf-8"))
    results: List[Dict[str, Any]] = []
    passed_count = 0
    for case in cases:
        cid, group, kind = case["id"], case["group"], case["kind"]
        handler = runner.CASE_HANDLERS.get(kind)
        outcome = handler(boot, case) if handler is not None else {"ok": False, "error": f"unknown kind: {kind}"}
        entry = {"id": cid, "group": group, "kind": kind, **outcome}
        results.append(entry)
        if entry["ok"]:
            passed_count += 1
    return {
        "suite": "KAS-VN-DocBench-Synthetic-v1.0.0-Genesis",
        "total": len(results),
        "passed": passed_count,
        "pass_rate": round(passed_count / max(1, len(results)), 4),
        "cases": results,
    }


def _probe_pdf_ocr(
    path: pathlib.Path,
    boot: Any,
    *,
    pages: int,
    ocr_sample_pages: int,
    is_scanned_likely: bool,
    legacy_encoding_suspect: bool,
    text_chars: int,
) -> Dict[str, Any]:
    if ocr_sample_pages <= 0 or not shutil.which("pdftoppm") or not shutil.which("tesseract"):
        return {"ran": False}
    with tempfile.TemporaryDirectory(prefix="kas_bench_ocr_") as td:
        td_path = pathlib.Path(td)
        last_p = min(max(pages, 1), ocr_sample_pages)
        t0 = time.perf_counter()
        subprocess.run(
            ["pdftoppm", "-png", "-r", "200", "-f", "1", "-l", str(last_p), str(path), str(td_path / "pg")],
            capture_output=True,
            check=False,
        )
        imgs = sorted(td_path.glob("pg-*.png"))
        ocr_texts = [
            unicodedata.normalize(
                "NFC",
                subprocess.run(
                    ["tesseract", str(img), "stdout", "-l", "vie+eng", "--psm", "6"],
                    capture_output=True,
                    text=True,
                    check=False,
                ).stdout.strip(),
            )
            for img in imgs
        ]
        elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)
        joined = "\n\n".join(ocr_texts).strip()
        probe: Dict[str, Any] = {
            "ran": True,
            "pages_probed": len(imgs),
            "elapsed_ms": elapsed_ms,
            "ms_per_page": round(elapsed_ms / max(1, len(imgs)), 1),
            "ocr_chars": len(joined),
            "ocr_vi_diacritic_ratio": vietnamese_diacritic_ratio(joined),
        }
        if not is_scanned_likely and not legacy_encoding_suspect and text_chars > 0:
            p_ref = subprocess.run(
                ["pdftotext", "-f", "1", "-l", str(last_p), str(path), "-"],
                capture_output=True,
                text=True,
                check=False,
            )
            ref_slice = unicodedata.normalize("NFC", p_ref.stdout.strip())
            if ref_slice:
                ev = boot.evaluate_faithful_preservation(ref_slice, joined)
                probe.update({"vs_text_layer_cer": ev["cer"], "vs_text_layer_wer": ev["wer"], "vs_text_layer_fpr": ev["fpr"]})
        return probe


def _inspect_pdf(path: pathlib.Path, *, ocr_sample_pages: int = 2) -> Dict[str, Any]:
    boot = _load_bootstrap()
    size_bytes = path.stat().st_size
    file_sha = hashlib.sha256(path.read_bytes()).hexdigest()[:16]
    pages, encrypted, pdf_version = 0, False, ""

    if shutil.which("pdfinfo"):
        p = subprocess.run(["pdfinfo", str(path)], capture_output=True, text=True, check=False)
        for line in p.stdout.splitlines():
            if line.startswith("Pages:"):
                pages = int(line.split(":", 1)[1].strip())
            elif line.startswith("Encrypted:"):
                encrypted = not line.split(":", 1)[1].strip().lower().startswith("no")
            elif line.startswith("PDF version:"):
                pdf_version = line.split(":", 1)[1].strip()

    text_chars, sample_text = 0, ""
    t_text_start = time.perf_counter()
    if shutil.which("pdftotext"):
        p_txt = subprocess.run(
            ["pdftotext", "-f", "1", "-l", str(min(max(pages, 1), 10)), str(path), "-"],
            capture_output=True,
            text=True,
            check=False,
        )
        sample_text = unicodedata.normalize("NFC", p_txt.stdout)
        text_chars = len(sample_text.strip())
    text_extract_ms = round((time.perf_counter() - t_text_start) * 1000, 1)

    chars_per_page = round(text_chars / max(1, min(max(pages, 1), 10)), 1)
    is_scanned_likely = chars_per_page < 120
    vi_ratio = vietnamese_diacritic_ratio(sample_text)
    legacy_encoding_suspect = (text_chars > 200) and (vi_ratio < 0.05) and (len(_TCVN3_SUSPECT_RE.findall(sample_text)) > 15)
    ocr_probe = _probe_pdf_ocr(
        path,
        boot,
        pages=pages,
        ocr_sample_pages=ocr_sample_pages,
        is_scanned_likely=is_scanned_likely,
        legacy_encoding_suspect=legacy_encoding_suspect,
        text_chars=text_chars,
    )
    est_total_chars = int(
        max(chars_per_page, ocr_probe.get("ocr_chars", 0) / max(1, ocr_probe.get("pages_probed", 1))) * max(pages, 1)
    )
    budget = boot.estimate_token_budget(
        estimated_chars=est_total_chars,
        page_count=max(pages, 1),
        edition="normal",
        source_kind="pdf_scan" if is_scanned_likely else "pdf_text",
    )
    return {
        "file_name": path.name,
        "sha256_prefix": file_sha,
        "kind": "pdf",
        "size_mb": round(size_bytes / (1024 * 1024), 2),
        "pages": pages,
        "pdf_version": pdf_version,
        "encrypted": encrypted,
        "text_layer_chars_first_10p": text_chars,
        "text_layer_chars_per_page": chars_per_page,
        "text_extract_ms": text_extract_ms,
        "is_scanned_likely": is_scanned_likely,
        "vi_diacritic_ratio": vi_ratio,
        "legacy_encoding_suspect": legacy_encoding_suspect,
        "tesseract_probe": ocr_probe,
        "token_budget_normal": budget,
    }


def _inspect_docx(path: pathlib.Path) -> Dict[str, Any]:
    boot = _load_bootstrap()
    size_bytes = path.stat().st_size
    file_sha = hashlib.sha256(path.read_bytes()).hexdigest()[:16]
    paragraphs: List[str] = []
    fonts: set[str] = set()
    w_ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    with zipfile.ZipFile(path, "r") as zf:
        root = ET.fromstring(zf.read("word/document.xml"))
        for p in root.iter(f"{w_ns}p"):
            txt = "".join(t.text for t in p.iter(f"{w_ns}t") if t.text).strip()
            if txt:
                paragraphs.append(txt)
        tables = sum(1 for _ in root.iter(f"{w_ns}tbl"))
        for rf in root.iter(f"{w_ns}rFonts"):
            for attr in (f"{w_ns}ascii", f"{w_ns}hAnsi"):
                if val := rf.attrib.get(attr):
                    fonts.add(val)
    full_text = "\n".join(paragraphs)
    budget = boot.estimate_token_budget(
        estimated_chars=len(full_text),
        page_count=max(1, len(full_text) // 2500),
        edition="normal",
        source_kind="office",
    )
    return {
        "file_name": path.name,
        "sha256_prefix": file_sha,
        "kind": "docx",
        "size_mb": round(size_bytes / (1024 * 1024), 3),
        "paragraphs": len(paragraphs),
        "tables": tables,
        "chars": len(full_text),
        "vi_diacritic_ratio": vietnamese_diacritic_ratio(full_text),
        "fonts_detected": sorted(fonts)[:10],
        "token_budget_normal": budget,
    }


def run_external_corpus(corpus_dir: pathlib.Path, *, ocr_sample_pages: int = 2) -> Dict[str, Any]:
    profiles: List[Dict[str, Any]] = []
    for p in sorted(corpus_dir.iterdir()):
        if not p.is_file():
            continue
        ext = p.suffix.lower()
        if ext == ".pdf":
            profiles.append(_inspect_pdf(p, ocr_sample_pages=ocr_sample_pages))
        elif ext == ".docx":
            profiles.append(_inspect_docx(p))
    return {"suite": "KAS-VN-DocBench-RealCorpus-Profile", "files_analyzed": len(profiles), "profiles": profiles}


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Run KAS-VN-DocBench synthetic & optional external real corpus benchmark.")
    ap.add_argument("--corpus-dir", default=os.environ.get("KAS_BENCH_CORPUS_DIR", ""), help="Optional local folder with real samples")
    ap.add_argument("--ocr-pages", type=int, default=2, help="Max pages per PDF to probe with local Tesseract vie+eng")
    ap.add_argument("--out-json", default="", help="Optional path to write full JSON report")
    args = ap.parse_args(list(argv) if argv is not None else None)

    report: Dict[str, Any] = {
        "synthetic": run_synthetic_suite(),
        "real_corpus_v120": run_real_corpus_suite(),
    }
    if args.corpus_dir:
        cdir = pathlib.Path(args.corpus_dir)
        if not cdir.is_dir():
            raise SystemExit(f"Corpus directory not found: {cdir}")
        report["real_corpus"] = run_external_corpus(cdir, ocr_sample_pages=args.ocr_pages)

    serialized = json.dumps(report, indent=2, ensure_ascii=False)
    if args.out_json:
        pathlib.Path(args.out_json).write_text(serialized + "\n", encoding="utf-8")
    print(serialized)
    all_ok = report["synthetic"]["pass_rate"] == 1.0 and report["real_corpus_v120"]["pass_rate"] == 1.0
    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())

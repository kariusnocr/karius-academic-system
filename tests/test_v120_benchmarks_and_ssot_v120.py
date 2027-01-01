"""WP-2.6 Verification Suite: KAS-VN-DocBench real_corpus, 100k int8 RAG scale, and Digitizer SSOT v1.2.0 (IR 1.1.0)."""

from __future__ import annotations

import importlib.util
import json
import pathlib
import subprocess
import sys
import zipfile
from typing import Any

import pytest

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]


def _load_module(rel_path: str, mod_name: str) -> Any:
    path = REPO_ROOT / rel_path
    spec = importlib.util.spec_from_file_location(mod_name, str(path))
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[mod_name] = mod
    spec.loader.exec_module(mod)
    return mod


# ---------------------------------------------------------------------------
# 1. KAS-VN-DocBench v1.2.0 Real Corpus Suite
# ---------------------------------------------------------------------------


def test_kas_vn_docbench_real_corpus_and_synthetic_100pct_pass() -> None:
    rc_dir = REPO_ROOT / "benchmarks" / "kas_vn_docbench" / "real_corpus"
    for fname in (
        "vn_stem_thesis_excerpt.md",
        "jats_article_sample.xml",
        "tei_manuscript_sample.xml",
        "experimental_metrics.csv",
        "real_corpus_manifest.json",
    ):
        assert (rc_dir / fname).is_file(), f"Missing real_corpus fixture: {fname}"

    bench = _load_module("benchmarks/kas_vn_docbench/run_benchmark.py", "kas_docbench_v120_test")

    syn = bench.run_synthetic_suite()
    assert syn["pass_rate"] == 1.0, [c for c in syn["cases"] if not c["ok"]]
    assert syn["passed"] == syn["total"] >= 24

    rc = bench.run_real_corpus_suite()
    assert rc["suite"] == "KAS-VN-DocBench-RealCorpus-v1.2.0"
    assert rc["license"] == "CC0-1.0"
    assert rc["pass_rate"] == 1.0, [c for c in rc["cases"] if not c["ok"]]
    assert rc["passed"] == rc["total"] == 4

    by_id = {c["id"]: c for c in rc["cases"]}
    assert by_id["RC-01-omml-v2-eqarr-cases-dirac-tensor"]["ok"] is True
    assert all(by_id["RC-01-omml-v2-eqarr-cases-dirac-tensor"]["checks"].values())

    si_case = by_id["RC-02-si-dimensions-zero-fp-and-defects"]
    assert si_case["ok"] is True
    assert si_case["clean_false_positives"] == 0
    assert {"nonstandard_si_unit", "ambiguous_si_prefix", "missing_unit_space", "dimensional_mismatch"} <= set(
        si_case["caught_codes"]
    )

    assert by_id["RC-03-jats-tei-csv-structured-ingest"]["ok"] is True

    out_case = by_id["RC-04-canonical-outputs-18-of-18-qa"]
    assert out_case["ok"] is True
    assert out_case["formats_passed"] == out_case["formats_total"] == 18
    assert out_case["failed_formats"] == []


# ---------------------------------------------------------------------------
# 2. RAG Scale Benchmark: int8 Quantization Accuracy, RAM & 100k Latency
# ---------------------------------------------------------------------------


def test_rag_scale_bench_int8_recall_ram_and_latency() -> None:
    bench = _load_module("benchmarks/rag_scale_bench.py", "kas_rag_bench_v120_test")

    # Test medium scale (2000 chunks) for recall >= 0.90 and ~4x RAM reduction
    res_2k = bench.benchmark_scale(2000, dim=256, num_queries=8, top_k=10, seed=101, quant="int8")
    i8_2k = res_2k["numpy_int8_quantized"]
    assert i8_2k["status"] == "ok"
    assert i8_2k["recall_at_k"] >= 0.90
    assert i8_2k["top1_match_rate"] >= 0.90
    assert i8_2k["ram_reduction_ratio"] >= 3.5
    assert i8_2k["int8_mb"] < i8_2k["float32_mb"] / 3.5

    # Test pure-Python int8 helper on small hand-crafted vectors
    vecs = [[1.0, 0.0, 0.0, 0.0], [0.0, 1.0, 0.0, 0.0], [0.8, 0.6, 0.0, 0.0]]
    qmat, scales = bench.quantize_matrix_int8(vecs)
    hits = bench.search_int8_top_k(qmat, scales, [1.0, 0.0, 0.0, 0.0], top_k=2)
    assert hits[0][0] == 0
    assert hits[1][0] == 2


@pytest.mark.skipif(
    importlib.util.find_spec("numpy") is None,
    reason="100,000-chunk int8 benchmark requires numpy",
)
def test_rag_scale_bench_100k_int8_p95_under_25ms() -> None:
    bench = _load_module("benchmarks/rag_scale_bench.py", "kas_rag_bench_100k_test")
    res_100k = bench.benchmark_scale(100000, dim=256, num_queries=10, top_k=10, seed=42, quant="int8")
    i8 = res_100k["numpy_int8_quantized"]
    assert i8["status"] == "ok"
    assert i8["recall_at_k"] >= 0.90
    assert i8["ram_reduction_ratio"] >= 3.5
    assert i8["p95_ms"] < 25.0, f"100k int8 p95 exceeded 25ms: {i8}"


def test_rag_scale_bench_cli_backward_compat_and_quant_flag() -> None:
    script = REPO_ROOT / "benchmarks" / "rag_scale_bench.py"
    proc = subprocess.run(
        [sys.executable, str(script), "--scales", "200", "--queries", "3", "--dim", "64", "--quant", "int8", "--skip-vi-eval"],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    data = json.loads(proc.stdout)
    assert data["ok"] is True
    assert data["quant"] == "int8"
    assert data["results"][0]["numpy_int8_quantized"]["status"] == "ok"
    assert data["results"][0]["numpy_int8_quantized"]["recall_at_k"] >= 0.90


# ---------------------------------------------------------------------------
# 3. Digitizer SSOT v1.2.0 (Canonical IR 1.1.0) & Deterministic Compiler
# ---------------------------------------------------------------------------


def test_digitizer_ssot_v120_ir_110_deterministic_compile_and_validate(tmp_path: pathlib.Path) -> None:
    ssot_root = REPO_ROOT / "digitizer_ssot"
    ssot_ver = (ssot_root / "VERSION").read_text(encoding="utf-8").strip()
    assert ssot_ver
    assert (ssot_root / "editions" / "compact" / "VERSION").read_text(encoding="utf-8").strip() == ssot_ver

    ir11 = json.loads((ssot_root / "schemas" / "digitizer-ir-v1.1.schema.json").read_text(encoding="utf-8"))
    assert ir11["$id"] == "urn:kas:digitizer-studio:canonical-ir:1.1.0"
    assert set(ir11["properties"]["ir_version"]["enum"]) == {"1.1.0", "1.0.0", "2.3.0", "2.2.0"}
    for additive_prop in (
        "omml_v2_profile",
        "canonical_output_verifiers",
        "structured_ingest_source",
        "slide_transcript_alignment",
        "dual_subtitles",
        "translation_memory",
        "web_w2_archival",
    ):
        assert additive_prop in ir11["properties"]
    # Legacy IR 1.0.0 schema retained untouched for backward compatibility
    assert (ssot_root / "schemas" / "digitizer-ir-v1.0.schema.json").is_file()

    adv_manifest = json.loads((ssot_root / "editions" / "advanced" / "manifest.json").read_text(encoding="utf-8"))
    compact_manifest = json.loads((ssot_root / "editions" / "compact" / "manifest.json").read_text(encoding="utf-8"))
    assert adv_manifest["version"] == ssot_ver
    assert adv_manifest["schema"]["version"] == "2.0.0"
    assert compact_manifest["version"] == ssot_ver
    assert compact_manifest["architecture"]["canonical_ir_compatibility"] == "2.0.0"
    assert len(compact_manifest["specialist_skills"]) == 8
    assert len(adv_manifest["specialist_skills"]) == 23

    boot = _load_module("digitizer_ssot/subprograms_core/kas_project_bootstrap.py", "kas_boot_v120_test")
    assert ssot_ver == boot.SSOT_VERSION
    assert boot.CANONICAL_IR_VERSION == "2.0.0"

    compiler = _load_module("digitizer_ssot/compiler/kas_dist_compiler.py", "kas_compiler_v120_test")
    assert ssot_ver == compiler.SSOT_VERSION
    assert compiler.CANONICAL_IR_VERSION == "2.0.0"

    out_a = tmp_path / "build_a"
    out_b = tmp_path / "build_b"
    sum_a = compiler.compile_all_channels(out_a, verify=True)
    sum_b = compiler.compile_all_channels(out_b, verify=True)
    assert sum_a["ssot_version"] == ssot_ver
    assert sum_a["ir_version"] == "2.0.0"
    assert sum_a["channels_compiled"] == 4
    assert sum_a["verified"] is True
    # Bit-for-bit deterministic SHA-256 across all compiled artifacts
    assert sum_a == sum_b

    starter_zip = out_a / sum_a["artifacts"]["channel4_starter_bundle_zip"]["path"]
    with zipfile.ZipFile(starter_zip, "r") as zf:
        znames = set(zf.namelist())
        assert "schemas/digitizer-ir-v2.0.schema.json" in znames
        assert "schemas/digitizer-ir-v1.1.schema.json" in znames
        assert "schemas/digitizer-ir-v1.0.schema.json" in znames

    proc = subprocess.run(
        [sys.executable, str(ssot_root / "tests" / "validate_package.py")],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "RESULT: PASS" in proc.stdout


def test_benchmark_files_respect_loc_budget() -> None:
    for rel in (
        "benchmarks/kas_vn_docbench/run_benchmark.py",
        "benchmarks/kas_vn_docbench/real_corpus_runner.py",
        "benchmarks/rag_scale_bench.py",
    ):
        loc = len((REPO_ROOT / rel).read_text(encoding="utf-8").splitlines())
        assert loc <= 650, f"{rel} exceeded 650 LOC budget: {loc}"

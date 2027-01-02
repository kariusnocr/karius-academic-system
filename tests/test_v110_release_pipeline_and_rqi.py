"""Tests for KAS v1.1.0 Release Builder (10-Asset Deterministic Pipeline) & RQI Evaluator."""

from __future__ import annotations

import importlib.util
import json
import sys
import zipfile
from pathlib import Path
from typing import Any, Dict

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]


def _load_script(rel_path: str, module_name: str) -> Any:
    path = REPO_ROOT / rel_path
    spec = importlib.util.spec_from_file_location(module_name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = mod
    spec.loader.exec_module(mod)
    return mod


BUILD_MOD = _load_script("scripts/build_release_assets.py", "_test_kas_build_release_assets")
EVAL_MOD = _load_script("scripts/evaluate_release.py", "_test_kas_evaluate_release")


def _all_passing_blockers() -> Dict[str, Dict[str, Any]]:
    return {
        "security_architecture_gate": {"passed": True},
        "sbom_zero_copyleft": {"passed": True},
        "website_catalog_parity": {"passed": True},
        "ssot_compiler_and_validator": {"passed": True},
        "docbench_synthetic": {"passed": True, "pass_rate": 1.0},
        "rag_scale_bench": {"passed": True, "mrr10": 1.0},
        "zero_emoji_and_tests": {"passed": True, "zero_emoji": True, "pytest_passed": 320},
    }


def _healthy_metrics() -> Dict[str, Any]:
    return {
        "src_file_count": 170,
        "src_total_loc": 55000,
        "src_max_loc": 590,
        "src_avg_loc": 323.5,
        "todo_count": 0,
        "mutable_sc_refs": 0,
        "max_cc_ceiling": 12,
        "mcp_tool_count": 56,
        "mcp_progressive_bytes": 3070,
        "cold_import_ms": 1.05,
        "docbench_synthetic_passed": 24,
        "docbench_synthetic_total": 24,
        "docbench_pass_rate": 1.0,
        "rag_10k_numpy_p95_ms": 11.2,
        "rag_vi_combined_mrr10": 1.0,
        "rag_vi_combined_ndcg10": 1.0,
        "rag_vi_combined_recall10": 1.0,
        "pytest_count": 320,
    }


def test_deterministic_zip_reproducibility_and_10_asset_contract(tmp_path: Path) -> None:
    """Building twice in separate directories must produce bit-for-bit identical ZIPs and exact 10 assets."""
    ver = "1.1.0-rc.9"
    rqi_stub = {
        "rqi_score": 97.5,
        "grade": "S",
        "hard_blockers_passed": 7,
        "hard_blockers_total": 7,
        "delta_regression": {"passed": True, "baseline_version": "1.0.0"},
    }
    dir_a = tmp_path / "run_a"
    dir_b = tmp_path / "run_b"

    manifest_a, errs_a = BUILD_MOD.build_release_assets(
        REPO_ROOT, ver, dir_a, rqi_scorecard=rqi_stub, dry_run=True, verify=True
    )
    manifest_b, errs_b = BUILD_MOD.build_release_assets(
        REPO_ROOT, ver, dir_b, rqi_scorecard=rqi_stub, dry_run=True, verify=True
    )

    assert errs_a == []
    assert errs_b == []
    expected_ssot_ver = (REPO_ROOT / "digitizer_ssot" / "VERSION").read_text(encoding="utf-8").strip()
    assert manifest_a["asset_count"] == 10
    assert manifest_a["schema_version"] == "1.0.0"
    assert manifest_a["ssot_version"] == expected_ssot_ver
    assert manifest_a["ir_version"] in {"1.0.0", "1.1.0", "1.2.0", "2.0.0"}
    assert manifest_a["rqi_scorecard"]["grade"] == "S"
    det_assets_a = [a for a in manifest_a["assets"] if a["role"] != "sbom_cyclonedx"]
    det_assets_b = [a for a in manifest_b["assets"] if a["role"] != "sbom_cyclonedx"]
    assert det_assets_a == det_assets_b

    expected_names = sorted(spec["name"] for spec in BUILD_MOD.expected_asset_specs(ver))
    assert sorted(p.name for p in dir_a.iterdir()) == expected_names

    for zip_name in (
        f"kas-digitizer-compact-v{ver}.zip",
        f"kas-digitizer-advanced-v{ver}.zip",
        f"kas-agent-starter-v{ver}.zip",
    ):
        assert BUILD_MOD.sha256_file(dir_a / zip_name) == BUILD_MOD.sha256_file(dir_b / zip_name)
        with zipfile.ZipFile(dir_a / zip_name, "r") as zf:
            assert all(info.date_time == (1980, 1, 1, 0, 0, 0) for info in zf.infolist())

    with zipfile.ZipFile(dir_a / f"kas-digitizer-advanced-v{ver}.zip", "r") as zf:
        adv_names = zf.namelist()
        assert len([n for n in adv_names if n.startswith("skills/") and n.endswith("/SKILL.md")]) == 23
        assert "tests/validate_package.py" in adv_names
        assert "LICENSE" in adv_names

    with zipfile.ZipFile(dir_a / f"kas-digitizer-compact-v{ver}.zip", "r") as zf:
        cmp_names = zf.namelist()
        assert len([n for n in cmp_names if n.startswith("skills/") and n.endswith("/SKILL.md")]) == 8
        assert len([n for n in cmp_names if n.startswith("prompts/text/KAS-") and n.endswith(".txt")]) == 4


def test_release_guardrails_reject_forbidden_exe_oversize_and_tampered_sha(tmp_path: Path) -> None:
    """Guardrails must reject .exe binaries, oversized releases (>= 3 MB), and SHA256 tampering."""
    ver = "1.1.0-rc.8"
    out_dir = tmp_path / "assets"
    _, errs = BUILD_MOD.build_release_assets(REPO_ROOT, ver, out_dir, dry_run=True, verify=True)
    assert errs == []

    # 1. Loose forbidden .exe file fails both count and binary checks
    bad_exe = out_dir / "installer.exe"
    bad_exe.write_bytes(b"MZ_FAKE_EXE")
    exe_errs = BUILD_MOD.verify_release_assets(out_dir, ver)
    assert any("[BINARY]" in e for e in exe_errs)
    assert any("[COUNT]" in e for e in exe_errs)
    bad_exe.unlink()

    # 2. Forbidden .exe embedded inside a ZIP fails binary check
    starter_zip = out_dir / f"kas-agent-starter-v{ver}.zip"
    orig_starter = starter_zip.read_bytes()
    BUILD_MOD.write_deterministic_zip({"payload/helper.exe": b"MZ"}, starter_zip)
    nested_errs = BUILD_MOD.verify_release_assets(out_dir, ver)
    assert any("[BINARY]" in e for e in nested_errs)
    assert any("[SHA256]" in e for e in nested_errs)
    starter_zip.write_bytes(orig_starter)

    # 3. Oversize release (>= 3.0 MB) fails size guardrail
    sbom_path = out_dir / f"kas-sbom-v{ver}.cdx.json"
    orig_sbom = sbom_path.read_bytes()
    sbom_path.write_bytes(b"0" * (BUILD_MOD.MAX_TOTAL_BYTES + 1024))
    size_errs = BUILD_MOD.verify_release_assets(out_dir, ver)
    assert any("[SIZE]" in e for e in size_errs)
    sbom_path.write_bytes(orig_sbom)

    assert BUILD_MOD.verify_release_assets(out_dir, ver) == []


def test_render_release_notes_includes_4_row_user_table_and_rqi_summary() -> None:
    """Release notes must start with the 4-row user download table, RQI scorecard, and verification commands."""
    manifest = {
        "version": "1.1.0",
        "ssot_version": "1.1.0",
        "ir_version": "1.0.0",
        "rqi_scorecard": {
            "rqi_score": 98.0,
            "grade": "S",
            "hard_blockers_passed": 7,
            "hard_blockers_total": 7,
            "delta_regression": {"passed": True, "baseline_version": "1.0.0"},
        },
    }
    notes = BUILD_MOD.render_release_notes(manifest, "v1.1.0")
    assert "## Tôi nên tải tệp nào?" in notes
    assert "| **1. Người dùng CLI / MCP / Python** |" in notes
    assert "| **2. Mở rộng Cloud & Xuất bản** |" in notes
    assert "| **3. AI Web & Coding IDEs (SSOT)** |" in notes
    assert "| **4. Kiểm toán & Xác minh Toàn vẹn** |" in notes
    assert "98.0 / 100" in notes
    assert "sha256sum -c SHA256SUMS-v1.1.0.txt" in notes
    assert "gh attestation verify karius_academic_system-1.1.0-py3-none-any.whl" in notes


def test_rqi_7_dimension_scoring_and_grade_thresholds() -> None:
    """Verify exact 7-dimension weights (sum=100), S/A/B/NO-GO thresholds, and Hard Blocker veto."""
    assert pytest.approx(sum(EVAL_MOD.WEIGHTS.values()), abs=1e-6) == 100.0
    assert len(EVAL_MOD.WEIGHTS) == 7

    assert EVAL_MOD.classify_grade(95.0, True, True) == "S"
    assert EVAL_MOD.classify_grade(94.99, True, True) == "A"
    assert EVAL_MOD.classify_grade(88.0, True, True) == "A"
    assert EVAL_MOD.classify_grade(87.99, True, True) == "B"
    assert EVAL_MOD.classify_grade(80.0, True, True) == "B"
    assert EVAL_MOD.classify_grade(79.99, True, True) == "NO-GO"
    assert EVAL_MOD.classify_grade(100.0, False, True) == "NO-GO"
    assert EVAL_MOD.classify_grade(100.0, True, False) == "NO-GO"

    blockers = _all_passing_blockers()
    metrics = _healthy_metrics()
    baseline = json.loads((REPO_ROOT / "benchmarks" / "baselines" / "v1.0.0.json").read_text(encoding="utf-8"))
    delta = EVAL_MOD.evaluate_delta_regression(metrics, baseline)
    scorecard = EVAL_MOD.compute_rqi_scorecard(blockers, metrics, delta, repo_root=REPO_ROOT, version="1.1.0")

    assert delta["passed"] is True
    assert scorecard["all_hard_blockers_passed"] is True
    assert scorecard["rqi_score"] >= 95.0
    assert scorecard["grade"] == "S"
    assert set(scorecard["dimensions"].keys()) == set(EVAL_MOD.WEIGHTS.keys())

    # Single Hard Blocker failure must force NO-GO
    broken_blockers = _all_passing_blockers()
    broken_blockers["sbom_zero_copyleft"] = {"passed": False}
    failed_card = EVAL_MOD.compute_rqi_scorecard(broken_blockers, metrics, delta, repo_root=REPO_ROOT, version="1.1.0")
    assert failed_card["all_hard_blockers_passed"] is False
    assert failed_card["grade"] == "NO-GO"


def test_delta_regression_detects_all_5_ratchet_violations() -> None:
    """Delta Regression must catch cold-import spikes, docbench/RAG drops, >650 LOC, and mutable sc.*."""
    baseline = json.loads((REPO_ROOT / "benchmarks" / "baselines" / "v1.0.0.json").read_text(encoding="utf-8"))

    regressed = _healthy_metrics()
    regressed["cold_import_ms"] = max(25.5, baseline["cold_import_ms"] + 5.0)
    regressed["docbench_pass_rate"] = 0.95
    regressed["rag_vi_combined_mrr10"] = 0.85
    regressed["src_max_loc"] = 655
    regressed["mutable_sc_refs"] = 2

    delta = EVAL_MOD.evaluate_delta_regression(regressed, baseline)
    assert delta["passed"] is False
    assert len(delta["failures"]) == 5
    for key in ("cold_import_ms", "docbench_pass_rate", "rag_vi_combined_mrr10", "src_max_loc", "mutable_sc_refs"):
        assert delta["checks"][key]["passed"] is False

    scorecard = EVAL_MOD.compute_rqi_scorecard(_all_passing_blockers(), regressed, delta, repo_root=REPO_ROOT, version="1.1.0")
    assert scorecard["grade"] == "NO-GO"


def test_workflows_and_community_docs_and_examples_present() -> None:
    """Verify Wave 3A workflows, community docs, and cookbook scripts exist and contain zero emojis."""
    required = [
        ".github/workflows/ci.yml",
        ".github/workflows/release-ai-hub.yml",
        ".github/workflows/publish-pypi.yml",
        "CONTRIBUTING.md",
        "SECURITY.md",
        "docs/PLUGIN_SDK_TEMPLATE.md",
        "examples/README.md",
        "examples/01_stem_omml_thesis.py",
        "examples/02_humanities_bilingual.py",
        "examples/03_multilingual_audio_preflight.py",
        "examples/04_zotero_web_token_budget.py",
    ]
    for rel in required:
        p = REPO_ROOT / rel
        assert p.is_file(), f"Missing deliverable: {rel}"
        assert EVAL_MOD.EMOJI_RE.search(p.read_text(encoding="utf-8")) is None, f"Emoji found in {rel}"

    rel_wf = (REPO_ROOT / ".github" / "workflows" / "release-ai-hub.yml").read_text(encoding="utf-8")
    assert "scripts/evaluate_release.py" in rel_wf
    assert "scripts/build_release_assets.py" in rel_wf
    assert "actions/attest-build-provenance@v2" in rel_wf
    assert "attestations: write" in rel_wf

    pypi_wf = (REPO_ROOT / ".github" / "workflows" / "publish-pypi.yml").read_text(encoding="utf-8")
    assert "pypa/gh-action-pypi-publish@release/v1" in pypi_wf
    assert "test.pypi.org/legacy/" in pypi_wf
    assert "kas-plugin-cloud-backends" in pypi_wf
    assert "kas-plugin-publishers" in pypi_wf

    ci_wf = (REPO_ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    current_ver = EVAL_MOD.read_project_version(REPO_ROOT)
    assert f"KAS v{current_ver}" in ci_wf
    assert "scripts/build_release_assets.py --dry-run" in ci_wf

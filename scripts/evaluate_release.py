#!/usr/bin/env python3
"""KAS Release Quality Index (RQI) & Delta Regression Evaluator (100% Python stdlib)."""

from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import tomllib
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

REPO_ROOT = Path(__file__).resolve().parents[1]
WEIGHTS: Dict[str, float] = {
    "architecture": 15.0,
    "security": 20.0,
    "academic_fidelity": 20.0,
    "performance": 15.0,
    "ai_protocol_finops_ux": 15.0,
    "resilience": 10.0,
    "packaging_docs": 5.0,
}
EMOJI_RE = re.compile(r"[\U0001F300-\U0001FAFF\u2600-\u269F\u26A1-\u26FF\u2700-\u2716\u2718-\u27BF\uFE0F]")
SKIP_DIRS = frozenset({".git", ".venv", "venv", "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache", "dist", "build", "release_assets"})
TEXT_EXTS = frozenset({".py", ".md", ".yml", ".yaml", ".toml", ".json", ".js", ".css", ".html", ".txt"})
TODO_RE = re.compile(r"\b(?:TODO|FIXME)\b")


def _load_script_module(path: Path, mod_name: str) -> Any:
    spec = importlib.util.spec_from_file_location(mod_name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Cannot load module: {path}")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[mod_name] = mod
    spec.loader.exec_module(mod)
    return mod


def _run_cmd(cmd: Sequence[str], *, cwd: Path, env_extra: Optional[Mapping[str, str]] = None, timeout: int = 300) -> Tuple[int, str, str, float]:
    env = os.environ.copy()
    env.setdefault("PYTHONUTF8", "1")
    if env_extra:
        env.update(env_extra)
    t0 = time.perf_counter()
    proc = subprocess.run(list(cmd), cwd=str(cwd), env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout, check=False)
    return proc.returncode, proc.stdout, proc.stderr, round((time.perf_counter() - t0) * 1000.0, 2)


def _extract_last_json(raw: str) -> Dict[str, Any]:
    txt = raw.strip()
    if not txt:
        return {}
    try:
        parsed = json.loads(txt)
        return parsed if isinstance(parsed, dict) else {}
    except json.JSONDecodeError:
        idx = txt.find("{")
        while idx != -1:
            try:
                parsed = json.loads(txt[idx:])
                if isinstance(parsed, dict):
                    return parsed
            except json.JSONDecodeError:
                pass
            idx = txt.find("{", idx + 1)
    return {}


def read_project_version(repo_root: Path) -> str:
    data = tomllib.loads((repo_root / "pyproject.toml").read_text(encoding="utf-8"))
    return str((data.get("project") or {}).get("version") or "0.0.0").strip()


def read_max_cc_ceiling(repo_root: Path) -> int:
    pyproject_path = repo_root / "pyproject.toml"
    if not pyproject_path.is_file():
        return 15
    data = tomllib.loads(pyproject_path.read_text(encoding="utf-8"))
    mccabe = (((data.get("tool") or {}).get("ruff") or {}).get("lint") or {}).get("mccabe") or {}
    return int(mccabe.get("max-complexity", 15))


def measure_cold_import_ms(repo_root: Path, runs: int = 3) -> float:
    code = "import time; t0=time.perf_counter(); import karius_academic_system; print((time.perf_counter()-t0)*1000.0)"
    samples: List[float] = []
    for _ in range(max(1, runs)):
        rc, out, _, _ = _run_cmd([sys.executable, "-c", code], cwd=repo_root, env_extra={"PYTHONPATH": str(repo_root / "src")}, timeout=30)
        if rc == 0 and out.strip():
            with contextlib.suppress(ValueError):
                samples.append(float(out.strip().splitlines()[-1]))
    return round(min(samples), 3) if samples else 999.0


def probe_mcp_surface(repo_root: Path) -> Dict[str, int]:
    code = (
        "import json; from karius_academic_system.ai.tools import get_agent_tool_schemas; "
        "from karius_academic_system.ai.mcp_audit import get_progressive_bootstrap_tools; "
        "tools = get_agent_tool_schemas(); "
        "prog = get_progressive_bootstrap_tools(); "
        "print(json.dumps({'mcp_tool_count': len(tools), 'mcp_progressive_bytes': len(json.dumps(prog, ensure_ascii=False).encode('utf-8'))}))"
    )
    rc, out, _, _ = _run_cmd([sys.executable, "-c", code], cwd=repo_root, env_extra={"PYTHONPATH": str(repo_root / "src")}, timeout=30)
    data = _extract_last_json(out) if rc == 0 else {}
    return {"mcp_tool_count": int(data.get("mcp_tool_count") or 0), "mcp_progressive_bytes": int(data.get("mcp_progressive_bytes") or 0)}


def collect_source_stats(repo_root: Path) -> Dict[str, Any]:
    pkg_root = repo_root / "src" / "karius_academic_system"
    file_locs: List[int] = []
    todo_count = 0
    if pkg_root.is_dir():
        for pyf in sorted(pkg_root.rglob("*.py")):
            if set(pyf.relative_to(pkg_root).parts) & SKIP_DIRS:
                continue
            txt = pyf.read_text(encoding="utf-8", errors="ignore")
            file_locs.append(len(txt.splitlines()))
            todo_count += len(TODO_RE.findall(txt))
    mutable_sc_refs = 0
    gate_path = repo_root / "scripts" / "verify_security_gate.py"
    if gate_path.is_file():
        gate_mod = _load_script_module(gate_path, "_kas_eval_sec_gate")
        mutable_sc_refs = len(gate_mod.check_zero_mutable_sc_globals(repo_root))
    return {
        "src_file_count": len(file_locs),
        "src_total_loc": sum(file_locs),
        "src_max_loc": max(file_locs) if file_locs else 0,
        "src_avg_loc": round(sum(file_locs) / max(1, len(file_locs)), 1),
        "todo_count": todo_count,
        "mutable_sc_refs": mutable_sc_refs,
        "max_cc_ceiling": read_max_cc_ceiling(repo_root),
    }


def check_zero_emoji(repo_root: Path) -> Tuple[bool, List[str]]:
    targets = [
        repo_root / "src",
        repo_root / "python_mcp_hub",
        repo_root / "plugins",
        repo_root / "scripts",
        repo_root / "examples",
        repo_root / ".github" / "workflows",
        repo_root / "CONTRIBUTING.md",
        repo_root / "SECURITY.md",
        repo_root / "docs" / "PLUGIN_SDK_TEMPLATE.md",
    ]
    hits: List[str] = []
    for target in targets:
        if target.is_file():
            files = [target]
        elif target.is_dir():
            files = [p for p in sorted(target.rglob("*")) if p.is_file() and p.suffix in TEXT_EXTS and not (set(p.relative_to(repo_root).parts) & SKIP_DIRS)]
        else:
            continue
        for fpath in files:
            rel = fpath.relative_to(repo_root).as_posix()
            if rel == "scripts/evaluate_release.py":
                continue
            txt = fpath.read_text(encoding="utf-8", errors="ignore")
            if EMOJI_RE.search(txt):
                hits.append(rel)
    return len(hits) == 0, hits


def _parse_pytest_passed(output: str) -> int:
    m = re.search(r"(\d+)\s+passed", output)
    return int(m.group(1)) if m else 0


def run_hard_blockers(repo_root: Path, *, quick: bool = False) -> Tuple[Dict[str, Dict[str, Any]], Dict[str, Any]]:
    py = sys.executable
    py_env = {"PYTHONPATH": str(repo_root / "src")}
    blockers: Dict[str, Dict[str, Any]] = {}
    metrics: Dict[str, Any] = {}

    rc, out, err, ms = _run_cmd([py, str(repo_root / "scripts" / "verify_security_gate.py")], cwd=repo_root)
    blockers["security_architecture_gate"] = {"passed": rc == 0, "duration_ms": ms, "detail": (out or err).strip().splitlines()[-1] if (out or err).strip() else ""}

    rc, out, err, ms = _run_cmd([py, str(repo_root / "scripts" / "generate_sbom.py"), "--verify-only"], cwd=repo_root)
    blockers["sbom_zero_copyleft"] = {"passed": rc == 0, "duration_ms": ms, "detail": (out or err).strip().splitlines()[-1] if (out or err).strip() else ""}

    rc, out, err, ms = _run_cmd([py, str(repo_root / "scripts" / "export_website_catalog.py"), "--check"], cwd=repo_root)
    blockers["website_catalog_parity"] = {"passed": rc == 0, "duration_ms": ms, "detail": (out or err).strip().splitlines()[-1] if (out or err).strip() else ""}

    with tempfile.TemporaryDirectory(prefix="kas_rqi_ssot_") as tmp_ssot:
        rc1, out1, err1, ms1 = _run_cmd([py, str(repo_root / "digitizer_ssot" / "compiler" / "kas_dist_compiler.py"), "--verify", "--out", tmp_ssot], cwd=repo_root)
        rc2, out2, err2, ms2 = _run_cmd([py, str(repo_root / "digitizer_ssot" / "tests" / "validate_package.py")], cwd=repo_root)
        ssot_ok = (rc1 == 0) and (rc2 == 0)
        blockers["ssot_compiler_and_validator"] = {"passed": ssot_ok, "duration_ms": round(ms1 + ms2, 2), "detail": "PASS" if ssot_ok else (err1 or err2 or out1 or out2).strip()[:200]}

    rc, out, err, ms = _run_cmd([py, str(repo_root / "benchmarks" / "kas_vn_docbench" / "run_benchmark.py")], cwd=repo_root, env_extra=py_env)
    doc_json = _extract_last_json(out).get("synthetic") or {}
    metrics["docbench_synthetic_passed"] = int(doc_json.get("passed") or 0)
    metrics["docbench_synthetic_total"] = int(doc_json.get("total") or 0)
    metrics["docbench_pass_rate"] = float(doc_json.get("pass_rate") or 0.0)
    blockers["docbench_synthetic"] = {"passed": rc == 0 and metrics["docbench_pass_rate"] >= 1.0, "duration_ms": ms, "pass_rate": metrics["docbench_pass_rate"]}

    scales = "1000" if quick else "1000,10000"
    rc, out, err, ms = _run_cmd([py, str(repo_root / "benchmarks" / "rag_scale_bench.py"), "--scales", scales], cwd=repo_root, env_extra=py_env)
    rag_json = _extract_last_json(out)
    vi_comb = ((rag_json.get("vietnamese_eval") or {}).get("combined")) or {}
    metrics["rag_vi_combined_mrr10"] = float(vi_comb.get("MRR@10") or 0.0)
    metrics["rag_vi_combined_ndcg10"] = float(vi_comb.get("nDCG@10") or 0.0)
    metrics["rag_vi_combined_recall10"] = float(vi_comb.get("Recall@10") or 0.0)
    p95_10k = 0.0
    for row in rag_json.get("results") or []:
        np_stat = row.get("numpy_batch_cosine") or {}
        if np_stat.get("status") == "ok":
            p95_10k = float(np_stat.get("p95_ms") or p95_10k)
    metrics["rag_10k_numpy_p95_ms"] = round(p95_10k, 3)

    evo_script = repo_root / "benchmarks" / "evo_memory_bench.py"
    evo_ok = True
    evo_ms = 0.0
    if evo_script.is_file():
        rc_evo, out_evo, _, evo_ms = _run_cmd([py, str(evo_script)], cwd=repo_root, env_extra=py_env)
        evo_json = _extract_last_json(out_evo)
        evo_summary = evo_json.get("summary") or {}
        evo_ok = (rc_evo == 0) and bool(evo_json.get("passed"))
        metrics["evo_memory_passed"] = evo_ok
        metrics["evo_regret_reduction_rate"] = float(evo_summary.get("regret_reduction_rate") or 0.0)
        metrics["evo_poisoning_resilience"] = float(evo_summary.get("poisoning_resilience") or 0.0)
        metrics["evo_merkle_diff_10k_ms"] = float(evo_summary.get("merkle_diff_10k_ms") or 0.0)

    blockers["rag_scale_bench"] = {
        "passed": rc == 0 and bool(rag_json.get("ok")) and evo_ok,
        "duration_ms": round(ms + evo_ms, 2),
        "mrr10": metrics["rag_vi_combined_mrr10"],
        "evo_memory_passed": evo_ok,
    }

    emoji_ok, emoji_hits = check_zero_emoji(repo_root)
    if quick:
        metrics["pytest_count"] = 0
        blockers["zero_emoji_and_tests"] = {"passed": emoji_ok, "zero_emoji": emoji_ok, "emoji_files": emoji_hits[:10], "pytest_skipped": True}
    else:
        rc, out, err, ms = _run_cmd([py, "-m", "pytest", "-q", "-m", "not e2e"], cwd=repo_root, timeout=600)
        passed_cnt = _parse_pytest_passed(out)
        metrics["pytest_count"] = passed_cnt
        blockers["zero_emoji_and_tests"] = {"passed": emoji_ok and rc == 0, "zero_emoji": emoji_ok, "emoji_files": emoji_hits[:10], "pytest_passed": passed_cnt, "pytest_skipped": False, "duration_ms": ms}

    return blockers, metrics


def evaluate_delta_regression(metrics: Mapping[str, Any], baseline: Optional[Mapping[str, Any]]) -> Dict[str, Any]:
    """Compare current metrics against baseline with one-way ratchet regression budgets."""
    checks: Dict[str, Dict[str, Any]] = {}
    failures: List[str] = []
    b_ver = str((baseline or {}).get("version") or "none")

    cold = float(metrics.get("cold_import_ms", 999.0))
    b_cold = float((baseline or {}).get("cold_import_ms", 23.0))
    cold_cap = min(25.0, max(18.0, b_cold + 4.0))
    cold_ok = (cold < 25.0) and (cold <= cold_cap)
    checks["cold_import_ms"] = {"actual": cold, "baseline": b_cold, "max_allowed": round(cold_cap, 3), "passed": cold_ok}
    if not cold_ok:
        failures.append(f"cold_import_ms={cold} exceeded <= {cold_cap:.3f}ms (< 25ms)")

    doc_rate = float(metrics.get("docbench_pass_rate", 0.0))
    b_doc = float((baseline or {}).get("docbench_pass_rate", 1.0))
    doc_ok = doc_rate >= b_doc
    checks["docbench_pass_rate"] = {"actual": doc_rate, "baseline": b_doc, "passed": doc_ok}
    if not doc_ok:
        failures.append(f"docbench_pass_rate={doc_rate} < baseline {b_doc}")

    mrr = float(metrics.get("rag_vi_combined_mrr10", 0.0))
    b_mrr = float((baseline or {}).get("rag_vi_combined_mrr10", 1.0))
    mrr_ok = mrr >= b_mrr
    checks["rag_vi_combined_mrr10"] = {"actual": mrr, "baseline": b_mrr, "passed": mrr_ok}
    if not mrr_ok:
        failures.append(f"rag_vi_combined_mrr10={mrr} < baseline {b_mrr}")

    max_loc = int(metrics.get("src_max_loc", 9999))
    loc_ok = max_loc <= 600
    checks["src_max_loc"] = {"actual": max_loc, "max_allowed": 600, "passed": loc_ok}
    if not loc_ok:
        failures.append(f"src_max_loc={max_loc} > 600")

    mut_sc = int(metrics.get("mutable_sc_refs", 1))
    sc_ok = mut_sc == 0
    checks["mutable_sc_refs"] = {"actual": mut_sc, "max_allowed": 0, "passed": sc_ok}
    if not sc_ok:
        failures.append(f"mutable_sc_refs={mut_sc} != 0")

    max_cc = int(metrics.get("max_cc_ceiling", 12))
    cc_ok = max_cc <= 12
    checks["max_cc_ceiling"] = {"actual": max_cc, "max_allowed": 12, "passed": cc_ok}
    if not cc_ok:
        failures.append(f"max_cc_ceiling={max_cc} > 12")

    return {"passed": len(failures) == 0, "baseline_version": b_ver, "checks": checks, "failures": failures}


def _score_rag_p95(p95: float) -> float:
    if 0.0 < p95 <= 25.0:
        return 30.0
    if 25.0 < p95 <= 50.0:
        return 20.0
    if p95 > 50.0:
        return 5.0
    return 0.0


def classify_grade(rqi_score: float, all_hard_passed: bool, delta_passed: bool) -> str:
    if not all_hard_passed or not delta_passed or rqi_score < 80.0:
        return "NO-GO"
    if rqi_score >= 95.0:
        return "S"
    if rqi_score >= 88.0:
        return "A"
    return "B"


def compute_rqi_scorecard(
    hard_blockers: Mapping[str, Mapping[str, Any]],
    metrics: Mapping[str, Any],
    delta_regression: Mapping[str, Any],
    *,
    repo_root: Optional[Path] = None,
    version: str = "",
) -> Dict[str, Any]:
    """Compute weighted 7-dimension KAS Release Quality Index (0..100) and Go/No-Go grade."""
    root = repo_root or REPO_ROOT
    resolved_version = version or read_project_version(root)
    sec_ok = bool((hard_blockers.get("security_architecture_gate") or {}).get("passed"))
    sbom_ok = bool((hard_blockers.get("sbom_zero_copyleft") or {}).get("passed"))
    cat_ok = bool((hard_blockers.get("website_catalog_parity") or {}).get("passed"))
    ssot_ok = bool((hard_blockers.get("ssot_compiler_and_validator") or {}).get("passed"))
    test_ok = bool((hard_blockers.get("zero_emoji_and_tests") or {}).get("passed"))
    emoji_ok = bool((hard_blockers.get("zero_emoji_and_tests") or {}).get("zero_emoji", test_ok))

    max_loc = int(metrics.get("src_max_loc") or 0)
    mut_sc = int(metrics.get("mutable_sc_refs") or 0)
    todos = int(metrics.get("todo_count") or 0)
    arch = (45.0 if sec_ok else 0.0) + (25.0 if 0 < max_loc <= 600 else 0.0) + (20.0 if mut_sc == 0 else 0.0) + (10.0 if todos == 0 else 0.0)

    fuzz_present = (root / "tests" / "test_fuzz_security_and_formulas.py").is_file()
    sec = (45.0 if sec_ok else 0.0) + (35.0 if sbom_ok else 0.0) + (10.0 if emoji_ok else 0.0) + (10.0 if fuzz_present else 5.0)

    doc_rate = float(metrics.get("docbench_pass_rate") or 0.0)
    acad = round(doc_rate * 70.0, 2) + (30.0 if ssot_ok else 0.0)

    cold = float(metrics.get("cold_import_ms") or 999.0)
    p95 = float(metrics.get("rag_10k_numpy_p95_ms") or 0.0)
    mrr = float(metrics.get("rag_vi_combined_mrr10") or 0.0)
    perf_cold = 40.0 if cold < 15.0 else (32.0 if cold < 25.0 else 0.0)
    perf_rag = _score_rag_p95(p95)
    perf = perf_cold + perf_rag + round(mrr * 30.0, 2)

    mcp_tools = int(metrics.get("mcp_tool_count") or 0)
    mcp_bytes = int(metrics.get("mcp_progressive_bytes") or 0)
    has_finops = (root / "src" / "karius_academic_system" / "ai" / "token_budget.py").is_file()
    has_preflight = (root / "src" / "karius_academic_system" / "studio" / "core" / "preflight.py").is_file()
    ai_proto = (30.0 if 0 < mcp_tools <= 60 else 15.0) + (30.0 if 0 < mcp_bytes <= 3500 else 15.0) + (20.0 if has_finops else 0.0) + (20.0 if has_preflight else 0.0)

    has_schema = (
        (root / "src" / "karius_academic_system" / "store" / "schema_v2.py").is_file()
        or (root / "src" / "karius_academic_system" / "store" / "schema_v1.py").is_file()
    )
    has_exp = (root / "src" / "karius_academic_system" / "ops" / "experience_store.py").is_file()
    resil = (60.0 if test_ok else 0.0) + (20.0 if has_schema else 0.0) + (20.0 if has_exp else 0.0)

    docs_ready = sum(1 for rel in ("CONTRIBUTING.md", "SECURITY.md", "docs/PLUGIN_SDK_TEMPLATE.md", "examples/README.md", "scripts/build_release_assets.py") if (root / rel).is_file())
    pack = (40.0 if cat_ok else 0.0) + round((docs_ready / 5.0) * 60.0, 2)

    dim_scores = {
        "architecture": min(100.0, round(arch, 2)),
        "security": min(100.0, round(sec, 2)),
        "academic_fidelity": min(100.0, round(acad, 2)),
        "performance": min(100.0, round(perf, 2)),
        "ai_protocol_finops_ux": min(100.0, round(ai_proto, 2)),
        "resilience": min(100.0, round(resil, 2)),
        "packaging_docs": min(100.0, round(pack, 2)),
    }
    dimensions = {
        k: {"weight_pct": WEIGHTS[k], "score": dim_scores[k], "weighted": round(dim_scores[k] * WEIGHTS[k] / 100.0, 2)}
        for k in WEIGHTS
    }
    rqi_score = round(sum(d["weighted"] for d in dimensions.values()), 2)
    all_hard = all(bool(v.get("passed")) for v in hard_blockers.values()) and len(hard_blockers) == 7
    delta_ok = bool(delta_regression.get("passed"))
    grade = classify_grade(rqi_score, all_hard, delta_ok)

    return {
        "version": resolved_version,
        "evaluated_at": dt.datetime.now(dt.UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        "rqi_score": rqi_score,
        "grade": grade,
        "hard_blockers_passed": sum(1 for v in hard_blockers.values() if v.get("passed")),
        "hard_blockers_total": len(hard_blockers),
        "all_hard_blockers_passed": all_hard,
        "hard_blockers": dict(hard_blockers),
        "dimensions": dimensions,
        "delta_regression": dict(delta_regression),
        "metrics": dict(metrics),
    }


def build_baseline_payload(version: str, metrics: Mapping[str, Any]) -> Dict[str, Any]:
    return {
        "version": version,
        "cold_import_ms": float(metrics.get("cold_import_ms", 0.0)),
        "src_file_count": int(metrics.get("src_file_count", 0)),
        "src_total_loc": int(metrics.get("src_total_loc", 0)),
        "src_max_loc": int(metrics.get("src_max_loc", 0)),
        "max_loc_ceiling": 600,
        "max_cc_ceiling": int(metrics.get("max_cc_ceiling", 12)),
        "mutable_sc_refs": int(metrics.get("mutable_sc_refs", 0)),
        "pytest_count": int(metrics.get("pytest_count", 0)),
        "mcp_tool_count": int(metrics.get("mcp_tool_count", 0)),
        "mcp_progressive_bytes": int(metrics.get("mcp_progressive_bytes", 0)),
        "docbench_synthetic_passed": int(metrics.get("docbench_synthetic_passed", 0)),
        "docbench_synthetic_total": int(metrics.get("docbench_synthetic_total", 0)),
        "docbench_pass_rate": float(metrics.get("docbench_pass_rate", 0.0)),
        "rag_10k_numpy_p95_ms": float(metrics.get("rag_10k_numpy_p95_ms", 0.0)),
        "rag_vi_combined_mrr10": float(metrics.get("rag_vi_combined_mrr10", 0.0)),
        "rag_vi_combined_ndcg10": float(metrics.get("rag_vi_combined_ndcg10", 0.0)),
        "rag_vi_combined_recall10": float(metrics.get("rag_vi_combined_recall10", 0.0)),
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Evaluate KAS Release Quality Index (RQI) and Delta Regression.")
    ap.add_argument("--baseline", default="", help="Path to baseline JSON (e.g. benchmarks/baselines/v1.0.0.json)")
    ap.add_argument("--output", default="", help="Optional path to write RQI scorecard JSON")
    ap.add_argument("--quick", action="store_true", help="Skip full pytest run (still enforces zero-emoji and fast gates)")
    ap.add_argument("--write-baseline", default="", help="Optional path to write measured baseline metrics JSON")
    ap.add_argument("--allow-prerelease", action="store_true", help="Allow Grade B (>= 80.0) to exit 0 for pre-releases")
    ap.add_argument("--repo-root", default=str(REPO_ROOT), help="Repository root directory")
    args = ap.parse_args(list(argv) if argv is not None else None)

    root = Path(args.repo_root).expanduser().resolve()
    version = read_project_version(root)
    baseline: Optional[Dict[str, Any]] = None
    if args.baseline:
        bpath = Path(args.baseline)
        if not bpath.is_absolute():
            bpath = (root / bpath).resolve()
        baseline = json.loads(bpath.read_text(encoding="utf-8"))

    blockers, bench_metrics = run_hard_blockers(root, quick=bool(args.quick))
    metrics: Dict[str, Any] = {
        **collect_source_stats(root),
        **probe_mcp_surface(root),
        "cold_import_ms": measure_cold_import_ms(root),
        **bench_metrics,
    }
    delta = evaluate_delta_regression(metrics, baseline)
    scorecard = compute_rqi_scorecard(blockers, metrics, delta, repo_root=root, version=version)

    payload = json.dumps(scorecard, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        out_p = Path(args.output).expanduser().resolve()
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(payload, encoding="utf-8")
    if args.write_baseline:
        wb_p = Path(args.write_baseline).expanduser().resolve()
        wb_p.parent.mkdir(parents=True, exist_ok=True)
        wb_p.write_text(json.dumps(build_baseline_payload(version, metrics), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print(payload, end="")
    grade = scorecard["grade"]
    ok = grade in {"S", "A"} or (bool(args.allow_prerelease) and grade == "B")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())

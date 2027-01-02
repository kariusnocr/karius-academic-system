"""Regression tests for KAS v2.0.2 Wave 1C (CLI catalog, RQI evaluator, SSOT schema, and Website fixes)."""

from __future__ import annotations

import argparse
import importlib.util
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, Set

from karius_academic_system.ai import mcp_server as kas_mcp
from karius_academic_system.cli import main as cli_main
from karius_academic_system.cli.commands import brain_cmds, experience_cmds, studio_cmds, system_cmds, vault_cmds
from karius_academic_system.core import _plugin_cli
from karius_academic_system.ops import citations as ops_citations
from karius_academic_system.ops.file_studio_pkg import transforms as file_transforms
from karius_academic_system.studio import cli as studio_cli

REPO_ROOT = Path(__file__).resolve().parents[1]


def _load_script(rel_path: str, mod_name: str) -> Any:
    path = REPO_ROOT / rel_path
    spec = importlib.util.spec_from_file_location(mod_name, str(path))
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[mod_name] = mod
    spec.loader.exec_module(mod)
    return mod


def _extract_subparser_choices(parser: argparse.ArgumentParser) -> Set[str]:
    found: Set[str] = set()
    for action in parser._actions:
        choices = getattr(action, "choices", None)
        if isinstance(choices, dict):
            found.update(str(k) for k in choices)
        elif isinstance(choices, (list, tuple, set)):
            found.update(str(c) for c in choices)
    return found


def _capture_parser_choices(fn: Any) -> Set[str]:
    """Capture subcommands/choices from a CLI function that builds its parser inside `main()`."""
    captured: list[argparse.ArgumentParser] = []
    orig_parse = argparse.ArgumentParser.parse_args

    class _Stop(Exception):
        pass

    def _spy(self: argparse.ArgumentParser, *_a: Any, **_kw: Any) -> Any:
        captured.append(self)
        raise _Stop()

    argparse.ArgumentParser.parse_args = _spy  # type: ignore[method-assign]
    try:
        fn([])
    except _Stop:
        pass
    finally:
        argparse.ArgumentParser.parse_args = orig_parse  # type: ignore[method-assign]

    choices: Set[str] = set()
    for parser in captured:
        choices.update(_extract_subparser_choices(parser))
    return choices


def _real_subcommands_by_cmd() -> Dict[str, Set[str]]:
    connect_mod = _load_script("python_mcp_hub/connect.py", "_test_v202_connect_mod")
    studio_subs = _extract_subparser_choices(studio_cli.build_parser())
    return {
        "connect": _extract_subparser_choices(connect_mod._build_cli_parser()),
        "vault": _extract_subparser_choices(vault_cmds._build_vault_parser()),
        "auth": _capture_parser_choices(vault_cmds.cmd_auth),
        "sao-chep-di-chuyen": {"sao-chep", "di-chuyen", "tao-shortcut", "lo-kich-ban", "hoan-tac", "lich-su"},
        "undo": _capture_parser_choices(vault_cmds.cmd_undo),
        "db": _capture_parser_choices(vault_cmds.cmd_db),
        "tra-cuu": {"tim-kiem", "kiem-toan-tong-quan", "kiem-toan-quyen", "don-thu-muc-rong"},
        "rules": _extract_subparser_choices(studio_cmds._build_rules_parser()),
        "danh-muc": _capture_parser_choices(brain_cmds.cmd_danh_muc),
        "trich-dan": _capture_parser_choices(ops_citations.main),
        "smart-rules": _capture_parser_choices(studio_cmds.cmd_smart_rules),
        "so-hoa": set(studio_subs),
        "doc-tep": {"doc", "trich-xuat", "thong-ke"},
        "mcp": _extract_subparser_choices(kas_mcp._build_mcp_cli_parser()),
        "plugins": _capture_parser_choices(
            lambda argv: _plugin_cli.run_plugins_cli(
                argv,
                registry_getter=lambda: None,
                doctor_fn=lambda **_k: {},
                install_fn=lambda *_a, **_k: {},
            )
        ),
        "settings": _capture_parser_choices(system_cmds.cmd_settings),
        "logs": _capture_parser_choices(system_cmds.cmd_logs),
        "doctor": {"db-snapshot", "db-restore"},
        "file": _capture_parser_choices(file_transforms.main),
        "brain": {"stats", "graph", "daily", "rebuild", "systematize", "extract-triples", "sync-obsidian"},
        "studio": set(studio_subs),
        "dat-ten": _extract_subparser_choices(studio_cmds._build_naming_parser()),
        "experience": _extract_subparser_choices(experience_cmds._build_parser()),
    }


def test_c8_h14_export_website_catalog_split_loc_and_check_passes() -> None:
    export_py = REPO_ROOT / "scripts" / "export_website_catalog.py"
    data_py = REPO_ROOT / "scripts" / "_website_catalog_data.py"
    assert export_py.is_file()
    assert data_py.is_file()

    export_loc = len(export_py.read_text(encoding="utf-8").splitlines())
    data_loc = len(data_py.read_text(encoding="utf-8").splitlines())
    assert export_loc <= 480, f"export_website_catalog.py exceeded 480 LOC: {export_loc}"
    assert data_loc <= 480, f"_website_catalog_data.py exceeded 480 LOC: {data_loc}"

    proc = subprocess.run(
        [sys.executable, str(export_py), "--check"],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "[PASS]" in proc.stdout


def test_h14_every_cli_command_and_subcommand_matches_real_parsers() -> None:
    cli_data = json.loads((REPO_ROOT / "website" / "data" / "cli-commands.json").read_text(encoding="utf-8"))
    valid_top_cmds = set(cli_main._COMMAND_DISPATCH.keys()) | {"quy-trinh-nhanh", "bao-tri-dinh-ki"}
    real_subs = _real_subcommands_by_cmd()

    cmd_map: Dict[str, Dict[str, Any]] = {}
    for entry in cli_data["commands"]:
        cmd = str(entry["cmd"])
        cmd_map[cmd] = entry
        assert cmd in valid_top_cmds, f"Command `{cmd}` in cli-commands.json is not dispatched by cli/main.py"

        declared_subs = list(entry.get("subcommands") or [])
        if declared_subs:
            assert cmd in real_subs, f"Missing parser audit entry for subcommand-bearing command `{cmd}`"
            missing = [s for s in declared_subs if s not in real_subs[cmd]]
            assert not missing, f"Phantom subcommands in cli-commands.json for `kas {cmd}`: {missing}"

    for alias_name, target_cmd in cli_data["aliases"].items():
        assert alias_name in valid_top_cmds, f"Alias `{alias_name}` is not dispatched by cli/main.py"
        assert target_cmd in cmd_map, f"Alias `{alias_name}` targets missing catalog command `{target_cmd}`"

    # Specific v2.0.2 Wave 1C parity checks
    assert cmd_map["file"]["subcommands"] == [
        "open", "create", "write", "search", "replace", "diff", "format", "history", "restore", "convert"
    ]
    assert 'kas file open "GhiChu/tong-hop.md"' in cmd_map["file"]["example"]
    assert 'kas file history "GhiChu/tong-hop.md"' in cmd_map["file"]["example"]

    assert cmd_map["so-hoa"]["subcommands"] == cmd_map["studio"]["subcommands"]
    assert "kas so-hoa pipeline" in cmd_map["so-hoa"]["example"]

    assert cmd_map["dat-ten"]["subcommands"] == ["chuan", "thu", "danh-muc", "lo"]
    assert "catalog-profiles" not in cmd_map["dat-ten"]["subcommands"]
    assert "kas dat-ten thu" in cmd_map["dat-ten"]["example"]

    assert "catalog-profiles" in cmd_map["rules"]["subcommands"]
    assert "install" in cmd_map["plugins"]["subcommands"]
    assert cmd_map["danh-muc"]["subcommands"] == ["list", "create", "add", "remove", "sync-links"]
    assert "--thuc-thi" not in cmd_map["danh-muc-chuan"]["example"]
    assert "--plan" not in cmd_map["chuan-hoa"]["example"]
    assert "antigravity-fcc" not in cmd_map["mcp"]["syntax"]
    assert "(v2.0.0)" not in cmd_map["version"]["desc_vi"]
    assert "(v2.0.0)" not in cmd_map["version"]["desc_en"]

    # Verify representative updated examples parse cleanly on their real argparse parsers.
    naming_parser = studio_cmds._build_naming_parser()
    assert naming_parser.parse_args(["thu", "giao_trinh_triet_hoc_vnu.pdf"]).action == "thu"
    assert naming_parser.parse_args(["chuan", "--json"]).action == "chuan"
    assert naming_parser.parse_args(["danh-muc", "--profile", "iso_archival_v8", "--json"]).action == "danh-muc"
    assert studio_cli.build_parser().parse_args(
        ["pipeline", "./sach_scan.pdf", "--out-dir", "./outputs", "--formats", "docx,md"]
    ).cmd == "pipeline"


def test_m6_evaluate_release_cold_cap_and_zero_p95_scoring() -> None:
    eval_mod = _load_script("scripts/evaluate_release.py", "_test_v202_evaluate_release")

    base_metrics = {
        "cold_import_ms": 17.5,
        "docbench_pass_rate": 1.0,
        "rag_vi_combined_mrr10": 1.0,
        "src_max_loc": 580,
        "mutable_sc_refs": 0,
        "max_cc_ceiling": 12,
        "todo_count": 0,
        "mcp_tool_count": 54,
        "mcp_progressive_bytes": 3000,
        "rag_10k_numpy_p95_ms": 12.0,
    }
    sub_ms_baseline = {
        "version": "2.0.1",
        "cold_import_ms": 0.771,
        "docbench_pass_rate": 1.0,
        "rag_vi_combined_mrr10": 1.0,
    }

    # Sub-millisecond baseline (0.771ms) yields cold_cap = 18.0ms (never impossible 2.771ms).
    res_ok = eval_mod.evaluate_delta_regression(base_metrics, sub_ms_baseline)
    assert res_ok["passed"] is True
    assert res_ok["checks"]["cold_import_ms"]["max_allowed"] == 18.0

    # Exceeding cold_cap = 18.0ms fails.
    res_over_cap = eval_mod.evaluate_delta_regression({**base_metrics, "cold_import_ms": 18.5}, sub_ms_baseline)
    assert res_over_cap["passed"] is False
    assert res_over_cap["checks"]["cold_import_ms"]["passed"] is False

    # Higher baseline (22.0ms) caps strictly below 25.0ms.
    high_baseline = {**sub_ms_baseline, "cold_import_ms": 22.0}
    res_24 = eval_mod.evaluate_delta_regression({**base_metrics, "cold_import_ms": 24.9}, high_baseline)
    assert res_24["passed"] is True
    assert res_24["checks"]["cold_import_ms"]["max_allowed"] == 25.0
    res_25 = eval_mod.evaluate_delta_regression({**base_metrics, "cold_import_ms": 25.0}, high_baseline)
    assert res_25["passed"] is False
    assert res_25["checks"]["cold_import_ms"]["passed"] is False

    # Zero or negative rag_10k_numpy_p95_ms MUST NOT receive full 30.0 (or 20.0) performance points.
    blockers = {
        k: {"passed": True}
        for k in (
            "security_architecture_gate",
            "sbom_zero_copyleft",
            "website_catalog_parity",
            "ssot_compiler_and_validator",
            "docbench_synthetic",
            "rag_scale_bench",
            "zero_emoji_and_tests",
        )
    }
    card_valid = eval_mod.compute_rqi_scorecard(
        blockers, {**base_metrics, "cold_import_ms": 1.0, "rag_10k_numpy_p95_ms": 12.5}, res_ok, repo_root=REPO_ROOT
    )
    card_zero = eval_mod.compute_rqi_scorecard(
        blockers, {**base_metrics, "cold_import_ms": 1.0, "rag_10k_numpy_p95_ms": 0.0}, res_ok, repo_root=REPO_ROOT
    )
    assert card_valid["dimensions"]["performance"]["score"] == 100.0
    assert card_zero["dimensions"]["performance"]["score"] == 70.0


def test_m7_ssot_bootstrap_manifest_schema_contract_matches_v1_schemas(tmp_path: Path) -> None:
    snap_schema = json.loads(
        (REPO_ROOT / "digitizer_ssot" / "schemas" / "project-snapshot-manifest-v1.schema.json").read_text(encoding="utf-8")
    )
    evo_schema = json.loads(
        (REPO_ROOT / "digitizer_ssot" / "schemas" / "evolution-packet-v1.schema.json").read_text(encoding="utf-8")
    )
    assert snap_schema["properties"]["schema_version"]["const"] == "1.0.0"
    assert evo_schema["properties"]["schema_version"]["const"] == "1.0.0"

    boot = _load_script("digitizer_ssot/subprograms_core/kas_project_bootstrap.py", "_test_v202_boot")
    assert boot.CANONICAL_IR_VERSION == "2.0.0"
    proj = tmp_path / "proj"
    manifest = boot.create_source_code_snapshot(proj, project_id="p1", project_name="Test")
    packet = boot.emit_evolution_packet(
        proj, project_id="p1", delivery_channel="kas_cli", unit_count=1, source_chars=100, output_chars=100, fpr=1.0
    )
    assert manifest["schema_version"] == "1.0.0"
    assert manifest["kas_ssot_version"] == boot.SSOT_VERSION
    assert packet["schema_version"] == "1.0.0"
    assert packet["kas_ssot_version"] == boot.SSOT_VERSION


def test_m8_releases_js_and_download_html_version_agnostic_asset_matching() -> None:
    dl_html = (REPO_ROOT / "website" / "download.html").read_text(encoding="utf-8")
    for kind in ('data-asset-kind="ssot-compact"', 'data-asset-kind="ssot-advanced"', 'data-asset-kind="sha256sums"'):
        assert kind in dl_html, f"download.html missing {kind}"

    rel_js = (REPO_ROOT / "website" / "js" / "releases.js").read_text(encoding="utf-8")
    assert "resolveReleaseAsset" in rel_js
    assert "data-asset-kind" in rel_js
    assert "`SHA256SUMS-${release.tag_name}.txt`" in rel_js

    node_bin = shutil.which("node")
    if node_bin:
        js_url = (REPO_ROOT / "website" / "js" / "releases.js").resolve().as_uri()
        script = (
            f"import {{ resolveReleaseAsset }} from {json.dumps(js_url)};\n"
            "const rel = {\n"
            "  tag_name: 'v2.2.0',\n"
            "  assets: [\n"
            "    { name: 'kas-digitizer-compact-v2.2.0.zip', browser_download_url: 'https://example.test/compact-2.2.0.zip' },\n"
            "    { name: 'kas-digitizer-advanced-v2.2.0.zip', browser_download_url: 'https://example.test/adv-2.2.0.zip' },\n"
            "    { name: 'SHA256SUMS-v2.2.0.txt', browser_download_url: 'https://example.test/SHA256SUMS-v2.2.0.txt' },\n"
            "  ],\n"
            "};\n"
            "const a1 = resolveReleaseAsset(rel, 'kas-digitizer-compact-v2.0.1.zip', 'ssot-compact');\n"
            "const a2 = resolveReleaseAsset(rel, 'SHA256SUMS-v2.0.1.txt', 'sha256sums');\n"
            "const a3 = resolveReleaseAsset(rel, 'unrelated-stale-name.zip', 'ssot-advanced');\n"
            "console.log(JSON.stringify({ a1: a1?.name, a2: a2?.name, a3: a3?.name }));\n"
        )
        proc = subprocess.run([node_bin, "--input-type=module", "-e", script], capture_output=True, text=True, check=False)
        assert proc.returncode == 0, proc.stderr
        parsed = json.loads(proc.stdout.strip())
        assert parsed == {
            "a1": "kas-digitizer-compact-v2.2.0.zip",
            "a2": "SHA256SUMS-v2.2.0.txt",
            "a3": "kas-digitizer-advanced-v2.2.0.zip",
        }


def test_m9_l2_l3_nav_breakpoint_backdrop_i18n_and_mcp_tab_focus() -> None:
    nav_js = (REPO_ROOT / "website" / "js" / "nav.js").read_text(encoding="utf-8")
    assert "window.innerWidth > 820" in nav_js
    assert "window.innerWidth > 860" not in nav_js

    style_css = (REPO_ROOT / "website" / "css" / "style.css").read_text(encoding="utf-8")
    assert "@media (max-width: 820px)" in style_css
    assert re.search(r"\.nav-backdrop\s*\{[^}]*position:\s*fixed", style_css, re.DOTALL)
    assert re.search(r"\.nav-backdrop\.is-open\s*\{[^}]*pointer-events:\s*auto", style_css, re.DOTALL)

    i18n_js = (REPO_ROOT / "website" / "js" / "i18n.js").read_text(encoding="utf-8")
    assert "KAS v2.0.0" not in i18n_js.splitlines()[:5]

    mcp_js = (REPO_ROOT / "website" / "js" / "mcp-config.js").read_text(encoding="utf-8")
    assert "KAS v2.0.0" not in mcp_js.splitlines()[:5]
    assert "btn.focus()" in mcp_js
    assert "btn.tabIndex" in mcp_js
    assert "ArrowRight" in mcp_js
    assert "ArrowLeft" in mcp_js

    node_bin = shutil.which("node")
    if node_bin:
        for rel_js in ("website/js/releases.js", "website/js/nav.js", "website/js/mcp-config.js", "website/js/i18n.js"):
            proc = subprocess.run([node_bin, "--check", str(REPO_ROOT / rel_js)], capture_output=True, text=True, check=False)
            assert proc.returncode == 0, f"node --check failed for {rel_js}: {proc.stderr}"

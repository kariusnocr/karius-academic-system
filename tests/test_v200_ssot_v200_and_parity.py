"""Wave 2 Verification Suite: Digitizer SSOT v2.0.0 (Canonical IR 2.0.0), Ratchets & KAS v2.0.0 Parity."""

from __future__ import annotations

import importlib.util
import json
import pathlib
import re
import subprocess
import sys
import tomllib
import zipfile
from typing import Any

from karius_academic_system import __version__

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]


def _load_module(rel_path: str, mod_name: str) -> Any:
    path = REPO_ROOT / rel_path
    spec = importlib.util.spec_from_file_location(mod_name, str(path))
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[mod_name] = mod
    spec.loader.exec_module(mod)
    return mod


def test_canonical_ir_v200_schema_additive_fields_and_backward_compat() -> None:
    schemas_dir = REPO_ROOT / "digitizer_ssot" / "schemas"
    ir20_path = schemas_dir / "digitizer-ir-v2.0.schema.json"
    assert ir20_path.is_file()

    ir20 = json.loads(ir20_path.read_text(encoding="utf-8"))
    assert ir20["$id"] == "urn:kas:digitizer-studio:canonical-ir:2.0.0"
    assert set(ir20["properties"]["ir_version"]["enum"]) == {
        "2.0.0",
        "1.2.0",
        "1.1.0",
        "1.0.0",
        "2.3.0",
        "2.2.0",
    }

    # Verify mcp_apps_sidecars additive contract
    sidecars_prop = ir20["properties"]["mcp_apps_sidecars"]
    assert sidecars_prop["type"] == "array"
    sidecar_item = sidecars_prop["items"]
    assert {"app_uri", "app_id", "title", "mime_type", "read_only", "csp_verified", "wcag_aa_verified", "source"} <= set(
        sidecar_item["properties"].keys()
    )
    assert sidecar_item["properties"]["read_only"]["const"] is True

    # Verify schema_v2_meta and plugin_api_v22_hooks additive contracts
    assert "schema_v2_meta" in ir20["properties"]
    assert {"schema_version", "retired_legacy_tables_dropped", "upgraded_from_v1", "wal_mode"} <= set(
        ir20["properties"]["schema_v2_meta"]["properties"].keys()
    )
    assert "plugin_api_v22_hooks" in ir20["properties"]
    assert {"api_spec", "hooks_count", "hooks", "registered_mcp_apps"} <= set(
        ir20["properties"]["plugin_api_v22_hooks"]["properties"].keys()
    )

    # All legacy schemas retained for 100% backward compatibility
    for legacy in (
        "digitizer-ir-v1.2.schema.json",
        "digitizer-ir-v1.1.schema.json",
        "digitizer-ir-v1.0.schema.json",
        "digitizer-ir-v2.3.schema.json",
        "digitizer-ir-v2.2.schema.json",
    ):
        assert (schemas_dir / legacy).is_file(), f"Missing retained legacy schema {legacy}"


def test_digitizer_ssot_v200_deterministic_compiler_and_validator(tmp_path: pathlib.Path) -> None:
    ssot_root = REPO_ROOT / "digitizer_ssot"
    expected_ssot = (ssot_root / "VERSION").read_text(encoding="utf-8").strip()
    assert re.fullmatch(r"2\.0\.\d+", expected_ssot)
    assert (ssot_root / "editions" / "compact" / "VERSION").read_text(encoding="utf-8").strip() == expected_ssot

    adv_manifest = json.loads((ssot_root / "editions" / "advanced" / "manifest.json").read_text(encoding="utf-8"))
    cmp_manifest = json.loads((ssot_root / "editions" / "compact" / "manifest.json").read_text(encoding="utf-8"))
    assert adv_manifest["version"] == expected_ssot
    assert adv_manifest["schema"]["version"] == "2.0.0"
    assert adv_manifest["schema"]["path"] == "schemas/digitizer-ir-v2.0.schema.json"
    assert "2.0.0" in adv_manifest["release_notes"]
    assert expected_ssot in adv_manifest["release_notes"]
    assert cmp_manifest["version"] == expected_ssot
    assert cmp_manifest["architecture"]["canonical_ir_compatibility"] == "2.0.0"
    assert len(cmp_manifest["specialist_skills"]) == 8
    assert len(adv_manifest["specialist_skills"]) == 23

    boot = _load_module("digitizer_ssot/subprograms_core/kas_project_bootstrap.py", "kas_boot_v200_parity")
    compiler = _load_module("digitizer_ssot/compiler/kas_dist_compiler.py", "kas_compiler_v200_parity")
    assert expected_ssot == boot.SSOT_VERSION
    assert boot.CANONICAL_IR_VERSION == "2.0.0"
    assert expected_ssot == compiler.SSOT_VERSION
    assert compiler.CANONICAL_IR_VERSION == "2.0.0"

    out_a = tmp_path / "build_a"
    out_b = tmp_path / "build_b"
    sum_a = compiler.compile_all_channels(out_a, verify=True)
    sum_b = compiler.compile_all_channels(out_b, verify=True)
    assert sum_a == sum_b
    assert sum_a["ssot_version"] == expected_ssot
    assert sum_a["ir_version"] == "2.0.0"
    assert sum_a["license"] == "Apache-2.0"
    assert sum_a["channels_compiled"] == 4
    assert sum_a["verified"] is True

    starter_zip = out_a / sum_a["artifacts"]["channel4_starter_bundle_zip"]["path"]
    with zipfile.ZipFile(starter_zip, "r") as zf:
        znames = set(zf.namelist())
        assert "schemas/digitizer-ir-v2.0.schema.json" in znames
        assert "schemas/digitizer-ir-v1.2.schema.json" in znames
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


def test_loc600_and_cc12_ratchet_enforced_across_src() -> None:
    pyproject = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert pyproject["tool"]["ruff"]["lint"]["mccabe"]["max-complexity"] == 12
    pkg_data = pyproject["tool"]["setuptools"]["package-data"]["karius_academic_system"]
    assert "ai/mcp_apps/*.html" in pkg_data
    assert "ai/mcp_apps/*.js" in pkg_data

    gate = _load_module("scripts/verify_security_gate.py", "kas_gate_v200_parity")
    assert gate.DEFAULT_MAX_LOC == 600
    assert gate.DEFAULT_MAX_CC == 12
    assert gate.check_file_loc_ceiling(REPO_ROOT) == []
    assert gate.check_mccabe_ceiling(REPO_ROOT) == []

    offenders = [
        f"{p.relative_to(REPO_ROOT).as_posix()} ({loc} LOC)"
        for p in sorted((REPO_ROOT / "src").rglob("*.py"))
        if (loc := len(p.read_text(encoding="utf-8", errors="ignore").splitlines())) > 600
    ]
    assert offenders == [], f"Files exceeding 600 LOC: {offenders}"


def test_kas_v200_version_parity_across_core_plugins_website_and_workflows() -> None:
    root_pyproject = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    expected = str(root_pyproject["project"]["version"])
    assert expected == "2.0.2"
    assert __version__ == expected
    assert (REPO_ROOT / "digitizer_ssot" / "VERSION").read_text(encoding="utf-8").strip() == expected

    for plugin_dir, pkg_name in (
        ("kas-plugin-cloud-backends", "kas_plugin_cloud_backends"),
        ("kas-plugin-publishers", "kas_plugin_publishers"),
    ):
        p_root = REPO_ROOT / "plugins" / plugin_dir
        p_toml = tomllib.loads((p_root / "pyproject.toml").read_text(encoding="utf-8"))
        assert p_toml["project"]["version"] == expected
        assert f"karius-academic-system>={expected}" in p_toml["project"]["dependencies"]

        init_txt = (p_root / pkg_name / "__init__.py").read_text(encoding="utf-8")
        assert re.search(rf'^__version__\s*=\s*"{re.escape(expected)}"', init_txt, re.MULTILINE)
        plugin_txt = (p_root / pkg_name / "plugin.py").read_text(encoding="utf-8")
        assert f'version: str = "{expected}"' in plugin_txt

    # Website parity (including 4 MCP Apps resources & Plugin API v2.2 Community Catalog)
    web = REPO_ROOT / "website"
    rel_fb = json.loads((web / "data" / "release-fallback.json").read_text(encoding="utf-8"))
    assert rel_fb["tag_name"] == f"v{expected}"
    assert len(rel_fb["assets"]) == 10

    cli_cat = json.loads((web / "data" / "cli-commands.json").read_text(encoding="utf-8"))
    assert cli_cat["version"] == expected

    mcp_cat = json.loads((web / "data" / "mcp-tools.json").read_text(encoding="utf-8"))
    assert mcp_cat["server_info"]["version"] == expected
    assert len(mcp_cat["resources"]) == 11
    res_uris = {r["uri"] for r in mcp_cat["resources"]}
    for app_uri in (
        "ui://kas/kg-explorer.html",
        "ui://kas/bilingual-reviewer.html",
        "ui://kas/formula-qa.html",
        "ui://kas/vault-table.html",
    ):
        assert app_uri in res_uris

    for html_name in ("index.html", "download.html", "docs.html", "changelog.html"):
        assert f"v{expected}" in (web / html_name).read_text(encoding="utf-8")
    docs_html = (web / "docs.html").read_text(encoding="utf-8")
    assert "pluginCatalogTable" in docs_html
    assert "register_mcp_apps" in docs_html
    assert f"v{expected}" in (web / "assets" / "og-card.svg").read_text(encoding="utf-8")

    # Workflows parity
    ci_txt = (REPO_ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert f"KAS v{expected}" in ci_txt
    assert f"SSOT v{expected}" in ci_txt
    assert "sidecar_bridge.js" in ci_txt

    rel_wf = (REPO_ROOT / ".github" / "workflows" / "release-ai-hub.yml").read_text(encoding="utf-8")
    assert f"v{expected}" in rel_wf
    assert "benchmarks/baselines/v2.0.1.json" in rel_wf

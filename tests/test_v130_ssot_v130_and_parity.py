"""Wave 2B Verification Suite: Digitizer SSOT v1.3.0 (Canonical IR 1.2.0) & KAS v1.3.0 Parity."""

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


def test_canonical_ir_v120_schema_additive_fields_and_backward_compat() -> None:
    schemas_dir = REPO_ROOT / "digitizer_ssot" / "schemas"
    ir12_path = schemas_dir / "digitizer-ir-v1.2.schema.json"
    assert ir12_path.is_file()

    ir12 = json.loads(ir12_path.read_text(encoding="utf-8"))
    assert ir12["$id"] == "urn:kas:digitizer-studio:canonical-ir:1.2.0"
    assert set(ir12["properties"]["ir_version"]["enum"]) == {"1.2.0", "1.1.0", "1.0.0", "2.3.0", "2.2.0"}

    # Verify extracted_triples additive contract
    triples_prop = ir12["properties"]["extracted_triples"]
    assert triples_prop["type"] == "array"
    triple_item = triples_prop["items"]
    expected_triple_fields = {
        "head_entity",
        "head_type",
        "relation",
        "tail_entity",
        "tail_type",
        "confidence",
        "doc_uid",
        "chunk_id",
    }
    assert expected_triple_fields <= set(triple_item["properties"].keys())

    # Verify ro_crate_manifest and merkle_hlc_meta additive contracts
    assert "ro_crate_manifest" in ir12["properties"]
    assert "merkle_hlc_meta" in ir12["properties"]
    assert {"crate_version", "metadata_file", "manifest_sha256_file"} <= set(
        ir12["properties"]["ro_crate_manifest"]["properties"].keys()
    )
    assert {"scope", "merkle_root", "hlc_pt_ms", "hlc_counter", "hlc_node_id", "is_poisoned_flag"} <= set(
        ir12["properties"]["merkle_hlc_meta"]["properties"].keys()
    )

    # All legacy schemas retained for 100% backward compatibility
    for legacy in (
        "digitizer-ir-v1.1.schema.json",
        "digitizer-ir-v1.0.schema.json",
        "digitizer-ir-v2.3.schema.json",
        "digitizer-ir-v2.2.schema.json",
    ):
        assert (schemas_dir / legacy).is_file(), f"Missing retained legacy schema {legacy}"


def test_digitizer_ssot_v130_deterministic_compiler_and_validator(tmp_path: pathlib.Path) -> None:
    ssot_root = REPO_ROOT / "digitizer_ssot"
    ssot_ver = (ssot_root / "VERSION").read_text(encoding="utf-8").strip()
    assert ssot_ver
    assert (ssot_root / "editions" / "compact" / "VERSION").read_text(encoding="utf-8").strip() == ssot_ver

    adv_manifest = json.loads((ssot_root / "editions" / "advanced" / "manifest.json").read_text(encoding="utf-8"))
    cmp_manifest = json.loads((ssot_root / "editions" / "compact" / "manifest.json").read_text(encoding="utf-8"))
    assert adv_manifest["version"] == ssot_ver
    assert adv_manifest["schema"]["version"] == "2.0.0"
    assert adv_manifest["schema"]["path"] == "schemas/digitizer-ir-v2.0.schema.json"
    assert "1.3.0" in adv_manifest["release_notes"]
    assert "2.0.0" in adv_manifest["release_notes"]
    assert ssot_ver in adv_manifest["release_notes"]
    assert cmp_manifest["version"] == ssot_ver
    assert cmp_manifest["architecture"]["canonical_ir_compatibility"] == "2.0.0"
    assert len(cmp_manifest["specialist_skills"]) == 8
    assert len(adv_manifest["specialist_skills"]) == 23

    boot = _load_module("digitizer_ssot/subprograms_core/kas_project_bootstrap.py", "kas_boot_v130_test")
    compiler = _load_module("digitizer_ssot/compiler/kas_dist_compiler.py", "kas_compiler_v130_test")
    assert ssot_ver == boot.SSOT_VERSION
    assert boot.CANONICAL_IR_VERSION == "2.0.0"
    assert ssot_ver == compiler.SSOT_VERSION
    assert compiler.CANONICAL_IR_VERSION == "2.0.0"

    out_a = tmp_path / "build_a"
    out_b = tmp_path / "build_b"
    sum_a = compiler.compile_all_channels(out_a, verify=True)
    sum_b = compiler.compile_all_channels(out_b, verify=True)
    assert sum_a == sum_b
    assert sum_a["ssot_version"] == ssot_ver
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


def test_kas_v130_version_parity_across_core_plugins_website_and_workflows() -> None:
    root_pyproject = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    expected = str(root_pyproject["project"]["version"])
    assert re.fullmatch(r"2\.0\.\d+", expected)
    assert __version__ == expected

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

    # Website parity
    web = REPO_ROOT / "website"
    rel_fb = json.loads((web / "data" / "release-fallback.json").read_text(encoding="utf-8"))
    assert rel_fb["tag_name"] == f"v{expected}"
    assert len(rel_fb["assets"]) == 10

    cli_cat = json.loads((web / "data" / "cli-commands.json").read_text(encoding="utf-8"))
    assert cli_cat["version"] == expected
    cmds_by_name = {c["cmd"]: c for c in cli_cat["commands"]}
    assert "sync-merkle" in cmds_by_name["vault"]["subcommands"]
    assert "export-archive" in cmds_by_name["vault"]["subcommands"]
    assert "extract-triples" in cmds_by_name["brain"]["subcommands"]
    assert "sync-obsidian" in cmds_by_name["brain"]["subcommands"]
    assert "experience" in cmds_by_name
    assert "bench-evo" in cmds_by_name["experience"]["subcommands"]

    mcp_cat = json.loads((web / "data" / "mcp-tools.json").read_text(encoding="utf-8"))
    assert mcp_cat["server_info"]["version"] == expected

    for html_name in ("index.html", "download.html", "docs.html", "changelog.html"):
        assert f"v{expected}" in (web / html_name).read_text(encoding="utf-8")
    assert f"v{expected}" in (web / "assets" / "og-card.svg").read_text(encoding="utf-8")

    # Workflows parity
    ci_txt = (REPO_ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert f"KAS v{expected}" in ci_txt
    assert f"SSOT v{expected}" in ci_txt
    assert "benchmarks/evo_memory_bench.py" in ci_txt

    rel_wf = (REPO_ROOT / ".github" / "workflows" / "release-ai-hub.yml").read_text(encoding="utf-8")
    assert f"v{expected}" in rel_wf
    assert "benchmarks/baselines/v2.0.0.json" in rel_wf

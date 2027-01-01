"""Comprehensive tests for KAS v2.0.0 automation scripts, security/parity gate, and modernized docs."""

from __future__ import annotations

import importlib.util
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = REPO_ROOT / "scripts"
DOCS_DIR = REPO_ROOT / "docs"


def _load_script(name: str) -> Any:
    path = SCRIPTS_DIR / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"kas_script_{name}", str(path))
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _build_isolated_repo_copy(tmp_path: Path) -> Path:
    """Create an isolated repo tree with real metadata and website JSON catalogs for safe write/gate testing."""
    repo = tmp_path / "repo"
    (repo / "src" / "karius_academic_system" / "cli").mkdir(parents=True)
    (repo / "website" / "data").mkdir(parents=True)
    (repo / "digitizer_ssot").mkdir(parents=True)
    (repo / "python_mcp_hub").mkdir(parents=True)
    (repo / "plugins").mkdir(parents=True)

    for rel in (
        "pyproject.toml",
        "LICENSE",
        "THIRD_PARTY_NOTICES.md",
        "digitizer_ssot/LICENSE",
        "digitizer_ssot/LICENSE-NOTICE.md",
        "digitizer_ssot/VERSION",
        "src/karius_academic_system/__init__.py",
        "src/karius_academic_system/cli/main.py",
        "python_mcp_hub/server.py",
        "website/data/cli-commands.json",
        "website/data/mcp-tools.json",
    ):
        src = REPO_ROOT / rel
        dst = repo / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)

    for ptoml in (REPO_ROOT / "plugins").glob("*/pyproject.toml"):
        rel = ptoml.relative_to(REPO_ROOT)
        dst = repo / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ptoml, dst)

    return repo


# ---------------------------------------------------------------------------
# A. scripts/export_website_catalog.py
# ---------------------------------------------------------------------------


def test_export_website_catalog_detects_drift_and_syncs_cleanly(tmp_path: Path) -> None:
    exporter = _load_script("export_website_catalog")
    repo = _build_isolated_repo_copy(tmp_path)

    # Inject retired `digitizer.cli` and `sync_android` drift into isolated copy so --check deterministically detects it.
    cli_path_init = repo / "website" / "data" / "cli-commands.json"
    drifted_cli = json.loads(cli_path_init.read_text(encoding="utf-8"))
    for ep in drifted_cli.get("entrypoints", []):
        if ep.get("name") == "kas-digitizer":
            ep["target"] = "karius_academic_system.digitizer.cli:main"
    drifted_cli.setdefault("categories", []).append(
        {"id": "sync_android", "label_vi": "Sync Android", "label_en": "Sync Android"}
    )
    cli_path_init.write_text(json.dumps(drifted_cli, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    rc_before, diffs_before = exporter.check_or_write_catalogs(repo, write=False)
    assert rc_before == 1
    assert diffs_before, "Expected catalog drift before --write"

    # Run --write atomically on isolated repo.
    rc_write = exporter.main(["--write", "--repo-root", str(repo)])
    assert rc_write == 0

    # Follow-up --check must pass with exit code 0.
    rc_after = exporter.main(["--check", "--repo-root", str(repo)])
    assert rc_after == 0

    # Inspect synchronized cli-commands.json
    cli_path = repo / "website" / "data" / "cli-commands.json"
    cli_raw = cli_path.read_text(encoding="utf-8")
    cli_data = json.loads(cli_raw)
    expected_ver = exporter.read_pyproject(repo)["project"]["version"]

    assert cli_data["version"] == expected_ver
    assert "karius_academic_system.digitizer.cli" not in cli_raw
    assert "sync_android" not in cli_raw
    assert "PC <-> Android Wi-Fi LAN" not in cli_raw
    assert "PC ↔ Android Wi-Fi LAN" not in cli_raw

    ep_map = {e["name"]: e["target"] for e in cli_data["entrypoints"]}
    assert ep_map["kas-digitizer"] == "karius_academic_system.studio.cli:main"
    assert ep_map["kas-studio"] == "karius_academic_system.studio.cli:main"
    assert ep_map["kas"] == "karius_academic_system.cli.main:main"

    cmd_by_name = {c["cmd"]: c for c in cli_data["commands"]}
    assert cli_data["total_canonical"] == len(cli_data["commands"])
    assert cli_data["total_aliases"] == len(cli_data["aliases"])
    for retired in ("setup", "update", "uninstall", "shell", "android", "ui", "desktop"):
        assert retired not in cmd_by_name

    studio_subs = set(cmd_by_name["studio"]["subcommands"])
    for required_sub in ("web", "universal"):
        assert required_sub in studio_subs

    # Bilingual VI/EN descriptions must be preserved on commands and categories.
    for cmd in cli_data["commands"]:
        assert cmd.get("desc_vi")
        assert cmd.get("desc_en")
    for cat in cli_data["categories"]:
        assert cat["id"] != "sync_android"
        assert cat.get("label_vi")
        assert cat.get("label_en")

    # Inspect synchronized mcp-tools.json
    mcp_data = json.loads((repo / "website" / "data" / "mcp-tools.json").read_text(encoding="utf-8"))
    assert mcp_data["server_info"]["version"] == expected_ver
    assert len(mcp_data["tools"]) == 54
    assert len(mcp_data["resources"]) == 11
    assert len(mcp_data["resource_templates"]) == 5
    assert any("kas://experience/context" in str(rt.get("uriTemplate", "")) for rt in mcp_data["resource_templates"])
    assert len(mcp_data["prompts"]) == 6
    assert mcp_data["policy_note"]["default_policy"] == "read_only"
    assert "full_local" in mcp_data["policy_note"]["opt_in_policies"]

    for client in ("antigravity", "codex", "claude_code", "claude_desktop", "cursor", "gemini_cli", "windsurf"):
        assert client in mcp_data["client_configs"]
    assert mcp_data["client_configs"]["antigravity"]["config"]["mcpServers"]["karius-academic-system"]["env"]["KAS_MCP_POLICY"] == "read_only"
    assert 'KAS_MCP_POLICY = "read_only"' in mcp_data["client_configs"]["codex"]["raw"]


def test_export_website_catalog_fails_on_init_version_mismatch(tmp_path: Path) -> None:
    exporter = _load_script("export_website_catalog")
    repo = _build_isolated_repo_copy(tmp_path)
    init_file = repo / "src" / "karius_academic_system" / "__init__.py"
    init_file.write_text('__version__ = "9.9.9"\n', encoding="utf-8")

    rc, msgs = exporter.check_or_write_catalogs(repo, write=False)
    assert rc == 1
    assert any("Version mismatch" in m for m in msgs)


# ---------------------------------------------------------------------------
# B. scripts/generate_sbom.py
# ---------------------------------------------------------------------------


def test_generate_sbom_produces_valid_cyclonedx_15_and_verifies_zero_copyleft(tmp_path: Path) -> None:
    sbom_mod = _load_script("generate_sbom")
    out_file = tmp_path / "kas-sbom.cdx.json"

    proc_verify = subprocess.run(
        [sys.executable, str(SCRIPTS_DIR / "generate_sbom.py"), "--verify-only"],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc_verify.returncode == 0, proc_verify.stderr or proc_verify.stdout
    assert "[PASS]" in proc_verify.stdout

    rc = sbom_mod.main(["--output", str(out_file), "--repo-root", str(REPO_ROOT)])
    assert rc == 0
    assert out_file.is_file()

    sbom = json.loads(out_file.read_text(encoding="utf-8"))
    assert sbom["bomFormat"] == "CycloneDX"
    assert sbom["specVersion"] == "1.5"
    assert sbom["serialNumber"].startswith("urn:uuid:")
    assert sbom["metadata"]["component"]["name"] == "karius-academic-system"

    comp_names = {c["name"] for c in sbom["components"]}
    for expected in (
        "karius-academic-system",
        "kas-digitizer-ssot",
        "kas-plugin-cloud-backends",
        "kas-plugin-publishers",
        "openpyxl",
        "pillow",
        "pypdfium2",
    ):
        assert expected in comp_names, f"Missing expected SBOM component: {expected}"

    ssot_comp = next(c for c in sbom["components"] if c["name"] == "kas-digitizer-ssot")
    assert ssot_comp["licenses"] == [{"license": {"id": "Apache-2.0"}}]
    assert sbom["dependencies"]


@pytest.mark.parametrize(
    ("target_rel", "injected_line", "expected_marker"),
    [
        ("pyproject.toml", '  "pymupdf>=1.24.0",\n', "pymupdf"),
        ("plugins/kas-plugin-publishers/pyproject.toml", '  "pymupdf>=1.24.0",\n', "pymupdf"),
        ("plugins/kas-plugin-publishers/pyproject.toml", 'license = "AGPL-3.0-only"\n', "AGPL"),
        ("plugins/kas-plugin-cloud-backends/pyproject.toml", 'license = "GPL-3.0-or-later"\n', "GPL"),
    ],
)
def test_generate_sbom_blocks_strong_copyleft_and_pymupdf(
    tmp_path: Path,
    target_rel: str,
    injected_line: str,
    expected_marker: str,
) -> None:
    sbom_mod = _load_script("generate_sbom")
    repo = _build_isolated_repo_copy(tmp_path)
    target = repo / target_rel
    raw = target.read_text(encoding="utf-8")

    if "license =" in injected_line:
        raw = raw.replace("[project]\n", f"[project]\n{injected_line}", 1)
    else:
        raw = raw.replace("dependencies = [\n", f"dependencies = [\n{injected_line}", 1)
    target.write_text(raw, encoding="utf-8")

    _, errors = sbom_mod.build_sbom(repo)
    assert errors, f"Expected license compliance failure for {target_rel}"
    assert any(expected_marker.lower() in e.lower() for e in errors), errors

    rc = sbom_mod.main(["--verify-only", "--repo-root", str(repo)])
    assert rc == 1


# ---------------------------------------------------------------------------
# C. scripts/verify_security_gate.py
# ---------------------------------------------------------------------------


def test_security_gate_reads_dynamic_version_and_passes_on_synced_repo(tmp_path: Path) -> None:
    exporter = _load_script("export_website_catalog")
    gate = _load_script("verify_security_gate")

    gate_src = (SCRIPTS_DIR / "verify_security_gate.py").read_text(encoding="utf-8")
    assert "v1.2.0" not in gate_src, "verify_security_gate.py must not hardcode v1.2.0"

    repo = _build_isolated_repo_copy(tmp_path)
    # Historical records containing retired names MUST NOT trigger parity errors.
    (repo / "docs" / "plans").mkdir(parents=True)
    (repo / "docs" / "adr").mkdir(parents=True)
    (repo / "tests").mkdir(parents=True)
    (repo / "docs" / "plans" / "archive.md").write_text("legacy sync_android karius_academic_system.digitizer.cli\n", encoding="utf-8")
    (repo / "docs" / "adr" / "ADR-001.md").write_text("historical sync_android\n", encoding="utf-8")
    (repo / "CHANGELOG.md").write_text("Removed karius_academic_system.digitizer.cli and sync_android.\n", encoding="utf-8")
    (repo / "tests" / "test_hist.py").write_text("# karius_academic_system.digitizer.cli\n", encoding="utf-8")

    # Inject retired refs into isolated active cli-commands.json to verify parity gate catches them.
    cli_path_init = repo / "website" / "data" / "cli-commands.json"
    drifted_cli = json.loads(cli_path_init.read_text(encoding="utf-8"))
    for ep in drifted_cli.get("entrypoints", []):
        if ep.get("name") == "kas-digitizer":
            ep["target"] = "karius_academic_system.digitizer.cli:main"
    drifted_cli.setdefault("categories", []).append(
        {"id": "sync_android", "label_vi": "Sync Android", "label_en": "Sync Android"}
    )
    cli_path_init.write_text(json.dumps(drifted_cli, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    rc_before, errors_before, _ = gate.run_gate(repo, check_parity=True)
    assert rc_before == 1
    assert any("karius_academic_system.digitizer.cli" in e for e in errors_before)
    assert any("sync_android" in e for e in errors_before)

    # Synchronize website catalogs -> full gate (including parity) must pass 100%.
    assert exporter.main(["--write", "--repo-root", str(repo)]) == 0
    rc_after, errors_after, summary = gate.run_gate(repo, check_parity=True)
    assert rc_after == 0, errors_after
    expected_ver = gate.read_pyproject_version(repo)
    assert f"KAS v{expected_ver}" in summary
    assert "[PASS]" in summary


def test_security_gate_parity_blocks_version_drift_across_canonical_files(tmp_path: Path) -> None:
    exporter = _load_script("export_website_catalog")
    gate = _load_script("verify_security_gate")
    repo = _build_isolated_repo_copy(tmp_path)
    assert exporter.main(["--write", "--repo-root", str(repo)]) == 0

    # Drift 1: website/data/mcp-tools.json version mismatch
    mcp_path = repo / "website" / "data" / "mcp-tools.json"
    mcp = json.loads(mcp_path.read_text(encoding="utf-8"))
    mcp["server_info"]["version"] = "0.0.1"
    mcp_path.write_text(json.dumps(mcp, indent=2), encoding="utf-8")
    errs = gate.check_version_and_contract_parity(repo)
    assert any("mcp-tools.json" in e for e in errs)

    # Drift 2: website/data/cli-commands.json version mismatch & banned reference
    cli_path = repo / "website" / "data" / "cli-commands.json"
    cli = json.loads(cli_path.read_text(encoding="utf-8"))
    cli["version"] = "0.0.2"
    cli["entrypoints"][0]["target"] = "karius_academic_system.digitizer.cli:main"
    cli_path.write_text(json.dumps(cli, indent=2), encoding="utf-8")
    errs = gate.check_version_and_contract_parity(repo)
    assert any("cli-commands.json::version" in e for e in errs)
    assert any("karius_academic_system.digitizer.cli" in e for e in errs)


# ---------------------------------------------------------------------------
# D. Core Documentation Modernization (zero emojis + valid links + key sections)
# ---------------------------------------------------------------------------

EMOJI_RE = re.compile(
    "["
    "\U0001f300-\U0001faff"
    "\u2600-\u27bf"
    "\ufe0f"
    "]+",
    flags=re.UNICODE,
)
MD_LINK_RE = re.compile(r"\[[^\]]+\]\(([^)]+)\)")


@pytest.mark.parametrize(
    "doc_rel",
    [
        "docs/USER_GUIDE.md",
        "docs/DEVELOPER_GUIDE.md",
        "docs/architecture/KAS_ARCHITECTURE.md",
    ],
)
def test_modernized_docs_have_zero_emojis_and_valid_relative_links(doc_rel: str) -> None:
    doc_path = REPO_ROOT / doc_rel
    assert doc_path.is_file(), f"Missing modernized doc: {doc_rel}"
    text = doc_path.read_text(encoding="utf-8")
    assert len(text) > 1500
    assert not EMOJI_RE.search(text), f"Emoji found in {doc_rel}"

    for match in MD_LINK_RE.finditer(text):
        target = match.group(1).strip()
        if target.startswith(("http://", "https://", "#", "mailto:")):
            continue
        rel_file = target.split("#", 1)[0]
        if not rel_file:
            continue
        resolved = (doc_path.parent / rel_file).resolve()
        assert resolved.exists(), f"Broken relative markdown link '{target}' in {doc_rel}"


def test_modernized_docs_cover_v100_required_topics() -> None:
    user_guide = (DOCS_DIR / "USER_GUIDE.md").read_text(encoding="utf-8")
    for needle in (
        "v1.0.0",
        "ADR-001",
        "pip install -e .",
        "GitHub Releases",
        "bge-m3",
        "[HH:MM:SS]",
        "read_only",
    ):
        assert needle in user_guide, f"USER_GUIDE.md missing topic: {needle}"
    assert "kas-android.apk" not in user_guide

    dev_guide = (DOCS_DIR / "DEVELOPER_GUIDE.md").read_text(encoding="utf-8")
    for needle in (
        "v1.0.0",
        "schema_v1.py",
        "redaction.py",
        "file_types.py",
        "Plugin API v2.1",
        "export_website_catalog.py",
    ):
        assert needle in dev_guide, f"DEVELOPER_GUIDE.md missing topic: {needle}"

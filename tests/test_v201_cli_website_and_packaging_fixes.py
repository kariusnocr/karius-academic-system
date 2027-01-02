"""Regression tests for KAS v2.0.1 Wave 1C (CLI, Packaging, Website, Workflows & Docs fixes)."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from karius_academic_system.cli.commands import brain_cmds, system_cmds, vault_cmds
from karius_academic_system.core.context import VaultContext
from karius_academic_system.ops import doctor as ops_doctor
from karius_academic_system.store.sqlite_store import StorageDB
from karius_academic_system.studio import builders as studio_builders
from karius_academic_system.studio import cli as studio_cli
from karius_academic_system.studio.core.ir import CanonicalDocument

REPO_ROOT = Path(__file__).resolve().parents[1]


def _load_script(rel_path: str, mod_name: str) -> Any:
    path = REPO_ROOT / rel_path
    spec = importlib.util.spec_from_file_location(mod_name, str(path))
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[mod_name] = mod
    spec.loader.exec_module(mod)
    return mod


def test_h12_standalone_studio_translate_accepts_tm_flags_and_persists(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    parser = studio_cli.build_parser()
    parsed = parser.parse_args(
        ["translate", "--text", "Hello", "--use-tm", "--verify-tm", "--tm-db", str(tmp_path / "tm.db")]
    )
    assert parsed.use_tm is True
    assert parsed.verify_tm is True
    assert parsed.tm_db == str(tmp_path / "tm.db")

    parsed_no = parser.parse_args(["translate", "--text", "Hello", "--no-tm"])
    assert parsed_no.use_tm is False

    tm_db = tmp_path / "standalone_tm.db"
    pkt_path = tmp_path / "pkt.json"
    rc = studio_cli.main(
        ["translate", "--text", "Energy $E = mc^2$ in optics.", "--use-tm", "--tm-db", str(tm_db), "-o", str(pkt_path)]
    )
    assert rc == 0
    out1 = json.loads(capsys.readouterr().out)
    assert out1["ok"] is True
    assert out1["use_tm"] is True
    assert out1["tm_hits"] == 0
    assert out1["tm_misses"] >= 1

    pkt = json.loads(pkt_path.read_text(encoding="utf-8"))
    for it in pkt["items"]:
        it["translated_text"] = f"[VI] {it['locked_text']}"
    filled = tmp_path / "pkt_filled.json"
    filled.write_text(json.dumps(pkt, ensure_ascii=False), encoding="utf-8")

    rc2 = studio_cli.main(
        [
            "translate",
            "--text",
            "Energy $E = mc^2$ in optics.",
            "--apply-packet",
            str(filled),
            "--use-tm",
            "--verify-tm",
            "--tm-db",
            str(tm_db),
        ]
    )
    assert rc2 == 0
    out2 = json.loads(capsys.readouterr().out)
    assert out2["ok"] is True
    assert out2["verify_tm"] is True

    rc3 = studio_cli.main(["translate", "--text", "Energy $E = mc^2$ in optics.", "--use-tm", "--tm-db", str(tm_db)])
    assert rc3 == 0
    out3 = json.loads(capsys.readouterr().out)
    assert out3["tm_hits"] == len(pkt["items"])
    assert out3["tm_misses"] == 0


def test_h13_cmd_connect_wheel_resolution_and_no_mcp_server_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_spec = object()
    monkeypatch.setattr(importlib.util, "find_spec", lambda name: fake_spec if name == "python_mcp_hub.connect" else None)
    resolved = system_cmds._resolve_connect_invocation(["doctor"])
    assert resolved is not None
    cmd, env = resolved
    assert cmd == [sys.executable, "-m", "python_mcp_hub.connect", "doctor"]
    assert env["PYTHONUTF8"] == "1"

    # When neither wheel module nor source script is found, return rc=1 and NEVER invoke mcp_server.main.
    monkeypatch.setattr(importlib.util, "find_spec", lambda _name: None)
    monkeypatch.setattr(system_cmds, "_resolve_connect_invocation", lambda _argv: None)
    rc = system_cmds.cmd_connect(["status"])
    assert rc == 1


def test_h16_odt_format_exposed_in_studio_builders(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert "odt" in studio_builders.EXTENDED_EXPORT_FORMATS
    assert "odt" in studio_builders.SUPPORTED_EXPORT_FORMATS
    assert callable(studio_builders.build_odt)
    assert callable(studio_builders.verify_odt)

    calls: list[Path] = []

    def _fake_build_odt(doc: CanonicalDocument, out: Path, **_kwargs: Any) -> Path:
        del doc
        out.write_bytes(b"PK_FAKE_ODT")
        calls.append(out)
        return out

    def _fake_verify_odt(path: Path) -> dict[str, Any]:
        return {"ok": path.is_file(), "format": "odt"}

    class _FakeMod:
        build_odt = staticmethod(_fake_build_odt)
        verify_odt = staticmethod(_fake_verify_odt)

    monkeypatch.setattr(
        studio_builders,
        "_load_publishers_module",
        lambda submod="": _FakeMod if submod == "odt_builder" else None,
    )
    verifier = studio_builders.get_optional_publisher_verifier("odt")
    assert verifier is not None

    doc = CanonicalDocument.from_markdown("# ODT Export\n\nBody text.", title="ODT Export")
    target = tmp_path / "sample.odt"
    built = studio_builders.export_document(doc, target, fmt="odt")
    assert built == target
    assert target.is_file()
    assert calls == [target]
    assert verifier(target)["ok"] is True


def test_h17_kas_db_snapshot_and_restore_subcommands(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as exc_snap:
        vault_cmds.cmd_db(["snapshot", "--help"])
    assert exc_snap.value.code == 0
    assert "kas db snapshot" in capsys.readouterr().out

    with pytest.raises(SystemExit) as exc_rest:
        vault_cmds.cmd_db(["restore", "--help"])
    assert exc_rest.value.code == 0
    assert "kas db restore" in capsys.readouterr().out

    db_file = tmp_path / "vault" / "kas.db"
    db_file.parent.mkdir(parents=True, exist_ok=True)
    with StorageDB(db_file) as db:
        db.import_index_dict({"Root": {"id": "loc:.", "depth": 0, "items": []}})

    fake_ctx = VaultContext.for_path(tmp_path / "vault", db_path=db_file)
    monkeypatch.setattr(VaultContext, "active", classmethod(lambda cls, **kw: fake_ctx))

    snap_file = tmp_path / "backup.db"
    assert vault_cmds.cmd_db(["snapshot", str(snap_file), "--json"]) == 0
    snap_out = json.loads(capsys.readouterr().out)
    assert snap_out["ok"] is True
    assert snap_file.is_file()

    assert vault_cmds.cmd_db(["restore", str(snap_file), "--json"]) == 0
    rest_out = json.loads(capsys.readouterr().out)
    assert rest_out["ok"] is True
    assert rest_out["sha256_verified"] is True


def test_m15_brain_and_doctor_help_clean(capsys: pytest.CaptureFixture[str]) -> None:
    rc = brain_cmds.cmd_brain(["--help"])
    assert rc == 0
    brain_help = capsys.readouterr().out
    for sub in ("stats", "graph", "daily", "rebuild", "systematize", "extract-triples", "sync-obsidian"):
        assert sub in brain_help

    with pytest.raises(SystemExit) as exc_doc:
        ops_doctor.main(["--help"])
    assert exc_doc.value.code == 0
    doc_help = capsys.readouterr().out
    assert "db-snapshot" in doc_help
    assert "db-restore" in doc_help


def test_m13_pep440_release_asset_specs_and_workflows() -> None:
    build_mod = _load_script("scripts/build_release_assets.py", "_test_v201_build_release")
    assert build_mod.normalize_pep440_version("2.0.0-rc.1") == "2.0.0rc1"
    assert build_mod.normalize_pep440_version("v2.0.1-beta.2") == "2.0.1b2"
    assert build_mod.normalize_pep440_version("2.0.1") == "2.0.1"

    specs = {s["role"]: s["name"] for s in build_mod.expected_asset_specs("2.0.0-rc.1")}
    assert specs["core_wheel"] == "karius_academic_system-2.0.0rc1-py3-none-any.whl"
    assert specs["core_sdist"] == "karius_academic_system-2.0.0rc1.tar.gz"
    assert specs["plugin_cloud_backends"] == "kas_plugin_cloud_backends-2.0.0rc1-py3-none-any.whl"
    assert specs["plugin_publishers"] == "kas_plugin_publishers-2.0.0rc1-py3-none-any.whl"
    assert specs["ssot_compact"] == "kas-digitizer-compact-v2.0.0-rc.1.zip"
    assert specs["checksums"] == "SHA256SUMS-v2.0.0-rc.1.txt"

    eval_src = (REPO_ROOT / "scripts" / "evaluate_release.py").read_text(encoding="utf-8")
    assert "schema_v2.py" in eval_src
    assert "evo_memory_bench.py" in eval_src

    pypi_wf = (REPO_ROOT / ".github" / "workflows" / "publish-pypi.yml").read_text(encoding="utf-8")
    assert 'default: "v2.0.2-rc.1"' in pypi_wf
    assert "normalize_pep440_version" in pypi_wf

    rel_wf = (REPO_ROOT / ".github" / "workflows" / "release-ai-hub.yml").read_text(encoding="utf-8")
    assert "benchmarks/evo_memory_bench.py" in rel_wf
    assert "digitizer_ssot/tests" in rel_wf

    ci_wf = (REPO_ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert ci_wf.count("benchmarks/evo_memory_bench.py benchmarks/rag_scale_bench.py") >= 2


def test_c6_c7_c8_c9_h14_h15_website_and_docs_parity() -> None:
    mcp = json.loads((REPO_ROOT / "website" / "data" / "mcp-tools.json").read_text(encoding="utf-8"))
    assert "serve --stdio --policy read_only" in mcp["transports"][0]["command"]
    assert "--platform all" in mcp["transports"][1]["command"]
    for client_name, entry in mcp["client_configs"].items():
        if "config" in entry:
            args = entry["config"]["mcpServers"]["karius-academic-system"]["args"]
            assert args[1:] == ["serve", "--stdio", "--policy", "read_only"], f"{client_name}: {args}"
        else:
            assert '"serve", "--stdio", "--policy", "read_only"' in entry["raw"], client_name

    mcp_js = (REPO_ROOT / "website" / "js" / "mcp-config.js").read_text(encoding="utf-8")
    assert "[...(mcpData.resources || []), ...(mcpData.resource_templates || [])]" in mcp_js

    cli = json.loads((REPO_ROOT / "website" / "data" / "cli-commands.json").read_text(encoding="utf-8"))
    cmd_map = {c["cmd"]: c for c in cli["commands"]}
    for phantom in ("phan-tich", "phan-tich-anh", "phan-tich-am-thanh", "phan-tich-video", "ai", "github", "trien-khai"):
        assert phantom not in cmd_map, f"Phantom command leaked into cli-commands.json: {phantom}"
    assert cmd_map["experience"]["subcommands"] == [
        "init", "add", "list", "get", "search", "sync", "export", "drafts", "bench-evo"
    ]
    assert cmd_map["brain"]["subcommands"] == [
        "stats", "graph", "daily", "rebuild", "systematize", "extract-triples", "sync-obsidian"
    ]
    assert cmd_map["connect"]["subcommands"] == ["install", "status", "doctor", "uninstall", "config"]
    assert cmd_map["db"]["subcommands"] == ["sync", "stats", "search", "index-content", "maintain", "snapshot", "restore"]

    rel_fb = json.loads((REPO_ROOT / "website" / "data" / "release-fallback.json").read_text(encoding="utf-8"))
    for asset in rel_fb["assets"]:
        assert asset["sha256"] == "", f"Synthetic placeholder hash must be cleared for {asset['name']}"

    rel_js = (REPO_ROOT / "website" / "js" / "releases.js").read_text(encoding="utf-8")
    assert "`SHA256SUMS-${release.tag_name}.txt`" in rel_js

    readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    assert 'kas vault init "$HOME/TaiLieu" --name "Hoc Thuat"' in readme
    assert "connect.py install --platform all" in readme

    docs_html = (REPO_ROOT / "website" / "docs.html").read_text(encoding="utf-8")
    assert 'kas vault init "$HOME/TaiLieu" --name "Hoc Thuat"' in docs_html
    assert "connect.py install --platform all" in docs_html

    hub_readme = (REPO_ROOT / "python_mcp_hub" / "README.md").read_text(encoding="utf-8")
    assert "scoped_write" in hub_readme and "full_local" in hub_readme
    assert "safe_write" not in hub_readme and "full_access" not in hub_readme
    assert "96 kỹ năng" not in hub_readme

    chg_i18n = (REPO_ROOT / "website" / "data" / "i18n-changelog.js").read_text(encoding="utf-8")
    for unused in ("chg.v200Title", "chg.v130Title", "chg.v120Title", "chg.v110Title"):
        assert unused not in chg_i18n


def test_m14_validate_package_passes_ruff_and_executes() -> None:
    val_script = REPO_ROOT / "digitizer_ssot" / "tests" / "validate_package.py"
    proc_ruff = subprocess.run(
        [sys.executable, "-m", "ruff", "check", str(val_script)],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc_ruff.returncode == 0, proc_ruff.stdout + proc_ruff.stderr
    proc_run = subprocess.run(
        [sys.executable, str(val_script)],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc_run.returncode == 0, proc_run.stdout + proc_run.stderr

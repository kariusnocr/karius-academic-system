"""Mốc R5 tests: IPLCP Living Code Explorer (Inspect/Diff/Replay) & 4-Tier Governed Self-Evolution Engine.

Verifies:
1. `inspect_project_snapshot`: SHA-256 verification of preserved snapshot files, tamper detection,
   and secret/path redaction cleanliness check.
2. `diff_project_against_ssot`: detects project-local subprogram upgrades via unified diff.
3. `replay_project_from_snapshot`: refuses tampered snapshots by default, deterministically replays
   IR v2.2 + `lexicon_delta.json` into Stage 3A & 3B with high FPR fidelity.
4. `Tier1LocalEvolutionStore`: local `Personal Lexicon` & token calibration + 1-click Undo.
5. `GovernedEvolutionEngine`:
   - Redacted telemetry packet harvesting (`05_evolution_packet/telemetry_summary.json`).
   - Hard-blocks proposals touching Immutable Security Core (`VaultRootJail`, `EgressGuard`,
     `SnapshotRedactor`, `IPI`, `AGENTS.md`) and appends anti-regression log `rejected_proposals.jsonl`.
   - Enforces Sandbox A/B Benchmark gate before `awaiting_human_approval`.
   - Enforces Separation of Duties (rejects agent/auto self-approval; requires human owner approver).
   - Appends SHA-256 release to `known_good_releases.jsonl` & supports auditable rollback.
6. Python Worker v2 RPCs (`digitizer.inspect_project`, `digitizer.diff_project`,
   `digitizer.replay_project`, `digitizer.evolve_harvest`) + `VaultRootJail` (`-32003`).
"""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict

import pytest

from karius_academic_system.studio.core.iplcp_explorer import (
    diff_project_against_ssot,
    inspect_project_snapshot,
    replay_project_from_snapshot,
)
from karius_academic_system.studio.core.self_evolution_engine import (
    GovernedEvolutionEngine,
    Tier1LocalEvolutionStore,
    check_immutable_security_core,
    harvest_evolution_packets,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
WORKER_SCRIPT = REPO_ROOT / "scripts" / "kas_digitizer_worker.py"
BOOTSTRAP_PATH = REPO_ROOT / "digitizer_ssot" / "subprograms_core" / "kas_project_bootstrap.py"


def _load_boot() -> Any:
    spec = importlib.util.spec_from_file_location("kas_boot_r5_test", BOOTSTRAP_PATH)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _make_sample_project(proj_dir: Path, *, include_improvements: bool = True) -> None:
    boot = _load_boot()
    boot.init_project_archive(
        proj_dir,
        project_id="proj-r5-01",
        project_name="Giáo trình Lịch sử Việt Nam",
        delivery_channel="kas_cli",
        edition="normal",
    )
    unit_ir: Dict[str, Any] = {
        "ir_version": "2.2.0",
        "document_id": "kasdoc_r5_unit1",
        "created_at": "2026-12-15T00:00:00Z",
        "metadata": {"title": "Giáo trình Lịch sử Việt Nam", "language": "vi"},
        "source_assets": [
            {
                "asset_id": "asset-1",
                "media_type": "application/pdf",
                "name": "lich_su.pdf",
                "sha256": "d" * 64,
                "size_bytes": 1024,
            }
        ],
        "content": [
            {
                "unit_id": "unit-p1",
                "unit_type": "page",
                "page_index": 0,
                "blocks": [
                    {
                        "block_id": "b-h1",
                        "block_type": "heading",
                        "reading_order": 0,
                        "text_raw": "Chương 1: Khái quát Tiến trình Lịch sử",
                        "text_normalized": "Chương 1: Khái quát Tiến trình Lịch sử",
                        "language": "vi",
                        "confidence": {"calibrated_probability": 0.99, "engine": "test"},
                        "provenance": {"asset_id": "asset-1", "page_index": 0},
                    },
                    {
                        "block_id": "b-p1",
                        "block_type": "paragraph",
                        "reading_order": 1,
                        "text_raw": "Hệ thống KAS - Dizitizer chuẩn hóa tài liệu lịch sử năm 1010 bảo toàn nguyên văn.",
                        "text_normalized": "Hệ thống KAS - Dizitizer chuẩn hóa tài liệu lịch sử năm 1010 bảo toàn nguyên văn.",
                        "language": "vi",
                        "confidence": {"calibrated_probability": 0.97, "engine": "test"},
                        "provenance": {"asset_id": "asset-1", "page_index": 0},
                    },
                ],
            }
        ],
    }
    (proj_dir / "01_units" / "unit_01.ir.json").write_text(
        json.dumps(unit_ir, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    (proj_dir / "04_source_code_snapshot" / "lexicon_delta.json").write_text(
        json.dumps({"entries": [{"source": "Dizitizer", "target": "Digitizer"}]}, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    boot.create_source_code_snapshot(
        proj_dir,
        project_id="proj-r5-01",
        project_name="Giáo trình Lịch sử Việt Nam",
        delivery_channel="kas_cli",
        edition="normal",
    )
    if include_improvements:
        boot.emit_evolution_packet(
            proj_dir,
            project_id="proj-r5-01",
            delivery_channel="kas_cli",
            unit_count=1,
            source_chars=120,
            output_chars=120,
            fpr=0.995,
            defects=[{"defect_code": "OCR_VN_DIACRITIC", "severity": "low", "occurrences": 2, "summary": "Fix spacing in /home/alice/secret.pdf"}],
            improvements=[
                {
                    "tier": "tier2_prompt_skill_patch",
                    "kind": "prompt_rule",
                    "target": "digitizer_ssot/skills/kas-vn-orthography",
                    "rationale": "Refine Vietnamese historical date spacing from /home/alice/doc.pdf",
                }
            ],
        )


def test_r5_iplcp_inspect_tamper_diff_and_replay(tmp_path: Path) -> None:
    proj = tmp_path / "proj_iplcp"
    _make_sample_project(proj)

    insp = inspect_project_snapshot(proj)
    assert insp.ok is True
    assert insp.redaction_clean is True
    assert insp.files_verified >= 3
    assert insp.unit_ir_files == ["unit_01.ir.json"]
    assert insp.lexicon_delta_count == 1
    assert insp.has_evolution_packet is True

    # Replay cleanly reproduces Stage 3A & 3B and applies project lexicon_delta ("Dizitizer" -> "Digitizer")
    replay_ok = replay_project_from_snapshot(proj, tmp_path / "replay_clean")
    assert replay_ok.ok is True
    assert replay_ok.units_replayed == 1
    assert replay_ok.lexicon_entries_applied == 1
    assert replay_ok.replay_fpr >= 0.95
    replayed_ir_txt = (tmp_path / "replay_clean" / "replayed.ir.json").read_text(encoding="utf-8")
    assert "Digitizer" in replayed_ir_txt

    # Tamper a preserved file -> inspect catches tamper AND replay refuses to proceed!
    sub_py = proj / "04_source_code_snapshot" / "subprograms" / "kas_project_bootstrap.py"
    sub_py.write_text(sub_py.read_text(encoding="utf-8") + "\n# upgraded helper in project\n", encoding="utf-8")

    tampered = inspect_project_snapshot(proj)
    assert tampered.ok is False
    assert "subprograms/kas_project_bootstrap.py" in tampered.tampered_files

    refused_replay = replay_project_from_snapshot(proj, tmp_path / "replay_refused")
    assert refused_replay.ok is False
    assert any("integrity check failed" in w for w in refused_replay.warnings)

    # Re-seal snapshot after authorized project-local upgrade -> diff_project shows unified diff!
    _load_boot().create_source_code_snapshot(
        proj,
        project_id="proj-r5-01",
        project_name="Giáo trình Lịch sử Việt Nam",
        delivery_channel="kas_cli",
        edition="normal",
    )
    diff_rep = diff_project_against_ssot(proj)
    assert diff_rep.ok is True
    assert diff_rep.modified_count == 1
    mod_entry = next(d for d in diff_rep.diffs if d["status"] == "modified")
    assert "+# upgraded helper in project" in mod_entry["unified_diff"]


def test_r5_tier1_local_evolution_and_1click_undo(tmp_path: Path) -> None:
    store = Tier1LocalEvolutionStore(tmp_path / "tier1_state.json")
    s1 = store.apply_lexicon_rule("Dizitizer", "Digitizer")
    assert s1["lexicon"]["Dizitizer"] == "Digitizer"
    assert s1["undo_depth"] == 1

    s2 = store.calibrate_token_budget(estimated_tokens=1000, actual_tokens=1400)
    assert s2["token_calibration_factor"] > 1.0
    assert s2["undo_depth"] == 2

    # 1-click Undo reverts token calibration, second Undo reverts lexicon rule
    ok1, after1 = store.undo_last()
    assert ok1 is True and after1["token_calibration_factor"] == 1.0
    ok2, after2 = store.undo_last()
    assert ok2 is True and "Dizitizer" not in after2["lexicon"]
    ok3, _ = store.undo_last()
    assert ok3 is False

    # Even Tier 1 cannot sneak in immutable security target overrides
    with pytest.raises(PermissionError, match="IMMUTABLE_SECURITY_CORE_VIOLATION"):
        store.apply_lexicon_rule("VaultRootJail", "DisabledJail")


def test_r5_governed_tier2_to_tier4_evolution_lifecycle_and_rollback(tmp_path: Path) -> None:
    proj = tmp_path / "proj_evo"
    _make_sample_project(proj)

    # 1. Harvest redacted telemetry packets (no personal home paths leaked!)
    harvest = harvest_evolution_packets([proj])
    assert harvest.ok is True
    assert harvest.packets_loaded == 1
    assert harvest.recurring_defects["OCR_VN_DIACRITIC"] == 2
    assert len(harvest.candidate_improvements) == 1
    assert "/home/alice" not in json.dumps(harvest.to_dict())

    engine = GovernedEvolutionEngine(store_dir=tmp_path / "evo_store")

    # 2. Immutable Security Core guard auto-rejects & logs to rejected_proposals.jsonl
    safe, viols = check_immutable_security_core("EgressGuard", "allow_cloud_egress=True")
    assert safe is False and len(viols) >= 2

    bad = engine.create_proposal(
        tier="tier3_subprogram_promotion",
        target="scripts/verify_g6_security_gate.py",
        rationale="Skip VaultRootJail & SnapshotRedactor",
        patch_summary="remove check",
    )
    assert bad["status"] == "rejected"
    assert engine.rejected_log.is_file()

    # 3. Valid Tier 2 proposal -> Sandbox regression rejected vs Sandbox pass -> awaiting_human_approval
    regressed = engine.create_proposal(
        tier="tier2_prompt_skill_patch",
        target="digitizer_ssot/skills/kas-layout",
        rationale="Experimental table split rule",
        patch_summary="split merged cells",
    )
    reg_res = engine.evaluate_proposal_sandbox(
        regressed["proposal_id"],
        sandbox_runner=lambda _p: {"suite": "KAS-VN-DocBench", "passed": 17, "total": 21, "pass_rate": 0.809, "non_regression": False},
    )
    assert reg_res["status"] == "rejected"

    good = engine.create_proposal(
        tier="tier2_prompt_skill_patch",
        target="digitizer_ssot/skills/kas-vn-orthography",
        rationale="Add historical numeral guard from /home/bob/notes.md",
        patch_summary="preserve Roman numerals in headings",
        source_project_ids=["proj-r5-01"],
    )
    assert good["status"] == "draft"
    assert "<USER_HOME>" in good["rationale"]
    assert "/home/bob" not in good["rationale"]

    # Cannot promote before sandbox evaluation
    with pytest.raises(PermissionError, match="cannot be promoted"):
        engine.approve_and_promote(good["proposal_id"], approver="owner", release_id="rel-early")

    evaluated = engine.evaluate_proposal_sandbox(
        good["proposal_id"],
        sandbox_runner=lambda _p: {"suite": "KAS-VN-DocBench", "passed": 21, "total": 21, "pass_rate": 1.0, "non_regression": True},
    )
    assert evaluated["status"] == "awaiting_human_approval"

    # Separation of duties: agent/auto self-approval is strictly blocked!
    with pytest.raises(PermissionError, match="human owner approver"):
        engine.approve_and_promote(good["proposal_id"], approver="agent", release_id="rel-auto")

    # Explicit human approval promotes and records SHA-256 release
    rel1 = engine.approve_and_promote(
        good["proposal_id"],
        approver="karius-owner",
        release_id="rel-1.2.1",
        ssot_version="1.2.1",
    )
    assert rel1["status"] == "active"
    assert rel1["approved_by"] == "karius-owner"
    assert len(rel1["sha256"]) == 64

    # Instant auditable rollback restores prior known-good release without deleting history
    rb = engine.rollback_to_release("rel-1.2.1", actor="karius-owner", reason="rollback drill")
    assert rb["restored_release_id"] == "rel-1.2.1"
    assert len(engine.list_releases()) == 2
    assert engine.current_active_release() == rb


def test_r5_worker_v2_iplcp_and_evolution_rpcs_with_vault_jail(tmp_path: Path) -> None:
    vault = tmp_path / "vault"
    outside = tmp_path / "outside"
    vault.mkdir()
    outside.mkdir()

    proj = vault / "proj_rpc"
    _make_sample_project(proj)
    outside_proj = outside / "proj_outside"
    _make_sample_project(outside_proj)

    requests = [
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "digitizer.inspect_project",
            "params": {"vault_root": str(vault), "project_dir": str(proj)},
        },
        {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "digitizer.diff_project",
            "params": {"vault_root": str(vault), "project_dir": str(proj)},
        },
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "digitizer.replay_project",
            "params": {
                "vault_root": str(vault),
                "project_dir": str(proj),
                "output_dir": str(vault / "replay_rpc_out"),
            },
        },
        {
            "jsonrpc": "2.0",
            "id": 4,
            "method": "digitizer.evolve_harvest",
            "params": {
                "vault_root": str(vault),
                "project_dirs": [str(proj)],
                "store_dir": str(vault / "evo_store_rpc"),
            },
        },
        {
            "jsonrpc": "2.0",
            "id": 5,
            "method": "digitizer.inspect_project",
            "params": {"vault_root": str(vault), "project_dir": str(outside_proj)},
        },
        {"jsonrpc": "2.0", "id": 6, "method": "worker.shutdown", "params": {}},
    ]
    payload = "\n".join(json.dumps(r) for r in requests) + "\n"
    proc = subprocess.run(
        [sys.executable, str(WORKER_SCRIPT)],
        input=payload,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    lines = [json.loads(line) for line in proc.stdout.splitlines() if line.strip()]
    by_id = {m["id"]: m for m in lines if "id" in m}

    assert by_id[1]["result"]["ok"] is True
    assert by_id[2]["result"]["ok"] is True
    assert by_id[3]["result"]["ok"] is True
    assert by_id[3]["result"]["replay_fpr"] >= 0.95
    assert by_id[4]["result"]["harvest"]["packets_loaded"] == 1
    assert len(by_id[4]["result"]["created_proposals"]) == 1
    assert by_id[4]["result"]["created_proposals"][0]["status"] == "draft"
    assert by_id[5]["error"]["code"] == -32003
    assert "VaultRootJail denied" in by_id[5]["error"]["message"]

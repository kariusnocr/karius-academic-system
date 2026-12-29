"""R0 Foundation Tests: Canonical IR v2.2 parity, 4-Channel SSOT Compiler, IPLCP Snapshot & Self-Evolution."""

from __future__ import annotations

import importlib.util
import json
import pathlib
import sys
import zipfile
from typing import Any

from karius_academic_system.studio.core.ir import (
    BlockType,
    CanonicalDocument,
    DocBlock,
    DocumentMetadata,
    TableData,
    canonical_document_to_ir_v22,
    ir_v22_to_canonical_document,
    validate_ir_v22_dict,
)

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]


def _load_module(rel_path: str, mod_name: str) -> Any:
    spec = importlib.util.spec_from_file_location(mod_name, REPO_ROOT / rel_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[mod_name] = mod
    spec.loader.exec_module(mod)
    return mod


def test_python_ir_v22_roundtrip_and_golden_examples() -> None:
    doc = CanonicalDocument(
        doc_id="kasdoc_r0_test",
        metadata=DocumentMetadata(
            title="KAS – Digitizer Studio",
            authors=["Karius Project"],
            language="vi",
            source_path="sample_handwriting.jpg",
            source_type="handwriting",
            pipeline_used="hybrid_htr",
        ),
        blocks=[
            DocBlock(block_type=BlockType.HEADING_1, text="KAS – Digitizer Studio", source_page_start=1),
            DocBlock(
                block_type=BlockType.PARAGRAPH,
                text="GĐ 1: Số hóa tài liệu đa phương thức.",
                source_page_start=1,
                confidence_avg=92.5,
                metadata={"text_raw": "GĐ 1: Số hoá tài liệu đa phương thức ."},
            ),
            DocBlock(
                block_type=BlockType.TABLE,
                source_page_start=2,
                table_data=TableData(
                    table_id="tbl-1",
                    rows=[
                        ["Đơn vị", "Nguyên văn"],
                        ["Tiêu đề", "KAS - Dizitizer - Studio"],
                    ],
                    source_page=2,
                    caption="Bảng đối chiếu",
                ),
            ),
        ],
    )

    ir_v22 = canonical_document_to_ir_v22(doc, page_count=2)
    ok, errs = validate_ir_v22_dict(ir_v22)
    assert ok, errs
    assert ir_v22["ir_version"] == "2.2.0"
    assert len(ir_v22["content"]) == 2
    assert ir_v22["content"][0]["blocks"][1]["text_raw"] == "GĐ 1: Số hoá tài liệu đa phương thức ."
    assert ir_v22["content"][0]["blocks"][1]["text_normalized"] == "GĐ 1: Số hóa tài liệu đa phương thức."

    restored = ir_v22_to_canonical_document(ir_v22)
    assert restored.doc_id == "kasdoc_r0_test"
    assert len(restored.blocks) == 3
    assert restored.blocks[2].table_data is not None
    assert restored.blocks[2].table_data.rows[1][1] == "KAS - Dizitizer - Studio"

    # Also validate both SSOT golden examples.
    for ex in ("minimal.kasdoc.json", "chinese-mixed.kasdoc.json"):
        payload = json.loads((REPO_ROOT / "digitizer_ssot" / "examples" / ex).read_text(encoding="utf-8"))
        ok_ex, errs_ex = validate_ir_v22_dict(payload)
        assert ok_ex, f"{ex}: {errs_ex}"
        conv = ir_v22_to_canonical_document(payload)
        assert conv.blocks


def test_iplcp_snapshot_redaction_and_evolution_packet(tmp_path: pathlib.Path) -> None:
    boot = _load_module("digitizer_ssot/subprograms_core/kas_project_bootstrap.py", "kas_project_bootstrap_test")

    proj_dir = tmp_path / "proj_sohoa"
    boot.init_project_archive(proj_dir, project_id="proj-r0", project_name="Thử nghiệm R0", delivery_channel="prompt_file")

    # Add a dummy source file and an upgraded subprogram containing an accidental secret + personal path.
    (proj_dir / "00_source" / "scan.txt").write_text("Nội dung gốc 2026.", encoding="utf-8")
    base_script = tmp_path / "base.py"
    base_script.write_text("def clean(x):\n    return x.strip()\n", encoding="utf-8")
    up_script = proj_dir / "04_source_code_snapshot" / "subprograms" / "custom_cleaner.py"
    up_script.write_text(
        'API_URL = "https://api.example.com?key=TOPSECRET123"\n'
        'KEY = "AIzaSySecretKey1234567890123456"\n'
        'HOME = "/home/privateuser/docs"\n'
        "def clean(x):\n    return x.strip().replace('.....', '...')\n",
        encoding="utf-8",
    )

    manifest = boot.create_source_code_snapshot(
        proj_dir,
        project_id="proj-r0",
        project_name="Thử nghiệm R0",
        delivery_channel="prompt_file",
        baseline_subprogram=base_script,
        upgraded_subprogram=up_script,
    )
    assert manifest["redaction_verified"] is True
    assert manifest["redaction_findings_stripped"] >= 3
    sanitized_code = up_script.read_text(encoding="utf-8")
    assert "TOPSECRET123" not in sanitized_code
    assert "AIzaSySecretKey" not in sanitized_code
    assert "privateuser" not in sanitized_code
    assert (proj_dir / "04_source_code_snapshot" / "patches" / "custom_cleaner.patch").is_file()

    # Check FPR Omission Guard.
    fpr_ok = boot.evaluate_faithful_preservation("Nội dung gốc năm 2026 gồm 3 mục.", "Nội dung gốc năm 2026 gồm 3 mục.")
    assert fpr_ok["pass"] is True
    fpr_bad = boot.evaluate_faithful_preservation("Nội dung gốc năm 2026 gồm 3 mục.", "Tóm tắt ngắn.")
    assert fpr_bad["pass"] is False
    assert fpr_bad["omission_suspected"] is True

    # Emit evolution packet & enforce separation of duties for Tier 2-4.
    pkt = boot.emit_evolution_packet(
        proj_dir,
        project_id="proj-r0",
        delivery_channel="prompt_file",
        unit_count=2,
        source_chars=500,
        output_chars=502,
        fpr=0.995,
        improvements=[
            {"tier": "tier1_auto_local", "kind": "lexicon_entry", "target": "lexicon", "rationale": "Verified edit"},
            {"tier": "tier3_subprogram_promotion", "kind": "subprogram_patch", "target": "custom_cleaner.py", "rationale": "Improved ellipsis fix"},
        ],
    )
    assert pkt["candidate_improvements"][0]["requires_human_approval"] is False
    assert pkt["candidate_improvements"][1]["requires_human_approval"] is True


def test_ssot_four_channel_compiler_and_verify(tmp_path: pathlib.Path) -> None:
    compiler = _load_module("digitizer_ssot/compiler/kas_dist_compiler.py", "kas_dist_compiler_test")
    summary = compiler.compile_all_channels(tmp_path, verify=True)
    assert summary["channels_compiled"] == 4
    assert summary["verified"] is True
    assert summary["license"] == "Apache-2.0"

    # Verify SSOT v1.5.0 skill counts: Compact = 8, Advanced = 22 (matching digitizer_ssot/skills/ exactly).
    adv_manifest = json.loads(
        (REPO_ROOT / "digitizer_ssot" / "editions" / "advanced" / "manifest.json").read_text(encoding="utf-8")
    )
    compact_manifest = json.loads(
        (REPO_ROOT / "digitizer_ssot" / "editions" / "compact" / "manifest.json").read_text(encoding="utf-8")
    )
    adv_skill_names = {item["name"] for item in adv_manifest["specialist_skills"]}
    disk_skill_names = {d.name for d in (REPO_ROOT / "digitizer_ssot" / "skills").iterdir() if d.is_dir()}
    assert len(compact_manifest["specialist_skills"]) == 8
    assert len(adv_manifest["specialist_skills"]) == 23
    assert adv_skill_names == disk_skill_names

    adv_zip_path = tmp_path / summary["artifacts"]["channel2_skill_advanced"]["path"]
    with zipfile.ZipFile(adv_zip_path, "r") as zf:
        packaged_skills = {
            name.split("/")[1]
            for name in zf.namelist()
            if name.startswith("skills/") and name.endswith("/SKILL.md")
        }
        assert packaged_skills == adv_skill_names

    # Verify Channel 4 generated valid OOXML .docx and starter bundle ZIP.
    docx_path = tmp_path / summary["artifacts"]["channel4_master_docx"]["path"]
    assert docx_path.is_file()
    with zipfile.ZipFile(docx_path, "r") as zf:
        xml_bytes = zf.read("word/document.xml").decode("utf-8")
        assert "Times New Roman" in xml_bytes
        assert "KAS DIGITIZER STUDIO" in xml_bytes

    bundle_path = tmp_path / summary["artifacts"]["channel4_starter_bundle_zip"]["path"]
    with zipfile.ZipFile(bundle_path, "r") as zf:
        names = set(zf.namelist())
        assert "kas_project_bootstrap.py" in names
        assert "schemas/digitizer-ir-v2.2.schema.json" in names
        assert "schemas/project-snapshot-manifest-v1.schema.json" in names
        assert "schemas/evolution-packet-v1.schema.json" in names


def test_kas_vn_docbench_synthetic_suite() -> None:
    bench = _load_module("benchmarks/kas_vn_docbench/run_benchmark.py", "kas_vn_docbench_test")
    res = bench.run_synthetic_suite()
    assert res["total"] >= 9
    assert res["pass_rate"] == 1.0


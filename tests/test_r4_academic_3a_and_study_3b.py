"""Mốc R4 tests: Stage 3A Academic Multi-Format Exporter & Stage 3B Provenance-Grounded Study Products.

Verifies:
1. Stage 3A `.docx` (`kas_academic_12pt`: Times New Roman 12pt black justified + TOC + Dual-Track Provenance Diff Appendix),
   AGPL-free `.pdf`, `.pptx` (with Speaker Notes), and `.md` exports.
2. Stage 3B P0–P2 study products (Second Brain notes + FSRS-4.5 `fsrs_4_5_upstream` flashcards, Study Outline,
   Bloom Exam Bank covering remember/understand/apply/analyze, Mermaid + FreeMind `.mm` XML Mind Map,
   Lecture Video Script + `.srt`/`.vtt`) with 100% `source_block_ids` provenance coverage.
3. Provenance verifier catches hallucinated/ungrounded block IDs.
4. Python Worker v2 `digitizer.build_outputs` JSON-RPC happy path & VaultRootJail `-32003` enforcement.
"""

from __future__ import annotations

import json
import subprocess
import sys
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any, Dict

from karius_academic_system.studio.builders.academic_3a_exporter import (
    audit_docx_academic_formatting,
    export_academic_3a_bundle,
)
from karius_academic_system.studio.builders.study_products_3b import (
    FSRS_SCHEDULER_VERSION,
    export_study_3b_bundle,
    verify_study_products_provenance,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
WORKER_SCRIPT = REPO_ROOT / "scripts" / "kas_digitizer_worker.py"


def _sample_ir_v22() -> Dict[str, Any]:
    return {
        "ir_version": "2.2.0",
        "document_id": "kasdoc_r4_test_01",
        "created_at": "2026-12-15T00:00:00Z",
        "metadata": {
            "title": "Đề cương Nghiên cứu KAS Digitizer Studio",
            "author": "Karius Academic System",
            "language": "vi",
        },
        "source_assets": [
            {
                "asset_id": "asset-1",
                "media_type": "application/pdf",
                "name": "de_cuong_kas.pdf",
                "sha256": "b" * 64,
                "size_bytes": 8192,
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
                        "text_raw": "Chương 1: Kiến trúc Số hóa Bảo toàn Nguyên văn",
                        "text_normalized": "Chương 1: Kiến trúc Số hóa Bảo toàn Nguyên văn",
                        "language": "vi",
                        "confidence": {"calibrated_probability": 0.99, "engine": "test"},
                        "provenance": {"asset_id": "asset-1", "page_index": 0},
                    },
                    {
                        "block_id": "b-p1",
                        "block_type": "paragraph",
                        "reading_order": 1,
                        "text_raw": "Dự án số hoá KAS - Dizitizer - Studio : đảm bảo chỉ số FPR đạt >= 0.99 cho văn bản năm 2026.",
                        "text_normalized": "Dự án số hóa KAS - Digitizer - Studio: đảm bảo chỉ số FPR đạt >= 0.99 cho văn bản năm 2026.",
                        "language": "vi",
                        "confidence": {"calibrated_probability": 0.97, "engine": "test"},
                        "provenance": {
                            "asset_id": "asset-1",
                            "page_index": 0,
                            "transformations": [
                                {"name": "r2_dual_track", "details": "hoá -> hóa; Dizitizer -> Digitizer"}
                            ],
                        },
                    },
                    {
                        "block_id": "b-p2",
                        "block_type": "paragraph",
                        "reading_order": 2,
                        "text_raw": "Quy chuẩn trình bày học thuật: Times New Roman cỡ 12pt, chữ màu đen, căn lề đều hai bên.",
                        "text_normalized": "Quy chuẩn trình bày học thuật: Times New Roman cỡ 12pt, chữ màu đen, căn lề đều hai bên.",
                        "language": "vi",
                        "confidence": {"calibrated_probability": 0.98, "engine": "test"},
                        "provenance": {"asset_id": "asset-1", "page_index": 0},
                    },
                ],
            },
            {
                "unit_id": "unit-p2",
                "unit_type": "page",
                "page_index": 1,
                "blocks": [
                    {
                        "block_id": "b-h2",
                        "block_type": "heading",
                        "reading_order": 3,
                        "text_raw": "Chương 2: Sản phẩm Học tập & Truy xuất Nguồn gốc",
                        "text_normalized": "Chương 2: Sản phẩm Học tập & Truy xuất Nguồn gốc",
                        "language": "vi",
                        "confidence": {"calibrated_probability": 0.99, "engine": "test"},
                        "provenance": {"asset_id": "asset-1", "page_index": 1},
                    },
                    {
                        "block_id": "b-p3",
                        "block_type": "paragraph",
                        "reading_order": 4,
                        "text_raw": "Second Brain & FSRS-4.5: mọi flashcard dùng fsrs_4_5_upstream phải gắn mã khối gốc từ Canonical IR v2.2.",
                        "text_normalized": "Second Brain & FSRS-4.5: mọi flashcard dùng fsrs_4_5_upstream phải gắn mã khối gốc từ Canonical IR v2.2.",
                        "language": "vi",
                        "confidence": {"calibrated_probability": 0.98, "engine": "test"},
                        "provenance": {"asset_id": "asset-1", "page_index": 1},
                    },
                    {
                        "block_id": "b-p4",
                        "block_type": "paragraph",
                        "reading_order": 5,
                        "text_raw": "Ngân hàng đề thi Bloom: câu hỏi trải đều 4 mức độ nhớ, hiểu, vận dụng và phân tích có đáp án chuẩn.",
                        "text_normalized": "Ngân hàng đề thi Bloom: câu hỏi trải đều 4 mức độ nhớ, hiểu, vận dụng và phân tích có đáp án chuẩn.",
                        "language": "vi",
                        "confidence": {"calibrated_probability": 0.98, "engine": "test"},
                        "provenance": {"asset_id": "asset-1", "page_index": 1},
                    },
                ],
            },
        ],
    }


def test_r4_stage_3a_academic_multi_format_export_and_xml_gate(tmp_path: Path) -> None:
    ir = _sample_ir_v22()
    rep = export_academic_3a_bundle(ir, tmp_path / "stage_3a", base_name="de_cuong_chuan")
    assert rep.ok is True, f"Stage 3A export failed: {rep.warnings} / {rep.verifications}"
    assert set(rep.artifacts.keys()) == {"docx", "pdf", "pptx", "md"}
    assert rep.provenance_appendix_rows == 1

    docx_path = Path(rep.artifacts["docx"])
    audit = audit_docx_academic_formatting(docx_path)
    assert audit["ok"] is True
    assert audit["has_times_new_roman"] is True
    assert audit["has_12pt_body"] is True
    assert audit["has_justified_alignment"] is True
    assert audit["has_toc"] is True

    # Confirm Dual-Track Provenance Comparison Appendix was embedded in DOCX XML
    with zipfile.ZipFile(docx_path, "r") as zf:
        doc_xml = zf.read("word/document.xml").decode("utf-8")
    assert "Phụ lục Đối chiếu Nguyên văn" in doc_xml
    assert "Dizitizer" in doc_xml
    assert "Digitizer" in doc_xml

    # Confirm PDF and PPTX (with speaker notes) passed verification
    assert rep.verifications["pdf"]["ok"] is True
    assert rep.verifications["pptx"]["ok"] is True
    pptx_path = Path(rep.artifacts["pptx"])
    with zipfile.ZipFile(pptx_path, "r") as zf:
        notes_entries = [n for n in zf.namelist() if n.startswith("ppt/notesSlides/")]
        assert len(notes_entries) >= 1

    md_text = Path(rep.artifacts["md"]).read_text(encoding="utf-8")
    assert "Chương 1: Kiến trúc Số hóa Bảo toàn Nguyên văn" in md_text


def test_r4_stage_3b_study_products_100pct_provenance_and_tamper_detection(tmp_path: Path) -> None:
    ir = _sample_ir_v22()
    rep = export_study_3b_bundle(ir, tmp_path / "stage_3b")
    assert rep.ok is True, f"Stage 3B export failed: {rep.warnings}"
    assert rep.provenance_coverage == 1.0
    assert rep.ungrounded_items == 0
    assert rep.products_generated == [
        "second_brain_fsrs",
        "outline",
        "exam_bank",
        "mindmap",
        "video_script",
    ]

    # P0: Second Brain + FSRS-4.5
    fsrs_data = json.loads(Path(rep.artifacts["fsrs_4_5_flashcards"]).read_text(encoding="utf-8"))
    assert fsrs_data["scheduler_version"] == FSRS_SCHEDULER_VERSION
    assert len(fsrs_data["notes"]) == 2
    assert len(fsrs_data["flashcards"]) == 4
    assert all(c["scheduler_version"] == "fsrs_4_5_upstream" for c in fsrs_data["flashcards"])

    # P0: Study Outline
    outline_md = Path(rep.artifacts["study_outline_md"]).read_text(encoding="utf-8")
    assert "b-p1" in outline_md

    # P1: Bloom Exam Bank covers all 4 target cognitive levels
    exam_data = json.loads(Path(rep.artifacts["bloom_exam_bank"]).read_text(encoding="utf-8"))
    assert set(exam_data["bloom_levels_present"]) == {"remember", "understand", "apply", "analyze"}
    assert len(exam_data["questions"]) >= 5  # 4 per-block + 1 synthesis essay

    # P1: Mind Map Mermaid + valid FreeMind XML
    mmd_text = Path(rep.artifacts["mindmap_mermaid"]).read_text(encoding="utf-8")
    assert mmd_text.startswith("mindmap\n")
    mm_root = ET.fromstring(Path(rep.artifacts["mindmap_freemind"]).read_text(encoding="utf-8"))
    assert mm_root.tag == "map"

    # P2: Video Script + SRT + VTT
    srt_text = Path(rep.artifacts["video_subtitles_srt"]).read_text(encoding="utf-8")
    vtt_text = Path(rep.artifacts["video_subtitles_vtt"]).read_text(encoding="utf-8")
    assert "-->" in srt_text
    assert vtt_text.startswith("WEBVTT")

    # Tampered / hallucinated block ID must be caught
    cov, ungrounded, total = verify_study_products_provenance(
        ir,
        exam_bank={
            "questions": [
                {"source_block_ids": ["b-p1"]},
                {"source_block_ids": ["hallucinated-blk-999"]},
            ]
        },
    )
    assert total == 2
    assert ungrounded == 1
    assert cov == 0.5


def test_r4_worker_v2_build_outputs_rpc_and_vault_jail(tmp_path: Path) -> None:
    vault = tmp_path / "vault"
    outside = tmp_path / "outside"
    vault.mkdir()
    outside.mkdir()

    ir_file = vault / "unit_01.ir.json"
    ir_file.write_text(json.dumps(_sample_ir_v22(), ensure_ascii=False), encoding="utf-8")
    out_inside = vault / "exports"
    out_outside = outside / "escape_exports"

    requests = [
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "digitizer.build_outputs",
            "params": {
                "vault_root": str(vault),
                "ir_path": str(ir_file),
                "output_dir": str(out_inside),
                "base_name": "tai_lieu_r4",
            },
        },
        {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "digitizer.build_outputs",
            "params": {
                "vault_root": str(vault),
                "ir_path": str(ir_file),
                "output_dir": str(out_outside),
            },
        },
        {"jsonrpc": "2.0", "id": 3, "method": "worker.shutdown", "params": {}},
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

    res1 = by_id[1]["result"]
    assert res1["ok"] is True
    assert res1["stage_3a"]["ok"] is True
    assert res1["stage_3b"]["ok"] is True
    assert res1["stage_3b"]["provenance_coverage"] == 1.0
    assert Path(res1["stage_3a"]["artifacts"]["docx"]).is_file()

    err2 = by_id[2]["error"]
    assert err2["code"] == -32003
    assert "VaultRootJail denied" in err2["message"]

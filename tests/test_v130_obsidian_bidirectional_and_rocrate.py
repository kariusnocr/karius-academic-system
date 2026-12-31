"""Tests for KAS v1.3.0 Wave 1D: Obsidian `.base` / `.canvas` Bidirectional Sync & FAIR RO-Crate 1.1 Exit Export."""

from __future__ import annotations

import json
import os
import sqlite3
import tempfile
import unicodedata
import unittest
import zipfile
from pathlib import Path

from karius_academic_system.ops.kg.obsidian_sync import (
    parse_obsidian_base,
    parse_obsidian_canvas,
    sync_obsidian_base,
    sync_obsidian_canvas,
)
from karius_academic_system.ops.rocrate_export import (
    MANIFEST_FILENAME,
    METADATA_FILENAME,
    ROCRATE_CONTEXT_1_1,
    _safe_contained_dest,
    export_vault_rocrate,
    verify_rocrate_archive,
)
from karius_academic_system.store.schema_v1 import auto_upgrade_legacy_db


class TestObsidianBaseBidirectionalSync(unittest.TestCase):
    def test_base_sync_preserves_custom_keys_formulas_properties_and_views(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base_file = Path(tmp) / "AcademicLibrary.base"
            initial_yaml = """# User customized Obsidian Base
x_user_theme: "academic-dark"
x_custom_meta:
  owner: "Karius"
  pinned: true
filters:
  and:
    - 'status == "active"'
    - not:
        - 'file.hasTag("archived")'
formulas:
  days_old: '(now() - file.ctime).days'
  priority_label: 'if(priority == 1, "High", "Normal")'
properties:
  note.status:
    displayName: "My Custom Status"
    custom_width: 140
  note.advisor:
    displayName: "Faculty Advisor"
views:
  - type: kanban
    name: "My Custom Kanban"
    groupBy:
      property: note.status
      direction: ASC
    groupOrder:
      - Planned
      - In progress
      - Done
    order:
      - file.name
      - note.advisor
    x_view_color: "#22aa88"
  - type: table
    name: "KAS Library"
    sort:
      - property: file.name
        direction: ASC
    order:
      - file.name
      - note.advisor
"""
            base_file.write_text(initial_yaml, encoding="utf-8")

            report = sync_obsidian_base(
                base_file,
                kas_formulas={"word_estimate": "(file.size / 5).round(0)", "days_old": "SHOULD_NOT_OVERWRITE"},
            )
            self.assertTrue(report["ok"])
            self.assertIn("KAS Reading Queue", report["added_views"])
            self.assertIn("KAS Library", report["updated_views"])
            self.assertEqual(set(report["preserved_custom_keys"]), {"x_user_theme", "x_custom_meta"})

            # Re-parse written file from disk to verify lossless round-trip
            reloaded = parse_obsidian_base(base_file)
            self.assertEqual(reloaded["x_user_theme"], "academic-dark")
            self.assertEqual(reloaded["x_custom_meta"], {"owner": "Karius", "pinned": True})
            self.assertEqual(reloaded["filters"]["and"][0], 'status == "active"')
            self.assertEqual(reloaded["filters"]["and"][1], {"not": ['file.hasTag("archived")']})

            # User formulas preserved intact, KAS formula appended non-destructively
            self.assertEqual(reloaded["formulas"]["days_old"], "(now() - file.ctime).days")
            self.assertEqual(reloaded["formulas"]["priority_label"], 'if(priority == 1, "High", "Normal")')
            self.assertEqual(reloaded["formulas"]["word_estimate"], "(file.size / 5).round(0)")

            # User properties preserved without clobbering displayName or custom subkeys
            self.assertEqual(reloaded["properties"]["note.status"]["displayName"], "My Custom Status")
            self.assertEqual(reloaded["properties"]["note.status"]["custom_width"], 140)
            self.assertEqual(reloaded["properties"]["note.advisor"]["displayName"], "Faculty Advisor")
            self.assertEqual(reloaded["properties"]["note.cite_key"]["displayName"], "Cite Key")

            # Views: user custom view intact, existing KAS Library extended non-destructively, new KAS view added
            views_by_name = {v["name"]: v for v in reloaded["views"]}
            self.assertIn("My Custom Kanban", views_by_name)
            self.assertEqual(views_by_name["My Custom Kanban"]["type"], "kanban")
            self.assertEqual(views_by_name["My Custom Kanban"]["x_view_color"], "#22aa88")
            self.assertEqual(views_by_name["My Custom Kanban"]["groupOrder"], ["Planned", "In progress", "Done"])

            kas_lib = views_by_name["KAS Library"]
            self.assertEqual(kas_lib["sort"], [{"property": "file.name", "direction": "ASC"}])
            self.assertIn("note.advisor", kas_lib["order"])
            self.assertIn("note.cite_key", kas_lib["order"])
            self.assertIn("KAS Reading Queue", views_by_name)

            # Imported user edits surfaced cleanly for KAS
            imported = report["imported_user_edits"]
            self.assertEqual(imported["formulas"]["days_old"], "(now() - file.ctime).days")
            self.assertEqual(len(imported["custom_views"]), 1)
            self.assertEqual(imported["custom_views"][0]["name"], "My Custom Kanban")
            self.assertIn("note.advisor", imported["custom_properties"])

    def test_base_sync_creates_new_file_and_roundtrips(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base_file = Path(tmp) / "nested" / "Fresh.base"
            res = sync_obsidian_base(base_file, kas_filters={"and": ['file.ext == "md"']})
            self.assertTrue(res["ok"])
            self.assertTrue(base_file.is_file())
            parsed = parse_obsidian_base(base_file)
            self.assertEqual(parsed["filters"], {"and": ['file.ext == "md"']})
            self.assertEqual(len(parsed["views"]), 2)


class TestObsidianCanvasBidirectionalSync(unittest.TestCase):
    def test_canvas_sync_preserves_layout_colors_groups_custom_fields_and_imports_user_edges(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            canvas_file = Path(tmp) / "ResearchMap.canvas"
            initial_canvas = {
                "x_canvas_theme": "slate",
                "nodes": [
                    {
                        "id": "a111111111111111",
                        "type": "file",
                        "file": "TrietHoc/Kant_1781.md",
                        "x": 420,
                        "y": 180,
                        "width": 380,
                        "height": 240,
                        "color": "4",
                        "x_custom_meta": {"reviewed": True, "priority": 1},
                    },
                    {
                        "id": "b222222222222222",
                        "type": "file",
                        "file": "TrietHoc/Hume_1748.md",
                        "x": 900,
                        "y": 180,
                        "width": 360,
                        "height": 220,
                        "color": "2",
                    },
                    {
                        "id": "g333333333333333",
                        "type": "group",
                        "label": "Triet Hoc Co Dien",
                        "x": 360,
                        "y": 100,
                        "width": 980,
                        "height": 420,
                        "color": "6",
                        "backgroundStyle": "cover",
                    },
                    {
                        "id": "t444444444444444",
                        "type": "text",
                        "text": "Sticky note: compare synthetic a priori vs empiricism",
                        "x": 420,
                        "y": 460,
                        "width": 300,
                        "height": 120,
                        "color": "3",
                    },
                ],
                "edges": [
                    {
                        "id": "e555555555555555",
                        "fromNode": "a111111111111111",
                        "fromSide": "right",
                        "toNode": "b222222222222222",
                        "toSide": "left",
                        "toEnd": "arrow",
                        "color": "5",
                        "label": "responds_to",
                        "x_edge_note": "manual-user-link",
                    }
                ],
            }
            canvas_file.write_text(json.dumps(initial_canvas, ensure_ascii=False, indent=2), encoding="utf-8")

            kas_nodes = [
                {"id": "kas_kant", "type": "file", "file": "TrietHoc/Kant_1781.md", "x": 0, "y": 0, "color": "1"},
                {"id": "kas_hume", "type": "file", "file": "TrietHoc/Hume_1748.md", "x": 0, "y": 0},
                {"id": "kas_popper", "type": "file", "file": "KhoaHoc/Popper_1934.md"},
            ]
            kas_links = [
                {"source": "kas_hume", "target": "kas_popper", "relation": "inspires"},
            ]

            report = sync_obsidian_canvas(canvas_file, nodes=kas_nodes, links=kas_links)
            self.assertTrue(report["ok"])

            reloaded = parse_obsidian_canvas(canvas_file)
            self.assertEqual(reloaded["x_canvas_theme"], "slate")

            nodes_by_id = {n["id"]: n for n in reloaded["nodes"]}
            # Existing Kant node MUST retain user coordinates, size, color, and arbitrary custom JSON fields
            kant = nodes_by_id["a111111111111111"]
            self.assertEqual((kant["x"], kant["y"], kant["width"], kant["height"]), (420, 180, 380, 240))
            self.assertEqual(kant["color"], "4")
            self.assertEqual(kant["x_custom_meta"], {"reviewed": True, "priority": 1})

            # Custom group and user sticky text note preserved 100% intact
            self.assertIn("g333333333333333", nodes_by_id)
            self.assertEqual(nodes_by_id["g333333333333333"]["type"], "group")
            self.assertEqual(nodes_by_id["g333333333333333"]["label"], "Triet Hoc Co Dien")
            self.assertIn("t444444444444444", nodes_by_id)
            self.assertEqual(nodes_by_id["t444444444444444"]["text"], "Sticky note: compare synthetic a priori vs empiricism")

            # New KAS node Popper added
            self.assertEqual(len(report["added_nodes"]), 1)
            self.assertEqual(report["added_nodes"][0]["file"], "KhoaHoc/Popper_1934.md")

            # User-drawn edge Kant -> Hume imported back into KAS AND preserved with all user attributes
            self.assertEqual(len(report["added_edges"]), 1)
            imp_edge = report["added_edges"][0]
            self.assertEqual(imp_edge["fromNode"], "a111111111111111")
            self.assertEqual(imp_edge["toNode"], "b222222222222222")
            self.assertEqual(imp_edge["label"], "responds_to")
            self.assertEqual(imp_edge["from_ref"], "TrietHoc/Kant_1781.md")

            edges_by_id = {e["id"]: e for e in reloaded["edges"]}
            self.assertEqual(edges_by_id["e555555555555555"]["x_edge_note"], "manual-user-link")
            self.assertEqual(edges_by_id["e555555555555555"]["fromSide"], "right")

            # Exported KAS edge Hume -> Popper added with valid node references
            self.assertEqual(len(report["exported_edges"]), 1)
            exp_e = report["exported_edges"][0]
            self.assertEqual(exp_e["fromNode"], "b222222222222222")
            self.assertIn(exp_e["toNode"], nodes_by_id)
            self.assertEqual(exp_e["label"], "inspires")

            # Custom fields reported cleanly
            self.assertEqual(report["preserved_custom_fields"], ["x_canvas_theme", "x_custom_meta", "x_edge_note"])


class TestFairRoCrateExitExport(unittest.TestCase):
    def _build_sample_vault_and_db(self, root: Path) -> tuple[Path, Path]:
        vault = root / "SampleVault"
        vn_folder = unicodedata.normalize("NFD", "Triết Học")
        vn_file = unicodedata.normalize("NFD", "Phê Phán Lý Tính Thuần Túy.md")
        (vault / vn_folder).mkdir(parents=True)
        (vault / "AI").mkdir(parents=True)
        (vault / ".kas_experience").mkdir(parents=True)

        (vault / vn_folder / vn_file).write_text(
            "# Phê Phán Lý Tính Thuần Túy\nBàn về tiên nghiệm và [[Nhận Thức Luận]].\n",
            encoding="utf-8",
        )
        (vault / "AI" / "Attention_2017.txt").write_text(
            "Attention Is All You Need introduces the Transformer architecture.\n",
            encoding="utf-8",
        )
        # Experience lesson containing synthetic secret and personal home path to verify redaction
        (vault / ".kas_experience" / "lesson_security.md").write_text(
            "Never commit sk-test1234567890abcdef or local path C:\\Users\\Alice\\Secrets\\key.pem.\n",
            encoding="utf-8",
        )

        db_path = root / "kas.db"
        conn = sqlite3.connect(str(db_path))
        auto_upgrade_legacy_db(conn, db_file=db_path)
        conn.execute(
            "INSERT INTO notes(note_id, title, body_md, note_type, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
            ("note_1", "Nhận Thức Luận", "Liên kết tới [[Phê Phán Lý Tính Thuần Túy]].", "permanent", "2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z"),
        )
        conn.execute(
            "INSERT INTO citations(doc_uid, cite_key, doi, title, authors_json, year, venue) VALUES (?, ?, ?, ?, ?, ?, ?)",
            ("doc_1", "vaswani2017attention", "10.48550/arXiv.1706.03762", "Attention Is All You Need", '["Ashish Vaswani"]', 2017, "NeurIPS"),
        )
        conn.execute(
            "INSERT INTO knowledge_links(source_kind, source_id, target_kind, target_id, target_raw, relation, weight) VALUES (?, ?, ?, ?, ?, ?, ?)",
            ("note", "note_1", "doc", "doc_1", "Attention", "references", 1.0),
        )
        conn.commit()
        conn.close()
        return vault, db_path

    def test_export_and_verify_clean_rocrate_with_nfc_db_redaction_and_zip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            vault, db_path = self._build_sample_vault_and_db(root)
            crate_dir = root / "exported_crate"

            exp = export_vault_rocrate(
                vault,
                crate_dir,
                db_path=db_path,
                title="Kho Nghiên Cứu Triết Học & AI",
                authors=["Nguyen Van A", "Tran Thi B"],
                include_zip=True,
            )
            self.assertTrue(exp["ok"])
            self.assertGreaterEqual(exp["redactions_applied"], 2)
            self.assertTrue(Path(exp["zip_path"]).is_file())

            # Full cryptographic verification
            ver = verify_rocrate_archive(crate_dir)
            self.assertTrue(ver["ok"], f"Unexpected verify errors: {ver}")
            self.assertTrue(ver["metadata_valid"])
            self.assertEqual(ver["verified_files"], ver["total_files"])
            self.assertGreaterEqual(ver["total_files"], 7)
            self.assertEqual(ver["tampered"], [])
            self.assertEqual(ver["missing"], [])
            self.assertEqual(ver["unlisted"], [])

            # Inspect RO-Crate 1.1 JSON-LD structure
            meta = json.loads((crate_dir / METADATA_FILENAME).read_text(encoding="utf-8"))
            self.assertEqual(meta["@context"], ROCRATE_CONTEXT_1_1)
            by_id = {e["@id"]: e for e in meta["@graph"]}
            self.assertEqual(by_id[METADATA_FILENAME]["about"]["@id"], "./")
            self.assertEqual(by_id["./"]["@type"], "Dataset")
            self.assertEqual(by_id["./"]["name"], "Kho Nghiên Cứu Triết Học & AI")
            self.assertEqual(by_id["./"]["license"]["@id"], "https://creativecommons.org/licenses/by/4.0/")
            self.assertEqual(len(by_id["./"]["author"]), 2)

            # Vietnamese NFC filename preserved in both metadata and manifest
            vn_expected_rel = unicodedata.normalize("NFC", "documents/Triết Học/Phê Phán Lý Tính Thuần Túy.md")
            self.assertIn(vn_expected_rel, by_id)
            self.assertTrue(unicodedata.is_normalized("NFC", vn_expected_rel))
            manifest_txt = (crate_dir / MANIFEST_FILENAME).read_text(encoding="utf-8")
            self.assertIn(vn_expected_rel, manifest_txt)
            self.assertIn(METADATA_FILENAME, manifest_txt)

            # Citations (.bib + .csl.json), notes, graph.json exported
            self.assertIn("bibliography/references.bib", by_id)
            self.assertIn("bibliography/references.csl.json", by_id)
            self.assertIn("graph.json", by_id)
            self.assertIn("experience/lessons.json", by_id)

            # Experience Zero-Leak redaction verified
            exp_txt = (crate_dir / "experience" / "lessons.json").read_text(encoding="utf-8")
            self.assertNotIn("sk-test1234567890abcdef", exp_txt)
            self.assertNotIn("C:\\\\Users\\\\Alice", exp_txt)
            self.assertIn("[REDACTED_OPENAI_KEY]", exp_txt)
            self.assertIn("<USER_HOME>", exp_txt)

            # Zip contains metadata & manifest
            with zipfile.ZipFile(exp["zip_path"], "r") as zf:
                names = set(zf.namelist())
                self.assertIn(METADATA_FILENAME, names)
                self.assertIn(MANIFEST_FILENAME, names)

    def test_verify_rocrate_detects_one_byte_tamper_deleted_and_unlisted_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            vault, db_path = self._build_sample_vault_and_db(root)
            crate_dir = root / "crate_integrity"

            export_vault_rocrate(vault, crate_dir, db_path=db_path, title="Integrity Check")
            self.assertTrue(verify_rocrate_archive(crate_dir)["ok"])

            # 1-byte tamper detection
            target_file = crate_dir / "documents" / "AI" / "Attention_2017.txt"
            orig_bytes = target_file.read_bytes()
            target_file.write_bytes(orig_bytes[:-1] + (b"X" if orig_bytes[-1:] != b"X" else b"Y"))
            tampered_res = verify_rocrate_archive(crate_dir)
            self.assertFalse(tampered_res["ok"])
            self.assertIn("documents/AI/Attention_2017.txt", tampered_res["tampered"])

            # Restore and test missing (deleted) file detection
            target_file.write_bytes(orig_bytes)
            self.assertTrue(verify_rocrate_archive(crate_dir)["ok"])
            target_file.unlink()
            missing_res = verify_rocrate_archive(crate_dir)
            self.assertFalse(missing_res["ok"])
            self.assertIn("documents/AI/Attention_2017.txt", missing_res["missing"])

            # Restore and test unlisted extra file detection
            target_file.write_bytes(orig_bytes)
            (crate_dir / "rogue_unlisted.txt").write_text("intruder", encoding="utf-8")
            unlisted_res = verify_rocrate_archive(crate_dir)
            self.assertFalse(unlisted_res["ok"])
            self.assertIn("rogue_unlisted.txt", unlisted_res["unlisted"])

    def test_path_containment_blocks_traversal_and_symlink_escape(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            crate_dir = root / "crate_jail"
            crate_dir.mkdir()
            with self.assertRaises(ValueError):
                _safe_contained_dest(crate_dir, "../escape.txt")

            vault = root / "vault_sym"
            vault.mkdir()
            (vault / "safe.txt").write_text("safe content", encoding="utf-8")
            outside = root / "outside_secret.txt"
            outside.write_text("outside secret", encoding="utf-8")
            sym_path = vault / "link_out.txt"
            symlink_created = False
            try:
                os.symlink(outside, sym_path)
                symlink_created = True
            except OSError:
                symlink_created = False

            out_crate = root / "out_sym"
            export_vault_rocrate(vault, out_crate)
            ver = verify_rocrate_archive(out_crate)
            self.assertTrue(ver["ok"])
            if symlink_created:
                self.assertFalse((out_crate / "documents" / "link_out.txt").exists())


if __name__ == "__main__":
    unittest.main()

"""Phase 1 Explorer v2, Unified Naming Package, Cached Dedup, Indexer Enrichment & Plugin API v2.1 tests."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any, Dict, List
from unittest import mock

import pytest

from karius_academic_system.core import naming, naming_rules
from karius_academic_system.core.context import VaultContext
from karius_academic_system.core.local_fs import LocalFSBackend
from karius_academic_system.core.plugins import KasPlugin, PluginRegistry, doctor_plugins
from karius_academic_system.ops import auditor, dedup, explorer, explorer_ops, indexer, ingestor, inspector
from karius_academic_system.store.academic_store import AcademicStore


def _make_isolated_vault(tmp_path: Path, name: str = "KhoTest") -> tuple[Path, VaultContext]:
    vault_dir = tmp_path / name
    (vault_dir / "Inbox").mkdir(parents=True)
    (vault_dir / "Archive").mkdir(parents=True)
    (vault_dir / "Inbox" / "keep.md").write_text("# Keep\nUnchanged sentinel file.\n", encoding="utf-8")
    db_path = tmp_path / "data" / "kas.db"
    ctx = VaultContext.for_path(vault_dir, slug="kho-test", name=name, data_dir=tmp_path / "data", db_path=db_path)
    backend = LocalFSBackend(vault_dir)
    idx, _ = indexer.crawl(backend, name, backend.root_id, 0, workers=2)
    with ctx.ensure_db() as db:
        db.import_index_dict(idx)
    return vault_dir, ctx


def test_explorer_o1_sqlite_delta_without_full_db_wipe(tmp_path: Path) -> None:
    vault_dir, ctx = _make_isolated_vault(tmp_path)

    # Seed a sentinel document row that would be wiped/touched if a full DB rebuild happened
    with ctx.open_db() as db:
        sentinel_uid = db.ensure_doc_uid("loc:Inbox/keep.md")
        before_import_ts = db.get_meta("last_import_utc")

    with mock.patch("karius_academic_system.store.sqlite_store.StorageDB.import_index_dict") as m_import:
        # 1. Create folder
        mk = explorer_ops.create_folder("Inbox", "SubFolder", ctx=ctx)
        assert mk["ok"] is True
        assert mk["path"] == "Inbox/SubFolder"

        # 2. Create file
        cf = explorer_ops.create_file("Inbox/SubFolder", "notes.md", "# Hello\n$E=mc^2$\n", ctx=ctx)
        assert cf["ok"] is True
        assert cf["id"] == "loc:Inbox/SubFolder/notes.md"

        # 3. Rename file
        rn = explorer_ops.rename_entry("loc:Inbox/SubFolder/notes.md", "renamed.md", ctx=ctx)
        assert rn["ok"] is True
        assert rn["id"] == "loc:Inbox/SubFolder/renamed.md"

        # 4. Move file
        mv = explorer_ops.move_entries(["loc:Inbox/SubFolder/renamed.md"], "Archive", ctx=ctx)
        assert mv["ok"] is True
        assert mv["moved"][0]["id"] == "loc:Archive/renamed.md"

        # 5. Copy file
        cp = explorer_ops.copy_entries(["loc:Archive/renamed.md"], "Inbox", ctx=ctx)
        assert cp["ok"] is True
        assert cp["copied"][0]["id"] == "loc:Inbox/renamed.md"

        # 6. Delete file
        dl = explorer_ops.delete_entries(["loc:Inbox/renamed.md"], ctx=ctx)
        assert dl["ok"] is True

        # 7. Quarantine file
        qr = explorer_ops.quarantine_entries(["loc:Archive/renamed.md"], ctx=ctx)
        assert qr["ok"] is True

        # Zero full DB wipes / re-imports!
        m_import.assert_not_called()

    with ctx.open_db() as db:
        # Sentinel doc_uid and last_import_utc untouched
        assert db.get_doc_uid("loc:Inbox/keep.md") == sentinel_uid
        assert db.get_meta("last_import_utc") == before_import_ts
        # SubFolder exists in SQLite folders, moved/deleted/quarantined files removed
        assert db._conn.execute("SELECT 1 FROM folders WHERE path = ?", ("KhoTest/Inbox/SubFolder",)).fetchone() is not None
        assert db._conn.execute("SELECT 1 FROM items WHERE id = ?", ("loc:Inbox/renamed.md",)).fetchone() is None
        assert db._conn.execute("SELECT 1 FROM items WHERE id = ?", ("loc:Archive/renamed.md",)).fetchone() is None
        # Undo journal batches recorded
        batches = db.list_undo_batches(limit=20)
        kinds = {b["kind"] for b in batches}
        assert {"explorer_mkdir", "explorer_create", "explorer_rename", "explorer_move", "explorer_copy", "explorer_delete", "explorer_quarantine"}.issubset(kinds)


def test_local_browse_folder_enriched_with_sqlite_academic_metadata(tmp_path: Path) -> None:
    vault_dir, ctx = _make_isolated_vault(tmp_path)
    (vault_dir / "Inbox" / "physics.md").write_text("Phương trình $E = mc^2$ và $\\int_0^1 x\\,dx$.", encoding="utf-8")

    backend = LocalFSBackend(vault_dir)
    with ctx.open_db() as db:
        indexer.crawl(backend, ctx.name, backend.root_id, 0, workers=2, db=db)
        with AcademicStore(db=db) as astore:
            astore.set_starred("loc:Inbox/physics.md", True)
            astore.update_reading_state("loc:Inbox/physics.md", status="reading", progress=60.0)
            astore.set_document_tags("loc:Inbox/physics.md", ["physics/relativity"])

    root_res = explorer.browse_folder("", ctx=ctx)
    assert root_res["ok"] is True
    inbox_entry = next(e for e in root_res["entries"] if e["name"] == "Inbox")
    assert inbox_entry["is_folder"] is True
    assert inbox_entry["child_files"] == 2
    assert inbox_entry["child_folders"] == 0

    sub_res = explorer.browse_folder("Inbox", ctx=ctx)
    phys = next(e for e in sub_res["entries"] if e["name"] == "physics.md")
    assert phys["doc_uid"] != ""
    assert phys["reading_status"] == "reading"
    assert phys["is_starred"] is True
    assert phys["language"] == "vi"
    assert phys["formula_count"] >= 2
    assert "physics/relativity" in phys["tags"]
    assert "lang:vi" in phys["tags"]


def test_faceted_search_exceeds_1000_items_and_filters_all_facets(tmp_path: Path) -> None:
    vault_dir = tmp_path / "LargeVault"
    vault_dir.mkdir()
    ctx = VaultContext.for_path(vault_dir, slug="large-vault", name="LargeVault", data_dir=tmp_path / "data", db_path=tmp_path / "data" / "kas.db")

    items: List[Dict[str, Any]] = []
    for i in range(1120):
        ext = "pdf" if i % 2 == 0 else "md"
        items.append({
            "id": f"loc:item_{i:04d}.{ext}",
            "name": f"Document_{i:04d}.{ext}",
            "mimeType": "application/pdf" if ext == "pdf" else "text/markdown",
            "size": 1000 + i,
            "modifiedTime": "2026-12-01T10:00:00Z",
        })

    with ctx.ensure_db() as db:
        db.import_index_dict({"LargeVault": {"id": "loc:.", "depth": 0, "items": items}})
        target_id = "loc:item_1080.pdf"
        db.upsert_doc_chunks(target_id, "Phương trình Schrödinger $i\\hbar \\frac{\\partial}{\\partial t}\\psi = \\hat{H}\\psi$.", language="vi")
        db.set_document_tags(target_id, ["lang:vi", "quantum/mechanics"])
        db.set_document_tags("loc:item_1082.pdf", ["lang:vi", "excluded-tag"])
        with AcademicStore(db=db) as astore:
            astore.set_starred(target_id, True)
            astore.update_reading_state(target_id, status="reading", progress=50.0)
            col = astore.upsert_collection("Quantum Pack", doc_uids=[target_id])
            astore.upsert_note("Quantum Note", "Notes on wave function.", doc_uid_or_item_id=target_id)
            col_id = col["col_id"]

    # 1. Verify NO 1,000-row cap
    res_all = explorer_ops.faceted_search(limit=50, offset=1050, sort_by="name", sort_dir="asc", ctx=ctx)
    assert res_all["ok"] is True
    assert res_all["total"] == 1120
    assert res_all["shown"] == 50

    # 2. Verify all new pure-SQL facets
    res_filtered = explorer_ops.faceted_search(
        lang="vi",
        has_formulas=True,
        collection_id=col_id,
        tags=["quantum/mechanics"],
        exclude_tags=["excluded-tag"],
        ext_category="document",
        reading_status="reading",
        is_starred=True,
        has_notes=True,
        indexed_status="indexed",
        ctx=ctx,
    )
    assert res_filtered["total"] == 1
    assert res_filtered["items"][0]["item_id"] == target_id


def test_core_naming_split_compatibility_and_render_citation_filename() -> None:
    # Shim must stay < 80 LOC
    shim_path = Path(naming_rules.__file__)
    assert len(shim_path.read_text(encoding="utf-8").splitlines()) < 80

    # 100% symbol identity between `core.naming` and `core.naming_rules`
    for sym in naming.__all__:
        assert hasattr(naming_rules, sym), f"Missing symbol in shim: {sym}"
        assert getattr(naming_rules, sym) is getattr(naming, sym)

    # Canonical `render_citation_filename(author, year, title, ext)`
    apa_rules = naming.preset_rules("academic_citation_apa")
    apa_name = naming.render_citation_filename("Immanuel Kant", 1781, "Critique of Pure Reason", ".pdf", rules=apa_rules)
    assert apa_name == "Immanuel Kant (1781) - Critique of Pure Reason.pdf"

    v6_rules = naming.preset_rules("academic_v6")
    v6_name = naming.render_citation_filename(["Ashish Vaswani", "Noam Shazeer"], 2017, "Attention Is All You Need", "PDF", rules=v6_rules)
    assert v6_name.endswith(".pdf")
    assert "2017" in v6_name
    assert "Ashish Vaswani" in v6_name


def test_dedup_cached_sha256_reuse_and_invalidation(tmp_path: Path) -> None:
    vault_dir = tmp_path / "DedupVault"
    vault_dir.mkdir()
    ctx = VaultContext.for_path(vault_dir, slug="dedup-vault", name="DedupVault", data_dir=tmp_path / "data", db_path=tmp_path / "data" / "kas.db")

    payload = b"Identical academic paper content for SHA-256 test."
    digest = hashlib.sha256(payload).hexdigest()
    mod = "2026-12-01T12:00:00Z"

    keep_it = {"id": "f_keep", "name": "Paper - Author.pdf", "mimeType": "application/pdf", "size": len(payload), "modifiedTime": mod}
    dup_it = {"id": "f_dup", "name": "Paper - Author (1).pdf", "mimeType": "application/pdf", "size": len(payload), "modifiedTime": mod}

    with ctx.ensure_db() as db:
        db.import_index_dict({"DedupVault": {"id": "root", "depth": 0, "items": [keep_it, dup_it]}})
        db.upsert_doc_chunks("f_keep", "text", size=len(payload), modified_time=mod, sha256=digest)
        db.upsert_doc_chunks("f_dup", "text", size=len(payload), modified_time=mod, sha256=digest)

    class CountingDrive:
        def __init__(self) -> None:
            self.downloads = 0

        def download(self, fid: str, out: Path) -> Path:
            self.downloads += 1
            out.write_bytes(payload)
            return out

    fake_drive = CountingDrive()
    groups = [{"size": len(payload), "kind": "duplicate", "keep": ("DedupVault", keep_it), "extra": [("DedupVault", dup_it)]}]

    # 1. Cache hit -> ZERO downloads!
    verified, rejected = dedup.verify_groups_sha256(groups, drive=fake_drive, require_verified=True, ctx=ctx)  # type: ignore[arg-type]
    assert len(verified) == 1
    assert rejected == []
    assert verified[0]["sha256"] == digest
    assert fake_drive.downloads == 0

    # 2. Change mtime on dup -> cache miss only for dup (1 download!)
    dup_changed = {**dup_it, "modifiedTime": "2026-12-02T00:00:00Z"}
    groups_changed = [{"size": len(payload), "kind": "duplicate", "keep": ("DedupVault", keep_it), "extra": [("DedupVault", dup_changed)]}]
    verified2, rejected2 = dedup.verify_groups_sha256(groups_changed, drive=fake_drive, require_verified=True, ctx=ctx)  # type: ignore[arg-type]
    assert len(verified2) == 1
    assert rejected2 == []
    assert fake_drive.downloads == 1


def test_inspector_sqlite_first_and_ingestor_smart_rules_routing(tmp_path: Path) -> None:
    vault_dir, ctx = _make_isolated_vault(tmp_path)
    stats = inspector.get_vault_stats(ctx=ctx)
    assert stats["data_source"] == "sqlite"
    assert stats["total_files"] == 1

    hits = inspector.search_index(None, query="keep", ctx=ctx)
    assert len(hits) == 1
    assert hits[0]["id"] == "loc:Inbox/keep.md"

    # Ingestor delegates to smart_rules + taxonomy (no legacy TOPIC_ROUTES drift)
    assert not hasattr(ingestor, "TOPIC_ROUTES")
    sample_idx = {
        "[A] STORAGE": {"id": "r", "depth": 0, "items": []},
        "[A] STORAGE/[02] NGHIÊN CỨU": {"id": "d2", "depth": 1, "items": []},
        "[A] STORAGE/[05] SƯU TẦM/[01] SÁCH/[14] SỨC KHOẺ - Y HỌC": {"id": "d14", "depth": 3, "items": []},
    }
    assert ingestor.auto_classify_destination("paper.pdf", "DOI: 10.1000/test", "application/pdf", sample_idx) == "[A] STORAGE/[02] NGHIÊN CỨU"
    assert ingestor.auto_classify_destination("Atlas Giải Phẫu.pdf", "y hoc anatomy", "application/pdf", sample_idx) == "[A] STORAGE/[05] SƯU TẦM/[01] SÁCH/[14] SỨC KHOẺ - Y HỌC"

    # Auditor works cleanly after CC refactoring
    issues = auditor.audit(sample_idx, check_structure=False, vault_mode="academic_v6")
    assert isinstance(issues, list)


class _V21EightHookPlugin(KasPlugin):
    name = "v21-full-hooks"
    version = "2.1.0"
    description = "Plugin implementing all 8 Plugin API v2.1 hooks."
    author = "KAS Wave 2A"

    def register_file_parsers(self) -> Dict[str, Any]:
        return {".xnote": lambda p: Path(p).read_text(encoding="utf-8")}

    def register_smart_rules(self) -> List[Dict[str, Any]]:
        return [{"id": "r-v21", "name": "Test Rule", "enabled": True, "priority": 50, "conditions": {"ext_in": ["xnote"]}, "actions": {}}]

    def register_mcp_tools(self) -> List[Dict[str, Any]]:
        return [{"name": "plugin_v21_ping", "description": "Ping", "inputSchema": {"type": "object", "properties": {}}, "handler": lambda a: {"ok": True}}]

    def register_backends(self) -> Dict[str, Any]:
        return {"mockcloud": lambda **kw: kw}

    def register_ingestors(self) -> Dict[str, Any]:
        return {"mocksrc": lambda x: x}

    def register_rag_rerankers(self) -> Dict[str, Any]:
        return {"mock_rerank": lambda q, h: h}

    def register_translators(self) -> Dict[str, Any]:
        return {"argos_local": {"engine": "argos", "translate": lambda text, src, dst: f"[{dst}]{text}"}}

    def register_visual_renderers(self) -> Dict[str, Any]:
        return {"mermaid_svg": lambda spec: f"<svg>{spec}</svg>"}


def test_plugin_api_v21_eight_hooks_registration(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("KAS_CONFIG_DIR", str(tmp_path / "cfg"))
    reg = PluginRegistry()
    rec = reg.register_plugin(_V21EightHookPlugin(), source="programmatic")

    expected_caps = {
        "file_parsers",
        "smart_rules",
        "mcp_tools",
        "backends",
        "ingestors",
        "rag_rerankers",
        "translators",
        "visual_renderers",
    }
    assert set(rec.capabilities) == expected_caps

    tr = reg.get_translator("argos_local")
    assert tr is not None
    assert tr["engine"] == "argos"
    assert "argos_local" in reg.get_translators()

    vr = reg.get_visual_renderer("mermaid_svg")
    assert vr is not None
    assert vr("graph TD") == "<svg>graph TD</svg>"
    assert "mermaid_svg" in reg.get_visual_renderers()

    diag = doctor_plugins(registry=reg)
    assert diag["ok"] is True
    assert diag["plugin_api_version"] == 2
    assert diag["plugin_api_spec"] == "2.2"
    assert diag["hooks_count"] == 9
    assert "argos_local" in diag["active_capabilities"]["translators"]
    assert "mermaid_svg" in diag["active_capabilities"]["visual_renderers"]

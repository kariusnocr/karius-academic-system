"""Regression tests for KAS v2.0.1 Wave 1B fixes (C1, H1..H6, M7..M12, L4)."""

from __future__ import annotations

import io
import sqlite3
import struct
import subprocess
import sys
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any, Dict, List

import pytest

from karius_academic_system.ai.rag import hybrid_search
from karius_academic_system.media.readers import pdf as pdf_reader
from karius_academic_system.media.readers.ooxml import OMML_NS, omml_element_to_latex
from karius_academic_system.ops import graph_ppr
from karius_academic_system.ops.kg.triples import index_document_triples
from karius_academic_system.ops.knowledge_graph import KnowledgeGraphEngine
from karius_academic_system.store import schema_v1, schema_v2
from karius_academic_system.store.kg_triples_repo import (
    ensure_kg_triples_tables,
    get_entity_synonyms,
    get_triples_for_doc,
    upsert_entity_synonyms,
    upsert_triples,
)
from karius_academic_system.store.schema_v2 import RETIRED_V1_TABLES, SCHEMA_V2_VERSION
from karius_academic_system.store.schema_v10 import _upgrade_document_tags_table
from karius_academic_system.store.sqlite_store import StorageDB
from karius_academic_system.studio.builders.data_biblio_builder import _csv_safe_cell, build_csv, build_xlsx
from karius_academic_system.studio.builders.docx_builder import build_docx, verify_docx
from karius_academic_system.studio.builders.docx_elements import W_NS
from karius_academic_system.studio.core._formula_si import check_si_dimensions
from karius_academic_system.studio.core.formula_omml import latex_to_omml_xml, omml_xml_to_latex
from karius_academic_system.studio.core.ir import (
    BlockType,
    CanonicalDocument,
    DocBlock,
    DocumentMetadata,
    FormulaData,
    TableData,
)
from karius_academic_system.studio.core.translator import (
    AcademicGlossary,
    HostAIBackend,
    apply_translated_packet,
    build_host_ai_packet,
    translate_document,
)
from karius_academic_system.studio.ingestors.universal_ingestor import (
    ArchiveSecurityError,
    _read_zip_entry_bounded,
    extract_zip_archive_to_document,
    safe_extract_archive,
)


def _seed_doc(db: StorageDB, item_id: str, name: str, content: str, *, parent_path: str = "Vault/Papers") -> str:
    with db._lock:
        db._conn.execute(
            "INSERT OR REPLACE INTO items(id, parent_path, name, name_ascii, mime_type, size, modified_time) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (item_id, parent_path, name, name.lower(), "text/markdown", len(content), "2026-12-31T00:00:00Z"),
        )
        db._conn.commit()
    uid = db.ensure_doc_uid(item_id)
    db.upsert_doc_chunks(item_id, content, chunks=[(1, name, content)])
    return uid


# ---------------------------------------------------------------------------
# C1: Cold-import circular import crash in ops/graph_ppr.py
# ---------------------------------------------------------------------------
def test_c1_cold_import_ops_graph_ppr_in_fresh_subprocess() -> None:
    proc = subprocess.run(
        [sys.executable, "-c", "import karius_academic_system.ops.graph_ppr as gp; assert callable(gp.two_tier_hipporag_ppr)"],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert proc.returncode == 0, f"Cold import failed:\nSTDOUT: {proc.stdout}\nSTDERR: {proc.stderr}"


# ---------------------------------------------------------------------------
# H1: hybrid_search(multi_hop_triples=True) invokes two_tier_hipporag_ppr & enforces filters
# ---------------------------------------------------------------------------
def test_h1_hybrid_search_multi_hop_surfaces_zero_overlap_bridge_and_enforces_filters(tmp_path: Path) -> None:
    db_path = tmp_path / "hippo_h1.db"
    with StorageDB(db_path) as db:
        uid_seed = _seed_doc(
            db,
            "it_seed",
            "AstralFormer.md",
            "AstralFormer uses Hyperbolic Cone Routing for citation encoding.",
            parent_path="Vault/Allowed",
        )
        # Zero lexical overlap with query "AstralFormer empirical latency benchmark?"
        uid_bridge = _seed_doc(
            db,
            "it_bridge",
            "Routing_Proof.md",
            "Hyperbolic Cone Routing optimizes CiteGraph-9K stability.",
            parent_path="Vault/Allowed",
        )
        # Second bridge document in a different branch to verify filter enforcement
        uid_blocked = _seed_doc(
            db,
            "it_blocked",
            "Secret_Routing.md",
            "Hyperbolic Cone Routing extends Quantum Lattice Sketching.",
            parent_path="Vault/Restricted",
        )
        # Distractors that lexically match the query terms so flat search fills top-2 without uid_bridge
        _seed_doc(
            db,
            "it_dist1",
            "Latency_Survey.md",
            "Empirical latency benchmark evaluation and latency measurements for software systems.",
            parent_path="Vault/Allowed",
        )
        _seed_doc(
            db,
            "it_dist2",
            "Benchmark_Notes.md",
            "Empirical benchmark latency report comparing database retrieval speeds.",
            parent_path="Vault/Allowed",
        )
        index_document_triples(db, uid_seed, "AstralFormer uses Hyperbolic Cone Routing.")
        index_document_triples(db, uid_bridge, "Hyperbolic Cone Routing optimizes CiteGraph-9K.")
        index_document_triples(db, uid_blocked, "Hyperbolic Cone Routing extends Quantum Lattice Sketching.")
        db.set_document_tags("it_blocked", ["secret"])

        query = "AstralFormer empirical latency benchmark?"
        flat = hybrid_search(query, db=db, limit=3, rerank=False, multi_hop_triples=False)
        flat_uids = [r["doc_uid"] for r in flat["results"]]
        assert uid_seed in flat_uids
        assert uid_bridge not in flat_uids

        mh = hybrid_search(query, db=db, limit=4, rerank=True, multi_hop_triples=True)
        assert mh["multi_hop_triples_applied"] is True
        mh_uids = [r["doc_uid"] for r in mh["results"]]
        assert uid_seed in mh_uids
        assert uid_bridge in mh_uids
        bridge_hit = next(r for r in mh["results"] if r["doc_uid"] == uid_bridge)
        assert bridge_hit.get("multi_hop_lane") is True

        # Active branch filter must exclude uid_blocked
        mh_branch = hybrid_search(
            query, db=db, limit=6, branch="Vault/Allowed", multi_hop_triples=True
        )
        branch_uids = [r["doc_uid"] for r in mh_branch["results"]]
        assert uid_bridge in branch_uids
        assert uid_blocked not in branch_uids

        # Active exclude_tags filter must exclude uid_blocked
        mh_excl = hybrid_search(
            query, db=db, limit=6, exclude_tags=["secret"], multi_hop_triples=True
        )
        excl_uids = [r["doc_uid"] for r in mh_excl["results"]]
        assert uid_bridge in excl_uids
        assert uid_blocked not in excl_uids


# ---------------------------------------------------------------------------
# H2: StorageDB forwards use_schema_v2 cleanly
# ---------------------------------------------------------------------------
def test_h2_storage_db_forwards_use_schema_v2(tmp_path: Path) -> None:
    v2_path = tmp_path / "fresh_v2.db"
    with StorageDB(v2_path, use_schema_v2=True) as db:
        assert db.schema_version() == SCHEMA_V2_VERSION
        status = db.schema_v2_status()
        assert status["is_clean_v2"] is True
        assert status["retired_tables_present"] == []
        tables = {
            str(r[0])
            for r in db._conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        assert RETIRED_V1_TABLES.isdisjoint(tables)

    # Reopening without flag stays clean v2
    with StorageDB(v2_path) as db2:
        assert db2.schema_version() == SCHEMA_V2_VERSION

    # Default remains legacy-compatible v10
    v10_path = tmp_path / "default_v10.db"
    with StorageDB(v10_path) as db10:
        assert db10.schema_version() == 10


# ---------------------------------------------------------------------------
# H3: Zip-Bomb spoofed header, sibling nested ZIP cumulative cap, nested ratio
# ---------------------------------------------------------------------------
def _spoof_zip_uncompressed_size(zip_bytes: bytes, fake_size: int) -> bytes:
    """Mutate both local file header and central directory uncompressed size fields."""
    data = bytearray(zip_bytes)
    # Local file header signature PK\x03\x04 -> uncompressed size at offset +22 (4 bytes LE)
    lfh = data.find(b"PK\x03\x04")
    assert lfh >= 0
    struct.pack_into("<I", data, lfh + 22, fake_size)
    # Central directory signature PK\x01\x02 -> uncompressed size at offset +24 (4 bytes LE)
    cdh = data.find(b"PK\x01\x02")
    assert cdh >= 0
    struct.pack_into("<I", data, cdh + 24, fake_size)
    return bytes(data)


def test_h3_zip_bomb_spoofed_header_sibling_cap_and_nested_ratio(tmp_path: Path) -> None:
    # 1. Spoofed ZIP header where declared file_size=10 but actual stream is 200 KB of zeros
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("bomb.txt", b"A" * (200 * 1024))
    spoofed_path = tmp_path / "spoofed.zip"
    spoofed_path.write_bytes(_spoof_zip_uncompressed_size(buf.getvalue(), 10))

    doc, warns = extract_zip_archive_to_document(spoofed_path, max_total_bytes=64 * 1024, max_ratio=50.0)
    assert doc.metadata.extra["archive_entry_count"] == 0
    assert any("bomb.txt" in w for w in warns)

    # Also verify _read_zip_entry_bounded streaming guard directly when info.file_size is spoofed to 10
    class _FakeZip:
        def open(self, _info: Any, _mode: str = "r") -> io.BytesIO:
            return io.BytesIO(b"Z" * (200 * 1024))

    fake_info = zipfile.ZipInfo("spoofed_stream.txt")
    fake_info.file_size = 10
    fake_info.compress_size = 500
    with pytest.raises(ArchiveSecurityError):
        _read_zip_entry_bounded(_FakeZip(), fake_info, remaining_bytes=64 * 1024, max_ratio=50.0)  # type: ignore[arg-type]

    # 2. Sibling nested ZIPs must share cumulative total_read budget
    inner_buf = io.BytesIO()
    with zipfile.ZipFile(inner_buf, "w", compression=zipfile.ZIP_STORED) as izf:
        izf.writestr("payload.txt", b"X" * 6000)
    inner_bytes = inner_buf.getvalue()

    sib_path = tmp_path / "siblings.zip"
    with zipfile.ZipFile(sib_path, "w", compression=zipfile.ZIP_STORED) as ozf:
        for i in range(4):
            ozf.writestr(f"part_{i}.zip", inner_bytes)

    # Budget allows at most 1 nested zip (raw ~6KB + extracted 6KB = ~12KB), must cap subsequent siblings
    doc_sib, warns_sib = extract_zip_archive_to_document(sib_path, max_total_bytes=15000, max_ratio=100.0)
    assert doc_sib.metadata.extra["archive_entry_count"] <= 1
    assert len(warns_sib) >= 1

    # 3. 2-level nested Zip-Bomb blocked by cumulative outer_archive_bytes ratio in safe_extract_archive
    lvl1 = io.BytesIO()
    with zipfile.ZipFile(lvl1, "w", compression=zipfile.ZIP_DEFLATED) as z1:
        # Each file expands to 30KB with ~10x compression? No, incompressible-ish? Use zeros so 2-level > 100x outer
        z1.writestr("a.txt", b"0" * 40000)
        z1.writestr("b.txt", b"0" * 40000)
    lvl2_path = tmp_path / "nested_bomb.zip"
    with zipfile.ZipFile(lvl2_path, "w", compression=zipfile.ZIP_DEFLATED) as z2:
        z2.writestr("inner.zip", lvl1.getvalue())

    # Outer zip is ~250 bytes; total extracted > 80KB (>64KB threshold) -> ratio > 300 > max_ratio=10
    with pytest.raises(ArchiveSecurityError):
        safe_extract_archive(lvl2_path, tmp_path / "out_bomb", max_ratio=10.0)

    # Tiny valid 2-level zip (total < 64KB) still extracts cleanly
    tiny_in = io.BytesIO()
    with zipfile.ZipFile(tiny_in, "w", compression=zipfile.ZIP_DEFLATED) as tz1:
        tz1.writestr("note.txt", b"hello academic world")
    tiny_out = tmp_path / "tiny_valid.zip"
    with zipfile.ZipFile(tiny_out, "w", compression=zipfile.ZIP_DEFLATED) as tz2:
        tz2.writestr("inner.zip", tiny_in.getvalue())
    extracted = safe_extract_archive(tiny_out, tmp_path / "out_tiny", max_ratio=10.0)
    assert len(extracted) == 1
    assert extracted[0].read_text(encoding="utf-8") == "hello academic world"


# ---------------------------------------------------------------------------
# H4: Pre-unlock glossary.enforce preserves formulas/URLs/wikilinks + TM refuses broken tokens
# ---------------------------------------------------------------------------
def test_h4_translator_pre_unlock_glossary_and_tm_poisoning_guard() -> None:
    doc = CanonicalDocument(
        metadata=DocumentMetadata(title="Energy Study", language="en"),
        blocks=[
            DocBlock(
                BlockType.PARAGRAPH,
                text="The energy obeys $E_{energy} = mc^2$, see [[energy]], `energy`, and https://energy.org/docs.",
            )
        ],
    )
    glossary = AcademicGlossary(terms={"energy": "năng lượng"}, source_lang="en", target_lang="vi")
    packet = build_host_ai_packet(doc, source_lang="en", target_lang="vi", glossary=glossary)
    for item in packet["items"]:
        # Simulate backend leaving "energy" untranslated in prose while keeping lock tokens intact
        item["translated_text"] = item["locked_text"].replace("The ", "Giá trị ")

    out_doc, qa = apply_translated_packet(doc, packet, glossary=glossary)
    body = out_doc.blocks[0].plain_text()
    assert qa.passed is True
    assert "Giá trị năng lượng obeys" in body
    assert "$E_{energy} = mc^2$" in body
    assert "[[energy]]" in body
    assert "`energy`" in body
    assert "https://energy.org/docs" in body

    # Broken backend dropping formula/lock placeholders must NEVER be cached into SQLite TM
    with StorageDB(Path(":memory:")) as tm_db:
        broken_backend = HostAIBackend(callback=lambda text, _s, _t, _g: "Ban dich bi mat cong thuc")
        _, bad_qa = translate_document(
            doc,
            source_lang="en",
            target_lang="vi",
            backend=broken_backend,
            glossary=glossary,
            tm_conn=tm_db._conn,
            use_tm=True,
        )
        assert bad_qa.formula_lock_intact is False
        rows = tm_db._conn.execute("SELECT source_text, translated_text FROM translation_memory").fetchall()
        # Only title (which had no formula/lock tokens) may be cached; body block with dropped tokens must NOT be cached
        assert all("Ban dich bi mat cong thuc" not in r[1] or "KAS_FORMULA" not in r[0] for r in rows)
        assert not any("KAS_FORMULA" in r[0] or "KAS_LOCK" in r[0] for r in rows)


# ---------------------------------------------------------------------------
# H5 & M10: build_xlsx strict numeric & CSV leading space/newline escaping
# ---------------------------------------------------------------------------
def test_h5_m10_xlsx_strict_numbers_and_csv_leading_whitespace_escape(tmp_path: Path) -> None:
    doc = CanonicalDocument(
        metadata=DocumentMetadata(title="Data Table"),
        blocks=[
            DocBlock(
                BlockType.TABLE,
                table_data=TableData(
                    table_id="t1",
                    rows=[
                        ["Metric", "Value"],
                        ["p_val", "0.05"],
                        ["neg_val", "-0.25"],
                        ["zero", "0"],
                        ["underscore_num", "1_000"],
                        ["code_id", "2024_05"],
                        ["zip_code", "007"],
                        ["formula_sp", " =1+1"],
                        ["formula_nl", "\n=1+1"],
                        ["formula_plus", " +SUM(A1:A2)"],
                        ["plain_neg", "-42.5"],
                    ],
                ),
            )
        ],
    )
    xlsx_path = build_xlsx(doc, tmp_path / "metrics.xlsx")
    with zipfile.ZipFile(xlsx_path, "r") as zf:
        sheet2 = zf.read("xl/worksheets/sheet2.xml").decode("utf-8")
    root = ET.fromstring(sheet2)
    ns = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
    cells: Dict[str, tuple[str, str]] = {}
    for c in root.iter(f"{ns}c"):
        ref = c.attrib["r"]
        ctype = c.attrib.get("t", "")
        txt = "".join(c.itertext())
        cells[ref] = (ctype, txt)

    assert cells["B2"] == ("n", "0.05")
    assert cells["B3"] == ("n", "-0.25")
    assert cells["B4"] == ("n", "0")
    assert cells["B5"] == ("inlineStr", "1_000")
    assert cells["B6"] == ("inlineStr", "2024_05")
    assert cells["B7"] == ("inlineStr", "007")

    assert _csv_safe_cell(" =1+1") == "' =1+1"
    assert _csv_safe_cell("\n=1+1") == "'\n=1+1"
    assert _csv_safe_cell(" +SUM(A1:A2)") == "' +SUM(A1:A2)"
    assert _csv_safe_cell(" @cmd") == "' @cmd"
    assert _csv_safe_cell("-42.5") == "-42.5"
    assert _csv_safe_cell("+3.14") == "+3.14"

    csv_path = build_csv(doc, tmp_path / "metrics.csv")
    csv_text = csv_path.read_text(encoding="utf-8-sig")
    assert "' =1+1" in csv_text
    assert "'\n=1+1" in csv_text


# ---------------------------------------------------------------------------
# H6: Unique Word bookmark IDs/names and auto-incremented (1), (2), (3) equations
# ---------------------------------------------------------------------------
def test_h6_docx_unique_bookmarks_and_sequential_equation_numbers(tmp_path: Path) -> None:
    doc = CanonicalDocument(
        metadata=DocumentMetadata(title="Multi Equation Test", language="en"),
        blocks=[
            DocBlock(
                BlockType.EQUATION,
                text=r"E = mc^2 \label{eq:energy}",
                formula_data=FormulaData(raw=r"$$E = mc^2 \label{eq:energy}$$", latex=r"E = mc^2 \label{eq:energy}"),
            ),
            DocBlock(
                BlockType.EQUATION,
                text=r"F = ma \label{eq:force}",
                formula_data=FormulaData(raw=r"$$F = ma \label{eq:force}$$", latex=r"F = ma \label{eq:force}"),
            ),
            DocBlock(
                BlockType.EQUATION,
                text=r"p = mv \label{eq:energy}",
                formula_data=FormulaData(raw=r"$$p = mv \label{eq:energy}$$", latex=r"p = mv \label{eq:energy}"),
            ),
        ],
    )
    out_docx = build_docx(doc, tmp_path / "multi_eq.docx", include_cover=False, include_toc=False)
    assert verify_docx(out_docx)["ok"] is True

    with zipfile.ZipFile(out_docx, "r") as zf:
        root = ET.fromstring(zf.read("word/document.xml"))
    starts = [el for el in root.iter(f"{{{W_NS}}}bookmarkStart")]
    ids = [el.attrib[f"{{{W_NS}}}id"] for el in starts]
    names = [el.attrib[f"{{{W_NS}}}name"] for el in starts]
    assert len(starts) == 3
    assert len(set(ids)) == 3
    assert len({nm.lower() for nm in names}) == 3
    assert names[0] == "eq_energy"
    assert names[1] == "eq_force"
    assert names[2] == "eq_energy_2"

    all_text = "".join(t.text or "" for t in root.iter(f"{{{W_NS}}}t"))
    assert "(1)" in all_text and "(2)" in all_text and "(3)" in all_text


# ---------------------------------------------------------------------------
# M7: SI operator precedence & tight-space multiplication
# ---------------------------------------------------------------------------
def test_m7_si_dimensions_precedence_and_tight_space() -> None:
    clean_findings = check_si_dimensions("10 m/s * 2 s + 5 m")
    assert not any(f["code"] == "dimensional_mismatch" for f in clean_findings)

    clean_rev = check_si_dimensions("5 m + 10 m/s * 2 s")
    assert not any(f["code"] == "dimensional_mismatch" for f in clean_rev)

    valid_tight = check_si_dimensions("2 kg*3 m/s^2 = 6 N")
    assert not any(f["code"] == "dimensional_mismatch" for f in valid_tight)

    bad_tight = check_si_dimensions("2 kg*3 m = 6 N")
    assert any(f["code"] == "dimensional_mismatch" for f in bad_tight)


# ---------------------------------------------------------------------------
# M8: Legacy v4 document_tags upgrade with case-only duplicate tags "AI" vs "ai"
# ---------------------------------------------------------------------------
def test_m8_v4_document_tags_case_duplicate_upgrade() -> None:
    conn = sqlite3.connect(":memory:")
    try:
        conn.executescript(
            """
            CREATE TABLE documents (doc_uid TEXT PRIMARY KEY, item_id TEXT NOT NULL UNIQUE);
            CREATE TABLE tags (tag_id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL UNIQUE);
            CREATE TABLE document_tags (
                doc_uid TEXT NOT NULL,
                tag_id INTEGER NOT NULL REFERENCES tags(tag_id) ON DELETE CASCADE,
                created_at TEXT NOT NULL DEFAULT '',
                PRIMARY KEY (doc_uid, tag_id)
            );
            INSERT INTO documents(doc_uid, item_id) VALUES ('doc_1', 'item_1');
            INSERT INTO tags(tag_id, name) VALUES (1, 'AI'), (2, 'ai'), (3, 'ML');
            INSERT INTO document_tags(doc_uid, tag_id, created_at) VALUES
                ('doc_1', 1, '2025-01-01T00:00:00Z'),
                ('doc_1', 2, '2025-01-02T00:00:00Z'),
                ('doc_1', 3, '2025-01-03T00:00:00Z');
            """
        )
        _upgrade_document_tags_table(conn)
        rows = conn.execute("SELECT file_id, tag, source FROM document_tags ORDER BY tag").fetchall()
        assert rows == [("item_1", "ai", "legacy"), ("item_1", "ml", "legacy")]
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# M9: kg_triples_repo commit=False preserves outer transaction rollback
# ---------------------------------------------------------------------------
def test_m9_kg_triples_repo_commit_false_preserves_rollback() -> None:
    conn = sqlite3.connect(":memory:")
    try:
        ensure_kg_triples_tables(conn)
        conn.execute("CREATE TABLE outer_probe (k TEXT PRIMARY KEY)")
        conn.commit()

        conn.execute("INSERT INTO outer_probe(k) VALUES ('pending')")
        upsert_triples(
            conn,
            [{"head_entity": "A", "relation": "uses", "tail_entity": "B", "doc_uid": "d1"}],
            commit=False,
        )
        upsert_entity_synonyms(conn, [("A", "Alpha", 0.91)], commit=False)
        conn.rollback()

        assert conn.execute("SELECT COUNT(*) FROM outer_probe").fetchone()[0] == 0
        assert get_triples_for_doc(conn, "d1") == []
        assert get_entity_synonyms(conn, "A") == []
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# M11: Obsidian export_obsidian_vault rejects folder_path traversal
# ---------------------------------------------------------------------------
def test_m11_obsidian_export_blocks_folder_path_traversal(tmp_path: Path) -> None:
    db_path = tmp_path / "obs.db"
    out_dir = tmp_path / "vault_out"
    with StorageDB(db_path) as db:
        kg = KnowledgeGraphEngine(db)
        kg.upsert_note("Evil Note", "content", folder_path="../escape")
        with pytest.raises(ValueError, match="traversal|escapes"):
            kg.export_obsidian_vault(out_dir, include_doc_digests=False)
    assert not (tmp_path / "escape").exists()


# ---------------------------------------------------------------------------
# M12: OMML \left\{...\right\} escape & \mathbf/\mathcal/\boldsymbol/\displaystyle/\limits
# ---------------------------------------------------------------------------
def test_m12_omml_brace_escape_and_style_macro_unwrapping() -> None:
    brace_omml = (
        f'<m:oMath xmlns:m="{OMML_NS}">'
        '<m:d><m:dPr><m:begChr m:val="{"/><m:endChr m:val="}"/></m:dPr>'
        "<m:e><m:r><m:t>x</m:t></m:r></m:e></m:d></m:oMath>"
    )
    rt = omml_element_to_latex(ET.fromstring(brace_omml))
    assert r"\left\{" in rt and r"\right\}" in rt

    styled_latex = r"\displaystyle \mathbf{F} = \mathcal{L}(\boldsymbol{a}) + \sum\limits_{i=1}^{n} \mathrm{x}_i"
    omml_xml = latex_to_omml_xml(styled_latex)
    root = ET.fromstring(omml_xml)
    text_joined = "".join(t.text or "" for t in root.iter(f"{{{OMML_NS}}}t"))
    for leaked in ("mathbf", "mathcal", "boldsymbol", "displaystyle", "limits", "mathrm"):
        assert leaked not in text_joined
    assert "F" in text_joined and "L" in text_joined and "a" in text_joined
    nary = root.find(f".//{{{OMML_NS}}}nary")
    assert nary is not None
    assert "i=1" in omml_xml_to_latex(omml_xml).replace(" ", "")


# ---------------------------------------------------------------------------
# L4: Routine DB open skips integrity_check, PDF skips fallback, web_cache Z, :memory: PPR cache
# ---------------------------------------------------------------------------
def test_l4_routine_open_pdf_fallback_web_cache_and_memory_ppr_cache(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # 1. Routine open of already-current v10 and v200 DBs must NOT call integrity_check
    v10_file = tmp_path / "perf_v10.db"
    with StorageDB(v10_file):
        pass
    v2_file = tmp_path / "perf_v2.db"
    with StorageDB(v2_file, use_schema_v2=True):
        pass

    calls: List[str] = []
    monkeypatch.setattr(schema_v1, "verify_sqlite_integrity", lambda _c: calls.append("v1") or True)
    monkeypatch.setattr(schema_v2, "_check_integrity_ok", lambda _c: calls.append("v2") or True)
    with StorageDB(v10_file), StorageDB(v2_file):
        pass
    assert calls == []

    # 2. read_pdf_file skips _parse_pdf_fallback when native poppler/pypdfium2 already succeeded
    fake_pdf = tmp_path / "native.pdf"
    fake_pdf.write_bytes(b"%PDF-1.4\n%%EOF\n")
    monkeypatch.setattr(
        pdf_reader,
        "_probe_poppler_pdf",
        lambda _p, _m: ({"title": "Native"}, 3, False, "Extracted native academic text " * 10, True, []),
    )
    fallback_called = False

    def _boom_fallback(_p: Path) -> Any:
        nonlocal fallback_called
        fallback_called = True
        raise AssertionError("_parse_pdf_fallback should not run when native extraction succeeded")

    monkeypatch.setattr(pdf_reader, "_parse_pdf_fallback", _boom_fallback)
    res = pdf_reader.read_pdf_file(fake_pdf)
    assert res["status"] == "ok"
    assert fallback_called is False

    # 3. web_cache_repo uses %Y-%m-%dT%H:%M:%SZ matching now_utc_iso()
    with StorageDB(v10_file) as db:
        entry = db.upsert_web_cache("https://example.edu/paper", title="Paper", ttl_sec=3600)
        assert entry["fetched_at"].endswith("Z") and "+00:00" not in entry["fetched_at"]
        assert entry["expires_at"].endswith("Z") and "+00:00" not in entry["expires_at"]
        assert db.get_web_cache("https://example.edu/paper") is not None

    # 4. :memory: DBs get isolated cache keys and documents.updated_at invalidates _db_signature
    graph_ppr.clear_graph_ppr_cache()
    db_a = StorageDB(Path(":memory:"))
    db_b = StorageDB(Path(":memory:"))
    try:
        uid_a = _seed_doc(db_a, "it_a", "DocA.md", "Alpha text")
        uid_b = _seed_doc(db_b, "it_b", "DocB.md", "Beta text")
        snap_a = graph_ppr.get_incremental_graph_cache(db_a)
        snap_b = graph_ppr.get_incremental_graph_cache(db_b)
        assert f"doc:{uid_a}" in snap_a.node_map and f"doc:{uid_b}" not in snap_a.node_map
        assert f"doc:{uid_b}" in snap_b.node_map and f"doc:{uid_a}" not in snap_b.node_map

        sig_before = graph_ppr._db_signature(db_a)
        with db_a._lock:
            db_a._conn.execute("UPDATE documents SET updated_at = '2099-01-01T00:00:00Z' WHERE doc_uid = ?", (uid_a,))
            db_a._conn.commit()
        sig_after = graph_ppr._db_signature(db_a)
        assert sig_after != sig_before
    finally:
        db_a.close()
        db_b.close()
        graph_ppr.clear_graph_ppr_cache()

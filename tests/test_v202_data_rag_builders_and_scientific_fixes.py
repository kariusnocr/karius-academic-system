"""Regression tests for KAS v2.0.2 data, RAG, builders, and scientific fixes."""

from __future__ import annotations

import json
import sqlite3
import struct
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import List

from karius_academic_system.ai.rag import chunker
from karius_academic_system.ai.rag.embedder import (
    LOCAL_EMBED_DIM,
    LOCAL_EMBED_MODEL,
    invalidate_vector_cache,
    local_tfidf_embed,
    pack_vector,
)
from karius_academic_system.ai.rag.fusion import _build_vector_cache_key, retrieve_vector_channel
from karius_academic_system.ai.rag.reranker import late_interaction_score
from karius_academic_system.media.readers import ebooks, ooxml
from karius_academic_system.ops.kg._obsidian_formats import parse_obsidian_base, sync_obsidian_canvas
from karius_academic_system.ops.kg.parser import parse_yaml_frontmatter
from karius_academic_system.ops.knowledge_graph import KnowledgeGraphEngine
from karius_academic_system.ops.zotero_bridge import _open_zotero_readonly, _resolve_attachment_path
from karius_academic_system.store._sqlite_ops import restore_database, snapshot_database
from karius_academic_system.store.kg_triples_repo import ensure_kg_triples_tables, upsert_triples
from karius_academic_system.store.sqlite_store import StorageDB
from karius_academic_system.studio.builders import export_document
from karius_academic_system.studio.builders.pdf_writer import _PurePDFWriter
from karius_academic_system.studio.core.formula_omml import latex_to_omml, omml_xml_to_latex
from karius_academic_system.studio.core.ir import (
    BlockType,
    CanonicalDocument,
    DocBlock,
    DocumentMetadata,
    FormulaData,
    InlineRun,
    TableData,
)
from karius_academic_system.studio.core.preflight import (
    LANG_TRANSLATE_CATALOG,
    build_preflight_questionnaire,
    compile_answers_to_pipeline_options,
)
from karius_academic_system.studio.core.translator import apply_translated_packet, build_host_ai_packet

REPO_ROOT = Path(__file__).resolve().parents[1]
_ILLEGAL_CTRL_BYTES = (b"\x07", b"\x0b", b"\x0c", b"\x1f")


def _xml_local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def _assert_zip_xml_clean(archive_path: Path) -> None:
    xml_exts = (".xml", ".rels", ".xhtml", ".opf", ".ncx")
    checked = 0
    with zipfile.ZipFile(archive_path, "r") as zf:
        for name in zf.namelist():
            if not name.lower().endswith(xml_exts):
                continue
            raw = zf.read(name)
            for bad in _ILLEGAL_CTRL_BYTES:
                assert bad not in raw, f"Illegal control byte {bad!r} in {archive_path.name}:{name}"
            ET.fromstring(raw)
            checked += 1
    assert checked >= 1


def _make_dirty_xml_document() -> CanonicalDocument:
    dirty = 'A\x0cB\x07C\x0bD\x1f <tag k="1"> & "quoted"'
    meta = DocumentMetadata(
        title=f"Title {dirty}",
        subtitle=f"Subtitle {dirty}",
        authors=[f"Author {dirty}"],
        organization=f"Org {dirty}",
        language="en",
    )
    blocks = [
        DocBlock(block_type=BlockType.HEADING_1, text=f"Heading {dirty}"),
        DocBlock(
            block_type=BlockType.PARAGRAPH,
            text=f"Body {dirty}",
            runs=[InlineRun(text=f"Bold {dirty}", bold=True), InlineRun(text=f" & plain {dirty}")],
        ),
        DocBlock(block_type=BlockType.CODE, text='x = "a\x0c<\x07b&\x0bc>\x1fd"', language="python"),
        DocBlock(
            block_type=BlockType.TABLE,
            table_data=TableData(
                table_id="tbl_dirty",
                caption=f"Table {dirty}",
                rows=[[f"Col<{dirty}", "Val&1"], ["R1\x0c\x07", '1 < 2 & "q"\x0b\x1f']],
            ),
        ),
        DocBlock(
            block_type=BlockType.EQUATION,
            text="\\alpha\x0c + \\beta\x1f = 1",
            formula_data=FormulaData(raw="\\alpha\x0c + \\beta\x1f = 1", latex="\\alpha\x0c + \\beta\x1f = 1"),
        ),
    ]
    return CanonicalDocument(metadata=meta, blocks=blocks)


def test_c6_xml_control_chars_sanitized_across_builders(tmp_path: Path) -> None:
    """C6: Illegal XML 1.0 control chars and special chars produce valid XML across all builders."""
    doc = _make_dirty_xml_document()
    for ext in ("docx", "pptx", "epub", "odt", "xlsx"):
        out_path = export_document(doc, tmp_path / f"dirty.{ext}", fmt=ext)
        assert out_path.is_file() and out_path.stat().st_size > 0
        _assert_zip_xml_clean(out_path)

    svg_path = export_document(doc, tmp_path / "dirty.svg", fmt="svg")
    svg_raw = svg_path.read_bytes()
    assert all(bad not in svg_raw for bad in _ILLEGAL_CTRL_BYTES)
    ET.fromstring(svg_raw)


def test_c8_pptx_loc_ceiling_and_exports_intact(tmp_path: Path) -> None:
    """C8-pptx: pptx_builder.py and _pptx_xml.py stay <= 600 LOC with public exports intact."""
    from kas_plugin_publishers.pptx_builder import PPTX_THEMES, build_pptx, verify_pptx

    pkg_dir = REPO_ROOT / "plugins" / "kas-plugin-publishers" / "kas_plugin_publishers"
    for fname in ("pptx_builder.py", "_pptx_xml.py"):
        fpath = pkg_dir / fname
        assert fpath.is_file() and len(fpath.read_text(encoding="utf-8").splitlines()) <= 600

    assert isinstance(PPTX_THEMES, dict) and "academic_navy" in PPTX_THEMES and len(PPTX_THEMES) >= 4
    doc = CanonicalDocument(
        metadata=DocumentMetadata(title="Deck Check", authors=["Ada"]),
        blocks=[DocBlock(block_type=BlockType.HEADING_1, text="Intro"), DocBlock(block_type=BlockType.PARAGRAPH, text="Point 1")],
    )
    ver = verify_pptx(build_pptx(doc, tmp_path / "deck.pptx"))
    assert ver["ok"] is True and ver["slides"] >= 2


def test_h8_export_document_formats_and_aliases(tmp_path: Path) -> None:
    """H8: export_document supports data/biblio formats and format aliases."""
    doc = CanonicalDocument(
        metadata=DocumentMetadata(
            title="Quantum Benchmarks",
            authors=["Alice Nguyen", "Bob Tran"],
            date="2026-01-15",
            extra={"citations": ["Doe, J. (2025). Quantum Bounds. Nature. 10.1000/qbounds"]},
        ),
        blocks=[
            DocBlock(block_type=BlockType.HEADING_1, text="Results"),
            DocBlock(
                block_type=BlockType.TABLE,
                table_data=TableData(table_id="t1", caption="Metrics", rows=[["Metric", "Value"], ["MRR", "0.98"]]),
            ),
        ],
    )
    targets = [
        ("out.xlsx", "xlsx"), ("out.csv", "csv"), ("out.tsv", "tsv"), ("out.bib", "bib"), ("out.ris", "ris"),
        ("out.csl.json", "csl_json"), ("out.svg", "svg"), ("alias.bib", "bibtex"), ("alias.json", "csljson"), ("alias.tex", "latex"),
    ]
    outputs = {fmt: export_document(doc, tmp_path / fname, fmt=fmt) for fname, fmt in targets}
    assert all(p.is_file() and p.stat().st_size > 0 for p in outputs.values())

    _assert_zip_xml_clean(outputs["xlsx"])
    assert outputs["csv"].read_bytes().startswith(b"\xef\xbb\xbf")
    assert "\t" in outputs["tsv"].read_text(encoding="utf-8-sig")
    assert "@" in outputs["bib"].read_text(encoding="utf-8") and "@" in outputs["bibtex"].read_text(encoding="utf-8")
    assert "TY  - " in outputs["ris"].read_text(encoding="utf-8")
    assert isinstance(json.loads(outputs["csl_json"].read_text(encoding="utf-8")), list)
    assert isinstance(json.loads(outputs["csljson"].read_text(encoding="utf-8")), list)
    ET.fromstring(outputs["svg"].read_bytes())
    assert r"\documentclass" in outputs["latex"].read_text(encoding="utf-8")


def _assert_pptx_no_empty_tables(pptx_path: Path) -> None:
    with zipfile.ZipFile(pptx_path, "r") as zf:
        for nm in zf.namelist():
            if not (nm.startswith("ppt/slides/slide") and nm.endswith(".xml")):
                continue
            for el in ET.fromstring(zf.read(nm)).iter():
                if _xml_local(el.tag) == "tbl":
                    assert any(_xml_local(ch.tag) == "tr" for ch in el)


def test_h9_l4_latex_pptx_empty_table_and_pdf_code_wrap(tmp_path: Path) -> None:
    """H9 & L4: align unwrap, code breakout guard, empty table guard, and PDF code soft-wrap."""
    from kas_plugin_publishers.latex_builder import build_latex, verify_latex
    from kas_plugin_publishers.pptx_builder import build_pptx, verify_pptx

    align_eq = "\\begin{align}\na &= b + c \\\\\nd &= e + f\n\\end{align}"
    breakout_code = "def f():\n    # \\end{verbatim}\n    # \\end{lstlisting}\n    return 42"
    doc = CanonicalDocument(
        metadata=DocumentMetadata(title="Hardening Check"),
        blocks=[
            DocBlock(block_type=BlockType.HEADING_1, text="Math and Code"),
            DocBlock(block_type=BlockType.EQUATION, text=align_eq, formula_data=FormulaData(raw=align_eq, latex=align_eq)),
            DocBlock(block_type=BlockType.CODE, text=breakout_code, language="python"),
            DocBlock(block_type=BlockType.TABLE, table_data=TableData(table_id="e", rows=[])),
            DocBlock(block_type=BlockType.TABLE, table_data=TableData(table_id="e0", rows=[[]])),
        ],
    )

    art_tex = build_latex(doc, tmp_path / "art.tex", template="article_vn")
    art_txt = art_tex.read_text(encoding="utf-8")
    assert verify_latex(art_tex)["ok"] is True
    assert r"\begin{equation*}" not in art_txt and r"\begin{align}" in art_txt and r"\begin{tabular}{}" not in art_txt
    assert art_txt.count(r"\begin{lstlisting}") == art_txt.count(r"\end{lstlisting}") == 1

    bmr_tex = build_latex(doc, tmp_path / "bmr.tex", template="beamer")
    bmr_txt = bmr_tex.read_text(encoding="utf-8")
    assert verify_latex(bmr_tex)["ok"] is True
    assert r"\[" not in bmr_txt and r"\begin{align}" in bmr_txt
    assert bmr_txt.count(r"\begin{verbatim}") == bmr_txt.count(r"\end{verbatim}") == 1

    pptx_out = build_pptx(doc, tmp_path / "empty_tbl.pptx")
    assert verify_pptx(pptx_out)["ok"] is True
    _assert_pptx_no_empty_tables(pptx_out)

    writer = _PurePDFWriter()
    long_spaced = "result = compute(" + ", ".join(f"arg_{i}=val_{i}" for i in range(14)) + ") # TAIL_TOKEN_END"
    wrapped = writer.wrap_code_lines(long_spaced, max_chars=95)
    assert len(wrapped) >= 2 and all(len(line) <= 95 for line in wrapped) and "TAIL_TOKEN_END" in " ".join(wrapped)

    long_unbroken = "x" * 110 + "_TAIL_MARKER_42"
    wrapped_u = writer.wrap_code_lines(long_unbroken, max_chars=95)
    assert len(wrapped_u) >= 2 and "".join(wrapped_u) == long_unbroken


def test_h10_omml_latex_roundtrip_token_spacing() -> None:
    """H10: OMML <-> LaTeX round-trip never fuses macro names with adjacent variables."""
    rt1 = omml_xml_to_latex(latex_to_omml(r"\alpha x + \beta y"))
    assert r"\alphax" not in rt1 and r"\betay" not in rt1 and r"\alpha x" in rt1 and r"\beta y" in rt1

    rt2 = omml_xml_to_latex(latex_to_omml(r"\left\langle x \right\rangle"))
    assert r"\langlex" not in rt2 and r"\langle" in rt2 and r"\rangle" in rt2 and "x" in rt2

    rt3 = omml_xml_to_latex(latex_to_omml(r"x < y \land y > z"))
    assert "ylandy" not in rt3 and r"\landy" not in rt3 and ((r"\land" in rt3) or ("\u2227" in rt3))


def test_h11_translator_mode_normalization_and_inline_runs(tmp_path: Path) -> None:
    """H11: translate_only normalizes to translated_only and rich InlineRuns survive round-trip."""
    catalog_ids = [item[0] for item in LANG_TRANSLATE_CATALOG]
    assert "translated_only" in catalog_ids and "translate_only" not in catalog_ids

    sample_md = tmp_path / "note.md"
    sample_md.write_text("# Quantum Notes\n\nBell inequality summary.\n", encoding="utf-8")
    opts = compile_answers_to_pipeline_options(build_preflight_questionnaire(sample_md), {"lang_translate": "translate_only"})
    assert opts["lang_translate"] == "translated_only" and opts["translation_mode"] == "translated_only"

    rich_runs = [
        InlineRun(text="Important", bold=True),
        InlineRun(text=" call "),
        InlineRun(text="run_fn()", code=True),
        InlineRun(text=" see "),
        InlineRun(text="spec", hyperlink="https://example.org/spec"),
        InlineRun(text=" with "),
        InlineRun(text="$E = mc^2$", latex="E = mc^2", math_kind="inline_math"),
        InlineRun(text=" end."),
    ]
    doc = CanonicalDocument(
        metadata=DocumentMetadata(title="Physics Paper", language="en"),
        blocks=[DocBlock(block_type=BlockType.PARAGRAPH, text="".join(r.text for r in rich_runs), runs=rich_runs)],
    )
    pkt = build_host_ai_packet(doc, source_lang="en", target_lang="vi")
    blk_item = next(it for it in pkt["items"] if it["block_id"] == "blk-0")
    assert len(blk_item["formula_tokens"]) >= 1 and len(blk_item["lock_tokens"]) >= 2

    for item in pkt["items"]:
        item["translated_text"] = (
            item["locked_text"].replace("Physics Paper", "Bai bao Vat ly").replace("Important", "Quan trong").replace("end.", "het.")
        )

    out_doc, qa = apply_translated_packet(doc, pkt, mode="translate_only")
    assert out_doc.metadata.extra["translation_mode"] == "translated_only"
    assert qa.passed is True and qa.formula_lock_intact is True and qa.locked_tokens_missing == []
    out_runs = out_doc.blocks[0].runs
    assert any(r.bold and "Quan trong" in r.text for r in out_runs)
    assert any(r.code and r.text == "run_fn()" for r in out_runs)
    assert any(r.hyperlink == "https://example.org/spec" for r in out_runs)
    assert any(r.latex == "E = mc^2" for r in out_runs)


def test_h12_m4_rtf_surrogates_truncated_mobi_and_zip_bounds(tmp_path: Path) -> None:
    """H12 & M4: RTF surrogates encode cleanly; truncated MOBI EXTH and oversized ZIP entries are safe."""
    rtf_text = ebooks.extract_rtf_plain_text(r"{\rtf1\ansi Hi \u-10240?\u-9216? and lone \u-10240?}")
    assert b"Hi" in rtf_text.encode("utf-8") and "\U00010000" in rtf_text and "\ufffd" in rtf_text

    short_pdb = bytearray(78 + 8 + 10)
    short_pdb[0:10], short_pdb[60:68] = b"BrokenBook", b"BOOKMOBI"
    struct.pack_into(">H", short_pdb, 76, 1)
    struct.pack_into(">I", short_pdb, 78, 86)
    bad_mobi = tmp_path / "trunc_rec0.mobi"
    bad_mobi.write_bytes(bytes(short_pdb))
    res_short = ebooks.read_mobi_file(bad_mobi)
    assert isinstance(res_short, dict) and res_short["status"] == "tep_hong"

    rec0 = bytearray(138)
    struct.pack_into(">HHIHHHH", rec0, 0, 1, 0, 10, 1, 4096, 0, 0)
    rec0[16:20], rec0[132:136] = b"MOBI", b"EXTH"
    struct.pack_into(">I", rec0, 20, 116)
    struct.pack_into(">I", rec0, 128, 0x40)
    hdr = bytearray(78 + 8)
    hdr[0:8], hdr[60:68] = b"ExthBook", b"BOOKMOBI"
    struct.pack_into(">H", hdr, 76, 1)
    struct.pack_into(">I", hdr, 78, len(hdr))
    exth_mobi = tmp_path / "trunc_exth.mobi"
    exth_mobi.write_bytes(bytes(hdr + rec0))
    res_exth = ebooks.read_mobi_file(exth_mobi)
    assert isinstance(res_exth, dict) and "status" in res_exth

    zpath = tmp_path / "bounded.zip"
    with zipfile.ZipFile(zpath, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("big.xml", b"x" * 128)
    with zipfile.ZipFile(zpath, "r") as zf:
        for mod in (ooxml, ebooks):
            try:
                mod._read_zip_entry_bounded(zf, "big.xml", max_bytes=32)
            except ValueError:
                pass
            else:
                raise AssertionError(f"{mod.__name__} failed to reject oversized ZIP entry")


def _seed_v2_vector_db(db: StorageDB, docs: List[tuple[str, str]]) -> None:
    db.register_embedding_space(LOCAL_EMBED_MODEL, provider="local_tfidf", model=LOCAL_EMBED_MODEL, dim=LOCAL_EMBED_DIM, active=True)
    v2_rows = []
    for iid, body in docs:
        db.upsert_item_delta({"id": iid, "name": f"{iid}.md", "mimeType": "text/markdown", "size": len(body)}, "Vault")
        db.upsert_doc_chunks(iid, body)
        blob = pack_vector(local_tfidf_embed(body))
        v2_rows.extend((int(ch["chunk_id"]), blob, "sha_" + iid) for ch in db.get_doc_chunks(iid))
    db.upsert_chunk_vectors_for_space(LOCAL_EMBED_MODEL, v2_rows, dim=LOCAL_EMBED_DIM)


def test_h1_h2_m3_rag_cache_cjk_maxsim_and_formula_regex() -> None:
    """H1, H2, M3: Vector cache isolation, CJK MaxSim > 0.5, and >= 4-digit formula token regex."""
    invalidate_vector_cache()
    with StorageDB(Path(":memory:")) as db1, StorageDB(Path(":memory:")) as db2:
        _seed_v2_vector_db(
            db1,
            [
                ("d1", "common anchor alpha intro"),
                ("d2", "botanical photosynthesis chlorophyll leaf"),
                ("d3", "quantum entanglement bell inequality photon"),
                ("d4", "common anchor omega outro"),
            ],
        )
        _seed_v2_vector_db(db2, [("d1", "medieval agrarian history europe"), ("d2", "ancient ceramic pottery archaeology")])

        q = "quantum entanglement bell inequality photon"
        _, _, _, _, sims_a = retrieve_vector_channel(
            db1, q, provider="local_tfidf", model="", base_url="", api_key="", space_id=LOCAL_EMBED_MODEL,
            branch=None, effective_item_ids=["d1", "d2", "d4"], excluded_file_ids=set(), pool_limit=10, chunk_meta={},
        )
        _, _, _, _, sims_b = retrieve_vector_channel(
            db1, q, provider="local_tfidf", model="", base_url="", api_key="", space_id=LOCAL_EMBED_MODEL,
            branch=None, effective_item_ids=["d1", "d3", "d4"], excluded_file_ids=set(), pool_limit=10, chunk_meta={},
        )
        d3_cid = int(db1.get_doc_chunks("d3")[0]["chunk_id"])
        assert sims_b.get(d3_cid, 0.0) > 0.75 and max(sims_a.values(), default=0.0) < 0.5

        b_same = pack_vector(local_tfidf_embed("same"))
        k1 = _build_vector_cache_key(db1, f"v2:{LOCAL_EMBED_MODEL}", None, [1, 2], [b_same, b_same], LOCAL_EMBED_DIM)
        k2 = _build_vector_cache_key(db2, f"v2:{LOCAL_EMBED_MODEL}", None, [1, 2], [b_same, b_same], LOCAL_EMBED_DIM)
        assert k1 != k2
        _, _, _, _, sims_db2 = retrieve_vector_channel(
            db2, q, provider="local_tfidf", model="", base_url="", api_key="", space_id=LOCAL_EMBED_MODEL,
            branch=None, effective_item_ids=None, excluded_file_ids=set(), pool_limit=10, chunk_meta={},
        )
        assert max(sims_db2.values(), default=0.0) < 0.3

    assert late_interaction_score("贝尔不等式", "量子纠缠与贝尔不等式实验研究进展") > 0.5
    assert late_interaction_score("量子もつれ", "現代物理学における量子もつれの実験的検証") > 0.5
    assert late_interaction_score("贝尔不等式", "古代农业与灌溉系统演变史") < 0.2

    assert chunker._FORMULA_TOKEN_RE.fullmatch("<<KAS_FORMULA_10005>>") is not None
    long_p = ("word " * 80) + "<<KAS_FORMULA_10005>> " + ("word " * 80)
    assert any("<<KAS_FORMULA_10005>>" in piece for piece in chunker._safe_paragraph_pieces(long_p, 120))


def test_h3_m10_store_cascade_delete_and_kg_indexes(tmp_path: Path) -> None:
    """H3 & M10: delete_item_delta cascades dependents and schema_v2/kg_triples_repo create KG indexes."""
    expected_idx = {"idx_kg_triples_head_low", "idx_kg_triples_tail_low", "idx_kg_synonyms_b"}
    with StorageDB(tmp_path / "vault.db", use_schema_v2=True) as db:
        idx_names = {str(r[0]) for r in db._conn.execute("SELECT name FROM sqlite_master WHERE type='index'").fetchall()}
        assert expected_idx <= idx_names

        for iid, nm in (("loc:d1.md", "d1.md"), ("loc:d2.md", "d2.md")):
            db.upsert_item_delta({"id": iid, "name": nm, "mimeType": "text/markdown", "size": 50}, "Vault/Notes")
            db.upsert_doc_chunks(iid, f"Content for {nm}")
        uid1, uid2 = db.get_doc_uid("loc:d1.md"), db.get_doc_uid("loc:d2.md")
        db.set_document_tags("loc:d1.md", ["quantum"], source="manual")
        db.set_document_tags("loc:d2.md", ["classic"], source="manual")
        upsert_triples(
            db,
            [
                {"head_entity": "Bell", "relation": "implies", "tail_entity": "Nonlocality", "doc_uid": uid1},
                {"head_entity": "Newton", "relation": "implies", "tail_entity": "Gravity", "doc_uid": uid2},
            ],
        )
        with db._lock:
            db._conn.execute(
                "INSERT INTO knowledge_links(source_kind, source_id, target_kind, target_id, relation) VALUES ('doc', ?, 'doc', ?, 'cites')",
                (uid1, uid2),
            )
            db._conn.commit()

        del_res = db.delete_item_delta("loc:d1.md")
        assert del_res["ok"] is True and del_res["deleted_items"] == 1
        assert db._conn.execute("SELECT COUNT(*) FROM documents WHERE item_id = 'loc:d1.md' OR doc_uid = ?", (uid1,)).fetchone()[0] == 0
        assert db._conn.execute("SELECT COUNT(*) FROM document_tags WHERE file_id = 'loc:d1.md' OR doc_uid = ?", (uid1,)).fetchone()[0] == 0
        assert db._conn.execute("SELECT COUNT(*) FROM kg_triples WHERE doc_uid = ?", (uid1,)).fetchone()[0] == 0
        assert db._conn.execute(
            "SELECT COUNT(*) FROM knowledge_links WHERE (source_kind='doc' AND source_id=?) OR (target_kind='doc' AND target_id=?)",
            (uid1, uid1),
        ).fetchone()[0] == 0
        assert db._conn.execute("SELECT COUNT(*) FROM documents WHERE item_id = 'loc:d2.md'").fetchone()[0] == 1

    bare = sqlite3.connect(":memory:")
    try:
        ensure_kg_triples_tables(bare)
        bare_idx = {str(r[0]) for r in bare.execute("SELECT name FROM sqlite_master WHERE type='index'").fetchall()}
        assert expected_idx <= bare_idx
    finally:
        bare.close()


def test_h4_h13_like_escape_and_windows_restore_while_open(tmp_path: Path) -> None:
    """H4 & H13: LIKE wildcards are escaped in faceted_search and restore_database works with an open handle."""
    with StorageDB(tmp_path / "like.db", use_schema_v2=True) as ldb:
        ldb.upsert_item_delta({"id": "f3", "name": "Gamma.pdf", "mimeType": "application/pdf", "size": 10}, "Vault/subX1")
        ldb.upsert_item_delta({"id": "f4", "name": "Delta.pdf", "mimeType": "application/pdf", "size": 10}, "Vault/subX1/deep")
        assert ldb.faceted_search(query="%")["total"] == 0
        assert ldb.faceted_search(query="_")["total"] == 0

        ldb.upsert_item_delta({"id": "f1", "name": "Alpha.pdf", "mimeType": "application/pdf", "size": 10}, "Vault/sub_1")
        ldb.upsert_item_delta({"id": "f2", "name": "Beta.pdf", "mimeType": "application/pdf", "size": 10}, "Vault/sub_1/deep")
        assert ldb.faceted_search(query="%")["total"] == 0
        assert {it["item_id"] for it in ldb.faceted_search(folder_prefix="Vault/sub_1")["items"]} == {"f1", "f2"}

    live_path, snap_path = tmp_path / "live_restore.db", tmp_path / "live_restore.snap.db"
    with StorageDB(live_path, use_schema_v2=True) as init_db:
        init_db.upsert_item_delta({"id": "loc:v1.md", "name": "v1.md", "mimeType": "text/markdown", "size": 12}, "Vault")
    snapshot_database(live_path, snap_path)

    with StorageDB(live_path, use_schema_v2=True) as open_db:
        open_db.upsert_item_delta({"id": "loc:v2.md", "name": "v2.md", "mimeType": "text/markdown", "size": 12}, "Vault")
        res = restore_database(snap_path, live_path)
        assert res["ok"] is True and res["integrity_check"] == "ok"

    with StorageDB(live_path, use_schema_v2=True) as verify_db:
        ids = {str(r[0]) for r in verify_db._conn.execute("SELECT id FROM items").fetchall()}
        assert "loc:v1.md" in ids and "loc:v2.md" not in ids


def test_h5_h6_obsidian_distinct_paths_hr_base_and_parallel_canvas_edges(tmp_path: Path) -> None:
    """H5 & H6: Same-stem notes across folders, leading HR preservation, same-indent YAML lists, parallel edges."""
    obs_dir = tmp_path / "obs_vault"
    (obs_dir / "FolderA").mkdir(parents=True)
    (obs_dir / "FolderB").mkdir(parents=True)
    (obs_dir / "FolderA" / "Overview.md").write_text("# Overview A\nNotes in folder A.\n", encoding="utf-8")
    (obs_dir / "FolderB" / "Overview.md").write_text("# Overview B\nNotes in folder B.\n", encoding="utf-8")

    with StorageDB(tmp_path / "obs.db", use_schema_v2=True) as db:
        kg = KnowledgeGraphEngine(db)
        imp = kg.import_obsidian_vault(obs_dir)
        assert imp["ok"] is True and len(set(imp["note_ids"])) == 2 and len(kg.list_notes()) == 2

    fm, body = parse_yaml_frontmatter("---\n\nPara 1\n\n---\n\nPara 2\n")
    assert fm == {} and "Para 1" in body and "Para 2" in body

    base_yaml = (
        "filters:\n"
        "  and:\n"
        '  - file.ext == "md"\n'
        '  - note.status != "archived"\n'
        "views:\n"
        "  - type: table\n"
        "    name: Research Queue\n"
    )
    parsed_base = parse_obsidian_base(base_yaml)
    assert isinstance(parsed_base.get("filters"), dict)
    assert parsed_base["filters"].get("and") == ['file.ext == "md"', 'note.status != "archived"']
    assert isinstance(parsed_base.get("views"), list) and len(parsed_base["views"]) == 1
    assert parsed_base["views"][0]["name"] == "Research Queue"

    sync_res = sync_obsidian_canvas(
        tmp_path / "parallel.canvas",
        nodes=[{"id": "n1", "type": "text", "text": "Claim A"}, {"id": "n2", "type": "text", "text": "Claim B"}],
        links=[
            {"fromNode": "n1", "toNode": "n2", "label": "supports"},
            {"fromNode": "n1", "toNode": "n2", "label": "contradicts"},
            {"fromNode": "n1", "toNode": "n2", "label": "cites"},
        ],
    )
    assert sync_res["ok"] is True
    edges = sync_res["canvas"]["edges"]
    assert len(edges) == 3 and {e.get("label") for e in edges} == {"supports", "contradicts", "cites"}


def test_h7_zotero_wal_visibility_and_attachment_uri_resolution(tmp_path: Path) -> None:
    """H7: _open_zotero_readonly reads WAL records; _resolve_attachment_path handles storage/attachments/file URIs."""
    zdir = tmp_path / "zotero_profile"
    zdir.mkdir()
    zdb = zdir / "zotero.sqlite"

    writer = sqlite3.connect(str(zdb))
    try:
        writer.execute("PRAGMA journal_mode=WAL")
        writer.execute("PRAGMA wal_autocheckpoint=0")
        writer.execute("CREATE TABLE items (itemID INTEGER PRIMARY KEY, label TEXT)")
        writer.execute("INSERT INTO items VALUES (1, 'checkpointed')")
        writer.commit()
        writer.execute("PRAGMA wal_checkpoint(TRUNCATE)")

        writer.execute("INSERT INTO items VALUES (2, 'wal_only')")
        writer.commit()
        wal_file = zdir / "zotero.sqlite-wal"
        assert wal_file.is_file() and wal_file.stat().st_size > 0

        with _open_zotero_readonly(zdb) as rconn:
            rows = [(int(r[0]), str(r[1])) for r in rconn.execute("SELECT itemID, label FROM items ORDER BY itemID").fetchall()]
        assert rows == [(1, "checkpointed"), (2, "wal_only")]
    finally:
        writer.close()

    f_storage = zdir / "storage" / "KEY1" / "My Paper.pdf"
    f_storage.parent.mkdir(parents=True)
    f_storage.write_bytes(b"%PDF-1.4")

    f_att = zdir / "attachments" / "sub" / "paper 1.pdf"
    f_att.parent.mkdir(parents=True)
    f_att.write_bytes(b"%PDF-1.4")

    f_ext = tmp_path / "external_docs" / "My File.pdf"
    f_ext.parent.mkdir(parents=True)
    f_ext.write_bytes(b"%PDF-1.4")

    assert _resolve_attachment_path("storage:My%20Paper.pdf", zdir, "KEY1") == f_storage.resolve()
    assert _resolve_attachment_path("attachments:sub/paper%201.pdf", zdir, "KEY1") == f_att.resolve()
    assert _resolve_attachment_path(f_ext.resolve().as_uri(), zdir, "KEY1") == f_ext.resolve()

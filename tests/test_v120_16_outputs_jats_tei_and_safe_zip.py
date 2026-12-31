"""Comprehensive tests for KAS v1.2.0 WP-2.7: 16+ Output Formats, 16/16 QA Verifiers, JATS/TEI XML & Safe Recursive ZIP."""

from __future__ import annotations

import builtins
import io
import json
import sys
import unicodedata
import zipfile
from pathlib import Path
from typing import Any, List
from unittest import mock

import pytest

_PUB_PLUGIN_DIR = Path(__file__).resolve().parents[1] / "plugins" / "kas-plugin-publishers"
if _PUB_PLUGIN_DIR.is_dir() and str(_PUB_PLUGIN_DIR) not in sys.path:
    sys.path.insert(0, str(_PUB_PLUGIN_DIR))

from kas_plugin_publishers import PublishersPlugin  # noqa: E402
from kas_plugin_publishers.odt_builder import build_odt as plugin_build_odt  # noqa: E402
from kas_plugin_publishers.odt_builder import verify_odt as plugin_verify_odt  # noqa: E402

from karius_academic_system.core.plugins import get_plugin_registry  # noqa: E402
from karius_academic_system.studio.builders.data_biblio_builder import (
    build_bibtex,
    build_csl_json,
    build_csv,
    build_odt,
    build_pdf_a,
    build_ris,
    build_tsv,
    build_xlsx,
)
from karius_academic_system.studio.core.ir import (
    BlockType,
    CanonicalDocument,
    DocBlock,
    DocumentMetadata,
    FootnoteItem,
    FormulaData,
    InlineRun,
    TableData,
)
from karius_academic_system.studio.ingestors.structured_parsers import (
    parse_jats_xml,
    parse_opendocument_odt,
    parse_tei_xml,
)
from karius_academic_system.studio.ingestors.universal_ingestor import (
    ArchiveSecurityError,
    detect_universal_kind,
    extract_zip_archive_to_document,
    safe_extract_archive,
)
from karius_academic_system.studio.pipelines.qa import (
    OUTPUT_VERIFIERS,
    audit_canonical_document,
    verify_bibtex,
    verify_csl_json,
    verify_csv,
    verify_kasdoc,
    verify_odt,
    verify_output_artifact,
    verify_pdf_a,
    verify_ris,
    verify_xlsx,
)
from karius_academic_system.studio.pipelines.studio import (
    SUPPORTED_OUTPUT_FORMATS,
    detect_input_kind,
    export_canonical_format,
    ingest_to_canonical,
    run_studio_pipeline,
)

ALL_CANONICAL_FORMATS: tuple[str, ...] = (
    "docx",
    "pdf",
    "pdf_a",
    "pptx",
    "odt",
    "md",
    "html",
    "latex",
    "epub",
    "srt",
    "vtt",
    "xlsx",
    "csv",
    "tsv",
    "bib",
    "ris",
    "csl_json",
    "kasdoc",
    "svg",
)


@pytest.fixture(scope="module", autouse=True)
def _discover_publishers_plugin() -> None:
    """Ensure local repo kas-plugin-publishers is registered even in core-only CI jobs."""
    get_plugin_registry().discover(force=True)


def _sample_academic_doc() -> CanonicalDocument:
    """Create a rich NFC Vietnamese + STEM CanonicalDocument with table, formula, footnote & citations."""
    return CanonicalDocument(
        doc_id="kasdoc_wp27_demo",
        metadata=DocumentMetadata(
            title="Nghiên cứu Hệ thống Tri thức Học thuật Tiếng Việt",
            subtitle="Chuẩn hóa NFC, Công thức Vật lý và Trích dẫn Đa định dạng",
            authors=["Nguyễn Minh Anh", "Trần Quốc Bảo"],
            organization="Viện Nghiên cứu Khoa học Dữ liệu",
            publisher="Nhà xuất bản Đại học Quốc gia",
            date="2026-04-15",
            language="vi",
            source_type="markdown",
            extra={
                "citations": [
                    "Einstein, A. (1905). Does the Inertia of a Body Depend upon its Energy Content? 10.1002/andp.19053231314",
                    "Vaswani, A. and Shazeer, N. (2017). Attention Is All You Need. NeurIPS.",
                ],
                "citations_parsed": [
                    {
                        "cite_key": "einstein1905",
                        "entry_type": "article",
                        "author": "Albert Einstein",
                        "year": "1905",
                        "title": "Does the Inertia of a Body Depend upon its Energy Content?",
                        "journal": "Annalen der Physik",
                        "doi": "10.1002/andp.19053231314",
                    },
                    {
                        "cite_key": "vaswani2017",
                        "entry_type": "inproceedings",
                        "author": "Ashish Vaswani and Noam Shazeer",
                        "year": "2017",
                        "title": "Attention Is All You Need",
                        "booktitle": "NeurIPS",
                    },
                ],
            },
        ),
        blocks=[
            DocBlock(BlockType.HEADING_1, text="1. Giới thiệu tổng quan"),
            DocBlock(
                BlockType.PARAGRAPH,
                text="Hệ thống bảo toàn chuẩn Unicode NFC cho tiếng Việt và phương trình năng lượng $E=mc^2$.",
                runs=[
                    InlineRun(text="Hệ thống bảo toàn chuẩn Unicode NFC cho tiếng Việt và phương trình năng lượng "),
                    InlineRun(text="$E=mc^2$", latex="E=mc^2", math_kind="inline_math"),
                    InlineRun(text="[1]", superscript=True, footnote_ref="1"),
                    InlineRun(text="."),
                ],
            ),
            DocBlock(
                BlockType.EQUATION,
                text="E = mc^2",
                formula_data=FormulaData(raw="$$E = mc^2$$", latex="E = mc^2", domain="physics", equation_number="1"),
            ),
            DocBlock(BlockType.HEADING_2, text="1.1 Bảng kết quả thực nghiệm"),
            DocBlock(
                BlockType.TABLE,
                table_data=TableData(
                    table_id="tbl_results",
                    caption="Bảng 1: So sánh độ chính xác",
                    rows=[
                        ["Phương pháp", "Độ chính xác (%)", "Độ trễ (ms)"],
                        ["KAS GraphRAG v2", "98.4", "18.5"],
                        ["Baseline BM25", "84.2", "12.0"],
                    ],
                ),
            ),
            DocBlock(BlockType.PARAGRAPH, text="Kết quả chứng minh hiệu năng vượt trội trên tập dữ liệu học thuật."),
        ],
        footnotes=[FootnoteItem(footnote_id="1", text="Công thức tương đương khối lượng và năng lượng năm 1905.")],
    )


# ---------------------------------------------------------------------------
# 1. All 16+ Output Formats & 16/16 QA Verifiers
# ---------------------------------------------------------------------------

def test_all_16_plus_formats_registered_and_verified_end_to_end(tmp_path: Path) -> None:
    assert set(ALL_CANONICAL_FORMATS) <= set(SUPPORTED_OUTPUT_FORMATS)
    assert set(ALL_CANONICAL_FORMATS) <= set(OUTPUT_VERIFIERS.keys())

    doc = _sample_academic_doc()
    ext_map = {
        "pdf_a": "sample.pdfa.pdf",
        "latex": "sample.tex",
        "csl_json": "sample.csl.json",
        "kasdoc": "sample.kasdoc.json",
    }
    built_paths: List[Path] = []
    for fmt in ALL_CANONICAL_FORMATS:
        out_p = tmp_path / ext_map.get(fmt, f"sample.{fmt}")
        built = export_canonical_format(doc, out_p, fmt=fmt)
        assert built.is_file() and built.stat().st_size > 0, f"Failed to build format: {fmt}"
        direct_check = OUTPUT_VERIFIERS[fmt](built)
        assert direct_check["ok"] is True, f"Direct verifier failed for {fmt}: {direct_check}"
        auto_check = verify_output_artifact(built)
        assert auto_check["ok"] is True, f"Auto verifier failed for {fmt}: {auto_check}"
        built_paths.append(built)

    qa = audit_canonical_document(doc, artifact_paths=built_paths)
    assert qa.passed is True
    assert len(qa.artifact_checks) == len(ALL_CANONICAL_FORMATS)
    assert all(chk["ok"] for chk in qa.artifact_checks.values())


def test_run_studio_pipeline_exports_all_formats(tmp_path: Path) -> None:
    src_md = tmp_path / "academic_note.md"
    src_md.write_text(
        "# Tổng quan Vật lý Lượng tử\n\n"
        "Phương trình năng lượng nổi tiếng $E=mc^2$ mô tả sự tương đương khối lượng.\n\n"
        "$$\nE = mc^2\n$$\n\n"
        "| Đại lượng | Ký hiệu | Đơn vị |\n"
        "| --- | --- | --- |\n"
        "| Năng lượng | E | J |\n"
        "| Khối lượng | m | kg |\n",
        encoding="utf-8",
    )
    res = run_studio_pipeline(
        src_md,
        tmp_path / "studio_out",
        formats=ALL_CANONICAL_FORMATS,
        authors=["Nguyễn Văn A"],
        citations=["Einstein, A. (1905). Relativity. 10.1002/andp.19053231314"],
    )
    assert res.qa_report is not None and res.qa_report.passed is True
    for fmt in ALL_CANONICAL_FORMATS:
        assert fmt in res.outputs
        p = Path(res.outputs[fmt])
        assert p.is_file() and p.stat().st_size > 0
        assert verify_output_artifact(p, fmt=fmt)["ok"] is True


def test_data_biblio_xlsx_csv_injection_and_fallback_builders(tmp_path: Path) -> None:
    doc = CanonicalDocument(
        metadata=DocumentMetadata(title="Thử nghiệm Bảng & Trích dẫn", authors=["Lê Thị B"], date="2026-01-10"),
        blocks=[
            DocBlock(BlockType.HEADING_1, text="Dữ liệu thô"),
            DocBlock(
                BlockType.TABLE,
                table_data=TableData(
                    table_id="t_inj",
                    caption="Kết quả [2026]: Test",
                    rows=[
                        ["Biến", "Công thức", "Giá trị"],
                        ["A", "=CMD|' /C calc'!A0", "-12.5"],
                        ["B", "+2+3", "42"],
                        ["C", "@SUM(1,2)", "Tiếng Việt NFC"],
                    ],
                ),
            ),
        ],
    )

    xlsx_p = build_xlsx(doc, tmp_path / "out.xlsx")
    res_x = verify_xlsx(xlsx_p)
    assert res_x["ok"] is True and res_x["sheet_count"] == 2
    with zipfile.ZipFile(xlsx_p, "r") as zf:
        wb = zf.read("xl/workbook.xml").decode("utf-8")
        assert "Summary" in wb
        sheet2 = zf.read("xl/worksheets/sheet2.xml").decode("utf-8")
        assert "Tiếng Việt NFC" in sheet2

    csv_p = build_csv(doc, tmp_path / "out.csv")
    raw_csv = csv_p.read_bytes()
    assert raw_csv.startswith(b"\xef\xbb\xbf")
    csv_txt = raw_csv.decode("utf-8-sig")
    assert "'=CMD" in csv_txt
    assert "'+2+3" in csv_txt
    assert "'@SUM(1,2)" in csv_txt
    assert ",-12.5\n" in csv_txt or ",-12.5" in csv_txt
    assert verify_csv(csv_p)["ok"] is True

    tsv_p = build_tsv(doc, tmp_path / "out.tsv")
    assert tsv_p.read_bytes().startswith(b"\xef\xbb\xbf")
    assert "\t" in tsv_p.read_bytes().decode("utf-8-sig")
    assert verify_output_artifact(tsv_p)["ok"] is True

    # Self-document fallback when citations are absent
    bib_p = build_bibtex(doc, tmp_path / "self.bib")
    ris_p = build_ris(doc, tmp_path / "self.ris")
    csl_p = build_csl_json(doc, tmp_path / "self.csl.json")
    assert verify_bibtex(bib_p)["ok"] is True
    assert "Thử nghiệm Bảng" in bib_p.read_text(encoding="utf-8")
    assert verify_ris(ris_p)["ok"] is True
    assert "TY  - " in ris_p.read_text(encoding="utf-8") and "ER  - " in ris_p.read_text(encoding="utf-8")
    assert verify_csl_json(csl_p)["ok"] is True
    csl_items = json.loads(csl_p.read_text(encoding="utf-8"))
    assert len(csl_items) == 1 and csl_items[0]["title"] == "Thử nghiệm Bảng & Trích dẫn"


def test_odt_plugin_and_stdlib_fallback_and_pdf_a_xmp(tmp_path: Path) -> None:
    doc = _sample_academic_doc()
    plugin = PublishersPlugin()
    assert "odt" in plugin.builders()

    odt_plugin_p = plugin_build_odt(doc, tmp_path / "plugin.odt")
    assert plugin_verify_odt(odt_plugin_p)["ok"] is True
    parsed_back = parse_opendocument_odt(odt_plugin_p)
    assert parsed_back.metadata.title == doc.metadata.title
    assert any(b.block_type == BlockType.TABLE for b in parsed_back.blocks)

    # Fallback ODT builder when plugin import is unavailable
    real_import = builtins.__import__

    def _block_plugin(name: str, *args: Any, **kwargs: Any) -> Any:
        if name.startswith("kas_plugin_publishers"):
            raise ImportError("simulated missing plugin")
        return real_import(name, *args, **kwargs)

    with mock.patch("importlib.import_module", side_effect=ImportError("no plugin")):
        odt_fb = build_odt(doc, tmp_path / "fallback.odt")
        assert verify_odt(odt_fb)["ok"] is True
    _ = _block_plugin

    pdfa_p = build_pdf_a(doc, tmp_path / "archival.pdfa.pdf", conformance="2b")
    res_pdfa = verify_pdf_a(pdfa_p)
    assert res_pdfa["ok"] is True and res_pdfa["is_pdf_a"] is True
    assert res_pdfa["has_pdfaid_part"] is True and res_pdfa["has_pdfaid_conformance"] is True


def test_negative_qa_verifiers_catch_defects(tmp_path: Path) -> None:
    # Plain PDF without XMP fails verify_pdf_a
    plain_pdf = export_canonical_format(_sample_academic_doc(), tmp_path / "plain.pdf", fmt="pdf")
    assert verify_pdf_a(plain_pdf)["ok"] is False

    # CSV without BOM fails verify_csv
    no_bom = tmp_path / "nobom.csv"
    no_bom.write_text("a,b\n1,2\n", encoding="utf-8")
    assert verify_csv(no_bom)["ok"] is False

    # Unbalanced BibTeX fails verify_bibtex
    bad_bib = tmp_path / "bad.bib"
    bad_bib.write_text("@article{k1, title = {Unclosed", encoding="utf-8")
    assert verify_bibtex(bad_bib)["ok"] is False

    # Mismatched RIS fails verify_ris
    bad_ris = tmp_path / "bad.ris"
    bad_ris.write_text("TY  - JOUR\nTI  - Missing ER\n", encoding="utf-8")
    assert verify_ris(bad_ris)["ok"] is False

    # Invalid CSL-JSON fails verify_csl_json
    bad_csl = tmp_path / "bad.csl.json"
    bad_csl.write_text('[{"title": "missing id and type"}]', encoding="utf-8")
    assert verify_csl_json(bad_csl)["ok"] is False

    # NFD KASDoc fails verify_kasdoc
    bad_kas = tmp_path / "bad.kasdoc.json"
    bad_kas.write_text(unicodedata.normalize("NFD", '{"doc_id":"1","metadata":{"title":"Tiếng Việt"},"blocks":[]}'), encoding="utf-8")
    assert verify_kasdoc(bad_kas)["ok"] is False


# ---------------------------------------------------------------------------
# 2. JATS XML & TEI XML Academic Ingestors (+ Entity Bomb Rejection)
# ---------------------------------------------------------------------------

def test_parse_jats_xml_and_autodetect(tmp_path: Path) -> None:
    jats_xml = """<?xml version="1.0" encoding="UTF-8"?>
<article article-type="research-article" xml:lang="vi">
  <front>
    <journal-meta><journal-title-group><journal-title>Tạp chí Khoa học Việt Nam</journal-title></journal-title-group></journal-meta>
    <article-meta>
      <article-id pub-id-type="doi">10.1234/kas.2026.01</article-id>
      <title-group><article-title>Phân tích Mạng Tri thức Học thuật</article-title></title-group>
      <contrib-group>
        <contrib contrib-type="author"><name><surname>Nguyễn</surname><given-names>An</given-names></name></contrib>
      </contrib-group>
      <pub-date><year>2026</year><month>04</month></pub-date>
      <abstract><p>Tóm tắt nghiên cứu về trích xuất ngữ nghĩa.</p></abstract>
      <kwd-group><kwd>GraphRAG</kwd><kwd>JATS</kwd></kwd-group>
    </article-meta>
  </front>
  <body>
    <sec>
      <title>Phương pháp</title>
      <p>Chúng tôi áp dụng mô hình năng lượng chuẩn.</p>
      <disp-formula><tex-math>E = mc^2</tex-math></disp-formula>
      <table-wrap>
        <label>Bảng 1</label>
        <caption><p>Thống kê hiệu năng</p></caption>
        <table>
          <thead><tr><th>Mô hình</th><th>F1</th></tr></thead>
          <tbody><tr><td>KAS</td><td>0.96</td></tr></tbody>
        </table>
      </table-wrap>
    </sec>
  </body>
  <back>
    <ref-list>
      <ref id="ref1">
        <element-citation>
          <name><surname>Vaswani</surname><given-names>Ashish</given-names></name>
          <article-title>Attention Is All You Need</article-title>
          <source>NeurIPS</source>
          <year>2017</year>
          <pub-id pub-id-type="doi">10.48550/arXiv.1706.03762</pub-id>
        </element-citation>
      </ref>
    </ref-list>
  </back>
</article>
"""
    jats_path = tmp_path / "pmc_paper.xml"
    jats_path.write_text(jats_xml, encoding="utf-8")

    assert detect_universal_kind(jats_path) == "jats_xml"
    assert detect_input_kind(jats_path) == "jats_xml"

    doc, kind = ingest_to_canonical(jats_path)
    assert kind == "jats_xml"
    assert doc.metadata.title == "Phân tích Mạng Tri thức Học thuật"
    assert doc.metadata.authors == ["An Nguyễn"]
    assert doc.metadata.extra["doi"] == "10.1234/kas.2026.01"
    assert any(b.block_type == BlockType.EQUATION and "E = mc^2" in b.text for b in doc.blocks)
    assert any(b.block_type == BlockType.TABLE and b.table_data and b.table_data.rows[1] == ["KAS", "0.96"] for b in doc.blocks)
    assert len(doc.metadata.extra["citations_parsed"]) == 1
    assert parse_jats_xml(jats_xml).metadata.title == "Phân tích Mạng Tri thức Học thuật"


def test_parse_tei_xml_and_autodetect(tmp_path: Path) -> None:
    tei_xml = """<?xml version="1.0" encoding="UTF-8"?>
<TEI xmlns="http://www.tei-c.org/ns/1.0" xml:lang="vi">
  <teiHeader>
    <fileDesc>
      <titleStmt>
        <title>Văn bản Di sản Hán Nôm</title>
        <author>Trần Hữu Đức</author>
      </titleStmt>
      <publicationStmt>
        <publisher>Viện Nghiên cứu Hán Nôm</publisher>
        <date>2026</date>
      </publicationStmt>
    </fileDesc>
  </teiHeader>
  <text>
    <body>
      <div>
        <head>Chương I: Khảo dị</head>
        <p>Đoạn tư liệu cổ có chú giải<note n="1">Bản khắc gỗ thế kỷ XIX.</note> quan trọng.</p>
        <formula notation="tex">a^2 + b^2 = c^2</formula>
        <listBibl>
          <bibl xml:id="b1">Lê Quý Đôn (1776). Phủ biên tạp lục.</bibl>
        </listBibl>
      </div>
    </body>
  </text>
</TEI>
"""
    tei_path = tmp_path / "manuscript_tei.xml"
    tei_path.write_text(tei_xml, encoding="utf-8")

    assert detect_universal_kind(tei_path) == "tei_xml"
    assert detect_input_kind(tei_path) == "tei_xml"

    doc, kind = ingest_to_canonical(tei_path)
    assert kind == "tei_xml"
    assert doc.metadata.title == "Văn bản Di sản Hán Nôm"
    assert doc.metadata.authors == ["Trần Hữu Đức"]
    assert any(b.block_type == BlockType.HEADING_1 and "Chương I" in b.text for b in doc.blocks)
    assert any(b.block_type == BlockType.EQUATION and "a^2 + b^2 = c^2" in b.text for b in doc.blocks)
    assert len(doc.footnotes) == 1 and doc.footnotes[0].footnote_id == "1"
    assert len(doc.metadata.extra["citations_parsed"]) == 1
    assert parse_tei_xml(tei_xml).metadata.publisher == "Viện Nghiên cứu Hán Nôm"


def test_xml_entity_bomb_and_xxe_rejected() -> None:
    billion_laughs = (
        '<?xml version="1.0"?>'
        '<!DOCTYPE article ['
        '<!ENTITY lol "lol">'
        '<!ENTITY lol2 "&lol;&lol;&lol;&lol;&lol;&lol;&lol;&lol;&lol;&lol;">'
        ']>'
        "<article><body><p>&lol2;</p></body></article>"
    )
    xxe_tei = (
        '<?xml version="1.0"?>'
        '<!DOCTYPE TEI [ <!ENTITY xxe SYSTEM "file:///etc/passwd"> ]>'
        "<TEI><text><body><p>&xxe;</p></body></text></TEI>"
    )
    with pytest.raises(ValueError, match="DTD/ENTITY"):
        parse_jats_xml(billion_laughs)
    with pytest.raises(ValueError, match="DTD/ENTITY"):
        parse_tei_xml(xxe_tei)


# ---------------------------------------------------------------------------
# 3. Safe Recursive ZIP Extraction (Anti-Zip-Slip, Anti-Symlink, Anti-Zip-Bomb)
# ---------------------------------------------------------------------------

def _make_zip_bytes(entries: dict[str, bytes], *, compress: int = zipfile.ZIP_DEFLATED) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=compress) as zf:
        for name, data in entries.items():
            zf.writestr(name, data)
    return buf.getvalue()


def test_safe_extract_archive_nested_valid_and_ingested(tmp_path: Path) -> None:
    lvl2 = _make_zip_bytes({"deep/note.txt": "Nội dung lồng cấp 2.".encode()})
    lvl1 = _make_zip_bytes({"inner/lvl2.zip": lvl2, "readme.md": "# Tài liệu gốc\nXin chào.".encode()})
    outer = tmp_path / "outer.zip"
    outer.write_bytes(lvl1)

    extracted = safe_extract_archive(outer, tmp_path / "sandbox", max_depth=3)
    names = sorted(p.name for p in extracted)
    assert names == ["note.txt", "readme.md"]
    assert all(p.resolve().is_relative_to((tmp_path / "sandbox").resolve()) for p in extracted)

    doc, warnings = extract_zip_archive_to_document(outer)
    assert warnings == []
    assert "Nội dung lồng cấp 2." in doc.plain_text()
    assert "Tài liệu gốc" in doc.plain_text()


def test_safe_extract_archive_rejects_zip_slip_symlink_bomb_and_depth(tmp_path: Path) -> None:
    # 1. Zip-Slip path traversal
    slip_zip = tmp_path / "slip.zip"
    slip_zip.write_bytes(_make_zip_bytes({"../../evil.txt": b"pwned"}))
    with pytest.raises(ArchiveSecurityError, match="Zip-Slip"):
        safe_extract_archive(slip_zip, tmp_path / "out_slip")

    # 2. Symlink entry inside ZIP
    sym_zip = tmp_path / "sym.zip"
    with zipfile.ZipFile(sym_zip, "w") as zf:
        zi = zipfile.ZipInfo("link.txt")
        zi.create_system = 3
        zi.external_attr = 0o120777 << 16
        zf.writestr(zi, "/etc/passwd")
    with pytest.raises(ArchiveSecurityError, match="Symlink"):
        safe_extract_archive(sym_zip, tmp_path / "out_sym")

    # 3. Zip-Bomb high compression ratio (500 KB of zeros compresses to ~500 bytes => ratio ~1000 > 100)
    ratio_zip = tmp_path / "ratio_bomb.zip"
    ratio_zip.write_bytes(_make_zip_bytes({"zeros.bin": b"\x00" * (512 * 1024)}, compress=zipfile.ZIP_DEFLATED))
    with pytest.raises(ArchiveSecurityError, match="ratio"):
        safe_extract_archive(ratio_zip, tmp_path / "out_ratio", max_ratio=100.0)

    # 4. Zip-Bomb max cumulative bytes
    bytes_zip = tmp_path / "bytes_bomb.zip"
    bytes_zip.write_bytes(_make_zip_bytes({"a.txt": b"x" * 2048, "b.txt": b"y" * 2048}, compress=zipfile.ZIP_STORED))
    with pytest.raises(ArchiveSecurityError, match="limit"):
        safe_extract_archive(bytes_zip, tmp_path / "out_bytes", max_total_bytes=3000)

    # 5. Zip-Bomb max file count
    many_zip = tmp_path / "many.zip"
    many_zip.write_bytes(_make_zip_bytes({f"f{i}.txt": b"ok" for i in range(10)}, compress=zipfile.ZIP_STORED))
    with pytest.raises(ArchiveSecurityError, match="max_files"):
        safe_extract_archive(many_zip, tmp_path / "out_many", max_files=5)

    # 6. Nesting depth overflow (depth 4 > max_depth=3)
    payload = _make_zip_bytes({"leaf.txt": b"deep"})
    for lvl in range(4):
        payload = _make_zip_bytes({f"nest_{lvl}.zip": payload})
    deep_zip = tmp_path / "too_deep.zip"
    deep_zip.write_bytes(payload)
    with pytest.raises(ArchiveSecurityError, match="max_depth"):
        safe_extract_archive(deep_zip, tmp_path / "out_deep", max_depth=3)

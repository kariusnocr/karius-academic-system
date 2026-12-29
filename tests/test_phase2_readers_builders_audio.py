"""Wave 2B Tests: Unified Media Readers, Native Word OMML Round-Trip, HTML5 MathML, Pretty PDF Math, Lecture Audio VAD & Second Brain Auto-Link."""

from __future__ import annotations

import ast
import sys
import types
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Tuple
from unittest import mock

from karius_academic_system.media.file_reader import (
    extract_docx_structured,
    extract_with_docling,
    extract_with_markitdown,
    index_text_into_db,
    read_fb2_file,
    read_rtf_file,
    split_structure_aware_chunks,
)
from karius_academic_system.store.sqlite_store import StorageDB
from karius_academic_system.studio.audio import transcriber
from karius_academic_system.studio.audio.transcriber import (
    build_academic_initial_prompt,
    diarize_segments,
    save_transcript_segments_to_db,
)
from karius_academic_system.studio.builders.docx_builder import build_docx, verify_docx
from karius_academic_system.studio.builders.markup_builder import build_html
from karius_academic_system.studio.builders.pdf_builder import build_pdf, verify_pdf
from karius_academic_system.studio.builders.second_brain_exporter import export_to_second_brain
from karius_academic_system.studio.core.ir import (
    BlockType,
    CanonicalDocument,
    DocBlock,
    DocumentMetadata,
    FormulaData,
    InlineRun,
    MediaAsset,
    TableData,
    TranscriptSegment,
)
from karius_academic_system.studio.core.normalizer import PersonalLexicon
from karius_academic_system.studio.ingestors.web_ingestor import extract_web_content
from karius_academic_system.studio.pipelines.studio import run_studio_pipeline
from karius_academic_system.studio.vision.ocr import (
    enrich_equation_blocks,
    extract_document_with_docling,
    recognize_formula_rapid_latex,
)


def _sample_scientific_doc(svg_path: Path | None = None) -> CanonicalDocument:
    blocks: List[DocBlock] = [
        DocBlock(block_type=BlockType.HEADING_1, text="Chương 1: Phương trình Khoa học"),
        DocBlock(
            block_type=BlockType.PARAGRAPH,
            text="Năng lượng tương đối tính thỏa mãn E = m c^2 trong hệ quy chiếu quán tính.",
            runs=[
                InlineRun(text="Năng lượng tương đối tính thỏa mãn "),
                InlineRun(text="E = m c^2", latex=r"E = m c^2"),
                InlineRun(text=" trong hệ quy chiếu quán tính."),
            ],
        ),
        DocBlock(
            block_type=BlockType.EQUATION,
            text=r"\frac{-b \pm \sqrt{b^2 - 4ac}}{2a}",
            formula_data=FormulaData(
                raw=r"$$\frac{-b \pm \sqrt{b^2 - 4ac}}{2a}$$",
                latex=r"\frac{-b \pm \sqrt{b^2 - 4ac}}{2a}",
                equation_number="1",
                domain="math",
            ),
        ),
        DocBlock(
            block_type=BlockType.EQUATION,
            text=r"\sum_{i=1}^{n} x_i^2",
            formula_data=FormulaData(
                raw=r"$$\sum_{i=1}^{n} x_i^2$$",
                latex=r"\sum_{i=1}^{n} x_i^2",
                domain="math",
            ),
        ),
        DocBlock(
            block_type=BlockType.TABLE,
            table_data=TableData(
                table_id="tbl_apa",
                rows=[["Model", "Accuracy", "Latency"], ["KAS-v1", "98.5", "12.4"], ["Base", "91.0", "45.2"]],
                caption="Comparison of benchmark metrics",
                has_header=True,
            ),
        ),
    ]
    if svg_path is not None:
        blocks.append(
            DocBlock(
                block_type=BlockType.MEDIA,
                media_asset=MediaAsset(asset_id="svg_1", kind="figure", image_path=str(svg_path), caption="Vector diagram"),
            )
        )
    return CanonicalDocument(
        metadata=DocumentMetadata(title="Tài liệu Khoa học KAS", authors=["Nguyễn Văn A"], language="vi"),
        blocks=blocks,
    )


def test_docx_omml_roundtrip_and_apa7_table(tmp_path: Path) -> None:
    doc = _sample_scientific_doc()
    out_docx = build_docx(doc, tmp_path / "scientific.docx", apa7=True, include_cover=False, include_toc=False)
    chk = verify_docx(out_docx)
    assert chk["ok"] is True
    assert chk["omml_equations"] >= 3
    assert chk["omml_display_equations"] >= 2

    with zipfile.ZipFile(out_docx, "r") as zf:
        xml_str = zf.read("word/document.xml").decode("utf-8")
    assert 'xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math"' in xml_str
    assert "<m:oMathPara>" in xml_str
    assert "<m:oMath>" in xml_str
    assert "(1)" in xml_str
    assert '<w:insideV w:val="none"' in xml_str

    parsed = extract_docx_structured(out_docx)
    assert len(parsed["equations"]) >= 3
    joined_eqs = " | ".join(parsed["equations"])
    assert r"\frac" in joined_eqs
    assert r"\sqrt" in joined_eqs
    assert r"\sum" in joined_eqs
    assert "c^2" in joined_eqs or "c^{2}" in joined_eqs
    assert "$$" in parsed["markdown"]
    assert "$" in parsed["markdown"]


def test_html5_native_mathml_and_inline_svg(tmp_path: Path) -> None:
    svg_file = tmp_path / "diagram.svg"
    svg_file.write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<svg xmlns="http://www.w3.org/2000/svg" width="120" height="60">'
        '<rect width="120" height="60" fill="#0f243e"/><text x="10" y="35" fill="#fff">KAS</text></svg>',
        encoding="utf-8",
    )
    doc = _sample_scientific_doc(svg_path=svg_file)
    out_html = build_html(doc, tmp_path / "scientific.html", embed_images=True)
    html_text = out_html.read_text(encoding="utf-8")

    assert '<math display="block"' in html_text
    assert "<mfrac>" in html_text
    assert "<msqrt>" in html_text
    assert '<span class="math-inline"><math' in html_text
    assert '<span class="eq-num">(1)</span>' in html_text
    assert "cdn.jsdelivr.net" not in html_text
    assert "mathjax" not in html_text.lower()
    assert '<figure class="media media-svg"><svg' in html_text


def test_pdf_renders_pretty_unicode_equations(tmp_path: Path) -> None:
    doc = _sample_scientific_doc()
    calls: List[str] = []

    from karius_academic_system.studio.core.formulas import latex_to_unicode_pretty as real_pretty

    def _spy(expr: str) -> str:
        res = real_pretty(expr)
        calls.append(res)
        return res

    with mock.patch("karius_academic_system.studio.builders.pdf_builder.latex_to_unicode_pretty", side_effect=_spy):
        pdf_p = build_pdf(doc, tmp_path / "scientific.pdf", engine="pure", include_cover=False, include_toc=False)

    assert verify_pdf(pdf_p)["ok"] is True
    assert len(calls) >= 2
    assert any("√" in c and "±" in c for c in calls)
    assert any("∑" in c for c in calls)
    assert all(r"\frac" not in c for c in calls)


def test_transcriber_lecture_mode_vad_prompt_and_sqlite_media_segments(tmp_path: Path) -> None:
    assert not hasattr(transcriber, "_transcribe_gemini_audio")

    segs = [
        TranscriptSegment(0.0, 2.0, "Hôm nay chúng ta học giải tích phải không?"),
        TranscriptSegment(6.5, 9.0, "Đúng vậy, ta bắt đầu với đạo hàm."),
        TranscriptSegment(14.0, 18.0, "Vậy định lý cơ bản nói điều gì?"),
        TranscriptSegment(22.0, 25.0, "Nó liên kết tích phân và đạo hàm."),
    ]
    # Default lecture_mode=True keeps a single lecturer on the same speaker across pauses & rhetorical questions
    lecture_out = diarize_segments(segs)
    assert {s.speaker for s in lecture_out} == {"Diễn giả 1"}

    # Explicit lecture_mode=False preserves multi-speaker alternation heuristic
    interview_out = diarize_segments(segs, lecture_mode=False)
    assert interview_out[0].speaker == "Diễn giả 1"
    assert interview_out[1].speaker == "Diễn giả 2"

    # PersonalLexicon + domain terms initial_prompt
    lex = PersonalLexicon(tmp_path / "lex.json")
    lex.add_rule("hệ thổng", "hệ thống lượng tử", save=True)
    prompt = build_academic_initial_prompt(lexicon=lex, domain_terms=["Schrödinger", "Hamiltonian"], language="vi")
    assert "hệ thống lượng tử" in prompt
    assert "Schrödinger" in prompt
    assert "Hamiltonian" in prompt

    # Verify faster-whisper call passes vad_filter=True, min_silence_duration_ms=500, and initial_prompt
    captured_kwargs: Dict[str, Any] = {}

    class _FakeSeg:
        def __init__(self) -> None:
            self.start = 0.5
            self.end = 3.2
            self.text = "Bài giảng vật lý lượng tử."

    class _FakeInfo:
        language = "vi"
        duration = 3.5

    class _FakeWhisperModel:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        def transcribe(self, path: str, **kwargs: Any) -> Tuple[List[Any], Any]:
            captured_kwargs.update(kwargs)
            return [_FakeSeg()], _FakeInfo()

    fake_mod = types.SimpleNamespace(WhisperModel=_FakeWhisperModel)
    with mock.patch.dict(sys.modules, {"faster_whisper": fake_mod}):
        out_segs, det_lang, dur = transcriber._transcribe_faster_whisper(
            tmp_path / "lec.wav", language="vi", model_size="small", domain_terms=["Hamiltonian"]
        )
    assert det_lang == "vi" and dur == 3.5 and len(out_segs) == 1
    assert captured_kwargs["vad_filter"] is True
    assert captured_kwargs["vad_parameters"] == {"min_silence_duration_ms": 500}
    assert "Hamiltonian" in str(captured_kwargs["initial_prompt"])

    # Verify save_transcript_segments_to_db persists [HH:MM:SS] rows into SQLite media_segments
    with StorageDB(tmp_path / "kas.db") as db:
        saved = save_transcript_segments_to_db(db, "audio_lec_01", lecture_out)
        assert saved["ok"] is True and saved["count"] == 4
        rows = db.get_media_segments("audio_lec_01")
        assert len(rows) == 4
        assert rows[0]["transcript"].startswith("[00:00:00]")
        assert rows[1]["start_sec"] == 6.5
        assert rows[1]["anatomy"]["speaker"] == "Diễn giả 1"


def test_second_brain_exporter_auto_links_source_document(tmp_path: Path) -> None:
    doc = _sample_scientific_doc()
    with StorageDB(tmp_path / "brain.db") as db:
        db.upsert_item_delta({"id": "file_src_99", "name": "scientific.docx", "mimeType": "application/vnd.openxmlformats-officedocument.wordprocessingml.document", "size": 1024}, "HocThuat")
        chunk_info = db.upsert_doc_chunks("file_src_99", "Nội dung nguồn có công thức $E = mc^2$.")
        src_uid = chunk_info["doc_uid"]

        sb = export_to_second_brain(
            doc,
            tmp_path / "sb_out",
            register_in_db=True,
            doc_uid_or_item_id="file_src_99",
            db=db,
        )
        assert sb["ok"] is True
        assert sb["db_sync"]["registered"] is True
        assert sb["db_sync"]["source_doc_uid"] == src_uid
        assert sb["db_sync"]["links_created"] >= 3

        note_rows = db._conn.execute("SELECT note_id, doc_uid, note_type FROM notes").fetchall()
        assert len(note_rows) >= 2
        assert all(str(r["doc_uid"]) == src_uid for r in note_rows)

        link_rows = db._conn.execute("SELECT source_kind, target_kind, target_id, relation FROM knowledge_links").fetchall()
        assert any(r["relation"] == "derived_from" and r["target_kind"] == "document" and r["target_id"] == src_uid for r in link_rows)
        assert any(r["relation"] == "part_of" and r["target_kind"] == "note" for r in link_rows)


def test_structure_aware_chunking_formula_tokens_and_readers(tmp_path: Path) -> None:
    md_text = (
        "# Chương 1: Cơ học Lượng tử\n\n"
        "Phương trình Schrödinger phụ thuộc thời gian:\n\n"
        "$$\ni \\hbar \\frac{\\partial \\psi}{\\partial t} = \\hat{H} \\psi\n$$\n\n"
        "| Ký hiệu | Ý nghĩa |\n| --- | --- |\n| \\psi | Hàm sóng |\n| \\hbar | Hằng số Planck rút gọn |\n"
    )
    chunks = split_structure_aware_chunks(md_text, target_chars=120)
    assert any("$$" in c[2] and r"\frac{\partial \psi}{\partial t}" in c[2] for c in chunks)
    assert any("| Ký hiệu | Ý nghĩa |" in c[2] for c in chunks)

    with StorageDB(tmp_path / "idx.db") as db:
        db.upsert_item_delta({"id": "doc_qm_1", "name": "qm.md", "mimeType": "text/markdown", "size": len(md_text)}, "Physics")
        assert index_text_into_db("doc_qm_1", md_text, {"ext": "md", "name": "qm.md"}, db=db) is True
        stored = db.get_doc_chunks("doc_qm_1")
        assert len(stored) >= 1
        assert any("frac" in (row["formula_tokens"] or "") or "hbar" in (row["formula_tokens"] or "") for row in stored)

    fb2_p = tmp_path / "book.fb2"
    fb2_p.write_text(
        '<?xml version="1.0" encoding="utf-8"?><FictionBook><description><title-info><book-title>Giải tích I</book-title><lang>vi</lang></title-info></description>'
        "<body><section><title><p>Chương 1</p></title><p>Giới hạn của dãy số thực.</p></section></body></FictionBook>",
        encoding="utf-8",
    )
    fb2_res = read_fb2_file(fb2_p)
    assert fb2_res["status"] == "ok" and fb2_res["metadata"]["title"] == "Giải tích I" and "Giới hạn" in fb2_res["text"]

    rtf_p = tmp_path / "note.rtf"
    rtf_p.write_text(r"{\rtf1\ansi{\fonttbl\f0 Times;}Hello \u272?a\par Line two}", encoding="latin-1")
    rtf_res = read_rtf_file(rtf_p)
    assert rtf_res["status"] == "ok" and "Hello" in rtf_res["text"] and "Line two" in rtf_res["text"]

    # Optional MIT adapters return None cleanly when absent
    assert extract_with_docling(tmp_path / "missing.pdf") is None or isinstance(extract_with_docling(tmp_path / "missing.pdf"), str)
    assert extract_with_markitdown(tmp_path / "missing.pdf") is None or isinstance(extract_with_markitdown(tmp_path / "missing.pdf"), str)
    assert recognize_formula_rapid_latex(tmp_path / "missing.png") is None
    assert extract_document_with_docling(tmp_path / "missing.pdf") is None

    eq_blk = DocBlock(block_type=BlockType.EQUATION, text=r"\frac{a}{b}")
    enrich_equation_blocks([eq_blk])
    assert eq_blk.formula_data is not None and "<mfrac>" in eq_blk.formula_data.mathml


def test_web_ingestor_extracts_mathml_katex_mathjax_to_formula_data(tmp_path: Path) -> None:
    html_src = """<!DOCTYPE html><html><head><title>Math Page</title></head><body>
    <h1>Formulas</h1>
    <math display="block"><semantics><mrow><mi>x</mi></mrow><annotation encoding="application/x-tex">\\int_0^1 x^2 dx = \\frac{1}{3}</annotation></semantics></math>
    <script type="math/tex; mode=display">E = \\sqrt{p^2 c^2 + m^2 c^4}</script>
    </body></html>"""
    doc, res = extract_web_content(html_src, base_url="https://math.example.org/notes")
    eq_blocks = [b for b in doc.blocks if b.block_type == BlockType.EQUATION]
    assert len(eq_blocks) == 2
    assert all(b.formula_data is not None and b.formula_data.latex for b in eq_blocks)
    assert any(r"\int_0^1" in b.formula_data.latex for b in eq_blocks if b.formula_data)
    assert any(r"\sqrt" in b.formula_data.latex for b in eq_blocks if b.formula_data)
    assert len(res.equations) == 2

    md_src = tmp_path / "lecture.md"
    md_src.write_text("# Bài 1\n\nNội dung bài giảng với công thức $$\\frac{1}{2}$$.\n", encoding="utf-8")
    with StorageDB(tmp_path / "vault.db") as vdb:
        pipe = run_studio_pipeline(md_src, tmp_path / "out", formats=("md",), register_in_vault=True, vault_db=vdb)
        assert pipe.vault_registration is not None and pipe.vault_registration["ok"] is True
        assert vdb.get_document(pipe.vault_registration["item_id"]) is not None


def test_strict_7_layer_dag_boundaries_for_wave2b_files() -> None:
    root = Path(__file__).resolve().parents[1] / "src" / "karius_academic_system"
    l2_files = [root / "media" / "file_reader.py", *sorted((root / "media" / "readers").glob("*.py"))]
    l3_files = [
        root / "studio" / "builders" / "docx_builder.py",
        root / "studio" / "builders" / "docx_elements.py",
        root / "studio" / "builders" / "pdf_builder.py",
        root / "studio" / "builders" / "pdf_writer.py",
        root / "studio" / "builders" / "markup_builder.py",
        root / "studio" / "builders" / "second_brain_exporter.py",
        root / "studio" / "audio" / "transcriber.py",
        root / "studio" / "vision" / "ocr.py",
        root / "studio" / "vision" / "ocr_backends.py",
        root / "studio" / "vision" / "ocr_pipeline.py",
        root / "studio" / "vision" / "preprocess.py",
        root / "studio" / "ingestors" / "web_ingestor.py",
        *sorted((root / "studio" / "ingestors" / "web").glob("*.py")),
        root / "studio" / "ingestors" / "universal_ingestor.py",
        root / "studio" / "pipelines" / "studio.py",
        root / "studio" / "pipelines" / "project.py",
    ]

    def _imported_modules(py_path: Path) -> List[str]:
        tree = ast.parse(py_path.read_text(encoding="utf-8"))
        mods: List[str] = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                mods.extend(a.name for a in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                mods.append(node.module)
        return mods

    for fp in l2_files:
        mods = _imported_modules(fp)
        for forbidden in ("karius_academic_system.studio", "karius_academic_system.ops", "karius_academic_system.ai", "karius_academic_system.cli"):
            assert not any(m == forbidden or m.startswith(forbidden + ".") for m in mods), f"L2 DAG violation in {fp.name}: {forbidden}"

    for fp in l3_files:
        mods = _imported_modules(fp)
        for forbidden in ("karius_academic_system.ops", "karius_academic_system.ai", "karius_academic_system.cli", "python_mcp_hub"):
            assert not any(m == forbidden or m.startswith(forbidden + ".") for m in mods), f"L3 DAG violation in {fp.name}: {forbidden}"

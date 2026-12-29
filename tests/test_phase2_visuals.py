"""Comprehensive tests for Pillar 2 Academic Visuals Engine (`studio/visuals/`)."""

from __future__ import annotations

import math
import xml.etree.ElementTree as ET
from pathlib import Path

import openpyxl
import pytest

from karius_academic_system.studio.core.ir import BlockType, DocBlock, TableData
from karius_academic_system.studio.visuals import (
    ChartSeries,
    ChartSpec,
    DiagramEdge,
    DiagramNode,
    DiagramSpec,
    build_literature_matrix,
    compute_ols_regression,
    compute_summary_row,
    create_visual,
    export_chart,
    export_diagram,
    export_table_xlsx,
    merge_multipage_tables,
    parse_mermaid_spec,
    parse_table_from_text,
    render_chart,
    render_chart_svg,
    render_diagram,
    render_table,
    render_table_docx_xml,
    render_table_html,
    render_table_latex_booktabs,
    render_table_markdown,
    validate_mermaid_syntax,
)

W_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


# ---------------------------------------------------------------------------
# 1. Academic Tables (`tables.py`)
# ---------------------------------------------------------------------------


def test_parse_table_from_text_all_formats() -> None:
    md = "| Model | Accuracy | Latency |\n| :--- | ---: | ---: |\n| Baseline | 82.5 | 14.2 |\n| KAS v1 | 94.1 | 9.8 |"
    t_md = parse_table_from_text(md)
    assert len(t_md.rows) == 3
    assert t_md.rows[0] == ["Model", "Accuracy", "Latency"]
    assert t_md.rows[2][1] == "94.1"

    csv_raw = "Study,Score,Notes\nNguyen,88.0,Baseline\nTran,91.5,Improved"
    t_csv = parse_table_from_text(csv_raw)
    assert t_csv.rows[1] == ["Nguyen", "88.0", "Baseline"]

    tsv_raw = "Khoa\tĐiểm\tGhi chú\nY học\t9.2\tXuất sắc\nVật lý\t8.8\tGiỏi"
    t_tsv = parse_table_from_text(tsv_raw)
    assert t_tsv.rows[0] == ["Khoa", "Điểm", "Ghi chú"]
    assert t_tsv.rows[2][0] == "Vật lý"

    html_raw = (
        "<table><caption>Kết quả thí nghiệm (实验结果)</caption>"
        "<thead><tr><th>Method</th><th>F1</th></tr></thead>"
        "<tbody><tr><td>BM25</td><td>0.74</td></tr><tr><td>GraphRAG</td><td>0.91</td></tr></tbody></table>"
    )
    t_html = parse_table_from_text(html_raw)
    assert t_html.caption == "Kết quả thí nghiệm (实验结果)"
    assert t_html.rows == [["Method", "F1"], ["BM25", "0.74"], ["GraphRAG", "0.91"]]


def test_merge_multipage_tables() -> None:
    t1 = TableData(table_id="t1", source_page=1, caption="Results", rows=[["ID", "Score"], ["A", "10"], ["B", "20"]])
    t2 = TableData(table_id="t2", source_page=2, caption="Results (continued)", rows=[["ID", "Score"], ["C", "30"], ["D", "40"]])
    t3 = TableData(table_id="t3", source_page=3, caption="Other", rows=[["Col1", "Col2", "Col3"], ["x", "y", "z"]])

    merged = merge_multipage_tables([t1, t2, t3])
    assert len(merged) == 2
    assert merged[0].rows == [["ID", "Score"], ["A", "10"], ["B", "20"], ["C", "30"], ["D", "40"]]
    assert len(t1.rows) == 3  # input not mutated
    assert len(merged[1].rows[0]) == 3


def test_compute_summary_row_and_literature_matrix() -> None:
    tbl = TableData(
        table_id="s1",
        rows=[
            ["Group", "Recall", "Latency_ms", "Comment"],
            ["Alpha", "80", "10.0", "ok"],
            ["Beta", "90", "20.0", "fast"],
            ["Gamma", "100", "30.0", "best"],
        ],
    )
    out = compute_summary_row(tbl, metrics=("sum", "mean", "median", "min", "max", "std"), precision=2)
    assert len(out.rows) == 10
    assert out.rows[4] == ["Sum", "270.00", "60.00", ""]
    assert out.rows[5] == ["Mean", "90.00", "20.00", ""]
    assert out.rows[6] == ["Median", "90.00", "20.00", ""]
    assert out.rows[7] == ["Min", "80.00", "10.00", ""]
    assert out.rows[8] == ["Max", "100.00", "30.00", ""]
    assert out.rows[9] == ["SD", "10.00", "10.00", ""]
    assert len(tbl.rows) == 4  # original preserved

    with pytest.raises(ValueError, match="Unsupported summary metric"):
        compute_summary_row(tbl, metrics=("variance",))

    matrix = build_literature_matrix(
        [
            {"authors": ["Le", "Pham"], "year": 2025, "title": "Hybrid RAG", "method": "RRF", "dataset": "VN-Bench", "results": "+12% NDCG"},
            {"author": "Chen", "year": 2024, "title": "Graph Index", "methodology": "PPR", "corpus": "SciDocs", "key_findings": "3x recall"},
        ]
    )
    assert matrix.rows[0] == ["Author/Year", "Title", "Method", "Dataset", "Findings"]
    assert matrix.rows[1][0] == "Le, Pham (2025)"
    assert matrix.rows[2][4] == "3x recall"


def test_apa7_table_exporters(tmp_path: Path) -> None:
    tbl = TableData(
        table_id="apa1",
        caption="Hiệu năng truy hồi đa ngôn ngữ (多语言检索)",
        rows=[["System", "MRR@10", "Time (ms)"], ["BM25 & Co.", "0.71", "12.4"], ["KAS GraphRAG", "0.89", "18.7"]],
    )
    md = render_table_markdown(tbl, table_num=2, note="Source: Internal benchmark.", lang="vi")
    assert "**Bảng 2**" in md
    assert "*Ghi chú.* Source: Internal benchmark." in md
    assert "| :--- | ---: | ---: |" in md

    html_out = render_table_html(tbl, table_num=1, note="p < 0.05.")
    assert "border-top:2px solid" in html_out
    assert "border-bottom:2px solid" in html_out
    assert "border-left:none;border-right:none;" in html_out
    assert "BM25 &amp; Co." in html_out
    assert "p &lt; 0.05." in html_out

    tex = render_table_latex_booktabs(tbl, table_num=3, note="50% split.")
    assert r"\toprule" in tex and r"\midrule" in tex and r"\bottomrule" in tex
    assert r"\begin{tabular}{lrr}" in tex
    assert "|" not in tex.split(r"\begin{tabular}")[1].split("\n")[0]
    assert r"BM25 \& Co." in tex and r"50\%" in tex

    docx_xml = render_table_docx_xml(tbl, table_num=1, note="APA 7th test.", font_name="Times New Roman")
    root = ET.fromstring(docx_xml)
    assert root.tag == f"{W_NS}tbl"
    assert root.find(f".//{W_NS}tblHeader") is not None
    borders = root.find(f".//{W_NS}tblBorders")
    assert borders is not None
    assert borders.find(f"{W_NS}top").attrib[f"{W_NS}sz"] == "12"  # type: ignore[union-attr]
    assert borders.find(f"{W_NS}bottom").attrib[f"{W_NS}sz"] == "12"  # type: ignore[union-attr]
    assert borders.find(f"{W_NS}left").attrib[f"{W_NS}val"] == "none"  # type: ignore[union-attr]
    assert borders.find(f"{W_NS}right").attrib[f"{W_NS}val"] == "none"  # type: ignore[union-attr]
    assert borders.find(f"{W_NS}insideV").attrib[f"{W_NS}val"] == "none"  # type: ignore[union-attr]
    tc_bottom = root.find(f".//{W_NS}tcBorders/{W_NS}bottom")
    assert tc_bottom is not None and tc_bottom.attrib[f"{W_NS}sz"] == "6"

    xlsx_path = export_table_xlsx(tbl, tmp_path / "apa_table.xlsx", table_num=1, note="Measured on CPU.")
    assert xlsx_path.is_file()
    wb = openpyxl.load_workbook(xlsx_path)
    ws = wb.active
    assert ws is not None
    assert ws.views.sheetView[0].showGridLines is False
    assert ws.cell(row=1, column=1).value == "Table 1"
    header_cell = ws.cell(row=3, column=1)
    assert header_cell.border.top.style == "medium"
    assert header_cell.border.bottom.style == "thin"
    assert header_cell.border.left.style is None
    last_cell = ws.cell(row=5, column=2)
    assert last_cell.border.bottom.style == "medium"
    assert isinstance(last_cell.value, float) and math.isclose(last_cell.value, 0.89)


# ---------------------------------------------------------------------------
# 2. Mermaid + Standalone SVG Diagrams (`diagrams.py`)
# ---------------------------------------------------------------------------


def test_validate_mermaid_syntax_catches_errors() -> None:
    bad_parens = "flowchart LR\n  A[Input (raw)] --> B[Output]"
    res_parens = validate_mermaid_syntax(bad_parens)
    assert not res_parens["valid"]
    assert any("unquoted" in e.lower() for e in res_parens["errors"])

    bad_arrow = "flowchart TD\n  A[\"Start\"] -> B[\"End\"]"
    res_arrow = validate_mermaid_syntax(bad_arrow)
    assert not res_arrow["valid"]
    assert any("arrow" in e.lower() for e in res_arrow["errors"])

    empty_graph = "flowchart LR\n  %% only a comment"
    res_empty = validate_mermaid_syntax(empty_graph)
    assert not res_empty["valid"]
    assert any("no nodes" in e.lower() for e in res_empty["errors"])

    good = 'flowchart LR\n  A["Đầu vào (UTF-8)"] -->|"xử lý"| B["Kết quả 研究"]'
    res_good = validate_mermaid_syntax(good)
    assert res_good["valid"]
    assert res_good["node_count"] == 2 and res_good["edge_count"] == 1


@pytest.mark.parametrize("theme", ["paper", "ink"])
def test_all_diagram_kinds_valid_svg_unicode(theme: str, tmp_path: Path) -> None:
    specs = [
        DiagramSpec(
            kind="flowchart",
            title="Quy trình Số hóa Học thuật (LR)",
            direction="LR",
            theme=theme,
            nodes=[
                DiagramNode("a", "Quét tài liệu tiếng Việt"),
                DiagramNode("b", "Chuẩn hóa NFC & OMML"),
                DiagramNode("c", "Xuất bản 学術 PDF/DOCX"),
            ],
            edges=[DiagramEdge("a", "b", label="OCR"), DiagramEdge("b", "c", label="IR v2")],
        ),
        DiagramSpec(
            kind="flowchart",
            title="Top-Down Architecture",
            direction="TD",
            theme=theme,
            nodes=[DiagramNode("l0", "L0 Foundation"), DiagramNode("l1", "L1 Core"), DiagramNode("l2", "L2 Store")],
            edges=[DiagramEdge("l0", "l1"), DiagramEdge("l1", "l2")],
        ),
        DiagramSpec(
            kind="mindmap",
            title="Bản đồ Tri thức Nghiên cứu",
            theme=theme,
            nodes=[
                DiagramNode("root", "Karius System"),
                DiagramNode("p1", "Kho Lưu trữ"),
                DiagramNode("p2", "Số hóa Tài liệu"),
                DiagramNode("p3", "Đồ thị Tri thức"),
                DiagramNode("p2a", "Công thức OMML"),
                DiagramNode("p3a", "GraphRAG 研究"),
            ],
            edges=[
                DiagramEdge("root", "p1"),
                DiagramEdge("root", "p2"),
                DiagramEdge("root", "p3"),
                DiagramEdge("p2", "p2a"),
                DiagramEdge("p3", "p3a"),
            ],
        ),
        DiagramSpec(
            kind="timeline",
            title="Lịch sử Phát triển Hệ thống",
            theme=theme,
            nodes=[
                DiagramNode("t1", "SQLite WAL Core", group="2024 Q1"),
                DiagramNode("t2", "Digitizer Studio 数字化", group="2025 Q2"),
                DiagramNode("t3", "GraphRAG v2 & Visuals", group="2026 Q4"),
            ],
        ),
        DiagramSpec(
            kind="knowledge_graph",
            title="Mạng lưới Trích dẫn Học thuật",
            theme=theme,
            nodes=[
                DiagramNode("d1", "Bài báo A (2024)", group="core"),
                DiagramNode("d2", "Luận văn B", group="core"),
                DiagramNode("d3", "Phản biện C", group="critique"),
                DiagramNode("d4", "Chương 1", group="section"),
                DiagramNode("d5", "Ghi chú 研究", group="note"),
            ],
            edges=[
                DiagramEdge("d2", "d1", kind="cites", weight=2.0),
                DiagramEdge("d2", "d3", kind="contradicts", weight=1.5),
                DiagramEdge("d1", "d2", kind="supports", weight=1.2),
                DiagramEdge("d4", "d1", kind="part_of", weight=1.0),
                DiagramEdge("d5", "d1", kind="annotates", weight=1.0),
            ],
        ),
    ]

    for spec in specs:
        res = render_diagram(spec)
        svg = res["svg"]
        root = ET.fromstring(svg)
        assert root.tag.endswith("svg")
        assert res["mermaid"].strip() != ""
        if spec.kind == "knowledge_graph":
            assert "Legend:" in svg
            for rel in ("cites", "supports", "contradicts", "part_of", "annotates"):
                assert rel in svg

    if theme == "paper":
        parsed = parse_mermaid_spec("timeline\n  title Research Plan\n  2024 : Corpus\n  2025 : Model")
        assert parsed.kind == "timeline" and len(parsed.nodes) == 2

        svg_out = export_diagram(specs[0], tmp_path / "flow.svg", fmt="svg")
        mmd_out = export_diagram(specs[0], tmp_path / "flow.mmd", fmt="mmd")
        png_out = export_diagram(specs[4], tmp_path / "kg.png", fmt="png")
        assert Path(svg_out["path"]).is_file()
        assert Path(mmd_out["path"]).is_file()
        assert Path(png_out["path"]).read_bytes().startswith(b"\x89PNG\r\n\x1a\n")


# ---------------------------------------------------------------------------
# 3. Scientific Charts & Pure-Python OLS Regression (`charts.py`)
# ---------------------------------------------------------------------------


def test_ols_regression_accuracy() -> None:
    perfect_pos = [(1.0, 3.0), (2.0, 5.0), (3.0, 7.0), (4.0, 9.0)]
    st_pos = compute_ols_regression(perfect_pos)
    assert math.isclose(st_pos["slope"], 2.0, rel_tol=1e-9)
    assert math.isclose(st_pos["intercept"], 1.0, rel_tol=1e-9)
    assert math.isclose(st_pos["r"], 1.0, rel_tol=1e-9)
    assert math.isclose(st_pos["r_squared"], 1.0, rel_tol=1e-9)

    perfect_neg = [(0.0, 10.0), (2.0, 6.0), (4.0, 2.0)]
    st_neg = compute_ols_regression(perfect_neg)
    assert math.isclose(st_neg["slope"], -2.0, rel_tol=1e-9)
    assert math.isclose(st_neg["r"], -1.0, rel_tol=1e-9)
    assert math.isclose(st_neg["r_squared"], 1.0, rel_tol=1e-9)

    # Known empirical dataset: x=[1,2,3,4,5], y=[2,4,5,4,5] -> slope=0.6, intercept=2.2, r=0.7745966692
    empirical = [(1.0, 2.0), (2.0, 4.0), (3.0, 5.0), (4.0, 4.0), (5.0, 5.0)]
    st_emp = compute_ols_regression(empirical)
    assert math.isclose(st_emp["slope"], 0.6, abs_tol=1e-9)
    assert math.isclose(st_emp["intercept"], 2.2, abs_tol=1e-9)
    assert math.isclose(st_emp["r"], math.sqrt(0.6), abs_tol=1e-9)
    assert math.isclose(st_emp["r_squared"], 0.6, abs_tol=1e-9)


@pytest.mark.parametrize("theme", ["paper", "ink"])
def test_all_chart_kinds_valid_svg_and_png(theme: str, tmp_path: Path) -> None:
    charts = [
        ChartSpec(
            kind="bar",
            title="Điểm F1 theo Mô hình (模型评估)",
            x_label="Mô hình",
            y_label="F1 (%)",
            labels=["BM25", "Dense", "Hybrid", "GraphRAG"],
            series=[ChartSeries("F1", values=[72.5, 81.0, 88.4, 93.2])],
            theme=theme,
        ),
        ChartSpec(
            kind="grouped_bar",
            title="So sánh Độ chính xác & Độ phủ",
            labels=["Tiếng Việt", "English", "日本語"],
            series=[
                ChartSeries("Precision", values=[91.0, 94.0, 89.5]),
                ChartSeries("Recall", values=[87.5, 92.0, 86.0]),
            ],
            theme=theme,
        ),
        ChartSpec(
            kind="horizontal_bar",
            title="Thời gian xử lý (ms)",
            x_label="Milliseconds",
            labels=["Phân tách trang", "Nhận dạng OCR", "Lập chỉ mục SQLite"],
            series=[ChartSeries("Latency", values=[12.4, 48.9, 6.2])],
            theme=theme,
        ),
        ChartSpec(
            kind="line",
            title="Tốc độ hội tụ theo Epoch",
            x_label="Epoch",
            y_label="Loss",
            labels=["1", "2", "3", "4", "5"],
            series=[
                ChartSeries("Train", values=[1.42, 0.98, 0.65, 0.41, 0.28]),
                ChartSeries("Validation", values=[1.50, 1.05, 0.74, 0.52, 0.44]),
            ],
            theme=theme,
        ),
        ChartSpec(
            kind="scatter",
            title="Tương quan Độ dài Tài liệu & Thời gian",
            x_label="Số trang",
            y_label="Giây",
            series=[ChartSeries("Corpus", points=[(1.0, 2.0), (2.0, 4.0), (3.0, 5.0), (4.0, 4.0), (5.0, 5.0)])],
            theme=theme,
        ),
        ChartSpec(
            kind="heatmap",
            title="Ma trận Tương đồng Ngữ nghĩa (相似度)",
            labels=["Toán", "Vật lý", "Hóa học"],
            row_labels=["Toán", "Vật lý", "Hóa học"],
            matrix=[[1.0, 0.78, 0.42], [0.78, 1.0, 0.65], [0.42, 0.65, 1.0]],
            theme=theme,
        ),
    ]

    for spec in charts:
        svg = render_chart_svg(spec)
        root = ET.fromstring(svg)
        assert root.tag.endswith("svg")
        if spec.kind == "scatter":
            assert "r = 0.7746" in svg
            assert "R^2 = 0.6000" in svg

    if theme == "paper":
        exp_svg = export_chart(charts[4], tmp_path / "scatter.svg", fmt="svg")
        exp_png = export_chart(charts[5], tmp_path / "heatmap.png", fmt="png")
        assert Path(exp_svg["path"]).is_file()
        assert math.isclose(exp_svg["stats"]["r_squared"], 0.6, abs_tol=1e-9)
        assert Path(exp_png["path"]).read_bytes().startswith(b"\x89PNG\r\n\x1a\n")


# ---------------------------------------------------------------------------
# 4. Unified Facade & CanonicalDocument IR Integration (`__init__.py`)
# ---------------------------------------------------------------------------


def test_unified_facade_and_ir_blocks(tmp_path: Path) -> None:
    tbl_res = create_visual(
        "table",
        {"raw": "Name,Val\nA,1\nB,2", "caption": "Demo Table"},
        fmt="markdown",
        table_num=1,
    )
    assert tbl_res["visual_type"] == "table"
    tbl_block = DocBlock.from_dict(tbl_res["ir_block"])
    assert tbl_block.block_type == BlockType.TABLE
    assert tbl_block.table_data is not None and len(tbl_block.table_data.rows) == 3

    diag_res = create_visual(
        "diagram",
        'flowchart LR\n  A["Start"] --> B["Finish"]',
        output_path=tmp_path / "facade_diag.svg",
        fmt="svg",
    )
    assert diag_res["visual_type"] == "diagram"
    diag_block = DocBlock.from_dict(diag_res["ir_block"])
    assert diag_block.block_type == BlockType.MEDIA
    assert diag_block.media_asset is not None and diag_block.media_asset.kind == "diagram"

    chart_res = create_visual(
        "chart",
        {
            "kind": "scatter",
            "title": "Linear Check",
            "series": [{"name": "S", "points": [[1, 2], [2, 4], [3, 6]]}],
        },
        output_path=tmp_path / "facade_chart.svg",
        fmt="svg",
    )
    assert chart_res["visual_type"] == "chart"
    assert math.isclose(chart_res["stats"]["r"], 1.0, abs_tol=1e-9)
    chart_block = DocBlock.from_dict(chart_res["ir_block"])
    assert chart_block.block_type == BlockType.MEDIA
    assert chart_block.media_asset is not None and chart_block.media_asset.kind == "chart"

    # Direct facade helpers
    assert "Table 4" in render_table("K,V\n1,2", table_num=4)["content"]
    assert "<svg" in render_chart({"kind": "bar", "labels": ["A"], "series": [{"name": "S", "values": [5]}]})["svg"]

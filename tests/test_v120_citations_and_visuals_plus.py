"""Comprehensive tests for KAS v1.2.0 WP-2.5: OpenAlex Citation Graph & Visuals+."""

from __future__ import annotations

import csv
import io
import sqlite3
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any, Dict, List

import pytest

from karius_academic_system.ops import citations as cite_ops
from karius_academic_system.store.citation_repo import (
    batch_upsert_citation_edges,
    citation_graph_stats,
    ensure_citation_edges_table,
    get_citation_neighbors,
    normalize_doi,
    upsert_citation_edge,
)
from karius_academic_system.studio.visuals.charts import (
    CHART_PALETTE,
    OKABE_ITO_PALETTE,
    SUPPORTED_CHART_TYPES,
    ChartSeries,
    ChartSpec,
    render_chart_svg,
)
from karius_academic_system.studio.visuals.diagrams import (
    SUPPORTED_DIAGRAM_TYPES,
    DiagramEdge,
    DiagramNode,
    DiagramSpec,
    parse_mermaid_spec,
    render_diagram,
    validate_mermaid_syntax,
)
from karius_academic_system.studio.visuals.tables import (
    DEFAULT_LITERATURE_MATRIX_COLUMNS,
    _export_table_xlsx_stdlib,
    build_literature_review_matrix,
    export_literature_matrix,
)

SVG_NS = "{http://www.w3.org/2000/svg}"
EXPECTED_OKABE_ITO = (
    "#0072B2",
    "#E69F00",
    "#009E73",
    "#CC79A7",
    "#56B4E9",
    "#D55E00",
    "#F0E442",
    "#000000",
)


def _new_mem_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    ensure_citation_edges_table(conn)
    return conn


# ---------------------------------------------------------------------------
# 1. SQLite Citation Graph Repository (`store/citation_repo.py`)
# ---------------------------------------------------------------------------


def test_normalize_doi_variants() -> None:
    assert normalize_doi("https://doi.org/10.1000/XYZ.123.") == "10.1000/xyz.123"
    assert normalize_doi("http://dx.doi.org/10.1038/s41586-020-2649-2;") == "10.1038/s41586-020-2649-2"
    assert normalize_doi("DOI: 10.1145/3290605.3300233,") == "10.1145/3290605.3300233"
    assert normalize_doi("doi:https://doi.org/10.48550/arXiv.2301.00001") == "10.48550/arxiv.2301.00001"
    assert normalize_doi("   ") == ""


def test_citation_repo_crud_neighbors_and_stats() -> None:
    conn = _new_mem_conn()
    try:
        row_id = upsert_citation_edge(
            conn,
            "https://doi.org/10.1000/A",
            "doi:10.1000/B",
            relation_type="cites",
            src_doc_id=10,
            dst_doc_id=20,
            openalex_id="https://openalex.org/W1",
            weight=1.5,
            metadata={"year": 2024},
        )
        assert row_id > 0

        # Upsert same (src, dst, relation_type) updates in place without duplicating
        row_id2 = upsert_citation_edge(
            conn,
            "10.1000/a",
            "10.1000/b",
            relation_type="cites",
            weight=2.0,
            metadata={"year": 2025},
        )
        assert row_id2 == row_id

        with pytest.raises(ValueError, match="non-empty"):
            upsert_citation_edge(conn, "", "10.1000/b")

        # Batch upsert mixed dicts + tuples + invalid row
        written = batch_upsert_citation_edges(
            conn,
            [
                {"src_doi": "10.1000/c", "dst_doi": "10.1000/b", "relation_type": "cites", "weight": 1.0},
                ("10.1000/d", "10.1000/e", "supports", 30, 40, "W4", 0.8, {"note": "component 2"}),
                {"src_doi": "", "dst_doi": "10.1000/x"},
            ],
        )
        assert written == 2

        nbrs_b = get_citation_neighbors(conn, "https://doi.org/10.1000/B", direction="both")
        assert nbrs_b["cites"] == []
        assert len(nbrs_b["cited_by"]) == 2
        assert {e["src_doi"] for e in nbrs_b["cited_by"]} == {"10.1000/a", "10.1000/c"}
        edge_ab = next(e for e in nbrs_b["cited_by"] if e["src_doi"] == "10.1000/a")
        assert edge_ab["weight"] == 2.0
        assert edge_ab["src_doc_id"] == 10
        assert edge_ab["dst_doc_id"] == 20
        assert edge_ab["metadata"] == {"year": 2025}

        nbrs_out = get_citation_neighbors(conn, "10.1000/a", direction="cites")
        assert len(nbrs_out["cites"]) == 1 and nbrs_out["cited_by"] == []

        nbrs_in = get_citation_neighbors(conn, "10.1000/b", direction="cited_by")
        assert nbrs_in["cites"] == [] and len(nbrs_in["cited_by"]) == 2

        with pytest.raises(ValueError, match="Invalid direction"):
            get_citation_neighbors(conn, "10.1000/b", direction="sideways")

        stats = citation_graph_stats(conn, top_k=5)
        assert stats["edge_count"] == 3
        assert stats["unique_dois"] == 5
        assert stats["connected_components"] == 2
        assert stats["top_cited_dois"][0] == {"doi": "10.1000/b", "citation_count": 2}
        assert stats["relation_counts"] == {"cites": 2, "supports": 1}
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# 2. OpenAlex Opt-In Batch Fetch & Citation Graph Sync (`ops/citations.py`)
# ---------------------------------------------------------------------------


def test_fetch_openalex_batch_opt_in_guard_zero_network(monkeypatch: pytest.MonkeyPatch) -> None:
    def _forbid(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("Network call must never execute when allow_network=False")

    monkeypatch.setattr(urllib.request, "urlopen", _forbid)
    monkeypatch.setattr(cite_ops, "_http_get_bytes", _forbid)

    res = cite_ops.fetch_openalex_batch(["10.1000/one", "10.1000/two"])
    assert res["ok"] is False
    assert res["opt_in_required"] is True
    assert res["network_blocked"] is True
    assert res["batches"] == 0
    assert res["works"] == []

    conn = _new_mem_conn()
    try:
        sync_res = cite_ops.sync_citation_graph_from_openalex(conn, ["10.1000/one"], allow_network=False)
        assert sync_res["ok"] is False
        assert sync_res["edges_upserted"] == 0
    finally:
        conn.close()


def test_fetch_openalex_batch_chunking_120_dois_and_polite_pool() -> None:
    dois = [f"https://doi.org/10.5555/paper.{i:03d}" for i in range(120)]
    dois.append("10.5555/PAPER.000")  # duplicate should be deduplicated

    calls: List[Dict[str, Any]] = []

    def _mock_fetcher(url: str, headers: Dict[str, str]) -> Dict[str, Any]:
        parsed = urllib.parse.urlparse(url)
        qs = urllib.parse.parse_qs(parsed.query)
        flt = qs["filter"][0]
        assert flt.startswith("doi:")
        chunk = flt[4:].split("|")
        calls.append({"url": url, "headers": headers, "qs": qs, "chunk": chunk})
        return {"results": [{"id": f"https://openalex.org/W{idx}", "doi": f"https://doi.org/{d}"} for idx, d in enumerate(chunk)]}

    res = cite_ops.fetch_openalex_batch(
        dois,
        allow_network=True,
        mailto="research@karius.edu",
        fetcher=_mock_fetcher,
    )
    assert res["ok"] is True
    assert res["requested_dois"] == 120
    assert res["batches"] == 3
    assert len(calls) == 3
    assert [len(c["chunk"]) for c in calls] == [50, 50, 20]
    assert len(res["works"]) == 120
    for c in calls:
        assert c["qs"]["per-page"] == ["50"]
        assert c["qs"]["mailto"] == ["research@karius.edu"]
        assert "mailto:research@karius.edu" in c["headers"]["User-Agent"]


def test_sync_citation_graph_from_openalex_persists_sqlite() -> None:
    conn = _new_mem_conn()
    try:
        def _mock_fetcher(url: str, headers: Dict[str, str]) -> Dict[str, Any]:
            assert "api.openalex.org/works" in url
            return {
                "results": [
                    {
                        "id": "https://openalex.org/W100",
                        "doi": "https://doi.org/10.1000/root",
                        "display_name": "Root Paper",
                        "publication_year": 2022,
                        "cited_by_count": 42,
                        "referenced_works": [],
                    },
                    {
                        "id": "https://openalex.org/W200",
                        "doi": "https://doi.org/10.1000/child",
                        "display_name": "Child Paper",
                        "publication_year": 2025,
                        "cited_by_count": 5,
                        "referenced_works": [
                            "https://openalex.org/W100",
                            "https://openalex.org/W999",
                        ],
                        "referenced_work_dois": ["https://doi.org/10.1000/ext"],
                    },
                ]
            }

        res = cite_ops.sync_citation_graph_from_openalex(
            conn,
            ["10.1000/root", "10.1000/child"],
            allow_network=True,
            mailto="lab@example.org",
            fetcher=_mock_fetcher,
        )
        assert res["ok"] is True
        assert res["batches"] == 1
        assert res["works_fetched"] == 2
        assert res["edges_upserted"] == 3
        assert res["stats"]["edge_count"] == 3

        nbrs = get_citation_neighbors(conn, "10.1000/child", direction="cites")
        targets = {e["dst_doi"] for e in nbrs["cites"]}
        assert targets == {"10.1000/root", "10.1000/ext", "openalex:w999"}

        root_in = get_citation_neighbors(conn, "10.1000/root", direction="cited_by")
        assert len(root_in["cited_by"]) == 1
        assert root_in["cited_by"][0]["src_doi"] == "10.1000/child"
        assert root_in["cited_by"][0]["openalex_id"] == "https://openalex.org/W200"
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# 3. Literature Review Matrix Exports (`studio/visuals/tables.py`)
# ---------------------------------------------------------------------------


def test_literature_review_matrix_all_export_formats(tmp_path: Path) -> None:
    entries = [
        {
            "cite_key": "nguyen2025graphrag",
            "doi": "10.1000/vn.2025.01",
            "authors": ["Nguyen, A.", "Tran, B."],
            "year": 2025,
            "title": "Unified GraphRAG for Academic Vaults",
            "methodology": "Hybrid BM25 + PPR",
            "dataset_corpus": "VN-DocBench (10k docs)",
            "key_findings": "+14.2% MRR@10 over dense baseline",
            "limitations": "Requires citation links",
            "citations": 28,
        },
        {
            "cite_key": "smith2024omml",
            "doi": "10.1000/en.2024.09",
            "author": "Smith, J.",
            "year": 2024,
            "title": "Lossless OMML Math Conversion",
            "method": "Deterministic AST",
            "corpus": "arXiv STEM 5k",
            "findings": "99.4% exact round-trip",
            "weaknesses": "Complex matrices",
            "cited_by_count": 64,
        },
    ]

    tbl = build_literature_review_matrix(entries)
    assert tuple(tbl.rows[0]) == DEFAULT_LITERATURE_MATRIX_COLUMNS
    assert len(tbl.rows) == 3
    assert tbl.rows[1][0] == "nguyen2025graphrag (10.1000/vn.2025.01)"
    assert tbl.rows[1][1] == "Nguyen, A., Tran, B. (2025)"
    assert tbl.rows[2][7] == "64"

    # 1. .xlsx export (standard path)
    xlsx_path = export_literature_matrix(entries, tmp_path / "matrix.xlsx", fmt="xlsx", note="Compiled 2026.")
    assert xlsx_path.is_file()
    with zipfile.ZipFile(xlsx_path, "r") as zf:
        names = set(zf.namelist())
        assert "xl/worksheets/sheet1.xml" in names
        assert "[Content_Types].xml" in names
        sheet_xml = zf.read("xl/worksheets/sheet1.xml")
        ET.fromstring(sheet_xml)

    # Pure-Python stdlib xlsx writer verification
    xlsx_stdlib = _export_table_xlsx_stdlib(tbl, tmp_path / "matrix_stdlib.xlsx", note="Stdlib fallback")
    with zipfile.ZipFile(xlsx_stdlib, "r") as zf:
        assert "xl/worksheets/sheet1.xml" in set(zf.namelist())
        sheet_text = zf.read("xl/worksheets/sheet1.xml").decode("utf-8")
        assert "Unified GraphRAG" in sheet_text

    # 2. .csv export (must start with UTF-8 BOM)
    csv_path = export_literature_matrix(entries, tmp_path / "matrix.csv", fmt="csv")
    raw_bytes = csv_path.read_bytes()
    assert raw_bytes.startswith(b"\xef\xbb\xbf")
    parsed_csv = list(csv.reader(io.StringIO(raw_bytes.decode("utf-8-sig"))))
    assert parsed_csv[0] == list(DEFAULT_LITERATURE_MATRIX_COLUMNS)
    assert len(parsed_csv) == 3

    # 3. .md export
    md_path = export_literature_matrix(entries, tmp_path / "matrix.md", fmt="md", note="APA 7th")
    md_text = md_path.read_text(encoding="utf-8")
    assert "**Table 1**" in md_text
    assert "Unified GraphRAG for Academic Vaults" in md_text
    assert "*Note.* APA 7th" in md_text

    # 4. .docx export (valid OOXML ZIP)
    docx_path = export_literature_matrix(entries, tmp_path / "matrix.docx", fmt="docx")
    with zipfile.ZipFile(docx_path, "r") as zf:
        assert "word/document.xml" in set(zf.namelist())
        doc_root = ET.fromstring(zf.read("word/document.xml"))
        assert doc_root.tag.endswith("document")

    with pytest.raises(ValueError, match="Unsupported literature matrix export format"):
        export_literature_matrix(entries, tmp_path / "bad.txt", fmt="txt")


# ---------------------------------------------------------------------------
# 4. All 7 Diagram Types (`studio/visuals/diagrams.py`)
# ---------------------------------------------------------------------------


def test_all_seven_diagram_types_mermaid_and_svg() -> None:
    assert len(SUPPORTED_DIAGRAM_TYPES) >= 7
    for req in ("flowchart", "mindmap", "timeline", "knowledge_graph", "sequenceDiagram", "erDiagram", "gantt"):
        assert req in SUPPORTED_DIAGRAM_TYPES

    specs = [
        DiagramSpec(
            kind="flowchart",
            title="Pipeline",
            nodes=[DiagramNode("a", "Ingest"), DiagramNode("b", "Index")],
            edges=[DiagramEdge("a", "b", label="SQLite")],
        ),
        DiagramSpec(
            kind="mindmap",
            title="Research Map",
            nodes=[DiagramNode("r", "KAS"), DiagramNode("p1", "Vault"), DiagramNode("p2", "Studio")],
            edges=[DiagramEdge("r", "p1"), DiagramEdge("r", "p2")],
        ),
        DiagramSpec(
            kind="timeline",
            title="Milestones",
            nodes=[DiagramNode("t1", "v1.0 Genesis", group="2025"), DiagramNode("t2", "v1.2 Visuals+", group="2026")],
        ),
        DiagramSpec(
            kind="knowledge_graph",
            title="Citation Net",
            nodes=[DiagramNode("n1", "Paper A", group="core"), DiagramNode("n2", "Paper B", group="core")],
            edges=[DiagramEdge("n1", "n2", kind="cites", weight=1.5)],
        ),
        DiagramSpec(
            kind="sequenceDiagram",
            title="MCP Request Flow",
            nodes=[DiagramNode("client", "AI Client"), DiagramNode("mcp", "KAS MCP"), DiagramNode("db", "SQLite WAL")],
            edges=[
                DiagramEdge("client", "mcp", label="kas_search()", kind="sync"),
                DiagramEdge("mcp", "db", label="FTS5 + Graph", kind="sync"),
                DiagramEdge("db", "mcp", label="Ranked rows", kind="async"),
                DiagramEdge("mcp", "client", label="JSON payload", kind="reply"),
            ],
        ),
        DiagramSpec(
            kind="erDiagram",
            title="Citation Schema",
            nodes=[
                DiagramNode("DOCUMENTS", "DOCUMENTS", meta={"attributes": ["int id PK", "text doi UK"]}),
                DiagramNode("CITATION_EDGES", "CITATION_EDGES", meta={"attributes": ["int id PK", "text src_doi", "text dst_doi"]}),
            ],
            edges=[DiagramEdge("DOCUMENTS", "CITATION_EDGES", label="cites", kind="||--o{")],
        ),
        DiagramSpec(
            kind="gantt",
            title="KAS v1.2.0 Delivery",
            nodes=[
                DiagramNode("g1", "Citation Repo", group="Wave 2A", meta={"start": 0, "duration": 4, "start_date": "2026-01-01"}),
                DiagramNode("g2", "Visuals+ Charts", group="Wave 2A", meta={"start": 4, "duration": 6, "start_date": "2026-01-05"}),
                DiagramNode("g3", "Integration QA", group="Wave 3", meta={"start": 10, "duration": 3, "start_date": "2026-01-11"}),
            ],
        ),
    ]

    for spec in specs:
        out = render_diagram(spec)
        assert out["kind"] == spec.kind
        assert out["mermaid"].strip() != ""
        root = ET.fromstring(out["svg"])
        assert root.tag == f"{SVG_NS}svg"
        assert root.find(f"{SVG_NS}title") is not None
        assert root.find(f"{SVG_NS}desc") is not None
        if spec.kind != "knowledge_graph":
            val = validate_mermaid_syntax(out["mermaid"])
            assert val["valid"], f"Mermaid validation failed for {spec.kind}: {val['errors']}"
            reparsed = parse_mermaid_spec(out["mermaid"])
            assert reparsed.kind == spec.kind
            assert len(reparsed.nodes) == len(spec.nodes)


# ---------------------------------------------------------------------------
# 5. All 10 Chart Types + Okabe-Ito Palette (`studio/visuals/charts.py`)
# ---------------------------------------------------------------------------


def test_okabe_ito_palette_and_all_ten_chart_types() -> None:
    assert OKABE_ITO_PALETTE == EXPECTED_OKABE_ITO
    assert CHART_PALETTE == EXPECTED_OKABE_ITO
    assert len(SUPPORTED_CHART_TYPES) >= 10
    for req in (
        "bar",
        "grouped_bar",
        "horizontal_bar",
        "stacked_bar",
        "line",
        "scatter",
        "heatmap",
        "box_plot",
        "error_bar",
        "forest_plot",
    ):
        assert req in SUPPORTED_CHART_TYPES

    chart_specs: List[ChartSpec | Dict[str, Any]] = [
        ChartSpec(kind="bar", title="Bar", labels=["A", "B"], series=[ChartSeries("S1", values=[10.0, 20.0])]),
        ChartSpec(
            kind="grouped_bar",
            title="Grouped Bar",
            labels=["Q1", "Q2"],
            series=[ChartSeries("M1", values=[80.0, 88.0]), ChartSeries("M2", values=[75.0, 92.0])],
        ),
        ChartSpec(kind="horizontal_bar", title="Horizontal Bar", labels=["X", "Y"], series=[ChartSeries("Time", values=[5.2, 9.1])]),
        ChartSpec(
            kind="stacked_bar",
            title="Corpus Composition",
            x_label="Year",
            y_label="Documents",
            labels=["2024", "2025", "2026"],
            series=[
                ChartSeries("Papers", values=[120.0, 180.0, 240.0]),
                ChartSeries("Books", values=[40.0, 55.0, 70.0]),
                ChartSeries("Theses", values=[15.0, 25.0, 35.0]),
            ],
        ),
        ChartSpec(kind="line", title="Line", labels=["1", "2", "3"], series=[ChartSeries("Loss", values=[1.2, 0.7, 0.3])]),
        ChartSpec(kind="scatter", title="Scatter", series=[ChartSeries("Pts", points=[(1.0, 2.0), (2.0, 4.1), (3.0, 5.9)])]),
        ChartSpec(kind="heatmap", title="Heatmap", labels=["A", "B"], row_labels=["A", "B"], matrix=[[1.0, 0.4], [0.4, 1.0]]),
        ChartSpec(
            kind="box_plot",
            title="Latency Distribution (ms)",
            y_label="ms",
            labels=["BM25", "GraphRAG"],
            series=[
                ChartSeries("BM25", values=[8.0, 9.5, 10.0, 10.5, 11.0, 12.0, 25.0]),
                ChartSeries("GraphRAG", values=[14.0, 15.0, 16.0, 16.5, 17.0, 18.0]),
            ],
        ),
        ChartSpec(
            kind="error_bar",
            title="Accuracy with 95% CI",
            x_label="Dataset",
            y_label="F1 (%)",
            labels=["SciDocs", "VN-Bench"],
            series=[
                ChartSeries("Baseline", values=[78.0, 74.0], errors=[2.1, 2.8]),
                ChartSeries("KAS v1.2", values=[91.0, 89.5], ci_low=[89.2, 87.5], ci_high=[92.6, 91.2]),
            ],
        ),
        {
            "kind": "forest_plot",
            "title": "Meta-Analysis Effect Sizes",
            "x_label": "Standardized Mean Difference",
            "reference_value": 0.0,
            "studies": [
                {"label": "Alpha et al. (2023)", "effect": 0.42, "ci_low": 0.15, "ci_high": 0.69, "weight": 22.0},
                {"label": "Beta et al. (2024)", "effect": 0.58, "ci_low": 0.30, "ci_high": 0.86, "weight": 35.0},
                {"label": "Gamma et al. (2025)", "effect": 0.31, "ci_low": -0.02, "ci_high": 0.64, "weight": 18.0},
                {"label": "Overall (Random Effects)", "effect": 0.46, "ci_low": 0.28, "ci_high": 0.64, "weight": 100.0},
            ],
        },
    ]

    for spec in chart_specs:
        svg = render_chart_svg(spec)
        root = ET.fromstring(svg)
        assert root.tag == f"{SVG_NS}svg"
        title_el = root.find(f"{SVG_NS}title")
        desc_el = root.find(f"{SVG_NS}desc")
        assert title_el is not None and (title_el.text or "").strip() != ""
        assert desc_el is not None and (desc_el.text or "").strip() != ""

        kind = spec["kind"] if isinstance(spec, dict) else spec.kind
        if kind != "heatmap":
            assert any(color in svg for color in OKABE_ITO_PALETTE), f"Okabe-Ito color missing in {kind}"
        if kind == "box_plot":
            # Outlier circle from 25.0 in BM25 group
            assert root.findall(f".//{SVG_NS}circle")
        if kind == "forest_plot":
            # Pooled overall diamond polygon + reference dashed line
            assert root.findall(f".//{SVG_NS}polygon")
            assert "#D55E00" in svg
            assert "0.46 [0.28, 0.64]" in svg

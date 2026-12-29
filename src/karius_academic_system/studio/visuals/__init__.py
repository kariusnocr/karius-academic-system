"""Pillar 2 Academic Visuals Engine (`studio/visuals/`) — Unified Facade.

Provides 100% pure-Python APA 7th academic tables, Mermaid + standalone SVG diagrams,
and scientific SVG/PNG charts ready for `CanonicalDocument` (`BlockType.TABLE` /
`BlockType.MEDIA`), CLI, and MCP `kas_studio_visuals`.
"""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any, Dict, Mapping, Optional, Union

from karius_academic_system.studio.core.ir import (
    BlockType,
    DocBlock,
    MediaAsset,
    TableData,
)
from karius_academic_system.studio.visuals.charts import (
    ChartSeries,
    ChartSpec,
    compute_ols_regression,
    export_chart,
    render_chart_svg,
)
from karius_academic_system.studio.visuals.diagrams import (
    DiagramEdge,
    DiagramNode,
    DiagramSpec,
    export_diagram,
    parse_mermaid_spec,
    render_diagram_mermaid,
    render_diagram_svg,
    validate_mermaid_syntax,
)
from karius_academic_system.studio.visuals.diagrams import render_diagram as _render_diagram_dual
from karius_academic_system.studio.visuals.tables import (
    build_literature_matrix,
    compute_summary_row,
    export_table_xlsx,
    merge_multipage_tables,
    parse_table_from_text,
    render_table_docx_xml,
    render_table_html,
    render_table_latex_booktabs,
    render_table_markdown,
)


def _coerce_table(table_or_payload: Union[TableData, str, Mapping[str, Any]]) -> TableData:
    if isinstance(table_or_payload, TableData):
        return table_or_payload
    if isinstance(table_or_payload, str):
        return parse_table_from_text(table_or_payload)
    if "raw" in table_or_payload:
        return parse_table_from_text(
            str(table_or_payload["raw"]),
            fmt=str(table_or_payload.get("input_fmt") or "auto"),
            table_id=str(table_or_payload.get("table_id") or ""),
            caption=str(table_or_payload.get("caption") or ""),
            has_header=bool(table_or_payload.get("has_header", True)),
        )
    if "records" in table_or_payload:
        cols = table_or_payload.get("columns")
        return build_literature_matrix(
            table_or_payload["records"],
            columns=tuple(cols) if cols else ("Author/Year", "Title", "Method", "Dataset", "Findings"),
            table_id=str(table_or_payload.get("table_id") or f"tbl_{uuid.uuid4().hex[:8]}"),
            caption=str(table_or_payload.get("caption") or "Literature Comparison Matrix"),
        )
    return TableData(
        table_id=str(table_or_payload.get("table_id") or f"tbl_{uuid.uuid4().hex[:8]}"),
        rows=[[str(c) for c in r] for r in (table_or_payload.get("rows") or [])],
        source_page=int(table_or_payload.get("source_page") or 1),
        caption=str(table_or_payload.get("caption") or ""),
        has_header=bool(table_or_payload.get("has_header", True)),
    )


def render_table(
    table: Union[TableData, str, Mapping[str, Any]],
    *,
    fmt: str = "markdown",
    table_num: int = 1,
    note: str = "",
    lang: str = "en",
    font_name: str = "Times New Roman",
    output_path: Optional[Path] = None,
) -> Dict[str, Any]:
    """Render or export an APA 7th academic table and return a CanonicalDocument-ready payload."""
    td = _coerce_table(table)
    f = fmt.lower().strip()
    content = ""
    written_path = ""
    if f in {"md", "markdown"}:
        content = render_table_markdown(td, table_num=table_num, note=note, lang=lang)
    elif f == "html":
        content = render_table_html(td, table_num=table_num, note=note, lang=lang)
    elif f in {"latex", "tex", "booktabs"}:
        content = render_table_latex_booktabs(td, table_num=table_num, note=note, lang=lang)
    elif f in {"docx", "docx_xml", "ooxml"}:
        content = render_table_docx_xml(td, table_num=table_num, note=note, font_name=font_name, lang=lang)
    elif f == "xlsx":
        if output_path is None:
            raise ValueError("output_path is required when fmt='xlsx'")
        written_path = str(export_table_xlsx(td, Path(output_path), table_num=table_num, note=note, lang=lang))
    else:
        raise ValueError(f"Unsupported table render format: {fmt!r}")

    if output_path is not None and f != "xlsx":
        out = Path(output_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(content, encoding="utf-8")
        written_path = str(out)

    block = DocBlock(block_type=BlockType.TABLE, text=td.caption, table_data=td)
    return {
        "visual_type": "table",
        "kind": "apa_table",
        "format": f,
        "title": td.caption,
        "table_id": td.table_id,
        "content": content,
        "output_path": written_path,
        "ir_block": block.to_dict(),
    }


def render_diagram(
    spec: Union[DiagramSpec, Mapping[str, Any], str],
    *,
    fmt: str = "svg",
    output_path: Optional[Path] = None,
) -> Dict[str, Any]:
    """Render dual Mermaid + SVG diagram output and optional file export with IR block."""
    dual = _render_diagram_dual(spec)
    written_path = ""
    if output_path is not None:
        exp = export_diagram(spec, Path(output_path), fmt=fmt)
        written_path = str(exp["path"])
    asset = MediaAsset(
        asset_id=f"diag_{uuid.uuid4().hex[:8]}",
        kind="diagram",
        image_path=written_path,
        caption=dual["title"],
        alt_text=f"{dual['kind']} diagram: {dual['title']}".strip(": "),
    )
    block = DocBlock(
        block_type=BlockType.MEDIA,
        text=dual["title"],
        media_asset=asset,
        metadata={"visual_type": "diagram", "diagram_kind": dual["kind"], "mermaid": dual["mermaid"]},
    )
    return {
        "visual_type": "diagram",
        "kind": dual["kind"],
        "format": fmt,
        "title": dual["title"],
        "theme": dual["theme"],
        "mermaid": dual["mermaid"],
        "svg": dual["svg"],
        "content": dual["mermaid"] if fmt in {"mmd", "mermaid"} else dual["svg"],
        "output_path": written_path,
        "ir_block": block.to_dict(),
    }


def render_chart(
    spec: Union[ChartSpec, Mapping[str, Any]],
    *,
    fmt: str = "svg",
    output_path: Optional[Path] = None,
) -> Dict[str, Any]:
    """Render a scientific chart to SVG (or export SVG/PNG) with OLS stats and IR block."""
    cspec = spec if isinstance(spec, ChartSpec) else ChartSpec.from_dict(spec)
    svg = render_chart_svg(cspec)
    stats = (
        compute_ols_regression([p for s in cspec.series for p in s.points])
        if cspec.kind == "scatter"
        else {}
    )
    written_path = ""
    if output_path is not None:
        exp = export_chart(cspec, Path(output_path), fmt=fmt)
        written_path = str(exp["path"])
    asset = MediaAsset(
        asset_id=f"chart_{uuid.uuid4().hex[:8]}",
        kind="chart",
        image_path=written_path,
        width_px=cspec.width,
        height_px=cspec.height,
        caption=cspec.title,
        alt_text=f"{cspec.kind} chart: {cspec.title}".strip(": "),
    )
    block = DocBlock(
        block_type=BlockType.MEDIA,
        text=cspec.title,
        media_asset=asset,
        metadata={"visual_type": "chart", "chart_kind": cspec.kind, "stats": stats},
    )
    return {
        "visual_type": "chart",
        "kind": cspec.kind,
        "format": fmt,
        "title": cspec.title,
        "theme": cspec.theme,
        "svg": svg,
        "content": svg,
        "stats": stats,
        "output_path": written_path,
        "ir_block": block.to_dict(),
    }


def create_visual(
    visual_type: str,
    payload: Union[Mapping[str, Any], TableData, DiagramSpec, ChartSpec, str],
    *,
    output_path: Optional[Path] = None,
    fmt: Optional[str] = None,
    **kwargs: Any,
) -> Dict[str, Any]:
    """Unified visual factory dispatching `table`, `diagram`, or `chart` generation."""
    vt = visual_type.lower().strip()
    if vt == "table":
        return render_table(payload, fmt=fmt or "markdown", output_path=output_path, **kwargs)  # type: ignore[arg-type]
    if vt == "diagram":
        return render_diagram(payload, fmt=fmt or "svg", output_path=output_path)  # type: ignore[arg-type]
    if vt == "chart":
        return render_chart(payload, fmt=fmt or "svg", output_path=output_path)  # type: ignore[arg-type]
    raise ValueError(f"Unsupported visual_type: {visual_type!r}. Expected 'table', 'diagram', or 'chart'.")


__all__ = [
    "ChartSeries",
    "ChartSpec",
    "DiagramEdge",
    "DiagramNode",
    "DiagramSpec",
    "TableData",
    "build_literature_matrix",
    "compute_ols_regression",
    "compute_summary_row",
    "create_visual",
    "export_chart",
    "export_diagram",
    "export_table_xlsx",
    "merge_multipage_tables",
    "parse_mermaid_spec",
    "parse_table_from_text",
    "render_chart",
    "render_chart_svg",
    "render_diagram",
    "render_diagram_mermaid",
    "render_diagram_svg",
    "render_table",
    "render_table_docx_xml",
    "render_table_html",
    "render_table_latex_booktabs",
    "render_table_markdown",
    "validate_mermaid_syntax",
]

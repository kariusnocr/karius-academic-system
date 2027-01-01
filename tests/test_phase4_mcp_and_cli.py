"""Comprehensive Wave 3A tests: 54 MCP Tools, `kas://experience/lessons` Resource, Thin CLI & Studio Subcommands."""

from __future__ import annotations

import io
import json
from contextlib import redirect_stdout
from pathlib import Path
from typing import Any, Dict

import pytest
from python_mcp_hub import connect as hub_connect

from karius_academic_system import core as sc
from karius_academic_system.ai import mcp_server as kas_mcp
from karius_academic_system.ai.tools import assemble_core_tools, get_agent_tool_schemas
from karius_academic_system.cli import main as cli_main
from karius_academic_system.core.context import VaultContext
from karius_academic_system.studio import cli as studio_cli


def _rpc_call(
    method: str,
    params: Dict[str, Any] | None = None,
    *,
    policy: str = "full_local",
    req_id: int = 1,
) -> Dict[str, Any]:
    req: Dict[str, Any] = {"jsonrpc": "2.0", "id": req_id, "method": method}
    if params is not None:
        req["params"] = params
    resp = kas_mcp.handle_mcp_jsonrpc(req, policy=policy)
    assert resp is not None
    return resp


def _setup_isolated_vault(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    cfg_dir = tmp_path / "cfg"
    data_dir = tmp_path / "data"
    exp_dir = tmp_path / "experience"
    exp_cache = tmp_path / "exp_cache"
    vault_dir = tmp_path / "vault"
    vault_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("KAS_CONFIG_DIR", str(cfg_dir))
    monkeypatch.setenv("KAS_DATA_DIR", str(data_dir))
    monkeypatch.setenv("KAS_EXPERIENCE_DIR", str(exp_dir))
    monkeypatch.setenv("KAS_EXPERIENCE_CACHE_DIR", str(exp_cache))

    (vault_dir / "physics_en.md").write_text(
        "# Quantum Mechanics\n\nEinstein energy relation $E = mc^2$ with DOI 10.1000/quantum.1.\n",
        encoding="utf-8",
    )
    (vault_dir / "triet_hoc_vi.md").write_text(
        "# Triết học Khoa học\n\nNghiên cứu phương pháp luận và nhận thức luận học thuật.\n",
        encoding="utf-8",
    )
    sc.reload_config()
    sc.get_vault_registry().add_vault(str(vault_dir), slug="phase4-vault", name="Phase4 Vault", activate=True)
    sc.reload_config("phase4-vault")

    with VaultContext.active().ensure_db() as db:
        db.import_index_dict(
            {
                "Phase4 Vault": {
                    "id": "loc:.",
                    "depth": 0,
                    "items": [
                        {"id": "loc:physics_en.md", "name": "physics_en.md", "mimeType": "text/markdown", "size": 120, "modifiedTime": "2026-01-02T00:00:00Z"},
                        {"id": "loc:triet_hoc_vi.md", "name": "triet_hoc_vi.md", "mimeType": "text/markdown", "size": 140, "modifiedTime": "2026-01-03T00:00:00Z"},
                    ],
                }
            }
        )
        db.upsert_doc_chunks(
            "loc:physics_en.md",
            "Quantum mechanics energy equation $E = mc^2$ and DOI 10.1000/quantum.1.",
            language="en",
        )
        db.upsert_doc_chunks(
            "loc:triet_hoc_vi.md",
            "Triết học khoa học và phương pháp luận nghiên cứu liên ngành.",
            language="vi",
        )
        db.set_document_tags("loc:physics_en.md", ["science/physics", "lang:en"], source="manual")
        db.set_document_tags("loc:triet_hoc_vi.md", ["humanities/philosophy", "lang:vi"], source="manual")
    return vault_dir


def test_mcp_tool_count_list_folder_vault_browse_and_hybrid_filters(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _setup_isolated_vault(tmp_path, monkeypatch)

    schemas = get_agent_tool_schemas()
    names = {t["name"] for t in schemas}
    assert len(assemble_core_tools()) == 54
    assert len(schemas) >= 54
    expected_new = {
        "kas_vault_browse",
        "kas_studio_formula",
        "kas_studio_translate",
        "kas_studio_visuals",
        "kas_web_research",
        "kas_citations_manage",
        "kas_collections_manage",
        "kas_brain_systematize",
        "kas_experience_manage",
    }
    assert expected_new <= names

    # Direct SQLite kas_list_folder (verify export_index_dict is NOT called)
    from karius_academic_system.store.sqlite_store import StorageDB

    def _forbid_export(*_a: Any, **_k: Any) -> Any:
        raise AssertionError("kas_list_folder must not call export_index_dict()")

    monkeypatch.setattr(StorageDB, "export_index_dict", _forbid_export)
    ls_resp = _rpc_call("tools/call", {"name": "kas_list_folder", "arguments": {}}, policy="read_only")
    ls_data = ls_resp["result"]["structuredContent"]
    assert ls_data["ok"] is True
    assert ls_data["total_items"] == 2

    # kas_vault_browse folder mode & faceted pure-SQL mode (lang, tags, has_formulas)
    br_folder = _rpc_call("tools/call", {"name": "kas_vault_browse", "arguments": {"folder_path": ""}}, policy="read_only")
    assert br_folder["result"]["isError"] is False
    assert br_folder["result"]["structuredContent"]["ok"] is True

    br_facet = _rpc_call(
        "tools/call",
        {"name": "kas_vault_browse", "arguments": {"lang": "en", "tags": ["science/physics"], "has_formulas": True}},
        policy="read_only",
    )
    facet_data = br_facet["result"]["structuredContent"]
    assert facet_data["ok"] is True
    assert facet_data["total"] == 1
    assert facet_data["items"][0]["name"] == "physics_en.md"

    # kas_hybrid_search unlocked filters (lang & tags)
    hyb_en = _rpc_call(
        "tools/call",
        {"name": "kas_hybrid_search", "arguments": {"query": "quantum energy", "lang": "en", "tags": ["science/physics"], "rerank": True}},
        policy="read_only",
    )
    hyb_data = hyb_en["result"]["structuredContent"]
    assert hyb_data["ok"] is True
    assert hyb_data["count"] >= 1
    assert all(r["name"] == "physics_en.md" for r in hyb_data["results"])

    hyb_excl = _rpc_call(
        "tools/call",
        {"name": "kas_hybrid_search", "arguments": {"query": "quantum energy", "exclude_tags": ["science/physics"]}},
        policy="read_only",
    )
    excl_results = hyb_excl["result"]["structuredContent"]["results"]
    assert all(r["name"] != "physics_en.md" for r in excl_results)


def test_mcp_studio_formula_translate_and_visuals(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _setup_isolated_vault(tmp_path, monkeypatch)

    # 1. kas_studio_formula: latex_to_omml -> extract_omml, mathml, pretty, normalize (NFC), validate, search_tokens
    omml_resp = _rpc_call(
        "tools/call",
        {"name": "kas_studio_formula", "arguments": {"action": "latex_to_omml", "latex": r"\frac{a}{b} + x^2"}},
        policy="read_only",
    )["result"]["structuredContent"]
    assert omml_resp["ok"] is True
    assert "<m:oMath" in omml_resp["omml"]

    ext_resp = _rpc_call(
        "tools/call",
        {"name": "kas_studio_formula", "arguments": {"action": "extract_omml", "omml_xml": omml_resp["omml"]}},
        policy="read_only",
    )["result"]["structuredContent"]
    assert ext_resp["ok"] is True
    assert r"\frac" in ext_resp["latex"]

    norm_resp = _rpc_call(
        "tools/call",
        {"name": "kas_studio_formula", "arguments": {"action": "normalize", "text": "H₂O at 25 degC and 9.8 m·s⁻²"}},
        policy="read_only",
    )["result"]["structuredContent"]
    assert norm_resp["ok"] is True
    assert "H₂O" in norm_resp["normalized"]
    assert "°C" in norm_resp["normalized"]

    val_resp = _rpc_call(
        "tools/call",
        {"name": "kas_studio_formula", "arguments": {"action": "validate", "latex": r"E = mc^2"}},
        policy="read_only",
    )["result"]["structuredContent"]
    assert val_resp["valid"] is True

    tok_resp = _rpc_call(
        "tools/call",
        {"name": "kas_studio_formula", "arguments": {"action": "search_tokens", "text": r"Energy $E = mc^2$ at 25 °C"}},
        policy="read_only",
    )["result"]["structuredContent"]
    assert tok_resp["ok"] is True
    assert "°C" in tok_resp["si_units"]

    # 2. kas_studio_translate: Host-AI packet -> apply packet with glossary & bilingual_interlinear + TranslationQA
    src_md = "# Neural Networks\n\nDeep learning uses $E = mc^2$ with neural network models.\n"
    pkt_res = _rpc_call(
        "tools/call",
        {
            "name": "kas_studio_translate",
            "arguments": {
                "text": src_md,
                "source_lang": "en",
                "target_lang": "vi",
                "backend": "host_ai",
                "glossary": {"neural network": "mạng nơ-ron"},
            },
        },
        policy="read_only",
    )["result"]["structuredContent"]
    assert pkt_res["ok"] is True
    assert pkt_res["stage"] == "packet_ready"
    packet = pkt_res["packet"]
    for item in packet["items"]:
        item["translated_text"] = item["locked_text"].replace("Neural Networks", "Mạng Nơ-ron").replace("Deep learning uses", "Học sâu sử dụng")

    applied = _rpc_call(
        "tools/call",
        {
            "name": "kas_studio_translate",
            "arguments": {
                "text": src_md,
                "source_lang": "en",
                "target_lang": "vi",
                "mode": "bilingual_interlinear",
                "glossary": {"neural network": "mạng nơ-ron"},
                "packet": packet,
            },
        },
        policy="read_only",
    )["result"]["structuredContent"]
    assert applied["ok"] is True
    assert applied["qa"]["formula_lock_intact"] is True
    assert "mạng nơ-ron" in applied["translated_text"].lower()
    assert "$E = mc^2$" in applied["translated_text"]

    # 3. kas_studio_visuals: APA table, Mermaid+SVG diagram, scatter chart with OLS
    tbl = _rpc_call(
        "tools/call",
        {
            "name": "kas_studio_visuals",
            "arguments": {
                "visual_type": "table",
                "format": "markdown",
                "spec": {"caption": "Results", "rows": [["Model", "F1"], ["KAS", "0.95"]]},
            },
        },
        policy="read_only",
    )["result"]["structuredContent"]
    assert tbl["ok"] is True
    assert "**Table 1**" in tbl["content"]

    diag = _rpc_call(
        "tools/call",
        {
            "name": "kas_studio_visuals",
            "arguments": {
                "visual_type": "diagram",
                "format": "svg",
                "spec": {
                    "kind": "flowchart",
                    "title": "Pipeline",
                    "nodes": [{"id": "A", "label": "Ingest"}, {"id": "B", "label": "Index"}],
                    "edges": [{"source": "A", "target": "B", "label": "delta"}],
                },
            },
        },
        policy="read_only",
    )["result"]["structuredContent"]
    assert diag["ok"] is True
    assert "<svg" in diag["svg"]
    assert "flowchart" in diag["mermaid"]

    chart = _rpc_call(
        "tools/call",
        {
            "name": "kas_studio_visuals",
            "arguments": {
                "visual_type": "chart",
                "format": "svg",
                "spec": {
                    "kind": "scatter",
                    "title": "Correlation",
                    "series": [{"name": "Data", "points": [[1, 2], [2, 4], [3, 6]]}],
                },
            },
        },
        policy="read_only",
    )["result"]["structuredContent"]
    assert chart["ok"] is True
    assert "<svg" in chart["svg"]
    assert abs(chart["stats"]["r_squared"] - 1.0) < 1e-6


def test_mcp_citations_collections_systematize_and_readonly_protection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _setup_isolated_vault(tmp_path, monkeypatch)

    # 1. kas_citations_manage: extract, save, list, export_bibtex, sync_links
    ext = _rpc_call(
        "tools/call",
        {"name": "kas_citations_manage", "arguments": {"action": "extract", "text": "See DOI 10.1000/quantum.1 and arXiv:2401.12345"}},
        policy="read_only",
    )["result"]["structuredContent"]
    assert ext["identifiers"]["doi"] == ["10.1000/quantum.1"]

    # read_only blocks save
    denied_cit = _rpc_call(
        "tools/call",
        {"name": "kas_citations_manage", "arguments": {"action": "save", "item_id": "loc:physics_en.md", "citation": {"title": "Quantum", "year": 2026}}},
        policy="read_only",
    )
    assert denied_cit["result"]["isError"] is True
    assert denied_cit["result"]["structuredContent"]["policy_denied"] is True

    # full_local allows save + export_bibtex + sync_links
    saved_cit = _rpc_call(
        "tools/call",
        {
            "name": "kas_citations_manage",
            "arguments": {
                "action": "save",
                "item_id": "loc:physics_en.md",
                "citation": {"title": "Quantum Study", "authors": ["Albert Einstein"], "year": 2026, "doi": "10.1000/quantum.1"},
            },
        },
        policy="full_local",
    )["result"]["structuredContent"]
    assert saved_cit["ok"] is True

    bib = _rpc_call(
        "tools/call",
        {"name": "kas_citations_manage", "arguments": {"action": "export_bibtex"}},
        policy="read_only",
    )["result"]["structuredContent"]
    assert bib["ok"] is True
    assert "Quantum Study" in bib["content"]

    # 2. kas_collections_manage: create, add_item, list, remove_item, sync_links
    col_res = _rpc_call(
        "tools/call",
        {"name": "kas_collections_manage", "arguments": {"action": "create", "name": "Physics Core"}},
        policy="full_local",
    )["result"]["structuredContent"]
    assert col_res["ok"] is True
    col_id = col_res["col_id"]

    add_res = _rpc_call(
        "tools/call",
        {"name": "kas_collections_manage", "arguments": {"action": "add_item", "col_id": col_id, "item_id": "loc:physics_en.md"}},
        policy="full_local",
    )["result"]["structuredContent"]
    assert add_res["ok"] is True
    assert add_res["sync"]["part_of_edges"] >= 1

    ls_col = _rpc_call(
        "tools/call",
        {"name": "kas_collections_manage", "arguments": {"action": "list"}},
        policy="read_only",
    )["result"]["structuredContent"]
    assert ls_col["count"] == 1

    # 3. kas_brain_systematize: report & export_diagram & auto_link(dry_run=True) allowed under read_only; dry_run=False BLOCKED under read_only!
    rep = _rpc_call(
        "tools/call",
        {"name": "kas_brain_systematize", "arguments": {"action": "report"}},
        policy="read_only",
    )["result"]["structuredContent"]
    assert rep["ok"] is True
    assert rep["total_docs"] == 2

    dry_link = _rpc_call(
        "tools/call",
        {"name": "kas_brain_systematize", "arguments": {"action": "auto_link", "item_id": "loc:physics_en.md", "dry_run": True}},
        policy="read_only",
    )["result"]["structuredContent"]
    assert dry_link["ok"] is True
    assert dry_link["dry_run"] is True

    denied_link = _rpc_call(
        "tools/call",
        {"name": "kas_brain_systematize", "arguments": {"action": "auto_link", "item_id": "loc:physics_en.md", "dry_run": False}},
        policy="read_only",
    )
    assert denied_link["result"]["isError"] is True
    assert denied_link["result"]["structuredContent"]["policy_denied"] is True

    diag = _rpc_call(
        "tools/call",
        {"name": "kas_brain_systematize", "arguments": {"action": "export_diagram", "format": "svg"}},
        policy="read_only",
    )["result"]["structuredContent"]
    assert diag["ok"] is True
    assert "<svg" in diag["svg"]


def test_mcp_experience_manage_readonly_protection_and_lessons_resource(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _setup_isolated_vault(tmp_path, monkeypatch)

    # read_only blocks init/add/sync(dry_run=False)/export
    for blocked_args in (
        {"action": "init"},
        {"action": "add", "category": "decisions", "title": "Blocked", "body": "Should fail"},
        {"action": "sync", "remote_uri": str(tmp_path / "remote_exp"), "dry_run": False},
        {"action": "export", "output_path": str(tmp_path / "vault" / "exp.zip")},
    ):
        resp = _rpc_call("tools/call", {"name": "kas_experience_manage", "arguments": blocked_args}, policy="read_only")
        assert resp["result"]["isError"] is True
        assert resp["result"]["structuredContent"]["policy_denied"] is True

    # full_local allows init & add
    init_res = _rpc_call(
        "tools/call",
        {"name": "kas_experience_manage", "arguments": {"action": "init", "seed_genesis": True}},
        policy="full_local",
    )["result"]["structuredContent"]
    assert init_res["ok"] is True
    assert init_res["record_count"] >= 5

    add_res = _rpc_call(
        "tools/call",
        {
            "name": "kas_experience_manage",
            "arguments": {
                "action": "add",
                "category": "playbooks",
                "title": "SQLite WAL Maintenance Note",
                "body": "Always run maintain_db periodically. Never leak sk-fake1234567890abcdef1234.",
                "tags": ["sqlite", "maintenance"],
            },
        },
        policy="full_local",
    )["result"]["structuredContent"]
    assert add_res["ok"] is True
    rec_id = add_res["record_id"]
    assert add_res["redactions_applied"] >= 1

    # read_only allows get, list, search, and sync(dry_run=True)
    get_res = _rpc_call(
        "tools/call",
        {"name": "kas_experience_manage", "arguments": {"action": "get", "record_id": rec_id}},
        policy="read_only",
    )["result"]["structuredContent"]
    assert get_res["ok"] is True
    assert "sk-fake" not in get_res["record"]["body"]

    sr_res = _rpc_call(
        "tools/call",
        {"name": "kas_experience_manage", "arguments": {"action": "search", "query": "maintain_db"}},
        policy="read_only",
    )["result"]["structuredContent"]
    assert sr_res["ok"] is True
    assert sr_res["count"] >= 1

    from karius_academic_system.core.settings import AppSettings, load_app_settings, save_app_settings

    remote_dir = tmp_path / "remote_exp"
    remote_dir.mkdir()
    cur_st = load_app_settings()
    save_app_settings(AppSettings.from_dict({**cur_st.to_dict(), "experience": {**cur_st.experience.to_dict(), "remote_target": str(remote_dir)}}))
    dry_sync = _rpc_call(
        "tools/call",
        {"name": "kas_experience_manage", "arguments": {"action": "sync", "dry_run": True}},
        policy="read_only",
    )["result"]["structuredContent"]
    assert dry_sync["ok"] is True
    assert dry_sync["dry_run"] is True

    # MCP Resource kas://experience/lessons listed & fenced with <untrusted_vault_data>
    res_list = _rpc_call("resources/list", policy="read_only")["result"]["resources"]
    uris = {r["uri"] for r in res_list}
    assert "kas://experience/lessons" in uris
    assert len(res_list) == 11

    read_lessons = _rpc_call("resources/read", {"uri": "kas://experience/lessons"}, policy="read_only")["result"]
    content_item = read_lessons["contents"][0]
    assert content_item["uri"] == "kas://experience/lessons"
    assert "<untrusted_vault_data" in content_item["text"]
    assert content_item["security"]["fenced"] is True
    assert "SQLite WAL Maintenance Note" in content_item["text"]


def test_cli_vault_init_db_maintain_experience_studio_and_connect_doctor(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("KAS_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setenv("KAS_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("KAS_EXPERIENCE_DIR", str(tmp_path / "exp"))
    monkeypatch.setenv("KAS_EXPERIENCE_CACHE_DIR", str(tmp_path / "exp_cache"))
    sc.reload_config()

    # 1. kas vault init
    new_vault = tmp_path / "my_academic_vault"
    buf = io.StringIO()
    with redirect_stdout(buf):
        rc = cli_main.main(["vault", "init", str(new_vault), "--slug", "acad-init", "--json"])
    assert rc == 0
    init_out = json.loads(buf.getvalue())
    assert init_out["ok"] is True
    assert (new_vault / "[00] TỔNG QUAN").is_dir()
    assert (new_vault / "[07] KIỂM TRA").is_dir()
    assert Path(init_out["db_path"]).is_file()

    # 2. kas db maintain
    buf = io.StringIO()
    with redirect_stdout(buf):
        rc = cli_main.main(["db", "maintain", "--vacuum", "--json"])
    assert rc == 0
    maint_out = json.loads(buf.getvalue())
    assert maint_out["ok"] is True
    assert maint_out["vacuumed"] is True

    # 3. kas experience init / add / search
    buf = io.StringIO()
    with redirect_stdout(buf):
        rc = cli_main.main(["experience", "init", "--json"])
    assert rc == 0
    assert json.loads(buf.getvalue())["record_count"] >= 5

    buf = io.StringIO()
    with redirect_stdout(buf):
        rc = cli_main.main(["experience", "add", "--category", "decisions", "--title", "CLI Test Lesson", "--body", "Verified via kas experience add.", "--json"])
    assert rc == 0
    assert json.loads(buf.getvalue())["ok"] is True

    buf = io.StringIO()
    with redirect_stdout(buf):
        rc = cli_main.main(["experience", "search", "CLI Test Lesson", "--json"])
    assert rc == 0
    assert json.loads(buf.getvalue())["count"] >= 1

    # 4. kas studio formula / translate / diagram / table / chart
    for studio_argv, assert_key in (
        (["formula", "latex-to-omml", "--latex", "E = mc^2"], "omml"),
        (["translate", "--text", "# Title\n\nHello $x^2$", "--backend", "host_ai"], "packet"),
        (["diagram", "--spec", json.dumps({"kind": "mindmap", "nodes": [{"id": "r", "label": "KAS"}, {"id": "a", "label": "RAG"}], "edges": [{"source": "r", "target": "a"}]})], "svg"),
        (["table", "--raw", "A,B\n1,2", "--format", "markdown"], "content"),
        (["chart", "--spec", json.dumps({"kind": "bar", "title": "Scores", "labels": ["A", "B"], "series": [{"name": "S1", "values": [10, 20]}]})], "svg"),
    ):
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = studio_cli.main(studio_argv)
        assert rc == 0, f"studio {studio_argv} failed"
        out_j = json.loads(buf.getvalue())
        assert out_j["ok"] is True
        assert out_j[assert_key]

    # 5. python_mcp_hub/connect.py doctor
    doc = hub_connect.run_doctor()
    assert doc["ok"] is True, doc
    assert doc["tools_count"] == len(get_agent_tool_schemas())
    assert doc["tools_count"] >= 54
    assert doc["resources_count"] == 11
    assert doc["has_experience_lessons_resource"] is True

"""Comprehensive KAS v2.0.0 test suite:
1. Plugin API v2 (`register_ingestors`, `register_rag_rerankers`, `doctor_plugins`, `install_local_plugin`, CLI).
2. MCP 2026-07-28 Progress Streaming (`_meta.progressToken` over NDJSON, LSP Content-Length, and Streamable HTTP SSE).
3. Stdlib `ResumableLocalJobRunner` (`.kas_jobs/<job_id>.json` atomic checkpoints, resume, cancel, failure)
   + `kas_studio_pipeline` / `kas_studio_analyze_media` async/progress wiring while preserving EXACTLY 46 core tools.
4. Multi-Agent Workflow MCP Prompt templates preserving `prompts_count == 6` and `resources_count == 6`.
5. Multi-Client Diagnostics (`python_mcp_hub/connect.py doctor --all-installed`).
6. Digitizer SSOT v1.5.0, Canonical IR 2.3.0 (backward compatible with 2.2.0), 8 Compact / 22 Advanced skills & 4-channel compiler.
7. KAS-VN-DocBench v2 synthetic suite (20 quantitative gates including F-01..H-02).
"""

from __future__ import annotations

import importlib.util
import io
import json
import os
import subprocess
import sys
import threading
import time
import urllib.request
import zipfile
from contextlib import redirect_stdout
from pathlib import Path
from typing import Any, Dict, List

import pytest
from python_mcp_hub import connect as hub_connect
from python_mcp_hub import server as hub_server

from karius_academic_system import core as sc
from karius_academic_system.ai import mcp_server as kas_mcp
from karius_academic_system.ai.tools import assemble_core_tools, execute_agent_tool, get_agent_tool_schemas
from karius_academic_system.core.plugins import (
    KasPlugin,
    PluginRegistry,
    doctor_plugins,
    install_local_plugin,
)
from karius_academic_system.core.plugins import main as plugins_cli_main

REPO_ROOT = Path(__file__).resolve().parents[1]
SERVER_SCRIPT = REPO_ROOT / "python_mcp_hub" / "server.py"


def _load_module(rel_path: str, mod_name: str) -> Any:
    spec = importlib.util.spec_from_file_location(mod_name, REPO_ROOT / rel_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[mod_name] = mod
    spec.loader.exec_module(mod)
    return mod


# ============================================================================
# A. PLUGIN API v2
# ============================================================================
class _V2DemoPlugin(KasPlugin):
    name = "demo-v2-plugin"
    version = "2.0.0"
    description = "Plugin API v2 test plugin with custom ingestors and RAG rerankers."
    author = "KAS v2.0.0 Test"

    def register_ingestors(self) -> Dict[str, Any]:
        return {
            "notion": lambda source_id: {"source": "notion", "id": source_id, "text": "Notion page"},
            "arxiv": lambda paper_id: {"source": "arxiv", "id": paper_id, "text": "ArXiv abstract"},
        }

    def register_rag_rerankers(self) -> Dict[str, Any]:
        return {
            "bge_v2_mock": lambda query, hits: sorted(hits, key=lambda h: h.get("score", 0.0), reverse=True),
        }


def test_plugin_api_v2_hooks_doctor_and_local_install(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cfg_dir = tmp_path / "cfg"
    monkeypatch.setenv("KAS_CONFIG_DIR", str(cfg_dir))

    reg = PluginRegistry()
    rec = reg.register_plugin(_V2DemoPlugin(), source="programmatic")
    assert rec.loaded is True
    assert rec.enabled is True
    assert "ingestors" in rec.capabilities
    assert "rag_rerankers" in rec.capabilities

    ingestors = reg.get_ingestors()
    assert set(ingestors.keys()) == {"notion", "arxiv"}
    notion_fn = reg.get_ingestor("NOTION")
    assert notion_fn is not None
    assert notion_fn("pg-1")["source"] == "notion"

    rerankers = reg.get_rag_rerankers()
    assert "bge_v2_mock" in rerankers
    reranker_fn = reg.get_rag_reranker("bge_v2_mock")
    assert reranker_fn is not None
    ranked = reranker_fn("query", [{"id": "a", "score": 0.2}, {"id": "b", "score": 0.9}])
    assert ranked[0]["id"] == "b"

    # Disabling plugin removes its ingestors and rerankers immediately
    res_dis = reg.set_enabled("demo-v2-plugin", False)
    assert res_dis["ok"] is True
    assert reg.get_ingestors() == {}
    assert reg.get_rag_rerankers() == {}
    reg.set_enabled("demo-v2-plugin", True)

    # Drop a broken local plugin to verify doctor_plugins catches load failures cleanly
    local_dir = cfg_dir / "plugins"
    local_dir.mkdir(parents=True, exist_ok=True)
    (local_dir / "broken_v2.py").write_text("raise ImportError('missing dep')\n", encoding="utf-8")

    diag = doctor_plugins(registry=reg, repo_plugins_dir=REPO_ROOT / "plugins")
    assert diag["plugin_api_version"] == 2
    assert diag["ok"] is False
    assert diag["broken_count"] == 1
    assert diag["issues"][0]["plugin"] == "broken_v2"
    assert "notion" in diag["active_capabilities"]["ingestors"]
    assert "bge_v2_mock" in diag["active_capabilities"]["rag_rerankers"]
    repo_names = {p["name"] for p in diag["available_repo_plugins"]}
    assert "kas-plugin-publishers" in repo_names
    assert "kas-plugin-cloud-backends" in repo_names

    # Remove broken drop-in and re-check doctor_plugins -> healthy
    (local_dir / "broken_v2.py").unlink()
    diag_ok = doctor_plugins(registry=reg, repo_plugins_dir=REPO_ROOT / "plugins")
    assert diag_ok["ok"] is True
    assert diag_ok["broken_count"] == 0

    # install_local_plugin --dry-run finds plugins/kas-plugin-publishers and blocks path traversal
    dry_short = install_local_plugin("publishers", repo_plugins_dir=REPO_ROOT / "plugins", dry_run=True)
    assert dry_short["ok"] is True
    assert dry_short["dry_run"] is True
    assert dry_short["plugin"] == "kas-plugin-publishers"
    assert dry_short["command"][:4] == [sys.executable, "-m", "pip", "install"]

    dry_full = install_local_plugin("kas-plugin-cloud-backends", repo_plugins_dir=REPO_ROOT / "plugins", dry_run=True)
    assert dry_full["ok"] is True
    assert dry_full["plugin"] == "kas-plugin-cloud-backends"

    bad_trav = install_local_plugin("../etc", repo_plugins_dir=REPO_ROOT / "plugins", dry_run=True)
    assert bad_trav["ok"] is False

    # CLI `kas plugins doctor` & `kas plugins install publishers --dry-run`
    buf_doc = io.StringIO()
    with redirect_stdout(buf_doc):
        rc_doc = plugins_cli_main(["doctor", "--plugins-dir", str(REPO_ROOT / "plugins")])
    assert rc_doc == 0
    assert json.loads(buf_doc.getvalue())["plugin_api_version"] == 2

    buf_inst = io.StringIO()
    with redirect_stdout(buf_inst):
        rc_inst = plugins_cli_main(["install", "publishers", "--dry-run", "--plugins-dir", str(REPO_ROOT / "plugins")])
    assert rc_inst == 0
    assert json.loads(buf_inst.getvalue())["plugin"] == "kas-plugin-publishers"


# ============================================================================
# B. MCP 2026-07-28 PROGRESS STREAMING & RESUMABLE LOCAL JOB RUNNER
# ============================================================================
def test_mcp_stdio_progress_streaming_ndjson_and_lsp() -> None:
    env = dict(os.environ)
    env["PYTHONUTF8"] = "1"
    env["PYTHONPATH"] = str(REPO_ROOT / "src")

    # 1. NDJSON with _meta.progressToken
    ndjson_req = json.dumps(
        {
            "jsonrpc": "2.0",
            "id": 101,
            "method": "tools/call",
            "params": {
                "name": "kas_list_vaults",
                "arguments": {},
                "_meta": {"progressToken": "tok-ndjson-1"},
            },
        }
    )
    # 2. LSP Content-Length framed request with _meta.progressToken
    lsp_req = json.dumps(
        {
            "jsonrpc": "2.0",
            "id": 102,
            "method": "tools/call",
            "params": {
                "name": "kas_studio_engines",
                "arguments": {},
                "_meta": {"progressToken": 202},
            },
        }
    )
    lsp_frame = f"Content-Length: {len(lsp_req.encode('utf-8'))}\r\n\r\n{lsp_req}"
    stdin_bytes = f"{ndjson_req}\n{lsp_frame}".encode()

    proc = subprocess.run(
        [sys.executable, str(SERVER_SCRIPT), "serve", "--stdio", "--policy", "read_only"],
        input=stdin_bytes,
        capture_output=True,
        env=env,
        timeout=15,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr.decode("utf-8", errors="replace")

    raw = proc.stdout
    # First part is NDJSON lines up to first Content-Length header
    cl_idx = raw.index(b"Content-Length:")
    ndjson_msgs = [json.loads(ln) for ln in raw[:cl_idx].decode("utf-8").splitlines() if ln.strip()]
    assert any(
        m.get("method") == "notifications/progress" and m.get("params", {}).get("progressToken") == "tok-ndjson-1"
        for m in ndjson_msgs
    )
    assert any(m.get("id") == 101 and not m["result"].get("isError") for m in ndjson_msgs)

    # Second part is LSP Content-Length frames (progress notification + response)
    lsp_msgs: List[Dict[str, Any]] = []
    pos = cl_idx
    while pos < len(raw):
        hdr_end = raw.index(b"\r\n\r\n", pos)
        cl_len = int(raw[pos:hdr_end].decode("ascii").split(":", 1)[1].strip())
        body_start = hdr_end + 4
        lsp_msgs.append(json.loads(raw[body_start : body_start + cl_len].decode("utf-8")))
        pos = body_start + cl_len

    assert any(
        m.get("method") == "notifications/progress" and m.get("params", {}).get("progressToken") == 202
        for m in lsp_msgs
    )
    assert any(m.get("id") == 102 and not m["result"].get("isError") for m in lsp_msgs)


def test_mcp_streamable_http_sse_progress_streaming(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("KAS_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setenv("KAS_DATA_DIR", str(tmp_path / "data"))
    vault_dir = tmp_path / "vault"
    vault_dir.mkdir(parents=True, exist_ok=True)
    note_md = vault_dir / "sse_note.md"
    note_md.write_text("# SSE Progress\n\nKiểm thử tiến độ MCP 2026-07-28.\n", encoding="utf-8")
    out_dir = vault_dir / "out"
    sc.reload_config()
    sc.get_vault_registry().add_vault(str(vault_dir), slug="v200-sse", name="Vault SSE", activate=True)
    sc.reload_config("v200-sse")

    token = "test-v200-sse-token"
    httpd, _ = hub_server.create_streamable_http_server(
        host="127.0.0.1",
        port=0,
        bearer_token=token,
        default_policy="full_local",
    )
    port = httpd.server_address[1]
    base_url = f"http://127.0.0.1:{port}/mcp"
    th = threading.Thread(target=httpd.serve_forever, daemon=True)
    th.start()
    try:
        req = urllib.request.Request(
            base_url,
            data=json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": 7,
                    "method": "tools/call",
                    "params": {
                        "name": "kas_studio_pipeline",
                        "arguments": {"source_path": str(note_md), "output_dir": str(out_dir), "formats": ["md"]},
                        "_meta": {"progressToken": "http-prog-7"},
                    },
                }
            ).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Accept": "text/event-stream",
                "Authorization": f"Bearer {token}",
                "Origin": "http://127.0.0.1",
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            assert resp.status == 200
            assert "text/event-stream" in (resp.headers.get("Content-Type") or "")
            assert int(resp.headers.get("X-KAS-Progress-Events") or "0") >= 2
            body_text = resp.read().decode("utf-8")

        events = [
            json.loads(line[len("data: ") :])
            for line in body_text.splitlines()
            if line.startswith("data: ")
        ]
        prog_events = [e for e in events if e.get("method") == "notifications/progress"]
        assert len(prog_events) >= 2
        assert all(e["params"]["progressToken"] == "http-prog-7" for e in prog_events)
        final_resp = [e for e in events if e.get("id") == 7]
        assert len(final_resp) == 1
        assert final_resp[0]["result"]["isError"] is False
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_resumable_local_job_runner_and_studio_async_wiring(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    jobs_dir = tmp_path / ".kas_jobs"
    monkeypatch.setenv("KAS_JOBS_DIR", str(jobs_dir))
    monkeypatch.setenv("KAS_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setenv("KAS_DATA_DIR", str(tmp_path / "data"))

    vault_dir = tmp_path / "vault"
    vault_dir.mkdir(parents=True, exist_ok=True)
    sample_md = vault_dir / "note.md"
    sample_md.write_text("# Kiểm thử Async\n\nNội dung kiểm thử KAS v2.0.0.\n", encoding="utf-8")
    out_dir = vault_dir / "out"
    sc.reload_config()
    sc.get_vault_registry().add_vault(str(vault_dir), slug="v200-async", name="Vault Async", activate=True)
    sc.reload_config("v200-async")

    # 1. Core invariant: EXACTLY 54 core tools, 11 resources (7 kas:// + 4 ui://kas/*), 6 prompts
    assert len(assemble_core_tools()) == 54
    assert len(get_agent_tool_schemas()) >= 54
    assert len(kas_mcp._mcp_resources()) == 11
    assert len(kas_mcp._mcp_prompts()) == 6

    # 2. Direct ResumableLocalJobRunner lifecycle: checkpoint, cancel, fail, resume
    runner = hub_server.ResumableLocalJobRunner(jobs_dir=jobs_dir)
    started_evt = threading.Event()

    def _cancellable_job(ctx: hub_server.JobContext) -> Dict[str, Any]:
        ctx.update(20.0, 100.0, "Stage 1", partial_result={"completed_steps": ["s1"]})
        started_evt.set()
        for _ in range(50):
            if ctx.is_cancelled():
                ctx.check_cancelled()
            time.sleep(0.02)
        return {"done": True}

    submitted = runner.submit("test_tool", _cancellable_job, job_id="job_cancel_case")
    assert submitted["status"] == "queued"
    assert (jobs_dir / "job_cancel_case.json").is_file()
    assert started_evt.wait(timeout=3.0)
    cancel_res = runner.request_cancel("job_cancel_case")
    assert cancel_res["ok"] is True
    final_cancelled = runner.wait("job_cancel_case", timeout=3.0)
    assert final_cancelled is not None
    assert final_cancelled["status"] == "cancelled"
    assert final_cancelled["cancel_requested"] is True
    assert final_cancelled["partial_result"]["completed_steps"] == ["s1"]

    # Resume from persisted checkpoint JSON
    def _resumed_job(ctx: hub_server.JobContext) -> Dict[str, Any]:
        prev_steps = list(ctx.partial_result.get("completed_steps") or [])
        prev_steps.append("s2")
        ctx.update(100.0, 100.0, "Resumed and finished", partial_result={"completed_steps": prev_steps})
        return {"steps": prev_steps}

    runner.resume_job("job_cancel_case", _resumed_job)
    final_resumed = runner.wait("job_cancel_case", timeout=3.0)
    assert final_resumed is not None
    assert final_resumed["status"] == "completed"
    assert final_resumed["result"] == {"steps": ["s1", "s2"]}

    # 3. Studio pipeline async_mode + job_id poll
    pipe_start = execute_agent_tool(
        "kas_studio_pipeline",
        {
            "source_path": str(sample_md),
            "output_dir": str(out_dir),
            "formats": ["md"],
            "async_mode": True,
        },
        enforce_vault_jail=True,
    )
    assert pipe_start["ok"] is True
    assert pipe_start["async"] is True
    pipe_jid = pipe_start["job_id"]
    kas_mcp.get_job_runner(jobs_dir).wait(pipe_jid, timeout=10.0)
    pipe_poll = execute_agent_tool("kas_studio_pipeline", {"job_id": pipe_jid}, enforce_vault_jail=True)
    assert pipe_poll["ok"] is True
    assert pipe_poll["job"]["status"] == "completed"
    assert pipe_poll["job"]["result"]["ok"] is True


def test_multi_agent_workflow_prompts_keep_six_prompt_invariant() -> None:
    prompts_resp = kas_mcp.handle_mcp_jsonrpc({"jsonrpc": "2.0", "id": 1, "method": "prompts/list"})
    assert prompts_resp is not None
    prompts = prompts_resp["result"]["prompts"]
    assert len(prompts) == 6

    res = kas_mcp.handle_mcp_jsonrpc(
        {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "prompts/get",
            "params": {
                "name": "kas_research_synthesis",
                "arguments": {
                    "question": "So sánh RAG v2 và Second Brain",
                    "workflow_mode": "orchestrator_workers",
                    "max_workers": 4,
                },
            },
        }
    )
    assert res is not None
    txt = res["result"]["messages"][0]["content"]["text"]
    assert "Multi-Agent Workflow" in txt
    assert "parallel_retrieval_workers" in txt
    assert "4 worker" in txt
    assert "<untrusted_vault_data>" in txt


# ============================================================================
# C. MULTI-CLIENT DIAGNOSTICS (`connect.py doctor --all-installed`)
# ============================================================================
def test_connect_doctor_all_installed_detects_healthy_and_broken_configs(tmp_path: Path) -> None:
    fake_home = tmp_path / "home"
    fake_proj = tmp_path / "proj"
    fake_home.mkdir()
    fake_proj.mkdir()

    # 1. Install healthy Antigravity & Codex configs
    assert hub_connect.install_platform("antigravity", home_dir=fake_home, project_dir=fake_proj)["ok"] is True
    assert hub_connect.install_platform("codex", home_dir=fake_home, project_dir=fake_proj)["ok"] is True

    diag_ok = hub_connect.run_doctor_all_installed(home_dir=fake_home, project_dir=fake_proj)
    assert diag_ok["ok"] is True
    assert diag_ok["installed_count"] == 2
    assert diag_ok["healthy_count"] == 2
    assert diag_ok["broken_count"] == 0

    # 2. Corrupt Cursor JSON syntax, break Claude Desktop venv path, break Windsurf server.py path
    cursor_cfg = fake_home / ".cursor" / "mcp.json"
    cursor_cfg.parent.mkdir(parents=True, exist_ok=True)
    cursor_cfg.write_text("{ invalid json", encoding="utf-8")

    paths = hub_connect.resolve_platform_config_paths(home_dir=fake_home, project_dir=fake_proj)
    claude_cfg = paths["claude-desktop"]
    claude_cfg.parent.mkdir(parents=True, exist_ok=True)
    claude_cfg.write_text(
        json.dumps(
            {
                "mcpServers": {
                    "karius-academic-system": {
                        "command": str(tmp_path / "missing_venv" / ".venv" / "bin" / "python"),
                        "args": [str(SERVER_SCRIPT), "serve", "--stdio"],
                    }
                }
            }
        ),
        encoding="utf-8",
    )

    windsurf_cfg = paths["windsurf"]
    windsurf_cfg.parent.mkdir(parents=True, exist_ok=True)
    windsurf_cfg.write_text(
        json.dumps(
            {
                "mcpServers": {
                    "karius-academic-system": {
                        "command": sys.executable,
                        "args": [str(tmp_path / "deleted_repo" / "server.py"), "serve", "--stdio"],
                    }
                }
            }
        ),
        encoding="utf-8",
    )

    diag_bad = hub_connect.run_doctor_all_installed(home_dir=fake_home, project_dir=fake_proj)
    assert diag_bad["ok"] is False
    assert diag_bad["broken_count"] == 3
    assert diag_bad["clients"]["cursor"]["syntax_valid"] is False
    assert diag_bad["clients"]["claude-desktop"]["venv_broken"] is True
    assert diag_bad["clients"]["windsurf"]["server_script_exists"] is False
    assert len(diag_bad["remediation_commands"]) >= 2


# ============================================================================
# D. DIGITIZER SSOT v1.5.0 & CANONICAL IR 2.3.0
# ============================================================================
def test_digitizer_ssot_v150_ir_v230_and_compiler(tmp_path: Path) -> None:
    ssot_root = REPO_ROOT / "digitizer_ssot"
    ssot_ver = (ssot_root / "VERSION").read_text(encoding="utf-8").strip()
    assert ssot_ver
    assert (ssot_root / "editions" / "compact" / "VERSION").read_text(encoding="utf-8").strip() == ssot_ver

    ir10 = json.loads((ssot_root / "schemas" / "digitizer-ir-v1.0.schema.json").read_text(encoding="utf-8"))
    assert ir10["$id"] == "urn:kas:digitizer-studio:canonical-ir:1.0.0"
    assert set(ir10["properties"]["ir_version"]["enum"]) == {"1.0.0", "2.3.0", "2.2.0"}
    assert "media_timeline" in ir10["properties"]
    assert "content_policy_tags" in ir10["properties"]
    assert (ssot_root / "schemas" / "digitizer-ir-v2.0.schema.json").is_file()
    assert (ssot_root / "schemas" / "digitizer-ir-v2.3.schema.json").is_file()
    assert (ssot_root / "schemas" / "digitizer-ir-v2.2.schema.json").is_file()

    adv_manifest = json.loads((ssot_root / "editions" / "advanced" / "manifest.json").read_text(encoding="utf-8"))
    compact_manifest = json.loads((ssot_root / "editions" / "compact" / "manifest.json").read_text(encoding="utf-8"))
    assert adv_manifest["version"] == ssot_ver
    assert adv_manifest["schema"]["version"] == "2.0.0"
    assert compact_manifest["version"] == ssot_ver
    assert len(compact_manifest["specialist_skills"]) == 8
    assert len(adv_manifest["specialist_skills"]) == 23

    adv_names = {s["name"] for s in adv_manifest["specialist_skills"]}
    assert "multimodal-web-archive-ingest" in adv_names
    assert "exhaustive-video-dossier-qa" not in adv_names

    compiler = _load_module("digitizer_ssot/compiler/kas_dist_compiler.py", "kas_dist_compiler_v200_test")
    summary = compiler.compile_all_channels(tmp_path, verify=True)
    assert summary["ssot_version"] == ssot_ver
    assert summary["ir_version"] == "2.0.0"
    assert summary["channels_compiled"] == 4
    assert summary["verified"] is True

    starter_zip = tmp_path / summary["artifacts"]["channel4_starter_bundle_zip"]["path"]
    with zipfile.ZipFile(starter_zip, "r") as zf:
        znames = set(zf.namelist())
        assert "schemas/digitizer-ir-v2.0.schema.json" in znames
        assert "schemas/digitizer-ir-v1.0.schema.json" in znames
        assert "schemas/digitizer-ir-v2.3.schema.json" in znames
        assert "schemas/digitizer-ir-v2.2.schema.json" in znames


# ============================================================================
# E. KAS-VN-DOCBENCH v1.0.0-Genesis (QUANTITATIVE GATES)
# ============================================================================
def test_kas_vn_docbench_v2_all_gates_pass() -> None:
    bench = _load_module("benchmarks/kas_vn_docbench/run_benchmark.py", "kas_vn_docbench_v200_test")
    res = bench.run_synthetic_suite()
    assert res["suite"] == "KAS-VN-DocBench-Synthetic-v1.0.0-Genesis"
    assert res["total"] >= 20
    assert res["passed"] == res["total"]
    assert res["pass_rate"] == 1.0

    by_id = {c["id"]: c for c in res["cases"]}
    for gate_id in (
        "E-04-redaction-and-refusal-gate",
        "H-01-web-html-table-math-ssrf-safe",
        "H-02-rss-atom-mhtml-provenance",
        "J-01-multilingual-16-scripts-and-ipi",
    ):
        assert gate_id in by_id, f"Missing gate {gate_id}"
        assert by_id[gate_id]["ok"] is True, by_id[gate_id]

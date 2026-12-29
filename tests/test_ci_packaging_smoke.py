"""Smoke tests for Phase 3 (v1.2.0): NumPy RAG fast-path, scale benchmark, Ollama doctor & CLI packaging."""

from __future__ import annotations

import importlib
import io
import json
import math
import subprocess
import sys
import tomllib
import urllib.error
from pathlib import Path
from typing import Any, Dict, List
from unittest import mock

import pytest

from karius_academic_system import __version__
from karius_academic_system.ai import rag
from karius_academic_system.ops import doctor

REPO_ROOT = Path(__file__).resolve().parents[1]


class _FakeHTTPResponse:
    def __init__(self, payload: Dict[str, Any]) -> None:
        self._buf = io.BytesIO(json.dumps(payload).encode("utf-8"))

    def read(self) -> bytes:
        return self._buf.read()

    def __enter__(self) -> "_FakeHTTPResponse":
        return self

    def __exit__(self, *args: object) -> None:
        return None


def test_numpy_batch_cosine_parity_and_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    """NumPy vectorized batch cosine matches pure-Python cosine_similarity within 1e-5 and falls back cleanly."""
    dim = 64
    query = [math.sin(i * 0.37) for i in range(dim)]
    candidates_raw: List[List[float]] = [
        [math.sin(i * 0.37 + k * 0.25) * (1.0 + k * 0.3) for i in range(dim)]
        for k in range(1, 25)
    ]
    # Add an edge-case zero vector and a mismatched-dimension blob
    candidates_raw.append([0.0] * dim)
    blobs: List[bytes] = [rag.pack_vector(v) for v in candidates_raw]
    blobs.append(rag.pack_vector([1.0, 2.0, 3.0]))  # wrong dim -> must score 0.0

    expected = [rag.cosine_similarity(query, rag.unpack_vector(b)) for b in blobs]

    # 1. Active path (NumPy when installed, or pure-Python otherwise)
    fast_scores = rag._numpy_batch_cosine(query, blobs)
    assert len(fast_scores) == len(expected)
    for got, exp in zip(fast_scores, expected, strict=False):
        assert abs(got - exp) < 1e-5, f"mismatch: {got} vs {exp}"

    # 2. Pure-Python fallback when _HAS_NUMPY is forced False
    monkeypatch.setattr(rag, "_HAS_NUMPY", False)
    fallback_scores = rag._numpy_batch_cosine(query, blobs)
    assert len(fallback_scores) == len(expected)
    for got, exp in zip(fallback_scores, expected, strict=False):
        assert abs(got - exp) < 1e-5, f"fallback mismatch: {got} vs {exp}"

    # 3. Empty inputs handled safely
    assert rag._numpy_batch_cosine(query, []) == []
    assert rag._numpy_batch_cosine([], blobs) == [0.0] * len(blobs)
    assert rag._numpy_batch_cosine([0.0] * dim, blobs) == [0.0] * len(blobs)


def test_rag_scale_bench_cli_quick_run() -> None:
    """benchmarks/rag_scale_bench.py runs cleanly with --scales 200 and emits valid JSON metrics."""
    bench_script = REPO_ROOT / "benchmarks" / "rag_scale_bench.py"
    assert bench_script.is_file()

    proc = subprocess.run(
        [sys.executable, str(bench_script), "--scales", "200", "--queries", "4", "--dim", "64"],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert proc.returncode == 0, f"stderr: {proc.stderr}"
    data = json.loads(proc.stdout)
    assert data["ok"] is True
    assert data["scales"] == [200]
    assert len(data["results"]) == 1

    entry = data["results"][0]
    assert entry["chunks"] == 200
    assert entry["pure_python_sumprod"]["status"] == "ok"
    assert entry["pure_python_sumprod"]["p50_ms"] >= 0.0
    assert entry["pure_python_sumprod"]["p95_ms"] >= 0.0

    np_res = entry["numpy_batch_cosine"]
    if data["has_numpy"]:
        assert np_res["status"] == "ok"
        assert np_res["recall_at_k"] >= 0.99
        assert np_res["max_score_diff"] < 1e-4
    else:
        assert np_res["status"] == "unavailable"

    assert entry["sqlite_vec"]["status"] in {"ok", "unavailable"}


def test_doctor_ollama_embeddings_diagnostics(monkeypatch: pytest.MonkeyPatch) -> None:
    """check_ollama_embeddings handles reachable (bge-m3 present/missing) and offline states gracefully."""
    # Case 1: Ollama reachable with bge-m3:latest pulled
    with mock.patch(
        "urllib.request.urlopen",
        return_value=_FakeHTTPResponse({"models": [{"name": "bge-m3:latest"}, {"name": "llama3.2:3b"}]}),
    ):
        res_ready = doctor.check_ollama_embeddings("http://127.0.0.1:11434")
    assert res_ready["reachable"] is True
    assert res_ready["has_bge_m3"] is True
    assert res_ready["recommended_ready"] is True
    assert res_ready["status"] == "ready"
    assert res_ready["hint"] == ""

    # Case 2: Ollama reachable with nomic-embed-text pulled
    with mock.patch(
        "urllib.request.urlopen",
        return_value=_FakeHTTPResponse({"models": [{"name": "nomic-embed-text:latest"}]}),
    ):
        res_nomic = doctor.check_ollama_embeddings("http://127.0.0.1:11434")
    assert res_nomic["reachable"] is True
    assert res_nomic["has_nomic_embed_text"] is True
    assert res_nomic["recommended_ready"] is True
    assert res_nomic["status"] == "ready"

    # Case 3: Ollama reachable but dense embedding model missing
    with mock.patch(
        "urllib.request.urlopen",
        return_value=_FakeHTTPResponse({"models": [{"name": "qwen2.5:7b"}]}),
    ):
        res_missing = doctor.check_ollama_embeddings("http://127.0.0.1:11434")
    assert res_missing["reachable"] is True
    assert res_missing["has_bge_m3"] is False
    assert res_missing["has_nomic_embed_text"] is False
    assert res_missing["recommended_ready"] is False
    assert res_missing["status"] == "missing_model"
    assert res_missing["hint"] == "ollama pull bge-m3"

    # Case 4: Ollama offline / unreachable (never raises)
    with mock.patch("urllib.request.urlopen", side_effect=urllib.error.URLError("Connection refused")):
        res_offline = doctor.check_ollama_embeddings("http://127.0.0.1:11434")
    assert res_offline["reachable"] is False
    assert res_offline["recommended_ready"] is False
    assert res_offline["status"] == "offline"
    assert res_offline["hint"] == "ollama pull bge-m3"

    # Verify report rendering includes concise 1-command hint when offline/missing
    sample_report = {
        "version": __version__,
        "python": "3.12.0",
        "platform": "test",
        "data_dir": "/tmp/kas",
        "overall_ok": True,
        "vaults": {"total_vaults": 0, "active": None},
        "drive": {"selected": "local", "preference": "auto", "api": {"libs_installed": False, "authenticated": False}},
        "github": {"available": False, "cli_authenticated": False, "path": ""},
        "ocr": {"lang": "", "vietnamese_ready": False, "vie_traineddata_downloaded": False},
        "fonts": {"ok": True},
        "ollama_embeddings": res_offline,
        "storage_db": {"db_exists": False, "json_exists": False},
        "python_packages": [],
        "cli_tools": [],
        "setup_plan": {"needs_setup": False},
    }
    rendered = doctor.format_doctor_report(sample_report)
    assert "ollama pull bge-m3" in rendered
    assert "local_vi_nfc:256" in rendered


def test_core_cli_entrypoints_and_version_sync() -> None:
    """All 5 CLI entrypoints declared in pyproject.toml import cleanly without optional extras."""
    pyproject = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert pyproject["project"]["version"] == __version__

    scripts: Dict[str, str] = pyproject["project"]["scripts"]
    expected_scripts = {"kas", "kas-mcp", "kas-connect", "kas-studio", "kas-digitizer"}
    assert expected_scripts.issubset(set(scripts.keys()))

    for name in sorted(expected_scripts):
        target = scripts[name]
        mod_path, attr_name = target.split(":", 1)
        mod = importlib.import_module(mod_path)
        fn = getattr(mod, attr_name, None)
        assert callable(fn), f"CLI entrypoint {name} ({target}) is not callable"

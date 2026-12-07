#!/usr/bin/env python3
"""Out-of-process Python Compatibility Worker for KAS NEXT Digitizer (ADR-013 Pha 1).

Protocol: NDJSON JSON-RPC 2.0 over stdin/stdout (`PROTOCOL_VERSION = 1`).
Never writes diagnostic logs to stdout (stderr only). Runs completely isolated from
Flutter UI and NEVER opens a write connection to the Drift SQLite database.
"""

from __future__ import annotations

import importlib.util
import json
import pathlib
import platform
import sys
from typing import Any, Dict

PROTOCOL_VERSION = 1


def _has_legacy_studio() -> bool:
    try:
        return importlib.util.find_spec("karius_academic_system.studio") is not None
    except ModuleNotFoundError:
        return False


def _handle_ping() -> Dict[str, Any]:
    return {
        "protocol_version": PROTOCOL_VERSION,
        "worker_name": "kas_digitizer_python_compat_worker",
        "python_version": platform.python_version(),
        "supported_pipelines": ["ocr", "htr", "asr", "vad"],
        "legacy_studio_available": _has_legacy_studio(),
    }


def _handle_run_job(params: Dict[str, Any]) -> Dict[str, Any]:
    raw_path = str(params.get("source_path") or "").strip()
    pipeline = str(params.get("pipeline") or "ocr").strip().lower()
    language = str(params.get("language") or "vi").strip()
    if not raw_path:
        raise ValueError("source_path is required")
    src = pathlib.Path(raw_path)
    if not src.exists():
        raise FileNotFoundError(f"source file not found: {raw_path}")

    blocks = []
    if src.suffix.lower() in {".txt", ".md"}:
        text = src.read_text(encoding="utf-8", errors="replace").strip()
        blocks.append({"index": 1, "kind": "paragraph", "text": text, "confidence": 1.0})
    else:
        blocks.append(
            {
                "index": 1,
                "kind": "paragraph",
                "text": f"[Digitizer compat stub] Queued {src.name} for {pipeline.upper()} ({language}).",
                "confidence": 0.95,
            }
        )

    return {
        "schema_version": "2.0",
        "source_path": str(src),
        "pipeline": pipeline,
        "language": language,
        "engine": "kas_digitizer_python_compat_worker",
        "blocks": blocks,
        "metadata": {"size_bytes": src.stat().st_size, "legacy_studio": _has_legacy_studio()},
    }


def main() -> int:
    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        req_id: Any = None
        try:
            req = json.loads(line)
            req_id = req.get("id")
            method = str(req.get("method") or "")
            params = req.get("params") or {}
            if method == "worker.ping":
                result = _handle_ping()
            elif method == "digitizer.run_job":
                result = _handle_run_job(params)
            elif method == "worker.shutdown":
                resp = {"jsonrpc": "2.0", "id": req_id, "result": {"ok": True}}
                sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
                sys.stdout.flush()
                return 0
            else:
                raise KeyError(f"Unknown RPC method: {method}")
            resp = {"jsonrpc": "2.0", "id": req_id, "result": result}
        except Exception as exc:
            resp = {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32000, "message": str(exc)},
            }
        sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
        sys.stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

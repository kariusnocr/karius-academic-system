#!/usr/bin/env python3
"""Out-of-process Python Compatibility Worker v2 for KAS Digitizer (ADR-013 + ADR-016).

Protocol: NDJSON JSON-RPC 2.0 over stdin/stdout (`PROTOCOL_VERSION = 2`).
Guarantees:
- Never writes diagnostic logs to stdout (stderr only).
- Enforces VaultRootJail when `vault_root` is supplied (blocks path traversal outside vault).
- Enforces Zero-Silent-Egress by default (`allow_cloud_egress = False`).
- Emits streaming `digitizer.progress` JSON-RPC notifications during execution.
- Accepts both Canonical IR `"2.0.0"` and `"2.2.0"` while keeping v2.0 `blocks` backward compatibility.
- Optionally creates an IPLCP v1.0 project archive (`04_source_code_snapshot/` + `05_evolution_packet/`).
"""

from __future__ import annotations

import json
import pathlib
import platform
import shutil
import subprocess
import sys
import uuid
from typing import Any, Callable, Dict, Optional

_SCRIPTS_DIR = pathlib.Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from _digitizer_worker_helpers import (  # noqa: E402
    CANONICAL_IR_VERSION,
    PROTOCOL_VERSION,
    REPO_ROOT,
    SUPPORTED_IR_VERSIONS,
    _build_ir_v22_from_blocks,
    _detect_engines_summary,
    _emit_json,
    _emit_progress,
    _enforce_vault_root_jail,
    _extract_docx_blocks,
    _extract_pdf_tier0_poppler,
    _has_legacy_studio,
    _ingest_with_real_pipeline,
    _ir_v22_to_legacy_blocks,
    _load_bootstrap,
    _normalize_ir_version,
    _sha256_file,
    _utc_now_iso,
)


def _handle_ping(_params: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    engines = _detect_engines_summary()
    return {
        "protocol_version": PROTOCOL_VERSION,
        "supported_protocol_versions": [1, 2],
        "canonical_ir_version": CANONICAL_IR_VERSION,
        "supported_ir_versions": list(SUPPORTED_IR_VERSIONS),
        "worker_name": "kas_digitizer_python_compat_worker",
        "python_version": platform.python_version(),
        "supported_pipelines": ["ocr", "htr", "asr", "vad", "multimodal"],
        "legacy_studio_available": _has_legacy_studio(),
        "egress_default": "offline",
        "engines_summary": engines.get("recommended") or engines.get("cli") or {},
    }


def _persist_project_snapshot(
    proj_dir: pathlib.Path,
    *,
    job_id: str,
    src_stem: str,
    delivery_channel: str,
    ir_doc: Dict[str, Any],
    legacy_blocks: list[Dict[str, Any]],
    r2_summary: Dict[str, Any],
) -> Optional[Dict[str, Any]]:
    boot = _load_bootstrap()
    if boot is None:
        return None
    boot.init_project_archive(
        proj_dir,
        project_id=job_id,
        project_name=src_stem,
        delivery_channel=delivery_channel,
        edition="normal",
    )
    unit_path = proj_dir / "01_units" / "unit_01.ir.json"
    unit_path.write_text(json.dumps(ir_doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    snapshot_manifest: Dict[str, Any] = boot.create_source_code_snapshot(
        proj_dir,
        project_id=job_id,
        project_name=src_stem,
        delivery_channel=delivery_channel,
        edition="normal",
        host_platform=platform.system().lower(),
    )
    total_raw = int(r2_summary.get("total_raw_chars") or sum(len(str(b.get("text") or "")) for b in legacy_blocks))
    total_norm = int(r2_summary.get("total_normalized_chars") or total_raw)
    fpr_val = float(r2_summary.get("char_preservation_ratio", 1.0))
    boot.emit_evolution_packet(
        proj_dir,
        project_id=job_id,
        delivery_channel=delivery_channel,
        unit_count=len(ir_doc.get("content") or []),
        source_chars=total_raw,
        output_chars=total_norm,
        fpr=fpr_val,
    )
    return snapshot_manifest


def _handle_run_job(params: Dict[str, Any]) -> Dict[str, Any]:
    job_id = str(params.get("job_id") or f"job-{uuid.uuid4().hex[:10]}")
    vault_root = params.get("vault_root")
    src = _enforce_vault_root_jail(str(params.get("source_path") or ""), vault_root, label="source_path")
    if not src.exists():
        raise FileNotFoundError(f"source file not found: {src.name}")

    pipeline = str(params.get("pipeline") or "ocr").strip().lower()
    language = str(params.get("language") or "vi").strip()
    ir_version = _normalize_ir_version(params.get("ir_version"))
    allow_cloud_egress = bool(params.get("allow_cloud_egress", False))
    project_dir_raw = str(params.get("project_dir") or "").strip()
    delivery_channel = str(params.get("delivery_channel") or "kas_app").strip()

    _emit_progress(job_id, "start", 10, f"Validated source asset ({src.name}); cloud_egress={allow_cloud_egress}")
    ir_v22, legacy_blocks, engine_name, warnings = _ingest_with_real_pipeline(
        src,
        pipeline=pipeline,
        language=language,
        allow_cloud_egress=allow_cloud_egress,
        job_id=job_id,
        ir_version=ir_version,
    )

    r2_summary: Dict[str, Any] = {}
    if _has_legacy_studio():
        _emit_progress(job_id, "clean_r2", 70, "Running R2 Dual-Track Faithful Cleaner & Omission Guard")
        from karius_academic_system.studio.core.faithful_cleaner import (
            AdaptiveDomainLexicon,
            clean_ir_v22_dual_track,
        )

        raw_domains = params.get("lexicon_domains") or ["general_academic_vi"]
        lex = AdaptiveDomainLexicon(domains=tuple(str(d) for d in raw_domains))
        ir_v22, r2_summary = clean_ir_v22_dual_track(ir_v22, lexicon=lex)
        ir_v22["ir_version"] = ir_version
        legacy_blocks = _ir_v22_to_legacy_blocks(ir_v22)

    snapshot_manifest: Optional[Dict[str, Any]] = None
    if project_dir_raw:
        proj_dir = _enforce_vault_root_jail(project_dir_raw, vault_root, label="project_dir")
        _emit_progress(job_id, "snapshot", 85, f"Persisting unit IR {ir_version} & IPLCP source code snapshot")
        snapshot_manifest = _persist_project_snapshot(
            proj_dir,
            job_id=job_id,
            src_stem=src.stem,
            delivery_channel=delivery_channel,
            ir_doc=ir_v22,
            legacy_blocks=legacy_blocks,
            r2_summary=r2_summary,
        )

    _emit_progress(job_id, "complete", 100, f"Completed with engine={engine_name}")
    return {
        "job_id": job_id,
        "schema_version": "2.0",
        "source_path": str(src),
        "pipeline": pipeline,
        "language": language,
        "engine": engine_name,
        "blocks": legacy_blocks,
        "ir_v22": ir_v22,
        "warnings": warnings,
        "snapshot_manifest": snapshot_manifest,
        "r2_cleaning_summary": r2_summary,
        "metadata": {
            "size_bytes": src.stat().st_size,
            "legacy_studio": _has_legacy_studio(),
            "allow_cloud_egress": allow_cloud_egress,
            "canonical_ir_version": ir_version,
        },
    }


def _handle_estimate_budget(params: Dict[str, Any]) -> Dict[str, Any]:
    boot = _load_bootstrap()
    if boot is None:
        raise RuntimeError("kas_project_bootstrap.py unavailable")
    return boot.estimate_token_budget(
        estimated_chars=int(params.get("estimated_chars", 0)),
        page_count=int(params.get("page_count", 1)),
        media_asset_count=int(params.get("media_asset_count", 0)),
        edition=str(params.get("edition", "normal")),
        source_kind=str(params.get("source_kind", "pdf_text")),
    )


def _handle_run_chunked_project(params: Dict[str, Any]) -> Dict[str, Any]:
    from karius_academic_system.studio.core.unit_orchestrator import (
        ResumableUnitOrchestrator,
        plan_toc_units,
    )

    vault_root = params.get("vault_root")
    proj_dir = _enforce_vault_root_jail(str(params.get("project_dir") or ""), vault_root, label="project_dir")
    pages = [str(p) for p in (params.get("pages_text") or [])]
    if not pages:
        src_raw = str(params.get("source_path") or "").strip()
        if src_raw:
            src = _enforce_vault_root_jail(src_raw, vault_root, label="source_path")
            if not src.is_file():
                raise FileNotFoundError(f"source file not found: {src.name}")
            if src.suffix.lower() == ".pdf" and shutil.which("pdftotext"):
                proc = subprocess.run(["pdftotext", str(src), "-"], capture_output=True, text=True, timeout=90, check=False)
                pages = [p for p in proc.stdout.split("\f") if p.strip()]
            else:
                pages = [src.read_text(encoding="utf-8", errors="replace")]
    if not pages:
        raise ValueError("pages_text or readable source_path is required")

    project_id = str(params.get("project_id") or f"proj-{uuid.uuid4().hex[:8]}")
    plan = plan_toc_units(
        pages,
        project_id=project_id,
        max_pages_per_unit=int(params.get("max_pages_per_unit", 10)),
        max_chars_per_unit=int(params.get("max_chars_per_unit", 28000)),
        glossary_snapshot=dict(params.get("glossary_snapshot") or {}),
    )
    hard_cap_raw = params.get("hard_token_cap")
    hard_cap = int(hard_cap_raw) if hard_cap_raw is not None else None
    res = ResumableUnitOrchestrator(proj_dir).run(
        pages,
        plan,
        source_name=str(params.get("source_name") or "document.pdf"),
        language=str(params.get("language") or "vi"),
        hard_token_cap=hard_cap,
    )
    return {"plan": plan.to_dict(), "result": res.to_dict()}


def _handle_build_outputs(params: Dict[str, Any]) -> Dict[str, Any]:
    from karius_academic_system.studio.builders.academic_3a_exporter import export_academic_3a_bundle

    vault_root = params.get("vault_root")
    out_dir = _enforce_vault_root_jail(str(params.get("output_dir") or ""), vault_root, label="output_dir")
    ir_payload = params.get("ir_v22") or params.get("ir_v20") or params.get("ir_payload")
    if not isinstance(ir_payload, dict):
        ir_path = _enforce_vault_root_jail(str(params.get("ir_path") or ""), vault_root, label="ir_path")
        if not ir_path.is_file():
            raise FileNotFoundError(f"IR file not found: {ir_path.name}")
        ir_payload = json.loads(ir_path.read_text(encoding="utf-8"))

    ir_ver = _normalize_ir_version(ir_payload.get("ir_version"))
    export_payload = {**ir_payload, "ir_version": CANONICAL_IR_VERSION} if ir_ver == "2.0.0" else ir_payload
    formats = list(params.get("formats") or ["docx", "pdf", "md"])
    base_name = str(params.get("base_name") or "tai_lieu_chuan_hoa")
    rep_3a = export_academic_3a_bundle(
        export_payload,
        out_dir / "stage_3a_documents",
        base_name=base_name,
        formats=formats,
        docx_preset=str(params.get("docx_preset") or "kas_academic_12pt"),
    )
    return {"ok": bool(rep_3a.ok), "ir_version": ir_ver, "stage_3a": rep_3a.to_dict()}


_RPC_HANDLERS: Dict[str, Callable[[Dict[str, Any]], Dict[str, Any]]] = {
    "worker.ping": _handle_ping,
    "worker.engines": lambda _p: _detect_engines_summary(),
    "digitizer.estimate_budget": _handle_estimate_budget,
    "digitizer.run_chunked_project": _handle_run_chunked_project,
    "digitizer.build_outputs": _handle_build_outputs,
    "digitizer.run_job": _handle_run_job,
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
            if method == "worker.shutdown":
                _emit_json({"jsonrpc": "2.0", "id": req_id, "result": {"ok": True}})
                return 0
            handler = _RPC_HANDLERS.get(method)
            if handler is None:
                raise KeyError(f"Unknown RPC method: {method}")
            resp: Dict[str, Any] = {"jsonrpc": "2.0", "id": req_id, "result": handler(params)}
        except PermissionError as exc:
            resp = {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32003, "message": str(exc)}}
        except Exception as exc:
            resp = {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32000, "message": str(exc)}}
        _emit_json(resp)
    return 0


__all__ = [
    "CANONICAL_IR_VERSION",
    "PROTOCOL_VERSION",
    "REPO_ROOT",
    "SUPPORTED_IR_VERSIONS",
    "_build_ir_v22_from_blocks",
    "_detect_engines_summary",
    "_emit_json",
    "_emit_progress",
    "_enforce_vault_root_jail",
    "_extract_docx_blocks",
    "_extract_pdf_tier0_poppler",
    "_handle_build_outputs",
    "_handle_estimate_budget",
    "_handle_ping",
    "_handle_run_chunked_project",
    "_handle_run_job",
    "_has_legacy_studio",
    "_ingest_with_real_pipeline",
    "_ir_v22_to_legacy_blocks",
    "_load_bootstrap",
    "_normalize_ir_version",
    "_sha256_file",
    "_utc_now_iso",
    "main",
]


if __name__ == "__main__":
    raise SystemExit(main())

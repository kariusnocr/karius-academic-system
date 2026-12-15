#!/usr/bin/env python3
"""Out-of-process Python Compatibility Worker v2 for KAS NEXT Digitizer (ADR-013 Pha 1 + ADR-016).

Protocol: NDJSON JSON-RPC 2.0 over stdin/stdout (`PROTOCOL_VERSION = 2`).
Guarantees:
- Never writes diagnostic logs to stdout (stderr only).
- Runs completely isolated from Flutter UI and NEVER opens a write connection to Drift SQLite.
- Enforces VaultRootJail when `vault_root` is supplied (blocks path traversal outside vault).
- Enforces Zero-Silent-Egress by default (`allow_cloud_egress = False`).
- Emits streaming `digitizer.progress` JSON-RPC notifications during execution.
- Produces both validated Canonical IR v2.2.0 (`ir_v22`) and backward-compatible v2.0 `blocks`.
- Optionally creates an IPLCP v1.0 project archive (`04_source_code_snapshot/` + `05_evolution_packet/`).
"""

from __future__ import annotations

import datetime as dt
import hashlib
import importlib.util
import json
import pathlib
import platform
import shutil
import subprocess
import sys
import unicodedata
import uuid
import xml.etree.ElementTree as ET
import zipfile
from typing import Any, Dict, List, Optional, Tuple

PROTOCOL_VERSION = 2
CANONICAL_IR_VERSION = "2.2.0"

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]
_SRC_DIR = REPO_ROOT / "src"
if _SRC_DIR.is_dir() and str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))


def _utc_now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _emit_json(payload: Dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(payload, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def _emit_progress(job_id: str, stage: str, percent: int, message: str) -> None:
    _emit_json(
        {
            "jsonrpc": "2.0",
            "method": "digitizer.progress",
            "params": {
                "job_id": job_id,
                "stage": stage,
                "percent": max(0, min(100, int(percent))),
                "message": message,
                "timestamp": _utc_now_iso(),
            },
        }
    )


def _has_legacy_studio() -> bool:
    try:
        return importlib.util.find_spec("karius_academic_system.studio") is not None
    except ModuleNotFoundError:
        return False


def _load_bootstrap() -> Any:
    boot_path = REPO_ROOT / "digitizer_ssot" / "subprograms_core" / "kas_project_bootstrap.py"
    if not boot_path.is_file():
        return None
    spec = importlib.util.spec_from_file_location("kas_worker_bootstrap", boot_path)
    if spec is None or spec.loader is None:
        return None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["kas_worker_bootstrap"] = mod
    spec.loader.exec_module(mod)
    return mod


def _sha256_file(path: pathlib.Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _enforce_vault_root_jail(raw_path: str, vault_root: Optional[str], *, label: str) -> pathlib.Path:
    cleaned = str(raw_path or "").strip()
    if not cleaned:
        raise ValueError(f"{label} is required")
    target = pathlib.Path(cleaned).expanduser().resolve()
    if vault_root:
        root = pathlib.Path(vault_root).expanduser().resolve()
        try:
            target.relative_to(root)
        except ValueError as exc:
            raise PermissionError(
                f"VaultRootJail denied {label} outside authorized vault root: {target.name}"
            ) from exc
    return target


def _detect_engines_summary() -> Dict[str, Any]:
    if _has_legacy_studio():
        try:
            from karius_academic_system.studio.core.engines import detect_all_engines

            return detect_all_engines()
        except Exception as exc:
            return {"error": str(exc)}
    return {
        "platform": platform.system(),
        "python_version": platform.python_version(),
        "cli": {
            "pdftotext": bool(shutil.which("pdftotext")),
            "pdfinfo": bool(shutil.which("pdfinfo")),
            "pdftoppm": bool(shutil.which("pdftoppm")),
            "tesseract": bool(shutil.which("tesseract")),
            "ffmpeg": bool(shutil.which("ffmpeg")),
        },
    }


def _handle_ping() -> Dict[str, Any]:
    engines = _detect_engines_summary()
    return {
        "protocol_version": PROTOCOL_VERSION,
        "supported_protocol_versions": [1, 2],
        "canonical_ir_version": CANONICAL_IR_VERSION,
        "worker_name": "kas_digitizer_python_compat_worker",
        "python_version": platform.python_version(),
        "supported_pipelines": ["ocr", "htr", "asr", "vad", "multimodal"],
        "legacy_studio_available": _has_legacy_studio(),
        "egress_default": "offline",
        "engines_summary": engines.get("recommended") or engines.get("cli") or {},
    }


def _extract_docx_blocks(src: pathlib.Path) -> List[Dict[str, Any]]:
    w_ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    blocks: List[Dict[str, Any]] = []
    with zipfile.ZipFile(src, "r") as zf:
        root = ET.fromstring(zf.read("word/document.xml"))
        for idx, p in enumerate(root.iter(f"{w_ns}p"), start=1):
            txt = unicodedata.normalize("NFC", "".join(t.text for t in p.iter(f"{w_ns}t") if t.text).strip())
            if txt:
                blocks.append({"index": 1, "kind": "paragraph", "text": txt, "confidence": 1.0, "order": idx})
    return blocks


def _extract_pdf_tier0_poppler(src: pathlib.Path, *, max_pages: int = 50) -> Tuple[List[Dict[str, Any]], str]:
    """Tier-0 AGPL-free PDF text layer extraction using Poppler `pdftotext` (no PyMuPDF required)."""
    if not shutil.which("pdftotext"):
        return [], "poppler_unavailable"
    proc = subprocess.run(
        ["pdftotext", "-f", "1", "-l", str(max_pages), str(src), "-"],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    if proc.returncode != 0:
        return [], "pdftotext_error"
    raw_pages = proc.stdout.split("\f")
    blocks: List[Dict[str, Any]] = []
    for p_idx, page_txt in enumerate(raw_pages, start=1):
        cleaned = unicodedata.normalize("NFC", page_txt).strip()
        if not cleaned:
            continue
        for para in [x.strip() for x in cleaned.split("\n\n") if x.strip()]:
            blocks.append({"index": p_idx, "kind": "paragraph", "text": para, "confidence": 0.99})
    return blocks, "poppler_pdftotext_tier0"


def _ingest_with_real_pipeline(
    src: pathlib.Path,
    *,
    pipeline: str,
    language: str,
    allow_cloud_egress: bool,
    job_id: str,
) -> Tuple[Dict[str, Any], List[Dict[str, Any]], str, List[str]]:
    """Run real studio/tier-0 ingestion and return (ir_v22, legacy_blocks, engine_name, warnings)."""
    ext = src.suffix.lower()
    warnings: List[str] = []
    asset_sha = _sha256_file(src)
    size_bytes = src.stat().st_size

    # 1. Fast Tier-0 paths for plain text, markdown, docx, and digital PDFs (0 AGPL / 0 cloud egress).
    if ext in {".txt", ".md"}:
        _emit_progress(job_id, "extract", 40, f"Reading UTF-8 text asset: {src.name}")
        raw = unicodedata.normalize("NFC", src.read_text(encoding="utf-8", errors="replace")).strip()
        paras = [p.strip() for p in raw.split("\n\n") if p.strip()] or ([raw] if raw else [])
        legacy_blocks: List[Dict[str, Any]] = []
        for idx, para in enumerate(paras, start=1):
            is_h = para.startswith("#")
            legacy_blocks.append(
                {
                    "index": 1,
                    "kind": "heading" if is_h else "paragraph",
                    "text": para.lstrip("#").strip() if is_h else para,
                    "confidence": 1.0,
                }
            )
        ir_v22 = _build_ir_v22_from_blocks(
            src,
            legacy_blocks,
            asset_sha=asset_sha,
            size_bytes=size_bytes,
            media_type="text",
            language=language,
            engine="kas_text_tier0",
            job_id=job_id,
        )
        return ir_v22, legacy_blocks, "kas_text_tier0", warnings

    if ext == ".docx":
        _emit_progress(job_id, "extract", 40, f"Extracting OOXML document: {src.name}")
        docx_blocks = _extract_docx_blocks(src)
        ir_v22 = _build_ir_v22_from_blocks(
            src,
            docx_blocks,
            asset_sha=asset_sha,
            size_bytes=size_bytes,
            media_type="other",
            language=language,
            engine="kas_ooxml_tier0",
            job_id=job_id,
        )
        return ir_v22, docx_blocks, "kas_ooxml_tier0", warnings

    # 2. Prefer real `karius_academic_system.studio` pipeline when available.
    if _has_legacy_studio():
        from karius_academic_system.studio.core.ir_v22 import canonical_document_to_ir_v22, validate_ir_v22_dict
        from karius_academic_system.studio.vision.vision_llm import VisionLLMClient, VisionLLMConfig

        vclient = VisionLLMClient(VisionLLMConfig(provider="auto", allow_cloud_egress=allow_cloud_egress))

        if pipeline in {"asr", "vad"} or ext in {".mp3", ".wav", ".m4a", ".ogg", ".flac", ".srt", ".vtt"}:
            _emit_progress(job_id, "asr", 45, f"Running Studio ASR/VAD ({pipeline}) on {src.name}")
            from karius_academic_system.studio.audio.transcriber import transcribe_audio_file

            doc, tr = transcribe_audio_file(
                src,
                engine="vad_only" if pipeline == "vad" else "auto",
                language=language,
                vision_client=vclient,
                allow_cloud_egress=allow_cloud_egress,
            )
            warnings.extend(tr.warnings)
            ir_v22 = canonical_document_to_ir_v22(doc, asset_sha256=asset_sha, size_bytes=size_bytes)
            ok, errs = validate_ir_v22_dict(ir_v22)
            if not ok:
                warnings.extend(errs)
            legacy_blocks = _ir_v22_to_legacy_blocks(ir_v22)
            return ir_v22, legacy_blocks, f"studio_asr:{tr.engine_used}", warnings

        if ext == ".pdf":
            _emit_progress(job_id, "pdf_tier0", 35, f"Probing PDF text layer (AGPL-free Tier-0): {src.name}")
            pdf_blocks, pdf_eng = _extract_pdf_tier0_poppler(src)
            if pdf_blocks:
                ir_v22 = _build_ir_v22_from_blocks(
                    src,
                    pdf_blocks,
                    asset_sha=asset_sha,
                    size_bytes=size_bytes,
                    media_type="application/pdf",
                    language=language,
                    engine=pdf_eng,
                    job_id=job_id,
                )
                return ir_v22, pdf_blocks, pdf_eng, warnings

        if pipeline == "htr":
            _emit_progress(job_id, "htr", 50, f"Running Studio HTR on {src.name}")
            from karius_academic_system.studio.vision.htr import recognize_handwriting

            doc, _ = recognize_handwriting(src, engine="auto", vision_client=vclient)
            ir_v22 = canonical_document_to_ir_v22(doc, asset_sha256=asset_sha, size_bytes=size_bytes)
            legacy_blocks = _ir_v22_to_legacy_blocks(ir_v22)
            return ir_v22, legacy_blocks, "studio_htr", warnings

        _emit_progress(job_id, "studio_ingest", 50, f"Running Studio canonical ingestion on {src.name}")
        from karius_academic_system.studio.pipelines.studio import ingest_to_canonical

        doc, extra_info = ingest_to_canonical(src, vision_client=vclient)
        ir_v22 = canonical_document_to_ir_v22(doc, asset_sha256=asset_sha, size_bytes=size_bytes)
        legacy_blocks = _ir_v22_to_legacy_blocks(ir_v22)
        eng = str(extra_info.get("engine") or doc.metadata.pipeline_used or "studio_canonical")
        return ir_v22, legacy_blocks, eng, warnings

    # 3. Fallback when studio package is not installed in worker Python environment.
    if ext == ".pdf":
        pdf_blocks, pdf_eng = _extract_pdf_tier0_poppler(src)
        if pdf_blocks:
            ir_v22 = _build_ir_v22_from_blocks(
                src,
                pdf_blocks,
                asset_sha=asset_sha,
                size_bytes=size_bytes,
                media_type="application/pdf",
                language=language,
                engine=pdf_eng,
                job_id=job_id,
            )
            return ir_v22, pdf_blocks, pdf_eng, warnings

    fallback_blocks = [
        {
            "index": 1,
            "kind": "paragraph",
            "text": f"[Digitizer worker] No local extractor available for {src.name} ({pipeline.upper()}).",
            "confidence": 0.0,
        }
    ]
    warnings.append("legacy_studio_unavailable")
    ir_v22 = _build_ir_v22_from_blocks(
        src,
        fallback_blocks,
        asset_sha=asset_sha,
        size_bytes=size_bytes,
        media_type="other",
        language=language,
        engine="worker_fallback",
        job_id=job_id,
    )
    return ir_v22, fallback_blocks, "worker_fallback", warnings


def _build_ir_v22_from_blocks(
    src: pathlib.Path,
    blocks: List[Dict[str, Any]],
    *,
    asset_sha: str,
    size_bytes: int,
    media_type: str,
    language: str,
    engine: str,
    job_id: str,
) -> Dict[str, Any]:
    units_map: Dict[int, List[Dict[str, Any]]] = {}
    for idx, b in enumerate(blocks):
        page_idx = max(0, int(b.get("index", 1)) - 1)
        b_kind = str(b.get("kind", "paragraph"))
        v22_type = {"heading": "heading", "formula": "equation", "transcript": "transcript"}.get(b_kind, "paragraph")
        txt = str(b.get("text", ""))
        conf = float(b.get("confidence", 1.0))
        units_map.setdefault(page_idx, []).append(
            {
                "block_id": f"blk-{idx + 1}",
                "block_type": v22_type,
                "reading_order": idx,
                "text_raw": txt,
                "text_normalized": txt,
                "language": language,
                "confidence": {"calibrated_probability": max(0.0, min(1.0, conf)), "engine": engine},
                "provenance": {
                    "asset_id": "asset-1",
                    "page_index": page_idx,
                    "engine": engine,
                    "job_id": job_id,
                    "unit_id": f"unit-p{page_idx + 1}",
                },
                "review_status": "flagged" if conf < 0.78 else "unreviewed",
            }
        )
    content = [
        {"unit_id": f"unit-p{p + 1}", "unit_type": "page", "page_index": p, "blocks": units_map.get(p, [])}
        for p in (sorted(units_map.keys()) or [0])
    ]
    return {
        "ir_version": CANONICAL_IR_VERSION,
        "document_id": f"kasdoc_{uuid.uuid4().hex[:12]}",
        "created_at": _utc_now_iso(),
        "metadata": {"title": src.stem, "language": language, "pipeline_used": engine},
        "source_assets": [
            {
                "asset_id": "asset-1",
                "media_type": media_type,
                "name": src.name,
                "sha256": asset_sha,
                "size_bytes": size_bytes,
                "language_hints": [language],
                "script_hints": ["Latn"],
            }
        ],
        "content": content,
        "review_events": [],
        "warnings": [],
        "extensions": {"worker_protocol": PROTOCOL_VERSION},
        "language_profile": {
            "primary_language": language,
            "languages_present": [language],
            "scripts_present": ["Latn"],
            "script_status": "observed",
            "writing_direction": "horizontal_ltr",
            "conversion_applied": False,
        },
    }


def _ir_v22_to_legacy_blocks(ir_v22: Dict[str, Any]) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for unit in ir_v22.get("content") or []:
        page_1 = int(unit.get("page_index") or 0) + 1
        for blk in unit.get("blocks") or []:
            bt = str(blk.get("block_type") or "paragraph")
            kind = "heading" if bt in {"title", "heading"} else ("formula" if bt == "equation" else ("transcript" if bt == "transcript" else "paragraph"))
            conf = (blk.get("confidence") or {}).get("calibrated_probability")
            prov = blk.get("provenance") or {}
            entry: Dict[str, Any] = {
                "index": page_1,
                "kind": kind,
                "text": str(blk.get("text_normalized") or blk.get("text_raw") or ""),
                "confidence": float(conf) if isinstance(conf, (int, float)) else 1.0,
            }
            if isinstance(prov.get("start_ms"), (int, float)):
                entry["start_sec"] = round(float(prov["start_ms"]) / 1000.0, 2)
            if isinstance(prov.get("end_ms"), (int, float)):
                entry["end_sec"] = round(float(prov["end_ms"]) / 1000.0, 2)
            out.append(entry)
    return out


def _handle_run_job(params: Dict[str, Any]) -> Dict[str, Any]:
    job_id = str(params.get("job_id") or f"job-{uuid.uuid4().hex[:10]}")
    vault_root = params.get("vault_root")
    src = _enforce_vault_root_jail(str(params.get("source_path") or ""), vault_root, label="source_path")
    if not src.exists():
        raise FileNotFoundError(f"source file not found: {src.name}")

    pipeline = str(params.get("pipeline") or "ocr").strip().lower()
    language = str(params.get("language") or "vi").strip()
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
    )

    # R2 Dual-Track Faithful Cleaning + Adaptive Domain Lexicon + Omission Guard.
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
        legacy_blocks = _ir_v22_to_legacy_blocks(ir_v22)

    snapshot_manifest: Optional[Dict[str, Any]] = None
    if project_dir_raw:
        proj_dir = _enforce_vault_root_jail(project_dir_raw, vault_root, label="project_dir")
        _emit_progress(job_id, "snapshot", 85, "Persisting unit IR v2.2 & IPLCP source code snapshot")
        boot = _load_bootstrap()
        if boot is not None:
            boot.init_project_archive(
                proj_dir,
                project_id=job_id,
                project_name=src.stem,
                delivery_channel=delivery_channel,
                edition="normal",
            )
            unit_path = proj_dir / "01_units" / "unit_01.ir.json"
            unit_path.write_text(json.dumps(ir_v22, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            snapshot_manifest = boot.create_source_code_snapshot(
                proj_dir,
                project_id=job_id,
                project_name=src.stem,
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
                unit_count=len(ir_v22.get("content") or []),
                source_chars=total_raw,
                output_chars=total_norm,
                fpr=fpr_val,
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
            "canonical_ir_version": CANONICAL_IR_VERSION,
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


def _handle_plan_skills(params: Dict[str, Any]) -> Dict[str, Any]:
    from karius_academic_system.studio.core.skill_runtime import SkillRegistryLoader

    loader = SkillRegistryLoader()
    selection = loader.select_skills_for_task(
        edition=str(params.get("edition", "normal")),
        source_kind=str(params.get("source_kind", "pdf_text")),
        output_formats=list(params.get("output_formats") or ["docx", "pdf"]),
        page_count=int(params.get("page_count", 1)),
        require_privacy_redaction=bool(params.get("require_privacy_redaction", True)),
        require_snapshot=bool(params.get("require_snapshot", True)),
        goal=str(params.get("goal") or "Số hóa, làm sạch và chuẩn hóa tài liệu theo quy chuẩn KAS"),
    )
    return selection.to_dict()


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
    orch = ResumableUnitOrchestrator(proj_dir)
    res = orch.run(
        pages,
        plan,
        source_name=str(params.get("source_name") or "document.pdf"),
        language=str(params.get("language") or "vi"),
        hard_token_cap=hard_cap,
    )
    return {"plan": plan.to_dict(), "result": res.to_dict()}


def _handle_build_outputs(params: Dict[str, Any]) -> Dict[str, Any]:
    from karius_academic_system.studio.builders.academic_3a_exporter import export_academic_3a_bundle
    from karius_academic_system.studio.builders.study_products_3b import export_study_3b_bundle

    vault_root = params.get("vault_root")
    out_dir = _enforce_vault_root_jail(str(params.get("output_dir") or ""), vault_root, label="output_dir")
    ir_payload = params.get("ir_v22")
    if not isinstance(ir_payload, dict):
        ir_path = _enforce_vault_root_jail(str(params.get("ir_path") or ""), vault_root, label="ir_path")
        if not ir_path.is_file():
            raise FileNotFoundError(f"IR v2.2 file not found: {ir_path.name}")
        ir_payload = json.loads(ir_path.read_text(encoding="utf-8"))

    formats = list(params.get("formats") or ["docx", "pdf", "pptx", "md"])
    products = list(params.get("products") or ["second_brain_fsrs", "outline", "exam_bank", "mindmap", "video_script"])
    base_name = str(params.get("base_name") or "tai_lieu_chuan_hoa")

    rep_3a = export_academic_3a_bundle(
        ir_payload,
        out_dir / "stage_3a_documents",
        base_name=base_name,
        formats=formats,
        docx_preset=str(params.get("docx_preset") or "kas_academic_12pt"),
    )
    rep_3b = export_study_3b_bundle(
        ir_payload,
        out_dir / "stage_3b_study_products",
        products=products,
    )
    return {
        "ok": bool(rep_3a.ok and rep_3b.ok),
        "stage_3a": rep_3a.to_dict(),
        "stage_3b": rep_3b.to_dict(),
    }


def _handle_inspect_project(params: Dict[str, Any]) -> Dict[str, Any]:
    from karius_academic_system.studio.core.iplcp_explorer import inspect_project_snapshot

    vault_root = params.get("vault_root")
    proj_dir = _enforce_vault_root_jail(str(params.get("project_dir") or ""), vault_root, label="project_dir")
    return inspect_project_snapshot(proj_dir).to_dict()


def _handle_diff_project(params: Dict[str, Any]) -> Dict[str, Any]:
    from karius_academic_system.studio.core.iplcp_explorer import diff_project_against_ssot

    vault_root = params.get("vault_root")
    proj_dir = _enforce_vault_root_jail(str(params.get("project_dir") or ""), vault_root, label="project_dir")
    return diff_project_against_ssot(proj_dir).to_dict()


def _handle_replay_project(params: Dict[str, Any]) -> Dict[str, Any]:
    from karius_academic_system.studio.core.iplcp_explorer import replay_project_from_snapshot

    vault_root = params.get("vault_root")
    proj_dir = _enforce_vault_root_jail(str(params.get("project_dir") or ""), vault_root, label="project_dir")
    out_dir = _enforce_vault_root_jail(str(params.get("output_dir") or ""), vault_root, label="output_dir")
    formats = list(params.get("formats") or ["docx", "pdf", "pptx", "md"])
    products = list(params.get("products") or ["second_brain_fsrs", "outline", "exam_bank", "mindmap", "video_script"])
    return replay_project_from_snapshot(
        proj_dir,
        out_dir,
        formats=formats,
        products=products,
        allow_tampered=bool(params.get("allow_tampered", False)),
    ).to_dict()


def _handle_evolve_harvest(params: Dict[str, Any]) -> Dict[str, Any]:
    from karius_academic_system.studio.core.self_evolution_engine import (
        GovernedEvolutionEngine,
        harvest_evolution_packets,
    )

    vault_root = params.get("vault_root")
    raw_dirs = params.get("project_dirs") or []
    if isinstance(raw_dirs, str):
        raw_dirs = [raw_dirs]
    proj_dirs = [
        _enforce_vault_root_jail(str(d), vault_root, label="project_dir")
        for d in raw_dirs
        if str(d).strip()
    ]
    harvest = harvest_evolution_packets(proj_dirs)
    created_proposals: List[Dict[str, Any]] = []
    store_raw = str(params.get("store_dir") or "").strip()
    if store_raw and harvest.candidate_improvements:
        store_dir = _enforce_vault_root_jail(store_raw, vault_root, label="store_dir")
        engine = GovernedEvolutionEngine(store_dir=store_dir)
        for cand in harvest.candidate_improvements:
            if cand.get("tier") != "tier1_auto_local":
                prop = engine.create_proposal(
                    tier=str(cand["tier"]),
                    target=str(cand["target"]),
                    rationale=str(cand["rationale"]),
                    patch_summary=f"Harvested {cand.get('kind')} for {cand['target']}",
                    source_project_ids=[str(cand.get("project_id") or "")],
                )
                created_proposals.append(prop)
    return {
        "harvest": harvest.to_dict(),
        "created_proposals": created_proposals,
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
            elif method == "worker.engines":
                result = _detect_engines_summary()
            elif method == "digitizer.estimate_budget":
                result = _handle_estimate_budget(params)
            elif method == "digitizer.plan_skills":
                result = _handle_plan_skills(params)
            elif method == "digitizer.run_chunked_project":
                result = _handle_run_chunked_project(params)
            elif method == "digitizer.build_outputs":
                result = _handle_build_outputs(params)
            elif method == "digitizer.inspect_project":
                result = _handle_inspect_project(params)
            elif method == "digitizer.diff_project":
                result = _handle_diff_project(params)
            elif method == "digitizer.replay_project":
                result = _handle_replay_project(params)
            elif method == "digitizer.evolve_harvest":
                result = _handle_evolve_harvest(params)
            elif method == "digitizer.run_job":
                result = _handle_run_job(params)
            elif method == "worker.shutdown":
                _emit_json({"jsonrpc": "2.0", "id": req_id, "result": {"ok": True}})
                return 0
            else:
                raise KeyError(f"Unknown RPC method: {method}")
            resp: Dict[str, Any] = {"jsonrpc": "2.0", "id": req_id, "result": result}
        except PermissionError as exc:
            resp = {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32003, "message": str(exc)},
            }
        except Exception as exc:
            resp = {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32000, "message": str(exc)},
            }
        _emit_json(resp)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

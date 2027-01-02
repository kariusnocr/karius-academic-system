"""Shared extraction, IR building, VaultRootJail & stdio RPC helpers for `kas_digitizer_worker.py`."""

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
SUPPORTED_IR_VERSIONS: Tuple[str, ...] = ("2.0.0", "2.2.0")

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]
_SRC_DIR = REPO_ROOT / "src"
if _SRC_DIR.is_dir() and str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))


def _utc_now_iso() -> str:
    return dt.datetime.now(dt.UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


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


def _normalize_ir_version(raw_ver: Any) -> str:
    ver = str(raw_ver or CANONICAL_IR_VERSION).strip()
    if ver not in SUPPORTED_IR_VERSIONS:
        raise ValueError(f"Unsupported IR version `{ver}`; expected one of {list(SUPPORTED_IR_VERSIONS)}")
    return ver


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
    blocks: List[Dict[str, Any]] = []
    for p_idx, page_txt in enumerate(proc.stdout.split("\f"), start=1):
        cleaned = unicodedata.normalize("NFC", page_txt).strip()
        if not cleaned:
            continue
        blocks.extend(
            {"index": p_idx, "kind": "paragraph", "text": para, "confidence": 0.99}
            for para in (x.strip() for x in cleaned.split("\n\n"))
            if para
        )
    return blocks, "poppler_pdftotext_tier0"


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
    ir_version: str = CANONICAL_IR_VERSION,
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
        "ir_version": _normalize_ir_version(ir_version),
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


def _ingest_via_studio(
    src: pathlib.Path,
    *,
    ext: str,
    pipeline: str,
    language: str,
    allow_cloud_egress: bool,
    job_id: str,
    asset_sha: str,
    size_bytes: int,
    ir_version: str,
) -> Tuple[Dict[str, Any], List[Dict[str, Any]], str, List[str]]:
    from karius_academic_system.studio.core.ir import canonical_document_to_ir_v22, validate_ir_v22_dict
    from karius_academic_system.studio.vision.vision_llm import VisionLLMClient, VisionLLMConfig

    warnings: List[str] = []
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
        ir_doc = canonical_document_to_ir_v22(doc, asset_sha256=asset_sha, size_bytes=size_bytes)
        ok, errs = validate_ir_v22_dict(ir_doc)
        if not ok:
            warnings.extend(errs)
        ir_doc["ir_version"] = ir_version
        return ir_doc, _ir_v22_to_legacy_blocks(ir_doc), f"studio_asr:{tr.engine_used}", warnings

    if ext == ".pdf":
        _emit_progress(job_id, "pdf_tier0", 35, f"Probing PDF text layer (AGPL-free Tier-0): {src.name}")
        pdf_blocks, pdf_eng = _extract_pdf_tier0_poppler(src)
        if pdf_blocks:
            ir_doc = _build_ir_v22_from_blocks(
                src, pdf_blocks, asset_sha=asset_sha, size_bytes=size_bytes, media_type="application/pdf",
                language=language, engine=pdf_eng, job_id=job_id, ir_version=ir_version,
            )
            return ir_doc, pdf_blocks, pdf_eng, warnings

    if pipeline == "htr":
        _emit_progress(job_id, "htr", 50, f"Running Studio HTR on {src.name}")
        from karius_academic_system.studio.vision.htr import recognize_handwriting

        doc, _ = recognize_handwriting(src, engine="auto", vision_client=vclient)
        ir_doc = canonical_document_to_ir_v22(doc, asset_sha256=asset_sha, size_bytes=size_bytes)
        ir_doc["ir_version"] = ir_version
        return ir_doc, _ir_v22_to_legacy_blocks(ir_doc), "studio_htr", warnings

    _emit_progress(job_id, "studio_ingest", 50, f"Running Studio canonical ingestion on {src.name}")
    from karius_academic_system.studio.pipelines.studio import ingest_to_canonical

    doc, extra_info = ingest_to_canonical(src, vision_client=vclient)
    ir_doc = canonical_document_to_ir_v22(doc, asset_sha256=asset_sha, size_bytes=size_bytes)
    ir_doc["ir_version"] = ir_version
    eng = str(extra_info.get("engine") or doc.metadata.pipeline_used or "studio_canonical")
    return ir_doc, _ir_v22_to_legacy_blocks(ir_doc), eng, warnings


def _ingest_with_real_pipeline(
    src: pathlib.Path,
    *,
    pipeline: str,
    language: str,
    allow_cloud_egress: bool,
    job_id: str,
    ir_version: str = CANONICAL_IR_VERSION,
) -> Tuple[Dict[str, Any], List[Dict[str, Any]], str, List[str]]:
    """Run real studio/tier-0 ingestion and return (ir_doc, legacy_blocks, engine_name, warnings)."""
    ext = src.suffix.lower()
    asset_sha = _sha256_file(src)
    size_bytes = src.stat().st_size
    eff_ir = _normalize_ir_version(ir_version)

    if ext in {".txt", ".md"}:
        _emit_progress(job_id, "extract", 40, f"Reading UTF-8 text asset: {src.name}")
        raw = unicodedata.normalize("NFC", src.read_text(encoding="utf-8", errors="replace")).strip()
        paras = [p.strip() for p in raw.split("\n\n") if p.strip()] or ([raw] if raw else [])
        legacy_blocks = [
            {
                "index": 1,
                "kind": "heading" if para.startswith("#") else "paragraph",
                "text": para.lstrip("#").strip() if para.startswith("#") else para,
                "confidence": 1.0,
            }
            for para in paras
        ]
        ir_doc = _build_ir_v22_from_blocks(
            src, legacy_blocks, asset_sha=asset_sha, size_bytes=size_bytes, media_type="text",
            language=language, engine="kas_text_tier0", job_id=job_id, ir_version=eff_ir,
        )
        return ir_doc, legacy_blocks, "kas_text_tier0", []

    if ext == ".docx":
        _emit_progress(job_id, "extract", 40, f"Extracting OOXML document: {src.name}")
        docx_blocks = _extract_docx_blocks(src)
        ir_doc = _build_ir_v22_from_blocks(
            src, docx_blocks, asset_sha=asset_sha, size_bytes=size_bytes, media_type="other",
            language=language, engine="kas_ooxml_tier0", job_id=job_id, ir_version=eff_ir,
        )
        return ir_doc, docx_blocks, "kas_ooxml_tier0", []

    if _has_legacy_studio():
        return _ingest_via_studio(
            src, ext=ext, pipeline=pipeline, language=language, allow_cloud_egress=allow_cloud_egress,
            job_id=job_id, asset_sha=asset_sha, size_bytes=size_bytes, ir_version=eff_ir,
        )

    if ext == ".pdf":
        pdf_blocks, pdf_eng = _extract_pdf_tier0_poppler(src)
        if pdf_blocks:
            ir_doc = _build_ir_v22_from_blocks(
                src, pdf_blocks, asset_sha=asset_sha, size_bytes=size_bytes, media_type="application/pdf",
                language=language, engine=pdf_eng, job_id=job_id, ir_version=eff_ir,
            )
            return ir_doc, pdf_blocks, pdf_eng, []

    fallback_blocks = [
        {"index": 1, "kind": "paragraph", "text": f"[Digitizer worker] No local extractor available for {src.name} ({pipeline.upper()}).", "confidence": 0.0}
    ]
    ir_doc = _build_ir_v22_from_blocks(
        src, fallback_blocks, asset_sha=asset_sha, size_bytes=size_bytes, media_type="other",
        language=language, engine="worker_fallback", job_id=job_id, ir_version=eff_ir,
    )
    return ir_doc, fallback_blocks, "worker_fallback", ["legacy_studio_unavailable"]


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
    "_has_legacy_studio",
    "_ingest_with_real_pipeline",
    "_ir_v22_to_legacy_blocks",
    "_load_bootstrap",
    "_normalize_ir_version",
    "_sha256_file",
    "_utc_now_iso",
]

"""Động cơ Trích xuất Tài liệu Thế hệ Mới (Docling / MarkItDown) & Phiên âm Bài giảng (`faster-whisper`) — KAS v2.1.0.

Hoàn toàn tùy chọn (graceful fallback): nếu người dùng chưa cài `docling`, `markitdown`, `faster-whisper`
hoặc `ocrmypdf`, KAS vẫn hoạt động trơn tru bằng bộ đọc chuẩn và trả về hướng dẫn cài đặt rõ ràng.
"""

from __future__ import annotations

import importlib.util
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from karius_academic_system import core as sc
from karius_academic_system.core.ocr import ocrmypdf_available
from karius_academic_system.store.sqlite_store import StorageDB

AUDIO_VIDEO_EXTS = frozenset({".mp3", ".wav", ".m4a", ".flac", ".ogg", ".opus", ".aac", ".wma", ".mp4", ".mkv", ".webm", ".mov", ".avi"})
RICH_DOC_EXTS = frozenset({".pdf", ".docx", ".pptx", ".xlsx", ".html", ".htm", ".epub"})


def _has_module(name: str) -> bool:
    try:
        return importlib.util.find_spec(name) is not None
    except Exception:
        return False


def detect_v21_engines() -> Dict[str, Any]:
    """Kiểm tra trạng thái khả dụng của các động cơ OCR / Parsing / Phiên âm / Vector thế hệ mới."""
    return {
        "ocrmypdf": ocrmypdf_available(),
        "docling": _has_module("docling"),
        "markitdown": _has_module("markitdown"),
        "faster_whisper": _has_module("faster_whisper"),
        "sqlite_vec": _has_module("sqlite_vec"),
        "model2vec": _has_module("model2vec"),
    }


def _fmt_timestamp(sec: float) -> str:
    s = max(0, int(sec))
    h, rem = divmod(s, 3600)
    m, sec_i = divmod(rem, 60)
    return f"{h:02d}:{m:02d}:{sec_i:02d}" if h > 0 else f"{m:02d}:{sec_i:02d}"


def extract_rich_markdown(path: Path, *, prefer: str = "auto") -> Dict[str, Any]:
    """Trích xuất tài liệu sang Markdown sạch (giữ bảng biểu, tiêu đề, công thức) qua `docling` hoặc `markitdown`."""
    p = Path(path).resolve()
    if not p.is_file():
        return {"ok": False, "engine": "", "text": "", "error": f"Không tìm thấy tệp: {p}"}

    order = ["docling", "markitdown"] if prefer == "auto" else [prefer]
    errors: List[str] = []
    t0 = time.monotonic()

    for eng in order:
        if eng == "docling" and _has_module("docling"):
            try:
                from docling.document_converter import DocumentConverter  # type: ignore

                conv = DocumentConverter()
                res = conv.convert(str(p))
                md = sc.nfc(res.document.export_to_markdown() or "").strip()
                if md:
                    return {
                        "ok": True,
                        "engine": "docling",
                        "path": str(p),
                        "text": md,
                        "chars": len(md),
                        "elapsed_ms": round((time.monotonic() - t0) * 1000.0, 2),
                    }
            except Exception as exc:
                errors.append(f"docling: {exc}")

        if eng == "markitdown" and _has_module("markitdown"):
            try:
                from markitdown import MarkItDown  # type: ignore

                md_conv = MarkItDown()
                res = md_conv.convert(str(p))
                md = sc.nfc(getattr(res, "text_content", "") or "").strip()
                if md:
                    return {
                        "ok": True,
                        "engine": "markitdown",
                        "path": str(p),
                        "text": md,
                        "chars": len(md),
                        "elapsed_ms": round((time.monotonic() - t0) * 1000.0, 2),
                    }
            except Exception as exc:
                errors.append(f"markitdown: {exc}")

    return {
        "ok": False,
        "engine": "",
        "path": str(p),
        "text": "",
        "fallback_needed": True,
        "error": "; ".join(errors) if errors else "Chưa cài `docling` hoặc `markitdown` (tự động dùng bộ đọc chuẩn KAS).",
    }


def format_transcript_segments(segments: List[Dict[str, Any]]) -> str:
    """Định dạng danh sách đoạn phiên âm `(start, end, text)` thành văn bản Markdown có mốc `[MM:SS]`."""
    lines: List[str] = []
    for seg in segments:
        txt = sc.nfc(str(seg.get("text") or "")).strip()
        if not txt:
            continue
        ts = _fmt_timestamp(float(seg.get("start") or 0.0))
        lines.append(f"[{ts}] {txt}")
    return "\n\n".join(lines)


def transcribe_media_file(
    path: Path,
    *,
    language: Optional[str] = None,
    model_size: str = "small",
    device: str = "auto",
    compute_type: str = "int8",
    item_id: Optional[str] = None,
    index_into_db: bool = False,
    db: Optional[StorageDB] = None,
) -> Dict[str, Any]:
    """Phiên âm bài giảng audio/video (tiếng Việt / Anh) bằng `faster-whisper` và tùy chọn nạp thẳng vào FTS5/RAG."""
    p = Path(path).resolve()
    if not p.is_file():
        return {"ok": False, "engine": "faster-whisper", "error": f"Không tìm thấy tệp âm thanh/video: {p}"}
    if not _has_module("faster_whisper"):
        return {
            "ok": False,
            "engine": "faster-whisper",
            "path": str(p),
            "error": "Chưa cài `faster-whisper`. Cài tuỳ chọn bằng: `pip install faster-whisper`.",
        }

    t0 = time.monotonic()
    try:
        from faster_whisper import WhisperModel  # type: ignore

        model = WhisperModel(model_size, device=device, compute_type=compute_type)
        raw_segs, info = model.transcribe(str(p), language=language or None, vad_filter=True)
        segments: List[Dict[str, Any]] = []
        for s in raw_segs:
            txt = sc.nfc(getattr(s, "text", "") or "").strip()
            if txt:
                segments.append(
                    {
                        "start": round(float(getattr(s, "start", 0.0)), 2),
                        "end": round(float(getattr(s, "end", 0.0)), 2),
                        "text": txt,
                    }
                )
        transcript = format_transcript_segments(segments)
        det_lang = str(getattr(info, "language", "") or language or "")
        duration = round(float(getattr(info, "duration", 0.0) or 0.0), 2)
    except Exception as exc:
        return {"ok": False, "engine": "faster-whisper", "path": str(p), "error": str(exc)}

    indexed_info: Dict[str, Any] = {}
    if index_into_db and transcript.strip():
        from karius_academic_system.ai.rag import index_embeddings, split_academic_chunks

        target_id = item_id or f"loc:{p.name}"
        own = db is None
        handle = db or StorageDB()
        try:
            chunks = split_academic_chunks(transcript, source_ext="txt")
            res_up = handle.upsert_doc_chunks(target_id, transcript, size=p.stat().st_size, chunks=chunks)
            handle.update_fts_keywords(target_id, transcript[:8000])
            emb = index_embeddings(db=handle, item_ids=[target_id])
            indexed_info = {"item_id": target_id, "doc_uid": res_up["doc_uid"], "chunks": res_up["chunks"], "embedded": emb["indexed_chunks"]}
        finally:
            if own:
                handle.close()

    return {
        "ok": True,
        "engine": "faster-whisper",
        "path": str(p),
        "model_size": model_size,
        "language": det_lang,
        "duration_sec": duration,
        "segment_count": len(segments),
        "segments": segments,
        "transcript": transcript,
        "elapsed_ms": round((time.monotonic() - t0) * 1000.0, 2),
        "indexed": indexed_info,
    }

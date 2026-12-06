"""Bảng định tuyến khai báo dùng chung cho cả hai máy chủ web (stdlib-http & FastAPI) — KAS v2.1.0.

Mỗi tuyến được khai báo MỘT lần (`Route`) và được cả hai engine gắn vào, bảo đảm tương đương 100% về đường dẫn,
xác thực, CSRF và tiêu đề bảo mật.

Handler có chữ ký `(params, query, body) -> (status_code, payload)`; các tuyến truyền dòng (`stream="sse"`,
`stream="upload"`, `stream="ai_sse"`, `stream="mcp"`) được cả hai engine xử lý thống nhất.
"""

from __future__ import annotations

import base64
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, List, Optional, Tuple

from karius_academic_system import core as sc
from karius_academic_system.core.job_queue import JobContext, get_event_bus, get_job_queue
from karius_academic_system.web.streaming import UploadError, receive_multipart

Handler = Callable[[Dict[str, str], Dict[str, str], Dict[str, Any]], Tuple[int, Any]]


@dataclass(frozen=True)
class Route:
    method: str
    template: str  # ví dụ `/api/jobs/{job_id}`
    handler: Optional[Handler] = None
    stream: str = ""  # "" | "sse" | "upload" | "ai_sse" | "mcp"
    summary: str = ""

    @property
    def regex(self) -> "re.Pattern[str]":
        pattern = re.sub(r"\{(\w+)\}", r"(?P<\1>[^/]+)", re.escape(self.template).replace(r"\{", "{").replace(r"\}", "}"))
        return re.compile("^" + pattern + "$")

    @property
    def fastapi_path(self) -> str:
        return self.template


# -- Đăng ký loại tác vụ nền -------------------------------------------------------
JobFn = Callable[[JobContext, Dict[str, Any]], Any]
JOB_KINDS: Dict[str, Tuple[str, JobFn]] = {}


def register_job_kind(kind: str, title: str, fn: JobFn) -> None:
    JOB_KINDS[kind] = (title, fn)


def _job_index_content(ctx: JobContext, params: Dict[str, Any]) -> Dict[str, int]:
    """Nạp bộ đệm văn bản trích xuất vào chỉ mục toàn văn SQLite, có tiến độ và hỗ trợ huỷ."""
    from karius_academic_system.media import file_reader as fr

    records = fr.iter_cached_records(include_text=True)
    total = max(1, len(records))
    done = skipped = 0
    with sc.StorageDB() as db:
        for i, rec in enumerate(records, start=1):
            ctx.check_cancel()
            txt = rec.get("text") or ""
            if txt.strip() and fr.index_text_into_db(rec["id"], txt, rec, db=db):
                done += 1
            else:
                skipped += 1
            if i % 20 == 0 or i == total:
                ctx.progress(100.0 * i / total, f"{i}/{total} tài liệu")
    ctx.log(f"Đã nạp {done} tài liệu, bỏ qua {skipped}.")
    return {"indexed": done, "skipped": skipped}


def _job_rag_embed(ctx: JobContext, params: Dict[str, Any]) -> Dict[str, Any]:
    """Tạo/cập nhật chỉ mục vector embeddings trong `doc_chunks` của SQLite."""
    from karius_academic_system.ai.bridge import load_ai_config
    from karius_academic_system.ai.rag import index_embeddings

    cfg = load_ai_config()
    provider = str(params.get("provider") or cfg.embed_provider or "local_tfidf")
    model = str(params.get("model") or cfg.embed_model or "")
    force = bool(params.get("force", False))
    branch = str(params.get("branch") or "").strip() or None

    def _on_prog(pct: float, msg: str) -> None:
        ctx.check_cancel()
        ctx.progress(pct, msg)

    res = index_embeddings(
        provider=provider,
        model=model,
        base_url=cfg.embed_base_url,
        api_key=cfg.api_key,
        force=force,
        branch=branch,
        progress_cb=_on_prog,
    )
    ctx.log(f"Đã nạp vector cho {res['indexed_chunks']} phân đoạn ({res['embed_model']}).")
    return res


def _job_ocr_pdfa(ctx: JobContext, params: Dict[str, Any]) -> Dict[str, Any]:
    """Chuyển PDF scan sang PDF/A tìm kiếm được qua `ocrmypdf`."""
    from karius_academic_system.core.ocr import make_searchable_pdfa

    src = str(params.get("src_pdf") or params.get("path") or "").strip()
    dst = str(params.get("dst_pdf") or "").strip() or None
    ctx.progress(15.0, f"Đang chạy OCRmyPDF cho {Path(src).name}...")
    res = make_searchable_pdfa(
        Path(src),
        Path(dst) if dst else None,
        lang=str(params.get("lang") or "") or None,
        deskew=bool(params.get("deskew", True)),
        clean=bool(params.get("clean", False)),
        force_ocr=bool(params.get("force_ocr", False)),
        output_type=str(params.get("output_type") or "pdfa"),
    )
    ctx.progress(100.0, "Hoàn tất OCRmyPDF" if res.get("ok") else res.get("error", "Lỗi"))
    return res


def _job_transcribe_media(ctx: JobContext, params: Dict[str, Any]) -> Dict[str, Any]:
    """Phiên âm bài giảng audio/video bằng `faster-whisper` và nạp vào FTS5/RAG."""
    from karius_academic_system.media.transcriber import transcribe_media_file

    src = str(params.get("path") or "").strip()
    ctx.progress(10.0, f"Đang phiên âm {Path(src).name}...")
    res = transcribe_media_file(
        Path(src),
        language=str(params.get("language") or "") or None,
        model_size=str(params.get("model_size") or "small"),
        item_id=str(params.get("item_id") or "") or None,
        index_into_db=bool(params.get("index_into_db", True)),
    )
    ctx.progress(100.0, "Hoàn tất phiên âm" if res.get("ok") else res.get("error", "Lỗi"))
    return res


def _job_studio_pipeline(ctx: JobContext, params: Dict[str, Any]) -> Dict[str, Any]:
    """Chạy quy trình KAS Digitizer Studio (OCR/HTR/ASR/Video → Chuẩn hóa → Word/PDF/PPTX/EPUB/LaTeX) nền."""
    from karius_academic_system.studio.pipelines.studio import run_studio_pipeline
    from karius_academic_system.web.routes_studio import _resolve_vault_or_local_path, _studio_workspace_dir

    src_raw = str(params.get("source_path") or params.get("path") or "").strip()
    src_p = _resolve_vault_or_local_path(src_raw) or Path(src_raw).expanduser().resolve()
    out_raw = str(params.get("output_dir") or "").strip()
    out_dir = Path(out_raw).expanduser().resolve() if out_raw else (_studio_workspace_dir("outputs") / src_p.stem)
    raw_fmts = params.get("formats")
    if isinstance(raw_fmts, list) and raw_fmts:
        fmts = [str(f).strip().lower() for f in raw_fmts if str(f).strip()]
    elif isinstance(raw_fmts, str) and raw_fmts.strip():
        fmts = [f.strip().lower() for f in raw_fmts.split(",") if f.strip()]
    else:
        fmts = ["docx", "pdf", "pptx", "md"]

    def _on_prog(done: int, total: int, msg: str) -> None:
        pct = round((done / float(max(1, total))) * 95.0, 1)
        ctx.progress(pct, msg)

    ctx.progress(5.0, f"Đang số hóa & xuất bản {src_p.name}...")
    res = run_studio_pipeline(
        src_p,
        out_dir,
        formats=fmts,
        title=str(params.get("title") or ""),
        force_mode=str(params.get("mode") or "auto"),
        engine=str(params.get("engine") or "auto"),
        docx_preset=str(params.get("preset") or "academic_vn"),
        pptx_theme=str(params.get("theme") or "academic_navy"),
        latex_template=str(params.get("latex_template") or "article_vn"),
        header_text=str(params.get("header_text") or ""),
        footer_text=str(params.get("footer_text") or ""),
        watermark=str(params.get("watermark") or ""),
        auto_deskew=bool(params.get("auto_deskew", True)),
        hybrid_verify=bool(params.get("hybrid_verify", False)),
        extract_figures=bool(params.get("extract_figures", False)),
        progress_callback=_on_prog,
    )
    ctx.progress(100.0, f"Hoàn tất xuất {len(res.outputs)} định dạng")
    return res.to_dict()


def _job_studio_batch(ctx: JobContext, params: Dict[str, Any]) -> Dict[str, Any]:
    """Chạy hoặc tiếp tục (resume) dự án số hóa hàng loạt / sách cuốn chiếu có checkpoint qua SSE."""
    from karius_academic_system.studio.pipelines.project import StudioProjectManager

    pid = str(params.get("project_id") or "").strip()
    if not pid:
        raise ValueError("Thiếu tham số `project_id` cho tác vụ `studio-batch`.")
    mgr = StudioProjectManager()

    def _on_prog(pct: float, msg: str) -> None:
        ctx.progress(pct, msg)

    def _is_cancelled() -> bool:
        try:
            ctx.check_cancel()
            return False
        except Exception:
            return True

    res = mgr.run_project(
        pid,
        resume=bool(params.get("resume", True)),
        max_workers=max(1, int(params.get("max_workers") or 2)),
        merge_outputs=bool(params.get("merge_outputs", False)),
        upload_to_drive=bool(params.get("upload_to_drive", False)),
        progress_callback=_on_prog,
        cancel_check=_is_cancelled,
    )
    ctx.progress(100.0, f"Hoàn tất dự án Studio `{pid}`")
    return res


register_job_kind("index-content", "Nạp văn bản vào chỉ mục toàn văn", _job_index_content)
register_job_kind("rag-embed", "Tạo chỉ mục vector Hybrid RAG", _job_rag_embed)
register_job_kind("ocr-pdfa", "Chuyển PDF scan sang PDF/A tìm kiếm được", _job_ocr_pdfa)
register_job_kind("transcribe-media", "Phiên âm bài giảng audio/video vào FTS5/RAG", _job_transcribe_media)
register_job_kind("studio-pipeline", "Số hóa đa phương thức & xây dựng tài liệu (Studio)", _job_studio_pipeline)
register_job_kind("studio-batch", "Dự án số hóa hàng loạt & sách cuốn chiếu (Studio Checkpoint)", _job_studio_batch)


# -- Handlers Core v2 --------------------------------------------------------------
def _h_routes(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    return 200, {
        "routes": [
            {"method": r.method, "path": r.template, "stream": r.stream, "summary": r.summary} for r in ROUTES
        ]
    }


def _h_jobs_list(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    try:
        limit = int(query.get("limit", "50") or "50")
    except ValueError:
        limit = 50
    return 200, {"jobs": get_job_queue().list(limit=limit, status=query.get("status", "") or ""), "kinds": sorted(JOB_KINDS)}


def _h_jobs_get(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    job = get_job_queue().get(params["job_id"])
    return (200, job) if job else (404, {"detail": f"Không thấy tác vụ `{params['job_id']}`."})


def _h_jobs_cancel(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    job = get_job_queue().cancel(params["job_id"])
    return (200, job) if job else (404, {"detail": f"Không thấy tác vụ `{params['job_id']}`."})


def _h_jobs_run(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    kind = str(body.get("kind") or "")
    if kind not in JOB_KINDS:
        return 422, {"detail": f"Loại tác vụ không hợp lệ `{kind}`.", "kinds": sorted(JOB_KINDS)}
    title, fn = JOB_KINDS[kind]
    raw_params = body.get("params")
    job_params: Dict[str, Any] = raw_params if isinstance(raw_params, dict) else {}
    job = get_job_queue().submit(kind, lambda ctx: fn(ctx, job_params), title=title, params=job_params)
    return 202, job


def _h_vault_contexts(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    from karius_academic_system.core.context import VaultContext

    active = VaultContext.active()
    return 200, {"active": active.slug, "vaults": [c.to_dict() for c in VaultContext.all()]}


# -- Handlers Hybrid RAG, Study Studio, Conversations, Annotations & v2.1 Engines --
def _h_rag_status(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    from karius_academic_system.ai.bridge import load_ai_config
    from karius_academic_system.ai.rag import EMBEDDING_PROVIDERS
    from karius_academic_system.media.transcriber import detect_v21_engines

    cfg = load_ai_config()
    with sc.StorageDB() as db:
        st = db.rag_stats()
    return 200, {
        "ok": True,
        "stats": st,
        "embed_provider": cfg.embed_provider,
        "embed_model": cfg.embed_model,
        "embed_providers": EMBEDDING_PROVIDERS,
        "engines_v21": detect_v21_engines(),
    }


def _h_rag_search(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    from karius_academic_system.ai.bridge import load_ai_config
    from karius_academic_system.ai.rag import hybrid_search

    q = str(body.get("query") or query.get("q") or "").strip()
    if not q:
        return 400, {"ok": False, "detail": "Thiếu từ khóa truy vấn `query`."}
    limit = max(1, min(50, int(body.get("limit") or 10)))
    branch = str(body.get("branch") or "").strip() or None
    raw_ids = body.get("item_ids")
    item_ids = [str(x) for x in raw_ids if str(x)] if isinstance(raw_ids, list) else None
    rrf_k = max(1, int(body.get("rrf_k") or 60))
    cfg = load_ai_config()
    res = hybrid_search(
        q,
        limit=limit,
        branch=branch,
        item_ids=item_ids,
        provider=str(body.get("provider") or cfg.embed_provider or "local_tfidf"),
        model=str(body.get("model") or cfg.embed_model or ""),
        base_url=cfg.embed_base_url,
        api_key=cfg.api_key,
        rrf_k=rrf_k,
    )
    return 200, res


def _h_rag_index(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    from karius_academic_system.ai.bridge import load_ai_config
    from karius_academic_system.ai.rag import index_embeddings

    if body.get("background") or body.get("async"):
        title, fn = JOB_KINDS["rag-embed"]
        job = get_job_queue().submit("rag-embed", lambda ctx: fn(ctx, body), title=title, params=body)
        return 202, {"ok": True, "queued": True, "job": job}
    cfg = load_ai_config()
    res = index_embeddings(
        provider=str(body.get("provider") or cfg.embed_provider or "local_tfidf"),
        model=str(body.get("model") or cfg.embed_model or ""),
        base_url=cfg.embed_base_url,
        api_key=cfg.api_key,
        force=bool(body.get("force", False)),
        branch=str(body.get("branch") or "").strip() or None,
    )
    return 200, res


def _h_rag_related(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    from karius_academic_system.ai.rag import find_related_documents

    key = str(query.get("doc_uid") or query.get("item_id") or query.get("id") or "").strip()
    if not key:
        return 400, {"ok": False, "detail": "Thiếu tham số `item_id` hoặc `doc_uid`."}
    try:
        limit = max(1, min(20, int(query.get("limit", "6") or "6")))
    except ValueError:
        limit = 6
    res = find_related_documents(key, limit=limit)
    return (200 if res.get("ok") else 404), res


def _h_ai_conv_list(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    try:
        limit = max(1, min(100, int(query.get("limit", "40") or "40")))
    except ValueError:
        limit = 40
    with sc.StorageDB() as db:
        convs = db.list_conversations(limit=limit)
    return 200, {"ok": True, "count": len(convs), "conversations": convs}


def _h_ai_conv_get(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    with sc.StorageDB() as db:
        conv = db.get_conversation(params["conv_id"])
    return (200, {"ok": True, "conversation": conv}) if conv else (404, {"ok": False, "detail": "Không thấy hội thoại."})


def _h_ai_conv_delete(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    with sc.StorageDB() as db:
        deleted = db.delete_conversation(params["conv_id"])
    return (200, {"ok": True, "deleted": True, "conv_id": params["conv_id"]}) if deleted else (404, {"ok": False, "detail": "Không thấy hội thoại."})


def _h_study_generate(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    from karius_academic_system.ai.study_studio import export_matrix_xlsx, run_study_studio

    kind = str(body.get("kind") or "summary").strip()
    topic = str(body.get("topic") or "").strip()
    branch = str(body.get("branch") or "").strip() or None
    raw_ids = body.get("item_ids")
    item_ids = [str(x) for x in raw_ids if str(x)] if isinstance(raw_ids, list) else None
    count = max(1, min(40, int(body.get("count") or 12)))
    res = run_study_studio(kind, item_ids=item_ids, branch=branch, topic=topic, count=count)
    if res.get("ok") and kind == "matrix" and body.get("export_xlsx"):
        xlsx_bytes = export_matrix_xlsx(res["headers"], res["rows"])
        res["xlsx_base64"] = base64.b64encode(xlsx_bytes).decode("ascii")
    return (200 if res.get("ok") else 400), res


def _h_annotations_list(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    key = str(query.get("doc_uid") or query.get("item_id") or "").strip()
    if not key:
        return 400, {"ok": False, "detail": "Thiếu `doc_uid` hoặc `item_id`."}
    with sc.StorageDB() as db:
        anns = db.list_annotations(key)
    return 200, {"ok": True, "count": len(anns), "annotations": anns}


def _h_annotations_upsert(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    key = str(body.get("doc_uid") or body.get("item_id") or "").strip()
    if not key:
        return 400, {"ok": False, "detail": "Thiếu `doc_uid` hoặc `item_id`."}
    with sc.StorageDB() as db:
        doc = db.get_document(key)
        doc_uid = str(doc["doc_uid"]) if doc and doc.get("doc_uid") else db.ensure_doc_uid(key)
        item_id = str(doc["item_id"]) if doc and doc.get("item_id") else key
        ann = db.upsert_annotation(
            doc_uid,
            item_id=item_id,
            locator=str(body.get("locator") or ""),
            quote_text=str(body.get("quote_text") or ""),
            note_md=str(body.get("note_md") or ""),
            color=str(body.get("color") or "yellow"),
            ann_id=str(body.get("ann_id") or "") or None,
        )
        if ann and ann.get("ann_id"):
            from karius_academic_system.ops.knowledge_graph import KnowledgeGraphEngine

            KnowledgeGraphEngine(db).sync_annotation_links(str(ann["ann_id"]))
    return 200, {"ok": True, "annotation": ann}


def _h_annotations_delete(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    with sc.StorageDB() as db:
        deleted = db.delete_annotation(params["ann_id"])
        if deleted:
            with db._lock:
                db._conn.execute(
                    "DELETE FROM knowledge_links WHERE source_kind = 'annotation' AND source_id = ?",
                    (params["ann_id"],),
                )
                db._conn.commit()
    return (200, {"ok": True, "deleted": True, "ann_id": params["ann_id"]}) if deleted else (404, {"ok": False, "detail": "Không thấy ghi chú."})


def _h_ocr_pdfa(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    from karius_academic_system.core.ocr import make_searchable_pdfa

    src = str(body.get("src_pdf") or body.get("path") or "").strip()
    if not src:
        return 400, {"ok": False, "detail": "Thiếu đường dẫn tệp PDF nguồn (`path`)."}
    if body.get("background"):
        title, fn = JOB_KINDS["ocr-pdfa"]
        job = get_job_queue().submit("ocr-pdfa", lambda ctx: fn(ctx, body), title=title, params=body)
        return 202, {"ok": True, "queued": True, "job": job}
    dst = str(body.get("dst_pdf") or "").strip() or None
    res = make_searchable_pdfa(
        Path(src),
        Path(dst) if dst else None,
        lang=str(body.get("lang") or "") or None,
        deskew=bool(body.get("deskew", True)),
        clean=bool(body.get("clean", False)),
        force_ocr=bool(body.get("force_ocr", False)),
        output_type=str(body.get("output_type") or "pdfa"),
    )
    return (200 if res.get("ok") else 422), res


def _h_media_transcribe(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    from karius_academic_system.media.transcriber import transcribe_media_file

    src = str(body.get("path") or "").strip()
    if not src:
        return 400, {"ok": False, "detail": "Thiếu đường dẫn tệp âm thanh/video (`path`)."}
    if body.get("background"):
        title, fn = JOB_KINDS["transcribe-media"]
        job = get_job_queue().submit("transcribe-media", lambda ctx: fn(ctx, body), title=title, params=body)
        return 202, {"ok": True, "queued": True, "job": job}
    res = transcribe_media_file(
        Path(src),
        language=str(body.get("language") or "") or None,
        model_size=str(body.get("model_size") or "small"),
        item_id=str(body.get("item_id") or "") or None,
        index_into_db=bool(body.get("index_into_db", True)),
    )
    return (200 if res.get("ok") else 422), res


def _h_mcp_info(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    from karius_academic_system import APP_NAME, __version__
    from karius_academic_system.ai.mcp_server import (
        MCP_PROTOCOL_VERSION,
        SUPPORTED_PROTOCOL_VERSIONS,
        get_mcp_security_status,
    )

    sec = get_mcp_security_status()
    return 200, {
        "name": "karius-academic-system",
        "title": APP_NAME,
        "version": __version__,
        "transport": "streamable-http",
        "stateless": True,
        "protocolVersion": MCP_PROTOCOL_VERSION,
        "supportedProtocolVersions": list(SUPPORTED_PROTOCOL_VERSIONS),
        "endpoint": "/mcp",
        "security": {
            "activePolicy": sec["active_http_policy"],
            "supportedPolicies": sec["supported_policies"],
            "discoveryMode": sec["discovery_mode"],
            "contentFencing": True,
            "ipiScanner": True,
        },
    }


def _active_http_port(raw_port: Any = None) -> int:
    if raw_port not in (None, ""):
        try:
            p = int(raw_port)
            if 1 <= p <= 65535:
                return p
        except (TypeError, ValueError):
            pass
    try:
        from karius_academic_system.web import android_bridge

        _, cur_port = android_bridge.get_active_server_binding()
        if cur_port:
            return int(cur_port)
    except Exception:
        pass
    return 8765


def _h_mcp_clients(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    from karius_academic_system.ai.mcp_server import get_mcp_client_status

    port = _active_http_port(query.get("port"))
    return 200, get_mcp_client_status(http_port=port)


def _h_mcp_install(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    from karius_academic_system.ai.mcp_server import install_mcp_client

    client = str(body.get("client") or "antigravity").strip()
    transport = str(body.get("transport") or "stdio").strip()
    port = _active_http_port(body.get("port"))
    vault = str(body.get("vault") or "").strip()
    config_path = str(body.get("path") or "").strip() or None
    sync_legacy = bool(body.get("sync_legacy", True))
    force_legacy = bool(body.get("force_legacy", False))
    backup = bool(body.get("backup", True))
    dry_run = bool(body.get("dry_run", False))
    res = install_mcp_client(
        client=client,
        transport=transport,
        http_port=port,
        vault=vault,
        config_path=config_path,
        sync_legacy=sync_legacy,
        force_legacy=force_legacy,
        backup=backup,
        dry_run=dry_run,
    )
    return (200 if res.get("ok") else 400), res


def _h_mcp_uninstall(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    from karius_academic_system.ai.mcp_server import uninstall_mcp_client

    client = str(body.get("client") or "antigravity").strip()
    config_path = str(body.get("path") or "").strip() or None
    include_legacy = bool(body.get("include_legacy", True))
    backup = bool(body.get("backup", True))
    dry_run = bool(body.get("dry_run", False))
    res = uninstall_mcp_client(
        client=client,
        config_path=config_path,
        include_legacy=include_legacy,
        backup=backup,
        dry_run=dry_run,
    )
    return (200 if res.get("ok") else 400), res


def _h_mcp_verify(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    from karius_academic_system.ai.mcp_server import verify_mcp_connection

    transport = str(body.get("transport") or "stdio").strip().lower()
    if transport not in {"stdio", "http", "both"}:
        return 400, {"ok": False, "detail": f"Transport không hỗ trợ: `{transport}` (dùng stdio, http hoặc both)."}
    port = _active_http_port(body.get("port"))
    return 200, verify_mcp_connection(transport=transport, http_port=port)


def _h_mcp_audit(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    from karius_academic_system.ai.mcp_server import list_mcp_audit_log

    raw_lim = query.get("limit") or "100"
    try:
        limit = max(1, min(1000, int(raw_lim)))
    except ValueError:
        limit = 100
    decision = str(query.get("decision") or "").strip()
    method = str(query.get("method") or "").strip()
    ipi_only = str(query.get("ipi_only") or "").strip().lower() in {"1", "true", "yes"}
    return 200, list_mcp_audit_log(limit=limit, decision=decision, ipi_only=ipi_only, method=method)


def _h_mcp_security(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    from karius_academic_system.ai.mcp_server import get_mcp_security_status

    return 200, get_mcp_security_status()


def handle_upload(read: Callable[[int], bytes], content_type: str, content_length: int) -> Tuple[int, Any]:
    """Nhận tệp `multipart/form-data` vào `<data_dir>/inbox/` (dùng chung cho cả hai engine)."""
    dest = sc.data_dir() / "inbox"
    try:
        res = receive_multipart(read, content_type, content_length, dest)
    except UploadError as exc:
        return exc.status, {"ok": False, "code": exc.code, "detail": exc.detail}
    return 201, {"ok": True, "inbox": str(dest), **res}


def handle_ai_chat_stream(body: Dict[str, Any]) -> Iterator[bytes]:
    """Luồng SSE token cho Chatbot AI v2 (`/api/ai/chat/stream`), dùng chung cho cả stdlib-http và FastAPI."""
    from karius_academic_system.ai.bridge import _sse_frame, stream_chat_with_agent

    message = str(body.get("message") or "").strip()
    if not message:
        yield _sse_frame("error", {"detail": "Vui lòng nhập nội dung câu hỏi cho Trợ Lý AI."})
        return
    history = body.get("history") if isinstance(body.get("history"), list) else None
    scope = body.get("scope") if isinstance(body.get("scope"), dict) else None
    conv_id = str(body.get("conversation_id") or "").strip() or None
    persist = bool(body.get("persist", True))
    use_rag = bool(body.get("use_rag", True))
    try:
        yield from stream_chat_with_agent(
            message,
            history=history,
            conversation_id=conv_id,
            scope=scope,
            persist=persist,
            use_rag=use_rag,
        )
    except Exception as exc:
        yield _sse_frame("error", {"detail": str(exc)})


def handle_upload_to(
    dest_rel_path: str,
    read: Callable[[int], bytes],
    content_type: str,
    content_length: int,
) -> Tuple[int, Any]:
    """Tải tệp kéo-thả trực tiếp vào thư mục đang duyệt trong Explorer v2."""
    from karius_academic_system.ops.explorer_ops import upload_to_folder

    return upload_to_folder(dest_rel_path, read, content_type, content_length)


def handle_thumb(query: Dict[str, str]) -> Tuple[int, bytes, str]:
    from karius_academic_system.web.routes_academic import handle_thumb_binary

    return handle_thumb_binary(query)


def handle_lan_file_get(query: Dict[str, str]) -> Tuple[int, bytes, str]:
    from karius_academic_system.web.routes_sync import handle_lan_file_get as _get

    return _get(query)


def handle_lan_file_put(query: Dict[str, str], raw_bytes: bytes) -> Tuple[int, Any]:
    from karius_academic_system.web.routes_sync import handle_lan_file_put as _put

    return _put(query, raw_bytes)


def handle_mcp_streamable_http(
    payload: Any,
    protocol_header: str = "",
    *,
    discovery_mode: Optional[str] = None,
) -> Tuple[int, Any, Dict[str, str]]:
    """Điểm xử lý Stateless Streamable HTTP chuẩn MCP 2026-07-28 cho `/mcp` (dùng chung cho cả hai engine)."""
    from karius_academic_system.ai.mcp_server import handle_mcp_http

    # Chính sách năng lực (`policy`) luôn do phía máy chủ kiểm soát (Secure-by-Default `read_only` hoặc `KAS_MCP_POLICY`);
    # chỉ cho phép máy khách tùy chọn chế độ khám phá phân tầng (`progressive` | `flat`) nhằm giảm token ngữ cảnh.
    return handle_mcp_http(payload, protocol_header=protocol_header, discovery_mode=discovery_mode or None)


def _h_ai_fcc_status(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    from karius_academic_system.ai.bridge import load_ai_config
    from karius_academic_system.ai.fcc import probe_fcc_server

    cfg = load_ai_config()
    req_url = str(query.get("base_url") or query.get("url") or "").strip()
    eff_url = req_url or (cfg.base_url if cfg.provider == "free_claude_code" else "")
    eff_key = str(query.get("api_key") or "").strip() or (cfg.api_key if cfg.provider == "free_claude_code" else "")
    probe = probe_fcc_server(eff_url, api_key=eff_key)
    return 200, {
        "ok": True,
        "kas_connected_to_fcc": cfg.provider == "free_claude_code",
        "kas_config": cfg.masked_dict(),
        "fcc": probe,
    }


def _h_ai_fcc_connect(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    from karius_academic_system.ai.fcc import connect_fcc_to_kas

    b = body if isinstance(body, dict) else {}
    res = connect_fcc_to_kas(
        str(b.get("base_url") or b.get("url") or ""),
        model=str(b.get("model") or ""),
        api_key=(str(b["api_key"]) if "api_key" in b and b["api_key"] is not None else None),
        auto_detect_model=bool(b.get("auto_detect_model", True)),
        clear_api_key=bool(b.get("clear_api_key", False)),
        kas_http_port=int(b.get("port") or 8765),
    )
    return 200, res


def _h_ai_fcc_antigravity(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    from karius_academic_system.ai.bridge import load_ai_config
    from karius_academic_system.ai.fcc import generate_antigravity_fcc_bundle

    cfg = load_ai_config()
    req_url = str(query.get("base_url") or query.get("url") or "").strip()
    eff_url = req_url or (cfg.base_url if cfg.provider == "free_claude_code" else "")
    port = int(query.get("port") or 8765)
    transport = str(query.get("transport") or "stdio").strip().lower()
    bundle = generate_antigravity_fcc_bundle(
        eff_url,
        fcc_token=cfg.api_key if cfg.provider == "free_claude_code" else "",
        kas_http_port=port,
        transport=transport,
        model=cfg.model if cfg.provider == "free_claude_code" else "",
    )
    return 200, {"ok": True, "bundle": bundle}


def _h_plugins_list(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    from karius_academic_system.core.plugins import get_plugin_registry, plugins_dir

    reg = get_plugin_registry()
    items = reg.list_plugins()
    return 200, {"ok": True, "plugins_dir": str(plugins_dir()), "count": len(items), "plugins": items}


def _h_plugins_reload(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    from karius_academic_system.core.plugins import get_plugin_registry

    items = get_plugin_registry().discover(force=True)
    return 200, {"ok": True, "count": len(items), "plugins": items}


def _h_plugins_toggle(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    from karius_academic_system.core.plugins import get_plugin_registry

    name = str(params.get("name") or "").strip()
    enabled = bool(body.get("enabled", True))
    res = get_plugin_registry().set_enabled(name, enabled)
    return (200 if res.get("ok") else 404), res


from karius_academic_system.web.routes_academic import build_academic_routes as _build_academic_routes
from karius_academic_system.web.routes_brain import build_brain_routes as _build_brain_routes
from karius_academic_system.web.routes_brain_pro import build_brain_pro_routes as _build_brain_pro_routes
from karius_academic_system.web.routes_file_studio import build_file_studio_routes as _build_file_studio_routes
from karius_academic_system.web.routes_naming import build_naming_routes as _build_naming_routes
from karius_academic_system.web.routes_studio import build_studio_routes as _build_studio_routes
from karius_academic_system.web.routes_sync import build_sync_routes as _build_sync_routes
from karius_academic_system.web.routes_terminal import build_terminal_routes as _build_terminal_routes

ROUTES: List[Route] = [
    Route("GET", "/api/routes", _h_routes, summary="Danh sách tuyến v2 (khai báo một lần, dùng cho cả hai engine)"),
    Route("GET", "/api/jobs", _h_jobs_list, summary="Danh sách tác vụ nền"),
    Route("POST", "/api/jobs/run", _h_jobs_run, summary="Chạy tác vụ nền theo loại"),
    Route("GET", "/api/jobs/{job_id}", _h_jobs_get, summary="Chi tiết tác vụ (tiến độ, nhật ký, kết quả)"),
    Route("POST", "/api/jobs/{job_id}/cancel", _h_jobs_cancel, summary="Huỷ tác vụ"),
    Route("GET", "/api/vaults/contexts", _h_vault_contexts, summary="Ngữ cảnh mọi kho đã đăng ký"),
    Route("GET", "/api/events", None, stream="sse", summary="Luồng sự kiện SSE (tiến độ tác vụ thời gian thực)"),
    Route("POST", "/api/upload", None, stream="upload", summary="Tải lên multipart/form-data vào hộp thư đến"),
    # Hybrid RAG, Study Studio, Conversations, Annotations & MCP 2026-07-28 (v2.1.0)
    Route("GET", "/api/rag/status", _h_rag_status, summary="Trạng thái Hybrid RAG, FTS5, sqlite-vec & động cơ v2.1"),
    Route("POST", "/api/rag/search", _h_rag_search, summary="Tìm kiếm lai BM25 + Vector KNN (RRF k=60)"),
    Route("POST", "/api/rag/index", _h_rag_index, summary="Lập chỉ mục vector embeddings trong SQLite"),
    Route("GET", "/api/rag/related", _h_rag_related, summary="Tài liệu liên quan (See Also) cho tài liệu đang xem"),
    Route("GET", "/api/ai/conversations", _h_ai_conv_list, summary="Danh sách lịch sử hội thoại AI trong SQLite"),
    Route("GET", "/api/ai/conversations/{conv_id}", _h_ai_conv_get, summary="Chi tiết hội thoại AI kèm trích dẫn"),
    Route("DELETE", "/api/ai/conversations/{conv_id}", _h_ai_conv_delete, summary="Xoá một hội thoại AI"),
    Route("POST", "/api/ai/chat/stream", None, stream="ai_sse", summary="Chatbot AI v2 phát token trực tiếp qua SSE"),
    Route("GET", "/api/ai/fcc/status", _h_ai_fcc_status, summary="Thăm dò máy chủ Free Claude Code (FCC) & danh sách model"),
    Route("POST", "/api/ai/fcc/connect", _h_ai_fcc_connect, summary="Kết nối nhanh Free Claude Code (FCC) vào KAS"),
    Route("GET", "/api/ai/fcc/antigravity", _h_ai_fcc_antigravity, summary="Sinh cấu hình hợp nhất Antigravity (`fcc-agy`) + FCC + KAS MCP"),
    Route("POST", "/api/study/generate", _h_study_generate, summary="Study Studio 1 chạm (summary/matrix/mindmap/flashcards)"),
    Route("GET", "/api/annotations", _h_annotations_list, summary="Danh sách highlight/ghi chú của tài liệu"),
    Route("POST", "/api/annotations", _h_annotations_upsert, summary="Thêm hoặc cập nhật highlight/ghi chú"),
    Route("DELETE", "/api/annotations/{ann_id}", _h_annotations_delete, summary="Xoá highlight/ghi chú"),
    Route("POST", "/api/ocr/pdfa", _h_ocr_pdfa, summary="Chuyển PDF scan sang PDF/A tìm kiếm được qua OCRmyPDF"),
    Route("POST", "/api/media/transcribe", _h_media_transcribe, summary="Phiên âm bài giảng audio/video qua faster-whisper"),
    Route("GET", "/mcp", _h_mcp_info, summary="Thông tin máy chủ MCP 2026-07-28 Stateless Streamable HTTP"),
    Route("POST", "/mcp", None, stream="mcp", summary="Điểm cuối MCP 2026-07-28 Stateless Streamable HTTP"),
    Route("DELETE", "/mcp", lambda p, q, b: (204, {"ok": True}), summary="Kết thúc phiên MCP Stateless Streamable HTTP"),
    Route("GET", "/api/mcp/clients", _h_mcp_clients, summary="Trạng thái cấu hình MCP trên Antigravity, Cursor và Claude Desktop"),
    Route("POST", "/api/mcp/install", _h_mcp_install, summary="Tự động ghi/gộp cấu hình KAS MCP vào Antigravity / Cursor / Claude"),
    Route("POST", "/api/mcp/uninstall", _h_mcp_uninstall, summary="Gỡ cấu hình KAS MCP khỏi Antigravity / Cursor / Claude"),
    Route("POST", "/api/mcp/verify", _h_mcp_verify, summary="Kiểm chứng bắt tay MCP 2026-07-28 (stdio / Streamable HTTP)"),
    Route("GET", "/api/mcp/audit", _h_mcp_audit, summary="Truy vấn nhật ký kiểm toán bất biến mcp_audit_log (ADR-02)"),
    Route("GET", "/api/mcp/security", _h_mcp_security, summary="Tổng quan phòng thủ 3 lớp MCP (Policy, Progressive Discovery & IPI Audit)"),
    # Không gian Học thuật v2.2.0 (Explorer đọc-ghi, Reader/Notes, Citations, Tags/Bases, Smart Rules)
    *_build_academic_routes(Route),
    # Đồng bộ 2 Chiều, Đa Kho Đám mây & Android APK v2 (v2.3.0)
    *_build_sync_routes(Route),
    # Hệ sinh thái Plugin v2.4.0 (`importlib.metadata.entry_points(group="kas.plugins")`)
    Route("GET", "/api/plugins", _h_plugins_list, summary="Danh sách plugin KAS đã khám phá"),
    Route("POST", "/api/plugins/reload", _h_plugins_reload, summary="Quét lại entry points & thư mục plugin"),
    Route("POST", "/api/plugins/{name}/toggle", _h_plugins_toggle, summary="Bật hoặc tắt một plugin KAS"),
    # KAS Digitizer Studio (OCR, HTR, Gỡ băng ghi âm, Phân tích Ảnh/Video & Xây dựng Word/PDF/PPTX)
    *_build_studio_routes(Route),
    # Hệ thống Đặt tên Danh mục V8, Chuẩn Quốc tế & Pipeline AI
    *_build_naming_routes(Route),
    # Terminal Emulator & Interactive Shell tích hợp (v2.5.0)
    *_build_terminal_routes(Route),
    # Second Brain & Mạng lưới Liên kết Tri thức kiểu Obsidian (v2.6.0 & v2.7.0)
    *_build_brain_routes(Route),
    *_build_brain_pro_routes(Route),
    # KAS File Studio — Đọc & Chỉnh sửa Tệp Toàn diện Đa định dạng (v2.8.0)
    *_build_file_studio_routes(Route),
]


def match(method: str, path: str) -> Optional[Tuple[Route, Dict[str, str]]]:
    for r in ROUTES:
        if r.method != method.upper():
            continue
        m = r.regex.match(path)
        if m:
            return r, m.groupdict()
    return None


def dispatch(
    route: Route, params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]
) -> Tuple[int, Any]:
    if route.handler is None:
        raise RuntimeError(f"Tuyến truyền dòng `{route.template}` phải được engine xử lý trực tiếp.")
    return route.handler(params, query, body)


def event_bus() -> Any:
    return get_event_bus()

"""Bảng định tuyến khai báo dùng chung cho cả hai máy chủ web (stdlib-http & FastAPI) — KAS v2.0.0.

Mỗi tuyến được khai báo MỘT lần (`Route`) và được cả hai engine gắn vào, bảo đảm tương đương 100% về đường dẫn,
xác thực, CSRF và tiêu đề bảo mật. Các tuyến cũ trong `web/app.py` sẽ được chuyển dần sang đây.

Handler có chữ ký `(params, query, body) -> (status_code, payload)`; riêng các tuyến truyền dòng (`stream="sse"`,
`stream="upload"`) được engine xử lý bằng các tiện ích trong `web/streaming.py`.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Tuple

from karius_academic_system import core as sc
from karius_academic_system.core.job_queue import JobContext, get_event_bus, get_job_queue
from karius_academic_system.web.streaming import UploadError, receive_multipart

Handler = Callable[[Dict[str, str], Dict[str, str], Dict[str, Any]], Tuple[int, Any]]


@dataclass(frozen=True)
class Route:
    method: str
    template: str  # ví dụ `/api/jobs/{job_id}`
    handler: Optional[Handler] = None
    stream: str = ""  # "" | "sse" | "upload"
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


register_job_kind("index-content", "Nạp văn bản vào chỉ mục toàn văn", _job_index_content)


# -- Handlers ----------------------------------------------------------------------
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
    job_params = body.get("params") if isinstance(body.get("params"), dict) else {}
    job = get_job_queue().submit(kind, lambda ctx: fn(ctx, job_params), title=title, params=job_params)
    return 202, job


def _h_vault_contexts(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    from karius_academic_system.core.context import VaultContext

    active = VaultContext.active()
    return 200, {"active": active.slug, "vaults": [c.to_dict() for c in VaultContext.all()]}


def handle_upload(read: Callable[[int], bytes], content_type: str, content_length: int) -> Tuple[int, Any]:
    """Nhận tệp `multipart/form-data` vào `<data_dir>/inbox/` (dùng chung cho cả hai engine)."""
    dest = sc.data_dir() / "inbox"
    try:
        res = receive_multipart(read, content_type, content_length, dest)
    except UploadError as exc:
        return exc.status, {"ok": False, "code": exc.code, "detail": exc.detail}
    return 201, {"ok": True, "inbox": str(dest), **res}


ROUTES: List[Route] = [
    Route("GET", "/api/routes", _h_routes, summary="Danh sách tuyến v2 (khai báo một lần, dùng cho cả hai engine)"),
    Route("GET", "/api/jobs", _h_jobs_list, summary="Danh sách tác vụ nền"),
    Route("POST", "/api/jobs/run", _h_jobs_run, summary="Chạy tác vụ nền theo loại"),
    Route("GET", "/api/jobs/{job_id}", _h_jobs_get, summary="Chi tiết tác vụ (tiến độ, nhật ký, kết quả)"),
    Route("POST", "/api/jobs/{job_id}/cancel", _h_jobs_cancel, summary="Huỷ tác vụ"),
    Route("GET", "/api/vaults/contexts", _h_vault_contexts, summary="Ngữ cảnh mọi kho đã đăng ký"),
    Route("GET", "/api/events", None, stream="sse", summary="Luồng sự kiện SSE (tiến độ tác vụ thời gian thực)"),
    Route("POST", "/api/upload", None, stream="upload", summary="Tải lên multipart/form-data vào hộp thư đến"),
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

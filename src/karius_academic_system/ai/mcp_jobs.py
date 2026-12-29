"""Trình thực thi tác vụ bất đồng bộ có checkpoint nguyên tử `.kas_jobs/` và luồng tiến độ MCP `2026-07-28`."""

from __future__ import annotations

import contextlib
import contextvars
import json
import os
import re
import secrets
import tempfile
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Union

_ProgressFn = Callable[[float, Optional[float], str], None]
_MCP_PROGRESS_CALLBACK: contextvars.ContextVar[Optional[_ProgressFn]] = contextvars.ContextVar(
    "kas_mcp_progress_callback", default=None
)
_MCP_PROGRESS_TOKEN: contextvars.ContextVar[Optional[Union[str, int]]] = contextvars.ContextVar(
    "kas_mcp_progress_token", default=None
)

_JOB_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,80}$")
JOB_STATUSES = ("queued", "running", "completed", "failed", "cancelled")


def _utc_iso_now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def build_progress_notification(
    progress_token: Union[str, int],
    progress: float,
    total: Optional[float] = None,
    message: str = "",
) -> Dict[str, Any]:
    """Tạo thông điệp JSON-RPC 2.0 `notifications/progress` chuẩn MCP 2026-07-28."""
    params: Dict[str, Any] = {
        "progressToken": progress_token,
        "progress": float(progress),
    }
    if total is not None:
        params["total"] = float(total)
    if message:
        params["message"] = str(message)
    return {
        "jsonrpc": "2.0",
        "method": "notifications/progress",
        "params": params,
    }


def get_active_progress_token() -> Optional[Union[str, int]]:
    """Trả về `progressToken` đang hoạt động trong ngữ cảnh `tools/call` hiện tại (nếu có)."""
    return _MCP_PROGRESS_TOKEN.get()


def emit_mcp_progress(progress: float, total: Optional[float] = None, message: str = "") -> bool:
    """Phát tiến độ chuẩn MCP `notifications/progress` nếu phiên `tools/call` có `_meta.progressToken`."""
    cb = _MCP_PROGRESS_CALLBACK.get()
    if cb is None:
        return False
    try:
        cb(float(progress), float(total) if total is not None else None, str(message or ""))
        return True
    except Exception:
        return False


class JobCancelledError(RuntimeError):
    """Ngoại lệ nội bộ báo hiệu tác vụ bất đồng bộ đã bị yêu cầu hủy."""


class JobContext:
    """Ngữ cảnh điều khiển checkpoint, tiến độ và hủy an toàn cho tác vụ chạy trong `ResumableLocalJobRunner`."""

    def __init__(
        self,
        runner: "ResumableLocalJobRunner",
        job_id: str,
        cancel_event: threading.Event,
        initial_partial: Optional[Dict[str, Any]] = None,
    ) -> None:
        self._runner = runner
        self.job_id = job_id
        self._cancel_event = cancel_event
        self.partial_result: Dict[str, Any] = dict(initial_partial or {})

    def is_cancelled(self) -> bool:
        if self._cancel_event.is_set():
            return True
        st = self._runner.get_status(self.job_id)
        return bool(st and st.get("cancel_requested"))

    def check_cancelled(self) -> None:
        if self.is_cancelled():
            raise JobCancelledError(f"Job `{self.job_id}` was cancelled.")

    def update(
        self,
        progress: float,
        total: Optional[float] = None,
        message: str = "",
        partial_result: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        if partial_result is not None:
            self.partial_result.update(partial_result)
        emit_mcp_progress(progress, total, message)
        return self._runner.update_checkpoint(
            self.job_id,
            progress=progress,
            total=total,
            message=message,
            partial_result=dict(self.partial_result),
        )


class ResumableLocalJobRunner:
    """Trình thực thi tác vụ bất đồng bộ thuần Python stdlib với checkpoint nguyên tử tại `.kas_jobs/<job_id>.json`."""

    def __init__(self, jobs_dir: Optional[Union[str, Path]] = None) -> None:
        base = jobs_dir if jobs_dir is not None else (os.environ.get("KAS_JOBS_DIR") or ".kas_jobs")
        self.jobs_dir = Path(base).expanduser().resolve()
        self.jobs_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._cancel_events: Dict[str, threading.Event] = {}
        self._threads: Dict[str, threading.Thread] = {}

    def _job_path(self, job_id: str) -> Path:
        clean = str(job_id or "").strip()
        if not _JOB_ID_RE.fullmatch(clean):
            raise ValueError(f"Invalid job_id: `{job_id}`")
        target = (self.jobs_dir / f"{clean}.json").resolve()
        target.relative_to(self.jobs_dir)
        return target

    def _write_state(self, state: Dict[str, Any]) -> Dict[str, Any]:
        path = self._job_path(str(state["job_id"]))
        self.jobs_dir.mkdir(parents=True, exist_ok=True)
        raw = json.dumps(state, ensure_ascii=False, indent=2) + "\n"
        fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(self.jobs_dir))
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(raw)
            os.replace(tmp_name, path)
        except Exception:
            with contextlib.suppress(OSError):
                os.unlink(tmp_name)
            raise
        return state

    def _read_state(self, job_id: str) -> Optional[Dict[str, Any]]:
        try:
            path = self._job_path(job_id)
        except ValueError:
            return None
        if not path.is_file():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else None
        except Exception:
            return None

    def get_status(self, job_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            return self._read_state(job_id)

    def list_jobs(self, *, limit: int = 50) -> List[Dict[str, Any]]:
        with self._lock:
            if not self.jobs_dir.is_dir():
                return []
            items: List[Dict[str, Any]] = []
            for p in self.jobs_dir.glob("*.json"):
                try:
                    data = json.loads(p.read_text(encoding="utf-8"))
                    if isinstance(data, dict) and data.get("job_id"):
                        items.append(data)
                except Exception:
                    continue
            items.sort(key=lambda x: str(x.get("updated_at") or ""), reverse=True)
            return items[: max(1, int(limit))]

    def update_checkpoint(
        self,
        job_id: str,
        *,
        status: Optional[str] = None,
        progress: Optional[float] = None,
        total: Optional[float] = None,
        message: Optional[str] = None,
        partial_result: Optional[Dict[str, Any]] = None,
        result: Any = None,
        set_result: bool = False,
        error: Optional[str] = None,
        cancel_requested: Optional[bool] = None,
    ) -> Dict[str, Any]:
        with self._lock:
            st = self._read_state(job_id)
            if st is None:
                raise KeyError(f"Job not found: `{job_id}`")
            if status is not None and status in JOB_STATUSES:
                st["status"] = status
            if progress is not None:
                st["progress"] = float(progress)
            if total is not None:
                st["total"] = float(total)
            if message is not None:
                st["message"] = str(message)
            if partial_result is not None:
                st["partial_result"] = partial_result
            if set_result:
                st["result"] = result
            if error is not None:
                st["error"] = str(error)
            if cancel_requested is not None:
                st["cancel_requested"] = bool(cancel_requested)
            st["updated_at"] = _utc_iso_now()
            return self._write_state(st)

    def submit(
        self,
        tool_name: str,
        target: Callable[[JobContext], Any],
        *,
        job_id: Optional[str] = None,
        total: float = 100.0,
        metadata: Optional[Dict[str, Any]] = None,
        initial_partial: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        jid = (job_id or f"job_{secrets.token_hex(8)}").strip()
        if not _JOB_ID_RE.fullmatch(jid):
            raise ValueError(f"Invalid job_id: `{jid}`")
        now = _utc_iso_now()
        state: Dict[str, Any] = {
            "job_id": jid,
            "tool_name": str(tool_name),
            "status": "queued",
            "progress": 0.0,
            "total": float(total),
            "message": "Queued",
            "partial_result": dict(initial_partial or {}),
            "result": None,
            "error": "",
            "cancel_requested": False,
            "created_at": now,
            "updated_at": now,
            "metadata": dict(metadata or {}),
        }
        cancel_evt = threading.Event()
        with self._lock:
            self._write_state(state)
            self._cancel_events[jid] = cancel_evt

        ctx = JobContext(self, jid, cancel_evt, initial_partial=state["partial_result"])

        def _worker() -> None:
            try:
                cur = self.get_status(jid)
                if cur and cur.get("cancel_requested"):
                    self.update_checkpoint(jid, status="cancelled", message="Cancelled before start")
                    return
                self.update_checkpoint(jid, status="running", message="Running")
                out = target(ctx)
                if ctx.is_cancelled():
                    self.update_checkpoint(
                        jid,
                        status="cancelled",
                        message="Cancelled",
                        partial_result=dict(ctx.partial_result),
                    )
                    return
                cur_after = self.get_status(jid) or {}
                tot = float(cur_after.get("total", total))
                self.update_checkpoint(
                    jid,
                    status="completed",
                    progress=tot,
                    total=tot,
                    message="Completed",
                    partial_result=dict(ctx.partial_result),
                    result=out,
                    set_result=True,
                    error="",
                )
            except JobCancelledError as exc:
                self.update_checkpoint(
                    jid,
                    status="cancelled",
                    message=str(exc) or "Cancelled",
                    partial_result=dict(ctx.partial_result),
                )
            except Exception as exc:
                self.update_checkpoint(
                    jid,
                    status="failed",
                    message=f"Failed: {exc}",
                    partial_result=dict(ctx.partial_result),
                    error=str(exc),
                )

        th = threading.Thread(target=_worker, name=f"kas-job-{jid}", daemon=True)
        with self._lock:
            self._threads[jid] = th
        th.start()
        return dict(state)

    def resume_job(self, job_id: str, target: Callable[[JobContext], Any]) -> Dict[str, Any]:
        """Khôi phục tác vụ từ tệp checkpoint `.kas_jobs/<job_id>.json` (giữ lại `partial_result` và `metadata`)."""
        prev = self.get_status(job_id)
        if prev is None:
            raise KeyError(f"Job checkpoint not found: `{job_id}`")
        return self.submit(
            str(prev.get("tool_name") or "resumed_job"),
            target,
            job_id=job_id,
            total=float(prev.get("total") or 100.0),
            metadata=dict(prev.get("metadata") or {}),
            initial_partial=dict(prev.get("partial_result") or {}),
        )

    def request_cancel(self, job_id: str) -> Dict[str, Any]:
        with self._lock:
            st = self._read_state(job_id)
            if st is None:
                return {"ok": False, "error": f"Không tìm thấy tác vụ `{job_id}`."}
            evt = self._cancel_events.get(job_id)
            if evt is not None:
                evt.set()
            cur_status = str(st.get("status") or "")
            if cur_status in {"completed", "failed", "cancelled"}:
                return {"ok": True, "already_terminal": True, "job": st}
            new_status = "cancelled" if cur_status == "queued" else cur_status
            updated = self.update_checkpoint(
                job_id,
                status=new_status,
                cancel_requested=True,
                message="Cancel requested",
            )
            return {"ok": True, "already_terminal": False, "job": updated}

    def wait(self, job_id: str, *, timeout: float = 10.0) -> Optional[Dict[str, Any]]:
        with self._lock:
            th = self._threads.get(job_id)
        if th is not None:
            th.join(timeout=timeout)
        return self.get_status(job_id)


_GLOBAL_JOB_RUNNER_LOCK = threading.Lock()
_GLOBAL_JOB_RUNNERS: Dict[str, ResumableLocalJobRunner] = {}


def get_job_runner(jobs_dir: Optional[Union[str, Path]] = None) -> ResumableLocalJobRunner:
    """Trả về `ResumableLocalJobRunner` dùng chung theo thư mục `.kas_jobs`."""
    base = jobs_dir if jobs_dir is not None else (os.environ.get("KAS_JOBS_DIR") or ".kas_jobs")
    resolved = str(Path(base).expanduser().resolve())
    with _GLOBAL_JOB_RUNNER_LOCK:
        runner = _GLOBAL_JOB_RUNNERS.get(resolved)
        if runner is None:
            runner = ResumableLocalJobRunner(resolved)
            _GLOBAL_JOB_RUNNERS[resolved] = runner
        return runner


__all__ = [
    "JOB_STATUSES",
    "JobCancelledError",
    "JobContext",
    "ResumableLocalJobRunner",
    "_JOB_ID_RE",
    "_MCP_PROGRESS_CALLBACK",
    "_MCP_PROGRESS_TOKEN",
    "_ProgressFn",
    "_utc_iso_now",
    "build_progress_notification",
    "emit_mcp_progress",
    "get_active_progress_token",
    "get_job_runner",
]

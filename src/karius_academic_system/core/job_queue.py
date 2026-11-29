"""Hàng đợi tác vụ hợp nhất + bus sự kiện thời gian thực (SSE) cho KAS v2.0.0.

Thay thế dần các từ điển ad-hoc `_TASKS`, `_CONSOLE_JOBS`, `setup_tools`, `updater`: mọi tác vụ nền đều có
trạng thái, tiến độ %, nhật ký, hỗ trợ huỷ và được lưu bền vững trong SQLite (`jobs.db`, WAL). 100% thư viện chuẩn.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
import traceback
import uuid
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable, Deque, Dict, List, Optional

from karius_academic_system.core import config as _cfg

MAX_LOG_LINES = 500

STATUS_QUEUED = "queued"
STATUS_RUNNING = "running"
STATUS_DONE = "done"
STATUS_ERROR = "error"
STATUS_CANCELLED = "cancelled"
STATUS_INTERRUPTED = "interrupted"
FINAL_STATUSES = {STATUS_DONE, STATUS_ERROR, STATUS_CANCELLED, STATUS_INTERRUPTED}


class JobCancelled(Exception):
    """Ném ra bởi `JobContext.check_cancel()` khi người dùng yêu cầu huỷ tác vụ."""


class EventBus:
    """Bus sự kiện trong tiến trình: đánh số thứ tự tăng dần, bộ đệm vòng để phát lại theo `Last-Event-ID`."""

    def __init__(self, capacity: int = 500) -> None:
        self._cond = threading.Condition()
        self._events: Deque[Dict[str, Any]] = deque(maxlen=capacity)
        self._seq = 0
        self.closed = False

    def close(self) -> None:
        """Đánh thức và kết thúc mọi luồng SSE đang chờ (dùng khi tắt máy chủ để không treo tắt máy)."""
        with self._cond:
            self.closed = True
            self._cond.notify_all()

    def reopen(self) -> None:
        with self._cond:
            self.closed = False

    @property
    def last_seq(self) -> int:
        with self._cond:
            return self._seq

    def publish(self, event: str, data: Dict[str, Any]) -> int:
        with self._cond:
            self._seq += 1
            self._events.append({"id": self._seq, "event": event, "data": data, "ts": time.time()})
            self._cond.notify_all()
            return self._seq

    def wait_for(self, after_seq: int, timeout: float = 15.0) -> List[Dict[str, Any]]:
        """Chờ sự kiện có `id > after_seq`; trả về danh sách rỗng khi hết thời gian (để gửi nhịp tim)."""
        deadline = time.monotonic() + timeout
        with self._cond:
            while True:
                fresh = [e for e in self._events if e["id"] > after_seq]
                if fresh:
                    return fresh
                if self.closed:
                    return []
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return []
                self._cond.wait(remaining)


class JobContext:
    """Đối tượng truyền vào hàm tác vụ để báo tiến độ, ghi nhật ký và kiểm tra yêu cầu huỷ."""

    def __init__(self, queue: "JobQueue", job_id: str) -> None:
        self._queue = queue
        self.job_id = job_id

    @property
    def cancelled(self) -> bool:
        return self._queue._is_cancel_requested(self.job_id)

    def check_cancel(self) -> None:
        if self.cancelled:
            raise JobCancelled()

    def progress(self, pct: float, message: str = "") -> None:
        self._queue._update(self.job_id, progress=max(0.0, min(100.0, float(pct))), message=message or None)

    def log(self, line: str) -> None:
        self._queue._append_log(self.job_id, str(line))


_SCHEMA = """
PRAGMA journal_mode = WAL;
CREATE TABLE IF NOT EXISTS jobs (
    job_id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    title TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL,
    progress REAL NOT NULL DEFAULT 0,
    message TEXT NOT NULL DEFAULT '',
    log_json TEXT NOT NULL DEFAULT '[]',
    params_json TEXT NOT NULL DEFAULT '{}',
    result_json TEXT NOT NULL DEFAULT 'null',
    cancel_requested INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL,
    finished_at REAL NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_jobs_created ON jobs(created_at);
"""


class JobQueue:
    """Hàng đợi tác vụ nền bền vững (ThreadPool + SQLite) phát sự kiện tiến độ qua `EventBus`."""

    def __init__(self, db_path: Optional[Path] = None, max_workers: int = 3, bus: Optional[EventBus] = None) -> None:
        self.db_path = Path(db_path) if db_path else _cfg.user_config_dir() / "jobs.db"
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.bus = bus or EventBus()
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.executescript(_SCHEMA)
        # Tác vụ còn dang dở từ lần chạy trước (tiến trình bị tắt) → đánh dấu `interrupted`
        self._conn.execute(
            "UPDATE jobs SET status = ?, message = 'Tiến trình bị gián đoạn', finished_at = ? WHERE status IN (?, ?)",
            (STATUS_INTERRUPTED, time.time(), STATUS_QUEUED, STATUS_RUNNING),
        )
        self._conn.commit()
        self._pool = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="kas-job")

    # -- API công khai ----------------------------------------------------------
    def submit(
        self,
        kind: str,
        fn: Callable[[JobContext], Any],
        *,
        title: str = "",
        params: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        job_id = uuid.uuid4().hex[:16]
        now = time.time()
        with self._lock:
            self._conn.execute(
                "INSERT INTO jobs(job_id, kind, title, status, params_json, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (job_id, kind, title or kind, STATUS_QUEUED, json.dumps(params or {}, ensure_ascii=False), now, now),
            )
            self._conn.commit()
        self._emit(job_id)
        self._pool.submit(self._run, job_id, fn)
        return self.get(job_id) or {}

    def get(self, job_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            row = self._conn.execute("SELECT * FROM jobs WHERE job_id = ?", (job_id,)).fetchone()
        return self._row_to_dict(row) if row else None

    def list(self, limit: int = 50, status: str = "") -> List[Dict[str, Any]]:
        sql = "SELECT * FROM jobs "
        params: List[Any] = []
        if status:
            sql += "WHERE status = ? "
            params.append(status)
        sql += "ORDER BY created_at DESC LIMIT ?"
        params.append(max(1, min(500, int(limit))))
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
        return [self._row_to_dict(r, with_log=False) for r in rows]

    def cancel(self, job_id: str) -> Optional[Dict[str, Any]]:
        job = self.get(job_id)
        if job is None:
            return None
        if job["status"] in FINAL_STATUSES:
            return job
        with self._lock:
            self._conn.execute("UPDATE jobs SET cancel_requested = 1, updated_at = ? WHERE job_id = ?", (time.time(), job_id))
            if job["status"] == STATUS_QUEUED:
                self._conn.execute(
                    "UPDATE jobs SET status = ?, finished_at = ?, message = 'Đã huỷ' WHERE job_id = ?",
                    (STATUS_CANCELLED, time.time(), job_id),
                )
            self._conn.commit()
        self._emit(job_id)
        return self.get(job_id)

    def wait(self, job_id: str, timeout: float = 30.0) -> Optional[Dict[str, Any]]:
        """Chờ tác vụ kết thúc (dùng trong kiểm thử/CLI)."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            job = self.get(job_id)
            if job is None or job["status"] in FINAL_STATUSES:
                return job
            time.sleep(0.02)
        return self.get(job_id)

    def shutdown(self) -> None:
        self._pool.shutdown(wait=False, cancel_futures=True)
        with self._lock:
            self._conn.close()

    # -- Nội bộ -----------------------------------------------------------------
    def _run(self, job_id: str, fn: Callable[[JobContext], Any]) -> None:
        if self._is_cancel_requested(job_id):
            return
        self._update(job_id, status=STATUS_RUNNING, message="Đang chạy…")
        ctx = JobContext(self, job_id)
        try:
            result = fn(ctx)
            if ctx.cancelled:
                self._update(job_id, status=STATUS_CANCELLED, message="Đã huỷ", finished=True)
            else:
                self._update(job_id, status=STATUS_DONE, progress=100.0, message="Hoàn tất", result=result, finished=True)
        except JobCancelled:
            self._update(job_id, status=STATUS_CANCELLED, message="Đã huỷ", finished=True)
        except Exception as exc:  # noqa: BLE001
            self._append_log(job_id, traceback.format_exc(limit=4))
            self._update(job_id, status=STATUS_ERROR, message=f"{type(exc).__name__}: {exc}", finished=True)

    def _is_cancel_requested(self, job_id: str) -> bool:
        with self._lock:
            row = self._conn.execute("SELECT cancel_requested FROM jobs WHERE job_id = ?", (job_id,)).fetchone()
        return bool(row and row["cancel_requested"])

    def _append_log(self, job_id: str, line: str) -> None:
        with self._lock:
            row = self._conn.execute("SELECT log_json FROM jobs WHERE job_id = ?", (job_id,)).fetchone()
            if not row:
                return
            lines = json.loads(row["log_json"])
            lines.append(line)
            self._conn.execute(
                "UPDATE jobs SET log_json = ?, updated_at = ? WHERE job_id = ?",
                (json.dumps(lines[-MAX_LOG_LINES:], ensure_ascii=False), time.time(), job_id),
            )
            self._conn.commit()

    def _update(
        self,
        job_id: str,
        *,
        status: Optional[str] = None,
        progress: Optional[float] = None,
        message: Optional[str] = None,
        result: Any = None,
        finished: bool = False,
    ) -> None:
        sets = ["updated_at = ?"]
        vals: List[Any] = [time.time()]
        if status is not None:
            sets.append("status = ?")
            vals.append(status)
        if progress is not None:
            sets.append("progress = ?")
            vals.append(progress)
        if message is not None:
            sets.append("message = ?")
            vals.append(message)
        if result is not None:
            sets.append("result_json = ?")
            vals.append(json.dumps(result, ensure_ascii=False, default=str))
        if finished:
            sets.append("finished_at = ?")
            vals.append(time.time())
        vals.append(job_id)
        with self._lock:
            self._conn.execute(f"UPDATE jobs SET {', '.join(sets)} WHERE job_id = ?", vals)
            self._conn.commit()
            # Phát sự kiện ngay trong khoá (RLock) để trạng thái DB và sự kiện SSE luôn
            # nhất quán: không ai đọc được trạng thái cuối trước khi sự kiện tương ứng lên bus.
            self._emit(job_id)

    def _emit(self, job_id: str) -> None:
        job = self.get(job_id)
        if job:
            self.bus.publish("job", {k: job[k] for k in ("job_id", "kind", "title", "status", "progress", "message")})

    @staticmethod
    def _row_to_dict(row: sqlite3.Row, with_log: bool = True) -> Dict[str, Any]:
        d: Dict[str, Any] = {
            "job_id": row["job_id"],
            "kind": row["kind"],
            "title": row["title"],
            "status": row["status"],
            "progress": round(float(row["progress"]), 1),
            "message": row["message"],
            "cancel_requested": bool(row["cancel_requested"]),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "finished_at": row["finished_at"],
            "finished": row["status"] in FINAL_STATUSES,
        }
        if with_log:
            d["log"] = json.loads(row["log_json"])
            d["params"] = json.loads(row["params_json"])
            d["result"] = json.loads(row["result_json"])
        return d


_QUEUE: Optional[JobQueue] = None
_QUEUE_LOCK = threading.Lock()
_BUS = EventBus()


def get_event_bus() -> EventBus:
    """Bus sự kiện toàn cục dùng chung cho cả hai máy chủ web (stdlib-http & FastAPI)."""
    return _BUS


def get_job_queue() -> JobQueue:
    """Hàng đợi tác vụ toàn cục (khởi tạo lười, gắn với bus sự kiện toàn cục)."""
    global _QUEUE
    with _QUEUE_LOCK:
        want = _cfg.user_config_dir() / "jobs.db"
        if _QUEUE is None or _QUEUE.db_path != want or not want.exists():
            if _QUEUE is not None:
                try:
                    _QUEUE.shutdown()
                except Exception:
                    pass
            _QUEUE = JobQueue(bus=_BUS)
        return _QUEUE


def reset_job_queue() -> None:
    """Đóng và bỏ hàng đợi toàn cục (dùng khi đổi thư mục cấu hình trong kiểm thử)."""
    global _QUEUE
    with _QUEUE_LOCK:
        if _QUEUE is not None:
            try:
                _QUEUE.shutdown()
            except Exception:
                pass
            _QUEUE = None


__all__ = [
    "EventBus",
    "FINAL_STATUSES",
    "JobCancelled",
    "JobContext",
    "JobQueue",
    "get_event_bus",
    "get_job_queue",
    "reset_job_queue",
]

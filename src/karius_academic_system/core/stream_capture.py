"""Bộ bắt đầu ra `stdout`/`stderr` an toàn đa luồng (thread-local) cho Web Console & tác vụ nền KAS."""

from __future__ import annotations

import contextlib
import io
import sys
import threading
from typing import Iterator, List, TextIO

_INIT_LOCK = threading.Lock()
_THREAD_LOCAL = threading.local()
_INSTALLED = False


class _ThreadRoutingStream:
    """Proxy bọc `sys.stdout`/`sys.stderr` để chỉ chuyển hướng luồng đang bật `capture_thread_output`."""

    def __init__(self, fallback: TextIO, channel: str) -> None:
        self._fallback = fallback
        self._channel = channel

    def _active_target(self) -> TextIO:
        stack: List[TextIO] | None = getattr(_THREAD_LOCAL, self._channel, None)
        if stack:
            return stack[-1]
        return self._fallback

    def write(self, data: str) -> int:
        return self._active_target().write(data)

    def writelines(self, lines) -> None:  # type: ignore[override]
        self._active_target().writelines(lines)

    def flush(self) -> None:
        self._active_target().flush()

    def isatty(self) -> bool:
        target = self._active_target()
        return bool(getattr(target, "isatty", lambda: False)())

    @property
    def encoding(self) -> str:
        return str(getattr(self._active_target(), "encoding", None) or getattr(self._fallback, "encoding", "utf-8"))

    @property
    def errors(self) -> str | None:
        return getattr(self._active_target(), "errors", getattr(self._fallback, "errors", None))

    def fileno(self) -> int:
        return self._active_target().fileno()

    def __getattr__(self, name: str):
        return getattr(self._active_target(), name)


def _ensure_installed() -> None:
    global _INSTALLED
    if _INSTALLED and isinstance(sys.stdout, _ThreadRoutingStream) and isinstance(sys.stderr, _ThreadRoutingStream):
        return
    with _INIT_LOCK:
        if not isinstance(sys.stdout, _ThreadRoutingStream):
            sys.stdout = _ThreadRoutingStream(sys.stdout, "stdout_stack")  # type: ignore[assignment]
        if not isinstance(sys.stderr, _ThreadRoutingStream):
            sys.stderr = _ThreadRoutingStream(sys.stderr, "stderr_stack")  # type: ignore[assignment]
        _INSTALLED = True


@contextlib.contextmanager
def capture_thread_output(buffer: io.StringIO) -> Iterator[io.StringIO]:
    """Chuyển hướng `stdout` & `stderr` riêng cho luồng hiện tại mà không ảnh hưởng luồng khác."""
    _ensure_installed()
    out_stack: List[TextIO] = getattr(_THREAD_LOCAL, "stdout_stack", None) or []
    err_stack: List[TextIO] = getattr(_THREAD_LOCAL, "stderr_stack", None) or []
    _THREAD_LOCAL.stdout_stack = out_stack
    _THREAD_LOCAL.stderr_stack = err_stack
    out_stack.append(buffer)
    err_stack.append(buffer)
    try:
        yield buffer
    finally:
        if out_stack:
            out_stack.pop()
        if err_stack:
            err_stack.pop()

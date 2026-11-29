"""Tiện ích truyền dòng dùng chung cho cả hai máy chủ web: tải lên `multipart/form-data` và Server-Sent Events.

Thuần thư viện chuẩn (không cần `python-multipart`), nên hoạt động cả với `kas ui --stdlib` trên Windows SAC.
Tệp được ghi trực tiếp xuống đĩa theo từng khối — không giữ toàn bộ tệp lớn trong RAM.
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, List, Optional

from karius_academic_system.core.job_queue import EventBus

DEFAULT_MAX_UPLOAD_BYTES = 1024 * 1024 * 1024  # 1 GiB
CHUNK = 64 * 1024
_RESERVED_WIN = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}


class UploadError(Exception):
    def __init__(self, status: int, code: str, detail: str) -> None:
        super().__init__(detail)
        self.status = status
        self.code = code
        self.detail = detail


def safe_upload_name(name: str, fallback: str = "tep-tai-len") -> str:
    """Làm sạch tên tệp tải lên: bỏ đường dẫn, ký tự điều khiển/cấm trên Windows, tên thiết bị đặc biệt; giới hạn độ dài."""
    base = unicodedata.normalize("NFC", (name or "").replace("\\", "/").split("/")[-1])
    base = re.sub(r'[\x00-\x1f<>:"|?*]', "_", base).strip(" .")
    if not base or base in {".", ".."}:
        base = fallback
    stem, dot, ext = base.rpartition(".")
    if dot and stem.upper() in _RESERVED_WIN or (not dot and base.upper() in _RESERVED_WIN):
        base = "_" + base
    if len(base) > 180:
        stem2, dot2, ext2 = base.rpartition(".")
        base = (stem2[: 170 - len(ext2)] + "." + ext2) if dot2 and len(ext2) <= 10 else base[:180]
    return base


def unique_path(directory: Path, name: str) -> Path:
    target = directory / name
    if not target.exists():
        return target
    stem, dot, ext = name.rpartition(".")
    if not dot:
        stem, ext = name, ""
    for i in range(1, 10_000):
        cand = directory / (f"{stem} ({i}).{ext}" if ext else f"{stem} ({i})")
        if not cand.exists():
            return cand
    raise UploadError(409, "name_conflict", "Không tạo được tên tệp duy nhất.")


def _boundary_of(content_type: str) -> bytes:
    m = re.search(r'boundary=(?:"([^"]+)"|([^;\s]+))', content_type or "", re.I)
    if not m or "multipart/form-data" not in (content_type or "").lower():
        raise UploadError(415, "not_multipart", "Yêu cầu phải là multipart/form-data có boundary.")
    return (m.group(1) or m.group(2)).encode("latin-1")


def receive_multipart(
    read: Callable[[int], bytes],
    content_type: str,
    content_length: int,
    dest_dir: Path,
    max_bytes: int = DEFAULT_MAX_UPLOAD_BYTES,
) -> Dict[str, Any]:
    """
    Nhận `multipart/form-data` theo luồng. `read(n)` trả về tối đa n byte (b"" khi hết).
    Trả về `{"files": [{field, filename, saved_as, path, size, sha256}], "fields": {tên: giá trị}}`.
    """
    if content_length <= 0:
        raise UploadError(411, "length_required", "Thiếu Content-Length.")
    if content_length > max_bytes:
        raise UploadError(413, "too_large", f"Tệp vượt quá giới hạn {max_bytes // (1024 * 1024)} MiB.")
    boundary = _boundary_of(content_type)
    first = b"--" + boundary
    delim = b"\r\n--" + boundary
    dest_dir.mkdir(parents=True, exist_ok=True)

    files: List[Dict[str, Any]] = []
    fields: Dict[str, str] = {}
    saved_paths: List[Path] = []

    buf = bytearray()
    remaining = content_length
    state = "preamble"
    cur: Optional[Dict[str, Any]] = None
    fh = None
    sha = None
    size = 0
    field_buf = bytearray()

    def feed_more() -> bool:
        nonlocal remaining
        if remaining <= 0:
            return False
        chunk = read(min(CHUNK, remaining))
        if not chunk:
            remaining = 0
            return False
        remaining -= len(chunk)
        buf.extend(chunk)
        return True

    def close_part() -> None:
        nonlocal fh, sha, size, cur, field_buf
        if cur is None:
            return
        if fh is not None:
            fh.close()
            files.append(
                {
                    "field": cur["name"],
                    "filename": cur["filename"],
                    "saved_as": cur["path"].name,
                    "path": str(cur["path"]),
                    "size": size,
                    "sha256": sha.hexdigest() if sha else "",
                }
            )
        else:
            fields[cur["name"]] = field_buf.decode("utf-8", errors="replace")
        fh, sha, cur, size, field_buf = None, None, None, 0, bytearray()

    try:
        while True:
            if state == "preamble":
                idx = buf.find(first)
                if idx < 0:
                    del buf[: max(0, len(buf) - len(first))]
                    if not feed_more():
                        raise UploadError(400, "bad_multipart", "Không tìm thấy boundary.")
                    continue
                del buf[: idx + len(first)]
                state = "after_boundary"
            elif state == "after_boundary":
                while len(buf) < 2 and feed_more():
                    pass
                if buf[:2] == b"--":
                    break
                if buf[:2] != b"\r\n":
                    raise UploadError(400, "bad_multipart", "Boundary không hợp lệ.")
                del buf[:2]
                state = "headers"
            elif state == "headers":
                idx = buf.find(b"\r\n\r\n")
                if idx < 0:
                    if len(buf) > 16 * 1024:
                        raise UploadError(400, "bad_multipart", "Tiêu đề phần quá lớn.")
                    if not feed_more():
                        raise UploadError(400, "bad_multipart", "Thiếu phần tiêu đề.")
                    continue
                head = bytes(buf[:idx]).decode("utf-8", errors="replace")
                del buf[: idx + 4]
                disp = re.search(r"content-disposition:\s*([^\r\n]+)", head, re.I)
                if not disp:
                    raise UploadError(400, "bad_multipart", "Thiếu Content-Disposition.")
                name_m = re.search(r'\bname="([^"]*)"', disp.group(1))
                file_m = re.search(r'\bfilename="([^"]*)"', disp.group(1))
                cur = {"name": name_m.group(1) if name_m else "", "filename": file_m.group(1) if file_m else None}
                if cur["filename"] is not None:
                    safe = safe_upload_name(cur["filename"])
                    cur["path"] = unique_path(dest_dir, safe)
                    fh = open(cur["path"], "wb")  # noqa: SIM115
                    saved_paths.append(cur["path"])
                    sha = hashlib.sha256()
                    size = 0
                state = "body"
            elif state == "body":
                idx = buf.find(delim)
                if idx >= 0:
                    data = bytes(buf[:idx])
                    del buf[: idx + len(delim)]
                    _write_part(data, fh, sha, field_buf)
                    size += len(data) if fh is not None else 0
                    close_part()
                    state = "after_boundary"
                    continue
                keep = len(delim) - 1
                if len(buf) > keep:
                    data = bytes(buf[: len(buf) - keep])
                    del buf[: len(buf) - keep]
                    _write_part(data, fh, sha, field_buf)
                    size += len(data) if fh is not None else 0
                    if fh is None and len(field_buf) > 1024 * 1024:
                        raise UploadError(413, "field_too_large", "Trường văn bản quá lớn.")
                if not feed_more():
                    raise UploadError(400, "bad_multipart", "Dữ liệu bị cắt cụt.")
    except BaseException:
        if fh is not None:
            fh.close()
        for p in saved_paths:
            try:
                p.unlink()
            except OSError:
                pass
        raise
    # Đọc nốt phần dư để giữ kết nối HTTP/1.1 hợp lệ
    while remaining > 0:
        extra = read(min(CHUNK, remaining))
        if not extra:
            break
        remaining -= len(extra)
    return {"files": files, "fields": fields}


def _write_part(data: bytes, fh: Any, sha: Any, field_buf: bytearray) -> None:
    if not data:
        return
    if fh is not None:
        fh.write(data)
        if sha is not None:
            sha.update(data)
    else:
        field_buf.extend(data)


def format_sse(event: Dict[str, Any]) -> bytes:
    import json

    payload = json.dumps(event["data"], ensure_ascii=False)
    return f"id: {event['id']}\nevent: {event['event']}\ndata: {payload}\n\n".encode("utf-8")


def sse_stream(
    bus: EventBus,
    last_event_id: Optional[int] = None,
    heartbeat: float = 15.0,
    should_stop: Optional[Callable[[], bool]] = None,
    max_idle_beats: Optional[int] = None,
) -> Iterator[bytes]:
    """Sinh luồng byte SSE (`last_event_id=None` → chỉ sự kiện mới): sự kiện bus + nhịp tim `: ping` định kỳ. Dừng khi `should_stop()` hoặc hết `max_idle_beats`."""
    yield b"retry: 3000\n: connected\n\n"
    # Kết nối mới (không có Last-Event-ID) chỉ nhận sự kiện từ thời điểm hiện tại; kết nối lại sẽ được phát bù.
    cursor = bus.last_seq if last_event_id is None else max(0, int(last_event_id))
    idle = 0
    while not (should_stop and should_stop()) and not bus.closed:
        events = bus.wait_for(cursor, timeout=heartbeat)
        if not events:
            if bus.closed:
                return
            idle += 1
            yield b": ping\n\n"
            if max_idle_beats is not None and idle >= max_idle_beats:
                return
            continue
        idle = 0
        for ev in events:
            cursor = ev["id"]
            yield format_sse(ev)

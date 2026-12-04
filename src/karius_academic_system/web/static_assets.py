"""Phục vụ tệp tĩnh PWA (`web/static/`), phân tích `Range` byte-stream & tiêu đề tệp thô an toàn."""

from __future__ import annotations

import urllib.parse
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from karius_academic_system import APP_NAME, APP_SHORT, __version__

STATIC_DIR = Path(__file__).resolve().parent / "static"

STATIC_MIME_TYPES: Dict[str, str] = {
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".ico": "image/x-icon",
    ".json": "application/json; charset=utf-8",
    ".webmanifest": "application/manifest+json; charset=utf-8",
}


def render_index_html() -> str:
    html_path = STATIC_DIR / "index.html"
    if not html_path.exists():
        return f"<h1>{APP_NAME} ({APP_SHORT}) v{__version__}</h1><p>Missing static/index.html</p>"
    return html_path.read_text(encoding="utf-8")


def read_static_asset(rel_name: str) -> Optional[Tuple[bytes, str]]:
    """Đọc tệp tĩnh an toàn trong `web/static/` (chống path traversal tuyệt đối)."""
    clean = (rel_name or "").lstrip("/")
    if not clean or ".." in clean or "\\" in clean:
        return None
    try:
        base = STATIC_DIR.resolve()
        target = (base / clean).resolve()
        target.relative_to(base)  # chặn thoát khỏi thư mục static (symlink/`..`); cho phép thư mục con như `js/`
        if not target.is_file():
            return None
        mime = STATIC_MIME_TYPES.get(target.suffix.lower())
        if not mime:
            return None
        return target.read_bytes(), mime
    except (OSError, ValueError):
        return None


def parse_byte_range(range_header: str, total_size: int) -> Optional[Tuple[int, int]]:
    """Phân tích tiêu đề HTTP `Range: bytes=start-end` phục vụ phát audio/video/PDF mượt."""
    if not range_header or total_size <= 0:
        return None
    raw = range_header.strip()
    if not raw.lower().startswith("bytes="):
        return None
    spec = raw[6:].split(",", 1)[0].strip()
    if "-" not in spec:
        return None
    s_part, e_part = spec.split("-", 1)
    try:
        if not s_part:
            length = int(e_part)
            if length <= 0:
                return None
            start = max(0, total_size - length)
            end = total_size - 1
        else:
            start = int(s_part)
            end = int(e_part) if e_part else (total_size - 1)
        if start < 0 or start >= total_size or end < start:
            return None
        return start, min(end, total_size - 1)
    except ValueError:
        return None


def safe_raw_headers(filename: str, mime: str) -> List[Tuple[str, str]]:
    encoded_name = urllib.parse.quote(filename, safe="")
    hdrs: List[Tuple[str, str]] = [
        ("X-Content-Type-Options", "nosniff"),
        ("Accept-Ranges", "bytes"),
        ("Content-Disposition", f"inline; filename*=UTF-8''{encoded_name}"),
    ]
    if "svg" in mime.lower():
        hdrs.append(("Content-Security-Policy", "sandbox; default-src 'none'"))
    return hdrs


def stream_raw_file_to_stdlib(handler: object, fpath: Path, mime: str, dl_name: str, range_header: str) -> None:
    """Phát trực tiếp tệp cục bộ qua `BaseHTTPRequestHandler` có hỗ trợ `Range` (HTTP 206 Partial Content)."""
    total = fpath.stat().st_size
    hdrs = safe_raw_headers(dl_name, mime)
    rng = parse_byte_range(range_header, total)
    send_response = getattr(handler, "send_response")
    send_header = getattr(handler, "send_header")
    end_headers = getattr(handler, "end_headers")
    wfile = getattr(handler, "wfile")
    if rng is not None:
        start, end = rng
        length = end - start + 1
        send_response(206)
        send_header("Content-Type", mime)
        send_header("Content-Length", str(length))
        send_header("Content-Range", f"bytes {start}-{end}/{total}")
        send_header("Cache-Control", "no-store")
        for hk, hv in hdrs:
            send_header(hk, hv)
        end_headers()
        with fpath.open("rb") as fh:
            fh.seek(start)
            remaining = length
            while remaining > 0:
                chunk = fh.read(min(65536, remaining))
                if not chunk:
                    break
                wfile.write(chunk)
                remaining -= len(chunk)
        return
    send_response(200)
    send_header("Content-Type", mime)
    send_header("Content-Length", str(total))
    send_header("Cache-Control", "no-store")
    for hk, hv in hdrs:
        send_header(hk, hv)
    end_headers()
    with fpath.open("rb") as fh:
        while True:
            chunk = fh.read(65536)
            if not chunk:
                break
            wfile.write(chunk)


"""Động cơ Terminal Emulator & Interactive Shell thuần Python stdlib cho Karius Academic System (KAS).

Cung cấp hai chế độ hoạt động trong cùng một phiên Terminal:
1. `kas` (KAS Virtual Vault Shell): Chạy 100% trên Windows Desktop, Android APK (Chaquopy) và Termux:
   - Điều hướng cây thư mục ảo của kho (`pwd`, `cd`, `ls`, `ll`, `tree`, `find`, `stat`, `cat`).
   - Điều khiển kho & tiện ích shell (`status`, `use`, `vaults`, `alias`, `env`, `export`, `history`, `clear`, `help`).
   - Chạy trực tiếp mọi lệnh `kas` (`quet`, `doctor`, `auth`, `db`, `rules`, `dat-ten`, `ai`, `sync`, `studio`, ...) với
     luồng đầu ra ANSI thời gian thực.
   - Hỗ trợ chuỗi lệnh (`;`, `&&`) và bộ lọc đường ống thuần Python (`| grep`, `| head`, `| tail`, `| wc`).
2. `host` (Shell hệ điều hành):
   - Trên Windows Desktop: chạy PowerShell/CMD UTF-8 với theo dõi thư mục làm việc (`cd`), phát đầu ra trực tiếp & Ctrl+C.
   - Trên Android Termux: chạy `sh` trực tiếp với theo dõi thư mục làm việc & Ctrl+C.
   - Trên Android APK (`chaquopy_apk`): bảo vệ hộp cát an toàn, khuyến nghị dùng `KAS Shell` ngay trong cùng phiên.
"""

from __future__ import annotations

import contextlib
import io
import os
import re
import shlex
import shutil
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from karius_academic_system import APP_SHORT, __version__
from karius_academic_system import core as sc
from karius_academic_system.cli.console import (
    QUICK_COMMANDS,
    clear_command_history,
    load_command_history,
    split_command_line,
    validate_console_argv,
)
from karius_academic_system.web.android_bridge import detect_runtime_flavor

# --- Mã màu ANSI chuẩn SGR ---
_RESET = "\x1b[0m"
_BOLD = "\x1b[1m"
_DIM = "\x1b[2m"
_CYAN = "\x1b[36m"
_BCYAN = "\x1b[96m"
_GREEN = "\x1b[32m"
_BGREEN = "\x1b[92m"
_YELLOW = "\x1b[33m"
_BYELLOW = "\x1b[93m"
_RED = "\x1b[31m"
_BRED = "\x1b[91m"
_BLUE = "\x1b[34m"
_BBLUE = "\x1b[94m"
_MAGENTA = "\x1b[35m"
_BMAGENTA = "\x1b[95m"
_WHITE = "\x1b[97m"

_ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")

SHELL_BUILTINS: Tuple[str, ...] = (
    "help",
    "?",
    "pwd",
    "cd",
    "ls",
    "ll",
    "la",
    "tree",
    "find",
    "stat",
    "info",
    "cat",
    "status",
    "st",
    "use",
    "vaults",
    "alias",
    "env",
    "export",
    "history",
    "clear",
    "cls",
    "echo",
    "mode",
)

KAS_TOP_COMMANDS: Tuple[str, ...] = (
    "version",
    "doctor",
    "setup",
    "update",
    "vault",
    "duyet",
    "browse",
    "quet",
    "kiem-tra",
    "bao-cao",
    "trung-lap",
    "danh-muc",
    "danh-muc-chuan",
    "dat-ten",
    "naming",
    "rules",
    "auth",
    "db",
    "undo",
    "sync",
    "dong-bo",
    "studio",
    "so-hoa",
    "ocr",
    "phien-am",
    "trich-dan",
    "cite",
    "brain",
    "mang-tri-thuc",
    "ghi-chu",
    "file",
    "tep",
    "smart-rules",
    "plugins",
    "ai",
    "mcp",
    "settings",
    "account",
    "logs",
    "nhat-ki",
    "android",
    "github",
    "quy-trinh-nhanh",
    "bao-tri-dinh-ki",
)

KAS_SUBCOMMANDS: Dict[str, Tuple[str, ...]] = {
    "vault": ("list", "add", "use", "info", "remove", "init-structure"),
    "brain": ("stats", "graph", "note", "link", "path", "daily", "capture", "moc", "suggest", "rebuild", "export-obsidian", "import-obsidian", "canvas", "cards", "query", "graphrag", "gaps", "synthesize"),
    "mang-tri-thuc": ("stats", "graph", "note", "link", "path", "daily", "capture", "moc", "suggest", "rebuild", "export-obsidian", "import-obsidian", "canvas", "cards", "query", "graphrag", "gaps", "synthesize"),
    "file": ("open", "create", "write", "search", "replace", "diff", "format", "history", "restore", "convert"),
    "tep": ("open", "create", "write", "search", "replace", "diff", "format", "history", "restore", "convert"),
    "auth": ("status", "login", "logout"),
    "db": ("stats", "search", "import", "export", "vacuum"),
    "rules": ("show", "presets", "test", "apply", "reset"),
    "dat-ten": ("presets", "test", "plan", "apply"),
    "naming": ("presets", "test", "plan", "apply"),
    "undo": ("list", "apply", "clear"),
    "sync": ("status", "plan", "run", "conflicts"),
    "plugins": ("list", "reload", "enable", "disable"),
    "settings": ("list", "get", "set", "reset"),
    "account": ("status", "register", "lock", "unlock"),
    "logs": ("show", "export", "clear", "--limit"),
    "android": ("info", "init-vault", "lan"),
    "ai": ("ask", "status", "models"),
    "mcp": ("config", "tools"),
    "smart-rules": ("list", "test", "run"),
    "studio": ("engines", "inspect", "ocr", "htr", "transcribe", "analyze-image", "analyze-video", "lecture-notes", "normalize", "build", "searchable-pdf", "qa", "pipeline", "batch", "book", "review", "lexicon", "to-brain"),
    "so-hoa": ("inspect", "plan", "process-unit", "process-rolling", "reaudit-unit", "confirm-unit", "split-unit", "merge-units", "assemble-master", "sync-code"),
    "quet": ("--tang-cuong", "--toan-bo", "--nhanh", "--luong", "--do-sau"),
    "update": ("--check", "--apply"),
    "mode": ("kas", "host"),
}

_DEFAULT_ALIASES: Dict[str, str] = {
    "ll": "ls -l",
    "la": "ls -a",
    "q": "quet",
    "st": "status",
    "v": "vault list",
    "?": "help",
}

_MAX_CHUNKS = 800
_MAX_SESSION_COUNT = 12


def strip_ansi(text: str) -> str:
    return _ANSI_RE.sub("", text or "")


def is_http_host_terminal_enabled() -> bool:
    """Chế độ OS shell (`host`) qua HTTP API bị tắt mặc định để chống RCE; chỉ bật khi có biến môi trường tường minh."""
    return os.environ.get("KAS_ALLOW_HTTP_HOST_TERMINAL", "").strip().lower() in {"1", "true", "yes", "on"}


def _detect_host_shell_info() -> Dict[str, Any]:
    """Xác định shell hệ điều hành khả dụng (Windows PowerShell/CMD hoặc Android Termux sh)."""
    flavor = detect_runtime_flavor()
    if flavor == "chaquopy_apk":
        return {
            "available": False,
            "flavor": flavor,
            "label": "Hộp cát Android (dùng KAS Shell)",
            "shell_bin": "",
            "kind": "sandbox",
        }
    if os.name == "nt":
        ps = shutil.which("pwsh") or shutil.which("powershell") or "powershell.exe"
        return {
            "available": True,
            "flavor": flavor,
            "label": "PowerShell (Windows)",
            "shell_bin": ps,
            "kind": "powershell",
        }
    sh_bin = shutil.which("bash") or shutil.which("sh") or "/bin/sh"
    lbl = "Termux Shell (sh)" if flavor == "termux" else "Shell hệ thống (sh)"
    return {
        "available": True,
        "flavor": flavor,
        "label": lbl,
        "shell_bin": sh_bin,
        "kind": "posix",
    }


def _color_for_item(name: str, mime: str) -> str:
    if mime == sc.FOLDER_MIME:
        return f"{_BOLD}{_BCYAN}"
    ext = Path(name).suffix.lower()
    if ext == ".pdf":
        return _BRED
    if ext in {".md", ".txt", ".json", ".toml", ".yaml", ".yml", ".csv"}:
        return _BGREEN
    if ext in {".docx", ".doc", ".xlsx", ".xls", ".pptx", ".ppt"}:
        return _BBLUE
    if ext in {".png", ".jpg", ".jpeg", ".webp", ".mp3", ".wav", ".m4a", ".mp4", ".mkv"}:
        return _BMAGENTA
    if ext in {".zip", ".7z", ".rar", ".gz", ".tar"}:
        return _BYELLOW
    return _WHITE


def _split_top_level(line: str, delimiters: Tuple[str, ...]) -> List[Tuple[str, str]]:
    """Tách chuỗi lệnh theo `;` hoặc `&&` ở mức ngoặc ngoài cùng, trả về danh sách `(segment, sep_after)`."""
    parts: List[Tuple[str, str]] = []
    buf: List[str] = []
    quote: Optional[str] = None
    i = 0
    n = len(line)
    while i < n:
        ch = line[i]
        if quote:
            buf.append(ch)
            if ch == quote:
                quote = None
            i += 1
            continue
        if ch in {"'", '"'}:
            quote = ch
            buf.append(ch)
            i += 1
            continue
        matched = ""
        for d in delimiters:
            if line.startswith(d, i):
                matched = d
                break
        if matched:
            seg = "".join(buf).strip()
            parts.append((seg, matched))
            buf = []
            i += len(matched)
            continue
        buf.append(ch)
        i += 1
    tail = "".join(buf).strip()
    if tail or not parts:
        parts.append((tail, ""))
    return parts


def _split_pipeline(segment: str) -> List[str]:
    """Tách chuỗi đường ống `cmd | grep ... | head -n 10` ở mức ngoài ngoặc kép."""
    stages: List[str] = []
    buf: List[str] = []
    quote: Optional[str] = None
    i = 0
    n = len(segment)
    while i < n:
        ch = segment[i]
        if quote:
            buf.append(ch)
            if ch == quote:
                quote = None
            i += 1
            continue
        if ch in {"'", '"'}:
            quote = ch
            buf.append(ch)
            i += 1
            continue
        if ch == "|":
            stages.append("".join(buf).strip())
            buf = []
            i += 1
            continue
        buf.append(ch)
        i += 1
    stages.append("".join(buf).strip())
    return [s for s in stages if s]


def _apply_pipe_stage(text: str, stage: str) -> str:
    """Áp dụng bộ lọc đường ống thuần Python (`grep`, `head`, `tail`, `wc`, `sort`, `uniq`)."""
    try:
        toks = shlex.split(stage, posix=False)
    except ValueError as exc:
        return f"{_BRED}[LỖI PIPE]{_RESET} Cú pháp lọc không hợp lệ: {exc}\n"
    cleaned = [t[1:-1] if len(t) >= 2 and t[0] == t[-1] and t[0] in {"'", '"'} else t for t in toks]
    if not cleaned:
        return text
    cmd = cleaned[0].lower()
    args = cleaned[1:]
    lines = text.splitlines()

    if cmd in {"grep", "findstr"}:
        ignore_case = "-i" in args or "/i" in args
        invert = "-v" in args
        patterns = [a for a in args if not a.startswith("-") and not a.startswith("/")]
        if not patterns:
            return text
        pat = patterns[0]
        flags = re.IGNORECASE if ignore_case else 0
        try:
            rx = re.compile(pat, flags)
        except re.error:
            rx = re.compile(re.escape(pat), flags)
        matched_lines: List[str] = []
        for ln in lines:
            plain = strip_ansi(ln)
            hit = bool(rx.search(plain))
            if (hit and not invert) or (not hit and invert):
                if not invert:
                    hl = rx.sub(lambda m: f"{_BOLD}{_BYELLOW}{m.group(0)}{_RESET}", plain)
                    matched_lines.append(hl)
                else:
                    matched_lines.append(ln)
        return ("\n".join(matched_lines) + ("\n" if matched_lines else ""))

    if cmd == "head":
        count = 10
        for idx, a in enumerate(args):
            if a == "-n" and idx + 1 < len(args):
                try:
                    count = max(1, int(args[idx + 1]))
                except ValueError:
                    pass
            elif a.startswith("-") and a[1:].isdigit():
                count = max(1, int(a[1:]))
            elif a.isdigit():
                count = max(1, int(a))
        sliced = lines[:count]
        return ("\n".join(sliced) + ("\n" if sliced else ""))

    if cmd == "tail":
        count = 10
        for idx, a in enumerate(args):
            if a == "-n" and idx + 1 < len(args):
                try:
                    count = max(1, int(args[idx + 1]))
                except ValueError:
                    pass
            elif a.startswith("-") and a[1:].isdigit():
                count = max(1, int(a[1:]))
            elif a.isdigit():
                count = max(1, int(a))
        sliced = lines[-count:] if count > 0 else []
        return ("\n".join(sliced) + ("\n" if sliced else ""))

    if cmd == "wc":
        plain_all = strip_ansi(text)
        n_lines = len(lines)
        n_words = len(plain_all.split())
        n_chars = len(plain_all)
        if "-l" in args:
            return f"{n_lines}\n"
        return f"  {n_lines} dòng | {n_words} từ | {n_chars} ký tự\n"

    if cmd == "sort":
        rev = "-r" in args
        ordered = sorted(lines, key=lambda s: strip_ansi(s).lower(), reverse=rev)
        return ("\n".join(ordered) + ("\n" if ordered else ""))

    if cmd == "uniq":
        out_u: List[str] = []
        prev: Optional[str] = None
        for ln in lines:
            p = strip_ansi(ln)
            if p != prev:
                out_u.append(ln)
                prev = p
        return ("\n".join(out_u) + ("\n" if out_u else ""))

    return f"{_BYELLOW}[PIPE]{_RESET} Bộ lọc `{cmd}` chưa hỗ trợ (hỗ trợ: grep, head, tail, wc, sort, uniq).\n" + text


def _load_active_index() -> Tuple[Dict[str, dict], str]:
    """Đọc chỉ mục kho đang hoạt động (trả về `(index_dict, root_name)`)."""
    idx = sc.load_index(required=False)
    root_name = sc.ROOT_NAME or ""
    if not root_name and idx:
        # Tìm gốc (độ sâu nhỏ nhất)
        root_name = min(idx.keys(), key=lambda k: (idx[k].get("depth", k.count("/")), len(k)))
    return idx, root_name


def _resolve_virtual_path(cwd: str, target: str, index: Dict[str, dict], root_name: str) -> Tuple[str, Optional[str]]:
    """Giải đường dẫn ảo (`..`, `/`, tương đối hoặc khớp tiền tố không phân biệt hoa thường) thành khóa trong `index`."""
    cur_rel = cwd.strip("/")
    raw = (target or "").strip().replace("\\", "/")
    if not raw or raw == ".":
        rel = cur_rel
    elif raw in {"/", "~"}:
        rel = ""
    else:
        base_parts = [] if raw.startswith("/") else ([p for p in cur_rel.split("/") if p] if cur_rel else [])
        for part in raw.split("/"):
            if not part or part == ".":
                continue
            if part == "..":
                if base_parts:
                    base_parts.pop()
            else:
                base_parts.append(part)
        rel = "/".join(base_parts)

    if not root_name:
        return ("/" + rel if rel else "/"), None

    full_key = f"{root_name}/{rel}" if rel else root_name
    if full_key in index:
        return ("/" + rel if rel else "/"), full_key

    # Thử khớp không phân biệt hoa thường hoặc tiền tố ở thư mục hiện tại
    if rel and "/" not in raw and not raw.startswith("/"):
        parent_key = f"{root_name}/{cur_rel}" if cur_rel else root_name
        parent_rec = index.get(parent_key) or {}
        q_low = raw.lower()
        exact_ci: Optional[str] = None
        prefix_ci: Optional[str] = None
        for it in parent_rec.get("items") or []:
            if it.get("mimeType") != sc.FOLDER_MIME:
                continue
            nm = str(it.get("name") or "")
            cand_rel = f"{cur_rel}/{nm}" if cur_rel else nm
            cand_key = f"{root_name}/{cand_rel}"
            if cand_key not in index:
                continue
            if nm.lower() == q_low:
                exact_ci = cand_rel
                break
            if prefix_ci is None and nm.lower().startswith(q_low):
                prefix_ci = cand_rel
        hit_rel = exact_ci or prefix_ci
        if hit_rel is not None:
            return "/" + hit_rel, f"{root_name}/{hit_rel}"

    return ("/" + rel if rel else "/"), None


class _TerminalStreamWriter(io.StringIO):
    """Stream tương thích `capture_thread_output` ghi trực tiếp từng dòng vào phiên Terminal."""

    def __init__(self, emit_fn: Any) -> None:
        super().__init__()
        self._emit = emit_fn
        self._collected: List[str] = []

    def write(self, s: str) -> int:
        txt = str(s or "")
        if not txt:
            return 0
        self._collected.append(txt)
        self._emit(txt)
        return len(txt)

    def flush(self) -> None:
        return None

    def getvalue(self) -> str:
        return "".join(self._collected)


class TerminalSession:
    """Một phiên Terminal Emulator độc lập (hỗ trợ cả `kas` Virtual Shell và `host` OS Shell)."""

    def __init__(self, session_id: str, *, mode: str = "kas", title: str = "") -> None:
        self.id = session_id
        self.created_utc = sc.now_utc_iso()
        self.updated_utc = self.created_utc
        self.host_info = _detect_host_shell_info()
        self.mode = mode if mode in {"kas", "host"} else "kas"
        if self.mode == "host" and not self.host_info["available"]:
            self.mode = "kas"
        self.title = title or (f"KAS Shell ({session_id[:4]})" if self.mode == "kas" else f"{self.host_info['label']} ({session_id[:4]})")

        act = sc.active_vault()
        self.vault_slug: str = act.slug if act else ""
        self.cwd: str = "/"
        self.host_cwd: str = str(Path.cwd())
        self.env: Dict[str, str] = {
            "KAS_VERSION": __version__,
            "KAS_COLOR": "1",
            "TERM": "xterm-256color",
        }
        self.aliases: Dict[str, str] = dict(_DEFAULT_ALIASES)

        self._lock = threading.Lock()
        self._seq: int = 0
        self._chunks: List[Tuple[int, str]] = []
        self._running: bool = False
        self._current_cmd: str = ""
        self._last_rc: int = 0
        self._last_elapsed_ms: float = 0.0
        self._cancel_event = threading.Event()
        self._active_proc: Optional[subprocess.Popen[str]] = None

        self._emit_banner()

    def _emit(self, text: str) -> None:
        if not text:
            return
        with self._lock:
            self._seq += 1
            self._chunks.append((self._seq, text))
            if len(self._chunks) > _MAX_CHUNKS:
                self._chunks = self._chunks[-_MAX_CHUNKS:]
            self.updated_utc = sc.now_utc_iso()

    def _emit_banner(self) -> None:
        act = sc.active_vault()
        vault_desc = f"{act.slug} ({act.name})" if act else "chưa chọn kho"
        mode_tag = f"{_BGREEN}KAS Shell{_RESET}" if self.mode == "kas" else f"{_BYELLOW}{self.host_info['label']}{_RESET}"
        self._emit(
            f"{_BOLD}{_BCYAN}╭─ {APP_SHORT} Terminal Emulator v{__version__}{_RESET} · {mode_tag}\n"
            f"{_BCYAN}╰─{_RESET} Kho hiện tại: {_BOLD}{vault_desc}{_RESET} · "
            f"Gõ {_BGREEN}help{_RESET} xem lệnh, {_BCYAN}Tab{_RESET} gợi ý tự động, {_BYELLOW}Ctrl+C{_RESET} dừng, {_BYELLOW}Ctrl+L{_RESET} xóa màn hình.\n"
        )

    def format_prompt_plain(self) -> str:
        if self.mode == "host":
            short_cwd = self.host_cwd
            if len(short_cwd) > 36:
                short_cwd = "..." + short_cwd[-33:]
            return f"PS {short_cwd}> " if os.name == "nt" else f"sh:{short_cwd}$ "
        v = self.vault_slug or "no-vault"
        return f"kas[{v}:{self.cwd}] ❯ "

    def format_prompt_ansi(self) -> str:
        if self.mode == "host":
            return f"{_BOLD}{_BYELLOW}{self.format_prompt_plain()}{_RESET}"
        v = self.vault_slug or "no-vault"
        return f"{_BOLD}{_BGREEN}kas{_RESET}{_DIM}[{_RESET}{_BCYAN}{v}{_RESET}:{_BBLUE}{self.cwd}{_RESET}{_DIM}]{_RESET} {_BOLD}{_BGREEN}❯{_RESET} "

    def clear_buffer(self) -> None:
        with self._lock:
            self._seq += 1
            self._chunks = [(self._seq, "\x1b[2J\x1b[H")]
            self.updated_utc = sc.now_utc_iso()

    def set_mode(self, new_mode: str) -> Dict[str, Any]:
        target = (new_mode or "").strip().lower()
        if target not in {"kas", "host"}:
            return {"ok": False, "detail": "Chế độ không hợp lệ (chỉ hỗ trợ `kas` hoặc `host`)."}
        if target == "host" and not self.host_info["available"]:
            self._emit(
                f"{_BYELLOW}[Android Sandbox]{_RESET} Ứng dụng Android APK chạy trong hộp cát SELinux nên không mở shell hệ thống trực tiếp. "
                f"Hãy tiếp tục dùng {_BGREEN}KAS Shell{_RESET} (hỗ trợ đầy đủ lệnh `kas`, `cd`, `ls`, `tree`, `find`, `| grep`, ...).\n"
            )
            return {
                "ok": False,
                "detail": "Android APK không hỗ trợ Host OS Shell do hộp cát bảo mật — hãy dùng KAS Shell.",
                "session": self.snapshot(since=0),
            }
        self.mode = target
        self.title = (
            f"KAS Shell ({self.id[:4]})"
            if self.mode == "kas"
            else f"{self.host_info['label']} ({self.id[:4]})"
        )
        self._emit(f"{_DIM}── Đã chuyển sang chế độ {_BOLD}{self.mode.upper()}{_RESET}{_DIM} ({self.format_prompt_plain().strip()}) ──{_RESET}\n")
        return {"ok": True, "session": self.snapshot(since=0)}

    def snapshot(self, *, since: int = 0) -> Dict[str, Any]:
        act = sc.active_vault()
        if act and act.slug != self.vault_slug:
            self.vault_slug = act.slug
            self.cwd = "/"
        with self._lock:
            delta = [txt for seq, txt in self._chunks if seq > since]
            latest_seq = self._seq
            running = self._running
            cur_cmd = self._current_cmd
            last_rc = self._last_rc
            last_ms = self._last_elapsed_ms
            updated = self.updated_utc
        return {
            "id": self.id,
            "title": self.title,
            "mode": self.mode,
            "vault_slug": self.vault_slug,
            "cwd": self.cwd,
            "host_cwd": self.host_cwd,
            "prompt": self.format_prompt_plain(),
            "running": running,
            "current_command": cur_cmd,
            "last_returncode": last_rc,
            "last_elapsed_ms": last_ms,
            "seq": latest_seq,
            "output": "".join(delta),
            "host_shell": self.host_info,
            "created_utc": self.created_utc,
            "updated_utc": updated,
        }

    def interrupt(self) -> Dict[str, Any]:
        """Gửi tín hiệu dừng (Ctrl+C) cho tác vụ đang chạy trong phiên."""
        self._cancel_event.set()
        proc = self._active_proc
        killed = False
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
                killed = True
            except Exception:
                pass
        if self._running:
            self._emit(f"\n{_BRED}^C Đã gửi tín hiệu dừng tác vụ.{_RESET}\n")
        return {"ok": True, "interrupted": bool(self._running or killed)}

    def _record_history(self, command: str, rc: int, elapsed_ms: float) -> None:
        from karius_academic_system.cli.console import _append_history

        try:
            _append_history(
                {
                    "command": command,
                    "returncode": rc,
                    "elapsed_ms": elapsed_ms,
                    "finished_utc": sc.now_utc_iso(),
                }
            )
        except Exception:
            pass

    def execute_async(self, raw_command: str) -> Tuple[int, Dict[str, Any]]:
        cmd_txt = (raw_command or "").strip()
        if not cmd_txt:
            return 400, {"detail": "Vui lòng nhập lệnh để thực thi."}
        with self._lock:
            if self._running:
                return 409, {"detail": f"Phiên đang chạy `{self._current_cmd}`. Nhấn Ctrl+C để dừng hoặc mở tab Terminal mới."}
            self._running = True
            self._current_cmd = cmd_txt
            self._cancel_event.clear()

        self._emit(f"{self.format_prompt_ansi()}{_WHITE}{cmd_txt}{_RESET}\n")

        def _worker() -> None:
            t0 = time.perf_counter()
            rc = 0
            try:
                if self.mode == "host":
                    rc = self._run_host_command(cmd_txt)
                else:
                    rc = self._run_kas_shell_line(cmd_txt)
            except BaseException as exc:
                self._emit(f"{_BRED}[LỖI]{_RESET} {exc}\n")
                rc = 1
            elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)
            with self._lock:
                self._running = False
                self._current_cmd = ""
                self._last_rc = rc
                self._last_elapsed_ms = elapsed_ms
                self._active_proc = None
            self._record_history(cmd_txt, rc, elapsed_ms)

        threading.Thread(target=_worker, daemon=True, name=f"kas-term-{self.id[:6]}").start()
        return 200, {"ok": True, "session": self.snapshot(since=max(0, self._seq - 1))}

    def execute_sync(self, raw_command: str) -> Dict[str, Any]:
        """Thực thi đồng bộ (dùng cho `kas shell` REPL và kiểm thử tự động)."""
        cmd_txt = (raw_command or "").strip()
        if not cmd_txt:
            return {"ok": True, "returncode": 0, "output": "", "session": self.snapshot(since=self._seq)}
        before_seq = self._seq
        t0 = time.perf_counter()
        with self._lock:
            self._running = True
            self._current_cmd = cmd_txt
            self._cancel_event.clear()
        rc = 0
        try:
            if self.mode == "host":
                rc = self._run_host_command(cmd_txt)
            else:
                rc = self._run_kas_shell_line(cmd_txt)
        except BaseException as exc:
            self._emit(f"{_BRED}[LỖI]{_RESET} {exc}\n")
            rc = 1
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)
        with self._lock:
            self._running = False
            self._current_cmd = ""
            self._last_rc = rc
            self._last_elapsed_ms = elapsed_ms
            self._active_proc = None
        self._record_history(cmd_txt, rc, elapsed_ms)
        snap = self.snapshot(since=before_seq)
        return {"ok": rc == 0, "returncode": rc, "elapsed_ms": elapsed_ms, "output": snap["output"], "session": snap}

    # ------------------------------------------------------------------
    # Thực thi Host OS Shell (PowerShell trên Windows / sh trên Termux)
    # ------------------------------------------------------------------
    def _run_host_command(self, cmd_txt: str) -> int:
        if not self.host_info["available"]:
            self._emit(f"{_BYELLOW}[Android Sandbox]{_RESET} Host Shell không khả dụng trong APK. Hãy chuyển sang chế độ `kas`.\n")
            return 1

        low = cmd_txt.strip().lower()
        if low in {"clear", "cls"}:
            self.clear_buffer()
            return 0
        if low in {"mode kas", ":kas"}:
            self.set_mode("kas")
            return 0

        # Hỗ trợ đổi thư mục `cd <path>` giữ bền vững trong phiên Host Shell
        if low == "cd" or low.startswith("cd ") or low.startswith("set-location "):
            parts = cmd_txt.strip().split(None, 1)
            target = parts[1].strip().strip('"').strip("'") if len(parts) > 1 else str(Path.home())
            new_dir = (Path(self.host_cwd) / target).resolve() if not Path(target).is_absolute() else Path(target).resolve()
            if new_dir.is_dir():
                self.host_cwd = str(new_dir)
                self._emit(f"{_BCYAN}{self.host_cwd}{_RESET}\n")
                return 0
            self._emit(f"{_BRED}Không tìm thấy thư mục:{_RESET} {new_dir}\n")
            return 1

        if self.host_info["kind"] == "powershell":
            ps_script = f"[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; {cmd_txt}"
            argv = [self.host_info["shell_bin"], "-NoProfile", "-NonInteractive", "-Command", ps_script]
        else:
            argv = [self.host_info["shell_bin"], "-c", cmd_txt]

        env = dict(os.environ)
        env.update(self.env)
        env.setdefault("PYTHONIOENCODING", "utf-8")

        try:
            proc = subprocess.Popen(
                argv,
                cwd=self.host_cwd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                env=env,
            )
        except Exception as exc:
            self._emit(f"{_BRED}[LỖI HOST SHELL]{_RESET} Không khởi chạy được shell: {exc}\n")
            return 1

        self._active_proc = proc
        assert proc.stdout is not None
        try:
            for line in iter(proc.stdout.readline, ""):
                if self._cancel_event.is_set():
                    proc.terminate()
                    break
                self._emit(line)
        finally:
            try:
                proc.stdout.close()
            except Exception:
                pass
        try:
            rc = proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            rc = 130
        return int(rc)

    # ------------------------------------------------------------------
    # Thực thi KAS Virtual Vault Shell + Pipelines + Chaining
    # ------------------------------------------------------------------
    def _run_kas_shell_line(self, line: str) -> int:
        segments = _split_top_level(line, ("&&", ";"))
        last_rc = 0
        prev_sep = ""
        for seg, sep in segments:
            if self._cancel_event.is_set():
                return 130
            if prev_sep == "&&" and last_rc != 0:
                break
            if seg:
                last_rc = self._run_kas_pipeline(seg)
            prev_sep = sep
        return last_rc

    def _run_kas_pipeline(self, segment: str) -> int:
        stages = _split_pipeline(segment)
        if not stages:
            return 0
        primary = stages[0]
        filters = stages[1:]

        if not filters:
            # Phát trực tiếp theo thời gian thực khi không có đường ống lọc
            return self._run_single_kas_command(primary, emit_fn=self._emit)

        # Có bộ lọc `| grep / head / tail / wc`: gom đầu ra lệnh chính rồi lọc tuần tự
        buf: List[str] = []
        rc = self._run_single_kas_command(primary, emit_fn=buf.append)
        out = "".join(buf)
        for flt in filters:
            out = _apply_pipe_stage(out, flt)
        if out:
            self._emit(out)
        return rc

    def _expand_alias(self, raw_cmd: str) -> str:
        stripped = raw_cmd.strip()
        if not stripped:
            return stripped
        first, _, rest = stripped.partition(" ")
        if first in self.aliases:
            expanded = self.aliases[first]
            return f"{expanded} {rest}".strip() if rest else expanded
        return stripped

    def _run_single_kas_command(self, raw_cmd: str, *, emit_fn: Any) -> int:
        expanded = self._expand_alias(raw_cmd)
        try:
            tokens = shlex.split(expanded, posix=False)
        except ValueError as exc:
            emit_fn(f"{_BRED}[LỖI CÚ PHÁP]{_RESET} {exc}\n")
            return 2
        cleaned = [t[1:-1] if len(t) >= 2 and t[0] == t[-1] and t[0] in {"'", '"'} else t for t in tokens]
        if not cleaned:
            return 0

        head = cleaned[0].lower()
        args = cleaned[1:]

        # Hỗ trợ chuyển nhanh chế độ shell
        if head == "mode":
            if not args:
                emit_fn(f"Chế độ hiện tại: {_BOLD}{self.mode}{_RESET} (dùng `mode kas` hoặc `mode host`).\n")
                return 0
            res = self.set_mode(args[0])
            return 0 if res.get("ok") else 1

        if head in {"clear", "cls"}:
            self.clear_buffer()
            return 0

        if head in {"help", "?"}:
            emit_fn(self._render_help())
            return 0

        if head == "pwd":
            v = self.vault_slug or "no-vault"
            emit_fn(f"{_BCYAN}{v}{_RESET}:{_BBLUE}{self.cwd}{_RESET}\n")
            return 0

        if head == "cd":
            return self._builtin_cd(args, emit_fn)

        if head == "ls":
            return self._builtin_ls(args, emit_fn)

        if head == "tree":
            return self._builtin_tree(args, emit_fn)

        if head == "find":
            return self._builtin_find(args, emit_fn)

        if head in {"stat", "info"}:
            return self._builtin_stat(args, emit_fn)

        if head == "cat":
            return self._builtin_cat(args, emit_fn)

        if head == "status":
            return self._builtin_status(emit_fn)

        if head in {"use", "vaults"}:
            return self._builtin_use(head, args, emit_fn)

        if head == "alias":
            return self._builtin_alias(args, emit_fn)

        if head in {"env", "export"}:
            return self._builtin_env(head, args, emit_fn)

        if head == "history":
            return self._builtin_history(args, emit_fn)

        if head == "echo":
            emit_fn(" ".join(args) + "\n")
            return 0

        # Các lệnh còn lại ủy quyền trực tiếp cho CLI hợp nhất `kas` (live streaming!)
        return self._run_kas_cli(expanded, emit_fn)

    def _run_kas_cli(self, raw_cmd: str, emit_fn: Any) -> int:
        from karius_academic_system.cli.main import main as kas_main

        try:
            argv = split_command_line(raw_cmd)
        except ValueError as exc:
            emit_fn(f"{_BRED}[LỖI CÚ PHÁP]{_RESET} {exc}\n")
            return 2
        ok, err = validate_console_argv(argv)
        if not ok:
            emit_fn(f"{_BYELLOW}[BẢO VỆ]{_RESET} {err}\n")
            return 2

        writer = _TerminalStreamWriter(emit_fn)
        rc = 0
        try:
            with sc.capture_thread_output(writer):
                res = kas_main(argv)
                rc = int(res) if isinstance(res, int) else 0
        except SystemExit as exc:
            code = exc.code
            if code is None:
                rc = 0
            elif isinstance(code, int):
                rc = code
            else:
                emit_fn(f"{_BRED}{code}{_RESET}\n")
                rc = 1
        except Exception as exc:
            emit_fn(f"{_BRED}[LỖI]{_RESET} {exc}\n")
            rc = 1

        # Đồng bộ lại vault_slug nếu người dùng chạy `vault use <slug>`
        act = sc.active_vault()
        if act and act.slug != self.vault_slug:
            self.vault_slug = act.slug
            self.cwd = "/"
        return rc

    # --- Các lệnh Builtin của KAS Virtual Vault Shell ---
    def _render_help(self) -> str:
        return (
            f"{_BOLD}{_BCYAN}═══ KAS TERMINAL EMULATOR & INTERACTIVE SHELL v{__version__} ═══{_RESET}\n"
            f"{_BOLD}{_BGREEN}1. Điều hướng Kho ảo (nhanh, hoạt động cả Windows & Android APK):{_RESET}\n"
            f"  {_BCYAN}pwd{_RESET}                     Xem đường dẫn ảo hiện tại trong kho\n"
            f"  {_BCYAN}cd <thư_mục|..|/> {_RESET}       Đi vào/ra thư mục (hỗ trợ khớp tiền tố & dấu ngoặc kép)\n"
            f"  {_BCYAN}ls [-l] [thư_mục]{_RESET}       Liệt kê thư mục & tệp tin (alias: {_DIM}ll{_RESET})\n"
            f"  {_BCYAN}tree [thư_mục] [-L 2]{_RESET}   Hiển thị cây thư mục dạng sơ đồ Unicode\n"
            f"  {_BCYAN}find <từ_khóa> [--ext]{_RESET}  Tìm kiếm nhanh trong chỉ mục SQLite FTS5 / kho\n"
            f"  {_BCYAN}stat <tên_mục>{_RESET}          Xem siêu dữ liệu chi tiết (ID, dung lượng, ngày sửa, liên kết)\n"
            f"  {_BCYAN}cat <tệp> [-n 40]{_RESET}       Đọc nhanh nội dung tệp văn bản/Markdown hoặc đoạn trích FTS5\n"
            f"\n{_BOLD}{_BGREEN}2. Quản lý Kho, Phiên & Lệnh KAS:{_RESET}\n"
            f"  {_BCYAN}status{_RESET} / {_BCYAN}st{_RESET}             Bảng tổng quan kho, backend Google Drive & SQLite\n"
            f"  {_BCYAN}vaults{_RESET} / {_BCYAN}use <slug>{_RESET}     Xem danh sách và chuyển nhanh sang kho khác\n"
            f"  {_BCYAN}quet [--tang-cuong]{_RESET}     Quét chỉ mục kho hiện tại (phát tiến độ trực tiếp)\n"
            f"  {_BCYAN}doctor{_RESET} · {_BCYAN}auth status{_RESET}    Chẩn đoán hệ thống & trạng thái Google Drive OAuth 2.0\n"
            f"  {_BCYAN}ai ask \"<câu hỏi>\"{_RESET}      Hỏi Trợ lý AI ngay trong Terminal\n"
            f"  {_BCYAN}dat-ten{_RESET} · {_BCYAN}rules{_RESET} · {_BCYAN}sync{_RESET}   Chuẩn hóa đặt tên V8, quy tắc & đồng bộ 2 chiều\n"
            f"\n{_BOLD}{_BGREEN}3. Tiện ích Shell & Đường ống (Pipe):{_RESET}\n"
            f"  {_BCYAN}mode kas | host{_RESET}         Chuyển đổi giữa KAS Shell và PowerShell/Termux Shell\n"
            f"  {_BCYAN}alias{_RESET} · {_BCYAN}env{_RESET} · {_BCYAN}history{_RESET}   Quản lý bí danh, biến môi trường, lịch sử lệnh\n"
            f"  {_BCYAN}clear{_RESET}                   Xóa màn hình Terminal (phím tắt {_BYELLOW}Ctrl+L{_RESET})\n"
            f"  {_DIM}Ví dụ pipe & chuỗi:{_RESET} {_WHITE}ls -l | grep .pdf | head -n 10{_RESET}  hoặc  {_WHITE}use storage && status{_RESET}\n"
        )

    def _builtin_cd(self, args: List[str], emit_fn: Any) -> int:
        idx, root_name = _load_active_index()
        if not idx:
            emit_fn(f"{_BYELLOW}Kho chưa có chỉ mục.{_RESET} Hãy chạy {_BGREEN}quet{_RESET} trước để lập chỉ mục thư mục.\n")
            return 1
        target = args[0] if args else "/"
        new_cwd, key = _resolve_virtual_path(self.cwd, target, idx, root_name)
        if key is None:
            emit_fn(f"{_BRED}cd:{_RESET} Không tìm thấy thư mục `{target}` từ `{self.cwd}`.\n")
            return 1
        self.cwd = new_cwd
        return 0

    def _builtin_ls(self, args: List[str], emit_fn: Any) -> int:
        long_fmt = False
        show_all = False
        target = ""
        for a in args:
            if a.startswith("-") and len(a) > 1:
                if "l" in a:
                    long_fmt = True
                if "a" in a:
                    show_all = True
            elif not target:
                target = a

        idx, root_name = _load_active_index()
        if not idx:
            emit_fn(f"{_BYELLOW}Kho chưa có chỉ mục.{_RESET} Chạy {_BGREEN}quet{_RESET} để lập chỉ mục ngay.\n")
            return 1
        _, key = _resolve_virtual_path(self.cwd, target, idx, root_name)
        if key is None:
            emit_fn(f"{_BRED}ls:{_RESET} Không tìm thấy đường dẫn `{target}`.\n")
            return 1

        rec = idx.get(key) or {}
        items = list(rec.get("items") or [])
        if not show_all:
            items = [it for it in items if not str(it.get("name") or "").startswith(".")]
        folders = sorted([it for it in items if it.get("mimeType") == sc.FOLDER_MIME], key=lambda x: str(x.get("name") or "").lower())
        files = sorted([it for it in items if it.get("mimeType") != sc.FOLDER_MIME], key=lambda x: str(x.get("name") or "").lower())
        ordered = folders + files

        if not ordered:
            emit_fn(f"{_DIM}(Thư mục trống){_RESET}\n")
            return 0

        if long_fmt:
            emit_fn(f"{_DIM}Tổng cộng: {len(folders)} thư mục, {len(files)} tệp ({key}){_RESET}\n")
            for it in ordered:
                mime = str(it.get("mimeType") or "")
                nm = str(it.get("name") or "")
                is_dir = mime == sc.FOLDER_MIME
                tag = f"{_BCYAN}DIR {_RESET}" if is_dir else f"{_DIM}FILE{_RESET}"
                sz = "-" if is_dir else sc.human_size(int(it.get("size") or 0))
                mod = str(it.get("modifiedTime") or "")[:16].replace("T", " ") or "—"
                col = _color_for_item(nm, mime)
                suffix = "/" if is_dir else ""
                emit_fn(f"  {tag}  {sz:>10s}  {_DIM}{mod:16s}{_RESET}  {col}{nm}{suffix}{_RESET}\n")
        else:
            for it in ordered:
                mime = str(it.get("mimeType") or "")
                nm = str(it.get("name") or "")
                col = _color_for_item(nm, mime)
                suffix = "/" if mime == sc.FOLDER_MIME else ""
                emit_fn(f"  {col}{nm}{suffix}{_RESET}\n")
        return 0

    def _builtin_tree(self, args: List[str], emit_fn: Any) -> int:
        max_depth = 2
        target = ""
        i = 0
        while i < len(args):
            a = args[i]
            if a in {"-L", "--depth", "--do-sau"} and i + 1 < len(args):
                try:
                    max_depth = max(1, min(5, int(args[i + 1])))
                except ValueError:
                    pass
                i += 2
                continue
            if not a.startswith("-") and not target:
                target = a
            i += 1

        idx, root_name = _load_active_index()
        if not idx:
            emit_fn(f"{_BYELLOW}Kho chưa có chỉ mục.{_RESET} Hãy chạy {_BGREEN}quet{_RESET} trước.\n")
            return 1
        _, key = _resolve_virtual_path(self.cwd, target, idx, root_name)
        if key is None:
            emit_fn(f"{_BRED}tree:{_RESET} Không tìm thấy thư mục `{target}`.\n")
            return 1

        emit_fn(f"{_BOLD}{_BCYAN}{key}{_RESET}\n")
        counts = {"dirs": 0, "files": 0, "printed": 0}
        max_lines = 160

        def _walk(cur_key: str, prefix: str, depth: int) -> None:
            if depth > max_depth or counts["printed"] >= max_lines:
                return
            items = list((idx.get(cur_key) or {}).get("items") or [])
            folders = sorted([it for it in items if it.get("mimeType") == sc.FOLDER_MIME], key=lambda x: str(x.get("name") or "").lower())
            files = sorted([it for it in items if it.get("mimeType") != sc.FOLDER_MIME], key=lambda x: str(x.get("name") or "").lower())
            ordered = folders + files
            for idx_pos, it in enumerate(ordered):
                if counts["printed"] >= max_lines:
                    emit_fn(f"{prefix}{_DIM}… (đã ẩn bớt, dùng `tree -L <độ_sâu>` hoặc `cd` vào nhánh con){_RESET}\n")
                    return
                is_last = idx_pos == len(ordered) - 1
                branch = "└── " if is_last else "├── "
                mime = str(it.get("mimeType") or "")
                nm = str(it.get("name") or "")
                col = _color_for_item(nm, mime)
                is_dir = mime == sc.FOLDER_MIME
                counts["printed"] += 1
                if is_dir:
                    counts["dirs"] += 1
                    emit_fn(f"{_DIM}{prefix}{branch}{_RESET}{col}{nm}/{_RESET}\n")
                    child_key = f"{cur_key}/{nm}"
                    if child_key in idx and depth < max_depth:
                        _walk(child_key, prefix + ("    " if is_last else "│   "), depth + 1)
                else:
                    counts["files"] += 1
                    sz = sc.human_size(int(it.get("size") or 0))
                    emit_fn(f"{_DIM}{prefix}{branch}{_RESET}{col}{nm}{_RESET} {_DIM}({sz}){_RESET}\n")

        _walk(key, "", 1)
        emit_fn(f"\n{_DIM}{counts['dirs']} thư mục, {counts['files']} tệp (độ sâu tối đa {max_depth}){_RESET}\n")
        return 0

    def _builtin_find(self, args: List[str], emit_fn: Any) -> int:
        ext_filter = ""
        limit = 30
        terms: List[str] = []
        i = 0
        while i < len(args):
            a = args[i]
            if a in {"--ext", "-e"} and i + 1 < len(args):
                ext_filter = args[i + 1].strip().lstrip(".").lower()
                i += 2
                continue
            if a in {"--limit", "-n"} and i + 1 < len(args):
                try:
                    limit = max(1, min(200, int(args[i + 1])))
                except ValueError:
                    pass
                i += 2
                continue
            terms.append(a)
            i += 1

        query = " ".join(terms).strip()
        if not query and not ext_filter:
            emit_fn(f"Cách dùng: {_BCYAN}find <từ_khóa> [--ext pdf] [--limit 30]{_RESET}\n")
            return 2

        idx, root_name = _load_active_index()
        if not idx:
            emit_fn(f"{_BYELLOW}Kho chưa có chỉ mục.{_RESET} Hãy chạy {_BGREEN}quet{_RESET} trước.\n")
            return 1

        cur_rel = self.cwd.strip("/")
        scope_prefix = f"{root_name}/{cur_rel}" if cur_rel else root_name
        q_low = query.lower()
        hits: List[Tuple[str, dict]] = []
        for fpath, rec in idx.items():
            if scope_prefix and not (fpath == scope_prefix or fpath.startswith(scope_prefix + "/")):
                continue
            for it in rec.get("items") or []:
                nm = str(it.get("name") or "")
                full_p = f"{fpath}/{nm}"
                if ext_filter and Path(nm).suffix.lower().lstrip(".") != ext_filter:
                    continue
                if q_low and q_low not in full_p.lower():
                    continue
                hits.append((fpath, it))
                if len(hits) >= limit:
                    break
            if len(hits) >= limit:
                break

        if not hits:
            emit_fn(f"{_DIM}Không tìm thấy mục nào khớp `{query or '.' + ext_filter}` trong `{self.cwd}`.{_RESET}\n")
            return 0

        emit_fn(f"{_BGREEN}Tìm thấy {len(hits)} kết quả{_RESET} {_DIM}(phạm vi: {self.cwd}){_RESET}\n")
        for fpath, it in hits:
            nm = str(it.get("name") or "")
            mime = str(it.get("mimeType") or "")
            col = _color_for_item(nm, mime)
            rel_dir = fpath[len(root_name) :].lstrip("/") or "/"
            sz = "DIR" if mime == sc.FOLDER_MIME else sc.human_size(int(it.get("size") or 0))
            emit_fn(f"  {_DIM}{rel_dir}/{_RESET}{col}{nm}{_RESET} {_DIM}({sz}){_RESET}\n")
        return 0

    def _builtin_stat(self, args: List[str], emit_fn: Any) -> int:
        idx, root_name = _load_active_index()
        if not idx:
            emit_fn(f"{_BYELLOW}Kho chưa có chỉ mục.{_RESET} Chạy {_BGREEN}quet{_RESET} trước.\n")
            return 1
        target = args[0] if args else "."
        _, key = _resolve_virtual_path(self.cwd, target, idx, root_name)
        if key is not None and key in idx:
            rec = idx[key]
            items = rec.get("items") or []
            n_dirs = sum(1 for it in items if it.get("mimeType") == sc.FOLDER_MIME)
            n_files = len(items) - n_dirs
            emit_fn(
                f"{_BOLD}{_BCYAN}Thư mục:{_RESET} {key}\n"
                f"  ID        : {_DIM}{rec.get('id', '—')}{_RESET}\n"
                f"  Độ sâu    : {rec.get('depth', 0)}\n"
                f"  Con trực tiếp: {n_dirs} thư mục, {n_files} tệp\n"
            )
            return 0

        # Kiểm tra tệp trong thư mục hiện tại
        cur_rel = self.cwd.strip("/")
        cur_key = f"{root_name}/{cur_rel}" if cur_rel else root_name
        for it in (idx.get(cur_key) or {}).get("items") or []:
            nm = str(it.get("name") or "")
            if nm == target or nm.lower() == target.lower() or nm.lower().startswith(target.lower()):
                fid = str(it.get("id") or "")
                mime = str(it.get("mimeType") or "")
                sz = sc.human_size(int(it.get("size") or 0))
                mod = str(it.get("modifiedTime") or "—")
                emit_fn(
                    f"{_BOLD}{_BGREEN}Tệp tin:{_RESET} {cur_key}/{nm}\n"
                    f"  ID        : {_DIM}{fid or '—'}{_RESET}\n"
                    f"  Loại MIME : {mime or '—'}\n"
                    f"  Dung lượng: {sz}\n"
                    f"  Cập nhật  : {mod}\n"
                )
                return 0
        emit_fn(f"{_BRED}stat:{_RESET} Không tìm thấy `{target}`.\n")
        return 1

    def _builtin_cat(self, args: List[str], emit_fn: Any) -> int:
        max_lines = 60
        target = ""
        i = 0
        while i < len(args):
            a = args[i]
            if a in {"-n", "--lines"} and i + 1 < len(args):
                try:
                    max_lines = max(5, min(300, int(args[i + 1])))
                except ValueError:
                    pass
                i += 2
                continue
            if not a.startswith("-") and not target:
                target = a
            i += 1
        if not target:
            emit_fn(f"Cách dùng: {_BCYAN}cat <tên_tệp> [-n 60]{_RESET}\n")
            return 2

        vc = sc.active_vault()
        if vc and vc.source_kind == "local":
            base = Path(vc.root).resolve()
            rel_dir = self.cwd.strip("/")
            raw_cand = (base / rel_dir / target) if rel_dir else (base / target)
            try:
                cand = raw_cand.resolve()
                cand.relative_to(base)
            except (OSError, ValueError):
                emit_fn(f"{_BRED}cat:{_RESET} Chặn đường dẫn ngoài thư mục kho `{target}`.\n")
                return 1
            if not cand.is_file():
                try:
                    alt = (base / target).resolve()
                    alt.relative_to(base)
                    if alt.is_file():
                        cand = alt
                except (OSError, ValueError):
                    emit_fn(f"{_BRED}cat:{_RESET} Chặn đường dẫn ngoài thư mục kho `{target}`.\n")
                    return 1
            if cand.is_file():
                try:
                    text = cand.read_text(encoding="utf-8", errors="replace")
                except Exception as exc:
                    emit_fn(f"{_BRED}cat:{_RESET} Không đọc được tệp: {exc}\n")
                    return 1
                lines = text.splitlines()
                shown = lines[:max_lines]
                emit_fn("\n".join(shown) + "\n")
                if len(lines) > max_lines:
                    emit_fn(f"{_DIM}… ({len(lines) - max_lines} dòng nữa — dùng `cat \"{target}\" -n {len(lines)}`){_RESET}\n")
                return 0

        # Fallback: tìm văn bản đã lập chỉ mục trong SQLite FTS5
        try:
            with sc.StorageDB() as db:
                rows = db.search_fts(target, limit=3)
                if rows:
                    r0 = rows[0]
                    emit_fn(f"{_BOLD}{_BCYAN}[Chỉ mục SQLite]{_RESET} {r0.get('path') or r0.get('name')}\n")
                    snippet = str(r0.get("snippet") or r0.get("content_preview") or "").strip()
                    if snippet:
                        emit_fn(snippet + "\n")
                    else:
                        emit_fn(f"{_DIM}(Tệp nằm trên đám mây/chưa tách văn bản — mở ở tab Đọc tài liệu để xem đầy đủ){_RESET}\n")
                    return 0
        except Exception:
            pass
        emit_fn(f"{_BRED}cat:{_RESET} Không tìm thấy tệp văn bản cục bộ `{target}`.\n")
        return 1

    def _builtin_status(self, emit_fn: Any) -> int:
        vc = sc.active_vault()
        backends = sc.detect_drive_backends()
        idx, _ = _load_active_index()
        nf = len(idx)
        nfiles = sum(
            sum(1 for it in (rec.get("items") or []) if it.get("mimeType") != sc.FOLDER_MIME)
            for rec in idx.values()
        )
        api_st = backends.get("api") or {}
        gd_str = (
            f"{_BGREEN}Đã đăng nhập OAuth 2.0{_RESET}"
            if api_st.get("authenticated")
            else f"{_BYELLOW}Chưa đăng nhập{_RESET}"
        )
        emit_fn(
            f"{_BOLD}{_BCYAN}╭─ TRẠNG THÁI HỆ THỐNG KAS v{__version__}{_RESET}\n"
            f"│ Kho hiện tại : {_BOLD}{vc.slug + ' (' + vc.name + ')' if vc else 'Chưa chọn kho'}{_RESET}\n"
            f"│ Nguồn & Chế độ: {vc.source_kind if vc else '—'} · backend={_BCYAN}{backends.get('selected')}{_RESET}\n"
            f"│ Chỉ mục kho  : {_BGREEN}{sc.fmt_int(nf)}{_RESET} thư mục · {_BGREEN}{sc.fmt_int(nfiles)}{_RESET} tệp\n"
            f"│ Google Drive : {gd_str}\n"
            f"│ Phiên Shell  : mode={self.mode} · cwd={_BBLUE}{self.cwd}{_RESET} · runtime={self.host_info['flavor']}\n"
            f"{_BCYAN}╰──────────────────────────────────────────{_RESET}\n"
        )
        return 0

    def _builtin_use(self, head: str, args: List[str], emit_fn: Any) -> int:
        reg = sc.get_vault_registry()
        if head == "vaults" or not args:
            vaults = reg.list_vaults()
            act = sc.active_vault()
            act_slug = act.slug if act else ""
            if not vaults:
                emit_fn(f"{_DIM}Chưa có kho nào. Dùng `vault add <tên> <đường_dẫn_hoặc_URL>` để thêm.{_RESET}\n")
                return 0
            for v in vaults:
                mark = f"{_BGREEN}*{_RESET}" if v.slug == act_slug else " "
                emit_fn(f" {mark} {_BOLD}{v.slug:20s}{_RESET} {_DIM}|{_RESET} {v.name} {_DIM}({v.source_kind}){_RESET}\n")
            return 0
        slug = args[0]
        try:
            vc = sc.activate_vault(slug, persist=True)
        except KeyError as exc:
            emit_fn(f"{_BRED}{exc}{_RESET}\n")
            return 1
        self.vault_slug = vc.slug
        self.cwd = "/"
        emit_fn(f"{_BGREEN}✓{_RESET} Đã chuyển sang kho {_BOLD}{vc.slug}{_RESET} ({vc.name} · {vc.source_kind})\n")
        return 0

    def _builtin_alias(self, args: List[str], emit_fn: Any) -> int:
        if not args:
            for k, v in sorted(self.aliases.items()):
                emit_fn(f"  {_BCYAN}{k:10s}{_RESET} = {_WHITE}{v}{_RESET}\n")
            return 0
        joined = " ".join(args)
        if "=" in joined:
            k, v = joined.split("=", 1)
            k = k.strip()
            v = v.strip().strip('"').strip("'")
            if k:
                self.aliases[k] = v
                emit_fn(f"{_BGREEN}✓{_RESET} Đã đặt bí danh `{k}` = `{v}`\n")
                return 0
        emit_fn(f"Cách dùng: {_BCYAN}alias tên=\"lệnh đích\"{_RESET}\n")
        return 2

    def _builtin_env(self, head: str, args: List[str], emit_fn: Any) -> int:
        if head == "export" and args:
            for item in args:
                if "=" in item:
                    k, v = item.split("=", 1)
                    self.env[k.strip()] = v.strip().strip('"').strip("'")
            return 0
        for k, v in sorted(self.env.items()):
            emit_fn(f"  {_BYELLOW}{k}{_RESET}={v}\n")
        return 0

    def _builtin_history(self, args: List[str], emit_fn: Any) -> int:
        if "-c" in args or "--clear" in args:
            clear_command_history()
            emit_fn(f"{_DIM}Đã xóa lịch sử lệnh.{_RESET}\n")
            return 0
        hist = load_command_history(limit=30)
        if not hist:
            emit_fn(f"{_DIM}(Chưa có lịch sử lệnh){_RESET}\n")
            return 0
        for i, h in enumerate(hist, 1):
            rc = h.get("returncode", 0)
            col = _BGREEN if rc == 0 else _BRED
            emit_fn(f"  {_DIM}{i:3d}{_RESET}  {col}[{rc}]{_RESET}  {h.get('command', '')}\n")
        return 0

    # ------------------------------------------------------------------
    # Gợi ý tự động theo ngữ cảnh (Tab Autocomplete)
    # ------------------------------------------------------------------
    def complete(self, line: str) -> Dict[str, Any]:
        raw = line or ""
        trailing_space = raw.endswith(" ")
        parts = raw.lstrip().split()

        if not parts:
            cands = sorted(set(SHELL_BUILTINS) | set(KAS_TOP_COMMANDS))
            return {"matches": cands[:24], "common_prefix": "", "replaced_line": raw}

        # Đang gõ từ đầu tiên
        if len(parts) == 1 and not trailing_space:
            prefix = parts[0].lower()
            pool = sorted(set(SHELL_BUILTINS) | set(KAS_TOP_COMMANDS) | set(self.aliases.keys()))
            first_matches = [c for c in pool if c.startswith(prefix)]
            common = os.path.commonprefix(first_matches) if first_matches else prefix
            replaced = (common + " ") if len(first_matches) == 1 else common
            return {"matches": first_matches[:24], "common_prefix": common, "replaced_line": replaced}

        head = parts[0].lower()
        cur_tok = "" if trailing_space else parts[-1]
        base_line = raw if trailing_space else raw[: len(raw) - len(cur_tok)]

        matches: List[str] = []
        # 1. Hoàn thành mã kho (vault slug)
        if (head == "use") or (head == "vault" and len(parts) >= 2 and parts[1] in {"use", "info", "remove"}) or (len(parts) >= 2 and parts[-2 if not trailing_space else -1] in {"--kho", "--vault"}):
            slugs = [v.slug for v in sc.get_vault_registry().list_vaults()]
            matches = [s for s in slugs if s.lower().startswith(cur_tok.lower())]

        # 2. Hoàn thành subcommand của `kas`
        elif head in KAS_SUBCOMMANDS and (len(parts) == 1 or (len(parts) == 2 and not trailing_space)):
            matches = [s for s in KAS_SUBCOMMANDS[head] if s.startswith(cur_tok.lower())]

        # 3. Hoàn thành tên thư mục/tệp trong kho ảo (cho `cd`, `ls`, `tree`, `stat`, `info`, `cat`)
        elif self.mode == "kas" and head in {"cd", "ls", "ll", "la", "tree", "stat", "info", "cat"}:
            idx, root_name = _load_active_index()
            cur_rel = self.cwd.strip("/")
            cur_key = f"{root_name}/{cur_rel}" if cur_rel else root_name
            items = (idx.get(cur_key) or {}).get("items") or []
            clean_tok = cur_tok.strip('"').strip("'").lower()
            dirs_only = head in {"cd", "tree"}
            for it in items:
                if dirs_only and it.get("mimeType") != sc.FOLDER_MIME:
                    continue
                nm = str(it.get("name") or "")
                if nm.lower().startswith(clean_tok):
                    formatted = f'"{nm}"' if " " in nm else nm
                    matches.append(formatted)
            matches.sort(key=str.lower)

        # 4. Hoàn thành đường dẫn hệ thống tệp cục bộ khi ở chế độ `host`
        elif self.mode == "host":
            try:
                base_dir = Path(self.host_cwd)
                clean_tok = cur_tok.strip('"').strip("'").lower()
                for child in sorted(base_dir.iterdir(), key=lambda p: p.name.lower()):
                    if child.name.lower().startswith(clean_tok):
                        nm = child.name + (os.sep if child.is_dir() else "")
                        matches.append(f'"{nm}"' if " " in nm else nm)
            except OSError:
                pass

        common = os.path.commonprefix(matches) if matches else cur_tok
        if len(matches) == 1:
            replaced_line = base_line + matches[0] + " "
        elif common and len(common) > len(cur_tok):
            replaced_line = base_line + common
        else:
            replaced_line = raw

        return {
            "matches": matches[:24],
            "common_prefix": common,
            "replaced_line": replaced_line,
        }


class TerminalSessionManager:
    """Bộ quản lý đa phiên Terminal Emulator trong tiến trình máy chủ KAS."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._sessions: Dict[str, TerminalSession] = {}

    def list_sessions(self) -> List[Dict[str, Any]]:
        with self._lock:
            sessions = list(self._sessions.values())
        return [s.snapshot(since=s._seq) for s in sessions]

    def create_session(self, *, mode: str = "kas", title: str = "") -> TerminalSession:
        with self._lock:
            if len(self._sessions) >= _MAX_SESSION_COUNT:
                # Thu gọn phiên cũ nhất không đang chạy
                idle_ids = [sid for sid, sess in self._sessions.items() if not sess._running]
                if idle_ids:
                    self._sessions.pop(idle_ids[0], None)
            sid = uuid.uuid4().hex[:8]
            sess = TerminalSession(sid, mode=mode, title=title)
            self._sessions[sid] = sess
            return sess

    def get_session(self, session_id: str) -> Optional[TerminalSession]:
        with self._lock:
            return self._sessions.get(session_id)

    def ensure_default_session(self) -> TerminalSession:
        with self._lock:
            if self._sessions:
                return next(iter(self._sessions.values()))
        return self.create_session(mode="kas")

    def close_session(self, session_id: str) -> bool:
        with self._lock:
            sess = self._sessions.pop(session_id, None)
        if sess is not None:
            sess.interrupt()
            return True
        return False

    def capabilities(self) -> Dict[str, Any]:
        return {
            "version": __version__,
            "host_shell": _detect_host_shell_info(),
            "builtins": list(SHELL_BUILTINS),
            "quick_commands": QUICK_COMMANDS,
        }


_MANAGER = TerminalSessionManager()


def get_terminal_manager() -> TerminalSessionManager:
    return _MANAGER


def _enable_windows_vt100() -> None:
    """Kích hoạt hỗ trợ màu ANSI/VT100 cho Windows Console (Windows 10/11)."""
    if os.name != "nt":
        return
    try:
        import ctypes

        kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
        handle = kernel32.GetStdHandle(-11)  # STD_OUTPUT_HANDLE
        mode = ctypes.c_uint32()
        if kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
            kernel32.SetConsoleMode(handle, mode.value | 0x0004)  # ENABLE_VIRTUAL_TERMINAL_PROCESSING
    except Exception:
        pass


def run_interactive_shell(argv: Optional[Sequence[str]] = None) -> int:
    """Khởi chạy REPL tương tác `kas shell` / `kas sh` trực tiếp trong Windows Terminal hoặc Termux."""
    _enable_windows_vt100()
    mode = "kas"
    if argv and any(a in {"--host", "-H"} for a in argv):
        mode = "host"
    sess = TerminalSession(uuid.uuid4().hex[:8], mode=mode)

    # In banner khởi đầu
    init_snap = sess.snapshot(since=0)
    if init_snap["output"]:
        sys.stdout.write(init_snap["output"])
        sys.stdout.flush()

    # Kích hoạt Tab completion + lịch sử bằng readline nếu môi trường có sẵn
    with contextlib.suppress(Exception):
        import readline

        def _completer(text: str, state: int) -> Optional[str]:
            line_buf = readline.get_line_buffer()
            matches = sess.complete(line_buf).get("matches") or []
            return matches[state] if state < len(matches) else None

        readline.set_completer(_completer)
        readline.parse_and_bind("tab: complete")

    while True:
        try:
            prompt_str = sess.format_prompt_ansi() if sys.stdout.isatty() else sess.format_prompt_plain()
            line = input(prompt_str)
        except EOFError:
            sys.stdout.write("\n")
            return 0
        except KeyboardInterrupt:
            sys.stdout.write("\n")
            continue

        stripped = line.strip()
        if not stripped:
            continue
        if stripped.lower() in {"exit", "quit", ":q"}:
            return 0

        res = sess.execute_sync(stripped)
        out = str(res.get("output") or "")
        if out:
            sys.stdout.write(out if sys.stdout.isatty() else strip_ansi(out))
            sys.stdout.flush()

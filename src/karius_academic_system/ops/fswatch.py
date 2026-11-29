"""Theo dõi thư mục kho cục bộ theo thời gian thực + cập nhật chỉ mục tăng cường (KAS v2.0.0).

- Dùng `watchdog` (inotify / ReadDirectoryChangesW) nếu đã cài; nếu không tự dự phòng sang quét-so-sánh thuần Python
  (100% thư viện chuẩn, chạy được trên Windows SAC và Termux/Android).
- Gom (debounce) các sự kiện dồn dập (vd. sao chép hàng trăm tệp) thành MỘT lượt cập nhật.
- Chỉ quét lại các thư mục bị tác động (không quét lại toàn kho).
"""

from __future__ import annotations

import os
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Set, Tuple

from karius_academic_system import core as sc
from karius_academic_system.core.local_fs import LocalFSBackend, make_local_id

DEFAULT_DEBOUNCE = 0.5
SKIP_NAMES = {".git", "__pycache__", "$RECYCLE.BIN", "System Volume Information", ".Trash", ".Trash-1000"}

Snapshot = Dict[str, Tuple[int, int]]  # đường dẫn thư mục → (số mục, mtime_ns lớn nhất)


def watchdog_available() -> bool:
    try:
        import watchdog.observers  # noqa: F401

        return True
    except Exception:
        return False


def snapshot_tree(root: Path, max_dirs: int = 200_000) -> Snapshot:
    """Chụp trạng thái nhẹ của cây thư mục: với mỗi thư mục lưu `(số mục con, mtime lớn nhất của mục con)`."""
    snap: Snapshot = {}
    stack = [root]
    while stack and len(snap) < max_dirs:
        cur = stack.pop()
        count = 0
        newest = 0
        try:
            with os.scandir(cur) as it:
                for e in it:
                    if e.name in SKIP_NAMES:
                        continue
                    count += 1
                    try:
                        st = e.stat(follow_symlinks=False)
                    except OSError:
                        continue
                    newest = max(newest, st.st_mtime_ns)
                    if e.is_dir(follow_symlinks=False):
                        stack.append(Path(e.path))
        except OSError:
            continue
        snap[str(cur)] = (count, newest)
    return snap


def diff_snapshots(old: Snapshot, new: Snapshot) -> Set[Path]:
    """Các thư mục có nội dung thay đổi (thêm/xoá/sửa mục con) hoặc vừa xuất hiện/biến mất."""
    changed: Set[Path] = set()
    for p, sig in new.items():
        if old.get(p) != sig:
            changed.add(Path(p))
    for p in old:
        if p not in new:
            changed.add(Path(p))
    return changed


class DebouncedWatcher:
    """Theo dõi `root`; mỗi khi có thay đổi (đã debounce) gọi `on_batch(changed_dirs)` trên luồng nền."""

    def __init__(
        self,
        root: Path,
        on_batch: Callable[[Set[Path]], None],
        debounce: float = DEFAULT_DEBOUNCE,
        poll_interval: float = 2.0,
        prefer_native: bool = True,
    ) -> None:
        self.root = Path(root).resolve()
        self.on_batch = on_batch
        self.debounce = max(0.05, float(debounce))
        self.poll_interval = max(0.1, float(poll_interval))
        self.prefer_native = prefer_native
        self.mode = "idle"
        self._pending: Set[Path] = set()
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._last_event = 0.0
        self._threads: List[threading.Thread] = []
        self._observer: Any = None
        self.batches = 0

    # -- vòng đời ---------------------------------------------------------------
    def start(self) -> "DebouncedWatcher":
        if self.prefer_native and watchdog_available():
            self._start_native()
        else:
            self._start_polling()
        t = threading.Thread(target=self._flush_loop, name="kas-fswatch-flush", daemon=True)
        t.start()
        self._threads.append(t)
        return self

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()
        if self._observer is not None:
            try:
                self._observer.stop()
                self._observer.join(timeout=2)
            except Exception:
                pass
        for t in self._threads:
            t.join(timeout=2)

    def __enter__(self) -> "DebouncedWatcher":
        return self.start()

    def __exit__(self, *exc: Any) -> None:
        self.stop()

    # -- nguồn sự kiện ---------------------------------------------------------------
    def notify(self, directory: Path) -> None:
        with self._lock:
            self._pending.add(Path(directory))
            self._last_event = time.monotonic()
        self._wake.set()

    def _start_native(self) -> None:
        from watchdog.events import FileSystemEventHandler
        from watchdog.observers import Observer

        outer = self

        class _Handler(FileSystemEventHandler):
            def on_any_event(self, event: Any) -> None:  # noqa: N802
                for raw in (getattr(event, "src_path", ""), getattr(event, "dest_path", "")):
                    if not raw:
                        continue
                    p = Path(os.fsdecode(raw))
                    if any(part in SKIP_NAMES for part in p.parts):
                        continue
                    outer.notify(p if getattr(event, "is_directory", False) and event.event_type != "modified" else p.parent)

        obs = Observer()
        obs.schedule(_Handler(), str(self.root), recursive=True)
        obs.daemon = True
        obs.start()
        self._observer = obs
        self.mode = "watchdog"

    def _start_polling(self) -> None:
        self.mode = "polling"
        base = snapshot_tree(self.root)

        def _loop() -> None:
            nonlocal base
            while not self._stop.wait(self.poll_interval):
                cur = snapshot_tree(self.root)
                for d in diff_snapshots(base, cur):
                    self.notify(d)
                base = cur

        t = threading.Thread(target=_loop, name="kas-fswatch-poll", daemon=True)
        t.start()
        self._threads.append(t)

    def _flush_loop(self) -> None:
        while not self._stop.is_set():
            self._wake.wait(timeout=1.0)
            if self._stop.is_set():
                return
            with self._lock:
                if not self._pending:
                    self._wake.clear()
                    continue
                quiet_for = time.monotonic() - self._last_event
                if quiet_for < self.debounce:
                    wait = self.debounce - quiet_for
                    batch: Optional[Set[Path]] = None
                else:
                    batch = set(self._pending)
                    self._pending.clear()
                    self._wake.clear()
            if batch is None:
                time.sleep(wait)
                continue
            try:
                self.batches += 1
                self.on_batch(batch)
            except Exception as exc:  # noqa: BLE001
                sc.log(f"[fswatch] Lỗi cập nhật chỉ mục: {exc}")


# -- Cập nhật chỉ mục tăng cường cho kho cục bộ ---------------------------------------------
def _index_path_for(root_name: str, root: Path, directory: Path) -> str:
    rel = directory.resolve().relative_to(root.resolve()).as_posix() if directory.resolve() != root.resolve() else ""
    return f"{root_name}/{rel}" if rel else root_name


def refresh_local_dirs(
    backend: LocalFSBackend,
    index: Dict[str, Dict[str, Any]],
    dirs: Iterable[Path],
    root_name: Optional[str] = None,
) -> Tuple[Dict[str, Dict[str, Any]], int]:
    """
    Quét lại CHỈ các thư mục trong `dirs` (không đệ quy vào thư mục con đã biết); thư mục con mới được quét cả cây,
    thư mục con đã bị xoá/đổi tên bị loại khỏi chỉ mục. Trả về `(index_mới, số_thư_mục_đã_quét)`.
    """
    from karius_academic_system.ops import indexer

    rname = root_name or sc.ROOT_NAME
    root = backend.root
    new_index = dict(index)
    targets: Set[Path] = set()
    for d in dirs:
        cur = Path(d)
        try:
            cur.resolve().relative_to(root)
        except ValueError:
            continue
        while not cur.exists() and cur.resolve() != root:  # thư mục đã bị xoá → xét cha còn tồn tại
            cur = cur.parent
        if any(part in SKIP_NAMES for part in cur.parts):
            continue
        targets.add(cur)
    # Thư mục nông trước để xử lý cha rồi mới tới con
    ordered = sorted(targets, key=lambda p: len(p.parts))
    scanned = 0
    for d in ordered:
        ipath = _index_path_for(rname, root, d)
        fid = make_local_id(root, d)
        depth = ipath.count("/")
        old_sub = {it["id"]: it["name"] for it in new_index.get(ipath, {}).get("items", []) if it.get("mimeType") == sc.FOLDER_MIME}
        try:
            clean = indexer._clean_items(backend.ls(fid))
        except sc.DriveError:
            continue
        clean = [c for c in clean if c.get("name") not in SKIP_NAMES]
        new_index[ipath] = {"id": fid, "depth": depth, "items": clean}
        scanned += 1
        new_sub = {it["id"]: it["name"] for it in clean if it.get("mimeType") == sc.FOLDER_MIME}
        for sid, nm in old_sub.items():
            if sid not in new_sub or new_sub[sid] != nm:
                indexer._drop_subtree(new_index, f"{ipath}/{nm}")
        for sid, nm in new_sub.items():
            child = f"{ipath}/{nm}"
            if child not in new_index:
                fresh, _ = indexer.crawl(backend, child, sid, depth + 1, workers=4)
                new_index.update(fresh)
                scanned += len(fresh)
    return new_index, scanned


def apply_local_changes(backend: LocalFSBackend, dirs: Iterable[Path], root_name: Optional[str] = None) -> Dict[str, int]:
    """Đọc chỉ mục hiện tại, quét lại thư mục bị tác động và ghi lại JSON + SQLite (giữ nguyên chỉ mục toàn văn nhờ relink)."""
    index = sc.load_index(required=False) or {}
    if not index:
        return {"scanned": 0, "folders": 0}
    new_index, scanned = refresh_local_dirs(backend, index, dirs, root_name)
    if scanned:
        sc.save_index(new_index)
    return {"scanned": scanned, "folders": len(new_index)}

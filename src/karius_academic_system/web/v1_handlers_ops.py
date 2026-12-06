"""Bộ xử lý nghiệp vụ cốt lõi v1 (Kho, Tổng quan, Tìm kiếm, Explorer, Kiểm toán, Danh mục V7, Cài đặt/Cập nhật/Gỡ/Undo, Tác vụ trực tiếp).

Tách từ `web/app.py` (KAS v2.9.1) để dùng chung tuyệt đối giữa FastAPI và `stdlib-http` qua `routes_v1_compat.py`.
"""

from __future__ import annotations

import collections
import io
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from karius_academic_system import APP_NAME, APP_SHORT, __version__
from karius_academic_system import core as sc
from karius_academic_system.web import lifecycle as lc

_TASKS: Dict[str, Dict[str, Any]] = {}
_TASKS_LOCK = threading.Lock()
_ALLOWED_UI_COMMANDS = {"doctor", "kiem-tra", "bao-cao", "trung-lap", "danh-muc", "quet", "github"}


def _load_index_safe() -> Dict[str, Dict[str, Any]]:
    try:
        return sc.load_index(required=False)
    except Exception:
        return {}


def _api_vaults_list_data() -> Dict[str, Any]:
    reg = sc.get_vault_registry()
    act = sc.active_vault()
    act_slug = act.slug if act else reg.active_slug
    return {
        "active_slug": act_slug,
        "active": act.to_dict() if act else None,
        "registry_path": str(reg.path),
        "vaults": [v.to_dict() for v in reg.list_vaults()],
    }


def _api_vault_add_data(body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
    source = str(body.get("source") or "").strip()
    if not source:
        return 400, {"detail": "Vui lòng nhập đường dẫn thư mục cục bộ hoặc URL/Folder ID Google Drive."}
    slug = str(body.get("slug") or "").strip() or None
    name = str(body.get("name") or "").strip() or None
    backend = str(body.get("backend") or "auto").strip()
    mode = str(body.get("mode") or "auto").strip()
    activate = bool(body.get("activate", True))

    reg = sc.get_vault_registry()
    kind, norm_root = sc.detect_source_kind(source)
    if kind == "local" and not Path(norm_root).is_dir():
        return 400, {"detail": f"Thư mục cục bộ không tồn tại: `{norm_root}`"}
    if kind == "gdrive" and not name:
        try:
            drv = sc.create_backend(backend=None if backend == "auto" else backend)
            info = drv.info(norm_root)
            if info and info.get("name"):
                name = str(info["name"])
        except Exception:
            pass
    vc = reg.add_vault(source, slug=slug, name=name, backend=backend, mode=mode, activate=activate)
    if activate:
        sc.activate_vault(vc.slug, persist=True)
    return 200, {"ok": True, "vault": vc.to_dict(), "vaults": _api_vaults_list_data()}


def _api_vault_activate_data(body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
    slug = str(body.get("slug") or "").strip()
    if not slug:
        return 400, {"detail": "Thiếu mã kho `slug`."}
    persist = bool(body.get("persist", True))
    try:
        vc = sc.activate_vault(slug, persist=persist)
    except KeyError as exc:
        return 404, {"detail": str(exc)}
    return 200, {"ok": True, "vault": vc.to_dict(), "vaults": _api_vaults_list_data()}


def _api_vault_remove_data(body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
    slug = str(body.get("slug") or "").strip()
    if not slug:
        return 400, {"detail": "Thiếu mã kho `slug`."}
    reg = sc.get_vault_registry()
    if not reg.remove_vault(slug):
        return 404, {"detail": f"Không tìm thấy kho `{slug}`."}
    sc.reload_config()
    return 200, {"ok": True, "removed": slug, "vaults": _api_vaults_list_data()}


def _api_vault_init_structure_data(body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
    if not sc.ROOT_ID:
        return 400, {"detail": "Chưa chọn kho dữ liệu đang hoạt động."}
    confirm = bool(body.get("confirm", False))
    folders = [
        sc.TONG_QUAN_FOLDER,
        f"{sc.TONG_QUAN_FOLDER}/{sc.DANH_SACH_FOLDER}",
        f"{sc.TONG_QUAN_FOLDER}/[02] NHẬT KÍ",
        sc.QUARANTINE_FOLDER,
    ]
    if not confirm:
        return 200, {"dry_run": True, "root_name": sc.ROOT_NAME, "folders": folders}
    drv = sc.create_backend()
    tq_id = drv.ensure_folder(sc.TONG_QUAN_FOLDER, sc.ROOT_ID)
    ds_id = drv.ensure_folder(sc.DANH_SACH_FOLDER, tq_id)
    nk_id = drv.ensure_folder("[02] NHẬT KÍ", tq_id)
    qt_id = drv.ensure_folder(sc.QUARANTINE_FOLDER, sc.ROOT_ID)
    vc = sc.active_vault()
    if vc is not None:
        reg = sc.get_vault_registry()
        merged = dict(vc.known_ids)
        merged.update(
            {
                sc.TONG_QUAN_FOLDER: tq_id,
                f"{sc.TONG_QUAN_FOLDER}/{sc.DANH_SACH_FOLDER}": ds_id,
                f"{sc.TONG_QUAN_FOLDER}/[02] NHẬT KÍ": nk_id,
                sc.QUARANTINE_FOLDER: qt_id,
            }
        )
        reg.update_vault(vc.slug, known_ids=merged, mode="academic_v7", detected_mode="academic_v7")
        sc.reload_config(vc.slug)
    return 200, {"ok": True, "root_name": sc.ROOT_NAME, "created": folders}


def _api_overview_data() -> Dict[str, Any]:
    idx = _load_index_safe()
    with sc.StorageDB() as db:
        if not db.has_index() and idx:
            db.import_index_dict(idx)
        db_stats: Dict[str, Any] = (
            db.stats_summary()
            if db.has_index()
            else {
                "total_folders": 0,
                "total_files": 0,
                "total_bytes": 0,
                "branches": {},
                "db_size_bytes": 0,
                "last_import_utc": "",
            }
        )
        undo_batches = db.list_undo_batches(limit=10)

    cat_plan = sc.build_catalog_migration_plan(idx) if idx else {"summary": {}}
    from karius_academic_system.ops.dedup import find_system_junk

    junk = find_system_junk(idx) if idx else []
    drive_backends = sc.detect_drive_backends()
    vc = sc.active_vault()

    raw_branches = db_stats.get("branches")
    branches_map: Dict[str, Dict[str, Any]] = raw_branches if isinstance(raw_branches, dict) else {}
    branches_list = [
        {
            "name": b,
            "folders": st["folders"],
            "files": st["files"],
            "bytes": st["bytes"],
            "size_human": sc.human_size(float(st["bytes"] or 0)),
        }
        for b, st in sorted(branches_map.items())
    ]
    total_bytes = float(db_stats.get("total_bytes") or 0)
    db_size_bytes = float(db_stats.get("db_size_bytes") or 0)
    return {
        "app_name": APP_NAME,
        "app_short": APP_SHORT,
        "version": __version__,
        "has_vault": sc.has_configured_vault(),
        "active_vault": vc.to_dict() if vc else None,
        "vault_mode": sc.effective_vault_mode(),
        "root_name": sc.ROOT_NAME,
        "root_id": sc.ROOT_ID,
        "stats": {
            "folders": db_stats.get("total_folders", 0),
            "files": db_stats.get("total_files", 0),
            "bytes": db_stats.get("total_bytes", 0),
            "size_human": sc.human_size(total_bytes),
            "db_size_human": sc.human_size(db_size_bytes),
            "last_import_utc": db_stats.get("last_import_utc", ""),
        },
        "branches": branches_list,
        "catalog_v7": cat_plan.get("summary", {}),
        "system_junk_count": len(junk),
        "drive_backend": drive_backends,
        "recent_undo_batches": undo_batches,
    }


def _api_search_data(
    q: str, branch: Optional[str] = None, limit: int = 50, scope: str = "name", all_vaults: bool = False
) -> Dict[str, Any]:
    """Tìm kiếm theo `scope`: `name` (tên tệp), `content` (nội dung toàn văn) hoặc `all` (gộp cả hai, ưu tiên khớp tên)."""
    t0 = time.perf_counter()
    if all_vaults:
        from karius_academic_system.core.context import cross_vault_search

        data = cross_vault_search(q, scope=scope if scope != "name" else "all", limit=max(1, min(200, int(limit))))
        data["elapsed_ms"] = round((time.perf_counter() - t0) * 1000, 1)
        for h in data["results"]:
            h["size_human"] = sc.human_size(h.get("size", 0))
            h["url"] = sc.drive_url(h["id"], h.get("mime_type", ""))
        return data
    norm_branch = sc.normalize_branch(branch) if branch else None
    lim = max(1, min(200, int(limit)))
    scope = scope if scope in {"name", "content", "all"} else "name"
    hits: List[Dict[str, Any]] = []
    with sc.StorageDB() as db:
        if scope in {"name", "all"}:
            for h in db.search_fts(q, branch=norm_branch, limit=lim):
                h["match"] = "name"
                hits.append(h)
        if scope in {"content", "all"}:
            seen = {h["id"] for h in hits}
            for h in db.search_content_fts(q, branch=norm_branch, limit=lim):
                if h["id"] not in seen:
                    hits.append(h)
        hits = hits[:lim]
    elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)
    for h in hits:
        h["size_human"] = sc.human_size(h.get("size", 0))
        h["url"] = sc.drive_url(h["id"], h.get("mime_type", ""))
    return {"query": q, "scope": scope, "elapsed_ms": elapsed_ms, "count": len(hits), "results": hits}


def _api_explorer_list_data(
    path: str = "",
    sort_by: str = "name",
    order: str = "asc",
    filter_q: str = "",
) -> Tuple[int, Dict[str, Any]]:
    from karius_academic_system.ops import explorer

    try:
        return 200, explorer.browse_folder(path, sort_by=sort_by, order=order, filter_q=filter_q)
    except Exception as exc:
        return explorer.safe_error_status(exc), {"detail": str(exc)}


def _api_explorer_tree_data(path: str = "") -> Tuple[int, Dict[str, Any]]:
    from karius_academic_system.ops import explorer

    try:
        return 200, explorer.list_folder_children_tree(path)
    except Exception as exc:
        return explorer.safe_error_status(exc), {"detail": str(exc)}


def _api_explorer_preview_data(
    item_id: str = "",
    path: str = "",
    fetch_drive: bool = False,
) -> Tuple[int, Dict[str, Any]]:
    from karius_academic_system.ops import explorer

    try:
        return 200, explorer.preview_item(item_id=item_id, path=path, fetch_drive=fetch_drive)
    except Exception as exc:
        return explorer.safe_error_status(exc), {"detail": str(exc)}


def _api_explorer_open_os_data(body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
    from karius_academic_system.ops import explorer

    try:
        return 200, explorer.open_in_os(
            item_id=str(body.get("id") or ""),
            path=str(body.get("path") or ""),
            reveal=bool(body.get("reveal", False)),
        )
    except Exception as exc:
        return explorer.safe_error_status(exc), {"detail": str(exc)}


def _api_audit_data(branch: Optional[str] = None, limit: int = 100) -> Dict[str, Any]:
    from karius_academic_system.ops.auditor import audit

    idx = _load_index_safe()
    norm_branch = sc.normalize_branch(branch) if branch else None
    if norm_branch == sc.ROOT_NAME:
        norm_branch = None
    lim = max(1, min(500, int(limit)))
    issues = audit(idx, norm_branch, check_structure=True) if idx else []
    by_sev = collections.Counter(i[0] for i in issues)
    by_code = collections.Counter((i[0], i[1]) for i in issues)
    return {
        "vault_mode": sc.effective_vault_mode(),
        "total": len(issues),
        "by_severity": dict(by_sev),
        "by_code": [{"severity": s, "code": c, "count": n} for (s, c), n in by_code.most_common()],
        "items": [
            {
                "severity": i[0],
                "code": i[1],
                "parent_path": i[2],
                "name": i[3],
                "id": i[4],
                "type": i[5],
                "description": i[6],
                "suggestion": i[7],
                "url": sc.drive_url(i[4], sc.FOLDER_MIME if i[5] == "Thư mục" else ""),
            }
            for i in issues[:lim]
        ],
    }


def _api_catalog_plan_data(mode: str = "smart", branch: Optional[str] = None, limit: int = 100) -> Dict[str, Any]:
    eff_mode = mode if mode in {"smart", "full"} else "smart"
    idx = _load_index_safe()
    norm_branch = sc.normalize_branch(branch) if branch else None
    if norm_branch == sc.ROOT_NAME:
        norm_branch = None
    lim = max(1, min(500, int(limit)))
    plan = (
        sc.build_catalog_migration_plan(idx, branch=norm_branch, policy={"mode": eff_mode})
        if idx
        else {
            "summary": {},
            "renames": [],
            "prunes": [],
            "missing": [],
        }
    )
    return {
        "mode": eff_mode,
        "summary": plan["summary"],
        "renames": plan["renames"][:lim],
        "prunes": plan["prunes"][:lim],
        "missing": plan["missing"][:lim],
    }


def _api_catalog_execute_data(
    mode: str = "smart",
    branch: Optional[str] = None,
    apply_prunes: bool = True,
    confirm: bool = False,
) -> Dict[str, Any]:
    idx = _load_index_safe()
    norm_branch = sc.normalize_branch(branch) if branch else None
    if norm_branch == sc.ROOT_NAME:
        norm_branch = None
    plan = sc.build_catalog_migration_plan(idx, branch=norm_branch, policy={"mode": mode})
    if not confirm:
        return {"dry_run": True, "summary": plan["summary"]}
    drive = sc.create_backend()
    with sc.StorageDB() as db:
        res = sc.apply_catalog_migration_plan(
            drive, plan, execute=True, apply_prunes=apply_prunes, db=db, index=idx
        )
    if res.get("index_updated"):
        sc.save_index(idx)
    return res


def _api_junk_data(branch: Optional[str] = None, limit: int = 100) -> Dict[str, Any]:
    from karius_academic_system.ops.dedup import find_system_junk

    idx = _load_index_safe()
    norm_branch = sc.normalize_branch(branch) if branch else None
    lim = max(1, min(500, int(limit)))
    items = find_system_junk(idx, None if norm_branch == sc.ROOT_NAME else norm_branch) if idx else []
    return {"count": len(items), "items": items[:lim]}


def _api_doctor_data() -> Dict[str, Any]:
    from karius_academic_system.ops.doctor import run_doctor

    return run_doctor()


def _api_setup_plan_data() -> Dict[str, Any]:
    from karius_academic_system.ops.setup_tools import build_setup_plan

    return build_setup_plan()


def _api_setup_run_data(body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
    from karius_academic_system.ops.setup_tools import start_setup_job

    scope = str(body.get("scope") or "all").strip().lower()
    do_py = scope in {"all", "python"} or bool(body.get("install_python", False))
    do_tools = scope in {"all", "tools"} or bool(body.get("install_tools", False))
    do_ocr = scope in {"all", "ocr", "ocr_data"} or bool(body.get("install_ocr_data", False))
    if not (do_py or do_tools or do_ocr):
        do_py = do_tools = do_ocr = True
    return start_setup_job(
        install_python=do_py,
        install_tools=do_tools,
        install_ocr_data=do_ocr,
        include_pywebview=bool(body.get("include_pywebview", False)),
        dry_run=bool(body.get("dry_run", False)),
    )


def _api_setup_job_data(job_id: str) -> Tuple[int, Dict[str, Any]]:
    from karius_academic_system.ops.setup_tools import get_setup_job

    job = get_setup_job(job_id)
    if not job:
        return 404, {"detail": "Không tìm thấy tiến trình cài đặt."}
    return 200, job


def _api_uninstall_plan_data(
    remove_config: bool = False,
    remove_data: bool = False,
    remove_tools: bool = False,
) -> Dict[str, Any]:
    from karius_academic_system.ops.uninstaller import inspect_installation

    return inspect_installation(
        remove_config=remove_config,
        remove_data=remove_data,
        remove_tools=remove_tools,
    )


def _api_uninstall_run_data(body: Dict[str, Any], *, port: int = 8765) -> Tuple[int, Dict[str, Any], bool]:
    """Trả về `(status_code, payload, should_shutdown_server)`."""
    from karius_academic_system.ops.uninstaller import inspect_installation, schedule_detached_self_uninstall

    rm_cfg = bool(body.get("remove_config", False) or body.get("purge", False))
    rm_data = bool(body.get("remove_data", False) or body.get("purge", False))
    dry_run = bool(body.get("dry_run", False))
    confirm = bool(body.get("confirm", False))

    plan = inspect_installation(remove_config=rm_cfg, remove_data=rm_data)
    if dry_run or not confirm:
        return (
            200,
            {
                "ok": True,
                "dry_run": True,
                "scheduled": False,
                "plan": plan,
                "message": "Chế độ xem trước (truyền confirm=true và dry_run=false để thực thi gỡ cài đặt thật).",
            },
            False,
        )

    res = schedule_detached_self_uninstall(remove_config=rm_cfg, remove_data=rm_data, port=port)
    res["plan"] = plan
    return 200, res, True


def _api_update_check_data(force: bool = False) -> Dict[str, Any]:
    from karius_academic_system.ops.updater import check_for_updates, get_rollback_target_version

    info = check_for_updates(force=force)
    info["rollback_target"] = get_rollback_target_version()
    return info


def _api_update_apply_data(
    body: Dict[str, Any],
    *,
    host: str = "127.0.0.1",
    port: int = 8765,
    stdlib: bool = True,
    shutdown_cb: Optional[Callable[[], None]] = None,
) -> Tuple[int, Dict[str, Any]]:
    from karius_academic_system.ops.updater import get_rollback_target_version, start_update_job

    target = str(body.get("target_version") or body.get("version") or "").strip()
    if bool(body.get("rollback", False)) and not target:
        target = get_rollback_target_version()
        if not target:
            return 400, {"detail": "Không tìm thấy phiên bản trước trong lịch sử cập nhật để quay về (Rollback)."}
    return start_update_job(
        target_version=target,
        force=bool(body.get("force", False)),
        dry_run=bool(body.get("dry_run", False)),
        auto_restart=bool(body.get("auto_restart", True)),
        host=host,
        port=port,
        stdlib=stdlib,
        reopen_window=(lc.get_runtime_ui_mode() == "pywebview"),
        shutdown_cb=shutdown_cb,
    )


def _api_update_job_data(job_id: str) -> Tuple[int, Dict[str, Any]]:
    from karius_academic_system.ops.updater import get_update_job

    job = get_update_job(job_id)
    if not job:
        return 404, {"detail": "Không tìm thấy tiến trình cập nhật."}
    return 200, job


def _api_update_skip_data(body: Dict[str, Any]) -> Dict[str, Any]:
    from karius_academic_system.ops.updater import skip_update_version

    return skip_update_version(str(body.get("version") or ""))


def _api_undo_list_data() -> Dict[str, Any]:
    with sc.StorageDB() as db:
        return {"batches": db.list_undo_batches(limit=30)}


def _api_undo_run_data(batch_id: str, execute: bool = False) -> Tuple[int, Dict[str, Any]]:
    drive = sc.create_backend() if execute else None
    with sc.StorageDB() as db:
        res = db.undo_batch(drive, batch_id, execute=execute)
    if not res.get("ok") and "Không tìm thấy" in str(res.get("error", "")):
        return 404, {"detail": res["error"]}
    return 200, res


class _LiveTaskBuffer(io.StringIO):
    """Bộ đệm đầu ra an toàn đa luồng cho phép Web UI đọc tiến độ `kas quet` theo thời gian thực."""

    def __init__(self, max_chars: int = 24_000) -> None:
        super().__init__()
        self._lock = threading.Lock()
        self._max_chars = max(2048, int(max_chars))
        self._chunks: List[str] = []
        self._total_len = 0

    def write(self, s: str) -> int:
        text = str(s or "")
        if not text:
            return 0
        with self._lock:
            self._chunks.append(text)
            self._total_len += len(text)
            if self._total_len > self._max_chars * 2:
                joined = "".join(self._chunks)[-self._max_chars :]
                self._chunks = [joined]
                self._total_len = len(joined)
        return len(text)

    def flush(self) -> None:
        return None

    def snapshot(self) -> str:
        with self._lock:
            if not self._chunks:
                return ""
            return "".join(self._chunks)[-self._max_chars :]


_TASKS_LIVE_BUFFERS: Dict[str, _LiveTaskBuffer] = {}


def _api_task_run_data(command: str, args: Optional[List[str]] = None) -> Tuple[int, Dict[str, Any]]:
    if command not in _ALLOWED_UI_COMMANDS:
        return 400, {"detail": f"Lệnh `{command}` không được hỗ trợ chạy trực tiếp từ Web UI."}
    arg_list = [str(a) for a in (args or [])]
    tid = uuid.uuid4().hex[:10]
    live_buf = _LiveTaskBuffer(max_chars=24_000)
    rec: Dict[str, Any] = {
        "id": tid,
        "command": command,
        "args": arg_list,
        "status": "running",
        "returncode": None,
        "started_utc": sc.now_utc_iso(),
        "finished_utc": "",
        "output": "",
    }
    with _TASKS_LOCK:
        _TASKS[tid] = rec
        _TASKS_LIVE_BUFFERS[tid] = live_buf

    def _worker() -> None:
        from karius_academic_system.cli.pipelines import invoke_module_in_process

        rc = 0
        try:
            with sc.capture_thread_output(live_buf):
                rc = invoke_module_in_process(command, arg_list)
        except BaseException as exc:
            live_buf.write(f"\n[LỖI] {exc}\n")
            rc = 1
        final_out = live_buf.snapshot()[-20_000:]
        with _TASKS_LOCK:
            _TASKS[tid]["status"] = "done" if rc == 0 else "failed"
            _TASKS[tid]["returncode"] = rc
            _TASKS[tid]["finished_utc"] = sc.now_utc_iso()
            _TASKS[tid]["output"] = final_out
            _TASKS_LIVE_BUFFERS.pop(tid, None)

    threading.Thread(target=_worker, daemon=True).start()
    return 200, dict(rec)


def _api_task_status_data(task_id: str) -> Tuple[int, Dict[str, Any]]:
    with _TASKS_LOCK:
        rec = _TASKS.get(task_id)
        if not rec:
            return 404, {"detail": "Không tìm thấy tác vụ."}
        out = dict(rec)
        live_buf = _TASKS_LIVE_BUFFERS.get(task_id)
    if live_buf is not None:
        out["output"] = live_buf.snapshot()[-20_000:]
    return 200, out

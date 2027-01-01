"""CLI commands for System, MCP & Plugins (`connect`, `mcp`, `doctor`, `plugins`, `settings`, `logs`, `kiem-thu`, `version`)."""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from karius_academic_system import __version__
from karius_academic_system import core as sc
from karius_academic_system.cli.commands import parse_rule_value
from karius_academic_system.cli.pipelines import invoke_module_in_process
from karius_academic_system.core.context import VaultContext
from karius_academic_system.store.sqlite_core import restore_database, snapshot_database


def _resolve_connect_invocation(argv: List[str]) -> Optional[Tuple[List[str], Dict[str, str]]]:
    """Resolve `python_mcp_hub.connect` for both PyPI wheel installs and source checkouts (L5 -> L6 isolated)."""
    base_env = {**os.environ, "PYTHONUTF8": "1"}
    if importlib.util.find_spec("python_mcp_hub.connect") is not None:
        return [sys.executable, "-m", "python_mcp_hub.connect", *argv], base_env
    here = Path(__file__).resolve()
    for depth in (4, 3):
        if len(here.parents) > depth:
            candidate_root = here.parents[depth]
            connect_script = candidate_root / "python_mcp_hub" / "connect.py"
            if connect_script.is_file():
                env = dict(base_env)
                src_dir = candidate_root / "src"
                if src_dir.is_dir():
                    prev_pp = env.get("PYTHONPATH", "")
                    env["PYTHONPATH"] = f"{src_dir}{os.pathsep}{prev_pp}" if prev_pp else str(src_dir)
                return [sys.executable, str(connect_script), *argv], env
    return None


def cmd_connect(argv: List[str]) -> int:
    """Invoke `python_mcp_hub.connect` via subprocess (preserving strict L5 -> L6 DAG isolation)."""
    resolved = _resolve_connect_invocation(argv)
    if resolved is None:
        sc.log(
            "[LỖI] Không tìm thấy `python_mcp_hub.connect`. "
            "Hãy chạy `kas-connect` hoặc cài lại gói `karius-academic-system`."
        )
        return 1
    cmd, env = resolved
    proc = subprocess.run(cmd, env=env, check=False)
    return int(proc.returncode)


def cmd_mcp(argv: List[str]) -> int:
    from karius_academic_system.ai.mcp_server import main as mcp_main

    return mcp_main(argv)


def cmd_db_snapshot(argv: List[str], *, prog: str = "kas doctor db-snapshot") -> int:
    ap = argparse.ArgumentParser(prog=prog, description="Tạo bản chụp SQLite trực tuyến kèm SHA-256 và kiểm tra toàn vẹn.")
    ap.add_argument("output", help="Đường dẫn tệp SQLite snapshot đích (.db)")
    ap.add_argument("--db", dest="db_path", default="", help="Đường dẫn tệp kas.db nguồn (mặc định dùng kho đang hoạt động)")
    ap.add_argument("--json", action="store_true", dest="as_json")
    args = ap.parse_args(argv)
    src_db = Path(args.db_path).expanduser().resolve() if args.db_path else VaultContext.active().db_path
    try:
        res = snapshot_database(src_db, Path(args.output))
    except (FileNotFoundError, ValueError, OSError) as exc:
        if args.as_json:
            print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2))
        else:
            sc.log(f"[DB SNAPSHOT] Lỗi: {exc}")
        return 1
    if args.as_json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        sc.log(f"[DB SNAPSHOT] Đã chụp {res['snapshot_path']} (sha256={res['sha256'][:16]}..., integrity={res['integrity_check']}).")
    return 0


def cmd_db_restore(argv: List[str], *, prog: str = "kas doctor db-restore") -> int:
    ap = argparse.ArgumentParser(prog=prog, description="Khôi phục cơ sở dữ liệu SQLite từ bản chụp sau khi xác minh SHA-256 và toàn vẹn.")
    ap.add_argument("snapshot", help="Đường dẫn tệp SQLite snapshot nguồn (.db)")
    ap.add_argument("--db", dest="db_path", default="", help="Đường dẫn tệp kas.db đích (mặc định dùng kho đang hoạt động)")
    ap.add_argument("--sha256", dest="expected_sha256", default="", help="Mã SHA-256 kỳ vọng (tự đọc sidecar .sha256.json nếu bỏ trống)")
    ap.add_argument("--json", action="store_true", dest="as_json")
    args = ap.parse_args(argv)
    target_db = Path(args.db_path).expanduser().resolve() if args.db_path else VaultContext.active().db_path
    try:
        res = restore_database(Path(args.snapshot), target_db, expected_sha256=args.expected_sha256)
    except Exception as exc:
        if args.as_json:
            print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2))
        else:
            sc.log(f"[DB RESTORE] Lỗi: {exc}")
        return 1
    if args.as_json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        sc.log(f"[DB RESTORE] Đã khôi phục {res['target_db']} (backup={res['backup_path'] or 'none'}, sha256_verified={res['sha256_verified']}).")
    return 0


def cmd_doctor(argv: List[str]) -> int:
    if argv and argv[0] == "db-snapshot":
        return cmd_db_snapshot(argv[1:])
    if argv and argv[0] == "db-restore":
        return cmd_db_restore(argv[1:])
    return invoke_module_in_process("doctor", argv)


def cmd_plugins(argv: List[str]) -> int:
    from karius_academic_system.core.plugins import main as plugins_main

    return plugins_main(argv)


def cmd_version(_argv: List[str]) -> int:
    sc.log(sc.describe())
    return 0


def cmd_doc_tep(argv: List[str]) -> int:
    return invoke_module_in_process("doc-tep", argv)


def cmd_settings(argv: List[str]) -> int:
    if argv and argv[0] == "db-snapshot":
        return cmd_db_snapshot(argv[1:])
    if argv and argv[0] == "db-restore":
        return cmd_db_restore(argv[1:])
    ap = argparse.ArgumentParser(prog="kas settings", description="Quản lý Cài đặt ứng dụng Karius Academic System (KAS).")
    sub = ap.add_subparsers(dest="action", required=True)
    sub.add_parser("show").add_argument("--json", action="store_true", dest="as_json")
    p_set = sub.add_parser("set")
    p_set.add_argument("key")
    p_set.add_argument("value")
    sub.add_parser("reset")
    sub.add_parser("check-update")
    sub.add_parser("db-snapshot", help="Tạo bản chụp SQLite trực tuyến kèm SHA-256")
    sub.add_parser("db-restore", help="Khôi phục SQLite từ bản chụp sau khi xác minh SHA-256")
    args = ap.parse_args(argv)

    if args.action == "show":
        st = sc.load_app_settings()
        if args.as_json:
            print(json.dumps({"settings": st.to_dict(), "paths": sc.get_system_paths_info()}, ensure_ascii=False, indent=2))
            return 0
        sc.log(f"Cài đặt phần mềm ({sc.app_settings_path()}):")
        for k, v in st.to_dict().items():
            sc.log(f"  - {k:26s}: {v}")
        return 0
    if args.action == "set":
        st = sc.load_app_settings()
        d = st.to_dict()
        if args.key not in d:
            sc.log(f"Mục cài đặt không hợp lệ: `{args.key}`.")
            return 1
        d[args.key] = parse_rule_value(args.key, args.value, d[args.key])
        new_st = sc.AppSettings.from_dict(d)
        saved = sc.save_app_settings(new_st)
        sc.log(f"Đã lưu cài đặt `{args.key}` = {new_st.to_dict()[args.key]!r} tại {saved}.")
        return 0
    if args.action == "reset":
        sc.reset_app_settings()
        sc.log("Đã khôi phục toàn bộ cài đặt KAS về mặc định.")
        return 0
    res = sc.check_latest_release(github_token=os.environ.get("GITHUB_TOKEN", ""))
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if res.get("ok") else 1


def cmd_logs(argv: List[str]) -> int:
    ap = argparse.ArgumentParser(prog="kas logs", description="Xem, lọc, dọn dẹp và xuất Nhật kí Hệ thống KAS.")
    sub = ap.add_subparsers(dest="action")
    p_show = sub.add_parser("show")
    p_show.add_argument("--level", default="")
    p_show.add_argument("--category", default="")
    p_show.add_argument("--q", default="")
    p_show.add_argument("--limit", type=int, default=60)
    p_show.add_argument("--json", action="store_true", dest="as_json")
    p_exp = sub.add_parser("export")
    p_exp.add_argument("--out", default="")
    p_exp.add_argument("--format", choices=["txt", "json"], default="txt")
    p_exp.add_argument("--level", default="")
    p_exp.add_argument("--limit", type=int, default=1000)
    sub.add_parser("clear")

    eff_argv = list(argv or ["show"])
    if eff_argv and eff_argv[0].startswith("-"):
        eff_argv = ["show", *eff_argv]
    args = ap.parse_args(eff_argv)
    act = args.action or "show"
    if act == "show":
        data = sc.list_logs(level=args.level, category=args.category, query=args.q, limit=args.limit)
        if args.as_json:
            print(json.dumps(data, ensure_ascii=False, indent=2))
            return 0
        c = data["counts"]
        sc.log(f"=== NHẬT KÍ HỆ THỐNG KAS v{__version__} === Tổng: {c['total']} | Lỗi: {c['errors']} | Cảnh báo: {c['warnings']}")
        for e in data["entries"]:
            print(f"[{e.get('ts', '')}] [{str(e.get('level', 'INFO')):<7}] [{e.get('source', '')}/{e.get('category', '')}] {e.get('message', '')}")
        return 0
    if act == "export":
        fname, _ctype, raw = sc.export_logs_bundle(fmt=args.format, level=args.level, limit=args.limit)
        out_path = Path(args.out).expanduser() if args.out else (Path.cwd() / fname)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(raw)
        sc.log(f"[LOGS] Đã xuất nhật kí ({sc.human_size(len(raw))}): {out_path.resolve()}")
        return 0
    res = sc.clear_logs()
    sc.log(f"[LOGS] Đã xóa {res['removed_files']} tệp nhật kí cũ trong {res['log_dir']}.")
    return 0


def cmd_tests(_argv: List[str]) -> int:
    root = Path(__file__).resolve().parents[4]
    test_dir = root / "tests"
    if not test_dir.exists():
        sc.log(f"Không tìm thấy thư mục kiểm thử tại {test_dir}.")
        return 1
    proc = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", str(test_dir), "-v"], cwd=str(root), check=False)
    return int(proc.returncode)


__all__ = [
    "cmd_connect",
    "cmd_db_restore",
    "cmd_db_snapshot",
    "cmd_doc_tep",
    "cmd_doctor",
    "cmd_logs",
    "cmd_mcp",
    "cmd_plugins",
    "cmd_settings",
    "cmd_tests",
    "cmd_version",
]

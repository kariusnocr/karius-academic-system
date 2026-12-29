"""Thin CLI dispatcher `kas` — Karius Academic System (KAS) v1.0.0 (25 Canonical Commands)."""

from __future__ import annotations

import argparse
import contextlib
import sys
from typing import Callable, Dict, List, Optional, Tuple

from karius_academic_system import APP_NAME, APP_SHORT, __version__
from karius_academic_system import core as sc
from karius_academic_system.cli.commands import brain_cmds, experience_cmds, studio_cmds, system_cmds, vault_cmds
from karius_academic_system.cli.pipelines import (
    MODULE_MAP,
    build_maintenance_steps,
    build_quick_steps,
    invoke_module_in_process,
    run_pipeline,
)

CommandFn = Callable[[List[str]], int]

CANONICAL_COMMANDS: Tuple[str, ...] = (
    # Pillar 1: Vault & Storage (8)
    "vault", "auth", "quet", "duyet", "db", "file", "bao-cao", "undo",
    # Pillar 2: Studio, Ingest, Hygiene & Naming (7)
    "studio", "nhap-du-lieu", "kiem-tra", "chuan-hoa", "dat-ten", "rules", "trung-lap",
    # Pillar 3: Knowledge Network & Second Brain (5)
    "brain", "danh-muc", "trich-dan", "tra-cuu", "sao-chep-di-chuyen",
    # Accumulated Experience Vault (1)
    "experience",
    # System, MCP & Plugins (4)
    "connect", "mcp", "doctor", "plugins",
)

_COMMAND_DISPATCH: Dict[str, CommandFn] = {
    # Vault & Storage
    "vault": vault_cmds.cmd_vault,
    "auth": vault_cmds.cmd_auth,
    "quet": vault_cmds.cmd_quet,
    "duyet": vault_cmds.cmd_duyet,
    "browse": vault_cmds.cmd_duyet,
    "db": vault_cmds.cmd_db,
    "file": vault_cmds.cmd_file,
    "tep": vault_cmds.cmd_file,
    "bao-cao": vault_cmds.cmd_bao_cao,
    "undo": vault_cmds.cmd_undo,
    # Studio, Ingest, Hygiene & Naming
    "studio": studio_cmds.cmd_studio,
    "so-hoa": studio_cmds.cmd_studio,
    "digitize": studio_cmds.cmd_studio,
    "xuong-so-hoa": studio_cmds.cmd_studio,
    "tai-lieu": studio_cmds.cmd_studio,
    "nhap-du-lieu": studio_cmds.cmd_nhap_du_lieu,
    "kiem-tra": studio_cmds.cmd_kiem_tra,
    "chuan-hoa": studio_cmds.cmd_chuan_hoa,
    "dat-ten": studio_cmds.cmd_dat_ten,
    "naming": studio_cmds.cmd_dat_ten,
    "danh-muc-chuan": lambda rest: studio_cmds.cmd_dat_ten(["danh-muc", *rest]),
    "rules": studio_cmds.cmd_rules,
    "trung-lap": studio_cmds.cmd_trung_lap,
    "ocr": studio_cmds.cmd_ocr,
    "phien-am": studio_cmds.cmd_transcribe,
    "transcribe": studio_cmds.cmd_transcribe,
    "smart-rules": studio_cmds.cmd_smart_rules,
    # Knowledge Network & Second Brain
    "brain": brain_cmds.cmd_brain,
    "mang-tri-thuc": brain_cmds.cmd_brain,
    "ghi-chu": brain_cmds.cmd_brain,
    "danh-muc": brain_cmds.cmd_danh_muc,
    "trich-dan": brain_cmds.cmd_trich_dan,
    "cite": brain_cmds.cmd_trich_dan,
    "tra-cuu": brain_cmds.cmd_tra_cuu,
    "sao-chep-di-chuyen": brain_cmds.cmd_sao_chep_di_chuyen,
    # Accumulated Experience Vault
    "experience": experience_cmds.cmd_experience,
    "kinh-nghiem": experience_cmds.cmd_experience,
    # System, MCP & Plugins
    "connect": system_cmds.cmd_connect,
    "ket-noi": system_cmds.cmd_connect,
    "mcp": system_cmds.cmd_mcp,
    "doctor": system_cmds.cmd_doctor,
    "plugins": system_cmds.cmd_plugins,
    "settings": system_cmds.cmd_settings,
    "logs": system_cmds.cmd_logs,
    "nhat-ki": system_cmds.cmd_logs,
    "doc-tep": system_cmds.cmd_doc_tep,
    "kiem-thu": system_cmds.cmd_tests,
    "version": system_cmds.cmd_version,
}


def _build_top_parser() -> argparse.ArgumentParser:
    choices = list(dict.fromkeys([*CANONICAL_COMMANDS, *_COMMAND_DISPATCH.keys(), "quy-trinh-nhanh", "bao-tri-dinh-ki"]))
    ap = argparse.ArgumentParser(
        prog="kas",
        description=f"{APP_NAME} ({APP_SHORT}) v{__version__} — 25 lệnh chuẩn cho Đa Kho, Số hóa Học thuật, Second Brain, Kinh nghiệm & MCP 2026-07-28.",
    )
    ap.add_argument("--kho", "--vault", dest="vault_slug", help="Chọn kho dữ liệu để thực thi lệnh")
    ap.add_argument("lenh", choices=choices, help="Lệnh hoặc quy trình cần chạy")
    ap.add_argument("--thuc-thi", action="store_true", help="Cho phép ghi lên kho ở quy trình phối hợp")
    ap.add_argument("--dong-y", action="store_true", help="Không hỏi xác nhận")
    ap.add_argument("--tai-len", action="store_true", help="Tải báo cáo lên [00] TỔNG QUAN/[02] NHẬT KÍ")
    ap.add_argument("--nhanh", help="Giới hạn phạm vi nhánh")
    ap.add_argument("--bo-qua-quet", action="store_true", help="Bỏ qua bước quét trong `quy-trinh-nhanh`")
    ap.add_argument("--tang-cuong", action="store_true", help="Dùng `--tang-cuong` cho bước quét trong `bao-tri-dinh-ki`")
    return ap


def _configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            with contextlib.suppress(Exception):
                stream.reconfigure(encoding="utf-8", errors="replace")


def main(argv: Optional[List[str]] = None) -> int:
    _configure_stdio()
    sc.install_global_exception_hooks()
    sc.refresh_system_path()
    raw_args = list(sys.argv[1:] if argv is None else argv)

    selected_vault: Optional[str] = None
    while len(raw_args) >= 2 and raw_args[0] in {"--kho", "--vault"}:
        selected_vault = raw_args[1]
        raw_args = raw_args[2:]
    if selected_vault:
        try:
            sc.activate_vault(selected_vault, persist=False)
        except KeyError as exc:
            sc.log(f"[LỖI] {exc} (dùng `kas vault list` để xem danh sách kho)")
            return 1

    ap = _build_top_parser()
    if not raw_args or raw_args[0] in {"-h", "--help"}:
        ap.print_help()
        return 0

    cmd, rest = raw_args[0], raw_args[1:]
    if (handler := _COMMAND_DISPATCH.get(cmd)) is not None:
        return int(handler(rest))
    if cmd in MODULE_MAP:
        return invoke_module_in_process(cmd, rest)

    args = ap.parse_args(raw_args)
    if args.lenh == "quy-trinh-nhanh":
        return run_pipeline("quy-trinh-nhanh", build_quick_steps(args.thuc_thi, args.dong_y, args.tai_len, args.nhanh, args.bo_qua_quet))
    if args.lenh == "bao-tri-dinh-ki":
        return run_pipeline("bao-tri-dinh-ki", build_maintenance_steps(args.thuc_thi, args.dong_y, args.tai_len, args.nhanh, args.tang_cuong))
    ap.print_help()
    return 1


if __name__ == "__main__":
    raise SystemExit(main())

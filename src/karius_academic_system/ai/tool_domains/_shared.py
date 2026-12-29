"""Tiện ích dùng chung cho các miền công cụ Agent/MCP (VaultContext, vault jail & annotations chuẩn MCP 2026-07-28)."""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any, Callable, Dict, List

from karius_academic_system.core.context import VaultContext
from karius_academic_system.store.sqlite_store import StorageDB

ToolHandler = Callable[[Dict[str, Any]], Dict[str, Any]]
ToolSpec = Dict[str, Any]

_TOOL_EXEC_CTX = threading.local()


def active_vault_context(*, policy_mode: str = "read_only") -> VaultContext:
    """Trả về `VaultContext` bất biến của kho đang kích hoạt (zero global `sc.*` state)."""
    return VaultContext.active(policy_mode=policy_mode)


def open_active_db() -> StorageDB:
    """Mở kết nối `StorageDB` thông qua `VaultContext.active()`."""
    return active_vault_context().open_db()


def _is_vault_jail_enforced() -> bool:
    return bool(getattr(_TOOL_EXEC_CTX, "enforce_vault_jail", False))


def _resolve_tool_path(raw: str, *, allow_data_dir: bool = True) -> Path:
    """Chuẩn hóa đường dẫn đầu vào công cụ Agent/MCP; giam chặt trong thư mục kho hoặc thư mục dữ liệu khi bật vault jail."""
    cleaned = str(raw or "").strip()
    if not cleaned:
        raise ValueError("Đường dẫn tệp/thư mục không được để trống.")
    target = Path(cleaned).expanduser().resolve()
    if not _is_vault_jail_enforced():
        return target

    ctx = active_vault_context()
    allowed_roots: List[Path] = []
    if ctx.source_kind == "local" and ctx.root:
        allowed_roots.append(Path(ctx.root).expanduser().resolve())
    if allow_data_dir and ctx.data_dir:
        allowed_roots.append(Path(ctx.data_dir).expanduser().resolve())
    if not allowed_roots:
        raise PermissionError("Chưa cấu hình kho cục bộ hợp lệ để kiểm soát phạm vi đường dẫn MCP.")
    for root in allowed_roots:
        try:
            target.relative_to(root)
            return target
        except ValueError:
            continue
    raise PermissionError(f"Từ chối đường dẫn nằm ngoài phạm vi kho/dữ liệu KAS được phép: `{cleaned}`")


def _ann(
    title: str,
    *,
    read_only: bool = True,
    destructive: bool = False,
    idempotent: bool = True,
    open_world: bool = False,
) -> Dict[str, Any]:
    return {
        "title": title,
        "readOnlyHint": read_only,
        "destructiveHint": destructive,
        "idempotentHint": idempotent,
        "openWorldHint": open_world,
    }


__all__ = [
    "ToolHandler",
    "ToolSpec",
    "_TOOL_EXEC_CTX",
    "_ann",
    "_is_vault_jail_enforced",
    "_resolve_tool_path",
    "active_vault_context",
    "open_active_db",
]

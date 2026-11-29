"""`VaultContext` — ngữ cảnh kho độc lập (không dùng biến toàn cục) + tìm kiếm xuyên nhiều kho.

`core/config.py` vẫn giữ các biến toàn cục (`ROOT_NAME`, `VAULT_SLUG`, …) làm mặt tiền tương thích cho CLI cũ; mã mới
(web, AI, MCP, đồng bộ) nên dùng `VaultContext` để thao tác trên nhiều kho đồng thời mà không phải kích hoạt/đổi kho.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional

from karius_academic_system.core import config as _cfg
from karius_academic_system.core.vaults import VaultConfig
from karius_academic_system.store.sqlite_store import StorageDB

_REGISTRY_LOCK = threading.Lock()


@dataclass(frozen=True)
class VaultContext:
    """Ảnh chụp bất biến mô tả một kho: hồ sơ cấu hình + thư mục dữ liệu + đường dẫn SQLite."""

    slug: str
    name: str
    source_kind: str
    root: str
    data_dir: Path
    db_path: Path
    config: Optional[VaultConfig] = field(default=None, compare=False, repr=False)

    @classmethod
    def from_vault(cls, vc: VaultConfig) -> "VaultContext":
        return cls(
            slug=vc.slug,
            name=vc.name or vc.slug,
            source_kind=vc.source_kind,
            root=vc.root,
            data_dir=_cfg.data_dir_for(vc.slug, create=False),
            db_path=_cfg.db_path_for(vc.slug),
            config=vc,
        )

    @classmethod
    def default(cls) -> "VaultContext":
        """Ngữ cảnh kho mặc định (khi chưa đăng ký kho nào)."""
        return cls(
            slug="",
            name="default",
            source_kind="local",
            root="",
            data_dir=_cfg.data_dir_for("", create=False),
            db_path=_cfg.db_path_for(""),
        )

    @classmethod
    def active(cls) -> "VaultContext":
        vc = _cfg.active_vault()
        return cls.from_vault(vc) if vc else cls.default()

    @classmethod
    def get(cls, slug: str) -> Optional["VaultContext"]:
        with _REGISTRY_LOCK:
            vc = _cfg.get_vault_registry().get_vault(slug)
        return cls.from_vault(vc) if vc else None

    @classmethod
    def all(cls) -> List["VaultContext"]:
        """Mọi kho đã đăng ký (Local + Google Drive), loại trùng cùng một tệp SQLite."""
        with _REGISTRY_LOCK:
            vaults = _cfg.get_vault_registry().list_vaults()
        out: List[VaultContext] = []
        seen_db: set = set()
        for vc in vaults:
            ctx = cls.from_vault(vc)
            key = str(ctx.db_path)
            if key in seen_db:
                continue
            seen_db.add(key)
            out.append(ctx)
        if not out:
            out.append(cls.default())
        return out

    def has_db(self) -> bool:
        return self.db_path.exists()

    def open_db(self) -> StorageDB:
        """Mở `StorageDB` của kho này (tạo mới nếu chưa có)."""
        return StorageDB(self.db_path)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "slug": self.slug,
            "name": self.name,
            "source_kind": self.source_kind,
            "root": self.root,
            "db_path": str(self.db_path),
            "has_index": self.has_db(),
        }


def iter_vault_dbs() -> Iterator["tuple[VaultContext, StorageDB]"]:
    """Duyệt (ngữ cảnh, DB) của mọi kho đã có cơ sở dữ liệu — không tạo DB rỗng cho kho chưa quét."""
    for ctx in VaultContext.all():
        if not ctx.has_db():
            continue
        db = ctx.open_db()
        try:
            yield ctx, db
        finally:
            db.close()


def cross_vault_search(
    query: str,
    *,
    scope: str = "all",
    limit: int = 50,
    slugs: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """
    Tìm kiếm hợp nhất xuyên mọi kho (tên tệp + nội dung toàn văn). Kết quả gắn `vault`/`vault_name`;
    khớp tên được xếp trước, khớp nội dung xếp theo điểm bm25 tăng dần.
    """
    lim = max(1, int(limit))
    scope = scope if scope in {"name", "content", "all"} else "all"
    name_hits: List[Dict[str, Any]] = []
    content_hits: List[Dict[str, Any]] = []
    searched: List[str] = []
    for ctx, db in iter_vault_dbs():
        if slugs and ctx.slug not in slugs:
            continue
        searched.append(ctx.slug or ctx.name)
        seen: set = set()
        if scope in {"name", "all"}:
            for h in db.search_fts(query, limit=lim):
                h.update(match="name", vault=ctx.slug, vault_name=ctx.name)
                seen.add(h["id"])
                name_hits.append(h)
        if scope in {"content", "all"}:
            for h in db.search_content_fts(query, limit=lim):
                if h["id"] in seen:
                    continue
                h.update(vault=ctx.slug, vault_name=ctx.name)
                content_hits.append(h)
    content_hits.sort(key=lambda h: float(h.get("score") or 0.0))
    results = (name_hits + content_hits)[:lim]
    return {"query": query, "scope": scope, "vaults_searched": searched, "count": len(results), "results": results}

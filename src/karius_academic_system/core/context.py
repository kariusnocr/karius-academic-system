"""`VaultContext` — immutable per-vault dependency-injection context & cross-vault search.

Strict 7-Layer DAG compliant (L1 `core` never imports L2 `store` at module top level;
`StorageDB` is imported lazily inside `open_db()`).
"""

from __future__ import annotations

import os
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Dict, Iterator, List, Optional

from karius_academic_system.core import config as _cfg
from karius_academic_system.core.vaults import VaultConfig, detect_vault_layout, slugify_vault

if TYPE_CHECKING:
    from karius_academic_system.store.sqlite_store import StorageDB

_REGISTRY_LOCK = threading.Lock()


@dataclass(frozen=True)
class VaultContext:
    """Immutable snapshot describing a vault: identity, root, data/DB paths, policy mode, and layout."""

    slug: str
    name: str
    source_kind: str
    root: str
    data_dir: Path
    db_path: Path
    policy_mode: str = "read_only"
    layout: str = "general"
    config: Optional[VaultConfig] = field(default=None, compare=False, repr=False)

    @property
    def root_id(self) -> str:
        """Canonical root identifier (`loc:.` for local vaults with a root path, otherwise `self.root`)."""
        if self.source_kind == "local" and self.root:
            return "loc:."
        return self.root

    @classmethod
    def from_vault(cls, vc: VaultConfig, *, policy_mode: str = "read_only") -> "VaultContext":
        return cls(
            slug=vc.slug,
            name=vc.name or vc.slug,
            source_kind=vc.source_kind,
            root=vc.root,
            data_dir=_cfg.data_dir_for(vc.slug, create=False),
            db_path=_cfg.db_path_for(vc.slug),
            policy_mode=policy_mode,
            layout=vc.effective_mode(),
            config=vc,
        )

    @classmethod
    def for_path(
        cls,
        root: Path,
        *,
        slug: str = "",
        name: str = "",
        data_dir: Optional[Path] = None,
        db_path: Optional[Path] = None,
        policy_mode: str = "read_only",
        layout: str = "",
    ) -> "VaultContext":
        """Build an isolated immutable `VaultContext` for any local directory without global state."""
        root_p = Path(root).expanduser().resolve()
        eff_name = (name or root_p.name or "vault").strip()
        eff_slug = slugify_vault(slug or eff_name)
        eff_layout = (layout or "").strip()
        if not eff_layout:
            if root_p.is_dir():
                fake_items = [
                    {
                        "id": f"loc:{child.name}",
                        "name": child.name,
                        "mimeType": "application/vnd.google-apps.folder" if child.is_dir() else "application/octet-stream",
                    }
                    for child in root_p.iterdir()
                ]
                eff_layout, _ = detect_vault_layout(fake_items, root_name=eff_name)
            else:
                eff_layout = "general"

        eff_data_dir = Path(data_dir).expanduser().resolve() if data_dir is not None else _cfg.data_dir_for(eff_slug, create=False)
        eff_db_path = Path(db_path).expanduser().resolve() if db_path is not None else (eff_data_dir / "kas.db")
        return cls(
            slug=eff_slug,
            name=eff_name,
            source_kind="local",
            root=str(root_p),
            data_dir=eff_data_dir,
            db_path=eff_db_path,
            policy_mode=policy_mode,
            layout=eff_layout,
            config=None,
        )

    @classmethod
    def default(cls, *, policy_mode: str = "read_only") -> "VaultContext":
        """Default context when no vault is registered (respecting env overrides from `load_config()`)."""
        cfg = _cfg.load_config()
        root_name = str(cfg.get("root_name") or "").strip() or "KAS VAULT"
        source_kind = str(cfg.get("vault_source_kind") or "local").strip() or "local"
        root = str(cfg.get("vault_root") or cfg.get("root_id") or "").strip()
        slug = str(cfg.get("vault_slug") or "").strip()
        layout = str(cfg.get("vault_mode") or "general").strip() or "general"
        return cls(
            slug=slug,
            name=root_name,
            source_kind=source_kind,
            root=root,
            data_dir=_cfg.data_dir_for(slug, create=False),
            db_path=_cfg.db_path_for(slug),
            policy_mode=policy_mode,
            layout=layout,
        )

    @classmethod
    def active(cls, *, policy_mode: str = "read_only") -> "VaultContext":
        vc = _cfg.active_vault()
        if vc is None:
            return cls.default(policy_mode=policy_mode)
        env_name = os.environ.get("KAS_ROOT_NAME", "").strip()
        env_root = os.environ.get("KAS_ROOT_ID", "").strip()
        if not env_name and not env_root:
            return cls.from_vault(vc, policy_mode=policy_mode)
        cfg = _cfg.load_config(vc.slug)
        return cls(
            slug=vc.slug,
            name=str(cfg.get("root_name") or vc.name or vc.slug),
            source_kind=str(cfg.get("vault_source_kind") or vc.source_kind),
            root=str(cfg.get("vault_root") or vc.root),
            data_dir=_cfg.data_dir_for(vc.slug, create=False),
            db_path=_cfg.db_path_for(vc.slug),
            policy_mode=policy_mode,
            layout=vc.effective_mode(),
            config=vc,
        )

    @classmethod
    def get(cls, slug: str, *, policy_mode: str = "read_only") -> Optional["VaultContext"]:
        with _REGISTRY_LOCK:
            vc = _cfg.get_vault_registry().get_vault(slug)
        return cls.from_vault(vc, policy_mode=policy_mode) if vc else None

    @classmethod
    def all(cls, *, policy_mode: str = "read_only") -> List["VaultContext"]:
        """All registered vaults deduplicated by SQLite DB path."""
        with _REGISTRY_LOCK:
            vaults = _cfg.get_vault_registry().list_vaults()
        out: List[VaultContext] = []
        seen_db: set[str] = set()
        for vc in vaults:
            ctx = cls.from_vault(vc, policy_mode=policy_mode)
            key = str(ctx.db_path)
            if key in seen_db:
                continue
            seen_db.add(key)
            out.append(ctx)
        if not out:
            out.append(cls.default(policy_mode=policy_mode))
        return out

    def has_db(self) -> bool:
        return self.db_path.exists()

    def open_db(self) -> "StorageDB":
        """Lazily import and open `StorageDB` for this vault."""
        from karius_academic_system.store.sqlite_store import StorageDB

        return StorageDB(self.db_path)

    def ensure_db(self) -> "StorageDB":
        """Ensure parent directories exist, initialize schema, and return an open `StorageDB`."""
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        return self.open_db()

    def to_dict(self) -> Dict[str, Any]:
        return {
            "slug": self.slug,
            "name": self.name,
            "source_kind": self.source_kind,
            "root": self.root,
            "db_path": str(self.db_path),
            "policy_mode": self.policy_mode,
            "layout": self.layout,
            "has_index": self.has_db(),
        }


def iter_vault_dbs() -> Iterator[tuple[VaultContext, "StorageDB"]]:
    """Iterate `(ctx, db)` across all vaults that already have a SQLite database."""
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
    """Unified name + content search across all indexed vaults."""
    lim = max(1, int(limit))
    scope = scope if scope in {"name", "content", "all"} else "all"
    name_hits: List[Dict[str, Any]] = []
    content_hits: List[Dict[str, Any]] = []
    searched: List[str] = []
    for ctx, db in iter_vault_dbs():
        if slugs and ctx.slug not in slugs:
            continue
        searched.append(ctx.slug or ctx.name)
        seen: set[str] = set()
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


__all__ = ["VaultContext", "cross_vault_search", "iter_vault_dbs"]

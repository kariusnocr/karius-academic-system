"""Động cơ Second Brain & Mạng lưới Liên kết Tri thức kiểu Obsidian (Knowledge Graph) — KAS v2.6.0.

Facade tương thích ngược 100%, ủy quyền cài đặt sang gói mô-đun `karius_academic_system.ops.kg`:
- `ops/kg/parser.py`: YAML frontmatter, wikilinks (`[[...]]`, `![[...]]`), typed relations, tags, headings/blocks.
- `ops/kg/templates.py`: `BUILTIN_TEMPLATES`, Zettelkasten CRUD, Daily Notes, Quick Capture & Saved Views.
- `ops/kg/algorithms.py`: Global/Ego-Graph, PageRank Hubs, Label Propagation, BFS Shortest Path, AI suggestions & Health Score.
- `ops/kg/obsidian_sync.py`: Nhập/xuất Obsidian Vault 2 chiều, rename cập nhật wikilinks, unlinked mentions & Auto-MOC.
"""

from __future__ import annotations

import json
from typing import Any, Dict, List, Optional

from karius_academic_system.ops.kg.algorithms import KGAlgorithmsMixin
from karius_academic_system.ops.kg.obsidian_sync import KGObsidianSyncMixin
from karius_academic_system.ops.kg.parser import (
    _BLOCK_ID_RE,
    _FENCED_CODE_RE,
    _FRONTMATTER_RE,
    _HEADING_RE,
    _HEX_COLOR_RE,
    _INLINE_CODE_RE,
    _INLINE_TAG_RE,
    _TYPED_REL_ALIASES,
    _WIKILINK_FULL_RE,
    VALID_NOTE_TYPES,
    VALID_RELATIONS,
    _extract_snippet,
    _mask_code_preserve_offsets,
    _node_canonical_id,
    _parse_yaml_scalar,
    _rewrite_wikilinks_on_rename,
    _seeded_xy,
    normalize_key,
    normalize_tag_name,
    parse_markdown_knowledge,
    parse_yaml_frontmatter,
)
from karius_academic_system.ops.kg.templates import BUILTIN_TEMPLATES, KGTemplatesMixin
from karius_academic_system.store.academic_store import AcademicStore
from karius_academic_system.store.sqlite_store import StorageDB


class KnowledgeGraphEngine(KGObsidianSyncMixin, KGAlgorithmsMixin, KGTemplatesMixin):
    """Động cơ Second Brain & Mạng lưới Tri thức KAS (tương thích 100% SQLite Schema v6)."""

    def __init__(self, db: Optional[StorageDB] = None) -> None:
        self._own = db is None
        self.db = db or StorageDB()
        self.astore = AcademicStore(self.db)
        self._ensure_builtin_templates()

    def close(self) -> None:
        if self._own:
            self.db.close()

    def __enter__(self) -> "KnowledgeGraphEngine":
        return self

    def __exit__(self, *args: Any) -> None:
        self.close()

    def build_graph(
        self,
        *,
        center: str = "",
        depth: int = 2,
        include_docs: bool = True,
        include_notes: bool = True,
        include_tags: bool = False,
        include_unresolved: bool = True,
        include_semantic: bool = False,
        note_type: str = "",
        tag: str = "",
        q: str = "",
        max_nodes: int = 350,
    ) -> Dict[str, Any]:
        """Xây dựng đồ thị mạng lưới tri thức (Toàn cục hoặc Cục bộ quanh 1 nút ở độ sâu `depth`)."""
        return super().build_graph(
            center=center,
            depth=depth,
            include_docs=include_docs,
            include_notes=include_notes,
            include_tags=include_tags,
            include_unresolved=include_unresolved,
            include_semantic=include_semantic,
            note_type=note_type,
            tag=tag,
            q=q,
            max_nodes=max_nodes,
        )


def main(argv: Optional[List[str]] = None) -> int:
    """Điểm vào gọn nhẹ cho `kas brain` (các thao tác nâng cao dùng MCP `kas_brain_*`)."""
    args = list(argv or [])
    action = args[0] if args else "stats"
    with KnowledgeGraphEngine() as kg:
        if action == "stats":
            res: Dict[str, Any] = kg.analyze_graph()
        elif action == "graph":
            res = kg.build_graph()
        elif action == "daily":
            res = kg.get_or_create_daily_note(args[1] if len(args) > 1 and not args[1].startswith("-") else None)
        elif action == "rebuild":
            res = kg.rebuild_graph(scan_vault_md="--scan-vault" in args)
        else:
            res = {"ok": False, "error": f"Lệnh `{action}` đã chuyển sang công cụ MCP `kas_brain_*`."}
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if res.get("ok", True) else 1


__all__ = [
    "BUILTIN_TEMPLATES",
    "KnowledgeGraphEngine",
    "VALID_NOTE_TYPES",
    "VALID_RELATIONS",
    "_BLOCK_ID_RE",
    "_FENCED_CODE_RE",
    "_FRONTMATTER_RE",
    "_HEADING_RE",
    "_HEX_COLOR_RE",
    "_INLINE_CODE_RE",
    "_INLINE_TAG_RE",
    "_TYPED_REL_ALIASES",
    "_WIKILINK_FULL_RE",
    "_extract_snippet",
    "_mask_code_preserve_offsets",
    "_node_canonical_id",
    "_parse_yaml_scalar",
    "_rewrite_wikilinks_on_rename",
    "_seeded_xy",
    "main",
    "normalize_key",
    "normalize_tag_name",
    "parse_markdown_knowledge",
    "parse_yaml_frontmatter",
]

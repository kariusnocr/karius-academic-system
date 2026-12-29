"""Gói mô-đun hóa Knowledge Graph & Second Brain (`karius_academic_system.ops.kg`).

Tách gọn từ `ops/knowledge_graph.py`:
- `parser.py`: YAML frontmatter, wikilinks (`[[...]]`, `![[...]]`), typed relations, tags, headings/blocks.
- `templates.py`: `BUILTIN_TEMPLATES`, CRUD Zettelkasten, FTS5/links, Daily Notes, Quick Capture & Saved Views.
- `algorithms.py`: Global/Ego-Graph, PageRank Hubs, Label Propagation, BFS Shortest Path, gợi ý AI & Health Score.
- `obsidian_sync.py`: Nhập/xuất Obsidian Vault 2 chiều, đổi tên tự cập nhật wikilinks, unlinked mentions & Auto-MOC.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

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

if TYPE_CHECKING:
    from karius_academic_system.ops.knowledge_graph import KnowledgeGraphEngine


def __getattr__(name: str) -> Any:
    if name == "KnowledgeGraphEngine":
        from karius_academic_system.ops.knowledge_graph import KnowledgeGraphEngine as _Engine

        return _Engine
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = [
    "BUILTIN_TEMPLATES",
    "KGAlgorithmsMixin",
    "KGObsidianSyncMixin",
    "KGTemplatesMixin",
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
    "normalize_key",
    "normalize_tag_name",
    "parse_markdown_knowledge",
    "parse_yaml_frontmatter",
]

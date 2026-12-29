"""Single canonical Knowledge Graph relation weights (`ops/kg/weights.py`).

Shared by Personalized PageRank (`ops/graph_ppr.py`) and Hybrid RAG v2 (`ai/rag/`).
"""

from __future__ import annotations

from typing import Dict

DEFAULT_RELATION_WEIGHT: float = 0.85

KG_RELATION_WEIGHTS: Dict[str, float] = {
    "contradicts": 1.35,
    "supports": 1.20,
    "cites": 1.15,
    "extends": 1.10,
    "prevents_bug": 1.10,
    "supersedes": 1.05,
    "applies_to": 1.00,
    "part_of": 1.00,
    "references": 1.00,
    "annotates": 0.95,
    "related": 0.85,
    "wikilink": 0.80,
    "embed": 0.80,
    "semantic": 0.65,
}


def get_relation_weight(relation: str, default: float = DEFAULT_RELATION_WEIGHT) -> float:
    """Return canonical weight for a Knowledge Graph relation type."""
    key = str(relation or "").strip().lower()
    return float(KG_RELATION_WEIGHTS.get(key, default))


__all__ = [
    "DEFAULT_RELATION_WEIGHT",
    "KG_RELATION_WEIGHTS",
    "get_relation_weight",
]

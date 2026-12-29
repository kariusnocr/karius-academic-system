"""Modular command handlers for `kas` CLI (25 canonical commands across 5 domain modules)."""

from __future__ import annotations

import json
from typing import Any


def parse_rule_value(key: str, raw: str, current: Any) -> Any:
    """Parse CLI string values matching the target setting/rule field type."""
    if isinstance(current, bool):
        return raw.strip().lower() in {"1", "true", "yes", "on", "co", "bat"}
    if isinstance(current, int):
        return int(raw.strip())
    if isinstance(current, list):
        txt = raw.strip()
        if txt.startswith("["):
            return json.loads(txt)
        return [x.strip() for x in txt.split(",") if x.strip()]
    if isinstance(current, dict):
        return json.loads(raw)
    return raw


__all__ = ["parse_rule_value"]

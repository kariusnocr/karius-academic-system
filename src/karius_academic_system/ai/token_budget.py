"""8-Layer Token Optimizer: Policy, Local Token Ledger, Payload Compression & 3-Stage Zoom-In (`ai/token_budget.py`, L5)."""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Dict, List, Literal, Mapping, Optional, Sequence, Set, Tuple

from karius_academic_system.foundation.redaction import redact_text
from karius_academic_system.foundation.token_utils import estimate_tokens, truncate_to_token_budget

VerbosityMode = Literal["compact", "standard", "full"]
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?。！？])\s+|\n+")
_WS_NORM_RE = re.compile(r"\s+")
_VERBOSITY_FIELD_CAPS: Dict[str, int] = {"compact": 350, "standard": 800, "full": 4000}


class TokenBudgetExceededError(RuntimeError):
    """Circuit breaker raised when session token usage would exceed `max_session_tokens`."""

    def __init__(self, message: str, *, used_tokens: int, limit_tokens: int, operation: str = "") -> None:
        super().__init__(message)
        self.used_tokens = int(used_tokens)
        self.limit_tokens = int(limit_tokens)
        self.operation = str(operation or "")


@dataclass(frozen=True)
class TokenBudgetPolicy:
    """Declarative token budget policy for MCP tool outputs and context packing."""

    verbosity: VerbosityMode = "compact"
    max_context_tokens: int = 4000
    max_tool_output_tokens: int = 1200
    max_session_tokens: int = 0
    offline_only: bool = False
    prefix_stable_ordering: bool = True

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_args(cls, args: Mapping[str, Any]) -> "TokenBudgetPolicy":
        raw_v = str(args.get("verbosity") or "compact").strip().lower()
        verbosity: VerbosityMode = raw_v if raw_v in {"compact", "standard", "full"} else "compact"  # type: ignore[assignment]
        max_ctx = max(200, int(args.get("max_context_tokens") or 4000))
        return cls(
            verbosity=verbosity,
            max_context_tokens=max_ctx,
            max_tool_output_tokens=max(120, int(args.get("max_tool_output_tokens") or min(1200, max_ctx))),
            max_session_tokens=max(0, int(args.get("max_session_tokens") or 0)),
            offline_only=bool(args.get("offline_only", False)),
            prefix_stable_ordering=bool(args.get("prefix_stable_ordering", True)),
        )


@dataclass
class TokenLedger:
    """In-memory and optional local JSONL token usage ledger with redaction and circuit breaker (0 telemetry)."""

    policy: TokenBudgetPolicy = field(default_factory=TokenBudgetPolicy)
    session_id: str = "local"
    ledger_path: Optional[Path] = None
    entries: List[Dict[str, Any]] = field(default_factory=list)
    total_input_tokens: int = 0
    total_output_tokens: int = 0
    total_saved_tokens: int = 0

    @property
    def total_tokens(self) -> int:
        return self.total_input_tokens + self.total_output_tokens

    def remaining_tokens(self) -> Optional[int]:
        return max(0, self.policy.max_session_tokens - self.total_tokens) if self.policy.max_session_tokens > 0 else None

    def check_budget(self, additional_tokens: int = 0, *, operation: str = "") -> None:
        limit = int(self.policy.max_session_tokens or 0)
        projected = self.total_tokens + max(0, int(additional_tokens))
        if limit > 0 and projected > limit:
            raise TokenBudgetExceededError(
                f"Token session budget exceeded for `{operation or 'operation'}`: {projected} > {limit} tokens.",
                used_tokens=projected, limit_tokens=limit, operation=operation,
            )

    def record(
        self, operation: str, *, input_tokens: int = 0, output_tokens: int = 0,
        saved_tokens: int = 0, note: str = "", enforce_limit: bool = True,
    ) -> Dict[str, Any]:
        in_tok, out_tok, sav_tok = max(0, int(input_tokens)), max(0, int(output_tokens)), max(0, int(saved_tokens))
        clean_op, _ = redact_text(str(operation or "op"))
        clean_note, _ = redact_text(str(note or ""))
        if enforce_limit:
            self.check_budget(in_tok + out_tok, operation=clean_op)
        self.total_input_tokens += in_tok
        self.total_output_tokens += out_tok
        self.total_saved_tokens += sav_tok
        entry: Dict[str, Any] = {
            "ts_utc": datetime.now(UTC).isoformat(), "session_id": self.session_id, "operation": clean_op[:120],
            "input_tokens": in_tok, "output_tokens": out_tok, "saved_tokens": sav_tok,
            "cumulative_tokens": self.total_tokens, "note": clean_note[:200],
        }
        self.entries.append(entry)
        if self.ledger_path is not None:
            p = Path(self.ledger_path)
            p.parent.mkdir(parents=True, exist_ok=True)
            with p.open("a", encoding="utf-8", newline="\n") as fh:
                fh.write(json.dumps(entry, ensure_ascii=False, sort_keys=True) + "\n")
        return entry

    def summary(self) -> Dict[str, Any]:
        return {
            "session_id": self.session_id, "entries_count": len(self.entries),
            "total_input_tokens": self.total_input_tokens, "total_output_tokens": self.total_output_tokens,
            "total_tokens": self.total_tokens, "total_saved_tokens": self.total_saved_tokens,
            "max_session_tokens": self.policy.max_session_tokens, "remaining_tokens": self.remaining_tokens(),
        }


def _is_empty_value(val: Any) -> bool:
    return val is None or (isinstance(val, str) and not val.strip()) or (isinstance(val, (list, dict, tuple, set)) and len(val) == 0)


def _cap_string(text: str, field_cap: int, *, uri_handle: str) -> Tuple[str, int]:
    est = estimate_tokens(text)
    if est <= field_cap:
        return text, 0
    omitted = max(1, est - field_cap)
    marker = f" [... truncated ~{omitted} tokens{f'; full: {uri_handle}' if uri_handle else ''}]"
    trimmed = truncate_to_token_budget(text, max(24, field_cap - estimate_tokens(marker)), suffix=marker)
    return trimmed, max(0, est - estimate_tokens(trimmed))


def _compress_node(node: Any, policy: TokenBudgetPolicy, *, field_cap: int, prefix: str, path: str, handles: List[str]) -> Any:
    if isinstance(node, str):
        uri = f"{prefix}#{path}" if (prefix and path) else prefix
        out_s, saved = _cap_string(node, field_cap, uri_handle=uri)
        if saved > 0 and uri:
            handles.append(uri)
        return out_s
    if isinstance(node, dict):
        keys = sorted(node.keys(), key=str) if policy.prefix_stable_ordering else list(node.keys())
        out_d: Dict[Any, Any] = {}
        for k in keys:
            v = node[k]
            if policy.verbosity == "compact" and _is_empty_value(v) and str(k) != "ok":
                continue
            comp_v = _compress_node(v, policy, field_cap=field_cap, prefix=prefix, path=f"{path}.{k}" if path else str(k), handles=handles)
            if policy.verbosity == "compact" and _is_empty_value(comp_v) and str(k) != "ok":
                continue
            out_d[k] = comp_v
        return out_d
    if isinstance(node, list):
        item_cap = 20 if policy.verbosity == "compact" else (50 if policy.verbosity == "standard" else len(node))
        out_l = [_compress_node(it, policy, field_cap=field_cap, prefix=prefix, path=f"{path}[{i}]", handles=handles) for i, it in enumerate(node[:item_cap])]
        if len(node) > item_cap:
            out_l.append({"_truncated_items": len(node) - item_cap, **({"_resource": f"{prefix}#{path}"} if prefix else {})})
        return out_l
    return node


def compress_tool_payload(data: Any, policy: Optional[TokenBudgetPolicy] = None, *, resource_uri_prefix: str = "") -> Any:
    """Compress MCP tool output per `TokenBudgetPolicy` with deterministic prefix-stable key order."""
    pol = policy or TokenBudgetPolicy()
    base_cap = min(_VERBOSITY_FIELD_CAPS.get(pol.verbosity, 350), max(80, pol.max_tool_output_tokens))
    handles: List[str] = []
    compressed = _compress_node(data, pol, field_cap=base_cap, prefix=resource_uri_prefix, path="", handles=handles)
    est_total = estimate_tokens(json.dumps(compressed, ensure_ascii=False, sort_keys=pol.prefix_stable_ordering))
    if est_total > pol.max_tool_output_tokens and base_cap > 96:
        tighter = max(64, int(base_cap * (pol.max_tool_output_tokens / float(max(1, est_total))) * 0.85))
        handles.clear()
        compressed = _compress_node(data, pol, field_cap=tighter, prefix=resource_uri_prefix, path="", handles=handles)
    if isinstance(compressed, dict) and handles:
        compressed["_truncated_handles"] = list(dict.fromkeys(handles))
        if pol.prefix_stable_ordering:
            compressed = {k: compressed[k] for k in sorted(compressed.keys(), key=str)}
    return compressed


def _chunk_text(chunk: Mapping[str, Any]) -> str:
    return str(chunk.get("text") or chunk.get("text_content") or chunk.get("content") or chunk.get("snippet") or "").strip()


def _chunk_header(chunk: Mapping[str, Any], idx: int) -> str:
    title = str(chunk.get("heading") or chunk.get("title") or chunk.get("name") or f"Chunk {idx + 1}").strip()
    loc = str(chunk.get("locator") or (f"p.{chunk['page_no']}" if chunk.get("page_no") else "")).strip()
    return f"[{loc}] {title}" if loc else title


def pack_context_zoom_in(chunks: Sequence[Mapping[str, Any]], *, max_tokens: int = 4000, stage: int = 2) -> Dict[str, Any]:
    """3-stage Zoom-In context packer: 1=outline, 2=deduped sentence-boundary slices, 3=full."""
    eff_stage, budget = (1 if stage <= 1 else (3 if stage >= 3 else 2)), max(50, int(max_tokens))
    packed: List[Dict[str, Any]] = []
    seen_sents: Set[str] = set()
    used = dropped = deduped = 0
    for idx, ch in enumerate(chunks):
        raw_txt, header = _chunk_text(ch), _chunk_header(ch, idx)
        if not raw_txt:
            continue
        if eff_stage == 1:
            first_sent = next((s.strip() for s in _SENTENCE_SPLIT_RE.split(raw_txt) if s.strip()), raw_txt)
            rendered = f"- {header}: {truncate_to_token_budget(first_sent, 28, suffix='...')}"
        elif eff_stage == 2:
            kept: List[str] = []
            for sent in (s.strip() for s in _SENTENCE_SPLIT_RE.split(raw_txt) if s.strip()):
                fp = _WS_NORM_RE.sub(" ", sent.lower())
                if fp in seen_sents:
                    deduped += 1
                    continue
                seen_sents.add(fp)
                if used + estimate_tokens(f"{header}\n" + " ".join([*kept, sent])) > budget:
                    break
                kept.append(sent)
            if not kept:
                dropped += 1
                continue
            rendered = f"{header}\n" + " ".join(kept)
        else:
            rem = budget - used
            if rem <= 12:
                dropped += 1
                continue
            rendered = f"{header}\n{raw_txt}"
            if estimate_tokens(rendered) > rem:
                rendered = truncate_to_token_budget(rendered, rem, suffix=" [... truncated]")
        tok_cost = estimate_tokens(rendered)
        if used + tok_cost > budget:
            dropped += 1
            continue
        used += tok_cost
        packed.append({"index": idx, "header": header, "tokens": tok_cost, "text": rendered})
    return {
        "stage": eff_stage, "max_tokens": budget, "used_tokens": used, "packed_count": len(packed),
        "dropped_count": dropped, "deduped_sentences": deduped, "chunks": packed,
        "text": "\n\n".join(p["text"] for p in packed),
    }


__all__ = [
    "TokenBudgetExceededError", "TokenBudgetPolicy", "TokenLedger", "VerbosityMode",
    "compress_tool_payload", "estimate_tokens", "pack_context_zoom_in",
]

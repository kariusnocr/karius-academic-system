"""MCP `2026-07-28` Bidirectional Protocol Helpers: Client Capabilities, Sampling & Elicitation (L5)."""

from __future__ import annotations

import itertools
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple, Union

_ALLOWED_ELICITATION_TYPES = frozenset({"string", "number", "integer", "boolean", "array"})
_VALID_ELICITATION_ACTIONS = frozenset({"accept", "decline", "cancel"})
_REQUEST_COUNTER = itertools.count(1)


@dataclass(frozen=True)
class McpClientCapabilities:
    """Negotiated MCP client capabilities parsed from `initialize` params."""

    sampling: bool = False
    elicitation: bool = False
    roots: bool = False
    transport: str = "stdio"
    client_name: str = ""
    client_version: str = ""
    raw_capabilities: Mapping[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "sampling": self.sampling, "elicitation": self.elicitation, "roots": self.roots,
            "transport": self.transport, "client_name": self.client_name, "client_version": self.client_version,
        }


def _cap_enabled(raw_caps: Mapping[str, Any], key: str) -> bool:
    return key in raw_caps and raw_caps.get(key) not in (None, False)


def parse_client_capabilities(params: Optional[Mapping[str, Any]], *, transport: str = "stdio") -> McpClientCapabilities:
    """Parse `capabilities` and `clientInfo` from an MCP `initialize` request."""
    data: Mapping[str, Any] = params if isinstance(params, Mapping) else {}
    raw_caps_val = data.get("capabilities")
    raw_caps: Mapping[str, Any] = raw_caps_val if isinstance(raw_caps_val, Mapping) else {}
    cinfo_val = data.get("clientInfo")
    cinfo: Mapping[str, Any] = cinfo_val if isinstance(cinfo_val, Mapping) else {}
    norm_tr = "http" if str(transport or "stdio").strip().lower() == "http" else "stdio"
    return McpClientCapabilities(
        sampling=_cap_enabled(raw_caps, "sampling"),
        elicitation=_cap_enabled(raw_caps, "elicitation"),
        roots=_cap_enabled(raw_caps, "roots"),
        transport=norm_tr,
        client_name=str(cinfo.get("name") or ""),
        client_version=str(cinfo.get("version") or ""),
        raw_capabilities=dict(raw_caps),
    )


class McpProtocolSession:
    """Per-session capability tracker and optional bidirectional request bridge."""

    def __init__(
        self, *, transport: str = "stdio", capabilities: Optional[McpClientCapabilities] = None,
        requester: Optional[Callable[[Dict[str, Any]], Any]] = None,
        enable_sampling: bool = True, enable_elicitation: bool = True,
    ) -> None:
        self.transport = "http" if str(transport or "stdio").strip().lower() == "http" else "stdio"
        self.capabilities = capabilities or McpClientCapabilities(transport=self.transport)
        self.requester = requester
        self.enable_sampling = bool(enable_sampling)
        self.enable_elicitation = bool(enable_elicitation)

    def update_capabilities(self, caps: McpClientCapabilities) -> None:
        self.capabilities = caps

    def supports_sampling(self) -> bool:
        return self.enable_sampling and self.transport != "http" and self.capabilities.sampling and callable(self.requester)

    def supports_elicitation(self) -> bool:
        return self.enable_elicitation and self.transport != "http" and self.capabilities.elicitation and callable(self.requester)

    def next_request_id(self) -> str:
        return f"kas-srv-{next(_REQUEST_COUNTER)}"

    def snapshot(self) -> Dict[str, Any]:
        return {
            **self.capabilities.to_dict(), "sampling_active": self.supports_sampling(),
            "elicitation_active": self.supports_elicitation(),
            "enable_sampling": self.enable_sampling, "enable_elicitation": self.enable_elicitation,
        }


def build_sampling_request(
    messages: Sequence[Mapping[str, Any]], *, system_prompt: str = "", max_tokens: int = 1024,
    model_preferences: Optional[Mapping[str, Any]] = None, temperature: Optional[float] = None,
    stop_sequences: Optional[Sequence[str]] = None, include_context: str = "none",
    request_id: Optional[Union[str, int]] = None,
) -> Dict[str, Any]:
    """Build a JSON-RPC 2.0 MCP `sampling/createMessage` request."""
    norm_msgs: List[Dict[str, Any]] = []
    for msg in messages:
        role = str(msg.get("role") or "user").strip().lower()
        content = msg.get("content")
        norm_msgs.append({"role": role if role in {"user", "assistant"} else "user", "content": {"type": "text", "text": content} if isinstance(content, str) else content})
    params: Dict[str, Any] = {"messages": norm_msgs, "maxTokens": max(1, min(32768, int(max_tokens or 1024))), "includeContext": str(include_context or "none")}
    if system_prompt:
        params["systemPrompt"] = str(system_prompt)
    if model_preferences:
        params["modelPreferences"] = dict(model_preferences)
    if temperature is not None:
        params["temperature"] = float(temperature)
    if stop_sequences:
        params["stopSequences"] = [str(s) for s in stop_sequences]
    return {"jsonrpc": "2.0", "id": request_id if request_id is not None else f"kas-srv-{next(_REQUEST_COUNTER)}", "method": "sampling/createMessage", "params": params}


def _validate_flat_elicitation_schema(schema: Mapping[str, Any]) -> Dict[str, Any]:
    props = schema.get("properties")
    if str(schema.get("type") or "") != "object" or not isinstance(props, Mapping):
        raise ValueError("MCP elicitation schema must be a flat JSON Schema object with 'properties'.")
    for prop_name, prop_def in props.items():
        if not isinstance(prop_def, Mapping) or str(prop_def.get("type") or "") not in _ALLOWED_ELICITATION_TYPES:
            raise ValueError(f"Unsupported elicitation property schema for {prop_name!r} (nested objects forbidden).")
    return dict(schema)


def build_elicitation_request(
    message: str, requested_schema: Mapping[str, Any], *, request_id: Optional[Union[str, int]] = None
) -> Dict[str, Any]:
    """Build a JSON-RPC 2.0 MCP `elicitation/create` request with flat schema validation."""
    rid = request_id if request_id is not None else f"kas-srv-{next(_REQUEST_COUNTER)}"
    return {"jsonrpc": "2.0", "id": rid, "method": "elicitation/create", "params": {"message": str(message or "").strip(), "requestedSchema": _validate_flat_elicitation_schema(requested_schema)}}


def _extract_sampling_text(resp: Any) -> Tuple[str, str, str]:
    if isinstance(resp, str):
        return resp, "", ""
    if not isinstance(resp, Mapping):
        return "", "", ""
    res_val = resp.get("result")
    body: Mapping[str, Any] = res_val if isinstance(res_val, Mapping) else resp
    content, text = body.get("content"), ""
    if isinstance(content, Mapping):
        text = str(content.get("text") or "")
    elif isinstance(content, list):
        text = "\n".join(str(c.get("text") or "") for c in content if isinstance(c, Mapping))
    elif isinstance(body.get("text"), str):
        text = str(body.get("text") or "")
    return text, str(body.get("model") or ""), str(body.get("stopReason") or "")


def invoke_client_sampling(
    session: Optional[McpProtocolSession], messages: Sequence[Mapping[str, Any]], *, system_prompt: str = "",
    max_tokens: int = 1024, model_preferences: Optional[Mapping[str, Any]] = None, temperature: Optional[float] = None,
    stop_sequences: Optional[Sequence[str]] = None, include_context: str = "none", fallback: Any = None,
) -> Dict[str, Any]:
    """Invoke MCP client sampling when negotiated over bidirectional transport, else safe fallback."""
    req = build_sampling_request(
        messages, system_prompt=system_prompt, max_tokens=max_tokens, model_preferences=model_preferences,
        temperature=temperature, stop_sequences=stop_sequences, include_context=include_context,
        request_id=session.next_request_id() if session is not None else None,
    )
    if session is None or not session.supports_sampling() or session.requester is None:
        reason = "unidirectional_http_transport" if (session is not None and session.transport == "http") else "client_lacks_sampling_capability"
        return {"ok": False, "supported": False, "reason": reason, "fallback": fallback, "request": req}
    try:
        raw = session.requester(req)
        if isinstance(raw, Mapping) and "error" in raw:
            return {"ok": False, "supported": True, "error": raw["error"], "fallback": fallback}
        text, model, stop_reason = _extract_sampling_text(raw)
        return {"ok": True, "supported": True, "text": text, "model": model, "stopReason": stop_reason, "raw": raw}
    except Exception as exc:
        return {"ok": False, "supported": True, "error": str(exc), "fallback": fallback}


def invoke_client_elicitation(
    session: Optional[McpProtocolSession], message: str, requested_schema: Mapping[str, Any], *, fallback: Any = None
) -> Dict[str, Any]:
    """Invoke MCP client elicitation when negotiated over bidirectional transport, else safe fallback."""
    req = build_elicitation_request(message, requested_schema, request_id=session.next_request_id() if session is not None else None)
    if session is None or not session.supports_elicitation() or session.requester is None:
        reason = "unidirectional_http_transport" if (session is not None and session.transport == "http") else "client_lacks_elicitation_capability"
        return {"ok": False, "supported": False, "reason": reason, "fallback": fallback, "request": req}
    try:
        raw = session.requester(req)
        if isinstance(raw, Mapping) and "error" in raw:
            return {"ok": False, "supported": True, "action": "cancel", "error": raw["error"], "fallback": fallback}
        res_val = raw.get("result") if isinstance(raw, Mapping) else None
        body: Mapping[str, Any] = res_val if isinstance(res_val, Mapping) else (raw if isinstance(raw, Mapping) else {})
        action = str(body.get("action") or "cancel").strip().lower()
        if action not in _VALID_ELICITATION_ACTIONS:
            action = "cancel"
        content_val = body.get("content")
        content = dict(content_val) if isinstance(content_val, Mapping) else {}
        return {"ok": action == "accept", "supported": True, "action": action, "content": content, "fallback": None if action == "accept" else fallback, "raw": raw}
    except Exception as exc:
        return {"ok": False, "supported": True, "action": "cancel", "error": str(exc), "fallback": fallback}


__all__ = [
    "McpClientCapabilities", "McpProtocolSession", "build_elicitation_request", "build_sampling_request",
    "invoke_client_elicitation", "invoke_client_sampling", "parse_client_capabilities",
]

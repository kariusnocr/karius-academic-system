"""Opt-In OAuth 2.1 + PKCE (S256) + RFC 9728 + RFC 8707 Guard for KAS Team Gateway (L6).

100% pure-Python stdlib implementation (zero external JWT/HTTP dependencies):
- RFC 9728 Protected Resource Metadata document (`/.well-known/oauth-protected-resource`).
- RFC 7636 PKCE `S256` challenge computation and constant-time verification.
- HS256 JWT issuance (for local development & tests) and strict verification:
  * Rejects `alg: none` and non-HS256 algorithms.
  * Constant-time HMAC-SHA256 signature verification (`hmac.compare_digest`).
  * Temporal `exp` / `nbf` validation with configurable leeway.
  * Optional `iss` issuer pinning.
  * RFC 8707 exact `aud` / `resource` indicator binding (anti confused-deputy replay).
  * Granular scope enforcement (`vault:read`, `vault:write`, `experience:read`, `experience:write`)
    with RFC 6750 / RFC 9728 `WWW-Authenticate` response headers.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import math
import os
import re
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple
from urllib.parse import urlparse

SUPPORTED_SCOPES: Tuple[str, ...] = (
    "vault:read",
    "vault:write",
    "experience:read",
    "experience:write",
)
PROTECTED_RESOURCE_METADATA_PATH = "/.well-known/oauth-protected-resource"
RESOURCE_DOCUMENTATION_URL = "https://kariusnocr.github.io/karius-academic-system/docs.html"
ENV_HMAC_SECRET = "KAS_OAUTH2_HMAC_SECRET"

PKCE_VERIFIER_MIN_LEN = 43
PKCE_VERIFIER_MAX_LEN = 128
_PKCE_VERIFIER_RE = re.compile(r"^[A-Za-z0-9\-._~]{43,128}$")
_B64URL_RE = re.compile(r"^[A-Za-z0-9_-]+$")
_HEADER_UNSAFE_RE = re.compile(r'["\\\r\n]')


@dataclass(frozen=True)
class OAuth2TeamConfig:
    """Opt-in OAuth 2.1 Team Gateway configuration (disabled by default)."""

    enabled: bool = False
    resource_uri: str = "http://127.0.0.1:8765/mcp"
    authorization_servers: Tuple[str, ...] = ()
    expected_issuer: str = ""
    hmac_secret: str = ""
    leeway_seconds: int = 30


@dataclass(frozen=True)
class OAuth2AuthResult:
    """Result of OAuth 2.1 Bearer JWT verification and scope enforcement."""

    ok: bool
    status: int
    error: str = ""
    error_description: str = ""
    subject: str = ""
    scopes: Tuple[str, ...] = ()
    claims: Dict[str, Any] = field(default_factory=dict)
    www_authenticate: str = ""


def _sanitize_header_param(value: str) -> str:
    return _HEADER_UNSAFE_RE.sub("", str(value or "").strip())


def resolve_hmac_secret(cfg: OAuth2TeamConfig) -> str:
    """Resolve HMAC signing secret from config or `KAS_OAUTH2_HMAC_SECRET` env var."""
    return (cfg.hmac_secret or os.environ.get(ENV_HMAC_SECRET) or "").strip()


def build_resource_metadata_url(resource_uri: str) -> str:
    """Build `<origin>/.well-known/oauth-protected-resource` URL per RFC 9728."""
    parsed = urlparse((resource_uri or "").strip())
    origin = f"{parsed.scheme.lower()}://{parsed.netloc}" if parsed.scheme and parsed.netloc else "http://127.0.0.1:8765"
    return f"{origin}{PROTECTED_RESOURCE_METADATA_PATH}"


def build_protected_resource_metadata(cfg: OAuth2TeamConfig) -> Dict[str, Any]:
    """Build RFC 9728 Protected Resource Metadata payload."""
    auth_servers = list(cfg.authorization_servers)
    if not auth_servers and cfg.expected_issuer:
        auth_servers = [cfg.expected_issuer]
    return {
        "resource": cfg.resource_uri,
        "authorization_servers": auth_servers,
        "bearer_methods_supported": ["header"],
        "scopes_supported": list(SUPPORTED_SCOPES),
        "resource_documentation": RESOURCE_DOCUMENTATION_URL,
    }


def build_www_authenticate(
    cfg: OAuth2TeamConfig,
    *,
    status: int,
    required_scope: str,
    error: str,
) -> str:
    """Build RFC 6750 / RFC 9728 `WWW-Authenticate` header value."""
    res_val = _sanitize_header_param(cfg.resource_uri)
    scope_val = _sanitize_header_param(required_scope or "vault:read")
    err_val = _sanitize_header_param(error or "invalid_token")
    if status == 403:
        return f'Bearer resource="{res_val}", scope="{scope_val}", error="insufficient_scope"'
    meta_url = _sanitize_header_param(build_resource_metadata_url(cfg.resource_uri))
    return (
        f'Bearer resource_metadata="{meta_url}", '
        f'resource="{res_val}", scope="{scope_val}", error="{err_val}"'
    )


def extract_bearer_token(authorization_header: Optional[str]) -> str:
    """Extract Bearer token from an HTTP Authorization header (case-insensitive scheme)."""
    raw = (authorization_header or "").strip()
    if not raw:
        return ""
    parts = raw.split(None, 1)
    if len(parts) != 2 or parts[0].lower() != "bearer":
        return ""
    return parts[1].strip()


def compute_pkce_s256_challenge(code_verifier: str) -> str:
    """Compute RFC 7636 PKCE `S256` code challenge from a valid verifier (43..128 chars)."""
    if not isinstance(code_verifier, str) or not _PKCE_VERIFIER_RE.match(code_verifier):
        raise ValueError(
            f"PKCE code_verifier must be {PKCE_VERIFIER_MIN_LEN}..{PKCE_VERIFIER_MAX_LEN} "
            "ASCII unreserved characters ([A-Za-z0-9-._~])."
        )
    digest = hashlib.sha256(code_verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def verify_pkce_s256(code_verifier: str, code_challenge: str) -> bool:
    """Verify RFC 7636 PKCE `S256` verifier against challenge in constant time."""
    if not isinstance(code_verifier, str) or not isinstance(code_challenge, str):
        return False
    if not _PKCE_VERIFIER_RE.match(code_verifier) or not code_challenge:
        return False
    expected = compute_pkce_s256_challenge(code_verifier)
    try:
        return hmac.compare_digest(expected.encode("ascii"), code_challenge.encode("ascii"))
    except UnicodeEncodeError:
        return False


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64url_decode(segment: str) -> bytes:
    if not segment or not _B64URL_RE.match(segment):
        raise ValueError("Invalid base64url segment")
    padded = segment + ("=" * (-len(segment) % 4))
    return base64.urlsafe_b64decode(padded.encode("ascii"))


def _reject_json_constant(token: str) -> Any:
    raise ValueError(f"Forbidden non-finite JSON constant in JWT: {token}")


def _decode_jwt_part(segment: str) -> Optional[Dict[str, Any]]:
    try:
        decoded = json.loads(
            _b64url_decode(segment).decode("utf-8"),
            parse_constant=_reject_json_constant,
        )
    except (ValueError, UnicodeDecodeError, binascii.Error, json.JSONDecodeError):
        return None
    return decoded if isinstance(decoded, dict) else None


def issue_hs256_jwt(
    *,
    secret: str,
    subject: str,
    resource: str,
    scopes: Sequence[str] | str = ("vault:read",),
    issuer: str = "",
    audience: str | Sequence[str] | None = None,
    expires_in: int = 3600,
    not_before: Optional[int] = None,
    issued_at: Optional[int] = None,
    extra_claims: Optional[Dict[str, Any]] = None,
) -> str:
    """Issue a compact HS256 JWT bound to an RFC 8707 resource (for tests & local dev)."""
    eff_secret = (secret or "").strip()
    if not eff_secret:
        raise ValueError("HMAC secret must be non-empty.")
    iat = int(time.time()) if issued_at is None else int(issued_at)
    scope_str = (
        scopes.strip()
        if isinstance(scopes, str)
        else " ".join(str(s).strip() for s in scopes if str(s).strip())
    )
    claims: Dict[str, Any] = {
        "sub": str(subject),
        "iat": iat,
        "exp": iat + int(expires_in),
        "resource": str(resource),
        "aud": list(audience) if isinstance(audience, (list, tuple)) else (audience if audience is not None else str(resource)),
        "scope": scope_str,
    }
    if issuer:
        claims["iss"] = str(issuer)
    if not_before is not None:
        claims["nbf"] = int(not_before)
    if extra_claims:
        claims.update(extra_claims)

    hdr_b64 = _b64url_encode(json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":"), sort_keys=True).encode("utf-8"))
    pay_b64 = _b64url_encode(json.dumps(claims, separators=(",", ":"), sort_keys=True).encode("utf-8"))
    signing_input = f"{hdr_b64}.{pay_b64}".encode("ascii")
    sig_b64 = _b64url_encode(hmac.new(eff_secret.encode("utf-8"), signing_input, hashlib.sha256).digest())
    return f"{hdr_b64}.{pay_b64}.{sig_b64}"


def _verify_jws_and_decode(token: str, secret: str) -> Tuple[Optional[Dict[str, Any]], str]:
    parts = token.split(".")
    if len(parts) != 3 or not all(parts):
        return None, "malformed_jwt"
    header_b64, payload_b64, sig_b64 = parts
    header = _decode_jwt_part(header_b64)
    payload = _decode_jwt_part(payload_b64)
    if header is None or payload is None:
        return None, "malformed_jwt"
    if header.get("alg") != "HS256":
        return None, "unsupported_alg"
    try:
        signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
        sig_bytes = sig_b64.encode("ascii")
    except UnicodeEncodeError:
        return None, "malformed_jwt"
    expected_sig = _b64url_encode(hmac.new(secret.encode("utf-8"), signing_input, hashlib.sha256).digest()).encode("ascii")
    if not hmac.compare_digest(sig_bytes, expected_sig):
        return None, "invalid_signature"
    return payload, ""


def _as_numeric_timestamp(val: Any) -> Optional[float]:
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        fval = float(val)
        return fval if math.isfinite(fval) else None
    return None


def _validate_temporal_claims(payload: Dict[str, Any], *, now: float, leeway: int) -> str:
    exp = _as_numeric_timestamp(payload.get("exp"))
    if exp is None:
        return "missing_exp"
    if now > exp + leeway:
        return "token_expired"
    if "nbf" in payload and payload.get("nbf") is not None:
        nbf = _as_numeric_timestamp(payload.get("nbf"))
        if nbf is None:
            return "invalid_nbf"
        if now + leeway < nbf:
            return "token_not_yet_valid"
    return ""


def _matches_exact_uri(claim_val: Any, expected: str) -> bool:
    exp_b = expected.encode("utf-8")
    if isinstance(claim_val, str):
        return hmac.compare_digest(claim_val.encode("utf-8"), exp_b)
    if isinstance(claim_val, list):
        return any(isinstance(item, str) and hmac.compare_digest(item.encode("utf-8"), exp_b) for item in claim_val)
    return False


def _matches_resource_indicator(payload: Dict[str, Any], expected_resource: str) -> bool:
    expected = (expected_resource or "").strip()
    if not expected:
        return False
    has_aud = "aud" in payload and payload.get("aud") is not None
    has_res = "resource" in payload and payload.get("resource") is not None
    if not has_aud and not has_res:
        return False
    if has_aud and not _matches_exact_uri(payload.get("aud"), expected):
        return False
    return not (has_res and not _matches_exact_uri(payload.get("resource"), expected))


def _parse_scopes(raw_scope: Any) -> Tuple[str, ...]:
    tokens: List[str] = []
    if isinstance(raw_scope, str):
        tokens = [s.strip() for s in raw_scope.split() if s.strip()]
    elif isinstance(raw_scope, list):
        tokens = [str(s).strip() for s in raw_scope if isinstance(s, str) and s.strip()]
    return tuple(dict.fromkeys(tokens))


def _make_auth_error(
    cfg: OAuth2TeamConfig,
    *,
    status: int,
    error: str,
    desc: str,
    required_scope: str,
    subject: str = "",
    scopes: Tuple[str, ...] = (),
    claims: Optional[Dict[str, Any]] = None,
) -> OAuth2AuthResult:
    return OAuth2AuthResult(
        ok=False,
        status=status,
        error=error,
        error_description=desc,
        subject=subject,
        scopes=scopes,
        claims=claims or {},
        www_authenticate=build_www_authenticate(cfg, status=status, required_scope=required_scope, error=error),
    )


def check_required_scope(
    auth_res: OAuth2AuthResult,
    cfg: OAuth2TeamConfig,
    required_scope: str,
) -> OAuth2AuthResult:
    """Enforce a required OAuth 2.1 scope on an already-authenticated result."""
    req = (required_scope or "").strip()
    if not auth_res.ok or not req or req in auth_res.scopes:
        return auth_res
    return _make_auth_error(
        cfg,
        status=403,
        error="insufficient_scope",
        desc=f"missing_scope:{req}",
        required_scope=req,
        subject=auth_res.subject,
        scopes=auth_res.scopes,
        claims=auth_res.claims,
    )


def verify_oauth2_bearer_token(
    token: str,
    cfg: OAuth2TeamConfig,
    *,
    required_scope: str = "vault:read",
    now: Optional[float] = None,
) -> OAuth2AuthResult:
    """Verify an HS256 Bearer JWT with strict RFC 8707 resource binding and scope check."""
    cleaned = (token or "").strip()
    if not cleaned:
        return _make_auth_error(cfg, status=401, error="invalid_token", desc="missing_token", required_scope=required_scope)
    secret = resolve_hmac_secret(cfg)
    if not secret:
        return _make_auth_error(
            cfg, status=401, error="invalid_token", desc="server_secret_not_configured", required_scope=required_scope
        )
    payload, jws_err = _verify_jws_and_decode(cleaned, secret)
    if payload is None:
        return _make_auth_error(cfg, status=401, error="invalid_token", desc=jws_err, required_scope=required_scope)
    cur_now = time.time() if now is None else float(now)
    time_err = _validate_temporal_claims(payload, now=cur_now, leeway=max(0, int(cfg.leeway_seconds)))
    if time_err:
        return _make_auth_error(cfg, status=401, error="invalid_token", desc=time_err, required_scope=required_scope)
    if cfg.expected_issuer and str(payload.get("iss") or "") != cfg.expected_issuer:
        return _make_auth_error(cfg, status=401, error="invalid_token", desc="issuer_mismatch", required_scope=required_scope)
    if not _matches_resource_indicator(payload, cfg.resource_uri):
        return _make_auth_error(cfg, status=401, error="invalid_token", desc="resource_mismatch", required_scope=required_scope)
    scopes = _parse_scopes(payload.get("scope"))
    res = OAuth2AuthResult(ok=True, status=200, subject=str(payload.get("sub") or ""), scopes=scopes, claims=payload)
    return check_required_scope(res, cfg, required_scope)


def required_scope_for_mcp_method(
    method: str,
    params: Optional[Dict[str, Any]],
    *,
    is_read_only_call: bool,
) -> str:
    """Map an MCP JSON-RPC method & params to the granular KAS OAuth 2.1 scope."""
    norm_method = (method or "").strip()
    p = params if isinstance(params, dict) else {}
    if norm_method == "resources/read":
        uri = str(p.get("uri") or "").strip()
        return "experience:read" if uri.startswith("kas://experience/") else "vault:read"
    if norm_method == "tools/call":
        tool_name = str(p.get("name") or "").strip()
        if tool_name == "kas_experience_manage":
            return "experience:read" if is_read_only_call else "experience:write"
    return "vault:read" if is_read_only_call else "vault:write"


def token_grants_write(scopes: Sequence[str]) -> bool:
    """Return True if the token carries any write scope (`vault:write` or `experience:write`)."""
    return "vault:write" in scopes or "experience:write" in scopes


__all__ = [
    "ENV_HMAC_SECRET",
    "OAuth2AuthResult",
    "OAuth2TeamConfig",
    "PKCE_VERIFIER_MAX_LEN",
    "PKCE_VERIFIER_MIN_LEN",
    "PROTECTED_RESOURCE_METADATA_PATH",
    "RESOURCE_DOCUMENTATION_URL",
    "SUPPORTED_SCOPES",
    "build_protected_resource_metadata",
    "build_resource_metadata_url",
    "build_www_authenticate",
    "check_required_scope",
    "compute_pkce_s256_challenge",
    "extract_bearer_token",
    "issue_hs256_jwt",
    "required_scope_for_mcp_method",
    "resolve_hmac_secret",
    "token_grants_write",
    "verify_oauth2_bearer_token",
    "verify_pkce_s256",
]

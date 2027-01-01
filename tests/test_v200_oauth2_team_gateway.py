"""Tests for WP-4.3 Opt-In OAuth 2.1 + PKCE (S256) + RFC 9728 + RFC 8707 Team Gateway."""

from __future__ import annotations

import base64
import json
import threading
import time
import urllib.error
import urllib.request
from typing import Any, Dict, Tuple

import pytest
from python_mcp_hub import oauth2_guard as guard
from python_mcp_hub import server as hub_server

TEST_HMAC_SECRET = "kas-v200-oauth2-unit-test-hmac-secret-key"
TEST_ISSUER = "https://idp.example.edu"
TEST_RESOURCE = "http://127.0.0.1:8765/mcp"


def _http_request(
    url: str,
    *,
    method: str = "GET",
    headers: Dict[str, str] | None = None,
    payload: Dict[str, Any] | None = None,
) -> Tuple[int, Dict[str, str], bytes]:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req_headers = dict(headers or {})
    if data is not None and "Content-Type" not in req_headers:
        req_headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=req_headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status, {k.lower(): v for k, v in resp.headers.items()}, resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, {k.lower(): v for k, v in exc.headers.items()}, exc.read()


def test_pkce_s256_challenge_and_verification() -> None:
    # RFC 7636 Appendix B official test vector
    rfc_verifier = "dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk"
    rfc_expected = "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM"
    assert guard.compute_pkce_s256_challenge(rfc_verifier) == rfc_expected
    assert guard.verify_pkce_s256(rfc_verifier, rfc_expected) is True

    # Wrong verifier fails constant-time comparison
    wrong_verifier = "x" * 43
    assert guard.verify_pkce_s256(wrong_verifier, rfc_expected) is False

    # Too-short (<43), too-long (>128), and illegal characters fail
    for bad in ("short_verifier", "a" * 42, "a" * 129, ("a" * 42) + "!"):
        with pytest.raises(ValueError):
            guard.compute_pkce_s256_challenge(bad)
        assert guard.verify_pkce_s256(bad, rfc_expected) is False

    # Maximum length boundary (128 chars) succeeds
    max_verifier = "A" * 128
    max_challenge = guard.compute_pkce_s256_challenge(max_verifier)
    assert guard.verify_pkce_s256(max_verifier, max_challenge) is True


def test_rfc9728_metadata_and_scope_mapping() -> None:
    cfg = guard.OAuth2TeamConfig(
        enabled=True,
        resource_uri=TEST_RESOURCE,
        authorization_servers=(TEST_ISSUER,),
        expected_issuer=TEST_ISSUER,
        hmac_secret=TEST_HMAC_SECRET,
    )
    meta = guard.build_protected_resource_metadata(cfg)
    assert meta == {
        "resource": TEST_RESOURCE,
        "authorization_servers": [TEST_ISSUER],
        "bearer_methods_supported": ["header"],
        "scopes_supported": ["vault:read", "vault:write", "experience:read", "experience:write"],
        "resource_documentation": "https://kariusnocr.github.io/karius-academic-system/docs.html",
    }

    assert guard.required_scope_for_mcp_method("initialize", {}, is_read_only_call=True) == "vault:read"
    assert guard.required_scope_for_mcp_method("tools/list", {}, is_read_only_call=True) == "vault:read"
    assert (
        guard.required_scope_for_mcp_method("tools/call", {"name": "kas_file_write"}, is_read_only_call=False)
        == "vault:write"
    )
    assert (
        guard.required_scope_for_mcp_method(
            "resources/read", {"uri": "kas://experience/lessons"}, is_read_only_call=True
        )
        == "experience:read"
    )
    assert (
        guard.required_scope_for_mcp_method(
            "resources/read", {"uri": "kas://experience/context?topic=ocr"}, is_read_only_call=True
        )
        == "experience:read"
    )
    assert (
        guard.required_scope_for_mcp_method(
            "tools/call", {"name": "kas_experience_manage", "arguments": {"action": "list"}}, is_read_only_call=True
        )
        == "experience:read"
    )
    assert (
        guard.required_scope_for_mcp_method(
            "tools/call", {"name": "kas_experience_manage", "arguments": {"action": "record"}}, is_read_only_call=False
        )
        == "experience:write"
    )


def test_verify_oauth2_bearer_token_validation_cases(monkeypatch: pytest.MonkeyPatch) -> None:
    now = 1_750_000_000
    cfg = guard.OAuth2TeamConfig(
        enabled=True,
        resource_uri=TEST_RESOURCE,
        authorization_servers=(TEST_ISSUER,),
        expected_issuer=TEST_ISSUER,
        hmac_secret=TEST_HMAC_SECRET,
        leeway_seconds=10,
    )

    # 1. Valid token passes
    valid_tok = guard.issue_hs256_jwt(
        secret=TEST_HMAC_SECRET,
        subject="researcher-1",
        resource=TEST_RESOURCE,
        scopes=("vault:read", "experience:read"),
        issuer=TEST_ISSUER,
        issued_at=now,
        expires_in=600,
    )
    ok_res = guard.verify_oauth2_bearer_token(valid_tok, cfg, required_scope="vault:read", now=now + 5)
    assert ok_res.ok is True
    assert ok_res.status == 200
    assert ok_res.subject == "researcher-1"
    assert ok_res.scopes == ("vault:read", "experience:read")

    # Env var fallback for HMAC secret when config hmac_secret is omitted
    monkeypatch.setenv("KAS_OAUTH2_HMAC_SECRET", TEST_HMAC_SECRET)
    env_cfg = guard.OAuth2TeamConfig(
        enabled=True,
        resource_uri=TEST_RESOURCE,
        expected_issuer=TEST_ISSUER,
        hmac_secret="",
    )
    assert guard.verify_oauth2_bearer_token(valid_tok, env_cfg, required_scope="vault:read", now=now + 5).ok is True

    # 2. alg: none MUST be rejected (401)
    none_hdr = base64.urlsafe_b64encode(json.dumps({"alg": "none", "typ": "JWT"}).encode("utf-8")).rstrip(b"=").decode("ascii")
    none_pay = base64.urlsafe_b64encode(
        json.dumps({"sub": "attacker", "iss": TEST_ISSUER, "aud": TEST_RESOURCE, "exp": now + 600, "scope": "vault:write"}).encode("utf-8")
    ).rstrip(b"=").decode("ascii")
    alg_none_tok = f"{none_hdr}.{none_pay}.unsigned"
    res_none = guard.verify_oauth2_bearer_token(alg_none_tok, cfg, required_scope="vault:read", now=now + 5)
    assert res_none.ok is False
    assert res_none.status == 401
    assert res_none.error == "invalid_token"
    assert res_none.error_description == "unsupported_alg"
    assert "resource_metadata=" in res_none.www_authenticate

    # 3. Tampered signature rejected (401)
    hdr_p, pay_p, sig_p = valid_tok.split(".")
    tampered_sig = ("A" if sig_p[0] != "A" else "B") + sig_p[1:]
    res_tampered = guard.verify_oauth2_bearer_token(f"{hdr_p}.{pay_p}.{tampered_sig}", cfg, now=now + 5)
    assert res_tampered.ok is False
    assert res_tampered.status == 401
    assert res_tampered.error_description == "invalid_signature"

    # 4. Expired token rejected (401)
    expired_tok = guard.issue_hs256_jwt(
        secret=TEST_HMAC_SECRET,
        subject="researcher-1",
        resource=TEST_RESOURCE,
        scopes=("vault:read",),
        issuer=TEST_ISSUER,
        issued_at=now - 1000,
        expires_in=100,
    )
    res_exp = guard.verify_oauth2_bearer_token(expired_tok, cfg, now=now)
    assert res_exp.ok is False
    assert res_exp.status == 401
    assert res_exp.error_description == "token_expired"

    # 5. Not-yet-valid nbf token rejected (401)
    future_nbf_tok = guard.issue_hs256_jwt(
        secret=TEST_HMAC_SECRET,
        subject="researcher-1",
        resource=TEST_RESOURCE,
        scopes=("vault:read",),
        issuer=TEST_ISSUER,
        issued_at=now,
        not_before=now + 120,
        expires_in=600,
    )
    res_nbf = guard.verify_oauth2_bearer_token(future_nbf_tok, cfg, now=now)
    assert res_nbf.ok is False
    assert res_nbf.status == 401
    assert res_nbf.error_description == "token_not_yet_valid"

    # 6. Wrong issuer rejected (401)
    wrong_iss_tok = guard.issue_hs256_jwt(
        secret=TEST_HMAC_SECRET,
        subject="researcher-1",
        resource=TEST_RESOURCE,
        scopes=("vault:read",),
        issuer="https://rogue-idp.invalid",
        issued_at=now,
        expires_in=600,
    )
    res_iss = guard.verify_oauth2_bearer_token(wrong_iss_tok, cfg, now=now + 5)
    assert res_iss.ok is False
    assert res_iss.status == 401
    assert res_iss.error_description == "issuer_mismatch"


def test_rfc8707_resource_binding_and_insufficient_scope() -> None:
    now = 1_750_000_000
    cfg = guard.OAuth2TeamConfig(
        enabled=True,
        resource_uri=TEST_RESOURCE,
        authorization_servers=(TEST_ISSUER,),
        expected_issuer=TEST_ISSUER,
        hmac_secret=TEST_HMAC_SECRET,
    )

    # RFC 8707 confused-deputy replay token bound to another MCP server MUST be rejected (401)
    replay_tok = guard.issue_hs256_jwt(
        secret=TEST_HMAC_SECRET,
        subject="researcher-1",
        resource="http://127.0.0.1:9999/other-mcp",
        scopes=("vault:read", "vault:write"),
        issuer=TEST_ISSUER,
        issued_at=now,
        expires_in=600,
    )
    res_replay = guard.verify_oauth2_bearer_token(replay_tok, cfg, required_scope="vault:read", now=now + 5)
    assert res_replay.ok is False
    assert res_replay.status == 401
    assert res_replay.error == "invalid_token"
    assert res_replay.error_description == "resource_mismatch"

    # Mismatched aud even when resource matches MUST be rejected (401)
    split_claim_tok = guard.issue_hs256_jwt(
        secret=TEST_HMAC_SECRET,
        subject="researcher-1",
        resource=TEST_RESOURCE,
        audience="http://127.0.0.1:9999/other-mcp",
        scopes=("vault:read",),
        issuer=TEST_ISSUER,
        issued_at=now,
        expires_in=600,
    )
    res_split = guard.verify_oauth2_bearer_token(split_claim_tok, cfg, required_scope="vault:read", now=now + 5)
    assert res_split.ok is False
    assert res_split.status == 401
    assert res_split.error_description == "resource_mismatch"

    # Multi-audience list containing exact resource_uri passes
    list_aud_tok = guard.issue_hs256_jwt(
        secret=TEST_HMAC_SECRET,
        subject="researcher-1",
        resource=TEST_RESOURCE,
        audience=["https://gateway.example.edu", TEST_RESOURCE],
        scopes=("vault:read",),
        issuer=TEST_ISSUER,
        issued_at=now,
        expires_in=600,
    )
    assert guard.verify_oauth2_bearer_token(list_aud_tok, cfg, required_scope="vault:read", now=now + 5).ok is True

    # Insufficient scope: vault:read token requesting vault:write MUST return 403 insufficient_scope
    res_403 = guard.verify_oauth2_bearer_token(list_aud_tok, cfg, required_scope="vault:write", now=now + 5)
    assert res_403.ok is False
    assert res_403.status == 403
    assert res_403.error == "insufficient_scope"
    assert 'error="insufficient_scope"' in res_403.www_authenticate
    assert 'scope="vault:write"' in res_403.www_authenticate
    assert f'resource="{TEST_RESOURCE}"' in res_403.www_authenticate


def test_http_server_oauth2_team_gateway_end_to_end() -> None:
    # Reserve ephemeral port cleanly via port=0, then align resource_uri with actual bound port.
    cfg_placeholder = guard.OAuth2TeamConfig(
        enabled=True,
        resource_uri=TEST_RESOURCE,
        authorization_servers=(TEST_ISSUER,),
        expected_issuer=TEST_ISSUER,
        hmac_secret=TEST_HMAC_SECRET,
    )
    httpd, _ = hub_server.create_streamable_http_server(
        host="127.0.0.1",
        port=0,
        default_policy="scoped_write",
        oauth2_config=cfg_placeholder,
    )
    port = httpd.server_address[1]
    actual_resource = f"http://127.0.0.1:{port}/mcp"
    actual_cfg = guard.OAuth2TeamConfig(
        enabled=True,
        resource_uri=actual_resource,
        authorization_servers=(TEST_ISSUER,),
        expected_issuer=TEST_ISSUER,
        hmac_secret=TEST_HMAC_SECRET,
    )
    httpd.eff_oauth2 = actual_cfg  # type: ignore[attr-defined]

    well_known_url = f"http://127.0.0.1:{port}/.well-known/oauth-protected-resource"
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        # 1. GET /.well-known/oauth-protected-resource -> 200 without auth (RFC 9728)
        st_wk, _, body_wk = _http_request(well_known_url, method="GET")
        assert st_wk == 200
        meta = json.loads(body_wk.decode("utf-8"))
        assert meta["resource"] == actual_resource
        assert meta["authorization_servers"] == [TEST_ISSUER]
        assert meta["bearer_methods_supported"] == ["header"]
        assert meta["scopes_supported"] == list(guard.SUPPORTED_SCOPES)

        # 2. POST /mcp without token -> 401 + WWW-Authenticate with resource_metadata=
        st_no_tok, hdrs_no_tok, _ = _http_request(
            actual_resource,
            method="POST",
            payload={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2026-07-28"}},
        )
        assert st_no_tok == 401
        www_auth = hdrs_no_tok.get("www-authenticate", "")
        assert f'resource_metadata="{well_known_url}"' in www_auth
        assert f'resource="{actual_resource}"' in www_auth
        assert 'error="invalid_token"' in www_auth

        # 3. POST /mcp with Origin: null -> 403 FORBIDDEN_ORIGIN (strict Origin check preserved)
        now = int(time.time())
        ro_jwt = guard.issue_hs256_jwt(
            secret=TEST_HMAC_SECRET,
            subject="alice@lab.edu",
            resource=actual_resource,
            scopes=("vault:read",),
            issuer=TEST_ISSUER,
            issued_at=now,
            expires_in=300,
        )
        st_bad_origin, _, _ = _http_request(
            actual_resource,
            method="POST",
            headers={"Authorization": f"Bearer {ro_jwt}", "Origin": "null"},
            payload={"jsonrpc": "2.0", "id": 1, "method": "ping"},
        )
        assert st_bad_origin == 403

        # 4. POST /mcp with wrong-resource JWT -> 401
        wrong_res_jwt = guard.issue_hs256_jwt(
            secret=TEST_HMAC_SECRET,
            subject="alice@lab.edu",
            resource="http://127.0.0.1:9999/mcp",
            scopes=("vault:read",),
            issuer=TEST_ISSUER,
            issued_at=now,
            expires_in=300,
        )
        st_wrong_res, hdrs_wrong_res, body_wrong_res = _http_request(
            actual_resource,
            method="POST",
            headers={"Authorization": f"Bearer {wrong_res_jwt}"},
            payload={"jsonrpc": "2.0", "id": 1, "method": "ping"},
        )
        assert st_wrong_res == 401
        assert "resource_metadata=" in hdrs_wrong_res.get("www-authenticate", "")
        assert json.loads(body_wrong_res.decode("utf-8"))["error_description"] == "resource_mismatch"

        # 5. POST /mcp with valid vault:read JWT -> 200 for initialize & tools/list + auto read_only policy
        st_init, hdrs_init, body_init = _http_request(
            actual_resource,
            method="POST",
            headers={"Authorization": f"Bearer {ro_jwt}", "Origin": "http://127.0.0.1"},
            payload={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2026-07-28"}},
        )
        assert st_init == 200
        assert hdrs_init.get("x-kas-mcp-policy") == "read_only"
        sid = hdrs_init.get("mcp-session-id", "")
        assert sid.startswith("mcp_")
        init_json = json.loads(body_init.decode("utf-8"))
        assert init_json["result"]["protocolVersion"] == "2026-07-28"
        assert init_json["result"]["securityPolicy"]["policy"] == "read_only"

        st_tools, _, body_tools = _http_request(
            actual_resource,
            method="POST",
            headers={"Authorization": f"Bearer {ro_jwt}", "Mcp-Session-Id": sid},
            payload={"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        )
        assert st_tools == 200
        assert len(json.loads(body_tools.decode("utf-8"))["result"]["tools"]) >= 54

        # 6. Notification still returns strict RFC 204 No Content with ZERO body bytes
        st_notif, _, body_notif = _http_request(
            actual_resource,
            method="POST",
            headers={"Authorization": f"Bearer {ro_jwt}", "Mcp-Session-Id": sid},
            payload={"jsonrpc": "2.0", "method": "notifications/initialized"},
        )
        assert st_notif == 204
        assert body_notif == b""

        # 7. vault:read JWT attempting mutating tool -> 403 insufficient_scope
        st_write_denied, hdrs_write_denied, body_write_denied = _http_request(
            actual_resource,
            method="POST",
            headers={"Authorization": f"Bearer {ro_jwt}", "Mcp-Session-Id": sid},
            payload={
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {"name": "kas_file_write", "arguments": {"path": "x.md", "content": "hi"}},
            },
        )
        assert st_write_denied == 403
        assert json.loads(body_write_denied.decode("utf-8"))["error"] == "insufficient_scope"
        assert 'scope="vault:write"' in hdrs_write_denied.get("www-authenticate", "")
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_default_mode_oauth2_disabled_keeps_loopback_and_read_only() -> None:
    parsed = hub_server.build_parser().parse_args(["serve", "--http"])
    assert parsed.host == "127.0.0.1"
    assert parsed.policy == "read_only"
    assert parsed.oauth2_team_gateway is False
    assert parsed.oauth2_issuer == ""
    assert parsed.oauth2_resource_uri == ""

    parsed_on = hub_server.build_parser().parse_args(
        [
            "serve",
            "--http",
            "--oauth2-team-gateway",
            "--oauth2-issuer",
            TEST_ISSUER,
            "--oauth2-resource-uri",
            TEST_RESOURCE,
        ]
    )
    assert parsed_on.oauth2_team_gateway is True
    assert parsed_on.oauth2_issuer == TEST_ISSUER
    assert parsed_on.oauth2_resource_uri == TEST_RESOURCE

    httpd, eff_token = hub_server.create_streamable_http_server(host="127.0.0.1", port=0)
    port = httpd.server_address[1]
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        # RFC 9728 endpoint is NOT exposed when OAuth2 Team Gateway is disabled
        st_wk, _, _ = _http_request(f"http://127.0.0.1:{port}/.well-known/oauth-protected-resource", method="GET")
        assert st_wk == 404

        # Loopback default static Bearer + read_only continues working identically
        st_get, _, body_get = _http_request(
            f"http://127.0.0.1:{port}/mcp",
            method="GET",
            headers={"Authorization": f"Bearer {eff_token}"},
        )
        assert st_get == 200
        info = json.loads(body_get.decode("utf-8"))
        assert info["default_policy"] == "read_only"
        assert info["oauth2_enabled"] is False
    finally:
        httpd.shutdown()
        httpd.server_close()

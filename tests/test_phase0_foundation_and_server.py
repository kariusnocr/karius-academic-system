"""Unit tests for Phase 0 L0/L1 foundation modules and python_mcp_hub server vault selection."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from python_mcp_hub import server as hub_server

from karius_academic_system import core as sc
from karius_academic_system.core.file_types import (
    ACADEMIC_DOC_EXTS,
    AUDIO_EXTS,
    EXT_CATEGORY_MAP,
    IMAGE_EXTS,
    TEXT_CODE_EXTS,
    classify_extension,
    guess_mime_type,
)
from karius_academic_system.foundation.redaction import (
    has_secret_leak,
    redact_text,
    sanitize_payload,
)


def test_redaction_covers_provider_keys_headers_pem_query_cookies_and_home_paths() -> None:
    pem_block = "-----BEGIN RSA PRIVATE KEY-----\nMIIEpAIBAAKCAQEAtest1234567890\n-----END RSA PRIVATE KEY-----"
    sample = (
        "OpenAI: sk-testFakeKey1234567890abcd\n"
        "Google: AIzaSyTestFakeKey1234567890abcde\n"
        "GitHub: ghp_testFakeToken1234567890abcdef12\n"
        "AWS: AKIAIOSFODNN7EXAMPLE\n"
        "Authorization: Bearer tok_super_secret_value_123456\n"
        "URL: https://api.example.org/v1?api_key=my_secret_query_val&ok=1\n"
        "Set-Cookie: session_id=abc987654321; HttpOnly\n"
        "WinHome: C:\\Users\\Alice\\Documents\\thesis.docx\n"
        "UnixHome: /home/bob/notes/research.md\n"
        f"{pem_block}\n"
    )
    assert has_secret_leak(sample) is True

    redacted, count = redact_text(sample)
    assert count >= 10
    assert has_secret_leak(redacted) is False
    assert "[REDACTED_OPENAI_KEY]" in redacted
    assert "[REDACTED_GOOGLE_KEY]" in redacted
    assert "[REDACTED_GITHUB_TOKEN]" in redacted
    assert "[REDACTED_AWS_KEY]" in redacted
    assert "[REDACTED_PRIVATE_KEY]" in redacted
    assert "[REDACTED_COOKIE]" in redacted
    assert "<USER_HOME>" in redacted
    assert "sk-testFakeKey" not in redacted
    assert "AIzaSyTestFakeKey" not in redacted
    assert "ghp_testFakeToken" not in redacted
    assert "AKIAIOSFODNN7EXAMPLE" not in redacted
    assert "my_secret_query_val" not in redacted
    assert "Alice" not in redacted
    assert "/home/bob" not in redacted

    # Idempotent: redacting already-redacted text makes 0 further replacements
    redacted_again, second_count = redact_text(redacted)
    assert redacted_again == redacted
    assert second_count == 0


def test_sanitize_payload_recursive_structures() -> None:
    payload = {
        "ok": True,
        "count": 3,
        "nested": [
            {"header": "Authorization: Basic dXNlcjpwYXNzMTIzNDU2Nzg=", "path": "/Users/carol/vault/a.pdf"},
            ("https://example.org/?token=secret_tok_99999", 42),
        ],
    }
    clean, hits = sanitize_payload(payload)
    assert hits >= 3
    assert clean["ok"] is True
    assert clean["count"] == 3
    assert "<USER_HOME>" in clean["nested"][0]["path"]
    assert "dXNlcjpwYXNz" not in clean["nested"][0]["header"]
    assert isinstance(clean["nested"][1], tuple)
    assert "secret_tok_99999" not in clean["nested"][1][0]
    assert has_secret_leak(str(clean)) is False


def test_core_file_types_single_source_of_truth() -> None:
    assert ".pdf" in ACADEMIC_DOC_EXTS
    assert ".docx" in ACADEMIC_DOC_EXTS
    assert ".wav" in AUDIO_EXTS
    assert ".png" in IMAGE_EXTS
    assert ".py" in TEXT_CODE_EXTS
    assert EXT_CATEGORY_MAP[".pdf"] == "document"

    assert classify_extension("thesis.PDF") == "document"
    assert classify_extension(".xlsx") == "spreadsheet"
    assert classify_extension("slides.pptx") == "presentation"
    assert classify_extension("notes.md") == "markdown"
    assert classify_extension("lecture.mp3") == "audio"
    assert classify_extension("scan.webp") == "image"
    assert classify_extension("main.py") == "code"
    assert classify_extension("config.toml") == "data"
    assert classify_extension("unknown.xyz123") == "other"

    assert guess_mime_type("paper.pdf") == "application/pdf"
    assert guess_mime_type(".md") == "text/markdown"
    assert guess_mime_type("audio.wav") == "audio/wav"
    assert guess_mime_type("figure.webp") == "image/webp"
    assert guess_mime_type("unknown.xyz123") == "application/octet-stream"


def test_server_select_active_vault_switches_vault_cleanly(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("KAS_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setenv("KAS_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.delenv("KAS_VAULT", raising=False)

    v1 = tmp_path / "vault_alpha"
    v2 = tmp_path / "vault_beta"
    v1.mkdir()
    v2.mkdir()

    sc.reload_config()
    reg = sc.get_vault_registry()
    reg.add_vault(str(v1), slug="alpha", name="Vault Alpha", activate=True)
    reg.add_vault(str(v2), slug="beta", name="Vault Beta", activate=False)
    sc.reload_config("alpha")
    assert sc.VAULT_SLUG == "alpha"

    hub_server._select_active_vault("beta")
    captured = capsys.readouterr()
    assert "Warning:" not in captured.err
    assert os.environ.get("KAS_VAULT") == "beta"
    assert sc.VAULT_SLUG == "beta"
    assert Path(sc.VAULT_ROOT).resolve() == v2.resolve()

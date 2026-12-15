"""R1 Security & Worker Regression Suite (R-06 VaultRootJail, R-21 Zero-Silent-Egress, whisper-cli & Worker v2)."""

from __future__ import annotations

import json
import os
import pathlib
import subprocess
import sys
from unittest import mock

from karius_academic_system.studio.audio.transcriber import (
    build_whisper_cli_command,
    transcribe_audio_file,
)
from karius_academic_system.studio.vision.vision_llm import VisionLLMClient, VisionLLMConfig

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]


_ISOLATED_AI_ENV_KEYS = (
    "GEMINI_API_KEY",
    "GOOGLE_API_KEY",
    "OPENAI_API_KEY",
    "OLLAMA_HOST",
    "KAS_AI_PROVIDER",
    "KAS_FCC_URL",
    "FCC_BASE_URL",
    "KAS_ALLOW_VISION_CLOUD_EGRESS",
    "KAS_ALLOW_AUDIO_CLOUD_EGRESS",
    "KAS_ALLOW_CLOUD_EGRESS",
    "KAS_WHISPER_CPP_MODEL",
)


def _clean_ai_env(overrides: dict[str, str]) -> dict[str, str]:
    base = {k: v for k, v in os.environ.items() if k not in _ISOLATED_AI_ENV_KEYS}
    base.update(overrides)
    return base


def test_r21_vision_llm_blocks_silent_cloud_egress_in_auto_mode(tmp_path: pathlib.Path) -> None:
    img = tmp_path / "note.png"
    img.write_bytes(b"\x89PNG\r\n\x1a\n")

    env_with_keys = _clean_ai_env(
        {
            "GEMINI_API_KEY": "AIzaSyFakeKeyForTest1234567890",
            "OPENAI_API_KEY": "sk-fakekeyfortest1234567890",
        }
    )
    with mock.patch.dict(os.environ, env_with_keys, clear=True):
        # Default 'auto' MUST NOT silently resolve to cloud Gemini/OpenAI!
        client_default = VisionLLMClient()
        assert client_default.resolve_provider() is None
        assert client_default.is_configured() is False
        res_img = client_default.analyze_image(img)
        assert res_img["ok"] is False
        assert "egress" in res_img["error"].lower()

        res_aud = client_default.transcribe_audio_gemini(img)
        assert res_aud["ok"] is False
        assert "egress" in res_aud["error"].lower()

        # Explicit opt-in enables cloud resolution.
        client_opt_in = VisionLLMClient(VisionLLMConfig(provider="auto", allow_cloud_egress=True))
        assert client_opt_in.resolve_provider() == "gemini"

        # Explicit provider with allow_cloud_egress=False is strictly blocked.
        client_blocked = VisionLLMClient(VisionLLMConfig(provider="gemini", allow_cloud_egress=False))
        assert client_blocked.resolve_provider() is None


def test_r21_vision_llm_redacts_secrets_in_errors(tmp_path: pathlib.Path) -> None:
    img = tmp_path / "note.png"
    img.write_bytes(b"\x89PNG\r\n\x1a\n")

    def boom_transport(url: str, headers: dict[str, str], payload: dict[str, object], timeout: int) -> dict[str, object]:
        raise RuntimeError("Failed https://api.example.com?key=TOPSECRET999 Authorization: Bearer secret_tok AIzaSyLeak12345678901234")

    client = VisionLLMClient(VisionLLMConfig(provider="gemini", api_key="AIzaSyLeak12345678901234"), transport=boom_transport)
    out = client.analyze_image(img)
    assert out["ok"] is False
    assert "TOPSECRET999" not in out["error"]
    assert "secret_tok" not in out["error"]
    assert "AIzaSyLeak" not in out["error"]


def test_r1_whisper_cli_flags_distinguish_whisper_cpp_vs_openai_whisper(tmp_path: pathlib.Path) -> None:
    audio = tmp_path / "lecture.wav"
    audio.write_bytes(b"RIFF")
    out_dir = tmp_path / "out"
    out_dir.mkdir()

    # whisper-cli without model returns helpful warning instead of broken Python flags.
    with mock.patch.dict(os.environ, _clean_ai_env({}), clear=True):
        cmd_missing, warn = build_whisper_cli_command("/usr/bin/whisper-cli", audio, out_dir, language="vi")
        assert cmd_missing == []
        assert warn is not None and "KAS_WHISPER_CPP_MODEL" in warn

    # whisper-cli with GGML model emits authentic whisper.cpp flags (-m, -f, -osrt, -of, -l).
    model_file = tmp_path / "ggml-small.bin"
    model_file.write_bytes(b"GGML")
    cmd_cpp, warn_cpp = build_whisper_cli_command(
        "/usr/local/bin/whisper-cli",
        audio,
        out_dir,
        language="vi",
        model_path=str(model_file),
    )
    assert warn_cpp is None
    assert "-m" in cmd_cpp and "-osrt" in cmd_cpp and "-of" in cmd_cpp and "-l" in cmd_cpp
    assert "--output_format" not in cmd_cpp

    # Python `whisper` CLI keeps --output_format srt --output_dir.
    cmd_py, warn_py = build_whisper_cli_command("/usr/bin/whisper", audio, out_dir, language="vi")
    assert warn_py is None
    assert "--output_format" in cmd_py and "--output_dir" in cmd_py and "--language" in cmd_py


def test_r21_transcribe_auto_blocks_silent_cloud_asr(tmp_path: pathlib.Path) -> None:
    # Minimal silent WAV so analyze_audio_file works without ffmpeg.
    wav = tmp_path / "sample.wav"
    import wave

    with wave.open(str(wav), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(16000)
        wf.writeframes(b"\x00\x00" * 1600)

    env_with_keys = _clean_ai_env({"OPENAI_API_KEY": "sk-fake1234567890123456", "GEMINI_API_KEY": "AIzaSyFake123456789012345"})
    with mock.patch.dict(os.environ, env_with_keys, clear=True):
        with mock.patch("karius_academic_system.studio.audio.transcriber.has_python_module", return_value=False):
            with mock.patch("karius_academic_system.studio.audio.transcriber.find_cli_tool", return_value=None):
                _, tr = transcribe_audio_file(wav, engine="auto", allow_cloud_egress=False)
                assert tr.engine_used == "vad_only"


def test_r06_bridge_passes_enforce_vault_jail_true() -> None:
    bridge_text = (REPO_ROOT / "src" / "karius_academic_system" / "ai" / "bridge.py").read_text(encoding="utf-8")
    calls = [line.strip() for line in bridge_text.splitlines() if "execute_agent_tool(" in line and not line.strip().startswith("from ")]
    assert len(calls) >= 4
    for call_line in calls:
        assert "enforce_vault_jail=True" in call_line, f"Missing VaultRootJail on bridge call: {call_line}"


def test_r1_python_worker_v2_stdio_protocol_and_jail(tmp_path: pathlib.Path) -> None:
    worker = REPO_ROOT / "scripts" / "kas_digitizer_worker.py"
    vault = tmp_path / "vault"
    vault.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    note = vault / "lecture.md"
    note.write_text("# Triết học\n\nNội dung chuẩn hóa nguyên văn 100%.", encoding="utf-8")
    escaped = outside / "secret.txt"
    escaped.write_text("forbidden", encoding="utf-8")
    proj_dir = vault / "proj_worker_v2"

    requests = [
        {"jsonrpc": "2.0", "id": 1, "method": "worker.ping", "params": {}},
        {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "digitizer.run_job",
            "params": {
                "source_path": str(note),
                "pipeline": "ocr",
                "language": "vi",
                "vault_root": str(vault),
                "project_dir": str(proj_dir),
                "delivery_channel": "kas_app",
            },
        },
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "digitizer.run_job",
            "params": {
                "source_path": str(escaped),
                "pipeline": "ocr",
                "vault_root": str(vault),
            },
        },
        {"jsonrpc": "2.0", "id": 4, "method": "worker.shutdown", "params": {}},
    ]
    proc = subprocess.run(
        [sys.executable, "-u", str(worker)],
        input="\n".join(json.dumps(r) for r in requests) + "\n",
        capture_output=True,
        text=True,
        timeout=30,
        check=True,
    )
    messages = [json.loads(line) for line in proc.stdout.splitlines() if line.strip()]
    progress_msgs = [m for m in messages if m.get("method") == "digitizer.progress"]
    by_id = {m["id"]: m for m in messages if "id" in m}

    assert by_id[1]["result"]["protocol_version"] == 2
    assert by_id[1]["result"]["egress_default"] == "offline"
    assert len(progress_msgs) >= 3
    assert by_id[2]["result"]["ir_v22"]["ir_version"] == "2.2.0"
    assert (proj_dir / "04_source_code_snapshot" / "snapshot_manifest.json").is_file()
    assert (proj_dir / "05_evolution_packet" / "telemetry_summary.json").is_file()
    # VaultRootJail denied request #3 with code -32003
    assert by_id[3]["error"]["code"] == -32003
    assert by_id[4]["result"]["ok"] is True

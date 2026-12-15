"""Bộ kết nối Vision & Multimodal LLM thuần thư viện chuẩn (`vision_llm.py`).

Không cần cài SDK ngoài (dùng trực tiếp `urllib.request` + `json` + `base64`):
- **Google Gemini API** (`GEMINI_API_KEY` / `GOOGLE_API_KEY`): Hỗ trợ cả ảnh (OCR/HTR/Phân tích biểu đồ) và âm thanh (Gỡ băng).
- **OpenAI-compatible Vision API** (`OPENAI_API_KEY`, tùy chọn `OPENAI_BASE_URL`): OpenAI, OpenRouter, vLLM, LM Studio.
- **Ollama Local Vision** (`OLLAMA_HOST`, mặc định `http://127.0.0.1:11434`): Qwen2.5-VL, LLaVA, Gemma 3 chạy ngoại tuyến.
"""

from __future__ import annotations

import base64
import json
import mimetypes
import os
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, Optional

PROMPT_OCR_ACADEMIC = (
    "Hãy thực hiện OCR chính xác 100% trang tài liệu này sang Markdown chuẩn.\n"
    "- Giữ nguyên tiếng Việt có dấu (và mọi thuật ngữ ngoại ngữ/công thức).\n"
    "- Chuyển bảng biểu thành bảng Markdown, công thức toán sang LaTeX ($...$ hoặc $$...$$).\n"
    "- Phân cấp tiêu đề (#, ##, ###) đúng với cấu trúc trang. Giữ chú thích chân trang bằng [^n].\n"
    "- KHÔNG tóm tắt, KHÔNG bỏ sót dòng nào, chỉ xuất nội dung tài liệu."
)

PROMPT_HTR_VIETNAMESE = (
    "Hãy đọc và số hóa chính xác toàn bộ chữ viết tay trong ảnh này (ưu tiên tiếng Việt có dấu).\n"
    "- Giữ đúng thứ tự dòng và cấu trúc đề mục/gạch đầu dòng của người viết.\n"
    "- Nếu có chữ quá mờ không chắc chắn, đánh dấu theo mẫu `[?từ_phỏng_đoán]` để người dùng hậu kiểm.\n"
    "- Chỉ trả về văn bản đã số hóa, không thêm bình luận thừa."
)

PROMPT_ANALYZE_IMAGE = (
    "Phân tích chi tiết hình ảnh này phục vụ lưu trữ học thuật (trả về JSON với các khóa: "
    "`category` [document|handwriting|slide|chart|diagram|photo|screenshot], "
    "`title`, `summary`, `extracted_text`, `key_entities`, `tags`)."
)

PROMPT_TRANSCRIBE_AUDIO = (
    "Hãy gỡ băng chính xác toàn bộ đoạn ghi âm này sang tiếng Việt có dấu (giữ nguyên thuật ngữ ngoại ngữ nếu có).\n"
    "Trả về JSON dạng danh sách `segments`, mỗi phần tử gồm: "
    "`start_sec` (số giây), `end_sec` (số giây), `speaker` (vd: Diễn giả 1, Diễn giả 2), `text`."
)


@dataclass
class VisionLLMConfig:
    """Cấu hình gọi Multimodal LLM — tuân thủ Zero-Silent-Egress (ADR-004 / R-21)."""

    provider: str = "auto"  # auto | gemini | openai | ollama | free_claude_code
    model: str = ""
    api_key: str = ""
    base_url: str = ""
    timeout_sec: int = 90
    allow_cloud_egress: Optional[bool] = None


_CLOUD_VISION_PROVIDERS = frozenset({"gemini", "openai"})


def _is_cloud_vision_egress_allowed(cfg: VisionLLMConfig) -> bool:
    """Kiểm tra chính sách opt-in tường minh trước khi gửi ảnh/âm thanh ra dịch vụ AI đám mây (R-21)."""
    if cfg.allow_cloud_egress is not None:
        return bool(cfg.allow_cloud_egress)
    prov = (cfg.provider or "auto").lower().strip()
    # Nếu người dùng/lời gọi chủ động chỉ định provider đám mây tường minh (không phải 'auto'), coi là opt-in có chủ đích.
    if prov in _CLOUD_VISION_PROVIDERS:
        return True
    for env_name in ("KAS_ALLOW_VISION_CLOUD_EGRESS", "KAS_ALLOW_CLOUD_EGRESS"):
        if os.environ.get(env_name, "").strip().lower() in ("1", "true", "yes", "on"):
            return True
    return False


def _redact_vision_error(raw: str) -> str:
    import re

    out = re.sub(r"([?&](?:key|api_?key|token)=)[^&\s\"']+", r"\1[REDACTED]", str(raw))
    out = re.sub(r"(?i)(authorization\s*[:=]\s*(?:bearer|basic)\s+)[^\s\"']+", r"\1[REDACTED]", out)
    out = re.sub(r"\b(?:sk-[A-Za-z0-9_-]{12,}|AIza[0-9A-Za-z_-]{16,})\b", "[REDACTED_KEY]", out)
    return out


def _guess_mime(path: Path, default: str = "image/png") -> str:
    mt, _ = mimetypes.guess_type(str(path))
    return mt or default


class VisionLLMClient:
    """Trình khách đa phương thức thuần Python hỗ trợ chèn hàm truyền tải giả lập khi kiểm thử."""

    def __init__(
        self,
        config: Optional[VisionLLMConfig] = None,
        *,
        transport: Optional[Callable[[str, Dict[str, str], Dict[str, Any], int], Dict[str, Any]]] = None,
    ) -> None:
        self.config = config or VisionLLMConfig()
        self._transport = transport or self._default_http_post_json

    def resolve_provider(self) -> Optional[str]:
        prov = (self.config.provider or "auto").lower().strip()
        if prov in ("fcc", "free_claude_code"):
            return "free_claude_code"
        if prov != "auto":
            if prov in _CLOUD_VISION_PROVIDERS and not _is_cloud_vision_egress_allowed(self.config):
                return None
            return prov
        # Ở chế độ 'auto': luôn ưu tiên cục bộ (FCC/Ollama); KHÔNG tự gửi dữ liệu kho lên cloud chỉ vì có env API key (R-21).
        if os.environ.get("KAS_AI_PROVIDER", "").strip().lower() in ("fcc", "free_claude_code") or os.environ.get("KAS_FCC_URL") or os.environ.get("FCC_BASE_URL"):
            return "free_claude_code"
        if os.environ.get("OLLAMA_HOST"):
            return "ollama"
        if _is_cloud_vision_egress_allowed(self.config):
            if self.config.api_key or os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY"):
                return "gemini"
            if os.environ.get("OPENAI_API_KEY"):
                return "openai"
        return None

    def is_configured(self) -> bool:
        return self.resolve_provider() is not None

    @staticmethod
    def _default_http_post_json(url: str, headers: Dict[str, str], payload: Dict[str, Any], timeout: int) -> Dict[str, Any]:
        body = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(url, data=body, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
                return json.loads(raw)
        except urllib.error.HTTPError as exc:
            detail = _redact_vision_error(exc.read().decode("utf-8", errors="replace")[:500])
            raise RuntimeError(f"VisionLLM HTTP {exc.code}: {detail}") from exc

    def analyze_image(
        self,
        image_path: Path,
        prompt: str = PROMPT_OCR_ACADEMIC,
        *,
        mime_type: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Gửi ảnh đến Gemini / OpenAI / Ollama / Free Claude Code (FCC) và trả về văn bản kết quả."""
        p = Path(image_path)
        if not p.is_file():
            return {"ok": False, "provider": "", "text": "", "error": f"Không tìm thấy tệp ảnh: {p}"}

        provider = self.resolve_provider()
        if not provider:
            return {
                "ok": False,
                "provider": "",
                "text": "",
                "error": (
                    "Vision-LLM đang ở chế độ cục bộ/tắt egress (ADR-004). "
                    "Hãy cấu hình OLLAMA_HOST cục bộ hoặc bật opt-in `allow_cloud_egress=True` / `KAS_ALLOW_VISION_CLOUD_EGRESS=1`."
                ),
            }

        b64 = base64.b64encode(p.read_bytes()).decode("ascii")
        mime = mime_type or _guess_mime(p, "image/png")

        try:
            payload: Dict[str, Any]
            if provider == "gemini":
                api_key = self.config.api_key or os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY") or ""
                model = self.config.model or os.environ.get("KAS_GEMINI_MODEL", "gemini-2.5-flash")
                base = (self.config.base_url or "https://generativelanguage.googleapis.com/v1beta").rstrip("/")
                url = f"{base}/models/{model}:generateContent"
                headers = {"Content-Type": "application/json"}
                if api_key:
                    headers["x-goog-api-key"] = api_key
                payload = {
                    "contents": [
                        {
                            "parts": [
                                {"text": prompt},
                                {"inline_data": {"mime_type": mime, "data": b64}},
                            ]
                        }
                    ]
                }
                data = self._transport(url, headers, payload, self.config.timeout_sec)
                cands = data.get("candidates") or []
                parts = ((cands[0].get("content") or {}).get("parts") or []) if cands else []
                text = "\n".join(str(pt.get("text") or "") for pt in parts if isinstance(pt, dict)).strip()
                return {"ok": bool(text), "provider": "gemini", "model": model, "text": text, "raw": data}

            if provider in ("openai", "free_claude_code"):
                if provider == "free_claude_code":
                    from karius_academic_system.ai.fcc import FCC_DEFAULT_MODEL, normalize_fcc_urls

                    api_key = self.config.api_key or os.environ.get("KAS_AI_API_KEY") or os.environ.get("FCC_API_KEY") or ""
                    model = (
                        self.config.model
                        or os.environ.get("KAS_FCC_VISION_MODEL")
                        or os.environ.get("KAS_AI_MODEL")
                        or FCC_DEFAULT_MODEL
                    )
                    url = normalize_fcc_urls(self.config.base_url)["chat_url"]
                else:
                    api_key = self.config.api_key or os.environ.get("OPENAI_API_KEY") or ""
                    model = self.config.model or os.environ.get("KAS_OPENAI_VISION_MODEL", "gpt-4o-mini")
                    base = (self.config.base_url or os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1")).rstrip("/")
                    url = f"{base}/chat/completions"
                payload = {
                    "model": model,
                    "messages": [
                        {
                            "role": "user",
                            "content": [
                                {"type": "text", "text": prompt},
                                {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}},
                            ],
                        }
                    ],
                }
                headers = {"Content-Type": "application/json"}
                if api_key:
                    headers["Authorization"] = f"Bearer {api_key}"
                data = self._transport(url, headers, payload, self.config.timeout_sec)
                choices = data.get("choices") or []
                text = str(((choices[0].get("message") or {}).get("content") or "")).strip() if choices else ""
                return {"ok": bool(text), "provider": provider, "model": model, "text": text, "raw": data}

            if provider == "ollama":
                host = (self.config.base_url or os.environ.get("OLLAMA_HOST") or "http://127.0.0.1:11434").rstrip("/")
                model = self.config.model or os.environ.get("KAS_OLLAMA_VISION_MODEL", "qwen2.5vl:7b")
                url = f"{host}/api/generate"
                payload = {"model": model, "prompt": prompt, "images": [b64], "stream": False}
                data = self._transport(url, {"Content-Type": "application/json"}, payload, self.config.timeout_sec)
                text = str(data.get("response") or "").strip()
                return {"ok": bool(text), "provider": "ollama", "model": model, "text": text, "raw": data}

            return {"ok": False, "provider": provider, "text": "", "error": f"Nhà cung cấp Vision-LLM không hỗ trợ: {provider}"}
        except Exception as exc:
            return {"ok": False, "provider": provider, "text": "", "error": _redact_vision_error(str(exc))}

    def transcribe_audio_gemini(self, audio_path: Path, prompt: str = PROMPT_TRANSCRIBE_AUDIO) -> Dict[str, Any]:
        """Gỡ băng âm thanh bằng Gemini Multimodal API (chỉ chạy khi được opt-in egress hợp lệ)."""
        p = Path(audio_path)
        if not p.is_file():
            return {"ok": False, "provider": "gemini", "text": "", "error": f"Không tìm thấy tệp âm thanh: {p}"}
        if self.config.allow_cloud_egress is False or (
            self.config.provider.lower().strip() == "auto" and not _is_cloud_vision_egress_allowed(self.config)
        ):
            return {
                "ok": False,
                "provider": "gemini",
                "text": "",
                "error": "Bị chặn bởi chính sách Zero-Silent-Egress (ADR-004): cần bật `allow_cloud_egress=True` để gửi âm thanh lên Gemini.",
            }
        api_key = self.config.api_key or os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY") or ""
        if not api_key and self._transport is self._default_http_post_json:
            return {"ok": False, "provider": "gemini", "text": "", "error": "Chưa cấu hình GEMINI_API_KEY."}

        mime = _guess_mime(p, "audio/wav")
        b64 = base64.b64encode(p.read_bytes()).decode("ascii")
        model = self.config.model or os.environ.get("KAS_GEMINI_MODEL", "gemini-2.5-flash")
        base = (self.config.base_url or "https://generativelanguage.googleapis.com/v1beta").rstrip("/")
        url = f"{base}/models/{model}:generateContent"
        headers = {"Content-Type": "application/json"}
        if api_key:
            headers["x-goog-api-key"] = api_key
        payload = {
            "contents": [
                {
                    "parts": [
                        {"text": prompt},
                        {"inline_data": {"mime_type": mime, "data": b64}},
                    ]
                }
            ]
        }
        try:
            data = self._transport(url, headers, payload, self.config.timeout_sec)
            cands = data.get("candidates") or []
            parts = ((cands[0].get("content") or {}).get("parts") or []) if cands else []
            text = "\n".join(str(pt.get("text") or "") for pt in parts if isinstance(pt, dict)).strip()
            return {"ok": bool(text), "provider": "gemini", "model": model, "text": text, "raw": data}
        except Exception as exc:
            return {"ok": False, "provider": "gemini", "text": "", "error": _redact_vision_error(str(exc))}

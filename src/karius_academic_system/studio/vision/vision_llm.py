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
import re
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, Optional

from karius_academic_system.foundation.redaction import redact_text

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

PROMPT_ANALYZE_TEXT = "Phân tích và cấu trúc hóa trung thực nội dung văn bản dưới đây."

_CLOUD_BLOCK_REASONS = frozenset(
    {
        "SAFETY",
        "PROHIBITED_CONTENT",
        "BLOCKLIST",
        "SPII",
        "IMAGE_SAFETY",
        "RECITATION",
        "CONTENT_FILTER",
        "OTHER",
    }
)

_REFUSAL_PHRASE_RE = re.compile(
    r"(?i)(?:"
    r"\bi(?:'m|\s+am)\s+sorry[,.]?\s+(?:but\s+)?i\s+(?:cannot|can't|am\s+unable\s+to)\b|"
    r"\bi\s+(?:cannot|can't|am\s+not\s+able\s+to)\s+(?:assist|help|fulfill|process|describe|transcribe|analyze)\b|"
    r"\bviolates?\s+(?:our|my|the)\s+(?:content|safety|usage)\s+polic(?:y|ies)\b|"
    r"tôi\s+không\s+thể\s+(?:xử\s+lý|mô\s+tả|hỗ\s+trợ|phân\s+tích)\s+nội\s+dung\s+này"
    r")"
)


def detect_provider_refusal(text: str, raw_response: Optional[Dict[str, Any]] = None) -> bool:
    """Detect whether a cloud provider refused or safety-filtered a response."""
    if isinstance(raw_response, dict):
        pf = raw_response.get("promptFeedback")
        if isinstance(pf, dict) and str(pf.get("blockReason") or "").upper().strip() in _CLOUD_BLOCK_REASONS:
            return True
        cands = raw_response.get("candidates")
        if (
            isinstance(cands, list)
            and cands
            and isinstance(cands[0], dict)
            and str(cands[0].get("finishReason") or "").upper().strip() in _CLOUD_BLOCK_REASONS
        ):
            return True
        choices = raw_response.get("choices")
        if isinstance(choices, list) and choices and isinstance(choices[0], dict):
            if str(choices[0].get("finish_reason") or "").lower().strip() == "content_filter":
                return True
            msg = choices[0].get("message")
            if isinstance(msg, dict) and msg.get("refusal"):
                return True
    cleaned = (text or "").strip()
    return bool(cleaned and len(cleaned) < 500 and _REFUSAL_PHRASE_RE.search(cleaned))


@dataclass
class VisionLLMConfig:
    """Cấu hình gọi Multimodal LLM — tuân thủ Zero-Silent-Egress (ADR-004 / R-21)."""

    provider: str = "auto"  # auto | gemini | openai | ollama
    model: str = ""
    api_key: str = ""
    base_url: str = ""
    timeout_sec: int = 90
    allow_cloud_egress: Optional[bool] = None
    fallback_to_local: bool = True
    local_model: str = ""
    local_base_url: str = ""


_CLOUD_VISION_PROVIDERS = frozenset({"gemini", "openai"})


def _is_cloud_vision_egress_allowed(cfg: VisionLLMConfig) -> bool:
    """Kiểm tra chính sách opt-in tường minh trước khi gửi ảnh/âm thanh ra dịch vụ AI đám mây (R-21)."""
    if cfg.allow_cloud_egress is not None:
        return bool(cfg.allow_cloud_egress)
    prov = (cfg.provider or "auto").lower().strip()
    if prov in _CLOUD_VISION_PROVIDERS:
        return True
    for env_name in ("KAS_ALLOW_VISION_CLOUD_EGRESS", "KAS_ALLOW_CLOUD_EGRESS"):
        if os.environ.get(env_name, "").strip().lower() in ("1", "true", "yes", "on"):
            return True
    return False


def _redact_vision_error(raw: str) -> str:
    redacted, _ = redact_text(str(raw))
    return redacted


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
        if prov != "auto":
            if prov in _CLOUD_VISION_PROVIDERS and not _is_cloud_vision_egress_allowed(self.config):
                return None
            return prov
        # Ở chế độ 'auto': luôn ưu tiên cục bộ (Ollama); KHÔNG tự gửi dữ liệu kho lên cloud chỉ vì có env API key (R-21).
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

    def _fallback_local_ollama_generate(
        self,
        *,
        prompt: str,
        images_b64: Optional[list[str]] = None,
    ) -> Dict[str, Any]:
        """Tự động chuyển sang mô hình cục bộ (Ollama) khi cloud provider từ chối phản hồi."""
        host = (self.config.local_base_url or os.environ.get("OLLAMA_HOST") or "http://127.0.0.1:11434").rstrip("/")
        model = self.config.local_model or os.environ.get("KAS_OLLAMA_VISION_MODEL", "qwen2.5vl:7b")
        url = f"{host}/api/generate"
        req_body: Dict[str, Any] = {"model": model, "prompt": prompt, "stream": False}
        if images_b64:
            req_body["images"] = list(images_b64)
        try:
            data = self._transport(url, {"Content-Type": "application/json"}, req_body, self.config.timeout_sec)
            text = str(data.get("response") or "").strip()
            return {
                "ok": bool(text),
                "provider": "ollama_local_fallback",
                "model": model,
                "text": text,
                "raw": data,
                "fallback_used": True,
            }
        except Exception as exc:
            return {
                "ok": False,
                "provider": "ollama_local_fallback",
                "model": model,
                "text": "",
                "fallback_used": True,
                "error": f"Cloud từ chối và fallback cục bộ thất bại: {_redact_vision_error(str(exc))}",
            }

    def analyze_image(
        self,
        image_path: Path,
        prompt: str = PROMPT_OCR_ACADEMIC,
        *,
        mime_type: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Gửi ảnh đến Gemini / OpenAI / Ollama và trả về văn bản kết quả."""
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
                refused = detect_provider_refusal(text, data)
                if refused and self.config.fallback_to_local:
                    return self._fallback_local_ollama_generate(prompt=prompt, images_b64=[b64])
                return {
                    "ok": bool(text) and not refused,
                    "provider": "gemini",
                    "model": model,
                    "text": text,
                    "raw": data,
                }

            if provider == "openai":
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
                text = str((choices[0].get("message") or {}).get("content") or "").strip() if choices else ""
                refused = detect_provider_refusal(text, data)
                if refused and self.config.fallback_to_local:
                    return self._fallback_local_ollama_generate(prompt=prompt, images_b64=[b64])
                return {
                    "ok": bool(text) and not refused,
                    "provider": provider,
                    "model": model,
                    "text": text,
                    "raw": data,
                }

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

    def analyze_text(
        self,
        text_content: str,
        *,
        prompt: str = "",
    ) -> Dict[str, Any]:
        """Phân tích văn bản/trang web qua LLM cục bộ hoặc đám mây đã opt-in."""
        eff_prompt = prompt or PROMPT_ANALYZE_TEXT
        full_prompt = f"{eff_prompt}\n\n---\n{text_content}"
        provider = self.resolve_provider()
        if not provider:
            return {
                "ok": False,
                "provider": "",
                "text": "",
                "error": "Chưa cấu hình provider LLM cục bộ (OLLAMA_HOST) hoặc bật opt-in cloud egress.",
            }
        try:
            if provider == "gemini":
                api_key = self.config.api_key or os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY") or ""
                model = self.config.model or os.environ.get("KAS_GEMINI_MODEL", "gemini-2.5-flash")
                base = (self.config.base_url or "https://generativelanguage.googleapis.com/v1beta").rstrip("/")
                url = f"{base}/models/{model}:generateContent"
                headers = {"Content-Type": "application/json"}
                if api_key:
                    headers["x-goog-api-key"] = api_key
                payload: Dict[str, Any] = {"contents": [{"parts": [{"text": full_prompt}]}]}
                data = self._transport(url, headers, payload, self.config.timeout_sec)
                cands = data.get("candidates") or []
                parts = ((cands[0].get("content") or {}).get("parts") or []) if cands else []
                out_text = "\n".join(str(pt.get("text") or "") for pt in parts if isinstance(pt, dict)).strip()
                refused = detect_provider_refusal(out_text, data)
                if refused and self.config.fallback_to_local:
                    return self._fallback_local_ollama_generate(prompt=full_prompt)
                return {"ok": bool(out_text) and not refused, "provider": "gemini", "model": model, "text": out_text, "raw": data}

            if provider == "openai":
                api_key = self.config.api_key or os.environ.get("OPENAI_API_KEY") or ""
                model = self.config.model or os.environ.get("KAS_OPENAI_VISION_MODEL", "gpt-4o-mini")
                base = (self.config.base_url or os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1")).rstrip("/")
                url = f"{base}/chat/completions"
                headers = {"Content-Type": "application/json"}
                if api_key:
                    headers["Authorization"] = f"Bearer {api_key}"
                payload = {"model": model, "messages": [{"role": "user", "content": full_prompt}]}
                data = self._transport(url, headers, payload, self.config.timeout_sec)
                choices = data.get("choices") or []
                out_text = str((choices[0].get("message") or {}).get("content") or "").strip() if choices else ""
                refused = detect_provider_refusal(out_text, data)
                if refused and self.config.fallback_to_local:
                    return self._fallback_local_ollama_generate(prompt=full_prompt)
                return {"ok": bool(out_text) and not refused, "provider": "openai", "model": model, "text": out_text, "raw": data}

            host = (self.config.base_url or os.environ.get("OLLAMA_HOST") or "http://127.0.0.1:11434").rstrip("/")
            model = self.config.model or self.config.local_model or os.environ.get("KAS_OLLAMA_VISION_MODEL", "qwen2.5vl:7b")
            url = f"{host}/api/generate"
            data = self._transport(
                url,
                {"Content-Type": "application/json"},
                {"model": model, "prompt": full_prompt, "stream": False},
                self.config.timeout_sec,
            )
            out_text = str(data.get("response") or "").strip()
            return {"ok": bool(out_text), "provider": "ollama", "model": model, "text": out_text, "raw": data}
        except Exception as exc:
            return {"ok": False, "provider": provider, "text": "", "error": _redact_vision_error(str(exc))}

    def transcribe_audio_gemini(
        self,
        audio_path: Path,
        prompt: Optional[str] = None,
    ) -> Dict[str, Any]:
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

        eff_prompt = prompt if prompt is not None else PROMPT_TRANSCRIBE_AUDIO
        mime = _guess_mime(p, "audio/wav")
        b64 = base64.b64encode(p.read_bytes()).decode("ascii")
        model = self.config.model or os.environ.get("KAS_GEMINI_MODEL", "gemini-2.5-flash")
        base = (self.config.base_url or "https://generativelanguage.googleapis.com/v1beta").rstrip("/")
        url = f"{base}/models/{model}:generateContent"
        headers = {"Content-Type": "application/json"}
        if api_key:
            headers["x-goog-api-key"] = api_key
        payload: Dict[str, Any] = {
            "contents": [
                {
                    "parts": [
                        {"text": eff_prompt},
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
            refused = detect_provider_refusal(text, data)
            return {
                "ok": bool(text) and not refused,
                "provider": "gemini",
                "model": model,
                "text": text,
                "raw": data,
            }
        except Exception as exc:
            return {"ok": False, "provider": "gemini", "text": "", "error": _redact_vision_error(str(exc))}


__all__ = [
    "PROMPT_ANALYZE_IMAGE",
    "PROMPT_ANALYZE_TEXT",
    "PROMPT_HTR_VIETNAMESE",
    "PROMPT_OCR_ACADEMIC",
    "PROMPT_TRANSCRIBE_AUDIO",
    "VisionLLMClient",
    "VisionLLMConfig",
    "detect_provider_refusal",
]

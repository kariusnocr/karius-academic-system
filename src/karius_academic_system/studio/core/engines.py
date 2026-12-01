"""Bộ khám phá động cơ & tài nguyên hệ thống (`engines.py`).

Tự động phát hiện các công cụ CLI (Tesseract, FFmpeg, Poppler, LibreOffice, whisper.cpp),
thư viện Python tùy chọn (Pillow, NumPy, OpenCV, PyMuPDF, PaddleOCR, EasyOCR, TrOCR,
faster-whisper, Docling, MarkItDown, WeasyPrint...), kết nối Vision/Audio LLM và phông chữ
Unicode TrueType trên Windows, Linux và Android.
"""

from __future__ import annotations

import importlib.util
import os
import platform
import shutil
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


def has_python_module(module_name: str) -> bool:
    """Kiểm tra nhanh sự tồn tại của một gói Python mà không import nặng."""
    try:
        return importlib.util.find_spec(module_name) is not None
    except Exception:
        return False


def find_cli_tool(name: str) -> Optional[str]:
    """Tìm tệp thực thi CLI trong PATH và các đường dẫn cài đặt phổ biến trên Windows/Linux/Android."""
    found = shutil.which(name)
    if found:
        return found

    if platform.system() == "Windows":
        candidates = [
            Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Tesseract-OCR" / f"{name}.exe",
            Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "LibreOffice" / "program" / f"{name}.exe",
            Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / name / f"{name}.exe",
            Path.home() / "scoop" / "shims" / f"{name}.exe",
        ]
        for c in candidates:
            if c.is_file():
                return str(c)
    else:
        for prefix in ("/usr/bin", "/usr/local/bin", "/data/data/com.termux/files/usr/bin"):
            c = Path(prefix) / name
            if c.is_file():
                return str(c)
    return None


def detect_tesseract_languages() -> Tuple[List[str], Optional[str]]:
    """Kiểm tra danh sách gói ngôn ngữ Tesseract đã cài (vd: `vie`, `eng`)."""
    tess = find_cli_tool("tesseract")
    if not tess:
        return [], None
    tessdata_env = os.environ.get("TESSDATA_PREFIX")
    try:
        proc = subprocess.run([tess, "--list-langs"], capture_output=True, text=True, timeout=10)
        lines = (proc.stdout + "\n" + proc.stderr).splitlines()
        langs = [ln.strip() for ln in lines if ln.strip() and not ln.lower().startswith("list of") and "/" not in ln and "\\" not in ln]
        return sorted(set(langs)), tessdata_env
    except Exception:
        return [], tessdata_env


def find_unicode_ttf_font(*, bold: bool = False, serif: bool = True) -> Optional[Path]:
    """Tìm phông TrueType hỗ trợ đầy đủ dấu tiếng Việt Unicode trên Linux, Windows và Android."""
    if serif:
        linux_cands = (
            [
                "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf",
                "/usr/share/fonts/truetype/liberation/LiberationSerif-Bold.ttf",
                "/usr/share/fonts/truetype/freefont/FreeSerifBold.ttf",
                "/usr/share/fonts/truetype/noto/NotoSerif-Bold.ttf",
                "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf",
            ]
            if bold
            else [
                "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf",
                "/usr/share/fonts/truetype/liberation/LiberationSerif-Regular.ttf",
                "/usr/share/fonts/truetype/freefont/FreeSerif.ttf",
                "/usr/share/fonts/truetype/noto/NotoSerif-Regular.ttf",
                "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            ]
        )
        win_cands = (
            [r"C:\Windows\Fonts\timesbd.ttf", r"C:\Windows\Fonts\arialbd.ttf", r"C:\Windows\Fonts\seguisb.ttf"]
            if bold
            else [r"C:\Windows\Fonts\times.ttf", r"C:\Windows\Fonts\arial.ttf", r"C:\Windows\Fonts\segoeui.ttf"]
        )
        android_cands = (
            ["/system/fonts/NotoSerif-Bold.ttf", "/system/fonts/Roboto-Bold.ttf"]
            if bold
            else ["/system/fonts/NotoSerif-Regular.ttf", "/system/fonts/Roboto-Regular.ttf"]
        )
    else:
        linux_cands = (
            [
                "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
                "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
                "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf",
                "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf",
            ]
            if bold
            else [
                "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
                "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
                "/usr/share/fonts/truetype/freefont/FreeSans.ttf",
                "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf",
            ]
        )
        win_cands = (
            [r"C:\Windows\Fonts\arialbd.ttf", r"C:\Windows\Fonts\calibrib.ttf", r"C:\Windows\Fonts\segoeuib.ttf"]
            if bold
            else [r"C:\Windows\Fonts\arial.ttf", r"C:\Windows\Fonts\calibri.ttf", r"C:\Windows\Fonts\segoeui.ttf"]
        )
        android_cands = (
            ["/system/fonts/Roboto-Bold.ttf", "/system/fonts/DroidSans-Bold.ttf"]
            if bold
            else ["/system/fonts/Roboto-Regular.ttf", "/system/fonts/DroidSans.ttf"]
        )

    env_override = os.environ.get("KAS_STUDIO_TTF_BOLD" if bold else "KAS_STUDIO_TTF_REGULAR")
    all_cands: List[str] = []
    if env_override:
        all_cands.append(env_override)
    all_cands.extend(win_cands if platform.system() == "Windows" else (linux_cands + android_cands))

    for fp in all_cands:
        p = Path(fp)
        if p.is_file():
            return p
    return None


def detect_vision_llm_providers() -> Dict[str, Any]:
    """Kiểm tra các nhà cung cấp Vision/Audio LLM đã cấu hình qua biến môi trường."""
    gemini_key = bool(os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY"))
    openai_key = bool(os.environ.get("OPENAI_API_KEY"))
    ollama_host = os.environ.get("OLLAMA_HOST", "").strip()
    return {
        "gemini": {"configured": gemini_key, "model": os.environ.get("KAS_GEMINI_MODEL", "gemini-2.5-flash")},
        "openai": {
            "configured": openai_key,
            "base_url": os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1"),
            "model": os.environ.get("KAS_OPENAI_VISION_MODEL", "gpt-4o-mini"),
        },
        "ollama": {
            "configured": bool(ollama_host),
            "host": ollama_host or "http://127.0.0.1:11434",
            "model": os.environ.get("KAS_OLLAMA_VISION_MODEL", "qwen2.5vl:7b"),
        },
    }


def detect_all_engines() -> Dict[str, Any]:
    """Báo cáo toàn diện khả năng của môi trường hiện tại cho mọi phân hệ số hóa và xuất bản."""
    cli = {
        "tesseract": bool(find_cli_tool("tesseract")),
        "ffmpeg": bool(find_cli_tool("ffmpeg")),
        "ffprobe": bool(find_cli_tool("ffprobe")),
        "pdftoppm": bool(find_cli_tool("pdftoppm")),
        "pdftotext": bool(find_cli_tool("pdftotext")),
        "pdfinfo": bool(find_cli_tool("pdfinfo")),
        "libreoffice": bool(find_cli_tool("libreoffice") or find_cli_tool("soffice")),
        "whisper_cli": bool(find_cli_tool("whisper-cli") or find_cli_tool("whisper")),
    }
    py_mods = {
        "pillow": has_python_module("PIL"),
        "numpy": has_python_module("numpy"),
        "opencv": has_python_module("cv2"),
        "pymupdf": has_python_module("pymupdf") or has_python_module("fitz"),
        "paddleocr": has_python_module("paddleocr"),
        "easyocr": has_python_module("easyocr"),
        "ocrmypdf": has_python_module("ocrmypdf"),
        "docling": has_python_module("docling"),
        "markitdown": has_python_module("markitdown"),
        "transformers_trocr": has_python_module("transformers") and has_python_module("torch"),
        "faster_whisper": has_python_module("faster_whisper"),
        "pyannote_audio": has_python_module("pyannote"),
        "openpyxl": has_python_module("openpyxl"),
        "weasyprint": has_python_module("weasyprint"),
    }
    tess_langs, tessdata_dir = detect_tesseract_languages()
    llm = detect_vision_llm_providers()
    ttf_reg = find_unicode_ttf_font(bold=False, serif=True)
    ttf_bold = find_unicode_ttf_font(bold=True, serif=True)

    any_llm = any(v["configured"] for v in llm.values())

    recommended = {
        "ocr": (
            "paddleocr"
            if py_mods["paddleocr"]
            else ("tesseract" if cli["tesseract"] else ("vision_llm" if any_llm else "pure_fallback"))
        ),
        "htr": (
            "vision_llm"
            if any_llm
            else ("trocr" if py_mods["transformers_trocr"] else ("paddleocr" if py_mods["paddleocr"] else ("tesseract" if cli["tesseract"] else "line_segment_only")))
        ),
        "asr": (
            "faster_whisper"
            if py_mods["faster_whisper"]
            else ("whisper_cli" if cli["whisper_cli"] else ("openai_whisper_api" if llm["openai"]["configured"] else ("gemini_audio" if llm["gemini"]["configured"] else "unavailable")))
        ),
        "docx_builder": "pure_ooxml",
        "pptx_builder": "pure_ooxml",
        "pdf_builder": "pure_pdf_ttf" if ttf_reg else ("weasyprint" if py_mods["weasyprint"] else "pure_pdf_builtin"),
    }

    return {
        "platform": platform.system(),
        "python_version": platform.python_version(),
        "cli": cli,
        "python_modules": py_mods,
        "tesseract_langs": tess_langs,
        "tessdata_dir": tessdata_dir,
        "vision_llm": llm,
        "unicode_ttf": {
            "regular": str(ttf_reg) if ttf_reg else "",
            "bold": str(ttf_bold) if ttf_bold else "",
        },
        "recommended": recommended,
    }

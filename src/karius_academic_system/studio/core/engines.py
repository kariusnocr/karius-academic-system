"""Bộ khám phá động cơ & tài nguyên hệ thống (`engines.py`).

Tự động phát hiện các công cụ CLI (Tesseract, FFmpeg, Poppler, LibreOffice, whisper.cpp),
thư viện Python tùy chọn (Pillow, NumPy, OpenCV, PyMuPDF, PaddleOCR, EasyOCR, TrOCR,
faster-whisper, Docling, MarkItDown, WeasyPrint...), kết nối Vision/Audio LLM và phông chữ
Unicode TrueType trên Windows và Android.
"""

from __future__ import annotations

import importlib.util
import os
import platform
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

_FFMPEG_ENCODERS_CACHE: Dict[str, List[str]] = {}
_FFMPEG_ENCODER_LINE_RE = re.compile(r"^\s*[VAS\.][F\.][S\.][X\.][B\.][D\.]\s+([A-Za-z0-9_\-]+)\b")


def has_python_module(module_name: str) -> bool:
    """Kiểm tra nhanh sự tồn tại của một gói Python mà không import nặng."""
    try:
        return importlib.util.find_spec(module_name) is not None
    except Exception:
        return False


def find_cli_tool(name: str) -> Optional[str]:
    """Tìm tệp thực thi CLI trong PATH, biến môi trường và các vị trí cài đặt phổ biến trên Windows/Android."""
    # 1. Biến môi trường chỉ định trực tiếp (vd: KAS_FFMPEG_DIR, FFMPEG_BINARY, FFPROBE_BINARY)
    env_bin = os.environ.get(f"{name.upper().replace('-', '_')}_BINARY", "").strip()
    if env_bin and Path(env_bin).is_file():
        return str(Path(env_bin).resolve())
    if name in {"ffmpeg", "ffprobe"}:
        ff_dir = os.environ.get("KAS_FFMPEG_DIR", "").strip()
        if ff_dir:
            suffix = ".exe" if platform.system() == "Windows" else ""
            cand_env = Path(ff_dir) / f"{name}{suffix}"
            if cand_env.is_file():
                return str(cand_env.resolve())

    found = shutil.which(name)
    if found:
        return found

    from karius_academic_system.core.tools_env import find_cli_tool as _core_find_cli

    core_found = _core_find_cli(name, refresh=False)
    if core_found:
        return core_found

    if platform.system() == "Windows":
        local_app = Path(os.environ.get("LOCALAPPDATA", ""))
        candidates = [
            Path(os.environ.get("PROGRAMFILES", r"C:\Program Files")) / "Tesseract-OCR" / f"{name}.exe",
            Path(os.environ.get("PROGRAMFILES", r"C:\Program Files")) / "LibreOffice" / "program" / f"{name}.exe",
            Path(r"C:\ffmpeg\bin") / f"{name}.exe",
            Path(r"C:\ProgramData\chocolatey\bin") / f"{name}.exe",
            local_app / "Programs" / name / f"{name}.exe",
            Path.home() / "scoop" / "shims" / f"{name}.exe",
        ]
        for c in candidates:
            if c.is_file():
                return str(c)
        # Tự động phát hiện ffmpeg/ffprobe đi kèm CapCut hoặc các công cụ media trên Windows
        if name in {"ffmpeg", "ffprobe"} and local_app.is_dir():
            capcut_apps = local_app / "CapCut" / "Apps"
            if capcut_apps.is_dir():
                for ver_dir in sorted(capcut_apps.iterdir(), reverse=True):
                    cand_cc = ver_dir / f"{name}.exe"
                    if cand_cc.is_file():
                        return str(cand_cc)
    else:
        termux_prefix = os.environ.get("PREFIX", "").strip()
        prefixes = [p for p in (f"{termux_prefix}/bin" if termux_prefix else "", "/data/data/com.termux/files/usr/bin") if p]
        for prefix in prefixes:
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
    """Tìm phông TrueType hỗ trợ đầy đủ dấu tiếng Việt Unicode trên Windows, Linux và macOS."""
    if serif:
        win_cands = (
            [r"C:\Windows\Fonts\timesbd.ttf", r"C:\Windows\Fonts\arialbd.ttf", r"C:\Windows\Fonts\seguisb.ttf"]
            if bold
            else [r"C:\Windows\Fonts\times.ttf", r"C:\Windows\Fonts\arial.ttf", r"C:\Windows\Fonts\segoeui.ttf"]
        )
        posix_cands = (
            [
                "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf",
                "/usr/share/fonts/truetype/noto/NotoSerif-Bold.ttf",
                "/usr/share/fonts/truetype/liberation/LiberationSerif-Bold.ttf",
                "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
                "/System/Library/Fonts/Supplemental/Times New Roman Bold.ttf",
                "/Library/Fonts/Arial Bold.ttf",
                "/system/fonts/NotoSerif-Bold.ttf",
                "/system/fonts/Roboto-Bold.ttf",
            ]
            if bold
            else [
                "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf",
                "/usr/share/fonts/truetype/noto/NotoSerif-Regular.ttf",
                "/usr/share/fonts/truetype/liberation/LiberationSerif-Regular.ttf",
                "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
                "/System/Library/Fonts/Supplemental/Times New Roman.ttf",
                "/Library/Fonts/Arial.ttf",
                "/system/fonts/NotoSerif-Regular.ttf",
                "/system/fonts/Roboto-Regular.ttf",
            ]
        )
    else:
        win_cands = (
            [r"C:\Windows\Fonts\arialbd.ttf", r"C:\Windows\Fonts\calibrib.ttf", r"C:\Windows\Fonts\segoeuib.ttf"]
            if bold
            else [r"C:\Windows\Fonts\arial.ttf", r"C:\Windows\Fonts\calibri.ttf", r"C:\Windows\Fonts\segoeui.ttf"]
        )
        posix_cands = (
            [
                "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
                "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf",
                "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
                "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
                "/system/fonts/Roboto-Bold.ttf",
                "/system/fonts/DroidSans-Bold.ttf",
            ]
            if bold
            else [
                "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
                "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf",
                "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
                "/System/Library/Fonts/Supplemental/Arial.ttf",
                "/system/fonts/Roboto-Regular.ttf",
                "/system/fonts/DroidSans.ttf",
            ]
        )

    env_override = os.environ.get("KAS_STUDIO_TTF_BOLD" if bold else "KAS_STUDIO_TTF_REGULAR")
    all_cands: List[str] = []
    if env_override:
        all_cands.append(env_override)
    all_cands.extend(win_cands if platform.system() == "Windows" else posix_cands)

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


def detect_asr_engines() -> Dict[str, Any]:
    """Report availability of multilingual faster-whisper and optional PhoWhisper without heavy imports."""
    has_fw = has_python_module("faster_whisper")
    has_transformers_torch = has_python_module("transformers") and has_python_module("torch")
    pho_env = os.environ.get("KAS_PHOWHISPER_MODEL", "").strip()
    has_pho_local = bool(pho_env and Path(pho_env).exists())
    has_phowhisper = bool(has_transformers_torch or (has_fw and has_pho_local))
    return {
        "faster_whisper": {
            "available": has_fw,
            "recommended_model": "large-v3-turbo",
            "multilingual": True,
            "languages": "99+",
        },
        "phowhisper": {
            "available": has_phowhisper,
            "optional": True,
            "recommended_model": "vinai/PhoWhisper-medium",
            "languages": ["vi"],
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
    asr_models = detect_asr_engines()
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
        "faster_whisper": asr_models["faster_whisper"]["available"],
        "phowhisper": asr_models["phowhisper"]["available"],
        "pyannote_audio": has_python_module("pyannote"),
        "openpyxl": has_python_module("openpyxl"),
        "weasyprint": has_python_module("weasyprint"),
        "latex2mathml": has_python_module("latex2mathml"),
        "mathml2omml": has_python_module("mathml2omml"),
        "sympy": has_python_module("sympy"),
        "rapid_latex_ocr": has_python_module("rapid_latex_ocr"),
        "argostranslate": has_python_module("argostranslate"),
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
        "asr_model": "large-v3-turbo",
        "docx_builder": "pure_ooxml",
        "pptx_builder": "pure_ooxml",
        "pdf_builder": "pure_pdf_ttf" if ttf_reg else ("weasyprint" if py_mods["weasyprint"] else "pure_pdf_builtin"),
        "formula_omml": "mathml2omml" if (py_mods["latex2mathml"] and py_mods["mathml2omml"]) else "pure_ooxml_omml",
        "formula_ocr": "rapid_latex_ocr" if py_mods["rapid_latex_ocr"] else ("vision_llm" if any_llm else "pure_fallback"),
        "translator": "argos" if py_mods["argostranslate"] else ("ollama" if llm["ollama"]["configured"] else "host_ai"),
    }

    return {
        "platform": platform.system(),
        "python_version": platform.python_version(),
        "cli": cli,
        "python_modules": py_mods,
        "tesseract_langs": tess_langs,
        "tessdata_dir": tessdata_dir,
        "vision_llm": llm,
        "asr_models": asr_models,
        "unicode_ttf": {
            "regular": str(ttf_reg) if ttf_reg else "",
            "bold": str(ttf_bold) if ttf_bold else "",
        },
        "recommended": recommended,
    }


def detect_ffmpeg_encoders(*, use_cache: bool = True, timeout_sec: float = 8.0) -> List[str]:
    """Liệt kê danh sách bộ mã hóa (encoders) FFmpeg khả dụng trên máy hiện tại (có cache theo đường dẫn binary)."""
    ffmpeg = find_cli_tool("ffmpeg")
    if not ffmpeg:
        return []
    if use_cache and ffmpeg in _FFMPEG_ENCODERS_CACHE:
        return list(_FFMPEG_ENCODERS_CACHE[ffmpeg])

    try:
        proc = subprocess.run(
            [ffmpeg, "-hide_banner", "-encoders"],
            capture_output=True,
            text=True,
            timeout=timeout_sec,
        )
    except Exception:
        return []

    output = f"{proc.stdout or ''}\n{proc.stderr or ''}"
    encoders: List[str] = []
    seen: set[str] = set()
    in_table = False
    for line in output.splitlines():
        stripped = line.strip()
        if not in_table:
            if stripped.startswith("------"):
                in_table = True
            continue
        m = _FFMPEG_ENCODER_LINE_RE.match(line)
        if m:
            name = m.group(1)
            if name not in seen:
                seen.add(name)
                encoders.append(name)

    encoders.sort()
    _FFMPEG_ENCODERS_CACHE[ffmpeg] = encoders
    return list(encoders)


def pick_available_video_encoder(
    preferred: Sequence[str] = ("libx264", "mpeg4", "mjpeg"),
    *,
    use_cache: bool = True,
) -> Optional[str]:
    """Chọn bộ mã hóa video ưu tiên đầu tiên khả dụng trong bản cài FFmpeg hiện tại."""
    available = detect_ffmpeg_encoders(use_cache=use_cache)
    if not available:
        return None
    avail_set = set(available)
    avail_lower = {enc.lower(): enc for enc in available}
    for cand in preferred:
        if cand in avail_set:
            return cand
        low = cand.lower()
        if low in avail_lower:
            return avail_lower[low]
    return None

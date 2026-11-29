"""Động cơ OCR hợp nhất dùng chung (`tesseract` `vie+eng` + `pdftoppm`) cho [13], [16], [18]."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import List, Optional, Tuple

from karius_academic_system.core.config import tessdata_dir
from karius_academic_system.core.tools_env import find_cli_tool, shared_tessdata_dir
from karius_academic_system.core.utils import nfc

_TESSERACT_LANG_CACHE: Optional[Tuple[str, Optional[str]]] = None


def reset_ocr_cache() -> None:
    global _TESSERACT_LANG_CACHE
    _TESSERACT_LANG_CACHE = None


def resolve_tesseract_lang(force_refresh: bool = False) -> Tuple[str, Optional[str]]:
    """Tự động phát hiện gói ngôn ngữ `vie+eng` (ưu tiên `~/.local/share/kas/tessdata` rồi đến hệ thống)."""
    global _TESSERACT_LANG_CACHE
    if _TESSERACT_LANG_CACHE is not None and not force_refresh:
        return _TESSERACT_LANG_CACHE

    tess_bin = find_cli_tool("tesseract", refresh=force_refresh)
    if not tess_bin:
        _TESSERACT_LANG_CACHE = ("", None)
        return _TESSERACT_LANG_CACHE

    env_td: Optional[str] = None
    for candidate_td in (shared_tessdata_dir(), tessdata_dir()):
        if (candidate_td / "vie.traineddata").exists():
            env_td = str(candidate_td)
            break
    if not env_td:
        env_td = os.environ.get("TESSDATA_PREFIX")

    env = os.environ.copy()
    if env_td:
        env["TESSDATA_PREFIX"] = env_td
    try:
        proc = subprocess.run([tess_bin, "--list-langs"], capture_output=True, text=True, timeout=10, env=env)
        langs = {ln.strip() for ln in (proc.stdout + "\n" + proc.stderr).splitlines()[1:] if ln.strip()}
    except Exception:
        langs = {"eng"}

    if "vie" in langs and "eng" in langs:
        res = ("vie+eng", env_td)
    elif "vie" in langs:
        res = ("vie", env_td)
    elif "eng" in langs:
        res = ("eng", env_td)
    else:
        res = (next(iter(langs), "eng"), env_td)

    _TESSERACT_LANG_CACHE = res
    return res


def _pil_lanczos():
    from PIL import Image  # type: ignore

    return getattr(getattr(Image, "Resampling", Image), "LANCZOS", getattr(Image, "BICUBIC", 3))


def ocr_pil_image(img, psm: int = 3, max_chars: int = 50_000, timeout: int = 35) -> Tuple[str, str]:
    """Tiền xử lý tương phản + phóng đại nhẹ ảnh PIL rồi nhận dạng bằng `tesseract` (`vie+eng`)."""
    from PIL import ImageOps  # type: ignore

    lang, tess_prefix = resolve_tesseract_lang()
    if not lang:
        return "", ""

    w, h = img.size
    gray = img.convert("L")
    if 0 < max(w, h) < 1000:
        scale = min(3.0, 1200.0 / float(max(w, h)))
        gray = gray.resize((max(16, int(w * scale)), max(16, int(h * scale))), _pil_lanczos())
    gray = ImageOps.autocontrast(gray, cutoff=1)

    fd, tmp_png = tempfile.mkstemp(prefix="kas_ocr_", suffix=".png")
    os.close(fd)
    env = os.environ.copy()
    if tess_prefix:
        env["TESSDATA_PREFIX"] = tess_prefix
    tess_bin = find_cli_tool("tesseract") or "tesseract"
    try:
        gray.save(tmp_png, format="PNG")
        proc = subprocess.run(
            [tess_bin, tmp_png, "stdout", "-l", lang, "--psm", str(psm)],
            capture_output=True,
            text=True,
            timeout=timeout,
            env=env,
        )
        if proc.returncode != 0 or not proc.stdout:
            return "", lang
        lines = [re.sub(r"[ \t\f\v]+", " ", ln).strip() for ln in nfc(proc.stdout).splitlines()]
        clean = "\n".join(ln for ln in lines if ln)
        return clean[:max_chars], lang
    except Exception:
        return "", lang
    finally:
        try:
            os.remove(tmp_png)
        except OSError:
            pass


def ocr_image_file(path: Path, psm: int = 3, max_chars: int = 50_000, timeout: int = 35) -> Tuple[str, str]:
    """Chạy OCR trên tệp ảnh (dùng tiền xử lý PIL nếu có, fallback trực tiếp sang CLI `tesseract`)."""
    lang, tess_prefix = resolve_tesseract_lang()
    if not lang:
        return "", ""
    try:
        from PIL import Image  # type: ignore

        with Image.open(path) as im:
            return ocr_pil_image(im, psm=psm, max_chars=max_chars, timeout=timeout)
    except Exception:
        pass

    tess_bin = find_cli_tool("tesseract") or "tesseract"
    env = os.environ.copy()
    if tess_prefix:
        env["TESSDATA_PREFIX"] = tess_prefix
    try:
        proc = subprocess.run(
            [tess_bin, str(path), "stdout", "-l", lang, "--psm", str(psm)],
            capture_output=True,
            text=True,
            timeout=timeout,
            env=env,
        )
        if proc.returncode == 0 and proc.stdout:
            return nfc(proc.stdout).strip()[:max_chars], lang
    except Exception:
        pass
    return "", lang


def ocr_pdf_pages(path: Path, max_ocr_pages: int = 5, dpi: int = 150) -> Tuple[str, str]:
    """Chuyển các trang đầu của PDF scan sang PNG bằng `pdftoppm` và OCR bằng `tesseract` (`vie+eng`)."""
    lang, tess_prefix = resolve_tesseract_lang()
    pdftoppm_bin = find_cli_tool("pdftoppm")
    tess_bin = find_cli_tool("tesseract")
    if not lang or not pdftoppm_bin or not tess_bin:
        return "", lang

    tmp_dir = Path(tempfile.mkdtemp(prefix="kas_pdf_ocr_"))
    env = os.environ.copy()
    if tess_prefix:
        env["TESSDATA_PREFIX"] = tess_prefix
    try:
        prefix = tmp_dir / "page"
        subprocess.run(
            [pdftoppm_bin, "-png", "-r", str(dpi), "-f", "1", "-l", str(max_ocr_pages), str(path), str(prefix)],
            capture_output=True,
            timeout=90,
            check=False,
        )
        chunks: List[str] = []
        for img in sorted(tmp_dir.glob("page*.png")):
            proc = subprocess.run(
                [tess_bin, str(img), "stdout", "-l", lang],
                capture_output=True,
                text=True,
                timeout=45,
                env=env,
            )
            if proc.returncode == 0 and proc.stdout:
                chunks.append(nfc(proc.stdout))
        return "\n".join(chunks), lang
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def ocrmypdf_available() -> bool:
    """Kiểm tra xem `ocrmypdf` (CLI hoặc mô-đun Python) có khả dụng hay không."""
    if find_cli_tool("ocrmypdf"):
        return True
    try:
        import importlib.util

        return importlib.util.find_spec("ocrmypdf") is not None
    except Exception:
        return False


def make_searchable_pdfa(
    src_pdf: Path,
    dst_pdf: Optional[Path] = None,
    *,
    lang: Optional[str] = None,
    deskew: bool = True,
    clean: bool = False,
    skip_text: bool = True,
    force_ocr: bool = False,
    output_type: str = "pdfa",
    extract_sidecar: bool = True,
    timeout: int = 600,
) -> dict:
    """Chuyển PDF scan thành **PDF/A tìm kiếm được** qua `ocrmypdf` (giữ nguyên tệp gốc an toàn).

    Mặc định xuất ra `<tên>_searchable.pdf` kế bên tệp gốc (không ghi đè tệp gốc trừ khi `dst_pdf == src_pdf`,
    khi đó dùng tệp tạm + thay thế nguyên tử sau khi xác minh thành công).
    """
    src = Path(src_pdf).resolve()
    if not src.is_file():
        return {"ok": False, "engine": "ocrmypdf", "error": f"Không tìm thấy tệp PDF nguồn: {src}"}

    cli_bin = find_cli_tool("ocrmypdf")
    if not cli_bin:
        try:
            import importlib.util
            import sys

            if importlib.util.find_spec("ocrmypdf") is not None:
                cmd_base = [sys.executable, "-m", "ocrmypdf"]
            else:
                cmd_base = []
        except Exception:
            cmd_base = []
    else:
        cmd_base = [cli_bin]

    if not cmd_base:
        return {
            "ok": False,
            "engine": "ocrmypdf",
            "input_path": str(src),
            "error": "Chưa cài `ocrmypdf`. Cài tuỳ chọn bằng: `pip install ocrmypdf` (kèm `tesseract` & `ghostscript`).",
        }

    detected_lang, tess_prefix = resolve_tesseract_lang()
    eff_lang = (lang or detected_lang or "vie+eng").strip()
    out_path = Path(dst_pdf).resolve() if dst_pdf else src.with_name(f"{src.stem}_searchable.pdf")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    in_place = out_path == src

    tmp_dir = Path(tempfile.mkdtemp(prefix="kas_pdfa_"))
    tmp_out = tmp_dir / "out.pdf"
    sidecar_path = tmp_dir / "sidecar.txt"
    env = os.environ.copy()
    if tess_prefix:
        env["TESSDATA_PREFIX"] = tess_prefix

    cmd = [*cmd_base, "-l", eff_lang, "--output-type", output_type or "pdfa"]
    if deskew:
        cmd.append("--deskew")
    if clean:
        cmd.append("--clean")
    if force_ocr:
        cmd.append("--force-ocr")
    elif skip_text:
        cmd.append("--skip-text")
    if extract_sidecar:
        cmd.extend(["--sidecar", str(sidecar_path)])
    cmd.extend([str(src), str(tmp_out)])

    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=env)
        if proc.returncode != 0 or not tmp_out.is_file():
            err_msg = (proc.stderr or proc.stdout or f"exit code {proc.returncode}").strip()[:600]
            return {
                "ok": False,
                "engine": "ocrmypdf",
                "input_path": str(src),
                "output_path": str(out_path),
                "lang": eff_lang,
                "command": cmd,
                "error": err_msg,
            }
        sidecar_text = ""
        if extract_sidecar and sidecar_path.is_file():
            sidecar_text = nfc(sidecar_path.read_text(encoding="utf-8", errors="replace")).strip()
        if in_place:
            backup = src.with_name(f"{src.stem}.orig_backup{src.suffix}")
            if not backup.exists():
                shutil.copy2(src, backup)
            shutil.move(str(tmp_out), str(out_path))
        else:
            shutil.move(str(tmp_out), str(out_path))
        return {
            "ok": True,
            "engine": "ocrmypdf",
            "input_path": str(src),
            "output_path": str(out_path),
            "preserved_original": not in_place,
            "lang": eff_lang,
            "output_type": output_type or "pdfa",
            "output_bytes": out_path.stat().st_size,
            "sidecar_text": sidecar_text,
            "sidecar_chars": len(sidecar_text),
            "command": cmd,
        }
    except subprocess.TimeoutExpired:
        return {
            "ok": False,
            "engine": "ocrmypdf",
            "input_path": str(src),
            "output_path": str(out_path),
            "error": f"Quá thời gian xử lý OCRmyPDF ({timeout}s).",
        }
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


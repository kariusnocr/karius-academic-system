"""OCR Backends (Tesseract, PaddleOCR, EasyOCR, optional MIT RapidLaTeXOCR & Docling, OCRmyPDF) (`ocr_backends.py`, L3)."""

from __future__ import annotations

import contextlib
import importlib.util
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unicodedata
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple, Union

from karius_academic_system.studio.core.engines import detect_tesseract_languages, find_cli_tool, has_python_module
from karius_academic_system.studio.core.formulas import (
    detect_formula_domain,
    extract_formulas_from_text,
    extract_si_units,
    latex_to_mathml,
    latex_to_unicode_pretty,
    mask_formulas,
    restore_formulas,
    validate_formula,
)
from karius_academic_system.studio.core.ir import BlockType, DocBlock, FormulaData


@dataclass
class OCRBox:
    """Word or line bounding box with confidence score."""

    text: str
    left: int
    top: int
    width: int
    height: int
    confidence: float = 95.0
    block_num: int = 1
    line_num: int = 1

    @property
    def right(self) -> int:
        return self.left + self.width

    @property
    def bottom(self) -> int:
        return self.top + self.height

    @property
    def cx(self) -> float:
        return self.left + self.width / 2.0

    @property
    def cy(self) -> float:
        return self.top + self.height / 2.0

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class OCRPageResult:
    """Structured OCR output for one image or PDF page."""

    page_number: int
    image_path: str
    width: int
    height: int
    engine_used: str
    columns_detected: int = 1
    boxes: List[OCRBox] = field(default_factory=list)
    lines: List[OCRBox] = field(default_factory=list)
    raw_text: str = ""
    avg_confidence: float = 100.0
    warnings: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def parse_tesseract_tsv(tsv_text: str) -> Tuple[List[OCRBox], List[OCRBox]]:
    """Parse `tesseract ... tsv` output into `(word_boxes, line_boxes)`."""
    words: List[OCRBox] = []
    grouped: Dict[Tuple[int, int, int], List[OCRBox]] = {}
    for idx, raw in enumerate((tsv_text or "").splitlines()):
        if idx == 0 or not raw.strip():
            continue
        parts = raw.split("\t")
        if len(parts) < 12:
            continue
        try:
            level, b_num, p_num, l_num = int(parts[0]), int(parts[2]), int(parts[3]), int(parts[4])
            left, top, width, height, conf = int(parts[6]), int(parts[7]), int(parts[8]), int(parts[9]), float(parts[10])
            word = parts[11].strip()
        except ValueError:
            continue
        if level != 5 or not word or (conf < 15 and len(word) <= 2 and re.match(r"^[\|\_\~\=\-\.\,\'\`]+$", word)):
            continue
        wb = OCRBox(word, left, top, width, height, max(0.0, conf), b_num, l_num)
        words.append(wb)
        grouped.setdefault((b_num, p_num, l_num), []).append(wb)

    lines: List[OCRBox] = []
    for key, wlist in grouped.items():
        wlist.sort(key=lambda b: b.left)
        x0, y0, x1, y1 = min(b.left for b in wlist), min(b.top for b in wlist), max(b.right for b in wlist), max(b.bottom for b in wlist)
        avg_c = sum(b.confidence for b in wlist) / max(1, len(wlist))
        lines.append(OCRBox(" ".join(b.text for b in wlist), x0, y0, x1 - x0, y1 - y0, round(avg_c, 2), key[0], key[2]))
    return words, lines


def _run_tesseract_page(img_path: Path, *, lang: str = "auto", psm: int = 6) -> Tuple[List[OCRBox], List[OCRBox], str]:
    tess_bin = find_cli_tool("tesseract")
    if not tess_bin:
        raise RuntimeError("Không tìm thấy lệnh `tesseract` trên hệ thống.")
    if lang == "auto":
        installed, _ = detect_tesseract_languages()
        lang = "vie+eng" if ("vie" in installed and "eng" in installed) else ("vie" if "vie" in installed else "eng")
    env = {**os.environ, "OMP_THREAD_LIMIT": "1"}
    proc = subprocess.run([tess_bin, str(img_path), "stdout", "-l", lang, "--psm", str(psm), "tsv"], capture_output=True, text=True, env=env, timeout=90)
    if proc.returncode != 0 and not proc.stdout.strip():
        raise RuntimeError(f"Tesseract thất bại: {proc.stderr[:300]}")
    words, lines = parse_tesseract_tsv(proc.stdout or "")
    return words, lines, f"tesseract({lang})"


def _run_paddleocr_page(img_path: Path, *, lang: str = "vi") -> Tuple[List[OCRBox], List[OCRBox], str]:
    from paddleocr import PaddleOCR  # type: ignore

    ocr = PaddleOCR(use_angle_cls=True, lang="vi" if lang.startswith("vi") else "en", show_log=False)
    lines: List[OCRBox] = []
    for page_item in ocr.ocr(str(img_path), cls=True) or []:
        for entry in page_item or []:
            pts, (txt, score) = entry[0], entry[1]
            xs, ys = [int(p[0]) for p in pts], [int(p[1]) for p in pts]
            lines.append(OCRBox(str(txt).strip(), min(xs), min(ys), max(1, max(xs) - min(xs)), max(1, max(ys) - min(ys)), round(float(score) * 100.0, 2)))
    return list(lines), lines, "paddleocr"


def _run_easyocr_page(img_path: Path, *, lang: str = "vi") -> Tuple[List[OCRBox], List[OCRBox], str]:
    import easyocr  # type: ignore

    reader = easyocr.Reader(["vi", "en"] if lang.startswith("vi") else ["en"], gpu=False, verbose=False)
    lines = [
        OCRBox(
            str(txt).strip(), min(xs), min(ys), max(1, max(xs) - min(xs)), max(1, max(ys) - min(ys)), round(float(score) * 100.0, 2)
        )
        for pts, txt, score in reader.readtext(str(img_path))
        for xs, ys in [([int(p[0]) for p in pts], [int(p[1]) for p in pts])]
    ]
    return list(lines), lines, "easyocr"


def recognize_formula_rapid_latex(image_path: Path) -> Optional[str]:
    """Optional lazy MIT `rapid_latex_ocr` adapter to extract LaTeX from a cropped formula image."""
    try:
        from rapid_latex_ocr import LatexOCR  # type: ignore[import-not-found]

        engine = LatexOCR()
        res = engine(str(image_path))
        latex = str(res[0] if isinstance(res, tuple) else res or "").strip()
        return latex or None
    except Exception:
        return None


def extract_document_with_docling(source_path: Path) -> Optional[Dict[str, Any]]:
    """Optional lazy MIT `docling` adapter returning Markdown + extracted equation metadata."""
    try:
        from docling.document_converter import DocumentConverter  # type: ignore[import-not-found]

        result = DocumentConverter().convert(str(source_path))
        doc = getattr(result, "document", None)
        if doc is None or not hasattr(doc, "export_to_markdown"):
            return None
        md = str(doc.export_to_markdown() or "").strip()
        return {"engine": "docling", "markdown": md} if md else None
    except Exception:
        return None


def enrich_equation_blocks(blocks: List[DocBlock], *, source_crop_path: str = "", use_rapid_latex: bool = False) -> List[DocBlock]:
    """Enrich `BlockType.EQUATION` blocks with `FormulaData` (optional RapidLaTeXOCR + pure-Python MathML/QA)."""
    for blk in blocks:
        if blk.block_type != BlockType.EQUATION:
            continue
        expr = (blk.formula_data.latex if blk.formula_data and blk.formula_data.latex else blk.text).strip()
        if (
            use_rapid_latex
            and source_crop_path
            and Path(source_crop_path).is_file()
            and (rapid_tex := recognize_formula_rapid_latex(Path(source_crop_path)))
        ):
            expr = rapid_tex
            blk.text = expr
        if not expr:
            continue
        qa = validate_formula(expr)
        blk.formula_data = FormulaData(
            raw=blk.formula_data.raw if blk.formula_data else f"$${expr}$$",
            latex=expr,
            mathml=latex_to_mathml(expr),
            unicode_pretty=latex_to_unicode_pretty(expr),
            domain=detect_formula_domain(expr),
            si_units=extract_si_units(expr),
            source_crop_path=source_crop_path,
            qa_status=qa.status,
        )
    return blocks


# ---------------------------------------------------------------------------
# Lightweight Tesseract & OCRmyPDF Utilities
# ---------------------------------------------------------------------------

_TESSERACT_LANG_CACHE: Optional[Tuple[str, Optional[str]]] = None


def reset_ocr_cache() -> None:
    global _TESSERACT_LANG_CACHE
    _TESSERACT_LANG_CACHE = None


def resolve_tesseract_lang(force_refresh: bool = False) -> Tuple[str, Optional[str]]:
    """Detect `vie+eng` Tesseract language packs (prefers local KAS tessdata)."""
    from karius_academic_system.core.config import tessdata_dir
    from karius_academic_system.core.tools_env import find_cli_tool as _find_cli
    from karius_academic_system.core.tools_env import shared_tessdata_dir

    global _TESSERACT_LANG_CACHE
    if _TESSERACT_LANG_CACHE is not None and not force_refresh:
        return _TESSERACT_LANG_CACHE
    tess_bin = _find_cli("tesseract", refresh=force_refresh)
    if not tess_bin:
        _TESSERACT_LANG_CACHE = ("", None)
        return _TESSERACT_LANG_CACHE

    env_td = next((str(td) for td in (shared_tessdata_dir(), tessdata_dir()) if (td / "vie.traineddata").exists()), os.environ.get("TESSDATA_PREFIX"))
    env = {**os.environ, **({"TESSDATA_PREFIX": env_td} if env_td else {})}
    try:
        proc = subprocess.run([tess_bin, "--list-langs"], capture_output=True, text=True, timeout=10, env=env)
        langs = {ln.strip() for ln in (proc.stdout + "\n" + proc.stderr).splitlines()[1:] if ln.strip()}
    except Exception:
        langs = {"eng"}

    if "vie" in langs and "eng" in langs:
        res: Tuple[str, Optional[str]] = ("vie+eng", env_td)
    elif "vie" in langs:
        res = ("vie", env_td)
    elif "eng" in langs:
        res = ("eng", env_td)
    else:
        res = (next(iter(langs), "eng"), env_td)
    _TESSERACT_LANG_CACHE = res
    return res


def _pil_lanczos() -> Any:
    from PIL import Image  # type: ignore

    return getattr(getattr(Image, "Resampling", Image), "LANCZOS", getattr(Image, "BICUBIC", 3))


def ocr_pil_image(img: Any, psm: int = 3, max_chars: int = 50_000, timeout: int = 35) -> Tuple[str, str]:
    """Preprocess contrast/scale on PIL image and OCR with Tesseract."""
    from PIL import ImageOps  # type: ignore

    from karius_academic_system.core.utils import nfc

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
    env = {**os.environ, **({"TESSDATA_PREFIX": tess_prefix} if tess_prefix else {})}
    try:
        gray.save(tmp_png, format="PNG")
        proc = subprocess.run([find_cli_tool("tesseract") or "tesseract", tmp_png, "stdout", "-l", lang, "--psm", str(psm)], capture_output=True, text=True, timeout=timeout, env=env)
        if proc.returncode != 0 or not proc.stdout:
            return "", lang
        clean = "\n".join(ln for raw in nfc(proc.stdout).splitlines() if (ln := re.sub(r"[ \t\f\v]+", " ", raw).strip()))
        return clean[:max_chars], lang
    except Exception:
        return "", lang
    finally:
        with contextlib.suppress(OSError):
            os.remove(tmp_png)


def ocr_image_file(path: Path, psm: int = 3, max_chars: int = 50_000, timeout: int = 35) -> Tuple[str, str]:
    from karius_academic_system.core.utils import nfc

    lang, tess_prefix = resolve_tesseract_lang()
    if not lang:
        return "", ""
    try:
        from PIL import Image  # type: ignore

        with Image.open(path) as im:
            return ocr_pil_image(im, psm=psm, max_chars=max_chars, timeout=timeout)
    except Exception:
        pass
    env = {**os.environ, **({"TESSDATA_PREFIX": tess_prefix} if tess_prefix else {})}
    try:
        proc = subprocess.run([find_cli_tool("tesseract") or "tesseract", str(path), "stdout", "-l", lang, "--psm", str(psm)], capture_output=True, text=True, timeout=timeout, env=env)
        if proc.returncode == 0 and proc.stdout:
            return nfc(proc.stdout).strip()[:max_chars], lang
    except Exception:
        pass
    return "", lang


def ocr_pdf_pages(path: Path, max_ocr_pages: int = 5, dpi: int = 150) -> Tuple[str, str]:
    from karius_academic_system.core.utils import nfc

    lang, tess_prefix = resolve_tesseract_lang()
    pdftoppm_bin, tess_bin = find_cli_tool("pdftoppm"), find_cli_tool("tesseract")
    if not lang or not pdftoppm_bin or not tess_bin:
        return "", lang
    tmp_dir = Path(tempfile.mkdtemp(prefix="kas_pdf_ocr_"))
    env = {**os.environ, **({"TESSDATA_PREFIX": tess_prefix} if tess_prefix else {})}
    try:
        subprocess.run([pdftoppm_bin, "-png", "-r", str(dpi), "-f", "1", "-l", str(max_ocr_pages), str(path), str(tmp_dir / "page")], capture_output=True, timeout=90, check=False)
        chunks = [
            nfc(proc.stdout)
            for img in sorted(tmp_dir.glob("page*.png"))
            if (proc := subprocess.run([tess_bin, str(img), "stdout", "-l", lang], capture_output=True, text=True, timeout=45, env=env)).returncode == 0 and proc.stdout
        ]
        return "\n".join(chunks), lang
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def _resolve_facade_attr(name: str, default: Any) -> Any:
    """Resolve optional monkeypatch overrides applied to the `studio.vision.ocr` facade."""
    facade = sys.modules.get("karius_academic_system.studio.vision.ocr")
    return getattr(facade, name, default) if facade is not None else default


def ocrmypdf_available() -> bool:
    find_cli = _resolve_facade_attr("find_cli_tool", find_cli_tool)
    return bool(find_cli("ocrmypdf")) or has_python_module("ocrmypdf")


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
) -> Dict[str, Any]:
    """Convert scanned PDF to searchable PDF/A via `ocrmypdf`."""
    from karius_academic_system.core.utils import nfc

    find_cli = _resolve_facade_attr("find_cli_tool", find_cli_tool)
    resolve_lang = _resolve_facade_attr("resolve_tesseract_lang", resolve_tesseract_lang)
    subproc = _resolve_facade_attr("subprocess", subprocess)

    src = Path(src_pdf).resolve()
    if not src.is_file():
        return {"ok": False, "engine": "ocrmypdf", "error": f"Không tìm thấy tệp PDF nguồn: {src}"}
    cli_bin = find_cli("ocrmypdf")
    if cli_bin:
        cmd_base = [cli_bin]
    elif has_python_module("ocrmypdf"):
        cmd_base = [sys.executable, "-m", "ocrmypdf"]
    else:
        return {"ok": False, "engine": "ocrmypdf", "input_path": str(src), "error": "Chưa cài `ocrmypdf`. Cài tuỳ chọn bằng: `pip install ocrmypdf` (kèm `tesseract` & `ghostscript`)."}

    detected_lang, tess_prefix = resolve_lang()
    eff_lang = (lang or detected_lang or "vie+eng").strip()
    out_path = Path(dst_pdf).resolve() if dst_pdf else src.with_name(f"{src.stem}_searchable.pdf")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    in_place = out_path == src

    tmp_dir = Path(tempfile.mkdtemp(prefix="kas_pdfa_"))
    tmp_out, sidecar_path = tmp_dir / "out.pdf", tmp_dir / "sidecar.txt"
    env = {**os.environ, **({"TESSDATA_PREFIX": tess_prefix} if tess_prefix else {})}
    cmd = [*cmd_base, "-l", eff_lang, "--output-type", output_type or "pdfa"]
    cmd.extend(flag for cond, flag in ((deskew, "--deskew"), (clean, "--clean"), (force_ocr, "--force-ocr"), (not force_ocr and skip_text, "--skip-text")) if cond)
    if extract_sidecar:
        cmd.extend(["--sidecar", str(sidecar_path)])
    cmd.extend([str(src), str(tmp_out)])

    try:
        proc = subproc.run(cmd, capture_output=True, text=True, timeout=timeout, env=env)
        if proc.returncode != 0 or not tmp_out.is_file():
            return {"ok": False, "engine": "ocrmypdf", "input_path": str(src), "output_path": str(out_path), "lang": eff_lang, "command": cmd, "error": (proc.stderr or proc.stdout or f"exit code {proc.returncode}").strip()[:600]}
        sidecar_text = nfc(sidecar_path.read_text(encoding="utf-8", errors="replace")).strip() if (extract_sidecar and sidecar_path.is_file()) else ""
        if in_place:
            backup = src.with_name(f"{src.stem}.orig_backup{src.suffix}")
            if not backup.exists():
                shutil.copy2(src, backup)
        shutil.move(str(tmp_out), str(out_path))
        return {"ok": True, "engine": "ocrmypdf", "input_path": str(src), "output_path": str(out_path), "preserved_original": not in_place, "lang": eff_lang, "output_type": output_type or "pdfa", "output_bytes": out_path.stat().st_size, "sidecar_text": sidecar_text, "sidecar_chars": len(sidecar_text), "command": cmd}
    except subprocess.TimeoutExpired:
        return {"ok": False, "engine": "ocrmypdf", "input_path": str(src), "output_path": str(out_path), "error": f"Quá thời gian xử lý OCRmyPDF ({timeout}s)."}
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


# Lazy MIT/Apache Optional OCR & Formula Adapters (`granite_docling`, `unimernet`)
_GRANITE_DEFAULT_MODEL = "ibm-granite/granite-docling-258M"
_UNIMERNET_DEFAULT_MODEL = "wanderkid/unimernet_base"
_GRANITE_INSTALL_HINT = "pip install docling transformers"
_UNIMERNET_INSTALL_HINT = "pip install unimernet torch"


def _spec_installed(module_name: str) -> bool:
    try:
        return importlib.util.find_spec(module_name) is not None
    except Exception:
        return False


def is_granite_docling_available() -> bool:
    """Return True when optional Apache-2.0/MIT Granite-Docling runtime (`docling` or `transformers`) is installed."""
    return _spec_installed("docling") or _spec_installed("transformers")


def is_unimernet_available() -> bool:
    """Return True when optional Apache-2.0/MIT UniMERNet runtime (`unimernet` + `torch`) is installed."""
    return _spec_installed("unimernet") and _spec_installed("torch")


def _nfc_safe_text(text: str) -> str:
    """Normalize prose to NFC while preserving formulas/SI symbols intact (never applies NFKC)."""
    if not text:
        return ""
    masked, mapping = mask_formulas(text)
    return restore_formulas(unicodedata.normalize("NFC", masked), mapping)


def _strip_latex_delimiters(raw: str) -> str:
    s = unicodedata.normalize("NFC", (raw or "").strip())
    for left, right in (("$$", "$$"), (r"\[", r"\]"), (r"\(", r"\)"), ("$", "$")):
        if s.startswith(left) and s.endswith(right) and len(s) >= len(left) + len(right):
            return s[len(left) : -len(right)].strip()
    return s


def _invoke_optional_runner(runner: Callable[..., Any], image_path: Path, **kwargs: Any) -> Any:
    try:
        return runner(image_path, **kwargs)
    except TypeError:
        return runner(image_path)


def _blocks_from_structured_text(text: str) -> List[Dict[str, Any]]:
    blocks: List[Dict[str, Any]] = []
    for part in (c.strip() for c in re.split(r"\n{2,}", text.strip()) if c.strip()):
        if (part.startswith("$$") and part.endswith("$$")) or (part.startswith(r"\[") and part.endswith(r"\]")):
            btype = "formula"
        elif "|" in part and len(part.splitlines()) >= 2:
            btype = "table"
        elif part.startswith("#"):
            btype = "heading"
        else:
            btype = "paragraph"
        blocks.append({"type": btype, "text": part})
    return blocks


def _run_granite_docling_runtime(src: Path, model_id: str) -> Dict[str, Any]:
    if _spec_installed("docling"):
        from docling.document_converter import DocumentConverter  # type: ignore[import-not-found]

        doc = getattr(DocumentConverter().convert(str(src)), "document", None)
        md = str(doc.export_to_markdown() or "").strip() if (doc is not None and hasattr(doc, "export_to_markdown")) else ""
        return {"text": md, "blocks": _blocks_from_structured_text(md)}
    if _spec_installed("transformers") and _spec_installed("torch") and _spec_installed("PIL"):
        from PIL import Image  # type: ignore[import-not-found]
        from transformers import AutoModelForVision2Seq, AutoProcessor  # type: ignore[import-not-found]

        processor = AutoProcessor.from_pretrained(model_id)
        model = AutoModelForVision2Seq.from_pretrained(model_id)
        with Image.open(src) as img:
            inputs = processor(images=img.convert("RGB"), return_tensors="pt")
        decoded = str(processor.batch_decode(model.generate(**inputs, max_new_tokens=1024), skip_special_tokens=True)[0] or "").strip()
        return {"text": decoded, "blocks": _blocks_from_structured_text(decoded)}
    raise RuntimeError("optional_runtime_not_installed")


def run_granite_docling_ocr(
    image_path: Union[Path, str],
    *,
    model_id: str = _GRANITE_DEFAULT_MODEL,
    lang: str = "auto",
    extract_formulas: bool = True,
    runner: Optional[Callable[..., Any]] = None,
) -> Dict[str, Any]:
    """Run lazy optional Apache-2.0 Granite-Docling-258M layout/table/formula OCR with graceful fallback."""
    src = Path(image_path)
    base: Dict[str, Any] = {
        "ok": False, "engine": "granite_docling", "model_id": model_id, "license": "Apache-2.0",
        "text": "", "blocks": [], "latex_formulas": [], "fallback_reason": None, "install_hint": "", "nfc_normalized": True,
    }
    if runner is None and not src.is_file():
        return {**base, "fallback_reason": "missing_input_file"}
    if runner is None and not is_granite_docling_available():
        return {**base, "fallback_reason": "optional_runtime_not_installed", "install_hint": _GRANITE_INSTALL_HINT}
    try:
        raw_out = _invoke_optional_runner(runner, src, model_id=model_id, lang=lang) if runner is not None else _run_granite_docling_runtime(src, model_id)
    except RuntimeError as exc:
        if str(exc) == "optional_runtime_not_installed":
            return {**base, "fallback_reason": "optional_runtime_not_installed", "install_hint": _GRANITE_INSTALL_HINT}
        return {**base, "fallback_reason": f"runtime_error: {exc}"}
    except Exception as exc:
        return {**base, "fallback_reason": f"runtime_error: {exc}"}

    payload: Dict[str, Any] = raw_out if isinstance(raw_out, dict) else {"text": str(raw_out or "")}
    text = _nfc_safe_text(str(payload.get("text") or payload.get("markdown") or "").strip())
    raw_blocks = payload.get("blocks")
    blocks: List[Dict[str, Any]] = (
        [{**b, "text": _nfc_safe_text(str(b.get("text") or ""))} if isinstance(b, dict) else {"type": "paragraph", "text": _nfc_safe_text(str(b))} for b in raw_blocks]
        if isinstance(raw_blocks, list)
        else _blocks_from_structured_text(text)
    )
    formulas: List[str] = [_strip_latex_delimiters(str(f)) for f in (payload.get("latex_formulas") or []) if str(f).strip()]
    if extract_formulas and text:
        formulas.extend(fd.latex for fd in extract_formulas_from_text(text) if fd.latex and fd.latex not in formulas)
    return {**base, "ok": True, "text": text, "blocks": blocks, "latex_formulas": formulas}


def _run_unimernet_runtime(src: Path, model_id: str) -> Tuple[str, float]:
    import unimernet  # type: ignore[import-not-found]
    from PIL import Image  # type: ignore[import-not-found]

    predictor_cls = getattr(unimernet, "UniMERNet", None) or getattr(unimernet, "FormulaOCR", None)
    if predictor_cls is None:
        raise RuntimeError("unimernet predictor API unavailable")
    with Image.open(src) as img:
        return _parse_unimernet_output(predictor_cls(model_id)(img.convert("RGB")))


def _parse_unimernet_output(raw_out: Any) -> Tuple[str, float]:
    if isinstance(raw_out, dict):
        return str(raw_out.get("latex") or raw_out.get("text") or ""), float(raw_out.get("confidence", 0.95))
    if isinstance(raw_out, tuple):
        return (str(raw_out[0] or "") if len(raw_out) > 0 else ""), (float(raw_out[1]) if len(raw_out) > 1 else 0.95)
    return str(raw_out or ""), 0.95


def run_unimernet_formula_ocr(
    image_path: Union[Path, str],
    *,
    model_id: str = _UNIMERNET_DEFAULT_MODEL,
    display_mode: bool = True,
    runner: Optional[Callable[..., Any]] = None,
) -> Dict[str, Any]:
    """Run lazy optional Apache-2.0 UniMERNet formula OCR returning NFC-safe LaTeX and confidence."""
    src = Path(image_path)
    math_kind = "display_math" if display_mode else "inline_math"
    meta_base: Dict[str, Any] = {
        "nfc_normalized": True, "normalization_form": "NFC", "display_mode": bool(display_mode),
        "math_kind": math_kind, "source_path": str(src),
    }
    base: Dict[str, Any] = {
        "ok": False, "engine": "unimernet", "model_id": model_id, "license": "Apache-2.0",
        "latex": "", "raw_latex": "", "confidence": 0.0, "math_kind": math_kind, "qa_status": "",
        "domain": "math", "si_units": [], "nfc_safe": True, "metadata": meta_base, "fallback_reason": None, "install_hint": "",
    }
    if runner is None and not src.is_file():
        return {**base, "fallback_reason": "missing_input_file"}
    if runner is None and not is_unimernet_available():
        return {**base, "fallback_reason": "optional_runtime_not_installed", "install_hint": _UNIMERNET_INSTALL_HINT}
    try:
        raw_out = _invoke_optional_runner(runner, src, model_id=model_id, display_mode=display_mode) if runner is not None else _run_unimernet_runtime(src, model_id)
        raw_latex, conf = _parse_unimernet_output(raw_out)
    except Exception as exc:
        return {**base, "fallback_reason": f"runtime_error: {exc}"}

    norm_latex = _strip_latex_delimiters(raw_latex)
    clamped_conf = round(max(0.0, min(1.0, float(conf))), 4)
    if not norm_latex:
        return {**base, "raw_latex": unicodedata.normalize("NFC", raw_latex), "confidence": clamped_conf, "fallback_reason": "empty_formula"}
    qa = validate_formula(norm_latex)
    return {
        **base, "ok": True, "latex": norm_latex, "raw_latex": unicodedata.normalize("NFC", raw_latex),
        "confidence": clamped_conf, "qa_status": qa.status, "domain": detect_formula_domain(norm_latex),
        "si_units": extract_si_units(norm_latex), "metadata": {**meta_base, "qa_valid": qa.valid, "qa_issues": list(qa.issues)},
    }

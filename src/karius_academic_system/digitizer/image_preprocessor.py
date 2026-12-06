"""Lớp tương thích ngược tiền xử lý ảnh quét (`digitizer/image_preprocessor.py`) ủy quyền cho `studio/vision/preprocess.py`."""

from __future__ import annotations

import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional, Tuple

import numpy as np
from PIL import Image  # type: ignore

from karius_academic_system.studio.vision.preprocess import (
    clean_scan_borders_array as clean_scan_borders,
)
from karius_academic_system.studio.vision.preprocess import (
    detect_footnote_separator_y,
    resize_and_smooth_gray,
)
from karius_academic_system.studio.vision.preprocess import (
    estimate_and_deskew_array as estimate_and_deskew,
)

__all__ = [
    "PreprocessedPage",
    "clean_scan_borders",
    "detect_footnote_separator_y",
    "estimate_and_deskew",
    "extract_pdf_page_arrays",
    "preprocess_scan_page",
    "resize_and_smooth_gray",
]


@dataclass
class PreprocessedPage:
    """Kết quả tiền xử lý một trang ảnh quét."""

    page_number: int
    raw_gray: np.ndarray
    cleaned_gray: np.ndarray
    enhanced_gray: np.ndarray
    scale_factor: float
    skew_angle_deg: float
    footnote_rule_y_scaled: Optional[int]
    color_rgb: Optional[np.ndarray] = None
    is_color_cover: bool = False


def extract_pdf_page_arrays(
    pdf_path: Path,
    page_idx: int,
    pymupdf_doc: Any = None,
) -> Tuple[np.ndarray, Optional[np.ndarray], bool]:
    """Trích xuất mảng ảnh gốc của trang PDF (ưu tiên `PyMuPDF` xref 300 DPI, dự phòng `pdftoppm`)."""
    if pymupdf_doc is not None:
        import pymupdf  # type: ignore

        page = pymupdf_doc[page_idx]
        imgs = page.get_images(full=True)
        if imgs:
            xref = imgs[0][0]
            pix = pymupdf.Pixmap(pymupdf_doc, xref)
            if pix.n - pix.alpha > 3:
                pix = pymupdf.Pixmap(pymupdf.csRGB, pix)
            if pix.alpha:
                pix = pymupdf.Pixmap(pix, 0)
            arr = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)
            if pix.n >= 3:
                rgb = arr[:, :, :3].copy()
                gray = np.dot(rgb[..., :3], [0.299, 0.587, 0.114]).astype(np.uint8)
                return gray, rgb, True
            return arr[:, :, 0].copy(), None, False

        pix = page.get_pixmap(dpi=250, alpha=False)
        arr = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)
        if pix.n >= 3:
            gray = np.dot(arr[..., :3], [0.299, 0.587, 0.114]).astype(np.uint8)
            return gray, None, False
        return arr[:, :, 0].copy(), None, False

    if shutil.which("pdftoppm"):
        tmp_dir = Path(tempfile.mkdtemp(prefix="kas_ppm_"))
        try:
            prefix = tmp_dir / "p"
            pno = page_idx + 1
            subprocess.run(
                ["pdftoppm", "-png", "-r", "250", "-f", str(pno), "-l", str(pno), str(pdf_path), str(prefix)],
                capture_output=True,
                timeout=45,
                check=False,
            )
            pngs = sorted(tmp_dir.glob("p*.png"))
            if pngs:
                with Image.open(pngs[0]) as im:
                    rgb_im = im.convert("RGB")
                    rgb_arr = np.array(rgb_im, dtype=np.uint8)
                    gray_arr = np.array(im.convert("L"), dtype=np.uint8)
                    diff_rg = int(np.mean(np.abs(rgb_arr[:, :, 0].astype(int) - rgb_arr[:, :, 1].astype(int))))
                    is_col = page_idx == 0 and diff_rg > 8
                    return gray_arr, (rgb_arr if is_col else None), is_col
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)

    return np.full((1200, 800), 255, dtype=np.uint8), None, False


def preprocess_scan_page(
    pdf_path: Path,
    page_idx: int,
    *,
    scale: float = 1.25,
    pymupdf_doc: Any = None,
) -> PreprocessedPage:
    """Thực thi trọn bộ tiền xử lý cho một trang PDF quét qua lõi `studio.vision.preprocess`."""
    raw_gray, color_rgb, is_color = extract_pdf_page_arrays(pdf_path, page_idx, pymupdf_doc=pymupdf_doc)
    cleaned = clean_scan_borders(raw_gray)
    deskewed, angle = estimate_and_deskew(cleaned)
    fn_y = detect_footnote_separator_y(deskewed)
    enhanced = resize_and_smooth_gray(deskewed, scale=scale)
    fn_y_scaled = int(fn_y * scale) if fn_y is not None else None

    return PreprocessedPage(
        page_number=page_idx + 1,
        raw_gray=raw_gray,
        cleaned_gray=deskewed,
        enhanced_gray=enhanced,
        scale_factor=scale,
        skew_angle_deg=angle,
        footnote_rule_y_scaled=fn_y_scaled,
        color_rgb=color_rgb,
        is_color_cover=is_color,
    )

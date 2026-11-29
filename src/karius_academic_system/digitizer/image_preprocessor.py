"""Tiền xử lý ảnh quét & nhận diện vùng bố cục trang (`image_preprocessor.py`).

Tự động sử dụng `OpenCV` + `PyMuPDF` khi có sẵn để đạt tốc độ cao nhất, đồng thời hỗ trợ
nhánh dự phòng `Pillow` + `numpy` + `pdftoppm` tương thích Windows 11 Smart App Control & Android.
"""

from __future__ import annotations

import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional, Tuple

import numpy as np
from PIL import Image, ImageFilter  # type: ignore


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
                    # Kiểm tra xem trang 1 có phải ảnh màu thực sự không
                    diff_rg = int(np.mean(np.abs(rgb_arr[:, :, 0].astype(int) - rgb_arr[:, :, 1].astype(int))))
                    is_col = page_idx == 0 and diff_rg > 8
                    return gray_arr, (rgb_arr if is_col else None), is_col
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)

    return np.full((1200, 800), 255, dtype=np.uint8), None, False


def clean_scan_borders(gray: np.ndarray, margin_px: int = 50) -> np.ndarray:
    """Xoá các dải đen dọc/ngang do bóng gáy sách hoặc mép máy quét chạm rìa ảnh (kể cả khung chữ L nối góc)."""
    out = gray.copy()
    h, w = out.shape

    # Bước 1: Quét mật độ đen ở dải rìa ngoài để cắt đứt khung viền đen nối liền ở góc (0, 0)
    pad_x = min(margin_px, max(4, w // 10))
    pad_y = min(max(4, margin_px // 2), max(4, h // 16))
    for x in range(pad_x):
        if np.mean(out[:, x] < 150) > 0.45:
            out[:, x] = 255
        if np.mean(out[:, w - 1 - x] < 150) > 0.45:
            out[:, w - 1 - x] = 255
    for y in range(pad_y):
        if np.mean(out[y, :] < 150) > 0.45:
            out[y, :] = 255
        if np.mean(out[h - 1 - y, :] < 150) > 0.45:
            out[h - 1 - y, :] = 255

    # Bước 2: Dùng liên thông thành phần (nếu có OpenCV) để xoá bóng gáy sách cong còn sót
    try:
        import cv2  # type: ignore

        inv = (out < 160).astype(np.uint8) * 255
        num_labels, labels, stats, _ = cv2.connectedComponentsWithStats(inv, connectivity=8)
        for lbl in range(1, num_labels):
            x, y, cw, ch, area = stats[lbl]
            touches_edge = (x <= 8) or (y <= 8) or (x + cw >= w - 8) or (y + ch >= h - 8)
            if not touches_edge:
                if area <= 2:
                    out[labels == lbl] = 255
                continue
            in_outer_band = (
                (x + cw <= margin_px)
                or (x >= w - margin_px)
                or (y + ch <= margin_px // 2)
                or (y >= h - margin_px // 2)
            )
            is_tall_gutter = ch > h * 0.25 and (x <= 25 or x + cw >= w - 25) and cw < w * 0.22
            is_wide_bar = cw > w * 0.35 and (y <= 20 or y + ch >= h - 20) and ch < h * 0.08
            if in_outer_band or is_tall_gutter or is_wide_bar:
                out[labels == lbl] = 255
    except ImportError:
        pass
    return out


def estimate_and_deskew(gray: np.ndarray, max_angle: float = 3.5) -> Tuple[np.ndarray, float]:
    """Ước lượng góc nghiêng dòng chữ trên bản thu nhỏ `0.4x` và xoay cân chỉnh ảnh gốc khi cần."""
    try:
        import cv2  # type: ignore

        h, w = gray.shape
        crop = gray[int(h * 0.12) : int(h * 0.88), int(w * 0.10) : int(w * 0.90)]
        small = cv2.resize(crop, None, fx=0.4, fy=0.4, interpolation=cv2.INTER_AREA)
        _, sw = small.shape
        inv = (small < 165).astype(np.uint8) * 255
        kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (15, 2))
        connected = cv2.morphologyEx(inv, cv2.MORPH_CLOSE, kernel)
        edges = cv2.Canny(connected, 50, 150)
        lines = cv2.HoughLinesP(edges, 1, np.pi / 1800, threshold=55, minLineLength=int(sw * 0.28), maxLineGap=12)
        if lines is None or len(lines) < 3:
            return gray, 0.0

        angles = []
        for x1, y1, x2, y2 in lines.reshape(-1, 4):
            if x2 == x1:
                continue
            ang = float(np.degrees(np.arctan2(y2 - y1, x2 - x1)))
            if -max_angle <= ang <= max_angle:
                angles.append(ang)
        if not angles:
            return gray, 0.0

        median_angle = float(np.median(angles))
        if abs(median_angle) < 0.12:
            return gray, 0.0

        center = (w / 2.0, h / 2.0)
        mat = cv2.getRotationMatrix2D(center, median_angle, 1.0)
        rotated = cv2.warpAffine(gray, mat, (w, h), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_CONSTANT, borderValue=255)
        return rotated, median_angle
    except ImportError:
        return gray, 0.0


def detect_footnote_separator_y(gray: np.ndarray) -> Optional[int]:
    """Phát hiện đường kẻ ngang phân cách chú thích cuối trang (`_______`)."""
    h, w = gray.shape
    y_min, y_max = int(h * 0.50), int(h * 0.93)
    try:
        import cv2  # type: ignore

        band = (gray[y_min:y_max, :] < 165).astype(np.uint8) * 255
        horiz_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (max(20, int(w * 0.15)), 1))
        detected = cv2.morphologyEx(band, cv2.MORPH_OPEN, horiz_kernel)
        num_labels, _, stats, _ = cv2.connectedComponentsWithStats(detected, connectivity=8)
        candidates: list[int] = []
        for lbl in range(1, num_labels):
            x, y, cw, ch, _ = stats[lbl]
            abs_y = int(y_min + y + ch // 2)
            right_density = float(np.mean(gray[max(0, abs_y - 2) : min(h, abs_y + 3), int(w * 0.62) : int(w * 0.90)] < 165))
            if int(w * 0.18) <= cw <= int(w * 0.62) and ch <= 16 and x < int(w * 0.35) and right_density < 0.15:
                candidates.append(abs_y)
        return int(max(candidates)) if candidates else None
    except ImportError:
        # Dự phòng thuần numpy: tìm dải ngang liên tục ở nửa trái trang kèm nửa phải trống
        band_left = gray[y_min:y_max, int(w * 0.08) : int(w * 0.45)] < 165
        band_right = gray[y_min:y_max, int(w * 0.62) : int(w * 0.90)] < 165
        left_density = np.mean(band_left, axis=1)
        right_density_arr = np.mean(band_right, axis=1)
        candidates_np: list[int] = []
        run_start = -1
        for idx, val in enumerate(left_density):
            if val >= 0.65 and right_density_arr[idx] < 0.15:
                if run_start < 0:
                    run_start = idx
            elif run_start >= 0:
                run_len = idx - run_start
                if 1 <= run_len <= 10:
                    candidates_np.append(int(y_min + run_start + run_len // 2))
                run_start = -1
        if run_start >= 0 and (len(left_density) - run_start) <= 10:
            candidates_np.append(int(y_min + run_start + (len(left_density) - run_start) // 2))
        return int(max(candidates_np)) if candidates_np else None


def resize_and_smooth_gray(gray: np.ndarray, scale: float = 1.25) -> np.ndarray:
    """Phóng đại chống răng cưa và làm mượt nhẹ để tăng độ chính xác dấu tiếng Việt cho LSTM OCR."""
    try:
        import cv2  # type: ignore

        if scale != 1.0:
            up = cv2.resize(gray, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
        else:
            up = gray.copy()
        return cv2.GaussianBlur(up, (3, 3), 0.55)
    except ImportError:
        im = Image.fromarray(gray, mode="L")
        if scale != 1.0:
            nw = max(16, int(im.width * scale))
            nh = max(16, int(im.height * scale))
            resample = getattr(getattr(Image, "Resampling", Image), "BICUBIC", 3)
            im = im.resize((nw, nh), resample)
        im = im.filter(ImageFilter.GaussianBlur(radius=0.55))
        return np.array(im, dtype=np.uint8)


def preprocess_scan_page(
    pdf_path: Path,
    page_idx: int,
    *,
    scale: float = 1.25,
    pymupdf_doc: Any = None,
) -> PreprocessedPage:
    """Thực thi trọn bộ tiền xử lý cho một trang PDF quét."""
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

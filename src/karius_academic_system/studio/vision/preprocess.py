"""Tiền xử lý ảnh đa chế độ cho OCR tài liệu in, ảnh chụp điện thoại & HTR chữ viết tay (`preprocess.py`).

Hoạt động hoàn chỉnh chỉ với `Pillow` (tương thích Windows SAC / Android) và tự động tăng tốc
khi có `numpy` / `opencv-python-headless`:
- Chế độ `scan`: khử bóng viền gáy sách, cân chỉnh tương phản, phóng đại chống răng cưa dấu tiếng Việt.
- Chế độ `photo`: khử bóng đèn/ánh sáng không đều (illumination flattening) cho ảnh chụp sách/tài liệu bằng điện thoại.
- Chế độ `handwriting` (HTR): **tẩy dòng kẻ ngang/ô ly vở viết tay** (`remove_ruled_lines`), tăng nổi nét bút bi/bút mực,
  và **tách từng dòng chữ viết tay** (`segment_handwriting_lines`) bằng chiếu ngang (horizontal projection profile).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


@dataclass
class PreprocessResult:
    """Kết quả tiền xử lý một trang ảnh tài liệu / vở viết tay."""

    source_path: str
    mode: str
    width: int
    height: int
    enhanced_image: Any = None  # PIL.Image.Image
    output_path: str = ""
    ruled_lines_removed: int = 0
    skew_angle_deg: float = 0.0
    brightness_mean: float = 0.0
    contrast_std: float = 0.0
    line_boxes: List[Tuple[int, int, int, int]] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)

    def summary(self) -> Dict[str, Any]:
        return {
            "source_path": self.source_path,
            "mode": self.mode,
            "width": self.width,
            "height": self.height,
            "output_path": self.output_path,
            "ruled_lines_removed": self.ruled_lines_removed,
            "skew_angle_deg": self.skew_angle_deg,
            "brightness_mean": self.brightness_mean,
            "contrast_std": self.contrast_std,
            "line_count": len(self.line_boxes),
            "notes": list(self.notes),
        }


def _require_pil() -> Any:
    try:
        from PIL import Image, ImageChops, ImageFilter, ImageOps, ImageStat  # type: ignore

        return Image, ImageChops, ImageFilter, ImageOps, ImageStat
    except ImportError as exc:
        raise RuntimeError("Cần cài `Pillow` (`pip install Pillow`) để tiền xử lý ảnh.") from exc


def _flatten_illumination(gray_img: Any, radius: int = 21) -> Any:
    """Khử bóng đổ / ánh sáng chụp điện thoại không đều bằng phép chia nền mờ (background normalization)."""
    Image, _, ImageFilter, ImageOps, _ = _require_pil()
    bg = gray_img.filter(ImageFilter.GaussianBlur(radius=radius))
    w, h = gray_img.size
    px_src = gray_img.load()
    px_bg = bg.load()
    out = Image.new("L", (w, h), 255)
    px_out = out.load()
    for y in range(h):
        for x in range(w):
            b = px_bg[x, y]
            val = px_src[x, y]
            if b <= 5:
                px_out[x, y] = val
            else:
                norm = int(min(255, (val * 245) // b))
                px_out[x, y] = norm
    return ImageOps.autocontrast(out, cutoff=1)


def _clean_scan_edges_pil(gray_img: Any, border_frac: float = 0.04) -> Any:
    """Xoá viền đen mép máy quét / bóng gáy sách ở 4 rìa ảnh (thuần Pillow)."""
    w, h = gray_img.size
    out = gray_img.copy()
    px = out.load()
    pad_x = max(2, int(w * border_frac))
    pad_y = max(2, int(h * (border_frac * 0.6)))

    for x in range(pad_x):
        dark_l = sum(1 for y in range(h) if px[x, y] < 130)
        if dark_l > h * 0.55:
            for y in range(h):
                px[x, y] = 255
        rx = w - 1 - x
        dark_r = sum(1 for y in range(h) if px[rx, y] < 130)
        if dark_r > h * 0.55:
            for y in range(h):
                px[rx, y] = 255

    for y in range(pad_y):
        dark_t = sum(1 for x in range(w) if px[x, y] < 130)
        if dark_t > w * 0.55:
            for x in range(w):
                px[x, y] = 255
        by = h - 1 - y
        dark_b = sum(1 for x in range(w) if px[x, by] < 130)
        if dark_b > w * 0.55:
            for x in range(w):
                px[x, by] = 255

    return out


def remove_ruled_lines(gray_img: Any, *, line_coverage_ratio: float = 0.58) -> Tuple[Any, int]:
    """Tẩy dòng kẻ ngang của giấy vở viết tay mà vẫn bảo toàn nét chữ viết cắt qua dòng kẻ.

    Thuật toán (thuần Pillow, chạy nhanh O(W*H)):
    1. Tìm các hàng điểm ảnh có tỷ lệ điểm tối (< 210) trải dài liên tục >= `line_coverage_ratio` chiều rộng.
    2. Chỉ xóa tại các cột mà điểm ảnh phía trên (y-2) và phía dưới (y+2) đều sáng (tức là nền giấy kẻ),
       còn tại vị trí có nét chữ đi qua (trên hoặc dưới tối) thì GIỮ NGUYÊN nét mực!
    """
    w, h = gray_img.size
    if w < 30 or h < 20:
        return gray_img.copy(), 0

    out = gray_img.copy()
    px = out.load()

    # Tìm các hàng ứng viên là đường kẻ ngang
    candidate_rows: List[int] = []
    for y in range(2, h - 2):
        dark_cnt = 0
        for x in range(w):
            if px[x, y] < 215:
                dark_cnt += 1
        if dark_cnt / float(w) >= line_coverage_ratio:
            candidate_rows.append(y)

    if not candidate_rows:
        return out, 0

    # Gom các hàng kề nhau thành từng dải dòng kẻ (thường dày 1-4 px)
    bands: List[Tuple[int, int]] = []
    b_start = candidate_rows[0]
    b_prev = candidate_rows[0]
    for r in candidate_rows[1:]:
        if r <= b_prev + 1:
            b_prev = r
        else:
            bands.append((b_start, b_prev))
            b_start = r
            b_prev = r
    bands.append((b_start, b_prev))

    removed_bands = 0
    for y0, y1 in bands:
        thickness = y1 - y0 + 1
        if thickness > max(6, int(h * 0.025)):
            # Quá dày: có thể là dải ảnh hoặc banner, không phải dòng kẻ vở
            continue
        above_y = max(0, y0 - 2)
        below_y = min(h - 1, y1 + 2)
        for x in range(w):
            # Nếu cả trên và dưới đường kẻ đều là nền giấy sáng → xoá đường kẻ tại cột x
            if px[x, above_y] > 205 and px[x, below_y] > 205:
                bg_est = (px[x, above_y] + px[x, below_y]) // 2
                for yy in range(y0, y1 + 1):
                    px[x, yy] = max(px[x, yy], bg_est)
        removed_bands += 1

    return out, removed_bands


def segment_handwriting_lines(
    gray_img: Any,
    *,
    ink_threshold: int = 185,
    min_line_height: int = 10,
    min_ink_fraction: float = 0.008,
    pad_y: int = 6,
    pad_x: int = 12,
) -> List[Tuple[int, int, int, int]]:
    """Tách các dòng chữ viết tay / dòng văn bản bằng biểu đồ chiếu ngang (horizontal projection profile)."""
    w, h = gray_img.size
    if w < 10 or h < 10:
        return []

    px = gray_img.load()
    min_ink_px = max(2, int(w * min_ink_fraction))

    row_ink: List[int] = []
    for y in range(h):
        cnt = 0
        for x in range(w):
            if px[x, y] < ink_threshold:
                cnt += 1
        row_ink.append(cnt)

    # Tìm các khoảng y có mật độ mực vượt ngưỡng
    raw_spans: List[Tuple[int, int]] = []
    in_line = False
    start_y = 0
    gap = 0
    max_internal_gap = max(2, min_line_height // 3)

    for y, cnt in enumerate(row_ink):
        if cnt >= min_ink_px:
            if not in_line:
                start_y = y
                in_line = True
            gap = 0
        elif in_line:
            gap += 1
            if gap > max_internal_gap:
                end_y = y - gap
                if end_y - start_y + 1 >= min_line_height:
                    raw_spans.append((start_y, end_y))
                in_line = False
                gap = 0
    if in_line:
        end_y = h - 1 - gap
        if end_y - start_y + 1 >= min_line_height:
            raw_spans.append((start_y, end_y))

    # Xác định biên trái/phải thực tế cho từng dòng
    boxes: List[Tuple[int, int, int, int]] = []
    for sy, ey in raw_spans:
        x_min, x_max = w, 0
        for y in range(sy, ey + 1):
            for x in range(w):
                if px[x, y] < ink_threshold:
                    if x < x_min:
                        x_min = x
                    if x > x_max:
                        x_max = x
        if x_max > x_min:
            boxes.append(
                (
                    max(0, x_min - pad_x),
                    max(0, sy - pad_y),
                    min(w, x_max + pad_x),
                    min(h, ey + pad_y),
                )
            )
    return boxes


def _estimate_deskew_optional_cv2(gray_img: Any) -> Tuple[Any, float]:
    """Tự động cân thẳng góc nghiêng bằng OpenCV nếu đã cài đặt."""
    try:
        import cv2  # type: ignore
        import numpy as np  # type: ignore
        from PIL import Image  # type: ignore

        arr = np.asarray(gray_img, dtype=np.uint8)
        h, w = arr.shape
        inv = (arr < 165).astype(np.uint8) * 255
        kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (15, 2))
        closed = cv2.morphologyEx(inv, cv2.MORPH_CLOSE, kernel)
        edges = cv2.Canny(closed, 50, 150)
        lines = cv2.HoughLinesP(edges, 1, np.pi / 1800, threshold=50, minLineLength=max(40, int(w * 0.25)), maxLineGap=12)
        if lines is None or len(lines) < 3:
            return gray_img, 0.0
        angles = []
        for x1, y1, x2, y2 in lines.reshape(-1, 4):
            if x2 != x1:
                ang = float(np.degrees(np.arctan2(y2 - y1, x2 - x1)))
                if -5.0 <= ang <= 5.0:
                    angles.append(ang)
        if not angles:
            return gray_img, 0.0
        med = float(np.median(angles))
        if abs(med) < 0.15:
            return gray_img, 0.0
        mat = cv2.getRotationMatrix2D((w / 2.0, h / 2.0), med, 1.0)
        rot = cv2.warpAffine(arr, mat, (w, h), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_CONSTANT, borderValue=255)
        return Image.fromarray(rot, mode="L"), round(med, 2)
    except Exception:
        return gray_img, 0.0


def preprocess_document_image(
    image_path: Path,
    *,
    mode: str = "auto",  # auto | scan | photo | handwriting
    output_path: Optional[Path] = None,
    upscale_min_width: int = 1200,
    segment_lines: bool = False,
) -> PreprocessResult:
    """Thực thi trọn bộ tiền xử lý ảnh thích ứng cho OCR / HTR."""
    Image, _, ImageFilter, ImageOps, ImageStat = _require_pil()
    src = Path(image_path)
    notes: List[str] = []

    with Image.open(src) as raw:
        im_rgb = ImageOps.exif_transpose(raw).convert("RGB")

    # Nếu ảnh quá nhỏ (ví dụ chụp/crop nhỏ), phóng đại nhẹ để bảo toàn dấu tiếng Việt
    if im_rgb.width < upscale_min_width and im_rgb.width > 0:
        scale = min(2.0, upscale_min_width / float(im_rgb.width))
        if scale > 1.1:
            resample = getattr(getattr(Image, "Resampling", Image), "BICUBIC", 3)
            im_rgb = im_rgb.resize((int(im_rgb.width * scale), int(im_rgb.height * scale)), resample)
            notes.append(f"upscaled_{scale:.2f}x")

    gray = im_rgb.convert("L")
    stat = ImageStat.Stat(gray)
    bright = round(float(stat.mean[0]), 2)
    contrast = round(float(stat.stddev[0]), 2)

    eff_mode = mode
    if eff_mode == "auto":
        # Nếu ảnh có màu xanh mực đậm hoặc nền tối không đều thì chọn photo/scan thích hợp
        eff_mode = "photo" if (bright < 185 and contrast < 55) else "scan"

    ruled_removed = 0
    if eff_mode == "handwriting":
        # Tách mực xanh/đen tốt hơn bằng cách lấy kênh nhỏ nhất giữa R và G (bút bi xanh tối ở kênh R!)
        r_ch, g_ch, _ = im_rgb.split()
        # Pha trộn nhẹ kênh R và L để làm nổi mực xanh trên giấy trắng/vàng
        w, h = gray.size
        pr, pg, pl = r_ch.load(), g_ch.load(), gray.load()
        ink_gray = Image.new("L", (w, h), 255)
        pi = ink_gray.load()
        for y in range(h):
            for x in range(w):
                pi[x, y] = min(pl[x, y], (pr[x, y] * 2 + pg[x, y]) // 3)
        gray = _flatten_illumination(ink_gray, radius=max(15, min(35, w // 35)))
        gray, ruled_removed = remove_ruled_lines(gray)
        if ruled_removed > 0:
            notes.append(f"removed_{ruled_removed}_ruled_lines")
        gray = ImageOps.autocontrast(gray, cutoff=2)
        gray = gray.filter(ImageFilter.UnsharpMask(radius=1.2, percent=135, threshold=4))
    elif eff_mode == "photo":
        gray = _flatten_illumination(gray, radius=max(15, min(35, gray.width // 35)))
        gray = gray.filter(ImageFilter.UnsharpMask(radius=1.0, percent=125, threshold=3))
        notes.append("illumination_flattened")
    else:
        gray = _clean_scan_edges_pil(gray)
        gray = ImageOps.autocontrast(gray, cutoff=1)
        gray = gray.filter(ImageFilter.SHARPEN)

    gray, skew_deg = _estimate_deskew_optional_cv2(gray)
    if abs(skew_deg) >= 0.15:
        notes.append(f"deskewed_{skew_deg}deg")

    line_boxes: List[Tuple[int, int, int, int]] = []
    if segment_lines or eff_mode == "handwriting":
        line_boxes = segment_handwriting_lines(gray)

    saved_str = ""
    if output_path is not None:
        out_p = Path(output_path)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        gray.save(out_p, format="PNG")
        saved_str = str(out_p)

    return PreprocessResult(
        source_path=str(src),
        mode=eff_mode,
        width=gray.width,
        height=gray.height,
        enhanced_image=gray,
        output_path=saved_str,
        ruled_lines_removed=ruled_removed,
        skew_angle_deg=skew_deg,
        brightness_mean=bright,
        contrast_std=contrast,
        line_boxes=line_boxes,
        notes=notes,
    )

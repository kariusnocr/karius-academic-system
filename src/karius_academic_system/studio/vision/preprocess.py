"""Tiền xử lý ảnh đa chế độ cho OCR tài liệu in, ảnh chụp điện thoại & HTR chữ viết tay (`preprocess.py`).

Hoạt động hoàn chỉnh chỉ với `Pillow` (tương thích Windows SAC / Android) và tự động tăng tốc
vector hóa bằng `numpy` / `opencv-python-headless` khi khả dụng:
- Chế độ `scan`: khử bóng viền gáy sách, cân chỉnh tương phản, phóng đại chống răng cưa dấu tiếng Việt.
- Chế độ `photo`: khử bóng đèn/ánh sáng không đều (illumination flattening) cho ảnh chụp sách/tài liệu bằng điện thoại.
- Chế độ `handwriting` (HTR): **tẩy dòng kẻ ngang/ô ly vở viết tay** (`remove_ruled_lines`), tăng nổi nét bút bi/bút mực,
  và **tách từng dòng chữ viết tay** (`segment_handwriting_lines`) bằng chiếu ngang (horizontal projection profile).
- Chỉnh nghiêng tự động (`estimate_skew_angle`, `deskew_image`) không phụ thuộc OpenCV (ưu tiên OpenCV nếu có,
  dự phòng bằng phương sai chiếu ngang trên Pillow/NumPy).
- Trích xuất vùng hình minh họa / biểu đồ (`extract_figure_regions`) trả về `MediaAsset` gắn trực tiếp vào tài liệu.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from karius_academic_system.studio.core.ir import MediaAsset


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
    figure_assets: List[MediaAsset] = field(default_factory=list)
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
            "figure_count": len(self.figure_assets),
            "notes": list(self.notes),
        }


def _require_pil() -> Any:
    try:
        from PIL import Image, ImageChops, ImageFilter, ImageOps, ImageStat  # type: ignore

        return Image, ImageChops, ImageFilter, ImageOps, ImageStat
    except ImportError as exc:
        raise RuntimeError("Cần cài `Pillow` (`pip install Pillow`) để tiền xử lý ảnh.") from exc


def _try_numpy() -> Any:
    try:
        import numpy as np  # type: ignore

        return np
    except ImportError:
        return None


def _flatten_illumination(gray_img: Any, radius: int = 21) -> Any:
    """Khử bóng đổ / ánh sáng chụp điện thoại không đều bằng phép chia nền mờ (tăng tốc NumPy khi có)."""
    Image, _, ImageFilter, ImageOps, _ = _require_pil()
    bg = gray_img.filter(ImageFilter.GaussianBlur(radius=radius))
    np = _try_numpy()
    if np is not None:
        src_arr = np.asarray(gray_img, dtype=np.float32)
        bg_arr = np.asarray(bg, dtype=np.float32)
        safe_bg = np.where(bg_arr <= 5.0, 245.0, bg_arr)
        norm = np.where(bg_arr <= 5.0, src_arr, np.clip((src_arr * 245.0) / safe_bg, 0.0, 255.0))
        out = Image.fromarray(norm.astype(np.uint8), mode="L")
        return ImageOps.autocontrast(out, cutoff=1)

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
                px_out[x, y] = int(min(255, (val * 245) // b))
    return ImageOps.autocontrast(out, cutoff=1)


def _clean_scan_edges_pil(gray_img: Any, border_frac: float = 0.04) -> Any:
    """Xoá viền đen mép máy quét / bóng gáy sách ở 4 rìa ảnh (tăng tốc NumPy khi có)."""
    Image, _, _, _, _ = _require_pil()
    w, h = gray_img.size
    pad_x = max(2, int(w * border_frac))
    pad_y = max(2, int(h * (border_frac * 0.6)))
    np = _try_numpy()
    if np is not None:
        arr = np.array(gray_img, dtype=np.uint8, copy=True)
        for x in range(pad_x):
            if int((arr[:, x] < 130).sum()) > h * 0.55:
                arr[:, x] = 255
            rx = w - 1 - x
            if int((arr[:, rx] < 130).sum()) > h * 0.55:
                arr[:, rx] = 255
        for y in range(pad_y):
            if int((arr[y, :] < 130).sum()) > w * 0.55:
                arr[y, :] = 255
            by = h - 1 - y
            if int((arr[by, :] < 130).sum()) > w * 0.55:
                arr[by, :] = 255
        return Image.fromarray(arr, mode="L")

    out = gray_img.copy()
    px = out.load()
    for x in range(pad_x):
        if sum(1 for y in range(h) if px[x, y] < 130) > h * 0.55:
            for y in range(h):
                px[x, y] = 255
        rx = w - 1 - x
        if sum(1 for y in range(h) if px[rx, y] < 130) > h * 0.55:
            for y in range(h):
                px[rx, y] = 255

    for y in range(pad_y):
        if sum(1 for x in range(w) if px[x, y] < 130) > w * 0.55:
            for x in range(w):
                px[x, y] = 255
        by = h - 1 - y
        if sum(1 for x in range(w) if px[x, by] < 130) > w * 0.55:
            for x in range(w):
                px[x, by] = 255
    return out


def remove_ruled_lines(gray_img: Any, *, line_coverage_ratio: float = 0.58) -> Tuple[Any, int]:
    """Tẩy dòng kẻ ngang của giấy vở viết tay mà vẫn bảo toàn nét chữ viết cắt qua dòng kẻ.

    Thuật toán (vector hóa NumPy, dự phòng thuần Pillow):
    1. Tìm các hàng điểm ảnh có tỷ lệ điểm tối (< 215) trải dài liên tục >= `line_coverage_ratio` chiều rộng.
    2. Chỉ xóa tại các cột mà điểm ảnh phía trên (y-2) và phía dưới (y+2) đều sáng (nền giấy kẻ),
       còn tại vị trí có nét chữ đi qua (trên hoặc dưới tối) thì GIỮ NGUYÊN nét mực!
    """
    Image, _, _, _, _ = _require_pil()
    w, h = gray_img.size
    if w < 30 or h < 20:
        return gray_img.copy(), 0

    np = _try_numpy()
    if np is not None:
        arr = np.array(gray_img, dtype=np.uint8, copy=True)
        row_ratios = (arr[2 : h - 2, :] < 215).mean(axis=1)
        candidate_rows = [int(i) + 2 for i in np.where(row_ratios >= line_coverage_ratio)[0]]
        if not candidate_rows:
            return Image.fromarray(arr, mode="L"), 0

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
                continue
            above_y = max(0, y0 - 2)
            below_y = min(h - 1, y1 + 2)
            above_row = arr[above_y, :]
            below_row = arr[below_y, :]
            mask = (above_row > 205) & (below_row > 205)
            bg_est = ((above_row.astype(np.uint16) + below_row.astype(np.uint16)) // 2).astype(np.uint8)
            for yy in range(y0, y1 + 1):
                arr[yy, mask] = np.maximum(arr[yy, mask], bg_est[mask])
            removed_bands += 1
        return Image.fromarray(arr, mode="L"), removed_bands

    out = gray_img.copy()
    px = out.load()
    candidate_rows = []
    for y in range(2, h - 2):
        dark_cnt = sum(1 for x in range(w) if px[x, y] < 215)
        if dark_cnt / float(w) >= line_coverage_ratio:
            candidate_rows.append(y)

    if not candidate_rows:
        return out, 0

    bands = []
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
            continue
        above_y = max(0, y0 - 2)
        below_y = min(h - 1, y1 + 2)
        for x in range(w):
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
    """Tách các dòng chữ viết tay / dòng văn bản bằng biểu đồ chiếu ngang (tăng tốc NumPy khi có)."""
    w, h = gray_img.size
    if w < 10 or h < 10:
        return []

    min_ink_px = max(2, int(w * min_ink_fraction))
    np = _try_numpy()
    arr = np.asarray(gray_img, dtype=np.uint8) if np is not None else None
    if arr is not None:
        ink_mask = arr < ink_threshold
        row_ink = [int(v) for v in ink_mask.sum(axis=1)]
    else:
        px = gray_img.load()
        row_ink = [sum(1 for x in range(w) if px[x, y] < ink_threshold) for y in range(h)]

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

    boxes: List[Tuple[int, int, int, int]] = []
    if arr is not None:
        ink_mask = arr < ink_threshold
        for sy, ey in raw_spans:
            cols = np.where(ink_mask[sy : ey + 1, :].any(axis=0))[0]
            if len(cols) > 0:
                x_min, x_max = int(cols[0]), int(cols[-1])
                if x_max > x_min:
                    boxes.append((max(0, x_min - pad_x), max(0, sy - pad_y), min(w, x_max + pad_x), min(h, ey + pad_y)))
        return boxes

    px = gray_img.load()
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
            boxes.append((max(0, x_min - pad_x), max(0, sy - pad_y), min(w, x_max + pad_x), min(h, ey + pad_y)))
    return boxes


def estimate_skew_angle(
    gray_img: Any,
    *,
    max_angle: float = 7.0,
    step: float = 0.5,
) -> float:
    """Ước lượng góc nghiêng trang tài liệu (`-max_angle..+max_angle` độ) bằng phương sai chiếu ngang.

    Hoạt động thuần Pillow/NumPy (không bắt buộc OpenCV): khi văn bản nằm ngang chuẩn,
    tổng bình phương độ lệch hàng chiếu ngang đạt cực đại (các hàng chữ rất đậm xen kẽ khe trắng sạch).
    """
    Image, _, _, _, _ = _require_pil()
    w, h = gray_img.size
    if w < 60 or h < 60:
        return 0.0

    # Thu nhỏ ảnh để quét nhanh trong vài mili-giây
    thumb = gray_img.copy()
    thumb.thumbnail((360, 360))
    np = _try_numpy()

    def _projection_score(img_rot: Any) -> float:
        if np is not None:
            a = np.asarray(img_rot, dtype=np.uint8)
            proj = (a < 175).sum(axis=1).astype(np.float64)
            if proj.sum() < 20:
                return 0.0
            diff = np.diff(proj)
            return float(np.mean(diff * diff))
        tw, th = img_rot.size
        p = img_rot.load()
        proj_list = [sum(1 for x in range(tw) if p[x, y] < 175) for y in range(th)]
        if sum(proj_list) < 20:
            return 0.0
        diffs = [proj_list[i + 1] - proj_list[i] for i in range(len(proj_list) - 1)]
        return sum(d * d for d in diffs) / float(max(1, len(diffs)))

    base_score = _projection_score(thumb)
    if base_score <= 0.0:
        return 0.0

    best_angle = 0.0
    best_score = base_score
    steps_n = int(round(max_angle / max(0.1, step)))
    for k in range(-steps_n, steps_n + 1):
        if k == 0:
            continue
        ang = round(k * step, 2)
        rot = thumb.rotate(ang, expand=False, fillcolor=255)
        sc = _projection_score(rot)
        if sc > best_score * 1.03:
            best_score = sc
            best_angle = ang

    return round(best_angle, 2)


def deskew_image(gray_img: Any, angle_deg: float) -> Any:
    """Xoay ảnh để khử độ nghiêng `angle_deg` (độ) với nền trắng sạch."""
    Image, _, _, _, _ = _require_pil()
    if abs(angle_deg) < 0.2:
        return gray_img
    resample = getattr(getattr(Image, "Resampling", Image), "BICUBIC", 3)
    return gray_img.rotate(angle_deg, resample=resample, expand=False, fillcolor=255)


def _estimate_deskew_optional_cv2(gray_img: Any) -> Tuple[Any, float]:
    """Tự động cân thẳng góc nghiêng bằng OpenCV (nếu có) hoặc dự phòng Projection Profile thuần Pillow/NumPy."""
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
        if lines is not None and len(lines) >= 3:
            angles = []
            for x1, y1, x2, y2 in lines.reshape(-1, 4):
                if x2 != x1:
                    ang = float(np.degrees(np.arctan2(y2 - y1, x2 - x1)))
                    if -6.0 <= ang <= 6.0:
                        angles.append(ang)
            if angles:
                med = float(np.median(angles))
                if abs(med) >= 0.2:
                    mat = cv2.getRotationMatrix2D((w / 2.0, h / 2.0), med, 1.0)
                    rot = cv2.warpAffine(arr, mat, (w, h), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_CONSTANT, borderValue=255)
                    return Image.fromarray(rot, mode="L"), round(med, 2)
    except Exception:
        pass

    ang = estimate_skew_angle(gray_img, max_angle=6.0, step=0.5)
    if abs(ang) >= 0.4:
        return deskew_image(gray_img, ang), ang
    return gray_img, 0.0


def extract_figure_regions(
    image_source: Any,
    out_dir: Path,
    *,
    page_number: int = 1,
    min_height_ratio: float = 0.14,
    min_width_ratio: float = 0.25,
    min_density: float = 0.18,
) -> List[MediaAsset]:
    """Phát hiện và trích xuất các vùng hình minh họa / sơ đồ lớn từ trang ảnh tài liệu.

    Hoạt động thuần Pillow/NumPy: quét lưới ô (grid blocks) để tìm các khối đặc lớn có chiều cao
    vượt trội so với dòng văn bản thông thường, cắt thành tệp PNG riêng gắn `MediaAsset`.
    """
    Image, _, _, _, _ = _require_pil()
    if isinstance(image_source, (str, Path)):
        with Image.open(Path(image_source)) as raw:
            rgb = raw.convert("RGB")
    else:
        rgb = image_source.convert("RGB")

    w, h = rgb.size
    if w < 120 or h < 120:
        return []

    gray = rgb.convert("L")
    np = _try_numpy()
    grid_rows, grid_cols = 40, 24
    cell_h = max(1, h // grid_rows)
    cell_w = max(1, w // grid_cols)

    # Đánh dấu các ô có mật độ điểm khác nền giấy cao (tối hoặc giàu màu sắc)
    active = [[False] * grid_cols for _ in range(grid_rows)]
    if np is not None:
        g_arr = np.asarray(gray, dtype=np.uint8)
        rgb_arr = np.asarray(rgb, dtype=np.int16)
        chroma = np.max(np.abs(rgb_arr[:, :, 0] - rgb_arr[:, :, 1]), axis=None) if False else (
            np.maximum(
                np.abs(rgb_arr[:, :, 0] - rgb_arr[:, :, 1]),
                np.maximum(np.abs(rgb_arr[:, :, 1] - rgb_arr[:, :, 2]), np.abs(rgb_arr[:, :, 0] - rgb_arr[:, :, 2])),
            )
        )
        fg = (g_arr < 205) | (chroma > 28)
        for r in range(grid_rows):
            y0, y1 = r * cell_h, min(h, (r + 1) * cell_h)
            for c in range(grid_cols):
                x0, x1 = c * cell_w, min(w, (c + 1) * cell_w)
                if float(fg[y0:y1, x0:x1].mean()) >= min_density:
                    active[r][c] = True
    else:
        px_g = gray.load()
        px_rgb = rgb.load()
        for r in range(grid_rows):
            y0, y1 = r * cell_h, min(h, (r + 1) * cell_h)
            for c in range(grid_cols):
                x0, x1 = c * cell_w, min(w, (c + 1) * cell_w)
                total_c = max(1, (y1 - y0) * (x1 - x0))
                cnt = 0
                for yy in range(y0, y1, 2):
                    for xx in range(x0, x1, 2):
                        rv, gv, bv = px_rgb[xx, yy]
                        if px_g[xx, yy] < 205 or max(abs(rv - gv), abs(gv - bv), abs(rv - bv)) > 28:
                            cnt += 4
                if (cnt / float(total_c)) >= min_density:
                    active[r][c] = True

    # Connected components trên lưới 40x24
    visited = [[False] * grid_cols for _ in range(grid_rows)]
    out_p = Path(out_dir)
    assets: List[MediaAsset] = []
    fig_idx = 0

    for r in range(grid_rows):
        for c in range(grid_cols):
            if not active[r][c] or visited[r][c]:
                continue
            stack = [(r, c)]
            visited[r][c] = True
            r_min = r_max = r
            c_min = c_max = c
            cells_cnt = 0
            while stack:
                cr, cc = stack.pop()
                cells_cnt += 1
                r_min, r_max = min(r_min, cr), max(r_max, cr)
                c_min, c_max = min(c_min, cc), max(c_max, cc)
                for dr, dc in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                    nr, nc = cr + dr, cc + dc
                    if 0 <= nr < grid_rows and 0 <= nc < grid_cols and active[nr][nc] and not visited[nr][nc]:
                        visited[nr][nc] = True
                        stack.append((nr, nc))

            x0 = max(0, c_min * cell_w - 6)
            y0 = max(0, r_min * cell_h - 6)
            x1 = min(w, (c_max + 1) * cell_w + 6)
            y1 = min(h, (r_max + 1) * cell_h + 6)
            bw, bh = x1 - x0, y1 - y0
            fill_ratio = cells_cnt / float(max(1, (r_max - r_min + 1) * (c_max - c_min + 1)))

            # Chỉ coi là hình minh họa nếu đủ lớn, đặc ruột và không phủ gần toàn bộ trang
            if (
                bh >= h * min_height_ratio
                and bw >= w * min_width_ratio
                and not (bw > w * 0.96 and bh > h * 0.92)
                and fill_ratio >= 0.48
            ):
                fig_idx += 1
                out_p.mkdir(parents=True, exist_ok=True)
                crop_path = out_p / f"page_{page_number:03d}_fig_{fig_idx:02d}.png"
                rgb.crop((x0, y0, x1, y1)).save(crop_path, format="PNG")
                assets.append(
                    MediaAsset(
                        asset_id=f"p{page_number}_fig_{fig_idx}",
                        kind="figure",
                        source_page=page_number,
                        image_path=str(crop_path),
                        width_px=bw,
                        height_px=bh,
                        bbox=[x0, y0, bw, bh],
                        caption=f"Hình minh họa trang {page_number} (#{fig_idx})",
                    )
                )

    return assets


def preprocess_document_image(
    image_path: Path,
    *,
    mode: str = "auto",  # auto | scan | photo | handwriting
    output_path: Optional[Path] = None,
    upscale_min_width: int = 1200,
    segment_lines: bool = False,
    auto_deskew: bool = True,
    extract_figures_dir: Optional[Path] = None,
    page_number: int = 1,
) -> PreprocessResult:
    """Thực thi trọn bộ tiền xử lý ảnh thích ứng cho OCR / HTR."""
    Image, _, ImageFilter, ImageOps, ImageStat = _require_pil()
    src = Path(image_path)
    notes: List[str] = []

    with Image.open(src) as raw:
        im_rgb = ImageOps.exif_transpose(raw).convert("RGB")

    if im_rgb.width < upscale_min_width and im_rgb.width > 0:
        scale = min(2.0, upscale_min_width / float(im_rgb.width))
        if scale > 1.1:
            resample = getattr(getattr(Image, "Resampling", Image), "BICUBIC", 3)
            im_rgb = im_rgb.resize((int(im_rgb.width * scale), int(im_rgb.height * scale)), resample)
            notes.append(f"upscaled_{scale:.2f}x")

    figures: List[MediaAsset] = []
    if extract_figures_dir is not None:
        figures = extract_figure_regions(im_rgb, Path(extract_figures_dir), page_number=page_number)
        if figures:
            notes.append(f"extracted_{len(figures)}_figures")

    gray = im_rgb.convert("L")
    stat = ImageStat.Stat(gray)
    bright = round(float(stat.mean[0]), 2)
    contrast = round(float(stat.stddev[0]), 2)

    eff_mode = mode
    if eff_mode == "auto":
        eff_mode = "photo" if (bright < 185 and contrast < 55) else "scan"

    ruled_removed = 0
    np = _try_numpy()
    if eff_mode == "handwriting":
        r_ch, g_ch, _ = im_rgb.split()
        w, h = gray.size
        if np is not None:
            r_arr = np.asarray(r_ch, dtype=np.uint16)
            g_arr = np.asarray(g_ch, dtype=np.uint16)
            l_arr = np.asarray(gray, dtype=np.uint16)
            mix = np.minimum(l_arr, (r_arr * 2 + g_arr) // 3).astype(np.uint8)
            ink_gray = Image.fromarray(mix, mode="L")
            notes.append("numpy_accelerated")
        else:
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

    skew_deg = 0.0
    if auto_deskew:
        gray, skew_deg = _estimate_deskew_optional_cv2(gray)
        if abs(skew_deg) >= 0.2:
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
        figure_assets=figures,
        notes=notes,
    )


def clean_scan_borders_array(gray: Any, margin_px: int = 50) -> Any:
    """Xoá các dải đen dọc/ngang do bóng gáy sách hoặc mép máy quét trên mảng grayscale `numpy.ndarray`."""
    np = _try_numpy()
    if np is None:
        return gray
    out = gray.copy()
    h, w = out.shape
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


def estimate_and_deskew_array(gray: Any, max_angle: float = 3.5) -> Tuple[Any, float]:
    """Ước lượng góc nghiêng và xoay cân chỉnh ảnh grayscale `numpy.ndarray` dùng chung với lõi `studio/vision/preprocess.py`."""
    np = _try_numpy()
    if np is None:
        return gray, 0.0
    Image, _, _, _, _ = _require_pil()
    im = Image.fromarray(gray, mode="L")
    deskewed_im, ang = _estimate_deskew_optional_cv2(im)
    if abs(ang) < 0.12 or abs(ang) > max_angle:
        return gray, 0.0
    return np.array(deskewed_im.convert("L"), dtype=np.uint8), float(ang)


def detect_footnote_separator_y(gray: Any) -> Optional[int]:
    """Phát hiện đường kẻ ngang phân cách chú thích cuối trang (`_______`) trên mảng grayscale."""
    np = _try_numpy()
    if np is None:
        return None
    h, w = gray.shape
    y_min, y_max = int(h * 0.50), int(h * 0.93)
    try:
        import cv2  # type: ignore

        band = (gray[y_min:y_max, :] < 165).astype(np.uint8) * 255
        horiz_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (max(20, int(w * 0.15)), 1))
        detected = cv2.morphologyEx(band, cv2.MORPH_OPEN, horiz_kernel)
        num_labels, _, stats, _ = cv2.connectedComponentsWithStats(detected, connectivity=8)
        candidates: List[int] = []
        for lbl in range(1, num_labels):
            x, y, cw, ch, _ = stats[lbl]
            abs_y = int(y_min + y + ch // 2)
            right_density = float(np.mean(gray[max(0, abs_y - 2) : min(h, abs_y + 3), int(w * 0.62) : int(w * 0.90)] < 165))
            if int(w * 0.18) <= cw <= int(w * 0.62) and ch <= 16 and x < int(w * 0.35) and right_density < 0.15:
                candidates.append(abs_y)
        return int(max(candidates)) if candidates else None
    except ImportError:
        band_left = gray[y_min:y_max, int(w * 0.08) : int(w * 0.45)] < 165
        band_right = gray[y_min:y_max, int(w * 0.62) : int(w * 0.90)] < 165
        left_density = np.mean(band_left, axis=1)
        right_density_arr = np.mean(band_right, axis=1)
        candidates_np: List[int] = []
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


def resize_and_smooth_gray(gray: Any, scale: float = 1.25) -> Any:
    """Phóng đại chống răng cưa và làm mượt nhẹ để tăng độ chính xác dấu tiếng Việt cho LSTM OCR."""
    np = _try_numpy()
    if np is None:
        return gray
    try:
        import cv2  # type: ignore

        up = cv2.resize(gray, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC) if scale != 1.0 else gray.copy()
        return cv2.GaussianBlur(up, (3, 3), 0.55)
    except ImportError:
        Image, _, ImageFilter, _, _ = _require_pil()
        im = Image.fromarray(gray, mode="L")
        if scale != 1.0:
            nw = max(16, int(im.width * scale))
            nh = max(16, int(im.height * scale))
            resample = getattr(getattr(Image, "Resampling", Image), "BICUBIC", 3)
            im = im.resize((nw, nh), resample)
        im = im.filter(ImageFilter.GaussianBlur(radius=0.55))
        return np.array(im, dtype=np.uint8)


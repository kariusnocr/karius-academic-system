"""Adaptive Document & Handwriting Image Preprocessing (`preprocess.py`, L3, `<= 600 LOC`, `CC <= 18`)."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from karius_academic_system.studio.core.ir import MediaAsset


@dataclass
class PreprocessResult:
    """Result of document/handwriting image preprocessing."""

    source_path: str
    mode: str
    width: int
    height: int
    enhanced_image: Any = None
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
            "source_path": self.source_path, "mode": self.mode, "width": self.width, "height": self.height,
            "output_path": self.output_path, "ruled_lines_removed": self.ruled_lines_removed,
            "skew_angle_deg": self.skew_angle_deg, "brightness_mean": self.brightness_mean,
            "contrast_std": self.contrast_std, "line_count": len(self.line_boxes),
            "figure_count": len(self.figure_assets), "notes": list(self.notes),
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
    Image, _, ImageFilter, ImageOps, _ = _require_pil()
    bg = gray_img.filter(ImageFilter.GaussianBlur(radius=radius))
    np = _try_numpy()
    if np is not None:
        src_arr, bg_arr = np.asarray(gray_img, dtype=np.float32), np.asarray(bg, dtype=np.float32)
        safe_bg = np.where(bg_arr <= 5.0, 245.0, bg_arr)
        norm = np.where(bg_arr <= 5.0, src_arr, np.clip((src_arr * 245.0) / safe_bg, 0.0, 255.0))
        return ImageOps.autocontrast(Image.fromarray(norm.astype(np.uint8), mode="L"), cutoff=1)

    w, h = gray_img.size
    px_src, px_bg = gray_img.load(), bg.load()
    out = Image.new("L", (w, h), 255)
    px_out = out.load()
    for y in range(h):
        for x in range(w):
            b, val = px_bg[x, y], px_src[x, y]
            px_out[x, y] = val if b <= 5 else int(min(255, (val * 245) // b))
    return ImageOps.autocontrast(out, cutoff=1)


def _clean_scan_edges_numpy(arr: Any, w: int, h: int, pad_x: int, pad_y: int) -> Any:
    for x in range(pad_x):
        if int((arr[:, x] < 130).sum()) > h * 0.55:
            arr[:, x] = 255
        if int((arr[:, w - 1 - x] < 130).sum()) > h * 0.55:
            arr[:, w - 1 - x] = 255
    for y in range(pad_y):
        if int((arr[y, :] < 130).sum()) > w * 0.55:
            arr[y, :] = 255
        if int((arr[h - 1 - y, :] < 130).sum()) > w * 0.55:
            arr[h - 1 - y, :] = 255
    return arr


def _clean_scan_edges_py(px: Any, w: int, h: int, pad_x: int, pad_y: int) -> None:
    for x in range(pad_x):
        for cx in (x, w - 1 - x):
            if sum(1 for y in range(h) if px[cx, y] < 130) > h * 0.55:
                for y in range(h):
                    px[cx, y] = 255
    for y in range(pad_y):
        for cy in (y, h - 1 - y):
            if sum(1 for x in range(w) if px[x, cy] < 130) > w * 0.55:
                for x in range(w):
                    px[x, cy] = 255


def _clean_scan_edges_pil(gray_img: Any, border_frac: float = 0.04) -> Any:
    Image, _, _, _, _ = _require_pil()
    w, h = gray_img.size
    pad_x, pad_y = max(2, int(w * border_frac)), max(2, int(h * (border_frac * 0.6)))
    np = _try_numpy()
    if np is not None:
        arr = _clean_scan_edges_numpy(np.array(gray_img, dtype=np.uint8, copy=True), w, h, pad_x, pad_y)
        return Image.fromarray(arr, mode="L")
    out = gray_img.copy()
    _clean_scan_edges_py(out.load(), w, h, pad_x, pad_y)
    return out


def _group_contiguous_rows(rows: List[int]) -> List[Tuple[int, int]]:
    if not rows:
        return []
    bands: List[Tuple[int, int]] = []
    b_start = b_prev = rows[0]
    for r in rows[1:]:
        if r <= b_prev + 1:
            b_prev = r
        else:
            bands.append((b_start, b_prev))
            b_start = b_prev = r
    bands.append((b_start, b_prev))
    return bands


def remove_ruled_lines(gray_img: Any, *, line_coverage_ratio: float = 0.58) -> Tuple[Any, int]:
    """Remove horizontal notebook ruled lines while preserving intersecting ink strokes."""
    Image, _, _, _, _ = _require_pil()
    w, h = gray_img.size
    if w < 30 or h < 20:
        return gray_img.copy(), 0
    max_thick = max(6, int(h * 0.025))
    np = _try_numpy()
    if np is not None:
        arr = np.array(gray_img, dtype=np.uint8, copy=True)
        cand_rows = [int(i) + 2 for i in np.where((arr[2 : h - 2, :] < 215).mean(axis=1) >= line_coverage_ratio)[0]]
        removed = 0
        for y0, y1 in _group_contiguous_rows(cand_rows):
            if (y1 - y0 + 1) > max_thick:
                continue
            above, below = arr[max(0, y0 - 2), :], arr[min(h - 1, y1 + 2), :]
            mask = (above > 205) & (below > 205)
            bg_est = ((above.astype(np.uint16) + below.astype(np.uint16)) // 2).astype(np.uint8)
            for yy in range(y0, y1 + 1):
                arr[yy, mask] = np.maximum(arr[yy, mask], bg_est[mask])
            removed += 1
        return Image.fromarray(arr, mode="L"), removed

    out = gray_img.copy()
    px = out.load()
    cand_rows = [y for y in range(2, h - 2) if sum(1 for x in range(w) if px[x, y] < 215) / float(w) >= line_coverage_ratio]
    removed = 0
    for y0, y1 in _group_contiguous_rows(cand_rows):
        if (y1 - y0 + 1) > max_thick:
            continue
        ay, by = max(0, y0 - 2), min(h - 1, y1 + 2)
        for x in range(w):
            if px[x, ay] > 205 and px[x, by] > 205:
                bg_est = (px[x, ay] + px[x, by]) // 2
                for yy in range(y0, y1 + 1):
                    px[x, yy] = max(px[x, yy], bg_est)
        removed += 1
    return out, removed


def _extract_row_spans(row_ink: List[int], min_ink_px: int, min_line_height: int) -> List[Tuple[int, int]]:
    spans: List[Tuple[int, int]] = []
    in_line, start_y, gap, max_gap = False, 0, 0, max(2, min_line_height // 3)
    for y, cnt in enumerate(row_ink):
        if cnt >= min_ink_px:
            if not in_line:
                start_y, in_line = y, True
            gap = 0
        elif in_line:
            gap += 1
            if gap > max_gap:
                if (y - gap) - start_y + 1 >= min_line_height:
                    spans.append((start_y, y - gap))
                in_line, gap = False, 0
    if in_line and (len(row_ink) - 1 - gap) - start_y + 1 >= min_line_height:
        spans.append((start_y, len(row_ink) - 1 - gap))
    return spans


def segment_handwriting_lines(
    gray_img: Any,
    *,
    ink_threshold: int = 185,
    min_line_height: int = 10,
    min_ink_fraction: float = 0.008,
    pad_y: int = 6,
    pad_x: int = 12,
) -> List[Tuple[int, int, int, int]]:
    """Segment handwriting/text lines using horizontal projection profile."""
    w, h = gray_img.size
    if w < 10 or h < 10:
        return []
    min_ink_px = max(2, int(w * min_ink_fraction))
    np = _try_numpy()
    arr = np.asarray(gray_img, dtype=np.uint8) if np is not None else None
    if arr is not None:
        ink_mask = arr < ink_threshold
        raw_spans = _extract_row_spans([int(v) for v in ink_mask.sum(axis=1)], min_ink_px, min_line_height)
        boxes: List[Tuple[int, int, int, int]] = []
        for sy, ey in raw_spans:
            cols = np.where(ink_mask[sy : ey + 1, :].any(axis=0))[0]
            if len(cols) > 0 and int(cols[-1]) > int(cols[0]):
                boxes.append((max(0, int(cols[0]) - pad_x), max(0, sy - pad_y), min(w, int(cols[-1]) + pad_x), min(h, ey + pad_y)))
        return boxes

    px = gray_img.load()
    raw_spans = _extract_row_spans([sum(1 for x in range(w) if px[x, y] < ink_threshold) for y in range(h)], min_ink_px, min_line_height)
    boxes = []
    for sy, ey in raw_spans:
        xs = [x for y in range(sy, ey + 1) for x in range(w) if px[x, y] < ink_threshold]
        if xs and max(xs) > min(xs):
            boxes.append((max(0, min(xs) - pad_x), max(0, sy - pad_y), min(w, max(xs) + pad_x), min(h, ey + pad_y)))
    return boxes


def estimate_skew_angle(gray_img: Any, *, max_angle: float = 7.0, step: float = 0.5) -> float:
    """Estimate page skew angle via horizontal projection variance (pure Pillow/NumPy)."""
    _require_pil()
    w, h = gray_img.size
    if w < 60 or h < 60:
        return 0.0
    thumb = gray_img.copy()
    thumb.thumbnail((360, 360))
    np = _try_numpy()

    def _score(img_rot: Any) -> float:
        if np is not None:
            proj = (np.asarray(img_rot, dtype=np.uint8) < 175).sum(axis=1).astype(np.float64)
            return float(np.mean(np.diff(proj) ** 2)) if proj.sum() >= 20 else 0.0
        tw, th = img_rot.size
        p = img_rot.load()
        proj_l = [sum(1 for x in range(tw) if p[x, y] < 175) for y in range(th)]
        if sum(proj_l) < 20:
            return 0.0
        diffs = [proj_l[i + 1] - proj_l[i] for i in range(len(proj_l) - 1)]
        return sum(d * d for d in diffs) / float(max(1, len(diffs)))

    best_score = _score(thumb)
    if best_score <= 0.0:
        return 0.0
    best_angle = 0.0
    steps_n = int(round(max_angle / max(0.1, step)))
    for k in range(-steps_n, steps_n + 1):
        if k == 0:
            continue
        ang = round(k * step, 2)
        sc = _score(thumb.rotate(ang, expand=False, fillcolor=255))
        if sc > best_score * 1.03:
            best_score, best_angle = sc, ang
    return round(best_angle, 2)


def deskew_image(gray_img: Any, angle_deg: float) -> Any:
    Image, _, _, _, _ = _require_pil()
    if abs(angle_deg) < 0.2:
        return gray_img
    return gray_img.rotate(angle_deg, resample=getattr(getattr(Image, "Resampling", Image), "BICUBIC", 3), expand=False, fillcolor=255)


def _estimate_deskew_optional_cv2(gray_img: Any) -> Tuple[Any, float]:
    try:
        import cv2  # type: ignore
        import numpy as np  # type: ignore
        from PIL import Image  # type: ignore

        arr = np.asarray(gray_img, dtype=np.uint8)
        h, w = arr.shape
        closed = cv2.morphologyEx((arr < 165).astype(np.uint8) * 255, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (15, 2)))
        lines = cv2.HoughLinesP(cv2.Canny(closed, 50, 150), 1, np.pi / 1800, threshold=50, minLineLength=max(40, int(w * 0.25)), maxLineGap=12)
        if lines is not None and len(lines) >= 3:
            angles = [float(np.degrees(np.arctan2(y2 - y1, x2 - x1))) for x1, y1, x2, y2 in lines.reshape(-1, 4) if x2 != x1]
            valid = [a for a in angles if -6.0 <= a <= 6.0]
            if valid and abs(med := float(np.median(valid))) >= 0.2:
                rot = cv2.warpAffine(arr, cv2.getRotationMatrix2D((w / 2.0, h / 2.0), med, 1.0), (w, h), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_CONSTANT, borderValue=255)
                return Image.fromarray(rot, mode="L"), round(med, 2)
    except Exception:
        pass
    ang = estimate_skew_angle(gray_img, max_angle=6.0, step=0.5)
    return (deskew_image(gray_img, ang), ang) if abs(ang) >= 0.4 else (gray_img, 0.0)


def _build_figure_activity_grid(rgb: Any, gray: Any, grid_rows: int, grid_cols: int, min_density: float) -> List[List[bool]]:
    w, h = rgb.size
    cell_h, cell_w = max(1, h // grid_rows), max(1, w // grid_cols)
    active = [[False] * grid_cols for _ in range(grid_rows)]
    np = _try_numpy()
    if np is not None:
        g_arr, rgb_arr = np.asarray(gray, dtype=np.uint8), np.asarray(rgb, dtype=np.int16)
        chroma = np.maximum(np.abs(rgb_arr[:, :, 0] - rgb_arr[:, :, 1]), np.maximum(np.abs(rgb_arr[:, :, 1] - rgb_arr[:, :, 2]), np.abs(rgb_arr[:, :, 0] - rgb_arr[:, :, 2])))
        fg = (g_arr < 205) | (chroma > 28)
        for r in range(grid_rows):
            for c in range(grid_cols):
                if float(fg[r * cell_h : min(h, (r + 1) * cell_h), c * cell_w : min(w, (c + 1) * cell_w)].mean()) >= min_density:
                    active[r][c] = True
        return active

    px_g, px_rgb = gray.load(), rgb.load()
    for r in range(grid_rows):
        y0, y1 = r * cell_h, min(h, (r + 1) * cell_h)
        for c in range(grid_cols):
            x0, x1 = c * cell_w, min(w, (c + 1) * cell_w)
            cnt = sum(4 for yy in range(y0, y1, 2) for xx in range(x0, x1, 2) if px_g[xx, yy] < 205 or max(abs(px_rgb[xx, yy][0] - px_rgb[xx, yy][1]), abs(px_rgb[xx, yy][1] - px_rgb[xx, yy][2]), abs(px_rgb[xx, yy][0] - px_rgb[xx, yy][2])) > 28)
            if (cnt / float(max(1, (y1 - y0) * (x1 - x0)))) >= min_density:
                active[r][c] = True
    return active


def _find_grid_components(active: List[List[bool]], grid_rows: int, grid_cols: int) -> List[Tuple[int, int, int, int, int]]:
    visited = [[False] * grid_cols for _ in range(grid_rows)]
    comps: List[Tuple[int, int, int, int, int]] = []
    for r in range(grid_rows):
        for c in range(grid_cols):
            if not active[r][c] or visited[r][c]:
                continue
            stack, visited[r][c] = [(r, c)], True
            r_min = r_max = r
            c_min = c_max = c
            cnt = 0
            while stack:
                cr, cc = stack.pop()
                cnt += 1
                r_min, r_max, c_min, c_max = min(r_min, cr), max(r_max, cr), min(c_min, cc), max(c_max, cc)
                for dr, dc in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                    nr, nc = cr + dr, cc + dc
                    if 0 <= nr < grid_rows and 0 <= nc < grid_cols and active[nr][nc] and not visited[nr][nc]:
                        visited[nr][nc] = True
                        stack.append((nr, nc))
            comps.append((r_min, r_max, c_min, c_max, cnt))
    return comps


def extract_figure_regions(image_source: Any, out_dir: Path, *, page_number: int = 1, min_height_ratio: float = 0.14, min_width_ratio: float = 0.25, min_density: float = 0.18) -> List[MediaAsset]:
    """Detect and crop figure/diagram regions from a page image into `MediaAsset` records."""
    Image, _, _, _, _ = _require_pil()
    if isinstance(image_source, (str, Path)):
        with Image.open(Path(image_source)) as raw:
            rgb = raw.convert("RGB")
    else:
        rgb = image_source.convert("RGB")
    w, h = rgb.size
    if w < 120 or h < 120:
        return []
    grid_rows, grid_cols = 40, 24
    cell_h, cell_w = max(1, h // grid_rows), max(1, w // grid_cols)
    active = _build_figure_activity_grid(rgb, rgb.convert("L"), grid_rows, grid_cols, min_density)
    out_p, assets, fig_idx = Path(out_dir), [], 0
    for r_min, r_max, c_min, c_max, cells_cnt in _find_grid_components(active, grid_rows, grid_cols):
        x0, y0 = max(0, c_min * cell_w - 6), max(0, r_min * cell_h - 6)
        x1, y1 = min(w, (c_max + 1) * cell_w + 6), min(h, (r_max + 1) * cell_h + 6)
        bw, bh = x1 - x0, y1 - y0
        fill_ratio = cells_cnt / float(max(1, (r_max - r_min + 1) * (c_max - c_min + 1)))
        if bh >= h * min_height_ratio and bw >= w * min_width_ratio and not (bw > w * 0.96 and bh > h * 0.92) and fill_ratio >= 0.48:
            fig_idx += 1
            out_p.mkdir(parents=True, exist_ok=True)
            crop_path = out_p / f"page_{page_number:03d}_fig_{fig_idx:02d}.png"
            rgb.crop((x0, y0, x1, y1)).save(crop_path, format="PNG")
            assets.append(MediaAsset(f"p{page_number}_fig_{fig_idx}", "figure", page_number, str(crop_path), bw, bh, [x0, y0, bw, bh], f"Hình minh họa trang {page_number} (#{fig_idx})"))
    return assets


def _enhance_handwriting_gray(im_rgb: Any, gray: Any, notes: List[str]) -> Tuple[Any, int]:
    Image, _, ImageFilter, ImageOps, _ = _require_pil()
    r_ch, g_ch, _ = im_rgb.split()
    w, h = gray.size
    np = _try_numpy()
    if np is not None:
        mix = np.minimum(np.asarray(gray, dtype=np.uint16), (np.asarray(r_ch, dtype=np.uint16) * 2 + np.asarray(g_ch, dtype=np.uint16)) // 3).astype(np.uint8)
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
    return ImageOps.autocontrast(gray, cutoff=2).filter(ImageFilter.UnsharpMask(radius=1.2, percent=135, threshold=4)), ruled_removed


def preprocess_document_image(
    image_path: Path,
    *,
    mode: str = "auto",
    output_path: Optional[Path] = None,
    upscale_min_width: int = 1200,
    segment_lines: bool = False,
    auto_deskew: bool = True,
    extract_figures_dir: Optional[Path] = None,
    page_number: int = 1,
) -> PreprocessResult:
    """Run adaptive preprocessing for OCR/HTR."""
    Image, _, ImageFilter, ImageOps, ImageStat = _require_pil()
    src, notes = Path(image_path), []
    with Image.open(src) as raw:
        im_rgb = ImageOps.exif_transpose(raw).convert("RGB")
    if 0 < im_rgb.width < upscale_min_width and (scale := min(2.0, upscale_min_width / float(im_rgb.width))) > 1.1:
        im_rgb = im_rgb.resize((int(im_rgb.width * scale), int(im_rgb.height * scale)), getattr(getattr(Image, "Resampling", Image), "BICUBIC", 3))
        notes.append(f"upscaled_{scale:.2f}x")

    figures = extract_figure_regions(im_rgb, Path(extract_figures_dir), page_number=page_number) if extract_figures_dir is not None else []
    if figures:
        notes.append(f"extracted_{len(figures)}_figures")

    gray = im_rgb.convert("L")
    stat = ImageStat.Stat(gray)
    bright, contrast = round(float(stat.mean[0]), 2), round(float(stat.stddev[0]), 2)
    eff_mode = ("photo" if (bright < 185 and contrast < 55) else "scan") if mode == "auto" else mode

    ruled_removed = 0
    if eff_mode == "handwriting":
        gray, ruled_removed = _enhance_handwriting_gray(im_rgb, gray, notes)
    elif eff_mode == "photo":
        gray = _flatten_illumination(gray, radius=max(15, min(35, gray.width // 35))).filter(ImageFilter.UnsharpMask(radius=1.0, percent=125, threshold=3))
        notes.append("illumination_flattened")
    else:
        gray = ImageOps.autocontrast(_clean_scan_edges_pil(gray), cutoff=1).filter(ImageFilter.SHARPEN)

    skew_deg = 0.0
    if auto_deskew:
        gray, skew_deg = _estimate_deskew_optional_cv2(gray)
        if abs(skew_deg) >= 0.2:
            notes.append(f"deskewed_{skew_deg}deg")

    line_boxes = segment_handwriting_lines(gray) if (segment_lines or eff_mode == "handwriting") else []
    saved_str = ""
    if output_path is not None:
        out_p = Path(output_path)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        gray.save(out_p, format="PNG")
        saved_str = str(out_p)
    return PreprocessResult(str(src), eff_mode, gray.width, gray.height, gray, saved_str, ruled_removed, skew_deg, bright, contrast, line_boxes, figures, notes)


def _is_border_artifact(x: int, y: int, cw: int, ch: int, w: int, h: int, margin_px: int) -> bool:
    return (
        (x + cw <= margin_px)
        or (x >= w - margin_px)
        or (y + ch <= margin_px // 2)
        or (y >= h - margin_px // 2)
        or (ch > h * 0.25 and (x <= 25 or x + cw >= w - 25) and cw < w * 0.22)
        or (cw > w * 0.35 and (y <= 20 or y + ch >= h - 20) and ch < h * 0.08)
    )


def _clean_border_components_cv2(out: Any, np: Any, margin_px: int) -> None:
    try:
        import cv2  # type: ignore
    except ImportError:
        return
    h, w = out.shape
    num_labels, labels, stats, _ = cv2.connectedComponentsWithStats((out < 160).astype(np.uint8) * 255, connectivity=8)
    for lbl in range(1, num_labels):
        x, y, cw, ch, area = stats[lbl]
        touches_edge = (x <= 8) or (y <= 8) or (x + cw >= w - 8) or (y + ch >= h - 8)
        if not touches_edge:
            if area <= 2:
                out[labels == lbl] = 255
        elif _is_border_artifact(x, y, cw, ch, w, h, margin_px):
            out[labels == lbl] = 255


def clean_scan_borders_array(gray: Any, margin_px: int = 50) -> Any:
    """Remove dark scan gutter/edge bands from a grayscale numpy array."""
    np = _try_numpy()
    if np is None:
        return gray
    out = gray.copy()
    h, w = out.shape
    pad_x, pad_y = min(margin_px, max(4, w // 10)), min(max(4, margin_px // 2), max(4, h // 16))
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
    _clean_border_components_cv2(out, np, margin_px)
    return out


def estimate_and_deskew_array(gray: Any, max_angle: float = 3.5) -> Tuple[Any, float]:
    np = _try_numpy()
    if np is None:
        return gray, 0.0
    Image, _, _, _, _ = _require_pil()
    deskewed_im, ang = _estimate_deskew_optional_cv2(Image.fromarray(gray, mode="L"))
    return (gray, 0.0) if (abs(ang) < 0.12 or abs(ang) > max_angle) else (np.array(deskewed_im.convert("L"), dtype=np.uint8), float(ang))


def detect_footnote_separator_y(gray: Any) -> Optional[int]:
    """Detect horizontal footnote separator rule (`_______`) in a grayscale array."""
    np = _try_numpy()
    if np is None:
        return None
    h, w = gray.shape
    y_min, y_max = int(h * 0.50), int(h * 0.93)
    try:
        import cv2  # type: ignore

        detected = cv2.morphologyEx((gray[y_min:y_max, :] < 165).astype(np.uint8) * 255, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (max(20, int(w * 0.15)), 1)))
        num_labels, _, stats, _ = cv2.connectedComponentsWithStats(detected, connectivity=8)
        cands = [
            int(y_min + y + ch // 2)
            for lbl in range(1, num_labels)
            for x, y, cw, ch, _ in [stats[lbl]]
            if int(w * 0.18) <= cw <= int(w * 0.62) and ch <= 16 and x < int(w * 0.35)
            and float(np.mean(gray[max(0, int(y_min + y + ch // 2) - 2) : min(h, int(y_min + y + ch // 2) + 3), int(w * 0.62) : int(w * 0.90)] < 165)) < 0.15
        ]
        return int(max(cands)) if cands else None
    except ImportError:
        left_d = np.mean(gray[y_min:y_max, int(w * 0.08) : int(w * 0.45)] < 165, axis=1)
        right_d = np.mean(gray[y_min:y_max, int(w * 0.62) : int(w * 0.90)] < 165, axis=1)
        bands = _group_contiguous_rows([idx for idx, val in enumerate(left_d) if val >= 0.65 and right_d[idx] < 0.15])
        cands = [int(y_min + (a + b) // 2) for a, b in bands if 1 <= (b - a + 1) <= 10]
        return int(max(cands)) if cands else None

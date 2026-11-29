"""Trích xuất phương tiện phi ngôn ngữ — Hình ảnh, Sơ đồ, Khung biểu, Bảng biểu (`media_extractor.py`)."""

from __future__ import annotations

import os
import subprocess
import tempfile
from pathlib import Path
from typing import List, Optional, Tuple

import numpy as np
from PIL import Image  # type: ignore

from karius_academic_system.core.ocr import resolve_tesseract_lang
from karius_academic_system.core.tools_env import find_cli_tool
from karius_academic_system.digitizer.image_preprocessor import PreprocessedPage, resize_and_smooth_gray
from karius_academic_system.digitizer.models import MediaAsset, TableData


def _save_array_png(arr: np.ndarray, out_path: Path) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    im = Image.fromarray(arr)
    im.save(str(out_path), format="PNG")


def extract_non_linguistic_media_for_page(
    prep: PreprocessedPage,
    media_dir: Path,
    tessdata_override: Optional[Path] = None,
) -> Tuple[List[MediaAsset], List[TableData], List[Tuple[int, int, int, int]]]:
    """Phát hiện trang bìa màu, khung hình/sơ đồ và bảng kẻ ô trên trang quét."""
    media_dir.mkdir(parents=True, exist_ok=True)
    page_num = prep.page_number
    assets: List[MediaAsset] = []
    tables: List[TableData] = []
    exclusions: List[Tuple[int, int, int, int]] = []
    h, w = prep.cleaned_gray.shape

    if prep.is_color_cover and prep.color_rgb is not None and page_num == 1:
        out_path = media_dir / f"page_{page_num:04d}_cover.png"
        _save_array_png(prep.color_rgb, out_path)
        assets.append(
            MediaAsset(
                asset_id=f"p{page_num:04d}_cover",
                kind="cover",
                source_page=page_num,
                image_path=str(out_path),
                width_px=int(prep.color_rgb.shape[1]),
                height_px=int(prep.color_rgb.shape[0]),
                bbox=[0, 0, int(prep.color_rgb.shape[1]), int(prep.color_rgb.shape[0])],
                caption="Hình bìa gốc của tác phẩm",
            )
        )
        return assets, tables, [(0, 0, w, h)]

    try:
        import cv2  # type: ignore
    except ImportError:
        return assets, tables, exclusions

    pad = 55
    if h <= 2 * pad or w <= 2 * pad:
        return assets, tables, exclusions

    inner = np.zeros_like(prep.cleaned_gray)
    inner[pad : h - pad, pad : w - pad] = (prep.cleaned_gray[pad : h - pad, pad : w - pad] < 160).astype(np.uint8) * 255

    h_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (max(40, w // 6), 1))
    v_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (1, max(35, h // 20)))
    h_lines = cv2.morphologyEx(inner, cv2.MORPH_OPEN, h_kernel)
    v_lines = cv2.morphologyEx(inner, cv2.MORPH_OPEN, v_kernel)
    grid = cv2.add(h_lines, v_lines)
    joints = cv2.bitwise_and(h_lines, v_lines)

    num_labels, _, stats, _ = cv2.connectedComponentsWithStats(inner, connectivity=8)
    asset_seq = 0
    for lbl in range(1, num_labels):
        x, y, cw, ch, _ = stats[lbl]
        if cw < 260 or ch < 110:
            continue

        pad_crop = 12
        x0 = max(0, int(x - pad_crop))
        y0 = max(0, int(y - pad_crop))
        x1 = min(w, int(x + cw + pad_crop))
        y1 = min(h, int(y + ch + pad_crop))

        sub_joints = joints[y0:y1, x0:x1]
        n_j, _, _, _ = cv2.connectedComponentsWithStats(sub_joints, connectivity=8)
        joint_count = max(0, n_j - 1)

        if joint_count >= 9:
            parsed_rows = _extract_ruled_table_cells(
                prep.cleaned_gray[y0:y1, x0:x1],
                grid[y0:y1, x0:x1],
                tessdata_override=tessdata_override,
            )
            if len(parsed_rows) >= 2 and max(len(r) for r in parsed_rows) >= 2:
                tables.append(
                    TableData(
                        table_id=f"p{page_num:04d}_tbl_{len(tables) + 1}",
                        source_page=page_num,
                        rows=parsed_rows,
                        caption=f"Bảng trích từ trang PDF {page_num}",
                    )
                )
                exclusions.append((x0, y0, x1 - x0, y1 - y0))
                continue

        asset_seq += 1
        out_path = media_dir / f"page_{page_num:04d}_figure_{asset_seq:02d}.png"
        _save_array_png(prep.raw_gray[y0:y1, x0:x1], out_path)
        assets.append(
            MediaAsset(
                asset_id=f"p{page_num:04d}_fig_{asset_seq:02d}",
                kind="emblem" if page_num <= 5 else "diagram",
                source_page=page_num,
                image_path=str(out_path),
                width_px=int(x1 - x0),
                height_px=int(y1 - y0),
                bbox=[x0, y0, int(x1 - x0), int(y1 - y0)],
                caption=(
                    f"Biểu trưng đơn vị xuất bản (trang gốc {page_num})"
                    if page_num <= 5
                    else f"Hình / Sơ đồ minh họa (trang gốc {page_num})"
                ),
            )
        )
        exclusions.append((x0, y0, x1 - x0, y1 - y0))

    return assets, tables, exclusions


def _extract_ruled_table_cells(
    crop_gray: np.ndarray,
    crop_grid: np.ndarray,
    tessdata_override: Optional[Path] = None,
) -> List[List[str]]:
    import cv2  # type: ignore

    tess_bin = find_cli_tool("tesseract") or "tesseract"
    lang_str, sys_td = resolve_tesseract_lang()
    use_lang = "vie" if "vie" in (lang_str or "") else (lang_str or "eng")

    inv_grid = cv2.bitwise_not(crop_grid)
    contours, _ = cv2.findContours(inv_grid, cv2.RETR_TREE, cv2.CHAIN_APPROX_SIMPLE)
    ch, cw = crop_gray.shape
    boxes = []
    for cnt in contours:
        x, y, w, h = cv2.boundingRect(cnt)
        if 25 < w < cw * 0.96 and 18 < h < ch * 0.90:
            boxes.append((x, y, w, h))
    if not boxes:
        return []

    boxes.sort(key=lambda b: (b[1] // 14, b[0]))
    rows_boxes: List[List[Tuple[int, int, int, int]]] = []
    for b in boxes:
        if not rows_boxes or abs(b[1] - rows_boxes[-1][0][1]) > 16:
            rows_boxes.append([b])
        else:
            rows_boxes[-1].append(b)

    env = os.environ.copy()
    env["OMP_THREAD_LIMIT"] = "1"
    tess_args: List[str] = []
    td = str(tessdata_override) if (tessdata_override and tessdata_override.exists()) else sys_td
    if td:
        tess_args = ["--tessdata-dir", td]

    table_rows: List[List[str]] = []
    for rboxes in rows_boxes:
        rboxes.sort(key=lambda b: b[0])
        row_texts: List[str] = []
        for x, y, w, h in rboxes:
            cell_img = crop_gray[max(0, y + 3) : min(ch, y + h - 3), max(0, x + 3) : min(cw, x + w - 3)]
            if cell_img.size == 0:
                row_texts.append("")
                continue
            with tempfile.NamedTemporaryFile(suffix=".png", delete=True) as tmp:
                up = resize_and_smooth_gray(cell_img, scale=1.5)
                _save_array_png(up, Path(tmp.name))
                proc = subprocess.run(
                    [tess_bin, tmp.name, "stdout", *tess_args, "-l", use_lang, "--psm", "6"],
                    capture_output=True,
                    text=True,
                    env=env,
                    timeout=20,
                )
                row_texts.append(" ".join((proc.stdout or "").strip().split()))
        if any(row_texts):
            table_rows.append(row_texts)
    return table_rows

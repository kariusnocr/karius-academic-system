"""Phân tích Hình ảnh Chuyên sâu, Vân tay Trực quan (`dHash`/`pHash`), Phân loại Vai trò & Ngữ nghĩa (`image_analyzer.py`).

Hoạt động hoàn chỉnh chỉ với `Pillow` (không bắt buộc `numpy` hay `cv2`), tương thích Windows SAC & Android:
- Nhận diện magic bytes thực tế, đọc EXIF/GPS, kích thước, tỷ lệ khung hình, bảng màu chủ đạo.
- Đo độ sắc nét Laplacian, độ sáng, độ tương phản, độ bão hòa màu.
- Tính vân tay trực quan `dHash 64-bit` & `pHash 64-bit` (DCT-2D 32×32) và gom nhóm ảnh trùng lặp.
- Phân loại vai trò thông minh (tích hợp nhận diện ảnh vở viết tay HTR vs tài liệu in OCR vs slide vs biểu đồ).
- Tùy chọn gắn OCR, HTR hoặc mô tả ngữ nghĩa bằng Vision-LLM và xuất báo cáo `CanonicalDocument`.
"""

from __future__ import annotations

import collections
import hashlib
import json
import math
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from karius_academic_system.studio.core.ir import BlockType, CanonicalDocument, DocBlock, DocumentMetadata, MediaAsset, TableData
from karius_academic_system.studio.vision.htr import estimate_handwriting_probability
from karius_academic_system.studio.vision.vision_llm import PROMPT_ANALYZE_IMAGE, VisionLLMClient

IMAGE_EXTENSIONS = frozenset({".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp", ".tif", ".tiff", ".heic", ".heif"})


@dataclass
class ImageAnalysisResult:
    """Kết quả phân tích toàn diện một tệp ảnh."""

    source_path: str
    name: str
    status: str = "ok"
    ext: str = ""
    magic_format: str = ""
    size_bytes: int = 0
    sha256: str = ""
    width: int = 0
    height: int = 0
    megapixels: float = 0.0
    aspect_label: str = "khac"
    sharpness_laplacian: float = 0.0
    brightness_mean: float = 0.0
    contrast_std: float = 0.0
    saturation_pct: float = 0.0
    dominant_colors: List[Dict[str, Any]] = field(default_factory=list)
    dhash: str = ""
    phash: str = ""
    handwriting_probability: float = 0.0
    role: str = "anh_tai_lieu"
    exif: Dict[str, Any] = field(default_factory=dict)
    semantic_summary: str = ""
    extracted_text: str = ""
    tags: List[str] = field(default_factory=list)
    flags: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def detect_image_magic(path: Path) -> str:
    try:
        with open(path, "rb") as f:
            head = f.read(64)
    except OSError:
        return "missing"
    if not head:
        return "empty"
    if head.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if head.startswith((b"GIF87a", b"GIF89a")):
        return "gif"
    if head.startswith(b"RIFF") and len(head) >= 12:
        if head[8:12] == b"WEBP":
            return "webp"
        if head[8:12].startswith(b"CDR"):
            return "cdr"
    if head.startswith(b"BM"):
        return "bmp"
    if head.startswith((b"II*\x00", b"MM\x00*")):
        return "tiff"
    if head.startswith(b"8BPS"):
        return "psd"
    if len(head) >= 12 and head[4:8] == b"ftyp" and head[8:12] in {b"heic", b"heix", b"hevc", b"mif1", b"msf1", b"avif"}:
        return "heic"
    return "unknown"


def hamming_distance64(hex_a: str, hex_b: str) -> int:
    if not hex_a or not hex_b:
        return 64
    return (int(hex_a, 16) ^ int(hex_b, 16)).bit_count()


def compute_dhash64(pil_img: Any) -> str:
    """Tính dHash 64-bit (gradient ngang 9×8) thuần Pillow."""
    from PIL import Image  # type: ignore

    resample = getattr(getattr(Image, "Resampling", Image), "LANCZOS", 1)
    gray = pil_img.convert("L").resize((9, 8), resample)
    px = gray.load()
    val = 0
    for y in range(8):
        for x in range(8):
            val = (val << 1) | (1 if px[x, y] > px[x + 1, y] else 0)
    return f"{val:016x}"


_COS_32: Optional[List[List[float]]] = None


def _get_dct32_cos() -> List[List[float]]:
    global _COS_32
    if _COS_32 is None:
        table: List[List[float]] = []
        for k in range(8):
            scale = math.sqrt(1.0 / 32.0) if k == 0 else math.sqrt(2.0 / 32.0)
            table.append([scale * math.cos(math.pi * (2 * x + 1) * k / 64.0) for x in range(32)])
        _COS_32 = table
    return _COS_32


def compute_phash64(pil_img: Any) -> str:
    """Tính pHash 64-bit (DCT-2D 32×32 giữ 8×8 tần số thấp) thuần Python/Pillow."""
    from PIL import Image  # type: ignore

    resample = getattr(getattr(Image, "Resampling", Image), "LANCZOS", 1)
    gray = pil_img.convert("L").resize((32, 32), resample)
    px = gray.load()
    cos_t = _get_dct32_cos()

    # Bước 1: DCT theo hàng (32×8)
    row_dct = [[0.0] * 8 for _ in range(32)]
    for y in range(32):
        for u in range(8):
            cu = cos_t[u]
            s = 0.0
            for x in range(32):
                s += px[x, y] * cu[x]
            row_dct[y][u] = s

    # Bước 2: DCT theo cột (8×8)
    low: List[float] = []
    for v in range(8):
        cv = cos_t[v]
        for u in range(8):
            s = 0.0
            for y in range(32):
                s += row_dct[y][u] * cv[y]
            low.append(s)

    ac_sorted = sorted(low[1:])
    med = ac_sorted[len(ac_sorted) // 2]
    val = 0
    for idx, coeff in enumerate(low):
        bit = 0 if idx == 0 else (1 if coeff >= med else 0)
        val = (val << 1) | bit
    return f"{val:016x}"


def _aspect_label(w: int, h: int) -> str:
    if w <= 0 or h <= 0:
        return "khac"
    r = w / float(h)
    for target, lbl in ((16 / 9, "16:9"), (9 / 16, "9:16"), (4 / 3, "4:3"), (3 / 4, "3:4"), (3 / 2, "3:2"), (2 / 3, "2:3"), (1.0, "1:1")):
        if abs(r - target) / target < 0.08:
            return lbl
    return "khac"


def _compute_visual_metrics(pil_img: Any) -> Dict[str, Any]:
    from PIL import ImageStat  # type: ignore

    work = pil_img.convert("RGB")
    work.thumbnail((512, 512))
    gray = work.convert("L")
    st = ImageStat.Stat(gray)
    bright = round(float(st.mean[0]), 2)
    contrast = round(float(st.stddev[0]), 2)

    # Tính phương sai Laplacian trên bản 256px để siêu nhanh mà vẫn chuẩn độ nét
    sharp_im = gray.copy()
    sharp_im.thumbnail((256, 256))
    sw, sh = sharp_im.size
    px = sharp_im.load()
    lap_vals: List[float] = []
    for y in range(1, sh - 1):
        for x in range(1, sw - 1):
            lap = float(px[x, y - 1] + px[x, y + 1] + px[x - 1, y] + px[x + 1, y] - 4 * px[x, y])
            lap_vals.append(lap)
    if lap_vals:
        mean_l = sum(lap_vals) / len(lap_vals)
        lap_var = round(sum((v - mean_l) ** 2 for v in lap_vals) / len(lap_vals), 2)
    else:
        lap_var = 0.0

    hsv = work.convert("HSV")
    sat_pct = round(float(ImageStat.Stat(hsv).mean[1]) / 255.0 * 100.0, 1)

    # Bảng màu chủ đạo (lượng tử bước 32 trên 48×48)
    tiny = work.resize((48, 48))
    counts: collections.Counter[Tuple[int, int, int]] = collections.Counter()
    tpx = tiny.load()
    for y in range(48):
        for x in range(48):
            r, g, b = tpx[x, y]
            counts[((r // 32) * 32 + 16, (g // 32) * 32 + 16, (b // 32) * 32 + 16)] += 1
    total = 48.0 * 48.0
    dom = [
        {"hex": f"#{min(255, r):02x}{min(255, g):02x}{min(255, b):02x}", "pct": round(cnt / total * 100.0, 1)}
        for (r, g, b), cnt in counts.most_common(3)
    ]

    return {
        "sharpness_laplacian": lap_var,
        "brightness_mean": bright,
        "contrast_std": contrast,
        "saturation_pct": sat_pct,
        "dominant_colors": dom,
    }


def _extract_exif(pil_img: Any) -> Dict[str, Any]:
    from PIL import ExifTags  # type: ignore

    meta: Dict[str, Any] = {}
    exif_fn = getattr(pil_img, "getexif", None)
    if not callable(exif_fn):
        return meta
    try:
        exif = exif_fn()
        if not exif:
            return meta
        tag_map = {ExifTags.TAGS.get(k, str(k)): v for k, v in exif.items()}
        for src_k, dst_k in (
            ("Make", "camera_make"),
            ("Model", "camera_model"),
            ("DateTimeOriginal", "created"),
            ("DateTime", "modified"),
            ("Software", "software"),
            ("Artist", "author"),
            ("ImageDescription", "description"),
        ):
            if tag_map.get(src_k):
                meta[dst_k] = str(tag_map[src_k]).strip()[:200]
        if "GPSInfo" in tag_map and tag_map["GPSInfo"]:
            meta["has_gps"] = True
    except Exception:
        pass
    return meta


def analyze_image_file(
    image_path: Path,
    *,
    enable_vision_llm: bool = False,
    vision_client: Optional[VisionLLMClient] = None,
) -> ImageAnalysisResult:
    """Phân tích toàn diện 1 tệp ảnh cục bộ."""
    from PIL import Image  # type: ignore

    p = Path(image_path).resolve()
    ext = p.suffix.lower()
    if not p.is_file():
        return ImageAnalysisResult(source_path=str(p), name=p.name, status="missing", ext=ext, flags=["khong_ton_tai"])

    size = p.stat().st_size
    sha = _sha256(p)
    magic = detect_image_magic(p)
    if size == 0:
        return ImageAnalysisResult(source_path=str(p), name=p.name, status="empty", ext=ext, magic_format=magic, sha256=sha, flags=["tep_rong"])

    flags: List[str] = []
    try:
        with Image.open(p) as img:
            img.load()
            w, h = img.size
            exif = _extract_exif(img)
            metrics = _compute_visual_metrics(img)
            dhash = compute_dhash64(img)
            phash = compute_phash64(img)
    except Exception as exc:
        return ImageAnalysisResult(
            source_path=str(p),
            name=p.name,
            status="corrupt",
            ext=ext,
            magic_format=magic,
            size_bytes=size,
            sha256=sha,
            flags=["anh_hong"],
            semantic_summary=str(exc),
        )

    hw_prob = estimate_handwriting_probability(p)
    aspect = _aspect_label(w, h)

    if exif.get("has_gps"):
        flags.append("co_gps_exif")
    if metrics["sharpness_laplacian"] < 35.0 and metrics["contrast_std"] >= 10.0:
        flags.append("anh_mo")
    if metrics["brightness_mean"] < 35.0:
        flags.append("anh_qua_toi")
    elif metrics["brightness_mean"] > 240.0 and metrics["contrast_std"] < 20.0:
        flags.append("anh_chay_sang")
    if min(w, h) < 480:
        flags.append("anh_thap_phan_giai")

    # Phân loại vai trò hình ảnh thông minh
    low_name = p.name.lower()
    if hw_prob >= 0.65:
        role = "vo_viet_tay_htr"
        flags.append("goi_y_htr")
    elif exif.get("camera_make") or exif.get("camera_model"):
        role = "anh_chup_camera"
    elif any(k in low_name for k in ("screenshot", "man hinh", "capture")):
        role = "anh_man_hinh"
    elif aspect in {"16:9", "4:3"} and metrics["contrast_std"] >= 18.0:
        role = "slide_bai_giang"
    elif h > w and metrics["saturation_pct"] < 25.0:
        role = "tai_lieu_in_ocr"
        flags.append("goi_y_ocr")
    else:
        role = "anh_tai_lieu"

    semantic_summary = ""
    extracted_text = ""
    tags: List[str] = [role]

    if enable_vision_llm:
        vclient = vision_client or VisionLLMClient()
        vres = vclient.analyze_image(p, prompt=PROMPT_ANALYZE_IMAGE)
        if vres.get("ok") and vres.get("text"):
            raw = str(vres["text"])
            m_j = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", raw, re.S)
            try:
                parsed = json.loads(m_j.group(1) if m_j else raw)
                semantic_summary = str(parsed.get("summary") or "")
                extracted_text = str(parsed.get("extracted_text") or "")
                tags.extend(str(t) for t in (parsed.get("tags") or []) if t)
                flags.append("da_phan_tich_vision_llm")
            except Exception:
                semantic_summary = raw[:600]

    return ImageAnalysisResult(
        source_path=str(p),
        name=p.name,
        status="ok",
        ext=ext,
        magic_format=magic,
        size_bytes=size,
        sha256=sha,
        width=w,
        height=h,
        megapixels=round((w * h) / 1_000_000.0, 3),
        aspect_label=aspect,
        sharpness_laplacian=metrics["sharpness_laplacian"],
        brightness_mean=metrics["brightness_mean"],
        contrast_std=metrics["contrast_std"],
        saturation_pct=metrics["saturation_pct"],
        dominant_colors=metrics["dominant_colors"],
        dhash=dhash,
        phash=phash,
        handwriting_probability=hw_prob,
        role=role,
        exif=exif,
        semantic_summary=semantic_summary,
        extracted_text=extracted_text,
        tags=sorted(set(tags)),
        flags=list(dict.fromkeys(flags)),
    )


def find_visual_duplicates(
    records: Sequence[ImageAnalysisResult],
    *,
    max_hamming: int = 6,
) -> Dict[str, Any]:
    """Phát hiện ảnh trùng tuyệt đối (SHA-256) và gần trùng trực quan (`dHash`/`pHash`) bằng Union-Find."""
    by_sha: Dict[str, List[ImageAnalysisResult]] = collections.defaultdict(list)
    valid = [r for r in records if r.status == "ok"]
    for r in valid:
        if r.sha256:
            by_sha[r.sha256].append(r)

    exact_groups: List[Dict[str, Any]] = []
    exact_dups: set[str] = set()
    for sha, grp in by_sha.items():
        if len(grp) > 1:
            ordered = sorted(grp, key=lambda x: (x.width * x.height, x.sharpness_laplacian), reverse=True)
            exact_groups.append({"sha256": sha, "keep": ordered[0].source_path, "duplicates": [g.source_path for g in ordered[1:]]})
            for g in ordered[1:]:
                exact_dups.add(g.source_path)

    pool = [r for r in valid if r.source_path not in exact_dups and r.dhash and r.phash]
    n = len(pool)
    parent = list(range(n))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i in range(n):
        for j in range(i + 1, n):
            d_dist = hamming_distance64(pool[i].dhash, pool[j].dhash)
            p_dist = hamming_distance64(pool[i].phash, pool[j].phash)
            if min(d_dist, p_dist) <= max_hamming and max(d_dist, p_dist) <= max_hamming + 4:
                ri, rj = find(i), find(j)
                if ri != rj:
                    parent[rj] = ri

    clusters: Dict[int, List[ImageAnalysisResult]] = collections.defaultdict(list)
    for idx in range(n):
        clusters[find(idx)].append(pool[idx])

    visual_groups: List[Dict[str, Any]] = []
    for grp in clusters.values():
        if len(grp) > 1:
            ordered = sorted(grp, key=lambda x: (x.width * x.height, x.sharpness_laplacian), reverse=True)
            visual_groups.append({"keep": ordered[0].source_path, "duplicates": [g.source_path for g in ordered[1:]]})

    return {
        "total_images": len(records),
        "exact_duplicate_groups": exact_groups,
        "visual_duplicate_groups": visual_groups,
    }


def images_report_to_document(
    records: Sequence[ImageAnalysisResult],
    *,
    title: str = "Báo cáo Phân tích Hình ảnh — KAS Digitizer Studio",
    embed_thumbnails: bool = True,
) -> CanonicalDocument:
    """Chuyển kết quả phân tích lô ảnh sang `CanonicalDocument` kèm bảng tổng hợp & hình ảnh minh họa."""
    dups = find_visual_duplicates(records)
    blocks: List[DocBlock] = [
        DocBlock(
            block_type=BlockType.HEADING_1,
            text="Tổng quan Kho Hình ảnh",
        ),
        DocBlock(
            block_type=BlockType.CALLOUT,
            callout_kind="note",
            text=(
                f"Tổng số ảnh: {len(records)} · "
                f"Nhóm trùng tuyệt đối (SHA-256): {len(dups['exact_duplicate_groups'])} · "
                f"Nhóm gần trùng trực quan (pHash/dHash): {len(dups['visual_duplicate_groups'])}"
            ),
        ),
    ]

    rows: List[List[str]] = [["Tên tệp", "Kích thước", "Vai trò", "Độ nét", "XS viết tay", "Cảnh báo"]]
    for r in records:
        rows.append(
            [
                r.name,
                f"{r.width}×{r.height} ({r.aspect_label})",
                r.role,
                f"{r.sharpness_laplacian:.1f}",
                f"{int(r.handwriting_probability * 100)}%",
                ", ".join(r.flags) if r.flags else "Đạt chuẩn",
            ]
        )
    blocks.append(
        DocBlock(
            block_type=BlockType.TABLE,
            table_data=TableData(table_id="img_summary_tbl", rows=rows, caption="Bảng 1. Thống kê chất lượng và vai trò hình ảnh"),
        )
    )

    if embed_thumbnails:
        blocks.append(DocBlock(block_type=BlockType.HEADING_1, text="Chi tiết Từng Hình ảnh"))
        for idx, r in enumerate(records, 1):
            blocks.append(DocBlock(block_type=BlockType.HEADING_2, text=f"{idx}. {r.name}"))
            if r.status == "ok":
                blocks.append(
                    DocBlock(
                        block_type=BlockType.MEDIA,
                        media_asset=MediaAsset(
                            asset_id=f"img_rep_{idx}",
                            kind="figure",
                            image_path=r.source_path,
                            width_px=r.width,
                            height_px=r.height,
                            caption=f"{r.name} — {r.role} ({r.width}×{r.height})",
                        ),
                    )
                )
            if r.semantic_summary:
                blocks.append(DocBlock(block_type=BlockType.PARAGRAPH, text=r.semantic_summary))
            if r.extracted_text:
                blocks.append(DocBlock(block_type=BlockType.BLOCKQUOTE, text=r.extracted_text, italic=True))

    return CanonicalDocument(
        metadata=DocumentMetadata(title=title, source_type="image_analysis_report", pipeline_used="media:image_analyzer"),
        blocks=blocks,
    )

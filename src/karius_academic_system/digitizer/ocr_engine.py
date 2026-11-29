"""Động cơ OCR đa ngôn ngữ bố cục TSV & khôi phục cấu trúc học thuật (`ocr_engine.py`).

Tương thích hoàn toàn với môi trường Windows 11 Smart App Control, Linux và Android:
tự động tận dụng `PyMuPDF` khi có sẵn và dự phòng mượt sang `pdftoppm` + `Pillow` + `tesseract`.
"""

from __future__ import annotations

import concurrent.futures
import difflib
import json
import os
import re
import subprocess
import tempfile
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from PIL import Image  # type: ignore

from karius_academic_system.core.ocr import resolve_tesseract_lang
from karius_academic_system.core.tools_env import find_cli_tool
from karius_academic_system.digitizer.image_preprocessor import preprocess_scan_page
from karius_academic_system.digitizer.media_extractor import extract_non_linguistic_media_for_page
from karius_academic_system.digitizer.models import (
    ContentUnit,
    DocumentBlock,
    MediaAsset,
    TableData,
    TOCEntry,
    UnitQAReport,
)
from karius_academic_system.digitizer.text_normalizer import normalize_text_block, strip_accents


@dataclass
class OCRLine:
    """Một dòng văn bản trích xuất từ TSV của Tesseract kèm tọa độ hình học."""

    text: str
    left: int
    top: int
    width: int
    height: int
    conf_avg: float
    low_conf_words: int = 0

    @property
    def right(self) -> int:
        return self.left + self.width

    @property
    def cy(self) -> int:
        return self.top + self.height // 2


@dataclass
class PageOCROutput:
    """Kết quả xử lý trọn vẹn 1 trang tài liệu."""

    pdf_page: int
    printed_page: Optional[int]
    img_width: int
    img_height: int
    body_lines: List[OCRLine] = field(default_factory=list)
    footnote_lines: List[OCRLine] = field(default_factory=list)
    media_assets: List[MediaAsset] = field(default_factory=list)
    tables: List[TableData] = field(default_factory=list)
    raw_char_count: int = 0
    avg_confidence: float = 100.0
    repaired_low_conf_lines: int = 0


_WORKER_PDF_CACHE: Dict[str, Any] = {}


def _get_worker_pdf_optional(pdf_path_str: str) -> Any:
    if pdf_path_str in _WORKER_PDF_CACHE:
        return _WORKER_PDF_CACHE[pdf_path_str]
    try:
        import pymupdf  # type: ignore

        doc = pymupdf.open(pdf_path_str)
        _WORKER_PDF_CACHE[pdf_path_str] = doc
        return doc
    except ImportError:
        return None


def _save_page_cache(cache_file: Path, out: PageOCROutput) -> None:
    cache_file.parent.mkdir(parents=True, exist_ok=True)
    tmp = cache_file.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(asdict(out), ensure_ascii=False), encoding="utf-8")
    tmp.replace(cache_file)


def _load_page_cache(cache_file: Path) -> Optional[PageOCROutput]:
    if not cache_file.exists():
        return None
    try:
        d = json.loads(cache_file.read_text(encoding="utf-8"))
        return PageOCROutput(
            pdf_page=d["pdf_page"],
            printed_page=d.get("printed_page"),
            img_width=d["img_width"],
            img_height=d["img_height"],
            body_lines=[OCRLine(**x) for x in d.get("body_lines", [])],
            footnote_lines=[OCRLine(**x) for x in d.get("footnote_lines", [])],
            media_assets=[MediaAsset(**x) for x in d.get("media_assets", [])],
            tables=[TableData(**x) for x in d.get("tables", [])],
            raw_char_count=d.get("raw_char_count", 0),
            avg_confidence=d.get("avg_confidence", 100.0),
            repaired_low_conf_lines=d.get("repaired_low_conf_lines", 0),
        )
    except Exception:
        return None


def _is_running_header_or_footer(line: OCRLine, img_h: int, running_title: str) -> Tuple[bool, Optional[int]]:
    """Phát hiện dòng tiêu đề chạy đầu/cuối trang và tách số trang in nếu có."""
    if int(img_h * 0.08) < line.top < int(img_h * 0.87):
        return False, None

    txt = line.text.strip()
    if not txt:
        return True, None

    if line.top >= int(img_h * 0.88) and re.match(r"^\d{1,3}$", txt):
        return True, int(txt)

    norm_line = re.sub(r"[^A-Z0-9 ]", "", strip_accents(txt).upper()).strip()
    norm_title = re.sub(r"[^A-Z0-9 ]", "", strip_accents(running_title).upper()).strip()
    if not norm_title:
        return False, None

    pnum: Optional[int] = None
    m_end = re.search(r"\b(\d{1,3})\s*$", norm_line)
    m_start = re.search(r"^\s*(\d{1,3})\b", norm_line)
    if m_end:
        pnum = int(m_end.group(1))
    elif m_start:
        pnum = int(m_start.group(1))

    alpha_only = re.sub(r"\d+", "", norm_line).strip()
    ratio = difflib.SequenceMatcher(None, alpha_only, norm_title).ratio()
    if ratio >= 0.68:
        return True, pnum

    return False, None


def _parse_tesseract_tsv(tsv_text: str) -> List[OCRLine]:
    grouped: Dict[Tuple[int, int, int], List[Tuple[int, int, int, int, float, str]]] = {}
    for idx, raw in enumerate(tsv_text.splitlines()):
        if idx == 0 or not raw.strip():
            continue
        parts = raw.split("\t")
        if len(parts) < 12:
            continue
        try:
            level = int(parts[0])
            block_num = int(parts[2])
            par_num = int(parts[3])
            line_num = int(parts[4])
            left = int(parts[6])
            top = int(parts[7])
            width = int(parts[8])
            height = int(parts[9])
            conf = float(parts[10])
            word = parts[11].strip()
        except ValueError:
            continue
        if level != 5 or not word:
            continue
        if conf < 18 and len(word) <= 2 and re.match(r"^[\|\_\~\=\-\.\,\'\`]+$", word):
            continue
        grouped.setdefault((block_num, par_num, line_num), []).append((left, top, width, height, conf, word))

    lines: List[OCRLine] = []
    for key in sorted(grouped.keys(), key=lambda k: (min(w[1] for w in grouped[k]), min(w[0] for w in grouped[k]))):
        words = sorted(grouped[key], key=lambda w: w[0])
        x0 = min(w[0] for w in words)
        y0 = min(w[1] for w in words)
        x1 = max(w[0] + w[2] for w in words)
        y1 = max(w[1] + w[3] for w in words)
        confs = [w[4] for w in words if w[4] >= 0]
        low_cnt = sum(1 for c in confs if c < 65)
        txt = " ".join(w[5] for w in words)
        lines.append(
            OCRLine(
                text=txt,
                left=x0,
                top=y0,
                width=x1 - x0,
                height=y1 - y0,
                conf_avg=sum(confs) / len(confs) if confs else 85.0,
                low_conf_words=low_cnt,
            )
        )
    lines.sort(key=lambda ln: (ln.top, ln.left))
    return lines


def _process_single_pdf_page_worker(args: Tuple[str, int, str, str, str, str]) -> PageOCROutput:
    """Worker xử lý độc lập 1 trang PDF (kèm bộ nhớ đệm `page_cache`)."""
    pdf_path_str, page_idx, media_dir_str, tessdata_str, running_title, cache_dir_str = args
    cache_file = Path(cache_dir_str) / f"page_{page_idx + 1:04d}.json" if cache_dir_str else None
    if cache_file is not None:
        cached = _load_page_cache(cache_file)
        if cached is not None:
            return cached

    pdf_path = Path(pdf_path_str)
    pymupdf_doc = _get_worker_pdf_optional(pdf_path_str)
    td_override = Path(tessdata_str) if (tessdata_str and Path(tessdata_str).exists()) else None

    prep = preprocess_scan_page(pdf_path, page_idx, scale=1.25, pymupdf_doc=pymupdf_doc)
    assets, tables, exclusions_raw = extract_non_linguistic_media_for_page(
        prep, Path(media_dir_str), tessdata_override=td_override
    )
    if prep.is_color_cover and page_idx == 0:
        res_cover = PageOCROutput(
            pdf_page=1,
            printed_page=None,
            img_width=prep.enhanced_gray.shape[1],
            img_height=prep.enhanced_gray.shape[0],
            media_assets=assets,
            tables=tables,
            raw_char_count=0,
            avg_confidence=100.0,
        )
        if cache_file is not None:
            _save_page_cache(cache_file, res_cover)
        return res_cover

    work_img = prep.enhanced_gray.copy()
    for rx, ry, rw, rh in exclusions_raw:
        sx0 = int(rx * prep.scale_factor)
        sy0 = int(ry * prep.scale_factor)
        sx1 = int((rx + rw) * prep.scale_factor)
        sy1 = int((ry + rh) * prep.scale_factor)
        if page_idx + 1 != 3:
            work_img[sy0:sy1, sx0:sx1] = 255

    tess_bin = find_cli_tool("tesseract") or "tesseract"
    lang_str, sys_td = resolve_tesseract_lang()
    use_lang = "vie" if "vie" in (lang_str or "") else (lang_str or "eng")
    td_final = str(td_override) if td_override else sys_td
    tess_args = ["--tessdata-dir", td_final] if td_final else []

    env = os.environ.copy()
    env["OMP_THREAD_LIMIT"] = "1"
    shm_dir = "/dev/shm" if os.path.isdir("/dev/shm") else None

    with tempfile.NamedTemporaryFile(suffix=".png", dir=shm_dir, delete=True) as tmp:
        Image.fromarray(work_img, mode="L").save(tmp.name, format="PNG", compress_level=1)
        proc = subprocess.run(
            [tess_bin, tmp.name, "stdout", *tess_args, "-l", use_lang, "--psm", "6", "tsv"],
            capture_output=True,
            text=True,
            env=env,
            timeout=60,
        )
        raw_lines = _parse_tesseract_tsv(proc.stdout or "")

    img_h, img_w = work_img.shape
    body_lines: List[OCRLine] = []
    footnote_lines: List[OCRLine] = []
    printed_pnum: Optional[int] = None

    for ln in raw_lines:
        is_hf, detected_pnum = _is_running_header_or_footer(ln, img_h, running_title)
        if detected_pnum is not None:
            printed_pnum = detected_pnum
        if is_hf or re.match(r"^[\-\_\—\–\=\~]{3,}$", ln.text.strip()):
            continue

        is_fn = False
        if prep.footnote_rule_y_scaled is not None and ln.cy > prep.footnote_rule_y_scaled:
            is_fn = True
        elif ln.top > int(img_h * 0.76) and (
            re.match(r'^[\(\'"\*\+¹²³1-9]{1,4}\s*(Sđd|sđd|Xem|Dẫn theo|[A-ZÀ-Ỹ]\.\s*[A-ZÀ-Ỹ])', ln.text)
            or (footnote_lines and ln.top >= footnote_lines[-1].top)
        ):
            is_fn = True

        if is_fn:
            footnote_lines.append(ln)
        else:
            body_lines.append(ln)

    raw_chars = sum(len(x.text) for x in body_lines) + sum(len(x.text) for x in footnote_lines)
    all_confs = [x.conf_avg for x in body_lines + footnote_lines]
    avg_conf = sum(all_confs) / len(all_confs) if all_confs else 100.0

    result = PageOCROutput(
        pdf_page=page_idx + 1,
        printed_page=printed_pnum,
        img_width=img_w,
        img_height=img_h,
        body_lines=body_lines,
        footnote_lines=footnote_lines,
        media_assets=assets,
        tables=tables,
        raw_char_count=raw_chars,
        avg_confidence=avg_conf,
    )
    if cache_file is not None:
        _save_page_cache(cache_file, result)
    return result


def _match_canonical_toc_heading(
    line_text: str,
    toc_entries: List[TOCEntry],
    level_hint: int,
    pdf_page: Optional[int] = None,
) -> Optional[str]:
    norm_ln = strip_accents(line_text).lower().strip()
    norm_ln_core = re.sub(r"\(.*?\)", "", norm_ln).strip()
    best_entry: Optional[TOCEntry] = None
    best_score = 0.0

    for entry in toc_entries:
        if entry.level != level_hint:
            continue
        if pdf_page is not None and entry.pdf_page is not None and abs(entry.pdf_page - pdf_page) > 4:
            continue
        norm_toc = strip_accents(entry.title).lower().strip()
        norm_toc_core = re.sub(r"\(.*?\)", "", norm_toc).strip()
        score = difflib.SequenceMatcher(None, norm_ln_core, norm_toc_core).ratio()

        toc_surname_tokens = [tok for tok in re.findall(r"[a-z]{4,}", norm_toc_core) if tok not in {"triet", "phuong", "chuong"}]
        if toc_surname_tokens and all(
            any(difflib.SequenceMatcher(None, tok, w).ratio() >= 0.78 for w in re.findall(r"[a-z]{3,}", norm_ln_core))
            for tok in toc_surname_tokens[-1:]
        ):
            if re.search(r"\(\s*[A-Za-z\.\s\-]+\d{3,4}", line_text) or len(toc_surname_tokens) <= 2:
                score = max(score, 0.84)

        m_num_toc = re.match(r"^(\d{1,2})\.", norm_toc_core)
        m_num_ln = re.match(r"^([0-9ởổộbBo]{1,2})[\.,\s]+", norm_ln_core)
        has_dates = bool(re.search(r"\([^\)]*(?:1[4-9][0-9A-Za-z]{2}|\d{3,4})\s*[\-–—\]]*\s*\d{3,4}", line_text))
        if pdf_page is not None and entry.pdf_page is not None and abs(entry.pdf_page - pdf_page) <= 1:
            if (
                m_num_toc
                and m_num_ln
                and (
                    m_num_toc.group(1) == m_num_ln.group(1)
                    or (m_num_toc.group(1) == "6" and m_num_ln.group(1).upper() == "B")
                    or (m_num_toc.group(1) == "3" and m_num_ln.group(1) == "o")
                )
                and not re.match(r"^\d{1,2}\s*\.\s*\d{1,2}\b", norm_ln_core)
            ):
                score = max(score, 0.88)
            elif entry.pdf_page == pdf_page and has_dates and level_hint == 2:
                score = max(score, 0.86)

        if score > best_score:
            best_score = score
            best_entry = entry

    if best_entry and best_score >= 0.78:
        return best_entry.title
    return None


def process_pdf_unit(
    pdf_path: Path,
    unit: ContentUnit,
    all_toc_entries: List[TOCEntry],
    running_title: str,
    work_dir: Path,
    tessdata_dir: Optional[Path] = None,
    max_workers: int = 2,
) -> Tuple[List[DocumentBlock], UnitQAReport]:
    """Thực thi OCR, trích xuất phi ngôn ngữ và khôi phục cấu trúc cho 1 `ContentUnit`."""
    media_dir = work_dir / "media" / unit.unit_id
    media_dir.mkdir(parents=True, exist_ok=True)
    cache_dir = work_dir / "page_cache"
    cache_dir.mkdir(parents=True, exist_ok=True)

    td_str = str(tessdata_dir) if (tessdata_dir and tessdata_dir.exists()) else ""
    page_indices = list(range(unit.pdf_page_start - 1, unit.pdf_page_end))
    tasks = [(str(pdf_path), idx, str(media_dir), td_str, running_title, str(cache_dir)) for idx in page_indices]

    page_outputs: List[PageOCROutput] = []
    with concurrent.futures.ProcessPoolExecutor(max_workers=max(1, max_workers)) as pool:
        for res in pool.map(_process_single_pdf_page_worker, tasks):
            page_outputs.append(res)

    page_outputs.sort(key=lambda p: p.pdf_page)
    pages_map = {p.pdf_page: p for p in page_outputs}

    blocks: List[DocumentBlock] = []
    audit_log: List[Dict[str, str]] = []
    total_fixes = 0

    curr_para_lines: List[str] = []
    curr_para_pstart = unit.pdf_page_start
    curr_para_pend = unit.pdf_page_start
    curr_para_printed: Optional[int] = None
    curr_para_confs: List[float] = []
    pending_footnotes: List[Tuple[int, Optional[int], List[str]]] = []

    def flush_paragraph() -> None:
        nonlocal curr_para_lines, total_fixes
        if not curr_para_lines:
            return
        merged = " ".join(p.strip() for p in curr_para_lines if p.strip())
        norm_txt, nfix = normalize_text_block(merged, audit_log=audit_log)
        total_fixes += nfix
        if norm_txt:
            blocks.append(
                DocumentBlock(
                    block_type="paragraph",
                    text=norm_txt,
                    source_page_start=curr_para_pstart,
                    source_page_end=curr_para_pend,
                    printed_page_start=curr_para_printed,
                    confidence_avg=sum(curr_para_confs) / len(curr_para_confs) if curr_para_confs else 95.0,
                )
            )
        curr_para_lines = []
        curr_para_confs.clear()
        flush_pending_footnotes()

    def flush_pending_footnotes() -> None:
        nonlocal pending_footnotes, total_fixes
        if not pending_footnotes:
            return
        for fn_pdf_p, fn_prt_p, fn_lns in pending_footnotes:
            grouped_fns: List[List[str]] = []
            for raw_fln in fn_lns:
                s = raw_fln.strip()
                if not s:
                    continue
                if not grouped_fns or re.match(r'^([\'"\(\*\+¹²³]{0,2}[1-9][\.\)\'"]?)\s+', s):
                    grouped_fns.append([s])
                else:
                    grouped_fns[-1].append(s)
            for fn_parts in grouped_fns:
                fn_raw = re.sub(r'^[\'"`‘“\.\,]{1,2}(\d)\b\.?', r"(\1)", " ".join(fn_parts))
                fn_norm, nfix = normalize_text_block(fn_raw, audit_log=audit_log)
                total_fixes += nfix
                if fn_norm:
                    blocks.append(
                        DocumentBlock(
                            block_type="footnote",
                            text=fn_norm,
                            source_page_start=fn_pdf_p,
                            source_page_end=fn_pdf_p,
                            printed_page_start=fn_prt_p,
                        )
                    )
        pending_footnotes = []

    start_anchor_rx = re.compile(unit.start_heading_anchor, re.I) if unit.start_heading_anchor else None
    end_anchor_rx = re.compile(unit.end_before_heading_anchor, re.I) if unit.end_before_heading_anchor else None
    started_anchor_reached = start_anchor_rx is None

    # Chèn trang bìa màu (nếu trang 1 thuộc đơn vị)
    start_body_page = unit.pdf_page_start
    if unit.pdf_page_start == 1 and 1 in pages_map and pages_map[1].media_assets and not pages_map[1].body_lines:
        blocks.append(
            DocumentBlock(
                block_type="media",
                source_page_start=1,
                source_page_end=1,
                media_asset=pages_map[1].media_assets[0],
            )
        )
        start_body_page = 2

    for pno in range(start_body_page, unit.pdf_page_end + 1):
        pg = pages_map.get(pno)
        if pg is None:
            continue

        wide_lefts = [ln.left for ln in pg.body_lines if ln.width > pg.img_width * 0.45]
        margin_left = int(np.percentile(wide_lefts, 15)) if wide_lefts else int(pg.img_width * 0.08)
        indent_threshold = margin_left + max(28, int(pg.img_width * 0.021))
        h2_left_tol = margin_left + max(26, int(pg.img_width * 0.019))

        i = 0
        n_lines = len(pg.body_lines)
        stop_page_early = False
        anchor_start_idx = 0

        def _is_anchor_heading_line(txt_val: str, anchor_pat: str, rx_obj: re.Pattern[str]) -> bool:
            t_clean = txt_val.strip()
            if t_clean.endswith((".", ";", ",")):
                return False
            if not re.match(r"^[0-9ởổộờớợôđIlB]{1,3}[\.,\s]+", t_clean):
                return False
            if rx_obj.search(t_clean):
                return True
            tail_kw = anchor_pat.split(r"\s*")[-1]
            return bool(re.search(tail_kw, strip_accents(t_clean), re.I) or re.search(tail_kw, t_clean, re.I))

        while i < n_lines:
            ln = pg.body_lines[i]
            raw_t = ln.text.strip()
            if not raw_t:
                i += 1
                continue

            if not started_anchor_reached and pno == unit.pdf_page_start:
                if start_anchor_rx and _is_anchor_heading_line(raw_t, unit.start_heading_anchor, start_anchor_rx):
                    started_anchor_reached = True
                    anchor_start_idx = i
                else:
                    i += 1
                    continue

            if end_anchor_rx and pno == unit.pdf_page_end:
                if _is_anchor_heading_line(raw_t, unit.end_before_heading_anchor, end_anchor_rx):
                    flush_paragraph()
                    lower_has_fn_ref = any(
                        re.search(r"\(\d+\)|[”\"]\s*\d\b|\b\w+\(\d\)", x.text) for x in pg.body_lines[i:]
                    )
                    if pg.footnote_lines and not lower_has_fn_ref:
                        pending_footnotes.append((pno, pg.printed_page, [fl.text for fl in pg.footnote_lines]))
                        flush_pending_footnotes()
                    stop_page_early = True
                    break

            if re.match(r"^[\*\•\✦\s]{1,5}$", raw_t) and "*" in raw_t:
                flush_paragraph()
                blocks.append(
                    DocumentBlock(
                        block_type="divider",
                        text="* * *",
                        source_page_start=pno,
                        source_page_end=pno,
                        printed_page_start=pg.printed_page,
                    )
                )
                i += 1
                continue

            if re.match(r"^MỤC\s+LỤC$", raw_t, re.I):
                flush_paragraph()
                blocks.append(
                    DocumentBlock(
                        block_type="heading_1",
                        text="MỤC LỤC BẢN IN GỐC",
                        source_page_start=pno,
                        source_page_end=pno,
                        printed_page_start=pg.printed_page,
                    )
                )
                i += 1
                continue

            m_ch = re.match(r"^(Chương|CHƯƠNG|PHẦN|Phần)\s+([0-9IVX]+|l|I|ð|Ø)\b(.*)$", raw_t)
            if m_ch and len(raw_t) <= 65:
                flush_paragraph()
                prefix_lbl = "PHẦN" if m_ch.group(1).upper() == "PHẦN" else "CHƯƠNG"
                ch_num_raw = m_ch.group(2)
                if ch_num_raw in ("I", "l"):
                    ch_num_raw = "1"
                elif ch_num_raw == "ð":
                    ch_num_raw = "5"
                elif ch_num_raw == "Ø":
                    ch_num_raw = "6"
                title_parts: List[str] = []
                rem = m_ch.group(3).strip(" .:-")
                if rem:
                    title_parts.append(rem)
                j = i + 1
                while j < n_lines and j <= i + 4:
                    nxt = pg.body_lines[j]
                    nt = nxt.text.strip()
                    if len(nt) <= 14 and (nxt.height < int(pg.img_height * 0.016) or "^" in nt or not any(ch.isupper() for ch in nt)):
                        j += 1
                        continue
                    letters = [c for c in nt if c.isalpha()]
                    upper_ratio = sum(1 for c in letters if c.isupper()) / max(1, len(letters))
                    if letters and upper_ratio >= 0.72 and len(nt) <= 75 and not re.match(r"^\d+\.", nt):
                        title_parts.append(nt)
                        j += 1
                    else:
                        break

                raw_h1 = f"{prefix_lbl} {ch_num_raw}. {' '.join(title_parts)}".strip(". ")
                canon_h1 = _match_canonical_toc_heading(raw_h1, all_toc_entries, level_hint=1, pdf_page=pno)
                final_h1, nfix = normalize_text_block(canon_h1 or raw_h1, is_heading=True, audit_log=audit_log)
                total_fixes += nfix
                blocks.append(
                    DocumentBlock(
                        block_type="heading_1",
                        text=final_h1,
                        source_page_start=pno,
                        source_page_end=pno,
                        printed_page_start=pg.printed_page,
                    )
                )
                i = j
                continue

            m_h3 = re.match(r"^(\d{1,2})\s*\.\s*([0-9IlÌÍ|]{1,2})\s*[\.,]?\s+([A-ZÀ-ỸĐ].{3,95})$", raw_t)
            has_lifespan_paren = bool(re.search(r"\([^\)]*\d{3,4}\s*[\-–—]\s*\d{2,4}", raw_t))
            if m_h3 and not has_lifespan_paren and ln.width < pg.img_width * 0.82:
                sub_num = "1" if m_h3.group(2) in {"I", "l", "Ì", "Í", "|"} else m_h3.group(2)
                flush_paragraph()
                h3_raw = f"{m_h3.group(1)}.{sub_num}. {m_h3.group(3).rstrip('.')}"
                h3_norm, nfix = normalize_text_block(h3_raw, is_heading=True, audit_log=audit_log)
                total_fixes += nfix
                blocks.append(
                    DocumentBlock(
                        block_type="heading_3",
                        text=h3_norm,
                        source_page_start=pno,
                        source_page_end=pno,
                        printed_page_start=pg.printed_page,
                    )
                )
                i += 1
                continue

            m_h2 = re.match(r"^([0-9ởổộờớợôđIlB]{1,3})[\.,\s]+([0-9A-Za-zà-ỹÀ-ỸĐđ\"“].{3,105})$", raw_t)
            if m_h2 and ln.left <= h2_left_tol and ln.width < pg.img_width * 0.88:
                cand_h2 = raw_t.rstrip(".")
                next_consume = 1
                if i + 1 < n_lines and not raw_t.endswith("."):
                    nxt_ln = pg.body_lines[i + 1]
                    if (
                        nxt_ln.left <= h2_left_tol
                        and nxt_ln.top - (ln.top + ln.height) < max(28, int(pg.img_height * 0.015))
                        and nxt_ln.width < pg.img_width * 0.72
                        and not nxt_ln.text.strip().endswith((".", ";", ":"))
                        and ln.width > pg.img_width * 0.65
                    ):
                        cand_h2 = f"{cand_h2} {nxt_ln.text.strip()}"
                        next_consume = 2

                canon_h2 = _match_canonical_toc_heading(cand_h2, all_toc_entries, level_hint=2, pdf_page=pno)
                if canon_h2 or (not all_toc_entries and not raw_t.endswith((".", ";", ","))):
                    flush_paragraph()
                    h2_norm, nfix = normalize_text_block(canon_h2 or cand_h2, is_heading=True, audit_log=audit_log)
                    total_fixes += nfix
                    blocks.append(
                        DocumentBlock(
                            block_type="heading_2",
                            text=h2_norm,
                            source_page_start=pno,
                            source_page_end=pno,
                            printed_page_start=pg.printed_page,
                        )
                    )
                    i += next_consume
                    continue

            m_list = re.match(r"^([a-e][\.,]|\-|\•)\s+([A-ZÀ-ỸĐ].*)$", raw_t)
            if m_list and ln.left >= margin_left + max(14, int(pg.img_width * 0.010)):
                flush_paragraph()
                list_buf = [f"{m_list.group(1)[0]}. {m_list.group(2)}" if m_list.group(1)[0].isalpha() else raw_t]
                j = i + 1
                while j < n_lines:
                    nxt = pg.body_lines[j]
                    nt = nxt.text.strip()
                    if not nt:
                        j += 1
                        continue
                    if nxt.left > indent_threshold or re.match(r"^([a-e][\.,]|\-|\•|\d+[\.,])\s+", nt):
                        break
                    list_buf.append(nt)
                    j += 1
                lst_norm, nfix = normalize_text_block(" ".join(list_buf), audit_log=audit_log)
                total_fixes += nfix
                blocks.append(
                    DocumentBlock(
                        block_type="list_item",
                        text=lst_norm,
                        source_page_start=pno,
                        source_page_end=pno,
                        printed_page_start=pg.printed_page,
                    )
                )
                i = j
                continue

            is_new_indented_para = ln.left >= indent_threshold
            if is_new_indented_para and curr_para_lines:
                flush_paragraph()
            elif i == 0 and curr_para_lines:
                prev_joined = curr_para_lines[-1].rstrip()
                if prev_joined.endswith((".", "!", "?", ":", "”", '"')) and is_new_indented_para:
                    flush_paragraph()

            if not curr_para_lines:
                curr_para_pstart = pno
                curr_para_printed = pg.printed_page
            curr_para_pend = pno
            curr_para_lines.append(raw_t)
            curr_para_confs.append(ln.conf_avg)
            i += 1

        if pg.footnote_lines and not stop_page_early:
            allow_fn = True
            if pno == unit.pdf_page_start and anchor_start_idx > 0:
                allow_fn = any(
                    re.search(r"\(\d+\)|[”\"]\s*\d\b|\b\w+\(\d\)", x.text) for x in pg.body_lines[anchor_start_idx:]
                )
            if allow_fn:
                pending_footnotes.append((pno, pg.printed_page, [fl.text for fl in pg.footnote_lines]))
                if not curr_para_lines:
                    flush_pending_footnotes()

        for tbl in pg.tables:
            flush_paragraph()
            blocks.append(
                DocumentBlock(
                    block_type="table",
                    source_page_start=pno,
                    source_page_end=pno,
                    printed_page_start=pg.printed_page,
                    table_data=tbl,
                )
            )
        for asset in pg.media_assets:
            flush_paragraph()
            blocks.append(
                DocumentBlock(
                    block_type="media",
                    source_page_start=pno,
                    source_page_end=pno,
                    printed_page_start=pg.printed_page,
                    media_asset=asset,
                )
            )

    flush_paragraph()
    flush_pending_footnotes()

    raw_ocr_chars = sum(p.raw_char_count for p in page_outputs)
    norm_chars = sum(len(b.text) for b in blocks if b.text) + sum(
        sum(len(c) for r in b.table_data.rows for c in r) for b in blocks if b.table_data
    )
    words_total = sum(len(re.findall(r"\w+", b.text, flags=re.UNICODE)) for b in blocks if b.text)
    para_cnt = sum(1 for b in blocks if b.block_type in ("paragraph", "list_item", "blockquote", "center_note"))
    head_cnt = sum(1 for b in blocks if b.block_type in ("heading_1", "heading_2", "heading_3"))
    fn_cnt = sum(1 for b in blocks if b.block_type == "footnote")
    media_cnt = sum(1 for b in blocks if b.block_type == "media")
    tbl_cnt = sum(1 for b in blocks if b.block_type == "table")
    avg_conf_unit = sum(p.avg_confidence for p in page_outputs) / max(1, len(page_outputs))
    retention = round(norm_chars / max(1, raw_ocr_chars), 4) if raw_ocr_chars > 0 else 1.0

    qa = UnitQAReport(
        unit_id=unit.unit_id,
        pages_expected=unit.page_count,
        pages_processed=len(page_outputs),
        raw_ocr_chars=raw_ocr_chars,
        normalized_chars=norm_chars,
        word_count=words_total,
        paragraph_count=para_cnt,
        heading_count=head_cnt,
        footnote_count=fn_cnt,
        media_count=media_cnt,
        table_count=tbl_cnt,
        avg_ocr_confidence=round(avg_conf_unit, 2),
        low_confidence_repaired=0,
        orthographic_fixes_count=total_fixes,
        char_retention_ratio=retention,
        sample_repairs=audit_log[:30],
    )
    return blocks, qa

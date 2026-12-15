"""Bộ kiểm toán chất lượng, hậu kiểm lỗi OCR & kiểm định kỹ thuật gói `.docx` (`qa_auditor.py`).

Kiểm định `.docx` bằng thư viện chuẩn (`zipfile` + `xml.etree.ElementTree`) để chạy an toàn
trên mọi nền tảng (Windows 11 Smart App Control, Android).
"""

from __future__ import annotations

import difflib
import re
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Tuple

from karius_academic_system.digitizer.models import ContentUnit, DocumentBlock
from karius_academic_system.digitizer.text_normalizer import strip_accents

EXTRA_ACADEMIC_FIXES: List[Tuple[re.Pattern[str], str]] = [
    (re.compile(r"^\s*[\|\_£]+\s*"), ""),
    (re.compile(r"\bĐẠI\s+GƯƠNG\b"), "ĐẠI CƯƠNG"),
    (re.compile(r"\bĐẠI\s+DƯƠNG\s+LỊCH\s+SỬ\b"), "ĐẠI CƯƠNG LỊCH SỬ"),
    (re.compile(r"\btriểt\b", re.I), "triết"),
    (re.compile(r"\bTriểt\b"), "Triết"),
    (re.compile(r"\btriét\b"), "triết"),
    (re.compile(r"\btrị\s+thức\s+triết\s+học\b"), "tri thức triết học"),
    (re.compile(r"\bkhái\s+niêm\b"), "khái niệm"),
    (re.compile(r"\bKhái\s+niêm\b"), "Khái niệm"),
    (re.compile(r"\bcon\s+ngưởi\b"), "con người"),
    (re.compile(r"\bhiện\s+thưc\b"), "hiện thực"),
    (re.compile(r"\bnhận\s+thưc\b"), "nhận thức"),
    (re.compile(r"\bý\s+thưc\b"), "ý thức"),
    (re.compile(r"\btự\s+ý\s+thưc\b"), "tự ý thức"),
    (re.compile(r"\bthế\s+giơi\b"), "thế giới"),
    (re.compile(r"\bthế\s+giời\b"), "thế giới"),
    (re.compile(r"\bgiới\s+tư\s+nhiên\b"), "giới tự nhiên"),
    (re.compile(r"\bphương\s+phap\b"), "phương pháp"),
    (re.compile(r"\bđối\s+tương\b"), "đối tượng"),
    (re.compile(r"\bmục\s+đích,\s*đổi\s+tượng\b"), "mục đích, đối tượng"),
    (re.compile(r"\bliên\s+hệ\s+trục\s+tiếp\b"), "liên hệ trực tiếp"),
    (re.compile(r"\bkhoa\s+học\s+chỉ\s+phối\b"), "khoa học chi phối"),
    (re.compile(r"\bchân\s+lý\s+phố\s+biến\b"), "chân lý phổ biến"),
    (re.compile(r"\bkhát\s+vọng\s+vẻ\s+sự\b"), "khát vọng về sự"),
    (re.compile(r"\bcơ\s+sở\s+hợp\s+ly\b"), "cơ sở hợp lý"),
    (re.compile(r"\bbắt\s+nguồn\s+tử\s+bể\s+sâu\b"), "bắt nguồn từ bề sâu"),
    (re.compile(r"\bchức\s+năng\s+xa\s+hội\b"), "chức năng xã hội"),
    (re.compile(r"\bđề\s+cầp\s+đến\b"), "đề cập đến"),
    (re.compile(r"\btích\s+hợp\s+vấn\s+hóa\b"), "tích hợp văn hóa"),
    (re.compile(r"\bmột\s+nên\s+văn\s+hóa\b"), "một nền văn hóa"),
    (re.compile(r"\bvấn\s+hóa\s+bao\s+giờ\b"), "văn hóa bao giờ"),
    (re.compile(r"\bgắn\s+liên\s+với\b"), "gắn liền với"),
    (re.compile(r"\bngâu\s+nhiên\s+mả\s+người\s+ta\s+thưởng\s+nói\b"), "ngẫu nhiên mà người ta thường nói"),
    (re.compile(r"\bchất\s+kết\s+kinh\s+từ\s+văn\s+hóa\b"), "chất kết tinh từ văn hóa"),
    (re.compile(r"\bcổ\s+gắng\s+đạt\s+tới\b"), "cố gắng đạt tới"),
    (re.compile(r"\bkhiểm\s+khuyết\b"), "khiếm khuyết"),
    (re.compile(r"\btiễn\s+trình\s+triết\s+học\b"), "tiến trình triết học"),
    (re.compile(r"\bCháng\s+hạn\b"), "Chẳng hạn"),
    (re.compile(r"\bcháng\s+hạn\b"), "chẳng hạn"),
    (re.compile(r"\bnguyên\s+tăc\b"), "nguyên tắc"),
    (re.compile(r"\bchủ\s+nghia\b"), "chủ nghĩa"),
    (re.compile(r"\bChủ\s+nghia\b"), "Chủ nghĩa"),
    (re.compile(r"\bduy\s+vât\b"), "duy vật"),
    (re.compile(r"\bduy\s+tâm\b"), "duy tâm"),
    (re.compile(r"\bsiêu\s+hinh\b"), "siêu hình"),
    (re.compile(r"\bbiện\s+chưng\b"), "biện chứng"),
    (re.compile(r"\bnhân\s+thức\s+luận\b"), "nhận thức luận"),
    (re.compile(r"\bbản\s+thể\s+luân\b"), "bản thể luận"),
    (re.compile(r"\bthần\s+thoai\b"), "thần thoại"),
    (re.compile(r"\bThần\s+thoai\b"), "Thần thoại"),
    (re.compile(r"\bnghệ\s+thuât\b"), "nghệ thuật"),
    (re.compile(r"\bkhoa\s+hoc\b"), "khoa học"),
    (re.compile(r"\bKhoa\s+hoc\b"), "Khoa học"),
    (re.compile(r"\bđạo\s+đưc\b"), "đạo đức"),
    (re.compile(r"\btôn\s+giao\b"), "tôn giáo"),
    (re.compile(r"\blịch\s+sư\b"), "lịch sử"),
    (re.compile(r"\bLịch\s+sư\b"), "Lịch sử"),
    (re.compile(r"\bphát\s+triên\b"), "phát triển"),
    (re.compile(r"\bhoạt\s+đông\b"), "hoạt động"),
    (re.compile(r"\btồn\s+tai\b"), "tồn tại"),
    (re.compile(r"\bTồn\s+tai\b"), "Tồn tại"),
    (re.compile(r"\bthống\s+nhât\b"), "thống nhất"),
    (re.compile(r"\bphổ\s+biên\b"), "phổ biến"),
    (re.compile(r"\bhoài\s+nghỉ\b"), "hoài nghi"),
    (re.compile(r"\bchủ\s+nghĩa\s+hoài\s+nghỉ\b"), "chủ nghĩa hoài nghi"),
    (re.compile(r"\bnghệ\s+thuật\s+sông\b"), "nghệ thuật sống"),
    (re.compile(r"\bmột\s+thể\s+giới\b"), "một thế giới"),
    (re.compile(r"\bphẩn\s+(\d+)\b"), r"phần \1"),
    (re.compile(r"(?:1r|\\r|Ir)[\.,]?\s*(\d+)"), r"tr. \1"),
    (re.compile(r"\bbồi\s+cảnh\b"), "bối cảnh"),
    (re.compile(r"\bchuyển\s+biên\s+triệt\s+để\b"), "chuyển biến triệt để"),
    (re.compile(r"\bcác\s+như\s+cầu\s+triết\s+học\b"), "các nhu cầu triết học"),
    (re.compile(r"\bbầu\s+không\s+khi\s+đạo\s+đức\b"), "bầu không khí đạo đức"),
    (re.compile(r"\(tử\s+năm\b"), "(từ năm"),
    (re.compile(r"\bcơ\s+bán\b"), "cơ bản"),
    (re.compile(r"\btác\s+pham\b"), "tác phẩm"),
    (re.compile(r"\btư\s+tướng\b"), "tư tưởng"),
    (re.compile(r"\bkính\s+viện\b"), "kinh viện"),
]


def audit_and_refine_unit_blocks(
    unit: ContentUnit,
    blocks: List[DocumentBlock],
    *,
    domains: Tuple[str, ...] = ("general_academic_vi", "philosophy_vi"),
    use_legacy_regex: bool = True,
) -> Tuple[List[DocumentBlock], Dict[str, Any]]:
    """Hậu kiểm tiêu đề phân cấp, khử trùng lặp tiêu đề và kiểm chứng chống thiếu hụt ký tự (hỗ trợ AdaptiveDomainLexicon R2)."""
    from karius_academic_system.studio.core.faithful_cleaner import AdaptiveDomainLexicon, clean_text_dual_track

    lex = AdaptiveDomainLexicon(domains=domains)
    expected_h2 = [e for e in unit.toc_entries if e.level == 2]
    found_h2_titles = set()
    deduped_blocks: List[DocumentBlock] = []
    for blk in blocks:
        if blk.block_type == "heading_2":
            key = strip_accents(blk.text).lower().strip()
            if key in found_h2_titles:
                blk.block_type = "paragraph"
            else:
                found_h2_titles.add(key)
        deduped_blocks.append(blk)

    refined: List[DocumentBlock] = []
    recovered_headings: List[str] = []
    extra_fixes = 0

    for b in deduped_blocks:
        if b.text:
            txt, txs = clean_text_dual_track(b.text, lexicon=lex)
            extra_fixes += len(txs)
            if use_legacy_regex:
                for rx, rep in EXTRA_ACADEMIC_FIXES:
                    txt, n = rx.subn(rep, txt)
                    extra_fixes += n
            b.text = txt.strip()

        if b.block_type == "paragraph" and b.text:
            if len(b.text) <= 95 and not b.text.endswith("."):
                promoted = False
                norm_b_full = strip_accents(b.text).lower()
                for entry in expected_h2:
                    norm_entry = strip_accents(entry.title).lower()
                    if any(norm_entry[:18] in fh for fh in found_h2_titles):
                        continue
                    if difflib.SequenceMatcher(None, norm_b_full, norm_entry).ratio() >= 0.78:
                        refined.append(
                            DocumentBlock(
                                block_type="heading_2",
                                text=entry.title,
                                source_page_start=b.source_page_start,
                                source_page_end=b.source_page_end,
                                printed_page_start=entry.printed_page or b.printed_page_start,
                            )
                        )
                        found_h2_titles.add(norm_entry)
                        recovered_headings.append(entry.title)
                        promoted = True
                        break
                if promoted:
                    continue

            split_done = False
            for entry in expected_h2:
                norm_entry = strip_accents(entry.title).lower()
                if any(norm_entry[:18] in fh for fh in found_h2_titles):
                    continue
                core_title = re.sub(r"^\d+\.\s*", "", entry.title).strip()
                norm_b = strip_accents(b.text)
                norm_core = strip_accents(core_title)
                if norm_b.lower().startswith(norm_core.lower()) or re.match(
                    r"^[0-9ởổộIl]{1,2}[\.,]?\s*" + re.escape(norm_core[:14]), norm_b, re.I
                ):
                    min_len = max(6, len(entry.title) - 5)
                    max_len = len(entry.title) + 8
                    m_exact = re.match(r"^.{" + str(min_len) + r"," + str(max_len) + r'}?(?=\s+[A-ZÀ-ỸĐ"“])', b.text)
                    if m_exact:
                        rem_body = b.text[m_exact.end() :].strip()
                        refined.append(
                            DocumentBlock(
                                block_type="heading_2",
                                text=entry.title,
                                source_page_start=b.source_page_start,
                                source_page_end=b.source_page_start,
                                printed_page_start=entry.printed_page or b.printed_page_start,
                            )
                        )
                        if rem_body:
                            b.text = rem_body
                            refined.append(b)
                        found_h2_titles.add(norm_entry)
                        recovered_headings.append(entry.title)
                        split_done = True
                        break
            if split_done:
                continue

        refined.append(b)

    total_norm_chars = sum(len(x.text) for x in refined if x.text)
    if unit.page_count >= 3 and total_norm_chars < unit.page_count * 120:
        raise RuntimeError(
            f"Cảnh báo thiếu hụt ký tự nghiêm trọng ở {unit.unit_id}: chỉ thu được {total_norm_chars} ký tự trên {unit.page_count} trang!"
        )

    summary = {
        "unit_id": unit.unit_id,
        "extra_orthographic_fixes": extra_fixes,
        "recovered_headings": recovered_headings,
        "final_heading_1_count": sum(1 for x in refined if x.block_type == "heading_1"),
        "final_heading_2_count": sum(1 for x in refined if x.block_type == "heading_2"),
        "final_heading_3_count": sum(1 for x in refined if x.block_type == "heading_3"),
        "final_paragraph_count": sum(
            1 for x in refined if x.block_type in ("paragraph", "list_item", "center_note", "blockquote")
        ),
        "final_footnote_count": sum(1 for x in refined if x.block_type == "footnote"),
        "final_media_count": sum(1 for x in refined if x.block_type == "media"),
    }
    return refined, summary


def verify_docx_integrity(docx_path: Path) -> Dict[str, Any]:
    """Kiểm định kỹ thuật tệp Word `.docx` bằng `zipfile` + `ElementTree` thuần Python."""
    if not docx_path.exists():
        return {"docx_exists": False}

    with zipfile.ZipFile(docx_path, "r") as zf:
        names = zf.namelist()
        doc_xml = zf.read("word/document.xml").decode("utf-8")
        styles_xml = zf.read("word/styles.xml").decode("utf-8") if "word/styles.xml" in names else ""
        media_files = [n for n in names if n.startswith("word/media/")]

    root = ET.fromstring(doc_xml.encode("utf-8"))
    para_count = 0
    tbl_count = 0
    total_chars = 0
    for el in root.iter():
        ln = el.tag.rsplit("}", 1)[-1]
        if ln == "p":
            para_count += 1
        elif ln == "tbl":
            tbl_count += 1
        elif ln == "t" and el.text:
            total_chars += len(el.text)

    has_tnr = "Times New Roman" in doc_xml and ("Times New Roman" in styles_xml or not styles_xml)
    has_calibri_leak = "Calibri" in doc_xml
    has_toc_field = 'TOC \\o "1-3"' in doc_xml
    has_spam_watermark = bool(re.search(r"ĐT/Zalo:\s*[\d\.]+|tinyurl\.com/\w+", doc_xml, re.I))

    return {
        "docx_exists": True,
        "file_size_kb": round(docx_path.stat().st_size / 1024.0, 1),
        "times_new_roman_verified": has_tnr and not has_calibri_leak,
        "toc_field_verified": has_toc_field,
        "embedded_media_files": media_files,
        "watermark_free": not has_spam_watermark,
        "paragraph_objects": para_count,
        "table_objects": tbl_count,
        "total_docx_chars": total_chars,
    }

"""Bộ chuẩn hóa ngôn ngữ đa nguồn: OCR, HTR, Gỡ băng ghi âm (ASR) & Tên tệp Chuẩn V6 (`normalizer.py`).

Tích hợp đầy đủ:
- Chuẩn hóa Unicode NFC & loại bỏ ký tự điều khiển / zero-width rác.
- Bảng ánh xạ Adobe Symbol / SymbolMT Private Use Area (`U+F020..U+F0FF`) → Unicode chuẩn (tương thích `textlayer`).
- Khôi phục dấu câu, nối từ bị ngắt gạch ngang cuối dòng (de-hyphenation) an toàn với thuật ngữ.
- Từ điển sửa lỗi chính tả / dấu tiếng Việt theo ngữ cảnh sau OCR, HTR và ASR (hỗ trợ mở rộng động).
- Chế độ làm sạch biên bản gỡ băng ghi âm (khử từ đệm tùy chọn, khử lặp từ, viết hoa đầu câu).
- Chuẩn hóa tên tệp theo quy ước Chuẩn V6 của KAS.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

from karius_academic_system.studio.core.ir import BlockType, CanonicalDocument, DocBlock, InlineRun

# Ánh xạ ký tự Adobe Symbol / SymbolMT PUA (U+F020..U+F0FF) sang Unicode chuẩn
SYMBOL_PUA_MAP: Dict[int, str] = {
    0xF020: " ",
    0xF021: "!",
    0xF022: "∀",
    0xF023: "#",
    0xF024: "∃",
    0xF025: "%",
    0xF026: "&",
    0xF027: "∋",
    0xF028: "(",
    0xF029: ")",
    0xF02A: "∗",
    0xF02B: "+",
    0xF02C: ",",
    0xF02D: "−",
    0xF02E: ".",
    0xF02F: "/",
    0xF03C: "<",
    0xF03D: "=",
    0xF03E: ">",
    0xF040: "≅",
    0xF041: "Α",
    0xF042: "Β",
    0xF043: "Χ",
    0xF044: "Δ",
    0xF045: "Ε",
    0xF046: "Φ",
    0xF047: "Γ",
    0xF048: "Η",
    0xF049: "Ι",
    0xF04B: "Κ",
    0xF04C: "Λ",
    0xF04D: "Μ",
    0xF04E: "Ν",
    0xF04F: "Ο",
    0xF050: "Π",
    0xF051: "Θ",
    0xF052: "Ρ",
    0xF053: "Σ",
    0xF054: "Τ",
    0xF055: "Υ",
    0xF057: "Ω",
    0xF058: "Ξ",
    0xF059: "Ψ",
    0xF05A: "Ζ",
    0xF05C: "∴",
    0xF05E: "⊥",
    0xF061: "α",
    0xF062: "β",
    0xF063: "χ",
    0xF064: "δ",
    0xF065: "ε",
    0xF066: "φ",
    0xF067: "γ",
    0xF068: "η",
    0xF069: "ι",
    0xF06B: "κ",
    0xF06C: "λ",
    0xF06D: "μ",
    0xF06E: "ν",
    0xF06F: "ο",
    0xF070: "π",
    0xF071: "θ",
    0xF072: "ρ",
    0xF073: "σ",
    0xF074: "τ",
    0xF075: "υ",
    0xF077: "ω",
    0xF078: "ξ",
    0xF079: "ψ",
    0xF07A: "ζ",
    0xF0A3: "≤",
    0xF0A5: "∞",
    0xF0AB: "↔",
    0xF0AC: "←",
    0xF0AD: "↑",
    0xF0AE: "→",
    0xF0AF: "↓",
    0xF0B0: "°",
    0xF0B1: "±",
    0xF0B3: "≥",
    0xF0B4: "×",
    0xF0B5: "∝",
    0xF0B6: "∂",
    0xF0B7: "•",
    0xF0B8: "÷",
    0xF0B9: "≠",
    0xF0BA: "≡",
    0xF0BB: "≈",
    0xF0BC: "…",
    0xF0C6: "∅",
    0xF0C7: "∩",
    0xF0C8: "∪",
    0xF0C9: "⊃",
    0xF0CA: "⊇",
    0xF0CC: "⊂",
    0xF0CD: "⊆",
    0xF0CE: "∈",
    0xF0CF: "∉",
    0xF0D1: "∇",
    0xF0D6: "√",
    0xF0D9: "∧",
    0xF0DA: "∨",
    0xF0DB: "⇔",
    0xF0DC: "⇐",
    0xF0DE: "⇒",
    0xF0E5: "∑",
    0xF0F2: "∫",
}
_SYMBOL_PUA_TRANS = str.maketrans(SYMBOL_PUA_MAP)

# Từ điển sửa lỗi ngữ cảnh OCR/HTR tiếng Việt học thuật mở rộng
VIETNAMESE_OCR_FIXES: List[Tuple[re.Pattern[str], str]] = [
    (re.compile(r"\bnghiên\s+cửu\b", re.I), "nghiên cứu"),
    (re.compile(r"\bkhảo\s+cửu\b", re.I), "khảo cứu"),
    (re.compile(r"\btriểt\s+học\b", re.I), "triết học"),
    (re.compile(r"\btriét\s+học\b", re.I), "triết học"),
    (re.compile(r"\btriết\s+hoc\b", re.I), "triết học"),
    (re.compile(r"\bvấn\s+để\b"), "vấn đề"),
    (re.compile(r"\bVấn\s+để\b"), "Vấn đề"),
    (re.compile(r"\bvấn\s+dé\b", re.I), "vấn đề"),
    (re.compile(r"\btỉnh\s+thần\b"), "tinh thần"),
    (re.compile(r"\bTỉnh\s+thần\b"), "Tinh thần"),
    (re.compile(r"\btinh\s+than\b"), "tinh thần"),
    (re.compile(r"\bđiểm\s+đặc\s+thủ\b"), "điểm đặc thù"),
    (re.compile(r"\blần\s+đâu\s+tiên\b"), "lần đầu tiên"),
    (re.compile(r"\bLần\s+đâu\s+tiên\b"), "Lần đầu tiên"),
    (re.compile(r"\btrì\s+thức\b"), "tri thức"),
    (re.compile(r"\bTrì\s+thức\b"), "Tri thức"),
    (re.compile(r"\bthế\s+kỹ\b"), "thế kỷ"),
    (re.compile(r"\bThế\s+kỹ\b"), "Thế kỷ"),
    (re.compile(r"\bthời\s+kỷ\b"), "thời kỳ"),
    (re.compile(r"\bThời\s+kỷ\b"), "Thời kỳ"),
    (re.compile(r"\bbất\s+kỷ\b"), "bất kỳ"),
    (re.compile(r"\bcổ\s+dại\b"), "cổ đại"),
    (re.compile(r"\bhiện\s+dại\b"), "hiện đại"),
    (re.compile(r"\bcận\s+dai\b"), "cận đại"),
    (re.compile(r"\bthời\s+dại\b"), "thời đại"),
    (re.compile(r"\bChâu\s+Au\b"), "Châu Âu"),
    (re.compile(r"\bchâu\s+Au\b"), "châu Âu"),
    (re.compile(r"\bTây\s+Au\b"), "Tây Âu"),
    (re.compile(r"\bHy\s+Lap\b"), "Hy Lạp"),
    (re.compile(r"\bPhuc\s+hưng\b"), "Phục hưng"),
    (re.compile(r"\bPhục\s+hung\b"), "Phục hưng"),
    (re.compile(r"\bcông\s+bổ\b"), "công bố"),
    (re.compile(r"\bthậm\s+chỉ\b"), "thậm chí"),
    (re.compile(r"\bThậm\s+chỉ\b"), "Thậm chí"),
    (re.compile(r"\bcũng\s+nhử\b"), "cũng như"),
    (re.compile(r"\bnhư\s+lả\b"), "như là"),
    (re.compile(r"\bkhông\s+thể\s+nảo\b"), "không thể nào"),
    (re.compile(r"\bcon\s+ngưởi\b"), "con người"),
    (re.compile(r"\bCon\s+ngưởi\b"), "Con người"),
    (re.compile(r"\bnhân\s+loai\b"), "nhân loại"),
    (re.compile(r"\bthế\s+giời\b"), "thế giới"),
    (re.compile(r"\bxã\s+hôi\b"), "xã hội"),
    (re.compile(r"\btôn\s+giảo\b"), "tôn giáo"),
    (re.compile(r"\blịch\s+sữ\b"), "lịch sử"),
    (re.compile(r"\bLịch\s+sữ\b"), "Lịch sử"),
    (re.compile(r"\bhệ\s+thổng\b"), "hệ thống"),
    (re.compile(r"\bHệ\s+thổng\b"), "Hệ thống"),
    (re.compile(r"\btài\s+liêu\b"), "tài liệu"),
    (re.compile(r"\bTài\s+liêu\b"), "Tài liệu"),
    (re.compile(r"\bngôn\s+ngử\b"), "ngôn ngữ"),
    (re.compile(r"\bNgôn\s+ngử\b"), "Ngôn ngữ"),
    (re.compile(r"\bphương\s+phảp\b"), "phương pháp"),
    (re.compile(r"\bkhoa\s+hoc\b"), "khoa học"),
    (re.compile(r"\bgiáo\s+duc\b"), "giáo dục"),
    (re.compile(r"\bGiáo\s+duc\b"), "Giáo dục"),
    (re.compile(r"\bphát\s+triển\s+bến\s+vững\b"), "phát triển bền vững"),
    (re.compile(r"\bSđd[\.,]{1,2}\s*"), "Sđd., "),
    (re.compile(r"\bsđd[\.,]{1,2}\s*"), "Sđd., "),
]

_COMMA_NEXT_WORDS = (
    r"đôi khi|nhưng|song|mà|vì|do đó|tuy nhiên|hơn nữa|mặt khác|đồng thời|"
    r"trong đó|theo đó|tức là|nghĩa là|chẳng hạn|cụ thể là|nhất là|đặc biệt|"
    r"kể cả|bất chấp|cho nên|nhờ đó|với tư cách|ở đây|thậm chí|cũng như|hay|hoặc"
)
_BROKEN_COMMA_RX = re.compile(
    rf"([a-zàáảãạăắằẳẵặâấầẩẫậđèéẻẽẹêếềểễệìíỉĩịòóỏõọôốồổỗộơớờởỡợùúủũụưứừửữựỳýỷỹỵ])\.\s+({_COMMA_NEXT_WORDS})\b"
)
_ASR_FILLER_RX = re.compile(r"(?:^|(?<=\s))(?:ừm+|ờm+|à\s+thì|kiểu\s+như\s+là|uh+|um+)(?=[,\.\s]|$)", re.I)
_STUTTER_RX = re.compile(r"\b(\w{2,})\s+\1\b", re.I | re.UNICODE)
_DEHYPHEN_RX = re.compile(r"([A-Za-zÀ-Ỹà-ỹĐđ]{2,})-\s*\n\s*([a-zà-ỹđ]{2,})")


@dataclass
class NormalizationReport:
    """Thống kê chi tiết quá trình chuẩn hóa dữ liệu văn bản."""

    mode: str = "ocr"
    blocks_processed: int = 0
    total_fixes: int = 0
    pua_chars_fixed: int = 0
    dehyphenations: int = 0
    orthographic_fixes: int = 0
    punctuation_fixes: int = 0
    asr_cleanups: int = 0
    sample_repairs: List[Dict[str, str]] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def strip_accents(text: str) -> str:
    """Khử dấu tiếng Việt về chuỗi ASCII phục vụ so khớp mờ, tạo slug và kiểm toán."""
    nfkd = unicodedata.normalize("NFKD", (text or "").replace("đ", "d").replace("Đ", "D"))
    return "".join(c for c in nfkd if not unicodedata.combining(c))


def map_symbol_pua(text: str) -> Tuple[str, int]:
    """Chuyển đổi ký tự SymbolMT/PUA sang ký tự toán học / Hy Lạp Unicode chuẩn."""
    if not text:
        return "", 0
    count = sum(1 for ch in text if ord(ch) in SYMBOL_PUA_MAP)
    if count == 0:
        return text, 0
    return text.translate(_SYMBOL_PUA_TRANS), count


def dehyphenate_lines(text: str) -> Tuple[str, int]:
    """Nối lại các từ bị ngắt gạch nối cuối dòng khi OCR/PDF wrap."""
    if "-\n" not in text and "- \n" not in text:
        return text, 0
    new_text, n = _DEHYPHEN_RX.subn(r"\1\2", text)
    return new_text, n


def normalize_text(
    text: str,
    *,
    mode: str = "ocr",  # ocr | htr | asr | generic
    is_heading: bool = False,
    remove_asr_fillers: bool = False,
    custom_replacements: Optional[Sequence[Tuple[str, str]]] = None,
    audit_log: Optional[List[Dict[str, str]]] = None,
) -> Tuple[str, Dict[str, int]]:
    """Chuẩn hóa một khối văn bản mà bảo toàn tối đa ngữ nghĩa & ký tự đa ngôn ngữ."""
    stats = {"pua": 0, "dehyphen": 0, "ortho": 0, "punct": 0, "asr": 0, "total": 0}
    if not text:
        return "", stats

    s = unicodedata.normalize("NFC", text)
    # Xoá ký tự điều khiển ẩn / BOM / zero-width
    s = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufeff\u200b-\u200d\u2060]", "", s)

    s, pua_cnt = map_symbol_pua(s)
    stats["pua"] += pua_cnt

    s, deh_cnt = dehyphenate_lines(s)
    stats["dehyphen"] += deh_cnt

    # Chuẩn hóa khoảng trắng nhưng giữ xuống dòng nếu là code/equation (gọi riêng)
    s = re.sub(r"[ \t\r\f\v]+", " ", s)
    s = re.sub(r"\n{3,}", "\n\n", s).strip()

    # Sửa lỗi dấu phẩy bị OCR đọc nhầm thành dấu chấm
    if mode in {"ocr", "htr"} and not is_heading:
        def _comma_repl(m: re.Match[str]) -> str:
            stats["punct"] += 1
            if audit_log is not None and len(audit_log) < 60:
                audit_log.append({"before": m.group(0), "after": f"{m.group(1)}, {m.group(2)}"})
            return f"{m.group(1)}, {m.group(2)}"

        s = _BROKEN_COMMA_RX.sub(_comma_repl, s)

    # Sửa chính tả theo ngữ cảnh tiếng Việt học thuật
    if mode in {"ocr", "htr", "asr", "generic"}:
        for rx, repl in VIETNAMESE_OCR_FIXES:
            new_s, n = rx.subn(repl, s)
            if n > 0:
                if audit_log is not None and len(audit_log) < 60:
                    m_ex = rx.search(s)
                    if m_ex:
                        audit_log.append({"before": m_ex.group(0), "after": repl})
                s = new_s
                stats["ortho"] += n

    # Quy tắc thay thế tùy chỉnh của người dùng / dự án
    if custom_replacements:
        for pat, repl in custom_replacements:
            if not pat:
                continue
            new_s, n = re.subn(pat, repl, s)
            if n > 0:
                if audit_log is not None and len(audit_log) < 60:
                    audit_log.append({"before": pat, "after": repl})
                s = new_s
                stats["ortho"] += n

    # Làm sạch riêng cho bản gỡ băng ghi âm (ASR)
    if mode == "asr":
        if remove_asr_fillers:
            new_s, n = _ASR_FILLER_RX.subn("", s)
            if n > 0:
                s = re.sub(r"\s{2,}", " ", new_s).strip()
                stats["asr"] += n
        # Khử từ bị nói lắp liền nhau ("và và", "thì thì")
        new_s, n_stut = _STUTTER_RX.subn(r"\1", s)
        if n_stut > 0:
            s = new_s
            stats["asr"] += n_stut
        # Viết hoa chữ cái đầu đoạn nói nếu chưa hoa
        if s and s[0].islower():
            s = s[0].upper() + s[1:]
            stats["asr"] += 1

    # Chuẩn hóa khoảng trắng quanh ngoặc và dấu câu
    before_p = s
    s = re.sub(r"\(\s+", "(", s)
    s = re.sub(r"\s+\)", ")", s)
    s = re.sub(r"\s+([,;:\?!])", r"\1", s)
    s = re.sub(r'[”"]\s*\((\d+)\)', r"” (\1)", s)
    s = re.sub(r" {2,}", " ", s).strip()
    if s != before_p:
        stats["punct"] += 1

    s = unicodedata.normalize("NFC", s)
    stats["total"] = stats["pua"] + stats["dehyphen"] + stats["ortho"] + stats["punct"] + stats["asr"]
    return s, stats


def normalize_document(
    doc: CanonicalDocument,
    *,
    mode: str = "auto",
    remove_asr_fillers: bool = False,
    custom_replacements: Optional[Sequence[Tuple[str, str]]] = None,
) -> Tuple[CanonicalDocument, NormalizationReport]:
    """Chuẩn hóa toàn bộ một `CanonicalDocument` (bảo toàn code/equation nguyên gốc)."""
    eff_mode = mode
    if eff_mode == "auto":
        src_t = (doc.metadata.source_type or "").lower()
        if "audio" in src_t or "transcript" in src_t:
            eff_mode = "asr"
        elif "handwriting" in src_t or "htr" in src_t:
            eff_mode = "htr"
        elif "pdf" in src_t or "image" in src_t or "ocr" in src_t:
            eff_mode = "ocr"
        else:
            eff_mode = "generic"

    report = NormalizationReport(mode=eff_mode)
    new_blocks: List[DocBlock] = []

    for blk in doc.blocks:
        if blk.block_type in {BlockType.CODE, BlockType.EQUATION, BlockType.MEDIA, BlockType.PAGE_BREAK, BlockType.SLIDE_BREAK, BlockType.DIVIDER}:
            new_blocks.append(blk)
            continue

        is_head = blk.block_type in BlockType.HEADING_TYPES
        if blk.table_data is not None:
            new_rows: List[List[str]] = []
            for row in blk.table_data.rows:
                norm_row: List[str] = []
                for cell in row:
                    nc, st = normalize_text(
                        cell,
                        mode=eff_mode,
                        remove_asr_fillers=remove_asr_fillers,
                        custom_replacements=custom_replacements,
                        audit_log=report.sample_repairs,
                    )
                    _accumulate(report, st)
                    norm_row.append(nc)
                new_rows.append(norm_row)
            blk.table_data.rows = new_rows
            if blk.table_data.caption:
                blk.table_data.caption, st = normalize_text(blk.table_data.caption, mode=eff_mode, is_heading=True)
                _accumulate(report, st)
            report.blocks_processed += 1
            new_blocks.append(blk)
            continue

        if blk.runs:
            new_runs: List[InlineRun] = []
            for r in blk.runs:
                if r.code or r.footnote_ref:
                    new_runs.append(r)
                else:
                    nt, st = normalize_text(
                        r.text,
                        mode=eff_mode,
                        is_heading=is_head,
                        remove_asr_fillers=remove_asr_fillers,
                        custom_replacements=custom_replacements,
                        audit_log=report.sample_repairs,
                    )
                    # Giữ khoảng trắng đầu/cuối run để không dính chữ giữa các run
                    lead = " " if r.text.startswith(" ") and not nt.startswith(" ") else ""
                    trail = " " if r.text.endswith(" ") and not nt.endswith(" ") else ""
                    r.text = f"{lead}{nt}{trail}"
                    _accumulate(report, st)
                    new_runs.append(r)
            blk.runs = new_runs
            blk.text = "".join(r.text for r in new_runs).strip()
            report.blocks_processed += 1
            new_blocks.append(blk)
            continue

        norm_txt, st = normalize_text(
            blk.text,
            mode=eff_mode,
            is_heading=is_head,
            remove_asr_fillers=remove_asr_fillers,
            custom_replacements=custom_replacements,
            audit_log=report.sample_repairs,
        )
        blk.text = norm_txt
        _accumulate(report, st)
        report.blocks_processed += 1
        new_blocks.append(blk)

    for fn in doc.footnotes:
        fn.text, st = normalize_text(fn.text, mode=eff_mode, audit_log=report.sample_repairs)
        _accumulate(report, st)

    for seg in doc.transcript_segments:
        seg.text, st = normalize_text(
            seg.text,
            mode="asr",
            remove_asr_fillers=remove_asr_fillers,
            custom_replacements=custom_replacements,
            audit_log=report.sample_repairs,
        )
        _accumulate(report, st)

    doc.blocks = new_blocks
    return doc, report


def _accumulate(report: NormalizationReport, st: Dict[str, int]) -> None:
    report.pua_chars_fixed += st["pua"]
    report.dehyphenations += st["dehyphen"]
    report.orthographic_fixes += st["ortho"]
    report.punctuation_fixes += st["punct"]
    report.asr_cleanups += st["asr"]
    report.total_fixes += st["total"]


def normalize_v6_filename(
    title: str,
    *,
    author: str = "",
    year: str = "",
    category: str = "",
    ext: str = "",
    max_len: int = 120,
) -> str:
    """Chuẩn hóa tên tệp theo quy ước Chuẩn V6 của KAS: `Tiêu Đề - Tác Giả - Năm.ext`."""
    def _clean_part(val: str) -> str:
        s = unicodedata.normalize("NFC", val or "")
        s = re.sub(r'[<>:"/\\|?*\x00-\x1f]', " ", s)
        s = re.sub(r"\s+", " ", s).strip(" .-_")
        return s

    parts = [_clean_part(title) or "Tai_Lieu_KAS"]
    if _clean_part(author):
        parts.append(_clean_part(author))
    if _clean_part(year):
        parts.append(_clean_part(year))
    if _clean_part(category):
        parts.append(_clean_part(category))

    stem = " - ".join(parts)
    if len(stem) > max_len:
        stem = stem[:max_len].rstrip(" .-_")
    clean_ext = ext.lstrip(".").lower().strip()
    return f"{stem}.{clean_ext}" if clean_ext else stem

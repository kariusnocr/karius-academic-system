"""Chuẩn hoá ngôn ngữ, sửa lỗi OCR ngữ cảnh và bảo toàn đa ngôn ngữ (`text_normalizer.py`)."""

from __future__ import annotations

import re
import unicodedata
from typing import Dict, List, Optional, Tuple

CONTEXTUAL_OCR_PHRASE_FIXES: List[Tuple[re.Pattern[str], str]] = [
    (re.compile(r"\bnghiên\s+cửu\b", re.I), "nghiên cứu"),
    (re.compile(r"\bkhảo\s+cửu\b", re.I), "khảo cứu"),
    (re.compile(r"\btriểt\s+học\b", re.I), "triết học"),
    (re.compile(r"\btriét\s+học\b", re.I), "triết học"),
    (re.compile(r"\btriết\s+hoc\b", re.I), "triết học"),
    (re.compile(r"\btriết\s+lý\b"), "triết lý"),
    (re.compile(r"\bvấn\s+để\b"), "vấn đề"),
    (re.compile(r"\bVấn\s+để\b"), "Vấn đề"),
    (re.compile(r"\bvấn\s+dé\b"), "vấn đề"),
    (re.compile(r"\bvan\s+dé\b"), "vấn đề"),
    (re.compile(r"\btỉnh\s+thần\b"), "tinh thần"),
    (re.compile(r"\bTỉnh\s+thần\b"), "Tinh thần"),
    (re.compile(r"\btinh\s+than\b"), "tinh thần"),
    (re.compile(r"\btình\s+thân\s+con\s+người\b"), "tinh thần con người"),
    (re.compile(r"\bđời\s+sống\s+tình\s+thân\b"), "đời sống tinh thần"),
    (re.compile(r"\bsản\s+phẩm\s+tình\s+thân\b"), "sản phẩm tinh thần"),
    (re.compile(r"\bnăng\s+lực\s+tỉnh\s+thần\b"), "năng lực tinh thần"),
    (re.compile(r"\bnhu\s+cầu\s+tỉnh\s+thần\b"), "nhu cầu tinh thần"),
    (re.compile(r"\bsuối\s+nguồn\s+tình\s+khiết\b"), "suối nguồn tinh khiết"),
    (re.compile(r"\bđiểm\s+đặc\s+thủ\b"), "điểm đặc thù"),
    (re.compile(r"\bđiểm\s+đặc\s+thu\b"), "điểm đặc thù"),
    (re.compile(r"\bđặc\s+thủ\s+của\b"), "đặc thù của"),
    (re.compile(r"\blần\s+đâu\s+tiên\b"), "lần đầu tiên"),
    (re.compile(r"\bLần\s+đâu\s+tiên\b"), "Lần đầu tiên"),
    (re.compile(r"\bQuar\s+tâm\b"), "Quan tâm"),
    (re.compile(r"\bquar\s+tâm\b"), "quan tâm"),
    (re.compile(r"\bchuẩn\s+mực\s+chơ\s+sự\b"), "chuẩn mực cho sự"),
    (re.compile(r"\bđặc\s+biệt\s+vệ\s+nó\b"), "đặc biệt về nó"),
    (re.compile(r"\bBộ\s+phận\s+nảy\b"), "Bộ phận này"),
    (re.compile(r"\bbộ\s+phận\s+nảy\b"), "bộ phận này"),
    (re.compile(r"\bNhững\s+tá[\.,]\s*phẩm\b"), "Những tác phẩm"),
    (re.compile(r"\bcác\s+tá[\.,]\s*phẩm\b"), "các tác phẩm"),
    (re.compile(r"\btư\s+tudng\b"), "tư tưởng"),
    (re.compile(r"\btrì\s+thức\b"), "tri thức"),
    (re.compile(r"\bTrì\s+thức\b"), "Tri thức"),
    (re.compile(r"\bthế\s+kỹ\b"), "thế kỷ"),
    (re.compile(r"\bThế\s+kỹ\b"), "Thế kỷ"),
    (re.compile(r"\bbất\s+kỷ\b"), "bất kỳ"),
    (re.compile(r"\bBất\s+kỷ\b"), "Bất kỳ"),
    (re.compile(r"\bthời\s+kỷ\b"), "thời kỳ"),
    (re.compile(r"\bThời\s+kỷ\b"), "Thời kỳ"),
    (re.compile(r"\bcổ\s+dại\b"), "cổ đại"),
    (re.compile(r"\bhiện\s+dại\b"), "hiện đại"),
    (re.compile(r"\bcận\s+dai\b"), "cận đại"),
    (re.compile(r"\bthời\s+dại\b"), "thời đại"),
    (re.compile(r"\bChâu\s+Au\b"), "Châu Âu"),
    (re.compile(r"\bchâu\s+Au\b"), "châu Âu"),
    (re.compile(r"\bTây\s+Au\b"), "Tây Âu"),
    (re.compile(r"\bHy\s+Lap\b"), "Hy Lạp"),
    (re.compile(r"\bKính\s+thánh\b"), "Kinh thánh"),
    (re.compile(r"\bsánh\s+kinh\b"), "sách kinh"),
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
    (re.compile(r"\bSđd[\.,]{1,2}\s*"), "Sđd., "),
    (re.compile(r"\bsđd[\.,]{1,2}\s*"), "Sđd., "),
]

COMMA_RECOVERY_NEXT_WORDS = (
    r"đôi khi|nhưng|song|mà|vì|do đó|tuy nhiên|hơn nữa|mặt khác|đồng thời|"
    r"trong đó|theo đó|tức là|nghĩa là|chẳng hạn|cụ thể là|nhất là|đặc biệt|"
    r"kể cả|bất chấp|cho nên|nhờ đó|với tư cách|ở đây|thậm chí|cũng như|hay|hoặc"
)
BROKEN_COMMA_RX = re.compile(
    rf"([a-zàáảãạăắằẳẵặâấầẩẫậđèéẻẽẹêếềểễệìíỉĩịòóỏõọôốồổỗộơớờởỡợùúủũụưứừửữựỳýỷỹỵ])\.\s+({COMMA_RECOVERY_NEXT_WORDS})\b"
)


def strip_accents(text: str) -> str:
    """Khử dấu tiếng Việt phục vụ so khớp mờ tiêu đề và từ khóa."""
    nfkd = unicodedata.normalize("NFKD", (text or "").replace("đ", "d").replace("Đ", "D"))
    return "".join(c for c in nfkd if not unicodedata.combining(c))


def normalize_text_block(
    text: str,
    *,
    is_heading: bool = False,
    audit_log: Optional[List[Dict[str, str]]] = None,
) -> Tuple[str, int]:
    """Chuẩn hoá văn bản sau OCR mà không làm mất bất kỳ nội dung nào."""
    if not text:
        return "", 0

    s = unicodedata.normalize("NFC", text)
    s = s.replace("\x00", "").replace("\ufeff", "")
    s = re.sub(r"[ \t\f\v]+", " ", s).strip()

    fix_count = 0

    def _comma_repl(m: re.Match[str]) -> str:
        nonlocal fix_count
        fix_count += 1
        if audit_log is not None and len(audit_log) < 60:
            audit_log.append({"before": m.group(0), "after": f"{m.group(1)}, {m.group(2)}"})
        return f"{m.group(1)}, {m.group(2)}"

    if not is_heading:
        s = BROKEN_COMMA_RX.sub(_comma_repl, s)
        s = re.sub(
            r"(?<!\btr)(?<!\bTr)(?<!\bv\.v)(?<!\bSđd)(?<!\bNXB)(?<!\bTS)([a-zàáảãạăắằẳẵặâấầẩẫậđèéẻẽẹêếềểễệìíỉĩịòóỏõọôốồổỗộơớờởỡợùúủũụưứừửữựỳýỷỹỵ]{2,})\.\s+([àáảãạăắằẳẵặâấầẩẫậđèéẻẽẹêếềểễệìíỉĩịòóỏõọôốồổỗộơớờởỡợùúủũụưứừửữựỳýỷỹỵa-z]{2,}\s+[a-zàáảãạăắằẳẵặâấầẩẫậđèéẻẽẹêếềểễệìíỉĩịòóỏõọôốồổỗộơớờởỡợùúủũụưứừửữựỳýỷỹỵ])",
            lambda m: _record_sub(m, f"{m.group(1)}, {m.group(2)}", audit_log),
            s,
        )

    for rx, replacement in CONTEXTUAL_OCR_PHRASE_FIXES:
        new_s, n = rx.subn(replacement, s)
        if n > 0:
            if audit_log is not None and len(audit_log) < 60:
                m_ex = rx.search(s)
                if m_ex:
                    audit_log.append({"before": m_ex.group(0), "after": replacement})
            s = new_s
            fix_count += n

    s = re.sub(r"\(\s+", "(", s)
    s = re.sub(r"\s+\)", ")", s)
    s = re.sub(r"\s+([,;:\?!])", r"\1", s)
    s = re.sub(r'[”"]\s*\((\d+)\)', r"” (\1)", s)

    return unicodedata.normalize("NFC", s.strip()), fix_count


def _record_sub(
    m: re.Match[str],
    after: str,
    audit_log: Optional[List[Dict[str, str]]],
) -> str:
    if audit_log is not None and len(audit_log) < 60:
        audit_log.append({"before": m.group(0), "after": after})
    return after

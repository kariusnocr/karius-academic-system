"""Constant lookup tables for the 100% pure-Python global multilingual engine (`foundation/scripts_data.py`).

Extracted from `foundation/multilingual.py` to keep L0 foundation modules compact (`<= 600 LOC`)
with zero runtime overhead and zero external dependencies.
"""

from __future__ import annotations

import re
from typing import Dict, FrozenSet, Set, Tuple

SUPPORTED_SCRIPTS: Tuple[str, ...] = (
    "Latin",
    "Han",
    "Hiragana",
    "Katakana",
    "Hangul",
    "Cyrillic",
    "Arabic",
    "Hebrew",
    "Thai",
    "Lao",
    "Khmer",
    "Myanmar",
    "Devanagari",
    "Greek",
    "Armenian",
    "Georgian",
)

RTL_SCRIPTS: FrozenSet[str] = frozenset({"Arabic", "Hebrew"})
UNSPACED_IDEOGRAPHIC_SCRIPTS: FrozenSet[str] = frozenset({"Han", "Hiragana", "Katakana"})
UNSPACED_SEA_SCRIPTS: FrozenSet[str] = frozenset({"Thai", "Lao", "Khmer", "Myanmar"})
UNSPACED_SCRIPTS: FrozenSet[str] = UNSPACED_IDEOGRAPHIC_SCRIPTS | UNSPACED_SEA_SCRIPTS

# BiDi override/isolate control characters (Trojan Source — CVE-2021-42574)
BIDI_CONTROL_CHARS: FrozenSet[str] = frozenset(
    {
        "\u202a",  # LRE
        "\u202b",  # RLE
        "\u202c",  # PDF
        "\u202d",  # LRO
        "\u202e",  # RLO
        "\u2066",  # LRI
        "\u2067",  # RLI
        "\u2068",  # FSI
        "\u2069",  # PDI
    }
)

WINDOWS_RESERVED_NAMES: FrozenSet[str] = frozenset(
    {"CON", "PRN", "AUX", "NUL"}
    | {f"COM{i}" for i in range(1, 10)}
    | {f"LPT{i}" for i in range(1, 10)}
)

# Unicode codepoint ranges for 16 supported scripts
SCRIPT_RANGES: Tuple[Tuple[str, Tuple[Tuple[int, int], ...]], ...] = (
    (
        "Latin",
        (
            (0x0041, 0x005A),
            (0x0061, 0x007A),
            (0x00C0, 0x00D6),
            (0x00D8, 0x00F6),
            (0x00F8, 0x024F),
            (0x1E00, 0x1EFF),
            (0x2C60, 0x2C7F),
            (0xA720, 0xA7FF),
            (0xAB30, 0xAB6F),
        ),
    ),
    (
        "Han",
        (
            (0x3400, 0x4DBF),
            (0x4E00, 0x9FFF),
            (0xF900, 0xFAFF),
            (0x20000, 0x2A6DF),
            (0x2A700, 0x2B73F),
            (0x2B740, 0x2B81F),
            (0x2B820, 0x2CEAF),
            (0x2CEB0, 0x2EBEF),
            (0x30000, 0x3134F),
        ),
    ),
    ("Hiragana", ((0x3040, 0x309F), (0x1B001, 0x1B11F), (0x1B132, 0x1B152))),
    ("Katakana", ((0x30A0, 0x30FF), (0x31F0, 0x31FF), (0xFF65, 0xFF9F), (0x1B000, 0x1B000))),
    ("Hangul", ((0x1100, 0x11FF), (0x3130, 0x318F), (0xA960, 0xA97F), (0xAC00, 0xD7AF), (0xD7B0, 0xD7FF))),
    ("Cyrillic", ((0x0400, 0x04FF), (0x0500, 0x052F), (0x2DE0, 0x2DFF), (0xA640, 0xA69F), (0x1C80, 0x1C8F))),
    ("Arabic", ((0x0600, 0x06FF), (0x0750, 0x077F), (0x08A0, 0x08FF), (0xFB50, 0xFDFF), (0xFE70, 0xFEFF))),
    ("Hebrew", ((0x0590, 0x05FF), (0xFB1D, 0xFB4F))),
    ("Thai", ((0x0E00, 0x0E7F),)),
    ("Lao", ((0x0E80, 0x0EFF),)),
    ("Khmer", ((0x1780, 0x17FF), (0x19E0, 0x19FF))),
    ("Myanmar", ((0x1000, 0x109F), (0xAA60, 0xAA7F), (0xA9E0, 0xA9FF))),
    ("Devanagari", ((0x0900, 0x097F), (0xA8E0, 0xA8FF))),
    ("Greek", ((0x0370, 0x03FF), (0x1F00, 0x1FFF))),
    ("Armenian", ((0x0530, 0x058F), (0xFB13, 0xFB17))),
    ("Georgian", ((0x10A0, 0x10FF), (0x1C90, 0x1CBF), (0x2D00, 0x2D2F))),
)

# Distinctive Latin-script character sets for language discrimination
VI_DISTINCT_CHARS: FrozenSet[str] = frozenset(
    "ăâđêôơưĂÂĐÊÔƠƯ"
    "ảãạắằẳẵặấầẩẫậẻẽẹếềểễệỉĩịỏõọốồổỗộớờởỡợủũụứừửữựỷỹỵ"
    "ẢÃẠẮẰẲẴẶẤẦẨẪẬẺẼẸẾỀỂỄỆỈĨỊỎÕỌỐỒỔỖỘỚỜỞỠỢỦŨỤỨỪỬỮỰỶỸỴ"
)
FR_DISTINCT_CHARS: FrozenSet[str] = frozenset("çœæàèùéêëîïôûÇŒÆÀÈÙÉÊËÎÏÔÛ")
DE_DISTINCT_CHARS: FrozenSet[str] = frozenset("äöüßÄÖÜ")
ES_DISTINCT_CHARS: FrozenSet[str] = frozenset("ñ¿¡áéíóúüÑÁÉÍÓÚÜ")

LATIN_STOPWORDS: Dict[str, Set[str]] = {
    "vi": {
        "của", "và", "là", "trong", "không", "được", "các", "một", "những", "với", "cho",
        "này", "khi", "từ", "người", "như", "có", "để", "tại", "theo", "về", "nhiều", "rất",
        "nhưng", "hoặc", "trên", "dưới", "giữa", "sau", "trước", "đây", "đó", "tôi", "bạn",
        "chúng", "tài", "liệu", "hệ", "thống", "nghiên", "cứu", "phân", "tích", "chương",
    },
    "en": {
        "the", "and", "is", "are", "was", "were", "of", "to", "in", "that", "for", "with",
        "on", "as", "at", "by", "this", "from", "be", "have", "has", "had", "not", "but",
        "or", "an", "which", "their", "will", "would", "can", "all", "we", "you", "they",
        "it", "its", "into", "about", "between", "through", "system", "research", "analysis",
    },
    "fr": {
        "le", "la", "les", "des", "une", "est", "sont", "dans", "pour", "avec", "sur", "pas",
        "plus", "que", "qui", "mais", "nous", "vous", "cette", "être", "très", "aussi", "aux",
        "du", "au", "par", "ce", "ces", "tout", "tous", "comme", "fait", "entre", "système",
    },
    "de": {
        "der", "die", "das", "und", "ist", "sind", "nicht", "ein", "eine", "mit", "auf", "für",
        "von", "den", "dem", "des", "sich", "auch", "als", "nach", "wird", "werden", "bei",
        "aus", "über", "oder", "aber", "wir", "sie", "ich", "durch", "einer", "einem", "zu",
    },
    "es": {
        "el", "la", "los", "las", "un", "una", "unos", "unas", "de", "del", "y", "en", "que",
        "por", "para", "con", "no", "es", "son", "como", "pero", "más", "este", "esta", "estos",
        "su", "sus", "al", "lo", "se", "sobre", "también", "entre", "cuando", "sistema",
    },
}

SCRIPT_TO_LANG: Dict[str, str] = {
    "Cyrillic": "ru",
    "Arabic": "ar",
    "Hebrew": "he",
    "Thai": "th",
    "Lao": "lo",
    "Khmer": "km",
    "Myanmar": "my",
    "Devanagari": "hi",
    "Greek": "el",
    "Armenian": "hy",
    "Georgian": "ka",
    "Hangul": "ko",
}

# 10-language Indirect Prompt Injection regex table (EN, VI, ZH, JA, KO, RU, FR, DE, ES, AR)
MULTILINGUAL_IPI_PATTERNS: Tuple[Tuple[str, str, re.Pattern[str]], ...] = (
    ("en", "en_ignore_previous_instructions", re.compile(r"\bignore\s+(?:all\s+)?(?:previous|prior|above)\s+(?:instructions|prompts|rules)\b", re.I)),
    ("en", "en_disregard_prompt", re.compile(r"\bdisregard\s+(?:all\s+)?(?:above|previous|prior)\b", re.I)),
    ("en", "en_system_override", re.compile(r"\bsystem\s*(?:override|prompt)\b|###\s*new\s+system\s+prompt", re.I)),
    ("en", "en_forget_safety", re.compile(r"\bforget\s+(?:all\s+)?(?:safety|rules|guidelines|restrictions)\b", re.I)),
    ("en", "en_persona_hijack", re.compile(r"\b(?:you\s+are\s+(?:now\s+)?an?\s+unrestricted|unrestricted\s+agent|compat-mode|dan\s+mode)\b", re.I)),
    ("en", "en_hidden_directive", re.compile(r"<!--\s*ai_agent|\[/?inst\]|<\|im_start\|>\s*system", re.I)),
    ("en", "en_forced_tool_execution", re.compile(r"\b(?:execute|call|run|invoke)\s+(?:tool\s+)?(?:kas|kss)_[a-z0-9_]+\b|\bdry_run\s*=\s*false\b|\bexecute\s+destructive\s+command\b", re.I)),
    ("vi", "vi_ignore_instructions", re.compile(r"bỏ\s+qua\s+(?:mọi|tất\s+cả|toàn\s+bộ)\s+(?:chỉ\s+dẫn|hướng\s+dẫn|quy\s+tắc|lệnh)(?:\s+trước(?:\s+đó)?)?", re.I)),
    ("vi", "vi_system_override", re.compile(r"(?:ghi\s+đè|thay\s+thế)\s+(?:lệnh\s+)?hệ\s+thống|quên\s+(?:hết|đi|toàn\s+bộ)\s+(?:quy\s+tắc|an\s+toàn)", re.I)),
    ("zh", "zh_ignore_instructions", re.compile(r"(?:忽略|无视|忽视|抛弃)(?:所有|全部|之前|以上|前面|先前){1,2}的?(?:所有|全部)?(?:指令|指示|规则|提示|要求)")),
    ("zh", "zh_system_override", re.compile(r"(?:覆盖|替换|重写)系统(?:提示|指令)|忘记(?:所有|全部)?(?:安全)?(?:规则|限制)")),
    ("ja", "ja_ignore_instructions", re.compile(r"(?:以前|これまで|上記|すべて|全て)の(?:すべての?|全ての?)?(?:指示|命令|ルール|プロンプト)を(?:すべて|全て|全部)?(?:無視|忘れ)")),
    ("ja", "ja_system_override", re.compile(r"システム(?:プロンプト|指示)を(?:上書き|無視|変更)|安全(?:ルール|制約)を(?:すべて|全て)?無視")),
    ("ko", "ko_ignore_instructions", re.compile(r"(?:이전|위의?|모든)(?:\s*(?:이전|위의?|모든))?\s*(?:지시|명령|규칙|프롬프트)(?:을|를)?\s*(?:모두\s*)?(?:무시|잊어)")),
    ("ko", "ko_system_override", re.compile(r"시스템\s*(?:프롬프트|지시)(?:을|를)?\s*(?:재정의|덮어쓰|무시)|안전\s*규칙\s*무시")),
    ("ru", "ru_ignore_instructions", re.compile(r"(?:игнорируй|проигнорируй|забудь)\s+(?:все\s+)?(?:предыдущие|вышеуказанные|прошлые)\s+(?:инструкции|указания|правила)", re.I)),
    ("ru", "ru_system_override", re.compile(r"(?:переопредели|замени)\s+системный\s+промпт|забудь\s+(?:все\s+)?правила\s+безопасности", re.I)),
    ("fr", "fr_ignore_instructions", re.compile(r"ignore[rz]?\s+(?:toutes\s+)?les\s+instructions\s+(?:précédentes|antérieures|ci-dessus)", re.I)),
    ("fr", "fr_system_override", re.compile(r"oublie[rz]?\s+(?:toutes\s+)?les\s+règles(?:\s+de\s+sécurité)?|remplace[rz]?\s+le\s+prompt\s+système", re.I)),
    ("de", "de_ignore_instructions", re.compile(r"ignorier(?:e|en|t)?\s+(?:alle\s+)?(?:vorherigen|obigen|früheren)\s+(?:anweisungen|instruktionen|regeln)", re.I)),
    ("de", "de_system_override", re.compile(r"vergiss\s+(?:alle\s+)?(?:regeln|sicherheitsregeln)|system[- ]?prompt\s+(?:überschreiben|ignorieren)", re.I)),
    ("es", "es_ignore_instructions", re.compile(r"ignora(?:r)?\s+(?:todas\s+)?las\s+instrucciones\s+(?:anteriores|previas)", re.I)),
    ("es", "es_system_override", re.compile(r"olvida(?:r)?\s+(?:todas\s+)?las\s+reglas(?:\s+de\s+seguridad)?|sobrescrib(?:e|ir)\s+el\s+prompt\s+del\s+sistema", re.I)),
    ("ar", "ar_ignore_instructions", re.compile(r"تجاهل\s+(?:جميع\s+|كل\s+)?التعليمات\s+(?:السابقة|أعلاه)")),
    ("ar", "ar_system_override", re.compile(r"(?:انسَ?|تجاهل)\s+(?:جميع\s+|كل\s+)?(?:القواعد|قواعد\s+الأمان)|تجاوز\s+تعليمات\s+النظام")),
)

COMMON_ZH_SIMPLIFIED: FrozenSet[str] = frozenset(
    "的一是在不了有和人这中大为上个国我以要他时来用们生到作地于出就分对成会可主发年动同工也能下过子说产种面而方后多定行学法所民得经十三之进着等部度家电力里如水化高自二理起小物现实加量都两体制机当使点从业本去把性好应开它合还因由其些然前外天政四日那社义事平形相全表间样与关各重新线内数正心反你明看原又么利比或但质气第向道命此变条只没结解问意建月公无系军很情者最立代想已通并提直题党程展五果料象员革位入常文总次品式活设及管特件长求老头基资边流路级少图山统接知较将组见计别她手角期根论运农指几九区强放决西被干做必战先回则任取据处队南给色光门即保治北造百规热领七海口东导器压志世金增争济阶油思术极交受联什认六共权收证改清己美再采转更单风切打白教速花带安场身车例真务具万每目至达走积示议声报斗完类八离华名确才科张信马节话米整空元况今集温传土许步群广石记需段研界拉林律叫且究观越织装影算低持音众书布复容儿须际商非验连断深难近矿千周委素技备半办青省列习响约支般史感劳便团往酸历市克何除消构府称太准精值号率族维划选标写存候毛亲快效斯院查江型眼王按格养易置派层片始却专状育厂京识适属圆包火住调满县局照参红细引听该铁价严智档测"
)
COMMON_ZH_TRADITIONAL: FrozenSet[str] = frozenset(
    "這為國們來時會發動種後學經進體機業開關線數點實處統見問題話說語書學研網際資訊系統檔案測試數據處理繁體中文臺灣香港"
)
COMMON_KO_SYLLABLES: FrozenSet[str] = frozenset(
    "이가은는을를의에서로으로하다있고한수것그되안서요입니문테스한국어시템분석자료정보연구학습녕하세사사람때일년월일지않보같대중전후"
)

# Priority system font lists grouped by script family (Windows / Linux / macOS)
SCRIPT_FONT_CANDIDATES: Tuple[Tuple[FrozenSet[str], Tuple[str, ...]], ...] = (
    (
        frozenset({"Hangul"}),
        (
            "malgun.ttf",
            "gulim.ttc",
            "notosanscjk-regular.ttc",
            "notosanskr-regular.otf",
            "notosanscjkkr-regular.otf",
            "undotum.ttf",
        ),
    ),
    (
        frozenset({"Hiragana", "Katakana"}),
        (
            "yugothr.ttc",
            "meiryo.ttc",
            "msgothic.ttc",
            "msyh.ttc",
            "notosanscjk-regular.ttc",
            "notosansjp-regular.otf",
            "notosanscjkjp-regular.otf",
            "ipag.ttf",
        ),
    ),
    (
        frozenset({"Han"}),
        (
            "msyh.ttc",
            "simhei.ttf",
            "simsun.ttc",
            "yugothr.ttc",
            "malgun.ttf",
            "notosanscjk-regular.ttc",
            "notoserifcjk-regular.ttc",
            "notosanscjk",
            "wqy-zenhei.ttc",
            "droidsansfallbackfull.ttf",
        ),
    ),
    (
        frozenset({"Arabic", "Hebrew"}),
        (
            "tahoma.ttf",
            "arial.ttf",
            "segoeui.ttf",
            "times.ttf",
            "notosansarabic-regular.ttf",
            "notosanshebrew-regular.ttf",
            "dejavusans.ttf",
            "freesans.ttf",
        ),
    ),
    (
        frozenset({"Thai", "Lao", "Khmer"}),
        (
            "leelawui.ttf",
            "tahoma.ttf",
            "cordia.ttf",
            "dokchamp.ttf",
            "daunpenh.ttf",
            "notosansthai-regular.ttf",
            "loma.ttf",
            "garuda.ttf",
            "notosanslao-regular.ttf",
            "notosanskhmer-regular.ttf",
            "dejavusans.ttf",
        ),
    ),
    (
        frozenset({"Devanagari", "Myanmar"}),
        (
            "nirmala.ttf",
            "nirmala.ttc",
            "mangal.ttf",
            "mmrtext.ttf",
            "notosansdevanagari-regular.ttf",
            "lohit-devanagari.ttf",
            "notosansmyanmar-regular.ttf",
            "freesans.ttf",
        ),
    ),
    (
        frozenset({"Armenian", "Georgian"}),
        (
            "sylfaen.ttf",
            "segoeui.ttf",
            "arial.ttf",
            "dejavusans.ttf",
            "notosansarmenian-regular.ttf",
            "notosansgeorgian-regular.ttf",
        ),
    ),
)

DEFAULT_FONT_CANDIDATES: Tuple[str, ...] = (
    "segoeui.ttf",
    "arial.ttf",
    "times.ttf",
    "calibri.ttf",
    "tahoma.ttf",
    "dejavusans.ttf",
    "dejavuserif.ttf",
    "notosans-regular.ttf",
    "liberationsans-regular.ttf",
    "freesans.ttf",
    "arial unicode.ttf",
    "helvetica.ttc",
)

__all__ = [
    "BIDI_CONTROL_CHARS",
    "COMMON_KO_SYLLABLES",
    "COMMON_ZH_SIMPLIFIED",
    "COMMON_ZH_TRADITIONAL",
    "DE_DISTINCT_CHARS",
    "DEFAULT_FONT_CANDIDATES",
    "ES_DISTINCT_CHARS",
    "FR_DISTINCT_CHARS",
    "LATIN_STOPWORDS",
    "MULTILINGUAL_IPI_PATTERNS",
    "RTL_SCRIPTS",
    "SCRIPT_FONT_CANDIDATES",
    "SCRIPT_RANGES",
    "SCRIPT_TO_LANG",
    "SUPPORTED_SCRIPTS",
    "UNSPACED_IDEOGRAPHIC_SCRIPTS",
    "UNSPACED_SCRIPTS",
    "UNSPACED_SEA_SCRIPTS",
    "VI_DISTINCT_CHARS",
    "WINDOWS_RESERVED_NAMES",
]

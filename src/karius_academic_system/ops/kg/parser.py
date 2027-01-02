"""Trình phân tích Markdown chuẩn Obsidian cho Knowledge Graph & Second Brain (KAS).

Bao gồm:
- Phân tích YAML frontmatter (`--- ... ---`) thuần Python không cần PyYAML.
- Trích xuất `[[Target]]`, `[[Target|Alias]]`, `[[Target#Heading]]`, `[[Target#^block]]`, `![[Embed]]`.
- Liên kết ngữ nghĩa có kiểu (`supports::`, `contradicts::`, `extends::`, `part_of::`, `references::`, ...).
- Thẻ phân cấp `#nganh/mon-hoc`, trích xuất tiêu đề (headings), block IDs và ngữ cảnh câu.
- Chuẩn hóa khóa, đổi tên wikilink an toàn và tọa độ khởi tạo tất định trên vòng xoắn vàng.
"""

from __future__ import annotations

import math
import re
from typing import Any, Dict, List, Optional, Tuple

from karius_academic_system.core.utils import nfc, strip_accents

VALID_NOTE_TYPES: Tuple[str, ...] = ("fleeting", "literature", "permanent", "moc", "daily", "concept")
VALID_RELATIONS: Tuple[str, ...] = (
    "wikilink",
    "embed",
    "references",
    "supports",
    "contradicts",
    "extends",
    "part_of",
    "annotates",
    "cites",
    "related",
)

_TYPED_REL_ALIASES: Dict[str, str] = {
    "references": "references",
    "ref": "references",
    "tham_khao": "references",
    "supports": "supports",
    "ung_ho": "supports",
    "chung_minh": "supports",
    "contradicts": "contradicts",
    "phan_bien": "contradicts",
    "doi_lap": "contradicts",
    "extends": "extends",
    "mo_rong": "extends",
    "phat_trien": "extends",
    "part_of": "part_of",
    "thuoc": "part_of",
    "moc": "part_of",
    "annotates": "annotates",
    "chu_thich": "annotates",
    "cites": "cites",
    "trich_dan": "cites",
    "related": "related",
    "lien_quan": "related",
}

_FENCED_CODE_RE = re.compile(r"```[\s\S]*?```|~~~[\s\S]*?~~~")
_INLINE_CODE_RE = re.compile(r"`[^`\n]+`")
_WIKILINK_FULL_RE = re.compile(
    r"(?:(?P<rel>[A-Za-z_][A-Za-z0-9_-]{1,24})\s*::\s*)?"
    r"(?P<embed>!?)\[\["
    r"(?P<target>[^\]|#\r\n]+?)"
    r"(?:#(?P<subpath>[^\]|\r\n]+))?"
    r"(?:\|(?P<alias>[^\]\r\n]+))?"
    r"\]\]"
)
_INLINE_TAG_RE = re.compile(r"(?<![A-Za-z0-9_/#])#([A-Za-z0-9_\u00C0-\u1EF9][A-Za-z0-9_\-/\u00C0-\u1EF9]{0,80})")
_HEX_COLOR_RE = re.compile(r"^[0-9a-fA-F]{3}(?:[0-9a-fA-F]{3})?$")
_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*$", re.MULTILINE)
_BLOCK_ID_RE = re.compile(r"(?:^|\s)\^([A-Za-z0-9_-]{2,48})\s*$", re.MULTILINE)
_FRONTMATTER_RE = re.compile(r"\A---[ \t]*\r?\n([\s\S]*?)\r?\n---[ \t]*(?:\r?\n|\Z)")
_YAML_FM_KV_RE = re.compile(r"^([A-Za-z0-9_.\-\u00C0-\u1EF9][A-Za-z0-9_.\- \u00C0-\u1EF9]*)\s*:(?:\s+(.*)|\s*)$")
_YAML_FM_SEQ_RE = re.compile(r"^\s*-\s+(.*)$")
_YAML_FM_CONT_RE = re.compile(r"^\s+\S")


def normalize_key(text: str) -> str:
    """Chuẩn hóa khóa so khớp không phân biệt hoa/thường và dấu tiếng Việt."""
    return re.sub(r"\s+", " ", strip_accents(nfc(text or "")).lower()).strip()


def normalize_tag_name(raw: str) -> str:
    """Chuẩn hóa thẻ phân cấp kiểu Obsidian (`#hoc-thuat/triet-hoc` → `hoc-thuat/triet-hoc`)."""
    txt = nfc(str(raw or "")).strip().lstrip("#").replace("\\", "/")
    parts = [p.strip() for p in txt.split("/") if p.strip()]
    return "/".join(parts)[:96]


def _mask_code_preserve_offsets(text: str) -> str:
    """Thay thế mã nguồn trong `` ```...``` `` và `` `...` `` bằng khoảng trắng giữ nguyên vị trí ký tự."""
    chars = list(text)
    for pat in (_FENCED_CODE_RE, _INLINE_CODE_RE):
        for m in pat.finditer(text):
            for idx in range(m.start(), m.end()):
                if chars[idx] != "\n":
                    chars[idx] = " "
    return "".join(chars)


def _parse_yaml_scalar(raw: str) -> Any:
    val = raw.strip()
    if not val:
        return ""
    if (val.startswith('"') and val.endswith('"')) or (val.startswith("'") and val.endswith("'")):
        return nfc(val[1:-1])
    low = val.lower()
    if low == "true":
        return True
    if low == "false":
        return False
    if val.startswith("[") and val.endswith("]"):
        inner = val[1:-1].strip()
        if not inner:
            return []
        items = []
        for piece in inner.split(","):
            p = piece.strip().strip('"').strip("'").strip()
            if p:
                items.append(nfc(p))
        return items
    try:
        if re.match(r"^-?\d+$", val):
            return int(val)
        if re.match(r"^-?\d+\.\d+$", val):
            return float(val)
    except ValueError:
        pass
    return nfc(val)


def _is_valid_frontmatter_block(block: str) -> bool:
    """Validate that a leading `--- ... ---` block is real YAML frontmatter, not a Markdown horizontal rule."""
    raw_lines = block.splitlines()
    if not raw_lines or not raw_lines[0].strip():
        return False
    has_kv = False
    for raw_line in raw_lines:
        line = raw_line.rstrip()
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if _YAML_FM_KV_RE.match(line):
            has_kv = True
        elif not (_YAML_FM_SEQ_RE.match(line) or _YAML_FM_CONT_RE.match(line)):
            return False
    return has_kv


def parse_yaml_frontmatter(body_md: str) -> Tuple[Dict[str, Any], str]:
    """Phân tích khối YAML frontmatter chuẩn Obsidian (`--- ... ---`) thuần Python không cần PyYAML."""
    text = nfc(body_md or "")
    m = _FRONTMATTER_RE.match(text)
    if not m or not _is_valid_frontmatter_block(m.group(1)):
        return {}, text
    block = m.group(1)
    rest = text[m.end() :]
    props: Dict[str, Any] = {}
    cur_list_key: Optional[str] = None
    for raw_line in block.splitlines():
        line = raw_line.rstrip()
        if not line.strip() or line.strip().startswith("#"):
            continue
        list_m = _YAML_FM_SEQ_RE.match(line)
        if list_m and cur_list_key is not None:
            item = _parse_yaml_scalar(list_m.group(1))
            if not isinstance(props.get(cur_list_key), list):
                props[cur_list_key] = []
            if item != "":
                props[cur_list_key].append(item)
            continue
        kv_m = _YAML_FM_KV_RE.match(line)
        if kv_m:
            k = kv_m.group(1).strip().lower()
            v_raw = (kv_m.group(2) or "").strip()
            props[k] = _parse_yaml_scalar(v_raw) if v_raw else []
            cur_list_key = None if v_raw else k
        else:
            cur_list_key = None
    return props, rest


def _extract_snippet(text: str, start: int, end: int, radius: int = 90) -> str:
    """Trích xuất câu/dòng ngữ cảnh xung quanh một `[[Wikilink]]` để hiển thị trong Backlinks."""
    line_start = text.rfind("\n", 0, start)
    line_start = 0 if line_start == -1 else line_start + 1
    line_end = text.find("\n", end)
    line_end = len(text) if line_end == -1 else line_end
    line = text[line_start:line_end].strip()
    if len(line) <= radius * 2 + 20:
        return line
    lo = max(line_start, start - radius)
    hi = min(line_end, end + radius)
    prefix = "…" if lo > line_start else ""
    suffix = "…" if hi < line_end else ""
    return prefix + text[lo:hi].strip() + suffix


def _extract_wikilinks(body_clean: str, masked: str) -> Tuple[List[Dict[str, Any]], List[str]]:
    parsed_links: List[Dict[str, Any]] = []
    seen_targets: Dict[str, str] = {}
    for m in _WIKILINK_FULL_RE.finditer(masked):
        raw_target = nfc(body_clean[m.start("target") : m.end("target")]).strip()
        if not raw_target:
            continue
        is_embed = bool(m.group("embed"))
        rel_token = (m.group("rel") or "").strip().lower()
        if is_embed:
            relation = "embed"
        elif rel_token:
            relation = _TYPED_REL_ALIASES.get(strip_accents(rel_token).lower(), "wikilink")
        else:
            relation = "wikilink"

        subpath = nfc(body_clean[m.start("subpath") : m.end("subpath")]).strip() if m.group("subpath") is not None else ""
        block_id = subpath[1:] if subpath.startswith("^") else ""
        heading = "" if subpath.startswith("^") else subpath
        alias_text = nfc(body_clean[m.start("alias") : m.end("alias")]).strip() if m.group("alias") is not None else ""

        parsed_links.append(
            {
                "target": raw_target,
                "heading": heading,
                "block_id": block_id,
                "alias": alias_text,
                "relation": relation,
                "is_embed": is_embed,
                "context_snippet": _extract_snippet(body_clean, m.start(), m.end())[:320],
            }
        )
        seen_targets.setdefault(normalize_key(raw_target), raw_target)
    return parsed_links, list(seen_targets.values())


def _extract_frontmatter_aliases(frontmatter: Dict[str, Any]) -> List[str]:
    aliases: List[str] = []
    for ak in ("aliases", "alias"):
        av = frontmatter.get(ak)
        items = av if isinstance(av, list) else (av.split(",") if isinstance(av, str) and av.strip() else [])
        for x in items:
            s = nfc(str(x)).strip()
            if s and s not in aliases:
                aliases.append(s)
    return aliases


def _extract_markdown_tags(frontmatter: Dict[str, Any], masked: str) -> List[str]:
    tags_map: Dict[str, str] = {}
    for tk in ("tags", "tag"):
        tv = frontmatter.get(tk)
        items = tv if isinstance(tv, list) else (re.split(r"[,\s]+", tv) if isinstance(tv, str) and tv.strip() else [])
        for x in items:
            if nt := normalize_tag_name(str(x)):
                tags_map.setdefault(normalize_key(nt), nt)

    body_no_headings = re.sub(r"^#{1,6}\s+.*$", "", masked, flags=re.MULTILINE)
    for tm in _INLINE_TAG_RE.finditer(body_no_headings):
        cand = tm.group(1).rstrip(".,;:!?)")
        if not cand or cand.isdigit() or _HEX_COLOR_RE.match(cand):
            continue
        if nt := normalize_tag_name(cand):
            tags_map.setdefault(normalize_key(nt), nt)
    return list(tags_map.values())


def parse_markdown_knowledge(body_md: str) -> Dict[str, Any]:
    """Phân tích toàn diện Markdown kiểu Obsidian: frontmatter, wikilinks có ngữ nghĩa, embeds, tags, aliases, headings & blocks."""
    raw = nfc(body_md or "")
    frontmatter, body_clean = parse_yaml_frontmatter(raw)
    masked = _mask_code_preserve_offsets(body_clean)

    parsed_links, links = _extract_wikilinks(body_clean, masked)
    aliases = _extract_frontmatter_aliases(frontmatter)
    tags = _extract_markdown_tags(frontmatter, masked)
    headings = [{"level": len(hm.group(1)), "text": nfc(hm.group(2)).strip()} for hm in _HEADING_RE.finditer(masked)]
    blocks = [bm.group(1) for bm in _BLOCK_ID_RE.finditer(masked)]
    fm_type = str(frontmatter.get("type") or frontmatter.get("note_type") or "").strip().lower()
    note_type = fm_type if fm_type in VALID_NOTE_TYPES else ""
    words = re.findall(r"[A-Za-z0-9\u00C0-\u1EF9]+", body_clean)

    return {
        "frontmatter": frontmatter,
        "body_without_frontmatter": body_clean,
        "links": links,
        "parsed_links": parsed_links,
        "aliases": aliases,
        "tags": tags,
        "headings": headings,
        "blocks": blocks,
        "note_type": note_type,
        "word_count": len(words),
    }


def _rewrite_wikilinks_on_rename(body_md: str, old_title: str, new_title: str) -> Tuple[str, int]:
    """Đổi tên tất cả `[[Old Title]]` / `[[Old Title#H|Alias]]` / `![[Old Title]]` sang `new_title` (bỏ qua code blocks)."""
    old_norm = normalize_key(old_title)
    if not old_norm or normalize_key(new_title) == old_norm:
        return body_md, 0
    raw = nfc(body_md or "")
    masked = _mask_code_preserve_offsets(raw)
    replacements: List[Tuple[int, int, str]] = []
    for m in _WIKILINK_FULL_RE.finditer(masked):
        t_start, t_end = m.start("target"), m.end("target")
        cur_target = nfc(raw[t_start:t_end]).strip()
        if normalize_key(cur_target) == old_norm:
            replacements.append((t_start, t_end, nfc(new_title).strip()))
    if not replacements:
        return raw, 0
    out = raw
    for s, e, rep in reversed(replacements):
        out = out[:s] + rep + out[e:]
    return out, len(replacements)


def _node_canonical_id(kind: str, raw_id: str) -> str:
    return f"{kind}:{raw_id}"


def _seeded_xy(key: str, radius: float = 280.0) -> Tuple[float, float]:
    """Tạo tọa độ khởi tạo tất định (deterministic) trên vòng xoắn vàng để đồ thị luôn ổn định, không giật."""
    h = 2166136261
    for ch in key.encode("utf-8"):
        h ^= ch
        h = (h * 16777619) & 0xFFFFFFFF
    angle = (h % 3600) * (math.pi / 1800.0)
    r = radius * (0.25 + 0.75 * (((h >> 12) % 1000) / 1000.0))
    return round(math.cos(angle) * r, 2), round(math.sin(angle) * r, 2)

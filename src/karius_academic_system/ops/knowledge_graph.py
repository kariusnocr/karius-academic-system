"""Động cơ Second Brain & Mạng lưới Liên kết Tri thức kiểu Obsidian (Knowledge Graph) — KAS v2.6.0.

Cung cấp hệ thống liên kết hai chiều toàn diện trên 1 tệp SQLite (`kas.db`, Schema v6):
- Trình phân tích Markdown chuẩn Obsidian: YAML frontmatter (`aliases`, `tags`, `type`, thuộc tính tùy biến),
  `[[Target]]`, `[[Target|Alias]]`, `[[Target#Heading]]`, `[[Target#^block]]`, `![[Embed]]`,
  liên kết có ngữ nghĩa (`supports:: [[X]]`, `contradicts:: [[Y]]`, `extends:: [[Z]]`, `part_of:: [[MOC]]`),
  thẻ phân cấp `#nganh/mon-hoc` và trích xuất ngữ cảnh câu (context snippet) cho Backlinks.
- Đồ thị Tri thức (Global Graph & Local Ego-Graph độ sâu 1..3) kết hợp Ghi chú, Tài liệu kho, Thẻ `#tag`,
  Nút mờ (Ghost/Unresolved) và Cạnh gợi ý ngữ nghĩa AI (TF-IDF Cosine 100% ngoại tuyến).
- Phân tích đồ thị: PageRank Hubs, Phát hiện cộng đồng (Label Propagation), Nút cô lập (Orphans),
  Ngõ cụt (Dead-ends), Chủ đề cần viết (Ghost Topics), Đường đi ngắn nhất (BFS Shortest Path) & Điểm Sức khỏe Second Brain.
- Quy trình Second Brain: Zettelkasten (`fleeting`/`literature`/`permanent`/`moc`/`daily`/`concept`),
  Daily Notes tự nối hôm qua/ngày mai, Quick Capture, Đổi tên tự động cập nhật mọi `[[Wikilinks]]`,
  Đề cập chưa liên kết (Unlinked Mentions + chuyển 1 chạm), Tự sinh Map of Content (MOC),
  Template học thuật và Nhập/Xuất Obsidian Vault 2 chiều.
"""

from __future__ import annotations

import datetime as dt
import json
import math
import re
from collections import Counter, defaultdict, deque
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from karius_academic_system import core as sc
from karius_academic_system.ai.rag import cosine_similarity, local_tfidf_embed
from karius_academic_system.core.utils import nfc, now_utc_iso, strip_accents
from karius_academic_system.store.academic_store import AcademicStore
from karius_academic_system.store.sqlite_store import StorageDB, new_doc_uid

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
_FRONTMATTER_RE = re.compile(r"\A---\s*\r?\n([\s\S]*?)\r?\n---\s*(?:\r?\n|\Z)")

BUILTIN_TEMPLATES: List[Dict[str, str]] = [
    {
        "template_id": "tpl_permanent",
        "name": "Ghi chú Vĩnh viễn (Zettelkasten)",
        "note_type": "permanent",
        "description": "Ý tưởng nguyên tử tự giải thích, nối trực tiếp vào mạng tri thức bằng [[Wikilinks]].",
        "body_md": (
            "---\n"
            "type: permanent\n"
            "aliases: []\n"
            "tags: [second-brain/zettelkasten]\n"
            "---\n\n"
            "## Luận điểm cốt lõi\n"
            "Trình bày ý tưởng chính bằng ngôn ngữ của chính bạn trong 3–5 câu.\n\n"
            "## Liên kết ngữ nghĩa\n"
            "- supports:: [[Khái Niệm Liên Quan]]\n"
            "- extends:: [[Ý Tưởng Nền Tảng]]\n"
            "- part_of:: [[MOC Chủ Đề]]\n\n"
            "## Nguồn tham chiếu\n"
            "- references:: [[Tài Liệu Nguồn]]\n"
        ),
    },
    {
        "template_id": "tpl_literature",
        "name": "Ghi chú Tài liệu (Literature Note)",
        "note_type": "literature",
        "description": "Tóm tắt sách, bài báo khoa học hoặc giáo trình gắn trực tiếp với tài liệu trong kho KAS.",
        "body_md": (
            "---\n"
            "type: literature\n"
            "tags: [hoc-thuat/literature]\n"
            "status: reading\n"
            "---\n\n"
            "## Tóm lược tác phẩm\n"
            "- **Vấn đề trung tâm:** ...\n"
            "- **Phương pháp / Luận cứ:** ...\n\n"
            "## Trích đoạn & Nhận xét\n"
            "> [!quote] Trích dẫn quan trọng\n"
            "> ...\n\n"
            "## Ý tưởng tách thành Ghi chú Vĩnh viễn\n"
            "- extends:: [[Ý Tưởng Mới 1]]\n"
            "- contradicts:: [[Quan Điểm Đối Lập]]\n"
        ),
    },
    {
        "template_id": "tpl_moc",
        "name": "Bản đồ Tri thức (Map of Content — MOC)",
        "note_type": "moc",
        "description": "Nút trung tâm (Hub) tổ chức các chủ đề con, tài liệu nền tảng và câu hỏi mở.",
        "body_md": (
            "---\n"
            "type: moc\n"
            "tags: [second-brain/moc]\n"
            "---\n\n"
            "## Khung tổng quan chủ đề\n"
            "Bản đồ liên kết mọi khái niệm và tài liệu cốt lõi của chủ đề này.\n\n"
            "## 1. Khái niệm nền tảng\n"
            "- [[Khái Niệm 1]]\n"
            "- [[Khái Niệm 2]]\n\n"
            "## 2. Tài liệu chủ chốt\n"
            "- references:: [[Giáo Trình Chính]]\n\n"
            "## 3. Câu hỏi nghiên cứu mở\n"
            "- ...\n"
        ),
    },
    {
        "template_id": "tpl_daily",
        "name": "Nhật ký Nghiên cứu (Daily Note)",
        "note_type": "daily",
        "description": "Nhật ký học thuật theo ngày, tự nối ngày hôm qua/ngày mai và gom ghi chép nhanh.",
        "body_md": (
            "---\n"
            "type: daily\n"
            "tags: [second-brain/daily]\n"
            "---\n\n"
            "## Trọng tâm hôm nay\n"
            "- [ ] Đọc và ghi chú tài liệu chính\n"
            "- [ ] Kết nối ít nhất 2 ghi chú cô lập vào đồ thị tri thức\n\n"
            "## Ghi chép nhanh & Phát hiện mới\n"
            "- \n\n"
            "## Tài liệu đã đọc\n"
            "- \n"
        ),
    },
    {
        "template_id": "tpl_fleeting",
        "name": "Ghi chú Nhanh (Fleeting / Inbox)",
        "note_type": "fleeting",
        "description": "Chụp nhanh suy nghĩ, trích dẫn hoặc câu hỏi để xử lý thành ghi chú vĩnh viễn sau.",
        "body_md": (
            "---\n"
            "type: fleeting\n"
            "tags: [second-brain/inbox]\n"
            "---\n\n"
            "Ghi nhanh ý tưởng hoặc câu hỏi tại đây, sau đó liên kết tới [[MOC]] hoặc tách thành ghi chú vĩnh viễn.\n"
        ),
    },
    {
        "template_id": "tpl_concept",
        "name": "Thẻ Khái niệm (Concept Card)",
        "note_type": "concept",
        "description": "Định nghĩa chuẩn xác một khái niệm, công thức, ví dụ và phân biệt với khái niệm gần.",
        "body_md": (
            "---\n"
            "type: concept\n"
            "aliases: []\n"
            "tags: [hoc-thuat/concept]\n"
            "---\n\n"
            "## Định nghĩa\n"
            "...\n\n"
            "## Ví dụ minh họa\n"
            "...\n\n"
            "## Phân biệt & So sánh\n"
            "- related:: [[Khái Niệm Gần]]\n"
            "- contradicts:: [[Khái Niệm Đối Lập]]\n"
        ),
    },
    {
        "template_id": "tpl_cornell",
        "name": "Ghi chú Học tập Cornell",
        "note_type": "literature",
        "description": "Cấu trúc Cornell gồm Từ khóa/Câu hỏi gợi nhớ (Cues), Nội dung bài giảng và Tóm tắt.",
        "body_md": (
            "---\n"
            "type: literature\n"
            "tags: [hoc-thuat/cornell]\n"
            "---\n\n"
            "## Câu hỏi gợi nhớ (Cues)\n"
            "- Khái niệm trọng tâm là gì?\n"
            "- Mối liên hệ với [[Chủ Đề Trước]]?\n\n"
            "## Ghi chép chi tiết (Notes)\n"
            "...\n\n"
            "## Tóm tắt cốt lõi (Summary)\n"
            "...\n"
        ),
    },
]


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


def parse_yaml_frontmatter(body_md: str) -> Tuple[Dict[str, Any], str]:
    """Phân tích khối YAML frontmatter chuẩn Obsidian (`--- ... ---`) thuần Python không cần PyYAML."""
    text = nfc(body_md or "")
    m = _FRONTMATTER_RE.match(text)
    if not m:
        return {}, text
    block = m.group(1)
    rest = text[m.end() :]
    props: Dict[str, Any] = {}
    cur_list_key: Optional[str] = None
    for raw_line in block.splitlines():
        line = raw_line.rstrip()
        if not line.strip() or line.strip().startswith("#"):
            continue
        list_m = re.match(r"^\s*-\s+(.*)$", line)
        if list_m and cur_list_key is not None:
            item = _parse_yaml_scalar(list_m.group(1))
            if not isinstance(props.get(cur_list_key), list):
                props[cur_list_key] = []
            if item != "":
                props[cur_list_key].append(item)
            continue
        kv_m = re.match(r"^([A-Za-z0-9_\-\u00C0-\u1EF9]+)\s*:\s*(.*)$", line)
        if kv_m:
            k = kv_m.group(1).strip().lower()
            v_raw = kv_m.group(2).strip()
            if not v_raw:
                props[k] = []
                cur_list_key = k
            else:
                props[k] = _parse_yaml_scalar(v_raw)
                cur_list_key = None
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


def parse_markdown_knowledge(body_md: str) -> Dict[str, Any]:
    """Phân tích toàn diện Markdown kiểu Obsidian: frontmatter, wikilinks có ngữ nghĩa, embeds, tags, aliases, headings & blocks."""
    raw = nfc(body_md or "")
    frontmatter, body_clean = parse_yaml_frontmatter(raw)
    masked = _mask_code_preserve_offsets(body_clean)

    # 1. Wikilinks, Embeds & Semantic Relations (`supports:: [[Target#Heading|Alias]]`)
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

        subpath = ""
        if m.group("subpath") is not None:
            subpath = nfc(body_clean[m.start("subpath") : m.end("subpath")]).strip()
        block_id = subpath[1:] if subpath.startswith("^") else ""
        heading = "" if subpath.startswith("^") else subpath

        alias_text = ""
        if m.group("alias") is not None:
            alias_text = nfc(body_clean[m.start("alias") : m.end("alias")]).strip()

        snippet = _extract_snippet(body_clean, m.start(), m.end())
        parsed_links.append(
            {
                "target": raw_target,
                "heading": heading,
                "block_id": block_id,
                "alias": alias_text,
                "relation": relation,
                "is_embed": is_embed,
                "context_snippet": snippet[:320],
            }
        )
        tkey = normalize_key(raw_target)
        seen_targets.setdefault(tkey, raw_target)

    # 2. Aliases từ YAML frontmatter (`aliases` / `alias`)
    aliases: List[str] = []
    for ak in ("aliases", "alias"):
        av = frontmatter.get(ak)
        if isinstance(av, list):
            for x in av:
                s = nfc(str(x)).strip()
                if s and s not in aliases:
                    aliases.append(s)
        elif isinstance(av, str) and av.strip():
            for piece in av.split(","):
                s = nfc(piece).strip()
                if s and s not in aliases:
                    aliases.append(s)

    # 3. Tags từ YAML frontmatter + Inline `#tag/subtag`
    tags_map: Dict[str, str] = {}
    for tk in ("tags", "tag"):
        tv = frontmatter.get(tk)
        if isinstance(tv, list):
            for x in tv:
                nt = normalize_tag_name(str(x))
                if nt:
                    tags_map.setdefault(normalize_key(nt), nt)
        elif isinstance(tv, str) and tv.strip():
            for piece in re.split(r"[,\s]+", tv):
                nt = normalize_tag_name(piece)
                if nt:
                    tags_map.setdefault(normalize_key(nt), nt)

    # Bỏ các heading `# ...` trước khi quét inline tag
    body_no_headings = re.sub(r"^#{1,6}\s+.*$", "", masked, flags=re.MULTILINE)
    for tm in _INLINE_TAG_RE.finditer(body_no_headings):
        cand = tm.group(1).rstrip(".,;:!?)")
        if not cand or cand.isdigit() or _HEX_COLOR_RE.match(cand):
            continue
        nt = normalize_tag_name(cand)
        if nt:
            tags_map.setdefault(normalize_key(nt), nt)

    # 4. Headings & Block IDs
    headings = [{"level": len(hm.group(1)), "text": nfc(hm.group(2)).strip()} for hm in _HEADING_RE.finditer(masked)]
    blocks = [bm.group(1) for bm in _BLOCK_ID_RE.finditer(masked)]

    # 5. Note type & word count
    fm_type = str(frontmatter.get("type") or frontmatter.get("note_type") or "").strip().lower()
    note_type = fm_type if fm_type in VALID_NOTE_TYPES else ""
    words = re.findall(r"[A-Za-z0-9\u00C0-\u1EF9]+", body_clean)

    return {
        "frontmatter": frontmatter,
        "body_without_frontmatter": body_clean,
        "links": list(seen_targets.values()),
        "parsed_links": parsed_links,
        "aliases": aliases,
        "tags": list(tags_map.values()),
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


class KnowledgeGraphEngine:
    """Động cơ Second Brain & Mạng lưới Tri thức KAS (tương thích 100% SQLite Schema v6)."""

    def __init__(self, db: Optional[StorageDB] = None) -> None:
        self._own = db is None
        self.db = db or StorageDB()
        self.astore = AcademicStore(self.db)
        self._ensure_builtin_templates()

    def close(self) -> None:
        if self._own:
            self.db.close()

    def __enter__(self) -> "KnowledgeGraphEngine":
        return self

    def __exit__(self, *args: Any) -> None:
        self.close()

    # -- Templates Second Brain ---------------------------------------------
    def _ensure_builtin_templates(self) -> None:
        now = now_utc_iso()
        with self.db._lock:
            existing = {r["template_id"] for r in self.db._conn.execute("SELECT template_id FROM note_templates").fetchall()}
            inserted = False
            for tpl in BUILTIN_TEMPLATES:
                if tpl["template_id"] not in existing:
                    self.db._conn.execute(
                        "INSERT INTO note_templates(template_id, name, note_type, description, body_md, is_builtin, updated_at) "
                        "VALUES (?, ?, ?, ?, ?, 1, ?)",
                        (tpl["template_id"], tpl["name"], tpl["note_type"], tpl["description"], tpl["body_md"], now),
                    )
                    inserted = True
            if inserted:
                self.db._conn.commit()

    def list_templates(self) -> List[Dict[str, Any]]:
        with self.db._lock:
            rows = self.db._conn.execute(
                "SELECT template_id, name, note_type, description, body_md, is_builtin, updated_at "
                "FROM note_templates ORDER BY is_builtin DESC, name ASC"
            ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["is_builtin"] = bool(d["is_builtin"])
            out.append(d)
        return out

    def upsert_template(
        self,
        name: str,
        body_md: str,
        *,
        note_type: str = "permanent",
        description: str = "",
        template_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        tid = str(template_id or "").strip() or f"tpl_{new_doc_uid()[:12]}"
        nt = note_type if note_type in VALID_NOTE_TYPES else "permanent"
        now = now_utc_iso()
        with self.db._lock:
            self.db._conn.execute(
                "INSERT INTO note_templates(template_id, name, note_type, description, body_md, is_builtin, updated_at) "
                "VALUES (?, ?, ?, ?, ?, 0, ?) "
                "ON CONFLICT(template_id) DO UPDATE SET name=excluded.name, note_type=excluded.note_type, "
                "description=excluded.description, body_md=excluded.body_md, updated_at=excluded.updated_at",
                (tid, nfc(name).strip() or "Mẫu ghi chú", nt, nfc(description), nfc(body_md), now),
            )
            self.db._conn.commit()
            row = self.db._conn.execute("SELECT * FROM note_templates WHERE template_id = ?", (tid,)).fetchone()
        res = dict(row) if row else {"template_id": tid}
        res["is_builtin"] = bool(res.get("is_builtin", 0))
        return res

    # -- FTS5 Notes Index & Resolution Maps ---------------------------------
    def _sync_note_fts(
        self,
        note_id: str,
        title: str,
        aliases: Sequence[str],
        tags: Sequence[str],
        body_md: str,
    ) -> None:
        title_clean = nfc(title or "")
        title_ascii = strip_accents(title_clean).lower()
        aliases_txt = " ".join(nfc(a) for a in aliases) + " " + strip_accents(" ".join(aliases)).lower()
        tags_txt = " ".join(nfc(t) for t in tags) + " " + strip_accents(" ".join(tags)).lower()
        body_ascii = strip_accents(nfc(body_md or "")).lower()
        with self.db._lock:
            self.db._conn.execute("DELETE FROM notes_fts WHERE note_id = ?", (note_id,))
            self.db._conn.execute(
                "INSERT INTO notes_fts(note_id, title, title_ascii, aliases, tags, body_ascii) VALUES (?, ?, ?, ?, ?, ?)",
                (note_id, title_clean, title_ascii, aliases_txt.strip(), tags_txt.strip(), body_ascii),
            )

    def _build_resolution_maps(self) -> Dict[str, Any]:
        """Xây bảng tra cứu nhanh Note (id/title/alias) và Document (doc_uid/item_id/name/stem/cite_key)."""
        note_by_id: Dict[str, Dict[str, Any]] = {}
        note_by_key: Dict[str, str] = {}
        doc_by_uid: Dict[str, Dict[str, Any]] = {}
        doc_by_key: Dict[str, str] = {}

        with self.db._lock:
            nrows = self.db._conn.execute(
                "SELECT note_id, doc_uid, title, note_type, aliases_json, tags_json, folder_path, is_pinned, word_count, daily_date, updated_at "
                "FROM notes"
            ).fetchall()
            for r in nrows:
                d = dict(r)
                try:
                    aliases = json.loads(d.get("aliases_json") or "[]")
                except Exception:
                    aliases = []
                d["aliases"] = aliases
                note_by_id[d["note_id"]] = d
                note_by_key[normalize_key(d["note_id"])] = d["note_id"]
                tkey = normalize_key(d["title"])
                if tkey:
                    note_by_key.setdefault(tkey, d["note_id"])
                for al in aliases:
                    akey = normalize_key(str(al))
                    if akey:
                        note_by_key.setdefault(akey, d["note_id"])

            drows = self.db._conn.execute(
                "SELECT d.doc_uid, d.item_id, COALESCE(i.name, d.item_id) AS name, "
                "COALESCE(i.parent_path, '') AS parent_path, COALESCE(i.mime_type, '') AS mime_type, "
                "COALESCE(d.is_starred, 0) AS is_starred, COALESCE(d.reading_status, 'unread') AS reading_status, "
                "COALESCE(c.cite_key, '') AS cite_key, COALESCE(c.title, '') AS cite_title "
                "FROM documents d LEFT JOIN items i ON i.id = d.item_id LEFT JOIN citations c ON c.doc_uid = d.doc_uid"
            ).fetchall()
            for r in drows:
                d = dict(r)
                uid = str(d["doc_uid"])
                doc_by_uid[uid] = d
                doc_by_key[normalize_key(uid)] = uid
                if d["item_id"]:
                    doc_by_key[normalize_key(d["item_id"])] = uid
                if d["name"]:
                    doc_by_key.setdefault(normalize_key(d["name"]), uid)
                    stem = Path(d["name"]).stem
                    if stem:
                        doc_by_key.setdefault(normalize_key(stem), uid)
                if d["cite_key"]:
                    doc_by_key.setdefault(normalize_key(d["cite_key"]), uid)
                if d["cite_title"]:
                    doc_by_key.setdefault(normalize_key(d["cite_title"]), uid)

            # Bổ sung cả các tệp trong `items` chưa có bản ghi `documents`
            irows = self.db._conn.execute(
                "SELECT id, name, parent_path, mime_type FROM items WHERE mime_type != 'application/vnd.google-apps.folder'"
            ).fetchall()
            item_by_key: Dict[str, Dict[str, Any]] = {}
            for ir in irows:
                idict = dict(ir)
                nm = str(idict["name"] or "")
                for k in (normalize_key(idict["id"]), normalize_key(nm), normalize_key(Path(nm).stem)):
                    if k and k not in doc_by_key:
                        item_by_key.setdefault(k, idict)

        return {
            "note_by_id": note_by_id,
            "note_by_key": note_by_key,
            "doc_by_uid": doc_by_uid,
            "doc_by_key": doc_by_key,
            "item_by_key": item_by_key,
        }

    def resolve_target(self, raw_target: str, maps: Optional[Dict[str, Any]] = None) -> Tuple[str, str, str]:
        """Phân giải chuỗi mục tiêu `[[Target]]` → `(target_kind, target_id, display_label)`."""
        m = maps or self._build_resolution_maps()
        clean = nfc(str(raw_target or "")).strip()
        if not clean:
            return "unresolved", "", ""
        # Hỗ trợ tiền tố rõ ràng `doc:...` hoặc `note:...`
        if clean.lower().startswith("note:"):
            sub = clean[5:].strip()
            nid = m["note_by_key"].get(normalize_key(sub))
            if nid:
                return "note", nid, str(m["note_by_id"][nid]["title"])
            return "unresolved", normalize_key(sub), sub
        if clean.lower().startswith("doc:"):
            sub = clean[4:].strip()
            uid = m["doc_by_key"].get(normalize_key(sub))
            if uid:
                return "doc", uid, str(m["doc_by_uid"][uid]["name"])
            it = m["item_by_key"].get(normalize_key(sub))
            if it:
                uid = self.astore.resolve_doc_uid(it["id"])
                return "doc", uid, str(it["name"])
            return "unresolved", normalize_key(sub), sub

        key = normalize_key(clean)
        # 1. Ưu tiên khớp Ghi chú (theo title, note_id, alias)
        if key in m["note_by_key"]:
            nid = m["note_by_key"][key]
            return "note", nid, str(m["note_by_id"][nid]["title"])
        # 2. Khớp Tài liệu trong `documents` / `citations`
        if key in m["doc_by_key"]:
            uid = m["doc_by_key"][key]
            return "doc", uid, str(m["doc_by_uid"][uid]["name"])
        # 3. Khớp Tệp trong `items` (tự sinh `doc_uid` bền vững khi được liên kết!)
        if key in m["item_by_key"]:
            it = m["item_by_key"][key]
            uid = self.astore.resolve_doc_uid(it["id"])
            m["doc_by_key"][key] = uid
            m["doc_by_uid"][uid] = {
                "doc_uid": uid,
                "item_id": it["id"],
                "name": it["name"],
                "parent_path": it["parent_path"],
                "mime_type": it["mime_type"],
                "is_starred": 0,
                "reading_status": "unread",
                "cite_key": "",
                "cite_title": "",
            }
            return "doc", uid, str(it["name"])
        # 4. Nút mờ (Ghost / Unresolved — kiểu Obsidian)
        return "unresolved", key, clean

    # -- Đồng bộ cạnh Knowledge Graph ---------------------------------------
    def sync_note_links(self, note_id: str, *, maps: Optional[Dict[str, Any]] = None) -> int:
        """Đồng bộ toàn bộ cạnh đi từ 1 ghi chú vào `knowledge_links` và tự phân giải nút mờ trỏ tới ghi chú này."""
        with self.db._lock:
            row = self.db._conn.execute("SELECT * FROM notes WHERE note_id = ?", (note_id,)).fetchone()
        if not row:
            return 0
        d = dict(row)
        parsed = parse_markdown_knowledge(d.get("body_md") or "")
        m = maps or self._build_resolution_maps()
        now = now_utc_iso()

        edges_to_insert: List[Tuple[Any, ...]] = []
        seen_edge: Set[Tuple[str, str, str, str]] = set()

        # 1. Cạnh từ [[Wikilinks]], ![[Embeds]] và relation:: [[Target]]
        for pl in parsed["parsed_links"]:
            tkind, tid, _ = self.resolve_target(pl["target"], maps=m)
            if tkind == "note" and tid == note_id:
                continue  # bỏ qua tự liên kết chính mình
            dedup_key = (tkind, tid, pl["relation"], pl["heading"] or pl["block_id"])
            if dedup_key in seen_edge:
                continue
            seen_edge.add(dedup_key)
            edges_to_insert.append(
                (
                    "note",
                    note_id,
                    tkind,
                    tid,
                    pl["target"],
                    pl["heading"] or (f"^{pl['block_id']}" if pl["block_id"] else ""),
                    pl["alias"],
                    pl["relation"],
                    pl["context_snippet"],
                    1.2 if pl["relation"] in {"supports", "contradicts", "extends", "part_of"} else 1.0,
                    0,
                    now,
                    now,
                )
            )

        # 2. Cạnh `annotates` nối Literature/Reading Note với tài liệu kho (`doc_uid`)
        doc_uid = str(d.get("doc_uid") or "").strip()
        if doc_uid:
            dedup_doc = ("doc", doc_uid, "annotates", "")
            if dedup_doc not in seen_edge:
                seen_edge.add(dedup_doc)
                edges_to_insert.append(
                    ("note", note_id, "doc", doc_uid, doc_uid, "", "", "annotates", f"Ghi chú gắn với tài liệu {doc_uid}", 1.1, 0, now, now)
                )

        # 3. Các khóa chuẩn hóa của ghi chú hiện tại để tự nâng cấp nút mờ (`unresolved` → `note`)
        self_keys: Set[str] = {normalize_key(d["title"]), normalize_key(note_id)}
        try:
            for al in json.loads(d.get("aliases_json") or "[]"):
                ak = normalize_key(str(al))
                if ak:
                    self_keys.add(ak)
        except Exception:
            pass
        self_keys.discard("")

        with self.db._lock:
            self.db._conn.execute(
                "DELETE FROM knowledge_links WHERE source_kind = 'note' AND source_id = ? AND is_manual = 0",
                (note_id,),
            )
            if edges_to_insert:
                self.db._conn.executemany(
                    "INSERT INTO knowledge_links("
                    "source_kind, source_id, target_kind, target_id, target_raw, target_heading, alias_text, "
                    "relation, context_snippet, weight, is_manual, created_at, updated_at"
                    ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    edges_to_insert,
                )
            # Tự động phân giải các liên kết mờ trước đó trỏ tới tiêu đề/bí danh của ghi chú này!
            if self_keys:
                ph = ",".join("?" for _ in self_keys)
                self.db._conn.execute(
                    f"UPDATE knowledge_links SET target_kind = 'note', target_id = ?, updated_at = ? "
                    f"WHERE target_kind = 'unresolved' AND target_id IN ({ph}) AND NOT (source_kind = 'note' AND source_id = ?)",
                    [note_id, now, *sorted(self_keys), note_id],
                )
            self.db._conn.commit()
        return len(edges_to_insert)

    def sync_annotation_links(self, ann_id: Optional[str] = None, *, maps: Optional[Dict[str, Any]] = None) -> int:
        """Trích xuất `[[Wikilinks]]` trong ghi chú lề (Highlight/Annotation) để nối Tài liệu ↔ Ghi chú/Tài liệu."""
        m = maps or self._build_resolution_maps()
        now = now_utc_iso()
        with self.db._lock:
            if ann_id:
                rows = self.db._conn.execute(
                    "SELECT ann_id, doc_uid, note_md, quote_text, locator FROM annotations WHERE ann_id = ?",
                    (ann_id,),
                ).fetchall()
            else:
                rows = self.db._conn.execute(
                    "SELECT ann_id, doc_uid, note_md, quote_text, locator FROM annotations"
                ).fetchall()
        total = 0
        with self.db._lock:
            for r in rows:
                aid = str(r["ann_id"])
                uid = str(r["doc_uid"] or "").strip()
                self.db._conn.execute(
                    "DELETE FROM knowledge_links WHERE source_kind = 'annotation' AND source_id = ? AND is_manual = 0",
                    (aid,),
                )
                if not uid:
                    continue
                parsed = parse_markdown_knowledge(str(r["note_md"] or ""))
                for pl in parsed["parsed_links"]:
                    tkind, tid, _ = self.resolve_target(pl["target"], maps=m)
                    if tkind == "doc" and tid == uid:
                        continue
                    snippet = pl["context_snippet"] or str(r["quote_text"] or "")[:200]
                    self.db._conn.execute(
                        "INSERT INTO knowledge_links("
                        "source_kind, source_id, target_kind, target_id, target_raw, target_heading, alias_text, "
                        "relation, context_snippet, weight, is_manual, created_at, updated_at"
                        ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?)",
                        (
                            "annotation",
                            aid,
                            tkind,
                            tid,
                            pl["target"],
                            pl["heading"],
                            pl["alias"],
                            pl["relation"],
                            f"[{r['locator'] or 'highlight'}] {snippet}"[:320],
                            0.9,
                            now,
                            now,
                        ),
                    )
                    total += 1
            self.db._conn.commit()
        return total

    # -- Quản lý Ghi chú Second Brain ---------------------------------------
    def upsert_note(
        self,
        title: str,
        body_md: str,
        *,
        doc_uid_or_item_id: str = "",
        note_type: str = "",
        aliases: Optional[Sequence[str]] = None,
        tags: Optional[Sequence[str]] = None,
        properties: Optional[Dict[str, Any]] = None,
        folder_path: str = "",
        is_pinned: Optional[bool] = None,
        daily_date: str = "",
        obsidian_rel_path: str = "",
        note_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Tạo/cập nhật Ghi chú Second Brain (tự tách frontmatter, [[Wikilinks]], #tags, aliases & cập nhật FTS5 + Graph)."""
        nid = str(note_id or "").strip() or f"note_{new_doc_uid()[:14]}"
        clean_title = nfc(title or "Ghi chú mới").strip()[:160]
        clean_body = nfc(body_md or "")
        parsed = parse_markdown_knowledge(clean_body)

        # Gộp siêu dữ liệu từ tham số truyền vào và YAML frontmatter
        fm = dict(parsed["frontmatter"])
        merged_props = {**fm, **(properties or {})}

        eff_type = str(note_type or "").strip().lower()
        if eff_type not in VALID_NOTE_TYPES:
            eff_type = parsed["note_type"] or ""
        if eff_type not in VALID_NOTE_TYPES:
            eff_type = "daily" if daily_date else ("literature" if doc_uid_or_item_id else "permanent")

        alias_set: Dict[str, str] = {}
        for a in [*parsed["aliases"], *(aliases or [])]:
            sa = nfc(str(a)).strip()
            if sa and normalize_key(sa) != normalize_key(clean_title):
                alias_set.setdefault(normalize_key(sa), sa)
        merged_aliases = list(alias_set.values())

        tag_set: Dict[str, str] = {}
        for t in [*parsed["tags"], *(tags or [])]:
            nt = normalize_tag_name(str(t))
            if nt:
                tag_set.setdefault(normalize_key(nt), nt)
        merged_tags = list(tag_set.values())

        raw_doc = str(doc_uid_or_item_id or merged_props.get("doc_uid") or "").strip()
        uid = self.astore.resolve_doc_uid(raw_doc) if raw_doc else ""
        now = now_utc_iso()

        with self.db._lock:
            old = self.db._conn.execute(
                "SELECT created_at, is_pinned, folder_path, daily_date, obsidian_rel_path FROM notes WHERE note_id = ?",
                (nid,),
            ).fetchone()
            created = old["created_at"] if old else now
            eff_pinned = (1 if is_pinned else 0) if is_pinned is not None else (int(old["is_pinned"]) if old else 0)
            eff_folder = nfc(folder_path).strip("/") if folder_path else (str(old["folder_path"]) if old else "")
            eff_daily = str(daily_date or merged_props.get("date") or (old["daily_date"] if old else "") or "").strip()[:16]
            eff_obs = str(obsidian_rel_path or (old["obsidian_rel_path"] if old else "") or "").strip()

            self.db._conn.execute(
                "INSERT INTO notes("
                "note_id, doc_uid, title, body_md, links_json, obsidian_rel_path, "
                "note_type, aliases_json, tags_json, properties_json, folder_path, word_count, is_pinned, daily_date, "
                "created_at, updated_at"
                ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(note_id) DO UPDATE SET "
                "doc_uid=excluded.doc_uid, title=excluded.title, body_md=excluded.body_md, "
                "links_json=excluded.links_json, obsidian_rel_path=excluded.obsidian_rel_path, "
                "note_type=excluded.note_type, aliases_json=excluded.aliases_json, tags_json=excluded.tags_json, "
                "properties_json=excluded.properties_json, folder_path=excluded.folder_path, "
                "word_count=excluded.word_count, is_pinned=excluded.is_pinned, daily_date=excluded.daily_date, "
                "updated_at=excluded.updated_at",
                (
                    nid,
                    uid,
                    clean_title,
                    clean_body,
                    json.dumps(parsed["links"], ensure_ascii=False),
                    eff_obs,
                    eff_type,
                    json.dumps(merged_aliases, ensure_ascii=False),
                    json.dumps(merged_tags, ensure_ascii=False),
                    json.dumps(merged_props, ensure_ascii=False),
                    eff_folder,
                    int(parsed["word_count"]),
                    eff_pinned,
                    eff_daily,
                    created,
                    now,
                ),
            )
            # Đảm bảo mọi #tag xuất hiện trong ghi chú cũng được đăng ký vào bảng `tags` chung của KAS
            for tg in merged_tags:
                parent = tg.rsplit("/", 1)[0] if "/" in tg else ""
                self.db._conn.execute(
                    "INSERT OR IGNORE INTO tags(name, color, parent_tag, created_at) VALUES (?, '#0ea5e9', ?, ?)",
                    (tg, parent, now),
                )
            self.db._conn.commit()

        self._sync_note_fts(nid, clean_title, merged_aliases, merged_tags, clean_body)
        self.sync_note_links(nid)
        return self.get_note(nid) or {"note_id": nid, "title": clean_title}

    def _hydrate_note_row(self, row: Any) -> Dict[str, Any]:
        d = dict(row)
        for jcol, out_key, default in (
            ("links_json", "links", []),
            ("aliases_json", "aliases", []),
            ("tags_json", "tags", []),
            ("properties_json", "properties", {}),
        ):
            raw = d.pop(jcol, None)
            try:
                d[out_key] = json.loads(raw) if raw else default
            except Exception:
                d[out_key] = default
        d["is_pinned"] = bool(d.get("is_pinned", 0))
        d["note_type"] = d.get("note_type") or "permanent"
        d["word_count"] = int(d.get("word_count") or 0)
        return d

    def get_note(self, note_id_or_title: str) -> Optional[Dict[str, Any]]:
        key = nfc(str(note_id_or_title or "")).strip()
        if not key:
            return None
        with self.db._lock:
            row = self.db._conn.execute(
                "SELECT * FROM notes WHERE note_id = ? OR LOWER(title) = LOWER(?) LIMIT 1",
                (key, key),
            ).fetchone()
            if not row:
                # Thử so khớp không dấu hoặc qua aliases
                norm_k = normalize_key(key)
                for cand in self.db._conn.execute("SELECT * FROM notes").fetchall():
                    if normalize_key(cand["title"]) == norm_k:
                        row = cand
                        break
                    try:
                        als = json.loads(cand["aliases_json"] or "[]")
                    except Exception:
                        als = []
                    if any(normalize_key(str(a)) == norm_k for a in als):
                        row = cand
                        break
        if not row:
            return None
        note = self._hydrate_note_row(row)
        nid = str(note["note_id"])
        ctx = self.get_node_context("note", nid, include_suggestions=False)
        note["outgoing_links"] = ctx["outgoing_links"]
        note["backlinks"] = ctx["backlinks"]
        note["unlinked_mentions"] = ctx["unlinked_mentions"]
        parsed = parse_markdown_knowledge(note.get("body_md") or "")
        note["headings"] = parsed["headings"]
        note["blocks"] = parsed["blocks"]
        if note.get("doc_uid"):
            doc = self.db.get_document(note["doc_uid"])
            note["document"] = doc
        return note

    def list_notes(
        self,
        *,
        note_type: str = "",
        tag: str = "",
        q: str = "",
        pinned_only: bool = False,
        doc_uid_or_item_id: str = "",
        folder_path: str = "",
        limit: int = 200,
    ) -> List[Dict[str, Any]]:
        uid = ""
        if str(doc_uid_or_item_id or "").strip():
            doc = self.db.get_document(doc_uid_or_item_id)
            uid = str(doc["doc_uid"]) if doc and doc.get("doc_uid") else str(doc_uid_or_item_id).strip()

        matched_ids: Optional[Set[str]] = None
        if q.strip():
            found = self.search_entities(q, limit=max(50, limit), include_docs=False, include_notes=True)
            matched_ids = {r["id"] for r in found}
            if not matched_ids:
                return []

        with self.db._lock:
            sql = "SELECT * FROM notes WHERE 1=1"
            params: List[Any] = []
            if uid:
                sql += " AND doc_uid = ?"
                params.append(uid)
            if note_type.strip():
                sql += " AND note_type = ?"
                params.append(note_type.strip().lower())
            if pinned_only:
                sql += " AND is_pinned = 1"
            if folder_path.strip():
                fp = nfc(folder_path).strip("/")
                sql += " AND (folder_path = ? OR folder_path LIKE ?)"
                params.extend([fp, fp + "/%"])
            sql += " ORDER BY is_pinned DESC, updated_at DESC LIMIT ?"
            params.append(max(1, min(1000, int(limit))))
            rows = self.db._conn.execute(sql, params).fetchall()

            # Đếm outgoing & backlink theo lô (0 truy vấn N+1)
            out_counts: Dict[str, int] = {}
            in_counts: Dict[str, int] = {}
            for r in self.db._conn.execute(
                "SELECT source_id, COUNT(*) AS cnt FROM knowledge_links WHERE source_kind = 'note' GROUP BY source_id"
            ).fetchall():
                out_counts[str(r["source_id"])] = int(r["cnt"])
            for r in self.db._conn.execute(
                "SELECT target_id, COUNT(*) AS cnt FROM knowledge_links WHERE target_kind = 'note' GROUP BY target_id"
            ).fetchall():
                in_counts[str(r["target_id"])] = int(r["cnt"])

        tag_norm = normalize_key(normalize_tag_name(tag)) if tag.strip() else ""
        out: List[Dict[str, Any]] = []
        for r in rows:
            d = self._hydrate_note_row(r)
            if matched_ids is not None and d["note_id"] not in matched_ids:
                continue
            if tag_norm:
                ntags = [normalize_key(t) for t in d.get("tags", [])]
                if not any(nt == tag_norm or nt.startswith(tag_norm + "/") for nt in ntags):
                    continue
            d["out_count"] = out_counts.get(d["note_id"], 0)
            d["backlink_count"] = in_counts.get(d["note_id"], 0)
            out.append(d)
        return out

    def delete_note(self, note_id: str) -> bool:
        with self.db._lock:
            row = self.db._conn.execute("SELECT title FROM notes WHERE note_id = ?", (note_id,)).fetchone()
            if not row:
                return False
            title = str(row["title"])
            norm_title = normalize_key(title)
            now = now_utc_iso()
            self.db._conn.execute("DELETE FROM notes WHERE note_id = ?", (note_id,))
            self.db._conn.execute("DELETE FROM notes_fts WHERE note_id = ?", (note_id,))
            self.db._conn.execute(
                "DELETE FROM knowledge_links WHERE source_kind = 'note' AND source_id = ?",
                (note_id,),
            )
            # Chuyển các liên kết đến ghi chú vừa xóa thành nút mờ (unresolved) để không mất vết liên kết!
            self.db._conn.execute(
                "UPDATE knowledge_links SET target_kind = 'unresolved', target_id = ?, updated_at = ? "
                "WHERE target_kind = 'note' AND target_id = ? AND is_manual = 0",
                (norm_title, now, note_id),
            )
            self.db._conn.execute(
                "DELETE FROM knowledge_links WHERE target_kind = 'note' AND target_id = ? AND is_manual = 1",
                (note_id,),
            )
            self.db._conn.commit()
        return True

    def rename_note(self, note_id_or_title: str, new_title: str) -> Dict[str, Any]:
        """Đổi tên ghi chú an toàn kiểu Obsidian: tự động cập nhật mọi `[[Tên Cũ]]` → `[[Tên Mới]]` trên toàn bộ ghi chú."""
        clean_new = nfc(new_title or "").strip()[:160]
        if not clean_new:
            raise ValueError("Tiêu đề mới không được để trống.")
        cur = self.get_note(note_id_or_title)
        if not cur:
            raise KeyError(f"Không tìm thấy ghi chú `{note_id_or_title}`.")
        nid = str(cur["note_id"])
        old_title = str(cur["title"])
        if old_title == clean_new:
            return {"ok": True, "note": cur, "old_title": old_title, "new_title": clean_new, "updated_notes_count": 0, "updated_note_ids": []}

        now = now_utc_iso()
        updated_ids: List[str] = []
        total_replacements = 0
        with self.db._lock:
            self.db._conn.execute("UPDATE notes SET title = ?, updated_at = ? WHERE note_id = ?", (clean_new, now, nid))
            all_notes = self.db._conn.execute("SELECT note_id, title, body_md, aliases_json, tags_json FROM notes").fetchall()
            for r in all_notes:
                body = str(r["body_md"] or "")
                new_body, cnt = _rewrite_wikilinks_on_rename(body, old_title, clean_new)
                if cnt > 0:
                    parsed = parse_markdown_knowledge(new_body)
                    self.db._conn.execute(
                        "UPDATE notes SET body_md = ?, links_json = ?, word_count = ?, updated_at = ? WHERE note_id = ?",
                        (new_body, json.dumps(parsed["links"], ensure_ascii=False), parsed["word_count"], now, r["note_id"]),
                    )
                    updated_ids.append(str(r["note_id"]))
                    total_replacements += cnt
            self.db._conn.commit()

        # Re-index FTS & links cho ghi chú đổi tên và mọi ghi chú bị sửa link
        maps = self._build_resolution_maps()
        for affected in [nid, *updated_ids]:
            with self.db._lock:
                ar = self.db._conn.execute("SELECT note_id, title, body_md, aliases_json, tags_json FROM notes WHERE note_id = ?", (affected,)).fetchone()
            if ar:
                self._sync_note_fts(
                    str(ar["note_id"]),
                    str(ar["title"]),
                    json.loads(ar["aliases_json"] or "[]"),
                    json.loads(ar["tags_json"] or "[]"),
                    str(ar["body_md"] or ""),
                )
                self.sync_note_links(str(ar["note_id"]), maps=maps)

        return {
            "ok": True,
            "note": self.get_note(nid),
            "old_title": old_title,
            "new_title": clean_new,
            "updated_notes_count": len(updated_ids),
            "total_replacements": total_replacements,
            "updated_note_ids": updated_ids,
        }

    # -- Liên kết tường minh có ngữ nghĩa (Document ↔ Document, Note ↔ Document) --
    def create_link(
        self,
        source_kind: str,
        source_id: str,
        target_kind: str,
        target_id: str,
        *,
        relation: str = "references",
        context_snippet: str = "",
        weight: float = 1.2,
    ) -> Dict[str, Any]:
        """Tạo liên kết trực tiếp có ngữ nghĩa giữa bất kỳ 2 tài liệu hoặc ghi chú nào."""
        sk = str(source_kind or "note").strip().lower()
        tk = str(target_kind or "note").strip().lower()
        if sk not in {"note", "doc"}:
            raise ValueError(f"source_kind không hợp lệ: `{sk}` (chỉ nhận `note` hoặc `doc`).")
        if tk not in {"note", "doc", "unresolved"}:
            raise ValueError(f"target_kind không hợp lệ: `{tk}` (chỉ nhận `note`, `doc` hoặc `unresolved`).")
        rel = _TYPED_REL_ALIASES.get(strip_accents(relation or "references").lower(), str(relation or "references").strip().lower())
        if rel not in VALID_RELATIONS:
            raise ValueError(f"Quan hệ liên kết không hợp lệ: `{relation}`. Hợp lệ: {', '.join(VALID_RELATIONS)}")

        sid = self.astore.resolve_doc_uid(source_id) if sk == "doc" else str(source_id).strip()
        tid = self.astore.resolve_doc_uid(target_id) if tk == "doc" else str(target_id).strip()
        if not sid or not tid:
            raise ValueError("Thiếu `source_id` hoặc `target_id`.")
        if sk == tk and sid == tid:
            raise ValueError("Không thể tự liên kết một thực thể với chính nó.")

        now = now_utc_iso()
        with self.db._lock:
            existing = self.db._conn.execute(
                "SELECT link_id FROM knowledge_links "
                "WHERE source_kind = ? AND source_id = ? AND target_kind = ? AND target_id = ? AND relation = ? AND is_manual = 1",
                (sk, sid, tk, tid, rel),
            ).fetchone()
            if existing:
                lid = int(existing["link_id"])
                self.db._conn.execute(
                    "UPDATE knowledge_links SET context_snippet = ?, weight = ?, updated_at = ? WHERE link_id = ?",
                    (nfc(context_snippet)[:320], float(weight), now, lid),
                )
            else:
                cur = self.db._conn.execute(
                    "INSERT INTO knowledge_links("
                    "source_kind, source_id, target_kind, target_id, target_raw, target_heading, alias_text, "
                    "relation, context_snippet, weight, is_manual, created_at, updated_at"
                    ") VALUES (?, ?, ?, ?, ?, '', '', ?, ?, ?, 1, ?, ?)",
                    (sk, sid, tk, tid, tid, rel, nfc(context_snippet)[:320], float(weight), now, now),
                )
                lid = int(cur.lastrowid or 0)
            self.db._conn.commit()
            row = self.db._conn.execute("SELECT * FROM knowledge_links WHERE link_id = ?", (lid,)).fetchone()
        return {"ok": True, "link": dict(row) if row else {"link_id": lid}}

    def delete_link(self, link_id: int) -> bool:
        with self.db._lock:
            cur = self.db._conn.execute("DELETE FROM knowledge_links WHERE link_id = ?", (int(link_id),))
            self.db._conn.commit()
        return cur.rowcount > 0

    def list_links(
        self,
        *,
        source_id: str = "",
        target_id: str = "",
        relation: str = "",
        manual_only: bool = False,
        limit: int = 300,
    ) -> List[Dict[str, Any]]:
        with self.db._lock:
            sql = "SELECT * FROM knowledge_links WHERE 1=1"
            params: List[Any] = []
            if source_id.strip():
                sql += " AND source_id = ?"
                params.append(source_id.strip())
            if target_id.strip():
                sql += " AND target_id = ?"
                params.append(target_id.strip())
            if relation.strip():
                sql += " AND relation = ?"
                params.append(relation.strip().lower())
            if manual_only:
                sql += " AND is_manual = 1"
            sql += " ORDER BY updated_at DESC, link_id DESC LIMIT ?"
            params.append(max(1, min(1000, int(limit))))
            rows = self.db._conn.execute(sql, params).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["is_manual"] = bool(d["is_manual"])
            out.append(d)
        return out

    # -- Tìm kiếm hợp nhất (FTS5 Notes + Vault Docs cho [[ Autocomplete) -----
    def search_entities(
        self,
        query: str,
        *,
        limit: int = 25,
        include_docs: bool = True,
        include_notes: bool = True,
    ) -> List[Dict[str, Any]]:
        q_raw = nfc(query or "").strip()
        q_norm = normalize_key(q_raw)
        lim = max(1, min(200, int(limit)))
        results: List[Dict[str, Any]] = []

        if include_notes:
            with self.db._lock:
                if not q_norm:
                    nrows = self.db._conn.execute(
                        "SELECT note_id, title, note_type, tags_json, aliases_json, updated_at "
                        "FROM notes ORDER BY is_pinned DESC, updated_at DESC LIMIT ?",
                        (lim,),
                    ).fetchall()
                elif self.db.has_notes_fts:
                    tokens = [t for t in re.findall(r"[a-z0-9]+", q_norm) if t]
                    fts_q = " ".join(f"{t}*" for t in tokens) if tokens else ""
                    if fts_q:
                        try:
                            nrows = self.db._conn.execute(
                                "SELECT n.note_id, n.title, n.note_type, n.tags_json, n.aliases_json, n.updated_at "
                                "FROM notes_fts f JOIN notes n ON n.note_id = f.note_id "
                                "WHERE notes_fts MATCH ? LIMIT ?",
                                (fts_q, lim),
                            ).fetchall()
                        except Exception:
                            nrows = []
                    else:
                        nrows = []
                    if not nrows:
                        like = f"%{q_norm}%"
                        nrows = self.db._conn.execute(
                            "SELECT note_id, title, note_type, tags_json, aliases_json, updated_at "
                            "FROM notes WHERE LOWER(title) LIKE ? OR LOWER(body_md) LIKE ? OR LOWER(tags_json) LIKE ? "
                            "ORDER BY updated_at DESC LIMIT ?",
                            (like, like, like, lim),
                        ).fetchall()
                else:
                    like = f"%{q_norm}%"
                    nrows = self.db._conn.execute(
                        "SELECT n.note_id, n.title, n.note_type, n.tags_json, n.aliases_json, n.updated_at "
                        "FROM notes_fts f JOIN notes n ON n.note_id = f.note_id "
                        "WHERE f.title_ascii LIKE ? OR f.aliases LIKE ? OR f.tags LIKE ? OR f.body_ascii LIKE ? LIMIT ?",
                        (like, like, like, like, lim),
                    ).fetchall()
            for r in nrows:
                title = str(r["title"])
                score = 100 if normalize_key(title) == q_norm else (80 if q_norm and q_norm in normalize_key(title) else 50)
                results.append(
                    {
                        "kind": "note",
                        "id": str(r["note_id"]),
                        "canonical_id": _node_canonical_id("note", str(r["note_id"])),
                        "title": title,
                        "subtitle": str(r["note_type"] or "permanent"),
                        "tags": json.loads(r["tags_json"] or "[]"),
                        "aliases": json.loads(r["aliases_json"] or "[]"),
                        "insert_text": f"[[{title}]]",
                        "score": score,
                    }
                )

        if include_docs:
            with self.db._lock:
                if not q_norm:
                    drows = self.db._conn.execute(
                        "SELECT i.id AS item_id, i.name, i.parent_path, COALESCE(d.doc_uid, '') AS doc_uid "
                        "FROM items i LEFT JOIN documents d ON d.item_id = i.id "
                        "WHERE i.mime_type != 'application/vnd.google-apps.folder' "
                        "ORDER BY i.modified_time DESC LIMIT ?",
                        (lim,),
                    ).fetchall()
                else:
                    like = f"%{q_norm}%"
                    drows = self.db._conn.execute(
                        "SELECT i.id AS item_id, i.name, i.parent_path, COALESCE(d.doc_uid, '') AS doc_uid "
                        "FROM items i LEFT JOIN documents d ON d.item_id = i.id "
                        "WHERE i.mime_type != 'application/vnd.google-apps.folder' "
                        "AND (i.name_ascii LIKE ? OR LOWER(i.name) LIKE ? OR LOWER(i.parent_path) LIKE ?) "
                        "ORDER BY i.modified_time DESC LIMIT ?",
                        (like, like, like, lim),
                    ).fetchall()
            for r in drows:
                nm = str(r["name"])
                stem = Path(nm).stem or nm
                uid = str(r["doc_uid"] or r["item_id"])
                score = 90 if normalize_key(stem) == q_norm else (70 if q_norm and q_norm in normalize_key(nm) else 40)
                results.append(
                    {
                        "kind": "doc",
                        "id": uid,
                        "item_id": str(r["item_id"]),
                        "canonical_id": _node_canonical_id("doc", uid),
                        "title": nm,
                        "subtitle": str(r["parent_path"] or "/"),
                        "tags": [],
                        "aliases": [],
                        "insert_text": f"[[{stem}]]",
                        "score": score,
                    }
                )

        results.sort(key=lambda x: (-int(x["score"]), x["title"].lower()))
        return results[:lim]

    # -- Đề cập chưa liên kết (Unlinked Mentions) + Chuyển đổi 1 chạm -------
    def find_unlinked_mentions(self, kind: str, node_id: str, limit: int = 25) -> List[Dict[str, Any]]:
        """Tìm các ghi chú có nhắc tới tiêu đề/bí danh của nút hiện tại nhưng chưa đặt trong `[[...]]`."""
        terms: List[str] = []
        exclude_note_id = ""
        if kind == "note":
            exclude_note_id = node_id
            with self.db._lock:
                r = self.db._conn.execute("SELECT title, aliases_json FROM notes WHERE note_id = ?", (node_id,)).fetchone()
            if not r:
                return []
            terms.append(str(r["title"]))
            try:
                terms.extend(str(a) for a in json.loads(r["aliases_json"] or "[]"))
            except Exception:
                pass
        elif kind == "doc":
            doc = self.db.get_document(node_id)
            if not doc:
                return []
            nm = str(doc.get("name") or "")
            stem = Path(nm).stem
            if stem:
                terms.append(stem)
            cit = self.astore.get_citation(str(doc.get("doc_uid") or node_id))
            if cit and cit.get("cite_key"):
                terms.append(str(cit["cite_key"]))
        else:
            return []

        clean_terms = [t.strip() for t in terms if len(t.strip()) >= 3]
        if not clean_terms:
            return []

        with self.db._lock:
            notes = self.db._conn.execute("SELECT note_id, title, body_md, updated_at FROM notes").fetchall()

        mentions: List[Dict[str, Any]] = []
        for nr in notes:
            if str(nr["note_id"]) == exclude_note_id:
                continue
            body = nfc(str(nr["body_md"] or ""))
            if not body:
                continue
            _, body_no_fm = parse_yaml_frontmatter(body)
            masked = _mask_code_preserve_offsets(body_no_fm)
            # Che luôn các [[...]] hiện có để chỉ bắt phần CHƯA liên kết
            chars = list(masked)
            for wm in _WIKILINK_FULL_RE.finditer(masked):
                for idx in range(wm.start(), wm.end()):
                    if chars[idx] != "\n":
                        chars[idx] = " "
            unlinked_view = "".join(chars)

            for term in clean_terms:
                pat = re.compile(r"(?<!\w)" + re.escape(term) + r"(?!\w)", re.IGNORECASE)
                found = pat.search(unlinked_view)
                if found:
                    snippet = _extract_snippet(body_no_fm, found.start(), found.end())
                    mentions.append(
                        {
                            "source_note_id": str(nr["note_id"]),
                            "source_title": str(nr["title"]),
                            "matched_term": term,
                            "context_snippet": snippet[:280],
                            "updated_at": str(nr["updated_at"]),
                        }
                    )
                    break
            if len(mentions) >= limit:
                break
        return mentions

    def convert_unlinked_mention(self, source_note_id: str, target_title: str, *, matched_term: str = "") -> Dict[str, Any]:
        """Chuyển đổi 1 đề cập chưa liên kết trong `source_note_id` thành `[[Target]]` (hoặc `[[Target|Term]]`)."""
        with self.db._lock:
            row = self.db._conn.execute("SELECT * FROM notes WHERE note_id = ?", (source_note_id,)).fetchone()
        if not row:
            raise KeyError(f"Không tìm thấy ghi chú nguồn `{source_note_id}`.")
        body = nfc(str(row["body_md"] or ""))
        term = nfc(matched_term or target_title).strip()
        target_clean = nfc(target_title).strip()
        if not term or not target_clean:
            raise ValueError("Thiếu từ khóa cần chuyển thành liên kết.")

        fm_match = _FRONTMATTER_RE.match(body)
        offset = fm_match.end() if fm_match else 0
        body_part = body[offset:]
        masked = _mask_code_preserve_offsets(body_part)
        chars = list(masked)
        for wm in _WIKILINK_FULL_RE.finditer(masked):
            for idx in range(wm.start(), wm.end()):
                if chars[idx] != "\n":
                    chars[idx] = " "
        unlinked_view = "".join(chars)
        pat = re.compile(r"(?<!\w)" + re.escape(term) + r"(?!\w)", re.IGNORECASE)
        m = pat.search(unlinked_view)
        if not m:
            return {"ok": False, "error": f"Không tìm thấy đề cập chưa liên kết `{term}` trong ghi chú `{row['title']}`."}

        orig_slice = body_part[m.start() : m.end()]
        replacement = f"[[{target_clean}]]" if normalize_key(orig_slice) == normalize_key(target_clean) else f"[[{target_clean}|{orig_slice}]]"
        new_body = body[:offset] + body_part[: m.start()] + replacement + body_part[m.end() :]
        updated = self.upsert_note(
            str(row["title"]),
            new_body,
            doc_uid_or_item_id=str(row["doc_uid"] or ""),
            note_type=str(row["note_type"] or ""),
            note_id=source_note_id,
        )
        return {"ok": True, "replacement": replacement, "note": updated}

    # -- Gợi ý liên kết thông minh (100% Ngoại tuyến TF-IDF + Graph Signals) --
    def _entity_text_and_tags(self) -> Dict[str, Dict[str, Any]]:
        """Thu thập văn bản & thẻ của mọi Ghi chú và Tài liệu để tính tương đồng ngữ nghĩa ngoại tuyến."""
        entities: Dict[str, Dict[str, Any]] = {}
        with self.db._lock:
            for r in self.db._conn.execute("SELECT note_id, title, body_md, tags_json, aliases_json, note_type FROM notes").fetchall():
                cid = _node_canonical_id("note", str(r["note_id"]))
                tags = json.loads(r["tags_json"] or "[]")
                aliases = json.loads(r["aliases_json"] or "[]")
                txt = f"{r['title']} {' '.join(aliases)} {' '.join(tags)} {str(r['body_md'] or '')[:3500]}"
                entities[cid] = {
                    "kind": "note",
                    "id": str(r["note_id"]),
                    "canonical_id": cid,
                    "label": str(r["title"]),
                    "note_type": str(r["note_type"] or "permanent"),
                    "tags": set(normalize_key(t) for t in tags),
                    "text": txt,
                }
            # Tài liệu kho (kèm đoạn văn bản đầu & trích dẫn nếu có)
            drows = self.db._conn.execute(
                "SELECT d.doc_uid, d.item_id, COALESCE(i.name, d.item_id) AS name, COALESCE(i.parent_path, '') AS parent_path, "
                "COALESCE(c.title, '') AS cite_title "
                "FROM documents d LEFT JOIN items i ON i.id = d.item_id LEFT JOIN citations c ON c.doc_uid = d.doc_uid "
                "LIMIT 400"
            ).fetchall()
            chunk_map: Dict[str, List[str]] = defaultdict(list)
            for cr in self.db._conn.execute(
                "SELECT doc_uid, text_content FROM doc_chunks WHERE chunk_index < 3 AND doc_uid != '' LIMIT 1200"
            ).fetchall():
                chunk_map[str(cr["doc_uid"])].append(str(cr["text_content"] or "")[:800])
            dtag_map: Dict[str, Set[str]] = defaultdict(set)
            for tr in self.db._conn.execute(
                "SELECT dt.doc_uid, t.name FROM document_tags dt JOIN tags t ON t.tag_id = dt.tag_id"
            ).fetchall():
                dtag_map[str(tr["doc_uid"])].add(normalize_key(str(tr["name"])))
            for r in drows:
                uid = str(r["doc_uid"])
                cid = _node_canonical_id("doc", uid)
                nm = str(r["name"] or uid)
                txt = f"{Path(nm).stem} {r['parent_path']} {r['cite_title']} {' '.join(chunk_map.get(uid, []))}"
                entities[cid] = {
                    "kind": "doc",
                    "id": uid,
                    "canonical_id": cid,
                    "label": nm,
                    "note_type": "document",
                    "tags": dtag_map.get(uid, set()),
                    "text": txt,
                }
        return entities

    def suggest_links(self, kind: str, node_id: str, *, limit: int = 8, min_score: float = 0.10) -> List[Dict[str, Any]]:
        """Gợi ý các ghi chú/tài liệu NÊN liên kết dựa trên tương đồng ngữ nghĩa TF-IDF + thẻ chung + lân cận đồ thị."""
        src_cid = _node_canonical_id(kind, node_id)
        entities = self._entity_text_and_tags()
        src = entities.get(src_cid)
        if not src:
            return []

        # Tập các nút đã được liên kết trực tiếp (bỏ qua khỏi gợi ý)
        adj: Dict[str, Set[str]] = defaultdict(set)
        with self.db._lock:
            for r in self.db._conn.execute(
                "SELECT source_kind, source_id, target_kind, target_id FROM knowledge_links WHERE target_kind IN ('note', 'doc')"
            ).fetchall():
                a = _node_canonical_id(str(r["source_kind"]), str(r["source_id"]))
                b = _node_canonical_id(str(r["target_kind"]), str(r["target_id"]))
                adj[a].add(b)
                adj[b].add(a)
        already = adj.get(src_cid, set()) | {src_cid}
        src_neighbors = adj.get(src_cid, set())
        src_vec = local_tfidf_embed(src["text"])

        scored: List[Dict[str, Any]] = []
        for cid, cand in entities.items():
            if cid in already:
                continue
            sim = cosine_similarity(src_vec, local_tfidf_embed(cand["text"]))
            shared_tags = sorted(src["tags"] & cand["tags"])
            common_neighbors = len(src_neighbors & adj.get(cid, set()))
            score = sim + 0.14 * min(3, len(shared_tags)) + 0.08 * min(4, common_neighbors)
            if score < min_score:
                continue
            reasons: List[str] = []
            if sim >= 0.08:
                reasons.append(f"Tương đồng ngữ nghĩa {round(sim * 100)}%")
            if shared_tags:
                reasons.append("Chung thẻ #" + ", #".join(shared_tags[:3]))
            if common_neighbors:
                reasons.append(f"Chung {common_neighbors} nút lân cận")
            scored.append(
                {
                    "kind": cand["kind"],
                    "id": cand["id"],
                    "canonical_id": cid,
                    "label": cand["label"],
                    "note_type": cand["note_type"],
                    "score": round(min(0.99, score), 4),
                    "semantic_similarity": round(sim, 4),
                    "percent": min(99, round(score * 100)),
                    "shared_tags": shared_tags,
                    "common_neighbors": common_neighbors,
                    "reasons": reasons,
                    "insert_text": f"[[{Path(cand['label']).stem if cand['kind'] == 'doc' else cand['label']}]]",
                }
            )
        scored.sort(key=lambda x: (-float(x["score"]), x["label"].lower()))
        return scored[: max(1, min(30, int(limit)))]

    # -- Ngữ cảnh chi tiết của 1 nút (Obsidian Inspector) -------------------
    def get_node_context(self, kind: str, node_id: str, *, include_suggestions: bool = True) -> Dict[str, Any]:
        """Trả đầy đủ Outgoing Links, Backlinks kèm đoạn trích ngữ cảnh, Unlinked Mentions & Gợi ý AI cho 1 nút."""
        k = str(kind or "note").strip().lower()
        raw_id = str(node_id or "").strip()
        if k == "doc":
            doc_rec = self.db.get_document(raw_id)
            if doc_rec and doc_rec.get("doc_uid"):
                raw_id = str(doc_rec["doc_uid"])
        maps = self._build_resolution_maps()

        def _label_for(ek: str, eid: str, fallback: str = "") -> str:
            if ek == "note" and eid in maps["note_by_id"]:
                return str(maps["note_by_id"][eid]["title"])
            if ek == "doc" and eid in maps["doc_by_uid"]:
                return str(maps["doc_by_uid"][eid]["name"])
            return fallback or eid

        node_meta: Dict[str, Any] = {"kind": k, "id": raw_id, "canonical_id": _node_canonical_id(k, raw_id), "label": _label_for(k, raw_id)}
        if k == "note" and raw_id in maps["note_by_id"]:
            with self.db._lock:
                nr = self.db._conn.execute("SELECT * FROM notes WHERE note_id = ?", (raw_id,)).fetchone()
            if nr:
                node_meta.update(self._hydrate_note_row(nr))
                node_meta["label"] = node_meta["title"]
        elif k == "doc":
            doc_rec = self.db.get_document(raw_id)
            if doc_rec:
                node_meta.update(doc_rec)
                node_meta["label"] = str(doc_rec.get("name") or raw_id)
                node_meta["tags"] = [t["name"] for t in self.astore.get_document_tags(raw_id)]
                node_meta["citation"] = self.astore.get_citation(raw_id)
        elif k == "unresolved":
            with self.db._lock:
                ur = self.db._conn.execute(
                    "SELECT target_raw FROM knowledge_links WHERE target_kind = 'unresolved' AND target_id = ? LIMIT 1",
                    (raw_id,),
                ).fetchone()
            if ur and ur["target_raw"]:
                node_meta["label"] = str(ur["target_raw"])

        with self.db._lock:
            out_rows = self.db._conn.execute(
                "SELECT * FROM knowledge_links WHERE source_kind = ? AND source_id = ? ORDER BY is_manual DESC, link_id ASC",
                (k, raw_id),
            ).fetchall()
            in_rows = self.db._conn.execute(
                "SELECT * FROM knowledge_links WHERE target_kind = ? AND target_id = ? ORDER BY updated_at DESC, link_id DESC",
                (k, raw_id),
            ).fetchall()
            # Nếu là doc, lấy thêm các cạnh xuất phát từ annotation của tài liệu này
            ann_out_rows = []
            if k == "doc":
                ann_out_rows = self.db._conn.execute(
                    "SELECT kl.*, a.doc_uid AS parent_doc_uid FROM knowledge_links kl "
                    "JOIN annotations a ON a.ann_id = kl.source_id "
                    "WHERE kl.source_kind = 'annotation' AND a.doc_uid = ?",
                    (raw_id,),
                ).fetchall()

        outgoing: List[Dict[str, Any]] = []
        for r in [*out_rows, *ann_out_rows]:
            tk = str(r["target_kind"])
            tid = str(r["target_id"])
            outgoing.append(
                {
                    "link_id": int(r["link_id"]),
                    "target_kind": tk,
                    "target_id": tid,
                    "target_canonical_id": _node_canonical_id(tk, tid),
                    "target_label": _label_for(tk, tid, str(r["target_raw"] or tid)),
                    "target_heading": str(r["target_heading"] or ""),
                    "alias_text": str(r["alias_text"] or ""),
                    "relation": str(r["relation"] or "wikilink"),
                    "context_snippet": str(r["context_snippet"] or ""),
                    "is_manual": bool(r["is_manual"]),
                }
            )

        # Backlinks (kèm xử lý nguồn từ annotation → ánh xạ về doc cha)
        ann_to_doc: Dict[str, str] = {}
        ann_src_ids = [str(r["source_id"]) for r in in_rows if r["source_kind"] == "annotation"]
        if ann_src_ids:
            with self.db._lock:
                ph = ",".join("?" for _ in ann_src_ids)
                for ar in self.db._conn.execute(f"SELECT ann_id, doc_uid FROM annotations WHERE ann_id IN ({ph})", ann_src_ids).fetchall():
                    ann_to_doc[str(ar["ann_id"])] = str(ar["doc_uid"])

        backlinks: List[Dict[str, Any]] = []
        for r in in_rows:
            sk = str(r["source_kind"])
            sid = str(r["source_id"])
            eff_sk = "doc" if sk == "annotation" and sid in ann_to_doc else sk
            eff_sid = ann_to_doc[sid] if sk == "annotation" and sid in ann_to_doc else sid
            lbl = _label_for(eff_sk, eff_sid)
            backlinks.append(
                {
                    "link_id": int(r["link_id"]),
                    "source_kind": eff_sk,
                    "source_id": eff_sid,
                    "source_canonical_id": _node_canonical_id(eff_sk, eff_sid),
                    "note_id": eff_sid if eff_sk == "note" else "",
                    "title": lbl,
                    "relation": str(r["relation"] or "wikilink"),
                    "context_snippet": str(r["context_snippet"] or ""),
                    "is_manual": bool(r["is_manual"]),
                    "updated_at": str(r["updated_at"] or ""),
                }
            )

        unlinked = self.find_unlinked_mentions(k, raw_id, limit=20) if k in {"note", "doc"} else []
        suggestions = self.suggest_links(k, raw_id, limit=8) if (include_suggestions and k in {"note", "doc"}) else []

        return {
            "ok": True,
            "node": node_meta,
            "outgoing_links": outgoing,
            "backlinks": backlinks,
            "unlinked_mentions": unlinked,
            "suggestions": suggestions,
        }

    # -- Đồ thị Tri thức Toàn cục & Cục bộ (PageRank + Label Propagation) ---
    @staticmethod
    def _compute_pagerank(node_ids: Sequence[str], edges: Sequence[Tuple[str, str]], iterations: int = 15, damping: float = 0.85) -> Dict[str, float]:
        n = len(node_ids)
        if n == 0:
            return {}
        out_adj: Dict[str, List[str]] = {u: [] for u in node_ids}
        in_adj: Dict[str, List[str]] = {u: [] for u in node_ids}
        node_set = set(node_ids)
        for u, v in edges:
            if u in node_set and v in node_set and u != v:
                out_adj[u].append(v)
                in_adj[v].append(u)
        ranks = {u: 1.0 / n for u in node_ids}
        base = (1.0 - damping) / n
        for _ in range(iterations):
            dangling = sum(ranks[u] for u in node_ids if not out_adj[u])
            next_r: Dict[str, float] = {}
            for u in node_ids:
                incoming = sum(ranks[v] / len(out_adj[v]) for v in in_adj[u] if out_adj[v])
                next_r[u] = base + damping * (incoming + dangling / n)
            ranks = next_r
        max_r = max(ranks.values()) or 1.0
        return {u: round(r / max_r, 4) for u, r in ranks.items()}

    @staticmethod
    def _detect_communities(node_ids: Sequence[str], edges: Sequence[Tuple[str, str]], iterations: int = 10) -> Dict[str, int]:
        """Phát hiện cụm cộng đồng tri thức bằng Label Propagation thuần Python (tất định, O(V + E))."""
        adj: Dict[str, List[str]] = {u: [] for u in node_ids}
        node_set = set(node_ids)
        for u, v in edges:
            if u in node_set and v in node_set and u != v:
                adj[u].append(v)
                adj[v].append(u)
        sorted_nodes = sorted(node_ids)
        label: Dict[str, int] = {u: i for i, u in enumerate(sorted_nodes)}
        for _ in range(iterations):
            changed = False
            for u in sorted_nodes:
                nbrs = adj[u]
                if not nbrs:
                    continue
                counts = Counter(label[v] for v in nbrs)
                # Chọn nhãn phổ biến nhất (ưu tiên ID nhỏ nhất để tất định 100%)
                best_lbl = min(counts.items(), key=lambda kv: (-kv[1], kv[0]))[0]
                if best_lbl != label[u]:
                    label[u] = best_lbl
                    changed = True
            if not changed:
                break
        # Đánh số lại cụm theo kích thước giảm dần (0, 1, 2, ...)
        cluster_sizes = Counter(label.values())
        remap = {old_c: idx for idx, (old_c, _) in enumerate(cluster_sizes.most_common())}
        return {u: remap[label[u]] for u in sorted_nodes}

    @staticmethod
    def _bg_add_node(nodes: Dict[str, Dict[str, Any]], cid: str, data: Dict[str, Any]) -> None:
        if cid not in nodes:
            x, y = _seeded_xy(cid)
            nodes[cid] = {
                "id": cid,
                "degree": 0,
                "in_degree": 0,
                "out_degree": 0,
                "pagerank": 0.0,
                "community": 0,
                "x": x,
                "y": y,
                **data,
            }

    @staticmethod
    def _bg_add_edge(
        nodes: Dict[str, Dict[str, Any]],
        edges_raw: List[Dict[str, Any]],
        seen_edges: Set[Tuple[str, str, str]],
        src: str,
        dst: str,
        relation: str,
        *,
        weight: float = 1.0,
        is_manual: bool = False,
        is_semantic: bool = False,
        snippet: str = "",
        link_id: int = 0,
    ) -> None:
        if src == dst or src not in nodes or dst not in nodes:
            return
        key = (src, dst, relation)
        if key in seen_edges:
            return
        seen_edges.add(key)
        edges_raw.append(
            {
                "id": f"e_{link_id}" if link_id else f"e_{len(edges_raw) + 1}",
                "link_id": link_id,
                "source": src,
                "target": dst,
                "relation": relation,
                "weight": round(float(weight), 3),
                "is_manual": is_manual,
                "is_semantic": is_semantic,
                "context_snippet": snippet[:200],
            }
        )

    def _bg_collect_entities(
        self,
        maps: Dict[str, Any],
        *,
        include_docs: bool,
        include_notes: bool,
        max_nodes: int,
    ) -> Tuple[Dict[str, Dict[str, Any]], List[Any], Dict[str, str]]:
        nodes: Dict[str, Dict[str, Any]] = {}
        if include_notes:
            for nid, nd in maps["note_by_id"].items():
                cid = _node_canonical_id("note", nid)
                ntags = json.loads(nd.get("tags_json") or "[]")
                self._bg_add_node(
                    nodes,
                    cid,
                    {
                        "kind": "note",
                        "raw_id": nid,
                        "label": str(nd["title"]),
                        "note_type": str(nd.get("note_type") or "permanent"),
                        "tags": ntags,
                        "aliases": nd.get("aliases", []),
                        "doc_uid": str(nd.get("doc_uid") or ""),
                        "folder_path": str(nd.get("folder_path") or ""),
                        "is_pinned": bool(nd.get("is_pinned", 0)),
                        "word_count": int(nd.get("word_count") or 0),
                        "updated_at": str(nd.get("updated_at") or ""),
                    },
                )

        with self.db._lock:
            kl_rows = self.db._conn.execute("SELECT * FROM knowledge_links").fetchall()
            ann_doc_map = {
                str(r["ann_id"]): str(r["doc_uid"])
                for r in self.db._conn.execute("SELECT ann_id, doc_uid FROM annotations WHERE doc_uid != ''").fetchall()
            }
            doc_tag_rows = self.db._conn.execute(
                "SELECT dt.doc_uid, t.name FROM document_tags dt JOIN tags t ON t.tag_id = dt.tag_id"
            ).fetchall()

        doc_tags: Dict[str, List[str]] = defaultdict(list)
        for tr in doc_tag_rows:
            doc_tags[str(tr["doc_uid"])].append(str(tr["name"]))

        linked_doc_uids: Set[str] = set()
        for r in kl_rows:
            sk, sid = str(r["source_kind"]), str(r["source_id"])
            tk, tid = str(r["target_kind"]), str(r["target_id"])
            if sk == "annotation" and sid in ann_doc_map:
                sk, sid = "doc", ann_doc_map[sid]
            if sk == "doc":
                linked_doc_uids.add(sid)
            if tk == "doc":
                linked_doc_uids.add(tid)

        if include_docs:
            ordered_docs = sorted(
                maps["doc_by_uid"].values(),
                key=lambda d: (
                    0 if d["doc_uid"] in linked_doc_uids else 1,
                    0 if d.get("is_starred") else 1,
                    0 if d["doc_uid"] in doc_tags else 1,
                    d.get("name", "").lower(),
                ),
            )
            doc_budget = max(80, max_nodes // 2)
            for dd in ordered_docs[:doc_budget]:
                uid = str(dd["doc_uid"])
                self._bg_add_node(
                    nodes,
                    _node_canonical_id("doc", uid),
                    {
                        "kind": "doc",
                        "raw_id": uid,
                        "item_id": str(dd.get("item_id") or ""),
                        "label": str(dd.get("name") or uid),
                        "note_type": "document",
                        "tags": doc_tags.get(uid, []),
                        "parent_path": str(dd.get("parent_path") or ""),
                        "is_starred": bool(dd.get("is_starred", 0)),
                        "reading_status": str(dd.get("reading_status") or "unread"),
                        "cite_key": str(dd.get("cite_key") or ""),
                    },
                )
        return nodes, kl_rows, ann_doc_map

    def _bg_attach_semantic_edges(
        self,
        nodes: Dict[str, Dict[str, Any]],
        edges_raw: List[Dict[str, Any]],
        seen_edges: Set[Tuple[str, str, str]],
    ) -> None:
        content_nodes = [cid for cid, nd in nodes.items() if nd["kind"] in {"note", "doc"}][:120]
        if len(content_nodes) < 2:
            return
        ent_map = self._entity_text_and_tags()
        vecs = {cid: local_tfidf_embed(ent_map[cid]["text"]) for cid in content_nodes if cid in ent_map}
        vec_ids = list(vecs.keys())
        for i, u in enumerate(vec_ids):
            best_pairs: List[Tuple[float, str]] = []
            for v in vec_ids[i + 1 :]:
                if (u, v, "wikilink") in seen_edges or (v, u, "wikilink") in seen_edges:
                    continue
                sim = cosine_similarity(vecs[u], vecs[v])
                if sim >= 0.30:
                    best_pairs.append((sim, v))
            best_pairs.sort(reverse=True)
            for sim, v in best_pairs[:2]:
                self._bg_add_edge(
                    nodes,
                    edges_raw,
                    seen_edges,
                    u,
                    v,
                    "semantic",
                    weight=round(sim, 3),
                    is_semantic=True,
                    snippet=f"Gợi ý AI: tương đồng {round(sim * 100)}%",
                )

    def _bg_collect_edges(
        self,
        nodes: Dict[str, Dict[str, Any]],
        kl_rows: Sequence[Any],
        ann_doc_map: Dict[str, str],
        *,
        include_unresolved: bool,
        include_tags: bool,
        include_semantic: bool,
    ) -> List[Dict[str, Any]]:
        edges_raw: List[Dict[str, Any]] = []
        seen_edges: Set[Tuple[str, str, str]] = set()
        for r in kl_rows:
            sk, sid = str(r["source_kind"]), str(r["source_id"])
            tk, tid = str(r["target_kind"]), str(r["target_id"])
            if sk == "annotation":
                if sid not in ann_doc_map:
                    continue
                sk, sid = "doc", ann_doc_map[sid]
            src_cid = _node_canonical_id(sk, sid)
            dst_cid = _node_canonical_id(tk, tid)
            if tk == "unresolved":
                if not include_unresolved:
                    continue
                self._bg_add_node(
                    nodes,
                    dst_cid,
                    {
                        "kind": "unresolved",
                        "raw_id": tid,
                        "label": str(r["target_raw"] or tid),
                        "note_type": "unresolved",
                        "tags": [],
                    },
                )
            self._bg_add_edge(
                nodes,
                edges_raw,
                seen_edges,
                src_cid,
                dst_cid,
                str(r["relation"] or "wikilink"),
                weight=float(r["weight"] or 1.0),
                is_manual=bool(r["is_manual"]),
                snippet=str(r["context_snippet"] or ""),
                link_id=int(r["link_id"]),
            )

        if include_tags:
            for cid, nd in list(nodes.items()):
                if nd["kind"] not in {"note", "doc"}:
                    continue
                for tg in nd.get("tags", []):
                    tcid = _node_canonical_id("tag", tg)
                    self._bg_add_node(
                        nodes,
                        tcid,
                        {"kind": "tag", "raw_id": tg, "label": f"#{tg}", "note_type": "tag", "tags": [tg]},
                    )
                    self._bg_add_edge(nodes, edges_raw, seen_edges, cid, tcid, "tagged", weight=0.6)

        if include_semantic:
            self._bg_attach_semantic_edges(nodes, edges_raw, seen_edges)
        return edges_raw

    def _bg_resolve_center_ego(
        self,
        nodes: Dict[str, Dict[str, Any]],
        edges_raw: Sequence[Dict[str, Any]],
        maps: Dict[str, Any],
        center: str,
        depth: int,
    ) -> Tuple[str, Optional[Set[str]]]:
        c_clean = center.strip()
        if not c_clean:
            return "", None
        center_cid = c_clean if c_clean in nodes else ""
        if not center_cid:
            for prefix in ("note:", "doc:", "unresolved:", "tag:"):
                if prefix + c_clean in nodes:
                    center_cid = prefix + c_clean
                    break
        if not center_cid:
            tk, tid, _ = self.resolve_target(c_clean, maps=maps)
            cand_cid = _node_canonical_id(tk, tid)
            if cand_cid in nodes:
                center_cid = cand_cid
        if not center_cid:
            return "", None

        max_d = max(1, min(4, int(depth)))
        u_adj: Dict[str, Set[str]] = defaultdict(set)
        for e in edges_raw:
            u_adj[e["source"]].add(e["target"])
            u_adj[e["target"]].add(e["source"])
        visited: Dict[str, int] = {center_cid: 0}
        dq: deque[str] = deque([center_cid])
        while dq:
            cur = dq.popleft()
            if visited[cur] >= max_d:
                continue
            for nb in u_adj.get(cur, set()):
                if nb not in visited:
                    visited[nb] = visited[cur] + 1
                    dq.append(nb)
        return center_cid, set(visited.keys())

    def _bg_apply_filters_and_ego(
        self,
        nodes: Dict[str, Dict[str, Any]],
        edges_raw: List[Dict[str, Any]],
        maps: Dict[str, Any],
        *,
        center: str,
        depth: int,
        note_type: str,
        tag: str,
        q: str,
        max_nodes: int,
    ) -> Tuple[Set[str], List[Dict[str, Any]], str]:
        keep_ids: Set[str] = set(nodes.keys())
        if note_type.strip():
            nt = note_type.strip().lower()
            keep_ids = {cid for cid in keep_ids if nodes[cid].get("note_type") == nt or nodes[cid]["kind"] == "doc"}
        if tag.strip():
            tn = normalize_key(normalize_tag_name(tag))
            keep_ids = {
                cid
                for cid in keep_ids
                if nodes[cid]["kind"] == "tag" and normalize_key(nodes[cid]["raw_id"]).startswith(tn)
                or any(normalize_key(t) == tn or normalize_key(t).startswith(tn + "/") for t in nodes[cid].get("tags", []))
            }
        if q.strip():
            qn = normalize_key(q)
            matched = {
                cid
                for cid in keep_ids
                if qn in normalize_key(nodes[cid].get("label", ""))
                or any(qn in normalize_key(t) for t in nodes[cid].get("tags", []))
                or any(qn in normalize_key(a) for a in nodes[cid].get("aliases", []))
            }
            nbr_boost: Set[str] = set(matched)
            for e in edges_raw:
                if e["source"] in matched:
                    nbr_boost.add(e["target"])
                if e["target"] in matched:
                    nbr_boost.add(e["source"])
            keep_ids &= nbr_boost

        center_cid, ego_ids = self._bg_resolve_center_ego(nodes, edges_raw, maps, center, depth)
        if ego_ids is not None:
            keep_ids &= ego_ids

        filtered_edges = [e for e in edges_raw if e["source"] in keep_ids and e["target"] in keep_ids]
        deg_cnt: Counter[str] = Counter()
        for e in filtered_edges:
            deg_cnt[e["source"]] += 1
            deg_cnt[e["target"]] += 1

        if len(keep_ids) > max_nodes:
            ranked_ids = sorted(
                keep_ids,
                key=lambda cid: (0 if cid == center_cid else 1, -deg_cnt[cid], nodes[cid]["label"].lower()),
            )[:max_nodes]
            keep_ids = set(ranked_ids)
            filtered_edges = [e for e in filtered_edges if e["source"] in keep_ids and e["target"] in keep_ids]
        return keep_ids, filtered_edges, center_cid

    def _bg_finalize_metrics(
        self,
        nodes: Dict[str, Dict[str, Any]],
        keep_ids: Set[str],
        filtered_edges: List[Dict[str, Any]],
        *,
        center_cid: str,
        depth: int,
    ) -> Dict[str, Any]:
        final_node_ids = sorted(keep_ids)
        edge_pairs = [(e["source"], e["target"]) for e in filtered_edges]
        pr_map = self._compute_pagerank(final_node_ids, edge_pairs)
        comm_map = self._detect_communities(final_node_ids, edge_pairs)

        in_deg: Counter[str] = Counter()
        out_deg: Counter[str] = Counter()
        for e in filtered_edges:
            out_deg[e["source"]] += 1
            in_deg[e["target"]] += 1

        final_nodes: List[Dict[str, Any]] = []
        for cid in final_node_ids:
            nd = dict(nodes[cid])
            nd["in_degree"] = in_deg[cid]
            nd["out_degree"] = out_deg[cid]
            nd["degree"] = in_deg[cid] + out_deg[cid]
            nd["pagerank"] = pr_map.get(cid, 0.0)
            nd["community"] = comm_map.get(cid, 0)
            nd["is_center"] = cid == center_cid
            final_nodes.append(nd)

        comm_groups: Dict[int, List[str]] = defaultdict(list)
        for nd in final_nodes:
            comm_groups[int(nd["community"])].append(nd["label"])
        clusters = [
            {"community": cid, "size": len(lbls), "sample_labels": lbls[:4]}
            for cid, lbls in sorted(comm_groups.items(), key=lambda kv: (-len(kv[1]), kv[0]))[:12]
        ]
        return {
            "ok": True,
            "mode": "local" if center_cid else "global",
            "center": center_cid,
            "depth": int(depth) if center_cid else 0,
            "nodes": final_nodes,
            "edges": filtered_edges,
            "clusters": clusters,
            "stats": {
                "node_count": len(final_nodes),
                "edge_count": len(filtered_edges),
                "note_nodes": sum(1 for n in final_nodes if n["kind"] == "note"),
                "doc_nodes": sum(1 for n in final_nodes if n["kind"] == "doc"),
                "unresolved_nodes": sum(1 for n in final_nodes if n["kind"] == "unresolved"),
                "tag_nodes": sum(1 for n in final_nodes if n["kind"] == "tag"),
                "community_count": len(comm_groups),
            },
        }

    def build_graph(
        self,
        *,
        center: str = "",
        depth: int = 2,
        include_docs: bool = True,
        include_notes: bool = True,
        include_tags: bool = False,
        include_unresolved: bool = True,
        include_semantic: bool = False,
        note_type: str = "",
        tag: str = "",
        q: str = "",
        max_nodes: int = 350,
    ) -> Dict[str, Any]:
        """Xây dựng đồ thị mạng lưới tri thức (Toàn cục hoặc Cục bộ quanh 1 nút ở độ sâu `depth`)."""
        maps = self._build_resolution_maps()
        nodes, kl_rows, ann_doc_map = self._bg_collect_entities(
            maps,
            include_docs=include_docs,
            include_notes=include_notes,
            max_nodes=max_nodes,
        )
        edges_raw = self._bg_collect_edges(
            nodes,
            kl_rows,
            ann_doc_map,
            include_unresolved=include_unresolved,
            include_tags=include_tags,
            include_semantic=include_semantic,
        )
        keep_ids, filtered_edges, center_cid = self._bg_apply_filters_and_ego(
            nodes,
            edges_raw,
            maps,
            center=center,
            depth=depth,
            note_type=note_type,
            tag=tag,
            q=q,
            max_nodes=max_nodes,
        )
        return self._bg_finalize_metrics(
            nodes,
            keep_ids,
            filtered_edges,
            center_cid=center_cid,
            depth=depth,
        )

    # -- Phân tích Sức khỏe Second Brain (Analytics) ------------------------
    def analyze_graph(self) -> Dict[str, Any]:
        """Phân tích sức khỏe mạng tri thức: PageRank Hubs, Orphans, Dead-ends, Ghost Topics & Health Score."""
        g = self.build_graph(include_docs=True, include_notes=True, include_tags=False, include_unresolved=True, max_nodes=1000)
        nodes = g["nodes"]
        edges = g["edges"]

        note_nodes = [n for n in nodes if n["kind"] == "note"]
        doc_nodes = [n for n in nodes if n["kind"] == "doc"]
        ghost_nodes = [n for n in nodes if n["kind"] == "unresolved"]

        orphans = [
            {"id": n["raw_id"], "canonical_id": n["id"], "label": n["label"], "note_type": n["note_type"]}
            for n in note_nodes
            if n["degree"] == 0
        ]
        dead_ends = [
            {"id": n["raw_id"], "canonical_id": n["id"], "label": n["label"], "in_degree": n["in_degree"]}
            for n in note_nodes
            if n["in_degree"] > 0 and n["out_degree"] == 0
        ]
        hubs = sorted(
            [n for n in nodes if n["kind"] in {"note", "doc"} and n["degree"] > 0],
            key=lambda n: (-float(n["pagerank"]), -int(n["degree"]), n["label"].lower()),
        )[:12]
        ghost_topics = sorted(
            [
                {"id": n["raw_id"], "canonical_id": n["id"], "label": n["label"], "mentions": n["in_degree"]}
                for n in ghost_nodes
            ],
            key=lambda x: (-int(x["mentions"]), x["label"].lower()),
        )[:15]

        by_type = Counter(n["note_type"] for n in note_nodes)
        by_rel = Counter(e["relation"] for e in edges)

        total_notes = len(note_nodes)
        connected_notes = total_notes - len(orphans)
        avg_degree = round(sum(n["degree"] for n in note_nodes) / total_notes, 2) if total_notes else 0.0
        n_nodes = len(nodes)
        density = round((2.0 * len(edges)) / (n_nodes * (n_nodes - 1)), 4) if n_nodes > 1 else 0.0

        # Điểm Sức khỏe Second Brain (0..100)
        if total_notes == 0:
            health_score = 0
        else:
            conn_ratio = connected_notes / total_notes
            moc_bonus = 15.0 if by_type.get("moc", 0) > 0 else 0.0
            deg_score = min(35.0, avg_degree * 12.0)
            semantic_bonus = 10.0 if any(r in by_rel for r in ("supports", "contradicts", "extends", "part_of", "references")) else 0.0
            health_score = int(round(min(100.0, conn_ratio * 40.0 + deg_score + moc_bonus + semantic_bonus)))

        return {
            "ok": True,
            "health_score": health_score,
            "summary": {
                "total_notes": total_notes,
                "total_docs_in_graph": len(doc_nodes),
                "total_edges": len(edges),
                "unresolved_count": len(ghost_nodes),
                "orphan_count": len(orphans),
                "dead_end_count": len(dead_ends),
                "connected_notes": connected_notes,
                "avg_note_degree": avg_degree,
                "density": density,
                "community_count": g["stats"]["community_count"],
            },
            "top_hubs": [
                {
                    "kind": h["kind"],
                    "id": h["raw_id"],
                    "canonical_id": h["id"],
                    "label": h["label"],
                    "note_type": h["note_type"],
                    "degree": h["degree"],
                    "in_degree": h["in_degree"],
                    "out_degree": h["out_degree"],
                    "pagerank": h["pagerank"],
                }
                for h in hubs
            ],
            "orphans": orphans[:30],
            "dead_ends": dead_ends[:20],
            "ghost_topics": ghost_topics,
            "by_note_type": dict(by_type),
            "by_relation": dict(by_rel),
            "clusters": g["clusters"],
        }

    # -- Đường đi ngắn nhất (Shortest Conceptual Path — BFS) ----------------
    def find_shortest_path(
        self,
        source_kind: str,
        source_id: str,
        target_kind: str,
        target_id: str,
        *,
        max_hops: int = 8,
    ) -> Dict[str, Any]:
        """Tìm đường đi khái niệm ngắn nhất giữa 2 nút bất kỳ trong Mạng Tri Thức (BFS vô hướng)."""
        g = self.build_graph(include_docs=True, include_notes=True, include_tags=False, include_unresolved=True, max_nodes=1200)
        node_map = {n["id"]: n for n in g["nodes"]}
        src = source_id if ":" in source_id else _node_canonical_id(source_kind, source_id)
        dst = target_id if ":" in target_id else _node_canonical_id(target_kind, target_id)

        if src not in node_map:
            tk, tid, _ = self.resolve_target(source_id)
            src = _node_canonical_id(tk, tid)
        if dst not in node_map:
            tk, tid, _ = self.resolve_target(target_id)
            dst = _node_canonical_id(tk, tid)

        if src not in node_map or dst not in node_map:
            return {"ok": False, "found": False, "error": "Không tìm thấy nút nguồn hoặc nút đích trong đồ thị."}
        if src == dst:
            return {"ok": True, "found": True, "hops": 0, "nodes": [node_map[src]], "edges": []}

        adj: Dict[str, List[Tuple[str, Dict[str, Any]]]] = defaultdict(list)
        for e in g["edges"]:
            adj[e["source"]].append((e["target"], e))
            adj[e["target"]].append((e["source"], e))

        prev: Dict[str, Tuple[str, Dict[str, Any]]] = {}
        dist: Dict[str, int] = {src: 0}
        dq: deque[str] = deque([src])
        found = False
        while dq:
            cur = dq.popleft()
            if dist[cur] >= max_hops:
                continue
            for nb, edge in adj.get(cur, []):
                if nb not in dist:
                    dist[nb] = dist[cur] + 1
                    prev[nb] = (cur, edge)
                    if nb == dst:
                        found = True
                        break
                    dq.append(nb)
            if found:
                break

        if not found:
            return {"ok": True, "found": False, "hops": -1, "nodes": [], "edges": [], "message": "Hai nút chưa có đường liên kết trong đồ thị."}

        path_nodes = [dst]
        path_edges: List[Dict[str, Any]] = []
        cur = dst
        while cur != src:
            p_node, p_edge = prev[cur]
            path_edges.append(p_edge)
            path_nodes.append(p_node)
            cur = p_node
        path_nodes.reverse()
        path_edges.reverse()
        return {
            "ok": True,
            "found": True,
            "hops": len(path_edges),
            "nodes": [node_map[cid] for cid in path_nodes],
            "edges": path_edges,
        }

    # -- Quy trình Second Brain: Daily Notes, Quick Capture & Auto-MOC ------
    def get_or_create_daily_note(self, date_str: Optional[str] = None) -> Dict[str, Any]:
        """Mở hoặc tạo Nhật ký Học thuật theo ngày (`YYYY-MM-DD`) tự động liên kết hôm qua ↔ ngày mai."""
        if date_str and re.match(r"^\d{4}-\d{2}-\d{2}$", date_str.strip()):
            target_date = dt.date.fromisoformat(date_str.strip())
        else:
            target_date = dt.date.today()
        d_iso = target_date.isoformat()
        title = f"Nhật Ký {d_iso}"

        with self.db._lock:
            row = self.db._conn.execute(
                "SELECT note_id FROM notes WHERE daily_date = ? OR LOWER(title) = LOWER(?) LIMIT 1",
                (d_iso, title),
            ).fetchone()
        if row:
            return {"ok": True, "created": False, "date": d_iso, "note": self.get_note(str(row["note_id"]))}

        prev_iso = (target_date - dt.timedelta(days=1)).isoformat()
        next_iso = (target_date + dt.timedelta(days=1)).isoformat()
        body = (
            f"---\n"
            f"type: daily\n"
            f"date: {d_iso}\n"
            f"aliases: [{d_iso}]\n"
            f"tags: [second-brain/daily]\n"
            f"---\n\n"
            f"← [[Nhật Ký {prev_iso}]] · [[Nhật Ký {next_iso}]] →\n\n"
            f"## Trọng tâm nghiên cứu ({d_iso})\n"
            f"- [ ] Đọc tài liệu & trích xuất ý tưởng chính\n"
            f"- [ ] Kết nối ghi chú mới vào Mạng Tri Thức\n\n"
            f"## Ghi chép nhanh & Liên kết\n"
            f"- \n"
        )
        note = self.upsert_note(
            title,
            body,
            note_type="daily",
            aliases=[d_iso],
            tags=["second-brain/daily"],
            folder_path="Daily Notes",
            daily_date=d_iso,
        )
        return {"ok": True, "created": True, "date": d_iso, "note": note}

    def quick_capture(
        self,
        text: str,
        *,
        title: str = "",
        tags: Optional[Sequence[str]] = None,
        doc_uid_or_item_id: str = "",
    ) -> Dict[str, Any]:
        """Ghi nhanh 1 ý tưởng (Fleeting Note / Inbox) với tự động gắn dấu thời gian & thẻ `#second-brain/inbox`."""
        clean_text = nfc(text or "").strip()
        if not clean_text:
            raise ValueError("Nội dung ghi chú nhanh không được để trống.")
        stamp = dt.datetime.now().strftime("%Y-%m-%d %H:%M")
        eff_title = nfc(title).strip() or f"Ý Tưởng Nhanh {stamp}"
        all_tags = ["second-brain/inbox", *(tags or [])]
        note = self.upsert_note(
            eff_title,
            clean_text,
            doc_uid_or_item_id=doc_uid_or_item_id,
            note_type="fleeting",
            tags=all_tags,
            folder_path="Inbox",
        )
        return {"ok": True, "note": note}

    def generate_moc_note(
        self,
        title: str,
        *,
        tag: str = "",
        branch: str = "",
        topic: str = "",
        save: bool = True,
    ) -> Dict[str, Any]:
        """Tự động tổng hợp Bản đồ Tri thức (Map of Content — MOC) gom mọi ghi chú & tài liệu cùng chủ đề/thẻ/nhánh."""
        clean_title = nfc(title or "").strip() or f"MOC — {tag or branch or topic or 'Tổng Hợp'}"
        if not clean_title.upper().startswith("MOC"):
            clean_title = f"MOC — {clean_title}"

        notes = self.list_notes(tag=tag, q=topic, limit=120)
        bases = self.astore.bases_view(branch=branch or None, tag=tag or None, limit=120)
        docs = bases.get("items", [])
        if topic.strip():
            tn = normalize_key(topic)
            docs = [d for d in docs if tn in normalize_key(d.get("name", "")) or tn in normalize_key(d.get("parent_path", ""))]

        moc_tags = ["second-brain/moc"]
        if tag.strip():
            moc_tags.append(normalize_tag_name(tag))

        lines = [
            "---",
            "type: moc",
            f"tags: [{', '.join(moc_tags)}]",
            "---",
            "",
            f"Bản đồ tri thức tổng hợp tự động cho **{clean_title}** (`{len(notes)}` ghi chú · `{len(docs)}` tài liệu).",
            "",
        ]
        if notes:
            lines.append(f"## Ghi chú liên quan ({len(notes)})")
            by_nt: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
            for n in notes:
                if normalize_key(n["title"]) == normalize_key(clean_title):
                    continue
                by_nt[n.get("note_type") or "permanent"].append(n)
            for nt, group in sorted(by_nt.items()):
                lines.append(f"### Nhóm `{nt}`")
                for n in group[:40]:
                    lines.append(f"- part_of:: [[{n['title']}]]")
                lines.append("")
        if docs:
            lines.append(f"## Tài liệu kho ({len(docs)})")
            for d in docs[:50]:
                stem = Path(str(d.get("name") or "")).stem or str(d.get("name") or "")
                cit_hint = f" (`{d['cite_key']}`)" if d.get("cite_key") else ""
                lines.append(f"- references:: [[{stem}]]{cit_hint} — `{d.get('parent_path') or '/'}`")
            lines.append("")

        body_md = "\n".join(lines).strip() + "\n"
        if not save:
            return {"ok": True, "saved": False, "title": clean_title, "body_md": body_md, "note_count": len(notes), "doc_count": len(docs)}
        note = self.upsert_note(clean_title, body_md, note_type="moc", tags=moc_tags, folder_path="MOC")
        return {"ok": True, "saved": True, "note": note, "note_count": len(notes), "doc_count": len(docs)}

    # -- Xây dựng lại toàn bộ đồ thị & đồng bộ tệp .md trong kho cục bộ -----
    def rebuild_graph(self, *, scan_vault_md: bool = False) -> Dict[str, Any]:
        """Quét lại toàn bộ Ghi chú, Highlight (và tùy chọn tệp `.md` trong kho cục bộ) để tái lập `knowledge_links` & `notes_fts`."""
        imported_md = 0
        if scan_vault_md:
            act = sc.active_vault()
            if act and act.source_kind == "local":
                root = Path(act.root)
                if root.is_dir():
                    skip_dirs = {".git", ".obsidian", ".kas_quarantine", "__pycache__", "node_modules"}
                    for md_file in root.rglob("*.md"):
                        if any(part in skip_dirs for part in md_file.parts):
                            continue
                        try:
                            rel = md_file.relative_to(root).as_posix()
                            text = md_file.read_text(encoding="utf-8", errors="replace")
                            title = md_file.stem
                            folder = md_file.parent.relative_to(root).as_posix()
                            folder = "" if folder == "." else folder
                            with self.db._lock:
                                existing = self.db._conn.execute(
                                    "SELECT note_id FROM notes WHERE obsidian_rel_path = ? OR LOWER(title) = LOWER(?) LIMIT 1",
                                    (rel, title),
                                ).fetchone()
                            nid = str(existing["note_id"]) if existing else None
                            self.upsert_note(title, text, folder_path=folder, obsidian_rel_path=rel, note_id=nid)
                            imported_md += 1
                        except OSError:
                            continue

        maps = self._build_resolution_maps()
        note_edges = 0
        with self.db._lock:
            all_notes = self.db._conn.execute("SELECT note_id, title, body_md, aliases_json, tags_json FROM notes").fetchall()
        for nr in all_notes:
            self._sync_note_fts(
                str(nr["note_id"]),
                str(nr["title"]),
                json.loads(nr["aliases_json"] or "[]"),
                json.loads(nr["tags_json"] or "[]"),
                str(nr["body_md"] or ""),
            )
            note_edges += self.sync_note_links(str(nr["note_id"]), maps=maps)
        ann_edges = self.sync_annotation_links(maps=maps)
        return {
            "ok": True,
            "notes_indexed": len(all_notes),
            "imported_vault_md": imported_md,
            "note_edges": note_edges,
            "annotation_edges": ann_edges,
        }

    # -- Nhập / Xuất 2 chiều Obsidian Vault ---------------------------------
    def export_obsidian_vault(self, out_dir: Path, *, include_doc_digests: bool = True) -> Dict[str, Any]:
        """Xuất toàn bộ Second Brain KAS (ghi chú + frontmatter + backlinks + đồ thị JSON) sang thư mục Obsidian Vault."""
        from karius_academic_system.ops.reader_notes import _safe_md_filename, export_document_annotations_markdown

        root = Path(out_dir).expanduser().resolve()
        root.mkdir(parents=True, exist_ok=True)
        written: List[str] = []

        notes = self.list_notes(limit=1000)
        for n in notes:
            full = self.get_note(n["note_id"]) or n
            sub = str(full.get("folder_path") or "").strip("/")
            target_dir = (root / sub) if sub else root
            target_dir.mkdir(parents=True, exist_ok=True)
            fname = _safe_md_filename(full["title"])
            p = target_dir / fname

            raw_body = str(full.get("body_md") or "").strip()
            has_fm = bool(_FRONTMATTER_RE.match(raw_body))
            if not has_fm:
                fm_lines = [
                    "---",
                    f'note_id: "{full["note_id"]}"',
                    f'type: "{full.get("note_type", "permanent")}"',
                ]
                if full.get("doc_uid"):
                    fm_lines.append(f'doc_uid: "{full["doc_uid"]}"')
                if full.get("aliases"):
                    fm_lines.append("aliases: [" + ", ".join(f'"{a}"' for a in full["aliases"]) + "]")
                if full.get("tags"):
                    fm_lines.append("tags: [" + ", ".join(full["tags"]) + "]")
                fm_lines.append(f'updated_at: "{full.get("updated_at", "")}"')
                fm_lines.append("---\n")
                content = "\n".join(fm_lines) + f"# {full['title']}\n\n{raw_body}\n"
            else:
                content = raw_body + "\n"

            backlinks = full.get("backlinks") or []
            if backlinks and "## Liên kết ngược (Backlinks)" not in content:
                content += "\n## Liên kết ngược (Backlinks)\n" + "\n".join(
                    f"- [[{b['title']}]] (`{b.get('relation', 'wikilink')}`)" for b in backlinks
                ) + "\n"
            p.write_text(content, encoding="utf-8")
            written.append(str(p))

        if include_doc_digests:
            with self.db._lock:
                ann_docs = [r["doc_uid"] for r in self.db._conn.execute("SELECT DISTINCT doc_uid FROM annotations WHERE doc_uid != ''").fetchall()]
            if ann_docs:
                dig_dir = root / "Highlights"
                dig_dir.mkdir(parents=True, exist_ok=True)
                for uid in ann_docs:
                    digest = export_document_annotations_markdown(uid)
                    if digest.get("ok"):
                        dp = dig_dir / digest["filename"]
                        dp.write_text(digest["markdown"], encoding="utf-8")
                        written.append(str(dp))

        # Xuất kèm ảnh chụp đồ thị JSON (`.kas_knowledge_graph.json`)
        graph_snap = self.build_graph(include_docs=True, include_notes=True, include_unresolved=True)
        meta_file = root / ".kas_knowledge_graph.json"
        meta_file.write_text(json.dumps(graph_snap, ensure_ascii=False, indent=2), encoding="utf-8")
        written.append(str(meta_file))

        return {"ok": True, "obsidian_dir": str(root), "written_count": len(written), "files": written}

    def import_obsidian_vault(self, src_dir: Path) -> Dict[str, Any]:
        """Nhập một thư mục Obsidian Vault (`.md` + frontmatter + `[[Wikilinks]]` + `#tags`) vào Second Brain KAS."""
        root = Path(src_dir).expanduser().resolve()
        if not root.is_dir():
            return {"ok": False, "error": f"Không tìm thấy thư mục Obsidian: `{root}`."}

        skip_dirs = {".obsidian", ".git", ".trash", ".kas_quarantine"}
        md_files = [p for p in sorted(root.rglob("*.md")) if not any(part in skip_dirs for part in p.parts)]
        imported_ids: List[str] = []
        for p in md_files:
            rel = p.relative_to(root).as_posix()
            folder = p.parent.relative_to(root).as_posix()
            folder = "" if folder == "." else folder
            body = p.read_text(encoding="utf-8", errors="replace")
            fm, _ = parse_yaml_frontmatter(body)
            title = str(fm.get("title") or p.stem).strip()
            with self.db._lock:
                existing = self.db._conn.execute(
                    "SELECT note_id FROM notes WHERE obsidian_rel_path = ? OR LOWER(title) = LOWER(?) LIMIT 1",
                    (rel, title),
                ).fetchone()
            nid = str(existing["note_id"]) if existing else (str(fm.get("note_id") or "").strip() or None)
            note = self.upsert_note(title, body, folder_path=folder, obsidian_rel_path=rel, note_id=nid)
            imported_ids.append(str(note["note_id"]))

        # Đồng bộ lượt 2 để phân giải chính xác mọi [[Wikilinks]] chéo giữa các ghi chú vừa nhập
        rebuild = self.rebuild_graph(scan_vault_md=False)
        return {
            "ok": True,
            "source_dir": str(root),
            "imported_count": len(imported_ids),
            "note_ids": imported_ids,
            "graph": rebuild,
        }

    # -- Lưu & Nạp Góc nhìn Đồ thị (Saved Graph Views & Pinned Layouts) -----
    def list_views(self) -> List[Dict[str, Any]]:
        with self.db._lock:
            rows = self.db._conn.execute("SELECT * FROM graph_views ORDER BY updated_at DESC").fetchall()
        out = []
        for r in rows:
            d = dict(r)
            try:
                d["filter"] = json.loads(d.pop("filter_json", "{}") or "{}")
            except Exception:
                d["filter"] = {}
            try:
                d["layout"] = json.loads(d.pop("layout_json", "{}") or "{}")
            except Exception:
                d["layout"] = {}
            out.append(d)
        return out

    def save_view(
        self,
        name: str,
        *,
        filter_spec: Optional[Dict[str, Any]] = None,
        layout: Optional[Dict[str, Any]] = None,
        view_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        vid = str(view_id or "").strip() or f"gview_{new_doc_uid()[:12]}"
        now = now_utc_iso()
        with self.db._lock:
            old = self.db._conn.execute("SELECT created_at FROM graph_views WHERE view_id = ?", (vid,)).fetchone()
            created = old["created_at"] if old else now
            self.db._conn.execute(
                "INSERT INTO graph_views(view_id, name, filter_json, layout_json, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(view_id) DO UPDATE SET name=excluded.name, filter_json=excluded.filter_json, "
                "layout_json=excluded.layout_json, updated_at=excluded.updated_at",
                (
                    vid,
                    nfc(name).strip() or "Góc nhìn đồ thị",
                    json.dumps(filter_spec or {}, ensure_ascii=False),
                    json.dumps(layout or {}, ensure_ascii=False),
                    created,
                    now,
                ),
            )
            self.db._conn.commit()
        return {"ok": True, "view_id": vid, "name": nfc(name).strip(), "filter": filter_spec or {}, "layout": layout or {}}

    def delete_view(self, view_id: str) -> bool:
        with self.db._lock:
            cur = self.db._conn.execute("DELETE FROM graph_views WHERE view_id = ?", (view_id,))
            self.db._conn.commit()
        return cur.rowcount > 0


def main(argv: Optional[List[str]] = None) -> int:
    """Giao diện dòng lệnh `kas brain` / `kas mang-tri-thuc` cho hệ thống Second Brain & Knowledge Graph."""
    import argparse

    ap = argparse.ArgumentParser(
        prog="kas brain",
        description="Hệ thống Second Brain & Mạng lưới Liên kết Tri thức kiểu Obsidian cho KAS.",
    )
    sub = ap.add_subparsers(dest="action", required=True)

    p_stats = sub.add_parser("stats", help="Phân tích sức khỏe Second Brain (Hubs, Orphans, Ghost Topics)")
    p_stats.add_argument("--json", action="store_true", dest="as_json", help="Xuất JSON")

    p_graph = sub.add_parser("graph", help="Xuất hoặc xem thống kê Đồ thị Tri thức (Global / Local)")
    p_graph.add_argument("--center", default="", help="Nút trung tâm cho Local Graph")
    p_graph.add_argument("--depth", type=int, default=2, help="Độ sâu Local Graph (1..3)")
    p_graph.add_argument("--tag", default="", help="Lọc theo thẻ #tag")
    p_graph.add_argument("--semantic", action="store_true", help="Bổ sung cạnh gợi ý ngữ nghĩa AI")
    p_graph.add_argument("--json", action="store_true", dest="as_json", help="Xuất JSON đầy đủ")

    p_note = sub.add_parser("note", help="Quản lý ghi chú Second Brain (add / list / show / rename / delete)")
    nsub = p_note.add_subparsers(dest="note_act", required=True)
    pn_add = nsub.add_parser("add", help="Tạo hoặc cập nhật ghi chú")
    pn_add.add_argument("title", help="Tiêu đề ghi chú")
    pn_add.add_argument("--body", default="", help="Nội dung Markdown hỗ trợ [[Wikilinks]]")
    pn_add.add_argument("--type", dest="note_type", choices=list(VALID_NOTE_TYPES), default="permanent")
    pn_add.add_argument("--doc", default="", help="Gắn doc_uid hoặc item_id tài liệu kho")
    pn_add.add_argument("--tags", default="", help="Danh sách thẻ cách nhau bằng dấu phẩy")
    pn_add.add_argument("--json", action="store_true", dest="as_json")

    pn_ls = nsub.add_parser("list", help="Liệt kê ghi chú Second Brain")
    pn_ls.add_argument("--type", dest="note_type", default="")
    pn_ls.add_argument("--tag", default="")
    pn_ls.add_argument("--q", default="")
    pn_ls.add_argument("--json", action="store_true", dest="as_json")

    pn_show = nsub.add_parser("show", help="Xem chi tiết ghi chú kèm Backlinks & Unlinked Mentions")
    pn_show.add_argument("target", help="note_id hoặc tiêu đề ghi chú")
    pn_show.add_argument("--json", action="store_true", dest="as_json")

    pn_ren = nsub.add_parser("rename", help="Đổi tên ghi chú và tự động cập nhật mọi [[Wikilinks]]")
    pn_ren.add_argument("old_target", help="note_id hoặc tiêu đề cũ")
    pn_ren.add_argument("new_title", help="Tiêu đề mới")
    pn_ren.add_argument("--json", action="store_true", dest="as_json")

    pn_del = nsub.add_parser("delete", help="Xóa ghi chú")
    pn_del.add_argument("note_id", help="Mã ghi chú cần xóa")

    p_link = sub.add_parser("link", help="Tạo cạnh liên kết tường minh có ngữ nghĩa giữa 2 ghi chú/tài liệu")
    p_link.add_argument("source", help="Nguồn (note_id hoặc doc_uid)")
    p_link.add_argument("target", help="Đích (note_id hoặc doc_uid)")
    p_link.add_argument("--source-kind", choices=["note", "doc"], default="note")
    p_link.add_argument("--target-kind", choices=["note", "doc"], default="note")
    p_link.add_argument("--relation", choices=list(VALID_RELATIONS), default="references")
    p_link.add_argument("--note", dest="context", default="", help="Ghi chú ngữ cảnh")

    p_path = sub.add_parser("path", help="Tìm đường đi khái niệm ngắn nhất giữa 2 nút tri thức")
    p_path.add_argument("source", help="Nút nguồn (ID hoặc tiêu đề)")
    p_path.add_argument("target", help="Nút đích (ID hoặc tiêu đề)")
    p_path.add_argument("--json", action="store_true", dest="as_json")

    p_daily = sub.add_parser("daily", help="Mở hoặc tạo Nhật ký Học thuật theo ngày (Daily Note)")
    p_daily.add_argument("--date", default="", help="Ngày dạng YYYY-MM-DD (mặc định hôm nay)")
    p_daily.add_argument("--json", action="store_true", dest="as_json")

    p_cap = sub.add_parser("capture", help="Ghi chú nhanh vào Inbox Second Brain (Fleeting Note)")
    p_cap.add_argument("text", help="Nội dung ghi chú nhanh")
    p_cap.add_argument("--title", default="")
    p_cap.add_argument("--tags", default="")
    p_cap.add_argument("--doc", default="")

    p_moc = sub.add_parser("moc", help="Tự động tạo Bản đồ Tri thức (Map of Content — MOC)")
    p_moc.add_argument("title", help="Tiêu đề MOC")
    p_moc.add_argument("--tag", default="")
    p_moc.add_argument("--branch", default="")
    p_moc.add_argument("--topic", default="")

    p_sugg = sub.add_parser("suggest", help="Gợi ý liên kết thông minh ngoại tuyến cho 1 ghi chú hoặc tài liệu")
    p_sugg.add_argument("target", help="note_id, doc_uid hoặc tiêu đề")
    p_sugg.add_argument("--kind", choices=["note", "doc"], default="note")
    p_sugg.add_argument("--limit", type=int, default=8)
    p_sugg.add_argument("--json", action="store_true", dest="as_json")

    p_reb = sub.add_parser("rebuild", help="Xây dựng lại chỉ mục Mạng Tri Thức & FTS5")
    p_reb.add_argument("--scan-vault", action="store_true", help="Quét và nạp thêm tệp .md trong kho cục bộ")

    p_exp = sub.add_parser("export-obsidian", help="Xuất toàn bộ Second Brain KAS sang thư mục Obsidian Vault")
    p_exp.add_argument("output_dir", help="Thư mục Obsidian đích")

    p_imp = sub.add_parser("import-obsidian", help="Nhập thư mục Obsidian Vault (.md) vào KAS Second Brain")
    p_imp.add_argument("source_dir", help="Thư mục Obsidian nguồn")

    p_cv = sub.add_parser("canvas", help="Quản lý Knowledge Canvas không gian (JSON Canvas 1.0)")
    cv_sub = p_cv.add_subparsers(dest="canvas_act", required=True)
    cv_sub.add_parser("list", help="Liệt kê các bảng Canvas")
    pcv_fg = cv_sub.add_parser("from-graph", help="Tạo bảng Canvas từ Đồ thị Tri thức")
    pcv_fg.add_argument("--title", default="")
    pcv_fg.add_argument("--center", default="")
    pcv_fg.add_argument("--tag", default="")
    pcv_fg.add_argument("--depth", type=int, default=2)
    pcv_ex = cv_sub.add_parser("export", help="Xuất bảng Canvas ra tệp .canvas (JSON Canvas 1.0)")
    pcv_ex.add_argument("canvas_id")
    pcv_ex.add_argument("--out", default="")
    pcv_im = cv_sub.add_parser("import", help="Nhập tệp .canvas từ Obsidian vào KAS")
    pcv_im.add_argument("path")

    p_cd = sub.add_parser("cards", help="Ôn tập ngắt quãng FSRS v4.5 (sync / due / stats)")
    cd_sub = p_cd.add_subparsers(dest="cards_act", required=True)
    cd_sub.add_parser("sync", help="Tự động đồng bộ Flashcards từ ghi chú & highlight")
    cd_sub.add_parser("due", help="Xem các thẻ đến hạn ôn tập hôm nay")
    cd_sub.add_parser("stats", help="Thống kê Retention %, Streak & Bộ thẻ")

    p_dv = sub.add_parser("query", help="Chạy truy vấn động KAS Dataview (TABLE / LIST / TASK)")
    p_dv.add_argument("dataview_query", help="Câu truy vấn Dataview")
    p_dv.add_argument("--json", action="store_true", dest="as_json")

    p_gr = sub.add_parser("graphrag", help="Truy vấn GraphRAG kết hợp Hybrid RAG + 2-hop Knowledge Graph")
    p_gr.add_argument("question", help="Câu hỏi nghiên cứu")
    p_gr.add_argument("--hops", type=int, default=2)
    p_gr.add_argument("--json", action="store_true", dest="as_json")

    p_gp = sub.add_parser("gaps", help="Kiểm toán lỗ hổng tri thức (mâu thuẫn, cầu nối thiếu, ghost, inbox, FSRS)")
    p_gp.add_argument("--json", action="store_true", dest="as_json")

    p_syn = sub.add_parser("synthesize", help="Tự tổng hợp Literature Note từ Highlight & Trích dẫn của 1 tài liệu")
    p_syn.add_argument("doc", help="doc_uid hoặc item_id tài liệu kho")

    args = ap.parse_args(argv)
    with KnowledgeGraphEngine() as kg:
        if args.action == "stats":
            res = kg.analyze_graph()
            if args.as_json:
                print(json.dumps(res, ensure_ascii=False, indent=2))
                return 0
            sm = res["summary"]
            sc.log(
                f"=== KAS SECOND BRAIN === Điểm sức khỏe: {res['health_score']}/100 | "
                f"Ghi chú: {sm['total_notes']} | Tài liệu: {sm['total_docs_in_graph']} | "
                f"Liên kết: {sm['total_edges']} | Cụm: {sm['community_count']}"
            )
            sc.log(f"Cô lập (Orphans): {sm['orphan_count']} | Ngõ cụt: {sm['dead_end_count']} | Chủ đề mờ: {sm['unresolved_count']}")
            if res["top_hubs"]:
                sc.log("Top Hubs (PageRank):")
                for h in res["top_hubs"][:5]:
                    sc.log(f"  • [{h['kind']}] {h['label']} (bậc={h['degree']}, PR={h['pagerank']})")
            return 0

        if args.action == "graph":
            res = kg.build_graph(center=args.center, depth=args.depth, tag=args.tag, include_semantic=args.semantic)
            if args.as_json:
                print(json.dumps(res, ensure_ascii=False, indent=2))
            else:
                st = res["stats"]
                sc.log(
                    f"[GRAPH/{res['mode'].upper()}] Nút: {st['node_count']} "
                    f"(ghi chú={st['note_nodes']}, tài liệu={st['doc_nodes']}, mờ={st['unresolved_nodes']}) | "
                    f"Cạnh: {st['edge_count']} | Cụm: {st['community_count']}"
                )
            return 0

        if args.action == "note":
            if args.note_act == "add":
                tlist = [t.strip() for t in args.tags.split(",") if t.strip()] if args.tags else None
                note = kg.upsert_note(args.title, args.body, doc_uid_or_item_id=args.doc, note_type=args.note_type, tags=tlist)
                if args.as_json:
                    print(json.dumps({"ok": True, "note": note}, ensure_ascii=False, indent=2))
                else:
                    sc.log(f"[OK] Đã lưu ghi chú `{note['note_id']}`: {note['title']} ({len(note.get('links', []))} liên kết)")
                return 0
            if args.note_act == "list":
                items = kg.list_notes(note_type=args.note_type, tag=args.tag, q=args.q)
                if args.as_json:
                    print(json.dumps({"ok": True, "count": len(items), "notes": items}, ensure_ascii=False, indent=2))
                else:
                    for n in items:
                        sc.log(f"• {n['note_id']} | [{n['note_type']}] {n['title']} (↗{n['out_count']} ↙{n['backlink_count']})")
                return 0
            if args.note_act == "show":
                shown = kg.get_note(args.target)
                if not shown:
                    sc.log(f"[LỖI] Không tìm thấy ghi chú `{args.target}`.")
                    return 1
                if args.as_json:
                    print(json.dumps({"ok": True, "note": shown}, ensure_ascii=False, indent=2))
                else:
                    sc.log(f"# {shown['title']} ({shown['note_id']} · {shown['note_type']})")
                    sc.log(f"Thẻ: {', '.join('#' + t for t in shown.get('tags', [])) or '(không)'}")
                    sc.log(
                        f"Liên kết đi ({len(shown.get('outgoing_links', []))}) · "
                        f"Backlinks ({len(shown.get('backlinks', []))}) · "
                        f"Đề cập chưa nối ({len(shown.get('unlinked_mentions', []))})"
                    )
                return 0
            if args.note_act == "rename":
                res = kg.rename_note(args.old_target, args.new_title)
                if args.as_json:
                    print(json.dumps(res, ensure_ascii=False, indent=2))
                else:
                    sc.log(f"[OK] Đã đổi tên `{res['old_title']}` → `{res['new_title']}` (cập nhật {res['updated_notes_count']} ghi chú liên quan).")
                return 0
            if args.note_act == "delete":
                ok = kg.delete_note(args.note_id)
                sc.log(f"[OK] Đã xóa `{args.note_id}`." if ok else f"[LỖI] Không tìm thấy `{args.note_id}`.")
                return 0 if ok else 1

        if args.action == "link":
            res = kg.create_link(
                args.source_kind,
                args.source,
                args.target_kind,
                args.target,
                relation=args.relation,
                context_snippet=args.context,
            )
            print(json.dumps(res, ensure_ascii=False, indent=2))
            return 0

        if args.action == "path":
            res = kg.find_shortest_path("note", args.source, "note", args.target)
            if args.as_json:
                print(json.dumps(res, ensure_ascii=False, indent=2))
            elif res.get("found"):
                chain = " → ".join(n["label"] for n in res["nodes"])
                sc.log(f"[ĐƯỜNG ĐI · {res['hops']} bước] {chain}")
            else:
                sc.log(res.get("message") or res.get("error") or "Không tìm thấy đường đi.")
            return 0 if res.get("ok") else 1

        if args.action == "daily":
            res = kg.get_or_create_daily_note(args.date or None)
            if args.as_json:
                print(json.dumps(res, ensure_ascii=False, indent=2))
            else:
                sc.log(f"[DAILY] {res['note']['title']} ({res['note']['note_id']}) — {'mới tạo' if res['created'] else 'đã có'}")
            return 0

        if args.action == "capture":
            tlist = [t.strip() for t in args.tags.split(",") if t.strip()] if args.tags else None
            res = kg.quick_capture(args.text, title=args.title, tags=tlist, doc_uid_or_item_id=args.doc)
            sc.log(f"[CAPTURE] Đã lưu nhanh `{res['note']['note_id']}`: {res['note']['title']}")
            return 0

        if args.action == "moc":
            res = kg.generate_moc_note(args.title, tag=args.tag, branch=args.branch, topic=args.topic, save=True)
            sc.log(f"[MOC] Đã tạo `{res['note']['title']}` ({res['note_count']} ghi chú, {res['doc_count']} tài liệu).")
            return 0

        if args.action == "suggest":
            nid = args.target
            if args.kind == "note":
                found_note = kg.get_note(nid)
                if found_note:
                    nid = str(found_note["note_id"])
            items = kg.suggest_links(args.kind, nid, limit=args.limit)
            if args.as_json:
                print(json.dumps({"ok": True, "count": len(items), "suggestions": items}, ensure_ascii=False, indent=2))
            else:
                for it in items:
                    sc.log(f"• [{it['percent']}%] [{it['kind']}] {it['label']} — {'; '.join(it['reasons'])}")
            return 0

        if args.action == "rebuild":
            res = kg.rebuild_graph(scan_vault_md=args.scan_vault)
            print(json.dumps(res, ensure_ascii=False, indent=2))
            return 0

        if args.action == "export-obsidian":
            res = kg.export_obsidian_vault(Path(args.output_dir))
            print(json.dumps(res, ensure_ascii=False, indent=2))
            return 0

        if args.action == "import-obsidian":
            res = kg.import_obsidian_vault(Path(args.source_dir))
            print(json.dumps(res, ensure_ascii=False, indent=2))
            return 0 if res.get("ok") else 1

        if args.action == "canvas":
            from karius_academic_system.ops.knowledge_canvas import KnowledgeCanvasEngine

            with KnowledgeCanvasEngine(kg.db) as ceng:
                if args.canvas_act == "list":
                    print(json.dumps({"ok": True, "boards": ceng.list_boards()}, ensure_ascii=False, indent=2))
                    return 0
                if args.canvas_act == "from-graph":
                    res = ceng.create_board_from_graph(args.title, center=args.center, depth=args.depth, tag=args.tag)
                    print(json.dumps(res, ensure_ascii=False, indent=2))
                    return 0
                if args.canvas_act == "export":
                    res = ceng.export_json_canvas(args.canvas_id)
                    if res.get("ok") and args.out:
                        Path(args.out).write_text(res["raw_json"], encoding="utf-8")
                    print(json.dumps(res, ensure_ascii=False, indent=2))
                    return 0 if res.get("ok") else 1
                if args.canvas_act == "import":
                    res = ceng.import_json_canvas(file_path=Path(args.path))
                    print(json.dumps(res, ensure_ascii=False, indent=2))
                    return 0 if res.get("ok") else 1

        if args.action == "cards":
            from karius_academic_system.ops.spaced_repetition import SpacedRepetitionEngine

            with SpacedRepetitionEngine(kg.db) as srs:
                if args.cards_act == "sync":
                    print(json.dumps(srs.sync_cards_from_vault(), ensure_ascii=False, indent=2))
                    return 0
                if args.cards_act == "due":
                    print(json.dumps({"ok": True, "cards": srs.get_due_cards()}, ensure_ascii=False, indent=2))
                    return 0
                if args.cards_act == "stats":
                    print(json.dumps(srs.study_stats(), ensure_ascii=False, indent=2))
                    return 0

        if args.action == "query":
            from karius_academic_system.ops.second_brain_pro import run_dataview_query

            res = run_dataview_query(args.dataview_query, db=kg.db)
            print(json.dumps(res, ensure_ascii=False, indent=2))
            return 0 if res.get("ok") else 1

        if args.action == "graphrag":
            from karius_academic_system.ops.second_brain_pro import graph_rag_retrieve

            res = graph_rag_retrieve(args.question, hops=args.hops, db=kg.db)
            if args.as_json:
                print(json.dumps(res, ensure_ascii=False, indent=2))
            else:
                sc.log(res.get("synthesis_markdown", ""))
            return 0 if res.get("ok") else 1

        if args.action == "gaps":
            from karius_academic_system.ops.second_brain_pro import detect_knowledge_gaps

            res = detect_knowledge_gaps(db=kg.db)
            if args.as_json:
                print(json.dumps(res, ensure_ascii=False, indent=2))
            else:
                sm = res["summary"]
                sc.log(
                    f"[KNOWLEDGE GAPS] Sức khỏe: {res['health_score']}/100 | Mâu thuẫn: {sm['contradictions']} | "
                    f"Cầu nối thiếu: {sm['missing_bridges']} | Chủ đề mờ: {sm['ghost_topics']} | "
                    f"Inbox: {sm['inbox_backlog']} | FSRS đến hạn: {sm['due_flashcards']}"
                )
            return 0

        if args.action == "synthesize":
            from karius_academic_system.ops.second_brain_pro import synthesize_literature_note

            res = synthesize_literature_note(args.doc, db=kg.db)
            print(json.dumps(res, ensure_ascii=False, indent=2))
            return 0 if res.get("ok") else 1

    return 1

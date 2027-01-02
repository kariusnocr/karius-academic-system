"""Formula-preserving & structure-aware chunking for Hybrid RAG v2 (`ai/rag/chunker.py`).

Locks scientific equations via `studio.core.formulas.mask_formulas` so LaTeX (`$...$`,
`$$...$$`, `\\(...\\)`, `\\[...\\]`) and MathML (`<math>...</math>`) spans are never
split across chunk boundaries. Preserves Markdown H1-H4 hierarchy, tables, and
`[HH:MM:SS]` media scene timestamps.
"""

from __future__ import annotations

import hashlib
import re
from typing import Dict, List, Optional, Tuple

from karius_academic_system import core as sc
from karius_academic_system.store.media_repo import format_hms_timestamp
from karius_academic_system.store.sqlite_store import CHUNK_TARGET_CHARS, MAX_CHUNKS_PER_DOC, split_text_chunks
from karius_academic_system.studio.core.formulas import mask_formulas, restore_formulas

_MD_HEADING_RE = re.compile(r"^(#{1,4})\s+(.+?)\s*#*$")
_MD_TABLE_SEP_RE = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)+\|?\s*$")
_TIMESTAMP_BRACKET_RE = re.compile(r"\[(\d{1,2}:\d{2}(?::\d{2})?)\]")
_TIMESTAMP_RANGE_RE = re.compile(
    r"\[(\d{1,2}:\d{2}(?::\d{2})?)\]\s*(?:[-–—~→]|to)\s*\[?(\d{1,2}:\d{2}(?::\d{2})?)\]?"
)
_SCENE_LINE_RE = re.compile(r"^\s*\[(\d{1,2}:\d{2}(?::\d{2})?)\]")
_FORMULA_TOKEN_RE = re.compile(r"<<KAS_FORMULA_\d{4,}>>")


def compute_chunk_sha256(name: str, heading: str, text_content: str) -> str:
    """Compute NFC content SHA-256 hash for incremental embedding indexing."""
    payload = f"{sc.nfc(str(name or ''))}\n{sc.nfc(str(heading or ''))}\n{sc.nfc(str(text_content or ''))}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def format_timestamp_hms(seconds: float) -> str:
    """Format seconds into `[HH:MM:SS]` timestamp label."""
    return format_hms_timestamp(seconds)


def parse_timestamp_to_sec(raw: str) -> Optional[float]:
    """Parse `HH:MM:SS`, `MM:SS`, `[HH:MM:SS]`, or `time:HH:MM:SS` into float seconds."""
    txt = str(raw or "").strip()
    if txt.startswith("time:"):
        txt = txt[5:].strip()
    txt = txt.strip("[]() ")
    if not txt:
        return None
    parts = txt.split(":")
    try:
        if len(parts) == 3:
            return float(int(parts[0]) * 3600 + int(parts[1]) * 60 + float(parts[2]))
        if len(parts) == 2:
            return float(int(parts[0]) * 60 + float(parts[1]))
    except ValueError:
        return None
    return None


def _normalize_time_token(raw_time: str) -> str:
    sec = parse_timestamp_to_sec(raw_time)
    return format_timestamp_hms(sec).strip("[]") if sec is not None else raw_time


def infer_source_kind(name: str = "", mime_type: str = "", *, is_media_segment: bool = False) -> str:
    """Normalize `source_kind` (`video`, `audio`, `image`, `pdf`, `epub`, `web`, `markdown`, `document`, `text`, `other`)."""
    mime = str(mime_type or "").strip().lower()
    ext = ("." + name.rsplit(".", 1)[-1].lower()) if "." in str(name or "") else ""
    if mime.startswith("video/") or ext in {".mp4", ".mkv", ".mov", ".avi", ".webm", ".m4v", ".flv", ".wmv"}:
        return "video"
    if mime.startswith("audio/") or ext in {".mp3", ".wav", ".m4a", ".flac", ".ogg", ".opus", ".aac", ".amr", ".mka", ".weba"}:
        return "audio"
    if is_media_segment:
        return "video"
    if mime.startswith("image/") or ext in {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".tiff", ".tif", ".svg", ".avif", ".ico"}:
        return "image"
    if mime == "application/pdf" or ext == ".pdf":
        return "pdf"
    if mime == "application/epub+zip" or ext == ".epub":
        return "epub"
    if mime in {"text/html", "application/xhtml+xml", "message/rfc822"} or ext in {".html", ".htm", ".mhtml", ".mht", ".rss", ".atom"}:
        return "web"
    if mime in {"text/markdown", "text/x-markdown"} or ext in {".md", ".markdown", ".mdx"}:
        return "markdown"
    if ext in {".docx", ".doc", ".pptx", ".ppt", ".xlsx", ".xls", ".odt", ".rtf"} or "officedocument" in mime:
        return "document"
    if mime.startswith("text/") or ext in {".txt", ".csv", ".tsv", ".json", ".yaml", ".yml", ".toml", ".xml", ".log"}:
        return "text"
    return "other"


def _has_structured_markers(text: str, has_formulas: bool) -> bool:
    if has_formulas or "$$" in text or r"\[" in text or _TIMESTAMP_BRACKET_RE.search(text):
        return True
    lines = text.splitlines()
    for idx, ln in enumerate(lines):
        if _MD_HEADING_RE.match(ln.strip()):
            return True
        if "|" in ln and idx + 1 < len(lines) and _MD_TABLE_SEP_RE.match(lines[idx + 1]):
            return True
    return False


def _make_chunk_locator(body: str, page_no: int, idx: int, source_ext: str) -> str:
    ext = (source_ext or "").lower().lstrip(".")
    m_time = _TIMESTAMP_BRACKET_RE.search(body)
    if ext == "epub":
        spine = max(1, page_no or (idx + 1))
        return f"epubcfi(/6/{spine * 2}!/4/{(idx + 1) * 2})"
    if m_time:
        return f"time:{_normalize_time_token(m_time.group(1))}"
    if page_no > 0:
        return f"page:{page_no}"
    return f"chunk:{idx}"


def _split_oversized_table(table_lines: List[str], target: int) -> List[str]:
    full = "\n".join(table_lines)
    if len(full) <= max(target * 2, 1600) or len(table_lines) <= 3:
        return [full]
    header = table_lines[:2]
    header_len = sum(len(x) + 1 for x in header)
    chunks: List[str] = []
    cur = list(header)
    cur_len = header_len
    for row in table_lines[2:]:
        if len(cur) > 2 and cur_len + len(row) + 1 > max(target, 800):
            chunks.append("\n".join(cur))
            cur = list(header)
            cur_len = header_len
        cur.append(row)
        cur_len += len(row) + 1
    if len(cur) > 2 or not chunks:
        chunks.append("\n".join(cur))
    return chunks


def _consume_scene_block(lines: List[str], start: int) -> Tuple[str, int]:
    n = len(lines)
    scene_lines = [lines[start]]
    i = start + 1
    while i < n:
        nxt = lines[i]
        nxt_s = nxt.strip()
        if not nxt_s:
            i += 1
            break
        if (
            _SCENE_LINE_RE.match(nxt)
            or _MD_HEADING_RE.match(nxt_s)
            or ("|" in nxt_s and i + 1 < n and _MD_TABLE_SEP_RE.match(lines[i + 1]))
        ):
            break
        scene_lines.append(nxt)
        i += 1
    return "\n".join(scene_lines).strip(), i


def _extract_atomic_blocks(page: str) -> List[Tuple[str, str]]:
    """Split a masked page into atomic `(kind, content)` blocks preserving headings, tables, formulas, and scenes."""
    lines = page.splitlines()
    blocks: List[Tuple[str, str]] = []
    i, n = 0, len(lines)
    para_buf: List[str] = []

    def flush_para() -> None:
        if para_buf:
            joined = "\n".join(para_buf).strip()
            if joined:
                blocks.append(("para", joined))
            para_buf.clear()

    while i < n:
        line = lines[i]
        stripped = line.strip()
        if not stripped:
            flush_para()
            i += 1
            continue
        if _MD_HEADING_RE.match(stripped):
            flush_para()
            blocks.append(("heading", stripped))
            i += 1
            continue
        if _FORMULA_TOKEN_RE.fullmatch(stripped):
            flush_para()
            blocks.append(("math", stripped))
            i += 1
            continue
        if "|" in stripped and i + 1 < n and _MD_TABLE_SEP_RE.match(lines[i + 1]):
            flush_para()
            tbl_lines = [line, lines[i + 1]]
            i += 2
            while i < n and lines[i].strip() and "|" in lines[i]:
                tbl_lines.append(lines[i])
                i += 1
            blocks.append(("table", "\n".join(tbl_lines).strip()))
            continue
        if _SCENE_LINE_RE.match(line):
            flush_para()
            scene_body, i = _consume_scene_block(lines, i)
            blocks.append(("scene", scene_body))
            continue
        para_buf.append(line)
        i += 1

    flush_para()
    return blocks


def _safe_paragraph_pieces(content: str, eff_target: int) -> List[str]:
    """Split an oversized paragraph at whitespace without ever slicing through a `<<KAS_FORMULA_NNNN>>` token."""
    pieces: List[str] = []
    rem = content.strip()
    while len(rem) > eff_target * 2:
        cut = rem.rfind(" ", 0, eff_target)
        if cut <= eff_target // 2:
            nxt_space = rem.find(" ", eff_target)
            cut = nxt_space if nxt_space > 0 else len(rem)
        # Ensure cut never lands inside a formula placeholder token
        for m in _FORMULA_TOKEN_RE.finditer(rem):
            if m.start() < cut < m.end():
                cut = m.start() if m.start() > eff_target // 3 else m.end()
                break
        if cut <= 0 or cut >= len(rem):
            break
        pieces.append(rem[:cut].strip())
        rem = rem[cut:].strip()
    if rem:
        pieces.append(rem)
    return pieces


def _format_heading_stack(heading_stack: Dict[int, str]) -> str:
    return " > ".join(heading_stack[lvl] for lvl in sorted(heading_stack)) if heading_stack else ""


def _push_heading_to_stack(content: str, heading_stack: Dict[int, str]) -> Optional[str]:
    m = _MD_HEADING_RE.match(content)
    if not m:
        return None
    lvl = len(m.group(1))
    for old_lvl in [k for k in heading_stack if k >= lvl]:
        del heading_stack[old_lvl]
    heading_stack[lvl] = sc.nfc(m.group(2).strip())
    return _format_heading_stack(heading_stack)


class _PageChunkBuffer:
    """Accumulator for structure-aware page blocks keeping headings, tables, and formulas cohesive."""

    def __init__(self, pno: int, eff_target: int, heading_stack: Dict[int, str]) -> None:
        self.pno = pno
        self.eff_target = eff_target
        self.heading_stack = heading_stack
        self.out: List[Tuple[int, str, str]] = []
        self.buf: List[str] = []
        self.buf_len = 0
        self.buf_heading = _format_heading_stack(heading_stack)

    def flush(self) -> None:
        if self.buf:
            self.out.append((self.pno, self.buf_heading, "\n\n".join(self.buf)))
            self.buf = []
            self.buf_len = 0

    def append_atomic(self, piece: str) -> None:
        is_only_heading = len(self.buf) == 1 and bool(_MD_HEADING_RE.match(self.buf[0]))
        if self.buf and self.buf_len + len(piece) + 2 > self.eff_target and not is_only_heading:
            self.flush()
            self.buf_heading = _format_heading_stack(self.heading_stack)
        self.buf.append(piece)
        self.buf_len += len(piece) + 2
        if self.buf_len >= self.eff_target:
            self.flush()
            self.buf_heading = _format_heading_stack(self.heading_stack)


def _chunk_page_blocks(
    blocks: List[Tuple[str, str]],
    pno: int,
    eff_target: int,
    heading_stack: Dict[int, str],
) -> List[Tuple[int, str, str]]:
    acc = _PageChunkBuffer(pno, eff_target, heading_stack)
    for kind, content in blocks:
        if kind == "heading":
            acc.flush()
            if (updated := _push_heading_to_stack(content, heading_stack)) is not None:
                acc.buf_heading = updated
            acc.buf.append(content)
            acc.buf_len += len(content)
        elif kind == "scene":
            acc.flush()
            acc.buf_heading = _format_heading_stack(heading_stack)
            acc.out.append((pno, acc.buf_heading, content))
        elif kind == "table":
            for tp in _split_oversized_table(content.splitlines(), eff_target):
                acc.append_atomic(tp)
        elif kind == "math":
            acc.append_atomic(content)
        else:
            for piece in _safe_paragraph_pieces(content, eff_target):
                acc.append_atomic(piece)
    acc.flush()
    return acc.out


def split_structure_aware_chunks(
    text: str,
    *,
    source_ext: str = "",
    target: int = CHUNK_TARGET_CHARS,
) -> List[Tuple[int, str, str, str]]:
    """Structure-aware chunker locking LaTeX/MathML equations via `mask_formulas` + preserving Markdown/tables/scenes."""
    raw = text or ""
    if not raw.strip():
        return []

    eff_target = max(120, int(target or CHUNK_TARGET_CHARS))
    masked_raw, formula_map = mask_formulas(raw)

    if not _has_structured_markers(masked_raw, bool(formula_map)):
        base = split_text_chunks(masked_raw, target=eff_target)
        return [
            (
                page_no,
                restore_formulas(heading, formula_map),
                body_restored := restore_formulas(body, formula_map),
                _make_chunk_locator(body_restored, page_no, idx, source_ext),
            )
            for idx, (page_no, heading, body) in enumerate(base[:MAX_CHUNKS_PER_DOC])
        ]

    pages = masked_raw.split("\f")
    multi_page = len(pages) > 1
    raw_chunks: List[Tuple[int, str, str]] = []
    heading_stack: Dict[int, str] = {}

    for page_idx, page in enumerate(pages, start=1):
        pno = page_idx if multi_page else 0
        raw_chunks.extend(_chunk_page_blocks(_extract_atomic_blocks(page), pno, eff_target, heading_stack))
        if len(raw_chunks) >= MAX_CHUNKS_PER_DOC:
            break

    out: List[Tuple[int, str, str, str]] = []
    for idx, (pno, heading, body) in enumerate(raw_chunks[:MAX_CHUNKS_PER_DOC]):
        h_restored = restore_formulas(heading, formula_map)
        b_restored = restore_formulas(body, formula_map)
        out.append((pno, h_restored, b_restored, _make_chunk_locator(b_restored, pno, idx, source_ext)))
    return out


def split_academic_chunks(
    text: str,
    *,
    source_ext: str = "",
    target: int = CHUNK_TARGET_CHARS,
) -> List[Tuple[int, str, str, str]]:
    """Legacy-compatible alias delegating to formula-preserving `split_structure_aware_chunks`."""
    return split_structure_aware_chunks(text, source_ext=source_ext, target=target)

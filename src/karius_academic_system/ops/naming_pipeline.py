"""Pipeline Xử Lý & Đặt Tên Tệp/Thư Mục/Danh Mục Tích Hợp AI Chuẩn Quốc Tế (`ops/naming_pipeline.py`) — KAS V8.

Hợp nhất toàn bộ chương trình xử lý của KAS thành một dây chuyền 6 tầng có thể mở rộng:
1. `HygieneAndStructureProcessor` : Khử nhiễu tên (`Copy of`, `(1)`, `watermarked`, ký tự ẩn), trích ngày ISO 8601 & SemVer, phân loại loại tài liệu.
2. `ContentAndMetadataProcessor`  : Đọc siêu dữ liệu & văn bản tệp qua `media/file_reader.py` (PDF/EPUB/DOCX/PPTX/XLSX/MD/YAML/HTML), nhận diện ngôn ngữ & từ khóa qua `media/content_analyzer.py`.
3. `CitationIdentifierProcessor`  : Trích DOI / ISBN / arXiv qua `ops/citations.py` và tra cứu thư mục học thuật (Crossref / OpenLibrary / arXiv khi bật `lookup_citations`).
4. `MediaAndOCRProcessor`         : Khai thác EXIF ảnh, ID3 âm thanh, siêu dữ liệu video và gọi `core/ocr.py` cho ảnh/PDF scan có tên vô nghĩa (`IMG_...`, `scan001`).
5. `DiacriticAndTaxonomyProcessor`: Khôi phục dấu tiếng Việt thông minh (tái sử dụng `ops/normalizer.py`) & suy luận hệ phân loại quốc tế (ISO 15489 / DDC / Johnny.Decimal).
6. `AINamingStage`                : Hợp nhất qua `ai/naming_ai.py` (Offline Hybrid AI hoặc LLM OpenAI/Ollama/Gemini/Anthropic), kiểm duyệt `NamingRuleSet` và chống đụng độ tên trong cùng thư mục.

Hỗ trợ chạy thử (dry-run) mặc định và thực thi hàng loạt có ghi Sổ cái Hoàn tác (`StorageDB` Unified Undo Journal).
"""

from __future__ import annotations

import collections
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Protocol, Sequence, Set

from karius_academic_system import core as sc
from karius_academic_system.ai.bridge import load_ai_config
from karius_academic_system.ai.naming_ai import AINamingResult, NamingContext, suggest_name_with_ai
from karius_academic_system.core.catalog_spec import (
    CATALOG_NAMING_PROFILES,
    infer_category_taxonomy,
)
from karius_academic_system.core.models import UndoAction
from karius_academic_system.core.naming_rules import (
    NAMING_PRESETS,
    NamingRuleSet,
    evaluate_name_with_rules,
    extract_and_normalize_dates,
    extract_and_normalize_version,
    get_active_naming_rules,
    preset_rules,
)

# Các cụm rác phổ biến từ hệ điều hành, trình duyệt, công cụ tải về
_RE_COPY_PREFIX = re.compile(r"^(?:copy\s+of\s+|bản\s+sao\s+của\s+|ban\s+sao\s+cua\s+|sao\s+chép\s+của\s+)", re.I)
_RE_DUPLICATE_SUFFIX = re.compile(r"\s*(?:\(\d+\)|-\s*copy|\s+copy(?:\s+\d+)?|-\s*shortcut)\s*$", re.I)
_RE_NOISE_TAGS = re.compile(
    r"(?i)[\s._-]*(?:\[?(?:z-lib\.org|libgen\.li|annas-archive|pdfdrive|oceanofpdf|watermarked|stamped|compressed|final_final|final\s+final|new\s+final)\]?)"
)
_RE_YEAR_4 = re.compile(r"(?<![0-9])((?:1[4-9]|20)\d{2})(?![0-9])")

_EXT_DOC_TYPE = {
    "epub": "book",
    "mobi": "book",
    "azw3": "book",
    "djvu": "book",
    "prc": "book",
    "pdf": "document",
    "doc": "document",
    "docx": "document",
    "odt": "document",
    "rtf": "document",
    "ppt": "lecture",
    "pptx": "lecture",
    "odp": "lecture",
    "key": "lecture",
    "xls": "dataset",
    "xlsx": "dataset",
    "csv": "dataset",
    "tsv": "dataset",
    "md": "note",
    "txt": "note",
    "tex": "paper",
    "bib": "citation",
    "ris": "citation",
    "mp3": "audio",
    "m4a": "audio",
    "wav": "audio",
    "flac": "audio",
    "ogg": "audio",
    "mp4": "video",
    "mkv": "video",
    "mov": "video",
    "avi": "video",
    "webm": "video",
    "jpg": "image",
    "jpeg": "image",
    "png": "image",
    "webp": "image",
    "tif": "image",
    "tiff": "image",
    "bmp": "image",
    "py": "code",
    "js": "code",
    "ts": "code",
    "json": "config",
    "yaml": "config",
    "yml": "config",
}


@dataclass
class PipelineOptions:
    rules: NamingRuleSet
    catalog_profile: str = "academic_v7"
    local_path: Optional[Path] = None
    item_id: str = ""
    text_override: str = ""
    use_ai: bool = True
    use_content: bool = True
    use_ocr: bool = False
    lookup_citations: bool = False
    use_cache: bool = True
    review_threshold: float = 0.72
    index: Optional[Dict[str, Any]] = None
    diacritic_engine: Optional[Any] = None


class NamingProcessor(Protocol):
    name: str

    def process(self, ctx: NamingContext, opts: PipelineOptions) -> None: ...


# ============================================================================
# TẦNG 1: KHỬ NHIỄU TÊN, CHUẨN HÓA NGÀY ISO 8601, PHIÊN BẢN & CẤU TRÚC
# ============================================================================
class HygieneAndStructureProcessor:
    name = "hygiene_structure"

    def process(self, ctx: NamingContext, opts: PipelineOptions) -> None:
        raw = sc.nfc(ctx.original_name or "").strip()
        if ctx.is_folder:
            stem, ext = raw, ""
        else:
            stem, ext = sc.split_ext(raw, ctx.mime)
        ctx.ext = ext.lower() if (ext and opts.rules.lowercase_extension) else ext

        cleaned = _RE_COPY_PREFIX.sub("", stem).strip()
        cleaned = _RE_NOISE_TAGS.sub(" ", cleaned)
        cleaned = _RE_DUPLICATE_SUFFIX.sub("", cleaned).strip()
        cleaned = re.sub(r"[\x00-\x1f\x7f\u200b-\u200f\ufeff]", "", cleaned)
        cleaned = re.sub(r"\s{2,}", " ", cleaned).strip()

        # Trích ngày tháng ISO 8601 & năm trước khi gỡ tiền tố STT cũ (tránh gỡ nhầm YYMMDD_)
        norm_date_str, found_iso = extract_and_normalize_dates(
            cleaned,
            target_format=opts.rules.date_format if opts.rules.normalize_dates_to_iso else "none",
        )
        if found_iso:
            ctx.date_iso = found_iso
            ctx.year = found_iso[:4]
            if opts.rules.normalize_dates_to_iso:
                cleaned = norm_date_str
        else:
            m_yr = _RE_YEAR_4.search(cleaned)
            if m_yr:
                ctx.year = m_yr.group(1)

        if not ctx.is_folder and opts.rules.file_forbid_index_prefix:
            # Gỡ tiền tố `[01] ` hoặc `01_` kiểu cũ (không đụng ngày YYYY-MM-DD)
            cleaned = re.sub(r"^\[\d{1,3}\]\s*", "", cleaned)
            cleaned = re.sub(r"^\d{1,3}[_.\s-]+(?=[A-Za-zÀ-ỹ])", "", cleaned).strip()

        # Trích & chuẩn hóa nhãn phiên bản (SemVer / Rev)
        norm_ver_str, found_ver = extract_and_normalize_version(
            cleaned,
            style=opts.rules.version_style if opts.rules.normalize_version_tags else "none",
        )
        if found_ver:
            ctx.version = found_ver
            if opts.rules.normalize_version_tags:
                cleaned = norm_ver_str

        # Xác định loại tài liệu ban đầu
        if ctx.is_folder:
            ctx.doc_type = "folder"
        else:
            low_ascii = sc.strip_accents(cleaned).lower()
            if any(k in low_ascii for k in ("de thi", "thi thu", "trac nghiem", "dap an", "exam")):
                ctx.doc_type = "exam"
            elif any(k in low_ascii for k in ("bai giang", "giao trinh", "slide", "lecture", "course")):
                ctx.doc_type = "lecture"
            elif any(k in low_ascii for k in ("luan van", "tieu luan", "bai bao", "nghiencuu", "paper", "thesis")):
                ctx.doc_type = "paper"
            else:
                ctx.doc_type = _EXT_DOC_TYPE.get(ctx.ext.lower(), "document")

        # Tách tiêu đề & tác giả nếu tên đã theo dạng `Tiêu Đề - Tác Giả, Năm` hoặc `Tác Giả (2024) - Tiêu Đề`
        if not ctx.is_folder:
            m_apa = re.match(r"^([^-()]{2,60})\s*\(((?:18|19|20)\d{2})\)\s*[-–]\s*(.+)$", cleaned)
            if m_apa:
                ctx.author_hint = m_apa.group(1).strip()
                ctx.year = ctx.year or m_apa.group(2).strip()
                ctx.title_hint = m_apa.group(3).strip()
            elif " - " in cleaned:
                left, right = cleaned.split(" - ", 1)
                ctx.title_hint = left.strip()
                # Lọc phần tác giả đầu tiên trong thông tin bổ sung (bỏ ngày/năm/phiên bản)
                right_parts = [p.strip() for p in right.split(",") if p.strip()]
                for rp in right_parts:
                    if re.match(r"^(?:\d{4}(?:-\d{2}-\d{2})?|\d{2}-\d{2}-\d{4}|v\d+(?:\.\d+)*|r\d+)$", rp, re.I):
                        continue
                    if not ctx.author_hint:
                        ctx.author_hint = rp
                        break

        ctx.cleaned_stem = cleaned
        ctx.stages_applied.append(self.name)


# ============================================================================
# TẦNG 2: TRÍCH XUẤT NỘI DUNG, SIÊU DỮ LIỆU TỆP, NGÔN NGỮ & TỪ KHÓA
# ============================================================================
def _parse_markdown_frontmatter(text: str) -> Dict[str, str]:
    """Đọc YAML frontmatter cơ bản (title, author, date, year) hoặc tiêu đề `# Heading` đầu tiên của Markdown."""
    out: Dict[str, str] = {}
    if not text:
        return out
    m_fm = re.match(r"^---\s*\n(.*?)\n---\s*\n", text, flags=re.S)
    if m_fm:
        for line in m_fm.group(1).splitlines():
            if ":" not in line:
                continue
            k, v = line.split(":", 1)
            k = k.strip().lower()
            v = v.strip().strip("\"'")
            if k in {"title", "author", "creator", "date", "year", "language", "lang", "version"} and v:
                out[k] = v
    if "title" not in out:
        for line in text.splitlines()[:25]:
            s = line.strip()
            if s.startswith("# ") and len(s) > 3:
                out["title"] = s[2:].strip(" #")
                break
    return out


class ContentAndMetadataProcessor:
    name = "content_metadata"

    def process(self, ctx: NamingContext, opts: PipelineOptions) -> None:
        if ctx.is_folder or not opts.use_content:
            return

        rec: Optional[Dict[str, Any]] = None
        text = opts.text_override or ""

        # 1. Đọc từ tệp cục bộ nếu có
        if opts.local_path and opts.local_path.is_file():
            try:
                from karius_academic_system.media import file_reader as fr

                rec = fr.read_local_file(
                    opts.local_path,
                    name=ctx.original_name,
                    mime=ctx.mime,
                    max_pages=8,
                    enable_ocr=False,
                )
                if not text:
                    text = str(rec.get("text") or "")
            except Exception:
                # Dự phòng đọc văn bản nhẹ nếu có lỗi module ngoài
                if ctx.ext.lower() in {"md", "txt", "html", "htm", "csv", "json"}:
                    try:
                        text = opts.local_path.read_text(encoding="utf-8", errors="replace")[:12_000]
                    except Exception:
                        pass

        # 2. Nếu chưa có tệp cục bộ nhưng có `item_id`, tra cứu bộ đệm nội dung / SQLite FTS
        if not text and opts.item_id:
            try:
                from karius_academic_system.media import file_reader as fr

                cached = fr.load_cached_record(opts.item_id, include_text=True)
                if cached:
                    rec = cached
                    text = str(cached.get("text") or "")
            except Exception:
                pass
            if not text:
                try:
                    with sc.StorageDB() as db:
                        chunks = db.get_doc_chunks(opts.item_id, limit=3)
                        if chunks:
                            text = "\n".join(str(c.get("text") or "") for c in chunks)
                except Exception:
                    pass

        meta = (rec or {}).get("metadata") or {}
        if ctx.ext.lower() in {"md", "txt"} and text:
            fm = _parse_markdown_frontmatter(text)
            for k, v in fm.items():
                meta.setdefault(k, v)

        # Điền siêu dữ liệu nếu chưa có hoặc mạnh hơn tên gốc
        meta_title = str(meta.get("title") or "").strip()
        meta_author = str(meta.get("author") or meta.get("creator") or "").strip()
        meta_date = str(meta.get("date") or meta.get("creation_date") or "").strip()
        meta_year = str(meta.get("year") or "").strip()
        meta_lang = str(meta.get("language") or meta.get("lang") or "").strip()

        if meta_title and len(meta_title) >= 3 and meta_title.lower() not in {"untitled", "document", "microsoft word"}:
            if not ctx.title_hint or len(ctx.title_hint) <= 4 or re.match(r"^(?:scan|doc|img|file)\d*$", ctx.title_hint, re.I):
                ctx.title_hint = meta_title
        if meta_author and not ctx.author_hint:
            ctx.author_hint = meta_author
        if meta_date and not ctx.date_iso:
            _, iso_d = extract_and_normalize_dates(meta_date, target_format="iso_8601")
            if iso_d:
                ctx.date_iso = iso_d
                ctx.year = ctx.year or iso_d[:4]
        if meta_year and not ctx.year:
            m_y = _RE_YEAR_4.search(meta_year)
            if m_y:
                ctx.year = m_y.group(1)
        if meta_lang and not ctx.language:
            ctx.language = meta_lang[:2].lower()

        if text:
            ctx.text_snippet = text[:2500]
            try:
                from karius_academic_system.media import content_analyzer as ca

                lang, _ = ca.detect_language(text, meta)
                if lang and lang != "unknown":
                    ctx.language = lang
                uni, bi = ca._tokenize_terms(text[:12_000])
                counts = collections.Counter(bi)
                top_kw = [k for k, _ in counts.most_common(4)]
                if len(top_kw) < 6:
                    for k, _ in collections.Counter(uni).most_common(6):
                        if k not in top_kw:
                            top_kw.append(k)
                        if len(top_kw) >= 6:
                            break
                ctx.keywords = top_kw
            except Exception:
                pass

        if meta or text:
            ctx.stages_applied.append(self.name)


# ============================================================================
# TẦNG 3: NHẬN DIỆN & TRA CỨU ĐỊNH DANH HỌC THUẬT (DOI / ISBN / arXiv)
# ============================================================================
class CitationIdentifierProcessor:
    name = "citation_resolver"

    def process(self, ctx: NamingContext, opts: PipelineOptions) -> None:
        if ctx.is_folder:
            return
        try:
            from karius_academic_system.ops.citations import extract_identifiers, resolve_citation

            sample = f"{ctx.original_name}\n{ctx.text_snippet[:2000]}"
            ids = extract_identifiers(sample)
            if not any(ids.values()):
                return
            ctx.identifiers = ids
            ctx.stages_applied.append("identifier_extract")
            if opts.lookup_citations:
                resolved = resolve_citation(
                    doi=(ids.get("doi") or [""])[0],
                    isbn=(ids.get("isbn") or [""])[0],
                    arxiv_id=(ids.get("arxiv_id") or [""])[0],
                )
                if resolved.get("ok"):
                    cit = resolved.get("citation") or {}
                    authors = cit.get("authors") or []
                    author_str = ", ".join(str(a) for a in authors[:2]) if isinstance(authors, list) else str(authors)
                    ctx.citation = {
                        "title": str(cit.get("title") or "").strip(),
                        "author": author_str.strip(),
                        "year": str(cit.get("year") or "").strip(),
                        "venue": str(cit.get("venue") or "").strip(),
                        "doi": str(cit.get("doi") or "").strip(),
                        "isbn": str(cit.get("isbn") or "").strip(),
                        "arxiv_id": str(cit.get("arxiv_id") or "").strip(),
                    }
                    if ctx.citation["title"]:
                        ctx.title_hint = ctx.citation["title"]
                    if ctx.citation["author"]:
                        ctx.author_hint = ctx.citation["author"]
                    if ctx.citation["year"]:
                        ctx.year = ctx.citation["year"]
                    ctx.doc_type = "paper" if (ctx.citation["doi"] or ctx.citation["arxiv_id"]) else "book"
                    ctx.stages_applied.append(self.name)
        except Exception:
            pass


# ============================================================================
# TẦNG 4: CHƯƠNG TRÌNH XỬ LÝ ĐA PHƯƠNG TIỆN (EXIF / ID3 / VIDEO) & OCR
# ============================================================================
class MediaAndOCRProcessor:
    name = "media_ocr"

    def process(self, ctx: NamingContext, opts: PipelineOptions) -> None:
        if ctx.is_folder or not opts.local_path or not opts.local_path.is_file():
            return
        ext = ctx.ext.lower()
        applied = False

        # Ảnh: trích EXIF + OCR khi được bật
        if ext in {"jpg", "jpeg", "png", "webp", "tif", "tiff", "bmp"}:
            try:
                from karius_academic_system.media import file_reader as fr

                irec = fr.read_image_file(opts.local_path, enable_ocr=opts.use_ocr)
                imeta = irec.get("metadata") or {}
                if imeta:
                    ctx.media_info.update({k: v for k, v in imeta.items() if v})
                    dt = str(imeta.get("datetime_original") or imeta.get("datetime") or "")
                    if dt and not ctx.date_iso:
                        _, iso_d = extract_and_normalize_dates(dt.replace(":", "-", 2), target_format="iso_8601")
                        if iso_d:
                            ctx.date_iso = iso_d
                            ctx.year = ctx.year or iso_d[:4]
                    applied = True
                ocr_txt = str(irec.get("text") or "").strip()
                if ocr_txt:
                    ctx.text_snippet = (ctx.text_snippet + "\n" + ocr_txt).strip()[:2500]
                    first_line = next((ln.strip() for ln in ocr_txt.splitlines() if len(ln.strip()) >= 5), "")
                    if first_line and (not ctx.title_hint or re.match(r"^(?:img|dsc|pxl|screenshot|scan)", ctx.cleaned_stem, re.I)):
                        ctx.title_hint = first_line[:90]
                    applied = True
            except Exception:
                pass

        # Âm thanh / Video: trích thẻ ID3 / Vorbis / Media
        elif ext in {"mp3", "m4a", "wav", "flac", "ogg", "mp4", "mkv", "mov", "avi", "webm"}:
            try:
                from karius_academic_system.media import file_reader as fr

                mrec = fr.read_media_file(opts.local_path)
                mmeta = mrec.get("metadata") or {}
                if mmeta:
                    ctx.media_info.update({k: v for k, v in mmeta.items() if v})
                    if mmeta.get("title") and not ctx.title_hint:
                        ctx.title_hint = str(mmeta["title"]).strip()
                    if mmeta.get("artist") and not ctx.author_hint:
                        ctx.author_hint = str(mmeta["artist"]).strip()
                    if mmeta.get("year") and not ctx.year:
                        m_y = _RE_YEAR_4.search(str(mmeta["year"]))
                        if m_y:
                            ctx.year = m_y.group(1)
                    applied = True
            except Exception:
                pass

        # PDF scan chưa có lớp chữ: gọi OCR trang đầu khi bật `use_ocr=True`
        elif ext == "pdf" and opts.use_ocr and not ctx.text_snippet.strip():
            try:
                from karius_academic_system.core.ocr import ocr_pdf_pages

                ocr_txt, _ = ocr_pdf_pages(opts.local_path, max_ocr_pages=1)
                if ocr_txt.strip():
                    ctx.text_snippet = ocr_txt[:2500]
                    first_line = next((ln.strip() for ln in ocr_txt.splitlines() if len(ln.strip()) >= 5), "")
                    if first_line and not ctx.title_hint:
                        ctx.title_hint = first_line[:90]
                    applied = True
            except Exception:
                pass

        if applied:
            ctx.stages_applied.append(self.name)


# ============================================================================
# TẦNG 5: KHÔI PHỤC DẤU TIẾNG VIỆT & PHÂN LOẠI DANH MỤC QUỐC TẾ (DDC / ISO / JD)
# ============================================================================
class DiacriticAndTaxonomyProcessor:
    name = "diacritic_taxonomy"

    def process(self, ctx: NamingContext, opts: PipelineOptions) -> None:
        # 1. Khôi phục dấu tiếng Việt khi quy tắc cho phép giữ dấu và tên gốc là tiếng Việt không dấu
        if not opts.rules.strip_accents and not opts.rules.posix_portable_only:
            target_str = ctx.title_hint or ctx.cleaned_stem
            if target_str and sc.strip_accents(target_str) == target_str:
                restored = self._restore_vietnamese_if_applicable(target_str, ctx.parent_path, opts)
                if restored and restored != target_str:
                    if ctx.title_hint:
                        ctx.title_hint = restored
                    else:
                        ctx.cleaned_stem = restored
                    ctx.stages_applied.append("vn_diacritic_restore")

        # 2. Suy luận phân loại quốc tế (Area + Domain + DDC + Johnny.Decimal + ISO Code)
        folder_ctx = f"{ctx.parent_path}/{ctx.cleaned_stem}".strip("/") if ctx.is_folder else ctx.parent_path
        text_hint = " ".join(
            p for p in (ctx.title_hint, ctx.cleaned_stem, ctx.author_hint, " ".join(ctx.keywords[:6]), ctx.text_snippet[:400]) if p
        )
        ctx.taxonomy = infer_category_taxonomy(folder_ctx, text_hint)
        ctx.stages_applied.append(self.name)

    @staticmethod
    def _restore_vietnamese_if_applicable(text: str, parent_path: str, opts: PipelineOptions) -> str:
        """Khôi phục dấu an toàn chỉ khi nhận diện rõ cụm từ tiếng Việt (tránh làm hỏng tên tiếng Anh)."""
        try:
            from karius_academic_system.ops import normalizer as norm

            # Giữ nguyên vẹn ngày ISO 8601 (`YYYY-MM-DD`) và nhãn SemVer (`v2.0`) khi tách từ khôi phục dấu
            tokens = re.findall(r"(?:19|20)\d{2}-\d{2}-\d{2}|v\d+(?:\.\d+)+|[A-Za-z0-9]+", text)
            if not tokens:
                return text
            low_tokens = [t.lower() for t in tokens]
            en_hits = sum(1 for t in low_tokens if t in norm.ENGLISH_WORDS)
            vi_hits = sum(1 for t in low_tokens if t in norm.CURATED_PHRASES)
            # Kiểm tra thêm cụm ghép 2 từ (bigram) không dấu
            for i in range(len(low_tokens) - 1):
                if (low_tokens[i] + low_tokens[i + 1]) in norm.CURATED_PHRASES:
                    vi_hits += 2
            if vi_hits == 0 or (en_hits >= vi_hits and en_hits >= 2):
                return text

            if opts.diacritic_engine is not None and not any(re.match(r"^(?:19|20)\d{2}-\d{2}-\d{2}$|^v\d+\.\d+", t) for t in tokens):
                local_map = opts.diacritic_engine.build_local_map(parent_path) if parent_path else None
                return opts.diacritic_engine.restore_segment(text, local_map=local_map)

            # Tra cứu nhanh bảo toàn nguyên vẹn ngày ISO 8601 & SemVer
            out_parts: List[str] = []
            i = 0
            n = len(tokens)
            while i < n:
                if re.match(r"^(?:19|20)\d{2}-\d{2}-\d{2}$|^v\d+(?:\.\d+)+$", tokens[i], re.I):
                    out_parts.append(tokens[i])
                    i += 1
                    continue
                matched = None
                for w in range(min(4, n - i), 0, -1):
                    sub_slice = tokens[i : i + w]
                    if any(re.match(r"^(?:19|20)\d{2}-\d{2}-\d{2}$|^v\d+(?:\.\d+)+$", t, re.I) for t in sub_slice):
                        continue
                    joined = "".join(low_tokens[i : i + w])
                    if joined in norm.CURATED_PHRASES:
                        matched = (w, norm.CURATED_PHRASES[joined])
                        break
                    if w == 1 and joined in sc.ACRONYMS_UPPER:
                        matched = (1, sc.ACRONYMS_UPPER[joined])
                        break
                if matched:
                    w, val = matched
                    out_parts.append(val)
                    i += w
                else:
                    out_parts.append(tokens[i])
                    i += 1
            return " ".join(out_parts)
        except Exception:
            return text


DEFAULT_PROCESSORS: Sequence[NamingProcessor] = (
    HygieneAndStructureProcessor(),
    ContentAndMetadataProcessor(),
    CitationIdentifierProcessor(),
    MediaAndOCRProcessor(),
    DiacriticAndTaxonomyProcessor(),
)


def _resolve_collision(name: str, taken_names: Optional[Set[str]], *, is_folder: bool, mime: str, rules: NamingRuleSet) -> str:
    """Bảo đảm tên đề xuất không đụng độ với bất kỳ tệp/thư mục anh em nào trong cùng thư mục."""
    if not taken_names:
        return name
    key = sc.nfc(name).lower()
    if key not in taken_names:
        return name
    base, ext = (name, "") if is_folder else sc.split_ext(name, mime)
    for idx in range(2, 500):
        if rules.posix_portable_only or rules.file_case in {"snake", "kebab"}:
            sep = "-" if rules.file_case == "kebab" else "_"
            cand = f"{base}{sep}{idx:02d}" + (f".{ext}" if ext else "")
        else:
            cand = f"{base} ({idx})" + (f".{ext}" if ext else "")
        if sc.nfc(cand).lower() not in taken_names:
            return cand
    return name


def run_naming_pipeline(
    name: str,
    *,
    is_folder: bool = False,
    mime: str = "",
    parent_path: str = "",
    local_path: Optional[Path] = None,
    item_id: str = "",
    text_override: str = "",
    rules: Optional[NamingRuleSet] = None,
    preset: Optional[str] = None,
    catalog_profile: Optional[str] = None,
    use_ai: bool = True,
    use_content: bool = True,
    use_ocr: bool = False,
    lookup_citations: bool = False,
    use_cache: bool = True,
    index: Optional[Dict[str, Any]] = None,
    diacritic_engine: Optional[Any] = None,
    taken_names: Optional[Set[str]] = None,
    review_threshold: float = 0.72,
    extra_processors: Optional[Sequence[NamingProcessor]] = None,
) -> Dict[str, Any]:
    """Chạy toàn bộ Pipeline 6 tầng + AI cho một tệp hoặc thư mục (chỉ đọc, an toàn tuyệt đối)."""
    if rules is not None:
        active_rules = rules
    elif preset and preset in NAMING_PRESETS:
        active_rules = preset_rules(preset)
    else:
        active_rules, _ = get_active_naming_rules()

    cat_prof = catalog_profile or active_rules.catalog_profile or "academic_v7"
    if cat_prof not in CATALOG_NAMING_PROFILES:
        cat_prof = "academic_v7"

    opts = PipelineOptions(
        rules=active_rules,
        catalog_profile=cat_prof,
        local_path=Path(local_path) if local_path else None,
        item_id=item_id,
        text_override=text_override,
        use_ai=use_ai,
        use_content=use_content,
        use_ocr=use_ocr,
        lookup_citations=lookup_citations,
        use_cache=use_cache,
        review_threshold=review_threshold,
        index=index,
        diacritic_engine=diacritic_engine,
    )

    ctx = NamingContext(
        original_name=name,
        is_folder=is_folder,
        mime=mime,
        parent_path=parent_path,
    )

    processors: List[NamingProcessor] = list(DEFAULT_PROCESSORS)
    if extra_processors:
        processors.extend(extra_processors)

    for proc in processors:
        proc.process(ctx, opts)

    ai_res: AINamingResult = suggest_name_with_ai(
        ctx,
        rules=active_rules,
        catalog_profile=cat_prof,
        use_llm=use_ai,
        use_cache=use_cache,
        review_threshold=review_threshold,
    )

    # Giải quyết đụng độ trong cùng thư mục (nếu có)
    if taken_names is not None:
        resolved = _resolve_collision(
            ai_res.suggested_name,
            taken_names,
            is_folder=is_folder,
            mime=mime,
            rules=active_rules,
        )
        if resolved != ai_res.suggested_name:
            ai_res.suggested_name = resolved
            ai_res.changed = (resolved != ai_res.original_name)
            ai_res.stages_applied.append("collision_resolver")

    out = ai_res.to_dict()
    out["identifiers"] = ctx.identifiers
    out["keywords"] = ctx.keywords
    out["media_info"] = ctx.media_info
    out["taxonomy"] = ctx.taxonomy
    return out


def plan_batch_naming(
    index: Dict[str, Dict[str, Any]],
    *,
    branch: Optional[str] = None,
    rules: Optional[NamingRuleSet] = None,
    preset: Optional[str] = None,
    catalog_profile: Optional[str] = None,
    use_ai: bool = True,
    use_content: bool = True,
    use_ocr: bool = False,
    lookup_citations: bool = False,
    include_folders: bool = True,
    only_noncompliant: bool = False,
    max_items: int = 100,
    review_threshold: float = 0.72,
) -> Dict[str, Any]:
    """
    Lập kế hoạch đặt tên chuẩn quốc tế + AI theo lô trên toàn kho hoặc một nhánh (mặc định dry-run).
    Tự động bỏ qua vùng cách ly, vùng ngoại lệ kỹ thuật và bảng `Danh Mục Hệ Thống`.
    """
    if rules is not None:
        active_rules = rules
    elif preset and preset in NAMING_PRESETS:
        active_rules = preset_rules(preset)
    else:
        active_rules, _ = get_active_naming_rules()

    cat_prof = catalog_profile or active_rules.catalog_profile or "academic_v7"
    norm_branch = sc.normalize_branch(branch) if branch else None
    b_prefix = (norm_branch.rstrip("/") + "/") if norm_branch else ""

    # Nạp bộ khôi phục dấu ngữ cảnh một lần cho toàn lô
    diacritic_engine = None
    try:
        from karius_academic_system.ops import normalizer as norm

        diacritic_engine = norm.ContextualDiacriticEngine(index)
    except Exception:
        diacritic_engine = None

    items_out: List[Dict[str, Any]] = []
    scanned = 0
    changed_count = 0
    needs_review_count = 0
    cap = max(1, min(1000, int(max_items)))

    for path in sorted(index.keys()):
        if norm_branch and not (path == norm_branch or path.startswith(b_prefix)):
            continue
        if sc.is_quarantine_path(path) and not (norm_branch and sc.is_quarantine_path(norm_branch)):
            continue
        if ".obsidian" in path:
            continue

        data = index[path]
        dir_items = data.get("items", [])
        taken: Set[str] = {sc.nfc(it.get("name", "")).lower() for it in dir_items}

        for it in dir_items:
            if len(items_out) >= cap:
                break
            is_folder = it.get("mimeType") == sc.FOLDER_MIME
            name = it.get("name", "")
            if is_folder and not include_folders:
                continue
            if not is_folder and (sc.is_tech_exception(path, name) or name.startswith("Danh Mục Hệ Thống - ")):
                continue
            if name.startswith("."):
                continue

            scanned += 1
            if only_noncompliant:
                pre_issues = evaluate_name_with_rules(name, is_folder=is_folder, mime=it.get("mimeType", ""), parent_path=path, rules=active_rules)
                if not pre_issues:
                    continue

            # Xác định đường dẫn cục bộ thật nếu là kho Local FS
            local_p: Optional[Path] = None
            iid = str(it.get("id") or "")
            if iid.startswith("loc:"):
                try:
                    vc = sc.active_vault()
                    if vc and vc.source_kind == "local":
                        cand = sc.local_path_from_id(Path(vc.root), iid)
                        if cand.is_file():
                            local_p = cand
                except Exception:
                    local_p = None

            # Tạm gỡ tên cũ khỏi `taken` để không tự coi chính mình là đụng độ
            own_key = sc.nfc(name).lower()
            taken_others = taken - {own_key}
            res = run_naming_pipeline(
                name,
                is_folder=is_folder,
                mime=it.get("mimeType", ""),
                parent_path=path,
                local_path=local_p,
                item_id=iid,
                rules=active_rules,
                catalog_profile=cat_prof,
                use_ai=use_ai,
                use_content=use_content,
                use_ocr=use_ocr,
                lookup_citations=lookup_citations,
                index=index,
                diacritic_engine=diacritic_engine,
                taken_names=taken_others,
                review_threshold=review_threshold,
            )
            taken.add(sc.nfc(res["suggested_name"]).lower())
            if res["changed"]:
                changed_count += 1
            if res["needs_review"]:
                needs_review_count += 1
            res["id"] = iid
            res["parent_path"] = path
            res["parent_id"] = data.get("id", "")
            items_out.append(res)
        if len(items_out) >= cap:
            break

    return {
        "ok": True,
        "preset": active_rules.preset,
        "catalog_profile": cat_prof,
        "branch": norm_branch or sc.ROOT_NAME,
        "summary": {
            "scanned": scanned,
            "planned_items": len(items_out),
            "changed_count": changed_count,
            "unchanged_count": len(items_out) - changed_count,
            "needs_review_count": needs_review_count,
            "high_confidence_changes": sum(1 for x in items_out if x["changed"] and not x["needs_review"]),
        },
        "items": items_out,
    }


def execute_batch_naming(
    plan: Dict[str, Any],
    *,
    drive: Optional[Any] = None,
    db: Optional[Any] = None,
    index: Optional[Dict[str, Any]] = None,
    execute: bool = False,
    min_confidence: float = 0.70,
    skip_review_items: bool = False,
) -> Dict[str, Any]:
    """
    Thực thi kế hoạch đặt tên chuẩn quốc tế + AI theo lô (mặc định dry-run).
    - Tự động sắp xếp thư mục sâu nhất trước để tránh hỏng đường dẫn Local FS.
    - Ghi toàn bộ thao tác vào `StorageDB` Unified Undo Journal (`kind="ai_naming_v8"`) để hoàn tác 1 lệnh.
    """
    raw_items = [x for x in (plan.get("items") or []) if x.get("changed")]
    eligible: List[Dict[str, Any]] = []
    skipped_low_conf = 0
    for it in raw_items:
        if float(it.get("confidence", 0.0)) < min_confidence:
            skipped_low_conf += 1
            continue
        if skip_review_items and it.get("needs_review"):
            skipped_low_conf += 1
            continue
        eligible.append(it)

    # Sắp xếp tệp trước, sau đó thư mục sâu nhất trước (bottom-up) để an toàn khi đổi tên thư mục cha
    eligible.sort(key=lambda x: (1 if x.get("is_folder") else 0, -str(x.get("parent_path", "")).count("/")))

    if not execute:
        return {
            "ok": True,
            "execute": False,
            "would_rename": len(eligible),
            "skipped_low_confidence": skipped_low_conf,
            "renamed": 0,
            "errors": [],
            "batch_id": "",
        }

    drv = drive or sc.create_drive()
    pairs = [(it["id"], it["suggested_name"]) for it in eligible if it.get("id")]
    by_id = {it["id"]: it for it in eligible if it.get("id")}
    results = drv.batch_rename(pairs) if pairs else []

    actions: List[UndoAction] = []
    errors: List[str] = []
    renamed_map: Dict[str, str] = {}

    for fid, ok, err in results:
        rec = by_id[fid]
        if ok:
            renamed_map[fid] = rec["suggested_name"]
            actions.append(
                UndoAction(
                    op="ai_naming_rename",
                    item_id=fid,
                    old_name=rec["original_name"],
                    new_name=rec["suggested_name"],
                    old_parent_id=rec.get("parent_id", ""),
                    path=rec.get("parent_path", ""),
                    extra={
                        "preset": rec.get("preset", ""),
                        "confidence": rec.get("confidence", 0.0),
                        "provider": rec.get("provider", ""),
                    },
                )
            )
        else:
            errors.append(f"{rec['original_name']}: {err}")

    if index is not None and renamed_map:
        for meta in index.values():
            for item in meta.get("items", []):
                iid = item.get("id")
                if iid in renamed_map:
                    item["name"] = renamed_map[iid]

    batch_id = ""
    if actions:
        if db is not None:
            batch_id = db.record_undo_batch(
                kind="ai_naming_v8",
                actions=actions,
                description=f"Đặt tên chuẩn quốc tế + AI ({len(renamed_map)} mục, preset {plan.get('preset', '')})",
            )
        else:
            try:
                with sc.StorageDB() as own_db:
                    batch_id = own_db.record_undo_batch(
                        kind="ai_naming_v8",
                        actions=actions,
                        description=f"Đặt tên chuẩn quốc tế + AI ({len(renamed_map)} mục, preset {plan.get('preset', '')})",
                    )
            except Exception:
                pass

    return {
        "ok": len(errors) == 0,
        "execute": True,
        "renamed": len(renamed_map),
        "skipped_low_confidence": skipped_low_conf,
        "errors": errors,
        "batch_id": batch_id,
    }


def pipeline_capabilities() -> Dict[str, Any]:
    """Trả về thông tin đầy đủ các chuẩn quốc tế, hồ sơ danh mục V8 và các chương trình xử lý/AI đang sẵn sàng."""
    rules, source = get_active_naming_rules()
    ai_cfg = load_ai_config()
    return {
        "ok": True,
        "active_rules_source": source,
        "active_preset": rules.preset,
        "active_catalog_profile": rules.catalog_profile,
        "ai_provider": ai_cfg.provider,
        "ai_model": ai_cfg.model,
        "presets": {
            k: {
                "name": v["name"],
                "standard": v.get("standard", ""),
                "description": v["description"],
                "file_template": v["rules"].get("file_template", ""),
                "catalog_profile": v["rules"].get("catalog_profile", "academic_v7"),
            }
            for k, v in NAMING_PRESETS.items()
        },
        "catalog_profiles": CATALOG_NAMING_PROFILES,
        "processors": [
            {"id": "hygiene_structure", "name": "Khử nhiễu & Chuẩn hóa ISO 8601 / SemVer", "enabled": True},
            {"id": "content_metadata", "name": "Trích xuất Nội dung & Siêu dữ liệu (PDF/EPUB/DOCX/MD/YAML/HTML)", "enabled": True},
            {"id": "citation_resolver", "name": "Nhận diện & Tra cứu Học thuật (DOI / ISBN / arXiv)", "enabled": True},
            {"id": "media_ocr", "name": "Phân tích Đa phương tiện (EXIF/ID3/Video) & OCR", "enabled": True},
            {"id": "diacritic_taxonomy", "name": "Khôi phục Dấu Tiếng Việt & Phân loại Quốc tế (ISO / DDC / Johnny.Decimal)", "enabled": True},
            {"id": "ai_naming", "name": f"Trợ lý AI Đặt tên ({ai_cfg.provider} / {ai_cfg.model}) + Hàng rào Quy tắc", "enabled": True},
        ],
    }

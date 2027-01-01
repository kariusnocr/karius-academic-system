"""Pipeline Xử Lý & Đặt Tên Tệp/Thư Mục/Danh Mục Tích Hợp AI Chuẩn Quốc Tế (`ops/naming_pipeline.py`) — KAS V8."""

from __future__ import annotations

import collections
import contextlib
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Protocol, Sequence, Set

from karius_academic_system import core as sc
from karius_academic_system.ai.naming_ai import AINamingResult, NamingContext, load_ai_config, suggest_name_with_ai
from karius_academic_system.core.context import VaultContext
from karius_academic_system.core.models import UndoAction
from karius_academic_system.core.naming_rules import (
    CATALOG_NAMING_PROFILES,
    NAMING_PRESETS,
    NamingRuleSet,
    evaluate_name_with_rules,
    extract_and_normalize_dates,
    extract_and_normalize_version,
    get_active_naming_rules,
    infer_category_taxonomy,
    preset_rules,
)

_ACADEMIC_VI_PHRASES: Dict[str, str] = dict(
    item.split(":", 1)
    for item in ["giaotrinh:Giáo Trình", "triethoc:Triết Học", "daicuong:Đại Cương", "nhapmon:Nhập Môn", "tailieu:Tài Liệu", "thamkhao:Tham Khảo", "decuong:Đề Cương", "baigiang:Bài Giảng", "baitap:Bài Tập", "tracnghiem:Trắc Nghiệm", "tuluan:Tự Luận", "dethi:Đề Thi", "dethithu:Đề Thi Thử", "dapan:Đáp Án", "loigiai:Lời Giải", "ontap:Ôn Tập", "chuyende:Chuyên Đề", "lythuyet:Lý Thuyết", "thuchanh:Thực Hành", "huongdan:Hướng Dẫn", "tongquan:Tổng Quan", "hethong:Hệ Thống", "baocao:Báo Cáo", "nghiencuu:Nghiên Cứu", "luanvan:Luận Văn", "tieuluan:Tiểu Luận", "khoahoc:Khoa Học", "lichsu:Lịch Sử", "vanhoc:Văn Học", "tamly:Tâm Lý", "tamlyhoc:Tâm Lý Học", "kinhte:Kinh Tế", "tongiao:Tôn Giáo", "huyenhoc:Huyền Học", "toanhoc:Toán Học", "vatly:Vật Lý", "hoahoc:Hóa Học", "sinhhoc:Sinh Học", "yhoc:Y Học", "suckhoe:Sức Khỏe", "giaiphau:Giải Phẫu", "ngonngu:Ngôn Ngữ", "tienganh:Tiếng Anh", "tiengtrung:Tiếng Trung", "tiengphap:Tiếng Pháp", "congnghe:Công Nghệ", "laptrinh:Lập Trình", "phienban:Phiên Bản", "sieuhinh:Siêu Hình", "nhanthuc:Nhận Thức", "phuongtay:Phương Tây", "phuongdong:Phương Đông", "codai:Cổ Đại", "hiendai:Hiện Đại", "kinhdien:Kinh Điển", "luocsu:Lược Sử", "nhanhoc:Nhân Học", "xahoihoc:Xã Hội Học", "phaply:Pháp Lý", "luathoc:Luật Học", "giaoduc:Giáo Dục", "daihoc:Đại Học", "caohoc:Cao Học", "chungchi:Chứng Chỉ", "sangtac:Sáng Tác", "suutam:Sưu Tầm", "bientap:Biên Tập", "ghichep:Ghi Chép", "trichdan:Trích Dẫn", "sohoa:Số Hóa", "sach:Sách", "chuong:Chương", "tap:Tập", "phan:Phần"]
)
_ENGLISH_KEEP_WORDS: Set[str] = set(
    ["section", "track", "course", "lecture", "worksheet", "reading", "listening", "writing", "speaking", "test", "unit", "lesson", "part", "volume", "chapter", "file", "audio", "video", "slide", "slides", "outline", "review", "ebook", "vocabulary", "english", "grammar", "practice", "book", "workbook", "student", "teacher", "edition", "answer", "key", "guide", "introduction", "advanced", "intermediate", "basic", "complete", "official", "academic", "general", "training", "mock", "exam", "paper", "sample", "essay", "task", "topic", "strategy", "science", "history", "philosophy", "psychology", "economics", "finance", "management", "mind", "world", "learning", "the", "and", "for", "with", "from", "into", "about", "document", "final", "version", "draft", "note", "notes", "summary", "research", "study", "ethics", "demonstrated", "geometric", "order", "critique", "pure", "reason", "treatise", "clinical"]
)
_STOPWORDS_LIGHT: Set[str] = set(["the", "and", "for", "with", "that", "this", "from", "are", "was", "were", "have", "has", "not", "but", "của", "và", "các", "trong", "cho", "với", "một", "những", "được", "này", "khi", "theo", "từ", "về", "như"])
_VI_CHARS_RE = re.compile(r"[àáảãạăằắẳẵặâầấẩẫậđèéẻẽẹêềếểễệìíỉĩịòóỏõọôồốổỗộơờớởỡợùúủũụưừứửữựỳýỷỹỵ]", re.I)
_RE_COPY_PREFIX = re.compile(r"^(?:copy\s+of\s+|bản\s+sao\s+của\s+|ban\s+sao\s+cua\s+|sao\s+chép\s+của\s+)", re.I)
_RE_DUPLICATE_SUFFIX = re.compile(r"\s*(?:\(\d+\)|-\s*copy|\s+copy(?:\s+\d+)?|-\s*shortcut)\s*$", re.I)
_RE_NOISE_TAGS = re.compile(r"(?i)[\s._-]*(?:\[?(?:z-lib\.org|libgen\.li|annas-archive|pdfdrive|oceanofpdf|watermarked|stamped|compressed|final_final|final\s+final|new\s+final)\]?)")
_RE_YEAR_4 = re.compile(r"(?<![0-9])((?:1[4-9]|20)\d{2})(?![0-9])")
_RE_ISO_OR_VER = re.compile(r"^(?:19|20)\d{2}-\d{2}-\d{2}$|^v\d+(?:\.\d+)+$", re.I)
_EXT_DOC_TYPE: Dict[str, str] = {
    ext: kind for kind, exts in (
        ("book", "epub mobi azw3 djvu prc"), ("document", "pdf doc docx odt rtf"), ("lecture", "ppt pptx odp key"),
        ("dataset", "xls xlsx csv tsv"), ("note", "md txt"), ("paper", "tex"), ("citation", "bib ris"),
        ("audio", "mp3 m4a wav flac ogg"), ("video", "mp4 mkv mov avi webm"), ("image", "jpg jpeg png webp tif tiff bmp"),
        ("code", "py js ts"), ("config", "json yaml yml"),
    ) for ext in exts.split()
}


def _detect_language_and_keywords(text: str, meta: Optional[Dict[str, Any]] = None) -> tuple[str, List[str]]:
    sample = (text or "")[:12_000]
    lang = ("vi" if len(_VI_CHARS_RE.findall(sample)) >= 3 else "en") if sample.strip() else (str(meta["language"])[:2].lower() if meta and meta.get("language") else "unknown")
    words = [w.lower() for w in re.findall(r"[A-Za-zÀ-ỹ0-9]+", sample)]
    valid = lambda w, n: len(w) >= n and not w.isdigit() and w not in _STOPWORDS_LIGHT  # noqa: E731
    bigrams = [f"{words[i]} {words[i + 1]}" for i in range(len(words) - 1) if valid(words[i], 2) and valid(words[i + 1], 2)]
    top_kw = [k for k, _ in collections.Counter(bigrams).most_common(4)]
    for k, _ in collections.Counter(w for w in words if valid(w, 3)).most_common(6):
        if k not in top_kw:
            top_kw.append(k)
        if len(top_kw) >= 6:
            break
    return lang, top_kw


def _apply_date_hint(raw: str, ctx: NamingContext) -> None:
    if raw and not ctx.date_iso and (iso_d := extract_and_normalize_dates(raw, target_format="iso_8601")[1]):
        ctx.date_iso, ctx.year = iso_d, ctx.year or iso_d[:4]


def _first_meaningful_line(text: str) -> str:
    return next((ln.strip()[:90] for ln in text.splitlines() if len(ln.strip()) >= 5), "")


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


class HygieneAndStructureProcessor:
    name = "hygiene_structure"

    def process(self, ctx: NamingContext, opts: PipelineOptions) -> None:
        raw = sc.nfc(ctx.original_name or "").strip()
        stem, ext = (raw, "") if ctx.is_folder else sc.split_ext(raw, ctx.mime)
        ctx.ext = ext.lower() if (ext and opts.rules.lowercase_extension) else ext
        cleaned = _RE_DUPLICATE_SUFFIX.sub("", _RE_NOISE_TAGS.sub(" ", _RE_COPY_PREFIX.sub("", stem).strip())).strip()
        cleaned = re.sub(r"\s{2,}", " ", re.sub(r"[\x00-\x1f\x7f\u200b-\u200f\ufeff]", "", cleaned)).strip()

        norm_d, found_iso = extract_and_normalize_dates(cleaned, target_format=opts.rules.date_format if opts.rules.normalize_dates_to_iso else "none")
        if found_iso:
            ctx.date_iso, ctx.year = found_iso, found_iso[:4]
            cleaned = norm_d if opts.rules.normalize_dates_to_iso else cleaned
        elif m_yr := _RE_YEAR_4.search(cleaned):
            ctx.year = m_yr.group(1)

        if not ctx.is_folder and opts.rules.file_forbid_index_prefix:
            cleaned = re.sub(r"^\d{1,3}[_.\s-]+(?=[A-Za-zÀ-ỹ])", "", re.sub(r"^\[\d{1,3}\]\s*", "", cleaned)).strip()
        norm_v, found_ver = extract_and_normalize_version(cleaned, style=opts.rules.version_style if opts.rules.normalize_version_tags else "none")
        if found_ver:
            ctx.version, cleaned = found_ver, (norm_v if opts.rules.normalize_version_tags else cleaned)

        if ctx.is_folder:
            ctx.doc_type = "folder"
        else:
            low_a = sc.strip_accents(cleaned).lower()
            ctx.doc_type = next(
                (dt for dt, kws in (("exam", ("de thi", "thi thu", "trac nghiem", "dap an", "exam")), ("lecture", ("bai giang", "giao trinh", "slide", "lecture", "course")), ("paper", ("luan van", "tieu luan", "bai bao", "nghiencuu", "paper", "thesis"))) if any(k in low_a for k in kws)),
                _EXT_DOC_TYPE.get(ctx.ext.lower(), "document"),
            )
            if m_apa := re.match(r"^([^-()]{2,60})\s*\(((?:18|19|20)\d{2})\)\s*[-–]\s*(.+)$", cleaned):
                ctx.author_hint, ctx.year, ctx.title_hint = m_apa.group(1).strip(), ctx.year or m_apa.group(2).strip(), m_apa.group(3).strip()
            elif " - " in cleaned:
                left, right = cleaned.split(" - ", 1)
                ctx.title_hint = left.strip()
                ctx.author_hint = ctx.author_hint or next((rp for rp in (p.strip() for p in right.split(",") if p.strip()) if not re.match(r"^(?:\d{4}(?:-\d{2}-\d{2})?|\d{2}-\d{2}-\d{4}|v\d+(?:\.\d+)*|r\d+)$", rp, re.I)), "")
        ctx.cleaned_stem = cleaned
        ctx.stages_applied.append(self.name)


def _parse_markdown_frontmatter(text: str) -> Dict[str, str]:
    out: Dict[str, str] = {}
    if m_fm := re.match(r"^---\s*\n(.*?)\n---\s*\n", text or "", flags=re.S):
        for line in m_fm.group(1).splitlines():
            if ":" in line:
                k, v = (p.strip() for p in line.split(":", 1))
                if k.lower() in {"title", "author", "creator", "date", "year", "language", "lang", "version"} and (cv := v.strip("\"'")):
                    out[k.lower()] = cv
    if "title" not in out and text:
        for line in text.splitlines()[:25]:
            if (s := line.strip()).startswith("# ") and len(s) > 3:
                out["title"] = s[2:].strip(" #")
                break
    return out


class ContentAndMetadataProcessor:
    name = "content_metadata"

    @staticmethod
    def _load_content_and_record(ctx: NamingContext, opts: PipelineOptions) -> tuple[Optional[Dict[str, Any]], str]:
        rec: Optional[Dict[str, Any]] = None
        text = opts.text_override or ""
        if opts.local_path and opts.local_path.is_file():
            try:
                from karius_academic_system.media import file_reader as fr

                rec = fr.read_local_file(opts.local_path, name=ctx.original_name, mime=ctx.mime, max_pages=8, enable_ocr=False)
                text = text or str(rec.get("text") or "")
            except Exception:
                if ctx.ext.lower() in {"md", "txt", "html", "htm", "csv", "json"}:
                    with contextlib.suppress(Exception):
                        text = opts.local_path.read_text(encoding="utf-8", errors="replace")[:12_000]
        if not text and opts.item_id:
            with contextlib.suppress(Exception):
                from karius_academic_system.media import file_reader as fr

                if cached := fr.load_cached_record(opts.item_id, include_text=True):
                    rec, text = cached, str(cached.get("text") or "")
            if not text:
                with contextlib.suppress(Exception), sc.StorageDB() as db:
                    text = "\n".join(str(c.get("text") or "") for c in db.get_doc_chunks(opts.item_id, limit=3))
        return rec, text

    @staticmethod
    def _apply_metadata_hints(ctx: NamingContext, meta: Dict[str, Any]) -> None:
        meta_title = str(meta.get("title") or "").strip()
        is_generic_hint = not ctx.title_hint or len(ctx.title_hint) <= 4 or bool(re.match(r"^(?:scan|doc|img|file)\d*$", ctx.title_hint, re.I))
        if len(meta_title) >= 3 and meta_title.lower() not in {"untitled", "document", "microsoft word"} and is_generic_hint:
            ctx.title_hint = meta_title
        ctx.author_hint = ctx.author_hint or str(meta.get("author") or meta.get("creator") or "").strip()
        _apply_date_hint(str(meta.get("date") or meta.get("creation_date") or "").strip(), ctx)
        if not ctx.year and (m_y := _RE_YEAR_4.search(str(meta.get("year") or ""))):
            ctx.year = m_y.group(1)
        if not ctx.language and (ml := str(meta.get("language") or meta.get("lang") or "").strip()):
            ctx.language = ml[:2].lower()

    def process(self, ctx: NamingContext, opts: PipelineOptions) -> None:
        if ctx.is_folder or not opts.use_content:
            return
        rec, text = self._load_content_and_record(ctx, opts)
        meta = dict((rec or {}).get("metadata") or {})
        if ctx.ext.lower() in {"md", "txt"} and text:
            for k, v in _parse_markdown_frontmatter(text).items():
                meta.setdefault(k, v)
        self._apply_metadata_hints(ctx, meta)
        if text:
            ctx.text_snippet = text[:2500]
            with contextlib.suppress(Exception):
                lang, ctx.keywords = _detect_language_and_keywords(text, meta)
                ctx.language = lang if lang != "unknown" else ctx.language
        if meta or text:
            ctx.stages_applied.append(self.name)


class CitationIdentifierProcessor:
    name = "citation_resolver"

    def process(self, ctx: NamingContext, opts: PipelineOptions) -> None:
        if ctx.is_folder:
            return
        try:
            from karius_academic_system.ops.citations import extract_identifiers, resolve_citation

            ids = extract_identifiers(f"{ctx.original_name}\n{ctx.text_snippet[:2000]}")
            if not any(ids.values()):
                return
            ctx.identifiers = ids
            ctx.stages_applied.append("identifier_extract")
            if not opts.lookup_citations:
                return
            resolved = resolve_citation(doi=(ids.get("doi") or [""])[0], isbn=(ids.get("isbn") or [""])[0], arxiv_id=(ids.get("arxiv_id") or [""])[0])
            if not resolved.get("ok"):
                return
            cit = resolved.get("citation") or {}
            authors = cit.get("authors") or []
            ctx.citation = {
                "title": str(cit.get("title") or "").strip(),
                "author": (", ".join(str(a) for a in authors[:2]) if isinstance(authors, list) else str(authors)).strip(),
                **{k: str(cit.get(k) or "").strip() for k in ("year", "venue", "doi", "isbn", "arxiv_id")},
            }
            ctx.title_hint, ctx.author_hint, ctx.year = ctx.citation["title"] or ctx.title_hint, ctx.citation["author"] or ctx.author_hint, ctx.citation["year"] or ctx.year
            ctx.doc_type = "paper" if (ctx.citation["doi"] or ctx.citation["arxiv_id"]) else "book"
            ctx.stages_applied.append(self.name)
        except Exception:
            pass


class MediaAndOCRProcessor:
    name = "media_ocr"
    _IMAGE_EXTS = frozenset({"jpg", "jpeg", "png", "webp", "tif", "tiff", "bmp"})
    _AV_EXTS = frozenset({"mp3", "m4a", "wav", "flac", "ogg", "mp4", "mkv", "mov", "avi", "webm"})

    @staticmethod
    def _process_image(ctx: NamingContext, opts: PipelineOptions) -> bool:
        applied = False
        try:
            from karius_academic_system.media import file_reader as fr

            assert opts.local_path is not None
            irec = fr.read_image_file(opts.local_path, enable_ocr=opts.use_ocr)
            if imeta := (irec.get("metadata") or {}):
                ctx.media_info.update({k: v for k, v in imeta.items() if v})
                _apply_date_hint(str(imeta.get("datetime_original") or imeta.get("datetime") or "").replace(":", "-", 2), ctx)
                applied = True
            if ocr_txt := str(irec.get("text") or "").strip():
                ctx.text_snippet = (ctx.text_snippet + "\n" + ocr_txt).strip()[:2500]
                if (first := _first_meaningful_line(ocr_txt)) and (not ctx.title_hint or re.match(r"^(?:img|dsc|pxl|screenshot|scan)", ctx.cleaned_stem, re.I)):
                    ctx.title_hint = first
                applied = True
        except Exception:
            pass
        return applied

    @staticmethod
    def _process_av_media(ctx: NamingContext, opts: PipelineOptions) -> bool:
        try:
            from karius_academic_system.media import file_reader as fr

            assert opts.local_path is not None
            if mmeta := (fr.read_media_file(opts.local_path).get("metadata") or {}):
                ctx.media_info.update({k: v for k, v in mmeta.items() if v})
                ctx.title_hint = ctx.title_hint or str(mmeta.get("title") or "").strip()
                ctx.author_hint = ctx.author_hint or str(mmeta.get("artist") or "").strip()
                if not ctx.year and (m_y := _RE_YEAR_4.search(str(mmeta.get("year") or ""))):
                    ctx.year = m_y.group(1)
                return True
        except Exception:
            pass
        return False

    @staticmethod
    def _process_pdf_ocr(ctx: NamingContext, opts: PipelineOptions) -> bool:
        try:
            from karius_academic_system.studio.vision.ocr import ocr_pdf_pages

            assert opts.local_path is not None
            if ocr_txt := ocr_pdf_pages(opts.local_path, max_ocr_pages=1)[0].strip():
                ctx.text_snippet = ocr_txt[:2500]
                ctx.title_hint = ctx.title_hint or _first_meaningful_line(ocr_txt)
                return True
        except Exception:
            pass
        return False

    def process(self, ctx: NamingContext, opts: PipelineOptions) -> None:
        if ctx.is_folder or not opts.local_path or not opts.local_path.is_file():
            return
        ext, applied = ctx.ext.lower(), False
        if ext in self._IMAGE_EXTS:
            applied = self._process_image(ctx, opts)
        elif ext in self._AV_EXTS:
            applied = self._process_av_media(ctx, opts)
        elif ext == "pdf" and opts.use_ocr and not ctx.text_snippet.strip():
            applied = self._process_pdf_ocr(ctx, opts)
        if applied:
            ctx.stages_applied.append(self.name)


class DiacriticAndTaxonomyProcessor:
    name = "diacritic_taxonomy"

    def process(self, ctx: NamingContext, opts: PipelineOptions) -> None:
        if not opts.rules.strip_accents and not opts.rules.posix_portable_only:
            target = ctx.title_hint or ctx.cleaned_stem
            if (
                target
                and sc.strip_accents(target) == target
                and (restored := self._restore_vietnamese_if_applicable(target, ctx.parent_path, opts))
                and restored != target
            ):
                    if ctx.title_hint:
                        ctx.title_hint = restored
                    else:
                        ctx.cleaned_stem = restored
                    ctx.stages_applied.append("vn_diacritic_restore")
        folder_ctx = f"{ctx.parent_path}/{ctx.cleaned_stem}".strip("/") if ctx.is_folder else ctx.parent_path
        text_hint = " ".join(p for p in (ctx.title_hint, ctx.cleaned_stem, ctx.author_hint, " ".join(ctx.keywords[:6]), ctx.text_snippet[:400]) if p)
        ctx.taxonomy = infer_category_taxonomy(folder_ctx, text_hint)
        ctx.stages_applied.append(self.name)

    @staticmethod
    def _restore_vietnamese_if_applicable(text: str, parent_path: str, opts: PipelineOptions) -> str:
        try:
            tokens = re.findall(r"(?:19|20)\d{2}-\d{2}-\d{2}|v\d+(?:\.\d+)+|[A-Za-z0-9]+", text)
            if not tokens:
                return text
            low = [t.lower() for t in tokens]
            en_hits = sum(t in _ENGLISH_KEEP_WORDS for t in low)
            vi_hits = sum(t in _ACADEMIC_VI_PHRASES for t in low) + 2 * sum((low[i] + low[i + 1]) in _ACADEMIC_VI_PHRASES for i in range(len(low) - 1))
            if vi_hits == 0 or (en_hits >= vi_hits and en_hits >= 2):
                return text
            if opts.diacritic_engine is not None and not any(_RE_ISO_OR_VER.match(t) for t in tokens):
                return opts.diacritic_engine.restore_segment(text, local_map=opts.diacritic_engine.build_local_map(parent_path) if parent_path else None)
            out_parts, i, n = [], 0, len(tokens)
            while i < n:
                if _RE_ISO_OR_VER.match(tokens[i]):
                    out_parts.append(tokens[i])
                    i += 1
                    continue
                matched = None
                for w in range(min(4, n - i), 0, -1):
                    if any(_RE_ISO_OR_VER.match(t) for t in tokens[i : i + w]):
                        continue
                    joined = "".join(low[i : i + w])
                    if joined in _ACADEMIC_VI_PHRASES:
                        matched = (w, _ACADEMIC_VI_PHRASES[joined])
                        break
                    if w == 1 and joined in sc.ACRONYMS_UPPER:
                        matched = (1, sc.ACRONYMS_UPPER[joined])
                        break
                out_parts.append(matched[1] if matched else tokens[i])
                i += matched[0] if matched else 1
            return " ".join(out_parts)
        except Exception:
            return text


DEFAULT_PROCESSORS: Sequence[NamingProcessor] = (
    HygieneAndStructureProcessor(), ContentAndMetadataProcessor(), CitationIdentifierProcessor(),
    MediaAndOCRProcessor(), DiacriticAndTaxonomyProcessor(),
)


def _resolve_active_rules(rules: Optional[NamingRuleSet], preset: Optional[str], catalog_profile: Optional[str]) -> tuple[NamingRuleSet, str]:
    active = rules if rules is not None else (preset_rules(preset) if preset and preset in NAMING_PRESETS else get_active_naming_rules()[0])
    cat_prof = catalog_profile or active.catalog_profile or "academic_v7"
    return active, (cat_prof if cat_prof in CATALOG_NAMING_PROFILES else "academic_v7")


def _resolve_collision(name: str, taken_names: Optional[Set[str]], *, is_folder: bool, mime: str, rules: NamingRuleSet) -> str:
    if not taken_names or sc.nfc(name).lower() not in taken_names:
        return name
    base, ext = (name, "") if is_folder else sc.split_ext(name, mime)
    ext_s, slug_mode, sep = (f".{ext}" if ext else ""), (rules.posix_portable_only or rules.file_case in {"snake", "kebab"}), ("-" if rules.file_case == "kebab" else "_")
    for idx in range(2, 500):
        cand = f"{base}{sep}{idx:02d}{ext_s}" if slug_mode else f"{base} ({idx}){ext_s}"
        if sc.nfc(cand).lower() not in taken_names:
            return cand
    return name


def run_naming_pipeline(
    name: str, *, is_folder: bool = False, mime: str = "", parent_path: str = "", local_path: Optional[Path] = None,
    item_id: str = "", text_override: str = "", rules: Optional[NamingRuleSet] = None, preset: Optional[str] = None,
    catalog_profile: Optional[str] = None, use_ai: bool = True, use_content: bool = True, use_ocr: bool = False,
    lookup_citations: bool = False, use_cache: bool = True, index: Optional[Dict[str, Any]] = None,
    diacritic_engine: Optional[Any] = None, taken_names: Optional[Set[str]] = None, review_threshold: float = 0.72,
    extra_processors: Optional[Sequence[NamingProcessor]] = None,
) -> Dict[str, Any]:
    """Chạy toàn bộ Pipeline 6 tầng + AI cho một tệp hoặc thư mục (chỉ đọc, an toàn tuyệt đối)."""
    active_rules, cat_prof = _resolve_active_rules(rules, preset, catalog_profile)
    opts = PipelineOptions(
        rules=active_rules, catalog_profile=cat_prof, local_path=Path(local_path) if local_path else None,
        item_id=item_id, text_override=text_override, use_ai=use_ai, use_content=use_content, use_ocr=use_ocr,
        lookup_citations=lookup_citations, use_cache=use_cache, review_threshold=review_threshold,
        index=index, diacritic_engine=diacritic_engine,
    )
    ctx = NamingContext(original_name=name, is_folder=is_folder, mime=mime, parent_path=parent_path)
    for proc in (*DEFAULT_PROCESSORS, *(extra_processors or ())):
        proc.process(ctx, opts)
    ai_res: AINamingResult = suggest_name_with_ai(ctx, rules=active_rules, catalog_profile=cat_prof, use_llm=use_ai, use_cache=use_cache, review_threshold=review_threshold)
    if taken_names is not None and (resolved := _resolve_collision(ai_res.suggested_name, taken_names, is_folder=is_folder, mime=mime, rules=active_rules)) != ai_res.suggested_name:
        ai_res.suggested_name, ai_res.changed = resolved, resolved != ai_res.original_name
        ai_res.stages_applied.append("collision_resolver")
    return {**ai_res.to_dict(), "identifiers": ctx.identifiers, "keywords": ctx.keywords, "media_info": ctx.media_info, "taxonomy": ctx.taxonomy}


def plan_batch_naming(
    index: Dict[str, Dict[str, Any]], *, branch: Optional[str] = None, rules: Optional[NamingRuleSet] = None,
    preset: Optional[str] = None, catalog_profile: Optional[str] = None, use_ai: bool = True, use_content: bool = True,
    use_ocr: bool = False, lookup_citations: bool = False, include_folders: bool = True, only_noncompliant: bool = False,
    max_items: int = 100, review_threshold: float = 0.72,
) -> Dict[str, Any]:
    """Lập kế hoạch đặt tên chuẩn quốc tế + AI theo lô trên toàn kho hoặc một nhánh (mặc định dry-run)."""
    active_rules, cat_prof = _resolve_active_rules(rules, preset, catalog_profile)
    norm_branch = sc.normalize_branch(branch) if branch else None
    b_prefix = (norm_branch.rstrip("/") + "/") if norm_branch else ""
    vc = sc.active_vault()
    vault_local_root = Path(vc.root) if (vc and vc.source_kind == "local") else None
    items_out: List[Dict[str, Any]] = []
    scanned = changed_count = needs_review_count = 0
    cap = max(1, min(1000, int(max_items)))

    for path in sorted(index):
        if len(items_out) >= cap or (norm_branch and not (path == norm_branch or path.startswith(b_prefix))):
            continue
        if (sc.is_quarantine_path(path) and not (norm_branch and sc.is_quarantine_path(norm_branch))) or ".obsidian" in path:
            continue
        data = index[path]
        dir_items = data.get("items", [])
        taken: Set[str] = {sc.nfc(it.get("name", "")).lower() for it in dir_items}
        for it in dir_items:
            if len(items_out) >= cap:
                break
            is_folder, name, mime = it.get("mimeType") == sc.FOLDER_MIME, it.get("name", ""), it.get("mimeType", "")
            if (is_folder and not include_folders) or name.startswith(".") or (not is_folder and (sc.is_tech_exception(path, name) or name.startswith("Danh Mục Hệ Thống - "))):
                continue
            scanned += 1
            if only_noncompliant and not evaluate_name_with_rules(name, is_folder=is_folder, mime=mime, parent_path=path, rules=active_rules):
                continue
            iid, local_p = str(it.get("id") or ""), None
            if iid.startswith("loc:") and vault_local_root is not None:
                try:
                    if (cand := sc.local_path_from_id(vault_local_root, iid)).is_file():
                        local_p = cand
                except Exception:
                    pass
            res = run_naming_pipeline(
                name, is_folder=is_folder, mime=mime, parent_path=path, local_path=local_p, item_id=iid,
                rules=active_rules, catalog_profile=cat_prof, use_ai=use_ai, use_content=use_content, use_ocr=use_ocr,
                lookup_citations=lookup_citations, index=index, taken_names=taken - {sc.nfc(name).lower()}, review_threshold=review_threshold,
            )
            taken.add(sc.nfc(res["suggested_name"]).lower())
            changed_count += int(bool(res["changed"]))
            needs_review_count += int(bool(res["needs_review"]))
            res.update({"id": iid, "parent_path": path, "parent_id": data.get("id", "")})
            items_out.append(res)

    return {
        "ok": True, "preset": active_rules.preset, "catalog_profile": cat_prof, "branch": norm_branch or VaultContext.active().name,
        "summary": {
            "scanned": scanned, "planned_items": len(items_out), "changed_count": changed_count,
            "unchanged_count": len(items_out) - changed_count, "needs_review_count": needs_review_count,
            "high_confidence_changes": sum(1 for x in items_out if x["changed"] and not x["needs_review"]),
        },
        "items": items_out,
    }


def execute_batch_naming(
    plan: Dict[str, Any], *, drive: Optional[Any] = None, db: Optional[Any] = None, index: Optional[Dict[str, Any]] = None,
    execute: bool = False, min_confidence: float = 0.70, skip_review_items: bool = False,
) -> Dict[str, Any]:
    """Thực thi kế hoạch đặt tên chuẩn quốc tế + AI theo lô (mặc định dry-run, bottom-up, có Undo Journal)."""
    raw_items = [x for x in (plan.get("items") or []) if x.get("changed")]
    eligible = [it for it in raw_items if float(it.get("confidence", 0.0)) >= min_confidence and not (skip_review_items and it.get("needs_review"))]
    skipped = len(raw_items) - len(eligible)
    eligible.sort(key=lambda x: (1 if x.get("is_folder") else 0, -str(x.get("parent_path", "")).count("/")))
    if not execute:
        return {"ok": True, "execute": False, "would_rename": len(eligible), "skipped_low_confidence": skipped, "renamed": 0, "errors": [], "batch_id": ""}

    drv = drive or sc.create_drive()
    by_id = {it["id"]: it for it in eligible if it.get("id")}
    actions: List[UndoAction] = []
    errors: List[str] = []
    renamed_map: Dict[str, str] = {}
    for fid, ok, err in (drv.batch_rename([(fid, rec["suggested_name"]) for fid, rec in by_id.items()]) if by_id else []):
        rec = by_id[fid]
        if ok:
            renamed_map[fid] = rec["suggested_name"]
            actions.append(UndoAction(
                op="ai_naming_rename", item_id=fid, old_name=rec["original_name"], new_name=rec["suggested_name"],
                old_parent_id=rec.get("parent_id", ""), path=rec.get("parent_path", ""),
                extra={"preset": rec.get("preset", ""), "confidence": rec.get("confidence", 0.0), "provider": rec.get("provider", "")},
            ))
        else:
            errors.append(f"{rec['original_name']}: {err}")
    if index is not None and renamed_map:
        for meta in index.values():
            for item in meta.get("items", []):
                if (iid := item.get("id")) in renamed_map:
                    item["name"] = renamed_map[iid]
    batch_id = ""
    if actions:
        desc = f"Đặt tên chuẩn quốc tế + AI ({len(renamed_map)} mục, preset {plan.get('preset', '')})"
        if db is not None:
            batch_id = db.record_undo_batch(kind="ai_naming_v8", actions=actions, description=desc)
        else:
            try:
                with sc.StorageDB() as own_db:
                    batch_id = own_db.record_undo_batch(kind="ai_naming_v8", actions=actions, description=desc)
            except Exception:
                pass
    return {"ok": not errors, "execute": True, "renamed": len(renamed_map), "skipped_low_confidence": skipped, "errors": errors, "batch_id": batch_id}


def pipeline_capabilities() -> Dict[str, Any]:
    rules, source = get_active_naming_rules()
    ai_cfg = load_ai_config()
    return {
        "ok": True, "active_rules_source": source, "active_preset": rules.preset,
        "active_catalog_profile": rules.catalog_profile, "ai_provider": ai_cfg.provider, "ai_model": ai_cfg.model,
        "presets": {
            k: {"name": v["name"], "standard": v.get("standard", ""), "description": v["description"], "file_template": v["rules"].get("file_template", ""), "catalog_profile": v["rules"].get("catalog_profile", "academic_v7")}
            for k, v in NAMING_PRESETS.items()
        },
        "catalog_profiles": CATALOG_NAMING_PROFILES,
        "processors": [
            {"id": pid, "name": pname, "enabled": True} for pid, pname in (
                ("hygiene_structure", "Khử nhiễu & Chuẩn hóa ISO 8601 / SemVer"),
                ("content_metadata", "Trích xuất Nội dung & Siêu dữ liệu (PDF/EPUB/DOCX/MD/YAML/HTML)"),
                ("citation_resolver", "Nhận diện & Tra cứu Học thuật (DOI / ISBN / arXiv)"),
                ("media_ocr", "Phân tích Đa phương tiện (EXIF/ID3/Video) & OCR"),
                ("diacritic_taxonomy", "Khôi phục Dấu Tiếng Việt & Phân loại Quốc tế (ISO / DDC / Johnny.Decimal)"),
                ("ai_naming", f"Trợ lý AI Đặt tên ({ai_cfg.provider} / {ai_cfg.model}) + Hàng rào Quy tắc"),
            )
        ],
    }

"""Động cơ AI Hỗ trợ Đặt Tên & Phân Loại Danh Mục Chuẩn Quốc Tế (`ai/naming_ai.py`) — KAS V8.

Kết hợp hai tầng thông minh:
1. **Offline Hybrid AI (`builtin_offline`, 0 API Key)**: hợp nhất tín hiệu từ siêu dữ liệu tệp, DOI/ISBN/arXiv,
   OCR/Media, khôi phục dấu tiếng Việt, phân loại DDC/ISO/Johnny.Decimal và bộ quy tắc `NamingRuleSet`.
2. **LLM Structured JSON Naming (`openai_compat` / Ollama / `gemini` / `anthropic`)**: gửi ngữ cảnh rút gọn +
   quy tắc đặt tên đang bật để LLM chuẩn hóa tiêu đề, tác giả, năm/ngày ISO 8601, phiên bản, mã danh mục và thẻ;
   mọi đầu ra LLM đều qua **Hàng rào kiểm duyệt quy tắc (Rule Guardrail)** và bộ đệm SHA-256 (`ai_naming_cache.json`).
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from karius_academic_system import core as sc
from karius_academic_system.ai.bridge import AIConfig, _http_post_json, load_ai_config
from karius_academic_system.core.catalog_spec import (
    CATALOG_NAMING_PROFILES,
    infer_category_taxonomy,
    render_catalog_title_v8,
)
from karius_academic_system.core.naming_rules import (
    NamingRuleSet,
    evaluate_name_with_rules,
    get_active_naming_rules,
    normalize_name_with_rules,
    render_name_from_metadata,
)


@dataclass
class NamingContext:
    """Ngữ cảnh hợp nhất thu thập từ các chương trình xử lý trước khi chuyển sang tầng AI đặt tên."""

    original_name: str
    is_folder: bool = False
    mime: str = ""
    parent_path: str = ""
    ext: str = ""
    cleaned_stem: str = ""
    title_hint: str = ""
    author_hint: str = ""
    date_iso: str = ""
    year: str = ""
    version: str = ""
    language: str = ""
    doc_type: str = ""
    keywords: List[str] = field(default_factory=list)
    identifiers: Dict[str, List[str]] = field(default_factory=dict)
    citation: Dict[str, Any] = field(default_factory=dict)
    media_info: Dict[str, Any] = field(default_factory=dict)
    taxonomy: Dict[str, Any] = field(default_factory=dict)
    text_snippet: str = ""
    stages_applied: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class AINamingResult:
    """Kết quả đặt tên & phân loại danh mục có cấu trúc, kèm điểm tin cậy và dấu vết xử lý."""

    original_name: str
    suggested_name: str
    changed: bool
    compliant: bool
    is_folder: bool
    preset: str
    catalog_profile: str
    title: str = ""
    author: str = ""
    date_iso: str = ""
    year: str = ""
    version: str = ""
    language: str = ""
    doc_type: str = ""
    category_code: str = ""
    category_name: str = ""
    ddc: str = ""
    johnny_decimal: str = ""
    catalog_title: str = ""
    recommended_folder: str = ""
    tags: List[str] = field(default_factory=list)
    confidence: float = 0.0
    needs_review: bool = False
    reasoning: str = ""
    provider: str = "builtin_offline"
    model: str = "kas-naming-hybrid-v8"
    cached: bool = False
    stages_applied: List[str] = field(default_factory=list)
    issues_before: List[Dict[str, str]] = field(default_factory=list)
    issues_after: List[Dict[str, str]] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def ai_naming_cache_path() -> Path:
    return sc.data_dir() / "ai_naming_cache.json"


def _load_cache() -> Dict[str, Any]:
    p = ai_naming_cache_path()
    if p.exists():
        try:
            raw = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                return raw
        except Exception:
            pass
    return {}


def _save_cache(cache: Dict[str, Any]) -> None:
    p = ai_naming_cache_path()
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        # Giữ tối đa 2.000 mục mới nhất để bộ đệm gọn nhẹ
        if len(cache) > 2000:
            keys = list(cache.keys())[-2000:]
            cache = {k: cache[k] for k in keys}
        tmp = p.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(cache, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(p)
    except Exception:
        pass


def _cache_key(ctx: NamingContext, rules: NamingRuleSet, catalog_profile: str, cfg: AIConfig) -> str:
    payload = {
        "orig": ctx.original_name,
        "folder": ctx.is_folder,
        "parent": ctx.parent_path,
        "preset": rules.preset,
        "tpl": rules.file_template,
        "cat_prof": catalog_profile,
        "provider": cfg.provider,
        "model": cfg.model,
        "title": ctx.title_hint,
        "author": ctx.author_hint,
        "date": ctx.date_iso,
        "ver": ctx.version,
        "snip": (ctx.text_snippet or "")[:400],
    }
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:24]


def _extract_json_object(text: str) -> Optional[Dict[str, Any]]:
    """Tách đối tượng JSON hợp lệ đầu tiên từ phản hồi LLM (hỗ trợ cả khối ```json ... ```)."""
    if not text:
        return None
    s = text.strip()
    m_fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", s, flags=re.S | re.I)
    if m_fence:
        s = m_fence.group(1).strip()
    else:
        start = s.find("{")
        end = s.rfind("}")
        if start != -1 and end > start:
            s = s[start : end + 1]
    try:
        obj = json.loads(s)
        return obj if isinstance(obj, dict) else None
    except Exception:
        return None


def _build_llm_prompts(ctx: NamingContext, rules: NamingRuleSet, catalog_profile: str) -> Tuple[str, str]:
    sys_prompt = (
        "Bạn là chuyên gia đặt tên tệp, thư mục và phân loại danh mục theo chuẩn quốc tế "
        "(ISO 8601, ISO 15489, Dublin Core, Johnny.Decimal, KAS V8). "
        "Hãy phân tích ngữ cảnh và TRẢ VỀ DUY NHẤT MỘT JSON HỢP LỆ (không giải thích ngoài JSON) gồm các khóa: "
        "`title` (tiêu đề chuẩn hóa), `author` (tác giả/nguồn nếu có, rỗng nếu không rõ), "
        "`date_iso` (`YYYY-MM-DD` nếu có), `year` (`YYYY` nếu có), `version` (`v1.0` nếu có), "
        "`doc_type` (book|paper|lecture|exam|note|media|dataset|admin|folder), "
        "`language` (mã ISO 639-1 như vi/en), `category_code` (mã danh mục ngắn), "
        "`category_name` (tên danh mục), `tags` (mảng tối đa 5 thẻ ngắn), "
        "`suggested_stem` (tên đề xuất KHÔNG bao gồm đuôi mở rộng), "
        "`confidence` (số thực 0.0-1.0), `reasoning` (1 câu ngắn bằng tiếng Việt). "
        "Tuyệt đối không bịa tác giả hay năm nếu không có bằng chứng trong tên tệp hoặc nội dung."
    )
    user_payload = {
        "original_name": ctx.original_name,
        "is_folder": ctx.is_folder,
        "extension": ctx.ext,
        "parent_path": ctx.parent_path,
        "cleaned_stem": ctx.cleaned_stem,
        "extracted_hints": {
            "title": ctx.title_hint,
            "author": ctx.author_hint,
            "date_iso": ctx.date_iso,
            "year": ctx.year,
            "version": ctx.version,
            "language": ctx.language,
            "doc_type": ctx.doc_type,
            "keywords": ctx.keywords[:8],
            "identifiers": ctx.identifiers,
            "citation": ctx.citation,
            "media_info": ctx.media_info,
            "taxonomy": ctx.taxonomy,
        },
        "text_snippet": (ctx.text_snippet or "")[:1200],
        "active_rules": {
            "preset": rules.preset,
            "file_case": rules.file_case,
            "folder_case": rules.folder_case,
            "file_separator": rules.file_separator,
            "date_format": rules.date_format,
            "version_style": rules.version_style,
            "posix_portable_only": rules.posix_portable_only,
            "strip_accents": rules.strip_accents,
            "file_template": rules.file_template,
            "catalog_profile": catalog_profile,
        },
    }
    return sys_prompt, json.dumps(user_payload, ensure_ascii=False)


def _call_llm_for_naming(
    ctx: NamingContext,
    rules: NamingRuleSet,
    catalog_profile: str,
    cfg: AIConfig,
) -> Optional[Dict[str, Any]]:
    """Gọi LLM đã cấu hình trong `ai_config.json` (OpenAI-compat/Ollama, Gemini, Anthropic) để lấy đề xuất JSON."""
    sys_prompt, user_prompt = _build_llm_prompts(ctx, rules, catalog_profile)

    if cfg.provider in ("openai_compat", "free_claude_code"):
        if cfg.provider == "free_claude_code":
            from karius_academic_system.ai.fcc import normalize_fcc_urls

            url = normalize_fcc_urls(cfg.base_url)["chat_url"]
        else:
            url = f"{cfg.base_url.rstrip('/')}/chat/completions"
        headers: Dict[str, str] = {}
        if cfg.api_key:
            headers["Authorization"] = f"Bearer {cfg.api_key}"
        payload: Dict[str, Any] = {
            "model": cfg.model,
            "temperature": min(0.2, float(cfg.temperature)),
            "messages": [
                {"role": "system", "content": sys_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        resp = _http_post_json(url, payload, headers, timeout=35)
        content = (((resp.get("choices") or [{}])[0].get("message") or {}).get("content") or "")
        return _extract_json_object(str(content))

    if cfg.provider == "gemini":
        if not cfg.api_key:
            return None
        url = f"{cfg.base_url.rstrip('/')}/models/{cfg.model}:generateContent"
        payload = {
            "systemInstruction": {"parts": [{"text": sys_prompt}]},
            "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
            "generationConfig": {"temperature": 0.1, "responseMimeType": "application/json"},
        }
        resp = _http_post_json(url, payload, {"x-goog-api-key": cfg.api_key}, timeout=35)
        parts = (((resp.get("candidates") or [{}])[0].get("content") or {}).get("parts") or [])
        txt = "".join(str(p.get("text") or "") for p in parts if isinstance(p, dict))
        return _extract_json_object(txt)

    if cfg.provider == "anthropic":
        if not cfg.api_key:
            return None
        url = f"{cfg.base_url.rstrip('/')}/messages"
        headers = {
            "x-api-key": cfg.api_key,
            "anthropic-version": "2023-06-01",
        }
        payload = {
            "model": cfg.model,
            "max_tokens": 512,
            "temperature": 0.1,
            "system": sys_prompt,
            "messages": [{"role": "user", "content": user_prompt}],
        }
        resp = _http_post_json(url, payload, headers, timeout=35)
        blocks = resp.get("content") or []
        txt = "".join(str(b.get("text") or "") for b in blocks if isinstance(b, dict) and b.get("type") == "text")
        return _extract_json_object(txt)

    return None


def _is_meaningless_filename(stem: str) -> bool:
    low = sc.strip_accents(stem or "").lower().strip()
    if not low or len(low) <= 2:
        return True
    return bool(
        re.match(
            r"^(?:img|dsc|pxl|vid|mov|rec|aud|scan|doc|document|file|untitled|screenshot|capture|whatsapp|zalo|photo)[_\-\s]*\d*$",
            low,
        )
    )


def _offline_hybrid_synthesis(
    ctx: NamingContext,
    rules: NamingRuleSet,
    catalog_profile: str,
) -> Dict[str, Any]:
    """Động cơ AI ngoại tuyến (Hybrid NLP + Metadata + Taxonomy + Rules) chạy 100% cục bộ không cần API key."""
    tax = ctx.taxonomy or infer_category_taxonomy(ctx.parent_path or ctx.original_name, f"{ctx.cleaned_stem} {' '.join(ctx.keywords)}")
    cit = ctx.citation or {}

    # Hợp nhất tiêu đề theo độ tin cậy nguồn: Citation (DOI/ISBN/arXiv) > Embedded/Media Title > Cleaned Stem
    title = (
        str(cit.get("title") or "").strip()
        or str(ctx.title_hint or "").strip()
        or str(ctx.cleaned_stem or "").strip()
        or sc.split_ext(ctx.original_name, ctx.mime)[0]
    )
    author = str(cit.get("author") or "").strip() or str(ctx.author_hint or "").strip()
    date_iso = str(ctx.date_iso or "").strip()
    year = str(cit.get("year") or "").strip() or str(ctx.year or "").strip() or (date_iso[:4] if len(date_iso) >= 4 else "")
    version = str(ctx.version or "").strip()
    lang = str(ctx.language or "").strip() or ("vi" if sc.strip_accents(title) != title else "en")
    doc_type = str(ctx.doc_type or "").strip() or ("folder" if ctx.is_folder else "document")

    cat_code = tax.get("johnny_decimal") if rules.preset == "johnny_decimal" else tax.get("iso_code") or tax.get("domain_code") or "GEN"
    cat_name = tax.get("domain_vi") or tax.get("area_vi") or "Tổng Hợp"

    # Đánh giá độ tin cậy theo độ giàu tín hiệu
    confidence = 0.78
    reasons: List[str] = []
    if cit.get("title"):
        confidence = 0.95
        reasons.append("xác thực thư mục học thuật (DOI/ISBN/arXiv)")
    elif ctx.title_hint and ctx.title_hint != ctx.cleaned_stem:
        confidence = 0.88
        reasons.append("trích xuất siêu dữ liệu nội dung tệp")
    elif ctx.media_info:
        confidence = 0.84
        reasons.append("trích xuất siêu dữ liệu đa phương tiện (EXIF/ID3/AV)")
    elif _is_meaningless_filename(title):
        confidence = 0.52
        reasons.append("tên gốc mơ hồ, chưa đủ siêu dữ liệu nội dung — nên rà soát thủ công")
    else:
        reasons.append("chuẩn hóa ngôn ngữ + quy tắc quốc tế + ngữ cảnh thư mục")

    if author:
        confidence = min(0.97, confidence + 0.04)
    if date_iso or year:
        confidence = min(0.97, confidence + 0.02)

    tags: List[str] = []
    if tax.get("domain_code") and tax["domain_code"] != "GEN":
        tags.append(f"ddc/{tax['ddc']}-{tax['domain_code'].lower()}")
    if doc_type:
        tags.append(f"loai/{doc_type}")
    if lang:
        tags.append(f"lang/{lang}")
    for kw in ctx.keywords[:3]:
        slug_kw = re.sub(r"[^a-z0-9]+", "-", sc.strip_accents(kw).lower()).strip("-")
        if slug_kw and slug_kw not in tags:
            tags.append(slug_kw)

    # Kết xuất tên theo mẫu có cấu trúc khi có đủ siêu dữ liệu phong phú hoặc khi preset yêu cầu template
    has_rich_meta = bool(
        cit.get("title")
        or author
        or (rules.preset == "kas_v8_international" and (date_iso or version))
        or (rules.require_date_iso and date_iso)
        or (ctx.title_hint and _is_meaningless_filename(ctx.cleaned_stem))
    )

    # Tách ngày ISO & phiên bản đã trích khỏi phần tiêu đề để tránh lặp khi ráp vào template
    title_for_tpl = title
    if date_iso and date_iso in title_for_tpl:
        title_for_tpl = re.sub(rf"[\s_,-]*{re.escape(date_iso)}[\s_,-]*", " ", title_for_tpl).strip(" _,-")
    if version and re.search(rf"(?<![A-Za-z0-9]){re.escape(version)}(?![A-Za-z0-9])", title_for_tpl, re.I):
        title_for_tpl = re.sub(rf"[\s_,-]*{re.escape(version)}[\s_,-]*", " ", title_for_tpl, flags=re.I).strip(" _,-")
    title_for_tpl = re.sub(r"\s{2,}", " ", title_for_tpl).strip() or title

    meta_dict = {
        "title": title_for_tpl,
        "author": author,
        "date_iso": date_iso,
        "year": year,
        "version": version,
        "category_code": cat_code,
        "doc_type": doc_type,
        "language": lang,
        "identifier": next((vals[0] for vals in (ctx.identifiers or {}).values() if vals), ""),
    }

    if ctx.is_folder:
        suggested = render_name_from_metadata(meta_dict, is_folder=True, mime=ctx.mime, rules=rules)
        # Bảo toàn tiền tố STT gốc của thư mục nếu quy tắc yêu cầu (vd `[01]`)
        if rules.folder_require_index_prefix and rules.folder_index_style in {"bracket_2", "bracket_3", "dot_2", "dash_2"}:
            norm_direct = normalize_name_with_rules(ctx.cleaned_stem or ctx.original_name, is_folder=True, mime=ctx.mime, rules=rules)
            if re.match(r"^(?:\[\d{2,3}\]|\d{2,3}[.\s-])", norm_direct):
                suggested = norm_direct
    elif has_rich_meta or rules.preset in {"iso_8601_archival", "fair_research_data", "academic_citation_apa"}:
        suggested = render_name_from_metadata(meta_dict, ext=ctx.ext, is_folder=False, mime=ctx.mime, rules=rules)
    else:
        raw_cand = f"{title}.{ctx.ext}" if ctx.ext else title
        suggested = normalize_name_with_rules(raw_cand, is_folder=False, mime=ctx.mime, rules=rules)

    return {
        "title": title,
        "author": author,
        "date_iso": date_iso,
        "year": year,
        "version": version,
        "language": lang,
        "doc_type": doc_type,
        "category_code": cat_code,
        "category_name": cat_name,
        "tags": tags[:6],
        "suggested_name": suggested,
        "confidence": round(confidence, 2),
        "reasoning": "Hợp nhất AI ngoại tuyến: " + "; ".join(reasons) + ".",
    }


def suggest_name_with_ai(
    ctx: NamingContext,
    *,
    rules: Optional[NamingRuleSet] = None,
    catalog_profile: Optional[str] = None,
    use_llm: bool = True,
    use_cache: bool = True,
    review_threshold: float = 0.72,
    ai_config: Optional[AIConfig] = None,
) -> AINamingResult:
    """
    Tổng hợp đề xuất đặt tên & danh mục cuối cùng cho 1 tệp/thư mục với đầy đủ Hàng rào Quy tắc Quốc tế.
    - Tự động dùng LLM khi `use_llm=True` và cấu hình AI không phải `builtin_offline`.
    - Luôn dự phòng an toàn về Offline Hybrid AI nếu ngoại tuyến hoặc LLM gặp lỗi.
    """
    active_rules = rules or get_active_naming_rules()[0]
    cat_prof = catalog_profile or active_rules.catalog_profile or "academic_v7"
    if cat_prof not in CATALOG_NAMING_PROFILES:
        cat_prof = "academic_v7"
    cfg = ai_config or load_ai_config()

    issues_before_raw = evaluate_name_with_rules(
        ctx.original_name,
        is_folder=ctx.is_folder,
        mime=ctx.mime,
        parent_path=ctx.parent_path,
        rules=active_rules,
    )
    issues_before = [{"severity": s, "code": c, "description": d} for s, c, d in issues_before_raw]

    tax = ctx.taxonomy or infer_category_taxonomy(
        f"{ctx.parent_path}/{ctx.original_name}".strip("/") if ctx.is_folder else ctx.parent_path,
        f"{ctx.cleaned_stem} {' '.join(ctx.keywords)}",
    )
    stages = list(ctx.stages_applied)

    cache = _load_cache() if use_cache else {}
    ckey = _cache_key(ctx, active_rules, cat_prof, cfg)
    llm_obj: Optional[Dict[str, Any]] = None
    used_provider = "builtin_offline"
    used_model = "kas-naming-hybrid-v8"
    from_cache = False

    if use_llm and cfg.provider != "builtin_offline":
        if use_cache and ckey in cache:
            llm_obj = cache[ckey]
            used_provider = cfg.provider
            used_model = cfg.model
            from_cache = True
            stages.append("ai_llm_cached")
        else:
            try:
                llm_obj = _call_llm_for_naming(ctx, active_rules, cat_prof, cfg)
                if llm_obj:
                    used_provider = cfg.provider
                    used_model = cfg.model
                    stages.append(f"ai_llm:{cfg.provider}")
                    if use_cache:
                        cache[ckey] = llm_obj
                        _save_cache(cache)
            except Exception as exc:
                stages.append(f"ai_llm_fallback({type(exc).__name__})")
                llm_obj = None

    if llm_obj:
        # Kết hợp kết quả LLM và áp dụng Hàng rào Quy tắc Quốc tế bắt buộc (Guardrail)
        title = str(llm_obj.get("title") or ctx.title_hint or ctx.cleaned_stem).strip()
        author = str(llm_obj.get("author") or ctx.author_hint or "").strip()
        date_iso = str(llm_obj.get("date_iso") or ctx.date_iso or "").strip()
        year = str(llm_obj.get("year") or ctx.year or (date_iso[:4] if len(date_iso) >= 4 else "")).strip()
        version = str(llm_obj.get("version") or ctx.version or "").strip()
        language = str(llm_obj.get("language") or ctx.language or "").strip()
        doc_type = str(llm_obj.get("doc_type") or ctx.doc_type or ("folder" if ctx.is_folder else "document")).strip()
        cat_code = str(llm_obj.get("category_code") or tax.get("iso_code") or "GEN").strip()
        cat_name = str(llm_obj.get("category_name") or tax.get("domain_vi") or "").strip()
        tags = [str(t).strip() for t in (llm_obj.get("tags") or []) if str(t).strip()][:8]
        raw_stem = str(llm_obj.get("suggested_stem") or "").strip()
        if raw_stem:
            # Bảo vệ đuôi tệp: không cho LLM tự đổi hoặc làm mất phần mở rộng
            raw_cand = f"{raw_stem}.{ctx.ext}" if (ctx.ext and not ctx.is_folder) else raw_stem
            suggested = normalize_name_with_rules(raw_cand, is_folder=ctx.is_folder, mime=ctx.mime, rules=active_rules)
        else:
            suggested = render_name_from_metadata(
                {
                    "title": title,
                    "author": author,
                    "date_iso": date_iso,
                    "year": year,
                    "version": version,
                    "category_code": cat_code,
                    "doc_type": doc_type,
                    "language": language,
                },
                ext=ctx.ext,
                is_folder=ctx.is_folder,
                mime=ctx.mime,
                rules=active_rules,
            )
        try:
            confidence = max(0.0, min(1.0, float(llm_obj.get("confidence", 0.85))))
        except (TypeError, ValueError):
            confidence = 0.85
        reasoning = str(llm_obj.get("reasoning") or f"Đề xuất bởi AI ({cfg.provider}/{cfg.model}) đã qua kiểm duyệt quy tắc.").strip()
    else:
        stages.append("ai_offline_hybrid")
        synth = _offline_hybrid_synthesis(ctx, active_rules, cat_prof)
        title = synth["title"]
        author = synth["author"]
        date_iso = synth["date_iso"]
        year = synth["year"]
        version = synth["version"]
        language = synth["language"]
        doc_type = synth["doc_type"]
        cat_code = synth["category_code"]
        cat_name = synth["category_name"]
        tags = synth["tags"]
        suggested = synth["suggested_name"]
        confidence = synth["confidence"]
        reasoning = synth["reasoning"]

    stages.append("rule_guardrail")
    issues_after_raw = evaluate_name_with_rules(
        suggested,
        is_folder=ctx.is_folder,
        mime=ctx.mime,
        parent_path=ctx.parent_path,
        rules=active_rules,
    )
    issues_after = [{"severity": s, "code": c, "description": d} for s, c, d in issues_after_raw]

    # Tính tên danh mục V8 tương ứng cho thư mục (hoặc nhánh chứa tệp)
    folder_for_cat = f"{ctx.parent_path}/{suggested}".strip("/") if ctx.is_folder else (ctx.parent_path or tax.get("default_route") or "")
    catalog_title = render_catalog_title_v8(folder_for_cat, profile=cat_prof) if folder_for_cat else ""

    return AINamingResult(
        original_name=ctx.original_name,
        suggested_name=suggested,
        changed=(suggested != ctx.original_name),
        compliant=(len(issues_after) == 0),
        is_folder=ctx.is_folder,
        preset=active_rules.preset,
        catalog_profile=cat_prof,
        title=title,
        author=author,
        date_iso=date_iso,
        year=year,
        version=version,
        language=language,
        doc_type=doc_type,
        category_code=cat_code,
        category_name=cat_name,
        ddc=str(tax.get("ddc") or "000"),
        johnny_decimal=str(tax.get("johnny_decimal") or ""),
        catalog_title=catalog_title,
        recommended_folder=str(tax.get("default_route") or ctx.parent_path or ""),
        tags=tags,
        confidence=round(confidence, 2),
        needs_review=(confidence < review_threshold) or (len(issues_after) > 0),
        reasoning=reasoning,
        provider=used_provider,
        model=used_model,
        cached=from_cache,
        stages_applied=stages,
        issues_before=issues_before,
        issues_after=issues_after,
    )

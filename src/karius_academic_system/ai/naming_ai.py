"""Động cơ AI Hỗ trợ Đặt Tên & Phân Loại Danh Mục Chuẩn Quốc Tế (`ai/naming_ai.py`) — KAS V8."""

from __future__ import annotations

import hashlib
import json
import os
import re
import urllib.request
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from karius_academic_system import core as sc
from karius_academic_system.core.naming_rules import (
    CATALOG_NAMING_PROFILES,
    NamingRuleSet,
    evaluate_name_with_rules,
    get_active_naming_rules,
    infer_category_taxonomy,
    normalize_name_with_rules,
    render_catalog_title_v8,
    render_name_from_metadata,
)

_MEANINGLESS_RE = re.compile(r"^(?:img|dsc|pxl|vid|mov|rec|aud|scan|doc|document|file|untitled|screenshot|capture|whatsapp|zalo|photo)[_\-\s]*\d*$")
_LLM_SYS_PROMPT = (
    "Bạn là chuyên gia đặt tên tệp, thư mục và phân loại danh mục theo chuẩn quốc tế (ISO 8601, ISO 15489, Dublin Core, Johnny.Decimal, KAS V8). "
    "TRẢ VỀ DUY NHẤT MỘT JSON HỢP LỆ gồm các khóa: `title`, `author`, `date_iso` (`YYYY-MM-DD`), `year` (`YYYY`), `version` (`v1.0`), "
    "`doc_type` (book|paper|lecture|exam|note|media|dataset|admin|folder), `language` (vi/en), `category_code`, `category_name`, `tags` (tối đa 5 thẻ), "
    "`suggested_stem` (không gồm đuôi), `confidence` (0.0-1.0), `reasoning` (1 câu ngắn tiếng Việt). Tuyệt đối không bịa tác giả hay năm nếu không có bằng chứng."
)


@dataclass
class AIConfig:
    provider: str = "builtin_offline"
    base_url: str = ""
    model: str = "kas-naming-hybrid-v8"
    api_key: str = ""
    temperature: float = 0.2


def load_ai_config() -> AIConfig:
    data: Dict[str, Any] = {}
    p = sc.user_config_dir() / "ai_config.json"
    if p.is_file():
        try:
            if isinstance(raw := json.loads(p.read_text(encoding="utf-8")), dict):
                data = raw
        except Exception:
            pass
    try:
        temp = float(data.get("temperature", 0.2))
    except (TypeError, ValueError):
        temp = 0.2
    return AIConfig(
        provider=str(os.environ.get("KAS_AI_PROVIDER") or data.get("provider") or "builtin_offline").strip(),
        base_url=str(os.environ.get("KAS_AI_BASE_URL") or data.get("base_url") or "").strip(),
        model=str(os.environ.get("KAS_AI_MODEL") or data.get("model") or "kas-naming-hybrid-v8").strip(),
        api_key=str(os.environ.get("KAS_AI_API_KEY") or data.get("api_key") or "").strip(),
        temperature=temp,
    )


def save_ai_config(cfg: AIConfig) -> Path:
    p = sc.user_config_dir() / "ai_config.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(asdict(cfg), ensure_ascii=False, indent=2), encoding="utf-8")
    return p


def _http_post_json(url: str, payload: Dict[str, Any], headers: Dict[str, str], timeout: int = 35) -> Dict[str, Any]:
    req = urllib.request.Request(url, data=json.dumps(payload, ensure_ascii=False).encode("utf-8"), headers={"Content-Type": "application/json", **headers}, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8", errors="replace")
        out = json.loads(raw) if raw.strip() else {}
        return out if isinstance(out, dict) else {}


@dataclass
class NamingContext:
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
    try:
        if p.exists() and isinstance(raw := json.loads(p.read_text(encoding="utf-8")), dict):
            return raw
    except Exception:
        pass
    return {}


def _save_cache(cache: Dict[str, Any]) -> None:
    p = ai_naming_cache_path()
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        if len(cache) > 2000:
            cache = {k: cache[k] for k in list(cache)[-2000:]}
        tmp = p.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(cache, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(p)
    except Exception:
        pass


def _cache_key(ctx: NamingContext, rules: NamingRuleSet, catalog_profile: str, cfg: AIConfig) -> str:
    payload = {
        "orig": ctx.original_name, "folder": ctx.is_folder, "parent": ctx.parent_path, "preset": rules.preset,
        "tpl": rules.file_template, "cat_prof": catalog_profile, "provider": cfg.provider, "model": cfg.model,
        "title": ctx.title_hint, "author": ctx.author_hint, "date": ctx.date_iso, "ver": ctx.version, "snip": (ctx.text_snippet or "")[:400],
    }
    return hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()[:24]


def _extract_json_object(text: str) -> Optional[Dict[str, Any]]:
    if not text:
        return None
    s = text.strip()
    if m := re.search(r"```(?:json)?\s*(\{.*?\})\s*```", s, flags=re.S | re.I):
        s = m.group(1).strip()
    elif (start := s.find("{")) != -1 and (end := s.rfind("}")) > start:
        s = s[start : end + 1]
    try:
        obj = json.loads(s)
        return obj if isinstance(obj, dict) else None
    except Exception:
        return None


def _build_llm_prompts(ctx: NamingContext, rules: NamingRuleSet, catalog_profile: str) -> Tuple[str, str]:
    user_payload = {
        "original_name": ctx.original_name, "is_folder": ctx.is_folder, "extension": ctx.ext,
        "parent_path": ctx.parent_path, "cleaned_stem": ctx.cleaned_stem,
        "extracted_hints": {
            "title": ctx.title_hint, "author": ctx.author_hint, "date_iso": ctx.date_iso, "year": ctx.year,
            "version": ctx.version, "language": ctx.language, "doc_type": ctx.doc_type, "keywords": ctx.keywords[:8],
            "identifiers": ctx.identifiers, "citation": ctx.citation, "media_info": ctx.media_info, "taxonomy": ctx.taxonomy,
        },
        "text_snippet": (ctx.text_snippet or "")[:1200],
        "active_rules": {
            "preset": rules.preset, "file_case": rules.file_case, "folder_case": rules.folder_case,
            "file_separator": rules.file_separator, "date_format": rules.date_format, "version_style": rules.version_style,
            "posix_portable_only": rules.posix_portable_only, "strip_accents": rules.strip_accents,
            "file_template": rules.file_template, "catalog_profile": catalog_profile,
        },
    }
    return _LLM_SYS_PROMPT, json.dumps(user_payload, ensure_ascii=False)


def _call_llm_for_naming(ctx: NamingContext, rules: NamingRuleSet, catalog_profile: str, cfg: AIConfig) -> Optional[Dict[str, Any]]:
    sys_prompt, user_prompt = _build_llm_prompts(ctx, rules, catalog_profile)
    base = cfg.base_url.rstrip("/")
    if cfg.provider == "openai_compat":
        headers = {"Authorization": f"Bearer {cfg.api_key}"} if cfg.api_key else {}
        resp = _http_post_json(f"{base}/chat/completions", {"model": cfg.model, "temperature": min(0.2, float(cfg.temperature)), "messages": [{"role": "system", "content": sys_prompt}, {"role": "user", "content": user_prompt}]}, headers, timeout=35)
        return _extract_json_object(str(((resp.get("choices") or [{}])[0].get("message") or {}).get("content") or ""))
    if cfg.provider == "gemini" and cfg.api_key:
        gem_body: Dict[str, Any] = {"systemInstruction": {"parts": [{"text": sys_prompt}]}, "contents": [{"role": "user", "parts": [{"text": user_prompt}]}], "generationConfig": {"temperature": 0.1, "responseMimeType": "application/json"}}
        resp = _http_post_json(f"{base}/models/{cfg.model}:generateContent", gem_body, {"x-goog-api-key": cfg.api_key}, timeout=35)
        return _extract_json_object("".join(str(p.get("text") or "") for p in (((resp.get("candidates") or [{}])[0].get("content") or {}).get("parts") or []) if isinstance(p, dict)))
    if cfg.provider == "anthropic" and cfg.api_key:
        ant_body: Dict[str, Any] = {"model": cfg.model, "max_tokens": 512, "temperature": 0.1, "system": sys_prompt, "messages": [{"role": "user", "content": user_prompt}]}
        resp = _http_post_json(f"{base}/messages", ant_body, {"x-api-key": cfg.api_key, "anthropic-version": "2023-06-01"}, timeout=35)
        return _extract_json_object("".join(str(b.get("text") or "") for b in (resp.get("content") or []) if isinstance(b, dict) and b.get("type") == "text"))
    return None


def _is_meaningless_filename(stem: str) -> bool:
    low = sc.strip_accents(stem or "").lower().strip()
    return len(low) <= 2 or bool(_MEANINGLESS_RE.match(low))


def _offline_confidence(ctx: NamingContext, title: str, author: str, date_iso: str, year: str) -> Tuple[float, str]:
    cit = ctx.citation or {}
    if cit.get("title"):
        base, reason = 0.95, "xác thực thư mục học thuật (DOI/ISBN/arXiv)"
    elif ctx.title_hint and ctx.title_hint != ctx.cleaned_stem:
        base, reason = 0.88, "trích xuất siêu dữ liệu nội dung tệp"
    elif ctx.media_info:
        base, reason = 0.84, "trích xuất siêu dữ liệu đa phương tiện (EXIF/ID3/AV)"
    elif _is_meaningless_filename(title):
        base, reason = 0.52, "tên gốc mơ hồ, chưa đủ siêu dữ liệu nội dung — nên rà soát thủ công"
    else:
        base, reason = 0.78, "chuẩn hóa ngôn ngữ + quy tắc quốc tế + ngữ cảnh thư mục"
    score = min(0.97, base + (0.04 if author else 0.0) + (0.02 if (date_iso or year) else 0.0))
    return round(score, 2), reason


def _build_offline_tags(ctx: NamingContext, tax: Dict[str, Any], doc_type: str, lang: str) -> List[str]:
    tags: List[str] = []
    if tax.get("domain_code") not in {None, "", "GEN"}:
        tags.append(f"ddc/{tax['ddc']}-{tax['domain_code'].lower()}")
    if doc_type:
        tags.append(f"loai/{doc_type}")
    if lang:
        tags.append(f"lang/{lang}")
    for kw in ctx.keywords[:3]:
        slug = re.sub(r"[^a-z0-9]+", "-", sc.strip_accents(kw).lower()).strip("-")
        if slug and slug not in tags:
            tags.append(slug)
    return tags[:6]


def _render_offline_suggested_name(
    ctx: NamingContext,
    rules: NamingRuleSet,
    meta_dict: Dict[str, str],
    title: str,
) -> str:
    cit = ctx.citation or {}
    if ctx.is_folder:
        suggested = render_name_from_metadata(meta_dict, is_folder=True, mime=ctx.mime, rules=rules)
        if rules.folder_require_index_prefix and rules.folder_index_style in {"bracket_2", "bracket_3", "dot_2", "dash_2"}:
            norm_direct = normalize_name_with_rules(ctx.cleaned_stem or ctx.original_name, is_folder=True, mime=ctx.mime, rules=rules)
            if re.match(r"^(?:\[\d{2,3}\]|\d{2,3}[.\s-])", norm_direct):
                return norm_direct
        return suggested
    has_rich = bool(
        cit.get("title")
        or meta_dict["author"]
        or (rules.preset == "kas_v8_international" and (meta_dict["date_iso"] or meta_dict["version"]))
        or (rules.require_date_iso and meta_dict["date_iso"])
        or (ctx.title_hint and _is_meaningless_filename(ctx.cleaned_stem))
    )
    if has_rich or rules.preset in {"iso_8601_archival", "fair_research_data", "academic_citation_apa"}:
        return render_name_from_metadata(meta_dict, ext=ctx.ext, is_folder=False, mime=ctx.mime, rules=rules)
    return normalize_name_with_rules(f"{title}.{ctx.ext}" if ctx.ext else title, is_folder=False, mime=ctx.mime, rules=rules)


def _offline_hybrid_synthesis(ctx: NamingContext, rules: NamingRuleSet, tax: Dict[str, Any]) -> Dict[str, Any]:
    cit = ctx.citation or {}
    title = str(cit.get("title") or ctx.title_hint or ctx.cleaned_stem or sc.split_ext(ctx.original_name, ctx.mime)[0]).strip()
    author = str(cit.get("author") or ctx.author_hint or "").strip()
    date_iso = str(ctx.date_iso or "").strip()
    version = str(ctx.version or "").strip()
    year = str(cit.get("year") or ctx.year or (date_iso[:4] if len(date_iso) >= 4 else "")).strip()
    lang = str(ctx.language or "").strip() or ("vi" if sc.strip_accents(title) != title else "en")
    doc_type = str(ctx.doc_type or "").strip() or ("folder" if ctx.is_folder else "document")
    cat_code = tax.get("johnny_decimal") if rules.preset == "johnny_decimal" else (tax.get("iso_code") or tax.get("domain_code") or "GEN")
    cat_name = tax.get("domain_vi") or tax.get("area_vi") or "Tổng Hợp"

    confidence, reason = _offline_confidence(ctx, title, author, date_iso, year)
    tags = _build_offline_tags(ctx, tax, doc_type, lang)

    title_for_tpl = title
    for tok in (date_iso, version):
        if tok and re.search(rf"(?<![A-Za-z0-9]){re.escape(tok)}(?![A-Za-z0-9])", title_for_tpl, re.I):
            title_for_tpl = re.sub(rf"[\s_,-]*{re.escape(tok)}[\s_,-]*", " ", title_for_tpl, flags=re.I).strip(" _,-")
    meta_dict = {
        "title": re.sub(r"\s{2,}", " ", title_for_tpl).strip() or title,
        "author": author,
        "date_iso": date_iso,
        "year": year,
        "version": version,
        "category_code": str(cat_code),
        "doc_type": doc_type,
        "language": lang,
        "identifier": next((vals[0] for vals in (ctx.identifiers or {}).values() if vals), ""),
    }
    suggested = _render_offline_suggested_name(ctx, rules, meta_dict, title)
    return {
        "title": title, "author": author, "date_iso": date_iso, "year": year, "version": version, "language": lang,
        "doc_type": doc_type, "category_code": str(cat_code), "category_name": str(cat_name), "tags": tags,
        "suggested_name": suggested, "confidence": confidence, "reasoning": f"Hợp nhất AI ngoại tuyến: {reason}.",
    }


def _to_issue_dicts(raw: List[Tuple[str, str, str]]) -> List[Dict[str, str]]:
    return [{"severity": s, "code": c, "description": d} for s, c, d in raw]


def _resolve_llm_candidate(
    ctx: NamingContext,
    active_rules: NamingRuleSet,
    cat_prof: str,
    cfg: AIConfig,
    *,
    use_llm: bool,
    use_cache: bool,
    stages: List[str],
) -> Tuple[Optional[Dict[str, Any]], str, str, bool]:
    if not use_llm or cfg.provider == "builtin_offline":
        return None, "builtin_offline", "kas-naming-hybrid-v8", False
    cache = _load_cache() if use_cache else {}
    ckey = _cache_key(ctx, active_rules, cat_prof, cfg)
    if use_cache and ckey in cache:
        stages.append("ai_llm_cached")
        return cache[ckey], cfg.provider, cfg.model, True
    try:
        llm_obj = _call_llm_for_naming(ctx, active_rules, cat_prof, cfg)
        if llm_obj:
            stages.append(f"ai_llm:{cfg.provider}")
            if use_cache:
                cache[ckey] = llm_obj
                _save_cache(cache)
            return llm_obj, cfg.provider, cfg.model, False
    except Exception as exc:
        stages.append(f"ai_llm_fallback({type(exc).__name__})")
    return None, "builtin_offline", "kas-naming-hybrid-v8", False


def _synthesize_from_llm(
    llm_obj: Dict[str, Any],
    ctx: NamingContext,
    active_rules: NamingRuleSet,
    tax: Dict[str, Any],
    cfg: AIConfig,
) -> Dict[str, Any]:
    date_iso = str(llm_obj.get("date_iso") or ctx.date_iso or "").strip()
    synth: Dict[str, Any] = {
        "title": str(llm_obj.get("title") or ctx.title_hint or ctx.cleaned_stem).strip(),
        "author": str(llm_obj.get("author") or ctx.author_hint or "").strip(),
        "date_iso": date_iso,
        "year": str(llm_obj.get("year") or ctx.year or (date_iso[:4] if len(date_iso) >= 4 else "")).strip(),
        "version": str(llm_obj.get("version") or ctx.version or "").strip(),
        "language": str(llm_obj.get("language") or ctx.language or "").strip(),
        "doc_type": str(llm_obj.get("doc_type") or ctx.doc_type or ("folder" if ctx.is_folder else "document")).strip(),
        "category_code": str(llm_obj.get("category_code") or tax.get("iso_code") or "GEN").strip(),
        "category_name": str(llm_obj.get("category_name") or tax.get("domain_vi") or "").strip(),
        "tags": [str(t).strip() for t in (llm_obj.get("tags") or []) if str(t).strip()][:8],
        "reasoning": str(llm_obj.get("reasoning") or f"Đề xuất bởi AI ({cfg.provider}/{cfg.model}) đã qua kiểm duyệt quy tắc.").strip(),
    }
    raw_stem = str(llm_obj.get("suggested_stem") or "").strip()
    synth["suggested_name"] = (
        normalize_name_with_rules(f"{raw_stem}.{ctx.ext}" if (ctx.ext and not ctx.is_folder) else raw_stem, is_folder=ctx.is_folder, mime=ctx.mime, rules=active_rules)
        if raw_stem else render_name_from_metadata(synth, ext=ctx.ext, is_folder=ctx.is_folder, mime=ctx.mime, rules=active_rules)
    )
    try:
        synth["confidence"] = max(0.0, min(1.0, float(llm_obj.get("confidence", 0.85))))
    except (TypeError, ValueError):
        synth["confidence"] = 0.85
    return synth


def suggest_name_with_ai(
    ctx: NamingContext, *, rules: Optional[NamingRuleSet] = None, catalog_profile: Optional[str] = None,
    use_llm: bool = True, use_cache: bool = True, review_threshold: float = 0.72, ai_config: Optional[AIConfig] = None,
) -> AINamingResult:
    """Tổng hợp đề xuất đặt tên & danh mục cuối cùng cho 1 tệp/thư mục với Hàng rào Quy tắc Quốc tế."""
    active_rules = rules or get_active_naming_rules()[0]
    cat_prof = catalog_profile or active_rules.catalog_profile or "academic_v7"
    cat_prof = cat_prof if cat_prof in CATALOG_NAMING_PROFILES else "academic_v7"
    cfg = ai_config or load_ai_config()
    issues_before = _to_issue_dicts(evaluate_name_with_rules(ctx.original_name, is_folder=ctx.is_folder, mime=ctx.mime, parent_path=ctx.parent_path, rules=active_rules))
    tax = ctx.taxonomy or infer_category_taxonomy(f"{ctx.parent_path}/{ctx.original_name}".strip("/") if ctx.is_folder else ctx.parent_path, f"{ctx.cleaned_stem} {' '.join(ctx.keywords)}")
    stages = list(ctx.stages_applied)

    llm_obj, used_provider, used_model, from_cache = _resolve_llm_candidate(
        ctx, active_rules, cat_prof, cfg, use_llm=use_llm, use_cache=use_cache, stages=stages
    )
    if llm_obj:
        synth = _synthesize_from_llm(llm_obj, ctx, active_rules, tax, cfg)
    else:
        stages.append("ai_offline_hybrid")
        synth = _offline_hybrid_synthesis(ctx, active_rules, tax)

    stages.append("rule_guardrail")
    suggested = str(synth["suggested_name"])
    issues_after = _to_issue_dicts(evaluate_name_with_rules(suggested, is_folder=ctx.is_folder, mime=ctx.mime, parent_path=ctx.parent_path, rules=active_rules))
    folder_for_cat = f"{ctx.parent_path}/{suggested}".strip("/") if ctx.is_folder else (ctx.parent_path or tax.get("default_route") or "")
    confidence = round(float(synth["confidence"]), 2)
    return AINamingResult(
        original_name=ctx.original_name, suggested_name=suggested, changed=(suggested != ctx.original_name),
        compliant=(not issues_after), is_folder=ctx.is_folder, preset=active_rules.preset, catalog_profile=cat_prof,
        title=synth["title"], author=synth["author"], date_iso=synth["date_iso"], year=synth["year"], version=synth["version"],
        language=synth["language"], doc_type=synth["doc_type"], category_code=synth["category_code"], category_name=synth["category_name"],
        ddc=str(tax.get("ddc") or "000"), johnny_decimal=str(tax.get("johnny_decimal") or ""),
        catalog_title=render_catalog_title_v8(folder_for_cat, profile=cat_prof) if folder_for_cat else "",
        recommended_folder=str(tax.get("default_route") or ctx.parent_path or ""), tags=synth["tags"],
        confidence=confidence, needs_review=(confidence < review_threshold) or bool(issues_after),
        reasoning=synth["reasoning"], provider=used_provider, model=used_model, cached=from_cache,
        stages_applied=stages, issues_before=issues_before, issues_after=issues_after,
    )

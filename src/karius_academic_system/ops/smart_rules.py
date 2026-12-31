"""Smart Automation Rules Engine (`ops/smart_rules.py`) — thay thế `TOPIC_ROUTES` cứng bằng quy tắc khai báo linh hoạt — KAS v2.2.0.

Chuỗi tự động hóa chuẩn học thuật (chạy thử dry-run mặc định, ghi Undo Journal khi thực thi):
`Inbox -> OCRmyPDF (tuỳ chọn) -> Tra DOI/ISBN/arXiv -> Chuẩn hóa V6 -> Gợi ý thẻ & thư mục đích -> Duyệt/Di chuyển`.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from karius_academic_system import core as sc
from karius_academic_system.core.naming_rules import get_active_naming_rules, preview_naming
from karius_academic_system.ops.citations import extract_identifiers, render_citation_filename, resolve_citation
from karius_academic_system.ops.explorer_ops import move_entries, rename_entry
from karius_academic_system.store.academic_store import AcademicStore
from karius_academic_system.studio.vision.ocr import make_searchable_pdfa

DEFAULT_SMART_RULES: List[Dict[str, Any]] = [
    {
        "id": "rule_academic_paper_doi",
        "name": "Bài báo khoa học có DOI / arXiv",
        "enabled": True,
        "priority": 10,
        "conditions": {
            "ext_in": ["pdf"],
            "has_doi_or_isbn": True,
        },
        "actions": {
            "ocr_pdfa": False,
            "lookup_citation": True,
            "normalize_name": True,
            "citation_template": "{title} - {author}, {year}",
            "add_tags": ["hoc-thuat/bai-bao", "co-trich-dan"],
            "route_folder": "[02] NGHIÊN CỨU",
            "star": False,
        },
    },
    {
        "id": "rule_scanned_pdf_ocr",
        "name": "PDF học thuật tiếng Việt / Bài giảng",
        "enabled": True,
        "priority": 20,
        "conditions": {
            "ext_in": ["pdf"],
            "name_regex": r"(giao\s*trinh|bai\s*giang|slide|de\s*cuong|hoc\s*phan|lecture)",
        },
        "actions": {
            "ocr_pdfa": True,
            "lookup_citation": False,
            "normalize_name": True,
            "add_tags": ["hoc-thuat/bai-giang"],
            "route_folder": "[01] HỌC THUẬT",
            "star": False,
        },
    },
    {
        "id": "rule_ebook_collection",
        "name": "Sách điện tử (EPUB / MOBI / AZW3)",
        "enabled": True,
        "priority": 30,
        "conditions": {
            "ext_in": ["epub", "mobi", "azw", "azw3"],
        },
        "actions": {
            "ocr_pdfa": False,
            "lookup_citation": True,
            "normalize_name": True,
            "add_tags": ["sach-dien-tu"],
            "route_folder": "[05] SƯU TẦM",
            "star": False,
        },
    },
    {
        "id": "rule_philosophy_topic",
        "name": "Tài liệu Triết học & Khoa học Xã hội",
        "enabled": True,
        "priority": 40,
        "conditions": {
            "text_contains": ["triet hoc", "kant", "hegel", "sieu hinh hoc", "bien chung", "nhan thuc luan"],
        },
        "actions": {
            "normalize_name": True,
            "add_tags": ["hoc-thuat/triet-hoc"],
            "route_folder": "[01] HỌC THUẬT",
        },
    },
]


def smart_rules_path() -> Path:
    return sc.user_config_dir() / "smart_rules.json"


def load_smart_rules() -> List[Dict[str, Any]]:
    p = smart_rules_path()
    base: List[Dict[str, Any]] = [dict(r) for r in DEFAULT_SMART_RULES]
    if p.exists():
        try:
            raw = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(raw, list):
                base = list(raw)
        except Exception:
            pass
    seen = {str(r.get("id") or "") for r in base}
    try:
        from karius_academic_system.core.plugins import get_plugin_registry

        for pr in get_plugin_registry().collect_smart_rules():
            rid = str(pr.get("id") or "")
            if rid and rid not in seen:
                seen.add(rid)
                base.append(dict(pr))
    except Exception:
        pass
    return sorted(base, key=lambda r: int(r.get("priority", 100)))


def save_smart_rules(rules: Sequence[Dict[str, Any]]) -> Path:
    p = smart_rules_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    clean = sorted([dict(r) for r in rules if isinstance(r, dict) and r.get("id")], key=lambda r: int(r.get("priority", 100)))
    tmp = p.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(clean, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(p)
    return p


def _rule_matches(
    rule: Dict[str, Any],
    *,
    filename: str,
    ext: str,
    size_bytes: int,
    text_ascii: str,
    identifiers: Dict[str, List[str]],
    rel_folder: str,
) -> bool:
    if not rule.get("enabled", True):
        return False
    cond = rule.get("conditions") or {}
    if not isinstance(cond, dict) or not cond:
        return False

    ext_in = cond.get("ext_in")
    if isinstance(ext_in, list) and ext_in and ext.lower().lstrip(".") not in {str(e).lower().lstrip(".") for e in ext_in}:
        return False

    name_rx = str(cond.get("name_regex") or "").strip()
    if name_rx:
        fname_ascii = sc.strip_accents(filename).lower()
        if not (re.search(name_rx, filename, re.I) or re.search(name_rx, fname_ascii, re.I)):
            return False

    txt_kw = cond.get("text_contains")
    if isinstance(txt_kw, list) and txt_kw:
        haystack = f"{sc.strip_accents(filename).lower()} {text_ascii}"
        if not any(sc.strip_accents(str(k)).lower() in haystack for k in txt_kw if str(k).strip()):
            return False

    min_sz = cond.get("min_size")
    if min_sz is not None and size_bytes < int(min_sz):
        return False

    if cond.get("has_doi_or_isbn") and not (identifiers.get("doi") or identifiers.get("isbn") or identifiers.get("arxiv_id")):
        return False

    in_folder = str(cond.get("in_folder") or "").strip()
    return not (in_folder and sc.strip_accents(in_folder).lower() not in sc.strip_accents(rel_folder).lower())


def _merge_rule_actions(
    active_rules: Sequence[Dict[str, Any]],
    *,
    filename: str,
    ext: str,
    size_bytes: int,
    text_ascii: str,
    identifiers: Dict[str, List[str]],
    rel_folder: str,
) -> Dict[str, Any]:
    state: Dict[str, Any] = {
        "matched": [],
        "merged_tags": [],
        "route_folder": "",
        "want_ocr": False,
        "want_citation": False,
        "want_normalize": False,
        "want_ai_naming": False,
        "want_star": False,
        "naming_preset": "",
        "citation_template": "{title} - {author}, {year}",
    }
    for rule in sorted(active_rules, key=lambda r: int(r.get("priority", 100))):
        if not _rule_matches(
            rule,
            filename=filename,
            ext=ext,
            size_bytes=size_bytes,
            text_ascii=text_ascii,
            identifiers=identifiers,
            rel_folder=rel_folder,
        ):
            continue
        state["matched"].append({"id": rule.get("id", ""), "name": rule.get("name", "")})
        act = rule.get("actions") or {}
        state["want_ocr"] = state["want_ocr"] or bool(act.get("ocr_pdfa"))
        state["want_citation"] = state["want_citation"] or bool(act.get("lookup_citation"))
        state["want_star"] = state["want_star"] or bool(act.get("star"))
        if act.get("ai_naming"):
            state["want_ai_naming"] = True
            state["want_normalize"] = True
        elif act.get("normalize_name"):
            state["want_normalize"] = True
        if act.get("naming_preset") and not state["naming_preset"]:
            state["naming_preset"] = str(act["naming_preset"]).strip()
        if act.get("citation_template"):
            state["citation_template"] = str(act["citation_template"])
        if not state["route_folder"] and act.get("route_folder"):
            state["route_folder"] = str(act["route_folder"]).strip()
        for tg in act.get("add_tags") or []:
            clean_tg = str(tg).strip()
            if clean_tg and clean_tg not in state["merged_tags"]:
                state["merged_tags"].append(clean_tg)
    return state


def evaluate_file(
    filename: str,
    *,
    text: str = "",
    size_bytes: int = 0,
    rel_folder: str = "",
    rules: Optional[Sequence[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Đánh giá một tệp theo Smart Rules và lập kế hoạch xử lý hợp nhất (dry-run an toàn)."""
    active_rules = list(rules) if rules is not None else load_smart_rules()
    _, ext = sc.split_ext(filename)
    ids = extract_identifiers(f"{filename}\n{text}")
    text_ascii = sc.strip_accents(text or "").lower()

    st = _merge_rule_actions(
        active_rules,
        filename=filename,
        ext=ext,
        size_bytes=size_bytes,
        text_ascii=text_ascii,
        identifiers=ids,
        rel_folder=rel_folder,
    )
    matched: List[Dict[str, Any]] = st["matched"]
    merged_tags: List[str] = st["merged_tags"]
    route_folder: str = st["route_folder"]
    want_ocr: bool = st["want_ocr"]
    want_citation: bool = st["want_citation"]
    want_normalize: bool = st["want_normalize"]
    want_ai_naming: bool = st["want_ai_naming"]
    want_star: bool = st["want_star"]
    naming_preset: str = st["naming_preset"]
    citation_template: str = st["citation_template"]

    naming_rules, _ = get_active_naming_rules()
    ai_naming_detail: Optional[Dict[str, Any]] = None
    if want_ai_naming:
        from karius_academic_system.ops.naming_pipeline import run_naming_pipeline

        ai_naming_detail = run_naming_pipeline(
            filename,
            is_folder=False,
            parent_path=rel_folder,
            text_override=text,
            preset=naming_preset or None,
            use_ai=True,
            use_content=bool(text),
        )
        suggested_name = ai_naming_detail["suggested_name"]
        for tg in ai_naming_detail.get("tags") or []:
            if tg not in merged_tags:
                merged_tags.append(tg)
        if not route_folder and ai_naming_detail.get("recommended_folder"):
            route_folder = str(ai_naming_detail["recommended_folder"])
    else:
        suggested_name = preview_naming(filename, is_folder=False, rules=naming_rules)["suggested"] if want_normalize else filename

    steps: List[str] = []
    if want_ocr and ext.lower() == "pdf":
        steps.append("ocr_pdfa")
    if want_citation and (ids["doi"] or ids["isbn"] or ids["arxiv_id"]):
        steps.append("lookup_citation")
    if want_ai_naming:
        steps.append("ai_naming_pipeline")
    if want_normalize and suggested_name != filename:
        steps.append("normalize_name")
    if merged_tags:
        steps.append("add_tags")
    if route_folder:
        steps.append("route_folder")
    if want_star:
        steps.append("star")

    return {
        "ok": True,
        "filename": filename,
        "ext": ext,
        "identifiers": ids,
        "matched_rules": matched,
        "plan": {
            "steps": steps,
            "ocr_pdfa": want_ocr and ext.lower() == "pdf",
            "lookup_citation": want_citation,
            "ai_naming": want_ai_naming,
            "ai_naming_detail": ai_naming_detail,
            "citation_template": citation_template,
            "suggested_name": suggested_name,
            "tags": merged_tags,
            "route_folder": route_folder,
            "star": want_star,
        },
    }


def _apply_smart_rule_metadata(
    current_rel: str,
    plan: Dict[str, Any],
    cit_data: Optional[Dict[str, Any]],
    executed_actions: List[Dict[str, Any]],
) -> None:
    with AcademicStore() as astore:
        if plan["tags"]:
            executed_actions.append({"step": "add_tags", "result": astore.set_document_tags(f"loc:{current_rel}", plan["tags"])})
        if plan["star"]:
            executed_actions.append({"step": "star", "result": astore.set_starred(f"loc:{current_rel}", True)})
        if cit_data:
            executed_actions.append({"step": "save_citation", "result": astore.upsert_citation(f"loc:{current_rel}", cit_data)})


def _execute_smart_rule_plan(
    root: Path,
    full: Path,
    norm_rel: str,
    rel_folder: str,
    text: str,
    plan: Dict[str, Any],
    *,
    lookup_online: bool,
    run_ocr: bool,
    executed_actions: List[Dict[str, Any]],
) -> str:
    current_rel = norm_rel
    if run_ocr and plan["ocr_pdfa"]:
        executed_actions.append({"step": "ocr_pdfa", "result": make_searchable_pdfa(full)})

    cit_data: Optional[Dict[str, Any]] = None
    if lookup_online and plan["lookup_citation"]:
        lk = resolve_citation(text=f"{full.name}\n{text}")
        if lk.get("ok"):
            cit_data = lk["citation"]
            executed_actions.append({"step": "lookup_citation", "citation": cit_data})
            rendered = render_citation_filename(cit_data, template=plan["citation_template"], ext=full.suffix)
            plan["suggested_name"] = rendered["suggested"]

    if plan["suggested_name"] and plan["suggested_name"] != full.name:
        rn = rename_entry(f"loc:{current_rel}", plan["suggested_name"])
        executed_actions.append({"step": "normalize_name", "result": rn})
        if rn.get("ok"):
            current_rel = rn["path"]

    dest_folder = plan.get("route_folder") or ""
    if dest_folder and (root / dest_folder).is_dir() and rel_folder != dest_folder:
        mv = move_entries([f"loc:{current_rel}"], dest_folder)
        executed_actions.append({"step": "route_folder", "result": mv})
        if mv.get("ok") and mv.get("moved"):
            current_rel = mv["moved"][0]["to"]

    _apply_smart_rule_metadata(current_rel, plan, cit_data, executed_actions)
    return current_rel


def run_smart_rules_on_file(
    rel_path_or_id: str,
    *,
    text: str = "",
    execute: bool = False,
    lookup_online: bool = False,
    run_ocr: bool = False,
) -> Dict[str, Any]:
    """Chạy chuỗi Smart Rules cho 1 tệp trong kho cục bộ (`execute=False` mặc định chạy thử; `execute=True` có Undo Journal)."""
    from karius_academic_system.ops.explorer import _is_active_local_vault, normalize_rel_path

    is_local, root = _is_active_local_vault()
    if not (is_local and root is not None):
        return {"ok": False, "error": "Chạy Smart Rules trực tiếp yêu cầu kho cục bộ đang kích hoạt."}

    raw_rel = rel_path_or_id[4:] if rel_path_or_id.startswith("loc:") else rel_path_or_id
    norm_rel = normalize_rel_path(raw_rel)
    full = (root / norm_rel).resolve()
    if not full.is_file() or root.resolve() not in full.parents:
        return {"ok": False, "error": f"Không tìm thấy tệp trong kho: `{rel_path_or_id}`"}

    if not text:
        with sc.StorageDB() as db:
            chunks = db.get_doc_chunks(f"loc:{norm_rel}", limit=6)
            text = "\n".join(c.get("text_content", "") for c in chunks)

    rel_folder = str(Path(norm_rel).parent).replace("\\", "/")
    if rel_folder == ".":
        rel_folder = ""
    ev = evaluate_file(full.name, text=text, size_bytes=full.stat().st_size, rel_folder=rel_folder)
    out: Dict[str, Any] = {"ok": True, "execute": execute, "evaluation": ev, "executed_actions": []}
    if not execute:
        return out

    out["final_path"] = _execute_smart_rule_plan(
        root,
        full,
        norm_rel,
        rel_folder,
        text,
        ev["plan"],
        lookup_online=lookup_online,
        run_ocr=run_ocr,
        executed_actions=out["executed_actions"],
    )
    return out

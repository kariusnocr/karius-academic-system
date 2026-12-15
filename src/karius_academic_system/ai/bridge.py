"""Cầu nối Chatbot AI & Agent đa nhà cung cấp (OpenAI-compatible / Ollama / Gemini / Anthropic / Offline Cục Bộ) thuần Python stdlib."""

from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Tuple

from karius_academic_system import APP_NAME, __version__
from karius_academic_system import core as sc
from karius_academic_system.ai.tools import execute_agent_tool, get_agent_tool_schemas, get_openai_tools_spec

AI_PROVIDERS: Dict[str, Dict[str, Any]] = {
    "builtin_offline": {
        "name": "Trợ Lý Cục Bộ KAS (Ngoại Tuyến — Không Cần API Key)",
        "default_base_url": "",
        "default_model": "kas-local-agent",
        "requires_api_key": False,
        "description": "Hiểu tiếng Việt tự nhiên để tra cứu, thống kê, kiểm toán, thử quy tắc đặt tên và chuyển kho ngay lập tức hoàn toàn ngoại tuyến.",
    },
    "openai_compat": {
        "name": "OpenAI / Ollama / LM Studio / OpenRouter / Groq / DeepSeek",
        "default_base_url": "https://api.openai.com/v1",
        "default_model": "gpt-4o-mini",
        "requires_api_key": False,
        "description": "Mọi dịch vụ tương thích OpenAI Chat Completions + Function Calling (dùng `http://localhost:11434/v1` cho Ollama miễn phí trên máy).",
    },
    "gemini": {
        "name": "Google Gemini API",
        "default_base_url": "https://generativelanguage.googleapis.com/v1beta",
        "default_model": "gemini-2.5-flash",
        "requires_api_key": True,
        "description": "Kết nối trực tiếp Google Gemini REST API kèm native Tool Calling thao tác kho dữ liệu KAS.",
    },
    "anthropic": {
        "name": "Anthropic Claude API",
        "default_base_url": "https://api.anthropic.com/v1",
        "default_model": "claude-sonnet-4-20250514",
        "requires_api_key": True,
        "description": "Kết nối trực tiếp Anthropic Messages API kèm Tool Use.",
    },
    "free_claude_code": {
        "name": "Free Claude Code (FCC Proxy — 30+ Model Miễn Phí & Fallback)",
        "default_base_url": "http://127.0.0.1:8082/v1",
        "default_model": "nvidia_nim/nvidia/nemotron-3-ultra-550b-a55b",
        "requires_api_key": False,
        "repo_url": "https://github.com/Alishahryar1/free-claude-code",
        "description": "Kết nối máy chủ proxy cục bộ Free Claude Code (http://127.0.0.1:8082/v1) hỗ trợ NVIDIA NIM, OpenRouter, Groq, Gemini, DeepSeek, Ollama, ChatGPT/Copilot OAuth & tự động fallback; dùng chung với Antigravity CLI (`fcc-agy`).",
    },
}

DEFAULT_SYSTEM_PROMPT = (
    f"Bạn là trợ lý quản trị tri thức & dữ liệu của {APP_NAME} (KAS v{__version__}). "
    "Hãy trả lời ngắn gọn, chính xác bằng tiếng Việt, chủ động gọi các công cụ KAS để lấy số liệu thật từ kho đang hoạt động "
    "trước khi trả lời. Không bịa tên tệp hay số liệu. Không tự ý sửa đổi/xóa dữ liệu thật của người dùng; "
    "khi đề xuất thao tác ghi, hãy nêu rõ lệnh `kas ...` an toàn để người dùng xác nhận."
)


@dataclass
class AIConfig:
    provider: str = "builtin_offline"
    base_url: str = ""
    model: str = "kas-local-agent"
    api_key: str = ""
    system_prompt: str = DEFAULT_SYSTEM_PROMPT
    temperature: float = 0.2
    max_tool_rounds: int = 5
    embed_provider: str = "local_tfidf"
    embed_model: str = ""
    embed_base_url: str = ""

    def masked_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        key = d.get("api_key") or ""
        if len(key) > 8:
            d["api_key_masked"] = f"{key[:4]}***{key[-4:]}"
        elif key:
            d["api_key_masked"] = "***"
        else:
            d["api_key_masked"] = ""
        d["has_api_key"] = bool(key)
        d.pop("api_key", None)
        return d


def ai_config_path() -> Path:
    return sc.user_config_dir() / "ai_config.json"


def load_ai_config() -> AIConfig:
    data: Dict[str, Any] = {}
    p = ai_config_path()
    if p.exists():
        try:
            raw = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                data.update(raw)
        except Exception:
            pass
    # Cho phép ghi đè bằng biến môi trường (ưu tiên bảo mật CI/Server)
    if os.environ.get("KAS_AI_PROVIDER"):
        data["provider"] = os.environ["KAS_AI_PROVIDER"].strip()
    if os.environ.get("KAS_AI_BASE_URL"):
        data["base_url"] = os.environ["KAS_AI_BASE_URL"].strip()
    elif str(data.get("provider") or "") == "free_claude_code" and (os.environ.get("KAS_FCC_URL") or os.environ.get("FCC_BASE_URL")):
        from karius_academic_system.ai.fcc import normalize_fcc_urls

        data["base_url"] = normalize_fcc_urls(os.environ.get("KAS_FCC_URL") or os.environ.get("FCC_BASE_URL") or "")["openai_base_url"]
    if os.environ.get("KAS_AI_MODEL"):
        data["model"] = os.environ["KAS_AI_MODEL"].strip()
    if os.environ.get("KAS_AI_API_KEY"):
        data["api_key"] = os.environ["KAS_AI_API_KEY"].strip()
    if os.environ.get("KAS_EMBED_PROVIDER"):
        data["embed_provider"] = os.environ["KAS_EMBED_PROVIDER"].strip()
    if os.environ.get("KAS_EMBED_MODEL"):
        data["embed_model"] = os.environ["KAS_EMBED_MODEL"].strip()
    if os.environ.get("KAS_EMBED_BASE_URL"):
        data["embed_base_url"] = os.environ["KAS_EMBED_BASE_URL"].strip()

    prov = str(data.get("provider") or "builtin_offline")
    if prov not in AI_PROVIDERS:
        prov = "builtin_offline"
    meta = AI_PROVIDERS[prov]
    resolved_base = str(data.get("base_url") or meta["default_base_url"]).rstrip("/")
    if prov == "free_claude_code":
        from karius_academic_system.ai.fcc import normalize_fcc_urls

        resolved_base = normalize_fcc_urls(resolved_base)["openai_base_url"]
    return AIConfig(
        provider=prov,
        base_url=resolved_base,
        model=str(data.get("model") or meta["default_model"]),
        api_key=str(data.get("api_key") or ""),
        system_prompt=str(data.get("system_prompt") or DEFAULT_SYSTEM_PROMPT),
        temperature=float(data.get("temperature", 0.2)),
        max_tool_rounds=max(1, min(8, int(data.get("max_tool_rounds", 5)))),
        embed_provider=str(data.get("embed_provider") or "local_tfidf").strip(),
        embed_model=str(data.get("embed_model") or "").strip(),
        embed_base_url=str(data.get("embed_base_url") or "").rstrip("/"),
    )


def save_ai_config(cfg: AIConfig) -> Path:
    p = ai_config_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(asdict(cfg), ensure_ascii=False, indent=2), encoding="utf-8")
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    tmp.replace(p)
    return p


def _http_post_json(url: str, payload: Dict[str, Any], headers: Dict[str, str], timeout: int = 60) -> Dict[str, Any]:
    raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=raw, headers={"Content-Type": "application/json", **headers}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")[:500]
        raise RuntimeError(f"HTTP {exc.code} từ AI Provider: {body}") from exc
    except urllib.error.URLError as exc:
        safe_url = url.split("?", 1)[0]
        raise RuntimeError(f"Không kết nối được tới AI Provider ({safe_url}): {exc.reason}") from exc


def _run_builtin_offline_agent(
    message: str,
    *,
    scope: Optional[Dict[str, Any]] = None,
) -> Tuple[str, List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Trợ lý Agent cục bộ thông minh chạy 100% ngoại tuyến không cần API key."""
    msg = message.strip()
    low = sc.strip_accents(msg).lower()
    trace: List[Dict[str, Any]] = []

    def _call(name: str, args: Dict[str, Any]) -> Dict[str, Any]:
        out = execute_agent_tool(name, args, enforce_vault_jail=True)
        trace.append({"tool": name, "arguments": args, "result": out})
        return out

    # 0. Đặt tên thông minh bằng Pipeline + AI ("đặt tên ai ...", "gợi ý tên ai ...", "ai rename ...")
    m_ai_name = re.search(r"(?:dat ten ai|goi y ten ai|ai naming|ai rename|goi y ten thong minh)\s*(?:cho)?\s*[:\"'“”]*\s*(.+)", low)
    if m_ai_name:
        idx = low.find(m_ai_name.group(1))
        sample = msg[idx:].strip(" \"'“”`")
        is_folder = any(k in low for k in ("thu muc", "folder"))
        res = _call("kas_ai_suggest_name", {"name": sample, "is_folder": is_folder})
        item = res.get("result") or {}
        stages_txt = " → ".join(item.get("stages_applied") or [])
        return (
            f"### Đặt tên thông minh Pipeline + AI (`preset: {item.get('preset')}` · `tin cậy: {int(float(item.get('confidence', 0)) * 100)}%`)\n"
            f"- **Tên gốc:** `{item.get('original_name')}`\n"
            f"- **Đề xuất:** `{item.get('suggested_name')}`\n"
            f"- **Phân loại quốc tế:** `{item.get('category_code')}` · DDC `{item.get('ddc')}` · JD `{item.get('johnny_decimal')}` ({item.get('category_name')})\n"
            f"- **Danh mục V8:** `{item.get('catalog_title') or '—'}`\n"
            f"- **Quy trình đã chạy:** `{stages_txt}`\n"
            f"- **Lý do:** {item.get('reasoning', '')}"
        ), trace, []

    # 0b. Bản đồ danh mục V8 chuẩn quốc tế ("danh mục v8", "taxonomy")
    if any(k in low for k in ("danh muc v8", "ban do danh muc", "taxonomy", "johnny decimal")):
        prof = "johnny_decimal_v8" if "johnny" in low else "iso_archival_v8"
        res = _call("kas_catalog_taxonomy_plan", {"profile": prof, "limit": 12})
        if not res.get("ok"):
            return f"Chưa thể lập bản đồ danh mục V8: {res.get('error')}", trace, []
        sm = res.get("summary") or {}
        sample_lines = "\n".join(
            f"- `{e['iso_code']}` | JD `{e['johnny_decimal']}` | **{e['v8_title']}**"
            for e in (res.get("entries") or [])[:8]
        )
        return (
            f"### Bản đồ Danh mục Chuẩn Quốc tế V8 (`{res.get('profile')}`)\n"
            f"- **Danh mục hợp lệ:** `{sm.get('eligible_catalogs', 0)}` · **Va chạm tên:** `{sm.get('collisions', 0)}`\n\n"
            f"{sample_lines}"
        ), trace, []

    # 1. Thử nghiệm quy tắc đặt tên ("thử tên ...", "kiểm tra tên ...")
    m_test = re.search(r"(?:thu ten|kiem tra ten|chuan hoa ten|test name)\s*[:\"'“”]*\s*(.+)", low)
    if m_test:
        # Lấy đoạn gốc có dấu tương ứng ở cuối câu
        idx = low.find(m_test.group(1))
        sample = msg[idx:].strip(" \"'“”`")
        is_folder = any(k in low for k in ("thu muc", "folder"))
        res = _call("kas_preview_rename", {"names": [sample], "is_folder": is_folder})
        item = res["results"][0]
        issues_txt = "\n".join(f"- `[{i['severity']}] {i['code']}`: {i['description']}" for i in item["issues"]) or "- Không có lỗi (đạt chuẩn 100%)."
        return (
            f"### Kiểm thử quy tắc đặt tên (`preset: {item['preset']}`)\n"
            f"- **Tên gốc:** `{item['original']}`\n"
            f"- **Đề xuất:** `{item['suggested']}`\n"
            f"- **Trạng thái:** {'Đạt chuẩn ✅' if item['compliant'] else 'Cần chỉnh sửa ⚠️'}\n\n"
            f"**Chi tiết:**\n{issues_txt}"
        ), trace, []

    # 2. Chuyển kho ("chuyển kho <slug>")
    m_sw = re.search(r"(?:chuyen kho|chon kho|doi kho|use vault)\s+([a-z0-9_-]+)", low)
    if m_sw:
        res = _call("kas_switch_vault", {"slug": m_sw.group(1)})
        if res.get("ok"):
            v = res["active_vault"]
            return f"Đã chuyển sang kho **`{v['slug']}`** ({v['name']} · `{v['source_kind']}:{v['root']}`).", trace, []
        return f"Không thể chuyển kho: {res.get('error')}", trace, []

    # 3. Liệt kê kho ("danh sách kho", "các kho")
    if any(k in low for k in ("danh sach kho", "cac kho", "liet ke kho", "list vault", "vaults")):
        res = _call("kas_list_vaults", {})
        vaults = res.get("vaults") or []
        if not vaults:
            return (
                "Chưa có kho dữ liệu nào được kết nối.\n"
                "Hãy dùng tab **Kho Dữ Liệu** hoặc chạy lệnh:\n"
                "- `kas vault add \"Tài Liệu\" \"D:\\TaiLieu\"`\n"
                "- `kas vault add \"Kho Drive\" \"https://drive.google.com/drive/folders/<ID>\"`"
            ), trace, []
        lines = [f"### Danh sách kho đã kết nối ({len(vaults)} kho)\n"]
        for v in vaults:
            mark = " **(Đang chọn)**" if v["slug"] == res.get("active_slug") else ""
            lines.append(f"- `{v['slug']}` — **{v['name']}**{mark} · `{v['source_kind']}` · chế độ `{v.get('mode')}`")
        return "\n".join(lines), trace, []

    # 4. Quy tắc đặt tên
    if any(k in low for k in ("quy tac", "naming rule", "preset")):
        res = _call("kas_naming_rules_get", {})
        r = res["rules"]
        return (
            f"### Quy tắc đặt tên đang kích hoạt (`{r['preset']}`)\n"
            f"- **Nguồn cấu hình:** `{res['source']}`\n"
            f"- **Thư mục:** tiền tố bắt buộc=`{r['folder_require_index_prefix']}` (`{r['folder_index_style']}`), kiểu chữ=`{r['folder_case']}`\n"
            f"- **Tệp tin:** kiểu chữ=`{r['file_case']}`, phân cách=`{r['file_separator']}`, đuôi chữ thường=`{r['lowercase_extension']}`\n"
            f"- **Tùy chỉnh ngay:** mở tab **Quy Tắc Đặt Tên** hoặc chạy `kas rules presets` / `kas rules apply-preset <tên>`."
        ), trace, []

    # 4b. Kiểm toán lỗ hổng tri thức Second Brain (ưu tiên trước `kiem toan` đặt tên kho)
    if any(k in low for k in ("lo hong tri thuc", "knowledge gap", "suc khoe second brain", "kiem toan second brain", "cau noi con thieu")):
        res = _call("kas_brain_gaps", {})
        sm = res.get("summary") or {}
        lines = [
            f"### Kiểm toán Second Brain KAS (Sức khỏe: `{res.get('health_score', 0)}/100`)\n",
            f"- **Mâu thuẫn (`contradicts`):** `{sm.get('contradictions', 0)}` · **Cầu nối ngữ nghĩa thiếu:** `{sm.get('missing_bridges', 0)}`",
            f"- **Chủ đề mờ cần viết:** `{sm.get('ghost_topics', 0)}` · **Inbox tồn đọng:** `{sm.get('inbox_backlog', 0)}` · **Thẻ FSRS đến hạn:** `{sm.get('due_flashcards', 0)}`",
        ]
        for ct in (res.get("contradictions") or [])[:4]:
            lines.append(f"- ⚠ Mâu thuẫn: **{ct['source_label']}** ↔ **{ct['target_label']}**")
        for br in (res.get("missing_bridges") or [])[:4]:
            lines.append(f"- 🔗 Gợi ý nối ({br['similarity_percent']}%): **{br['source_label']}** ↔ **{br['target_label']}**")
        return "\n".join(lines), trace, []

    # 5. Kiểm toán / kiểm tra lỗi
    if any(k in low for k in ("kiem toan", "kiem tra loi", "audit", "loi dat ten", "vi pham")):
        res = _call("kas_audit", {"max_issues": 10})
        if not res.get("ok"):
            return f"Chưa thể kiểm toán: {res.get('error')}", trace, []
        sev = res.get("by_severity") or {}
        top = "\n".join(f"- `{c['code']}`: **{c['count']}**" for c in (res.get("top_codes") or [])[:8]) or "- Không có phát hiện nào 🎉"
        return (
            f"### Kết quả kiểm toán kho `{res['vault']}` (preset `{res['rules_preset']}`)\n"
            f"- **Tổng phát hiện:** `{res['total_findings']}` "
            f"(LỖI: `{sev.get('LỖI', 0)}`, CẢNH BÁO: `{sev.get('CẢNH BÁO', 0)}`, GỢI Ý: `{sev.get('GỢI Ý', 0)}`)\n\n"
            f"**Nhóm mã nổi bật:**\n{top}"
        ), trace, []

    # 6. Lịch sử hoàn tác
    if any(k in low for k in ("hoan tac", "undo", "lich su")):
        res = _call("kas_undo_list", {"limit": 10})
        batches = res.get("batches") or []
        if not batches:
            return "Hiện chưa có lô thao tác nào trong Sổ cái Hoàn tác của kho này.", trace, []
        lines = [f"### Sổ cái Hoàn tác ({len(batches)} lô gần nhất)\n"]
        for b in batches:
            act_cnt = b.get("action_count", b.get("actions_count", 0))
            st_lbl = b.get("status") or ("Đã hoàn tác" if b.get("undone_at") else "Khả dụng")
            lines.append(f"- `{b['batch_id']}` ({b['kind']}) — {b.get('description', '')} · `{act_cnt}` mục · `{st_lbl}`")
        return "\n".join(lines), trace, []

    # 7. Tìm kiếm ("tìm ...", "search ...")
    m_search = re.search(r"(?:tim kiem|tim tai lieu|tim tep|tim|search|tra cuu)\s+(.+)", low)
    if m_search:
        idx = low.find(m_search.group(1))
        q = msg[idx:].strip(" \"'“”`?!")
        res = _call("kas_search", {"query": q, "limit": 12})
        rows = res.get("results") or []
        if not rows:
            return f"Không tìm thấy mục nào khớp với `{q}` trong chỉ mục hiện tại. (Nếu kho chưa quét, hãy chạy `kas quet`.)", trace, []
        lines = [f"### Kết quả tìm kiếm `{q}` ({len(rows)} mục đầu)\n"]
        for r in rows:
            is_dir = bool(r.get("is_folder") or r.get("mime_type") == sc.FOLDER_MIME)
            icon = "📁" if is_dir else "📄"
            lines.append(f"- {icon} **{r['name']}** — `{r['parent_path']}`")
        return "\n".join(lines), trace, []

    # 7c. Hỏi đáp tri thức theo ngữ cảnh Hybrid RAG + GraphRAG 2-hop (tài liệu kho + ghi chú Second Brain)
    is_stats_q = any(k in low for k in ("thong ke", "tong quan", "bao nhieu tep", "bao nhieu thu muc", "stats", "overview"))
    if not is_stats_q:
        rag_citations = _retrieve_rag_citations(msg, scope=scope)
        graph_res: Dict[str, Any] = {}
        try:
            from karius_academic_system.ops.second_brain_pro import graph_rag_retrieve

            sc_branch = str(scope.get("branch") or "").strip() or None if isinstance(scope, dict) else None
            graph_res = graph_rag_retrieve(msg, limit=5, hops=2, branch=sc_branch)
        except Exception:
            graph_res = {}
        if rag_citations or (graph_res.get("note_hits") or graph_res.get("reasoning_edges")):
            if rag_citations:
                trace.append(
                    {
                        "tool": "kas_hybrid_search",
                        "arguments": {"query": msg, "scope": scope or {}},
                        "result": {"count": len(rag_citations), "citations": rag_citations},
                    }
                )
            if graph_res.get("note_hits") or graph_res.get("reasoning_edges"):
                trace.append(
                    {
                        "tool": "kas_brain_graphrag",
                        "arguments": {"query": msg, "hops": 2},
                        "result": {
                            "note_hits": len(graph_res.get("note_hits") or []),
                            "reasoning_edges": len(graph_res.get("reasoning_edges") or []),
                            "contradictions": len(graph_res.get("contradictions") or []),
                        },
                    }
                )
            lines = [f"### Tổng hợp GraphRAG & Hybrid RAG ({len(rag_citations)} tài liệu · {len(graph_res.get('note_hits') or [])} ghi chú)\n"]
            for cit in rag_citations[:5]:
                hd = f" — *{cit['heading']}*" if cit.get("heading") else ""
                lines.append(f"- **[{cit['index']}] {cit['label']}**{hd}: {cit['snippet']}")
            for nh in (graph_res.get("note_hits") or [])[:4]:
                lines.append(f"- 🧠 **[[{nh['title']}]]** (`{nh['note_type']}`): {nh['snippet'][:180]}")
            if graph_res.get("reasoning_edges"):
                lines.append("\n**Liên kết mở rộng trên Mạng Tri Thức (2-hop):**")
                for edge in (graph_res.get("reasoning_edges") or [])[:6]:
                    lines.append(f"- **{edge['source_label']}** —`{edge['relation']}`→ **{edge['target_label']}**")
            lines.append("\n> Bấm vào thẻ trích dẫn `[1]`, `[2]` bên dưới để nhảy thẳng tới tệp nguồn hoặc mở tab **Mạng Tri Thức**.")
            return "\n".join(lines), trace, rag_citations

    # 8. Thống kê tổng quan (hoặc câu hỏi chung)
    res = _call("kas_vault_stats", {})
    st = res.get("stats") or {}
    v = res.get("vault") or {}
    total_folders = int(st.get("total_folders", st.get("folders", 0)) or 0)
    total_files = int(st.get("total_files", st.get("files", 0)) or 0)
    total_items = int(st.get("total_items", total_folders + total_files) or 0)
    if total_items > 0:
        return (
            f"### Tổng quan kho `{v.get('name') or sc.ROOT_NAME}` (Trợ Lý Cục Bộ KAS)\n"
            f"- **Thư mục:** `{total_folders:,}` | **Tệp tin:** `{total_files:,}` | **Dung lượng:** `{sc.human_size(int(st.get('total_bytes', 0)))}`\n\n"
            "Bạn có thể hỏi trực tiếp bằng tiếng Việt như:\n"
            "- *\"Tìm tài liệu triết học\"*\n"
            "- *\"Kiểm tra lỗi đặt tên trong kho\"*\n"
            "- *\"Thử tên 01_bai_tap_cuoi_ky.PDF\"*\n"
            "- *\"Liệt kê các kho dữ liệu\"* hoặc *\"Xem quy tắc đặt tên\"*\n\n"
            "> Mẹo: Bạn có thể dùng **Study Studio** hoặc kết nối **Gemini / OpenAI / Ollama (local) / Claude** cùng giao thức **MCP 2026-07-28**."
        ), trace, []

    return (
        f"Xin chào! Tôi là **Trợ Lý Cục Bộ {APP_NAME} (KAS v{__version__})**.\n"
        "Kho hiện tại chưa có chỉ mục (hoặc chưa chọn kho). Bạn có thể hỏi:\n"
        "- *\"Liệt kê các kho dữ liệu\"*\n"
        "- *\"Xem quy tắc đặt tên\"*\n"
        "- *\"Thử tên 01_tai_lieu_hoc_tap.PDF\"*\n"
        "Hoặc thiết lập LLM ngoài (**Ollama / Gemini / OpenAI / Claude**) để trò chuyện tự do với đầy đủ Tool Calling!"
    ), trace, []


def _retrieve_rag_citations(
    query: str,
    *,
    scope: Optional[Dict[str, Any]] = None,
    cfg: Optional[AIConfig] = None,
    limit: int = 5,
) -> List[Dict[str, Any]]:
    """Truy xuất ngữ cảnh Hybrid RAG theo phạm vi chọn (`vault` / `folder` / `files`) và tạo danh sách trích dẫn có chỉ mục."""
    try:
        from karius_academic_system.ai.rag import hybrid_search

        sc_dict = scope if isinstance(scope, dict) else {}
        branch = str(sc_dict.get("branch") or "").strip() or None
        raw_ids = sc_dict.get("item_ids")
        item_ids = [str(x) for x in raw_ids if str(x)] if isinstance(raw_ids, list) else None
        res = hybrid_search(
            query,
            limit=limit,
            branch=branch,
            item_ids=item_ids,
            provider=(cfg.embed_provider if cfg else "local_tfidf"),
            model=(cfg.embed_model if cfg else ""),
            base_url=(cfg.embed_base_url if cfg else ""),
            api_key=(cfg.api_key if cfg else ""),
        )
        hits = res.get("results") or []
        citations: List[Dict[str, Any]] = []
        for idx, h in enumerate(hits, start=1):
            citations.append(
                {
                    "index": idx,
                    "chunk_id": h.get("chunk_id"),
                    "doc_uid": h.get("doc_uid", ""),
                    "item_id": h.get("item_id", ""),
                    "name": h.get("name", ""),
                    "parent_path": h.get("parent_path", ""),
                    "page_no": int(h.get("page_no") or 0),
                    "locator": h.get("locator", ""),
                    "heading": h.get("heading", ""),
                    "label": h.get("citation_label") or h.get("name", ""),
                    "snippet": h.get("snippet", ""),
                    "rrf_score": h.get("rrf_score", 0.0),
                }
            )
        return citations
    except Exception:
        return []


def _augment_system_prompt_with_rag(base_prompt: str, citations: List[Dict[str, Any]]) -> str:
    if not citations:
        return base_prompt
    ctx_lines = ["\n\n[NGỮ CẢNH HYBRID RAG TỪ KHO — hãy trích dẫn bằng [1], [2]... khi sử dụng thông tin:]"]
    for c in citations[:5]:
        ctx_lines.append(f"[{c['index']}] {c['label']} ({c['parent_path']}): {c['snippet']}")
    return base_prompt + "\n".join(ctx_lines)


def _chat_openai_compat(cfg: AIConfig, messages: List[Dict[str, Any]]) -> Tuple[str, List[Dict[str, Any]]]:
    if cfg.provider == "free_claude_code":
        from karius_academic_system.ai.fcc import normalize_fcc_urls

        url = normalize_fcc_urls(cfg.base_url)["chat_url"]
    else:
        url = f"{cfg.base_url or AI_PROVIDERS['openai_compat']['default_base_url']}/chat/completions"
    headers = {"Authorization": f"Bearer {cfg.api_key}"} if cfg.api_key else {}
    conv: List[Dict[str, Any]] = [{"role": "system", "content": cfg.system_prompt}]
    for m in messages:
        role = m.get("role")
        if role in {"user", "assistant"}:
            conv.append({"role": role, "content": str(m.get("content") or "")})

    tools = get_openai_tools_spec()
    trace: List[Dict[str, Any]] = []
    for _ in range(cfg.max_tool_rounds):
        resp = _http_post_json(
            url,
            {
                "model": cfg.model,
                "messages": conv,
                "tools": tools,
                "tool_choice": "auto",
                "temperature": cfg.temperature,
            },
            headers,
        )
        choice = (resp.get("choices") or [{}])[0]
        msg = choice.get("message") or {}
        tool_calls = msg.get("tool_calls") or []
        if not tool_calls:
            return str(msg.get("content") or "(Không có nội dung phản hồi)"), trace
        conv.append(msg)
        for tc in tool_calls:
            fn_info = tc.get("function") or {}
            t_name = str(fn_info.get("name") or "")
            raw_args = fn_info.get("arguments") or "{}"
            try:
                t_args = json.loads(raw_args) if isinstance(raw_args, str) else dict(raw_args)
            except Exception:
                t_args = {}
            out = execute_agent_tool(t_name, t_args, enforce_vault_jail=True)
            trace.append({"tool": t_name, "arguments": t_args, "result": out})
            conv.append(
                {
                    "role": "tool",
                    "tool_call_id": tc.get("id", t_name),
                    "name": t_name,
                    "content": json.dumps(out, ensure_ascii=False),
                }
            )
    return "Đã đạt giới hạn vòng gọi công cụ AI.", trace


def _chat_gemini(cfg: AIConfig, messages: List[Dict[str, Any]]) -> Tuple[str, List[Dict[str, Any]]]:
    if not cfg.api_key:
        raise RuntimeError("Thiếu API Key cho Google Gemini (cấu hình trong tab Trợ Lý AI hoặc biến `KAS_AI_API_KEY`).")
    base = cfg.base_url or AI_PROVIDERS["gemini"]["default_base_url"]
    url = f"{base}/models/{cfg.model}:generateContent"
    contents: List[Dict[str, Any]] = []
    for m in messages:
        role = "model" if m.get("role") == "assistant" else "user"
        contents.append({"role": role, "parts": [{"text": str(m.get("content") or "")}]})

    func_decls = [
        {
            "name": t["name"],
            "description": t["description"],
            "parameters": t["inputSchema"],
        }
        for t in get_agent_tool_schemas()
    ]
    trace: List[Dict[str, Any]] = []
    for _ in range(cfg.max_tool_rounds):
        resp = _http_post_json(
            url,
            {
                "systemInstruction": {"parts": [{"text": cfg.system_prompt}]},
                "contents": contents,
                "tools": [{"functionDeclarations": func_decls}],
                "generationConfig": {"temperature": cfg.temperature},
            },
            headers={"x-goog-api-key": cfg.api_key},
        )
        cand = (resp.get("candidates") or [{}])[0]
        content = cand.get("content") or {}
        parts = content.get("parts") or []
        fcalls = [p["functionCall"] for p in parts if isinstance(p, dict) and "functionCall" in p]
        if not fcalls:
            texts = [str(p.get("text") or "") for p in parts if isinstance(p, dict) and "text" in p]
            return "\n".join(t for t in texts if t).strip() or "(Không có nội dung phản hồi)", trace
        contents.append({"role": "model", "parts": parts})
        resp_parts = []
        for fc in fcalls:
            t_name = str(fc.get("name") or "")
            t_args = fc.get("args") if isinstance(fc.get("args"), dict) else {}
            out = execute_agent_tool(t_name, t_args, enforce_vault_jail=True)
            trace.append({"tool": t_name, "arguments": t_args, "result": out})
            resp_parts.append({"functionResponse": {"name": t_name, "response": {"result": out}}})
        contents.append({"role": "user", "parts": resp_parts})
    return "Đã đạt giới hạn vòng gọi công cụ Gemini.", trace


def _chat_anthropic(cfg: AIConfig, messages: List[Dict[str, Any]]) -> Tuple[str, List[Dict[str, Any]]]:
    if not cfg.api_key:
        raise RuntimeError("Thiếu API Key cho Anthropic Claude (cấu hình trong tab Trợ Lý AI hoặc biến `KAS_AI_API_KEY`).")
    base = cfg.base_url or AI_PROVIDERS["anthropic"]["default_base_url"]
    url = f"{base}/messages"
    headers = {"x-api-key": cfg.api_key, "anthropic-version": "2023-06-01"}
    conv: List[Dict[str, Any]] = [
        {"role": "assistant" if m.get("role") == "assistant" else "user", "content": str(m.get("content") or "")}
        for m in messages
    ]
    tools = [
        {"name": t["name"], "description": t["description"], "input_schema": t["inputSchema"]}
        for t in get_agent_tool_schemas()
    ]
    trace: List[Dict[str, Any]] = []
    for _ in range(cfg.max_tool_rounds):
        resp = _http_post_json(
            url,
            {
                "model": cfg.model,
                "max_tokens": 2048,
                "system": cfg.system_prompt,
                "tools": tools,
                "messages": conv,
                "temperature": cfg.temperature,
            },
            headers,
        )
        blocks = resp.get("content") or []
        tool_uses = [b for b in blocks if isinstance(b, dict) and b.get("type") == "tool_use"]
        if not tool_uses:
            texts = [str(b.get("text") or "") for b in blocks if isinstance(b, dict) and b.get("type") == "text"]
            return "\n".join(t for t in texts if t).strip() or "(Không có nội dung phản hồi)", trace
        conv.append({"role": "assistant", "content": blocks})
        res_blocks = []
        for tu in tool_uses:
            t_name = str(tu.get("name") or "")
            t_args = tu.get("input") if isinstance(tu.get("input"), dict) else {}
            out = execute_agent_tool(t_name, t_args, enforce_vault_jail=True)
            trace.append({"tool": t_name, "arguments": t_args, "result": out})
            res_blocks.append(
                {
                    "type": "tool_result",
                    "tool_use_id": tu.get("id", t_name),
                    "content": json.dumps(out, ensure_ascii=False),
                }
            )
        conv.append({"role": "user", "content": res_blocks})
    return "Đã đạt giới hạn vòng gọi công cụ Claude.", trace


def chat_with_agent(
    message: str,
    *,
    history: Optional[List[Dict[str, Any]]] = None,
    config: Optional[AIConfig] = None,
    conversation_id: Optional[str] = None,
    scope: Optional[Dict[str, Any]] = None,
    persist: bool = False,
    use_rag: bool = True,
) -> Dict[str, Any]:
    """Gửi câu hỏi tới AI Chatbot/Agent (hỗ trợ Hybrid RAG theo phạm vi nguồn, trích dẫn bấm nhảy & lưu hội thoại SQLite)."""
    cfg = config or load_ai_config()
    conv_id = str(conversation_id or "").strip()
    should_persist = bool(persist or conv_id)

    msgs: List[Dict[str, Any]] = []
    if history is not None:
        msgs = list(history)
    elif conv_id:
        try:
            with sc.StorageDB() as db:
                saved = db.get_conversation(conv_id)
                if saved:
                    msgs = [{"role": m["role"], "content": m["content"]} for m in saved.get("messages", [])[-16:]]
                    if not scope and saved.get("scope"):
                        scope = saved["scope"]
        except Exception:
            pass
    msgs.append({"role": "user", "content": message})

    citations: List[Dict[str, Any]] = []
    if cfg.provider == "builtin_offline" or cfg.provider not in AI_PROVIDERS:
        reply, trace, citations = _run_builtin_offline_agent(message, scope=scope)
    else:
        if use_rag:
            citations = _retrieve_rag_citations(message, scope=scope, cfg=cfg)
        eff_cfg = AIConfig(**{**asdict(cfg), "system_prompt": _augment_system_prompt_with_rag(cfg.system_prompt, citations)})
        if cfg.provider in ("openai_compat", "free_claude_code"):
            reply, trace = _chat_openai_compat(eff_cfg, msgs)
        elif cfg.provider == "gemini":
            reply, trace = _chat_gemini(eff_cfg, msgs)
        elif cfg.provider == "anthropic":
            reply, trace = _chat_anthropic(eff_cfg, msgs)
        else:
            reply, trace, citations = _run_builtin_offline_agent(message, scope=scope)

    if should_persist:
        try:
            with sc.StorageDB() as db:
                if not conv_id:
                    created = db.create_conversation(title=message.strip()[:80], scope=scope or {})
                    conv_id = created["conv_id"]
                db.append_conversation_message(conv_id, "user", message, title_if_empty=message.strip()[:80])
                db.append_conversation_message(conv_id, "assistant", reply, citations=citations, tool_calls=trace)
        except Exception:
            pass

    return {
        "ok": True,
        "provider": cfg.provider,
        "model": cfg.model,
        "conversation_id": conv_id,
        "scope": scope or {},
        "reply": reply,
        "citations": citations,
        "tool_calls": trace,
    }


def _sse_frame(event: str, data: Any) -> bytes:
    payload = json.dumps(data, ensure_ascii=False)
    return f"event: {event}\ndata: {payload}\n\n".encode("utf-8")


def stream_chat_with_agent(
    message: str,
    *,
    history: Optional[List[Dict[str, Any]]] = None,
    config: Optional[AIConfig] = None,
    conversation_id: Optional[str] = None,
    scope: Optional[Dict[str, Any]] = None,
    persist: bool = True,
    use_rag: bool = True,
) -> Iterator[bytes]:
    """Phát luồng phản hồi AI theo từng token qua SSE (`meta` -> `tool` -> `token`... -> `done`)."""
    res = chat_with_agent(
        message,
        history=history,
        config=config,
        conversation_id=conversation_id,
        scope=scope,
        persist=persist,
        use_rag=use_rag,
    )
    yield _sse_frame(
        "meta",
        {
            "conversation_id": res.get("conversation_id", ""),
            "provider": res.get("provider", ""),
            "model": res.get("model", ""),
            "scope": res.get("scope", {}),
            "citations": res.get("citations", []),
        },
    )
    for tc in res.get("tool_calls") or []:
        yield _sse_frame("tool", {"tool": tc.get("tool", ""), "arguments": tc.get("arguments", {})})
    # Tách theo cụm từ/dòng để hiển thị mượt trên trình duyệt kể cả chế độ ngoại tuyến & stdlib-http
    reply = str(res.get("reply") or "")
    pieces = re.findall(r"\S+\s*|\n+", reply) or [reply]
    buf: List[str] = []
    for piece in pieces:
        buf.append(piece)
        if len(buf) >= 4 or "\n" in piece:
            yield _sse_frame("token", {"text": "".join(buf)})
            buf = []
    if buf:
        yield _sse_frame("token", {"text": "".join(buf)})
    yield _sse_frame("done", res)


def main(argv: Optional[List[str]] = None) -> int:
    import argparse

    ap = argparse.ArgumentParser(description="Trợ lý Chatbot AI, Hybrid RAG & Study Studio tích hợp trong KAS.")
    sub = ap.add_subparsers(dest="sub", required=True)
    sub.add_parser("status", help="Xem cấu hình AI Provider & Hybrid RAG hiện tại")
    p_cfg = sub.add_parser("config", help="Cấu hình nhà cung cấp AI & Embedding")
    p_cfg.add_argument("--provider", choices=list(AI_PROVIDERS))
    p_cfg.add_argument("--model")
    p_cfg.add_argument("--base-url")
    p_cfg.add_argument("--api-key")
    p_cfg.add_argument("--embed-provider", choices=["local_tfidf", "ollama", "openai_compat", "gemini", "model2vec"])
    p_cfg.add_argument("--embed-model")
    p_cfg.add_argument("--embed-base-url")
    p_cfg.add_argument("--clear-key", action="store_true", help="Xóa API key đã lưu")
    p_ask = sub.add_parser("ask", help="Hỏi 1 câu trực tiếp với AI Agent trên kho hiện tại")
    p_ask.add_argument("question", nargs="+")
    sub.add_parser("chat", help="Mở phiên trò chuyện tương tác với KAS AI Agent trong terminal")

    p_ri = sub.add_parser("rag-index", help="Tạo/cập nhật chỉ mục vector embeddings trong SQLite")
    p_ri.add_argument("--provider", default="", help="local_tfidf | ollama | openai_compat | gemini | model2vec")
    p_ri.add_argument("--model", default="")
    p_ri.add_argument("--force", action="store_true")

    p_rs = sub.add_parser("rag-search", help="Tìm kiếm lai Hybrid RAG (BM25 + Vector RRF)")
    p_rs.add_argument("query", nargs="+")
    p_rs.add_argument("--limit", type=int, default=8)
    p_rs.add_argument("--nhanh", "--branch", dest="branch", default="")

    p_rel = sub.add_parser("related", help="Tìm Tài liệu liên quan (See Also) cho một doc_uid hoặc item_id")
    p_rel.add_argument("doc_id")
    p_rel.add_argument("--limit", type=int, default=6)

    p_st = sub.add_parser("study", help="Study Studio 1 chạm (summary | matrix | mindmap | flashcards)")
    p_st.add_argument("kind", choices=["summary", "matrix", "mindmap", "flashcards"])
    p_st.add_argument("--topic", default="")
    p_st.add_argument("--nhanh", "--branch", dest="branch", default="")
    p_st.add_argument("--count", type=int, default=12)
    p_st.add_argument("--format", choices=["md", "json", "csv", "tsv"], default="md")

    p_fcc = sub.add_parser("fcc", help="Kết nối Free Claude Code (FCC) & Antigravity CLI (`fcc-agy`) với KAS")
    fcc_sub = p_fcc.add_subparsers(dest="fcc_action", required=True)
    p_fcc_st = fcc_sub.add_parser("status", help="Kiểm tra máy chủ FCC và danh sách model khả dụng")
    p_fcc_st.add_argument("--url", default="", help="URL máy chủ FCC (mặc định http://127.0.0.1:8082)")
    p_fcc_st.add_argument("--api-key", default="", help="FCC Proxy Bearer Token (nếu bật Proxy Auth)")

    p_fcc_conn = fcc_sub.add_parser("connect", help="Kết nối nhanh FCC vào KAS (`ai_config.json`)")
    p_fcc_conn.add_argument("--url", default="", help="URL máy chủ FCC (mặc định http://127.0.0.1:8082)")
    p_fcc_conn.add_argument("--model", default="", help="Mã model FCC (bỏ trống để tự nhận model đang kích hoạt)")
    p_fcc_conn.add_argument("--api-key", default=None, help="FCC Proxy Bearer Token (tuỳ chọn)")
    p_fcc_conn.add_argument("--clear-key", action="store_true", help="Xóa API key đã lưu")
    p_fcc_conn.add_argument("--no-auto-model", action="store_true", help="Không tự lấy model từ máy chủ FCC")

    p_fcc_mod = fcc_sub.add_parser("models", help="Liệt kê các model đang có trên máy chủ FCC")
    p_fcc_mod.add_argument("--url", default="")
    p_fcc_mod.add_argument("--api-key", default="")

    p_fcc_agy = fcc_sub.add_parser("antigravity", help="In cấu hình hợp nhất Antigravity (`fcc-agy`) + FCC + KAS MCP")
    p_fcc_agy.add_argument("--url", default="", help="URL máy chủ FCC (mặc định http://127.0.0.1:8082)")
    p_fcc_agy.add_argument("--port", type=int, default=8765, help="Cổng HTTP KAS cho chế độ Streamable HTTP MCP")
    p_fcc_agy.add_argument("--transport", choices=["stdio", "http"], default="stdio")
    args = ap.parse_args(argv)

    if args.sub == "fcc":
        from karius_academic_system.ai.fcc import (
            connect_fcc_to_kas,
            generate_antigravity_fcc_bundle,
            probe_fcc_server,
        )

        cfg = load_ai_config()
        eff_url = args.url or (cfg.base_url if cfg.provider == "free_claude_code" else "")
        if args.fcc_action == "status":
            probe = probe_fcc_server(eff_url, api_key=args.api_key or (cfg.api_key if cfg.provider == "free_claude_code" else ""))
            print(
                json.dumps(
                    {
                        "kas_connected_to_fcc": cfg.provider == "free_claude_code",
                        "kas_config": cfg.masked_dict(),
                        "fcc": probe,
                    },
                    ensure_ascii=False,
                    indent=2,
                )
            )
            return 0 if probe.get("ok") else 1
        if args.fcc_action == "models":
            probe = probe_fcc_server(eff_url, api_key=args.api_key or (cfg.api_key if cfg.provider == "free_claude_code" else ""))
            print(json.dumps({"ok": probe.get("ok"), "root_url": probe.get("root_url"), "active_model": probe.get("active_model"), "models": probe.get("models", []), "error": probe.get("error", "")}, ensure_ascii=False, indent=2))
            return 0 if probe.get("ok") else 1
        if args.fcc_action == "connect":
            res = connect_fcc_to_kas(
                args.url,
                model=args.model,
                api_key=args.api_key,
                auto_detect_model=not args.no_auto_model,
                clear_api_key=args.clear_key,
            )
            print(json.dumps(res, ensure_ascii=False, indent=2))
            return 0
        if args.fcc_action == "antigravity":
            bundle = generate_antigravity_fcc_bundle(
                eff_url,
                fcc_token=cfg.api_key if cfg.provider == "free_claude_code" else "",
                kas_http_port=args.port,
                transport=args.transport,
                model=cfg.model if cfg.provider == "free_claude_code" else "",
            )
            print(json.dumps(bundle, ensure_ascii=False, indent=2))
            return 0

    if args.sub == "status":
        cfg = load_ai_config()
        with sc.StorageDB() as db:
            rag_st = db.rag_stats()
        print(
            json.dumps(
                {"config_path": str(ai_config_path()), "config": cfg.masked_dict(), "providers": AI_PROVIDERS, "rag": rag_st},
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0
    if args.sub == "config":
        cfg = load_ai_config()
        if args.provider:
            cfg.provider = args.provider
            if not args.base_url:
                cfg.base_url = AI_PROVIDERS[args.provider]["default_base_url"]
            if not args.model:
                cfg.model = AI_PROVIDERS[args.provider]["default_model"]
        if args.base_url is not None:
            cfg.base_url = args.base_url.rstrip("/")
        if args.model is not None:
            cfg.model = args.model
        if args.embed_provider is not None:
            cfg.embed_provider = args.embed_provider
        if args.embed_model is not None:
            cfg.embed_model = args.embed_model
        if args.embed_base_url is not None:
            cfg.embed_base_url = args.embed_base_url.rstrip("/")
        if args.clear_key:
            cfg.api_key = ""
        elif args.api_key is not None:
            cfg.api_key = args.api_key
        saved = save_ai_config(cfg)
        sc.log(f"Đã lưu cấu hình AI tại {saved}: provider={cfg.provider} | model={cfg.model} | embed={cfg.embed_provider}")
        return 0
    if args.sub == "ask":
        q = " ".join(args.question).strip()
        res = chat_with_agent(q)
        if res["tool_calls"]:
            sc.log(f"[AI Agent đã gọi {len(res['tool_calls'])} công cụ: {', '.join(t['tool'] for t in res['tool_calls'])}]")
        print(res["reply"])
        return 0
    if args.sub == "rag-index":
        from karius_academic_system.ai.rag import index_embeddings

        cfg = load_ai_config()
        res = index_embeddings(
            provider=args.provider or cfg.embed_provider,
            model=args.model or cfg.embed_model,
            base_url=cfg.embed_base_url,
            api_key=cfg.api_key,
            force=args.force,
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0
    if args.sub == "rag-search":
        from karius_academic_system.ai.rag import hybrid_search

        res = hybrid_search(" ".join(args.query), limit=args.limit, branch=args.branch or None)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0
    if args.sub == "related":
        from karius_academic_system.ai.rag import find_related_documents

        res = find_related_documents(args.doc_id, limit=args.limit)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0
    if args.sub == "study":
        from karius_academic_system.ai.study_studio import run_study_studio

        res = run_study_studio(args.kind, topic=args.topic, branch=args.branch or None, count=args.count)
        if args.format == "json":
            print(json.dumps(res, ensure_ascii=False, indent=2))
        elif args.format == "csv" and res.get("csv"):
            print(res["csv"])
        elif args.format == "tsv" and res.get("anki_tsv"):
            print(res["anki_tsv"])
        else:
            print(res.get("markdown") or json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res.get("ok") else 1
    if args.sub == "chat":
        cfg = load_ai_config()
        sc.log(f"=== {APP_NAME} AI Agent ({cfg.provider} / {cfg.model}) — gõ 'exit' để thoát ===")
        hist: List[Dict[str, Any]] = []
        while True:
            try:
                user_in = input("\nBạn > ").strip()
            except (EOFError, KeyboardInterrupt):
                break
            if not user_in or user_in.lower() in {"exit", "quit", "thoat"}:
                break
            res = chat_with_agent(user_in, history=hist, config=cfg)
            if res["tool_calls"]:
                sc.log(f"  [Tools: {', '.join(t['tool'] for t in res['tool_calls'])}]")
            print(f"\nKAS AI > {res['reply']}")
            hist.append({"role": "user", "content": user_in})
            hist.append({"role": "assistant", "content": res["reply"]})
        return 0
    return 0

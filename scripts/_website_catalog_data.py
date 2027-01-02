"""Static catalog metadata, i18n defaults, and CLI command overrides for `export_website_catalog.py`."""

from __future__ import annotations

import re
from typing import Any, Dict, List, Sequence, Tuple

RETIRED_COMMANDS = frozenset(
    {
        "setup",
        "update",
        "uninstall",
        "shell",
        "sh",
        "android",
        "ui",
        "desktop",
        "account",
        "sync",
        "dong-bo",
        "watch",
    }
)

RETIRED_CATEGORY_REMAP: Dict[str, str] = {
    "sync_android": "sync_plugins",
    "ai_mcp": "rag_mcp",
}

REQUIRED_STUDIO_SUBCOMMANDS: Tuple[str, ...] = (
    "web",
    "universal",
)

DEFAULT_ENTRYPOINT_DESCRIPTIONS: Dict[str, Tuple[str, str]] = {
    "kas": (
        "Giao diện dòng lệnh chính của Karius Academic System v{version} ({total_canonical} lệnh chuẩn + {total_aliases} bí danh).",
        "Primary Karius Academic System v{version} CLI ({total_canonical} canonical commands + {total_aliases} aliases).",
    ),
    "kas-mcp": (
        "Điểm vào máy chủ MCP 2026-07-28 thuần Python qua stdio/HTTP cục bộ cho mọi nền tảng AI.",
        "Pure-Python MCP 2026-07-28 stdio and local HTTP server entrypoint for all AI platforms.",
    ),
    "kas-connect": (
        "Trình cài đặt & chẩn đoán kết nối MCP 1 lệnh cho Antigravity, OpenAI Codex, Claude Code/Desktop, Cursor, Gemini CLI và Windsurf.",
        "1-command MCP installer and doctor for Antigravity, OpenAI Codex, Claude Code/Desktop, Cursor, Gemini CLI, and Windsurf.",
    ),
    "kas-studio": (
        "Điểm vào độc lập cho KAS Digitizer Studio (Web/Universal Ingestor, OCR/HTR/Whisper, Deep Video, DOCX/PDF/MD & Second Brain).",
        "Standalone entrypoint for KAS Digitizer Studio (Web/Universal Ingestor, OCR/HTR/Whisper, Deep Video, DOCX/PDF/MD & Second Brain).",
    ),
    "kas-digitizer": (
        "Bí danh điểm vào số hóa tài liệu học thuật trỏ trực tiếp sang KAS Digitizer Studio CLI (`karius_academic_system.studio.cli:main`).",
        "Academic digitization entrypoint aliasing directly to KAS Digitizer Studio CLI (`karius_academic_system.studio.cli:main`).",
    ),
}

DEFAULT_RESOURCE_I18N: Dict[str, Tuple[str, str, str, str]] = {
    "kas://active/mcp-audit": (
        "Nhật ký kiểm toán MCP 2026-07-28",
        "MCP 2026-07-28 Audit Log",
        "Truy xuất các bản ghi kiểm toán lệnh gọi MCP gần nhất từ bảng `mcp_audit_log` trong SQLite.",
        "Retrieve recent immutable MCP tool invocation audit records from SQLite `mcp_audit_log`.",
    ),
    "ui://kas/kg-explorer.html": (
        "Trình khám phá Đồ thị Tri thức (MCP App Chỉ-đọc)",
        "KAS Knowledge Graph Explorer (Read-Only MCP App)",
        "Giao diện sidecar chỉ-đọc (`text/html+mcp`, CSP & WCAG 2.2 AA) duyệt mạng lưới tri thức Second Brain và bộ ba HippoRAG 2.",
        "Read-only interactive sidecar (`text/html+mcp`, strict CSP & WCAG 2.2 AA) exploring the Second Brain Knowledge Graph and HippoRAG 2 triples.",
    ),
    "ui://kas/bilingual-reviewer.html": (
        "Trình đối chiếu Dịch thuật Song ngữ (MCP App Chỉ-đọc)",
        "KAS Bilingual Translation Reviewer (Read-Only MCP App)",
        "Giao diện sidecar chỉ-đọc đối chiếu bản dịch học thuật song ngữ từng đoạn và thuật ngữ khóa AcademicGlossary.",
        "Read-only side-by-side academic bilingual translation and locked AcademicGlossary reviewer sidecar.",
    ),
    "ui://kas/formula-qa.html": (
        "Trình kiểm định Công thức Khoa học (MCP App Chỉ-đọc)",
        "KAS Scientific Formula QA Inspector (Read-Only MCP App)",
        "Giao diện sidecar chỉ-đọc kiểm tra chuyển đổi hai chiều OMML/LaTeX/MathML và kiểm định thứ nguyên đơn vị SI.",
        "Read-only OMML/LaTeX/MathML round-trip fidelity and SI dimensional QA inspector sidecar.",
    ),
    "ui://kas/vault-table.html": (
        "Trình duyệt Bảng Kho Phân diện (MCP App Chỉ-đọc)",
        "KAS Vault Faceted Table Explorer (Read-Only MCP App)",
        "Giao diện sidecar chỉ-đọc duyệt bảng siêu dữ liệu kho SQLite (`schema_v2`) và nguồn gốc lưu trữ FAIR RO-Crate 1.1.",
        "Read-only SQLite faceted vault table (`schema_v2`) and FAIR RO-Crate 1.1 provenance explorer sidecar.",
    ),
}

DEFAULT_RESOURCE_TEMPLATE_I18N: Dict[str, Tuple[str, str, str, str]] = {
    "kas://experience/context?topic={topic}&limit={limit}": (
        "Ngữ cảnh Kinh nghiệm Động (Prompt-Cache & ASI06 Safe)",
        "Dynamic Experience Context (Prompt-Cache & ASI06 Safe)",
        "Tải bài học kinh nghiệm theo chủ đề với thứ tự tiền tố ổn định, lọc Zero-Leak và chặn bản ghi cách ly ASI06.",
        "Load topic-filtered experience lessons with stable prompt-cache prefix ordering, Zero-Leak redaction, and ASI06 quarantine filtering.",
    ),
}

DEFAULT_EXPERIENCE_COMMAND: Dict[str, Any] = {
    "cmd": "experience",
    "aliases": ["kinh-nghiem"],
    "category": "rag_mcp",
    "read_only": False,
    "syntax": "kas experience {init,add,list,get,search,sync,export,drafts,bench-evo} [options]",
    "subcommands": ["init", "add", "list", "get", "search", "sync", "export", "drafts", "bench-evo"],
    "example": 'kas experience search "omml" && kas experience bench-evo',
    "desc_vi": (
        "Kho Kinh nghiệm Tích lũy (Zero-Leak + OWASP ASI06): quản lý bài học Markdown+YAML, nháp phê duyệt (`drafts`), "
        "đồng bộ HLC + Merkle-DAG và kiểm chuẩn `bench-evo` (`Evo-Memory Bench`)."
    ),
    "desc_en": (
        "Accumulated Experience Vault (Zero-Leak + OWASP ASI06): manage Markdown+YAML lessons, draft approvals (`drafts`), "
        "HLC + Merkle-DAG multi-device sync, and `bench-evo` (`Evo-Memory Bench`) evaluation."
    ),
}

DEFAULT_PROMPT_I18N: Dict[str, Tuple[str, str]] = {
    "kas_study": (
        "Tạo bộ học liệu có nguồn dẫn (tóm tắt, bảng so sánh, sơ đồ khái niệm, thẻ ôn tập) cho chủ đề học thuật trong kho.",
        "Generate cited study materials (summary, comparison matrix, concept map, flashcards) for a vault topic.",
    ),
}

MCP_POLICY_NOTE: Dict[str, Any] = {
    "default_policy": "read_only",
    "opt_in_policies": ["scoped_write", "full_local"],
    "desc_vi": (
        "Mặc định bảo mật 3 lớp là `KAS_MCP_POLICY=read_only` (chỉ đọc an toàn). "
        "Chỉ chuyển sang `scoped_write` hoặc `full_local` khi người dùng chủ động bật quyền ghi cục bộ."
    ),
    "desc_en": (
        "The 3-layer security default is `KAS_MCP_POLICY=read_only` (safe read-only mode). "
        "Switch to `scoped_write` or `full_local` only when explicitly opting into local write tools."
    ),
}

# Declarative overrides guaranteed to match the real Python argparse parsers 1:1.
STATIC_COMMAND_OVERRIDES: Dict[str, Dict[str, Any]] = {
    "connect": {
        "subcommands": ["install", "status", "doctor", "uninstall", "config"],
        "syntax": (
            "kas connect {install,status,doctor,uninstall,config|print} "
            "[--platform antigravity|codex|claude-code|claude-desktop|cursor|gemini-cli|windsurf|all] [--all-installed]"
        ),
        "example": "kas connect install --platform all && kas connect doctor",
    },
    "vault": {
        "ensure_subcommands": ("init", "import-zotero", "sync-merkle", "export-archive"),
        "syntax_template": "kas vault {{{subs}}} [options]",
        "desc_vi": (
            "Quản lý đa kho dữ liệu SQLite WAL (`schema_v2`, nâng cấp không mất dữ liệu `v1.x -> v2.0`), "
            "cầu nối Zotero 7 (`import-zotero`), đồng bộ đa thiết bị HLC + Merkle-DAG (`sync-merkle`) và xuất gói lưu trữ FAIR RO-Crate 1.1 (`export-archive --format ro-crate`)."
        ),
        "desc_en": (
            "Manage multiple SQLite WAL storage vaults (`schema_v2` with lossless `v1.x -> v2.0` auto-upgrade), "
            "Zotero 7 read-only bridge (`import-zotero`), HLC + Merkle-DAG multi-device sync (`sync-merkle`), and FAIR RO-Crate 1.1 archival exit (`export-archive --format ro-crate`)."
        ),
    },
    "duyet": {
        "subcommands": [],
        "syntax": "kas duyet [path] [--sort name|size|modified|type] [--desc] [--loc/--filter <q>] [--json]",
        "example": 'kas duyet "[01] HỌC THUẬT" --sort size --desc',
    },
    "db": {
        "subcommands": ["sync", "stats", "search", "index-content", "maintain", "snapshot", "restore"],
        "syntax": (
            "kas db {sync,stats,search,index-content,maintain,snapshot,restore} "
            "[--nhanh <branch>] [--gioi-han 30] [--noi-dung] [--tat-ca-kho] [--vacuum]"
        ),
    },
    "chuan-hoa": {
        "subcommands": [],
        "syntax": (
            'kas chuan-hoa [--text "<str>" [--json] | '
            "<input> -o <output> [--mode auto|ocr|htr|asr|generic] [--format auto|md|docx|pdf] [--remove-fillers]]"
        ),
        "example": 'kas chuan-hoa --text "H2O ở 25 °C" --json && kas chuan-hoa ./ocr_raw.md -o ./clean.md',
        "desc_vi": (
            "Chuẩn hóa Unicode NFC an toàn công thức khoa học/SI (`--text`) hoặc chuẩn hóa tệp tài liệu OCR/HTR/ASR "
            "qua bộ máy Digitizer Studio (`normalize`)."
        ),
        "desc_en": (
            "NFC-safe scientific/SI text normalization (`--text`) or OCR/HTR/ASR document normalization via "
            "Digitizer Studio (`normalize`)."
        ),
    },
    "rules": {
        "subcommands": ["show", "presets", "apply-preset", "set", "test", "catalog-profiles", "export", "import", "reset"],
        "syntax": "kas rules {show,presets,apply-preset,set,test,catalog-profiles,export,import,reset} [options]",
        "example": 'kas rules test "giao trinh_toan_cao_cap_FINAL (1).PDF" --preset academic_v6',
    },
    "danh-muc": {
        "category": "second_brain_files",
        "subcommands": ["list", "create", "add", "remove", "sync-links"],
        "syntax": "kas danh-muc {list,create,add,remove,sync-links} [options]",
        "example": 'kas danh-muc list --json && kas danh-muc create "Triết học" --desc "Tài liệu nền tảng"',
        "desc_vi": (
            "Quản lý bộ sưu tập ảo (Virtual Collections) trong SQLite và đồng bộ cạnh `part_of` "
            "vào đồ thị tri thức `knowledge_links`."
        ),
        "desc_en": (
            "Manage SQLite Virtual Collections and synchronize `part_of` edges into the "
            "`knowledge_links` Knowledge Graph table."
        ),
    },
    "danh-muc-chuan": {
        "subcommands": [],
        "syntax": (
            "kas danh-muc-chuan [--profile academic_v7|iso_archival_v8|johnny_decimal_v8|bilingual_academic_v8|posix_flat_v8] "
            "[--nhanh <branch>] [--toi-da 40] [--json]"
        ),
        "example": "kas danh-muc-chuan --profile iso_archival_v8 --json",
        "desc_vi": "Lệnh rút gọn của `kas dat-ten danh-muc` để lập kế hoạch phân loại & chuẩn hóa tên danh mục V8.",
        "desc_en": "Shorthand for `kas dat-ten danh-muc` to generate V8 catalog taxonomy and naming plans.",
    },
    "file": {
        "subcommands": ["open", "create", "write", "search", "replace", "diff", "format", "history", "restore", "convert"],
        "syntax": "kas file {open,create,write,search,replace,diff,format,history,restore,convert} <path> [options]",
        "example": 'kas file open "GhiChu/tong-hop.md" && kas file history "GhiChu/tong-hop.md"',
        "desc_vi": (
            "KAS File Studio: mở/đọc, tạo mới, ghi nguyên tử, tìm/thay thế Regex, Diff, kiểm cú pháp/định dạng, "
            "xem lịch sử phiên bản (`history`), khôi phục snapshot và chuyển đổi đa định dạng."
        ),
        "desc_en": (
            "KAS File Studio: open/read, create, atomic write, Regex search/replace, unified diff, syntax validate/format, "
            "snapshot version history (`history`), restore, and multi-format conversion."
        ),
    },
    "dat-ten": {
        "subcommands": ["chuan", "thu", "danh-muc", "lo"],
        "syntax": "kas dat-ten {chuan,thu,danh-muc,lo} [options]",
        "example": 'kas dat-ten thu "giao_trinh_triet_hoc_vnu.pdf" && kas dat-ten chuan --json',
        "desc_vi": (
            "Pipeline Đặt tên AI 6 tầng & Chuẩn Danh mục V8: xem cấu hình chuẩn (`chuan`), thử tên tệp/thư mục (`thu`), "
            "lập kế hoạch danh mục (`danh-muc`) và xử lý theo lô an toàn (`lo`)."
        ),
        "desc_en": (
            "6-tier AI Naming & V8 Catalog Taxonomy Pipeline: inspect active standards (`chuan`), preview single targets (`thu`), "
            "plan catalog taxonomy (`danh-muc`), and run safe batch renames (`lo`)."
        ),
    },
    "mcp": {
        "subcommands": ["serve", "config", "install", "uninstall", "status", "doctor", "tools", "templates", "audit", "security"],
        "syntax": (
            "kas mcp {serve,config,install,uninstall,status,doctor,tools,templates,audit,security} "
            "[--client generic|antigravity|antigravity-http|claude|cursor|http] "
            "[--policy read_only|scoped_write|full_local] [--progressive] [--port 8765]"
        ),
        "desc_vi": (
            "Máy chủ MCP 2026-07-28 (stdio + Loopback HTTP `/mcp` + tùy chọn OAuth 2.1 + PKCE `S256` / RFC 9728 / RFC 8707 Team Gateway), "
            "4 MCP Apps Sidecars chỉ-đọc (`ui://kas/*`), Sampling/Elicitation/Progressive và phòng thủ 3 lớp không đường tắt."
        ),
        "desc_en": (
            "MCP 2026-07-28 server (stdio + loopback HTTP `/mcp` + opt-in OAuth 2.1 + PKCE `S256` / RFC 9728 / RFC 8707 Team Gateway), "
            "4 read-only MCP Apps sidecars (`ui://kas/*`), Sampling/Elicitation/Progressive disclosure, and zero-bypass 3-layer defense."
        ),
    },
    "brain": {
        "subcommands": ["stats", "graph", "daily", "rebuild", "systematize", "extract-triples", "sync-obsidian"],
        "syntax": "kas brain {stats,graph,daily,rebuild,systematize,extract-triples,sync-obsidian} [options]",
        "example": "kas brain stats && kas brain extract-triples && kas brain sync-obsidian --dry-run",
        "desc_vi": (
            "Hệ sinh thái Second Brain & HippoRAG 2: mạng lưới tri thức [[Wikilinks]], trích xuất bộ ba thực thể "
            "(`extract-triples`), GraphRAG 2-hop + MaxSim reranker, Dataview, đồng bộ 2 chiều Obsidian `.base`/`.canvas` (`sync-obsidian`)."
        ),
        "desc_en": (
            "Second Brain & HippoRAG 2 engine: [[Wikilinks]] Knowledge Graph, academic triple extraction (`extract-triples`), "
            "2-hop GraphRAG + MaxSim reranker, Dataview, and bidirectional Obsidian `.base`/`.canvas` sync (`sync-obsidian`)."
        ),
    },
    "experience": {
        "subcommands": ["init", "add", "list", "get", "search", "sync", "export", "drafts", "bench-evo"],
        "syntax": "kas experience {init,add,list,get,search,sync,export,drafts,bench-evo} [options]",
        "desc_vi": DEFAULT_EXPERIENCE_COMMAND["desc_vi"],
        "desc_en": DEFAULT_EXPERIENCE_COMMAND["desc_en"],
    },
    "plugins": {
        "subcommands": ["list", "reload", "enable", "disable", "scaffold", "doctor", "install"],
        "syntax": "kas plugins {list,reload,enable,disable,scaffold,doctor,install} [name]",
        "desc_vi": (
            "Quản lý hệ sinh thái Plugin API v2.2 (9 hooks gồm `register_mcp_apps` chỉ-đọc `ui://...`): "
            "liệt kê, bật/tắt, tạo khung SDK (`scaffold`), cài plugin nội bộ (`install`) và chẩn đoán (`doctor`)."
        ),
        "desc_en": (
            "Manage Plugin API v2.2 ecosystem (9 fault-isolated hooks including read-only `register_mcp_apps` for `ui://...`): "
            "list, enable/disable, scaffold SDK plugins, install local plugins (`install`), and run `doctor`."
        ),
    },
    "settings": {
        "subcommands": ["show", "set", "reset", "check-update", "db-snapshot", "db-restore"],
        "syntax": "kas settings {show,set,reset,check-update,db-snapshot,db-restore} [options]",
        "example": "kas settings show --json && kas settings set theme light",
    },
    "doctor": {
        "subcommands": ["db-snapshot", "db-restore"],
        "syntax": "kas doctor [db-snapshot|db-restore] [--json]",
        "example": "kas doctor --json",
    },
}


def clean_retired_prose(text: str, version: str) -> str:
    cleaned = text
    cleaned = re.sub(r"PC\s*(?:↔|<->)\s*Android\s+Wi-Fi\s+LAN", "Local <-> Cloud & LAN", cleaned)
    cleaned = re.sub(r"\bAndroid\s+Wi-Fi\s+LAN\b", "LAN", cleaned)
    cleaned = re.sub(r"\(v(?:2\.0\.0|3\.0\.0)\)", f"(v{version})", cleaned)
    return cleaned


def _ensure_subcommands(item: Dict[str, Any], required: Sequence[str]) -> List[str]:
    subs = list(item.get("subcommands") or [])
    for name in required:
        if name not in subs:
            subs.append(name)
    item["subcommands"] = subs
    return subs


def _apply_studio_or_sohoa_override(item: Dict[str, Any], cmd_name: str, studio_subcommands: Sequence[str]) -> None:
    joined = ",".join(studio_subcommands)
    item["subcommands"] = list(studio_subcommands)
    item["syntax"] = f"kas {cmd_name} {{{joined}}} <input> [options]"
    if cmd_name == "so-hoa":
        item["example"] = "kas so-hoa pipeline ./sach_scan.pdf --out-dir ./outputs --formats docx,md"
        item["desc_vi"] = (
            "Bí danh tiếng Việt gọi trực tiếp KAS Digitizer Studio (`kas studio`): OCR/HTR/ASR, "
            "Web/Universal Ingestor, công thức OMML v2 + SI, dịch IR kèm Translation Memory và xuất 16+ định dạng."
        )
        item["desc_en"] = (
            "Vietnamese alias dispatching directly to KAS Digitizer Studio (`kas studio`): OCR/HTR/ASR, "
            "Web/Universal Ingestor, OMML v2 + SI formulas, IR translation with Translation Memory, and 16+ export formats."
        )
    else:
        item["desc_vi"] = (
            "KAS Digitizer Studio: Web/HTML/RSS/Atom & Playwright W2 (`web`), bộ nạp đa nguồn (`universal`), "
            "OCR/VLM/HTR/Whisper & khớp slide, OMML v2 + SI, dịch IR kèm Translation Memory (`translate --use-tm`), "
            "dự án Batch/Book và xuất bản 16+ định dạng chuẩn hóa."
        )
        item["desc_en"] = (
            "KAS Digitizer Studio: Web/HTML/RSS/Atom & Tier W2 Playwright (`web`), universal ingestor (`universal`), "
            "OCR/VLM/HTR/Whisper & slide alignment, OMML v2 + SI checks, IR translation with Translation Memory (`translate --use-tm`), "
            "Batch/Book checkpoints, and 16+ canonical output formats."
        )


def apply_command_overrides(item: Dict[str, Any], studio_subcommands: Sequence[str], version: str = "") -> None:
    """Apply canonical parser-verified overrides to a CLI command catalog entry."""
    cmd_name = str(item.get("cmd") or "")
    if cmd_name in {"studio", "so-hoa"}:
        _apply_studio_or_sohoa_override(item, cmd_name, studio_subcommands)
        return
    if cmd_name == "version" and version:
        item["desc_vi"] = f"Hiển thị phiên bản KAS hiện hành (v{version}), kho đang kích hoạt, thư mục dữ liệu và backend kết nối."
        item["desc_en"] = f"Print the installed KAS version (v{version}), active vault, data directory, and active storage backend."
        return
    spec = STATIC_COMMAND_OVERRIDES.get(cmd_name)
    if not spec:
        return
    if "ensure_subcommands" in spec:
        subs = _ensure_subcommands(item, spec["ensure_subcommands"])
        if "syntax_template" in spec:
            item["syntax"] = str(spec["syntax_template"]).format(subs=",".join(subs))
    for field in ("category", "subcommands", "syntax", "example", "desc_vi", "desc_en"):
        if field in spec:
            val = spec[field]
            item[field] = list(val) if isinstance(val, list) else val


def sync_categories(existing_categories: Sequence[Dict[str, Any]]) -> List[Dict[str, str]]:
    """Normalize category ids/labels while removing retired sync_android identifiers."""
    out: List[Dict[str, str]] = []
    seen: set[str] = set()
    labels_override = {
        "sync_plugins": ("Đồng Bộ, GitHub & Plugin Mở Rộng", "Sync, GitHub & Optional Plugins"),
        "second_brain_files": ("Second Brain & File Studio", "Second Brain & File Studio"),
        "system_plugins": ("Hệ Thống, Chẩn Đoán & Plugin", "System, Diagnostics & Plugins"),
    }
    for cat in existing_categories:
        raw_cid = str(cat.get("id") or "")
        if not raw_cid:
            continue
        cid = "sync_plugins" if raw_cid == "sync_android" else raw_cid
        if cid in seen:
            continue
        seen.add(cid)
        label_vi, label_en = labels_override.get(cid, (str(cat.get("label_vi") or cid), str(cat.get("label_en") or cid)))
        out.append({"id": cid, "label_vi": label_vi, "label_en": label_en})
    return out


def sync_entrypoints(
    scripts_map: Dict[str, str],
    existing_eps: Sequence[Any],
    *,
    version: str,
    total_canonical: int,
    total_aliases: int,
) -> List[Dict[str, str]]:
    """Build synchronized `[project.scripts]` entrypoint descriptions."""
    by_name = {str(e["name"]): e for e in existing_eps if isinstance(e, dict) and e.get("name")}
    fmt_kw = {"version": version, "total_canonical": total_canonical, "total_aliases": total_aliases}
    synced: List[Dict[str, str]] = []
    for ep_name, ep_target in scripts_map.items():
        prev = by_name.get(ep_name, {})
        default_vi, default_en = DEFAULT_ENTRYPOINT_DESCRIPTIONS.get(
            ep_name,
            (
                f"Điểm vào CLI `{ep_name}` của Karius Academic System v{{version}}.",
                f"CLI entrypoint `{ep_name}` for Karius Academic System v{{version}}.",
            ),
        )
        if ep_name in {"kas", "kas-digitizer", "kas-studio"}:
            desc_vi, desc_en = default_vi.format(**fmt_kw), default_en.format(**fmt_kw)
        else:
            desc_vi = str(prev.get("desc_vi") or default_vi.format(**fmt_kw))
            desc_en = str(prev.get("desc_en") or default_en.format(**fmt_kw))
        synced.append({"name": ep_name, "target": ep_target, "desc_vi": desc_vi, "desc_en": desc_en})
    return synced


def sync_transports(existing_transports: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Normalize MCP stdio and CLI connect transport commands."""
    updated: List[Dict[str, Any]] = [dict(e) if isinstance(e, dict) else e for e in existing_transports]
    for entry in updated:
        if not isinstance(entry, dict):
            continue
        tid = str(entry.get("id") or "")
        if tid == "stdio":
            entry["command"] = "python3 python_mcp_hub/server.py serve --stdio --policy read_only"
        elif tid == "cli-connect":
            entry["command"] = "python3 python_mcp_hub/connect.py install --platform all"
    return updated


def sync_single_client_config(cfg_entry: Dict[str, Any]) -> None:
    """Enforce `serve --stdio --policy read_only` and `KAS_MCP_POLICY=read_only` on a client entry."""
    if isinstance(cfg_entry.get("config"), dict):
        servers = cfg_entry["config"].get("mcpServers")
        kas_srv = servers.get("karius-academic-system") if isinstance(servers, dict) else None
        if isinstance(kas_srv, dict):
            if isinstance(kas_srv.get("args"), list) and kas_srv["args"]:
                kas_srv["args"] = [str(kas_srv["args"][0]), "serve", "--stdio", "--policy", "read_only"]
            if isinstance(kas_srv.get("env"), dict):
                kas_srv["env"]["KAS_MCP_POLICY"] = "read_only"
    if isinstance(cfg_entry.get("raw"), str):
        raw_toml = re.sub(
            r'args\s*=\s*\[[^\]]*server\.py[^\]]*\]',
            'args = ["python_mcp_hub/server.py", "serve", "--stdio", "--policy", "read_only"]',
            cfg_entry["raw"],
        )
        cfg_entry["raw"] = re.sub(
            r'KAS_MCP_POLICY\s*=\s*"[^"]*"[^\n]*',
            'KAS_MCP_POLICY = "read_only"  # default read_only; set "full_local" only for opt-in writes',
            raw_toml,
        )



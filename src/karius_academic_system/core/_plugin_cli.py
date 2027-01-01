"""Plugin directory, diagnostics, local editable install, scaffold, and CLI helpers for `core.plugins` (L1)."""

from __future__ import annotations

import argparse
import importlib.metadata
import importlib.util
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

PLUGIN_ENTRYPOINT_GROUP = "kas.plugins"
PLUGIN_API_SPEC = "2.2"
_SAFE_SLUG_RE = re.compile(r"[^a-z0-9_-]+")
_CAPABILITY_HOOKS: Tuple[Tuple[str, str], ...] = (
    ("file_parsers", "register_file_parsers"),
    ("smart_rules", "register_smart_rules"),
    ("mcp_tools", "register_mcp_tools"),
    ("backends", "register_backends"),
    ("ingestors", "register_ingestors"),
    ("rag_rerankers", "register_rag_rerankers"),
    ("translators", "register_translators"),
    ("visual_renderers", "register_visual_renderers"),
    ("mcp_apps", "register_mcp_apps"),
)


def plugins_dir() -> Path:
    env_cfg = os.environ.get("KAS_CONFIG_DIR")
    cfg_dir = Path(env_cfg).expanduser() if env_cfg else (Path.home() / ".config" / "kas")
    d = cfg_dir / "plugins"
    d.mkdir(parents=True, exist_ok=True)
    return d


def plugins_state_path() -> Path:
    env_cfg = os.environ.get("KAS_CONFIG_DIR")
    cfg_dir = Path(env_cfg).expanduser() if env_cfg else (Path.home() / ".config" / "kas")
    cfg_dir.mkdir(parents=True, exist_ok=True)
    return cfg_dir / "plugins_state.json"


def _load_disabled_set() -> Set[str]:
    p = plugins_state_path()
    if not p.is_file():
        return set()
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        raw = data.get("disabled") if isinstance(data, dict) else []
        return {str(x).strip() for x in (raw or []) if str(x).strip()}
    except Exception:
        return set()


def _save_disabled_set(disabled: Set[str]) -> None:
    p = plugins_state_path()
    p.write_text(json.dumps({"disabled": sorted(disabled)}, ensure_ascii=False, indent=2), encoding="utf-8")


def default_repo_plugins_dir() -> Path:
    return Path(__file__).resolve().parents[3] / "plugins"


def _discover_repo_plugin_packages(repo_plugins_dir: Optional[Path] = None) -> List[Dict[str, Any]]:
    base = Path(repo_plugins_dir).expanduser() if repo_plugins_dir is not None else default_repo_plugins_dir()
    if not base.is_dir():
        return []
    packages: List[Dict[str, Any]] = []
    for child in sorted(base.iterdir(), key=lambda p: p.name.lower()):
        if not child.is_dir() or not (child / "pyproject.toml").is_file():
            continue
        pkg_name = child.name
        short_name = pkg_name[len("kas-plugin-") :] if pkg_name.startswith("kas-plugin-") else pkg_name
        mod_name = pkg_name.replace("-", "_")
        installed_via_dist, installed_version = False, ""
        try:
            dist = importlib.metadata.distribution(pkg_name)
            installed_via_dist, installed_version = True, str(dist.version)
        except importlib.metadata.PackageNotFoundError:
            pass
        packages.append({
            "name": pkg_name,
            "short_name": short_name,
            "module": mod_name,
            "path": str(child),
            "installed": installed_via_dist,
            "installed_version": installed_version,
            "importable": importlib.util.find_spec(mod_name) is not None,
            "install_command": f"kas plugins install {short_name}",
        })
    return packages


def doctor_plugins_impl(
    reg: Any,
    *,
    repo_plugins_dir: Optional[Path] = None,
    plugin_api_spec: str = PLUGIN_API_SPEC,
    hooks_count: int = len(_CAPABILITY_HOOKS),
) -> Dict[str, Any]:
    """Chẩn đoán toàn diện Hệ sinh thái Plugin KAS."""
    discovered = reg.discover(force=True)
    by_src: Dict[str, List[Dict[str, Any]]] = {"entry_point": [], "local_dir": [], "programmatic": []}
    issues: List[Dict[str, Any]] = []
    for rec in discovered:
        src = str(rec.get("source") or "")
        by_src[src if src in by_src else "programmatic"].append(rec)
        if not rec.get("loaded"):
            issues.append({
                "plugin": rec.get("name"),
                "source": src,
                "location": rec.get("location", ""),
                "error": rec.get("error", "Unknown load failure"),
            })
    active_capabilities = {
        "file_parsers": sorted(reg.collect_file_parsers().keys()),
        "smart_rules_count": len(reg.collect_smart_rules()),
        "mcp_tools": sorted(str(t["name"]) for t in reg.collect_mcp_tools()),
        "backends": sorted(reg.collect_backends().keys()),
        "ingestors": sorted(reg.get_ingestors().keys()),
        "rag_rerankers": sorted(reg.get_rag_rerankers().keys()),
        "translators": sorted(reg.get_translators().keys()),
        "visual_renderers": sorted(reg.get_visual_renderers().keys()),
    }
    return {
        "ok": len(issues) == 0,
        "plugin_api_version": 2,
        "plugin_api_spec": plugin_api_spec,
        "hooks_count": hooks_count,
        "entrypoint_group": PLUGIN_ENTRYPOINT_GROUP,
        "plugins_dir": str(plugins_dir()),
        "discovered_count": len(discovered),
        "healthy_count": sum(1 for r in discovered if r.get("loaded")),
        "broken_count": len(issues),
        "entry_points": by_src["entry_point"],
        "local_plugins": by_src["local_dir"],
        "programmatic_plugins": by_src["programmatic"],
        "active_capabilities": active_capabilities,
        "repo_plugins_dir": str(Path(repo_plugins_dir).expanduser() if repo_plugins_dir is not None else default_repo_plugins_dir()),
        "available_repo_plugins": _discover_repo_plugin_packages(repo_plugins_dir=repo_plugins_dir),
        "issues": issues,
    }


def install_local_plugin_impl(
    name: str,
    reg: Any,
    *,
    repo_plugins_dir: Optional[Path] = None,
    dry_run: bool = False,
    timeout: float = 180.0,
) -> Dict[str, Any]:
    """Định vị và cài đặt plugin nội bộ trong `plugins/kas-plugin-<name>` bằng `pip install -e`."""
    raw = str(name or "").strip()
    if not raw or any(sep in raw for sep in ("/", "\\", "..")) or raw.startswith("."):
        return {"ok": False, "error": f"Tên plugin không hợp lệ: `{name}`."}
    base = (Path(repo_plugins_dir).expanduser() if repo_plugins_dir is not None else default_repo_plugins_dir()).resolve()
    if not base.is_dir():
        return {"ok": False, "error": f"Không tìm thấy thư mục plugins kho nguồn: `{base}`."}
    candidates = [base / raw, base / raw[len("kas-plugin-") :]] if raw.startswith("kas-plugin-") else [base / f"kas-plugin-{raw}", base / raw]
    target: Optional[Path] = None
    for cand in candidates:
        resolved = cand.resolve()
        try:
            resolved.relative_to(base)
        except ValueError:
            continue
        if resolved.is_dir() and (resolved / "pyproject.toml").is_file():
            target = resolved
            break
    if target is None:
        available = [p["short_name"] for p in _discover_repo_plugin_packages(repo_plugins_dir=base)]
        return {"ok": False, "error": f"Không tìm thấy gói plugin `{raw}` trong `{base}`. Khả dụng: {', '.join(available) or '(trống)'}.", "available": available}
    cmd = [sys.executable, "-m", "pip", "install", "-e", str(target)]
    if dry_run:
        return {"ok": True, "dry_run": True, "plugin": target.name, "path": str(target), "command": cmd}
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)
    if proc.returncode != 0:
        return {"ok": False, "dry_run": False, "plugin": target.name, "path": str(target), "command": cmd, "returncode": proc.returncode, "stdout": proc.stdout[-2000:], "stderr": proc.stderr[-2000:]}
    return {"ok": True, "dry_run": False, "plugin": target.name, "path": str(target), "command": cmd, "returncode": 0, "discovered_count": len(reg.discover(force=True))}


def scaffold_plugin(name: str, target_dir: Optional[Path] = None) -> Path:
    slug = _SAFE_SLUG_RE.sub("_", (name or "my_plugin").strip().lower()).strip("_") or "my_plugin"
    out_dir = Path(target_dir).expanduser() if target_dir else plugins_dir()
    out_dir.mkdir(parents=True, exist_ok=True)
    out_file = out_dir / f"{slug}.py"
    code = f'''"""Plugin KAS tùy chỉnh: {slug}."""

from __future__ import annotations

from typing import Any, Dict, List

from karius_academic_system.core.plugins import KasPlugin


class CustomKasPlugin(KasPlugin):
    name = "{slug}"
    version = "0.1.0"
    description = "Plugin mở rộng KAS tạo tự động bằng `kas plugins scaffold`."
    author = "KAS User"

    def register_mcp_tools(self) -> List[Dict[str, Any]]:
        return [
            {{
                "name": "plugin_{slug}_ping",
                "description": "Kiểm tra kết nối từ plugin {slug}.",
                "inputSchema": {{"type": "object", "properties": {{}}, "additionalProperties": False}},
                "annotations": {{"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False}},
                "handler": lambda args: {{"ok": True, "plugin": "{slug}", "pong": True}},
            }}
        ]


PLUGIN = CustomKasPlugin()
'''
    out_file.write_text(code, encoding="utf-8")
    return out_file


def run_plugins_cli(
    argv: Optional[List[str]],
    *,
    registry_getter: Callable[[], Any],
    doctor_fn: Callable[..., Dict[str, Any]],
    install_fn: Callable[..., Dict[str, Any]],
) -> int:
    ap = argparse.ArgumentParser(prog="kas plugins", description="Quản lý Hệ sinh thái Plugin KAS (`kas.plugins`).")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list", help="Liệt kê toàn bộ plugin đã khám phá")
    sub.add_parser("reload", help="Quét lại entry_points & thư mục ~/.config/kas/plugins/")
    sub.add_parser("enable", help="Bật một plugin").add_argument("name")
    sub.add_parser("disable", help="Tắt một plugin").add_argument("name")
    sub.add_parser("scaffold", help="Tạo nhanh tệp khung plugin mẫu").add_argument("name")
    p_doc = sub.add_parser("doctor", help="Chẩn đoán toàn diện hệ sinh thái Plugin v2.2")
    p_doc.add_argument("--plugins-dir", default="")
    p_inst = sub.add_parser("install", help="Cài đặt editable một plugin nội bộ từ `plugins/kas-plugin-<name>`")
    p_inst.add_argument("name")
    p_inst.add_argument("--dry-run", action="store_true")
    p_inst.add_argument("--plugins-dir", default="")

    args = ap.parse_args(argv)
    reg = registry_getter()
    if args.cmd == "list":
        print(json.dumps({"plugins_dir": str(plugins_dir()), "plugins": reg.list_plugins()}, ensure_ascii=False, indent=2))
        return 0
    if args.cmd == "reload":
        items = reg.discover(force=True)
        print(json.dumps({"ok": True, "count": len(items), "plugins": items}, ensure_ascii=False, indent=2))
        return 0
    if args.cmd in {"enable", "disable"}:
        res = reg.set_enabled(args.name, args.cmd == "enable")
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res.get("ok") else 1
    if args.cmd == "scaffold":
        print(json.dumps({"ok": True, "path": str(scaffold_plugin(args.name))}, ensure_ascii=False, indent=2))
        return 0
    if args.cmd == "doctor":
        rep = doctor_fn(registry=reg, repo_plugins_dir=Path(args.plugins_dir) if args.plugins_dir else None)
        print(json.dumps(rep, ensure_ascii=False, indent=2))
        return 0 if rep.get("ok") else 1
    if args.cmd == "install":
        res = install_fn(args.name, repo_plugins_dir=Path(args.plugins_dir) if args.plugins_dir else None, dry_run=bool(args.dry_run))
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res.get("ok") else 1
    return 0

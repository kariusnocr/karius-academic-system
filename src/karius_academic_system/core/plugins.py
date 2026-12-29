"""Hệ sinh thái Plugin chuẩn `importlib.metadata.entry_points(group="kas.plugins")` — KAS Plugin API v2.1 (8 hooks).

8 điểm nối chuẩn (Plugin API v2.1):
1. File Parsers (`register_file_parsers`)
2. Smart Rules (`register_smart_rules`)
3. MCP 2026-07-28 Tools (`register_mcp_tools`)
4. Storage Backends (`register_backends`)
5. Custom Ingestors (`register_ingestors`)
6. Hybrid RAG v2 Rerankers (`register_rag_rerankers`)
7. Translators (`register_translators`)
8. Academic Visual Renderers (`register_visual_renderers`)
"""

from __future__ import annotations

import argparse
import contextlib
import importlib.metadata
import importlib.util
import json
import os
import re
import subprocess
import sys
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

PLUGIN_ENTRYPOINT_GROUP = "kas.plugins"
PLUGIN_API_SPEC = "2.1"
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
)


class KasPlugin:
    """Lớp cơ sở chuẩn cho mọi Plugin mở rộng Karius Academic System (KAS Plugin API v2.1)."""

    name: str = "unnamed-plugin"
    version: str = "0.1.0"
    description: str = ""
    author: str = ""

    def register_file_parsers(self) -> Dict[str, Callable[[Path], str]]:
        """Trả về ánh xạ `{'.ext': parser_fn(path) -> str}` cho định dạng tệp tùy chỉnh."""
        return {}

    def register_smart_rules(self) -> List[Dict[str, Any]]:
        """Trả về danh sách quy tắc bổ sung cho Smart Automation Rules Engine."""
        return []

    def register_mcp_tools(self) -> List[Dict[str, Any]]:
        """Trả về danh sách công cụ bổ sung cho MCP 2026-07-28."""
        return []

    def register_backends(self) -> Dict[str, Callable[..., Any]]:
        """Trả về ánh xạ `{backend_kind: factory_fn}` cho kho lưu trữ tùy chỉnh."""
        return {}

    def register_ingestors(self) -> Dict[str, Callable[..., Any]]:
        """Trả về ánh xạ `{source_kind: ingestor_fn}` cho nguồn nạp tùy chỉnh."""
        return {}

    def register_rag_rerankers(self) -> Dict[str, Callable[..., Any]]:
        """Trả về ánh xạ `{reranker_name: reranker_fn}` cho bộ xếp hạng lại Hybrid RAG v2."""
        return {}

    def register_translators(self) -> Dict[str, Any]:
        """Trả về ánh xạ `{translator_name: translator}` cho bộ dịch đa ngôn ngữ IR."""
        return {}

    def register_visual_renderers(self) -> Dict[str, Any]:
        """Trả về ánh xạ `{renderer_name: renderer}` cho bộ kết xuất trực quan học thuật."""
        return {}

    def metadata(self) -> Dict[str, Any]:
        return {
            "name": str(getattr(self, "name", "") or self.__class__.__name__),
            "version": str(getattr(self, "version", "0.1.0")),
            "description": str(getattr(self, "description", "")),
            "author": str(getattr(self, "author", "")),
        }


@dataclass
class PluginRecord:
    """Bản ghi trạng thái nạp của một plugin trong `PluginRegistry`."""

    name: str
    version: str = "0.1.0"
    description: str = ""
    author: str = ""
    source: str = "entry_point"
    location: str = ""
    enabled: bool = True
    loaded: bool = True
    error: str = ""
    capabilities: List[str] = field(default_factory=list)
    instance: Optional[Any] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "version": self.version,
            "description": self.description,
            "author": self.author,
            "source": self.source,
            "location": self.location,
            "enabled": self.enabled,
            "loaded": self.loaded,
            "error": self.error,
            "capabilities": list(self.capabilities),
        }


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


def _instantiate_plugin(obj: Any) -> Any:
    if isinstance(obj, type):
        return obj()
    if callable(obj) and not hasattr(obj, "register_mcp_tools"):
        return obj()
    return obj


def _detect_capabilities(inst: Any) -> List[str]:
    caps: List[str] = []
    for cap_name, meth in _CAPABILITY_HOOKS:
        fn = getattr(inst, meth, None)
        if callable(fn):
            try:
                if fn():
                    caps.append(cap_name)
            except Exception:
                pass
    return caps


def _build_record(
    inst: Any, *, fallback_name: str, source: str, location: str, disabled: Set[str]
) -> PluginRecord:
    name = str(getattr(inst, "name", "") or fallback_name).strip()
    return PluginRecord(
        name=name,
        version=str(getattr(inst, "version", "0.1.0")),
        description=str(getattr(inst, "description", "")),
        author=str(getattr(inst, "author", "")),
        source=source,
        location=location,
        enabled=(name not in disabled),
        loaded=True,
        error="",
        capabilities=_detect_capabilities(inst),
        instance=inst,
    )


class PluginRegistry:
    """Bộ quản lý vòng đời, khám phá entry points và tổng hợp 8 điểm nối Plugin API v2.1."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._records: Dict[str, PluginRecord] = {}
        self._programmatic: Dict[str, Any] = {}
        self._discovered = False

    def _disabled(self) -> Set[str]:
        return _load_disabled_set()

    def register_plugin(self, plugin: Any, *, source: str = "programmatic", location: str = "") -> PluginRecord:
        inst = _instantiate_plugin(plugin)
        rec = _build_record(inst, fallback_name=inst.__class__.__name__, source=source, location=location, disabled=self._disabled())
        with self._lock:
            if source == "programmatic":
                self._programmatic[rec.name] = inst
            self._records[rec.name] = rec
        return rec

    def unregister_plugin(self, name: str) -> bool:
        with self._lock:
            removed = self._records.pop(name, None) is not None
            self._programmatic.pop(name, None)
        return removed

    def _discover_entry_points(self, fresh: Dict[str, PluginRecord], disabled: Set[str]) -> None:
        try:
            eps: Any = importlib.metadata.entry_points(group=PLUGIN_ENTRYPOINT_GROUP)
        except Exception:
            eps = ()
        for ep in eps:
            ep_name = str(getattr(ep, "name", "") or "plugin")
            ep_val = str(getattr(ep, "value", ""))
            try:
                inst = _instantiate_plugin(ep.load())
                rec = _build_record(inst, fallback_name=ep_name, source="entry_point", location=ep_val, disabled=disabled)
                fresh[rec.name] = rec
            except Exception as exc:
                fresh[ep_name] = PluginRecord(
                    name=ep_name, source="entry_point", location=ep_val, enabled=False, loaded=False, error=str(exc)
                )

    def _discover_local_dropins(self, fresh: Dict[str, PluginRecord], disabled: Set[str]) -> None:
        for py_file in sorted(plugins_dir().glob("*.py")):
            if py_file.name.startswith("_"):
                continue
            mod_name = f"kas_user_plugin_{py_file.stem}"
            try:
                spec = importlib.util.spec_from_file_location(mod_name, str(py_file))
                if spec is None or spec.loader is None:
                    raise RuntimeError("Không tạo được ModuleSpec")
                mod = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(mod)
                cand = getattr(mod, "PLUGIN", None) or getattr(mod, "create_plugin", None)
                if cand is None:
                    raise RuntimeError("Thiếu biến `PLUGIN` hoặc hàm `create_plugin()`")
                inst = _instantiate_plugin(cand)
                rec = _build_record(inst, fallback_name=py_file.stem, source="local_dir", location=str(py_file), disabled=disabled)
                fresh[rec.name] = rec
            except Exception as exc:
                fresh[py_file.stem] = PluginRecord(
                    name=py_file.stem, source="local_dir", location=str(py_file), enabled=False, loaded=False, error=str(exc)
                )

    def discover(self, *, force: bool = False) -> List[Dict[str, Any]]:
        """Quét lại toàn bộ plugin từ `importlib.metadata.entry_points(group="kas.plugins")` và `~/.config/kas/plugins/`."""
        with self._lock:
            if self._discovered and not force:
                return [r.to_dict() for r in self._records.values()]
            disabled = self._disabled()
            fresh: Dict[str, PluginRecord] = {
                pname: _build_record(inst, fallback_name=pname, source="programmatic", location="", disabled=disabled)
                for pname, inst in self._programmatic.items()
            }
            self._discover_entry_points(fresh, disabled)
            self._discover_local_dropins(fresh, disabled)
            self._records = fresh
            self._discovered = True
            return [r.to_dict() for r in self._records.values()]

    def list_plugins(self) -> List[Dict[str, Any]]:
        self.discover(force=False)
        with self._lock:
            return [r.to_dict() for r in sorted(self._records.values(), key=lambda x: x.name.lower())]

    def get_plugin(self, name: str) -> Optional[PluginRecord]:
        self.discover(force=False)
        with self._lock:
            return self._records.get(name)

    def set_enabled(self, name: str, enabled: bool) -> Dict[str, Any]:
        self.discover(force=False)
        with self._lock:
            rec = self._records.get(name)
            if rec is None:
                return {"ok": False, "error": f"Không tìm thấy plugin `{name}`."}
            disabled = self._disabled()
            disabled.discard(name) if enabled else disabled.add(name)
            _save_disabled_set(disabled)
            rec.enabled = bool(enabled) and rec.loaded
            return {"ok": True, "plugin": rec.to_dict()}

    def _active_instances(self) -> List[Any]:
        self.discover(force=False)
        with self._lock:
            return [r.instance for r in self._records.values() if r.loaded and r.enabled and r.instance is not None]

    def _collect_mapping_hook(self, method_name: str, *, require_callable: bool = True, dot_prefix: bool = False) -> Dict[str, Any]:
        out: Dict[str, Any] = {}
        for inst in self._active_instances():
            fn = getattr(inst, method_name, None)
            if not callable(fn):
                continue
            try:
                for raw_key, val in (fn() or {}).items():
                    if val is None or (require_callable and not callable(val)):
                        continue
                    norm = str(raw_key).strip().lower()
                    if not norm:
                        continue
                    if dot_prefix and not norm.startswith("."):
                        norm = f".{norm}"
                    out[norm] = val
            except Exception:
                pass
        return out

    def collect_mcp_tools(self) -> List[Dict[str, Any]]:
        tools: List[Dict[str, Any]] = []
        for inst in self._active_instances():
            fn = getattr(inst, "register_mcp_tools", None)
            if not callable(fn):
                continue
            try:
                for t in fn() or []:
                    if isinstance(t, dict) and t.get("name") and callable(t.get("handler")):
                        item = dict(t)
                        ann = dict(item.get("annotations") or {})
                        ann.setdefault("title", str(item["name"]))
                        ann.setdefault("readOnlyHint", True)
                        ann.setdefault("destructiveHint", False)
                        ann.setdefault("idempotentHint", bool(ann.get("readOnlyHint", True)))
                        ann.setdefault("openWorldHint", False)
                        item["annotations"] = ann
                        tools.append(item)
            except Exception:
                pass
        return tools

    def collect_smart_rules(self) -> List[Dict[str, Any]]:
        rules: List[Dict[str, Any]] = []
        for inst in self._active_instances():
            fn = getattr(inst, "register_smart_rules", None)
            if not callable(fn):
                continue
            with contextlib.suppress(Exception):
                rules.extend(r for r in (fn() or []) if isinstance(r, dict) and r.get("id"))
        return rules

    def collect_file_parsers(self) -> Dict[str, Callable[[Path], str]]:
        return self._collect_mapping_hook("register_file_parsers", require_callable=True, dot_prefix=True)

    def collect_backends(self) -> Dict[str, Callable[..., Any]]:
        return self._collect_mapping_hook("register_backends", require_callable=True)

    def get_backend_factory(self, kind: str) -> Optional[Callable[..., Any]]:
        norm = str(kind or "").strip().lower()
        return self.collect_backends().get(norm) if norm else None

    def collect_ingestors(self) -> Dict[str, Callable[..., Any]]:
        return self._collect_mapping_hook("register_ingestors", require_callable=True)

    def get_ingestors(self) -> Dict[str, Callable[..., Any]]:
        return self.collect_ingestors()

    def get_ingestor(self, kind: str) -> Optional[Callable[..., Any]]:
        norm = str(kind or "").strip().lower()
        return self.collect_ingestors().get(norm) if norm else None

    def collect_rag_rerankers(self) -> Dict[str, Callable[..., Any]]:
        return self._collect_mapping_hook("register_rag_rerankers", require_callable=True)

    def get_rag_rerankers(self) -> Dict[str, Callable[..., Any]]:
        return self.collect_rag_rerankers()

    def get_rag_reranker(self, name: str) -> Optional[Callable[..., Any]]:
        norm = str(name or "").strip().lower()
        return self.collect_rag_rerankers().get(norm) if norm else None

    def collect_translators(self) -> Dict[str, Any]:
        return self._collect_mapping_hook("register_translators", require_callable=False)

    def get_translators(self) -> Dict[str, Any]:
        return self.collect_translators()

    def get_translator(self, name: str) -> Optional[Any]:
        norm = str(name or "").strip().lower()
        return self.collect_translators().get(norm) if norm else None

    def collect_visual_renderers(self) -> Dict[str, Any]:
        return self._collect_mapping_hook("register_visual_renderers", require_callable=False)

    def get_visual_renderers(self) -> Dict[str, Any]:
        return self.collect_visual_renderers()

    def get_visual_renderer(self, name: str) -> Optional[Any]:
        norm = str(name or "").strip().lower()
        return self.collect_visual_renderers().get(norm) if norm else None


_GLOBAL_REGISTRY = PluginRegistry()


def get_plugin_registry() -> PluginRegistry:
    return _GLOBAL_REGISTRY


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


def doctor_plugins(
    *, registry: Optional[PluginRegistry] = None, repo_plugins_dir: Optional[Path] = None
) -> Dict[str, Any]:
    """Chẩn đoán toàn diện Hệ sinh thái Plugin KAS v2.1 (8 hooks)."""
    reg = registry or get_plugin_registry()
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
        "plugin_api_spec": PLUGIN_API_SPEC,
        "hooks_count": len(_CAPABILITY_HOOKS),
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


def install_local_plugin(
    name: str, *, repo_plugins_dir: Optional[Path] = None, dry_run: bool = False, timeout: float = 180.0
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
    return {"ok": True, "dry_run": False, "plugin": target.name, "path": str(target), "command": cmd, "returncode": 0, "discovered_count": len(get_plugin_registry().discover(force=True))}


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


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(prog="kas plugins", description="Quản lý Hệ sinh thái Plugin KAS (`kas.plugins`).")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list", help="Liệt kê toàn bộ plugin đã khám phá")
    sub.add_parser("reload", help="Quét lại entry_points & thư mục ~/.config/kas/plugins/")
    sub.add_parser("enable", help="Bật một plugin").add_argument("name")
    sub.add_parser("disable", help="Tắt một plugin").add_argument("name")
    sub.add_parser("scaffold", help="Tạo nhanh tệp khung plugin mẫu").add_argument("name")
    p_doc = sub.add_parser("doctor", help="Chẩn đoán toàn diện hệ sinh thái Plugin v2.1")
    p_doc.add_argument("--plugins-dir", default="")
    p_inst = sub.add_parser("install", help="Cài đặt editable một plugin nội bộ từ `plugins/kas-plugin-<name>`")
    p_inst.add_argument("name")
    p_inst.add_argument("--dry-run", action="store_true")
    p_inst.add_argument("--plugins-dir", default="")

    args = ap.parse_args(argv)
    reg = get_plugin_registry()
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
        rep = doctor_plugins(registry=reg, repo_plugins_dir=Path(args.plugins_dir) if args.plugins_dir else None)
        print(json.dumps(rep, ensure_ascii=False, indent=2))
        return 0 if rep.get("ok") else 1
    if args.cmd == "install":
        res = install_local_plugin(args.name, repo_plugins_dir=Path(args.plugins_dir) if args.plugins_dir else None, dry_run=bool(args.dry_run))
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res.get("ok") else 1
    return 0

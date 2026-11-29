"""Hệ sinh thái Plugin chuẩn `importlib.metadata.entry_points(group="kas.plugins")` — KAS v2.4.0.

Cho phép cộng đồng và người dùng mở rộng Karius Academic System mà không sửa lõi:
- Khám phá tự động gói cài qua `pyproject.toml`: `[project.entry-points."kas.plugins"]`
- Nạp trực tiếp tệp drop-in tại `~/.config/kas/plugins/*.py` (biến `PLUGIN` hoặc hàm `create_plugin()`)
- Cô lập lỗi tuyệt đối: 1 plugin lỗi không bao giờ làm sập máy chủ hay CLI KAS
- 5 điểm nối chuẩn: File Parsers, Smart Rules, MCP 2026-07-28 Tools, Web API Routes & Storage Backends.
"""

from __future__ import annotations

import argparse
import importlib.metadata
import importlib.util
import json
import os
import re
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Set

PLUGIN_ENTRYPOINT_GROUP = "kas.plugins"
_SAFE_SLUG_RE = re.compile(r"[^a-z0-9_-]+")


class KasPlugin:
    """Lớp cơ sở chuẩn cho mọi Plugin mở rộng Karius Academic System (KAS)."""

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
        """Trả về danh sách công cụ bổ sung cho MCP 2026-07-28 & Chatbot AI v2.

        Mỗi phần tử gồm: `name`, `description`, `inputSchema`, `annotations`, `handler(args) -> dict`.
        """
        return []

    def register_web_routes(self, route_cls: Callable[..., Any]) -> List[Any]:
        """Trả về danh sách `Route(...)` cho cả `stdlib-http` và FastAPI."""
        return []

    def register_backends(self) -> Dict[str, Callable[..., Any]]:
        """Trả về ánh xạ `{backend_kind: factory_fn}` cho kho lưu trữ tùy chỉnh."""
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
    source: str = "entry_point"  # "entry_point" | "local_dir" | "programmatic"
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
    checks = (
        ("file_parsers", "register_file_parsers"),
        ("smart_rules", "register_smart_rules"),
        ("mcp_tools", "register_mcp_tools"),
        ("backends", "register_backends"),
    )
    for cap_name, meth in checks:
        fn = getattr(inst, meth, None)
        if callable(fn):
            try:
                val = fn()
                if val:
                    caps.append(cap_name)
            except Exception:
                pass
    if callable(getattr(inst, "register_web_routes", None)):
        if type(inst).register_web_routes is not KasPlugin.register_web_routes:
            caps.append("web_routes")
    return caps


class PluginRegistry:
    """Bộ quản lý vòng đời, khám phá entry points và tổng hợp điểm nối cho hệ sinh thái Plugin KAS."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._records: Dict[str, PluginRecord] = {}
        self._programmatic: Dict[str, Any] = {}
        self._discovered = False

    def _disabled(self) -> Set[str]:
        return _load_disabled_set()

    def register_plugin(self, plugin: Any, *, source: str = "programmatic", location: str = "") -> PluginRecord:
        """Đăng ký trực tiếp 1 plugin (dùng cho nhúng hoặc kiểm thử)."""
        inst = _instantiate_plugin(plugin)
        name = str(getattr(inst, "name", "") or inst.__class__.__name__).strip()
        disabled = self._disabled()
        rec = PluginRecord(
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
        with self._lock:
            if source == "programmatic":
                self._programmatic[name] = inst
            self._records[name] = rec
        return rec

    def unregister_plugin(self, name: str) -> bool:
        with self._lock:
            removed = self._records.pop(name, None) is not None
            self._programmatic.pop(name, None)
        return removed

    def discover(self, *, force: bool = False) -> List[Dict[str, Any]]:
        """Quét lại toàn bộ plugin từ `importlib.metadata.entry_points(group="kas.plugins")` và `~/.config/kas/plugins/`."""
        with self._lock:
            if self._discovered and not force:
                return [r.to_dict() for r in self._records.values()]
            disabled = self._disabled()
            fresh: Dict[str, PluginRecord] = {}

            # 1. Giữ lại các plugin đăng ký bằng mã
            for pname, inst in self._programmatic.items():
                fresh[pname] = PluginRecord(
                    name=pname,
                    version=str(getattr(inst, "version", "0.1.0")),
                    description=str(getattr(inst, "description", "")),
                    author=str(getattr(inst, "author", "")),
                    source="programmatic",
                    enabled=(pname not in disabled),
                    loaded=True,
                    capabilities=_detect_capabilities(inst),
                    instance=inst,
                )

            # 2. Khám phá qua Python Entry Points chuẩn (`kas.plugins`)
            try:
                eps = importlib.metadata.entry_points(group=PLUGIN_ENTRYPOINT_GROUP)
            except Exception:
                eps = ()  # type: ignore[assignment]
            for ep in eps:
                ep_name = str(getattr(ep, "name", "") or "plugin")
                try:
                    loaded_obj = ep.load()
                    inst = _instantiate_plugin(loaded_obj)
                    name = str(getattr(inst, "name", "") or ep_name).strip()
                    fresh[name] = PluginRecord(
                        name=name,
                        version=str(getattr(inst, "version", "0.1.0")),
                        description=str(getattr(inst, "description", "")),
                        author=str(getattr(inst, "author", "")),
                        source="entry_point",
                        location=str(getattr(ep, "value", "")),
                        enabled=(name not in disabled),
                        loaded=True,
                        capabilities=_detect_capabilities(inst),
                        instance=inst,
                    )
                except Exception as exc:
                    fresh[ep_name] = PluginRecord(
                        name=ep_name,
                        source="entry_point",
                        location=str(getattr(ep, "value", "")),
                        enabled=False,
                        loaded=False,
                        error=str(exc),
                    )

            # 3. Nạp các tệp plugin drop-in tại `~/.config/kas/plugins/*.py`
            pdir = plugins_dir()
            for py_file in sorted(pdir.glob("*.py")):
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
                    name = str(getattr(inst, "name", "") or py_file.stem).strip()
                    fresh[name] = PluginRecord(
                        name=name,
                        version=str(getattr(inst, "version", "0.1.0")),
                        description=str(getattr(inst, "description", "")),
                        author=str(getattr(inst, "author", "")),
                        source="local_dir",
                        location=str(py_file),
                        enabled=(name not in disabled),
                        loaded=True,
                        capabilities=_detect_capabilities(inst),
                        instance=inst,
                    )
                except Exception as exc:
                    fresh[py_file.stem] = PluginRecord(
                        name=py_file.stem,
                        source="local_dir",
                        location=str(py_file),
                        enabled=False,
                        loaded=False,
                        error=str(exc),
                    )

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
            if enabled:
                disabled.discard(name)
            else:
                disabled.add(name)
            _save_disabled_set(disabled)
            rec.enabled = bool(enabled) and rec.loaded
            return {"ok": True, "plugin": rec.to_dict()}

    def _active_instances(self) -> List[Any]:
        self.discover(force=False)
        with self._lock:
            return [r.instance for r in self._records.values() if r.loaded and r.enabled and r.instance is not None]

    def collect_mcp_tools(self) -> List[Dict[str, Any]]:
        tools: List[Dict[str, Any]] = []
        for inst in self._active_instances():
            fn = getattr(inst, "register_mcp_tools", None)
            if callable(fn):
                try:
                    for t in fn() or []:
                        if isinstance(t, dict) and t.get("name") and callable(t.get("handler")):
                            tools.append(t)
                except Exception:
                    pass
        return tools

    def collect_smart_rules(self) -> List[Dict[str, Any]]:
        rules: List[Dict[str, Any]] = []
        for inst in self._active_instances():
            fn = getattr(inst, "register_smart_rules", None)
            if callable(fn):
                try:
                    for r in fn() or []:
                        if isinstance(r, dict) and r.get("id"):
                            rules.append(r)
                except Exception:
                    pass
        return rules

    def collect_file_parsers(self) -> Dict[str, Callable[[Path], str]]:
        parsers: Dict[str, Callable[[Path], str]] = {}
        for inst in self._active_instances():
            fn = getattr(inst, "register_file_parsers", None)
            if callable(fn):
                try:
                    for ext, pfn in (fn() or {}).items():
                        if callable(pfn):
                            norm = ext.lower() if str(ext).startswith(".") else f".{str(ext).lower()}"
                            parsers[norm] = pfn
                except Exception:
                    pass
        return parsers

    def collect_backends(self) -> Dict[str, Callable[..., Any]]:
        backends: Dict[str, Callable[..., Any]] = {}
        for inst in self._active_instances():
            fn = getattr(inst, "register_backends", None)
            if callable(fn):
                try:
                    for kind, factory in (fn() or {}).items():
                        if callable(factory):
                            backends[str(kind).strip().lower()] = factory
                except Exception:
                    pass
        return backends


_GLOBAL_REGISTRY = PluginRegistry()


def get_plugin_registry() -> PluginRegistry:
    return _GLOBAL_REGISTRY


def scaffold_plugin(name: str, target_dir: Optional[Path] = None) -> Path:
    """Tạo nhanh tệp khung plugin KAS hoàn chỉnh trong `~/.config/kas/plugins/<slug>.py`."""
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

    p_en = sub.add_parser("enable", help="Bật một plugin")
    p_en.add_argument("name")

    p_dis = sub.add_parser("disable", help="Tắt một plugin")
    p_dis.add_argument("name")

    p_sc = sub.add_parser("scaffold", help="Tạo nhanh tệp khung plugin mẫu trong ~/.config/kas/plugins/")
    p_sc.add_argument("name")

    args = ap.parse_args(argv)
    reg = get_plugin_registry()
    if args.cmd == "list":
        print(json.dumps({"plugins_dir": str(plugins_dir()), "plugins": reg.list_plugins()}, ensure_ascii=False, indent=2))
        return 0
    if args.cmd == "reload":
        items = reg.discover(force=True)
        print(json.dumps({"ok": True, "count": len(items), "plugins": items}, ensure_ascii=False, indent=2))
        return 0
    if args.cmd == "enable":
        res = reg.set_enabled(args.name, True)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res.get("ok") else 1
    if args.cmd == "disable":
        res = reg.set_enabled(args.name, False)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res.get("ok") else 1
    if args.cmd == "scaffold":
        p = scaffold_plugin(args.name)
        print(json.dumps({"ok": True, "path": str(p)}, ensure_ascii=False, indent=2))
        return 0
    return 0

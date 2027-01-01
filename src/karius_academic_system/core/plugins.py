"""Hệ sinh thái Plugin chuẩn `importlib.metadata.entry_points(group="kas.plugins")` — KAS Plugin API v2.2 (9 hooks).

9 điểm nối chuẩn (Plugin API v2.2):
1. File Parsers (`register_file_parsers`)
2. Smart Rules (`register_smart_rules`)
3. MCP 2026-07-28 Tools (`register_mcp_tools`)
4. Storage Backends (`register_backends`)
5. Custom Ingestors (`register_ingestors`)
6. Hybrid RAG v2 Rerankers (`register_rag_rerankers`)
7. Translators (`register_translators`)
8. Academic Visual Renderers (`register_visual_renderers`)
9. Read-Only MCP Apps Sidecars (`register_mcp_apps`)
"""

from __future__ import annotations

import contextlib
import importlib.metadata
import importlib.util
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from karius_academic_system.core._plugin_cli import (
    _SAFE_SLUG_RE,
    PLUGIN_ENTRYPOINT_GROUP,
    _discover_repo_plugin_packages,
    _load_disabled_set,
    _save_disabled_set,
    default_repo_plugins_dir,
    doctor_plugins_impl,
    install_local_plugin_impl,
    plugins_dir,
    plugins_state_path,
    run_plugins_cli,
    scaffold_plugin,
)

PLUGIN_API_SPEC = "2.2"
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


@dataclass(frozen=True)
class McpAppDescriptor:
    """Mô tả tài nguyên MCP App chỉ-đọc (`ui://...`) do plugin đăng ký (Plugin API v2.2)."""

    app_uri: str
    title: str
    html_bundle_path: Path
    read_only: bool = True
    description: str = ""
    mime_type: str = "text/html+mcp"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "app_uri": self.app_uri,
            "title": self.title,
            "html_bundle_path": str(self.html_bundle_path),
            "read_only": self.read_only,
            "description": self.description,
            "mime_type": self.mime_type,
        }


class KasPlugin:
    """Lớp cơ sở chuẩn cho mọi Plugin mở rộng Karius Academic System (KAS Plugin API v2.2)."""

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

    def register_mcp_apps(self) -> List[McpAppDescriptor]:
        """Trả về danh sách MCP Apps chỉ-đọc (`ui://...`) bổ sung (Plugin API v2.2)."""
        return []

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


def _is_valid_mcp_app_uri(uri: str) -> bool:
    if not uri.startswith("ui://") or len(uri) <= 5:
        return False
    return ".." not in uri and not any(ch.isspace() or ord(ch) < 32 for ch in uri)


def _has_symlink_component(path: Path, *, root_dir: Optional[Path] = None) -> bool:
    """Return True if `path` or any ancestor component up to `root_dir` is a symlink."""
    cur = path
    stop_at = root_dir.expanduser().resolve() if root_dir is not None else None
    sys_symlink_roots = {Path("/var"), Path("/tmp"), Path("/etc")}
    while True:
        if stop_at is not None:
            with contextlib.suppress(OSError):
                if cur.resolve() == stop_at:
                    return False
        elif cur in sys_symlink_roots:
            return False
        try:
            if cur.is_symlink():
                return True
        except OSError:
            return True
        if cur.parent == cur:
            return False
        cur = cur.parent


def _resolve_valid_html_bundle(raw_path: Any, *, root_dir: Optional[Path] = None) -> Optional[Path]:
    if not isinstance(raw_path, Path) or ".." in raw_path.parts:
        return None
    if raw_path.suffix.lower() != ".html":
        return None
    if _has_symlink_component(raw_path, root_dir=root_dir):
        return None
    try:
        resolved = raw_path.resolve(strict=True)
    except (OSError, RuntimeError, ValueError):
        return None
    if not resolved.is_file():
        return None
    if root_dir is not None:
        try:
            resolved.relative_to(root_dir.expanduser().resolve())
        except (OSError, ValueError):
            return None
    return resolved


def _validate_mcp_app_descriptor(desc: Any, *, root_dir: Optional[Path] = None) -> Optional[McpAppDescriptor]:
    if not isinstance(desc, McpAppDescriptor) or desc.read_only is not True:
        return None
    uri = str(desc.app_uri or "").strip()
    title = str(desc.title or "").strip()
    if not title or not _is_valid_mcp_app_uri(uri):
        return None
    resolved = _resolve_valid_html_bundle(desc.html_bundle_path, root_dir=root_dir)
    if resolved is None:
        return None
    return McpAppDescriptor(
        app_uri=uri,
        title=title,
        html_bundle_path=resolved,
        read_only=True,
        description=str(desc.description or ""),
        mime_type=str(desc.mime_type or "text/html+mcp"),
    )


class PluginRegistry:
    """Bộ quản lý vòng đời, khám phá entry points và tổng hợp 9 điểm nối Plugin API v2.2."""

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

    def collect_mcp_apps(self) -> List[McpAppDescriptor]:
        """Thu thập các MCP Apps chỉ-đọc hợp lệ từ plugin đang bật, cô lập lỗi và khử trùng theo `app_uri`."""
        self.discover(force=False)
        with self._lock:
            active_recs = [r for r in self._records.values() if r.loaded and r.enabled and r.instance is not None]
        apps: List[McpAppDescriptor] = []
        seen_uris: Set[str] = set()
        for rec in active_recs:
            fn = getattr(rec.instance, "register_mcp_apps", None)
            if not callable(fn):
                continue
            plugin_root: Optional[Path] = None
            if rec.source == "local_dir" and rec.location:
                loc_p = Path(rec.location)
                plugin_root = loc_p.parent if loc_p.suffix == ".py" else loc_p
            try:
                raw_items = list(fn() or [])
            except Exception:
                continue
            for item in raw_items:
                valid = _validate_mcp_app_descriptor(item, root_dir=plugin_root)
                if valid is not None and valid.app_uri not in seen_uris:
                    seen_uris.add(valid.app_uri)
                    apps.append(valid)
        return apps


_GLOBAL_REGISTRY = PluginRegistry()


def get_plugin_registry() -> PluginRegistry:
    return _GLOBAL_REGISTRY


def doctor_plugins(
    *, registry: Optional[PluginRegistry] = None, repo_plugins_dir: Optional[Path] = None
) -> Dict[str, Any]:
    """Chẩn đoán toàn diện Hệ sinh thái Plugin KAS v2.2 (9 hooks)."""
    reg = registry or get_plugin_registry()
    rep = doctor_plugins_impl(
        reg,
        repo_plugins_dir=repo_plugins_dir,
        plugin_api_spec=PLUGIN_API_SPEC,
        hooks_count=len(_CAPABILITY_HOOKS),
    )
    active_caps = rep.get("active_capabilities")
    if isinstance(active_caps, dict):
        active_caps["mcp_apps"] = sorted(app.app_uri for app in reg.collect_mcp_apps())
    return rep


def install_local_plugin(
    name: str, *, repo_plugins_dir: Optional[Path] = None, dry_run: bool = False, timeout: float = 180.0
) -> Dict[str, Any]:
    """Định vị và cài đặt plugin nội bộ trong `plugins/kas-plugin-<name>` bằng `pip install -e`."""
    return install_local_plugin_impl(
        name,
        get_plugin_registry(),
        repo_plugins_dir=repo_plugins_dir,
        dry_run=dry_run,
        timeout=timeout,
    )


def main(argv: Optional[List[str]] = None) -> int:
    return run_plugins_cli(
        argv,
        registry_getter=get_plugin_registry,
        doctor_fn=doctor_plugins,
        install_fn=install_local_plugin,
    )


__all__ = [
    "PLUGIN_API_SPEC",
    "PLUGIN_ENTRYPOINT_GROUP",
    "KasPlugin",
    "McpAppDescriptor",
    "PluginRecord",
    "PluginRegistry",
    "_CAPABILITY_HOOKS",
    "_SAFE_SLUG_RE",
    "_discover_repo_plugin_packages",
    "_load_disabled_set",
    "_save_disabled_set",
    "default_repo_plugins_dir",
    "doctor_plugins",
    "get_plugin_registry",
    "install_local_plugin",
    "main",
    "plugins_dir",
    "plugins_state_path",
    "scaffold_plugin",
]

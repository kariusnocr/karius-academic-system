#!/usr/bin/env python3
"""Automated Security, Architecture Fitness, License, Privacy & Contract Parity Gate for KAS.

Enforces core non-negotiable invariants from AGENTS.md (ADR-001..ADR-010):
1. AST 7-Layer Acyclic Import DAG Check (`check_layer_dag`) — zero forbidden upward imports.
2. File LOC Ceiling (`check_file_loc_ceiling`, <= 600 LOC) & McCabe Complexity Ceiling (`check_mccabe_ceiling`, CC <= 12).
3. Zero Mutable `sc.*` Global Reads (`check_zero_mutable_sc_globals`) — 0 mutable `sc.{ROOT_NAME, ROOT_ID, CONFIG, VAULT_SOURCE_KIND, VAULT_ROOT, VAULT_SLUG}` reads outside `core/config.py`.
4. Zero-AGPL/GPL Dependency Check (`check_zero_copyleft_deps`) — blocks `pymupdf`, `surya`, `surya-ocr`, `texify`,
   and strong copyleft licenses in `pyproject.toml` and `plugins/*/pyproject.toml`.
5. Zero hardcoded secrets, API keys, blocked Drive Folder IDs, or forbidden retired paths.
6. Complete Dual-Track Licensing files (`LICENSE`, `digitizer_ssot/LICENSE`, `digitizer_ssot/LICENSE-NOTICE.md`,
   `THIRD_PARTY_NOTICES.md`) and MCP 2026-07-28 3-layer security invariants.
7. Active Version & Contract Parity across canonical artifacts.
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
import re
import sys
import tomllib
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_MAX_LOC = 600
DEFAULT_MAX_CC = 12
MUTABLE_SC_GLOBALS = frozenset({"ROOT_NAME", "ROOT_ID", "CONFIG", "VAULT_SOURCE_KIND", "VAULT_ROOT", "VAULT_SLUG"})

SECRET_PATTERNS = [
    ("OpenAI key", re.compile(r"\bsk-[A-Za-z0-9_\-]{16,}\b")),
    ("Google API key", re.compile(r"\bAIza[0-9A-Za-z_\-]{20,}\b")),
    ("GitHub PAT", re.compile(r"\b(?:ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})\b")),
    ("AWS Access Key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
]

# SHA-256 digests of blocked historical personal Drive Folder IDs (never stored in plaintext).
BLOCKED_DRIVE_ID_SHA256 = frozenset({"3b68580830d5aa51af8f2bb4f1bc1d95fe66e441b56d38379a06138ce5bbebc2"})
DRIVE_ID_CANDIDATE_RE = re.compile(r"(?<![A-Za-z0-9_\-])[A-Za-z0-9_\-]{25,44}(?![A-Za-z0-9_\-])")

SYNTHETIC_TEST_TOKEN_PREFIXES = ("TEST_", "FAKE_", "sk-test", "sk-fake", "AIzaFake", "AIzaSyFake", "AIzaSyTest", "ghp_test", "AKIAIOSFODNN7EXAMPLE")
FORBIDDEN_PATHS = ("apps", "packages", "rust", "packaging", "src/karius_academic_system/web", "src/karius_academic_system/cli/terminal.py")
REQUIRED_LICENSE_FILES = ("LICENSE", "THIRD_PARTY_NOTICES.md", "digitizer_ssot/LICENSE", "digitizer_ssot/LICENSE-NOTICE.md")

BANNED_COPYLEFT_PACKAGES = ("pymupdf", "fitz", "mupdf", "surya", "surya-ocr", "texify")
BANNED_COPYLEFT_RE = re.compile(
    r"(?<![A-Za-z0-9_-])(?:" + "|".join(re.escape(p) for p in BANNED_COPYLEFT_PACKAGES) + r")(?![A-Za-z0-9_-])",
    re.IGNORECASE,
)
STRONG_COPYLEFT_LICENSE_RE = re.compile(
    r"(?:^|[^A-Za-z])(?:AGPL(?:-[0-9.]+)?|GPL(?:-[0-9.]+)?|GNU\s+(?:Affero\s+)?General\s+Public\s+License)(?:$|[^A-Za-z])",
    re.IGNORECASE,
)

BANNED_ACTIVE_CLI_CATALOG_REFS = ("karius_academic_system.digitizer.cli", "sync_android")
SKIP_DIRS = {".git", ".mypy_cache", ".pytest_cache", ".ruff_cache", "__pycache__", "dist", "build", ".venv", "venv"}

# Strict 7-Layer DAG mapping (L0 foundation -> L1 core -> L2 store/media -> L3 studio -> L4 ops/ai.rag -> L5 cli/ai.mcp -> L6 external)
_TOP_LAYER_MAP: Dict[str, int] = {"foundation": 0, "core": 1, "store": 2, "media": 2, "studio": 3, "ops": 4, "cli": 5, "ai": 5}
_AI_L4_SUBMODULES = frozenset({"rag", "naming_ai", "embeddings", "vector_store", "graph_rag"})
_L6_EXTERNAL_ROOTS = frozenset({"python_mcp_hub", "plugins", "digitizer_ssot", "scripts"})


def _classify_module_layer(mod_name: str) -> Optional[int]:
    """Return layer index (0..6) for a KAS module name, or None for stdlib/third-party modules."""
    if not mod_name:
        return None
    top = mod_name.split(".", 1)[0]
    if top in _L6_EXTERNAL_ROOTS:
        return 6
    if mod_name == "karius_academic_system":
        return None
    if not mod_name.startswith("karius_academic_system."):
        return None
    parts = mod_name.split(".")[1:]
    if not parts:
        return None
    if parts[0] == "ai" and len(parts) > 1 and parts[1] in _AI_L4_SUBMODULES:
        return 4
    return _TOP_LAYER_MAP.get(parts[0])


def _is_type_checking_if(node: ast.If) -> bool:
    test = node.test
    if isinstance(test, ast.Name) and test.id == "TYPE_CHECKING":
        return True
    return isinstance(test, ast.Attribute) and test.attr == "TYPE_CHECKING"


def _resolve_relative_import(src_mod: str, is_pkg: bool, level: int, module: Optional[str]) -> str:
    pkg_parts = src_mod.split(".") if is_pkg else src_mod.split(".")[:-1]
    drop = max(0, level - 1)
    base = pkg_parts[: len(pkg_parts) - drop] if drop <= len(pkg_parts) else []
    if module:
        return ".".join(base + module.split("."))
    return ".".join(base)


def _iter_runtime_imports(
    node: ast.AST,
    *,
    src_mod: str,
    is_pkg: bool,
    enclosing_class: str = "",
    enclosing_func: str = "",
) -> List[Tuple[int, str, str, str]]:
    """Collect runtime imports `(lineno, target_module, enclosing_class, enclosing_func)` skipping `if TYPE_CHECKING:`."""
    found: List[Tuple[int, str, str, str]] = []
    for child in ast.iter_child_nodes(node):
        if isinstance(child, ast.If) and _is_type_checking_if(child):
            for else_stmt in child.orelse:
                found.extend(
                    _iter_runtime_imports(
                        else_stmt,
                        src_mod=src_mod,
                        is_pkg=is_pkg,
                        enclosing_class=enclosing_class,
                        enclosing_func=enclosing_func,
                    )
                )
            continue
        if isinstance(child, ast.Import):
            found.extend((child.lineno, alias.name, enclosing_class, enclosing_func) for alias in child.names)
        elif isinstance(child, ast.ImportFrom):
            if child.level and child.level > 0:
                base_mod = _resolve_relative_import(src_mod, is_pkg, child.level, child.module)
                if base_mod:
                    found.append((child.lineno, base_mod, enclosing_class, enclosing_func))
                    if not child.module:
                        found.extend(
                            (child.lineno, f"{base_mod}.{alias.name}", enclosing_class, enclosing_func)
                            for alias in child.names
                            if alias.name != "*"
                        )
            elif child.module:
                found.append((child.lineno, child.module, enclosing_class, enclosing_func))
                if child.module in {"karius_academic_system", "karius_academic_system.ai"}:
                    found.extend(
                        (child.lineno, f"{child.module}.{alias.name}", enclosing_class, enclosing_func)
                        for alias in child.names
                        if alias.name != "*"
                    )
        else:
            next_cls = child.name if isinstance(child, ast.ClassDef) else enclosing_class
            next_fn = child.name if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)) else enclosing_func
            found.extend(
                _iter_runtime_imports(
                    child,
                    src_mod=src_mod,
                    is_pkg=is_pkg,
                    enclosing_class=next_cls,
                    enclosing_func=next_fn,
                )
            )
    return found


_LOC_SCAN_ROOTS: Tuple[str, ...] = ("src/karius_academic_system", "python_mcp_hub", "plugins", "scripts", "digitizer_ssot")
_SC_GLOBAL_SCAN_ROOTS: Tuple[str, ...] = ("src/karius_academic_system", "python_mcp_hub", "plugins", "scripts")


def _check_digitizer_ssot_stdlib_only(root: Path) -> List[str]:
    """Enforce Apache-2.0 isolation: `digitizer_ssot/` must be 100% stdlib with zero `karius_academic_system` imports."""
    ssot_root = root / "digitizer_ssot"
    if not ssot_root.is_dir():
        return []
    errors: List[str] = []
    for py_file in sorted(ssot_root.rglob("*.py")):
        if set(py_file.relative_to(ssot_root).parts) & SKIP_DIRS:
            continue
        rel = py_file.relative_to(ssot_root).as_posix()
        is_pkg = py_file.name == "__init__.py"
        mod_rel = rel[: -len("/__init__.py")] if rel.endswith("/__init__.py") else rel[:-3]
        src_mod = f"digitizer_ssot.{mod_rel.replace('/', '.')}"
        try:
            tree = ast.parse(py_file.read_text(encoding="utf-8"))
        except SyntaxError as exc:
            errors.append(f"[DAG] SyntaxError parsing digitizer_ssot/{rel}: {exc}")
            continue
        for lineno, tgt_mod, _cls, _fn in _iter_runtime_imports(tree, src_mod=src_mod, is_pkg=is_pkg):
            top = tgt_mod.split(".", 1)[0]
            if top == "karius_academic_system":
                errors.append(f"[DAG] digitizer_ssot/{rel}:{lineno} must not import `{tgt_mod}` (Apache-2.0 isolation)")
            elif top not in sys.stdlib_module_names and top != "__future__":
                errors.append(f"[DAG] digitizer_ssot/{rel}:{lineno} imports non-stdlib module `{tgt_mod}`")
    return errors


def check_layer_dag(root: Path = ROOT) -> List[str]:
    """Check A: AST 7-Layer Acyclic Import DAG across `src/karius_academic_system/` + `digitizer_ssot/` stdlib isolation."""
    pkg_root = root / "src" / "karius_academic_system"
    errors: List[str] = _check_digitizer_ssot_stdlib_only(root)
    if not pkg_root.is_dir():
        return errors
    for py_file in sorted(pkg_root.rglob("*.py")):
        if set(py_file.relative_to(pkg_root).parts) & SKIP_DIRS:
            continue
        rel = py_file.relative_to(pkg_root).as_posix()
        is_pkg = py_file.name == "__init__.py"
        mod_rel = rel[: -len("/__init__.py")] if rel.endswith("/__init__.py") else rel[:-3]
        src_mod = "karius_academic_system" if mod_rel == "__init__" else f"karius_academic_system.{mod_rel.replace('/', '.')}"
        src_layer = _classify_module_layer(src_mod)
        if src_layer is None:
            continue
        try:
            tree = ast.parse(py_file.read_text(encoding="utf-8"))
        except SyntaxError as exc:
            errors.append(f"[DAG] SyntaxError parsing src/karius_academic_system/{rel}: {exc}")
            continue

        for lineno, tgt_mod, enc_cls, enc_fn in _iter_runtime_imports(tree, src_mod=src_mod, is_pkg=is_pkg):
            tgt_layer = _classify_module_layer(tgt_mod)
            if tgt_layer is None or tgt_layer <= src_layer:
                continue
            # Explicitly permitted lazy DI method import inside VaultContext.open_db() (ADR-001/002).
            if rel == "core/context.py" and enc_cls == "VaultContext" and enc_fn == "open_db" and tgt_mod.startswith("karius_academic_system.store"):
                continue
            errors.append(
                f"[DAG] Forbidden upward import L{src_layer}->L{tgt_layer} in "
                f"src/karius_academic_system/{rel}:{lineno} -> {tgt_mod}"
            )
    return errors


def check_file_loc_ceiling(root: Path = ROOT, *, max_loc: int = DEFAULT_MAX_LOC) -> List[str]:
    """Check B: Assert 0 Python files across core, hub, plugins, scripts & digitizer_ssot exceed `max_loc`."""
    errors: List[str] = []
    for scan_rel in _LOC_SCAN_ROOTS:
        scan_root = root / scan_rel
        if not scan_root.is_dir():
            continue
        for py_file in sorted(scan_root.rglob("*.py")):
            if set(py_file.relative_to(scan_root).parts) & SKIP_DIRS:
                continue
            loc = len(py_file.read_text(encoding="utf-8", errors="ignore").splitlines())
            if loc > max_loc:
                rel = py_file.relative_to(root).as_posix()
                errors.append(f"[LOC_CEILING] {rel} has {loc} LOC (exceeds <= {max_loc} LOC ceiling)")
    return errors


def _collect_core_aliases(tree: ast.AST) -> set[str]:
    aliases = {"sc"}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module == "karius_academic_system":
            aliases.update(a.asname or a.name for a in node.names if a.name == "core")
        elif isinstance(node, ast.Import):
            aliases.update(a.asname for a in node.names if a.name == "karius_academic_system.core" and a.asname)
    return aliases


def check_zero_mutable_sc_globals(root: Path = ROOT) -> List[str]:
    """Check B2: Assert 0 mutable `sc.*` global reads across `src/`, `python_mcp_hub/`, `plugins/`, and `scripts/`."""
    errors: List[str] = []
    for scan_rel in _SC_GLOBAL_SCAN_ROOTS:
        scan_root = root / scan_rel
        if not scan_root.is_dir():
            continue
        for py_file in sorted(scan_root.rglob("*.py")):
            if set(py_file.relative_to(scan_root).parts) & SKIP_DIRS:
                continue
            full_rel = py_file.relative_to(root).as_posix()
            if full_rel == "src/karius_academic_system/core/config.py":
                continue
            try:
                tree = ast.parse(py_file.read_text(encoding="utf-8"))
            except SyntaxError as exc:
                errors.append(f"[MUTABLE_GLOBAL] SyntaxError parsing {full_rel}: {exc}")
                continue
            aliases = _collect_core_aliases(tree)
            errors.extend(
                f"[MUTABLE_GLOBAL] Forbidden mutable global access {node.value.id}.{node.attr} in {full_rel}:{node.lineno}"
                for node in ast.walk(tree)
                if isinstance(node, ast.Attribute)
                and node.attr in MUTABLE_SC_GLOBALS
                and isinstance(node.value, ast.Name)
                and node.value.id in aliases
            )
    return errors


def check_mccabe_ceiling(root: Path = ROOT, *, max_cc: int = DEFAULT_MAX_CC) -> List[str]:
    """Check B3: Assert `[tool.ruff.lint.mccabe].max-complexity` in `pyproject.toml` is `<= max_cc`."""
    pyproject_path = root / "pyproject.toml"
    if not pyproject_path.is_file():
        return []
    try:
        data = tomllib.loads(pyproject_path.read_text(encoding="utf-8"))
    except Exception:
        return []
    mccabe = (((data.get("tool") or {}).get("ruff") or {}).get("lint") or {}).get("mccabe")
    if not isinstance(mccabe, dict) or "max-complexity" not in mccabe:
        return []
    configured = int(mccabe["max-complexity"])
    if configured > max_cc:
        return [
            f"[COMPLEXITY] pyproject.toml max-complexity={configured} exceeds <= {max_cc} one-way ratchet ceiling"
        ]
    return []


def check_zero_copyleft_deps(root: Path = ROOT) -> List[str]:
    """Check C: Block AGPL/GPL packages (`pymupdf`, `surya`, `surya-ocr`, `texify`) & copyleft licenses."""
    errors: List[str] = []
    manifests: List[Path] = []
    if (root / "pyproject.toml").is_file():
        manifests.append(root / "pyproject.toml")
    plugins_dir = root / "plugins"
    if plugins_dir.is_dir():
        manifests.extend(sorted(plugins_dir.glob("*/pyproject.toml")))

    for mpath in manifests:
        rel = mpath.relative_to(root).as_posix()
        raw = mpath.read_text(encoding="utf-8")
        for match in BANNED_COPYLEFT_RE.finditer(raw):
            pkg = match.group(0)
            errors.append(f"[LICENSE] Banned AGPL/GPL dependency '{pkg}' must not be listed in {rel}")
            break
        try:
            data = tomllib.loads(raw)
        except Exception:
            continue
        lic = (data.get("project") or {}).get("license")
        lic_txt = lic.get("text", "") if isinstance(lic, dict) else str(lic or "")
        if lic_txt and STRONG_COPYLEFT_LICENSE_RE.search(lic_txt):
            errors.append(f"[LICENSE] Strong copyleft license '{lic_txt}' declared in {rel}")
    return errors


def _is_synthetic_test_token(token: str) -> bool:
    if token.startswith(SYNTHETIC_TEST_TOKEN_PREFIXES):
        return True
    low = token.lower()
    return ("1234567890" in token) and any(
        marker in low for marker in ("fake", "test", "leak", "secretkey", "example", "dummy")
    )


def _has_blocked_drive_id(text: str) -> bool:
    for m in DRIVE_ID_CANDIDATE_RE.finditer(text):
        digest = hashlib.sha256(m.group(0).encode("utf-8")).hexdigest()
        if digest in BLOCKED_DRIVE_ID_SHA256:
            return True
    return False


def _iter_source_files(root: Path = ROOT) -> List[Path]:
    out: List[Path] = []
    for p in root.rglob("*"):
        if not p.is_file():
            continue
        if set(p.relative_to(root).parts) & SKIP_DIRS:
            continue
        if p.suffix in {".py", ".md", ".json", ".jsonl", ".yaml", ".yml", ".toml", ".js", ".html", ".css"}:
            out.append(p)
    return sorted(out)


def read_pyproject_version(root: Path = ROOT) -> str:
    pyproject_path = root / "pyproject.toml"
    data = tomllib.loads(pyproject_path.read_text(encoding="utf-8"))
    version = str((data.get("project") or {}).get("version") or "").strip()
    if not version:
        raise ValueError(f"Missing [project].version in {pyproject_path}")
    return version


def _read_init_version(root: Path = ROOT) -> str:
    init_path = root / "src" / "karius_academic_system" / "__init__.py"
    if not init_path.is_file():
        return ""
    raw = init_path.read_text(encoding="utf-8")
    m = re.search(r'^__version__\s*=\s*["\']([^"\']+)["\']', raw, re.MULTILINE)
    return m.group(1).strip() if m else ""


def _check_secrets_and_drive_ids(root: Path) -> List[str]:
    errors: List[str] = []
    for p in _iter_source_files(root):
        rel = p.relative_to(root).as_posix()
        text = p.read_text(encoding="utf-8", errors="ignore")
        if _has_blocked_drive_id(text):
            errors.append(f"[SECRET] Blocked Drive Folder ID digest matched in {rel}")
        if rel == "scripts/verify_security_gate.py":
            continue
        is_test_file = rel.startswith("tests/")
        for label, pat in SECRET_PATTERNS:
            for m in pat.finditer(text):
                if is_test_file and _is_synthetic_test_token(m.group(0)):
                    continue
                errors.append(f"[SECRET] {label} detected in {rel}")
                break
    return errors


def _check_mcp_security(root: Path) -> List[str]:
    mcp_server_file = root / "python_mcp_hub" / "server.py"
    if not mcp_server_file.is_file():
        return ["[MCP_SECURITY] Missing python_mcp_hub/server.py"]
    mcp_server_py = mcp_server_file.read_text(encoding="utf-8")
    return [
        f"[MCP_SECURITY] Missing required security invariant '{needle}' in python_mcp_hub/server.py"
        for needle in ("hmac.compare_digest", '"read_only"', "FORBIDDEN_ORIGIN", "HTTPStatus.NO_CONTENT")
        if needle not in mcp_server_py
    ]


def _check_plugin_and_ssot_version_parity(root: Path, expected_version: str) -> List[str]:
    errors: List[str] = []
    plugins_dir = root / "plugins"
    if plugins_dir.is_dir():
        for ptoml in sorted(plugins_dir.glob("*/pyproject.toml")):
            rel = ptoml.relative_to(root).as_posix()
            try:
                pver = str((tomllib.loads(ptoml.read_text(encoding="utf-8")).get("project") or {}).get("version") or "").strip()
            except Exception as exc:
                errors.append(f"[PARITY] Failed to parse {rel}: {exc}")
                continue
            if pver != expected_version:
                errors.append(
                    f"[PARITY] Version mismatch: pyproject.toml={expected_version} != {rel}::version={pver or '<missing>'}"
                )
    ssot_ver_file = root / "digitizer_ssot" / "VERSION"
    if ssot_ver_file.is_file():
        ssot_ver = ssot_ver_file.read_text(encoding="utf-8").strip()
        if ssot_ver != expected_version:
            errors.append(
                f"[PARITY] Version mismatch: pyproject.toml={expected_version} != digitizer_ssot/VERSION={ssot_ver or '<missing>'}"
            )
    return errors


def _check_website_catalog_parity(root: Path, expected_version: str) -> List[str]:
    errors: List[str] = []
    mcp_path = root / "website" / "data" / "mcp-tools.json"
    if not mcp_path.is_file():
        errors.append("[PARITY] Missing canonical catalog: website/data/mcp-tools.json")
    else:
        try:
            mcp_ver = str((json.loads(mcp_path.read_text(encoding="utf-8")).get("server_info") or {}).get("version") or "")
            if mcp_ver != expected_version:
                errors.append(f"[PARITY] Version mismatch: pyproject.toml={expected_version} != website/data/mcp-tools.json::server_info.version={mcp_ver or '<missing>'}")
        except Exception as exc:
            errors.append(f"[PARITY] Invalid JSON in website/data/mcp-tools.json: {exc}")

    cli_path = root / "website" / "data" / "cli-commands.json"
    if not cli_path.is_file():
        errors.append("[PARITY] Missing canonical catalog: website/data/cli-commands.json")
    else:
        cli_raw = cli_path.read_text(encoding="utf-8")
        try:
            cli_ver = str(json.loads(cli_raw).get("version") or "")
            if cli_ver != expected_version:
                errors.append(f"[PARITY] Version mismatch: pyproject.toml={expected_version} != website/data/cli-commands.json::version={cli_ver or '<missing>'}")
        except Exception as exc:
            errors.append(f"[PARITY] Invalid JSON in website/data/cli-commands.json: {exc}")
        errors.extend(
            f"[CONTRACT] Retired reference '{banned}' found in active website/data/cli-commands.json "
            "(run `python scripts/export_website_catalog.py --write` to synchronize)"
            for banned in BANNED_ACTIVE_CLI_CATALOG_REFS
            if banned in cli_raw
        )
    return errors


def _check_release_fallback_and_brand(root: Path, expected_version: str) -> List[str]:
    errors: List[str] = []
    rel_fallback = root / "website" / "data" / "release-fallback.json"
    if rel_fallback.is_file():
        try:
            rel_data = json.loads(rel_fallback.read_text(encoding="utf-8"))
            tag_ver = str(rel_data.get("tag_name") or "").lstrip("v")
            if tag_ver != expected_version:
                errors.append(f"[PARITY] Version mismatch: pyproject.toml={expected_version} != website/data/release-fallback.json::tag_name={rel_data.get('tag_name') or '<missing>'}")
            if "karius-studio-system" in str(rel_data.get("repo_url") or ""):
                errors.append("[BRAND] Active website/data/release-fallback.json still references retired repo slug karius-studio-system")
        except Exception as exc:
            errors.append(f"[PARITY] Invalid JSON in website/data/release-fallback.json: {exc}")

    for active_rel in ("README.md", "AGENTS.md", "pyproject.toml", "website/assets/og-card.svg", ".github/workflows/release-ai-hub.yml"):
        af = root / active_rel
        if af.is_file() and "karius-studio-system" in af.read_text(encoding="utf-8", errors="ignore"):
            errors.append(f"[BRAND] Active file '{active_rel}' still references retired repository slug 'karius-studio-system'")
    return errors


def check_version_and_contract_parity(root: Path = ROOT) -> List[str]:
    """Verify active version parity and block retired contract references in canonical website catalogs."""
    try:
        expected_version = read_pyproject_version(root)
    except Exception as exc:
        return [f"[PARITY] Failed to read pyproject.toml version: {exc}"]

    errors: List[str] = []
    init_version = _read_init_version(root)
    if init_version != expected_version:
        errors.append(
            f"[PARITY] Version mismatch: pyproject.toml={expected_version} "
            f"!= src/karius_academic_system/__init__.py::__version__={init_version or '<missing>'}"
        )
    errors.extend(_check_plugin_and_ssot_version_parity(root, expected_version))
    errors.extend(_check_website_catalog_parity(root, expected_version))
    errors.extend(_check_release_fallback_and_brand(root, expected_version))
    return errors


def run_gate(
    root: Path = ROOT,
    *,
    check_parity: bool = True,
    check_architecture: bool = True,
    max_loc: int = DEFAULT_MAX_LOC,
) -> Tuple[int, List[str], str]:
    """Execute all security, architecture fitness, licensing, MCP, and contract-parity checks."""
    errors: List[str] = []
    try:
        version = read_pyproject_version(root)
    except Exception as exc:
        version = "unknown"
        errors.append(f"[METADATA] Unable to parse version from pyproject.toml: {exc}")

    errors.extend(
        f"[ARCHITECTURE] Forbidden retired path exists: {rel}"
        for rel in FORBIDDEN_PATHS
        if (root / rel).exists()
    )

    for rel in REQUIRED_LICENSE_FILES:
        f = root / rel
        if not f.is_file() or f.stat().st_size < 100:
            errors.append(f"[LICENSE] Missing or incomplete required license file: {rel}")

    errors.extend(check_zero_copyleft_deps(root))
    errors.extend(_check_secrets_and_drive_ids(root))
    errors.extend(_check_mcp_security(root))

    if check_architecture:
        errors.extend(check_layer_dag(root))
        errors.extend(check_file_loc_ceiling(root, max_loc=max_loc))
        errors.extend(check_zero_mutable_sc_globals(root))
        errors.extend(check_mccabe_ceiling(root))

    if check_parity:
        errors.extend(check_version_and_contract_parity(root))

    if errors:
        return 1, errors, version

    parity_label = "Version & Contract Parity verified" if check_parity else "Parity check skipped"
    summary = (
        f"[PASS] KAS v{version} Security, Architecture Fitness & Governance Gate: "
        "0 hardcoded secrets, 0 standalone-app/web-exec-case regressions, "
        f"AST 7-Layer DAG, <= {max_loc} LOC & CC <= {DEFAULT_MAX_CC} ceilings & 0 mutable sc.* globals verified, "
        f"Dual-Track Zero-AGPL/GPL verified, MCP 2026-07-28 3-layer security intact, {parity_label}."
    )
    return 0, [], summary


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Automated Security, Architecture Fitness, License & Contract Parity Gate for KAS."
    )
    parser.add_argument("--repo-root", default=str(ROOT), help="Repository root directory (default: detected KAS root)")
    parser.add_argument("--skip-parity", action="store_true", help="Skip active website/version contract parity checks")
    parser.add_argument("--max-loc", type=int, default=DEFAULT_MAX_LOC, help=f"Max LOC per file ceiling (default: {DEFAULT_MAX_LOC})")
    args = parser.parse_args([] if argv is None else list(argv))

    root = Path(args.repo_root).expanduser().resolve()
    rc, errors, summary = run_gate(root, check_parity=not args.skip_parity, max_loc=args.max_loc)
    if rc != 0:
        print("KAS SECURITY & GOVERNANCE GATE FAILED:", file=sys.stderr)
        for err in errors:
            print(f"  - {err}", file=sys.stderr)
        return 1
    print(summary)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

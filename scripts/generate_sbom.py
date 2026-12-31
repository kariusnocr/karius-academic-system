#!/usr/bin/env python3
"""CycloneDX 1.5 SBOM Generator & Zero-Copyleft License Compliance Verifier (100% Python stdlib).

Generates a CycloneDX 1.5 JSON Software Bill of Materials covering:
- Core package `karius-academic-system` (Proprietary Track 1)
- `digitizer_ssot` (Apache-2.0 Track 2)
- All optional plugins under `plugins/*/pyproject.toml`
- Declared core, optional, and plugin Python dependencies

Enforces Dual-Track license compliance: exits non-zero if any strong copyleft license
(AGPL / GPL) or banned package (`pymupdf`) is detected anywhere in core or plugin metadata.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import sys
import tempfile
import tomllib
import uuid
from pathlib import Path
from typing import Any, Dict, List, Sequence, Tuple

REPO_ROOT = Path(__file__).resolve().parents[1]
CYCLONEDX_SPEC_VERSION = "1.5"

# Known SPDX identifiers for declared Python dependencies in KAS core & plugins.
KNOWN_SPDX_LICENSES: Dict[str, str] = {
    "openpyxl": "MIT",
    "google-api-python-client": "Apache-2.0",
    "google-auth": "Apache-2.0",
    "google-auth-oauthlib": "Apache-2.0",
    "google-auth-httplib2": "Apache-2.0",
    "pillow": "MIT-CMU",
    "numpy": "BSD-3-Clause",
    "pypdfium2": "Apache-2.0",
    "opencv-python-headless": "Apache-2.0",
    "transformers": "Apache-2.0",
    "torch": "BSD-3-Clause",
    "sqlite-vec": "MIT",
    "markitdown": "MIT",
    "faster-whisper": "MIT",
    "latex2mathml": "MIT",
    "mathml2omml": "MIT",
    "sympy": "BSD-3-Clause",
    "argostranslate": "MIT",
    "playwright": "Apache-2.0",
    "hypothesis": "MPL-2.0",
    "pytest": "MIT",
    "pytest-cov": "MIT",
    "ruff": "MIT",
    "mypy": "MIT",
    "build": "MIT",
    "wheel": "MIT",
    "karius-academic-system": "LicenseRef-KAS-Dual-Track",
}

BANNED_PACKAGES = frozenset({"pymupdf", "fitz", "mupdf", "pymupdf-fonts", "surya", "surya-ocr", "texify"})
BANNED_PACKAGES_RE = re.compile(
    r"(?<![A-Za-z0-9_-])(?:pymupdf|surya-ocr|surya|texify)(?![A-Za-z0-9_-])",
    re.IGNORECASE,
)
STRONG_COPYLEFT_RE = re.compile(
    r"(?:^|[^A-Za-z])(?:AGPL(?:-[0-9.]+)?|GPL(?:-[0-9.]+)?|GNU\s+(?:Affero\s+)?General\s+Public\s+License)(?:$|[^A-Za-z])",
    re.IGNORECASE,
)
DEP_NAME_RE = re.compile(r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)")


def normalize_pkg_name(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name.strip()).lower()


def parse_requirement(spec: str) -> Tuple[str, str]:
    """Return `(normalized_name, version_specifier)` from a PEP 508 dependency string."""
    base = spec.split(";", 1)[0].strip()
    match = DEP_NAME_RE.match(base)
    if not match:
        return "", ""
    raw_name = match.group(1)
    norm = normalize_pkg_name(raw_name)
    rest = base[match.end() :].strip()
    if rest.startswith("["):
        close_idx = rest.find("]")
        if close_idx != -1:
            rest = rest[close_idx + 1 :].strip()
    return norm, rest


def _make_purl(name: str, version: str = "") -> str:
    norm = normalize_pkg_name(name)
    if version and re.fullmatch(r"[0-9A-Za-z._+-]+", version):
        return f"pkg:pypi/{norm}@{version}"
    return f"pkg:pypi/{norm}"


def _license_entry(spdx_or_name: str) -> List[Dict[str, Any]]:
    val = spdx_or_name.strip()
    if not val:
        return []
    if val.startswith("LicenseRef-") or " " in val:
        return [{"license": {"name": val}}]
    return [{"license": {"id": val}}]


def _load_toml(path: Path) -> Dict[str, Any]:
    return tomllib.loads(path.read_text(encoding="utf-8"))


def _read_ssot_version(repo_root: Path) -> str:
    ver_file = repo_root / "digitizer_ssot" / "VERSION"
    if ver_file.is_file():
        return ver_file.read_text(encoding="utf-8").strip() or "1.0.0"
    return "1.0.0"


def _collect_external_refs(urls: Dict[str, Any]) -> List[Dict[str, str]]:
    ext_refs: List[Dict[str, str]] = []
    for label, url in urls.items():
        low = str(label).lower()
        ref_type = "vcs" if "repo" in low else ("issue-tracker" if "issue" in low else ("documentation" if "doc" in low else "website"))
        ext_refs.append({"type": ref_type, "url": str(url)})
    return ext_refs


def _add_plugin_components(
    repo_root: Path,
    core_purl: str,
    components: List[Dict[str, Any]],
    dependency_graph: Dict[str, set[str]],
    record_dep: Any,
) -> None:
    plugins_root = repo_root / "plugins"
    plugin_tomls = sorted(plugins_root.glob("*/pyproject.toml")) if plugins_root.is_dir() else []
    for ptoml in plugin_tomls:
        pdata = _load_toml(ptoml)
        pproj = pdata.get("project") or {}
        pname = str(pproj.get("name") or ptoml.parent.name)
        pver = str(pproj.get("version") or "1.0.0")
        pdesc = str(pproj.get("description") or "")
        plic = str(pproj.get("license") or "LicenseRef-KAS-Proprietary")
        ppurl = _make_purl(pname, pver)
        ep_map = (pproj.get("entry-points") or {}).get("kas.plugins") or {}
        props = [
            {"name": "kas:track", "value": "track-1-optional-plugin"},
            {"name": "kas:path", "value": ptoml.parent.relative_to(repo_root).as_posix()},
            *[{"name": "kas:entry-point", "value": f"{ep_k}={ep_v}"} for ep_k, ep_v in sorted(ep_map.items())],
        ]
        components.append(
            {
                "type": "library",
                "bom-ref": ppurl,
                "name": pname,
                "version": pver,
                "purl": ppurl,
                "description": pdesc,
                "licenses": _license_entry(plic),
                "properties": props,
            }
        )
        dependency_graph.setdefault(ppurl, set()).add(f"{core_purl}#core")
        dependency_graph[core_purl].add(ppurl)
        for dep in pproj.get("dependencies") or []:
            record_dep(str(dep), f"plugin:{pname}", ppurl)
        popt = pproj.get("optional-dependencies") or {}
        if isinstance(popt, dict):
            for gname, specs in sorted(popt.items()):
                for dep in specs or []:
                    record_dep(str(dep), f"plugin:{pname}:{gname}", ppurl)


def _emit_third_party_components(ext_deps: Dict[str, Dict[str, Any]], components: List[Dict[str, Any]]) -> None:
    for norm in sorted(ext_deps.keys()):
        info = ext_deps[norm]
        spdx = KNOWN_SPDX_LICENSES.get(norm, "")
        specs_sorted = sorted(info["specifiers"])
        groups_sorted = sorted(info["groups"])
        props = [{"name": "kas:dependency-group", "value": g} for g in groups_sorted]
        if specs_sorted:
            props.append({"name": "kas:version-specifier", "value": "; ".join(specs_sorted)})
        comp: Dict[str, Any] = {
            "type": "library",
            "bom-ref": _make_purl(norm),
            "name": norm,
            "version": specs_sorted[0] if len(specs_sorted) == 1 else "",
            "purl": _make_purl(norm),
            "scope": "required" if "core" in info["groups"] else "optional",
            "properties": props,
        }
        if spdx:
            comp["licenses"] = _license_entry(spdx)
        components.append(comp)


def build_sbom(repo_root: Path) -> Tuple[Dict[str, Any], List[str]]:
    """Construct a CycloneDX 1.5 JSON SBOM dictionary and return `(sbom, compliance_errors)`."""
    root_pyproject = _load_toml(repo_root / "pyproject.toml")
    project = root_pyproject.get("project") or {}
    core_name = str(project.get("name") or "karius-academic-system")
    core_version = str(project.get("version") or "0.0.0")
    core_desc = str(project.get("description") or "")
    core_license = str(project.get("license") or "LicenseRef-KAS-Dual-Track")
    core_purl = _make_purl(core_name, core_version)

    root_component: Dict[str, Any] = {
        "type": "application",
        "bom-ref": core_purl,
        "name": core_name,
        "version": core_version,
        "purl": core_purl,
        "description": core_desc,
        "licenses": _license_entry(core_license),
        "externalReferences": _collect_external_refs(project.get("urls") or {}),
    }

    components: List[Dict[str, Any]] = [
        {
            "type": "library",
            "bom-ref": f"{core_purl}#core",
            "name": core_name,
            "version": core_version,
            "purl": core_purl,
            "description": core_desc,
            "licenses": _license_entry(core_license),
            "properties": [{"name": "kas:track", "value": "track-1-proprietary"}],
        }
    ]
    ssot_ver = _read_ssot_version(repo_root)
    ssot_ref = f"pkg:generic/kas-digitizer-ssot@{ssot_ver}"
    components.append(
        {
            "type": "data",
            "bom-ref": ssot_ref,
            "name": "kas-digitizer-ssot",
            "version": ssot_ver,
            "purl": ssot_ref,
            "description": "KAS Digitizer SSOT (Apache-2.0 Track 2: Canonical IR, skills, adapters, prompt compiler).",
            "licenses": _license_entry("Apache-2.0"),
            "properties": [
                {"name": "kas:track", "value": "track-2-apache-2.0"},
                {"name": "kas:path", "value": "digitizer_ssot"},
            ],
        }
    )
    dependency_graph: Dict[str, set[str]] = {core_purl: {f"{core_purl}#core", ssot_ref}}
    ext_deps: Dict[str, Dict[str, Any]] = {}

    def _record_dep(raw_spec: str, group_tag: str, parent_ref: str) -> None:
        norm, spec = parse_requirement(raw_spec)
        if not norm or norm == normalize_pkg_name(core_name):
            return
        entry = ext_deps.setdefault(norm, {"name": norm, "specifiers": set(), "groups": set(), "raw_specs": set()})
        if spec:
            entry["specifiers"].add(spec)
        entry["groups"].add(group_tag)
        entry["raw_specs"].add(raw_spec.strip())
        dependency_graph.setdefault(parent_ref, set()).add(_make_purl(norm))

    for dep in project.get("dependencies") or []:
        _record_dep(str(dep), "core", f"{core_purl}#core")
    for group_name, specs in sorted((project.get("optional-dependencies") or {}).items()):
        for dep in specs or []:
            _record_dep(str(dep), f"optional:{group_name}", f"{core_purl}#core")

    _add_plugin_components(repo_root, core_purl, components, dependency_graph, _record_dep)
    _emit_third_party_components(ext_deps, components)

    serial_uuid = uuid.uuid5(uuid.NAMESPACE_URL, f"https://github.com/kariusnocr/karius-academic-system/sbom/{core_version}")
    sbom: Dict[str, Any] = {
        "bomFormat": "CycloneDX",
        "specVersion": CYCLONEDX_SPEC_VERSION,
        "serialNumber": f"urn:uuid:{serial_uuid}",
        "version": 1,
        "metadata": {
            "timestamp": dt.datetime.now(dt.UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
            "tools": [{"vendor": "kariusnocr", "name": "kas-sbom-generator", "version": core_version}],
            "component": root_component,
        },
        "components": components,
        "dependencies": [{"ref": ref, "dependsOn": sorted(deps)} for ref, deps in sorted(dependency_graph.items())],
    }
    return sbom, verify_sbom_compliance(sbom, repo_root=repo_root)


def _check_sbom_components(components: List[Any]) -> List[str]:
    errors: List[str] = []
    for comp in components:
        cname = normalize_pkg_name(str(comp.get("name") or ""))
        if cname in BANNED_PACKAGES or "pymupdf" in cname:
            errors.append(f"[LICENSE] Banned copyleft package detected in SBOM: {comp.get('name')}")
        for lic_wrap in comp.get("licenses") or []:
            lic = lic_wrap.get("license") if isinstance(lic_wrap, dict) else {}
            if not isinstance(lic, dict):
                continue
            for field in ("id", "name"):
                val = str(lic.get(field) or "")
                if val and STRONG_COPYLEFT_RE.search(val):
                    errors.append(
                        f"[LICENSE] Strong copyleft license '{val}' detected on component '{comp.get('name')}'"
                    )
    return errors


def _check_repo_manifests(repo_root: Path) -> List[str]:
    errors: List[str] = []
    toml_files = [repo_root / "pyproject.toml"]
    plugins_dir = repo_root / "plugins"
    if plugins_dir.is_dir():
        toml_files.extend(sorted(plugins_dir.glob("*/pyproject.toml")))
    for tf in toml_files:
        if not tf.is_file():
            continue
        rel = tf.relative_to(repo_root).as_posix()
        raw = tf.read_text(encoding="utf-8")
        if m_ban := BANNED_PACKAGES_RE.search(raw):
            errors.append(f"[LICENSE] Banned package '{m_ban.group(0)}' referenced in {rel}")
        data = tomllib.loads(raw)
        lic_field = data.get("project", {}).get("license")
        lic_text = lic_field.get("text", "") if isinstance(lic_field, dict) else str(lic_field or "")
        if lic_text and STRONG_COPYLEFT_RE.search(lic_text):
            errors.append(f"[LICENSE] Strong copyleft license '{lic_text}' declared in {rel}")
    return errors


def verify_sbom_compliance(sbom: Dict[str, Any], *, repo_root: Path | None = None) -> List[str]:
    """Validate CycloneDX 1.5 structure and enforce zero strong-copyleft (AGPL/GPL/pymupdf) policy."""
    errors: List[str] = []
    if sbom.get("bomFormat") != "CycloneDX":
        errors.append("[SBOM] bomFormat must be 'CycloneDX'")
    if sbom.get("specVersion") != CYCLONEDX_SPEC_VERSION:
        errors.append(f"[SBOM] specVersion must be '{CYCLONEDX_SPEC_VERSION}'")
    if not isinstance(sbom.get("metadata", {}).get("component"), dict):
        errors.append("[SBOM] metadata.component is missing")
    components = sbom.get("components")
    if not isinstance(components, list) or not components:
        errors.append("[SBOM] components list is empty")
        return errors

    errors.extend(_check_sbom_components(components))
    if repo_root is not None:
        errors.extend(_check_repo_manifests(repo_root))
    return errors


def _atomic_write_json(target: Path, payload: Dict[str, Any]) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".tmp", dir=str(target.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
        os.replace(tmp_path, target)
    except Exception:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        raise


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Generate a CycloneDX 1.5 JSON SBOM and verify Dual-Track zero-copyleft compliance."
    )
    parser.add_argument("--output", "-o", default="", help="Output path for CycloneDX 1.5 JSON SBOM")
    parser.add_argument(
        "--verify-only",
        action="store_true",
        help="Validate SBOM generation and license compliance without writing an output file",
    )
    parser.add_argument(
        "--repo-root",
        default=str(REPO_ROOT),
        help="Repository root directory (default: detected KAS root)",
    )
    args = parser.parse_args(list(argv) if argv is not None else None)

    root = Path(args.repo_root).expanduser().resolve()
    sbom, errors = build_sbom(root)

    if errors:
        print("KAS CYCLONEDX SBOM & LICENSE COMPLIANCE FAILED:", file=sys.stderr)
        for err in errors:
            print(f"  - {err}", file=sys.stderr)
        return 1

    comp_count = len(sbom.get("components") or [])
    ver = sbom["metadata"]["component"]["version"]

    if args.verify_only:
        print(
            f"[PASS] KAS v{ver} CycloneDX {CYCLONEDX_SPEC_VERSION} SBOM verified: "
            f"{comp_count} components, 0 strong-copyleft (AGPL/GPL/pymupdf) violations."
        )
        return 0

    if args.output:
        out_path = Path(args.output).expanduser().resolve()
        _atomic_write_json(out_path, sbom)
        print(
            f"[OK] Wrote CycloneDX {CYCLONEDX_SPEC_VERSION} SBOM for KAS v{ver} "
            f"({comp_count} components) -> {out_path}"
        )
    else:
        print(json.dumps(sbom, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env python3
"""Deterministic 10-Asset KAS Release Builder, Guardrail Verifier & Release Notes Renderer (100% stdlib)."""

from __future__ import annotations

import argparse
import gzip
import hashlib
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import tomllib
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

REPO_ROOT = Path(__file__).resolve().parents[1]
DETERMINISTIC_ZIP_TIME: Tuple[int, int, int, int, int, int] = (1980, 1, 1, 0, 0, 0)
MAX_TOTAL_BYTES = 3 * 1024 * 1024
FORBIDDEN_BINARY_EXTS = frozenset({".exe", ".dmg", ".apk", ".msix", ".gguf", ".onnx", ".bin", ".safetensors", ".dll", ".so"})
SKIP_NAMES = frozenset({"__pycache__", ".DS_Store"})
SKIP_EXTS = frozenset({".pyc", ".pyo"})


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _load_module(path: Path, mod_name: str) -> Any:
    spec = importlib.util.spec_from_file_location(mod_name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Cannot load module from {path}")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[mod_name] = mod
    spec.loader.exec_module(mod)
    return mod


def read_pyproject_version(repo_root: Path) -> str:
    data = tomllib.loads((repo_root / "pyproject.toml").read_text(encoding="utf-8"))
    return str((data.get("project") or {}).get("version") or "").strip()


def normalize_pep440_version(version: str) -> str:
    """Normalize SemVer-style pre-release strings (e.g. `2.0.0-rc.1`) to PEP 440 (`2.0.0rc1`)."""
    raw = str(version or "").strip().lstrip("v")
    m = re.match(
        r"^(\d+\.\d+\.\d+)(?:[-.]?(alpha|a|beta|b|rc|c|pre|preview|dev|post)[-.]?(\d+))?$",
        raw,
        re.IGNORECASE,
    )
    if not m:
        return raw
    base, tag, num = m.group(1), m.group(2), m.group(3)
    if not tag:
        return base
    low = tag.lower()
    if low in {"alpha", "a"}:
        return f"{base}a{num}"
    if low in {"beta", "b"}:
        return f"{base}b{num}"
    if low in {"rc", "c", "pre", "preview"}:
        return f"{base}rc{num}"
    if low == "dev":
        return f"{base}.dev{num}"
    return f"{base}.post{num}"


def expected_asset_specs(version: str) -> List[Dict[str, str]]:
    """Return canonical ordered specifications for the exact 10 standardized release assets."""
    dist_ver = normalize_pep440_version(version)
    return [
        {"name": f"karius_academic_system-{dist_ver}-py3-none-any.whl", "role": "core_wheel", "license_track": "Track-1-Proprietary"},
        {"name": f"karius_academic_system-{dist_ver}.tar.gz", "role": "core_sdist", "license_track": "Track-1-Proprietary"},
        {"name": f"kas_plugin_cloud_backends-{dist_ver}-py3-none-any.whl", "role": "plugin_cloud_backends", "license_track": "Track-1-Proprietary"},
        {"name": f"kas_plugin_publishers-{dist_ver}-py3-none-any.whl", "role": "plugin_publishers", "license_track": "Track-1-Proprietary"},
        {"name": f"kas-digitizer-compact-v{version}.zip", "role": "ssot_compact", "license_track": "Track-2-Apache-2.0"},
        {"name": f"kas-digitizer-advanced-v{version}.zip", "role": "ssot_advanced", "license_track": "Track-2-Apache-2.0"},
        {"name": f"kas-agent-starter-v{version}.zip", "role": "agent_starter", "license_track": "Dual-Track"},
        {"name": f"kas-sbom-v{version}.cdx.json", "role": "sbom_cyclonedx", "license_track": "Metadata"},
        {"name": f"kas-release-manifest-v{version}.json", "role": "release_manifest", "license_track": "Metadata"},
        {"name": f"SHA256SUMS-v{version}.txt", "role": "checksums", "license_track": "Metadata"},
    ]


def write_deterministic_zip(entries: Mapping[str, bytes], out_zip: Path) -> Path:
    """Write a bit-for-bit reproducible ZIP archive with fixed 1980 timestamps and sorted POSIX paths."""
    out_zip.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out_zip, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for arcname in sorted(entries.keys()):
            clean = arcname.replace("\\", "/").lstrip("/")
            parts = clean.split("/")
            if any(p in SKIP_NAMES for p in parts) or Path(clean).suffix.lower() in SKIP_EXTS:
                continue
            zinfo = zipfile.ZipInfo(filename=clean, date_time=DETERMINISTIC_ZIP_TIME)
            zinfo.compress_type = zipfile.ZIP_DEFLATED
            zinfo.create_system = 3
            zinfo.external_attr = 0o100644 << 16
            zf.writestr(zinfo, entries[arcname], compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
    with zipfile.ZipFile(out_zip, "r") as zf:
        bad = zf.testzip()
        if bad is not None:
            raise RuntimeError(f"ZIP CRC failure in {out_zip}: {bad}")
    return out_zip


def _collect_dir_entries(src_dir: Path) -> Dict[str, bytes]:
    entries: Dict[str, bytes] = {}
    for p in sorted(src_dir.rglob("*"), key=lambda x: x.relative_to(src_dir).as_posix()):
        if not p.is_file():
            continue
        rel = p.relative_to(src_dir)
        if set(rel.parts) & SKIP_NAMES or p.suffix.lower() in SKIP_EXTS:
            continue
        entries[rel.as_posix()] = p.read_bytes()
    return entries


def _build_ssot_zips(repo_root: Path, out_dir: Path, version: str) -> Tuple[str, str]:
    compiler = _load_module(repo_root / "digitizer_ssot" / "compiler" / "kas_dist_compiler.py", "_kas_ssot_compiler")
    ssot_ver = str(compiler.read_ssot_version())
    ir_ver = str(compiler.CANONICAL_IR_VERSION)
    prompts = compiler._build_text_prompts(ssot_ver)
    ssot_license = repo_root / "digitizer_ssot" / "LICENSE"

    with tempfile.TemporaryDirectory(prefix="kas_rel_ssot_") as tmp:
        stage = Path(tmp)
        compact_dir = compiler._assemble_edition_tree("compact", stage, ssot_ver)
        compiler._run_edition_validator(compact_dir)
        compact_entries = _collect_dir_entries(compact_dir)
        if ssot_license.is_file():
            compact_entries["LICENSE"] = ssot_license.read_bytes()
        for fname, content in sorted(prompts.items()):
            compact_entries[f"prompts/text/{fname}"] = (content + "\n").encode("utf-8")
        write_deterministic_zip(compact_entries, out_dir / f"kas-digitizer-compact-v{version}.zip")

        adv_dir = compiler._assemble_edition_tree("advanced", stage, ssot_ver)
        compiler._run_edition_validator(adv_dir)
        adv_entries = _collect_dir_entries(adv_dir)
        if ssot_license.is_file():
            adv_entries["LICENSE"] = ssot_license.read_bytes()
        write_deterministic_zip(adv_entries, out_dir / f"kas-digitizer-advanced-v{version}.zip")

    return ssot_ver, ir_ver


def _build_agent_starter_zip(repo_root: Path, out_dir: Path, version: str) -> Path:
    entries: Dict[str, bytes] = {}
    static_files = (
        ".mcp.json",
        ".codex/config.toml.example",
        "CLAUDE.md",
        "LICENSE",
        "THIRD_PARTY_NOTICES.md",
        "digitizer_ssot/LICENSE",
        "digitizer_ssot/LICENSE-NOTICE.md",
        "python_mcp_hub/README.md",
        "examples/README.md",
    )
    for rel in static_files:
        p = repo_root / rel
        if p.is_file():
            entries[rel] = p.read_bytes()
    cfg_dir = repo_root / "python_mcp_hub" / "configs"
    if cfg_dir.is_dir():
        for p in sorted(cfg_dir.glob("*")):
            if p.is_file():
                entries[p.relative_to(repo_root).as_posix()] = p.read_bytes()
    ex_dir = repo_root / "examples"
    if ex_dir.is_dir():
        for p in sorted(ex_dir.glob("*.py")):
            if p.is_file():
                entries[p.relative_to(repo_root).as_posix()] = p.read_bytes()
    return write_deterministic_zip(entries, out_dir / f"kas-agent-starter-v{version}.zip")


def _write_dry_run_python_dists(out_dir: Path, version: str) -> None:
    """Create lightweight valid PEP-427/PEP-517 dry-run placeholders when building in dry-run with mismatched version."""
    dist_ver = normalize_pep440_version(version)
    for dist_name in ("karius_academic_system", "kas_plugin_cloud_backends", "kas_plugin_publishers"):
        meta = f"Metadata-Version: 2.1\nName: {dist_name.replace('_', '-')}\nVersion: {dist_ver}\n".encode()
        whl_meta = b"Wheel-Version: 1.0\nGenerator: kas-dry-run\nRoot-Is-Purelib: true\nTag: py3-none-any\n"
        entries = {f"{dist_name}-{dist_ver}.dist-info/METADATA": meta, f"{dist_name}-{dist_ver}.dist-info/WHEEL": whl_meta}
        write_deterministic_zip(entries, out_dir / f"{dist_name}-{dist_ver}-py3-none-any.whl")
    sdist_path = out_dir / f"karius_academic_system-{dist_ver}.tar.gz"
    pkg_info = f"Metadata-Version: 2.1\nName: karius-academic-system\nVersion: {dist_ver}\n".encode()
    with sdist_path.open("wb") as raw_fh, gzip.GzipFile(filename="", mode="wb", fileobj=raw_fh, mtime=315532800) as gz_fh, tarfile.open(fileobj=gz_fh, mode="w") as tf:
        ti = tarfile.TarInfo(name=f"karius_academic_system-{dist_ver}/PKG-INFO")
        ti.size = len(pkg_info)
        ti.mtime = 315532800
        tf.addfile(ti, io.BytesIO(pkg_info))


def _build_python_dists(repo_root: Path, out_dir: Path, version: str, *, dry_run: bool) -> None:
    proj_ver = read_pyproject_version(repo_root)
    has_build = importlib.util.find_spec("build") is not None
    if dry_run and (not has_build or normalize_pep440_version(proj_ver) != normalize_pep440_version(version)):
        _write_dry_run_python_dists(out_dir, version)
        return
    if not has_build:
        raise RuntimeError("Python `build` package is required (install with `pip install build`).")
    has_setuptools = importlib.util.find_spec("setuptools") is not None
    use_no_iso = has_setuptools and (dry_run or os.environ.get("KAS_BUILD_NO_ISOLATION") == "1")
    flags = ["--no-isolation"] if use_no_iso else []
    cmds = [
        [sys.executable, "-m", "build", *flags, "--outdir", str(out_dir), str(repo_root)],
        [sys.executable, "-m", "build", *flags, "--wheel", "--outdir", str(out_dir), str(repo_root / "plugins" / "kas-plugin-cloud-backends")],
        [sys.executable, "-m", "build", *flags, "--wheel", "--outdir", str(out_dir), str(repo_root / "plugins" / "kas-plugin-publishers")],
    ]
    for cmd in cmds:
        proc = subprocess.run(cmd, cwd=str(repo_root), capture_output=True, text=True, check=False)
        if proc.returncode != 0:
            raise RuntimeError(f"Build failed ({' '.join(cmd)}):\n{proc.stdout}\n{proc.stderr}")


def _write_sbom(repo_root: Path, out_dir: Path, version: str) -> Path:
    sbom_mod = _load_module(repo_root / "scripts" / "generate_sbom.py", "_kas_sbom_gen")
    sbom, errors = sbom_mod.build_sbom(repo_root)
    if errors:
        raise RuntimeError("SBOM compliance errors: " + "; ".join(errors))
    out_path = out_dir / f"kas-sbom-v{version}.cdx.json"
    out_path.write_text(json.dumps(sbom, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return out_path


def _check_ssot_zip_contents(zpath: Path, version: str, names: List[str]) -> List[str]:
    errs: List[str] = []
    if zpath.name == f"kas-digitizer-advanced-v{version}.zip":
        adv_skills = [n for n in names if n.startswith("skills/") and n.endswith("/SKILL.md")]
        if len(adv_skills) != 23:
            errs.append(f"[SSOT] Advanced ZIP expected 23 specialist skills, found {len(adv_skills)}")
        errs.extend(
            f"[SSOT] Missing '{req}' in {zpath.name}"
            for req in ("LICENSE", "tests/validate_package.py", "manifest.json")
            if req not in names
        )
        errs.extend(
            f"[SSOT] Missing directory '{req_dir}' in {zpath.name}"
            for req_dir in ("schemas/", "references/", "templates/", "tools/", "platform-adapters/")
            if not any(n.startswith(req_dir) for n in names)
        )
    elif zpath.name == f"kas-digitizer-compact-v{version}.zip":
        c_skills = [n for n in names if n.startswith("skills/") and n.endswith("/SKILL.md")]
        prompts = [n for n in names if n.startswith("prompts/text/KAS-") and n.endswith(".txt")]
        if len(c_skills) != 8:
            errs.append(f"[SSOT] Compact ZIP expected 8 skills, found {len(c_skills)}")
        if len(prompts) != 4:
            errs.append(f"[SSOT] Compact ZIP expected 4 text prompt packs, found {len(prompts)}")
        if "LICENSE" not in names:
            errs.append(f"[SSOT] Missing 'LICENSE' in {zpath.name}")
    return errs


def _check_deterministic_zip(zpath: Path, version: str) -> List[str]:
    errs: List[str] = []
    with zipfile.ZipFile(zpath, "r") as zf:
        bad = zf.testzip()
        if bad is not None:
            errs.append(f"[ZIP] Corrupted entry in {zpath.name}: {bad}")
        names = zf.namelist()
        if names != sorted(names):
            errs.append(f"[ZIP] Non-sorted entry order in {zpath.name}")
        for info in zf.infolist():
            parts = info.filename.split("/")
            if any(p in SKIP_NAMES for p in parts) or Path(info.filename).suffix.lower() in SKIP_EXTS:
                errs.append(f"[ZIP] Forbidden cache/junk entry in {zpath.name}: {info.filename}")
            if Path(info.filename).suffix.lower() in FORBIDDEN_BINARY_EXTS:
                errs.append(f"[BINARY] Forbidden binary inside {zpath.name}: {info.filename}")
            if info.date_time != DETERMINISTIC_ZIP_TIME:
                errs.append(f"[ZIP] Non-deterministic timestamp in {zpath.name}: {info.filename} -> {info.date_time}")
                break
        errs.extend(_check_ssot_zip_contents(zpath, version, names))
    return errs


def _verify_sha256sums(out_dir: Path, version: str, expected: List[str]) -> List[str]:
    sums_path = out_dir / f"SHA256SUMS-v{version}.txt"
    if not sums_path.is_file():
        return [f"[SHA256] Missing {sums_path.name}"]
    errors: List[str] = []
    parsed_sums: Dict[str, str] = {}
    for line in sums_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        parts = line.split("  ", 1)
        if len(parts) != 2:
            errors.append(f"[SHA256] Malformed checksum line: {line}")
            continue
        parsed_sums[parts[1].strip()] = parts[0].strip()
    expected_hashed = [n for n in expected if n != sums_path.name]
    if set(parsed_sums.keys()) != set(expected_hashed):
        errors.append(f"[SHA256] Checksum file must cover exact 9 assets, found {len(parsed_sums)}")
    for name, expected_hex in parsed_sums.items():
        target = out_dir / name
        if not target.is_file():
            errors.append(f"[SHA256] Missing target file referenced in checksums: {name}")
        elif sha256_file(target) != expected_hex:
            errors.append(f"[SHA256] Digest mismatch for {name}")
    return errors


def verify_release_assets(out_dir: Path, version: str) -> List[str]:
    """Enforce all 5 CI release packaging guardrails on `out_dir`."""
    errors: List[str] = []
    expected = [spec["name"] for spec in expected_asset_specs(version)]
    actual = sorted(p.name for p in out_dir.iterdir() if p.is_file())
    if len(actual) != 10 or set(actual) != set(expected):
        errors.append(f"[COUNT] Expected exact 10 standardized assets {sorted(expected)}, got {len(actual)}: {actual}")

    total_size = sum((out_dir / name).stat().st_size for name in actual)
    if total_size >= MAX_TOTAL_BYTES:
        errors.append(f"[SIZE] Total release size {total_size} bytes exceeded < {MAX_TOTAL_BYTES} bytes (3.0 MB)")

    for name in actual:
        fpath = out_dir / name
        if fpath.suffix.lower() in FORBIDDEN_BINARY_EXTS:
            errors.append(f"[BINARY] Forbidden binary artifact in release_assets: {name}")
        if fpath.suffix.lower() == ".zip":
            errors.extend(_check_deterministic_zip(fpath, version))

    errors.extend(_verify_sha256sums(out_dir, version, expected))
    return errors


def render_release_notes(manifest: Mapping[str, Any], tag: str) -> str:
    """Render standardized Markdown release notes starting with the 4-row user download table."""
    ver = str(manifest.get("version") or tag.lstrip("v"))
    dist_ver = normalize_pep440_version(ver)
    ssot_ver = str(manifest.get("ssot_version") or ver)
    ir_ver = str(manifest.get("ir_version") or "2.0.0")
    rqi = manifest.get("rqi_scorecard") if isinstance(manifest.get("rqi_scorecard"), dict) else {}

    lines = [
        f"# Karius Academic System (KAS {tag})",
        "",
        "## Tôi nên tải tệp nào?",
        "",
        "| Nhóm người dùng | Tệp khuyến nghị | Track bản quyền | Ghi chú sử dụng |",
        "| --- | --- | --- | --- |",
        f"| **1. Người dùng CLI / MCP / Python** | `karius_academic_system-{dist_ver}-py3-none-any.whl` (+ `.tar.gz`) | Track 1 (Proprietary) | Cài 1 dòng qua `pip` / `uvx`; chạy lõi Pure-Python & MCP 2026-07-28 |",
        f"| **2. Mở rộng Cloud & Xuất bản** | `kas_plugin_cloud_backends-{dist_ver}-py3-none-any.whl`, `kas_plugin_publishers-{dist_ver}-py3-none-any.whl` | Track 1 (Proprietary) | 2 plugin chính thức: WebDAV/S3/R2/rclone và PPTX/EPUB 3/LaTeX/ODT |",
        f"| **3. AI Web & Coding IDEs (SSOT)** | `kas-digitizer-compact-v{ver}.zip`, `kas-digitizer-advanced-v{ver}.zip`, `kas-agent-starter-v{ver}.zip` | Track 2 (Apache-2.0) / Dual-Track | Compact (8 skills + 4 prompts), Advanced (23 skills + IR `{ir_ver}`), Starter MCP configs |",
        f"| **4. Kiểm toán & Xác minh Toàn vẹn** | `kas-sbom-v{ver}.cdx.json`, `kas-release-manifest-v{ver}.json`, `SHA256SUMS-v{ver}.txt` | Metadata công khai | CycloneDX 1.5 SBOM (0 AGPL/GPL), manifest máy đọc & SHA-256 |",
        "",
        "## Cài Đặt Nhanh (1 Dòng)",
        "",
        "```bash",
        f"pip install karius-academic-system=={dist_ver}",
        "# Hoặc chạy trực tiếp không cần cài môi trường cố định:",
        f"uvx --from karius-academic-system=={dist_ver} kas version",
        "```",
        "",
    ]
    if rqi:
        delta = rqi.get("delta_regression") or {}
        lines.extend([
            "## Tóm Tắt Đánh Giá Chất Lượng Phát Hành (KAS RQI)",
            "",
            "| Chỉ số | Giá trị |",
            "| --- | --- |",
            f"| **RQI Score & Grade** | `{rqi.get('rqi_score', 'N/A')} / 100` — **`{rqi.get('grade', 'N/A')}`** |",
            f"| **Hard Blockers** | `{rqi.get('hard_blockers_passed', 0)}/{rqi.get('hard_blockers_total', 7)}` PASS |",
            f"| **Delta Regression vs `{delta.get('baseline_version', 'N/A')}`** | `{'PASS' if delta.get('passed') else 'FAIL'}` |",
            f"| **Digitizer SSOT / Canonical IR** | `v{ssot_ver}` / `IR {ir_ver}` |",
            "",
        ])
    lines.extend([
        "## Xác Minh Toàn Vẹn & Chứng Thực Chuỗi Cung Ứng",
        "",
        "```bash",
        f"sha256sum -c SHA256SUMS-v{ver}.txt",
        f"gh attestation verify karius_academic_system-{dist_ver}-py3-none-any.whl --repo kariusnocr/karius-academic-system",
        "```",
        "",
    ])
    return "\n".join(lines)


def build_release_assets(
    repo_root: Path,
    version: str,
    out_dir: Path,
    *,
    rqi_scorecard: Optional[Dict[str, Any]] = None,
    dry_run: bool = False,
    verify: bool = True,
) -> Tuple[Dict[str, Any], List[str]]:
    """Build all 10 standardized release assets into `out_dir`, verify guardrails, and return `(manifest, errors)`."""
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    _build_python_dists(repo_root, out_dir, version, dry_run=dry_run)
    ssot_ver, ir_ver = _build_ssot_zips(repo_root, out_dir, version)
    _build_agent_starter_zip(repo_root, out_dir, version)
    _write_sbom(repo_root, out_dir, version)

    manifest_name = f"kas-release-manifest-v{version}.json"
    sums_name = f"SHA256SUMS-v{version}.txt"
    assets_list: List[Dict[str, Any]] = []
    for spec in expected_asset_specs(version):
        name = spec["name"]
        fpath = out_dir / name
        if name in {manifest_name, sums_name}:
            assets_list.append({**spec, "size_bytes": 0, "sha256": None})
        else:
            assets_list.append({**spec, "size_bytes": fpath.stat().st_size, "sha256": sha256_file(fpath)})

    manifest: Dict[str, Any] = {
        "schema_version": "1.0.0",
        "version": version,
        "tag": f"v{version}",
        "ssot_version": ssot_ver,
        "ir_version": ir_ver,
        "min_python": ">=3.11",
        "dry_run": dry_run,
        "asset_count": len(assets_list),
        "rqi_scorecard": rqi_scorecard or {},
        "assets": assets_list,
    }
    manifest_path = out_dir / manifest_name
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    hashed_names = [spec["name"] for spec in expected_asset_specs(version) if spec["name"] != sums_name]
    sums_lines = [f"{sha256_file(out_dir / n)}  {n}" for n in hashed_names]
    (out_dir / sums_name).write_text("\n".join(sums_lines) + "\n", encoding="utf-8")

    errors = verify_release_assets(out_dir, version) if verify else []
    return manifest, errors


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Build and verify the deterministic 10-asset KAS release set.")
    ap.add_argument("--version", default="", help="Release version X.Y.Z (default: [project].version in pyproject.toml)")
    ap.add_argument("--out-dir", default="release_assets", help="Output directory (ignored in --dry-run unless needed)")
    ap.add_argument("--rqi-json", default="", help="Optional path to RQI scorecard JSON from scripts/evaluate_release.py")
    ap.add_argument("--dry-run", action="store_true", help="Build and verify all 10 assets in an isolated temporary directory")
    ap.add_argument("--verify", action="store_true", help="Enforce all 5 CI guardrails (always enabled in --dry-run)")
    ap.add_argument("--notes-out", default="", help="Optional path to write rendered Markdown release notes")
    ap.add_argument("--repo-root", default=str(REPO_ROOT), help="Repository root directory")
    args = ap.parse_args(list(argv) if argv is not None else None)

    root = Path(args.repo_root).expanduser().resolve()
    version = str(args.version or read_pyproject_version(root)).lstrip("v").strip()
    rqi_data: Optional[Dict[str, Any]] = None
    if args.rqi_json:
        rqi_data = json.loads(Path(args.rqi_json).expanduser().resolve().read_text(encoding="utf-8"))

    do_verify = bool(args.verify or args.dry_run)
    if args.dry_run:
        with tempfile.TemporaryDirectory(prefix="kas_release_dryrun_") as tmp:
            manifest, errors = build_release_assets(root, version, Path(tmp), rqi_scorecard=rqi_data, dry_run=True, verify=do_verify)
            total_bytes = sum(p.stat().st_size for p in Path(tmp).iterdir() if p.is_file())
    else:
        out_dir = Path(args.out_dir).expanduser().resolve()
        manifest, errors = build_release_assets(root, version, out_dir, rqi_scorecard=rqi_data, dry_run=False, verify=do_verify)
        total_bytes = sum(p.stat().st_size for p in out_dir.iterdir() if p.is_file())

    if errors:
        print("KAS RELEASE ASSET GUARDRAILS FAILED:", file=sys.stderr)
        for err in errors:
            print(f"  - {err}", file=sys.stderr)
        return 1

    if args.notes_out:
        notes = render_release_notes(manifest, f"v{version}")
        np = Path(args.notes_out).expanduser().resolve()
        np.parent.mkdir(parents=True, exist_ok=True)
        np.write_text(notes, encoding="utf-8")

    print(f"[PASS] Built {manifest['asset_count']} deterministic release assets for KAS v{version} ({total_bytes / 1024.0:.1f} KB, dry_run={args.dry_run}).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

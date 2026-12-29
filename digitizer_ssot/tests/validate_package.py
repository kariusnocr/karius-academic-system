#!/usr/bin/env python3
"""Dependency-free structural validator for KAS Digitizer Studio SSOT & packages (v1.0.0 Genesis)."""
import json
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
errors, warnings = [], []


def load_json(path: pathlib.Path, label: str):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        errors.append(f"invalid JSON {label}: {exc}")
        return None


is_packaged = (ROOT / "manifest.json").is_file()
manifest_path = (
    ROOT / "manifest.json"
    if is_packaged
    else ROOT / "editions" / "advanced" / "manifest.json"
)
manifest = load_json(manifest_path, str(manifest_path.relative_to(ROOT))) or {}

version_file = ROOT / "VERSION"
if not version_file.exists():
    errors.append("missing VERSION file")
elif version_file.read_text(encoding="utf-8").strip() != manifest.get("version"):
    errors.append("VERSION does not match manifest version")

# Forbid leaked Python bytecode / __pycache__ artifacts inside packaged distributions
# (in source-tree mode, ignore only Python runtime caches inside compiler/ and subprograms_core/).
_SOURCE_CACHE_EXEMPT = {"compiler", "subprograms_core"}
for bad_artifact in ROOT.rglob("*"):
    if bad_artifact.name == "__pycache__" or bad_artifact.suffix in {".pyc", ".pyo"}:
        rel_parts = bad_artifact.relative_to(ROOT).parts
        if not is_packaged and rel_parts and rel_parts[0] in _SOURCE_CACHE_EXEMPT:
            continue
        errors.append(f"forbidden build artifact in package: {bad_artifact.relative_to(ROOT)}")

names, paths = set(), set()
for item in manifest.get("specialist_skills", []):
    name, rel = item.get("name"), item.get("path")
    if not name or name in names:
        errors.append(f"missing or duplicate skill name: {name}")
    names.add(name)
    if not rel or rel in paths:
        errors.append(f"missing or duplicate skill path: {rel}")
    paths.add(rel)
    f = ROOT / rel if rel else ROOT / "__missing__"
    if not f.is_file():
        errors.append(f"missing skill file: {rel}")
        continue
    txt = f.read_text(encoding="utf-8")
    if not txt.startswith("---\n") or not re.match(r"^---\n.*?\n---\n", txt, flags=re.S):
        errors.append(f"missing/malformed frontmatter: {rel}")
    if len(txt.strip()) < 250:
        warnings.append(f"very short skill: {rel}")

# Verify Compact edition respects its 8-skill budget and Advanced respects its 24-skill ceiling.
if manifest.get("distribution") == "compact" or "compact" in str(manifest.get("name", "")).lower():
    if len(names) > 8:
        errors.append(f"Compact edition exceeded 8-skill budget: {len(names)}")
elif manifest.get("distribution") == "advanced":
    if len(names) > 24:
        errors.append(f"Advanced edition exceeded 24-skill ceiling: {len(names)}")

# Verify no undeclared skill directories exist in the packaged skills/ folder.
skills_root = ROOT / "skills"
if skills_root.is_dir():
    declared_dirs = {pathlib.Path(rel).parent.name for rel in paths if rel}
    actual_dirs = {d.name for d in skills_root.iterdir() if d.is_dir()}
    undeclared = sorted(actual_dirs - declared_dirs)
    if undeclared:
        errors.append(f"undeclared skill directories in package: {', '.join(undeclared)}")

# In SSOT source-tree mode, also validate Compact edition manifest and VERSION parity.
if not is_packaged and (ROOT / "editions" / "compact" / "manifest.json").is_file():
    compact_root = ROOT / "editions" / "compact"
    c_manifest = load_json(compact_root / "manifest.json", "editions/compact/manifest.json") or {}
    c_ver = (compact_root / "VERSION").read_text(encoding="utf-8").strip() if (compact_root / "VERSION").is_file() else ""
    if c_ver != manifest.get("version") or c_manifest.get("version") != manifest.get("version"):
        errors.append("Compact VERSION/manifest.json does not match SSOT VERSION")
    c_skills = c_manifest.get("specialist_skills", [])
    if len(c_skills) > 8:
        errors.append(f"Compact edition exceeded 8-skill budget: {len(c_skills)}")
    for item in c_skills:
        sf = compact_root / str(item.get("path", ""))
        if not sf.is_file():
            errors.append(f"missing compact skill file: {item.get('path')}")

integration_doc = ROOT / "integrations" / "adaptive-intelligence" / "INTEGRATION.md"
if not integration_doc.is_file():
    errors.append("missing integrations/adaptive-intelligence/INTEGRATION.md")

for folder in ("schemas", "templates"):
    folder_path = ROOT / folder
    if folder_path.is_dir():
        for f in folder_path.glob("*.json"):
            load_json(f, f"{folder}/{f.name}")

refs_dir = ROOT / "references"
if refs_dir.is_dir():
    for ref in refs_dir.glob("*.md"):
        for target in re.findall(r"\]\(([^)]+)\)", ref.read_text(encoding="utf-8")):
            if not target.startswith(("http://", "https://", "#")) and not (ref.parent / target).exists():
                errors.append(f"broken relative link in {ref.name}: {target}")

for rel in (
    "tests/evaluation-cases.jsonl",
    "tests/security-cases.jsonl",
    "tests/plan-cases.jsonl",
    "tests/adaptive-behavioral-cases.jsonl",
):
    f = ROOT / rel
    if f.exists():
        for line_no, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
            if not line.strip():
                continue
            try:
                json.loads(line)
            except Exception as exc:
                errors.append(f"invalid JSONL {rel}:{line_no}: {exc}")

print(f"Package version: {manifest.get('version')}")
print(f"Skills declared: {len(names)}")
print(f"Schema files: {len(list((ROOT / 'schemas').glob('*.json'))) if (ROOT / 'schemas').is_dir() else 0}")
print(f"Template JSON files: {len(list((ROOT / 'templates').glob('*.json'))) if (ROOT / 'templates').is_dir() else 0}")
for w in warnings:
    print("WARN:", w)
for e in errors:
    print("ERROR:", e)
print("RESULT:", "PASS" if not errors else "FAIL")
sys.exit(1 if errors else 0)

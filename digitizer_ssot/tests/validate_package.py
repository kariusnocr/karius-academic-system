#!/usr/bin/env python3
"""Dependency-free structural validator for a KAS Digitizer Studio package."""
import json, pathlib, re, sys
ROOT = pathlib.Path(__file__).resolve().parents[1]
errors, warnings = [], []
def load_json(path, label):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        errors.append(f"invalid JSON {label}: {exc}")
        return None

manifest = load_json(ROOT / "manifest.json", "manifest.json") or {}
version_file = ROOT / "VERSION"
if version_file.exists() and version_file.read_text(encoding="utf-8").strip() != manifest.get("version"):
    errors.append("VERSION does not match manifest version")

names, paths = set(), set()
for item in manifest.get("specialist_skills", []):
    name, rel = item.get("name"), item.get("path")
    if not name or name in names: errors.append(f"missing or duplicate skill name: {name}")
    names.add(name)
    if not rel or rel in paths: errors.append(f"missing or duplicate skill path: {rel}")
    paths.add(rel)
    f = ROOT / rel if rel else ROOT / "__missing__"
    if not f.is_file(): errors.append(f"missing skill file: {rel}"); continue
    txt = f.read_text(encoding="utf-8")
    if not txt.startswith("---\n") or not re.match(r"^---\n.*?\n---\n", txt, flags=re.S):
        errors.append(f"missing/malformed frontmatter: {rel}")
    if len(txt.strip()) < 250: warnings.append(f"very short skill: {rel}")

for folder in ("schemas", "templates"):
    for f in (ROOT / folder).glob("*.json"):
        load_json(f, f"{folder}/{f.name}")

for ref in (ROOT / "references").glob("*.md"):
    for target in re.findall(r'\]\(([^)]+)\)', ref.read_text(encoding="utf-8")):
        if not target.startswith(("http://","https://","#")) and not (ref.parent / target).exists():
            errors.append(f"broken relative link in {ref.name}: {target}")

for rel in ("tests/evaluation-cases.jsonl","tests/security-cases.jsonl","tests/plan-cases.jsonl"):
    f = ROOT / rel
    if f.exists():
        for line_no, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
            if not line.strip(): continue
            try: json.loads(line)
            except Exception as exc: errors.append(f"invalid JSONL {rel}:{line_no}: {exc}")

print(f"Package version: {manifest.get('version')}")
print(f"Skills declared: {len(names)}")
print(f"Schema files: {len(list((ROOT/'schemas').glob('*.json')))}")
print(f"Template JSON files: {len(list((ROOT/'templates').glob('*.json')))}")
for w in warnings: print("WARN:", w)
for e in errors: print("ERROR:", e)
print("RESULT:", "PASS" if not errors else "FAIL")
sys.exit(1 if errors else 0)

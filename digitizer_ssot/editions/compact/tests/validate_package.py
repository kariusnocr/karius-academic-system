#!/usr/bin/env python3
"""Structural validator for KAS Digitizer Studio Compact edition (v1.0.0 Genesis)."""
import json
import pathlib
import re
import sys

R = pathlib.Path(__file__).resolve().parents[1]
errors = []
m = json.loads((R / "manifest.json").read_text(encoding="utf-8"))
if m.get("version") != (R / "VERSION").read_text(encoding="utf-8").strip():
    errors.append("version mismatch")
skills = m.get("specialist_skills", [])
if len(skills) > 8:
    errors.append(f"compact exceeded 8-skill budget: {len(skills)}")
for bad in R.rglob("*"):
    if bad.name == "__pycache__" or bad.suffix in {".pyc", ".pyo"}:
        errors.append(f"forbidden build artifact: {bad.relative_to(R)}")
for x in skills:
    p = R / x["path"]
    if not p.is_file():
        errors.append("missing " + x["path"])
    elif not re.match(r"^---\n.*?\n---\n", p.read_text(encoding="utf-8"), re.S):
        errors.append("bad frontmatter " + x["path"])
if not (R / "integrations" / "adaptive-intelligence" / "INTEGRATION.md").is_file():
    errors.append("missing integrations/adaptive-intelligence/INTEGRATION.md")
for p in R.rglob("*.json"):
    try:
        json.loads(p.read_text(encoding="utf-8"))
    except Exception as e:
        errors.append(f"invalid JSON {p}: {e}")
print("Skills:", len(skills))
print("RESULT:", "PASS" if not errors else "FAIL")
for e in errors:
    print("ERROR:", e)
sys.exit(bool(errors))

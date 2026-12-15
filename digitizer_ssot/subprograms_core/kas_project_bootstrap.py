#!/usr/bin/env python3
"""KAS Digitizer Studio — Portable Project Bootstrap, IPLCP Snapshot & QA Helper.

100% Python 3.11+ standard library (zero external dependencies) so it executes safely
across all four KAS delivery channels: KAS App/CLI, AI Skills/Code Interpreter
(Gemini/ChatGPT/Claude), Text Prompts, and File Prompt Bundles.

License: Apache-2.0 (per ADR-016 Dual-Track Licensing).
"""

from __future__ import annotations

import argparse
import datetime as dt
import difflib
import hashlib
import json
import pathlib
import re
import shutil
import unicodedata
from typing import Any, Dict, List, Sequence, Tuple

SSOT_VERSION = "1.3.1"

# Mandatory redaction patterns aligned with AGENTS.md Section 5 & Rule 04.
_REDACTION_PATTERNS: Tuple[Tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"(?i)(authorization\s*[:=]\s*(?:bearer|basic)\s+)[^\s\"']+"), r"\1[REDACTED]"),
    (re.compile(r"(?i)(x-goog-api-key\s*[:=]\s*)[^\s\"']+"), r"\1[REDACTED]"),
    (re.compile(r"([?&](?:api_?key|key|token|access_token)=)[^&\s\"']+"), r"\1[REDACTED]"),
    (re.compile(r"https?://[^/\s:@]+:[^/\s@]+@"), "https://[REDACTED_CREDENTIALS]@"),
    (re.compile(r"\b(?:sk-[A-Za-z0-9_-]{16,}|AIza[0-9A-Za-z_-]{20,}|ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|AKIA[0-9A-Z]{16})\b"), "[REDACTED_SECRET]"),
    (re.compile(r"(?i)\b(kas_session|kas_lan_device)=([^;\s\"']+)"), r"\1=[REDACTED]"),
    (re.compile(r"[A-Za-z]:\\Users\\[^\\/\s\"']+"), r"<USER_HOME>"),
    (re.compile(r"/(?:home|Users)/[^/\s\"']+"), "<USER_HOME>"),
)

ARCHIVE_DIRS: Tuple[str, ...] = (
    "00_source",
    "01_units",
    "02_outputs",
    "03_qa_reports",
    "04_source_code_snapshot/active_instructions",
    "04_source_code_snapshot/subprograms",
    "04_source_code_snapshot/patches",
    "05_evolution_packet",
)


def utc_now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def sha256_file(path: pathlib.Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def redact_text(raw: str) -> Tuple[str, int]:
    """Redact credentials, API keys, session cookies, and personal home paths."""
    text = raw
    total_hits = 0
    for pat, repl in _REDACTION_PATTERNS:
        text, count = pat.subn(repl, text)
        total_hits += count
    return text, total_hits


def _levenshtein(seq_a: Sequence[str], seq_b: Sequence[str]) -> int:
    if not seq_a:
        return len(seq_b)
    if not seq_b:
        return len(seq_a)
    prev = list(range(len(seq_b) + 1))
    curr = [0] * (len(seq_b) + 1)
    for i, item_a in enumerate(seq_a, start=1):
        curr[0] = i
        for j, item_b in enumerate(seq_b, start=1):
            cost = 0 if item_a == item_b else 1
            curr[j] = min(prev[j] + 1, curr[j - 1] + 1, prev[j - 1] + cost)
        prev, curr = curr, prev
    return prev[-1]


def evaluate_faithful_preservation(
    reference_text: str,
    hypothesis_text: str,
    *,
    min_fpr: float = 0.92,
) -> Dict[str, Any]:
    """Compute Vietnamese NFC CER, WER, Faithful Preservation Rate (FPR) & Omission Guard."""
    ref_nfc = re.sub(r"\s+", " ", unicodedata.normalize("NFC", reference_text).strip())
    hyp_nfc = re.sub(r"\s+", " ", unicodedata.normalize("NFC", hypothesis_text).strip())

    ref_chars = list(ref_nfc)
    hyp_chars = list(hyp_nfc)
    char_edits = _levenshtein(ref_chars, hyp_chars)
    cer = 0.0 if not ref_chars and not hyp_chars else (1.0 if not ref_chars else char_edits / len(ref_chars))

    ref_words = ref_nfc.split(" ") if ref_nfc else []
    hyp_words = hyp_nfc.split(" ") if hyp_nfc else []
    word_edits = _levenshtein(ref_words, hyp_words)
    wer = 0.0 if not ref_words and not hyp_words else (1.0 if not ref_words else word_edits / len(ref_words))

    char_ratio = 1.0 if not ref_chars else len(hyp_chars) / len(ref_chars)
    ref_nums = re.findall(r"\d+(?:[.,]\d+)?", ref_nfc)
    hyp_nums = re.findall(r"\d+(?:[.,]\d+)?", hyp_nfc)
    missing_numbers = [n for n in ref_nums if hyp_nums.count(n) < ref_nums.count(n)]

    # FPR rewards high lexical fidelity and penalizes silent omission.
    fpr = max(0.0, min(1.0, (1.0 - min(1.0, cer)) * min(1.0, char_ratio)))
    omission_suspected = char_ratio < min_fpr or (len(ref_nums) > 0 and len(missing_numbers) / len(ref_nums) > 0.1)

    return {
        "reference_chars": len(ref_chars),
        "hypothesis_chars": len(hyp_chars),
        "char_ratio": round(char_ratio, 6),
        "cer": round(cer, 6),
        "wer": round(wer, 6),
        "fpr": round(fpr, 6),
        "missing_numbers": missing_numbers[:20],
        "omission_suspected": omission_suspected,
        "pass": (not omission_suspected) and fpr >= min_fpr,
    }


def _normalize_edition(edition: str) -> str:
    ed = (edition or "advanced").lower().strip()
    if ed == "normal":
        return "advanced"
    return ed if ed in {"compact", "advanced"} else "advanced"


def estimate_token_budget(
    *,
    estimated_chars: int,
    page_count: int = 1,
    media_asset_count: int = 0,
    edition: str = "advanced",
    source_kind: str = "pdf_text",
) -> Dict[str, Any]:
    """Deterministic pre-run token budget & orchestration planner (ADR-016 / ADR-017)."""
    norm_edition = _normalize_edition(edition)
    skill_overhead = {"compact": 1400, "advanced": 4200}.get(norm_edition, 4200)
    # Vietnamese UTF-8 text averages ~2.8 chars/token including diacritics.
    text_tokens = max(1, int(round(estimated_chars / 2.8)))
    vision_per_page = 900 if source_kind in {"pdf_scan", "handwriting"} else (250 if media_asset_count else 0)
    vision_tokens = page_count * vision_per_page + media_asset_count * 450
    input_tokens = text_tokens + vision_tokens
    output_tokens = int(round(text_tokens * 1.15)) + media_asset_count * 120
    qa_tokens = int(round((text_tokens + output_tokens) * 0.18))
    subtotal = skill_overhead + input_tokens + output_tokens + qa_tokens
    total_with_margin = int(round(subtotal * 1.15))

    recommended_units = 1 if (page_count <= 5 and estimated_chars <= 8000) else max(2, min(64, (max(page_count, 1) + 9) // 10))
    orchestration_mode = "single_agent" if recommended_units == 1 else "orchestrator_workers"

    return {
        "edition": norm_edition,
        "source_kind": source_kind,
        "recommended_units": recommended_units,
        "orchestration_mode": orchestration_mode,
        "skill_overhead_tokens": skill_overhead,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "qa_tokens": qa_tokens,
        "retry_margin_ratio": 0.15,
        "total_tokens_with_margin": total_with_margin,
    }


def init_project_archive(
    project_dir: pathlib.Path,
    *,
    project_id: str,
    project_name: str,
    delivery_channel: str = "kas_app",
    edition: str = "advanced",
) -> pathlib.Path:
    """Create the canonical KAS-Project-Archive v1.0 directory layout."""
    edition = _normalize_edition(edition)
    for rel in ARCHIVE_DIRS:
        (project_dir / rel).mkdir(parents=True, exist_ok=True)

    checkpoint_path = project_dir / "04_source_code_snapshot/workflow_checkpoint.json"
    if not checkpoint_path.exists():
        checkpoint_path.write_text(
            json.dumps(
                {
                    "checkpoint_id": f"ckpt-{project_id}-init",
                    "workflow_id": project_id,
                    "step_id": "init",
                    "status": "initialized",
                    "timestamp": utc_now_iso(),
                    "completed_units": [],
                    "pending_units": [],
                },
                indent=2,
                ensure_ascii=False,
            )
            + "\n",
            encoding="utf-8",
        )

    lexicon_path = project_dir / "04_source_code_snapshot/lexicon_delta.json"
    if not lexicon_path.exists():
        lexicon_path.write_text(json.dumps({"entries": []}, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    # Preserve this bootstrap script inside subprograms automatically.
    self_copy = project_dir / "04_source_code_snapshot/subprograms/kas_project_bootstrap.py"
    if not self_copy.exists() and pathlib.Path(__file__).is_file():
        shutil.copy2(__file__, self_copy)

    reproduce_md = project_dir / "04_source_code_snapshot/REPRODUCE.md"
    reproduce_md.write_text(
        f"# Reproducibility Guide — {project_name}\n\n"
        f"- Project ID: `{project_id}`\n"
        f"- KAS SSOT Version: `{SSOT_VERSION}`\n"
        f"- Delivery Channel: `{delivery_channel}` (`{edition}`)\n\n"
        "## Replay Command\n\n"
        "```bash\n"
        "python3 04_source_code_snapshot/subprograms/kas_project_bootstrap.py snapshot "
        "--project-dir . --project-id " + project_id + " --project-name \"" + project_name + "\"\n"
        "```\n",
        encoding="utf-8",
    )
    return project_dir


def create_source_code_snapshot(
    project_dir: pathlib.Path,
    *,
    project_id: str,
    project_name: str,
    delivery_channel: str = "kas_app",
    edition: str = "advanced",
    host_platform: str | None = None,
    git_sha: str | None = None,
    baseline_subprogram: pathlib.Path | None = None,
    upgraded_subprogram: pathlib.Path | None = None,
) -> Dict[str, Any]:
    """Seal 04_source_code_snapshot/ with SHA-256 checksums, unified diff patches & redaction."""
    edition = _normalize_edition(edition)
    snap_root = project_dir / "04_source_code_snapshot"
    if not snap_root.exists():
        init_project_archive(
            project_dir,
            project_id=project_id,
            project_name=project_name,
            delivery_channel=delivery_channel,
            edition=edition,
        )

    total_redactions = 0

    # Optionally record unified diff patch when a subprogram was upgraded inside the project.
    if baseline_subprogram and upgraded_subprogram and baseline_subprogram.is_file() and upgraded_subprogram.is_file():
        base_lines = baseline_subprogram.read_text(encoding="utf-8", errors="replace").splitlines(keepends=True)
        new_lines = upgraded_subprogram.read_text(encoding="utf-8", errors="replace").splitlines(keepends=True)
        diff_txt = "".join(
            difflib.unified_diff(
                base_lines,
                new_lines,
                fromfile=f"a/{baseline_subprogram.name}",
                tofile=f"b/{upgraded_subprogram.name}",
            )
        )
        if diff_txt.strip():
            clean_diff, hits = redact_text(diff_txt)
            total_redactions += hits
            patch_file = snap_root / "patches" / f"{upgraded_subprogram.stem}.patch"
            patch_file.write_text(clean_diff, encoding="utf-8")

    # Redact text files inside 04_source_code_snapshot/ before hashing.
    text_exts = {".py", ".md", ".txt", ".json", ".yaml", ".yml", ".patch"}
    preserved_files: List[Dict[str, Any]] = []
    for f in sorted(snap_root.rglob("*")):
        if not f.is_file() or f.name == "snapshot_manifest.json":
            continue
        if f.suffix.lower() in text_exts:
            raw = f.read_text(encoding="utf-8", errors="replace")
            redacted, hits = redact_text(raw)
            if hits > 0:
                f.write_text(redacted, encoding="utf-8")
                total_redactions += hits
        rel = f.relative_to(snap_root).as_posix()
        kind = _classify_snapshot_kind(rel)
        preserved_files.append(
            {
                "relative_path": rel,
                "kind": kind,
                "sha256": sha256_file(f),
                "size_bytes": f.stat().st_size,
                "upgraded_in_project": rel.startswith("patches/") or rel.startswith("subprograms/"),
            }
        )

    source_assets: List[Dict[str, Any]] = []
    src_dir = project_dir / "00_source"
    if src_dir.is_dir():
        for sf in sorted(src_dir.rglob("*")):
            if sf.is_file():
                source_assets.append(
                    {
                        "name": sf.name,
                        "media_type": sf.suffix.lower().lstrip(".") or "unknown",
                        "sha256": sha256_file(sf),
                        "size_bytes": sf.stat().st_size,
                    }
                )

    manifest: Dict[str, Any] = {
        "schema_version": "1.0.0",
        "project_id": project_id,
        "project_name": project_name,
        "created_at": utc_now_iso(),
        "kas_ssot_version": SSOT_VERSION,
        "kas_app_git_sha": git_sha,
        "delivery_channel": delivery_channel,
        "host_platform": host_platform,
        "edition": edition,
        "redaction_verified": True,
        "redaction_findings_stripped": total_redactions,
        "source_assets": source_assets,
        "preserved_files": preserved_files,
        "reproduce_command": "python3 04_source_code_snapshot/subprograms/kas_project_bootstrap.py snapshot --project-dir .",
        "notes": "Sealed automatically by KAS IPLCP v1.0",
    }
    (snap_root / "snapshot_manifest.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return manifest


def _classify_snapshot_kind(rel_path: str) -> str:
    if rel_path.startswith("active_instructions/"):
        return "active_instruction"
    if rel_path.startswith("subprograms/"):
        return "subprogram"
    if rel_path.startswith("patches/"):
        return "patch"
    if rel_path.endswith("lexicon_delta.json"):
        return "lexicon_delta"
    if rel_path.endswith("workflow_checkpoint.json"):
        return "checkpoint"
    if rel_path.endswith("REPRODUCE.md"):
        return "reproduce_guide"
    return "schema"


def emit_evolution_packet(
    project_dir: pathlib.Path,
    *,
    project_id: str,
    delivery_channel: str,
    unit_count: int,
    source_chars: int,
    output_chars: int,
    fpr: float,
    tokens_estimated: int | None = None,
    tokens_actual: int | None = None,
    defects: List[Dict[str, Any]] | None = None,
    improvements: List[Dict[str, Any]] | None = None,
) -> Dict[str, Any]:
    """Write a strictly redacted 05_evolution_packet/telemetry_summary.json."""
    evo_dir = project_dir / "05_evolution_packet"
    evo_dir.mkdir(parents=True, exist_ok=True)
    clean_defects = []
    for d in defects or []:
        summary, _ = redact_text(str(d.get("summary", "")))
        clean_defects.append(
            {
                "defect_code": str(d.get("defect_code", "UNKNOWN")),
                "severity": str(d.get("severity", "medium")),
                "occurrences": max(1, int(d.get("occurrences", 1))),
                "summary": summary,
            }
        )
    clean_improvements = []
    for imp in improvements or []:
        rationale, _ = redact_text(str(imp.get("rationale", "")))
        tier = str(imp.get("tier", "tier2_prompt_skill_patch"))
        clean_improvements.append(
            {
                "tier": tier,
                "kind": str(imp.get("kind", "prompt_rule")),
                "target": str(imp.get("target", "digitizer_ssot")),
                "rationale": rationale,
                "artifact_path": imp.get("artifact_path"),
                # Enforce ADR-016 separation of duties: Tier 2-4 ALWAYS require human approval.
                "requires_human_approval": tier != "tier1_auto_local",
            }
        )

    packet: Dict[str, Any] = {
        "schema_version": "1.0.0",
        "packet_id": f"evo-{project_id}-{int(dt.datetime.now(dt.timezone.utc).timestamp())}",
        "project_id": project_id,
        "created_at": utc_now_iso(),
        "kas_ssot_version": SSOT_VERSION,
        "delivery_channel": delivery_channel,
        "redaction_verified": True,
        "metrics": {
            "unit_count": unit_count,
            "source_chars": source_chars,
            "output_chars": output_chars,
            "fpr": round(fpr, 6),
            "estimated_cer": None,
            "estimated_wer": None,
            "tokens_estimated": tokens_estimated,
            "tokens_actual": tokens_actual,
            "vlm_escalation_rate": None,
        },
        "recurring_defects": clean_defects,
        "candidate_improvements": clean_improvements,
    }
    (evo_dir / "telemetry_summary.json").write_text(
        json.dumps(packet, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return packet


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="KAS Digitizer Studio portable project bootstrap & IPLCP helper")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_init = sub.add_parser("init", help="Initialize KAS-Project-Archive v1.0 workspace")
    p_init.add_argument("--project-dir", required=True)
    p_init.add_argument("--project-id", required=True)
    p_init.add_argument("--project-name", required=True)
    p_init.add_argument("--channel", default="kas_app")
    p_init.add_argument("--edition", default="advanced")

    p_snap = sub.add_parser("snapshot", help="Seal 04_source_code_snapshot/ with redaction & checksums")
    p_snap.add_argument("--project-dir", required=True)
    p_snap.add_argument("--project-id", default="kas-project")
    p_snap.add_argument("--project-name", default="KAS Digitization Project")
    p_snap.add_argument("--channel", default="kas_app")
    p_snap.add_argument("--edition", default="advanced")

    p_fpr = sub.add_parser("check-fpr", help="Verify Faithful Preservation Rate (FPR) & Omission Guard")
    p_fpr.add_argument("--reference", required=True)
    p_fpr.add_argument("--hypothesis", required=True)
    p_fpr.add_argument("--min-fpr", type=float, default=0.92)

    p_est = sub.add_parser("estimate-budget", help="Estimate token budget & orchestration plan")
    p_est.add_argument("--chars", type=int, required=True)
    p_est.add_argument("--pages", type=int, default=1)
    p_est.add_argument("--media", type=int, default=0)
    p_est.add_argument("--edition", default="advanced")
    p_est.add_argument("--source-kind", default="pdf_text")

    args = parser.parse_args(list(argv) if argv is not None else None)
    if args.cmd == "init":
        out = init_project_archive(
            pathlib.Path(args.project_dir),
            project_id=args.project_id,
            project_name=args.project_name,
            delivery_channel=args.channel,
            edition=args.edition,
        )
        print(json.dumps({"ok": True, "project_dir": str(out)}, ensure_ascii=False))
        return 0
    if args.cmd == "snapshot":
        manifest = create_source_code_snapshot(
            pathlib.Path(args.project_dir),
            project_id=args.project_id,
            project_name=args.project_name,
            delivery_channel=args.channel,
            edition=args.edition,
        )
        print(json.dumps(manifest, indent=2, ensure_ascii=False))
        return 0
    if args.cmd == "check-fpr":
        ref_txt = pathlib.Path(args.reference).read_text(encoding="utf-8")
        hyp_txt = pathlib.Path(args.hypothesis).read_text(encoding="utf-8")
        res = evaluate_faithful_preservation(ref_txt, hyp_txt, min_fpr=args.min_fpr)
        print(json.dumps(res, indent=2, ensure_ascii=False))
        return 0 if res["pass"] else 2
    if args.cmd == "estimate-budget":
        est = estimate_token_budget(
            estimated_chars=args.chars,
            page_count=args.pages,
            media_asset_count=args.media,
            edition=args.edition,
            source_kind=args.source_kind,
        )
        print(json.dumps(est, indent=2, ensure_ascii=False))
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())

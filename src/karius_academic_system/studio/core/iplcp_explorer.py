"""IPLCP (In-Project Living Code Preservation) Inspector, Differ & Replayer (R5 / ADR-016).

Enables any KAS Digitizer Studio project archive (`00_source/`..`05_evolution_packet/`) to be:
1. Audited for SHA-256 integrity, tamper detection, and zero-secret redaction verification.
2. Diffed against the live `digitizer_ssot/` baseline using unified diffs.
3. Replayed deterministically from its preserved `01_units/*.ir.json` + `lexicon_delta.json`
   to verify Faithful Preservation Rate (FPR) and regenerate Stage 3A & 3B deliverables.
"""

from __future__ import annotations

import difflib
import hashlib
import importlib.util
import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from karius_academic_system.studio.builders.academic_3a_exporter import export_academic_3a_bundle
from karius_academic_system.studio.builders.study_products_3b import export_study_3b_bundle
from karius_academic_system.studio.core.faithful_cleaner import AdaptiveDomainLexicon, clean_ir_v22_dual_track

REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_SSOT_ROOT = REPO_ROOT / "digitizer_ssot"
_TEXT_EXTS = {".py", ".md", ".txt", ".json", ".yaml", ".yml", ".patch"}


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _load_bootstrap_module() -> Any:
    boot_path = DEFAULT_SSOT_ROOT / "subprograms_core" / "kas_project_bootstrap.py"
    spec = importlib.util.spec_from_file_location("kas_project_bootstrap_r5", boot_path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Cannot load kas_project_bootstrap.py from {boot_path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@dataclass
class ProjectSnapshotInspection:
    ok: bool
    project_dir: str
    project_id: str
    project_name: str
    kas_ssot_version: str
    delivery_channel: str
    edition: str
    manifest_present: bool
    files_verified: int
    missing_files: List[str] = field(default_factory=list)
    tampered_files: List[str] = field(default_factory=list)
    redaction_clean: bool = True
    unredacted_findings: int = 0
    unit_ir_files: List[str] = field(default_factory=list)
    patch_files: List[str] = field(default_factory=list)
    lexicon_delta_count: int = 0
    has_evolution_packet: bool = False
    warnings: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class FileDiffEntry:
    relative_path: str
    status: str  # identical | modified | project_only | missing_in_ssot
    ssot_reference: Optional[str] = None
    unified_diff: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class ProjectSsotDiffReport:
    ok: bool
    project_dir: str
    project_ssot_version: str
    current_ssot_version: str
    compared_files: int
    modified_count: int
    project_patch_files: List[str] = field(default_factory=list)
    diffs: List[Dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class ProjectReplayReport:
    ok: bool
    project_dir: str
    output_dir: str
    units_replayed: int
    lexicon_entries_applied: int
    replay_fpr: float
    stage_3a: Dict[str, Any] = field(default_factory=dict)
    stage_3b: Dict[str, Any] = field(default_factory=dict)
    warnings: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def inspect_project_snapshot(project_dir: Path) -> ProjectSnapshotInspection:
    """Verify SHA-256 integrity, redaction cleanliness, units, and evolution packet of an IPLCP project."""
    root = Path(project_dir)
    snap_root = root / "04_source_code_snapshot"
    manifest_path = snap_root / "snapshot_manifest.json"
    if not manifest_path.is_file():
        return ProjectSnapshotInspection(
            ok=False,
            project_dir=str(root),
            project_id="",
            project_name=root.name,
            kas_ssot_version="",
            delivery_channel="unknown",
            edition="unknown",
            manifest_present=False,
            files_verified=0,
            warnings=["Missing 04_source_code_snapshot/snapshot_manifest.json"],
        )

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    boot = _load_bootstrap_module()

    missing: List[str] = []
    tampered: List[str] = []
    verified = 0
    unredacted_hits = 0
    warnings: List[str] = []

    for entry in manifest.get("preserved_files") or []:
        rel = str(entry.get("relative_path") or "")
        expected_sha = str(entry.get("sha256") or "")
        target = snap_root / rel
        if not target.is_file():
            missing.append(rel)
            continue
        actual_sha = _sha256_file(target)
        if expected_sha and actual_sha != expected_sha:
            tampered.append(rel)
        else:
            verified += 1
        if target.suffix.lower() in _TEXT_EXTS:
            raw = target.read_text(encoding="utf-8", errors="replace")
            _, hits = boot.redact_text(raw)
            unredacted_hits += int(hits)

    if missing:
        warnings.append(f"Missing preserved snapshot files: {', '.join(missing)}")
    if tampered:
        warnings.append(f"Checksum mismatch (tampered) files: {', '.join(tampered)}")
    if unredacted_hits > 0:
        warnings.append(f"Detected {unredacted_hits} unredacted secret/path pattern(s) inside snapshot")

    units_dir = root / "01_units"
    unit_files = sorted(p.name for p in units_dir.glob("*.ir.json")) if units_dir.is_dir() else []
    patches_dir = snap_root / "patches"
    patch_files = sorted(p.name for p in patches_dir.glob("*.patch")) if patches_dir.is_dir() else []

    lex_count = 0
    lex_path = snap_root / "lexicon_delta.json"
    if lex_path.is_file():
        try:
            lex_data = json.loads(lex_path.read_text(encoding="utf-8"))
            lex_count = len(lex_data.get("entries") or [])
        except Exception:
            warnings.append("Invalid lexicon_delta.json")

    evo_pkt = root / "05_evolution_packet" / "telemetry_summary.json"
    ok = (not missing) and (not tampered) and (unredacted_hits == 0)

    return ProjectSnapshotInspection(
        ok=ok,
        project_dir=str(root),
        project_id=str(manifest.get("project_id") or ""),
        project_name=str(manifest.get("project_name") or root.name),
        kas_ssot_version=str(manifest.get("kas_ssot_version") or ""),
        delivery_channel=str(manifest.get("delivery_channel") or "kas_app"),
        edition=str(manifest.get("edition") or "advanced"),
        manifest_present=True,
        files_verified=verified,
        missing_files=missing,
        tampered_files=tampered,
        redaction_clean=(unredacted_hits == 0),
        unredacted_findings=unredacted_hits,
        unit_ir_files=unit_files,
        patch_files=patch_files,
        lexicon_delta_count=lex_count,
        has_evolution_packet=evo_pkt.is_file(),
        warnings=warnings,
    )


def diff_project_against_ssot(
    project_dir: Path,
    *,
    ssot_root: Optional[Path] = None,
) -> ProjectSsotDiffReport:
    """Compare a project's preserved subprograms/instructions against the live `digitizer_ssot/` baseline."""
    root = Path(project_dir)
    ssot = Path(ssot_root) if ssot_root is not None else DEFAULT_SSOT_ROOT
    snap_root = root / "04_source_code_snapshot"
    manifest_path = snap_root / "snapshot_manifest.json"
    proj_ssot_ver = "unknown"
    if manifest_path.is_file():
        proj_ssot_ver = str(json.loads(manifest_path.read_text(encoding="utf-8")).get("kas_ssot_version") or "unknown")

    boot = _load_bootstrap_module()
    current_ssot_ver = str(getattr(boot, "SSOT_VERSION", "1.3.0"))

    sub_dir = snap_root / "subprograms"
    diffs: List[Dict[str, Any]] = []
    modified_count = 0

    if sub_dir.is_dir():
        for proj_file in sorted(sub_dir.rglob("*")):
            if not proj_file.is_file():
                continue
            rel = proj_file.relative_to(snap_root).as_posix()
            ssot_candidate = ssot / "subprograms_core" / proj_file.name
            if not ssot_candidate.is_file():
                diffs.append(
                    FileDiffEntry(
                        relative_path=rel,
                        status="project_only",
                        ssot_reference=None,
                        unified_diff="",
                    ).to_dict()
                )
                continue
            proj_lines = proj_file.read_text(encoding="utf-8", errors="replace").splitlines(keepends=True)
            ssot_lines = ssot_candidate.read_text(encoding="utf-8", errors="replace").splitlines(keepends=True)
            diff_txt = "".join(
                difflib.unified_diff(
                    ssot_lines,
                    proj_lines,
                    fromfile=f"ssot/{ssot_candidate.name}",
                    tofile=f"project/{rel}",
                )
            )
            if diff_txt.strip():
                modified_count += 1
                redacted_diff, _ = boot.redact_text(diff_txt)
                diffs.append(
                    FileDiffEntry(
                        relative_path=rel,
                        status="modified",
                        ssot_reference=f"digitizer_ssot/subprograms_core/{ssot_candidate.name}",
                        unified_diff=redacted_diff,
                    ).to_dict()
                )
            else:
                diffs.append(
                    FileDiffEntry(
                        relative_path=rel,
                        status="identical",
                        ssot_reference=f"digitizer_ssot/subprograms_core/{ssot_candidate.name}",
                        unified_diff="",
                    ).to_dict()
                )

    patches_dir = snap_root / "patches"
    patch_files = sorted(p.name for p in patches_dir.glob("*.patch")) if patches_dir.is_dir() else []

    return ProjectSsotDiffReport(
        ok=manifest_path.is_file(),
        project_dir=str(root),
        project_ssot_version=proj_ssot_ver,
        current_ssot_version=current_ssot_ver,
        compared_files=len(diffs),
        modified_count=modified_count,
        project_patch_files=patch_files,
        diffs=diffs,
    )


def _merge_unit_irs(unit_paths: Sequence[Path]) -> Dict[str, Any]:
    first = json.loads(unit_paths[0].read_text(encoding="utf-8"))
    if len(unit_paths) == 1:
        return dict(first)
    merged = dict(first)
    all_units: List[Dict[str, Any]] = []
    for p in unit_paths:
        data = json.loads(p.read_text(encoding="utf-8"))
        all_units.extend(data.get("content") or [])
    merged["content"] = all_units
    return merged


def _extract_ir_text(ir_v22: Dict[str, Any]) -> str:
    parts: List[str] = []
    for unit in ir_v22.get("content") or []:
        for blk in unit.get("blocks") or []:
            txt = str(blk.get("text_normalized") or blk.get("text_raw") or "").strip()
            if txt:
                parts.append(txt)
    return "\n".join(parts)


def replay_project_from_snapshot(
    project_dir: Path,
    output_dir: Path,
    *,
    formats: Sequence[str] = ("docx", "pdf", "pptx", "md"),
    products: Sequence[str] = ("second_brain_fsrs", "outline", "exam_bank", "mindmap", "video_script"),
    allow_tampered: bool = False,
) -> ProjectReplayReport:
    """Re-run R2 cleaning + Stage 3A/3B builders deterministically from an IPLCP project archive."""
    root = Path(project_dir)
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)

    inspection = inspect_project_snapshot(root)
    if not inspection.ok and not allow_tampered:
        return ProjectReplayReport(
            ok=False,
            project_dir=str(root),
            output_dir=str(out),
            units_replayed=0,
            lexicon_entries_applied=0,
            replay_fpr=0.0,
            warnings=["Refused replay because snapshot integrity check failed"] + inspection.warnings,
        )

    units_dir = root / "01_units"
    unit_paths = sorted(units_dir.glob("*.ir.json")) if units_dir.is_dir() else []
    if not unit_paths:
        return ProjectReplayReport(
            ok=False,
            project_dir=str(root),
            output_dir=str(out),
            units_replayed=0,
            lexicon_entries_applied=0,
            replay_fpr=0.0,
            warnings=["No 01_units/*.ir.json found to replay"],
        )

    original_ir = _merge_unit_irs(unit_paths)
    lex = AdaptiveDomainLexicon(domains=("general_academic_vi",))
    lex_applied = 0
    lex_path = root / "04_source_code_snapshot" / "lexicon_delta.json"
    if lex_path.is_file():
        lex_data = json.loads(lex_path.read_text(encoding="utf-8"))
        for entry in lex_data.get("entries") or []:
            src = str(entry.get("source") or entry.get("before") or "").strip()
            tgt = str(entry.get("target") or entry.get("after") or "").strip()
            if src and tgt and src != tgt:
                lex.personal_entries[src] = tgt
                lex_applied += 1

    replayed_ir, _ = clean_ir_v22_dual_track(original_ir, lexicon=lex)
    (out / "replayed.ir.json").write_text(json.dumps(replayed_ir, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    boot = _load_bootstrap_module()
    ev = boot.evaluate_faithful_preservation(_extract_ir_text(original_ir), _extract_ir_text(replayed_ir))
    replay_fpr = float(ev.get("fpr", 0.0))

    rep_3a = export_academic_3a_bundle(replayed_ir, out / "stage_3a_documents", formats=formats)
    rep_3b = export_study_3b_bundle(replayed_ir, out / "stage_3b_study_products", products=products)

    return ProjectReplayReport(
        ok=bool(rep_3a.ok and rep_3b.ok and replay_fpr >= 0.92),
        project_dir=str(root),
        output_dir=str(out),
        units_replayed=len(unit_paths),
        lexicon_entries_applied=lex_applied,
        replay_fpr=replay_fpr,
        stage_3a=rep_3a.to_dict(),
        stage_3b=rep_3b.to_dict(),
        warnings=list(rep_3a.warnings) + list(rep_3b.warnings),
    )

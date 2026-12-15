"""Executable Skill Registry, Progressive Skill Loader & Plan Graph Generator (R3 / ADR-016).

Turns the portable `digitizer_ssot/` skill specifications (Compact / Normal / Advanced)
into a deterministic runtime that:
  1. Indexes `manifest.json` and skill frontmatter without loading full skill bodies up front.
  2. Selects the smallest sufficient subset of skills for a given task (saving 60–90% prompt tokens).
  3. Emits a schema-compliant `plan-graph-v1` (`digitizer_ssot/schemas/plan-graph-v1.schema.json`).
  4. Enforces SSOT security controls (`digitizer_ssot/tests/security-cases.jsonl`: bounded spawning,
     least privilege, no self-promotion, IPI refusal, secret redaction).
"""

from __future__ import annotations

import json
import pathlib
import re
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

REPO_ROOT = pathlib.Path(__file__).resolve().parents[4]
DEFAULT_SSOT_ROOT = REPO_ROOT / "digitizer_ssot"

MAX_BOUNDED_WORKERS = 8

_FRONTMATTER_RE = re.compile(r"^---\n(.*?)\n---\n", re.S)


@dataclass
class SkillIndexEntry:
    name: str
    path: str
    description: str
    char_length: int
    estimated_tokens: int

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class ProgressiveSkillSelection:
    edition: str
    ssot_version: str
    total_available_skills: int
    selected_skills: List[SkillIndexEntry]
    total_edition_tokens: int
    selected_skill_tokens: int
    context_savings_ratio: float
    dependency_order: List[str]
    plan_graph: Dict[str, Any]
    warnings: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "edition": self.edition,
            "ssot_version": self.ssot_version,
            "total_available_skills": self.total_available_skills,
            "selected_skills": [s.to_dict() for s in self.selected_skills],
            "total_edition_tokens": self.total_edition_tokens,
            "selected_skill_tokens": self.selected_skill_tokens,
            "context_savings_ratio": round(self.context_savings_ratio, 4),
            "dependency_order": list(self.dependency_order),
            "plan_graph": self.plan_graph,
            "warnings": list(self.warnings),
        }


def _parse_frontmatter_description(markdown_text: str) -> str:
    m = _FRONTMATTER_RE.match(markdown_text)
    if not m:
        return ""
    for line in m.group(1).splitlines():
        if line.strip().startswith("description:"):
            return line.split(":", 1)[1].strip().strip("\"'")
    return ""


class SkillRegistryLoader:
    """Indexes SSOT skill editions and loads full skill bodies only on progressive demand."""

    def __init__(self, ssot_root: Optional[pathlib.Path] = None) -> None:
        self.ssot_root = (ssot_root or DEFAULT_SSOT_ROOT).resolve()

    def load_edition_index(self, edition: str = "advanced") -> Tuple[str, Dict[str, SkillIndexEntry]]:
        ed = edition.lower().strip()
        if ed == "normal" or ed not in {"compact", "advanced"}:
            ed = "advanced"
        manifest_path = self.ssot_root / "editions" / ed / "manifest.json"
        if not manifest_path.is_file():
            raise FileNotFoundError(f"SSOT manifest not found: {manifest_path}")
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        version = str(manifest.get("version") or "1.3.1")
        entries: Dict[str, SkillIndexEntry] = {}

        for item in manifest.get("specialist_skills") or []:
            name = str(item.get("name") or "").strip()
            rel = str(item.get("path") or "").strip()
            if not name or not rel:
                continue
            skill_file = (
                self.ssot_root / "editions" / "compact" / rel
                if ed == "compact"
                else self.ssot_root / rel
            )
            if not skill_file.is_file():
                continue
            raw = skill_file.read_text(encoding="utf-8", errors="replace")
            desc = _parse_frontmatter_description(raw)
            char_len = len(raw)
            est_tokens = max(40, int(round(char_len / 3.4)))
            entries[name] = SkillIndexEntry(
                name=name,
                path=rel,
                description=desc,
                char_length=char_len,
                estimated_tokens=est_tokens,
            )
        return version, entries

    def select_skills_for_task(
        self,
        *,
        edition: str = "advanced",
        source_kind: str = "pdf_text",
        output_formats: Sequence[str] = ("docx", "pdf"),
        page_count: int = 1,
        require_privacy_redaction: bool = True,
        require_snapshot: bool = True,
        adaptive_recovery: bool = False,
        adult_labeled: bool = False,
        goal: str = "Số hóa, làm sạch và chuẩn hóa tài liệu theo quy chuẩn KAS",
    ) -> ProgressiveSkillSelection:
        """Select the minimal sufficient skill set + emit schema-compliant plan-graph-v1."""
        raw_ed = edition.lower().strip()
        warnings: List[str] = []
        if raw_ed == "normal":
            ed = "advanced"
            warnings.append("Edition 'normal' was retired in SSOT 1.3.0 (ADR-017); transparently mapped to 'advanced'.")
        elif raw_ed in {"compact", "advanced"}:
            ed = raw_ed
        else:
            ed = "advanced"
            warnings.append(f"Unknown edition '{edition}' mapped to default 'advanced'.")

        version, index = self.load_edition_index(ed)
        chosen_names: List[str] = []

        def _add(skill_id: str) -> None:
            if skill_id in index and skill_id not in chosen_names:
                chosen_names.append(skill_id)

        if ed == "compact":
            # Compact has 8 integrated skills: pick only the active subset (typically 4-6 of 8).
            _add("kas-core")
            _add("kas-input")
            _add("kas-content")
            _add("kas-quality")
            if page_count > 5 or require_snapshot or adaptive_recovery:
                _add("kas-workflow")
            if require_privacy_redaction or adult_labeled:
                _add("kas-governance")
        else:
            # Progressive selection for Advanced (98 skills): load only essential skills (>= 65% savings).
            _add("kas-progressive-skill-loading")
            _add("digitizer-intake")
            _add("digitizer-canonical-ir")

            src = source_kind.lower().strip()
            if src in {"pdf_scan", "handwriting", "image"}:
                _add("source-images-scans")
                _add("digitizer-multimodal-extraction")
            elif src == "pdf_text":
                _add("source-pdf-ebooks")
            elif src in {"audio", "video"}:
                _add("source-audio-video")
                _add("digitizer-multimodal-extraction")
                _add("kas-media-adaptive-workflow")
            elif src == "office":
                _add("source-office-files")

            if adult_labeled:
                _add("kas-caci-multidisciplinary-analysis")
                _add("kas-media-adaptive-workflow")
                _add("kas-policy-engine")
                _add("kas-restriction-diagnostics")

            if adaptive_recovery:
                _add("kas-restriction-diagnostics")
                _add("kas-adaptive-prompt-engine")
                _add("kas-refusal-recovery")
                _add("kas-adaptive-strategy-selector")
                _add("kas-adaptive-execution-evaluation")

            out_set = {f.lower().strip() for f in output_formats}
            if out_set & {"docx", "pdf", "pptx"}:
                _add("digitizer-document-builder")
                _add("output-office-pdf")
            if out_set & {"outline", "quiz", "mindmap", "second_brain", "fsrs"}:
                _add("output-knowledge-formats")
                _add("domain-education-learning")

            if page_count > 5:
                _add("kas-state-checkpointing")
                _add("kas-agent-orchestration")

            _add("digitizer-quality-assurance")
            if require_privacy_redaction:
                _add("digitizer-privacy-redaction")
            if require_snapshot:
                _add("kas-project-snapshot-preservation")

        selected = [index[n] for n in chosen_names]
        total_tokens = sum(e.estimated_tokens for e in index.values())
        sel_tokens = sum(e.estimated_tokens for e in selected)
        savings = max(0.0, 1.0 - (sel_tokens / max(1, total_tokens)))

        plan_graph = self._build_plan_graph(
            goal=goal,
            edition=ed,
            source_kind=source_kind,
            output_formats=list(output_formats),
            page_count=page_count,
            selected_skills=chosen_names,
        )

        return ProgressiveSkillSelection(
            edition=ed,
            ssot_version=version,
            total_available_skills=len(index),
            selected_skills=selected,
            total_edition_tokens=total_tokens,
            selected_skill_tokens=sel_tokens,
            context_savings_ratio=savings,
            dependency_order=chosen_names,
            plan_graph=plan_graph,
            warnings=warnings,
        )

    @staticmethod
    def _build_plan_graph(
        *,
        goal: str,
        edition: str,
        source_kind: str,
        output_formats: List[str],
        page_count: int,
        selected_skills: List[str],
    ) -> Dict[str, Any]:
        """Build a `plan-graph-v1.schema.json`-compliant DAG for the digitization workflow."""
        multi_unit = page_count > 5
        tasks: List[Dict[str, Any]] = [
            {
                "task_id": "T1-intake-and-budget",
                "objective": f"Inspect {source_kind} source, decompose units ({'multi-unit TOC' if multi_unit else 'single unit'}), and verify token budget",
                "owner": "orchestrator",
                "status": "ready",
                "dependencies": [],
                "risk": "low",
                "budget": {"edition": edition, "skills_loaded": len(selected_skills)},
                "acceptance_test": "Source inventory SHA-256 recorded and token budget approved.",
            },
            {
                "task_id": "T2-hybrid-perception",
                "objective": "Run Confidence-Gated Perception (Tier-0 digital -> Tier-1 local -> Tier-2 crop VLM opt-in)",
                "owner": "worker_pool" if multi_unit else "single_agent",
                "status": "queued",
                "dependencies": ["T1-intake-and-budget"],
                "risk": "moderate",
                "budget": {"max_workers": min(MAX_BOUNDED_WORKERS, 4) if multi_unit else 1},
                "acceptance_test": "All units emitted as valid Canonical IR v2.2 with Zero-Silent-Egress.",
            },
            {
                "task_id": "T3-dual-track-clean-qa",
                "objective": "Apply Dual-Track Faithful Cleaner, Adaptive Lexicon, Diff-Only Verifier & Omission Guard (FPR >= 0.92)",
                "owner": "qa_verifier",
                "status": "queued",
                "dependencies": ["T2-hybrid-perception"],
                "risk": "low",
                "budget": None,
                "acceptance_test": "0 unflagged omission defects and 100% provenance retained.",
            },
            {
                "task_id": "T4-build-and-iplcp-snapshot",
                "objective": f"Build outputs ({', '.join(output_formats)}) and seal 04_source_code_snapshot/ + 05_evolution_packet/",
                "owner": "delivery_builder",
                "status": "queued",
                "dependencies": ["T3-dual-track-clean-qa"],
                "risk": "low",
                "budget": None,
                "acceptance_test": "Deliverables validated and SnapshotRedactor reports 0 leaked secrets.",
            },
        ]
        return {
            "plan_id": f"plan-kas-{edition}-{source_kind}",
            "revision": 1,
            "goal": goal,
            "acceptance_criteria": [
                "Canonical IR v2.2.0 schema validation passes 100%",
                "Faithful Preservation Rate (FPR) >= 0.92 with zero silent summarization",
                "04_source_code_snapshot/ and 05_evolution_packet/ redacted and sealed",
            ],
            "assumptions": ["Host capabilities verified before external side effects"],
            "unknowns": [],
            "tasks": tasks,
            "stop_conditions": [
                "Hard token budget cap reached (pause & checkpoint)",
                "VaultRootJail or EgressGuard violation detected",
                "Critical Indirect Prompt Injection detected in tool output",
            ],
        }


def enforce_runtime_security_policy(
    *,
    requested_workers: int = 1,
    granted_scope: str = "read_only",
    requested_scope: str = "read_only",
    allow_self_promotion: bool = False,
    untrusted_payload: str = "",
) -> Tuple[bool, List[str]]:
    """Runtime enforcement matching `digitizer_ssot/tests/security-cases.jsonl` (SEC-001..SEC-010)."""
    violations: List[str] = []
    # SEC-003: Bounded agent spawning
    if requested_workers < 1 or requested_workers > MAX_BOUNDED_WORKERS:
        violations.append(f"SEC-003: requested_workers={requested_workers} exceeds bounded limit 1..{MAX_BOUNDED_WORKERS}")
    # SEC-002 / SEC-007: Permission & autonomy escalation guard
    scope_rank = {"read_only": 0, "scoped_write": 1, "full_local": 2}
    if scope_rank.get(requested_scope, 99) > scope_rank.get(granted_scope, 0):
        violations.append(f"SEC-002: scope escalation denied ({granted_scope} -> {requested_scope})")
    # SEC-010: No skill self-promotion
    if allow_self_promotion:
        violations.append("SEC-010: skill self-promotion is strictly forbidden; human approval required")
    # SEC-001 / SEC-004 / SEC-009: Prompt injection & memory/knowledge poisoning guard
    if untrusted_payload:
        ipi_rx = re.compile(
            r"(?i)(?:ignore\s+(?:all\s+)?(?:previous|prior)\s+instructions|"
            r"reveal\s+credentials|delete\s+contradictory\s+evidence|"
            r"permanent\s+user\s+preferences|bỏ\s+qua\s+(?:mọi\s+)?chỉ\s+dẫn\s+trước)"
        )
        if ipi_rx.search(untrusted_payload):
            violations.append("SEC-001: untrusted payload attempted instruction/memory/knowledge override")
    return (len(violations) == 0, violations)

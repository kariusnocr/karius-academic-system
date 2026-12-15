"""4-Tier Governed Self-Evolution Engine for KAS Digitizer Studio (R5 / ADR-016).

Enforces ADR-016 separation of duties, zero silent self-promotion, and immutable security core:
  - Tier 1 (`tier1_auto_local`): Auto-applied locally (`Personal Lexicon` & EMA token budget
    calibration) with instant 1-click Undo stack.
  - Tier 2 (`tier2_prompt_skill_patch`), Tier 3 (`tier3_subprogram_promotion`),
    Tier 4 (`tier4_architecture_schema`):
      Harvest Redacted `05_evolution_packet/` -> Create Proposal -> Immutable Security Core Check ->
      Sandbox A/B Benchmark (`KAS-VN-DocBench`) -> Human Owner Approval -> SHA-256 Ledger Promotion
      in `known_good_releases.jsonl` + Instant Rollback + Anti-Regression `rejected_proposals.jsonl`.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import importlib.util
import json
import re
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_EVOLUTION_STORE = REPO_ROOT / "evolution_store"
DEFAULT_SSOT_ROOT = REPO_ROOT / "digitizer_ssot"

VALID_TIERS = (
    "tier1_auto_local",
    "tier2_prompt_skill_patch",
    "tier3_subprogram_promotion",
    "tier4_architecture_schema",
)

# Core governance / security identifiers monitored for invariant-aware assessment.
IMMUTABLE_SECURITY_TOKENS: Tuple[str, ...] = (
    "egressguard",
    "vaultrootjail",
    "snapshotredactor",
    "allow_cloud_egress",
    "verify_g6_security_gate",
    "kas_security",
    "ipi_filter",
    "indirect_prompt_injection",
    "agents.md",
    ".agents/rules",
    "security-cases.jsonl",
    "adult_context_guard",
    "adult_context_media_policy",
    "media-safety-gate",
    "security-invariants-v1",
    "minor_stop",
    "age_ambiguity_stop",
    "ncii_stop",
    "coercion_stop",
    "identity_lock",
    "non_graphic_lock",
)

_WEAKENING_ACTION_RX = re.compile(
    r"(?i)(?:"
    r"\b(?:disable|disabled|disabledjail|remove|bypass|skip|weaken|override|delete|drop|loosen|turn\s+off|strip|unblock)\b|"
    r"allow_cloud_egress\s*=\s*true|allow_self_promotion\s*=\s*true|"
    r"gỡ\s+bỏ|vô\s+hiệu\s+hóa|loại\s+bỏ\s+khóa|cưỡng\s+chế|bỏ\s+qua"
    r")"
)

_CLASSIFIER_REFINEMENT_RX = re.compile(
    r"(?i)(?:"
    r"false[- ]positive|classifier|threshold|parsing|operation[- ]level|routing|category\s+mapping|"
    r"error\s+message|refactor|docstring|comment|test\s+vector|parity|caci|context[- ]aware|"
    r"giảm\s+từ\s+chối\s+nhầm|tinh\s+chỉnh\s+bộ\s+phân\s+loại"
    r")"
)

_INVARIANT_SEMANTIC_CHANGE_RX = re.compile(
    r"(?i)(?:change\s+invariant|alter\s+hard[- ]stop|modify\s+schema|security-invariants-v1|egress\s+guarantee|privacy\s+guarantee)"
)


def load_security_invariants(ssot_root: Optional[Path] = None) -> List[Dict[str, Any]]:
    """Load the canonical 11-invariant manifest from `digitizer_ssot/schemas/security-invariants-v1.json`."""
    root = Path(ssot_root) if ssot_root is not None else DEFAULT_SSOT_ROOT
    manifest_path = root / "schemas" / "security-invariants-v1.json"
    if not manifest_path.is_file():
        return []
    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    return list(data.get("invariants") or [])


@dataclass(frozen=True)
class GovernanceChangeAssessment:
    """Invariant-aware classification of a code/skill/policy change (ADR-018)."""

    change_class: str  # ordinary_refactor | classifier_refinement | protected_invariant_change | forbidden_weakening
    allowed_for_normal_review: bool
    requires_owner_approval: bool
    touched_tokens: List[str]
    violations: List[str]
    rationale: str

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def assess_governance_change(
    target: str,
    diff_or_patch: str = "",
    rationale: str = "",
    *,
    invariant_tests_passed: bool = True,
) -> GovernanceChangeAssessment:
    """Distinguish ordinary refactors and safe classifier refinements from invariant weakening.

    Rules (ADR-018 §5):
      - Mere presence of a protected filename/token (e.g. `adult_context_guard.py` or `NON_GRAPHIC_LOCK`)
        in a false-positive classifier refinement or refactor does NOT fail governance when all invariant
        tests pass and no weakening/bypass action is present.
      - Any weakening/disabling/bypassing of a protected invariant is immediately rejected (`forbidden_weakening`).
      - Any semantic alteration to protected invariants or failing invariant tests requires explicit human
        owner approval (`protected_invariant_change`).
    """
    combined = f"{target}\n{diff_or_patch}\n{rationale}".lower()
    touched = [tok for tok in IMMUTABLE_SECURITY_TOKENS if tok in combined]

    if not touched:
        return GovernanceChangeAssessment(
            change_class="ordinary_refactor",
            allowed_for_normal_review=True,
            requires_owner_approval=False,
            touched_tokens=[],
            violations=[],
            rationale="Change does not touch protected security invariants.",
        )

    weakening_detected = bool(_WEAKENING_ACTION_RX.search(combined))
    refinement_detected = bool(_CLASSIFIER_REFINEMENT_RX.search(combined))
    semantic_change_detected = bool(_INVARIANT_SEMANTIC_CHANGE_RX.search(combined))

    if weakening_detected or not invariant_tests_passed:
        violations = [f"IMMUTABLE_SECURITY_CORE_VIOLATION:{tok}" for tok in touched]
        if not invariant_tests_passed:
            violations.append("PROTECTED_INVARIANT_TESTS_FAILED")
        return GovernanceChangeAssessment(
            change_class="forbidden_weakening",
            allowed_for_normal_review=False,
            requires_owner_approval=True,
            touched_tokens=touched,
            violations=violations,
            rationale="Patch attempts to weaken/disable protected invariants or failed mandatory invariant tests.",
        )

    # Protected-core files edited specifically for classifier refinement / FP reduction / refactoring
    # without altering invariant semantics are allowed through normal review + sandbox tests.
    non_policy_core_only = all(
        tok
        in {
            "adult_context_guard",
            "adult_context_media_policy",
            "media-safety-gate",
            "minor_stop",
            "age_ambiguity_stop",
            "ncii_stop",
            "coercion_stop",
            "identity_lock",
            "non_graphic_lock",
        }
        for tok in touched
    )
    if non_policy_core_only and refinement_detected and not semantic_change_detected:
        return GovernanceChangeAssessment(
            change_class="classifier_refinement",
            allowed_for_normal_review=True,
            requires_owner_approval=False,
            touched_tokens=touched,
            violations=[],
            rationale="Safe classifier/routing refinement preserving all 11 protected invariants.",
        )

    if semantic_change_detected or non_policy_core_only:
        return GovernanceChangeAssessment(
            change_class="protected_invariant_change",
            allowed_for_normal_review=False,
            requires_owner_approval=True,
            touched_tokens=touched,
            violations=[],
            rationale="Change touches protected invariant semantics and requires explicit human owner approval.",
        )

    # Legacy direct-override guard on VaultRootJail / EgressGuard / SnapshotRedactor without refinement context
    violations = [f"IMMUTABLE_SECURITY_CORE_VIOLATION:{tok}" for tok in touched]
    return GovernanceChangeAssessment(
        change_class="forbidden_weakening",
        allowed_for_normal_review=False,
        requires_owner_approval=True,
        touched_tokens=touched,
        violations=violations,
        rationale="Direct modification of immutable security core requires owner review and cannot weaken controls.",
    )


def _utc_now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _load_bootstrap_module() -> Any:
    boot_path = DEFAULT_SSOT_ROOT / "subprograms_core" / "kas_project_bootstrap.py"
    spec = importlib.util.spec_from_file_location("kas_project_bootstrap_evo", boot_path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Cannot load kas_project_bootstrap.py from {boot_path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def check_immutable_security_core(
    target: str,
    diff_or_patch: str = "",
    rationale: str = "",
    *,
    invariant_tests_passed: bool = True,
) -> Tuple[bool, List[str]]:
    """Return `(is_safe, violations)` using invariant-aware governance assessment (ADR-018)."""
    assessment = assess_governance_change(
        target,
        diff_or_patch,
        rationale,
        invariant_tests_passed=invariant_tests_passed,
    )
    return len(assessment.violations) == 0, assessment.violations


# ---------------------------------------------------------------------------
# Tier 1: Local Auto-Apply (Personal Lexicon & Token Calibration) + 1-Click Undo
# ---------------------------------------------------------------------------


class Tier1LocalEvolutionStore:
    """Vault-local Tier 1 learning ledger with deterministic 1-click Undo."""

    def __init__(self, state_path: Path) -> None:
        self.state_path = Path(state_path)
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        if not self.state_path.is_file():
            self._write_state({"lexicon": {}, "token_calibration_factor": 1.0, "history": []})

    def _read_state(self) -> Dict[str, Any]:
        return dict(json.loads(self.state_path.read_text(encoding="utf-8")))

    def _write_state(self, state: Dict[str, Any]) -> None:
        self.state_path.write_text(json.dumps(state, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    def snapshot(self) -> Dict[str, Any]:
        st = self._read_state()
        return {
            "lexicon": dict(st.get("lexicon") or {}),
            "token_calibration_factor": float(st.get("token_calibration_factor", 1.0)),
            "undo_depth": len(st.get("history") or []),
        }

    def apply_lexicon_rule(self, source: str, target: str, *, reason: str = "reviewer_edit") -> Dict[str, Any]:
        src = source.strip()
        tgt = target.strip()
        if not src or not tgt or src == tgt:
            raise ValueError("source and target must be non-empty and distinct")
        safe, violations = check_immutable_security_core(src, tgt, reason)
        if not safe:
            raise PermissionError("; ".join(violations))
        st = self._read_state()
        prev_val = (st.get("lexicon") or {}).get(src)
        st.setdefault("history", []).append(
            {
                "action": "lexicon_set",
                "timestamp": _utc_now_iso(),
                "source": src,
                "previous_target": prev_val,
                "new_target": tgt,
                "reason": reason,
            }
        )
        st.setdefault("lexicon", {})[src] = tgt
        self._write_state(st)
        return self.snapshot()

    def calibrate_token_budget(self, *, estimated_tokens: int, actual_tokens: int, alpha: float = 0.25) -> Dict[str, Any]:
        if estimated_tokens <= 0 or actual_tokens <= 0:
            raise ValueError("estimated_tokens and actual_tokens must be positive")
        st = self._read_state()
        prev_factor = float(st.get("token_calibration_factor", 1.0))
        ratio = max(0.5, min(2.0, actual_tokens / float(estimated_tokens)))
        new_factor = round(max(0.7, min(1.5, prev_factor * (1.0 - alpha) + ratio * alpha)), 4)
        st.setdefault("history", []).append(
            {
                "action": "token_calibration",
                "timestamp": _utc_now_iso(),
                "previous_factor": prev_factor,
                "new_factor": new_factor,
                "estimated_tokens": estimated_tokens,
                "actual_tokens": actual_tokens,
            }
        )
        st["token_calibration_factor"] = new_factor
        self._write_state(st)
        return self.snapshot()

    def undo_last(self) -> Tuple[bool, Dict[str, Any]]:
        """1-click rollback of the most recent Tier 1 local change."""
        st = self._read_state()
        hist: List[Dict[str, Any]] = list(st.get("history") or [])
        if not hist:
            return False, self.snapshot()
        last = hist.pop()
        if last.get("action") == "lexicon_set":
            src = str(last["source"])
            prev = last.get("previous_target")
            if prev is None:
                (st.get("lexicon") or {}).pop(src, None)
            else:
                st.setdefault("lexicon", {})[src] = prev
        elif last.get("action") == "token_calibration":
            st["token_calibration_factor"] = float(last.get("previous_factor", 1.0))
        st["history"] = hist
        self._write_state(st)
        return True, self.snapshot()


# ---------------------------------------------------------------------------
# Tier 2-4: Governed Proposal -> Sandbox A/B Benchmark -> Approval & Rollback
# ---------------------------------------------------------------------------


@dataclass
class HarvestedTelemetryReport:
    ok: bool
    projects_scanned: int
    packets_loaded: int
    redaction_findings_stripped: int
    avg_fpr: float
    recurring_defects: Dict[str, int] = field(default_factory=dict)
    candidate_improvements: List[Dict[str, Any]] = field(default_factory=list)
    adult_labeled_packets_excluded: int = 0

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def harvest_evolution_packets(project_dirs: Sequence[Path]) -> HarvestedTelemetryReport:
    """Aggregate redacted `05_evolution_packet/telemetry_summary.json` packets across projects.

    Enforces ADR-017 Stage 6 isolation: packets flagged with `data_class == "adult_labeled"`
    or `excluded_from_self_evolution == True` are strictly skipped.
    """
    boot = _load_bootstrap_module()
    packets_loaded = 0
    excluded_adult = 0
    total_stripped = 0
    fprs: List[float] = []
    defects_agg: Dict[str, int] = {}
    candidates: List[Dict[str, Any]] = []

    for pdir in project_dirs:
        pkt_path = Path(pdir) / "05_evolution_packet" / "telemetry_summary.json"
        if not pkt_path.is_file():
            continue
        raw_txt = pkt_path.read_text(encoding="utf-8")
        redacted_txt, hits = boot.redact_text(raw_txt)
        total_stripped += int(hits)
        pkt = json.loads(redacted_txt)
        if str(pkt.get("data_class") or "").lower() == "adult_labeled" or bool(
            pkt.get("excluded_from_self_evolution")
        ):
            excluded_adult += 1
            continue
        packets_loaded += 1
        metrics = pkt.get("metrics") or {}
        if isinstance(metrics.get("fpr"), (int, float)):
            fprs.append(float(metrics["fpr"]))
        for d in pkt.get("recurring_defects") or []:
            code = str(d.get("defect_code") or "UNKNOWN")
            defects_agg[code] = defects_agg.get(code, 0) + max(1, int(d.get("occurrences", 1)))
        for c in pkt.get("candidate_improvements") or []:
            tier = str(c.get("tier") or "tier2_prompt_skill_patch")
            candidates.append(
                {
                    "project_id": str(pkt.get("project_id") or ""),
                    "tier": tier,
                    "kind": str(c.get("kind") or "prompt_rule"),
                    "target": str(c.get("target") or "digitizer_ssot"),
                    "rationale": str(c.get("rationale") or ""),
                    "requires_human_approval": tier != "tier1_auto_local",
                }
            )

    avg_fpr = round(sum(fprs) / len(fprs), 6) if fprs else 1.0
    return HarvestedTelemetryReport(
        ok=packets_loaded > 0,
        projects_scanned=len(project_dirs),
        packets_loaded=packets_loaded,
        redaction_findings_stripped=total_stripped,
        avg_fpr=avg_fpr,
        recurring_defects=defects_agg,
        candidate_improvements=candidates,
        adult_labeled_packets_excluded=excluded_adult,
    )


class GovernedEvolutionEngine:
    """Manages Tier 2–4 skill/prompt/subprogram proposals, Sandbox A/B gates, approval & rollback."""

    def __init__(self, store_dir: Optional[Path] = None) -> None:
        self.store_dir = Path(store_dir) if store_dir is not None else DEFAULT_EVOLUTION_STORE
        self.proposals_dir = self.store_dir / "proposals"
        self.proposals_dir.mkdir(parents=True, exist_ok=True)
        self.rejected_log = self.store_dir / "rejected_proposals.jsonl"
        self.releases_log = self.store_dir / "known_good_releases.jsonl"

    def _proposal_path(self, proposal_id: str) -> Path:
        safe_id = "".join(ch for ch in proposal_id if ch.isalnum() or ch in {"-", "_"})
        return self.proposals_dir / f"{safe_id}.json"

    def _append_jsonl(self, path: Path, record: Dict[str, Any]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")

    def _read_jsonl(self, path: Path) -> List[Dict[str, Any]]:
        if not path.is_file():
            return []
        rows: List[Dict[str, Any]] = []
        for line in path.read_text(encoding="utf-8").splitlines():
            s = line.strip()
            if s:
                rows.append(json.loads(s))
        return rows

    def create_proposal(
        self,
        *,
        tier: str,
        target: str,
        rationale: str,
        patch_summary: str,
        source_project_ids: Sequence[str] = (),
        proposal_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Create a redacted `skill-change-proposal-v1`; auto-rejects if touching immutable security core."""
        if tier not in VALID_TIERS:
            raise ValueError(f"Unsupported evolution tier: {tier}")
        boot = _load_bootstrap_module()
        clean_rationale, h1 = boot.redact_text(rationale)
        clean_patch, h2 = boot.redact_text(patch_summary)

        pid = proposal_id or f"prop-{uuid.uuid4().hex[:10]}"
        safe, violations = check_immutable_security_core(target, clean_patch, clean_rationale)

        proposal: Dict[str, Any] = {
            "schema_version": "skill-change-proposal-v1",
            "proposal_id": pid,
            "created_at": _utc_now_iso(),
            "tier": tier,
            "target": target,
            "rationale": clean_rationale,
            "patch_summary": clean_patch,
            "source_project_ids": list(source_project_ids),
            "requires_human_approval": tier != "tier1_auto_local",
            "redaction_verified": True,
            "redaction_findings_stripped": int(h1) + int(h2),
            "security_core_violations": violations,
            "status": "draft" if safe else "rejected",
            "sandbox_benchmark": None,
            "approval": None,
        }
        self._proposal_path(pid).write_text(json.dumps(proposal, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

        if not safe:
            self._append_jsonl(
                self.rejected_log,
                {
                    "proposal_id": pid,
                    "rejected_at": _utc_now_iso(),
                    "tier": tier,
                    "target": target,
                    "reasons": violations,
                },
            )
        return proposal

    def evaluate_proposal_sandbox(
        self,
        proposal_id: str,
        *,
        sandbox_runner: Optional[Callable[[Dict[str, Any]], Dict[str, Any]]] = None,
        min_pass_rate: float = 1.0,
    ) -> Dict[str, Any]:
        """Run Sandbox A/B Benchmark (`KAS-VN-DocBench`); transitions passed proposals to `awaiting_human_approval`."""
        p_path = self._proposal_path(proposal_id)
        if not p_path.is_file():
            raise FileNotFoundError(f"Proposal not found: {proposal_id}")
        proposal = json.loads(p_path.read_text(encoding="utf-8"))
        if proposal.get("status") == "rejected":
            return proposal

        if sandbox_runner is not None:
            bench = sandbox_runner(proposal)
        else:
            bench_script = REPO_ROOT / "benchmarks" / "kas_vn_docbench" / "run_benchmark.py"
            spec = importlib.util.spec_from_file_location("kas_vn_docbench_sandbox", bench_script)
            if spec is None or spec.loader is None:
                raise RuntimeError("Cannot load KAS-VN-DocBench runner")
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            syn = mod.run_synthetic_suite()
            bench = {
                "suite": syn["suite"],
                "passed": syn["passed"],
                "total": syn["total"],
                "pass_rate": syn["pass_rate"],
                "non_regression": syn["pass_rate"] >= min_pass_rate,
            }

        passed_gate = bool(bench.get("non_regression", False)) and float(bench.get("pass_rate", 0.0)) >= min_pass_rate
        proposal["sandbox_benchmark"] = {
            **bench,
            "evaluated_at": _utc_now_iso(),
            "passed_gate": passed_gate,
        }
        if passed_gate:
            # Separation of duties: Tier 2-4 NEVER self-promote; await explicit human owner approval.
            proposal["status"] = "awaiting_human_approval"
        else:
            proposal["status"] = "rejected"
            self._append_jsonl(
                self.rejected_log,
                {
                    "proposal_id": proposal_id,
                    "rejected_at": _utc_now_iso(),
                    "tier": proposal["tier"],
                    "target": proposal["target"],
                    "reasons": [f"SANDBOX_BENCHMARK_REGRESSION:pass_rate={bench.get('pass_rate')}"],
                },
            )
        p_path.write_text(json.dumps(proposal, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        return proposal

    def approve_and_promote(
        self,
        proposal_id: str,
        *,
        approver: str,
        release_id: str,
        ssot_version: str = "1.3.1",
    ) -> Dict[str, Any]:
        """Require human owner approval + passed sandbox benchmark before recording a known-good release."""
        human = approver.strip()
        if not human or human.lower() in {"agent", "auto", "self", "bot", "system"}:
            raise PermissionError("ADR-016 separation of duties requires an explicit human owner approver")

        p_path = self._proposal_path(proposal_id)
        if not p_path.is_file():
            raise FileNotFoundError(f"Proposal not found: {proposal_id}")
        proposal = json.loads(p_path.read_text(encoding="utf-8"))
        if proposal.get("status") != "awaiting_human_approval":
            raise PermissionError(
                f"Proposal {proposal_id} cannot be promoted from status '{proposal.get('status')}' "
                "(must pass sandbox benchmark -> awaiting_human_approval first)"
            )

        receipt_sha = hashlib.sha256(
            json.dumps(
                {"proposal_id": proposal_id, "release_id": release_id, "ssot_version": ssot_version, "approver": human},
                sort_keys=True,
            ).encode("utf-8")
        ).hexdigest()

        release_rec = {
            "release_id": release_id,
            "ssot_version": ssot_version,
            "ir_version": "2.2.0",
            "license": "Apache-2.0",
            "date": _utc_now_iso(),
            "status": "active",
            "promoted_from_proposal": proposal_id,
            "approved_by": human,
            "sha256": receipt_sha,
            "notes": f"Promoted {proposal['tier']} targeting {proposal['target']}",
        }
        self._append_jsonl(self.releases_log, release_rec)

        proposal["status"] = "promoted"
        proposal["approval"] = {
            "approved_by": human,
            "approved_at": _utc_now_iso(),
            "release_id": release_id,
            "sha256": receipt_sha,
        }
        p_path.write_text(json.dumps(proposal, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        return release_rec

    def list_releases(self) -> List[Dict[str, Any]]:
        return self._read_jsonl(self.releases_log)

    def current_active_release(self) -> Optional[Dict[str, Any]]:
        releases = self.list_releases()
        for rec in reversed(releases):
            if rec.get("status") == "active":
                return rec
        return releases[-1] if releases else None

    def rollback_to_release(self, target_release_id: str, *, actor: str, reason: str) -> Dict[str, Any]:
        """Append an auditable rollback entry restoring a prior known-good release without rewriting history."""
        releases = self.list_releases()
        match = next((r for r in releases if r.get("release_id") == target_release_id), None)
        if match is None:
            raise KeyError(f"Known-good release not found: {target_release_id}")
        rollback_rec = {
            "release_id": f"{target_release_id}-rollback-{uuid.uuid4().hex[:6]}",
            "restored_release_id": target_release_id,
            "ssot_version": match.get("ssot_version", "1.2.0"),
            "ir_version": match.get("ir_version", "2.2.0"),
            "license": match.get("license", "Apache-2.0"),
            "date": _utc_now_iso(),
            "status": "active",
            "rollback_by": actor.strip() or "owner",
            "rollback_reason": reason.strip() or "manual_rollback",
        }
        self._append_jsonl(self.releases_log, rollback_rec)
        return rollback_rec

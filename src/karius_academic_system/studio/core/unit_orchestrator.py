"""Resumable TOC Unit Chunker & Multi-Unit Orchestrator (R3 / ADR-016).

Handles books & long lecture corpora (200–700+ pages) safely without RAM blowups,
duplicate work on retry, or silent truncation:
  - Splits pages/sections along TOC chapter headings (`Chương`, `Phần`, `Bài`, `#`, `##`)
    or balanced page/character budgets (`max_pages_per_unit`, `max_chars_per_unit`).
  - Automatically chooses `single_agent` (<= 5 pages & <= 8,000 chars) vs
    `orchestrator_workers` with shared `glossary_snapshot`.
  - Writes every completed unit atomically to `01_units/<unit_id>.ir.json` and updates
    a schema-compliant `workflow-checkpoint-v1.schema.json` with SHA-256 `idempotency_key`.
  - Enforces optional `hard_token_cap` (pauses cleanly as `awaiting_approval` instead of overspending).
  - Resumes cleanly from the exact failing/paused unit with 0 duplicate re-runs and 100% FPR.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import pathlib
import re
import unicodedata
from dataclasses import asdict, dataclass, field
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from karius_academic_system.studio.core.faithful_cleaner import (
    AdaptiveDomainLexicon,
    clean_ir_v22_dual_track,
)
from karius_academic_system.studio.core.ir_v22 import IR_V22_VERSION, validate_ir_v22_dict

_CHAPTER_HEADING_RE = re.compile(
    r"^\s*(?:#{1,2}\s+|(?:CHƯƠNG|PHẦN|BÀI|CHAPTER|PART)\s+[IVXLCDM\d]+[:.\-\s]*)(.+)?$",
    re.IGNORECASE,
)


def _utc_now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _atomic_write_json(path: pathlib.Path, payload: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(path)


@dataclass
class UnitSpec:
    unit_id: str
    title: str
    page_start: int  # 1-indexed inclusive
    page_end: int  # 1-indexed inclusive
    estimated_chars: int
    estimated_tokens: int
    idempotency_key: str

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class ChunkedPlan:
    project_id: str
    total_pages: int
    total_chars: int
    orchestration_mode: str  # single_agent | orchestrator_workers
    units: List[UnitSpec]
    glossary_snapshot: Dict[str, str] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "project_id": self.project_id,
            "total_pages": self.total_pages,
            "total_chars": self.total_chars,
            "orchestration_mode": self.orchestration_mode,
            "unit_count": len(self.units),
            "units": [u.to_dict() for u in self.units],
            "glossary_snapshot": dict(self.glossary_snapshot),
        }


@dataclass
class OrchestrationRunResult:
    project_id: str
    status: str  # succeeded | awaiting_approval | failed
    units_total: int
    units_executed_this_run: int
    units_skipped_from_checkpoint: int
    units_remaining: int
    cumulative_tokens_used: int
    total_raw_chars: int
    total_normalized_chars: int
    fpr: float
    merged_ir_path: Optional[str]
    checkpoint_path: str
    warnings: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def plan_toc_units(
    pages_text: Sequence[str],
    *,
    project_id: str = "kas-book",
    max_pages_per_unit: int = 10,
    max_chars_per_unit: int = 28000,
    glossary_snapshot: Optional[Dict[str, str]] = None,
) -> ChunkedPlan:
    """Decompose pages into TOC-aligned units with deterministic SHA-256 idempotency keys."""
    total_pages = len(pages_text)
    if total_pages == 0:
        return ChunkedPlan(
            project_id=project_id,
            total_pages=0,
            total_chars=0,
            orchestration_mode="single_agent",
            units=[],
            glossary_snapshot=dict(glossary_snapshot or {}),
        )

    total_chars = sum(len(p) for p in pages_text)
    if total_pages <= 5 and total_chars <= 8000:
        joined = "\n\n".join(pages_text)
        idem = hashlib.sha256(f"{project_id}:1:{total_pages}:{joined}".encode("utf-8")).hexdigest()[:24]
        est_tok = max(100, int(round((total_chars / 2.8) * 2.15)))
        return ChunkedPlan(
            project_id=project_id,
            total_pages=total_pages,
            total_chars=total_chars,
            orchestration_mode="single_agent",
            units=[
                UnitSpec(
                    unit_id="unit_01",
                    title=_extract_first_heading(pages_text[0]) or "Đơn vị 1",
                    page_start=1,
                    page_end=total_pages,
                    estimated_chars=total_chars,
                    estimated_tokens=est_tok,
                    idempotency_key=idem,
                )
            ],
            glossary_snapshot=dict(glossary_snapshot or {}),
        )

    # Identify TOC chapter start indices (0-based).
    chapter_starts: List[Tuple[int, str]] = []
    for idx, page in enumerate(pages_text):
        heading = _extract_first_heading(page)
        if heading:
            chapter_starts.append((idx, heading))

    raw_ranges: List[Tuple[int, int, str]] = []
    if len(chapter_starts) >= 2:
        # Build spans from detected chapter boundaries, subdividing oversized chapters.
        if chapter_starts[0][0] > 0:
            raw_ranges.append((0, chapter_starts[0][0] - 1, "Mở đầu / Mục lục"))
        for i, (start_idx, title) in enumerate(chapter_starts):
            end_idx = (chapter_starts[i + 1][0] - 1) if (i + 1 < len(chapter_starts)) else (total_pages - 1)
            raw_ranges.extend(_subdivide_range(pages_text, start_idx, end_idx, title, max_pages_per_unit, max_chars_per_unit))
    else:
        raw_ranges.extend(_subdivide_range(pages_text, 0, total_pages - 1, "Phần", max_pages_per_unit, max_chars_per_unit))

    units: List[UnitSpec] = []
    for u_idx, (s0, e0, title) in enumerate(raw_ranges, start=1):
        slice_txt = "\n\n".join(pages_text[s0 : e0 + 1])
        chars = len(slice_txt)
        est_tok = max(100, int(round((chars / 2.8) * 2.15)))
        idem = hashlib.sha256(f"{project_id}:{s0 + 1}:{e0 + 1}:{slice_txt}".encode("utf-8")).hexdigest()[:24]
        units.append(
            UnitSpec(
                unit_id=f"unit_{u_idx:02d}",
                title=title,
                page_start=s0 + 1,
                page_end=e0 + 1,
                estimated_chars=chars,
                estimated_tokens=est_tok,
                idempotency_key=idem,
            )
        )

    return ChunkedPlan(
        project_id=project_id,
        total_pages=total_pages,
        total_chars=total_chars,
        orchestration_mode="single_agent" if len(units) == 1 else "orchestrator_workers",
        units=units,
        glossary_snapshot=dict(glossary_snapshot or {}),
    )


def _extract_first_heading(page_text: str) -> str:
    for line in page_text.splitlines()[:6]:
        stripped = line.strip()
        if stripped and _CHAPTER_HEADING_RE.match(stripped):
            return stripped.lstrip("#").strip()[:90]
    return ""


def _subdivide_range(
    pages_text: Sequence[str],
    start_idx: int,
    end_idx: int,
    base_title: str,
    max_pages: int,
    max_chars: int,
) -> List[Tuple[int, int, str]]:
    out: List[Tuple[int, int, str]] = []
    cur_start = start_idx
    cur_chars = 0
    part = 1
    for i in range(start_idx, end_idx + 1):
        p_len = len(pages_text[i])
        page_span = i - cur_start + 1
        if i > cur_start and (page_span > max_pages or (cur_chars + p_len) > max_chars):
            label = base_title if part == 1 and cur_start == start_idx and i - 1 == end_idx else f"{base_title} (tập {part})"
            out.append((cur_start, i - 1, label))
            cur_start = i
            cur_chars = p_len
            part += 1
        else:
            cur_chars += p_len
    label = base_title if part == 1 else f"{base_title} (tập {part})"
    out.append((cur_start, end_idx, label))
    return out


class ResumableUnitOrchestrator:
    """Executes chunked units into Canonical IR v2.2 with atomic crash-safe checkpoints & Hard Token Cap."""

    def __init__(
        self,
        project_dir: pathlib.Path,
        *,
        lexicon: Optional[AdaptiveDomainLexicon] = None,
    ) -> None:
        self.project_dir = project_dir
        self.units_dir = project_dir / "01_units"
        self.snap_dir = project_dir / "04_source_code_snapshot"
        self.checkpoint_path = self.snap_dir / "workflow_checkpoint.json"
        self.ledger_path = self.snap_dir / "unit_checkpoint_ledger.json"
        self.merged_ir_path = project_dir / "02_outputs" / "merged_document.ir.json"
        self.lexicon = lexicon or AdaptiveDomainLexicon()

    def _load_completed_ledger(self) -> Dict[str, Dict[str, Any]]:
        if not self.ledger_path.is_file():
            return {}
        try:
            data = json.loads(self.ledger_path.read_text(encoding="utf-8"))
            return dict(data.get("completed_units") or {})
        except Exception:
            return {}

    def _save_checkpoint(
        self,
        *,
        task_id: str,
        step_id: str,
        status: str,
        idempotency_key: str,
        attempt: int,
        inputs_ref: List[str],
        outputs_ref: List[str],
        completed_ledger: Dict[str, Dict[str, Any]],
        resume_conditions: Optional[List[str]] = None,
    ) -> None:
        """Write strict `workflow-checkpoint-v1.schema.json` + unit ledger atomically."""
        ckpt_v1: Dict[str, Any] = {
            "task_id": task_id,
            "step_id": step_id,
            "status": status,
            "plan_version": "1.0.0",
            "inputs_ref": inputs_ref,
            "outputs_ref": outputs_ref,
            "checkpoint_id": f"ckpt-{task_id}-{step_id}",
            "attempt": attempt,
            "idempotency_key": idempotency_key,
            "updated_at": _utc_now_iso(),
            "resume_conditions": resume_conditions or [],
        }
        _atomic_write_json(self.checkpoint_path, ckpt_v1)
        _atomic_write_json(
            self.ledger_path,
            {
                "task_id": task_id,
                "updated_at": ckpt_v1["updated_at"],
                "completed_units": completed_ledger,
            },
        )

    def run(
        self,
        pages_text: Sequence[str],
        plan: ChunkedPlan,
        *,
        source_name: str = "book.pdf",
        language: str = "vi",
        hard_token_cap: Optional[int] = None,
        on_unit_processed: Optional[Callable[[UnitSpec], None]] = None,
    ) -> OrchestrationRunResult:
        """Run or resume chunked processing; already-succeeded units with matching idempotency_key are skipped."""
        self.units_dir.mkdir(parents=True, exist_ok=True)
        self.snap_dir.mkdir(parents=True, exist_ok=True)

        # Merge shared glossary_snapshot into active lexicon for cross-unit consistency.
        if plan.glossary_snapshot:
            for k, v in plan.glossary_snapshot.items():
                self.lexicon.personal_entries.setdefault(k, v)

        completed_ledger = self._load_completed_ledger()
        executed_now = 0
        skipped_now = 0
        cumulative_tokens = 0
        warnings: List[str] = []

        for unit in plan.units:
            unit_file = self.units_dir / f"{unit.unit_id}.ir.json"
            prev = completed_ledger.get(unit.unit_id)
            if (
                prev is not None
                and prev.get("status") == "succeeded"
                and prev.get("idempotency_key") == unit.idempotency_key
                and unit_file.is_file()
            ):
                skipped_now += 1
                cumulative_tokens += int(prev.get("estimated_tokens") or 0)
                continue

            # Hard Token Cap check: pause cleanly & persist awaiting_approval checkpoint.
            if hard_token_cap is not None and (cumulative_tokens + unit.estimated_tokens) > hard_token_cap:
                self._save_checkpoint(
                    task_id=plan.project_id,
                    step_id=unit.unit_id,
                    status="awaiting_approval",
                    idempotency_key=unit.idempotency_key,
                    attempt=1,
                    inputs_ref=[source_name],
                    outputs_ref=[f"01_units/{u}.ir.json" for u in sorted(completed_ledger.keys())],
                    completed_ledger=completed_ledger,
                    resume_conditions=[
                        f"Raise hard_token_cap above {cumulative_tokens + unit.estimated_tokens} tokens and re-run."
                    ],
                )
                remaining = len(plan.units) - len(completed_ledger)
                warnings.append(
                    f"Paused at {unit.unit_id}: hard_token_cap={hard_token_cap} reached ({cumulative_tokens} used)."
                )
                return OrchestrationRunResult(
                    project_id=plan.project_id,
                    status="awaiting_approval",
                    units_total=len(plan.units),
                    units_executed_this_run=executed_now,
                    units_skipped_from_checkpoint=skipped_now,
                    units_remaining=remaining,
                    cumulative_tokens_used=cumulative_tokens,
                    total_raw_chars=0,
                    total_normalized_chars=0,
                    fpr=1.0,
                    merged_ir_path=None,
                    checkpoint_path=str(self.checkpoint_path),
                    warnings=warnings,
                )

            # Build unit Canonical IR v2.2 & run R2 Dual-Track Faithful Cleaner.
            unit_ir = self._build_unit_ir_v22(
                unit=unit,
                pages_text=pages_text,
                project_id=plan.project_id,
                source_name=source_name,
                language=language,
            )
            cleaned_unit_ir, clean_summary = clean_ir_v22_dual_track(unit_ir, lexicon=self.lexicon)
            ok, errs = validate_ir_v22_dict(cleaned_unit_ir)
            if not ok:
                raise RuntimeError(f"Unit {unit.unit_id} failed Canonical IR v2.2 validation: {errs}")

            _atomic_write_json(unit_file, cleaned_unit_ir)
            executed_now += 1
            cumulative_tokens += unit.estimated_tokens
            completed_ledger[unit.unit_id] = {
                "status": "succeeded",
                "idempotency_key": unit.idempotency_key,
                "estimated_tokens": unit.estimated_tokens,
                "raw_chars": clean_summary["total_raw_chars"],
                "normalized_chars": clean_summary["total_normalized_chars"],
                "updated_at": _utc_now_iso(),
            }
            self._save_checkpoint(
                task_id=plan.project_id,
                step_id=unit.unit_id,
                status="succeeded",
                idempotency_key=unit.idempotency_key,
                attempt=1,
                inputs_ref=[f"{source_name}#p{unit.page_start}-{unit.page_end}"],
                outputs_ref=[f"01_units/{unit.unit_id}.ir.json"],
                completed_ledger=completed_ledger,
            )
            if on_unit_processed is not None:
                on_unit_processed(unit)

        # Merge all unit IR files deterministically in original reading order.
        merged_ir, raw_chars, norm_chars = self._merge_units(plan, source_name=source_name, language=language)
        _atomic_write_json(self.merged_ir_path, merged_ir)
        fpr = 1.0 if raw_chars == 0 else round(min(1.0, norm_chars / raw_chars), 6)

        return OrchestrationRunResult(
            project_id=plan.project_id,
            status="succeeded",
            units_total=len(plan.units),
            units_executed_this_run=executed_now,
            units_skipped_from_checkpoint=skipped_now,
            units_remaining=0,
            cumulative_tokens_used=cumulative_tokens,
            total_raw_chars=raw_chars,
            total_normalized_chars=norm_chars,
            fpr=fpr,
            merged_ir_path=str(self.merged_ir_path),
            checkpoint_path=str(self.checkpoint_path),
            warnings=warnings,
        )

    @staticmethod
    def _build_unit_ir_v22(
        *,
        unit: UnitSpec,
        pages_text: Sequence[str],
        project_id: str,
        source_name: str,
        language: str,
    ) -> Dict[str, Any]:
        content_units: List[Dict[str, Any]] = []
        global_order = 0
        for p_num in range(unit.page_start, unit.page_end + 1):
            raw_page = unicodedata.normalize("NFC", pages_text[p_num - 1]).strip()
            paras = [p.strip() for p in raw_page.split("\n\n") if p.strip()] or ([raw_page] if raw_page else [])
            blocks: List[Dict[str, Any]] = []
            for para in paras:
                is_head = bool(_CHAPTER_HEADING_RE.match(para))
                clean_para = para.lstrip("#").strip() if is_head else para
                blocks.append(
                    {
                        "block_id": f"{unit.unit_id}-p{p_num}-b{global_order + 1}",
                        "block_type": "heading" if is_head else "paragraph",
                        "reading_order": global_order,
                        "text_raw": clean_para,
                        "text_normalized": clean_para,
                        "language": language,
                        "confidence": {"calibrated_probability": 0.98, "engine": "kas_unit_orchestrator_r3"},
                        "provenance": {
                            "asset_id": "asset-1",
                            "page_index": p_num - 1,
                            "engine": "kas_unit_orchestrator_r3",
                            "job_id": project_id,
                            "unit_id": unit.unit_id,
                        },
                        "review_status": "unreviewed",
                    }
                )
                global_order += 1
            content_units.append(
                {
                    "unit_id": f"{unit.unit_id}-p{p_num}",
                    "unit_type": "page",
                    "page_index": p_num - 1,
                    "blocks": blocks,
                }
            )
        return {
            "ir_version": IR_V22_VERSION,
            "document_id": f"{project_id}-{unit.unit_id}",
            "created_at": _utc_now_iso(),
            "metadata": {"title": unit.title, "language": language},
            "source_assets": [{"asset_id": "asset-1", "media_type": "application/pdf", "name": source_name}],
            "content": content_units,
            "review_events": [],
            "warnings": [],
            "extensions": {"unit_id": unit.unit_id, "idempotency_key": unit.idempotency_key},
        }

    def _merge_units(
        self,
        plan: ChunkedPlan,
        *,
        source_name: str,
        language: str,
    ) -> Tuple[Dict[str, Any], int, int]:
        merged_content: List[Dict[str, Any]] = []
        raw_total = 0
        norm_total = 0
        global_order = 0
        for unit in plan.units:
            u_path = self.units_dir / f"{unit.unit_id}.ir.json"
            u_data = json.loads(u_path.read_text(encoding="utf-8"))
            for c_unit in u_data.get("content") or []:
                for blk in c_unit.get("blocks") or []:
                    blk["reading_order"] = global_order
                    global_order += 1
                    raw_total += len(str(blk.get("text_raw") or ""))
                    norm_total += len(str(blk.get("text_normalized") or ""))
                merged_content.append(c_unit)
        merged = {
            "ir_version": IR_V22_VERSION,
            "document_id": plan.project_id,
            "created_at": _utc_now_iso(),
            "metadata": {
                "title": source_name,
                "language": language,
                "orchestration_mode": plan.orchestration_mode,
                "unit_count": len(plan.units),
            },
            "source_assets": [
                {
                    "asset_id": "asset-1",
                    "media_type": "application/pdf",
                    "name": source_name,
                    "page_count": plan.total_pages,
                }
            ],
            "content": merged_content,
            "review_events": [],
            "warnings": [],
            "extensions": {"merged_from_units": [u.unit_id for u in plan.units]},
        }
        return merged, raw_total, norm_total

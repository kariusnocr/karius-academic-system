"""Batch & Rolling-Book Digitization Project Manager with Atomic Checkpoint/Resume (`project.py`, L3)."""

from __future__ import annotations

import json
import os
import re
import shutil
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence

from karius_academic_system.studio.builders import export_document
from karius_academic_system.studio.core.ir import BlockType, CanonicalDocument, DocBlock, DocumentMetadata
from karius_academic_system.studio.core.normalizer import normalize_v6_filename
from karius_academic_system.studio.pipelines.qa import audit_canonical_document
from karius_academic_system.studio.pipelines.studio import detect_input_kind, run_studio_pipeline
from karius_academic_system.studio.vision.htr import extract_review_queue

_BATCH_SUPPORTED_EXTS = frozenset({
    ".pdf", ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".webp", ".bmp",
    ".mp3", ".m4a", ".wav", ".flac", ".ogg", ".opus", ".mp4", ".mkv", ".mov", ".webm",
    ".srt", ".vtt", ".docx", ".pptx", ".xlsx", ".epub", ".html", ".htm", ".md", ".txt", ".csv", ".tsv", ".json",
})


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def get_studio_projects_root() -> Path:
    data_dir = os.environ.get("KAS_DATA_DIR", "").strip()
    base = Path(data_dir).expanduser() if data_dir else (Path.home() / ".local" / "share" / "kas")
    root = base / "studio" / "projects"
    root.mkdir(parents=True, exist_ok=True)
    return root


@dataclass
class StudioTaskItem:
    item_id: str
    order: int
    title: str
    source_path: str
    kind: str = "auto"
    mode: str = "auto"
    page_from: int = 1
    page_to: Optional[int] = None
    status: str = "pending"
    ir_json_path: str = ""
    outputs: Dict[str, str] = field(default_factory=dict)
    qa_score: float = 0.0
    word_count: int = 0
    review_items: int = 0
    error: str = ""
    elapsed_sec: float = 0.0
    drive_url: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "StudioTaskItem":
        known = {f.name for f in cls.__dataclass_fields__.values()}
        return cls(**{k: v for k, v in data.items() if k in known})


@dataclass
class StudioProject:
    project_id: str
    name: str
    project_type: str = "batch"
    work_dir: str = ""
    output_dir: str = ""
    formats: List[str] = field(default_factory=lambda: ["docx", "pdf", "md"])
    engine: str = "auto"
    docx_preset: str = "academic_vn"
    pptx_theme: str = "academic_navy"
    latex_template: str = "article_vn"
    watermark: str = ""
    auto_deskew: bool = True
    hybrid_verify: bool = False
    drive_folder_id: str = ""
    status: str = "created"
    items: List[StudioTaskItem] = field(default_factory=list)
    merged_ir_path: str = ""
    merged_outputs: Dict[str, str] = field(default_factory=dict)
    created_at: str = field(default_factory=_now_iso)
    updated_at: str = field(default_factory=_now_iso)

    def progress_summary(self) -> Dict[str, Any]:
        total = len(self.items)
        done = sum(1 for it in self.items if it.status == "completed")
        failed = sum(1 for it in self.items if it.status == "failed")
        running = sum(1 for it in self.items if it.status == "running")
        return {
            "total": total, "completed": done, "failed": failed, "running": running,
            "pending": total - done - failed - running,
            "percent": round((done / float(max(1, total))) * 100.0, 1) if total else 0.0,
            "total_words": sum(it.word_count for it in self.items),
            "total_review_items": sum(it.review_items for it in self.items),
        }

    def to_dict(self) -> Dict[str, Any]:
        return {**asdict(self), "items": [it.to_dict() for it in self.items], "progress": self.progress_summary()}

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "StudioProject":
        d = dict(data)
        d.pop("progress", None)
        raw_items = d.pop("items", None) or []
        known = {f.name for f in cls.__dataclass_fields__.values()}
        return cls(**{k: v for k, v in d.items() if k in known}, items=[StudioTaskItem.from_dict(it) for it in raw_items if isinstance(it, dict)])


def _safe_project_id(name: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9_-]+", "_", (name or "project").strip()).strip("_")[:40].lower() or "project"
    return f"{slug}_{uuid.uuid4().hex[:6]}"


def _estimate_pdf_pages(pdf_path: Path) -> int:
    try:
        import pypdfium2 as pdfium  # type: ignore[import-not-found]

        d = pdfium.PdfDocument(str(pdf_path))
        try:
            return max(1, len(d))
        finally:
            d.close()
    except Exception:
        pass
    try:
        raw = pdf_path.read_bytes()
        return max(1, raw.count(b"/Type /Page ") + raw.count(b"/Type /Page\n"))
    except Exception:
        return 1


class StudioProjectManager:
    """Manage batch and rolling-book digitization projects with atomic checkpoints."""

    def __init__(self, root_dir: Optional[Path] = None) -> None:
        self.root_dir: Path = Path(root_dir).resolve() if root_dir is not None else get_studio_projects_root()
        self.root_dir.mkdir(parents=True, exist_ok=True)

    def _project_json_path(self, project_id: str) -> Path:
        return self.root_dir / re.sub(r"[^a-zA-Z0-9_.-]+", "_", project_id.strip()) / "studio_project.json"

    def save_project(self, project: StudioProject) -> Path:
        project.updated_at = _now_iso()
        p = self._project_json_path(project.project_id)
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(project.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(p)
        return p

    def get_project(self, project_id: str) -> Optional[StudioProject]:
        p = self._project_json_path(project_id)
        return StudioProject.from_dict(json.loads(p.read_text(encoding="utf-8"))) if p.is_file() else None

    def list_projects(self) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        if not self.root_dir.is_dir():
            return out
        for child in sorted(self.root_dir.iterdir(), reverse=True):
            pj = child / "studio_project.json"
            if pj.is_file():
                try:
                    out.append(StudioProject.from_dict(json.loads(pj.read_text(encoding="utf-8"))).to_dict())
                except Exception:
                    continue
        out.sort(key=lambda x: str(x.get("updated_at") or ""), reverse=True)
        return out

    def delete_project(self, project_id: str) -> bool:
        p = self._project_json_path(project_id)
        if not p.parent.is_dir() or p.parent == self.root_dir:
            return False
        shutil.rmtree(p.parent, ignore_errors=True)
        return True

    def create_batch_project(
        self, name: str, sources: Sequence[Path], *, output_dir: Optional[Path] = None,
        formats: Sequence[str] = ("docx", "pdf", "md"), mode: str = "auto", engine: str = "auto",
        docx_preset: str = "academic_vn", pptx_theme: str = "academic_navy", latex_template: str = "article_vn",
        watermark: str = "", auto_deskew: bool = True, hybrid_verify: bool = False, drive_folder_id: str = "",
    ) -> StudioProject:
        pid = _safe_project_id(name)
        proj_dir = self.root_dir / pid
        eff_out = Path(output_dir).resolve() if output_dir else (proj_dir / "outputs")
        eff_out.mkdir(parents=True, exist_ok=True)
        expanded: List[Path] = []
        for s in sources:
            sp = Path(s).expanduser().resolve()
            if sp.is_dir():
                expanded.extend(c for c in sorted(sp.rglob("*")) if c.is_file() and c.suffix.lower() in _BATCH_SUPPORTED_EXTS and not c.name.startswith("."))
            elif sp.is_file():
                expanded.append(sp)
        items = [StudioTaskItem(f"item_{idx:03d}", idx, fp.stem, str(fp), detect_input_kind(fp), mode) for idx, fp in enumerate(expanded, 1)]
        proj = StudioProject(
            pid, name or "Dự án Số hóa Hàng loạt", "batch", str(proj_dir), str(eff_out),
            [f.strip().lower() for f in formats if f.strip()], engine, docx_preset, pptx_theme, latex_template,
            watermark, auto_deskew, hybrid_verify, drive_folder_id, items=items,
        )
        self.save_project(proj)
        return proj

    def create_rolling_book_project(
        self, name: str, source_path: Path, *, max_pages_per_unit: int = 50, total_pages_override: Optional[int] = None,
        toc_entries: Optional[List[Dict[str, Any]]] = None, output_dir: Optional[Path] = None,
        formats: Sequence[str] = ("docx", "pdf", "epub", "md"), engine: str = "auto", docx_preset: str = "academic_vn",
        watermark: str = "", drive_folder_id: str = "",
    ) -> StudioProject:
        src = Path(source_path).expanduser().resolve()
        pid = _safe_project_id(name or src.stem)
        proj_dir = self.root_dir / pid
        eff_out = Path(output_dir).resolve() if output_dir else (proj_dir / "outputs")
        eff_out.mkdir(parents=True, exist_ok=True)

        kind = detect_input_kind(src)
        total_pages = total_pages_override or (_estimate_pdf_pages(src) if kind == "pdf" else 1)
        eff_mode = "ocr" if kind == "pdf" else "auto"
        items: List[StudioTaskItem] = []
        chapters = [e for e in (toc_entries or []) if int(e.get("level", 1)) == 1 and int(e.get("page", 0)) > 0]
        if len(chapters) >= 2 and total_pages > max_pages_per_unit:
            starts = [1, *(max(1, min(total_pages, int(c["page"]))) for c in chapters[1:])]
            for idx, ch in enumerate(chapters, 1):
                p_start, p_end = starts[idx - 1], (starts[idx] - 1) if idx < len(starts) else total_pages
                if p_end >= p_start:
                    items.append(StudioTaskItem(f"unit_{len(items) + 1:02d}", len(items) + 1, str(ch.get("title") or f"Chương {idx}"), str(src), kind, eff_mode, p_start, p_end))
        elif total_pages <= max_pages_per_unit:
            items.append(StudioTaskItem("unit_01", 1, f"Đơn vị 01 — {name or src.stem}", str(src), kind, eff_mode, 1, total_pages))
        else:
            for u_idx, start_p in enumerate(range(1, total_pages + 1, max(1, max_pages_per_unit)), 1):
                end_p = min(total_pages, start_p + max_pages_per_unit - 1)
                items.append(StudioTaskItem(f"unit_{u_idx:02d}", u_idx, f"Đơn vị {u_idx:02d} (Trang {start_p}–{end_p})", str(src), kind, eff_mode, start_p, end_p))

        proj = StudioProject(
            pid, name or src.stem, "rolling_book", str(proj_dir), str(eff_out),
            [f.strip().lower() for f in formats if f.strip()], engine, docx_preset,
            watermark=watermark, drive_folder_id=drive_folder_id, items=items,
        )
        self.save_project(proj)
        return proj

    def split_unit(self, project_id: str, item_id: str, split_at_page: int) -> StudioProject:
        proj = self.get_project(project_id)
        if proj is None:
            raise ValueError(f"Không tìm thấy dự án: {project_id}")
        new_items: List[StudioTaskItem] = []
        found = False
        for it in proj.items:
            if it.item_id != item_id:
                new_items.append(it)
                continue
            found = True
            p_end = it.page_to or it.page_from
            if not (it.page_from < split_at_page <= p_end):
                raise ValueError(f"Trang chia {split_at_page} phải nằm trong ({it.page_from}, {p_end}].")
            new_items.extend([
                StudioTaskItem(it.item_id, it.order, f"{it.title} (Phần A: tr.{it.page_from}–{split_at_page - 1})", it.source_path, it.kind, it.mode, it.page_from, split_at_page - 1),
                StudioTaskItem(f"{it.item_id}_b", it.order + 1, f"{it.title} (Phần B: tr.{split_at_page}–{p_end})", it.source_path, it.kind, it.mode, split_at_page, p_end),
            ])
        if not found:
            raise ValueError(f"Không tìm thấy đơn vị `{item_id}` trong dự án `{project_id}`.")
        for idx, it in enumerate(new_items, 1):
            it.order, it.item_id = idx, f"unit_{idx:02d}"
        proj.items = new_items
        self.save_project(proj)
        return proj

    def merge_units(self, project_id: str, item_id_a: str, item_id_b: str) -> StudioProject:
        proj = self.get_project(project_id)
        if proj is None:
            raise ValueError(f"Không tìm thấy dự án: {project_id}")
        idx_a = next((i for i, it in enumerate(proj.items) if it.item_id == item_id_a), -1)
        idx_b = next((i for i, it in enumerate(proj.items) if it.item_id == item_id_b), -1)
        if idx_a < 0 or idx_b < 0 or abs(idx_a - idx_b) != 1:
            raise ValueError("Hai đơn vị cần gộp phải tồn tại và đứng liền kề nhau.")
        lo, hi = min(idx_a, idx_b), max(idx_a, idx_b)
        ua, ub = proj.items[lo], proj.items[hi]
        merged = StudioTaskItem(ua.item_id, ua.order, f"{ua.title} + {ub.title}", ua.source_path, ua.kind, ua.mode, min(ua.page_from, ub.page_from), max(ua.page_to or ua.page_from, ub.page_to or ub.page_from))
        proj.items = proj.items[:lo] + [merged] + proj.items[hi + 1 :]
        for idx, it in enumerate(proj.items, 1):
            it.order, it.item_id = idx, f"unit_{idx:02d}"
        self.save_project(proj)
        return proj

    def merge_project_documents(self, project: StudioProject, *, formats: Optional[Sequence[str]] = None) -> Dict[str, Any]:
        all_blocks: List[DocBlock] = []
        all_footnotes, all_segs, loaded_count = [], [], 0
        for it in sorted(project.items, key=lambda x: x.order):
            if it.status != "completed" or not it.ir_json_path or not (ir_p := Path(it.ir_json_path)).is_file():
                continue
            sub_doc = CanonicalDocument.load(ir_p)
            loaded_count += 1
            if len(project.items) > 1:
                all_blocks.append(DocBlock(BlockType.HEADING_1, text=it.title))
            all_blocks.extend(sub_doc.blocks)
            all_footnotes.extend(sub_doc.footnotes)
            all_segs.extend(sub_doc.transcript_segments)

        merged_doc = CanonicalDocument(metadata=DocumentMetadata(title=project.name, source_type=f"studio_{project.project_type}_merged", pipeline_used=f"studio_project:{project.project_id}"), blocks=all_blocks, footnotes=all_footnotes, transcript_segments=all_segs)
        out_dir = Path(project.output_dir) / "_merged"
        out_dir.mkdir(parents=True, exist_ok=True)
        base_slug = normalize_v6_filename(project.name, max_len=72)
        ir_out = merged_doc.save(out_dir / f"{base_slug}_HOAN_CHINH.kasdoc.json")

        built_map: Dict[str, str] = {}
        artifacts: List[Path] = []
        for fmt in list(formats or project.formats or ["docx", "pdf", "md"]):
            fc = fmt.lower().lstrip(".")
            dest = (out_dir / f"{base_slug}_SecondBrain") if fc in {"second_brain", "brain", "obsidian"} else (out_dir / f"{base_slug}_HOAN_CHINH.{fc}")
            built = export_document(merged_doc, dest, fmt=fc, preset=project.docx_preset, theme=project.pptx_theme, latex_template=project.latex_template, watermark=project.watermark)
            built_map[fc] = str(built)
            artifacts.append(built)

        qa = audit_canonical_document(merged_doc, artifact_paths=artifacts)
        project.merged_ir_path, project.merged_outputs = str(ir_out), built_map
        self.save_project(project)
        return {"ok": True, "merged_units": loaded_count, "ir_json_path": str(ir_out), "outputs": built_map, "qa": qa.to_dict()}

    def _run_single_item(self, proj: StudioProject, it: StudioTaskItem) -> StudioTaskItem:
        t0 = time.time()
        it.status, it.error = "running", ""
        item_out = Path(proj.output_dir) / f"{it.order:03d}_{normalize_v6_filename(it.title, max_len=50)}"
        try:
            res = run_studio_pipeline(
                Path(it.source_path), item_out, formats=proj.formats, title=it.title, force_mode=it.mode, engine=proj.engine,
                docx_preset=proj.docx_preset, pptx_theme=proj.pptx_theme, latex_template=proj.latex_template, watermark=proj.watermark,
                auto_deskew=proj.auto_deskew, hybrid_verify=proj.hybrid_verify, page_from=it.page_from, page_to=it.page_to, max_workers=1,
            )
            it.ir_json_path, it.outputs = res.ir_json_path, dict(res.outputs)
            it.qa_score = float(res.qa_report.score) if res.qa_report else 100.0
            it.word_count = int(res.qa_report.word_count) if res.qa_report else 0
            if res.ir_json_path and Path(res.ir_json_path).is_file():
                it.review_items = len(extract_review_queue(CanonicalDocument.load(Path(res.ir_json_path))))
            it.status = "completed"
        except Exception as exc:
            it.status, it.error = "failed", str(exc)
        it.elapsed_sec = round(time.time() - t0, 2)
        return it

    def run_project(
        self, project_id: str, *, resume: bool = True, max_workers: int = 2, merge_outputs: bool = False,
        upload_to_drive: bool = False, progress_callback: Optional[Callable[[float, str], None]] = None,
        cancel_check: Optional[Callable[[], bool]] = None,
    ) -> Dict[str, Any]:
        _ = upload_to_drive
        proj = self.get_project(project_id)
        if proj is None:
            raise ValueError(f"Không tìm thấy dự án: {project_id}")
        proj.status = "running"
        self.save_project(proj)

        total = len(proj.items)
        todo = [it for it in proj.items if not (resume and it.status == "completed" and it.ir_json_path and Path(it.ir_json_path).is_file())]
        skipped_done = total - len(todo)
        completed_so_far, paused = skipped_done, False
        if progress_callback:
            progress_callback(round((completed_so_far / float(max(1, total))) * 100.0, 1), f"Khởi chạy dự án '{proj.name}' ({skipped_done}/{total} mục đã xong từ checkpoint)")

        workers = 1 if proj.project_type == "rolling_book" else max(1, min(int(max_workers or 1), len(todo) or 1))
        if workers > 1 and len(todo) > 1:
            with ThreadPoolExecutor(max_workers=workers) as pool:
                for fut in as_completed([pool.submit(self._run_single_item, proj, it) for it in todo]):
                    fut.result()
                    completed_so_far += 1
                    self.save_project(proj)
                    if progress_callback:
                        progress_callback(round((completed_so_far / float(max(1, total))) * 100.0, 1), f"Đã xử lý {completed_so_far}/{total} mục ({proj.name})")
                    if cancel_check and cancel_check():
                        paused = True
                        break
        else:
            for it in todo:
                if cancel_check and cancel_check():
                    paused = True
                    break
                self._run_single_item(proj, it)
                completed_so_far += 1
                self.save_project(proj)
                if progress_callback:
                    progress_callback(round((completed_so_far / float(max(1, total))) * 100.0, 1), f"[{completed_so_far}/{total}] {it.title}: {it.status}")

        failed_cnt = sum(1 for it in proj.items if it.status == "failed")
        proj.status = "paused" if paused else ("completed_with_errors" if failed_cnt > 0 else "completed")
        self.save_project(proj)
        merged_info = self.merge_project_documents(proj) if (merge_outputs and not paused and any(it.status == "completed" for it in proj.items)) else None
        return {"ok": not paused and failed_cnt == 0, "project": proj.to_dict(), "skipped_from_checkpoint": skipped_done, "merged": merged_info}

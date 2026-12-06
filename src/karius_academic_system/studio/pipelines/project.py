"""Bộ Quản Lý Dự Án Số Hóa Hàng Loạt & Sách Cuốn Chiếu có Checkpoint/Resume (`project.py`).

Hợp nhất năng lực xử lý hàng loạt đa luồng và quy trình sách cuốn chiếu theo Mục lục của `digitizer/`
lên chuẩn trung gian thống nhất `CanonicalDocument` (`.kasdoc.json`):
- **Chế độ `batch`**: nhập nhiều tệp hỗn hợp (PDF, Ảnh, Vở viết tay, Audio, Video, DOCX, MD...) hoặc cả thư mục,
  xử lý đa luồng có checkpoint sau từng mục → tạm dừng / lỗi / chạy lại với `resume=True` bỏ qua mục đã xong.
- **Chế độ `rolling_book`**: lập kế hoạch đơn vị sách theo Mục lục (`TOCPlanner`) hoặc khoảng trang cân đối,
  hỗ trợ chia nhỏ (`split_unit`) & gộp đơn vị (`merge_units`), lưu `.kasdoc.json` từng đơn vị, đồng bộ tùy chọn
  lên Google Drive và hợp nhất toàn tập (`merge_project_documents`) sang DOCX / PDF / EPUB 3 / LaTeX / PPTX / Second Brain.
"""

from __future__ import annotations

import json
import os
import re
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence

from karius_academic_system.studio.builders import export_document
from karius_academic_system.studio.core.ir import (
    BlockType,
    CanonicalDocument,
    DocBlock,
    DocumentMetadata,
)
from karius_academic_system.studio.core.normalizer import normalize_v6_filename
from karius_academic_system.studio.pipelines.qa import audit_canonical_document
from karius_academic_system.studio.pipelines.studio import detect_input_kind, run_studio_pipeline
from karius_academic_system.studio.vision.htr import extract_review_queue

_BATCH_SUPPORTED_EXTS = frozenset(
    {
        ".pdf",
        ".png",
        ".jpg",
        ".jpeg",
        ".tif",
        ".tiff",
        ".webp",
        ".bmp",
        ".mp3",
        ".m4a",
        ".wav",
        ".flac",
        ".ogg",
        ".opus",
        ".mp4",
        ".mkv",
        ".mov",
        ".webm",
        ".srt",
        ".vtt",
        ".docx",
        ".pptx",
        ".xlsx",
        ".epub",
        ".html",
        ".htm",
        ".md",
        ".txt",
        ".csv",
        ".tsv",
        ".json",
    }
)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def get_studio_projects_root() -> Path:
    """Thư mục lưu trữ bền vững các dự án KAS Digitizer Studio (tôn trọng `KAS_DATA_DIR`)."""
    data_dir = os.environ.get("KAS_DATA_DIR", "").strip()
    base = Path(data_dir).expanduser() if data_dir else (Path.home() / ".local" / "share" / "kas")
    root = base / "studio" / "projects"
    root.mkdir(parents=True, exist_ok=True)
    return root


@dataclass
class StudioTaskItem:
    """Một mục tài liệu (batch) hoặc một đơn vị chương/trang (rolling_book) trong dự án số hóa."""

    item_id: str
    order: int
    title: str
    source_path: str
    kind: str = "auto"
    mode: str = "auto"
    page_from: int = 1
    page_to: Optional[int] = None
    status: str = "pending"  # pending | running | completed | failed | skipped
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
    """Hồ sơ dự án số hóa có checkpoint bền vững (`studio_project.json`)."""

    project_id: str
    name: str
    project_type: str = "batch"  # batch | rolling_book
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
    status: str = "created"  # created | running | paused | completed | completed_with_errors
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
        pending = total - done - failed - running
        pct = round((done / float(max(1, total))) * 100.0, 1) if total else 0.0
        return {
            "total": total,
            "completed": done,
            "failed": failed,
            "running": running,
            "pending": pending,
            "percent": pct,
            "total_words": sum(it.word_count for it in self.items),
            "total_review_items": sum(it.review_items for it in self.items),
        }

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["items"] = [it.to_dict() for it in self.items]
        d["progress"] = self.progress_summary()
        return d

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "StudioProject":
        d = dict(data)
        d.pop("progress", None)
        raw_items = d.pop("items", None) or []
        known = {f.name for f in cls.__dataclass_fields__.values()}
        filtered = {k: v for k, v in d.items() if k in known}
        return cls(**filtered, items=[StudioTaskItem.from_dict(it) for it in raw_items if isinstance(it, dict)])


def _safe_project_id(name: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9_-]+", "_", (name or "project").strip()).strip("_")[:40].lower() or "project"
    return f"{slug}_{uuid.uuid4().hex[:6]}"


def _estimate_pdf_pages(pdf_path: Path) -> int:
    try:
        import pymupdf  # type: ignore

        d = pymupdf.open(str(pdf_path))
        n = len(d)
        d.close()
        return max(1, n)
    except Exception:
        pass
    try:
        raw = pdf_path.read_bytes()
        cnt = raw.count(b"/Type /Page ") + raw.count(b"/Type /Page\n")
        return max(1, cnt)
    except Exception:
        return 1


class StudioProjectManager:
    """Quản trị vòng đời các dự án số hóa hàng loạt & sách cuốn chiếu với cơ chế checkpoint nguyên tử."""

    def __init__(self, root_dir: Optional[Path] = None) -> None:
        self.root_dir: Path = Path(root_dir).resolve() if root_dir is not None else get_studio_projects_root()
        self.root_dir.mkdir(parents=True, exist_ok=True)

    def _project_json_path(self, project_id: str) -> Path:
        safe_id = re.sub(r"[^a-zA-Z0-9_.-]+", "_", project_id.strip())
        return self.root_dir / safe_id / "studio_project.json"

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
        if not p.is_file():
            return None
        return StudioProject.from_dict(json.loads(p.read_text(encoding="utf-8")))

    def list_projects(self) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        if not self.root_dir.is_dir():
            return out
        for child in sorted(self.root_dir.iterdir(), reverse=True):
            pj = child / "studio_project.json"
            if pj.is_file():
                try:
                    proj = StudioProject.from_dict(json.loads(pj.read_text(encoding="utf-8")))
                    out.append(proj.to_dict())
                except Exception:
                    continue
        out.sort(key=lambda x: str(x.get("updated_at") or ""), reverse=True)
        return out

    def delete_project(self, project_id: str) -> bool:
        import shutil

        p = self._project_json_path(project_id)
        if not p.parent.is_dir() or p.parent == self.root_dir:
            return False
        shutil.rmtree(p.parent, ignore_errors=True)
        return True

    def create_batch_project(
        self,
        name: str,
        sources: Sequence[Path],
        *,
        output_dir: Optional[Path] = None,
        formats: Sequence[str] = ("docx", "pdf", "md"),
        mode: str = "auto",
        engine: str = "auto",
        docx_preset: str = "academic_vn",
        pptx_theme: str = "academic_navy",
        latex_template: str = "article_vn",
        watermark: str = "",
        auto_deskew: bool = True,
        hybrid_verify: bool = False,
        drive_folder_id: str = "",
    ) -> StudioProject:
        """Khởi tạo dự án số hóa hàng loạt từ danh sách tệp hoặc thư mục."""
        pid = _safe_project_id(name)
        proj_dir = self.root_dir / pid
        eff_out = Path(output_dir).resolve() if output_dir else (proj_dir / "outputs")
        eff_out.mkdir(parents=True, exist_ok=True)

        expanded: List[Path] = []
        for s in sources:
            sp = Path(s).expanduser().resolve()
            if sp.is_dir():
                for child in sorted(sp.rglob("*")):
                    if child.is_file() and child.suffix.lower() in _BATCH_SUPPORTED_EXTS and not child.name.startswith("."):
                        expanded.append(child)
            elif sp.is_file():
                expanded.append(sp)

        items: List[StudioTaskItem] = []
        for idx, fp in enumerate(expanded, 1):
            items.append(
                StudioTaskItem(
                    item_id=f"item_{idx:03d}",
                    order=idx,
                    title=fp.stem,
                    source_path=str(fp),
                    kind=detect_input_kind(fp),
                    mode=mode,
                )
            )

        proj = StudioProject(
            project_id=pid,
            name=name or "Dự án Số hóa Hàng loạt",
            project_type="batch",
            work_dir=str(proj_dir),
            output_dir=str(eff_out),
            formats=[f.strip().lower() for f in formats if f.strip()],
            engine=engine,
            docx_preset=docx_preset,
            pptx_theme=pptx_theme,
            latex_template=latex_template,
            watermark=watermark,
            auto_deskew=auto_deskew,
            hybrid_verify=hybrid_verify,
            drive_folder_id=drive_folder_id,
            items=items,
        )
        self.save_project(proj)
        return proj

    def create_rolling_book_project(
        self,
        name: str,
        source_path: Path,
        *,
        max_pages_per_unit: int = 50,
        total_pages_override: Optional[int] = None,
        toc_entries: Optional[List[Dict[str, Any]]] = None,
        output_dir: Optional[Path] = None,
        formats: Sequence[str] = ("docx", "pdf", "epub", "md"),
        engine: str = "auto",
        docx_preset: str = "academic_vn",
        watermark: str = "",
        drive_folder_id: str = "",
    ) -> StudioProject:
        """Lập kế hoạch dự án số hóa sách dài cuốn chiếu theo Mục lục / từng đơn vị trang."""
        src = Path(source_path).expanduser().resolve()
        pid = _safe_project_id(name or src.stem)
        proj_dir = self.root_dir / pid
        eff_out = Path(output_dir).resolve() if output_dir else (proj_dir / "outputs")
        eff_out.mkdir(parents=True, exist_ok=True)

        kind = detect_input_kind(src)
        total_pages = total_pages_override or (_estimate_pdf_pages(src) if kind == "pdf" else 1)
        items: List[StudioTaskItem] = []

        # Nếu có mục lục đầu vào → chia đơn vị theo chương mức 1; ngược lại chia cân đối theo max_pages_per_unit
        chapters = [e for e in (toc_entries or []) if int(e.get("level", 1)) == 1 and int(e.get("page", 0)) > 0]
        if len(chapters) >= 2 and total_pages > max_pages_per_unit:
            starts = [max(1, min(total_pages, int(c["page"]))) for c in chapters]
            starts[0] = 1
            for idx, ch in enumerate(chapters, 1):
                p_start = starts[idx - 1]
                p_end = (starts[idx] - 1) if idx < len(starts) else total_pages
                if p_end < p_start:
                    continue
                items.append(
                    StudioTaskItem(
                        item_id=f"unit_{len(items) + 1:02d}",
                        order=len(items) + 1,
                        title=str(ch.get("title") or f"Chương {idx}"),
                        source_path=str(src),
                        kind=kind,
                        mode="ocr" if kind == "pdf" else "auto",
                        page_from=p_start,
                        page_to=p_end,
                    )
                )
        elif total_pages <= max_pages_per_unit:
            items.append(
                StudioTaskItem(
                    item_id="unit_01",
                    order=1,
                    title=f"Đơn vị 01 — {name or src.stem}",
                    source_path=str(src),
                    kind=kind,
                    mode="ocr" if kind == "pdf" else "auto",
                    page_from=1,
                    page_to=total_pages,
                )
            )
        else:
            u_idx = 1
            for start_p in range(1, total_pages + 1, max(1, max_pages_per_unit)):
                end_p = min(total_pages, start_p + max_pages_per_unit - 1)
                items.append(
                    StudioTaskItem(
                        item_id=f"unit_{u_idx:02d}",
                        order=u_idx,
                        title=f"Đơn vị {u_idx:02d} (Trang {start_p}–{end_p})",
                        source_path=str(src),
                        kind=kind,
                        mode="ocr" if kind == "pdf" else "auto",
                        page_from=start_p,
                        page_to=end_p,
                    )
                )
                u_idx += 1

        proj = StudioProject(
            project_id=pid,
            name=name or src.stem,
            project_type="rolling_book",
            work_dir=str(proj_dir),
            output_dir=str(eff_out),
            formats=[f.strip().lower() for f in formats if f.strip()],
            engine=engine,
            docx_preset=docx_preset,
            watermark=watermark,
            drive_folder_id=drive_folder_id,
            items=items,
        )
        self.save_project(proj)
        return proj

    def split_unit(self, project_id: str, item_id: str, split_at_page: int) -> StudioProject:
        """Chia một đơn vị trong dự án sách cuốn chiếu thành 2 đơn vị tại trang `split_at_page`."""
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
            a = StudioTaskItem(
                item_id=it.item_id,
                order=it.order,
                title=f"{it.title} (Phần A: tr.{it.page_from}–{split_at_page - 1})",
                source_path=it.source_path,
                kind=it.kind,
                mode=it.mode,
                page_from=it.page_from,
                page_to=split_at_page - 1,
            )
            b = StudioTaskItem(
                item_id=f"{it.item_id}_b",
                order=it.order + 1,
                title=f"{it.title} (Phần B: tr.{split_at_page}–{p_end})",
                source_path=it.source_path,
                kind=it.kind,
                mode=it.mode,
                page_from=split_at_page,
                page_to=p_end,
            )
            new_items.extend([a, b])
        if not found:
            raise ValueError(f"Không tìm thấy đơn vị `{item_id}` trong dự án `{project_id}`.")
        for idx, it in enumerate(new_items, 1):
            it.order = idx
            it.item_id = f"unit_{idx:02d}"
        proj.items = new_items
        self.save_project(proj)
        return proj

    def merge_units(self, project_id: str, item_id_a: str, item_id_b: str) -> StudioProject:
        """Gộp 2 đơn vị liên tiếp trong dự án thành 1 đơn vị duy nhất."""
        proj = self.get_project(project_id)
        if proj is None:
            raise ValueError(f"Không tìm thấy dự án: {project_id}")
        idx_a = next((i for i, it in enumerate(proj.items) if it.item_id == item_id_a), -1)
        idx_b = next((i for i, it in enumerate(proj.items) if it.item_id == item_id_b), -1)
        if idx_a < 0 or idx_b < 0 or abs(idx_a - idx_b) != 1:
            raise ValueError("Hai đơn vị cần gộp phải tồn tại và đứng liền kề nhau.")
        lo, hi = min(idx_a, idx_b), max(idx_a, idx_b)
        ua, ub = proj.items[lo], proj.items[hi]
        merged = StudioTaskItem(
            item_id=ua.item_id,
            order=ua.order,
            title=f"{ua.title} + {ub.title}",
            source_path=ua.source_path,
            kind=ua.kind,
            mode=ua.mode,
            page_from=min(ua.page_from, ub.page_from),
            page_to=max(ua.page_to or ua.page_from, ub.page_to or ub.page_from),
        )
        proj.items = proj.items[:lo] + [merged] + proj.items[hi + 1 :]
        for idx, it in enumerate(proj.items, 1):
            it.order = idx
            it.item_id = f"unit_{idx:02d}"
        self.save_project(proj)
        return proj

    def merge_project_documents(
        self,
        project: StudioProject,
        *,
        formats: Optional[Sequence[str]] = None,
    ) -> Dict[str, Any]:
        """Hợp nhất mọi `.kasdoc.json` đã hoàn thành của dự án thành 1 `CanonicalDocument` tổng thể và xuất bản."""
        all_blocks: List[DocBlock] = []
        all_footnotes = []
        all_segs = []
        loaded_count = 0

        for it in sorted(project.items, key=lambda x: x.order):
            if it.status != "completed" or not it.ir_json_path:
                continue
            ir_p = Path(it.ir_json_path)
            if not ir_p.is_file():
                continue
            sub_doc = CanonicalDocument.load(ir_p)
            loaded_count += 1
            if len(project.items) > 1:
                all_blocks.append(DocBlock(block_type=BlockType.HEADING_1, text=it.title))
            all_blocks.extend(sub_doc.blocks)
            all_footnotes.extend(sub_doc.footnotes)
            all_segs.extend(sub_doc.transcript_segments)

        merged_doc = CanonicalDocument(
            metadata=DocumentMetadata(
                title=project.name,
                source_type=f"studio_{project.project_type}_merged",
                pipeline_used=f"studio_project:{project.project_id}",
            ),
            blocks=all_blocks,
            footnotes=all_footnotes,
            transcript_segments=all_segs,
        )
        out_dir = Path(project.output_dir) / "_merged"
        out_dir.mkdir(parents=True, exist_ok=True)
        base_slug = normalize_v6_filename(project.name, max_len=72)
        ir_out = merged_doc.save(out_dir / f"{base_slug}_HOAN_CHINH.kasdoc.json")

        eff_fmts = list(formats or project.formats or ["docx", "pdf", "epub", "md"])
        built_map: Dict[str, str] = {}
        artifacts: List[Path] = []
        for fmt in eff_fmts:
            fc = fmt.lower().lstrip(".")
            dest = (out_dir / f"{base_slug}_SecondBrain") if fc in {"second_brain", "brain", "obsidian"} else (out_dir / f"{base_slug}_HOAN_CHINH.{fc}")
            built = export_document(
                merged_doc,
                dest,
                fmt=fc,
                preset=project.docx_preset,
                theme=project.pptx_theme,
                latex_template=project.latex_template,
                watermark=project.watermark,
            )
            built_map[fc] = str(built)
            artifacts.append(built)

        qa = audit_canonical_document(merged_doc, artifact_paths=artifacts)
        project.merged_ir_path = str(ir_out)
        project.merged_outputs = built_map
        self.save_project(project)
        return {
            "ok": True,
            "merged_units": loaded_count,
            "ir_json_path": str(ir_out),
            "outputs": built_map,
            "qa": qa.to_dict(),
        }

    def run_project(
        self,
        project_id: str,
        *,
        resume: bool = True,
        max_workers: int = 2,
        merge_outputs: bool = False,
        upload_to_drive: bool = False,
        progress_callback: Optional[Callable[[float, str], None]] = None,
        cancel_check: Optional[Callable[[], bool]] = None,
    ) -> Dict[str, Any]:
        """Thực thi (hoặc tiếp tục từ checkpoint) toàn bộ các mục trong dự án số hóa."""
        proj = self.get_project(project_id)
        if proj is None:
            raise ValueError(f"Không tìm thấy dự án: {project_id}")

        proj.status = "running"
        self.save_project(proj)

        total = len(proj.items)
        skipped_done = 0
        todo: List[StudioTaskItem] = []
        for it in proj.items:
            if resume and it.status == "completed" and it.ir_json_path and Path(it.ir_json_path).is_file():
                skipped_done += 1
                continue
            todo.append(it)

        def _process_item(it: StudioTaskItem) -> StudioTaskItem:
            t0 = time.time()
            it.status = "running"
            it.error = ""
            item_out = Path(proj.output_dir) / f"{it.order:03d}_{normalize_v6_filename(it.title, max_len=50)}"
            try:
                res = run_studio_pipeline(
                    Path(it.source_path),
                    item_out,
                    formats=proj.formats,
                    title=it.title,
                    force_mode=it.mode,
                    engine=proj.engine,
                    docx_preset=proj.docx_preset,
                    pptx_theme=proj.pptx_theme,
                    latex_template=proj.latex_template,
                    watermark=proj.watermark,
                    auto_deskew=proj.auto_deskew,
                    hybrid_verify=proj.hybrid_verify,
                    page_from=it.page_from,
                    page_to=it.page_to,
                    max_workers=1,
                )
                it.ir_json_path = res.ir_json_path
                it.outputs = dict(res.outputs)
                it.qa_score = float(res.qa_report.score) if res.qa_report else 100.0
                it.word_count = int(res.qa_report.word_count) if res.qa_report else 0
                if res.ir_json_path and Path(res.ir_json_path).is_file():
                    it.review_items = len(extract_review_queue(CanonicalDocument.load(Path(res.ir_json_path))))
                if upload_to_drive and proj.drive_folder_id and it.outputs:
                    try:
                        from karius_academic_system.studio.pipelines.drive_export import upload_or_update_drive_file

                        first_out = Path(next(iter(it.outputs.values())))
                        _, web_url = upload_or_update_drive_file(first_out, proj.drive_folder_id)
                        it.drive_url = web_url
                    except Exception:
                        pass
                it.status = "completed"
            except Exception as exc:
                it.status = "failed"
                it.error = str(exc)
            it.elapsed_sec = round(time.time() - t0, 2)
            return it

        completed_so_far = skipped_done
        if progress_callback:
            progress_callback(
                round((completed_so_far / float(max(1, total))) * 100.0, 1),
                f"Khởi chạy dự án '{proj.name}' ({skipped_done}/{total} mục đã xong từ checkpoint)",
            )

        paused = False
        workers = 1 if proj.project_type == "rolling_book" else max(1, min(int(max_workers or 1), len(todo) or 1))
        if workers > 1 and len(todo) > 1:
            with ThreadPoolExecutor(max_workers=workers) as pool:
                fut_map = {pool.submit(_process_item, it): it for it in todo}
                for fut in as_completed(fut_map):
                    fut.result()
                    completed_so_far += 1
                    self.save_project(proj)
                    if progress_callback:
                        progress_callback(
                            round((completed_so_far / float(max(1, total))) * 100.0, 1),
                            f"Đã xử lý {completed_so_far}/{total} mục ({proj.name})",
                        )
                    if cancel_check and cancel_check():
                        paused = True
                        break
        else:
            for it in todo:
                if cancel_check and cancel_check():
                    paused = True
                    break
                _process_item(it)
                completed_so_far += 1
                self.save_project(proj)
                if progress_callback:
                    progress_callback(
                        round((completed_so_far / float(max(1, total))) * 100.0, 1),
                        f"[{completed_so_far}/{total}] {it.title}: {it.status}",
                    )

        failed_cnt = sum(1 for it in proj.items if it.status == "failed")
        if paused:
            proj.status = "paused"
        elif failed_cnt > 0:
            proj.status = "completed_with_errors"
        else:
            proj.status = "completed"
        self.save_project(proj)

        merged_info: Optional[Dict[str, Any]] = None
        if merge_outputs and not paused and any(it.status == "completed" for it in proj.items):
            merged_info = self.merge_project_documents(proj)

        return {
            "ok": not paused and failed_cnt == 0,
            "project": proj.to_dict(),
            "skipped_from_checkpoint": skipped_done,
            "merged": merged_info,
        }

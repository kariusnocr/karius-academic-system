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

import copy
import json
import os
import re
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from karius_academic_system.studio.audio.processor import (
    AudioAnalysisResult,
    SpeechInterval,
    analyze_audio_file,
    plan_audio_chunks,
    slice_audio_chunks,
)
from karius_academic_system.studio.builders import export_document
from karius_academic_system.studio.core.ir import (
    BlockType,
    CanonicalDocument,
    DocBlock,
    DocumentMetadata,
    FootnoteItem,
    QAReport,
    TranscriptSegment,
    format_timestamp,
)
from karius_academic_system.studio.core.normalizer import normalize_document, normalize_v6_filename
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
        ".m4b",
        ".aac",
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

_TIME_SPAN_SUFFIX_RE = re.compile(r"\s*\(\d{2}:\d{2}(?::\d{2})?[–-]\d{2}:\d{2}(?::\d{2})?\)\s*$")


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _is_framing_block(blk: DocBlock) -> bool:
    meta = blk.metadata or {}
    return bool(
        meta.get("unit_only") is True
        or meta.get("continuation_heading") is True
        or meta.get("synthetic_unit_heading") is True
    )


def _content_char_count(blocks: Sequence[DocBlock]) -> int:
    return sum(len(b.plain_text().strip()) for b in blocks if not _is_framing_block(b) and b.plain_text().strip())


def _strip_time_suffix(title: str) -> str:
    cleaned = _TIME_SPAN_SUFFIX_RE.sub("", title or "").strip()
    return cleaned or (title or "")


def _has_valid_ir(item: "StudioTaskItem") -> bool:
    return bool(item.ir_json_path and Path(item.ir_json_path).is_file())


def _audio_analysis_cache_key(
    src: Path,
    *,
    silence_db: float,
    min_silence_sec: float,
) -> Optional[Dict[str, Any]]:
    try:
        resolved = Path(src).expanduser().resolve()
        st = resolved.stat()
    except OSError:
        return None
    return {
        "source_path": str(resolved),
        "size_bytes": int(st.st_size),
        "mtime_ns": int(st.st_mtime_ns),
        "silence_db": float(silence_db),
        "min_silence_sec": float(min_silence_sec),
    }


def _save_audio_analysis_cache(
    cache_path: Path,
    src: Path,
    analysis: AudioAnalysisResult,
    *,
    silence_db: float,
    min_silence_sec: float,
) -> None:
    key = _audio_analysis_cache_key(src, silence_db=silence_db, min_silence_sec=min_silence_sec)
    if key is None:
        return
    try:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"cache_key": key, "analysis": analysis.to_dict()}
        tmp = cache_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(cache_path)
    except OSError:
        pass


def _load_audio_analysis_cache(
    cache_path: Path,
    src: Path,
    *,
    silence_db: Optional[float] = None,
    min_silence_sec: Optional[float] = None,
) -> Optional[AudioAnalysisResult]:
    if not cache_path.is_file():
        return None
    try:
        resolved = Path(src).expanduser().resolve()
        st = resolved.stat()
        payload = json.loads(cache_path.read_text(encoding="utf-8"))
        if not isinstance(payload, dict):
            return None
        ck = payload.get("cache_key")
        raw_analysis = payload.get("analysis")
        if not isinstance(ck, dict) or not isinstance(raw_analysis, dict):
            return None
        if (
            ck.get("source_path") != str(resolved)
            or int(ck.get("size_bytes", -1)) != int(st.st_size)
            or int(ck.get("mtime_ns", -1)) != int(st.st_mtime_ns)
        ):
            return None
        if ck.get("silence_db") is None or ck.get("min_silence_sec") is None:
            return None
        if silence_db is not None and float(ck["silence_db"]) != float(silence_db):
            return None
        if min_silence_sec is not None and float(ck["min_silence_sec"]) != float(min_silence_sec):
            return None
        return AudioAnalysisResult.from_dict(raw_analysis)
    except (OSError, json.JSONDecodeError, ValueError, TypeError, KeyError):
        return None


class _FootnoteMerger:
    """Ánh xạ lại `footnote_id` / `footnote_ref` tuần tự duy nhất ("1", "2", ...) khi hợp nhất nhiều đơn vị."""

    def __init__(self) -> None:
        self.footnotes: List[FootnoteItem] = []
        self._seen_key_to_global: Dict[Tuple[str, str], str] = {}
        self._next_id: int = 1

    def add_unit(
        self,
        blocks: List[DocBlock],
        footnotes: Sequence[FootnoteItem],
        *,
        dropped_only_refs: Optional[set[str]] = None,
    ) -> None:
        """Đổi mã chú thích tại chỗ trên bản sao `blocks` và gộp `footnotes` vào danh sách chung."""
        local_map: Dict[str, str] = {}
        skip_refs = dropped_only_refs or set()

        for fn in footnotes:
            orig_id = (fn.footnote_id or "").strip()
            if orig_id and orig_id in skip_refs:
                continue
            key = (orig_id, fn.text)
            if orig_id and key in self._seen_key_to_global:
                local_map.setdefault(orig_id, self._seen_key_to_global[key])
                continue
            global_id = str(self._next_id)
            self._next_id += 1
            fn_copy = copy.deepcopy(fn)
            fn_copy.footnote_id = global_id
            self.footnotes.append(fn_copy)
            if orig_id:
                local_map.setdefault(orig_id, global_id)
                self._seen_key_to_global[key] = global_id

        for blk in blocks:
            if blk.block_type == BlockType.FOOTNOTE and blk.footnote_id:
                orig_fid = blk.footnote_id.strip()
                if orig_fid and orig_fid not in local_map:
                    key = (orig_fid, blk.text)
                    if key in self._seen_key_to_global:
                        local_map[orig_fid] = self._seen_key_to_global[key]
                    else:
                        global_id = str(self._next_id)
                        self._next_id += 1
                        local_map[orig_fid] = global_id
                        self._seen_key_to_global[key] = global_id

        for blk in blocks:
            if blk.block_type == BlockType.FOOTNOTE and blk.footnote_id:
                orig_fid = blk.footnote_id.strip()
                if orig_fid in local_map:
                    blk.footnote_id = local_map[orig_fid]
            if blk.runs:
                runs_text_changed = False
                for r in blk.runs:
                    if not r.footnote_ref:
                        continue
                    orig_ref = r.footnote_ref.strip()
                    if orig_ref in local_map:
                        new_ref = local_map[orig_ref]
                        r.footnote_ref = new_ref
                        if new_ref != orig_ref:
                            if r.text == f"[{orig_ref}]":
                                r.text = f"[{new_ref}]"
                                runs_text_changed = True
                            elif r.text == orig_ref:
                                r.text = new_ref
                                runs_text_changed = True
                if runs_text_changed and blk.text:
                    blk.text = "".join(r.text for r in blk.runs)


def get_studio_projects_root() -> Path:
    """Thư mục lưu trữ bền vững các dự án KAS Digitizer Studio (tôn trọng `KAS_DATA_DIR`)."""
    data_dir = os.environ.get("KAS_DATA_DIR", "").strip()
    base = Path(data_dir).expanduser() if data_dir else (Path.home() / ".local" / "share" / "kas")
    root = base / "studio" / "projects"
    root.mkdir(parents=True, exist_ok=True)
    return root


@dataclass
class StudioTaskItem:
    """Một mục tài liệu (batch), đơn vị chương/trang (rolling_book) hoặc đơn vị thời lượng (rolling_audio)."""

    item_id: str
    order: int
    title: str
    source_path: str
    kind: str = "auto"
    mode: str = "auto"
    page_from: int = 1
    page_to: Optional[int] = None
    start_sec: Optional[float] = None
    end_sec: Optional[float] = None
    status: str = "pending"  # pending | running | awaiting_confirmation | completed | failed | skipped
    confirmed: bool = False
    ir_json_path: str = ""
    outputs: Dict[str, str] = field(default_factory=dict)
    qa_score: float = 0.0
    word_count: int = 0
    char_count: int = 0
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
    project_type: str = "batch"  # batch | rolling_book | rolling_audio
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
        awaiting = sum(1 for it in self.items if it.status == "awaiting_confirmation")
        failed = sum(1 for it in self.items if it.status == "failed")
        running = sum(1 for it in self.items if it.status == "running")
        pending = total - done - failed - running - awaiting
        pct = round((done / float(max(1, total))) * 100.0, 1) if total else 0.0
        return {
            "total": total,
            "completed": done,
            "awaiting_confirmation": awaiting,
            "failed": failed,
            "running": running,
            "pending": pending,
            "percent": pct,
            "total_words": sum(it.word_count for it in self.items),
            "total_chars": sum(it.char_count for it in self.items),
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

    def _export_unit_document(
        self,
        project: StudioProject,
        item: StudioTaskItem,
        doc: CanonicalDocument,
        *,
        orthographic_fixes: int = 0,
        sample_repairs: Optional[List[Dict[str, str]]] = None,
    ) -> Tuple[Path, Dict[str, str], QAReport]:
        """Lưu `.kasdoc.json`, xuất toàn bộ định dạng cấu hình và kiểm định QA cho một đơn vị nội dung."""
        item_out = Path(project.output_dir) / f"{item.item_id}_{normalize_v6_filename(item.title, max_len=45)}"
        item_out.mkdir(parents=True, exist_ok=True)
        base_name = normalize_v6_filename(doc.metadata.title or item.title or item.item_id, max_len=80)
        ir_path = doc.save(item_out / f"{base_name}.kasdoc.json")

        eff_fmts = list(project.formats or ["docx", "json"])
        outputs: Dict[str, str] = {}
        artifact_paths: List[Path] = []
        for fmt in eff_fmts:
            fc = fmt.lower().lstrip(".")
            if fc in {"second_brain", "brain", "obsidian"}:
                dest = item_out / f"{base_name}_SecondBrain"
            else:
                dest = item_out / f"{base_name}.{fc}"
            built = export_document(
                doc,
                dest,
                fmt=fc,
                preset=project.docx_preset,
                theme=project.pptx_theme,
                latex_template=project.latex_template,
                watermark=project.watermark,
                header_text=doc.metadata.title or project.name,
                citations=doc.metadata.extra.get("citations"),
            )
            outputs[fc] = str(built)
            artifact_paths.append(built)

        qa = audit_canonical_document(
            doc,
            artifact_paths=artifact_paths,
            orthographic_fixes=orthographic_fixes,
            sample_repairs=sample_repairs,
        )
        (item_out / f"{base_name}.qa.json").write_text(json.dumps(qa.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")

        item.ir_json_path = str(ir_path)
        item.outputs = outputs
        item.qa_score = float(qa.score)
        item.word_count = int(qa.word_count)
        item.char_count = int(qa.char_count)
        item.review_items = len(extract_review_queue(doc))
        item.error = ""
        item.status = "awaiting_confirmation"
        item.confirmed = False
        return ir_path, outputs, qa

    def create_rolling_audio_project(
        self,
        name: str,
        source_path: Path,
        *,
        max_unit_sec: float = 900.0,
        silence_db: float = -40.0,
        min_silence_sec: float = 1.5,
        output_dir: Optional[Path] = None,
        formats: Sequence[str] = ("docx", "json"),
        engine: str = "auto",
        docx_preset: str = "standard_vn_12",
        drive_folder_id: str = "",
    ) -> StudioProject:
        """Lập kế hoạch dự án số hóa âm thanh cuốn chiếu theo khoảng lặng & cửa sổ thời lượng."""
        src = Path(source_path).expanduser().resolve()
        if not src.is_file():
            raise FileNotFoundError(f"Không tìm thấy tệp âm thanh: {src}")

        analysis = analyze_audio_file(src, silence_db=silence_db, min_silence_sec=min_silence_sec)
        if analysis.duration_sec <= 0.0:
            raise ValueError(f"Không xác định được thời lượng tệp âm thanh: {src} (status={analysis.status})")

        pid = _safe_project_id(name or src.stem)
        proj_dir = self.root_dir / pid
        eff_out = Path(output_dir).resolve() if output_dir else (proj_dir / "outputs")
        eff_out.mkdir(parents=True, exist_ok=True)

        unit_ranges = plan_audio_chunks(
            analysis.speech_intervals,
            analysis.duration_sec,
            max_chunk_sec=max_unit_sec,
            contiguous=True,
        )
        dur_r = round(float(analysis.duration_sec), 3)
        if unit_ranges:
            unit_ranges[0] = (0.0, unit_ranges[0][1])
            if dur_r > unit_ranges[-1][0]:
                unit_ranges[-1] = (unit_ranges[-1][0], dur_r)
        else:
            unit_ranges = [(0.0, dur_r)]

        kind = detect_input_kind(src)
        items: List[StudioTaskItem] = []
        for idx, (st, en) in enumerate(unit_ranges, 1):
            st_r = round(float(st), 3)
            en_r = round(float(en), 3)
            items.append(
                StudioTaskItem(
                    item_id=f"unit_{idx:02d}",
                    order=idx,
                    title=f"Đơn vị {idx:02d} ({format_timestamp(st_r)}–{format_timestamp(en_r)})",
                    source_path=str(src),
                    kind=kind,
                    mode="asr",
                    start_sec=st_r,
                    end_sec=en_r,
                )
            )

        proj = StudioProject(
            project_id=pid,
            name=name or src.stem,
            project_type="rolling_audio",
            work_dir=str(proj_dir),
            output_dir=str(eff_out),
            formats=[f.strip().lower() for f in formats if f.strip()],
            engine=engine,
            docx_preset=docx_preset,
            drive_folder_id=drive_folder_id,
            items=items,
        )
        self.save_project(proj)
        _save_audio_analysis_cache(
            proj_dir / "audio_analysis.json",
            src,
            analysis,
            silence_db=silence_db,
            min_silence_sec=min_silence_sec,
        )
        return proj

    def slice_unit_audio(
        self,
        project_id: str,
        item_id: str,
        *,
        max_subchunk_sec: float = 240.0,
        output_format: str = "aac",
        out_dir: Optional[Path] = None,
        silence_db: Optional[float] = None,
        min_silence_sec: Optional[float] = None,
    ) -> List[Dict[str, Any]]:
        """Cắt một đơn vị âm thanh thành các phân đoạn con tôn trọng khoảng lặng để gửi gỡ băng."""
        proj = self.get_project(project_id)
        if proj is None:
            raise ValueError(f"Không tìm thấy dự án: {project_id}")
        unit = next((it for it in proj.items if it.item_id == item_id), None)
        if unit is None:
            raise ValueError(f"Không tìm thấy đơn vị `{item_id}` trong dự án `{project_id}`.")

        src = Path(unit.source_path).expanduser().resolve()
        cache_path = Path(proj.work_dir) / "audio_analysis.json"
        cached = _load_audio_analysis_cache(
            cache_path,
            src,
            silence_db=silence_db,
            min_silence_sec=min_silence_sec,
        )
        if cached is not None:
            analysis = cached
        else:
            eff_db = -40.0 if silence_db is None else float(silence_db)
            eff_min_sil = 1.5 if min_silence_sec is None else float(min_silence_sec)
            analysis = analyze_audio_file(src, silence_db=eff_db, min_silence_sec=eff_min_sil)
            if analysis.status == "ok" and analysis.duration_sec > 0.0:
                _save_audio_analysis_cache(
                    cache_path,
                    src,
                    analysis,
                    silence_db=eff_db,
                    min_silence_sec=eff_min_sil,
                )

        u_start = max(0.0, float(unit.start_sec or 0.0))
        u_end = float(unit.end_sec) if unit.end_sec is not None else analysis.duration_sec
        if analysis.duration_sec > 0.0:
            u_end = min(u_end, analysis.duration_sec)
        if u_end <= u_start:
            raise ValueError(f"Khoảng thời lượng đơn vị `{item_id}` không hợp lệ: [{u_start}, {u_end}].")

        u_dur = round(u_end - u_start, 3)
        local_ivs: List[SpeechInterval] = []
        for iv in analysis.speech_intervals:
            clamped_st = max(u_start, iv.start_sec)
            clamped_en = min(u_end, iv.end_sec)
            if clamped_en - clamped_st >= 0.25:
                local_ivs.append(
                    SpeechInterval(
                        start_sec=round(clamped_st - u_start, 3),
                        end_sec=round(clamped_en - u_start, 3),
                        avg_db=iv.avg_db,
                    )
                )

        local_ranges = plan_audio_chunks(
            local_ivs,
            u_dur,
            max_chunk_sec=max_subchunk_sec,
            contiguous=True,
        )
        if not local_ranges:
            local_ranges = plan_audio_chunks([], u_dur, max_chunk_sec=max_subchunk_sec, contiguous=True)

        abs_ranges: List[Tuple[float, float]] = [
            (round(u_start + st, 3), round(min(u_end, u_start + en), 3))
            for st, en in local_ranges
            if en > st
        ]
        if abs_ranges:
            abs_ranges[0] = (round(u_start, 3), abs_ranges[0][1])
            abs_ranges[-1] = (abs_ranges[-1][0], round(u_end, 3))
            abs_ranges = [(st, en) for st, en in abs_ranges if en > st]
        if not abs_ranges:
            abs_ranges = [(round(u_start, 3), round(u_end, 3))]

        dest_dir = Path(out_dir).resolve() if out_dir is not None else (Path(proj.work_dir) / "audio_chunks" / unit.item_id)
        sliced = slice_audio_chunks(src, abs_ranges, dest_dir, output_format=output_format)

        out_items: List[Dict[str, Any]] = []
        for idx, (off_s, fp) in enumerate(sliced, 1):
            if len(sliced) == len(abs_ranges):
                st_val, en_val = abs_ranges[idx - 1]
            elif fp == src:
                st_val, en_val = u_start, u_end
            else:
                st_val = round(off_s, 3)
                en_val = u_end
            out_items.append(
                {
                    "index": idx,
                    "start_sec": round(st_val, 3),
                    "end_sec": round(en_val, 3),
                    "path": str(fp),
                }
            )
        return out_items

    def record_unit_document(
        self,
        project_id: str,
        item_id: str,
        doc: CanonicalDocument,
        *,
        preserve_verbatim: bool = True,
        upload_to_drive: bool = False,
        drive_units_folder_id: str = "",
    ) -> Dict[str, Any]:
        """Ghi nhận `CanonicalDocument` cho một đơn vị, chuẩn hóa, xuất bản và chuyển sang trạng thái chờ xác nhận."""
        proj = self.get_project(project_id)
        if proj is None:
            raise ValueError(f"Không tìm thấy dự án: {project_id}")
        it = next((x for x in proj.items if x.item_id == item_id), None)
        if it is None:
            raise ValueError(f"Không tìm thấy đơn vị `{item_id}` trong dự án `{project_id}`.")

        work_doc = copy.deepcopy(doc)
        raw_title = (work_doc.metadata.title or "").strip()
        if not raw_title or raw_title == "Tài liệu KAS":
            work_doc.metadata.title = it.title
        if not (work_doc.metadata.source_path or "").strip():
            work_doc.metadata.source_path = it.source_path

        norm_doc, norm_rep = normalize_document(work_doc, mode="auto", preserve_verbatim=preserve_verbatim)
        ir_path, outputs, qa = self._export_unit_document(
            proj,
            it,
            norm_doc,
            orthographic_fixes=norm_rep.total_fixes,
            sample_repairs=norm_rep.sample_repairs,
        )

        if proj.status in {"created", "completed"}:
            proj.status = "paused"
        self.save_project(proj)

        target_drive_folder = (drive_units_folder_id or proj.drive_folder_id).strip()
        if upload_to_drive and target_drive_folder:
            upload_src_str = outputs.get("docx") or (next(iter(outputs.values())) if outputs else "")
            if upload_src_str:
                from karius_academic_system.studio.pipelines.drive_export import upload_or_update_drive_file

                _, web_url = upload_or_update_drive_file(Path(upload_src_str), target_drive_folder)
                it.drive_url = web_url
                self.save_project(proj)

        return {
            "ok": True,
            "project_id": proj.project_id,
            "item_id": it.item_id,
            "status": it.status,
            "confirmed": it.confirmed,
            "ir_json_path": str(ir_path),
            "outputs": dict(outputs),
            "qa": qa.to_dict(),
            "qa_score": it.qa_score,
            "word_count": it.word_count,
            "char_count": it.char_count,
            "normalization_fixes": norm_rep.total_fixes,
            "drive_url": it.drive_url,
            "progress": proj.progress_summary(),
        }

    def confirm_unit(self, project_id: str, item_id: str) -> StudioProject:
        """Xác nhận chất lượng một đơn vị đã số hóa để mở khóa bước hợp nhất toàn tập."""
        proj = self.get_project(project_id)
        if proj is None:
            raise ValueError(f"Không tìm thấy dự án: {project_id}")
        it = next((x for x in proj.items if x.item_id == item_id), None)
        if it is None:
            raise ValueError(f"Không tìm thấy đơn vị `{item_id}` trong dự án `{project_id}`.")
        if it.status not in {"awaiting_confirmation", "completed"} or not _has_valid_ir(it):
            raise ValueError(f"Đơn vị `{item_id}` chưa có bản số hóa hợp lệ để xác nhận (status={it.status!r}).")

        it.status = "completed"
        it.confirmed = True
        if proj.items and all(x.status == "completed" and x.confirmed for x in proj.items):
            proj.status = "completed"
        self.save_project(proj)
        return proj

    def split_audio_unit(self, project_id: str, item_id: str, split_at_sec: float) -> StudioProject:
        """Chia một đơn vị âm thanh (chờ xử lý hoặc đã gỡ băng) tại mốc `split_at_sec` mà bảo toàn ID các đơn vị khác."""
        proj = self.get_project(project_id)
        if proj is None:
            raise ValueError(f"Không tìm thấy dự án: {project_id}")
        idx = next((i for i, x in enumerate(proj.items) if x.item_id == item_id), -1)
        if idx < 0:
            raise ValueError(f"Không tìm thấy đơn vị `{item_id}` trong dự án `{project_id}`.")

        it = proj.items[idx]
        if it.start_sec is None or it.end_sec is None:
            raise ValueError(f"Đơn vị `{item_id}` không có khoảng thời gian âm thanh (start_sec/end_sec) để chia.")
        st = float(it.start_sec)
        en = float(it.end_sec)
        cut = round(float(split_at_sec), 3)
        if not (st < cut < en):
            raise ValueError(f"Mốc chia {cut}s phải nằm nghiêm ngặt trong khoảng ({st}s, {en}s).")

        existing_ids = {x.item_id for j, x in enumerate(proj.items) if j != idx}
        id_a = f"{it.item_id}a"
        id_b = f"{it.item_id}b"
        suffix_n = 1
        while id_a in existing_ids or id_b in existing_ids:
            id_a = f"{it.item_id}a{suffix_n}"
            id_b = f"{it.item_id}b{suffix_n}"
            suffix_n += 1

        base_title = _strip_time_suffix(it.title)
        title_a = f"{base_title} ({format_timestamp(st)}–{format_timestamp(cut)})"
        title_b = f"{base_title} ({format_timestamp(cut)}–{format_timestamp(en)})"

        item_a = StudioTaskItem(
            item_id=id_a,
            order=idx + 1,
            title=title_a,
            source_path=it.source_path,
            kind=it.kind,
            mode=it.mode,
            start_sec=st,
            end_sec=cut,
        )
        item_b = StudioTaskItem(
            item_id=id_b,
            order=idx + 2,
            title=title_b,
            source_path=it.source_path,
            kind=it.kind,
            mode=it.mode,
            start_sec=cut,
            end_sec=en,
        )

        if _has_valid_ir(it):
            orig_doc = CanonicalDocument.load(Path(it.ir_json_path))
            has_ts = any(b.timestamp_start is not None for b in orig_doc.blocks)
            if has_ts:
                split_idx = next(
                    (i for i, b in enumerate(orig_doc.blocks) if b.timestamp_start is not None and b.timestamp_start >= cut),
                    len(orig_doc.blocks),
                )
                if 0 < split_idx < len(orig_doc.blocks):
                    while (
                        split_idx > 0
                        and orig_doc.blocks[split_idx - 1].block_type in BlockType.HEADING_TYPES
                        and orig_doc.blocks[split_idx - 1].timestamp_start is None
                        and not (orig_doc.blocks[split_idx - 1].metadata or {}).get("unit_only")
                    ):
                        split_idx -= 1
            else:
                split_idx = len(orig_doc.blocks) // 2

            blocks_a = [copy.deepcopy(b) for b in orig_doc.blocks[:split_idx]]
            blocks_b = [copy.deepcopy(b) for b in orig_doc.blocks[split_idx:]]

            last_h1 = next(
                (b for b in reversed(blocks_a) if b.block_type == BlockType.HEADING_1 and not (b.metadata or {}).get("unit_only")),
                None,
            )
            if last_h1 is not None and not (blocks_b and blocks_b[0].block_type == BlockType.HEADING_1):
                cont_h1 = copy.deepcopy(last_h1)
                cont_h1.metadata = {**(cont_h1.metadata or {}), "continuation_heading": True}
                blocks_b = [cont_h1] + blocks_b

            segs_a = [copy.deepcopy(s) for s in orig_doc.transcript_segments if s.start_sec < cut]
            segs_b = [copy.deepcopy(s) for s in orig_doc.transcript_segments if s.start_sec >= cut]

            refs_a = {r.footnote_ref for b in blocks_a for r in b.runs if r.footnote_ref}
            refs_b = {r.footnote_ref for b in blocks_b for r in b.runs if r.footnote_ref}
            fns_a = [copy.deepcopy(f) for f in orig_doc.footnotes if f.footnote_id in refs_a or f.footnote_id not in refs_b]
            fns_b = [copy.deepcopy(f) for f in orig_doc.footnotes if f.footnote_id in refs_b]

            meta_a = copy.deepcopy(orig_doc.metadata)
            meta_a.title = title_a
            meta_b = copy.deepcopy(orig_doc.metadata)
            meta_b.title = title_b

            doc_a = CanonicalDocument(metadata=meta_a, blocks=blocks_a, footnotes=fns_a, transcript_segments=segs_a)
            doc_b = CanonicalDocument(metadata=meta_b, blocks=blocks_b, footnotes=fns_b, transcript_segments=segs_b)

            self._export_unit_document(proj, item_a, doc_a)
            self._export_unit_document(proj, item_b, doc_b)

        proj.items[idx : idx + 1] = [item_a, item_b]
        for ord_i, item in enumerate(proj.items, 1):
            item.order = ord_i
        if proj.status == "completed":
            proj.status = "paused"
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
        """Gộp 2 đơn vị liên tiếp (chờ xử lý hoặc cùng đã số hóa) thành 1 đơn vị duy nhất, từ chối trạng thái hỗn hợp."""
        proj = self.get_project(project_id)
        if proj is None:
            raise ValueError(f"Không tìm thấy dự án: {project_id}")
        idx_a = next((i for i, it in enumerate(proj.items) if it.item_id == item_id_a), -1)
        idx_b = next((i for i, it in enumerate(proj.items) if it.item_id == item_id_b), -1)
        if idx_a < 0 or idx_b < 0 or abs(idx_a - idx_b) != 1:
            raise ValueError("Hai đơn vị cần gộp phải tồn tại và đứng liền kề nhau.")
        lo, hi = min(idx_a, idx_b), max(idx_a, idx_b)
        ua, ub = proj.items[lo], proj.items[hi]

        has_ir_a = _has_valid_ir(ua)
        has_ir_b = _has_valid_ir(ub)
        both_pending = ua.status == "pending" and ub.status == "pending" and not has_ir_a and not has_ir_b
        both_transcribed = (
            has_ir_a
            and has_ir_b
            and ua.status in {"completed", "awaiting_confirmation"}
            and ub.status in {"completed", "awaiting_confirmation"}
        )
        if not both_pending and not both_transcribed:
            raise ValueError(
                f"Không thể gộp hai đơn vị ở trạng thái hỗn hợp hoặc chưa hợp lệ: "
                f"`{ua.item_id}` ({ua.status}) và `{ub.item_id}` ({ub.status})."
            )

        is_audio = proj.project_type == "rolling_audio" or ua.start_sec is not None or ub.start_sec is not None
        other_ids = {x.item_id for j, x in enumerate(proj.items) if j not in (lo, hi)}
        merged_id = ua.item_id
        if ua.item_id.endswith("a") and ub.item_id == f"{ua.item_id[:-1]}b" and ua.item_id[:-1] not in other_ids:
            merged_id = ua.item_id[:-1]

        merged_start: Optional[float] = None
        merged_end: Optional[float] = None
        if is_audio:
            starts = [v for v in (ua.start_sec, ub.start_sec) if v is not None]
            ends = [v for v in (ua.end_sec, ub.end_sec) if v is not None]
            merged_start = min(starts) if starts else None
            merged_end = max(ends) if ends else None
            base_a = _strip_time_suffix(ua.title)
            base_b = _strip_time_suffix(ub.title)
            if merged_start is not None and merged_end is not None:
                span_lbl = f"({format_timestamp(merged_start)}–{format_timestamp(merged_end)})"
                merged_title = f"{base_a} {span_lbl}" if base_a == base_b else f"{base_a} + {base_b} {span_lbl}"
            else:
                merged_title = f"{ua.title} + {ub.title}"
            merged = StudioTaskItem(
                item_id=merged_id,
                order=ua.order,
                title=merged_title,
                source_path=ua.source_path,
                kind=ua.kind,
                mode=ua.mode,
                start_sec=merged_start,
                end_sec=merged_end,
            )
        else:
            merged = StudioTaskItem(
                item_id=merged_id,
                order=ua.order,
                title=f"{ua.title} + {ub.title}",
                source_path=ua.source_path,
                kind=ua.kind,
                mode=ua.mode,
                page_from=min(ua.page_from, ub.page_from),
                page_to=max(ua.page_to or ua.page_from, ub.page_to or ub.page_from),
            )

        if both_transcribed:
            doc_a = CanonicalDocument.load(Path(ua.ir_json_path))
            doc_b = CanonicalDocument.load(Path(ub.ir_json_path))

            blocks_a: List[DocBlock] = [copy.deepcopy(b) for b in doc_a.blocks]
            blocks_b: List[DocBlock] = []
            dropped_b_refs: set[str] = set()
            for blk in doc_b.blocks:
                meta = blk.metadata or {}
                if meta.get("unit_only") is True or meta.get("continuation_heading") is True:
                    for r in blk.runs:
                        if r.footnote_ref:
                            dropped_b_refs.add(r.footnote_ref.strip())
                    continue
                blocks_b.append(copy.deepcopy(blk))

            kept_b_refs = {r.footnote_ref.strip() for b in blocks_b for r in b.runs if r.footnote_ref}
            fn_merger = _FootnoteMerger()
            fn_merger.add_unit(blocks_a, doc_a.footnotes)
            fn_merger.add_unit(blocks_b, doc_b.footnotes, dropped_only_refs=dropped_b_refs - kept_b_refs)

            merged_blocks: List[DocBlock] = blocks_a + blocks_b
            merged_footnotes: List[FootnoteItem] = fn_merger.footnotes

            merged_segs: List[TranscriptSegment] = [
                copy.deepcopy(s) for s in list(doc_a.transcript_segments) + list(doc_b.transcript_segments)
            ]

            merged_meta = copy.deepcopy(doc_a.metadata)
            merged_meta.title = merged.title
            if not merged_meta.authors and doc_b.metadata.authors:
                merged_meta.authors = list(doc_b.metadata.authors)
            if not merged_meta.organization and doc_b.metadata.organization:
                merged_meta.organization = doc_b.metadata.organization
            if not merged_meta.subtitle and doc_b.metadata.subtitle:
                merged_meta.subtitle = doc_b.metadata.subtitle
            if not merged_meta.publisher and doc_b.metadata.publisher:
                merged_meta.publisher = doc_b.metadata.publisher
            if not merged_meta.date and doc_b.metadata.date:
                merged_meta.date = doc_b.metadata.date

            merged_doc = CanonicalDocument(
                metadata=merged_meta,
                blocks=merged_blocks,
                footnotes=merged_footnotes,
                transcript_segments=merged_segs,
            )

            proj.items = proj.items[:lo] + [merged] + proj.items[hi + 1 :]
            for idx, it in enumerate(proj.items, 1):
                it.order = idx
            self._export_unit_document(proj, merged, merged_doc)
            if proj.status == "completed":
                proj.status = "paused"
            self.save_project(proj)
            return proj

        proj.items = proj.items[:lo] + [merged] + proj.items[hi + 1 :]
        any_has_ir = any(_has_valid_ir(x) for x in proj.items)
        for idx, it in enumerate(proj.items, 1):
            it.order = idx
            if not is_audio and not any_has_ir:
                it.item_id = f"unit_{idx:02d}"
        self.save_project(proj)
        return proj

    def merge_project_documents(
        self,
        project: StudioProject,
        *,
        formats: Optional[Sequence[str]] = None,
        require_all_confirmed: bool = False,
        add_unit_headings: bool = True,
        metadata_override: Optional[DocumentMetadata] = None,
    ) -> Dict[str, Any]:
        """Hợp nhất mọi `.kasdoc.json` của dự án thành 1 `CanonicalDocument` tổng thể kèm kiểm toán tỷ lệ bảo toàn ký tự."""
        ordered_items = sorted(project.items, key=lambda x: x.order)
        if require_all_confirmed:
            if not ordered_items:
                raise ValueError("Dự án chưa có đơn vị nào để hợp nhất.")
            unconfirmed = [it.item_id for it in ordered_items if not (it.status == "completed" and it.confirmed is True)]
            if unconfirmed:
                raise ValueError(
                    f"Không thể hợp nhất toàn tập vì còn đơn vị chưa được xác nhận: {', '.join(unconfirmed)}"
                )
            missing_ir = [it.item_id for it in ordered_items if not _has_valid_ir(it)]
            if missing_ir:
                raise ValueError(
                    f"Không thể hợp nhất toàn tập vì thiếu tệp IR (.kasdoc.json) hợp lệ của đơn vị: {', '.join(missing_ir)}"
                )

        all_blocks: List[DocBlock] = []
        fn_merger = _FootnoteMerger()
        all_segs: List[TranscriptSegment] = []
        all_citations: List[str] = []
        seen_citations: set[str] = set()
        first_meta: Optional[DocumentMetadata] = None
        content_chars_units_sum = 0
        loaded_count = 0

        allowed_statuses = {"completed"} if require_all_confirmed else {"completed", "awaiting_confirmation"}
        for it in ordered_items:
            if it.status not in allowed_statuses or not it.ir_json_path:
                continue
            ir_p = Path(it.ir_json_path)
            if not ir_p.is_file():
                continue
            sub_doc = CanonicalDocument.load(ir_p)
            loaded_count += 1
            if first_meta is None:
                first_meta = copy.deepcopy(sub_doc.metadata)

            raw_cites = sub_doc.metadata.extra.get("citations")
            if isinstance(raw_cites, list):
                for c in raw_cites:
                    cs = str(c).strip()
                    if cs and cs not in seen_citations:
                        seen_citations.add(cs)
                        all_citations.append(cs)

            unit_content_blocks = [copy.deepcopy(b) for b in sub_doc.blocks if not _is_framing_block(b)]
            content_chars_units_sum += _content_char_count(unit_content_blocks)

            kept_refs = {r.footnote_ref.strip() for b in unit_content_blocks for r in b.runs if r.footnote_ref}
            dropped_refs = {
                r.footnote_ref.strip()
                for b in sub_doc.blocks
                if _is_framing_block(b)
                for r in b.runs
                if r.footnote_ref
            }
            fn_merger.add_unit(unit_content_blocks, sub_doc.footnotes, dropped_only_refs=dropped_refs - kept_refs)

            if add_unit_headings and len(project.items) > 1:
                all_blocks.append(
                    DocBlock(
                        block_type=BlockType.HEADING_1,
                        text=it.title,
                        metadata={"synthetic_unit_heading": True},
                    )
                )
            all_blocks.extend(unit_content_blocks)
            all_segs.extend(copy.deepcopy(sub_doc.transcript_segments))

        all_footnotes: List[FootnoteItem] = fn_merger.footnotes

        merged_extra: Dict[str, Any] = dict(first_meta.extra) if first_meta else {}
        if all_citations:
            merged_extra["citations"] = all_citations

        merged_meta = DocumentMetadata(
            title=project.name,
            subtitle=first_meta.subtitle if first_meta else "",
            authors=list(first_meta.authors) if first_meta else [],
            organization=first_meta.organization if first_meta else "",
            publisher=first_meta.publisher if first_meta else "",
            date=first_meta.date if first_meta else "",
            language=(first_meta.language if (first_meta and first_meta.language) else "vi"),
            source_type=f"studio_{project.project_type}_merged",
            pipeline_used=f"studio_project:{project.project_id}",
            keywords=list(first_meta.keywords) if first_meta else [],
            tags=list(first_meta.tags) if first_meta else [],
            extra=merged_extra,
        )
        if metadata_override is not None:
            if metadata_override.title and metadata_override.title != "Tài liệu KAS":
                merged_meta.title = metadata_override.title
            if metadata_override.subtitle:
                merged_meta.subtitle = metadata_override.subtitle
            if metadata_override.authors:
                merged_meta.authors = list(metadata_override.authors)
            if metadata_override.organization:
                merged_meta.organization = metadata_override.organization
            if metadata_override.publisher:
                merged_meta.publisher = metadata_override.publisher
            if metadata_override.date:
                merged_meta.date = metadata_override.date
            if metadata_override.language and (metadata_override.language != "vi" or not merged_meta.language):
                merged_meta.language = metadata_override.language
            if metadata_override.keywords:
                merged_meta.keywords = list(metadata_override.keywords)
            if metadata_override.tags:
                merged_meta.tags = list(metadata_override.tags)
            if metadata_override.extra:
                merged_meta.extra.update(metadata_override.extra)

        merged_doc = CanonicalDocument(
            metadata=merged_meta,
            blocks=all_blocks,
            footnotes=all_footnotes,
            transcript_segments=all_segs,
        )

        content_chars_master = _content_char_count(merged_doc.blocks)
        char_retention_ratio = (
            round(content_chars_master / float(content_chars_units_sum), 6) if content_chars_units_sum > 0 else 1.0
        )
        raw_total_chars = merged_doc.char_count()

        out_dir = Path(project.output_dir) / "_merged"
        out_dir.mkdir(parents=True, exist_ok=True)
        base_slug = normalize_v6_filename(merged_doc.metadata.title or project.name, max_len=72)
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
                header_text=merged_doc.metadata.title,
                citations=merged_doc.metadata.extra.get("citations"),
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
            "content_chars_master": content_chars_master,
            "content_chars_units_sum": content_chars_units_sum,
            "char_retention_ratio": char_retention_ratio,
            "raw_total_chars": raw_total_chars,
        }

    def run_project(
        self,
        project_id: str,
        *,
        resume: bool = True,
        max_workers: int = 2,
        merge_outputs: bool = False,
        upload_to_drive: bool = False,
        step_by_step: bool = False,
        progress_callback: Optional[Callable[[float, str], None]] = None,
        cancel_check: Optional[Callable[[], bool]] = None,
    ) -> Dict[str, Any]:
        """Thực thi (hoặc tiếp tục từ checkpoint) toàn bộ các mục trong dự án số hóa (hỗ trợ `step_by_step`)."""
        proj = self.get_project(project_id)
        if proj is None:
            raise ValueError(f"Không tìm thấy dự án: {project_id}")

        proj.status = "running"
        self.save_project(proj)

        total = len(proj.items)
        skipped_done = 0
        todo: List[StudioTaskItem] = []
        for it in proj.items:
            if resume and it.status == "completed" and _has_valid_ir(it):
                skipped_done += 1
                continue
            if resume and step_by_step and it.status == "awaiting_confirmation" and _has_valid_ir(it):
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
                    start_sec=it.start_sec,
                    end_sec=it.end_sec,
                    preserve_verbatim=(proj.project_type == "rolling_audio"),
                    max_workers=1,
                )
                it.ir_json_path = res.ir_json_path
                it.outputs = dict(res.outputs)
                it.qa_score = float(res.qa_report.score) if res.qa_report else 100.0
                it.word_count = int(res.qa_report.word_count) if res.qa_report else 0
                it.char_count = int(res.qa_report.char_count) if res.qa_report else 0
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
                if step_by_step:
                    it.status = "awaiting_confirmation"
                    it.confirmed = False
                else:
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
        cancelled = False
        workers = (
            1
            if (step_by_step or proj.project_type in {"rolling_book", "rolling_audio"})
            else max(1, min(int(max_workers or 1), len(todo) or 1))
        )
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
                        cancelled = True
                        break
        else:
            for it in todo:
                if cancel_check and cancel_check():
                    paused = True
                    cancelled = True
                    break
                _process_item(it)
                completed_so_far += 1
                self.save_project(proj)
                if progress_callback:
                    progress_callback(
                        round((completed_so_far / float(max(1, total))) * 100.0, 1),
                        f"[{completed_so_far}/{total}] {it.title}: {it.status}",
                    )
                if step_by_step:
                    paused = True
                    break

        failed_cnt = sum(1 for it in proj.items if it.status == "failed")
        awaiting_cnt = sum(1 for it in proj.items if it.status == "awaiting_confirmation")
        pending_cnt = sum(1 for it in proj.items if it.status == "pending")
        if failed_cnt > 0:
            proj.status = "completed_with_errors"
        elif paused or awaiting_cnt > 0 or pending_cnt > 0:
            proj.status = "paused"
        else:
            proj.status = "completed"
        self.save_project(proj)

        merged_info: Optional[Dict[str, Any]] = None
        if merge_outputs and not paused and any(it.status == "completed" for it in proj.items):
            merged_info = self.merge_project_documents(proj)

        is_ok = (not cancelled and failed_cnt == 0) if step_by_step else (not paused and failed_cnt == 0)
        return {
            "ok": is_ok,
            "project": proj.to_dict(),
            "skipped_from_checkpoint": skipped_done,
            "merged": merged_info,
        }

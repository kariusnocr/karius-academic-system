"""Stage 3B Provenance-Grounded Academic Study Product Generators from Canonical IR v2.2 (R4 / ADR-016).

Implements the ADR-016 priority roadmap with 100% verifiable `source_block_ids` provenance
and 100% offline deterministic operation (no silent LLM egress):
  - P0: Second Brain Notes (`[[wikilinks]]`) + FSRS-4.5 Flashcards (`fsrs_4_5_upstream`, ADR-008)
  - P0: Multi-Level Study Outline (`study_outline.md` + `study_outline.json`)
  - P1: Bloom-Taxonomy Exam & Exercise Bank (`remember` / `understand` / `apply` / `analyze`)
  - P1: Mind Map (`mindmap.mmd` Mermaid + `mindmap.mm` FreeMind XML + `mindmap.json`)
  - P2: Lecture Video Script, `.srt`/`.vtt` Subtitles & FFmpeg Storyboard Manifest
"""

from __future__ import annotations

import hashlib
import json
import re
import xml.sax.saxutils as saxutils
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Sequence, Set, Tuple

from karius_academic_system.studio.core.ir import format_timestamp
from karius_academic_system.studio.core.ir_v22 import validate_ir_v22_dict

FSRS_SCHEDULER_VERSION = "fsrs_4_5_upstream"


@dataclass
class _FlatBlock:
    block_id: str
    block_type: str
    page_num: int
    text: str


@dataclass
class Study3BExportReport:
    ok: bool
    output_dir: str
    products_generated: List[str]
    artifacts: Dict[str, str] = field(default_factory=dict)
    counts: Dict[str, int] = field(default_factory=dict)
    provenance_coverage: float = 0.0
    ungrounded_items: int = 0
    warnings: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def _flatten_ir_blocks(ir_v22: Dict[str, Any]) -> Tuple[List[_FlatBlock], Set[str]]:
    flat: List[_FlatBlock] = []
    valid_ids: Set[str] = set()
    for unit in ir_v22.get("content") or []:
        page_1 = int(unit.get("page_index") or 0) + 1
        for blk in unit.get("blocks") or []:
            bid = str(blk.get("block_id") or "").strip()
            txt = str(blk.get("text_normalized") or blk.get("text_raw") or "").strip()
            if bid:
                valid_ids.add(bid)
            if bid and txt:
                flat.append(
                    _FlatBlock(
                        block_id=bid,
                        block_type=str(blk.get("block_type") or "paragraph"),
                        page_num=page_1,
                        text=txt,
                    )
                )
    return flat, valid_ids


def _group_sections(blocks: Sequence[_FlatBlock], default_title: str) -> List[Dict[str, Any]]:
    sections: List[Dict[str, Any]] = []
    cur_title = default_title
    cur_head_id: List[str] = []
    cur_items: List[_FlatBlock] = []

    for b in blocks:
        if b.block_type in {"title", "heading"}:
            if cur_items or cur_head_id:
                sections.append({"title": cur_title, "heading_ids": list(cur_head_id), "blocks": list(cur_items)})
            cur_title = b.text
            cur_head_id = [b.block_id]
            cur_items = []
        else:
            cur_items.append(b)
    if cur_items or cur_head_id:
        sections.append({"title": cur_title, "heading_ids": list(cur_head_id), "blocks": list(cur_items)})
    return sections


def _extract_sentences(text: str) -> List[str]:
    parts = [s.strip() for s in re.split(r"(?<=[.!?])\s+", text) if len(s.strip()) >= 15]
    return parts or ([text.strip()] if text.strip() else [])


def generate_study_outline(ir_v22: Dict[str, Any]) -> Dict[str, Any]:
    """P0: Generate multi-level study outline with exact `[block_id, page]` citations."""
    doc_id = str(ir_v22.get("document_id") or "kasdoc")
    title = str((ir_v22.get("metadata") or {}).get("title") or doc_id)
    blocks, _ = _flatten_ir_blocks(ir_v22)
    sections = _group_sections(blocks, title)

    chapters: List[Dict[str, Any]] = []
    for idx, sec in enumerate(sections, start=1):
        sec_blocks: List[_FlatBlock] = sec["blocks"]
        head_ids: List[str] = sec["heading_ids"]
        key_points: List[Dict[str, Any]] = []
        for b in sec_blocks:
            first_sent = _extract_sentences(b.text)[0]
            key_points.append(
                {
                    "point": first_sent[:260],
                    "source_page": b.page_num,
                    "source_block_ids": [b.block_id],
                }
            )
        all_ids = head_ids + [b.block_id for b in sec_blocks]
        chapters.append(
            {
                "chapter_index": idx,
                "title": sec["title"],
                "source_block_ids": all_ids or ([blocks[0].block_id] if blocks else []),
                "key_points": key_points,
            }
        )
    return {
        "schema_version": "1.0.0",
        "document_id": doc_id,
        "title": title,
        "chapters": chapters,
    }


def generate_second_brain_and_fsrs(ir_v22: Dict[str, Any]) -> Dict[str, Any]:
    """P0: Generate Second Brain linked notes + FSRS-4.5 upstream flashcards (ADR-008)."""
    doc_id = str(ir_v22.get("document_id") or "kasdoc")
    title = str((ir_v22.get("metadata") or {}).get("title") or doc_id)
    blocks, _ = _flatten_ir_blocks(ir_v22)
    sections = _group_sections(blocks, title)

    notes: List[Dict[str, Any]] = []
    cards: List[Dict[str, Any]] = []

    for idx, sec in enumerate(sections, start=1):
        sec_title = str(sec["title"])
        sec_blocks: List[_FlatBlock] = sec["blocks"]
        head_ids: List[str] = sec["heading_ids"]
        src_ids = head_ids + [b.block_id for b in sec_blocks]
        if not src_ids:
            continue
        slug = re.sub(r"[^a-zA-Z0-9]+", "_", sec_title.lower()).strip("_") or f"sec_{idx}"
        links = [f"[[{title}]]"]
        if idx > 1:
            links.append(f"[[{sections[idx - 2]['title']}]]")
        body_lines = [
            f"# {sec_title}",
            "",
            f"Liên kết: {' · '.join(links)}",
            f"Nguồn IR: `{doc_id}` · Blocks: `{', '.join(src_ids)}`",
            "",
        ]
        for b in sec_blocks:
            body_lines.append(f"- (tr. {b.page_num}, `{b.block_id}`) {b.text}")
        notes.append(
            {
                "note_id": f"note_{doc_id}_{idx:02d}",
                "slug": slug,
                "title": sec_title,
                "wikilinks": links,
                "source_block_ids": src_ids,
                "body_md": "\n".join(body_lines),
            }
        )

        # Build deterministic FSRS-4.5 flashcards grounded on each section/block.
        for b in sec_blocks:
            card_hash = hashlib.sha256(f"{doc_id}:{b.block_id}:{b.text}".encode("utf-8")).hexdigest()[:16]
            q_front = f"[{sec_title}] Trình bày nội dung chính tại trang {b.page_num}?"
            if ":" in b.text and b.text.index(":") < 75:
                term, rest = b.text.split(":", 1)
                if term.strip() and rest.strip():
                    q_front = f"Khái niệm / Nội dung '{term.strip()}' trong '{sec_title}' là gì?"
            cards.append(
                {
                    "card_id": f"fsrs_{card_hash}",
                    "scheduler_version": FSRS_SCHEDULER_VERSION,
                    "state": "new",
                    "stability": 0.0,
                    "difficulty": 5.0,
                    "front": q_front,
                    "back": b.text,
                    "source_page": b.page_num,
                    "source_block_ids": [b.block_id],
                }
            )

    return {
        "schema_version": "1.0.0",
        "scheduler_version": FSRS_SCHEDULER_VERSION,
        "document_id": doc_id,
        "notes": notes,
        "flashcards": cards,
    }


def generate_bloom_exam_bank(ir_v22: Dict[str, Any]) -> Dict[str, Any]:
    """P1: Generate provenance-grounded Bloom-Taxonomy exam & exercise bank (Remember -> Analyze)."""
    doc_id = str(ir_v22.get("document_id") or "kasdoc")
    title = str((ir_v22.get("metadata") or {}).get("title") or doc_id)
    blocks, _ = _flatten_ir_blocks(ir_v22)
    sections = _group_sections(blocks, title)
    content_blocks = [b for b in blocks if b.block_type not in {"title", "heading"}]

    bloom_cycle = ("remember", "understand", "apply", "analyze")
    questions: List[Dict[str, Any]] = []

    for idx, b in enumerate(content_blocks):
        level = bloom_cycle[idx % len(bloom_cycle)]
        q_id = f"Q-{idx + 1:03d}"
        if level == "remember":
            prompt = f"Theo tài liệu '{title}' (trang {b.page_num}), hãy nêu chính xác nội dung liên quan đến đoạn sau: \"{b.text[:70]}...\"?"
            q_kind = "short_answer"
        elif level == "understand":
            prompt = f"Giải thích ý nghĩa và cấu trúc của nội dung học thuật tại trang {b.page_num} trong '{title}'."
            q_kind = "short_answer"
        elif level == "apply":
            prompt = f"Vận dụng quy chuẩn / nguyên lý nêu tại trang {b.page_num} để giải quyết tình huống thực tế tương tự."
            q_kind = "exercise"
        else:
            prompt = f"Phân tích vai trò và mối liên hệ của luận điểm tại trang {b.page_num} với tổng thể '{title}'."
            q_kind = "essay"

        questions.append(
            {
                "question_id": q_id,
                "bloom_level": level,
                "kind": q_kind,
                "question": prompt,
                "answer_key": b.text,
                "rubric_points": 2.0 if level in {"remember", "understand"} else 3.0,
                "source_page": b.page_num,
                "source_block_ids": [b.block_id],
            }
        )

    # Add a synthesis question spanning multiple sections when >= 2 sections exist.
    if len(sections) >= 2:
        synth_ids = [
            bid
            for sec in sections[:4]
            for bid in (sec["heading_ids"] or ([sec["blocks"][0].block_id] if sec["blocks"] else []))
        ]
        if synth_ids:
            sec_names = ", ".join(str(s["title"]) for s in sections[:4])
            questions.append(
                {
                    "question_id": f"Q-{len(questions) + 1:03d}",
                    "bloom_level": "analyze",
                    "kind": "synthesis_essay",
                    "question": f"Phân tích mối liên kết hệ thống giữa các phần: {sec_names}.",
                    "answer_key": f"Trình bày đầy đủ luận điểm và trình tự logic xuyên suốt các mục: {sec_names}.",
                    "rubric_points": 4.0,
                    "source_page": 1,
                    "source_block_ids": synth_ids,
                }
            )

    return {
        "schema_version": "1.0.0",
        "document_id": doc_id,
        "title": title,
        "bloom_levels_present": sorted({q["bloom_level"] for q in questions}),
        "questions": questions,
    }


def generate_mindmap(ir_v22: Dict[str, Any]) -> Dict[str, Any]:
    """P1: Generate Mermaid Mindmap, FreeMind XML (.mm), and provenance-tagged JSON tree."""
    doc_id = str(ir_v22.get("document_id") or "kasdoc")
    title = str((ir_v22.get("metadata") or {}).get("title") or doc_id)
    blocks, _ = _flatten_ir_blocks(ir_v22)
    sections = _group_sections(blocks, title)

    def _clean_mmd(label: str) -> str:
        return re.sub(r"[\r\n()\[\]{}\"']+", " ", label).strip()[:80] or "Node"

    mmd_lines = ["mindmap", f"  root(({_clean_mmd(title)}))"]
    mm_children: List[str] = []
    tree_nodes: List[Dict[str, Any]] = []

    for sec in sections:
        sec_title = str(sec["title"])
        sec_blocks: List[_FlatBlock] = sec["blocks"]
        head_ids: List[str] = sec["heading_ids"]
        sec_ids = head_ids or ([sec_blocks[0].block_id] if sec_blocks else [])
        mmd_lines.append(f"    {_clean_mmd(sec_title)}")
        leaf_xml: List[str] = []
        leaf_nodes: List[Dict[str, Any]] = []

        for b in sec_blocks[:6]:
            snippet = _clean_mmd(_extract_sentences(b.text)[0])
            mmd_lines.append(f"      {snippet}")
            leaf_xml.append(f'      <node TEXT="{saxutils.escape(snippet)}"/>')
            leaf_nodes.append({"label": snippet, "source_block_ids": [b.block_id]})

        if leaf_xml:
            mm_children.append(
                f'    <node TEXT="{saxutils.escape(sec_title)}">\n' + "\n".join(leaf_xml) + "\n    </node>"
            )
        else:
            mm_children.append(f'    <node TEXT="{saxutils.escape(sec_title)}"/>')
        tree_nodes.append(
            {
                "label": sec_title,
                "source_block_ids": sec_ids,
                "children": leaf_nodes,
            }
        )

    freemind_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<map version="1.0.1">\n'
        f'  <node TEXT="{saxutils.escape(title)}">\n'
        + "\n".join(mm_children)
        + "\n  </node>\n</map>\n"
    )
    return {
        "schema_version": "1.0.0",
        "document_id": doc_id,
        "title": title,
        "mermaid": "\n".join(mmd_lines) + "\n",
        "freemind_xml": freemind_xml,
        "nodes": tree_nodes,
    }


def generate_video_lecture_script(ir_v22: Dict[str, Any], *, words_per_minute: int = 140) -> Dict[str, Any]:
    """P2: Generate Lecture Video Storyboard, Narration Script & `.srt`/`.vtt` Subtitles."""
    doc_id = str(ir_v22.get("document_id") or "kasdoc")
    title = str((ir_v22.get("metadata") or {}).get("title") or doc_id)
    blocks, _ = _flatten_ir_blocks(ir_v22)
    sections = _group_sections(blocks, title)

    scenes: List[Dict[str, Any]] = []
    srt_lines: List[str] = []
    vtt_lines: List[str] = ["WEBVTT", ""]
    cursor_sec = 0.0
    sub_idx = 1

    for s_idx, sec in enumerate(sections, start=1):
        sec_blocks: List[_FlatBlock] = sec["blocks"]
        head_ids: List[str] = sec["heading_ids"]
        narration_parts = [str(sec["title"])] + [b.text for b in sec_blocks]
        narration = ". ".join(p.rstrip(".") for p in narration_parts if p.strip()) + "."
        word_cnt = max(6, len(narration.split()))
        dur_sec = round(max(4.0, (word_cnt / float(words_per_minute)) * 60.0), 2)
        start_s = round(cursor_sec, 2)
        end_s = round(cursor_sec + dur_sec, 2)
        cursor_sec = end_s

        src_ids = head_ids + [b.block_id for b in sec_blocks]
        scenes.append(
            {
                "scene_index": s_idx,
                "title": str(sec["title"]),
                "start_sec": start_s,
                "end_sec": end_s,
                "duration_sec": dur_sec,
                "slide_bullets": [_extract_sentences(b.text)[0][:120] for b in sec_blocks[:5]],
                "narration_script": narration,
                "source_block_ids": src_ids,
            }
        )

        srt_lines.append(str(sub_idx))
        srt_lines.append(f"{format_timestamp(start_s, srt=True)} --> {format_timestamp(end_s, srt=True)}")
        srt_lines.append(narration[:300])
        srt_lines.append("")

        vtt_lines.append(f"{format_timestamp(start_s, vtt=True)} --> {format_timestamp(end_s, vtt=True)}")
        vtt_lines.append(narration[:300])
        vtt_lines.append("")
        sub_idx += 1

    return {
        "schema_version": "1.0.0",
        "document_id": doc_id,
        "title": title,
        "total_duration_sec": round(cursor_sec, 2),
        "scenes": scenes,
        "srt": "\n".join(srt_lines),
        "vtt": "\n".join(vtt_lines),
        "ffmpeg_pipeline_hint": "ffmpeg -f concat -i storyboard_frames.txt -i narration.wav -vf subtitles=subtitles.srt -c:v libx264 -pix_fmt yuv420p lecture.mp4",
    }


def verify_study_products_provenance(
    ir_v22: Dict[str, Any],
    *,
    outline: Dict[str, Any] | None = None,
    brain_fsrs: Dict[str, Any] | None = None,
    exam_bank: Dict[str, Any] | None = None,
    mindmap: Dict[str, Any] | None = None,
    video_script: Dict[str, Any] | None = None,
) -> Tuple[float, int, int]:
    """Verify that 100% of generated 3B items reference real `block_id`s in `ir_v22`."""
    _, valid_ids = _flatten_ir_blocks(ir_v22)
    total_items = 0
    grounded_items = 0

    def _check_ids(ids: Any) -> None:
        nonlocal total_items, grounded_items
        total_items += 1
        if isinstance(ids, list) and ids and all(str(x) in valid_ids for x in ids):
            grounded_items += 1

    if outline:
        for ch in outline.get("chapters") or []:
            _check_ids(ch.get("source_block_ids"))
            for kp in ch.get("key_points") or []:
                _check_ids(kp.get("source_block_ids"))
    if brain_fsrs:
        for n in brain_fsrs.get("notes") or []:
            _check_ids(n.get("source_block_ids"))
        for c in brain_fsrs.get("flashcards") or []:
            _check_ids(c.get("source_block_ids"))
    if exam_bank:
        for q in exam_bank.get("questions") or []:
            _check_ids(q.get("source_block_ids"))
    if mindmap:
        for node in mindmap.get("nodes") or []:
            _check_ids(node.get("source_block_ids"))
            for child in node.get("children") or []:
                _check_ids(child.get("source_block_ids"))
    if video_script:
        for sc in video_script.get("scenes") or []:
            _check_ids(sc.get("source_block_ids"))

    coverage = 1.0 if total_items == 0 else round(grounded_items / total_items, 6)
    return coverage, total_items - grounded_items, total_items


def export_study_3b_bundle(
    ir_v22: Dict[str, Any],
    output_dir: Path,
    *,
    products: Sequence[str] = ("second_brain_fsrs", "outline", "exam_bank", "mindmap", "video_script"),
) -> Study3BExportReport:
    """Generate and persist all requested Stage 3B provenance-grounded study products."""
    ok_ir, errs = validate_ir_v22_dict(ir_v22)
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    req = [p.strip().lower() for p in products if p.strip()]
    if not ok_ir:
        return Study3BExportReport(
            ok=False,
            output_dir=str(out),
            products_generated=[],
            warnings=[f"Invalid Canonical IR v2.2: {'; '.join(errs)}"],
        )

    artifacts: Dict[str, str] = {}
    counts: Dict[str, int] = {}
    generated: List[str] = []

    outline_obj = brain_obj = exam_obj = mindmap_obj = video_obj = None

    if "second_brain_fsrs" in req or "fsrs" in req or "second_brain" in req:
        brain_obj = generate_second_brain_and_fsrs(ir_v22)
        sb_dir = out / "second_brain_notes"
        sb_dir.mkdir(parents=True, exist_ok=True)
        for note in brain_obj["notes"]:
            (sb_dir / f"{note['note_id']}_{note['slug'][:32]}.md").write_text(note["body_md"] + "\n", encoding="utf-8")
        fsrs_path = out / "fsrs_4_5_flashcards.json"
        fsrs_path.write_text(json.dumps(brain_obj, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        artifacts["second_brain_notes_dir"] = str(sb_dir)
        artifacts["fsrs_4_5_flashcards"] = str(fsrs_path)
        counts["second_brain_notes"] = len(brain_obj["notes"])
        counts["fsrs_4_5_flashcards"] = len(brain_obj["flashcards"])
        generated.append("second_brain_fsrs")

    if "outline" in req:
        outline_obj = generate_study_outline(ir_v22)
        ol_json = out / "study_outline.json"
        ol_json.write_text(json.dumps(outline_obj, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        md_lines = [f"# Đề cương Học tập: {outline_obj['title']}", ""]
        for ch in outline_obj["chapters"]:
            md_lines.append(f"## {ch['chapter_index']}. {ch['title']}")
            for kp in ch["key_points"]:
                md_lines.append(f"- {kp['point']} *(tr. {kp['source_page']}, `{kp['source_block_ids'][0]}`)*")
            md_lines.append("")
        ol_md = out / "study_outline.md"
        ol_md.write_text("\n".join(md_lines), encoding="utf-8")
        artifacts["study_outline_json"] = str(ol_json)
        artifacts["study_outline_md"] = str(ol_md)
        counts["outline_chapters"] = len(outline_obj["chapters"])
        generated.append("outline")

    if "exam_bank" in req or "quiz" in req:
        exam_obj = generate_bloom_exam_bank(ir_v22)
        ex_path = out / "bloom_exam_bank.json"
        ex_path.write_text(json.dumps(exam_obj, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        artifacts["bloom_exam_bank"] = str(ex_path)
        counts["exam_questions"] = len(exam_obj["questions"])
        generated.append("exam_bank")

    if "mindmap" in req:
        mindmap_obj = generate_mindmap(ir_v22)
        mmd_path = out / "mindmap.mmd"
        mm_path = out / "mindmap.mm"
        mmd_path.write_text(mindmap_obj["mermaid"], encoding="utf-8")
        mm_path.write_text(mindmap_obj["freemind_xml"], encoding="utf-8")
        artifacts["mindmap_mermaid"] = str(mmd_path)
        artifacts["mindmap_freemind"] = str(mm_path)
        counts["mindmap_branches"] = len(mindmap_obj["nodes"])
        generated.append("mindmap")

    if "video_script" in req or "video" in req:
        video_obj = generate_video_lecture_script(ir_v22)
        vs_path = out / "video_lecture_script.json"
        srt_path = out / "video_subtitles.srt"
        vtt_path = out / "video_subtitles.vtt"
        vs_path.write_text(json.dumps(video_obj, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        srt_path.write_text(video_obj["srt"], encoding="utf-8")
        vtt_path.write_text(video_obj["vtt"], encoding="utf-8")
        artifacts["video_script_json"] = str(vs_path)
        artifacts["video_subtitles_srt"] = str(srt_path)
        artifacts["video_subtitles_vtt"] = str(vtt_path)
        counts["video_scenes"] = len(video_obj["scenes"])
        generated.append("video_script")

    cov, ungrounded, _ = verify_study_products_provenance(
        ir_v22,
        outline=outline_obj,
        brain_fsrs=brain_obj,
        exam_bank=exam_obj,
        mindmap=mindmap_obj,
        video_script=video_obj,
    )
    warnings = []
    if ungrounded > 0:
        warnings.append(f"Provenance check found {ungrounded} ungrounded items")

    return Study3BExportReport(
        ok=bool(generated) and ungrounded == 0 and cov == 1.0,
        output_dir=str(out),
        products_generated=generated,
        artifacts=artifacts,
        counts=counts,
        provenance_coverage=cov,
        ungrounded_items=ungrounded,
        warnings=warnings,
    )

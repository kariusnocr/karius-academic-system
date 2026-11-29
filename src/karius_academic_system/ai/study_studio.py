"""Study Studio cục bộ (kiểu NotebookLM) cho Karius Academic System (KAS) v2.1.0.

Tạo 1 chạm từ các tài liệu trong kho (toàn kho / thư mục / danh sách tệp chọn):
1. Tóm tắt có trích dẫn bấm nhảy tới trang nguồn (`summary`)
2. Bảng ma trận so sánh tài liệu + xuất CSV / XLSX (`matrix`)
3. Sơ đồ tư duy Mermaid (`mindmap`)
4. Thẻ ghi nhớ (Flashcards) & Câu hỏi trắc nghiệm (Quiz) + xuất Anki `.tsv` (`flashcards`)
"""

from __future__ import annotations

import csv
import io
import re
from collections import Counter
from typing import Any, Dict, List, Optional, Sequence, Tuple

from karius_academic_system import core as sc
from karius_academic_system.ai.rag import _tokenize_ascii, hybrid_search
from karius_academic_system.store.sqlite_store import StorageDB


def _collect_study_chunks(
    *,
    db: Optional[StorageDB] = None,
    item_ids: Optional[Sequence[str]] = None,
    branch: Optional[str] = None,
    topic: str = "",
    max_chunks: int = 36,
) -> List[Dict[str, Any]]:
    """Thu thập phân đoạn tài liệu trong phạm vi học tập (ưu tiên RAG nếu có chủ đề `topic`)."""
    own = db is None
    handle = db or StorageDB()
    try:
        if (topic or "").strip():
            res = hybrid_search(
                topic,
                db=handle,
                limit=max_chunks,
                branch=branch or None,
                item_ids=item_ids or None,
            )
            if res.get("results"):
                return list(res["results"])
        rows = handle.iter_chunks(branch=branch or None, item_ids=item_ids or None, limit=max_chunks)
        out: List[Dict[str, Any]] = []
        for r in rows:
            page_no = int(r.get("page_no") or 0)
            locator = str(r.get("locator") or (f"page:{page_no}" if page_no > 0 else ""))
            name = str(r.get("name") or r.get("item_id") or "")
            out.append(
                {
                    "chunk_id": int(r["chunk_id"]),
                    "doc_uid": str(r.get("doc_uid") or ""),
                    "item_id": str(r.get("item_id") or ""),
                    "name": name,
                    "parent_path": str(r.get("parent_path") or ""),
                    "page_no": page_no,
                    "locator": locator,
                    "heading": str(r.get("heading") or ""),
                    "text_content": str(r.get("text_content") or ""),
                    "snippet": re.sub(r"\s+", " ", str(r.get("text_content") or ""))[:220].strip(),
                    "citation_label": f"{name} · tr.{page_no}" if page_no > 0 else name,
                }
            )
        return out
    finally:
        if own:
            handle.close()


def _split_sentences(text: str) -> List[str]:
    cleaned = re.sub(r"\s+", " ", (text or "").strip())
    if not cleaned:
        return []
    parts = re.split(r"(?<=[.!?…])\s+", cleaned)
    return [p.strip() for p in parts if len(p.strip()) >= 24]


def _top_keywords(text: str, k: int = 6) -> List[str]:
    counts = Counter(_tokenize_ascii(text))
    return [w for w, _ in counts.most_common(k)]


def _build_citations(chunks: Sequence[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], Dict[int, int]]:
    citations: List[Dict[str, Any]] = []
    chunk_to_idx: Dict[int, int] = {}
    for c in chunks:
        cid = int(c.get("chunk_id") or len(citations))
        if cid in chunk_to_idx:
            continue
        idx = len(citations) + 1
        chunk_to_idx[cid] = idx
        citations.append(
            {
                "index": idx,
                "chunk_id": cid,
                "doc_uid": c.get("doc_uid", ""),
                "item_id": c.get("item_id", ""),
                "name": c.get("name", ""),
                "parent_path": c.get("parent_path", ""),
                "page_no": int(c.get("page_no") or 0),
                "locator": c.get("locator", ""),
                "heading": c.get("heading", ""),
                "label": c.get("citation_label") or c.get("name", ""),
                "snippet": c.get("snippet", ""),
            }
        )
    return citations, chunk_to_idx


def generate_summary(
    *,
    db: Optional[StorageDB] = None,
    item_ids: Optional[Sequence[str]] = None,
    branch: Optional[str] = None,
    topic: str = "",
) -> Dict[str, Any]:
    """Tạo bản tóm tắt học thuật có trích dẫn `[1]`, `[2]` gắn tới từng tài liệu và số trang."""
    chunks = _collect_study_chunks(db=db, item_ids=item_ids, branch=branch, topic=topic, max_chunks=24)
    if not chunks:
        return {
            "ok": False,
            "kind": "summary",
            "error": "Chưa có nội dung văn bản đã trích xuất trong phạm vi chọn. Hãy chạy `kas db index-content` trước.",
            "markdown": "",
            "citations": [],
        }

    citations, cmap = _build_citations(chunks)
    by_doc: Dict[str, List[Dict[str, Any]]] = {}
    for c in chunks:
        by_doc.setdefault(c["item_id"], []).append(c)

    title_hdr = f"Tóm tắt học thuật: {topic}" if topic.strip() else "Tóm tắt tổng hợp tài liệu"
    lines = [f"# {title_hdr}\n", f"_Tổng hợp từ **{len(by_doc)}** tài liệu ({len(chunks)} phân đoạn nội dung)._\n"]

    for iid, dchunks in by_doc.items():
        dname = dchunks[0]["name"]
        all_txt = "\n".join(c["text_content"] for c in dchunks)
        kws = _top_keywords(all_txt, 6)
        lines.append(f"## {dname}")
        if kws:
            lines.append(f"- **Từ khóa chính:** `{', '.join(kws)}`")
        for c in dchunks[:4]:
            cidx = cmap[int(c["chunk_id"])]
            sents = _split_sentences(c["text_content"])
            lead = sents[0] if sents else c["snippet"]
            hd = f"**{c['heading']}**: " if c.get("heading") else ""
            lines.append(f"- {hd}{lead[:280]} [{cidx}]")
        lines.append("")

    lines.append("### Nguồn trích dẫn")
    for cit in citations:
        lines.append(f"- **[{cit['index']}]** `{cit['label']}` — `{cit['parent_path']}`")

    return {
        "ok": True,
        "kind": "summary",
        "title": title_hdr,
        "document_count": len(by_doc),
        "markdown": "\n".join(lines).strip(),
        "citations": citations,
    }


def generate_comparison_matrix(
    *,
    db: Optional[StorageDB] = None,
    item_ids: Optional[Sequence[str]] = None,
    branch: Optional[str] = None,
    topic: str = "",
) -> Dict[str, Any]:
    """Tạo bảng ma trận so sánh đa tài liệu + xuất CSV và sẵn sàng xuất XLSX."""
    chunks = _collect_study_chunks(db=db, item_ids=item_ids, branch=branch, topic=topic, max_chunks=40)
    if not chunks:
        return {
            "ok": False,
            "kind": "matrix",
            "error": "Chưa có nội dung văn bản đã trích xuất để lập ma trận so sánh.",
            "headers": [],
            "rows": [],
            "csv": "",
            "markdown": "",
            "citations": [],
        }

    citations, _ = _build_citations(chunks)
    by_doc: Dict[str, List[Dict[str, Any]]] = {}
    for c in chunks:
        by_doc.setdefault(c["item_id"], []).append(c)

    headers = ["Tài liệu", "Thư mục", "Mục / Chủ đề chính", "Từ khóa cốt lõi", "Số đoạn", "Ý trọng tâm"]
    rows: List[List[str]] = []
    for iid, dchunks in by_doc.items():
        name = dchunks[0]["name"]
        parent = dchunks[0]["parent_path"]
        headings = [c["heading"] for c in dchunks if c.get("heading")]
        uniq_headings = list(dict.fromkeys(headings))[:4]
        full_text = "\n".join(c["text_content"] for c in dchunks)
        kws = ", ".join(_top_keywords(full_text, 6))
        sents = _split_sentences(dchunks[0]["text_content"])
        key_point = (sents[0] if sents else dchunks[0]["snippet"])[:220]
        rows.append(
            [
                name,
                parent,
                " · ".join(uniq_headings) if uniq_headings else "(Toàn văn)",
                kws,
                str(len(dchunks)),
                key_point,
            ]
        )

    # Xuất CSV chuẩn UTF-8
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(headers)
    writer.writerows(rows)
    csv_text = buf.getvalue()

    # Xuất Markdown table
    md_lines = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    for r in rows:
        md_lines.append("| " + " | ".join(cell.replace("|", "\\|").replace("\n", " ") for cell in r) + " |")

    return {
        "ok": True,
        "kind": "matrix",
        "headers": headers,
        "rows": rows,
        "csv": csv_text,
        "markdown": "\n".join(md_lines),
        "citations": citations,
    }


def export_matrix_xlsx(headers: Sequence[str], rows: Sequence[Sequence[str]]) -> bytes:
    """Xuất bảng ma trận so sánh thành tệp Excel `.xlsx` (nhị phân) qua `openpyxl`."""
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill

    wb = Workbook()
    ws = wb.active
    ws.title = "Ma Tran So Sanh"
    ws.append(list(headers))
    hdr_fill = PatternFill(start_color="1E293B", end_color="1E293B", fill_type="solid")
    hdr_font = Font(color="FFFFFF", bold=True)
    for cell in ws[1]:
        cell.fill = hdr_fill
        cell.font = hdr_font
    for r in rows:
        ws.append(list(r))
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def _mermaid_safe(label: str, max_len: int = 44) -> str:
    clean = re.sub(r'["`<>\\\[\]{}|]', " ", label or "")
    clean = re.sub(r"\s+", " ", clean).strip()
    if len(clean) > max_len:
        clean = clean[: max_len - 1].rstrip() + "…"
    return clean or "Mục"


def generate_mindmap(
    *,
    db: Optional[StorageDB] = None,
    item_ids: Optional[Sequence[str]] = None,
    branch: Optional[str] = None,
    topic: str = "",
) -> Dict[str, Any]:
    """Sinh sơ đồ tư duy Mermaid (`flowchart TD`) từ cấu trúc tài liệu, tiêu đề và từ khóa cốt lõi."""
    chunks = _collect_study_chunks(db=db, item_ids=item_ids, branch=branch, topic=topic, max_chunks=24)
    if not chunks:
        return {
            "ok": False,
            "kind": "mindmap",
            "error": "Chưa có nội dung văn bản đã trích xuất để tạo Mind Map.",
            "mermaid": "",
            "markdown": "",
            "citations": [],
        }

    citations, _ = _build_citations(chunks)
    by_doc: Dict[str, List[Dict[str, Any]]] = {}
    for c in chunks:
        by_doc.setdefault(c["item_id"], []).append(c)

    root_label = _mermaid_safe(topic.strip() or (branch or "Bản đồ Tri thức KAS"), 48)
    lines = ["flowchart TD", f'  ROOT["{root_label}"]']
    node_idx = 0
    for d_i, (_, dchunks) in enumerate(list(by_doc.items())[:8], start=1):
        d_node = f"D{d_i}"
        lines.append(f'  {d_node}["{_mermaid_safe(dchunks[0]["name"], 40)}"]')
        lines.append(f"  ROOT --> {d_node}")
        branches = list(dict.fromkeys(c["heading"] for c in dchunks if c.get("heading")))[:4]
        if not branches:
            branches = _top_keywords("\n".join(c["text_content"] for c in dchunks), 4)
        for b_lbl in branches:
            node_idx += 1
            b_node = f"N{node_idx}"
            lines.append(f'  {b_node}["{_mermaid_safe(b_lbl, 38)}"]')
            lines.append(f"  {d_node} --> {b_node}")

    mermaid_code = "\n".join(lines)
    return {
        "ok": True,
        "kind": "mindmap",
        "mermaid": mermaid_code,
        "markdown": f"```mermaid\n{mermaid_code}\n```",
        "citations": citations,
    }


def generate_flashcards(
    *,
    db: Optional[StorageDB] = None,
    item_ids: Optional[Sequence[str]] = None,
    branch: Optional[str] = None,
    topic: str = "",
    count: int = 12,
) -> Dict[str, Any]:
    """Sinh Flashcards & Quiz tự luyện từ các phân đoạn tài liệu, kèm xuất chuẩn Anki `.tsv`."""
    lim = max(1, min(40, int(count or 12)))
    chunks = _collect_study_chunks(db=db, item_ids=item_ids, branch=branch, topic=topic, max_chunks=max(lim * 2, 16))
    if not chunks:
        return {
            "ok": False,
            "kind": "flashcards",
            "error": "Chưa có nội dung văn bản đã trích xuất để tạo Flashcards.",
            "cards": [],
            "anki_tsv": "",
            "markdown": "",
            "citations": [],
        }

    citations, cmap = _build_citations(chunks)
    cards: List[Dict[str, Any]] = []
    all_headings = [c["heading"] for c in chunks if c.get("heading")]
    all_names = list(dict.fromkeys(c["name"] for c in chunks))

    for c in chunks:
        if len(cards) >= lim:
            break
        sents = _split_sentences(c["text_content"])
        if not sents:
            continue
        cidx = cmap[int(c["chunk_id"])]
        hd = (c.get("heading") or "").strip()
        kws = _top_keywords(c["text_content"], 4)
        answer = " ".join(sents[:2])[:360]
        if hd:
            question = f"Nội dung chính của mục \"{hd}\" trong tài liệu `{c['name']}` là gì?"
        elif kws:
            question = f"Tài liệu `{c['name']}` trình bày gì về khái niệm: {', '.join(kws[:3])}?"
        else:
            question = f"Ý trọng tâm tại {c['citation_label']} là gì?"

        tag_slug = re.sub(r"[^a-zA-Z0-9_-]+", "_", sc.strip_accents(c["name"]).lower()).strip("_")[:40]
        tags = ["kas", tag_slug] if tag_slug else ["kas"]
        # Câu hỏi trắc nghiệm nguồn gốc (Quiz)
        distractors = [n for n in all_names if n != c["name"]][:3]
        if len(distractors) < 3:
            distractors += [h for h in all_headings if h != hd and h not in distractors][: 3 - len(distractors)]
        choices = [c["name"]] + distractors[:3]

        cards.append(
            {
                "id": len(cards) + 1,
                "front": question,
                "back": f"{answer} [{cidx}]",
                "citation_index": cidx,
                "source": c["citation_label"],
                "item_id": c["item_id"],
                "doc_uid": c["doc_uid"],
                "page_no": int(c.get("page_no") or 0),
                "tags": tags,
                "quiz": {
                    "question": f"Đoạn sau trích từ nguồn nào? \"{sents[0][:140]}…\"",
                    "choices": choices,
                    "answer_index": 0,
                },
            }
        )

    # Định dạng Anki TSV (Front \t Back \t Tags)
    tsv_lines = []
    for card in cards:
        f_txt = card["front"].replace("\t", " ").replace("\n", "<br>")
        b_txt = f"{card['back']}<br><small>Nguồn: {card['source']}</small>".replace("\t", " ").replace("\n", "<br>")
        t_txt = " ".join(card["tags"])
        tsv_lines.append(f"{f_txt}\t{b_txt}\t{t_txt}")
    anki_tsv = "\n".join(tsv_lines)

    md_lines = [f"# Bộ Flashcards & Quiz ({len(cards)} thẻ)\n"]
    for card in cards:
        md_lines.append(f"### Thẻ {card['id']} · `{card['source']}`")
        md_lines.append(f"- **Hỏi:** {card['front']}")
        md_lines.append(f"- **Đáp:** {card['back']}\n")

    return {
        "ok": True,
        "kind": "flashcards",
        "count": len(cards),
        "cards": cards,
        "anki_tsv": anki_tsv,
        "markdown": "\n".join(md_lines).strip(),
        "citations": citations,
    }


def run_study_studio(
    kind: str,
    *,
    db: Optional[StorageDB] = None,
    item_ids: Optional[Sequence[str]] = None,
    branch: Optional[str] = None,
    topic: str = "",
    count: int = 12,
) -> Dict[str, Any]:
    """Điểm vào hợp nhất cho Study Studio (`summary` | `matrix` | `mindmap` | `flashcards`)."""
    k = (kind or "summary").strip().lower()
    if k == "summary":
        return generate_summary(db=db, item_ids=item_ids, branch=branch, topic=topic)
    if k == "matrix":
        return generate_comparison_matrix(db=db, item_ids=item_ids, branch=branch, topic=topic)
    if k == "mindmap":
        return generate_mindmap(db=db, item_ids=item_ids, branch=branch, topic=topic)
    if k in {"flashcards", "quiz", "anki"}:
        return generate_flashcards(db=db, item_ids=item_ids, branch=branch, topic=topic, count=count)
    return {"ok": False, "error": f"Loại Study Studio không hợp lệ: `{kind}`. Hợp lệ: summary, matrix, mindmap, flashcards."}

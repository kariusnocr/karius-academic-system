"""Web Outline, Focused Markdown, and RSS/Atom Helpers (`web/_outline.py`, L3)."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from typing import Any, Callable, Dict, List, Tuple

from karius_academic_system.foundation.token_utils import estimate_tokens, truncate_to_token_budget
from karius_academic_system.studio.core.ir import BlockType, CanonicalDocument, DocBlock, DocumentMetadata


def _render_block_markdown(block: DocBlock) -> str:
    txt = block.plain_text().strip()
    if block.block_type in BlockType.HEADING_TYPES:
        return f"{'#' * int(block.block_type.split('_')[-1])} {txt}" if txt else ""
    if block.block_type == BlockType.CODE:
        return f"```{block.language}\n{block.text}\n```" if block.text.strip() else ""
    if block.block_type == BlockType.EQUATION:
        expr = (block.formula_data.latex if block.formula_data else block.text).strip()
        return f"$$\n{expr}\n$$" if expr else ""
    if block.block_type == BlockType.TABLE and block.table_data and block.table_data.rows:
        rows = block.table_data.rows
        return "\n".join(["| " + " | ".join(rows[0]) + " |", "| " + " | ".join("---" for _ in rows[0]) + " |", *("| " + " | ".join(r) + " |" for r in rows[1:])])
    if block.block_type == BlockType.LIST_ITEM:
        return f"- {txt}" if txt else ""
    return f"> {txt}" if (block.block_type in {BlockType.BLOCKQUOTE, BlockType.CALLOUT} and txt) else txt


def _split_doc_sections(doc: CanonicalDocument) -> List[Dict[str, Any]]:
    hlvls = {BlockType.HEADING_1: 1, BlockType.HEADING_2: 2, BlockType.HEADING_3: 3, BlockType.HEADING_4: 4}
    sections: List[Dict[str, Any]] = []
    cur_b: List[DocBlock] = []
    cur_h, cur_lvl, cur_s = doc.metadata.title or "Overview", 1, 0

    def _flush(end_i: int) -> None:
        if not cur_b and sections:
            return
        md = "\n\n".join(m for b in cur_b if (m := _render_block_markdown(b))).strip()
        prev = next((b.plain_text().strip() for b in cur_b if b.block_type not in hlvls and b.plain_text().strip()), cur_h)
        sections.append({"section_id": f"sec_{len(sections) + 1}", "level": cur_lvl, "heading": cur_h, "block_start": cur_s, "block_end": end_i, "token_count": estimate_tokens(md), "preview": truncate_to_token_budget(prev, 30, suffix="..."), "markdown": md})

    for idx, blk in enumerate(doc.blocks):
        if blk.block_type in hlvls and blk.plain_text().strip():
            if cur_b:
                _flush(idx)
            cur_h, cur_lvl, cur_s, cur_b = blk.plain_text().strip(), hlvls[blk.block_type], idx, [blk]
        else:
            cur_b.append(blk)
    if cur_b or not sections:
        _flush(len(doc.blocks))
    return sections


def build_web_outline(doc: CanonicalDocument, res: Any, *, fetched_via: str = "static_w0") -> Dict[str, Any]:
    """Build a compact token-efficient outline (sections, numbered links & counts) for W0/W1/W2 browsing."""
    sections = [{k: v for k, v in s.items() if k != "markdown"} for s in _split_doc_sections(doc)]
    links = [{"link_id": f"lnk_{i}", "text": str(lk.get("text") or "").strip()[:120], "href": str(lk.get("href") or "").strip()} for i, lk in enumerate(res.links[:50], start=1) if lk.get("href")]
    return {
        "title": res.title or doc.metadata.title, "canonical_url": res.canonical_url or res.source,
        "description": res.description, "language": res.language or doc.metadata.language, "fetched_via": fetched_via,
        "word_count": res.word_count, "estimated_tokens": estimate_tokens(res.plain_text or doc.plain_text()),
        "hidden_nodes_stripped": res.hidden_nodes_stripped, "sections": sections, "links": links,
        "equation_count": len(res.equations), "table_count": sum(1 for b in doc.blocks if b.block_type == BlockType.TABLE),
        "code_block_count": len(res.code_blocks), "image_count": len(res.images),
    }


def extract_focused_markdown(doc: CanonicalDocument, *, focus_query: str = "", max_tokens: int = 2000) -> str:
    """Extract Markdown focused on `focus_query` (or ordered full page) capped to `max_tokens`."""
    budget, sections = max(80, int(max_tokens)), _split_doc_sections(doc)
    terms = [t for t in re.findall(r"[\wÀ-ỹ]+", str(focus_query or "").lower()) if len(t) >= 2]
    if terms:
        scored = sorted(((sum(f"{s['heading']} {s['markdown']}".lower().count(t) for t in terms), -i, s) for i, s in enumerate(sections)), key=lambda x: (x[0], x[1]), reverse=True)
        ordered = [s for hits, _, s in scored if hits > 0] or sections
    else:
        ordered = sections
    out_parts, used = [], 0
    for sec in ordered:
        if not (md := str(sec.get("markdown") or "").strip()):
            continue
        cost = estimate_tokens(md)
        if used + cost <= budget:
            out_parts.append(md)
            used += cost
        else:
            if (rem := budget - used) >= 32:
                out_parts.append(truncate_to_token_budget(md, rem, suffix="\n[... truncated]"))
            break
    return "\n\n".join(out_parts).strip()


def parse_rss_or_atom_xml(
    xml_text: str,
    *,
    base_url: str,
    strip_html_fn: Callable[[str], str],
    result_cls: Any,
) -> Tuple[CanonicalDocument, Any]:
    root = ET.fromstring(xml_text.strip().encode("utf-8", errors="replace"))
    tag_local = root.tag.rsplit("}", 1)[-1].lower()
    blocks: List[DocBlock] = []
    entries: List[Dict[str, str]] = []
    links: List[Dict[str, str]] = []
    if tag_local == "rss" or root.find("channel") is not None:
        kind = "rss_feed"
        ch = root.find("channel") if root.find("channel") is not None else root
        assert ch is not None
        feed_title, feed_desc = (ch.findtext("title") or "").strip(), (ch.findtext("description") or "").strip()
        raw_items = [((it.findtext("title") or "").strip(), (it.findtext("link") or "").strip(), (it.findtext("pubDate") or "").strip(), strip_html_fn(it.findtext("description") or "")) for it in ch.findall("item")]
    else:
        kind = "atom_feed"
        m_ns = re.match(r"^\{([^}]+)\}", root.tag)
        ns = f"{{{m_ns.group(1)}}}" if m_ns else ""
        feed_title, feed_desc = (root.findtext(f"{ns}title") or "").strip(), (root.findtext(f"{ns}subtitle") or "").strip()
        raw_items = []
        for e in root.findall(f"{ns}entry"):
            link_el = e.find(f"{ns}link")
            href_val = str(link_el.attrib.get("href") or "").strip() if link_el is not None else ""
            raw_items.append(((e.findtext(f"{ns}title") or "").strip(), href_val, (e.findtext(f"{ns}updated") or e.findtext(f"{ns}published") or "").strip(), strip_html_fn(e.findtext(f"{ns}content") or e.findtext(f"{ns}summary") or "")))
    if feed_desc:
        blocks.append(DocBlock(BlockType.CALLOUT, callout_kind="note", text=feed_desc))
    for it_title, it_link, it_pub, it_body in raw_items:
        entries.append({"title": it_title, "link": it_link, "published": it_pub, "summary": it_body})
        if it_link:
            links.append({"href": it_link, "text": it_title})
        blocks.extend(
            b for b in (
                DocBlock(BlockType.HEADING_2, text=it_title) if it_title else None,
                DocBlock(BlockType.CENTER_NOTE, text=f"{it_pub} · {it_link}".strip(" ·")) if (it_pub or it_link) else None,
                DocBlock(BlockType.PARAGRAPH, text=it_body) if it_body else None,
            ) if b is not None
        )
    plain = "\n\n".join(b.plain_text() for b in blocks if b.plain_text()).strip()
    res = result_cls(base_url or kind, kind, feed_title or "Nguồn cấp tin Web", base_url, feed_desc, links=links, feed_entries=entries, word_count=len(plain.split()), plain_text=plain)
    doc = CanonicalDocument(metadata=DocumentMetadata(title=res.title, source_path=base_url, source_type=kind, pipeline_used="ingestors:web_ingestor", extra={"canonical_url": base_url, "feed_entry_count": len(entries)}), blocks=blocks)
    return doc, res

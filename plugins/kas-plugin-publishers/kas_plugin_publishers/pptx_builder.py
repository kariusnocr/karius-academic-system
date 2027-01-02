"""Pure-OOXML PresentationML PowerPoint `.pptx` Builder & Verifier (`pptx_builder.py`).

100% Python stdlib (`zipfile` + PresentationML OOXML, zero native extensions):
- Standard 16:9 widescreen (`12192000 x 6858000` EMU) with 4 themes (`academic_navy`,
  `minimal_slate`, `warm_editorial`, `dark_tech`).
- Automatic pagination into Cover, Agenda, Section Divider, Bullets, Two-Column media,
  native `<a:tbl>` Table, Quote, Closing slides, and Speaker Notes (`notesSlideN.xml`).
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from karius_academic_system.studio.core.ir import BlockType, CanonicalDocument, DocBlock, MediaAsset
from kas_plugin_publishers._pptx_xml import (
    EMU_PER_IN,
    PPTX_THEMES,
    SLIDE_H_EMU,
    SLIDE_W_EMU,
    PptxTheme,
    _build_pptx_package_parts,
    _notes_slide_xml,
    _picture_xml,
    _read_img_dims,
    _rect_shape_xml,
    _render_slide_xml,
    _SlideSpec,
    _table_frame_xml,
    _textbox_xml,
    _xml_escape,
)


def _flush_slide_section(
    slides: List[_SlideSpec],
    cur_title: str,
    cur_bullets: List[str],
    cur_media: Optional[MediaAsset],
    cur_notes: List[str],
    max_bullets_per_slide: int,
) -> Tuple[List[str], Optional[MediaAsset], List[str]]:
    if not cur_bullets and cur_media is None:
        return [], None, []
    notes_joined = "\n".join(n for n in cur_notes if n).strip()
    if cur_media is not None:
        slides.append(
            _SlideSpec(
                kind="two_column",
                title=cur_title,
                bullets=cur_bullets[:max_bullets_per_slide],
                media=cur_media,
                notes=notes_joined,
            )
        )
        rem = cur_bullets[max_bullets_per_slide:]
    else:
        rem = cur_bullets

    idx_part = 0
    while rem:
        chunk = rem[:max_bullets_per_slide]
        rem = rem[max_bullets_per_slide:]
        t_lbl = cur_title if (idx_part == 0 and cur_media is None) else f"{cur_title} (tiếp)"
        slides.append(
            _SlideSpec(
                kind="bullets",
                title=t_lbl,
                bullets=chunk,
                notes=notes_joined if idx_part == 0 and cur_media is None else "",
            )
        )
        idx_part += 1
    return [], None, []


def _append_content_block_to_slide(
    blk: DocBlock,
    cur_title: str,
    cur_bullets: List[str],
    cur_media: Optional[MediaAsset],
    cur_notes: List[str],
    slides: List[_SlideSpec],
    max_bullets_per_slide: int,
) -> None:
    bt = blk.block_type
    if bt in {BlockType.BLOCKQUOTE, BlockType.CALLOUT}:
        txt = blk.plain_text().strip()
        if len(txt) >= 35 and not cur_bullets and cur_media is None:
            slides.append(_SlideSpec(kind="quote", title=cur_title, subtitle=txt[:360]))
        elif txt:
            cur_bullets.append(txt[:220])
    elif bt == BlockType.TRANSCRIPT_TURN:
        if txt := blk.text.strip():
            cur_notes.append(f"{blk.speaker}: {txt}" if blk.speaker else txt)
            if len(cur_bullets) < max_bullets_per_slide:
                cur_bullets.append(txt if len(txt) <= 165 else txt[:162].rstrip() + "...")
    elif bt in {BlockType.PARAGRAPH, BlockType.LIST_ITEM, BlockType.NUMBERED_ITEM, BlockType.EQUATION, BlockType.CODE} and (
        txt := blk.plain_text().strip()
    ):
        if len(txt) <= 210:
            cur_bullets.append(txt)
        else:
            cur_bullets.append(txt[:205].rstrip() + "...")
            cur_notes.append(txt)


def _has_nonempty_table(blk: DocBlock) -> bool:
    return bool(
        blk.block_type == BlockType.TABLE
        and blk.table_data
        and blk.table_data.rows
        and max((len(r) for r in blk.table_data.rows), default=0) > 0
    )


def _plan_slides_from_document(doc: CanonicalDocument, *, max_bullets_per_slide: int = 5) -> List[_SlideSpec]:
    """Convert `CanonicalDocument` into a balanced list of slide specifications."""
    slides: List[_SlideSpec] = []
    meta_sub = doc.metadata.subtitle or " · ".join(
        x for x in (", ".join(doc.metadata.authors), doc.metadata.organization, doc.metadata.date) if x
    )
    slides.append(_SlideSpec(kind="cover", title=doc.metadata.title, subtitle=meta_sub))

    toc = [e["title"] for e in doc.toc_entries() if e["level"] <= 2]
    if len(toc) >= 3:
        slides.append(_SlideSpec(kind="agenda", title="Nội dung chính", bullets=toc[:8]))

    cur_title = doc.metadata.title
    cur_bullets: List[str] = []
    cur_media: Optional[MediaAsset] = None
    cur_notes: List[str] = []

    for blk in doc.blocks:
        bt = blk.block_type
        if blk.slide_hint and blk.slide_hint.speaker_notes:
            cur_notes.append(blk.slide_hint.speaker_notes)

        if bt == BlockType.HEADING_1:
            cur_bullets, cur_media, cur_notes = _flush_slide_section(
                slides, cur_title, cur_bullets, cur_media, cur_notes, max_bullets_per_slide
            )
            cur_title = blk.plain_text().strip()
            slides.append(_SlideSpec(kind="section", title=cur_title))
        elif bt in {BlockType.HEADING_2, BlockType.HEADING_3}:
            cur_bullets, cur_media, cur_notes = _flush_slide_section(
                slides, cur_title, cur_bullets, cur_media, cur_notes, max_bullets_per_slide
            )
            cur_title = blk.plain_text().strip()
        elif bt == BlockType.SLIDE_BREAK:
            cur_bullets, cur_media, cur_notes = _flush_slide_section(
                slides, cur_title, cur_bullets, cur_media, cur_notes, max_bullets_per_slide
            )
        elif _has_nonempty_table(blk) and blk.table_data is not None:
            cur_bullets, cur_media, cur_notes = _flush_slide_section(
                slides, cur_title, cur_bullets, cur_media, cur_notes, max_bullets_per_slide
            )
            slides.append(_SlideSpec(kind="table", title=blk.table_data.caption or cur_title, table=blk.table_data))
        elif bt == BlockType.MEDIA and blk.media_asset and Path(blk.media_asset.image_path).is_file():
            if cur_media is not None:
                cur_bullets, cur_media, cur_notes = _flush_slide_section(
                    slides, cur_title, cur_bullets, cur_media, cur_notes, max_bullets_per_slide
                )
            cur_media = blk.media_asset
        else:
            _append_content_block_to_slide(
                blk, cur_title, cur_bullets, cur_media, cur_notes, slides, max_bullets_per_slide
            )

    _flush_slide_section(slides, cur_title, cur_bullets, cur_media, cur_notes, max_bullets_per_slide)
    slides.append(_SlideSpec(kind="closing", title="Cảm ơn đã theo dõi", subtitle=doc.metadata.title))
    return slides


def _assemble_slide_parts(
    specs: List[_SlideSpec], theme: PptxTheme, doc_title: str
) -> Tuple[List[str], List[str], List[str], Dict[str, str], List[Tuple[str, Path]]]:
    total = len(specs)
    media_files: List[Tuple[str, Path]] = []
    ct_overrides: List[str] = [
        '<Override PartName="/ppt/presentation.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml"/>',
        '<Override PartName="/ppt/slideMasters/slideMaster1.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slideMaster+xml"/>',
        '<Override PartName="/ppt/slideLayouts/slideLayout1.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slideLayout+xml"/>',
        '<Override PartName="/ppt/theme/theme1.xml" ContentType="application/vnd.openxmlformats-officedocument.theme+xml"/>',
    ]
    pres_rels: List[str] = [
        '<Relationship Id="rIdMaster1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideMaster" Target="slideMasters/slideMaster1.xml"/>'
    ]
    sld_id_lst: List[str] = []
    xml_parts: Dict[str, str] = {}

    for idx, sp in enumerate(specs, 1):
        rid_slide = f"rIdSlide{idx}"
        pres_rels.append(
            f'<Relationship Id="{rid_slide}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide" Target="slides/slide{idx}.xml"/>'
        )
        sld_id_lst.append(f'<p:sldId id="{255 + idx}" r:id="{rid_slide}"/>')
        ct_overrides.append(
            f'<Override PartName="/ppt/slides/slide{idx}.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slide+xml"/>'
        )

        s_rels = [
            '<Relationship Id="rIdLayout1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideLayout" Target="../slideLayouts/slideLayout1.xml"/>'
        ]
        img_rid: Optional[str] = None
        if sp.media and Path(sp.media.image_path).is_file():
            img_p = Path(sp.media.image_path)
            ext = img_p.suffix.lower() if img_p.suffix.lower() in {".png", ".jpg", ".jpeg"} else ".png"
            m_name = f"image{len(media_files) + 1}{ext}"
            media_files.append((m_name, img_p))
            img_rid = "rIdImg1"
            s_rels.append(
                f'<Relationship Id="{img_rid}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="../media/{m_name}"/>'
            )

        if sp.notes.strip():
            s_rels.append(
                f'<Relationship Id="rIdNotes1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/notesSlide" Target="../notesSlides/notesSlide{idx}.xml"/>'
            )
            xml_parts[f"ppt/notesSlides/notesSlide{idx}.xml"] = _notes_slide_xml(sp.notes)
            xml_parts[f"ppt/notesSlides/_rels/notesSlide{idx}.xml.rels"] = (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                f'<Relationship Id="rIdSlide" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide" Target="../slides/slide{idx}.xml"/>'
                "</Relationships>"
            )
            ct_overrides.append(
                f'<Override PartName="/ppt/notesSlides/notesSlide{idx}.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.notesSlide+xml"/>'
            )

        xml_parts[f"ppt/slides/slide{idx}.xml"] = _render_slide_xml(sp, idx, total, theme, doc_title, img_rel_id=img_rid)
        xml_parts[f"ppt/slides/_rels/slide{idx}.xml.rels"] = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">{"".join(s_rels)}</Relationships>'
        )

    return sld_id_lst, ct_overrides, pres_rels, xml_parts, media_files


def build_pptx(
    doc: CanonicalDocument,
    output_path: Path,
    *,
    theme: str = "academic_navy",
    max_bullets_per_slide: int = 5,
) -> Path:
    """Build a pure-OOXML 16:9 PowerPoint `.pptx` presentation from `CanonicalDocument`."""
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    th = PPTX_THEMES.get(theme, PPTX_THEMES["academic_navy"])
    specs = _plan_slides_from_document(doc, max_bullets_per_slide=max_bullets_per_slide)
    sld_id_lst, ct_overrides, pres_rels, slide_parts, media_files = _assemble_slide_parts(
        specs, th, doc.metadata.title
    )
    pkg_parts = _build_pptx_package_parts(th, sld_id_lst, ct_overrides, pres_rels)

    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for arc_path, xml_str in pkg_parts.items():
            zf.writestr(arc_path, xml_str)
        for arc_path, xml_str in slide_parts.items():
            zf.writestr(arc_path, xml_str)
        for m_name, src_img in media_files:
            zf.write(src_img, arcname=f"ppt/media/{m_name}")
    return out


def verify_pptx(pptx_path: Path) -> Dict[str, Any]:
    """Verify `.pptx` ZIP structural integrity and XML well-formedness."""
    p = Path(pptx_path)
    if not p.is_file():
        return {"ok": False, "error": f"Không tồn tại tệp: {p}"}
    try:
        with zipfile.ZipFile(p, "r") as zf:
            names = set(zf.namelist())
            required = {"[Content_Types].xml", "_rels/.rels", "ppt/presentation.xml"}
            missing = sorted(required - names)
            if missing:
                return {"ok": False, "error": f"Thiếu phần bắt buộc: {missing}"}
            for nm in names:
                if nm.endswith((".xml", ".rels")):
                    ET.fromstring(zf.read(nm))
            slide_cnt = sum(1 for n in names if n.startswith("ppt/slides/slide") and n.endswith(".xml"))
            notes_cnt = sum(1 for n in names if n.startswith("ppt/notesSlides/notesSlide") and n.endswith(".xml"))
            media_cnt = sum(1 for n in names if n.startswith("ppt/media/"))
            return {
                "ok": slide_cnt >= 1,
                "size_bytes": p.stat().st_size,
                "slides": slide_cnt,
                "notes_slides": notes_cnt,
                "media_files": media_cnt,
            }
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


__all__ = [
    "EMU_PER_IN",
    "PPTX_THEMES",
    "SLIDE_H_EMU",
    "SLIDE_W_EMU",
    "PptxTheme",
    "_SlideSpec",
    "_notes_slide_xml",
    "_picture_xml",
    "_read_img_dims",
    "_rect_shape_xml",
    "_render_slide_xml",
    "_table_frame_xml",
    "_textbox_xml",
    "_xml_escape",
    "build_pptx",
    "verify_pptx",
]

"""PresentationML OOXML XML helpers, themes, and slide renderers for `pptx_builder.py`."""

from __future__ import annotations

import re
import struct
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple
from xml.sax.saxutils import escape

from karius_academic_system.studio.core.ir import MediaAsset, TableData

SLIDE_W_EMU = 12192000  # 13.333 in (16:9)
SLIDE_H_EMU = 6858000  # 7.5 in
EMU_PER_IN = 914400

_ILLEGAL_XML_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ufffe\uffff]+")


def _xml_escape(text: object) -> str:
    """Strip illegal XML 1.0 control characters and escape XML special characters."""
    return escape(_ILLEGAL_XML_RE.sub("", str(text or "")), {'"': "&quot;"})


@dataclass(frozen=True)
class PptxTheme:
    name: str
    font_title: str
    font_body: str
    bg_hex: str
    surface_hex: str
    primary_hex: str
    accent_hex: str
    text_hex: str
    muted_hex: str
    on_primary_hex: str


PPTX_THEMES: Dict[str, PptxTheme] = {
    "academic_navy": PptxTheme(
        name="academic_navy",
        font_title="Georgia",
        font_body="Calibri",
        bg_hex="FFFFFF",
        surface_hex="F1F5F9",
        primary_hex="0F243E",
        accent_hex="C99700",
        text_hex="1E293B",
        muted_hex="64748B",
        on_primary_hex="FFFFFF",
    ),
    "minimal_slate": PptxTheme(
        name="minimal_slate",
        font_title="Calibri",
        font_body="Calibri",
        bg_hex="F8FAFC",
        surface_hex="E2E8F0",
        primary_hex="0F172A",
        accent_hex="0284C7",
        text_hex="1E293B",
        muted_hex="64748B",
        on_primary_hex="FFFFFF",
    ),
    "warm_editorial": PptxTheme(
        name="warm_editorial",
        font_title="Georgia",
        font_body="Georgia",
        bg_hex="FDFBF7",
        surface_hex="F5EFE6",
        primary_hex="7C2D12",
        accent_hex="B45309",
        text_hex="292524",
        muted_hex="78716C",
        on_primary_hex="FFFBEB",
    ),
    "dark_tech": PptxTheme(
        name="dark_tech",
        font_title="Calibri",
        font_body="Calibri",
        bg_hex="0F172A",
        surface_hex="1E293B",
        primary_hex="1E3A5F",
        accent_hex="38BDF8",
        text_hex="F1F5F9",
        muted_hex="94A3B8",
        on_primary_hex="FFFFFF",
    ),
}


@dataclass
class _SlideSpec:
    kind: str  # cover | agenda | section | bullets | two_column | table | quote | closing
    title: str
    subtitle: str = ""
    bullets: List[str] = field(default_factory=list)
    media: Optional[MediaAsset] = None
    table: Optional[TableData] = None
    notes: str = ""


def _read_img_dims(path: Path) -> Tuple[int, int]:
    try:
        from PIL import Image  # type: ignore

        with Image.open(path) as im:
            return int(im.width), int(im.height)
    except Exception:
        pass
    raw = path.read_bytes()[:64]
    if raw.startswith(b"\x89PNG\r\n\x1a\n") and len(raw) >= 24:
        w, h = struct.unpack(">II", raw[16:24])
        return int(w), int(h)
    return 1280, 720


def _rect_shape_xml(sp_id: int, name: str, x: int, y: int, cx: int, cy: int, fill_hex: str) -> str:
    return (
        "<p:sp>"
        f'<p:nvSpPr><p:cNvPr id="{sp_id}" name="{_xml_escape(name)}"/><p:cNvSpPr/><p:nvPr/></p:nvSpPr>'
        "<p:spPr>"
        f'<a:xfrm><a:off x="{x}" y="{y}"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm>'
        '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom>'
        f'<a:solidFill><a:srgbClr val="{_xml_escape(fill_hex)}"/></a:solidFill>'
        "<a:ln><a:noFill/></a:ln>"
        "</p:spPr>"
        "</p:sp>"
    )


def _textbox_xml(
    sp_id: int,
    name: str,
    x: int,
    y: int,
    cx: int,
    cy: int,
    paragraphs: List[Tuple[str, float, bool, bool, str, str]],
    *,
    font_name: str = "Calibri",
    bullet: bool = False,
    fill_hex: str = "",
) -> str:
    fill_xml = f'<a:solidFill><a:srgbClr val="{_xml_escape(fill_hex)}"/></a:solidFill>' if fill_hex else "<a:noFill/>"
    efont = _xml_escape(font_name)
    p_xmls: List[str] = []
    for txt, sz_pt, bold, italic, col_hex, align in paragraphs:
        sz_100 = int(round(sz_pt * 100))
        b_attr = ' b="1"' if bold else ""
        i_attr = ' i="1"' if italic else ""
        bu_xml = '<a:buChar char="•"/>' if bullet else "<a:buNone/>"
        mar_l = ' marL="285750" indent="-228600"' if bullet else ""
        p_xmls.append(
            "<a:p>"
            f'<a:pPr algn="{_xml_escape(align)}"{mar_l}><a:spcAft><a:spcPts val="800"/></a:spcAft>{bu_xml}</a:pPr>'
            "<a:r>"
            f'<a:rPr lang="vi-VN" sz="{sz_100}"{b_attr}{i_attr} dirty="0">'
            f'<a:solidFill><a:srgbClr val="{_xml_escape(col_hex)}"/></a:solidFill>'
            f'<a:latin typeface="{efont}"/><a:cs typeface="{efont}"/>'
            "</a:rPr>"
            f"<a:t>{_xml_escape(txt)}</a:t>"
            "</a:r>"
            "</a:p>"
        )
    if not p_xmls:
        p_xmls.append('<a:p><a:endParaRPr lang="vi-VN"/></a:p>')
    return (
        "<p:sp>"
        f'<p:nvSpPr><p:cNvPr id="{sp_id}" name="{_xml_escape(name)}"/><p:cNvSpPr txBox="1"/><p:nvPr/></p:nvSpPr>'
        "<p:spPr>"
        f'<a:xfrm><a:off x="{x}" y="{y}"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm>'
        '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom>'
        f"{fill_xml}<a:ln><a:noFill/></a:ln>"
        "</p:spPr>"
        '<p:txBody><a:bodyPr wrap="square" lIns="91440" tIns="45720" rIns="91440" bIns="45720"/><a:lstStyle/>'
        f"{''.join(p_xmls)}</p:txBody>"
        "</p:sp>"
    )


def _picture_xml(sp_id: int, rel_id: str, x: int, y: int, cx: int, cy: int) -> str:
    return (
        "<p:pic>"
        f'<p:nvPicPr><p:cNvPr id="{sp_id}" name="Picture {sp_id}"/><p:cNvPicPr><a:picLocks noChangeAspect="1"/></p:cNvPicPr><p:nvPr/></p:nvPicPr>'
        f'<p:blipFill><a:blip r:embed="{_xml_escape(rel_id)}"/><a:stretch><a:fillRect/></a:stretch></p:blipFill>'
        f'<p:spPr><a:xfrm><a:off x="{x}" y="{y}"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm>'
        '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr>'
        "</p:pic>"
    )


def _table_frame_xml(sp_id: int, tdata: TableData, theme: PptxTheme, x: int, y: int, cx: int, cy: int) -> str:
    rows = (tdata.rows or [])[:9]
    if not rows:
        return ""
    max_c = max((len(r) for r in rows), default=0)
    if max_c <= 0:
        return ""
    col_w = cx // max_c
    row_h = min(560000, cy // len(rows))
    grid_cols = "".join(f'<a:gridCol w="{col_w}"/>' for _ in range(max_c))
    efont = _xml_escape(theme.font_body)
    tr_xmls: List[str] = []
    for r_i, row in enumerate(rows):
        is_hdr = r_i == 0 and tdata.has_header
        bg = theme.primary_hex if is_hdr else (theme.surface_hex if r_i % 2 == 0 else theme.bg_hex)
        fg = theme.on_primary_hex if is_hdr else theme.text_hex
        b_attr = ' b="1"' if is_hdr else ""
        algn = "ctr" if is_hdr else "l"
        tcs = [
            (
                "<a:tc><a:txBody><a:bodyPr/><a:lstStyle/>"
                f'<a:p><a:pPr algn="{algn}"/><a:r>'
                f'<a:rPr lang="vi-VN" sz="1300"{b_attr}><a:solidFill><a:srgbClr val="{fg}"/></a:solidFill>'
                f'<a:latin typeface="{efont}"/></a:rPr>'
                f"<a:t>{_xml_escape((row[c_i] if c_i < len(row) else '')[:90])}</a:t></a:r></a:p></a:txBody>"
                f'<a:tcPr><a:solidFill><a:srgbClr val="{bg}"/></a:solidFill></a:tcPr></a:tc>'
            )
            for c_i in range(max_c)
        ]
        tr_xmls.append(f'<a:tr h="{row_h}">{"".join(tcs)}</a:tr>')

    return (
        "<p:graphicFrame>"
        f'<p:nvGraphicFramePr><p:cNvPr id="{sp_id}" name="Table {sp_id}"/><p:cNvGraphicFramePr><a:graphicFrameLocks noGrp="1"/></p:cNvGraphicFramePr><p:nvPr/></p:nvGraphicFramePr>'
        f'<p:xfrm><a:off x="{x}" y="{y}"/><a:ext cx="{cx}" cy="{cy}"/></p:xfrm>'
        '<a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/table">'
        f'<a:tbl><a:tblPr firstRow="1" bandRow="1"/><a:tblGrid>{grid_cols}</a:tblGrid>{"".join(tr_xmls)}</a:tbl>'
        "</a:graphicData></a:graphic>"
        "</p:graphicFrame>"
    )


def _render_hero_shapes(spec: _SlideSpec, theme: PptxTheme, next_id: List[int]) -> List[str]:
    def _nid() -> int:
        next_id[0] += 1
        return next_id[0]

    shapes = [
        _rect_shape_xml(_nid(), "AccentBar", 0, SLIDE_H_EMU - 240000, SLIDE_W_EMU, 240000, theme.accent_hex),
        _rect_shape_xml(_nid(), "TopDecor", 700000, 1750000, 1500000, 75000, theme.accent_hex),
        _textbox_xml(
            _nid(), "Title", 700000, 2000000, SLIDE_W_EMU - 1400000, 2100000,
            [(spec.title, 40.0 if spec.kind == "cover" else 36.0, True, False, theme.on_primary_hex, "l")],
            font_name=theme.font_title,
        ),
    ]
    if spec.subtitle:
        shapes.append(
            _textbox_xml(
                _nid(), "Subtitle", 700000, 4200000, SLIDE_W_EMU - 1400000, 1200000,
                [(spec.subtitle, 19.0, False, True, theme.surface_hex, "l")],
                font_name=theme.font_body,
            )
        )
    return shapes


def _render_two_column_shapes(spec: _SlideSpec, theme: PptxTheme, img_rel_id: str, next_id: List[int]) -> List[str]:
    def _nid() -> int:
        next_id[0] += 1
        return next_id[0]

    assert spec.media is not None
    left_items = spec.bullets or [spec.media.caption or "Hình ảnh minh họa"]
    paras = [(b, 16.5, False, False, theme.text_hex, "l") for b in left_items]
    shapes = [_textbox_xml(_nid(), "LeftContent", 550000, 1400000, 5400000, 4600000, paras, font_name=theme.font_body, bullet=True)]
    pw, ph = _read_img_dims(Path(spec.media.image_path))
    aspect = ph / float(max(1, pw))
    max_w, max_h = 5400000, 4300000
    img_w = max_w
    img_h = int(img_w * aspect)
    if img_h > max_h:
        img_h = max_h
        img_w = int(img_h / max(0.01, aspect))
    ix = 6250000 + (max_w - img_w) // 2
    iy = 1400000 + (max_h - img_h) // 2
    shapes.append(_picture_xml(_nid(), img_rel_id, ix, iy, img_w, img_h))
    if spec.media.caption:
        shapes.append(
            _textbox_xml(
                _nid(), "ImgCaption", 6250000, 5750000, max_w, 420000,
                [(spec.media.caption[:95], 12.0, False, True, theme.muted_hex, "ctr")],
                font_name=theme.font_body,
            )
        )
    return shapes


def _render_body_shapes(spec: _SlideSpec, theme: PptxTheme, img_rel_id: Optional[str], next_id: List[int]) -> List[str]:
    def _nid() -> int:
        next_id[0] += 1
        return next_id[0]

    if spec.kind == "quote":
        return [
            _rect_shape_xml(_nid(), "QuoteCard", 900000, 1700000, SLIDE_W_EMU - 1800000, 3800000, theme.surface_hex),
            _rect_shape_xml(_nid(), "QuoteBar", 900000, 1700000, 140000, 3800000, theme.accent_hex),
            _textbox_xml(
                _nid(), "QuoteText", 1250000, 2050000, SLIDE_W_EMU - 2450000, 3100000,
                [(f"\u201c{spec.subtitle}\u201d", 22.0, False, True, theme.text_hex, "l")],
                font_name=theme.font_title,
            ),
        ]
    if spec.kind == "table" and spec.table is not None:
        tbl_xml = _table_frame_xml(_nid(), spec.table, theme, 550000, 1380000, SLIDE_W_EMU - 1100000, 4650000)
        return [tbl_xml] if tbl_xml else []
    if spec.kind == "two_column" and img_rel_id and spec.media:
        return _render_two_column_shapes(spec, theme, img_rel_id, next_id)
    paras = [(b, 18.0 if len(spec.bullets) <= 5 else 15.5, False, False, theme.text_hex, "l") for b in spec.bullets]
    return [
        _textbox_xml(
            _nid(), "BodyBullets", 650000, 1420000, SLIDE_W_EMU - 1300000, 4700000,
            paras, font_name=theme.font_body, bullet=True,
        )
    ]


def _render_slide_xml(
    spec: _SlideSpec,
    slide_num: int,
    total_slides: int,
    theme: PptxTheme,
    doc_title: str,
    img_rel_id: Optional[str] = None,
) -> str:
    next_id = [2]

    def _nid() -> int:
        next_id[0] += 1
        return next_id[0]

    if spec.kind in {"cover", "section", "closing"}:
        bg_hex = theme.primary_hex
        shapes = _render_hero_shapes(spec, theme, next_id)
    else:
        bg_hex = theme.bg_hex
        shapes = [
            _rect_shape_xml(_nid(), "HeaderBar", 0, 0, SLIDE_W_EMU, 1020000, theme.primary_hex),
            _rect_shape_xml(_nid(), "HeaderAccent", 0, 1020000, SLIDE_W_EMU, 55000, theme.accent_hex),
            _textbox_xml(
                _nid(), "SlideTitle", 550000, 200000, SLIDE_W_EMU - 1100000, 680000,
                [(spec.title[:100], 24.0, True, False, theme.on_primary_hex, "l")],
                font_name=theme.font_title,
            ),
            *_render_body_shapes(spec, theme, img_rel_id, next_id),
            _textbox_xml(
                _nid(), "FooterLeft", 550000, 6380000, 8000000, 340000,
                [(doc_title[:80], 10.5, False, True, theme.muted_hex, "l")],
                font_name=theme.font_body,
            ),
            _textbox_xml(
                _nid(), "SlideNumber", SLIDE_W_EMU - 1800000, 6380000, 1250000, 340000,
                [(f"{slide_num} / {total_slides}", 10.5, True, False, theme.muted_hex, "r")],
                font_name=theme.font_body,
            ),
        ]

    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<p:sld xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
        'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main">'
        "<p:cSld>"
        f'<p:bg><p:bgPr><a:solidFill><a:srgbClr val="{bg_hex}"/></a:solidFill><a:effectLst/></p:bgPr></p:bg>'
        "<p:spTree>"
        '<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
        '<p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/><a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr>'
        f"{''.join(shapes)}"
        "</p:spTree></p:cSld>"
        '<p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr>'
        "</p:sld>"
    )


def _notes_slide_xml(notes_text: str) -> str:
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<p:notes xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
        'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main">'
        "<p:cSld><p:spTree>"
        '<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
        '<p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/><a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr>'
        "<p:sp>"
        '<p:nvSpPr><p:cNvPr id="2" name="Notes Placeholder"/><p:cNvSpPr><a:spLocks noGrp="1"/></p:cNvSpPr><p:nvPr><p:ph type="body" idx="1"/></p:nvPr></p:nvSpPr>'
        "<p:spPr/>"
        "<p:txBody><a:bodyPr/><a:lstStyle/>"
        f'<a:p><a:r><a:rPr lang="vi-VN" sz="1200"/><a:t>{_xml_escape(notes_text)}</a:t></a:r></a:p>'
        "</p:txBody></p:sp>"
        "</p:spTree></p:cSld></p:notes>"
    )


def _build_pptx_package_parts(
    theme: PptxTheme,
    sld_id_lst: Sequence[str],
    ct_overrides: Sequence[str],
    pres_rels: Sequence[str],
) -> Dict[str, str]:
    presentation_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<p:presentation xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
        'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main">'
        '<p:sldMasterIdLst><p:sldMasterId id="2147483648" r:id="rIdMaster1"/></p:sldMasterIdLst>'
        f"<p:sldIdLst>{''.join(sld_id_lst)}</p:sldIdLst>"
        f'<p:sldSz cx="{SLIDE_W_EMU}" cy="{SLIDE_H_EMU}"/>'
        '<p:notesSz cx="6858000" cy="9144000"/>'
        "</p:presentation>"
    )
    slide_master_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<p:sldMaster xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
        'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main">'
        '<p:cSld><p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr/></p:spTree></p:cSld>'
        '<p:clrMap bg1="lt1" tx1="dk1" bg2="lt2" tx2="dk2" accent1="accent1" accent2="accent2" accent3="accent3" accent4="accent4" accent5="accent5" accent6="accent6" hlink="hlink" folHlink="folHlink"/>'
        '<p:sldLayoutIdLst><p:sldLayoutId id="2147483649" r:id="rIdLayout1"/></p:sldLayoutIdLst>'
        "</p:sldMaster>"
    )
    slide_layout_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<p:sldLayout xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
        'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" type="blank">'
        '<p:cSld name="Blank"><p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr/></p:spTree></p:cSld>'
        "</p:sldLayout>"
    )
    theme_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<a:theme xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" name="KAS Theme">'
        "<a:themeElements>"
        '<a:clrScheme name="KAS">'
        '<a:dk1><a:srgbClr val="0F172A"/></a:dk1><a:lt1><a:srgbClr val="FFFFFF"/></a:lt1>'
        '<a:dk2><a:srgbClr val="1E293B"/></a:dk2><a:lt2><a:srgbClr val="F1F5F9"/></a:lt2>'
        f'<a:accent1><a:srgbClr val="{theme.primary_hex}"/></a:accent1>'
        f'<a:accent2><a:srgbClr val="{theme.accent_hex}"/></a:accent2>'
        '<a:accent3><a:srgbClr val="0284C7"/></a:accent3><a:accent4><a:srgbClr val="059669"/></a:accent4>'
        '<a:accent5><a:srgbClr val="7C3AED"/></a:accent5><a:accent6><a:srgbClr val="D97706"/></a:accent6>'
        '<a:hlink><a:srgbClr val="0284C7"/></a:hlink><a:folHlink><a:srgbClr val="64748B"/></a:folHlink>'
        "</a:clrScheme>"
        f'<a:fontScheme name="KAS"><a:majorFont><a:latin typeface="{_xml_escape(theme.font_title)}"/><a:ea typeface=""/><a:cs typeface=""/></a:majorFont>'
        f'<a:minorFont><a:latin typeface="{_xml_escape(theme.font_body)}"/><a:ea typeface=""/><a:cs typeface=""/></a:minorFont></a:fontScheme>'
        '<a:fmtScheme name="KAS"><a:fillStyleLst><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:fillStyleLst>'
        '<a:lnStyleLst><a:ln w="9525"><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:ln></a:lnStyleLst>'
        '<a:effectStyleLst><a:effectStyle><a:effectLst/></a:effectStyle></a:effectStyleLst>'
        '<a:bgFillStyleLst><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:bgFillStyleLst></a:fmtScheme>'
        "</a:themeElements></a:theme>"
    )
    content_types_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Default Extension="png" ContentType="image/png"/>'
        '<Default Extension="jpg" ContentType="image/jpeg"/>'
        '<Default Extension="jpeg" ContentType="image/jpeg"/>'
        f"{''.join(ct_overrides)}</Types>"
    )
    root_rels_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rIdPres" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="ppt/presentation.xml"/>'
        "</Relationships>"
    )
    pres_rels_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">{"".join(pres_rels)}</Relationships>'
    )
    master_rels_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rIdLayout1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideLayout" Target="../slideLayouts/slideLayout1.xml"/>'
        '<Relationship Id="rIdTheme1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/theme" Target="../theme/theme1.xml"/>'
        "</Relationships>"
    )
    layout_rels_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rIdMaster1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideMaster" Target="../slideMasters/slideMaster1.xml"/>'
        "</Relationships>"
    )
    return {
        "[Content_Types].xml": content_types_xml,
        "_rels/.rels": root_rels_xml,
        "ppt/presentation.xml": presentation_xml,
        "ppt/_rels/presentation.xml.rels": pres_rels_xml,
        "ppt/slideMasters/slideMaster1.xml": slide_master_xml,
        "ppt/slideMasters/_rels/slideMaster1.xml.rels": master_rels_xml,
        "ppt/slideLayouts/slideLayout1.xml": slide_layout_xml,
        "ppt/slideLayouts/_rels/slideLayout1.xml.rels": layout_rels_xml,
        "ppt/theme/theme1.xml": theme_xml,
    }

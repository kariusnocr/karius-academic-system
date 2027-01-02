"""Pure-Python PDF 1.4 TrueType Unicode Writer (`pdf_writer.py`) — L3."""

from __future__ import annotations

import io
import struct
import zlib
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

from karius_academic_system.studio.core.engines import find_unicode_ttf_font, has_python_module
from karius_academic_system.studio.core.normalizer import strip_accents

A4_WIDTH_PT = 595.28
A4_HEIGHT_PT = 841.89


@dataclass
class _TTFMetrics:
    """Decoded TrueType `.ttf` metrics for PDF Type0 / Identity-H embedding."""

    font_name: str
    raw_bytes: bytes
    units_per_em: int
    bbox: Tuple[int, int, int, int]
    ascent: int
    descent: int
    cmap: Dict[int, int]
    widths: List[int]

    def gid(self, ch: str) -> int:
        return self.cmap.get(ord(ch), 0)

    def width_1000(self, gid: int) -> int:
        raw_w = self.widths[gid] if 0 <= gid < len(self.widths) else (self.widths[0] if self.widths else self.units_per_em // 2)
        return int(round((raw_w * 1000.0) / max(1, self.units_per_em)))

    def measure_pt(self, text: str, font_size: float) -> float:
        return (sum(self.width_1000(self.gid(ch)) for ch in text) * font_size) / 1000.0


def _parse_ttf_tables(data: bytes) -> Optional[Dict[str, Tuple[int, int]]]:
    if len(data) < 12:
        return None
    _, num_tables = struct.unpack(">IH", data[:6])
    tables: Dict[str, Tuple[int, int]] = {}
    for i in range(num_tables):
        off = 12 + i * 16
        if off + 16 > len(data):
            break
        tag = data[off : off + 4].decode("latin-1", errors="ignore")
        _, t_off, t_len = struct.unpack(">III", data[off + 4 : off + 16])
        tables[tag] = (t_off, t_len)
    if any(req not in tables for req in ("head", "hhea", "maxp", "hmtx", "cmap")):
        return None
    return tables


def _select_cmap_subtable(data: bytes, cmap_off: int) -> Optional[int]:
    num_sub = struct.unpack(">H", data[cmap_off + 2 : cmap_off + 4])[0]
    subtables = [
        (pid, eid, cmap_off + rel_off)
        for i in range(num_sub)
        for pid, eid, rel_off in [struct.unpack(">HHI", data[cmap_off + 4 + i * 8 : cmap_off + 12 + i * 8])]
    ]
    for target in ((3, 10), (0, 4), (3, 1), (0, 3)):
        for pid, eid, abs_o in subtables:
            if (pid, eid) == target:
                return abs_o
    return subtables[0][2] if subtables else None


def _decode_cmap_format4(data: bytes, off: int) -> Dict[int, int]:
    cmap: Dict[int, int] = {}
    seg_x2 = struct.unpack(">H", data[off + 6 : off + 8])[0]
    end_off, start_off = off + 14, off + 14 + seg_x2 + 2
    delta_off, range_off = start_off + seg_x2, start_off + 2 * seg_x2
    for i in range(seg_x2 // 2):
        ec = struct.unpack(">H", data[end_off + i * 2 : end_off + i * 2 + 2])[0]
        sc = struct.unpack(">H", data[start_off + i * 2 : start_off + i * 2 + 2])[0]
        id_delta = struct.unpack(">h", data[delta_off + i * 2 : delta_off + i * 2 + 2])[0]
        id_ro = struct.unpack(">H", data[range_off + i * 2 : range_off + i * 2 + 2])[0]
        if sc == 0xFFFF and ec == 0xFFFF:
            break
        for cp in range(sc, ec + 1):
            if id_ro == 0:
                gid = (cp + id_delta) & 0xFFFF
            else:
                g_loc = range_off + i * 2 + id_ro + (cp - sc) * 2
                if g_loc + 2 > len(data):
                    continue
                raw_g = struct.unpack(">H", data[g_loc : g_loc + 2])[0]
                gid = ((raw_g + id_delta) & 0xFFFF) if raw_g != 0 else 0
            if gid != 0:
                cmap[cp] = gid
    return cmap


def _decode_cmap_format12(data: bytes, off: int) -> Dict[int, int]:
    cmap: Dict[int, int] = {}
    n_groups = struct.unpack(">I", data[off + 12 : off + 16])[0]
    pos = off + 16
    for _ in range(n_groups):
        start_c, end_c, start_g = struct.unpack(">III", data[pos : pos + 12])
        pos += 12
        if start_c <= 0xFFFF:
            for cp in range(start_c, min(end_c, 0xFFFF) + 1):
                cmap[cp] = start_g + (cp - start_c)
    return cmap


def _parse_ttf(ttf_path: Path) -> Optional[_TTFMetrics]:
    """Read `head`, `hhea`, `maxp`, `hmtx`, `cmap` tables from a `.ttf` file in pure Python."""
    try:
        data = ttf_path.read_bytes()
        tables = _parse_ttf_tables(data)
        if tables is None:
            return None
        head_off, hhea_off, maxp_off, hmtx_off, cmap_off = (tables[k][0] for k in ("head", "hhea", "maxp", "hmtx", "cmap"))
        units_per_em = struct.unpack(">H", data[head_off + 18 : head_off + 20])[0]
        bbox = struct.unpack(">hhhh", data[head_off + 36 : head_off + 44])
        ascent, descent = struct.unpack(">hh", data[hhea_off + 4 : hhea_off + 8])
        num_hmetrics = struct.unpack(">H", data[hhea_off + 34 : hhea_off + 36])[0]
        num_glyphs = struct.unpack(">H", data[maxp_off + 4 : maxp_off + 6])[0]

        widths: List[int] = []
        last_adv = units_per_em // 2
        for g in range(num_glyphs):
            if g < num_hmetrics:
                last_adv = struct.unpack(">H", data[hmtx_off + g * 4 : hmtx_off + g * 4 + 2])[0]
            widths.append(last_adv)

        chosen_off = _select_cmap_subtable(data, cmap_off)
        if chosen_off is None:
            return None
        fmt = struct.unpack(">H", data[chosen_off : chosen_off + 2])[0]
        cmap = _decode_cmap_format12(data, chosen_off) if fmt == 12 else (_decode_cmap_format4(data, chosen_off) if fmt == 4 else {})
        if not cmap:
            return None
        clean_name = "".join(ch for ch in ttf_path.stem if ch.isalnum()) or "KASUnicodeFont"
        return _TTFMetrics(clean_name, data, units_per_em, bbox, ascent, descent, cmap, widths)
    except Exception:
        return None


def _pdf_escape_ascii(text: str) -> str:
    s = (
        (text or "").replace("\u00b7", "-").replace("\u2022", "*").replace("\u2013", "-")
        .replace("\u2014", "--").replace("\u201c", '"').replace("\u201d", '"')
        .replace("\u2018", "'").replace("\u2019", "'").replace("\u2026", "...")
    )
    safe = strip_accents(s).encode("ascii", "ignore").decode("ascii")
    return safe.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _hex_rgb(hex_color: str) -> Tuple[float, float, float]:
    h = hex_color.lstrip("#")
    if len(h) != 6:
        return (0.07, 0.07, 0.07)
    return (int(h[0:2], 16) / 255.0, int(h[2:4], 16) / 255.0, int(h[4:6], 16) / 255.0)


def _utf16be_pdf_str(text: str) -> str:
    return "<FEFF" + (text or "").encode("utf-16-be").hex().upper() + ">"


class _PurePDFWriter:
    """Pure-Python PDF 1.4 writer with Unicode TrueType fonts, images, and PDF Bookmarks."""

    def __init__(
        self,
        *,
        page_w: float = A4_WIDTH_PT,
        page_h: float = A4_HEIGHT_PT,
        font_finder: Callable[..., Optional[Path]] = find_unicode_ttf_font,
    ) -> None:
        self.page_w = page_w
        self.page_h = page_h
        self.objects: List[bytes] = []

        reg_p = font_finder(bold=False, serif=True)
        bold_p = font_finder(bold=True, serif=True) or reg_p
        self.ttf_reg = _parse_ttf(reg_p) if reg_p else None
        self.ttf_bold = _parse_ttf(bold_p) if bold_p else self.ttf_reg
        self.unicode_enabled = self.ttf_reg is not None

        self.used_gids_reg: Dict[int, int] = {0: 0x0020}
        self.used_gids_bold: Dict[int, int] = {0: 0x0020}
        self.pages_ops: List[List[str]] = []
        self.page_xobjects: List[Dict[str, int]] = []
        self.image_cache: Dict[str, Tuple[int, int, int]] = {}
        self.bookmarks: List[Tuple[str, int, float]] = []

        for _ in range(4):
            self._alloc(b"")

    def _alloc(self, content: bytes) -> int:
        self.objects.append(content)
        return len(self.objects)

    def _set_obj(self, obj_id: int, content: bytes) -> None:
        self.objects[obj_id - 1] = content

    def new_page(self) -> int:
        self.pages_ops.append([])
        self.page_xobjects.append({})
        return len(self.pages_ops) - 1

    def _cur_ops(self) -> List[str]:
        if not self.pages_ops:
            self.new_page()
        return self.pages_ops[-1]

    def measure(self, text: str, font_size: float, *, bold: bool = False) -> float:
        ttf = self.ttf_bold if bold else self.ttf_reg
        return ttf.measure_pt(text, font_size) if ttf is not None else len(text) * font_size * 0.52

    def wrap_text(self, text: str, max_width: float, font_size: float, *, bold: bool = False) -> List[str]:
        out: List[str] = []
        for raw_para in (text or "").splitlines() or [""]:
            words = raw_para.split()
            if not words:
                out.append("")
                continue
            cur = words[0]
            for w in words[1:]:
                cand = f"{cur} {w}"
                if self.measure(cand, font_size, bold=bold) <= max_width:
                    cur = cand
                else:
                    out.append(cur)
                    cur = w
            out.append(cur)
        return out

    def wrap_code_lines(
        self,
        text: str,
        *,
        max_chars: int = 95,
        max_width: Optional[float] = None,
        font_size: float = 9.5,
    ) -> List[str]:
        """Soft-wrap long code lines onto continuation lines without truncating characters."""
        cap = max(8, int(max_chars))
        wrapped: List[str] = []
        for raw_line in (text or "").splitlines() or [""]:
            rem = raw_line.replace("\t", "    ")
            if not rem:
                wrapped.append("")
                continue
            while len(rem) > cap or (max_width is not None and self.measure(rem, font_size) > max_width):
                limit = min(len(rem), cap)
                if max_width is not None:
                    while limit > 1 and self.measure(rem[:limit], font_size) > max_width:
                        limit -= 1
                cut = limit
                if limit < len(rem):
                    sp = rem.rfind(" ", max(1, limit // 2), limit + 1)
                    if sp > 0:
                        cut = sp
                wrapped.append(rem[:cut].rstrip() if cut < len(rem) and rem[cut : cut + 1] == " " else rem[:cut])
                rem = rem[cut:].lstrip(" ") if cut < len(rem) and rem[cut : cut + 1] == " " else rem[cut:]
                if not rem:
                    break
            if rem:
                wrapped.append(rem)
        return wrapped or [""]

    def encode_text(self, text: str, *, bold: bool = False) -> str:
        ttf = self.ttf_bold if bold else self.ttf_reg
        used = self.used_gids_bold if bold else self.used_gids_reg
        if ttf is not None:
            hex_parts: List[str] = []
            for ch in text:
                g = ttf.gid(ch)
                used.setdefault(g, ord(ch))
                hex_parts.append(f"{g:04X}")
            return "<" + "".join(hex_parts) + ">"
        return "(" + _pdf_escape_ascii(text) + ")"

    def draw_text(
        self, x: float, y: float, text: str, *, font_size: float = 11.5, bold: bool = False, color_hex: str = "111111", invisible: bool = False
    ) -> None:
        if not text:
            return
        fname = "/F2" if bold else "/F1"
        r, g, b = _hex_rgb(color_hex)
        encoded = self.encode_text(text, bold=bold)
        tr = "3 Tr " if invisible else "0 Tr "
        self._cur_ops().append(f"BT {r:.3f} {g:.3f} {b:.3f} rg {fname} {font_size:.2f} Tf {tr}1 0 0 1 {x:.2f} {y:.2f} Tm {encoded} Tj ET")

    def draw_rect(
        self, x: float, y: float, w: float, h: float, *, fill_hex: Optional[str] = None, stroke_hex: Optional[str] = None, line_width: float = 0.6
    ) -> None:
        ops = ["q"]
        if fill_hex:
            r, g, b = _hex_rgb(fill_hex)
            ops.append(f"{r:.3f} {g:.3f} {b:.3f} rg")
        if stroke_hex:
            r, g, b = _hex_rgb(stroke_hex)
            ops.append(f"{r:.3f} {g:.3f} {b:.3f} RG {line_width:.2f} w")
        op_cmd = "B" if (fill_hex and stroke_hex) else ("f" if fill_hex else "S")
        ops.append(f"{x:.2f} {y:.2f} {w:.2f} {h:.2f} re {op_cmd} Q")
        self._cur_ops().append(" ".join(ops))

    def register_image(self, image_path: Path) -> Optional[Tuple[str, int, int]]:
        p = Path(image_path)
        if not p.is_file() or not has_python_module("PIL"):
            return None
        key = str(p.resolve())
        if key not in self.image_cache:
            from PIL import Image  # type: ignore

            raw = p.read_bytes()
            if raw.startswith(b"\xff\xd8\xff"):
                with Image.open(p) as im:
                    w_px, h_px = im.size
                    if im.mode != "RGB":
                        buf = io.BytesIO()
                        im.convert("RGB").save(buf, format="JPEG", quality=88)
                        raw = buf.getvalue()
                hdr = f"<< /Type /XObject /Subtype /Image /Width {w_px} /Height {h_px} /ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /DCTDecode /Length {len(raw)} >>\nstream\n".encode("ascii")
                obj_id = self._alloc(hdr + raw + b"\nendstream")
            else:
                with Image.open(p) as im:
                    rgb = im.convert("RGB")
                    w_px, h_px = rgb.size
                    comp = zlib.compress(rgb.tobytes(), level=6)
                hdr = f"<< /Type /XObject /Subtype /Image /Width {w_px} /Height {h_px} /ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /FlateDecode /Length {len(comp)} >>\nstream\n".encode("ascii")
                obj_id = self._alloc(hdr + comp + b"\nendstream")
            self.image_cache[key] = (obj_id, w_px, h_px)

        obj_id, w_px, h_px = self.image_cache[key]
        if not self.page_xobjects:
            self.new_page()
        xmap = self.page_xobjects[-1]
        for nm, oid in xmap.items():
            if oid == obj_id:
                return nm, w_px, h_px
        xname = f"Im{len(xmap) + 1}"
        xmap[xname] = obj_id
        return xname, w_px, h_px

    def draw_image(self, image_path: Path, x: float, y: float, w: float, h: float) -> bool:
        reg = self.register_image(image_path)
        if not reg:
            return False
        self._cur_ops().append(f"q {w:.2f} 0 0 {h:.2f} {x:.2f} {y:.2f} cm /{reg[0]} Do Q")
        return True

    def draw_watermark(self, text: str) -> None:
        if not text:
            return
        r, g, b = _hex_rgb("E2E8F0")
        encoded = self.encode_text(text[:48], bold=True)
        self._cur_ops().append(
            f"q BT {r:.3f} {g:.3f} {b:.3f} rg /F2 42.00 Tf 0 Tr 0.707 0.707 -0.707 0.707 {self.page_w * 0.22:.2f} {self.page_h * 0.34:.2f} Tm {encoded} Tj ET Q"
        )

    def _build_ttf_font_objects(self, target_font_obj_id: int, ttf: _TTFMetrics, used_gids: Dict[int, int]) -> None:
        comp_ttf = zlib.compress(ttf.raw_bytes, level=9)
        ff_id = self._alloc(f"<< /Length {len(comp_ttf)} /Length1 {len(ttf.raw_bytes)} /Filter /FlateDecode >>\nstream\n".encode("ascii") + comp_ttf + b"\nendstream")
        scale = 1000.0 / max(1, ttf.units_per_em)
        bx0, by0, bx1, by1 = [int(round(v * scale)) for v in ttf.bbox]
        asc, desc = int(round(ttf.ascent * scale)), int(round(ttf.descent * scale))
        fd_id = self._alloc(
            f"<< /Type /FontDescriptor /FontName /{ttf.font_name} /Flags 32 /FontBBox [{bx0} {by0} {bx1} {by1}] /ItalicAngle 0 /Ascent {asc} /Descent {desc} /CapHeight {int(asc * 0.85)} /StemV 80 /FontFile2 {ff_id} 0 R >>".encode("ascii")
        )
        w_entries = " ".join(f"{gid} [{ttf.width_1000(gid)}]" for gid in sorted(used_gids.keys()))
        cid_id = self._alloc(
            f"<< /Type /Font /Subtype /CIDFontType2 /BaseFont /{ttf.font_name} /CIDSystemInfo << /Registry (Adobe) /Ordering (Identity) /Supplement 0 >> /FontDescriptor {fd_id} 0 R /DW 600 /W [{w_entries}] /CIDToGIDMap /Identity >>".encode("ascii")
        )
        pairs = sorted((gid, cp) for gid, cp in used_gids.items() if cp > 0)
        cmap_lines = [
            "/CIDInit /ProcSet findresource begin", "12 dict begin", "begincmap",
            "/CIDSystemInfo << /Registry (Adobe) /Ordering (UCS) /Supplement 0 >> def",
            "/CMapName /Adobe-Identity-UCS def", "/CMapType 2 def",
            "1 begincodespacerange", "<0000> <FFFF>", "endcodespacerange",
        ]
        for i in range(0, len(pairs), 100):
            chunk = pairs[i : i + 100]
            cmap_lines.append(f"{len(chunk)} beginbfchar")
            cmap_lines.extend(f"<{gid:04X}> <{cp:04X}>" for gid, cp in chunk)
            cmap_lines.append("endbfchar")
        cmap_lines.extend(["endcmap", "CMapName currentdict /CMap defineresource pop", "end", "end"])
        cmap_bytes = zlib.compress("\n".join(cmap_lines).encode("ascii"), level=9)
        tu_id = self._alloc(f"<< /Length {len(cmap_bytes)} /Filter /FlateDecode >>\nstream\n".encode("ascii") + cmap_bytes + b"\nendstream")
        self._set_obj(
            target_font_obj_id,
            f"<< /Type /Font /Subtype /Type0 /BaseFont /{ttf.font_name} /Encoding /Identity-H /DescendantFonts [{cid_id} 0 R] /ToUnicode {tu_id} 0 R >>".encode("ascii"),
        )

    def finalize_bytes(self, *, title: str = "KAS Document", author: str = "KAS Digitizer Studio") -> bytes:
        if not self.pages_ops:
            self.new_page()
        if self.ttf_reg is not None:
            self._build_ttf_font_objects(3, self.ttf_reg, self.used_gids_reg)
        else:
            self._set_obj(3, b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
        if self.ttf_bold is not None:
            self._build_ttf_font_objects(4, self.ttf_bold, self.used_gids_bold)
        else:
            self._set_obj(4, b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold >>")

        page_obj_ids: List[int] = []
        for idx, ops in enumerate(self.pages_ops):
            comp = zlib.compress("\n".join(ops).encode("latin-1", errors="ignore"), level=9)
            content_id = self._alloc(f"<< /Length {len(comp)} /Filter /FlateDecode >>\nstream\n".encode("ascii") + comp + b"\nendstream")
            xobjs = self.page_xobjects[idx]
            xobj_str = " /XObject << " + " ".join(f"/{k} {v} 0 R" for k, v in xobjs.items()) + " >>" if xobjs else ""
            page_obj_ids.append(
                self._alloc(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {self.page_w:.2f} {self.page_h:.2f}] /Resources << /Font << /F1 3 0 R /F2 4 0 R >>{xobj_str} >> /Contents {content_id} 0 R >>".encode("ascii"))
            )

        outline_ref = ""
        if self.bookmarks:
            outlines_root_id = self._alloc(b"")
            item_ids = [self._alloc(b"") for _ in self.bookmarks]
            for i, (b_title, pg_idx, y_pt) in enumerate(self.bookmarks):
                pg_ref = page_obj_ids[min(pg_idx, len(page_obj_ids) - 1)]
                prev_s = f" /Prev {item_ids[i - 1]} 0 R" if i > 0 else ""
                next_s = f" /Next {item_ids[i + 1]} 0 R" if i + 1 < len(self.bookmarks) else ""
                self._set_obj(item_ids[i], f"<< /Title {_utf16be_pdf_str(b_title)} /Parent {outlines_root_id} 0 R{prev_s}{next_s} /Dest [{pg_ref} 0 R /XYZ 0 {y_pt:.1f} null] >>".encode("ascii"))
            self._set_obj(outlines_root_id, f"<< /Type /Outlines /First {item_ids[0]} 0 R /Last {item_ids[-1]} 0 R /Count {len(item_ids)} >>".encode("ascii"))
            outline_ref = f" /Outlines {outlines_root_id} 0 R /PageMode /UseOutlines"

        self._set_obj(2, f"<< /Type /Pages /Kids [{' '.join(f'{pid} 0 R' for pid in page_obj_ids)}] /Count {len(page_obj_ids)} >>".encode("ascii"))
        self._set_obj(1, f"<< /Type /Catalog /Pages 2 0 R{outline_ref} >>".encode("ascii"))
        info_id = self._alloc(f"<< /Title {_utf16be_pdf_str(title)} /Author {_utf16be_pdf_str(author)} /Creator (KAS Digitizer Studio PDF Writer) >>".encode("ascii"))

        chunks: List[bytes] = [b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n"]
        offsets: List[int] = [0]
        cur_off = len(chunks[0])
        for idx, body in enumerate(self.objects, 1):
            offsets.append(cur_off)
            entry = f"{idx} 0 obj\n".encode("ascii") + body + b"\nendobj\n"
            chunks.append(entry)
            cur_off += len(entry)
        xref_lines = [f"xref\n0 {len(self.objects) + 1}\n0000000000 65535 f \n".encode("ascii"), *(f"{off:010d} 00000 n \n".encode("ascii") for off in offsets[1:])]
        trailer = f"trailer\n<< /Size {len(self.objects) + 1} /Root 1 0 R /Info {info_id} 0 R >>\nstartxref\n{cur_off}\n%%EOF\n".encode("ascii")
        return b"".join(chunks + xref_lines + [trailer])

"""Bộ xây dựng PDF Chuyên nghiệp (Thuần Python Unicode TrueType + Searchable PDF + Hybrid Backend) (`pdf_builder.py`).

Điểm nổi bật:
1. **Pure-Python PDF 1.4 Writer với nhúng TrueType Unicode (`Type0 / Identity-H + ToUnicode CMap`)**:
   - Không cần cài `reportlab`, `weasyprint` hay C-extension (chạy 100% trên Windows 11 SAC & Android).
   - Tự động tìm phông TrueType Unicode trên hệ thống (`DejaVuSerif`, `Times New Roman`, `Arial`, `NotoSerif`...)
     và nhúng đầy đủ bảng ánh xạ glyph + `ToUnicode` → hiển thị **100% tiếng Việt có dấu sắc nét**, sao chép & tìm kiếm văn bản chuẩn xác!
   - Hỗ trợ đầy đủ: Trang bìa, Phân cấp Heading 1–4 kèm **PDF Bookmarks (Outlines)**, Word-wrapping chuẩn theo độ rộng ký tự thực,
     Hộp Callout có thanh màu, Khối Code nền xám, Bảng biểu có nền tiêu đề & viền, Nhúng ảnh PNG/JPEG, Đánh số trang `Trang i / N`.
2. **Searchable PDF Builder (`build_searchable_pdf`)**:
   - Ghép ảnh trang gốc (scan/chụp) cùng lớp văn bản OCR vô hình (`3 Tr`) đúng tọa độ hình học → tạo tệp PDF vừa giữ nguyên bản gốc
     vừa tìm kiếm Ctrl+F và bôi đen copy được ngay!
3. **Hybrid Backend tùy chọn**: hỗ trợ `--engine weasyprint` hoặc `--engine libreoffice` khi có cài đặt.
"""

from __future__ import annotations

import shutil
import struct
import subprocess
import tempfile
import zlib
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from karius_academic_system.studio.core.engines import find_cli_tool, find_unicode_ttf_font, has_python_module
from karius_academic_system.studio.core.ir import (
    BlockType,
    CanonicalDocument,
    format_timestamp,
)
from karius_academic_system.studio.core.normalizer import strip_accents

# Khổ giấy A4 theo đơn vị point (72 pt = 1 inch)
A4_WIDTH_PT = 595.28
A4_HEIGHT_PT = 841.89


@dataclass
class _TTFMetrics:
    """Thông số đã giải mã từ tệp TrueType `.ttf` phục vụ nhúng PDF Type0 Identity-H."""

    font_name: str
    raw_bytes: bytes
    units_per_em: int
    bbox: Tuple[int, int, int, int]
    ascent: int
    descent: int
    cmap: Dict[int, int]  # unicode_codepoint -> glyph_id
    widths: List[int]     # glyph_id -> advance width (in units_per_em)

    def gid(self, ch: str) -> int:
        return self.cmap.get(ord(ch), 0)

    def width_1000(self, gid: int) -> int:
        raw_w = self.widths[gid] if 0 <= gid < len(self.widths) else (self.widths[0] if self.widths else self.units_per_em // 2)
        return int(round((raw_w * 1000.0) / max(1, self.units_per_em)))

    def measure_pt(self, text: str, font_size: float) -> float:
        total_1000 = sum(self.width_1000(self.gid(ch)) for ch in text)
        return (total_1000 * font_size) / 1000.0


def _parse_ttf(ttf_path: Path) -> Optional[_TTFMetrics]:
    """Đọc các bảng `head`, `hhea`, `maxp`, `hmtx`, `cmap` của tệp `.ttf` bằng `struct` thuần Python."""
    try:
        data = ttf_path.read_bytes()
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

        for req in ("head", "hhea", "maxp", "hmtx", "cmap"):
            if req not in tables:
                return None

        head_off, _ = tables["head"]
        units_per_em = struct.unpack(">H", data[head_off + 18 : head_off + 20])[0]
        xmin, ymin, xmax, ymax = struct.unpack(">hhhh", data[head_off + 36 : head_off + 44])

        hhea_off, _ = tables["hhea"]
        ascent, descent = struct.unpack(">hh", data[hhea_off + 4 : hhea_off + 8])
        num_hmetrics = struct.unpack(">H", data[hhea_off + 34 : hhea_off + 36])[0]

        maxp_off, _ = tables["maxp"]
        num_glyphs = struct.unpack(">H", data[maxp_off + 4 : maxp_off + 6])[0]

        hmtx_off, _ = tables["hmtx"]
        widths: List[int] = []
        last_adv = units_per_em // 2
        for g in range(num_glyphs):
            if g < num_hmetrics:
                adv = struct.unpack(">H", data[hmtx_off + g * 4 : hmtx_off + g * 4 + 2])[0]
                last_adv = adv
                widths.append(adv)
            else:
                widths.append(last_adv)

        # Đọc bảng cmap (ưu tiên Windows Unicode Format 12 hoặc Format 4)
        cmap_off, _ = tables["cmap"]
        num_sub = struct.unpack(">H", data[cmap_off + 2 : cmap_off + 4])[0]
        subtables: List[Tuple[int, int, int]] = []
        for i in range(num_sub):
            so = cmap_off + 4 + i * 8
            pid, eid, rel_off = struct.unpack(">HHI", data[so : so + 8])
            subtables.append((pid, eid, cmap_off + rel_off))

        chosen_off = None
        for target in ((3, 10), (0, 4), (3, 1), (0, 3)):
            for pid, eid, abs_o in subtables:
                if (pid, eid) == target:
                    chosen_off = abs_o
                    break
            if chosen_off is not None:
                break
        if chosen_off is None and subtables:
            chosen_off = subtables[0][2]
        if chosen_off is None:
            return None

        fmt = struct.unpack(">H", data[chosen_off : chosen_off + 2])[0]
        cmap: Dict[int, int] = {}
        if fmt == 12:
            n_groups = struct.unpack(">I", data[chosen_off + 12 : chosen_off + 16])[0]
            pos = chosen_off + 16
            for _ in range(n_groups):
                start_c, end_c, start_g = struct.unpack(">III", data[pos : pos + 12])
                pos += 12
                if start_c > 0xFFFF:
                    continue
                lim = min(end_c, 0xFFFF)
                for cp in range(start_c, lim + 1):
                    cmap[cp] = start_g + (cp - start_c)
        elif fmt == 4:
            seg_count_x2 = struct.unpack(">H", data[chosen_off + 6 : chosen_off + 8])[0]
            seg_count = seg_count_x2 // 2
            end_off = chosen_off + 14
            start_off = end_off + seg_count_x2 + 2
            delta_off = start_off + seg_count_x2
            range_off = delta_off + seg_count_x2
            for i in range(seg_count):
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

        if not cmap:
            return None

        clean_name = "".join(ch for ch in ttf_path.stem if ch.isalnum()) or "KASUnicodeFont"
        return _TTFMetrics(
            font_name=clean_name,
            raw_bytes=data,
            units_per_em=units_per_em,
            bbox=(xmin, ymin, xmax, ymax),
            ascent=ascent,
            descent=descent,
            cmap=cmap,
            widths=widths,
        )
    except Exception:
        return None


def _pdf_escape_ascii(text: str) -> str:
    s = (
        (text or "")
        .replace("\u00b7", "-")
        .replace("\u2022", "*")
        .replace("\u2013", "-")
        .replace("\u2014", "--")
        .replace("\u201c", '"')
        .replace("\u201d", '"')
        .replace("\u2018", "'")
        .replace("\u2019", "'")
        .replace("\u2026", "...")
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
    """Trình dựng tệp PDF 1.4 thuần Python hỗ trợ Unicode TrueType, hình ảnh và PDF Bookmarks."""

    def __init__(self, *, page_w: float = A4_WIDTH_PT, page_h: float = A4_HEIGHT_PT) -> None:
        self.page_w = page_w
        self.page_h = page_h
        self.objects: List[bytes] = []

        # Tải phông Unicode TrueType (Regular + Bold)
        reg_p = find_unicode_ttf_font(bold=False, serif=True)
        bold_p = find_unicode_ttf_font(bold=True, serif=True) or reg_p
        self.ttf_reg = _parse_ttf(reg_p) if reg_p else None
        self.ttf_bold = _parse_ttf(bold_p) if bold_p else self.ttf_reg
        self.unicode_enabled = self.ttf_reg is not None

        self.used_gids_reg: Dict[int, int] = {0: 0x0020}
        self.used_gids_bold: Dict[int, int] = {0: 0x0020}

        self.pages_ops: List[List[str]] = []
        self.page_xobjects: List[Dict[str, int]] = []
        self.image_cache: Dict[str, Tuple[int, int, int]] = {}  # path -> (obj_id, w_px, h_px)
        self.bookmarks: List[Tuple[str, int, float]] = []  # (title, page_index, y_pt)

        # Đặt chỗ trước cho Catalog (1), Pages (2), Font Regular (3), Font Bold (4)
        self._alloc(b"")  # 1: Catalog
        self._alloc(b"")  # 2: Pages
        self._alloc(b"")  # 3: F1 Regular
        self._alloc(b"")  # 4: F2 Bold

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
        if ttf is not None:
            return ttf.measure_pt(text, font_size)
        return len(text) * font_size * 0.52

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
        self,
        x: float,
        y: float,
        text: str,
        *,
        font_size: float = 11.5,
        bold: bool = False,
        color_hex: str = "111111",
        invisible: bool = False,
    ) -> None:
        if not text:
            return
        fname = "/F2" if bold else "/F1"
        r, g, b = _hex_rgb(color_hex)
        encoded = self.encode_text(text, bold=bold)
        tr = "3 Tr " if invisible else "0 Tr "
        self._cur_ops().append(f"BT {r:.3f} {g:.3f} {b:.3f} rg {fname} {font_size:.2f} Tf {tr}1 0 0 1 {x:.2f} {y:.2f} Tm {encoded} Tj ET")

    def draw_rect(
        self,
        x: float,
        y: float,
        w: float,
        h: float,
        *,
        fill_hex: Optional[str] = None,
        stroke_hex: Optional[str] = None,
        line_width: float = 0.6,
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
        if not p.is_file():
            return None
        key = str(p.resolve())
        if key not in self.image_cache:
            raw = p.read_bytes()
            is_jpeg = raw.startswith(b"\xff\xd8\xff")
            w_px, h_px = 0, 0
            if is_jpeg and has_python_module("PIL"):
                from PIL import Image  # type: ignore

                with Image.open(p) as im:
                    w_px, h_px = im.size
                    if im.mode != "RGB":
                        # Chuyển CMYK/Grayscale sang RGB chuẩn JPEG
                        import io

                        buf = io.BytesIO()
                        im.convert("RGB").save(buf, format="JPEG", quality=88)
                        raw = buf.getvalue()
                header = (
                    f"<< /Type /XObject /Subtype /Image /Width {w_px} /Height {h_px} "
                    f"/ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /DCTDecode /Length {len(raw)} >>\nstream\n"
                ).encode("ascii")
                obj_id = self._alloc(header + raw + b"\nendstream")
            elif has_python_module("PIL"):
                from PIL import Image  # type: ignore

                with Image.open(p) as im:
                    rgb = im.convert("RGB")
                    w_px, h_px = rgb.size
                    comp = zlib.compress(rgb.tobytes(), level=6)
                header = (
                    f"<< /Type /XObject /Subtype /Image /Width {w_px} /Height {h_px} "
                    f"/ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /FlateDecode /Length {len(comp)} >>\nstream\n"
                ).encode("ascii")
                obj_id = self._alloc(header + comp + b"\nendstream")
            else:
                return None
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
        xname, _, _ = reg
        self._cur_ops().append(f"q {w:.2f} 0 0 {h:.2f} {x:.2f} {y:.2f} cm /{xname} Do Q")
        return True

    def draw_watermark(self, text: str) -> None:
        """Vẽ watermark chéo 45 độ màu nhạt ở giữa trang hiện tại."""
        if not text:
            return
        r, g, b = _hex_rgb("E2E8F0")
        encoded = self.encode_text(text[:48], bold=True)
        cx = self.page_w * 0.22
        cy = self.page_h * 0.34
        self._cur_ops().append(
            f"q BT {r:.3f} {g:.3f} {b:.3f} rg /F2 42.00 Tf 0 Tr 0.707 0.707 -0.707 0.707 {cx:.2f} {cy:.2f} Tm {encoded} Tj ET Q"
        )

    def _build_ttf_font_objects(self, target_font_obj_id: int, ttf: _TTFMetrics, used_gids: Dict[int, int]) -> None:
        comp_ttf = zlib.compress(ttf.raw_bytes, level=9)
        ff_id = self._alloc(
            f"<< /Length {len(comp_ttf)} /Length1 {len(ttf.raw_bytes)} /Filter /FlateDecode >>\nstream\n".encode("ascii")
            + comp_ttf
            + b"\nendstream"
        )
        scale = 1000.0 / max(1, ttf.units_per_em)
        bx0, by0, bx1, by1 = [int(round(v * scale)) for v in ttf.bbox]
        asc = int(round(ttf.ascent * scale))
        desc = int(round(ttf.descent * scale))
        fd_id = self._alloc(
            (
                f"<< /Type /FontDescriptor /FontName /{ttf.font_name} /Flags 32 "
                f"/FontBBox [{bx0} {by0} {bx1} {by1}] /ItalicAngle 0 /Ascent {asc} /Descent {desc} "
                f"/CapHeight {int(asc * 0.85)} /StemV 80 /FontFile2 {ff_id} 0 R >>"
            ).encode("ascii")
        )

        # Mảng độ rộng /W theo GID đã sử dụng
        w_entries = " ".join(f"{gid} [{ttf.width_1000(gid)}]" for gid in sorted(used_gids.keys()))
        cid_id = self._alloc(
            (
                f"<< /Type /Font /Subtype /CIDFontType2 /BaseFont /{ttf.font_name} "
                f"/CIDSystemInfo << /Registry (Adobe) /Ordering (Identity) /Supplement 0 >> "
                f"/FontDescriptor {fd_id} 0 R /DW 600 /W [{w_entries}] /CIDToGIDMap /Identity >>"
            ).encode("ascii")
        )

        # ToUnicode CMap giúp Ctrl+F và Copy tiếng Việt chính xác 100%
        pairs = sorted((gid, cp) for gid, cp in used_gids.items() if cp > 0)
        cmap_lines = [
            "/CIDInit /ProcSet findresource begin",
            "12 dict begin",
            "begincmap",
            "/CIDSystemInfo << /Registry (Adobe) /Ordering (UCS) /Supplement 0 >> def",
            "/CMapName /Adobe-Identity-UCS def",
            "/CMapType 2 def",
            "1 begincodespacerange",
            "<0000> <FFFF>",
            "endcodespacerange",
        ]
        for i in range(0, len(pairs), 100):
            chunk = pairs[i : i + 100]
            cmap_lines.append(f"{len(chunk)} beginbfchar")
            for gid, cp in chunk:
                cmap_lines.append(f"<{gid:04X}> <{cp:04X}>")
            cmap_lines.append("endbfchar")
        cmap_lines.extend(["endcmap", "CMapName currentdict /CMap defineresource pop", "end", "end"])
        cmap_bytes = zlib.compress("\n".join(cmap_lines).encode("ascii"), level=9)
        tu_id = self._alloc(
            f"<< /Length {len(cmap_bytes)} /Filter /FlateDecode >>\nstream\n".encode("ascii") + cmap_bytes + b"\nendstream"
        )

        self._set_obj(
            target_font_obj_id,
            (
                f"<< /Type /Font /Subtype /Type0 /BaseFont /{ttf.font_name} /Encoding /Identity-H "
                f"/DescendantFonts [{cid_id} 0 R] /ToUnicode {tu_id} 0 R >>"
            ).encode("ascii"),
        )

    def finalize_bytes(self, *, title: str = "KAS Document", author: str = "KAS Digitizer Studio") -> bytes:
        if not self.pages_ops:
            self.new_page()

        # Hoàn thiện phông chữ (Type0 Unicode TTF hoặc dự phòng Type1 Helvetica)
        if self.ttf_reg is not None:
            self._build_ttf_font_objects(3, self.ttf_reg, self.used_gids_reg)
        else:
            self._set_obj(3, b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")

        if self.ttf_bold is not None:
            self._build_ttf_font_objects(4, self.ttf_bold, self.used_gids_bold)
        else:
            self._set_obj(4, b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold >>")

        # Tạo các đối tượng Page và Content Stream
        page_obj_ids: List[int] = []
        for idx, ops in enumerate(self.pages_ops):
            raw_stream = "\n".join(ops).encode("latin-1", errors="ignore")
            comp = zlib.compress(raw_stream, level=9)
            content_id = self._alloc(
                f"<< /Length {len(comp)} /Filter /FlateDecode >>\nstream\n".encode("ascii") + comp + b"\nendstream"
            )
            xobjs = self.page_xobjects[idx]
            xobj_str = " /XObject << " + " ".join(f"/{k} {v} 0 R" for k, v in xobjs.items()) + " >>" if xobjs else ""
            res_dict = f"<< /Font << /F1 3 0 R /F2 4 0 R >>{xobj_str} >>"
            page_id = self._alloc(
                (
                    f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {self.page_w:.2f} {self.page_h:.2f}] "
                    f"/Resources {res_dict} /Contents {content_id} 0 R >>"
                ).encode("ascii")
            )
            page_obj_ids.append(page_id)

        # Tạo Outlines (Bookmarks) nếu có tiêu đề
        outline_ref = ""
        if self.bookmarks:
            outlines_root_id = self._alloc(b"")
            item_ids = [self._alloc(b"") for _ in self.bookmarks]
            for i, (b_title, pg_idx, y_pt) in enumerate(self.bookmarks):
                pg_ref = page_obj_ids[min(pg_idx, len(page_obj_ids) - 1)]
                prev_s = f" /Prev {item_ids[i - 1]} 0 R" if i > 0 else ""
                next_s = f" /Next {item_ids[i + 1]} 0 R" if i + 1 < len(item_ids) else ""
                self._set_obj(
                    item_ids[i],
                    (
                        f"<< /Title {_utf16be_pdf_str(b_title)} /Parent {outlines_root_id} 0 R"
                        f"{prev_s}{next_s} /Dest [{pg_ref} 0 R /XYZ 0 {y_pt:.1f} null] >>"
                    ).encode("ascii"),
                )
            self._set_obj(
                outlines_root_id,
                f"<< /Type /Outlines /First {item_ids[0]} 0 R /Last {item_ids[-1]} 0 R /Count {len(item_ids)} >>".encode("ascii"),
            )
            outline_ref = f" /Outlines {outlines_root_id} 0 R /PageMode /UseOutlines"

        kids = " ".join(f"{pid} 0 R" for pid in page_obj_ids)
        self._set_obj(2, f"<< /Type /Pages /Kids [{kids}] /Count {len(page_obj_ids)} >>".encode("ascii"))
        self._set_obj(1, f"<< /Type /Catalog /Pages 2 0 R{outline_ref} >>".encode("ascii"))

        info_id = self._alloc(
            f"<< /Title {_utf16be_pdf_str(title)} /Author {_utf16be_pdf_str(author)} /Creator (KAS Digitizer Studio PDF Writer) >>".encode("ascii")
        )

        # Kết xuất tệp PDF 1.4 chuẩn kèm bảng xref chính xác từng byte
        chunks: List[bytes] = [b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n"]
        offsets: List[int] = [0]
        cur_off = len(chunks[0])
        for idx, body in enumerate(self.objects, 1):
            offsets.append(cur_off)
            entry = f"{idx} 0 obj\n".encode("ascii") + body + b"\nendobj\n"
            chunks.append(entry)
            cur_off += len(entry)

        xref_off = cur_off
        xref_lines = [f"xref\n0 {len(self.objects) + 1}\n0000000000 65535 f \n".encode("ascii")]
        for off in offsets[1:]:
            xref_lines.append(f"{off:010d} 00000 n \n".encode("ascii"))
        trailer = (
            f"trailer\n<< /Size {len(self.objects) + 1} /Root 1 0 R /Info {info_id} 0 R >>\n"
            f"startxref\n{xref_off}\n%%EOF\n"
        ).encode("ascii")
        return b"".join(chunks + xref_lines + [trailer])


def build_pdf(
    doc: CanonicalDocument,
    output_path: Path,
    *,
    engine: str = "auto",  # auto | pure | weasyprint | libreoffice
    include_cover: bool = True,
    include_toc: bool = True,
    header_text: str = "",
    footer_text: str = "",
    watermark: str = "",
    citations: Optional[Sequence[str]] = None,
) -> Path:
    """Xây dựng tệp PDF chất lượng cao từ `CanonicalDocument` (hỗ trợ đầy đủ dấu tiếng Việt Unicode)."""
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    if engine == "weasyprint" and has_python_module("weasyprint"):
        from weasyprint import HTML  # type: ignore

        from karius_academic_system.studio.builders.markup_builder import build_html

        tmp_dir = Path(tempfile.mkdtemp(prefix="kas_wp_"))
        try:
            html_p = build_html(doc, tmp_dir / "doc.html", embed_images=True)
            HTML(filename=str(html_p)).write_pdf(str(out))
            return out
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)

    if engine == "libreoffice" and find_cli_tool("libreoffice"):
        from karius_academic_system.studio.builders.docx_builder import build_docx

        tmp_dir = Path(tempfile.mkdtemp(prefix="kas_lo_"))
        try:
            dx = build_docx(
                doc,
                tmp_dir / "doc.docx",
                include_cover=include_cover,
                include_toc=include_toc,
                header_text=header_text,
                footer_text=footer_text,
                watermark=watermark,
                citations=citations,
            )
            lo = find_cli_tool("libreoffice") or "libreoffice"
            subprocess.run([lo, "--headless", "--convert-to", "pdf", "--outdir", str(tmp_dir), str(dx)], capture_output=True, timeout=120)
            cand = tmp_dir / "doc.pdf"
            if cand.is_file():
                out.write_bytes(cand.read_bytes())
                return out
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)

    # Mặc định: Pure-Python Unicode TrueType PDF Writer (chạy mọi nơi 100%)
    writer = _PurePDFWriter(page_w=A4_WIDTH_PT, page_h=A4_HEIGHT_PT)
    margin_l = 72.0  # ~2.54 cm
    margin_r = 56.7  # ~2.0 cm
    margin_t = 68.0
    margin_b = 64.0
    content_w = A4_WIDTH_PT - margin_l - margin_r

    cur_page = writer.new_page()
    y = A4_HEIGHT_PT - margin_t

    def next_page() -> None:
        nonlocal cur_page, y
        cur_page = writer.new_page()
        y = A4_HEIGHT_PT - margin_t

    def ensure_space(needed_pt: float) -> None:
        if y - needed_pt < margin_b:
            next_page()

    # 1. Trang bìa
    if include_cover:
        writer.draw_rect(margin_l, A4_HEIGHT_PT - 48, content_w, 6, fill_hex="0F243E")
        cy = A4_HEIGHT_PT - 180.0
        if doc.metadata.organization:
            ow = writer.measure(doc.metadata.organization.upper(), 11.5, bold=True)
            writer.draw_text(margin_l + max(0.0, (content_w - ow) / 2.0), cy, doc.metadata.organization.upper(), font_size=11.5, bold=True, color_hex="17365D")
            cy -= 36.0
        title_lines = writer.wrap_text(doc.metadata.title, content_w - 20, 22.0, bold=True)
        for tl in title_lines:
            tw = writer.measure(tl, 22.0, bold=True)
            writer.draw_text(margin_l + max(0.0, (content_w - tw) / 2.0), cy, tl, font_size=22.0, bold=True, color_hex="0F243E")
            cy -= 30.0
        if doc.metadata.subtitle:
            cy -= 8.0
            for sl in writer.wrap_text(doc.metadata.subtitle, content_w - 40, 13.0):
                sw = writer.measure(sl, 13.0)
                writer.draw_text(margin_l + max(0.0, (content_w - sw) / 2.0), cy, sl, font_size=13.0, color_hex="334155")
                cy -= 20.0
        if doc.metadata.authors:
            cy -= 24.0
            au = ", ".join(doc.metadata.authors)
            aw = writer.measure(au, 12.0, bold=True)
            writer.draw_text(margin_l + max(0.0, (content_w - aw) / 2.0), cy, au, font_size=12.0, bold=True, color_hex="1E293B")
        footer_cov = " · ".join(x for x in (doc.metadata.publisher, doc.metadata.date, "KAS Digitizer Studio") if x)
        fw = writer.measure(footer_cov, 10.0)
        writer.draw_text(margin_l + max(0.0, (content_w - fw) / 2.0), 90.0, footer_cov, font_size=10.0, color_hex="64748B")
        next_page()

    # 2. Mục lục tóm tắt
    toc = doc.toc_entries()
    if include_toc and len(toc) >= 2:
        writer.draw_text(margin_l, y, "MỤC LỤC", font_size=16.0, bold=True, color_hex="0F243E")
        y -= 26.0
        for ent in toc:
            ensure_space(18.0)
            indent = (int(ent["level"]) - 1) * 16.0
            is_h1 = int(ent["level"]) == 1
            for ln in writer.wrap_text(ent["title"], content_w - indent - 20, 11.0, bold=is_h1):
                ensure_space(16.0)
                writer.draw_text(margin_l + indent, y, ln, font_size=11.0, bold=is_h1, color_hex="0F243E" if is_h1 else "334155")
                y -= 16.0
        next_page()

    # 3. Thân nội dung
    for blk in doc.blocks:
        bt = blk.block_type
        txt = blk.plain_text().strip()

        if bt == BlockType.PAGE_BREAK:
            next_page()
            continue

        if bt in BlockType.HEADING_TYPES:
            lvl = int(bt.split("_")[1])
            fs = {1: 16.0, 2: 13.5, 3: 12.0, 4: 11.5}[lvl]
            col = {1: "0F243E", 2: "17365D", 3: "1F497D", 4: "334155"}[lvl]
            lines = writer.wrap_text(txt, content_w, fs, bold=True)
            ensure_space(len(lines) * (fs + 5.0) + 18.0)
            y -= 8.0 if lvl > 1 else 12.0
            writer.bookmarks.append((txt[:100], cur_page, y + fs))
            for ln in lines:
                writer.draw_text(margin_l, y, ln, font_size=fs, bold=True, color_hex=col)
                y -= fs + 5.0
            y -= 4.0
            continue

        if bt == BlockType.CALLOUT:
            lines = writer.wrap_text(f"{(blk.callout_kind or 'NOTE').upper()}: {blk.text}", content_w - 22.0, 10.5)
            box_h = len(lines) * 15.0 + 14.0
            ensure_space(box_h + 8.0)
            writer.draw_rect(margin_l, y - box_h + 10.0, content_w, box_h, fill_hex="F0F9FF")
            writer.draw_rect(margin_l, y - box_h + 10.0, 4.0, box_h, fill_hex="0284C7")
            ty = y - 2.0
            for ln in lines:
                writer.draw_text(margin_l + 12.0, ty, ln, font_size=10.5, color_hex="0C4A6E")
                ty -= 15.0
            y -= box_h + 8.0
            continue

        if bt == BlockType.CODE:
            code_lines = (blk.text or "").splitlines() or [""]
            box_h = len(code_lines) * 13.0 + 12.0
            ensure_space(min(box_h + 8.0, 220.0))
            writer.draw_rect(margin_l, y - min(box_h, y - margin_b) + 8.0, content_w, min(box_h, y - margin_b), fill_hex="F1F5F9", stroke_hex="CBD5E1")
            for cl in code_lines:
                ensure_space(14.0)
                writer.draw_text(margin_l + 8.0, y - 2.0, cl[:95], font_size=9.5, color_hex="1E293B")
                y -= 13.0
            y -= 10.0
            continue

        if bt == BlockType.EQUATION:
            lines = writer.wrap_text(blk.text, content_w - 24.0, 11.5)
            box_h = len(lines) * 16.0 + 12.0
            ensure_space(box_h + 8.0)
            writer.draw_rect(margin_l, y - box_h + 8.0, content_w, box_h, fill_hex="FAFAFA", stroke_hex="CBD5E1")
            ty = y - 4.0
            for ln in lines:
                lw = writer.measure(ln, 11.5)
                writer.draw_text(margin_l + max(8.0, (content_w - lw) / 2.0), ty, ln, font_size=11.5, color_hex="0F243E")
                ty -= 16.0
            y -= box_h + 8.0
            continue

        if bt == BlockType.TABLE and blk.table_data and blk.table_data.rows:
            rows = blk.table_data.rows
            max_c = max(len(r) for r in rows)
            if max_c > 0:
                cw = content_w / float(max_c)
                for r_i, row in enumerate(rows):
                    is_hdr = r_i == 0 and blk.table_data.has_header
                    wrapped_cells = [writer.wrap_text(row[c] if c < len(row) else "", cw - 10.0, 9.5, bold=is_hdr) for c in range(max_c)]
                    max_l = max(1, max(len(wc) for wc in wrapped_cells))
                    row_h = max_l * 13.0 + 8.0
                    ensure_space(row_h + 4.0)
                    bg = "17365D" if is_hdr else ("F8FAFC" if r_i % 2 == 0 else "FFFFFF")
                    fg = "FFFFFF" if is_hdr else "111111"
                    for c_i in range(max_c):
                        cx = margin_l + c_i * cw
                        writer.draw_rect(cx, y - row_h + 10.0, cw, row_h, fill_hex=bg, stroke_hex="CBD5E1")
                        cy_cell = y - 1.0
                        for ln in wrapped_cells[c_i]:
                            writer.draw_text(cx + 5.0, cy_cell, ln, font_size=9.5, bold=is_hdr, color_hex=fg)
                            cy_cell -= 13.0
                    y -= row_h
                y -= 8.0
                if blk.table_data.caption:
                    ensure_space(16.0)
                    writer.draw_text(margin_l, y, blk.table_data.caption, font_size=9.5, color_hex="475569")
                    y -= 16.0
            continue

        if bt == BlockType.MEDIA and blk.media_asset:
            img_p = Path(blk.media_asset.image_path)
            reg = writer.register_image(img_p)
            if reg:
                _, w_px, h_px = reg
                aspect = (h_px / float(w_px)) if w_px > 0 else 0.65
                draw_w = min(content_w, 380.0)
                draw_h = min(280.0, draw_w * aspect)
                draw_w = draw_h / aspect if aspect > 0 else draw_w
                ensure_space(draw_h + 28.0)
                ix = margin_l + (content_w - draw_w) / 2.0
                writer.draw_image(img_p, ix, y - draw_h + 10.0, draw_w, draw_h)
                y -= draw_h + 6.0
                if blk.media_asset.caption:
                    cap_w = writer.measure(blk.media_asset.caption, 9.5)
                    writer.draw_text(margin_l + max(0.0, (content_w - cap_w) / 2.0), y, blk.media_asset.caption, font_size=9.5, color_hex="475569")
                    y -= 16.0
            continue

        if bt == BlockType.TRANSCRIPT_TURN:
            ts = f"[{format_timestamp(blk.timestamp_start)}] " if blk.timestamp_start is not None else ""
            spk = f"{blk.speaker}: " if blk.speaker else ""
            full_t = f"{ts}{spk}{blk.text}"
            for ln in writer.wrap_text(full_t, content_w, 11.0):
                ensure_space(16.0)
                writer.draw_text(margin_l, y, ln, font_size=11.0, color_hex="1E293B")
                y -= 16.0
            y -= 4.0
            continue

        if bt == BlockType.DIVIDER:
            ensure_space(16.0)
            writer.draw_rect(margin_l + content_w * 0.25, y, content_w * 0.5, 0.8, fill_hex="94A3B8")
            y -= 14.0
            continue

        # Đoạn văn / Danh sách / Trích dẫn / Chú thích
        indent_x = 18.0 if bt in {BlockType.LIST_ITEM, BlockType.NUMBERED_ITEM, BlockType.BLOCKQUOTE} else 0.0
        prefix = "• " if bt == BlockType.LIST_ITEM and not txt.startswith(("•", "-")) else ""
        fs = 9.5 if bt == BlockType.FOOTNOTE else 11.5
        col = "475569" if bt in {BlockType.FOOTNOTE, BlockType.BLOCKQUOTE} else "111111"
        for ln in writer.wrap_text(f"{prefix}{txt}", content_w - indent_x, fs, bold=blk.bold):
            ensure_space(fs + 5.5)
            writer.draw_text(margin_l + indent_x, y, ln, font_size=fs, bold=blk.bold, color_hex=col)
            y -= fs + 5.5
        y -= 4.0

    # 4. Phần Tài liệu tham khảo (Bibliography) nếu có trích dẫn
    eff_cits = list(citations or [])
    if not eff_cits:
        extra_cits = doc.metadata.extra.get("citations")
        if isinstance(extra_cits, list):
            eff_cits = [str(c).strip() for c in extra_cits if str(c).strip()]
    if eff_cits:
        ensure_space(48.0)
        y -= 12.0
        writer.bookmarks.append(("Tài liệu tham khảo", cur_page, y + 15.0))
        writer.draw_text(margin_l, y, "TÀI LIỆU THAM KHẢO", font_size=15.0, bold=True, color_hex="0F243E")
        y -= 24.0
        for c_idx, cit in enumerate(eff_cits, 1):
            wrapped = writer.wrap_text(f"[{c_idx}] {cit}", content_w - 14.0, 10.0)
            for l_i, ln in enumerate(wrapped):
                ensure_space(15.0)
                writer.draw_text(margin_l + (14.0 if l_i > 0 else 0.0), y, ln, font_size=10.0, color_hex="1E293B")
                y -= 14.5
            y -= 3.5

    # 5. Watermark chéo mờ + Tiêu đề chạy & Đánh số trang động
    total_pages = len(writer.pages_ops)
    start_hdr = 1 if include_cover and total_pages > 1 else 0
    eff_header = (header_text or doc.metadata.title)[:75]
    for idx in range(total_pages):
        ops = writer.pages_ops[idx]
        saved_pages = writer.pages_ops
        writer.pages_ops = [ops]
        if watermark:
            # Chèn watermark xuống dưới cùng lớp nội dung để không che chữ
            before_n = len(ops)
            writer.draw_watermark(watermark)
            wm_ops = ops[before_n:]
            del ops[before_n:]
            ops[:0] = wm_ops
        if idx >= start_hdr:
            writer.draw_text(margin_l, A4_HEIGHT_PT - 34.0, eff_header, font_size=8.5, color_hex="64748B")
            if footer_text:
                pg_lbl = footer_text.replace("{page}", str(idx + 1)).replace("{total}", str(total_pages))
            else:
                pg_lbl = f"Trang {idx + 1} / {total_pages}"
            pw = writer.measure(pg_lbl, 9.0)
            writer.draw_text((A4_WIDTH_PT - pw) / 2.0, 28.0, pg_lbl, font_size=9.0, color_hex="64748B")
        writer.pages_ops = saved_pages

    out.write_bytes(writer.finalize_bytes(title=doc.metadata.title, author=", ".join(doc.metadata.authors) or "KAS"))
    return out


def build_searchable_pdf(
    pages: Sequence[Tuple[Path, Sequence[Any]]],
    output_path: Path,
    *,
    title: str = "KAS Searchable PDF",
) -> Path:
    """Tạo Searchable PDF thuần Python: ghép ảnh trang gốc + lớp văn bản OCR vô hình (`3 Tr`) chuẩn tọa độ.

    `pages`: danh sách `(image_path, ocr_boxes)` trong đó mỗi phần tử `box` có `.text`, `.left`, `.top`, `.width`, `.height`.
    """
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    writer = _PurePDFWriter(page_w=A4_WIDTH_PT, page_h=A4_HEIGHT_PT)

    for img_p, boxes in pages:
        p = Path(img_p)
        if not p.is_file():
            continue
        writer.new_page()
        reg = writer.register_image(p)
        if not reg:
            continue
        _, w_px, h_px = reg
        # Co giãn ảnh khít khổ A4 giữ đúng tỷ lệ
        sx = A4_WIDTH_PT / float(max(1, w_px))
        sy = A4_HEIGHT_PT / float(max(1, h_px))
        scale = min(sx, sy)
        draw_w = w_px * scale
        draw_h = h_px * scale
        off_x = (A4_WIDTH_PT - draw_w) / 2.0
        off_y = (A4_HEIGHT_PT - draw_h) / 2.0
        writer.draw_image(p, off_x, off_y, draw_w, draw_h)

        # Phủ lớp văn bản vô hình (Rendering Mode 3 = invisible) đúng tọa độ từ OCR
        for bx in boxes:
            txt = str(getattr(bx, "text", "") or "").strip()
            if not txt:
                continue
            bx_l = float(getattr(bx, "left", 0))
            bx_t = float(getattr(bx, "top", 0))
            bx_h = max(6.0, float(getattr(bx, "height", 14)))
            pdf_x = off_x + bx_l * scale
            pdf_y = off_y + draw_h - (bx_t + bx_h) * scale
            fs = max(5.0, min(42.0, bx_h * scale * 0.85))
            writer.draw_text(pdf_x, pdf_y, txt, font_size=fs, invisible=True)

    out.write_bytes(writer.finalize_bytes(title=title))
    return out


def verify_pdf(pdf_path: Path) -> Dict[str, Any]:
    """Kiểm định tính toàn vẹn cấu trúc tệp `.pdf` (header, xref, EOF, số trang, phông Unicode)."""
    p = Path(pdf_path)
    if not p.is_file():
        return {"ok": False, "error": f"Không tồn tại tệp: {p}"}
    raw = p.read_bytes()
    has_header = raw.startswith(b"%PDF-")
    has_eof = b"%%EOF" in raw[-128:]
    has_xref = b"xref" in raw
    page_count = raw.count(b"/Type /Page ") + raw.count(b"/Type /Page\n")
    has_unicode = b"/Identity-H" in raw and b"/ToUnicode" in raw
    has_outlines = b"/Type /Outlines" in raw
    return {
        "ok": bool(has_header and has_eof and has_xref and page_count >= 1),
        "size_bytes": len(raw),
        "pages": page_count,
        "has_unicode_font": has_unicode,
        "has_bookmarks": has_outlines,
    }

"""Ebook & Legacy Document Readers (EPUB, OPF, MOBI, FB2, DjVu, RTF) — L2 Pure Python."""

from __future__ import annotations

import re
import shutil
import struct
import subprocess
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Tuple

from karius_academic_system.media.readers.text import (
    MAX_CACHED_TEXT_CHARS,
    _clean_whitespace,
    _err,
    _HTMLTextExtractor,
    _normalize_extracted_text,
    _res,
    _xml_local_name,
    compute_text_stats,
    decode_bytes_smart,
)

MAX_READER_ZIP_ENTRY_BYTES = 32 * 1024 * 1024

_RTF_SKIP_DESTS = frozenset({
    "fonttbl", "colortbl", "stylesheet", "info", "pict", "object",
    "header", "footer", "fldinst", "themedata", "colorschememapping",
})


def _read_zip_entry_bounded(zf: zipfile.ZipFile, name: str, max_bytes: int = MAX_READER_ZIP_ENTRY_BYTES) -> bytes:
    info = zf.getinfo(name)
    if info.file_size > max_bytes:
        raise ValueError(f"ZIP entry `{name}` exceeds max allowed size ({max_bytes} bytes).")
    with zf.open(info, "r") as fh:
        data = fh.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise ValueError(f"ZIP entry `{name}` payload exceeds max allowed size ({max_bytes} bytes).")
    return data


def _parse_opf_xml(xml_bytes: bytes) -> Tuple[Dict[str, Any], Dict[str, str], List[str]]:
    meta: Dict[str, Any] = {}
    manifest: Dict[str, str] = {}
    spine: List[str] = []
    subjects: List[str] = []
    for el in ET.fromstring(xml_bytes).iter():
        ln, txt = _xml_local_name(el.tag).lower(), _clean_whitespace(el.text or "")
        if ln in {"title", "language", "publisher", "date"} and txt:
            meta.setdefault(ln, txt)
        elif ln == "creator" and txt:
            meta["author"] = f"{meta['author']}, {txt}" if meta.get("author") else txt
        elif ln == "description" and txt and "description" not in meta:
            ext = _HTMLTextExtractor()
            ext.feed(txt)
            meta["description"] = ext.get_text()[:600]
        elif ln == "identifier" and txt:
            if "isbn" in (el.attrib.get("id", "") + str(el.attrib)).lower() or re.match(r"^(97[89])?\d{9}[\dXx]$", re.sub(r"[- ]", "", txt)):
                meta["isbn"] = txt
            else:
                meta.setdefault("identifier", txt)
        elif ln == "subject" and txt:
            subjects.append(txt)
        elif ln == "item" and el.attrib.get("id") and el.attrib.get("href"):
            manifest[el.attrib["id"]] = el.attrib["href"]
        elif ln == "itemref" and el.attrib.get("idref"):
            spine.append(el.attrib["idref"])
    if subjects:
        meta["subject"] = ", ".join(dict.fromkeys(subjects))
    return meta, manifest, spine


def _resolve_epub_spine_files(zf: zipfile.ZipFile, names: List[str]) -> Tuple[str, Dict[str, Any], List[str]]:
    opf_path = ""
    if "META-INF/container.xml" in names:
        opf_path = next(
            (el.attrib.get("full-path", "") for el in ET.fromstring(_read_zip_entry_bounded(zf, "META-INF/container.xml")).iter() if _xml_local_name(el.tag) == "rootfile" and el.attrib.get("full-path")),
            "",
        )
    if not opf_path or opf_path not in names:
        opf_path = next((n for n in names if n.lower().endswith(".opf")), "")

    meta: Dict[str, Any] = {}
    ordered_files: List[str] = []
    if opf_path and opf_path in names:
        meta, manifest, spine = _parse_opf_xml(_read_zip_entry_bounded(zf, opf_path))
        opf_dir = str(Path(opf_path).parent).replace("\\", "/")
        opf_dir = "" if opf_dir == "." else opf_dir
        for idref in spine:
            href_clean = manifest.get(idref, "").split("#", 1)[0]
            if not href_clean:
                continue
            full = f"{opf_dir}/{href_clean}".lstrip("/") if opf_dir else href_clean
            if full in names:
                ordered_files.append(full)
            elif href_clean in names:
                ordered_files.append(href_clean)
    if not ordered_files:
        ordered_files = sorted(n for n in names if n.lower().endswith((".xhtml", ".html", ".htm")))
    return opf_path, meta, ordered_files


def extract_epub_chapters(path: Path, *, max_chapters: int = 80, max_chars: int = 0) -> Dict[str, Any]:
    with zipfile.ZipFile(path, "r") as zf:
        opf_path, meta, ordered_files = _resolve_epub_spine_files(zf, zf.namelist())
        chapters: List[Dict[str, Any]] = []
        total_chars = 0
        limit = max_chapters if max_chapters > 0 else len(ordered_files)
        for idx, ch_path in enumerate(ordered_files[:limit], 1):
            raw_bytes = _read_zip_entry_bounded(zf, ch_path)
            try:
                raw_html, _ = decode_bytes_smart(raw_bytes)
                p = _HTMLTextExtractor()
                p.feed(raw_html)
                ch_txt = p.get_text()
                if not ch_txt:
                    continue
                chapters.append({"index": len(chapters) + 1, "title": ((p.headings[0] if p.headings else "") or Path(ch_path).stem or f"Chương {idx}")[:120], "href": ch_path, "text": ch_txt, "headings": list(p.headings)})
                total_chars += len(ch_txt)
                if max_chars > 0 and total_chars >= max_chars:
                    break
            except Exception:
                continue
    return {"has_opf": bool(opf_path), "metadata": meta, "ordered_files": ordered_files, "chapters": chapters}


def read_epub_file(path: Path) -> Dict[str, Any]:
    try:
        parsed = extract_epub_chapters(path, max_chapters=80, max_chars=MAX_CACHED_TEXT_CHARS)
    except Exception as e:
        return _err(e)
    if not parsed["has_opf"]:
        return _err()
    outline = list(dict.fromkeys(h for ch in parsed["chapters"] for h in ch["headings"]))[:40]
    norm_text = _normalize_extracted_text("\n\n".join(ch["text"] for ch in parsed["chapters"]))
    stats = compute_text_stats(norm_text, {"chapters": len(parsed["ordered_files"]), "pages": max(1, round(len(norm_text) / 1800)) if norm_text else 0})
    return _res("ok" if norm_text else "tep_rong", metadata=parsed["metadata"], stats=stats, outline=outline, text=norm_text, flags=[] if norm_text else ["tep_rong"])


def read_opf_file(path: Path) -> Dict[str, Any]:
    try:
        meta, _, _ = _parse_opf_xml(path.read_bytes())
    except Exception as e:
        return _err(e)
    desc = "\n".join(f"{k}: {v}" for k, v in meta.items() if v)
    return _res("ok" if meta else "tep_rong", metadata=meta, outline=[meta["title"]] if meta.get("title") else [], text=desc, flags=[] if meta else ["tep_rong"])


def _decompress_palmdoc_lz77(data: bytes) -> bytes:
    out, i, n = bytearray(), 0, len(data)
    while i < n:
        b = data[i]
        i += 1
        if b == 0x00 or 0x09 <= b <= 0x7F:
            out.append(b)
        elif 0x01 <= b <= 0x08:
            out.extend(data[i : i + b])
            i += b
        elif b >= 0xC0:
            out.extend((0x20, b ^ 0x80))
        elif i < n:
            pair = (b << 8) | data[i]
            i += 1
            dist, length = (pair >> 3) & 0x07FF, (pair & 0x07) + 3
            if 0 < dist <= len(out):
                for _ in range(length):
                    out.append(out[-dist])
    return bytes(out)


def _parse_mobi_exth(rec0: bytes, meta: Dict[str, Any]) -> None:
    exth_map = {100: "author", 101: "publisher", 103: "description", 104: "isbn", 105: "subject", 503: "title", 524: "language"}
    if len(rec0) < 24 or rec0[16:20] != b"MOBI":
        return
    try:
        mobi_len = struct.unpack(">I", rec0[20:24])[0]
        if len(rec0) >= 92:
            off, ln = struct.unpack(">II", rec0[84:92])
            if ln > 0 and off + ln <= len(rec0) and (fn := rec0[off : off + ln].decode("utf-8", errors="ignore").strip()):
                meta["title"] = fn
        exth_off = 16 + mobi_len
        if (
            len(rec0) < 132
            or len(rec0) < exth_off + 12
            or not (struct.unpack(">I", rec0[128:132])[0] & 0x40)
            or rec0[exth_off : exth_off + 4] != b"EXTH"
        ):
            return
        pos = exth_off + 12
        for _ in range(struct.unpack(">I", rec0[exth_off + 8 : exth_off + 12])[0]):
            if pos + 8 > len(rec0):
                break
            rtype, rlen = struct.unpack(">II", rec0[pos : pos + 8])
            if rlen < 8 or pos + rlen > len(rec0):
                break
            val = rec0[pos + 8 : pos + rlen].decode("utf-8", errors="ignore").strip()
            pos += rlen
            if val and rtype in exth_map:
                meta[exth_map[rtype]] = val[:600] if rtype == 103 else val
    except struct.error:
        return


def read_mobi_file(path: Path) -> Dict[str, Any]:
    try:
        raw = path.read_bytes()
    except OSError as e:
        return _err(e)
    if len(raw) < 78 or raw[60:68] not in (b"BOOKMOBI", b"TEXtREAd"):
        return _err()
    try:
        pdb_title = raw[:32].split(b"\x00", 1)[0].decode("utf-8", errors="ignore").strip()
        num_records = struct.unpack(">H", raw[76:78])[0]
        if num_records == 0 or len(raw) < 78 + num_records * 8:
            return _err(metadata={"title": pdb_title} if pdb_title else None)
        offsets = [struct.unpack(">I", raw[78 + i * 8 : 82 + i * 8])[0] for i in range(num_records)] + [len(raw)]
        rec0 = raw[offsets[0] : offsets[1]]
        if len(rec0) < 16:
            return _err()
        compression, _, text_length, text_rec_count, _, encryption, _ = struct.unpack(">HHIHHHH", rec0[:16])
    except struct.error as exc:
        return _err(exc)
    meta: Dict[str, Any] = {"title": pdb_title} if pdb_title else {}
    _parse_mobi_exth(rec0, meta)
    if encryption != 0:
        return _res("co_mat_khau", metadata=meta, flags=["co_mat_khau"])
    max_rec = min(num_records - 1, max(1, min(text_rec_count, 35)))
    raw_chunks = [
        raw[offsets[i] : offsets[i + 1]] if compression == 1 else _decompress_palmdoc_lz77(raw[offsets[i] : offsets[i + 1]])
        for i in range(1, max_rec + 1) if compression in (1, 2)
    ]
    parser = _HTMLTextExtractor()
    parser.feed(decode_bytes_smart(b"".join(raw_chunks))[0])
    norm_text = _normalize_extracted_text(parser.get_text())
    est_pages = max(1, round((text_length or len(norm_text)) / 1800)) if (text_length or norm_text) else 0
    return _res("ok", metadata=meta, stats=compute_text_stats(norm_text, {"pages": est_pages}), outline=parser.headings[:30], text=norm_text)


def read_fb2_file(path: Path) -> Dict[str, Any]:
    """Read FictionBook 2.0 (`.fb2`) XML ebook cleanly in pure Python."""
    try:
        root = ET.fromstring(path.read_bytes())
    except Exception as e:
        return _err(e)
    meta: Dict[str, Any] = {}
    outline: List[str] = []
    paras: List[str] = []
    for el in root.iter():
        ln = _xml_local_name(el.tag).lower()
        txt = _clean_whitespace("".join(el.itertext()))
        if not txt:
            continue
        if ln == "book-title" and "title" not in meta:
            meta["title"] = txt
        elif ln == "lang" and "language" not in meta:
            meta["language"] = txt
        elif ln == "title":
            if txt not in outline and len(outline) < 40:
                outline.append(txt)
        elif ln == "p":
            paras.append(txt)
    norm_text = _normalize_extracted_text("\n\n".join(paras))
    return _res("ok" if norm_text else "tep_rong", metadata=meta, outline=outline, text=norm_text, flags=[] if norm_text else ["tep_rong"])


def read_djvu_file(path: Path) -> Dict[str, Any]:
    """Read DjVu file via `djvutxt` if installed, or extract AT&TFORM header metadata."""
    try:
        head = path.read_bytes()[:64]
    except OSError as e:
        return _err(e)
    if not head.startswith(b"AT&TFORM"):
        return _err("Không phải tệp DjVu hợp lệ.")
    if shutil.which("djvutxt"):
        try:
            proc = subprocess.run(["djvutxt", str(Path(path).resolve())], capture_output=True, text=True, timeout=60)
            if proc.returncode == 0 and (norm := _normalize_extracted_text(proc.stdout or "")):
                return _res("ok", metadata={"format": "djvu"}, text=norm)
        except Exception:
            pass
    return _res("can_ocr", metadata={"format": "djvu"}, text="", flags=["can_ocr"])


def _decode_rtf_word(s: str, i: int, uc_skip: int, skip_group: bool, out: List[str]) -> Tuple[int, int, bool]:
    n, j = len(s), i
    while j < n and s[j].isalpha():
        j += 1
    word = s[i:j]
    k = j + (1 if j < n and s[j] == "-" else 0)
    while k < n and s[k].isdigit():
        k += 1
    param = s[j:k]
    i = k + (1 if k < n and s[k] == " " else 0)
    if word in _RTF_SKIP_DESTS:
        return i, uc_skip, True
    if word == "uc" and param:
        return i, max(0, int(param)), skip_group
    if word == "u" and param:
        cp = int(param)
        if not skip_group:
            code = cp + 65536 if cp < 0 else cp
            out.append(chr(code) if 0 <= code <= 0x10FFFF else "\ufffd")
        for _ in range(uc_skip):
            if i >= n:
                break
            i += 4 if (s[i : i + 2] == "\\'" and i + 3 < n) else 1
        return i, uc_skip, skip_group
    if not skip_group and word in {"par", "line", "tab"}:
        out.append("\n" if word in {"par", "line"} else "\t")
    return i, uc_skip, skip_group


def _decode_rtf_control(s: str, i: int, uc_skip: int, skip_group: bool, out: List[str]) -> Tuple[int, int, bool]:
    n, nxt = len(s), s[i]
    if nxt in {"\\", "{", "}"}:
        if not skip_group:
            out.append(nxt)
        return i + 1, uc_skip, skip_group
    if nxt == "~":
        if not skip_group:
            out.append(" ")
        return i + 1, uc_skip, skip_group
    if nxt == "*":
        return i + 1, uc_skip, True
    if nxt == "'" and i + 2 < n:
        try:
            if not skip_group:
                out.append(bytes([int(s[i + 1 : i + 3], 16)]).decode("cp1252", errors="replace"))
        except ValueError:
            pass
        return i + 3, uc_skip, skip_group
    return _decode_rtf_word(s, i, uc_skip, skip_group, out) if nxt.isalpha() else (i + 1, uc_skip, skip_group)


def extract_rtf_plain_text(raw_rtf: str) -> str:
    """Pure-Python RTF text decoder supporting Unicode `\\uN` and hex `\\'xx`."""
    s = str(raw_rtf or "")
    out: List[str] = []
    stack: List[Tuple[int, bool]] = []
    uc_skip, skip_group, i, n = 1, False, 0, len(s)
    while i < n:
        ch = s[i]
        if ch == "{":
            stack.append((uc_skip, skip_group))
            i += 1
        elif ch == "}":
            if stack:
                uc_skip, skip_group = stack.pop()
            i += 1
        elif ch == "\\":
            i += 1
            if i >= n:
                break
            i, uc_skip, skip_group = _decode_rtf_control(s, i, uc_skip, skip_group, out)
        elif ch in {"\r", "\n"}:
            i += 1
        else:
            if not skip_group:
                out.append(ch)
            i += 1
    decoded = "".join(out).encode("utf-16-le", "surrogatepass").decode("utf-16-le", "replace")
    return re.sub(r"\n{3,}", "\n\n", decoded).strip()


def read_rtf_file(path: Path) -> Dict[str, Any]:
    try:
        raw = path.read_bytes().decode("latin-1", errors="replace")
    except OSError as e:
        return _err(e)
    norm_text = _normalize_extracted_text(extract_rtf_plain_text(raw))
    return _res("ok" if norm_text else "tep_rong", metadata={"format": "rtf"}, text=norm_text, flags=[] if norm_text else ["tep_rong"])

"""Explorer v2 (Đọc–Ghi Toàn diện + Undo Journal, Thumbnail, Bộ đệm LRU Google Drive & Faceted Search) — KAS v2.2.0.

Mọi thao tác ghi (tạo thư mục, đổi tên, di chuyển, sao chép, cách ly an toàn) đều:
1. Chặn tuyệt đối lỗ hổng vượt thư mục (`..`, đường dẫn tuyệt đối ngoài gốc kho, ký tự cấm).
2. Ghi nhận đầy đủ vào Sổ cái Hoàn tác SQLite (`undo_batches` / `undo_actions`).
3. Không bao giờ xóa vĩnh viễn dữ liệu người dùng (thao tác xóa chuyển vào vùng cách ly an toàn).
"""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import time
import zipfile
from collections import Counter
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from karius_academic_system import core as sc
from karius_academic_system.core.local_fs import make_local_id
from karius_academic_system.core.models import UndoAction
from karius_academic_system.ops.explorer import _is_active_local_vault, classify_item, normalize_rel_path
from karius_academic_system.store.academic_store import AcademicStore
from karius_academic_system.web.streaming import UploadError, receive_multipart

_FORBIDDEN_NAME_CHARS = set('<>:"/\\|?*\x00')
DEFAULT_DRIVE_LRU_BYTES = 256 * 1024 * 1024  # 256 MB


def _validate_entry_name(name: str) -> str:
    clean = sc.nfc(str(name or "")).strip()
    if not clean or clean in {".", ".."}:
        raise ValueError("Tên tệp/thư mục không được để trống hoặc là `.` / `..`.")
    if any(ch in _FORBIDDEN_NAME_CHARS for ch in clean):
        raise ValueError(f"Tên chứa ký tự không hợp lệ: `{clean}`")
    return clean


def _resolve_local_target(root: Path, rel_path: str) -> Path:
    norm = normalize_rel_path(rel_path)
    target = (root / norm).resolve() if norm else root.resolve()
    root_res = root.resolve()
    if target != root_res and root_res not in target.parents:
        raise ValueError(f"Truy cập ngoài phạm vi kho bị chặn: `{rel_path}`")
    return target


def _unique_dest_path(dest_dir: Path, name: str) -> Path:
    cand = dest_dir / name
    if not cand.exists():
        return cand
    stem = cand.stem
    suf = cand.suffix
    for i in range(1, 500):
        alt = dest_dir / f"{stem}_copy{i}{suf}"
        if not alt.exists():
            return alt
    raise FileExistsError(f"Đích đã tồn tại: {cand}")


def _rel_from_root(root: Path, path: Path) -> str:
    rel = path.resolve().relative_to(root.resolve()).as_posix()
    return "" if rel == "." else rel


def _record_undo(kind: str, actions: Sequence[UndoAction], description: str) -> str:
    if not actions:
        return ""
    with sc.StorageDB() as db:
        return db.record_undo_batch(kind, actions, description=description)


def _refresh_local_sqlite(root: Path) -> None:
    """Cập nhật nhanh chỉ mục SQLite cho kho cục bộ sau khi Explorer ghi thay đổi."""
    try:
        from karius_academic_system.core.local_fs import LocalFSBackend
        from karius_academic_system.ops import indexer

        backend = LocalFSBackend(root)
        rname = sc.ROOT_NAME or root.name
        index, _ = indexer.crawl(backend, rname, backend.root_id, 0, workers=4)
        with sc.StorageDB() as db:
            db.import_index_dict(index)
    except Exception:
        pass


def create_folder(parent_rel_path: str, name: str) -> Dict[str, Any]:
    """Tạo thư mục mới trong kho hiện tại (LocalFS hoặc Drive) và ghi Undo Journal."""
    clean_name = _validate_entry_name(name)
    is_local, root = _is_active_local_vault()
    if is_local and root is not None:
        parent_dir = _resolve_local_target(root, parent_rel_path)
        if not parent_dir.is_dir():
            return {"ok": False, "error": f"Thư mục cha không tồn tại: `{parent_rel_path}`"}
        target = parent_dir / clean_name
        if target.exists():
            return {"ok": False, "error": f"Thư mục hoặc tệp đã tồn tại: `{clean_name}`"}
        target.mkdir(parents=False, exist_ok=False)
        rel = _rel_from_root(root, target)
        target_id = make_local_id(root, target)
        parent_id = make_local_id(root, parent_dir)
        batch_id = _record_undo(
            "explorer_mkdir",
            [
                UndoAction(
                    op="mkdir",
                    item_id=target_id,
                    new_name=clean_name,
                    new_parent_id=parent_id,
                    path=rel,
                )
            ],
            f"Tạo thư mục `{rel}`",
        )
        _refresh_local_sqlite(root)
        return {"ok": True, "id": target_id, "path": rel, "name": clean_name, "undo_batch_id": batch_id}

    # Google Drive backend
    drv = sc.create_backend()
    with sc.StorageDB() as db:
        norm = normalize_rel_path(parent_rel_path)
        full_p = f"{sc.ROOT_NAME}/{norm}" if norm else sc.ROOT_NAME
        row = db._conn.execute("SELECT id FROM folders WHERE path = ?", (full_p,)).fetchone()
        parent_id = row["id"] if row else sc.ROOT_ID
    new_id = drv.mkdir(clean_name, parent_id)
    batch_id = _record_undo(
        "explorer_mkdir",
        [UndoAction(op="mkdir", item_id=new_id, new_name=clean_name, new_parent_id=parent_id, path=f"{parent_rel_path}/{clean_name}".strip("/"))],
        f"Tạo thư mục Drive `{clean_name}`",
    )
    return {"ok": True, "id": new_id, "name": clean_name, "parent_id": parent_id, "undo_batch_id": batch_id}


def rename_entry(item_id_or_path: str, new_name: str) -> Dict[str, Any]:
    """Đổi tên một tệp/thư mục an toàn và ghi nhận Undo Journal (hỗ trợ hoàn tác 1 chạm)."""
    clean_new = _validate_entry_name(new_name)
    is_local, root = _is_active_local_vault()
    if is_local and root is not None:
        raw_rel = item_id_or_path[4:] if item_id_or_path.startswith("loc:") else item_id_or_path
        src = _resolve_local_target(root, raw_rel)
        if not src.exists() or src == root.resolve():
            return {"ok": False, "error": f"Không tìm thấy mục cần đổi tên: `{item_id_or_path}`"}
        dst = src.parent / clean_new
        if dst.exists() and dst != src:
            return {"ok": False, "error": f"Tên đích đã tồn tại: `{clean_new}`"}
        old_id = make_local_id(root, src)
        old_name = src.name
        parent_id = make_local_id(root, src.parent)
        src.rename(dst)
        new_rel = _rel_from_root(root, dst)
        new_id = make_local_id(root, dst)
        batch_id = _record_undo(
            "explorer_rename",
            [
                UndoAction(
                    op="rename",
                    item_id=old_id,
                    old_name=old_name,
                    new_name=clean_new,
                    old_parent_id=parent_id,
                    path=new_rel,
                )
            ],
            f"Đổi tên `{old_name}` → `{clean_new}`",
        )
        _refresh_local_sqlite(root)
        return {"ok": True, "old_name": old_name, "new_name": clean_new, "id": new_id, "path": new_rel, "undo_batch_id": batch_id}

    drv = sc.create_backend()
    with sc.StorageDB() as db:
        row = db._conn.execute("SELECT id, name, parent_path FROM items WHERE id = ?", (item_id_or_path,)).fetchone()
    old_name = row["name"] if row else ""
    drv.rename(item_id_or_path, clean_new)
    batch_id = _record_undo(
        "explorer_rename",
        [UndoAction(op="rename", item_id=item_id_or_path, old_name=old_name, new_name=clean_new, path=row["parent_path"] if row else "")],
        f"Đổi tên `{old_name}` → `{clean_new}`",
    )
    return {"ok": True, "id": item_id_or_path, "old_name": old_name, "new_name": clean_new, "undo_batch_id": batch_id}


def move_entries(items: Sequence[str], dest_rel_path: str) -> Dict[str, Any]:
    """Di chuyển hàng loạt tệp/thư mục đã chọn sang thư mục đích và ghi 1 lô Undo Journal."""
    is_local, root = _is_active_local_vault()
    if not items:
        return {"ok": False, "error": "Chưa chọn mục nào để di chuyển."}
    if is_local and root is not None:
        dest_dir = _resolve_local_target(root, dest_rel_path)
        if not dest_dir.is_dir():
            return {"ok": False, "error": f"Thư mục đích không tồn tại: `{dest_rel_path}`"}
        dest_rel = _rel_from_root(root, dest_dir)
        dest_id = make_local_id(root, dest_dir)
        actions: List[UndoAction] = []
        moved: List[Dict[str, str]] = []
        errors: List[str] = []
        for item in items:
            try:
                raw_rel = item[4:] if item.startswith("loc:") else item
                src = _resolve_local_target(root, raw_rel)
                if not src.exists() or src == root.resolve():
                    errors.append(f"Không thấy `{item}`")
                    continue
                if src.is_dir() and (dest_dir == src or src in dest_dir.parents):
                    errors.append(f"Không thể di chuyển `{src.name}` vào chính nó")
                    continue
                old_rel = _rel_from_root(root, src)
                old_id = make_local_id(root, src)
                old_parent_id = make_local_id(root, src.parent)
                dst = _unique_dest_path(dest_dir, src.name)
                shutil.move(str(src), str(dst))
                new_rel = _rel_from_root(root, dst)
                new_id = make_local_id(root, dst)
                actions.append(
                    UndoAction(
                        op="move",
                        item_id=old_id,
                        old_name=src.name,
                        new_name=dst.name,
                        old_parent_id=old_parent_id,
                        new_parent_id=dest_id,
                        path=new_rel,
                    )
                )
                moved.append({"from": old_rel, "to": new_rel, "id": new_id})
            except Exception as exc:
                errors.append(f"{item}: {exc}")
        batch_id = _record_undo("explorer_move", actions, f"Di chuyển {len(moved)} mục → `{dest_rel or '/'}`")
        if moved:
            _refresh_local_sqlite(root)
        return {"ok": bool(moved) and not errors, "moved": moved, "errors": errors, "undo_batch_id": batch_id}

    return {"ok": False, "error": "Di chuyển hàng loạt trực tiếp yêu cầu kho cục bộ hoặc dùng `kas nhap-du-lieu`."}


def copy_entries(items: Sequence[str], dest_rel_path: str) -> Dict[str, Any]:
    """Sao chép hàng loạt tệp/thư mục sang thư mục đích (tự đánh số `_copyN` nếu trùng tên)."""
    is_local, root = _is_active_local_vault()
    if not items:
        return {"ok": False, "error": "Chưa chọn mục nào để sao chép."}
    if not (is_local and root is not None):
        return {"ok": False, "error": "Sao chép trực tiếp hiện hỗ trợ cho kho cục bộ."}
    dest_dir = _resolve_local_target(root, dest_rel_path)
    if not dest_dir.is_dir():
        return {"ok": False, "error": f"Thư mục đích không tồn tại: `{dest_rel_path}`"}
    dest_rel = _rel_from_root(root, dest_dir)
    dest_id = make_local_id(root, dest_dir)
    copied: List[Dict[str, str]] = []
    actions: List[UndoAction] = []
    errors: List[str] = []
    for item in items:
        try:
            raw_rel = item[4:] if item.startswith("loc:") else item
            src = _resolve_local_target(root, raw_rel)
            if not src.exists():
                errors.append(f"Không thấy `{item}`")
                continue
            dst = _unique_dest_path(dest_dir, src.name)
            if src.is_dir():
                if dst == src or src in dst.parents:
                    errors.append(f"Không thể sao chép thư mục `{src.name}` vào bên trong chính nó")
                    continue
                shutil.copytree(src, dst)
            else:
                shutil.copy2(src, dst)
            new_rel = _rel_from_root(root, dst)
            new_id = make_local_id(root, dst)
            copied.append({"from": _rel_from_root(root, src), "to": new_rel, "id": new_id})
            actions.append(
                UndoAction(
                    op="copy",
                    item_id=new_id,
                    old_name=src.name,
                    new_name=dst.name,
                    new_parent_id=dest_id,
                    path=new_rel,
                )
            )
        except Exception as exc:
            errors.append(f"{item}: {exc}")
    batch_id = _record_undo("explorer_copy", actions, f"Sao chép {len(copied)} mục → `{dest_rel or '/'}`")
    if copied:
        _refresh_local_sqlite(root)
    return {"ok": bool(copied) and not errors, "copied": copied, "errors": errors, "undo_batch_id": batch_id}


def quarantine_entries(items: Sequence[str]) -> Dict[str, Any]:
    """Cách ly an toàn (không bao giờ xóa vĩnh viễn) vào `.kas_quarantine/<timestamp>/` kèm Undo Journal 100%."""
    is_local, root = _is_active_local_vault()
    if not items:
        return {"ok": False, "error": "Chưa chọn mục nào để cách ly."}
    if not (is_local and root is not None):
        return {"ok": False, "error": "Cách ly trực tiếp trong Explorer hiện hỗ trợ cho kho cục bộ."}

    q_dir = root.resolve() / ".kas_quarantine" / sc.now_stamp()
    q_dir.mkdir(parents=True, exist_ok=True)
    q_rel = _rel_from_root(root, q_dir)
    q_id = make_local_id(root, q_dir)
    actions: List[UndoAction] = []
    quarantined: List[Dict[str, str]] = []
    errors: List[str] = []
    for item in items:
        try:
            raw_rel = item[4:] if item.startswith("loc:") else item
            src = _resolve_local_target(root, raw_rel)
            if not src.exists() or src == root.resolve():
                errors.append(f"Không thấy `{item}`")
                continue
            old_rel = _rel_from_root(root, src)
            old_id = make_local_id(root, src)
            old_parent_id = make_local_id(root, src.parent)
            dst = _unique_dest_path(q_dir, src.name)
            shutil.move(str(src), str(dst))
            new_rel = _rel_from_root(root, dst)
            actions.append(
                UndoAction(
                    op="quarantine_move",
                    item_id=old_id,
                    old_name=src.name,
                    new_name=dst.name,
                    old_parent_id=old_parent_id,
                    new_parent_id=q_id,
                    path=new_rel,
                )
            )
            quarantined.append({"from": old_rel, "to": new_rel})
        except Exception as exc:
            errors.append(f"{item}: {exc}")
    batch_id = _record_undo("explorer_quarantine", actions, f"Cách ly an toàn {len(quarantined)} mục vào `{q_rel}`")
    if quarantined:
        _refresh_local_sqlite(root)
    return {
        "ok": bool(quarantined) and not errors,
        "quarantine_dir": q_rel,
        "quarantined": quarantined,
        "errors": errors,
        "undo_batch_id": batch_id,
    }


def upload_to_folder(
    dest_rel_path: str,
    read: Callable[[int], bytes],
    content_type: str,
    content_length: int,
) -> Tuple[int, Dict[str, Any]]:
    """Tải tệp kéo-thả (`multipart/form-data`) trực tiếp vào thư mục đang duyệt (hoặc `inbox/` nếu là kho Drive)."""
    is_local, root = _is_active_local_vault()
    if is_local and root is not None:
        try:
            dest_dir = _resolve_local_target(root, dest_rel_path)
            dest_dir.mkdir(parents=True, exist_ok=True)
        except ValueError as exc:
            return 400, {"ok": False, "detail": str(exc)}
    else:
        dest_dir = sc.data_dir() / "inbox"
    try:
        res = receive_multipart(read, content_type, content_length, dest_dir)
    except UploadError as exc:
        return exc.status, {"ok": False, "code": exc.code, "detail": exc.detail}
    if is_local and root is not None:
        _refresh_local_sqlite(root)
    return 201, {"ok": True, "dest": str(dest_dir), **res}


# -- Thumbnail nền (Ảnh / Bìa PDF / Bìa EPUB) -------------------------------
def thumbnails_dir() -> Path:
    d = sc.data_dir() / "thumbs"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _extract_epub_cover_bytes(epub_path: Path) -> Optional[bytes]:
    try:
        with zipfile.ZipFile(epub_path, "r") as zf:
            names = zf.namelist()
            # Ưu tiên ảnh có từ khóa cover trong tên
            candidates = [
                n for n in names
                if Path(n).suffix.lower() in {".jpg", ".jpeg", ".png", ".webp"}
                and "cover" in n.lower()
            ]
            if not candidates:
                candidates = [n for n in names if Path(n).suffix.lower() in {".jpg", ".jpeg", ".png", ".webp"}]
            if candidates:
                return zf.read(candidates[0])
    except Exception:
        pass
    return None


def get_or_create_thumbnail(item_id_or_path: str, *, max_size: int = 320) -> Dict[str, Any]:
    """Sinh & lưu đệm thumbnail JPEG (tối đa `max_size` px) cho ảnh, bìa PDF hoặc bìa EPUB cục bộ."""
    is_local, root = _is_active_local_vault()
    if not (is_local and root is not None):
        return {"ok": False, "error": "Thumbnail trực tiếp hiện hỗ trợ cho tệp cục bộ hoặc tệp đã đệm."}

    raw_rel = item_id_or_path[4:] if item_id_or_path.startswith("loc:") else item_id_or_path
    try:
        src = _resolve_local_target(root, raw_rel)
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}
    if not src.is_file():
        return {"ok": False, "error": f"Không tìm thấy tệp: `{item_id_or_path}`"}

    st = src.stat()
    key = hashlib.sha256(f"{src}:{st.st_size}:{st.st_mtime_ns}:{max_size}".encode("utf-8")).hexdigest()[:24]
    out_jpg = thumbnails_dir() / f"{key}.jpg"
    if out_jpg.is_file():
        return {"ok": True, "cached": True, "thumb_path": str(out_jpg), "mime_type": "image/jpeg"}

    cat, ext = classify_item(src.name)
    try:
        from PIL import Image  # type: ignore
    except ImportError:
        return {"ok": False, "error": "Cần thư viện Pillow để tạo thumbnail."}

    img: Any = None
    try:
        if cat == "image" and ext != "svg":
            img = Image.open(src)
        elif cat == "ebook" and ext == "epub":
            raw_cover = _extract_epub_cover_bytes(src)
            if raw_cover:
                import io

                img = Image.open(io.BytesIO(raw_cover))
        elif cat == "pdf":
            try:
                import fitz  # type: ignore

                with fitz.open(str(src)) as doc:
                    if doc.page_count > 0:
                        pix = doc[0].get_pixmap(dpi=96)
                        img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
            except Exception:
                img = None
        if img is None:
            return {"ok": False, "error": f"Chưa hỗ trợ tạo thumbnail cho định dạng `{ext or cat}`."}
        img = img.convert("RGB")
        img.thumbnail((max_size, max_size))
        img.save(out_jpg, format="JPEG", quality=82)
    finally:
        if img is not None:
            try:
                img.close()
            except Exception:
                pass

    try:
        with AcademicStore() as astore:
            astore.set_thumb_path(make_local_id(root, src), str(out_jpg))
    except Exception:
        pass
    return {"ok": True, "cached": False, "thumb_path": str(out_jpg), "mime_type": "image/jpeg"}


# -- Bộ đệm LRU cục bộ cho xem trước PDF / ảnh / audio Google Drive ---------
def drive_preview_cache_dir() -> Path:
    d = sc.data_dir() / "drive_preview_cache"
    d.mkdir(parents=True, exist_ok=True)
    return d


def enforce_lru_cache(cache_dir: Path, max_bytes: int = DEFAULT_DRIVE_LRU_BYTES) -> Dict[str, Any]:
    """Dọn tệp ít dùng gần đây nhất (LRU theo `atime`/`mtime`) khi thư mục đệm vượt quá `max_bytes`."""
    files = [p for p in cache_dir.iterdir() if p.is_file()]
    files.sort(key=lambda p: max(p.stat().st_atime, p.stat().st_mtime))
    total = sum(p.stat().st_size for p in files)
    evicted = 0
    for p in files:
        if total <= max_bytes:
            break
        sz = p.stat().st_size
        try:
            p.unlink()
            total -= sz
            evicted += 1
        except OSError:
            pass
    return {"remaining_bytes": total, "evicted": evicted}


def fetch_drive_preview_cached(
    item_id: str,
    *,
    filename_hint: str = "",
    drive: Any = None,
    max_cache_bytes: int = DEFAULT_DRIVE_LRU_BYTES,
) -> Dict[str, Any]:
    """Tải tệp Google Drive vào bộ đệm LRU cục bộ một lần để xem trực tiếp PDF/ảnh/âm thanh."""
    safe_id = re.sub(r"[^A-Za-z0-9_-]", "_", item_id)[:80]
    ext = Path(filename_hint).suffix.lower() if filename_hint else ".bin"
    cdir = drive_preview_cache_dir()
    cached = cdir / f"{safe_id}{ext}"
    if cached.is_file() and cached.stat().st_size > 0:
        now = time.time()
        os.utime(cached, (now, now))
        return {"ok": True, "cached": True, "path": str(cached), "size": cached.stat().st_size}

    drv = drive or sc.create_backend()
    tmp = cdir / f".tmp_{safe_id}{ext}"
    try:
        drv.download(item_id, tmp)
        tmp.replace(cached)
    except Exception as exc:
        if tmp.exists():
            tmp.unlink(missing_ok=True)
        return {"ok": False, "error": f"Không tải được tệp xem trước từ Google Drive: {exc}"}
    lru = enforce_lru_cache(cdir, max_bytes=max_cache_bytes)
    return {"ok": True, "cached": False, "path": str(cached), "size": cached.stat().st_size, "lru": lru}


# -- Faceted Search (lọc đa chiều) -----------------------------------------
def faceted_search(
    *,
    q: str = "",
    category: str = "",
    branch: str = "",
    tag: str = "",
    starred: Optional[bool] = None,
    reading_status: str = "",
    has_ocr: Optional[bool] = None,
    has_citation: Optional[bool] = None,
    min_size: Optional[int] = None,
    max_size: Optional[int] = None,
    modified_after: str = "",
    modified_before: str = "",
    sort_by: str = "modified",
    limit: int = 100,
) -> Dict[str, Any]:
    """Tìm kiếm & lọc đa chiều (Faceted Search) trên SQLite kết hợp thẻ, trạng thái đọc, OCR và trích dẫn."""
    with AcademicStore() as astore:
        base = astore.bases_view(
            mode="table",
            branch=branch or None,
            tag=tag or None,
            starred_only=bool(starred is True),
            reading_status=reading_status or None,
            limit=1000,
        )
        all_items = base["items"]

    q_norm = sc.strip_accents(q or "").lower().strip()
    cat_filter = (category or "").strip().lower()
    filtered: List[Dict[str, Any]] = []
    for it in all_items:
        cat, ext = classify_item(it["name"], it.get("mime_type", ""))
        it["category"] = cat
        it["ext"] = ext
        it["size_human"] = sc.human_size(int(it.get("size") or 0))
        it["has_ocr"] = int(it.get("chunk_count") or 0) > 0
        it["has_citation"] = bool(it.get("cite_key") or it.get("doi"))

        if q_norm and q_norm not in sc.strip_accents(f"{it['name']} {it['parent_path']} {' '.join(it['tags'])}").lower():
            continue
        if cat_filter and cat != cat_filter:
            continue
        if starred is False and it["is_starred"]:
            continue
        if has_ocr is True and not it["has_ocr"]:
            continue
        if has_ocr is False and it["has_ocr"]:
            continue
        if has_citation is True and not it["has_citation"]:
            continue
        if has_citation is False and it["has_citation"]:
            continue
        sz = int(it.get("size") or 0)
        if min_size is not None and sz < int(min_size):
            continue
        if max_size is not None and sz > int(max_size):
            continue
        mt = str(it.get("modified_time") or "")
        if modified_after and mt < modified_after:
            continue
        if modified_before and mt > modified_before:
            continue
        filtered.append(it)

    if sort_by == "size":
        filtered.sort(key=lambda x: int(x.get("size") or 0), reverse=True)
    elif sort_by == "name":
        filtered.sort(key=lambda x: sc.strip_accents(x["name"]).lower())
    else:
        filtered.sort(key=lambda x: str(x.get("modified_time") or ""), reverse=True)

    cat_facets = Counter(it["category"] for it in filtered)
    st_facets = Counter(it["reading_status"] for it in filtered)
    tag_facets: Counter[str] = Counter()
    for it in filtered:
        tag_facets.update(it["tags"])

    lim = max(1, min(500, int(limit or 100)))
    return {
        "ok": True,
        "total": len(filtered),
        "shown": min(len(filtered), lim),
        "items": filtered[:lim],
        "facets": {
            "category": dict(cat_facets.most_common()),
            "reading_status": dict(st_facets.most_common()),
            "tags": dict(tag_facets.most_common(30)),
        },
    }

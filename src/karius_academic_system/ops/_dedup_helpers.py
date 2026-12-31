"""Helper routines for `ops/dedup.py`: SQLite SHA-256 cache, shortcut checks, and Markdown reporting."""

from __future__ import annotations

import concurrent.futures as cf
import contextlib
import tempfile
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from karius_academic_system import core as sc
from karius_academic_system.core.context import VaultContext
from karius_academic_system.store.fts import new_doc_uid


def load_cached_sha256(
    to_hash: Dict[str, Tuple[str, dict]],
    *,
    db: Optional[sc.StorageDB] = None,
    ctx: Optional[VaultContext] = None,
) -> Dict[str, str]:
    """Read cached `documents.sha256` from SQLite whenever both `size` and `modified_time` are unchanged."""
    if not to_hash:
        return {}
    owned_db: Optional[sc.StorageDB] = None
    active_db = db
    try:
        if active_db is None:
            eff_ctx = ctx if ctx is not None else VaultContext.active()
            if not eff_ctx.has_db():
                return {}
            owned_db = eff_ctx.open_db()
            active_db = owned_db
        cached: Dict[str, str] = {}
        ids = list(to_hash.keys())
        for start in range(0, len(ids), 400):
            batch = ids[start : start + 400]
            ph = ",".join("?" for _ in batch)
            rows = active_db._conn.execute(
                f"SELECT item_id, size, modified_time, sha256 FROM documents WHERE item_id IN ({ph}) AND sha256 != ''",
                batch,
            ).fetchall()
            for r in rows:
                fid = str(r["item_id"])
                _, it = to_hash[fid]
                exp_sz = int(it.get("size") or 0)
                exp_mt = str(it.get("modifiedTime") or "")
                if int(r["size"] or 0) == exp_sz and str(r["modified_time"] or "") == exp_mt:
                    cached[fid] = str(r["sha256"])
        return cached
    except Exception:
        return {}
    finally:
        if owned_db is not None:
            owned_db.close()


def persist_computed_sha256(
    computed: Dict[str, Tuple[str, dict]],
    hashes: Dict[str, Optional[str]],
    *,
    db: Optional[sc.StorageDB] = None,
    ctx: Optional[VaultContext] = None,
) -> None:
    """Persist newly computed SHA-256 digests back to SQLite `documents` for future reuse."""
    to_save = [(fid, dig, it) for fid, (_, it) in computed.items() if (dig := hashes.get(fid))]
    if not to_save:
        return
    owned_db: Optional[sc.StorageDB] = None
    active_db = db
    try:
        if active_db is None:
            eff_ctx = ctx if ctx is not None else VaultContext.active()
            if not eff_ctx.has_db():
                return
            owned_db = eff_ctx.open_db()
            active_db = owned_db
        now = sc.now_utc_iso()
        with active_db._lock:
            for fid, dig, it in to_save:
                sz = int(it.get("size") or 0)
                mt = str(it.get("modifiedTime") or "")
                cur = active_db._conn.execute(
                    "UPDATE documents SET sha256 = ?, size = ?, modified_time = ?, updated_at = ? WHERE item_id = ?",
                    (dig, sz, mt, now, fid),
                )
                if cur.rowcount == 0 and active_db._conn.execute("SELECT 1 FROM items WHERE id = ?", (fid,)).fetchone():
                    active_db._conn.execute(
                        "INSERT INTO documents(doc_uid, item_id, size, modified_time, sha256, content_status, chunk_count, created_at, updated_at) "
                        "VALUES (?, ?, ?, ?, ?, 'metadata_only', 0, ?, ?)",
                        (new_doc_uid(), fid, sz, mt, dig, now, now),
                    )
            active_db._conn.commit()
    except Exception:
        pass
    finally:
        if owned_db is not None:
            owned_db.close()


def download_and_hash_missing(
    missing: Dict[str, Tuple[str, dict]], drive: sc.DriveProtocol, workers: int
) -> Dict[str, Optional[str]]:
    if not missing:
        return {}
    out_hashes: Dict[str, Optional[str]] = {}
    with tempfile.TemporaryDirectory(prefix="dedup_sha256_") as tmp_dir:
        tmp_root = Path(tmp_dir)

        def hash_one(item_tuple: Tuple[str, Tuple[str, dict]]) -> Tuple[str, Optional[str]]:
            fid, _ = item_tuple
            out = tmp_root / fid
            try:
                drive.download(fid, out)
                return fid, sc.sha256_file(out)
            except Exception:
                return fid, None
            finally:
                with contextlib.suppress(OSError):
                    out.unlink()

        with cf.ThreadPoolExecutor(max_workers=workers) as pool:
            for n, (fid, dig) in enumerate(pool.map(hash_one, missing.items()), 1):
                out_hashes[fid] = dig
                if n % 100 == 0:
                    sc.log(f"  → Đã băm SHA-256 {n}/{len(missing)} tệp...")
    return out_hashes


def eval_cached_shortcut(
    pair: Tuple[str, dict],
    entry: dict,
    real_ids: Set[str],
    real_names: Dict[Tuple[str, Any], Set[str]],
    norm_key_fn: Callable[[str, str], Tuple[str, str]],
) -> Optional[Tuple[Tuple[str, dict], str, str, str]]:
    tid = entry.get("targetId", "")
    if not tid:
        return None
    if tid in real_ids:
        return pair, "redundant", tid, "Đích nằm ngay trong kho (cache)"
    st = entry.get("targetStatus")
    if st == "broken":
        return pair, "broken", tid, "404 — đích không tồn tại / không có quyền (cache)"
    if st == "trashed":
        return pair, "broken", tid, "Đích đã nằm trong Thùng rác (cache)"
    if st == "ok":
        key = (norm_key_fn(entry.get("targetName", ""), entry.get("targetMime", ""))[0], entry.get("targetSize"))
        if key[0] and key in real_names:
            return pair, "redundant", tid, "Đã có bản sao thật trong kho (cache)"
        return pair, "ok", tid, entry.get("targetName", "")
    return None


def inspect_shortcut_live(
    pair: Tuple[str, dict],
    drive: sc.DriveProtocol,
    sc_info_pre: Dict[str, dict],
    target_info_pre: Dict[str, dict],
    real_ids: Set[str],
    real_names: Dict[Tuple[str, Any], Set[str]],
    norm_key_fn: Callable[[str, str], Tuple[str, str]],
) -> Tuple[Tuple[str, dict], str, str, str, Optional[Dict[str, Any]]]:
    _, it = pair
    info = sc_info_pre.get(it["id"])
    if info is None:
        try:
            info = drive.info(it["id"])
        except sc.DriveError as e:
            return pair, "unknown", "", str(e)[:200], None
    det = info.get("shortcutDetails") or {}
    tid = det.get("targetId")
    if not tid:
        return pair, "unknown", "", "CLI không trả về shortcutDetails", None
    rec: Dict[str, Any] = {
        "modifiedTime": it.get("modifiedTime"),
        "targetId": tid,
        "targetMimeType": det.get("targetMimeType", ""),
    }
    if tid in real_ids:
        rec["targetStatus"] = "ok"
        return pair, "redundant", tid, "Đích nằm ngay trong kho", rec
    tinfo = target_info_pre.get(tid)
    if tinfo is None:
        try:
            tinfo = drive.info(tid)
        except sc.DriveError as e:
            msg = str(e)
            if "404" in msg or "notFound" in msg or "File not found" in msg:
                rec["targetStatus"] = "broken"
                return pair, "broken", tid, "404 — đích không tồn tại / không có quyền", rec
            rec["targetStatus"] = "error"
            return pair, "unknown", tid, msg[:200], rec
    if tinfo.get("trashed"):
        rec["targetStatus"] = "trashed"
        return pair, "broken", tid, "Đích đã nằm trong Thùng rác", rec
    rec.update(
        targetName=tinfo.get("name", ""),
        targetSize=int(tinfo["size"]) if tinfo.get("size") else None,
        targetMime=tinfo.get("mimeType", ""),
        targetStatus="ok",
    )
    key = (norm_key_fn(rec["targetName"], rec["targetMime"])[0], rec["targetSize"])
    if key[0] and key in real_names:
        return pair, "redundant", tid, "Đã có bản sao thật trong kho", rec
    return pair, "ok", tid, rec["targetName"], rec


def build_dedup_report(
    branch: Optional[str],
    certain: List[dict],
    version_dups: List[dict],
    dup_tongquan: List[dict],
    suspect: List[dict],
    shortcuts: List[Tuple[str, dict]],
    sc_results: Any,
    empty: List[Tuple[str, str, bool]],
    short_fn: Callable[[str], str],
    blocked: Optional[List[dict]] = None,
) -> str:
    wasted_certain = sum(g["size"] * len(g["extra"]) for g in certain)
    n_certain = sum(len(g["extra"]) for g in certain)
    wasted_ver = sum(g["size"] * len(g["extra"]) for g in version_dups)
    n_ver = sum(len(g["extra"]) for g in version_dups)
    n_tq = sum(len(g["extra"]) for g in dup_tongquan)
    lines = [
        "# BÁO CÁO RÀ SOÁT TRÙNG LẶP VÀ SHORTCUT — STORAGE",
        "",
        f"- **Thời gian:** {sc.today_vn()} | **Phạm vi:** `{branch or VaultContext.active().name}`",
        f"- **Trùng chắc chắn:** `{sc.fmt_int(len(certain))}` nhóm — `{sc.fmt_int(n_certain)}` bản thừa (≈ **{sc.human_size(wasted_certain)}**)",
        f"- **Trùng phiên bản:** `{sc.fmt_int(len(version_dups))}` nhóm — `{sc.fmt_int(n_ver)}` bản thừa (≈ **{sc.human_size(wasted_ver)}**)",
        f"- **`TongQuan.md` trùng:** `{sc.fmt_int(len(dup_tongquan))}` cặp ({sc.fmt_int(n_tq)} bản dư)",
        f"- **Nghi trùng:** `{sc.fmt_int(len(suspect))}` | **Shortcut:** `{sc.fmt_int(len(shortcuts))}` | **Thư mục rỗng:** `{sc.fmt_int(len(empty))}`",
        "",
        "## 1. Tệp trùng lặp chắc chắn (top 100)",
        "",
    ]
    rows = [
        (f"`{it['name']}`", f"`{short_fn(p)}`", f"`{g['keep'][1]['name']}`", f"`{short_fn(g['keep'][0])}`", sc.human_size(g["size"]))
        for g in certain[:100]
        for p, it in g["extra"]
    ]
    lines += [sc.md_table(["Bản thừa", "Vị trí bản thừa", "Bản giữ lại", "Vị trí bản giữ", "Dung lượng"], rows, ["l", "l", "l", "l", "r"]) if rows else "_Không có._", ""]
    if sc_results:
        sc_rows = [(s, f"`{it['name']}`", f"`{short_fn(p)}`", note) for (p, it), s, _, note in sc_results if s != "ok"]
        lines += ["## 2. Shortcut lỗi / dư thừa", "", sc.md_table(["Trạng thái", "Shortcut", "Vị trí", "Ghi chú"], sc_rows[:200]) if sc_rows else "_Không có._", ""]
    if blocked:
        lines += [
            "## Mục không có quyền di chuyển (`KHONG_CO_QUYEN`)",
            "",
            sc.md_table(["Loại", "Tên", "Thư mục", "Chi tiết"], [(m["kind"], f"`{m['name']}`", f"`{short_fn(m['from_path'])}`", m.get("permission_error", "")) for m in blocked[:100]]),
        ]
    return "\n".join(lines)

"""CLI commands for Pillar 1 Vault & Storage (`vault`, `auth`, `quet`, `duyet`, `db`, `file`, `bao-cao`, `undo`)."""

from __future__ import annotations

import argparse
import contextlib
import io
import json
from pathlib import Path
from typing import Any, Dict, List

from karius_academic_system import core as sc
from karius_academic_system.cli.pipelines import invoke_module_in_process
from karius_academic_system.core.context import VaultContext
from karius_academic_system.core.local_fs import LocalFSBackend
from karius_academic_system.core.vaults import bootstrap_vault_structure


def _open_new_vault_db(ctx: VaultContext) -> Any:
    """Open a fresh vault DB on clean `schema_v2` when supported, falling back safely."""
    ctx.data_dir.mkdir(parents=True, exist_ok=True)
    ctx.db_path.parent.mkdir(parents=True, exist_ok=True)
    from karius_academic_system.store.sqlite_store import StorageDB

    db_cls: Any = StorageDB
    try:
        return db_cls(ctx.db_path, use_schema_v2=True)
    except TypeError:
        return ctx.ensure_db()


def _vault_init(args: argparse.Namespace) -> int:
    target = Path(args.path or ".").expanduser().resolve()
    reg = sc.get_vault_registry()
    struct_info = bootstrap_vault_structure(target)
    vc = reg.add_vault(
        str(target),
        slug=args.slug or None,
        name=args.name or target.name,
        backend="local",
        mode="academic_v7",
        activate=not args.no_activate,
        create_if_missing=True,
        validate_exists=True,
        allow_overwrite=True,
    )
    if not args.no_activate:
        sc.activate_vault(vc.slug, persist=True)
    ctx = VaultContext.from_vault(vc)
    scan_summary: Dict[str, Any] = {"skipped": bool(args.no_scan), "folders": 0, "items": 0}
    with _open_new_vault_db(ctx) as db:
        if not args.no_scan:
            from karius_academic_system.ops.indexer import crawl

            drv = LocalFSBackend(target)
            if args.as_json:
                with contextlib.redirect_stdout(io.StringIO()):
                    idx, errs = crawl(drv, vc.name, drv.root_id, 0, workers=8, db=db)
            else:
                idx, errs = crawl(drv, vc.name, drv.root_id, 0, workers=8, db=db)
            sc.save_index(idx)
            scan_summary = {
                "skipped": False,
                "folders": len(idx),
                "items": sum(len(v.get("items") or []) for v in idx.values()),
                "errors": len(errs),
            }
    res: Dict[str, Any] = {
        "ok": True,
        "vault": vc.to_dict(),
        "structure": struct_info,
        "db_path": str(ctx.db_path),
        "scan": scan_summary,
    }
    if args.as_json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        sc.log(f"[VAULT INIT] Đã khởi tạo kho `{vc.slug}` tại {target} ({struct_info['total_folders']} thư mục chuẩn).")
        sc.log(f"  SQLite DB: {ctx.db_path} | Quét ban đầu: {scan_summary['folders']} thư mục, {scan_summary['items']} mục.")
    return 0


def _vault_add(args: argparse.Namespace) -> int:
    reg = sc.get_vault_registry()
    src_val = args.source or args.source_pos
    slug_val, display_name = args.slug_opt, args.name
    if args.source:
        slug_val = slug_val or args.target_or_slug
    elif args.source_pos:
        display_name = display_name or args.target_or_slug
        slug_val = slug_val or sc.slugify_vault(args.target_or_slug or "")
    elif args.target_or_slug:
        src_val = args.target_or_slug
    if not src_val:
        sc.log('Thiếu nguồn kho! Ví dụ: `kas vault add "Tài Liệu" "D:\\TaiLieu"`.')
        return 1
    kind, norm_root = sc.detect_source_kind(src_val)
    if kind == "gdrive" and not display_name:
        try:
            info = sc.create_backend(backend=None if args.backend == "auto" else args.backend).info(norm_root)
            if info and info.get("name"):
                display_name = str(info["name"])
        except Exception:
            pass
    vc = reg.add_vault(src_val, slug=slug_val, name=display_name, backend=args.backend, mode=args.mode, activate=not args.khong_kich_hoat)
    if not args.khong_kich_hoat:
        sc.activate_vault(vc.slug, persist=True)
    sc.log(f"Đã kết nối kho `{vc.slug}` ('{vc.name}') | nguồn={vc.source_kind}:{vc.root} | chế độ={vc.effective_mode()}")
    sc.log(f"Sổ đăng ký: {reg.path} | Quét chỉ mục ngay bằng: kas --kho {vc.slug} quet")
    return 0


def _vault_init_structure(args: argparse.Namespace) -> int:
    eff_ctx = VaultContext.active()
    if not eff_ctx.root_id:
        sc.log("Chưa chọn kho dữ liệu. Dùng `kas vault add` hoặc `kas vault use <slug>` trước.")
        return 1
    plan = [sc.TONG_QUAN_FOLDER, f"{sc.TONG_QUAN_FOLDER}/{sc.DANH_SACH_FOLDER}", f"{sc.TONG_QUAN_FOLDER}/[02] NHẬT KÍ", sc.QUARANTINE_FOLDER]
    if not args.thuc_thi:
        sc.log(f"[Chạy thử] Sẽ đảm bảo khung Chuẩn KAS V7 trong `{eff_ctx.name}`:")
        for nm in plan:
            sc.log(f"  - {nm}")
        sc.log("Thêm `--thuc-thi --dong-y` để tạo thư mục.")
        return 0
    if not sc.confirm(f"Khởi tạo khung thư mục Chuẩn KAS trong `{eff_ctx.name}`?", args.dong_y):
        return 0
    drv = sc.create_backend()
    tq_id = drv.ensure_folder(sc.TONG_QUAN_FOLDER, eff_ctx.root_id)
    ds_id = drv.ensure_folder(sc.DANH_SACH_FOLDER, tq_id)
    nk_id = drv.ensure_folder("[02] NHẬT KÍ", tq_id)
    qt_id = drv.ensure_folder(sc.QUARANTINE_FOLDER, eff_ctx.root_id)
    if (act_vc := sc.active_vault()) is not None:
        merged = {**act_vc.known_ids, sc.TONG_QUAN_FOLDER: tq_id, f"{sc.TONG_QUAN_FOLDER}/{sc.DANH_SACH_FOLDER}": ds_id, f"{sc.TONG_QUAN_FOLDER}/[02] NHẬT KÍ": nk_id, sc.QUARANTINE_FOLDER: qt_id}
        sc.get_vault_registry().update_vault(act_vc.slug, known_ids=merged, mode="academic_v7", detected_mode="academic_v7")
        sc.reload_config(act_vc.slug)
    sc.log(f"Đã khởi tạo khung Chuẩn KAS V7 trong `{eff_ctx.name}` (chế độ: academic_v7).")
    return 0


def _vault_import_zotero(args: argparse.Namespace) -> int:
    from karius_academic_system.ops.zotero_bridge import ZoteroImportOptions, import_zotero_library

    ctx = VaultContext.active()
    opts = ZoteroImportOptions(
        zotero_db_path=Path(args.db_path),
        collection_filter=tuple(args.collection or ()),
        attachment_mode="copy_into_vault" if args.copy_pdfs else "link_metadata",
        dry_run=not bool(args.execute),
        limit=max(1, int(args.limit)),
    )
    try:
        res = import_zotero_library(ctx, opts)
    except Exception as exc:
        if args.as_json:
            print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2))
        else:
            sc.log(f"[ZOTERO] Lỗi nhập thư viện Zotero: {exc}")
        return 1
    if args.as_json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        mode = "DRY-RUN" if res["dry_run"] else "EXECUTE"
        sc.log(
            f"[ZOTERO {mode}] Mục: {res['total_items']} | Trích dẫn: {res['imported_citations']} | "
            f"Thẻ: {res['imported_tags']} | Đính kèm: {res['attachments_resolved']} (sao chép: {res['attachments_copied']})."
        )
        if res["dry_run"]:
            sc.log("Thêm `--execute` để ghi dữ liệu vào SQLite kho hiện hành.")
    return 0 if res.get("ok") else 1


def _vault_sync_merkle(args: argparse.Namespace) -> int:
    from karius_academic_system.ops.experience_store import ExperienceStore
    from karius_academic_system.ops.merkle_sync import sync_directory_merkle

    ctx = VaultContext.active()
    scope = str(args.scope or "all").strip().lower()
    if scope == "experience":
        local_dir = ExperienceStore().experience_dir
    elif ctx.source_kind == "local" and ctx.root:
        local_dir = Path(ctx.root).expanduser().resolve()
    else:
        res_err = {"ok": False, "error": "Cần kích hoạt kho cục bộ trước khi chạy `kas vault sync-merkle`."}
        print(json.dumps(res_err, ensure_ascii=False, indent=2))
        return 1
    remote_dir = Path(args.remote).expanduser().resolve()
    with ctx.open_db() as db:
        res = sync_directory_merkle(
            local_dir, remote_dir, conn=db._conn, scope=scope, node_id=ctx.slug or "local", dry_run=bool(args.dry_run)
        )
    out = {"ok": True, "local_dir": str(local_dir), "remote_dir": str(remote_dir), **res}
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


def _vault_export_archive(args: argparse.Namespace) -> int:
    from karius_academic_system.ops.rocrate_export import export_vault_rocrate, verify_rocrate_archive

    ctx = VaultContext.active()
    if ctx.source_kind != "local" or not ctx.root:
        res_err = {"ok": False, "error": "Cần kích hoạt kho cục bộ trước khi chạy `kas vault export-archive`."}
        print(json.dumps(res_err, ensure_ascii=False, indent=2))
        return 1
    out_dir = Path(args.out).expanduser().resolve()
    exported = export_vault_rocrate(
        Path(ctx.root).expanduser().resolve(),
        out_dir,
        db_path=ctx.db_path if ctx.db_path.is_file() else None,
        title=args.title or ctx.name,
        include_zip=bool(args.zip),
    )
    verification = verify_rocrate_archive(out_dir)
    out = {"ok": bool(exported.get("ok") and verification.get("ok")), "format": args.format, **exported, "verification": verification}
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0 if out["ok"] else 1


def _build_vault_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="kas vault", description="Quản lý đa kho dữ liệu (thư mục cục bộ / ổ rời / NAS / Google Drive).")
    sub = ap.add_subparsers(dest="action", required=True)

    p_init = sub.add_parser("init", help="Khởi tạo kho chuẩn KAS (tạo cấu trúc thư mục + SQLite DB + quét chỉ mục ban đầu)")
    p_init.add_argument("path", nargs="?", default=".", help="Đường dẫn thư mục kho cục bộ")
    p_init.add_argument("--slug", default="", help="Mã ngắn của kho")
    p_init.add_argument("--name", "--ten", dest="name", default="", help="Tên hiển thị của kho")
    p_init.add_argument("--no-scan", action="store_true", help="Bỏ qua bước quét chỉ mục ban đầu")
    p_init.add_argument("--no-activate", action="store_true", help="Không kích hoạt làm kho mặc định")
    p_init.add_argument("--json", action="store_true", dest="as_json")

    sub.add_parser("list", help="Liệt kê mọi kho dữ liệu đã kết nối").add_argument("--json", action="store_true", dest="as_json")

    p_add = sub.add_parser("add", help="Kết nối một kho mới (thư mục cục bộ hoặc URL/ID Google Drive)")
    p_add.add_argument("target_or_slug", nargs="?")
    p_add.add_argument("source_pos", nargs="?")
    p_add.add_argument("--nguon", "--source", dest="source")
    p_add.add_argument("--slug", dest="slug_opt")
    p_add.add_argument("--ten", "--name", dest="name")
    p_add.add_argument("--backend", choices=["auto", "local", "gdrive-api", "gdrive-cli"], default="auto")
    p_add.add_argument("--che-do", "--mode", dest="mode", choices=["auto", "academic_v7", "general"], default="auto")
    p_add.add_argument("--khong-kich-hoat", action="store_true")

    sub.add_parser("use", help="Chuyển kho hoạt động mặc định").add_argument("slug")
    p_info = sub.add_parser("info", help="Xem chi tiết kho hiện hành hoặc một kho cụ thể")
    p_info.add_argument("slug", nargs="?")
    p_info.add_argument("--json", action="store_true", dest="as_json")
    sub.add_parser("remove", help="Gỡ kho khỏi danh sách quản lý KAS (không xóa tệp gốc)").add_argument("slug")
    p_is = sub.add_parser("init-structure", help="Khởi tạo khung thư mục Chuẩn KAS ([00] TỔNG QUAN, [07] KIỂM TRA)")
    p_is.add_argument("--thuc-thi", action="store_true")
    p_is.add_argument("--dong-y", action="store_true")
    p_zot = sub.add_parser("import-zotero", help="Nhập thư viện Zotero 7 (chỉ-đọc, mặc định chạy thử dry-run)")
    p_zot.add_argument("db_path", help="Đường dẫn tệp zotero.sqlite")
    p_zot.add_argument("--collection", action="append", default=[], help="Lọc tên bộ sưu tập Zotero (có thể lặp lại)")
    p_zot.add_argument("--copy-pdfs", action="store_true", help="Sao chép các tệp PDF đính kèm vào thư mục kho")
    p_zot.add_argument("--execute", action="store_true", help="Thực thi ghi vào SQLite kho (mặc định dry_run=True)")
    p_zot.add_argument("--limit", type=int, default=5000, help="Giới hạn số mục tối đa")
    p_zot.add_argument("--json", action="store_true", dest="as_json")

    p_mk = sub.add_parser("sync-merkle", help="Đồng bộ thư mục bằng SHA-256 Merkle-DAG + HLC + cách ly OWASP ASI06")
    p_mk.add_argument("--remote", required=True, help="Thư mục đích/từ xa cần đồng bộ Merkle-DAG")
    p_mk.add_argument("--scope", choices=["all", "meta", "notes", "experience"], default="all")
    p_mk.add_argument("--dry-run", action="store_true", dest="dry_run", help="Chỉ tính sai khác Merkle, không ghi tệp")
    p_mk.add_argument("--json", action="store_true", dest="as_json")

    p_ar = sub.add_parser("export-archive", help="Xuất gói lưu trữ chuẩn FAIR RO-Crate 1.1 kèm manifest SHA-256")
    p_ar.add_argument("--out", required=True, help="Thư mục đầu ra cho gói lưu trữ RO-Crate")
    p_ar.add_argument("--format", choices=["ro-crate"], default="ro-crate")
    p_ar.add_argument("--zip", action="store_true", help="Đóng gói thêm tệp .zip lưu trữ")
    p_ar.add_argument("--title", default="", help="Tiêu đề gói lưu trữ (mặc định dùng tên kho)")
    p_ar.add_argument("--json", action="store_true", dest="as_json")
    return ap


def _vault_list(args: argparse.Namespace) -> int:
    reg = sc.get_vault_registry()
    vaults, act = reg.list_vaults(), sc.active_vault()
    act_slug = act.slug if act else reg.active_slug
    if args.as_json:
        print(json.dumps({"active": act_slug, "registry": str(reg.path), "vaults": [v.to_dict() for v in vaults]}, ensure_ascii=False, indent=2))
        return 0
    if not vaults:
        sc.log(f"Chưa có kho nào trong {reg.path}. Dùng `kas vault init <thư_mục>` hoặc `kas vault add`.")
        return 0
    for v in vaults:
        sc.log(f" {'*' if v.slug == act_slug else ' '} {v.slug:20s} | {v.name} | {v.source_kind}:{v.root} | backend={v.effective_backend()} | chế độ={v.effective_mode()}")
    return 0


def _vault_use(args: argparse.Namespace) -> int:
    try:
        vc = sc.activate_vault(args.slug, persist=True)
    except KeyError as exc:
        sc.log(str(exc))
        return 1
    sc.log(f"Đã chuyển sang kho mặc định: `{vc.slug}` ('{vc.name}' | {vc.source_kind}:{vc.root})")
    return 0


def _vault_info(args: argparse.Namespace) -> int:
    reg = sc.get_vault_registry()
    opt_vc = reg.get_vault(args.slug) if args.slug else sc.active_vault()
    if not opt_vc:
        sc.log("Không tìm thấy kho tương ứng. Dùng `kas vault list` để xem danh sách.")
        return 1
    if args.as_json:
        print(json.dumps(opt_vc.to_dict(), ensure_ascii=False, indent=2))
    else:
        sc.log(f"Kho: {opt_vc.slug} ({opt_vc.name}) | Nguồn: {opt_vc.source_kind} -> {opt_vc.root} | DB: {VaultContext.from_vault(opt_vc).db_path}")
    return 0


def _vault_remove(args: argparse.Namespace) -> int:
    reg = sc.get_vault_registry()
    if not reg.remove_vault(args.slug):
        sc.log(f"Không tìm thấy kho `{args.slug}`.")
        return 1
    sc.reload_config()
    sc.log(f"Đã gỡ kho `{args.slug}` khỏi danh sách quản lý KAS.")
    return 0


_VAULT_HANDLERS = {
    "init": _vault_init,
    "add": _vault_add,
    "init-structure": _vault_init_structure,
    "import-zotero": _vault_import_zotero,
    "sync-merkle": _vault_sync_merkle,
    "export-archive": _vault_export_archive,
    "list": _vault_list,
    "use": _vault_use,
    "info": _vault_info,
    "remove": _vault_remove,
}


def cmd_vault(argv: List[str]) -> int:
    args = _build_vault_parser().parse_args(argv)
    handler = _VAULT_HANDLERS.get(args.action)
    return handler(args) if handler is not None else 1


def cmd_auth(argv: List[str]) -> int:
    ap = argparse.ArgumentParser(prog="kas auth", description="Quản lý xác thực Google Drive API (OAuth 2.0) độc lập.")
    ap.add_argument("action", choices=["status", "login", "logout"])
    ap.add_argument("--credentials")
    ap.add_argument("--token")
    ap.add_argument("--port", type=int, default=0)
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("--json", action="store_true", dest="as_json")
    args = ap.parse_args(argv)
    if args.action == "status":
        info = sc.detect_drive_backends()
        if args.as_json:
            print(json.dumps(info, ensure_ascii=False, indent=2))
        else:
            api = info["api"]
            sc.log(f"Backend ưu tiên: {info['preference']} | Đang chọn: {info['selected']} | Drive API auth={api['authenticated']}")
        return 0
    if args.action == "login":
        try:
            tpath = sc.auth_login(credentials_file=Path(args.credentials) if args.credentials else None, token_file=Path(args.token) if args.token else None, port=args.port, open_browser=not args.no_browser)
            sc.log(f"Đăng nhập OAuth 2.0 thành công! Token: {tpath}")
            return 0
        except sc.DriveError as exc:
            sc.log(f"Lỗi đăng nhập: {exc}")
            return 1
    removed = sc.auth_logout(Path(args.token) if args.token else None)
    sc.log("Đã xóa token OAuth 2.0." if removed else "Không có token OAuth 2.0 nào để xóa.")
    return 0


def cmd_duyet(argv: List[str]) -> int:
    from karius_academic_system.ops import explorer

    ap = argparse.ArgumentParser(prog="kas duyet", description="Di chuyển duyệt thư mục SQLite-enriched trong kho hiện hành.")
    ap.add_argument("path", nargs="?", default="")
    ap.add_argument("--sort", default="name", choices=["name", "size", "modified", "type"])
    ap.add_argument("--desc", action="store_true")
    ap.add_argument("--loc", "--filter", dest="filter_q", default="")
    ap.add_argument("--json", action="store_true", dest="as_json")
    args = ap.parse_args(argv)
    try:
        data = explorer.browse_folder(args.path, sort_by=args.sort, order="desc" if args.desc else "asc", filter_q=args.filter_q)
        if args.as_json:
            print(json.dumps(data, ensure_ascii=False, indent=2))
            return 0
        if not data.get("has_vault"):
            sc.log("[CẢNH BÁO] Chưa kết nối kho dữ liệu nào. Dùng `kas vault init <đường_dẫn>`.")
            return 1
        st = data.get("stats", {})
        sc.log(f"[DUYỆT KHO] {data.get('root_name')} :: {data.get('current_path') or '/'} ({st.get('folders', 0)} thư mục, {st.get('files', 0)} tệp, {st.get('size_human', '0 B')})")
        for it in data.get("entries", []):
            tag = "[DIR]" if it["is_folder"] else f"[{(it.get('ext') or it.get('category') or 'FILE').upper():>4}]"
            meta = f"{it.get('child_folders', 0)} TM / {it.get('child_files', 0)} tệp" if it["is_folder"] else it.get("size_human", "")
            print(f"  {tag:<7} {it['name']:<52}  {meta}")
        return 0
    except Exception as exc:
        sc.log(f"[LỖI] {exc}")
        return 1


def _db_search(db: Any, args: argparse.Namespace) -> int:
    branch = sc.normalize_branch(args.nhanh) if args.nhanh else None
    if args.tat_ca_kho:
        from karius_academic_system.core.context import cross_vault_search

        res = cross_vault_search(args.query, scope="content" if args.noi_dung else "all", limit=args.gioi_han)
        sc.log(f"Tìm thấy {res['count']} kết quả trong {len(res['vaults_searched'])} kho cho `{args.query}`:")
        for h in res["results"]:
            sc.log(f"  - [{h.get('vault_name')}] {h['name']} ({h.get('match', 'name')}) -- {h['parent_path']} [{h['id']}]")
        return 0
    hits = db.search_content_fts(args.query, branch=branch, limit=args.gioi_han) if args.noi_dung else db.search_fts(args.query, branch=branch, limit=args.gioi_han)
    sc.log(f"Tìm thấy {len(hits)} kết quả cho `{args.query}`:")
    for h in hits:
        sc.log(f"  - {h['name']} ({sc.human_size(h.get('size', 0))}) -- {h['parent_path']} [{h['id']}]")
    return 0


def cmd_db(argv: List[str]) -> int:
    if argv and argv[0] == "snapshot":
        from karius_academic_system.cli.commands.system_cmds import cmd_db_snapshot

        return cmd_db_snapshot(argv[1:], prog="kas db snapshot")
    if argv and argv[0] == "restore":
        from karius_academic_system.cli.commands.system_cmds import cmd_db_restore

        return cmd_db_restore(argv[1:], prog="kas db restore")

    ap = argparse.ArgumentParser(prog="kas db", description="Quản lý cơ sở dữ liệu SQLite (WAL + FTS5) của kho đang chọn.")
    sub = ap.add_subparsers(dest="action", required=True)
    sub.add_parser("sync", help="Đồng bộ storage_index.json vào SQLite (kas.db)")
    sub.add_parser("stats", help="Xem thống kê tức thời từ SQLite")
    p_s = sub.add_parser("search", help="Tìm kiếm toàn văn FTS5 (<20 ms)")
    p_s.add_argument("query")
    p_s.add_argument("--nhanh")
    p_s.add_argument("--gioi-han", type=int, default=30)
    p_s.add_argument("--noi-dung", action="store_true")
    p_s.add_argument("--tat-ca-kho", action="store_true")
    sub.add_parser("index-content", help="Nạp bộ đệm văn bản đã trích xuất vào chỉ mục toàn văn SQLite")
    p_m = sub.add_parser("maintain", help="Dọn dẹp bản ghi mồ côi, chạy PRAGMA optimize và tùy chọn VACUUM")
    p_m.add_argument("--vacuum", action="store_true", help="Thu gọn dung lượng tệp SQLite bằng VACUUM")
    p_m.add_argument("--json", action="store_true", dest="as_json")
    sub.add_parser("snapshot", help="Tạo bản chụp SQLite trực tuyến kèm SHA-256")
    sub.add_parser("restore", help="Khôi phục SQLite từ bản chụp sau khi xác minh SHA-256")
    args = ap.parse_args(argv)

    with VaultContext.active().open_db() as db:
        if args.action == "sync":
            idx = sc.read_json(sc.index_path(), {})
            if not idx:
                sc.log(f"Không tìm thấy chỉ mục JSON tại {sc.index_path()}. Hãy chạy `kas quet` trước.")
                return 1
            counts = db.import_index_dict(idx)
            sc.log(f"Đã đồng bộ SQLite ({db.path}): {sc.fmt_int(counts['folders'])} thư mục, {sc.fmt_int(counts['items'])} mục.")
            return 0
        if args.action == "stats":
            st = db.stats_summary()
            sc.log(f"SQLite DB: {st['db_path']} ({sc.human_size(st['db_size_bytes'])}) | {sc.fmt_int(st['total_folders'])} TM | {sc.fmt_int(st['total_files'])} tệp | {sc.human_size(st['total_bytes'])}")
            return 0
        if args.action == "search":
            return _db_search(db, args)
        if args.action == "index-content":
            from karius_academic_system.media import file_reader as fr

            res = fr.backfill_content_index(db)
            st = db.content_stats()
            sc.log(f"Đã nạp {res['indexed']} tài liệu (bỏ qua {res['skipped']}). Tổng: {st['documents']} tài liệu, {st['chunks']} phân đoạn.")
            return 0
        if args.action == "maintain":
            res = db.maintain_db(vacuum=bool(args.vacuum))
            if args.as_json:
                print(json.dumps(res, ensure_ascii=False, indent=2))
            else:
                sc.log(f"[DB MAINTAIN] Đã dọn {res['total_removed']} bản ghi mồ côi | vacuumed={res['vacuumed']}.")
            return 0
    return 1


def cmd_undo(argv: List[str]) -> int:
    ap = argparse.ArgumentParser(prog="kas undo", description="Nhật kí hoàn tác thống nhất (Unified Undo Journal).")
    sub = ap.add_subparsers(dest="action", required=True)
    sub.add_parser("list", help="Liệt kê các lô thao tác có thể hoàn tác")
    p_run = sub.add_parser("run", help="Hoàn tác một lô thao tác theo mã lô")
    p_run.add_argument("batch_id")
    p_run.add_argument("--thuc-thi", action="store_true")
    p_run.add_argument("--dong-y", action="store_true")
    args = ap.parse_args(argv)
    eff_ctx = VaultContext.active()
    with eff_ctx.open_db() as db:
        if args.action == "list":
            batches = db.list_undo_batches(limit=30)
            if not batches:
                sc.log("Chưa có lô thao tác nào trong Unified Undo Journal của kho này.")
                return 0
            for b in batches:
                st = f"đã hoàn tác lúc {b['undone_at']}" if b["undone_at"] else "có thể hoàn tác"
                sc.log(f"  - {b['batch_id']} | {b['kind']} | {b['action_count']} thao tác | {st} | {b['description']}")
            return 0
        if args.thuc_thi and not sc.confirm(f"Hoàn tác lô `{args.batch_id}` trên kho `{eff_ctx.name}`?", args.dong_y):
            return 0
        res = db.undo_batch(sc.create_backend() if args.thuc_thi else None, args.batch_id, execute=args.thuc_thi)
        sc.log(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res.get("ok") else 1


def cmd_quet(argv: List[str]) -> int:
    return invoke_module_in_process("quet", argv)


def cmd_file(argv: List[str]) -> int:
    from karius_academic_system.ops.file_studio import main as file_main

    return file_main(argv)


def cmd_bao_cao(argv: List[str]) -> int:
    return invoke_module_in_process("bao-cao", argv)


__all__ = [
    "cmd_auth",
    "cmd_bao_cao",
    "cmd_db",
    "cmd_duyet",
    "cmd_file",
    "cmd_quet",
    "cmd_undo",
    "cmd_vault",
]

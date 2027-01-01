"""CLI commands for Pillar 2 Studio, Ingest, Hygiene & Naming (`studio`, `nhap-du-lieu`, `kiem-tra`, `chuan-hoa`, `dat-ten`, `rules`, `trung-lap`)."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import List

from karius_academic_system import core as sc
from karius_academic_system.cli.commands import parse_rule_value
from karius_academic_system.cli.pipelines import invoke_module_in_process


def cmd_studio(argv: List[str]) -> int:
    if argv and argv[0] in {"translate", "dich"}:
        return cmd_translate(argv[1:])
    from karius_academic_system.studio.cli import main as studio_main

    return studio_main(argv)


def cmd_nhap_du_lieu(argv: List[str]) -> int:
    return invoke_module_in_process("nhap-du-lieu", argv)


def cmd_kiem_tra(argv: List[str]) -> int:
    return invoke_module_in_process("kiem-tra", argv)


def cmd_trung_lap(argv: List[str]) -> int:
    return invoke_module_in_process("trung-lap", argv)


def cmd_chuan_hoa(argv: List[str]) -> int:
    """Chuẩn hóa NFC-safe văn bản khoa học hoặc tệp tài liệu qua Digitizer Studio."""
    if argv and argv[0] == "--text":
        from karius_academic_system.studio.core.formulas import extract_si_units, normalize_scientific_text

        ap = argparse.ArgumentParser(prog="kas chuan-hoa", description="Chuẩn hóa Unicode NFC-safe cho văn bản khoa học.")
        ap.add_argument("--text", required=True)
        ap.add_argument("--json", action="store_true", dest="as_json")
        args = ap.parse_args(argv)
        norm = normalize_scientific_text(args.text)
        if args.as_json:
            print(json.dumps({"ok": True, "normalized": norm, "si_units": extract_si_units(norm)}, ensure_ascii=False, indent=2))
        else:
            print(norm)
        return 0
    from karius_academic_system.studio.cli import main as studio_main

    return studio_main(["normalize", *argv])


def cmd_ocr(argv: List[str]) -> int:
    from karius_academic_system.studio.vision.ocr import make_searchable_pdfa

    ap = argparse.ArgumentParser(prog="kas ocr", description="Chuyển PDF scan sang PDF/A tìm kiếm được bằng OCRmyPDF.")
    ap.add_argument("pdf")
    ap.add_argument("--out", "-o", default="")
    ap.add_argument("--lang", default="")
    ap.add_argument("--force-ocr", action="store_true")
    ap.add_argument("--clean", action="store_true")
    args = ap.parse_args(argv)
    res = make_searchable_pdfa(Path(args.pdf), Path(args.out) if args.out else None, lang=args.lang or None, clean=args.clean, force_ocr=args.force_ocr)
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if res.get("ok") else 1


def cmd_transcribe(argv: List[str]) -> int:
    from karius_academic_system.studio.audio.transcriber import transcribe_audio_file

    ap = argparse.ArgumentParser(prog="kas phien-am", description="Phiên âm bài giảng audio/video qua Digitizer Studio ASR.")
    ap.add_argument("media_file")
    ap.add_argument("--lang", default="")
    ap.add_argument("--model", default="small")
    ap.add_argument("--nap-fts", action="store_true")
    args = ap.parse_args(argv)
    doc, tr = transcribe_audio_file(Path(args.media_file), language=args.lang or None, model_size=args.model)
    payload = {"ok": bool(tr.segments), "engine": tr.engine_used, "language": tr.language, "duration_sec": tr.duration_sec, "segment_count": len(tr.segments), "transcript": doc.plain_text(), "warnings": tr.warnings}
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0 if payload["ok"] else 1


def cmd_smart_rules(argv: List[str]) -> int:
    from karius_academic_system.ops import smart_rules

    ap = argparse.ArgumentParser(prog="kas smart-rules", description="Smart Automation Rules Engine.")
    sub = ap.add_subparsers(dest="act", required=True)
    sub.add_parser("list")
    p_ev = sub.add_parser("test")
    p_ev.add_argument("filename")
    p_ev.add_argument("--text", default="")
    p_rn = sub.add_parser("run")
    p_rn.add_argument("path")
    p_rn.add_argument("--thuc-thi", action="store_true")
    args = ap.parse_args(argv)
    if args.act == "list":
        print(json.dumps({"path": str(smart_rules.smart_rules_path()), "rules": smart_rules.load_smart_rules()}, ensure_ascii=False, indent=2))
        return 0
    if args.act == "test":
        print(json.dumps(smart_rules.evaluate_file(args.filename, text=args.text), ensure_ascii=False, indent=2))
        return 0
    res = smart_rules.run_smart_rules_on_file(args.path, execute=args.thuc_thi)
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if res.get("ok") else 1


def _build_rules_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="kas rules", description="Tùy chỉnh quy tắc đặt tên theo kho hoặc toàn cục.")
    sub = ap.add_subparsers(dest="action", required=True)
    sub.add_parser("show").add_argument("--json", action="store_true", dest="as_json")
    sub.add_parser("presets")
    p_pre = sub.add_parser("apply-preset")
    p_pre.add_argument("preset", choices=list(sc.NAMING_PRESETS))
    p_pre.add_argument("--global", dest="is_global", action="store_true")
    p_set = sub.add_parser("set")
    p_set.add_argument("key")
    p_set.add_argument("value")
    p_set.add_argument("--global", dest="is_global", action="store_true")
    p_test = sub.add_parser("test")
    p_test.add_argument("name")
    p_test.add_argument("--folder", action="store_true")
    p_test.add_argument("--preset", choices=list(sc.NAMING_PRESETS))
    p_test.add_argument("--ai", action="store_true")
    p_test.add_argument("--json", action="store_true", dest="as_json")
    sub.add_parser("catalog-profiles")
    sub.add_parser("export").add_argument("path")
    p_imp = sub.add_parser("import")
    p_imp.add_argument("path")
    p_imp.add_argument("--global", dest="is_global", action="store_true")
    sub.add_parser("reset").add_argument("--global", dest="is_global", action="store_true")
    return ap


def _rules_test(args: argparse.Namespace) -> int:
    rules = sc.preset_rules(args.preset) if args.preset else sc.get_active_naming_rules()[0]
    if args.ai:
        from karius_academic_system.ops.naming_pipeline import run_naming_pipeline

        cand = Path(args.name).expanduser()
        local_p = cand.resolve() if cand.is_file() else None
        res = run_naming_pipeline(local_p.name if local_p else args.name, is_folder=args.folder, local_path=local_p, rules=rules, use_ai=True)
        if args.as_json:
            print(json.dumps(res, ensure_ascii=False, indent=2))
        else:
            sc.log(f"Pipeline AI ({res['preset']} | {int(res['confidence']*100)}%): {res['original_name']} -> {res['suggested_name']}")
        return 0
    res = sc.preview_naming(args.name, is_folder=args.folder, rules=rules)
    if args.as_json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0
    sc.log(f"Kiểm thử ({res['preset']}): {res['original']} -> {res['suggested']} | Đạt chuẩn: {'CÓ' if res['compliant'] else 'CHƯA'}")
    for i in res["issues"]:
        sc.log(f"  - [{i['severity']}] {i['code']}: {i['description']}")
    return 0


def _rules_show(args: argparse.Namespace) -> int:
    rules, source = sc.get_active_naming_rules()
    if args.as_json:
        print(json.dumps({"source": source, "rules": rules.to_dict()}, ensure_ascii=False, indent=2))
    else:
        sc.log(f"Quy tắc đặt tên | preset={rules.preset} | nguồn={source}")
        for k, v in rules.to_dict().items():
            sc.log(f"  - {k:28s}: {v}")
    return 0


def _rules_set(args: argparse.Namespace) -> int:
    scope = "global" if args.is_global else "vault"
    d = sc.get_active_naming_rules()[0].to_dict()
    if args.key not in d:
        sc.log(f"Tham số không hợp lệ: `{args.key}`.")
        return 1
    d[args.key] = parse_rule_value(args.key, args.value, d[args.key])
    if args.key != "preset":
        d["preset"] = "custom"
    path = sc.save_naming_rules(sc.NamingRuleSet.from_dict(d), scope=scope)
    sc.log(f"Đã cập nhật `{args.key}` = {d[args.key]!r} ({scope}) tại {path}.")
    return 0


def _rules_import(args: argparse.Namespace) -> int:
    src = Path(args.path).expanduser()
    if not src.exists():
        sc.log(f"Không tìm thấy tệp {src}.")
        return 1
    rules = sc.NamingRuleSet.from_dict(json.loads(src.read_text(encoding="utf-8")))
    saved = sc.save_naming_rules(rules, scope="global" if args.is_global else "vault")
    sc.log(f"Đã nhập bộ quy tắc `{rules.preset}` vào {saved}.")
    return 0


def cmd_rules(argv: List[str]) -> int:
    args = _build_rules_parser().parse_args(argv)
    if args.action == "presets":
        for key, meta in sc.NAMING_PRESETS.items():
            sc.log(f"- {key:22s} -- {meta['name']} [{meta.get('standard', '')}]")
        return 0
    if args.action == "catalog-profiles":
        for key, meta in sc.CATALOG_NAMING_PROFILES.items():
            sc.log(f"- {key:22s} -- {meta['name']} [{meta['standard']}] | {meta['example']}")
        return 0
    if args.action == "show":
        return _rules_show(args)
    if args.action == "test":
        return _rules_test(args)
    if args.action == "apply-preset":
        scope = "global" if args.is_global else "vault"
        rules, path = sc.apply_naming_preset(args.preset, scope=scope)
        sc.log(f"Đã áp dụng preset `{rules.preset}` ({scope}) tại {path}.")
        return 0
    if args.action == "set":
        return _rules_set(args)
    if args.action == "export":
        out = Path(args.path).expanduser()
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(sc.get_active_naming_rules()[0].to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
        sc.log(f"Đã xuất bộ quy tắc ra {out}.")
        return 0
    if args.action == "import":
        return _rules_import(args)
    removed = sc.reset_naming_rules(scope="global" if args.is_global else "vault")
    sc.log("Đã khôi phục quy tắc mặc định." if removed else "Chưa có cấu hình tùy chỉnh để xóa.")
    return 0


def _build_naming_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="kas dat-ten", description="Hệ thống Đặt tên Danh mục V8 & Pipeline AI 6 tầng.")
    sub = ap.add_subparsers(dest="action", required=True)
    sub.add_parser("chuan").add_argument("--json", action="store_true", dest="as_json")
    p_one = sub.add_parser("thu")
    p_one.add_argument("target")
    p_one.add_argument("--folder", action="store_true")
    p_one.add_argument("--parent", default="")
    p_one.add_argument("--preset", choices=list(sc.NAMING_PRESETS))
    p_one.add_argument("--profile", choices=list(sc.CATALOG_NAMING_PROFILES))
    p_one.add_argument("--no-ai", action="store_true")
    p_one.add_argument("--ocr", action="store_true")
    p_one.add_argument("--doi", action="store_true")
    p_one.add_argument("--json", action="store_true", dest="as_json")
    p_cat = sub.add_parser("danh-muc")
    p_cat.add_argument("--profile", choices=list(sc.CATALOG_NAMING_PROFILES), default="iso_archival_v8")
    p_cat.add_argument("--nhanh", default="")
    p_cat.add_argument("--toi-da", type=int, default=40)
    p_cat.add_argument("--json", action="store_true", dest="as_json")
    p_batch = sub.add_parser("lo")
    p_batch.add_argument("--nhanh", default="")
    p_batch.add_argument("--preset", choices=list(sc.NAMING_PRESETS))
    p_batch.add_argument("--profile", choices=list(sc.CATALOG_NAMING_PROFILES))
    p_batch.add_argument("--no-ai", action="store_true")
    p_batch.add_argument("--ocr", action="store_true")
    p_batch.add_argument("--doi", action="store_true")
    p_batch.add_argument("--chi-loi", action="store_true")
    p_batch.add_argument("--toi-da", type=int, default=50)
    p_batch.add_argument("--nguong-tin-cay", type=float, default=0.70)
    p_batch.add_argument("--thuc-thi", action="store_true")
    p_batch.add_argument("--dong-y", action="store_true")
    p_batch.add_argument("--json", action="store_true", dest="as_json")
    return ap


def cmd_dat_ten(argv: List[str]) -> int:
    from karius_academic_system.ops.naming_pipeline import (
        execute_batch_naming,
        pipeline_capabilities,
        plan_batch_naming,
        run_naming_pipeline,
    )

    args = _build_naming_parser().parse_args(argv)
    if args.action == "chuan":
        caps = pipeline_capabilities()
        if args.as_json:
            print(json.dumps(caps, ensure_ascii=False, indent=2))
        else:
            sc.log(f"Chuẩn đang bật: preset={caps['active_preset']} | profile={caps['active_catalog_profile']} | AI={caps['ai_provider']}/{caps['ai_model']}")
        return 0
    if args.action == "thu":
        cand = Path(args.target).expanduser()
        local_p = cand.resolve() if cand.is_file() else None
        res = run_naming_pipeline(local_p.name if local_p else args.target, is_folder=args.folder, parent_path=args.parent, local_path=local_p, preset=args.preset, catalog_profile=args.profile, use_ai=not args.no_ai, use_ocr=args.ocr, lookup_citations=args.doi)
        if args.as_json:
            print(json.dumps(res, ensure_ascii=False, indent=2))
        else:
            sc.log(f"[{res['preset']} | {int(res['confidence']*100)}%] {res['original_name']} -> {res['suggested_name']} ({'OK' if res['compliant'] else 'REVIEW'})")
        return 0
    index = sc.load_index(required=False)
    if not index:
        sc.log("Chưa có chỉ mục kho. Hãy chạy `kas quet` trước.")
        return 1
    if args.action == "danh-muc":
        plan = sc.build_catalog_taxonomy_plan(index, profile=args.profile, branch=sc.normalize_branch(args.nhanh or None))
        if args.as_json:
            print(json.dumps(plan, ensure_ascii=False, indent=2))
        else:
            sm = plan["summary"]
            sc.log(f"Danh mục V8 ({plan['profile']}): {sm['eligible_catalogs']} hợp lệ | {sm['collisions']} va chạm")
        return 0
    plan = plan_batch_naming(index, branch=args.nhanh or None, preset=args.preset, catalog_profile=args.profile, use_ai=not args.no_ai, use_ocr=args.ocr, lookup_citations=args.doi, only_noncompliant=args.chi_loi, max_items=args.toi_da)
    if args.thuc_thi:
        if not args.dong_y and not sc.confirm(f"Thực thi đổi tên {plan['summary']['changed_count']} mục theo chuẩn `{plan['preset']}`?"):
            return 0
        ex = execute_batch_naming(plan, index=index, execute=True, min_confidence=args.nguong_tin_cay)
        if ex.get("renamed"):
            sc.save_index(index)
        plan["execution"] = ex
    print(json.dumps(plan, ensure_ascii=False, indent=2)) if args.as_json else sc.log(f"Đặt tên lô ({plan['preset']}): quét {plan['summary']['scanned']} | đổi {plan['summary']['changed_count']}")
    return 0


def cmd_translate(argv: List[str]) -> int:
    """Delegate `kas studio translate` directly to unified `studio.cli` (with SQLite O(1) Translation Memory)."""
    from karius_academic_system.studio.cli import main as studio_main

    return studio_main(["translate", *argv])


__all__ = [
    "cmd_chuan_hoa",
    "cmd_dat_ten",
    "cmd_kiem_tra",
    "cmd_nhap_du_lieu",
    "cmd_ocr",
    "cmd_rules",
    "cmd_smart_rules",
    "cmd_studio",
    "cmd_transcribe",
    "cmd_translate",
    "cmd_trung_lap",
]

"""System & Environment Diagnostics (`kas doctor`, KAS v2.0.x)."""

from __future__ import annotations

import argparse
import hashlib
import importlib
import importlib.metadata
import json
import os
import platform
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from karius_academic_system import __version__
from karius_academic_system import core as sc
from karius_academic_system.core.settings import (
    load_app_settings,
    resolve_experience_cache_dir,
    resolve_experience_dir,
)

OLLAMA_DEFAULT_URL = "http://127.0.0.1:11434"
OLLAMA_RECOMMENDED_EMBED_MODELS = ("bge-m3", "nomic-embed-text")


def _probe_python_package(mod_name: str, pip_name: str) -> Tuple[bool, str]:
    try:
        mod = importlib.import_module(mod_name)
    except Exception as exc:
        return False, str(exc)
    ver = str(getattr(mod, "__version__", "") or "")
    if not ver:
        try:
            ver = importlib.metadata.version(pip_name)
        except Exception:
            ver = "installed"
    return True, ver


def _check_python_pkg(mod_name: str, pip_name: str, required: bool = False) -> Dict[str, Any]:
    ok, ver_or_reason = _probe_python_package(mod_name, pip_name)
    return {
        "name": pip_name,
        "ok": ok,
        "version": ver_or_reason if ok else "",
        "blocked_by_sac": False,
        "not_applicable": False,
        "note": "" if ok else ver_or_reason,
        "required": required,
    }


def _check_cli_tool(bin_name: str, purpose: str) -> Dict[str, Any]:
    path = sc.find_cli_tool(bin_name, refresh=False)
    return {
        "name": bin_name,
        "ok": bool(path),
        "path": path,
        "purpose": purpose,
        "not_applicable": False,
        "note": "",
    }


def _check_fonts() -> Dict[str, Any]:
    cands: List[Path] = []
    if env_font := os.environ.get("KAS_STUDIO_TTF_REGULAR", "").strip():
        cands.append(Path(env_font))
    cands.extend(
        [
            Path("/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf"),
            Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
            Path("C:/Windows/Fonts/arial.ttf"),
            Path("C:/Windows/Fonts/times.ttf"),
        ]
    )
    found = [str(p) for p in cands if p.exists()]
    return {"ok": bool(found), "paths": found}


def _check_gh() -> Dict[str, Any]:
    gh = sc.find_cli_tool("gh", refresh=False)
    if not gh:
        return {"available": False, "authenticated": False, "cli_authenticated": False, "path": ""}
    cli_authed = False
    try:
        proc = subprocess.run([gh, "auth", "status"], capture_output=True, text=True, timeout=10)
        cli_authed = proc.returncode == 0
    except Exception:
        cli_authed = False
    return {"available": True, "authenticated": cli_authed, "cli_authenticated": cli_authed, "path": gh}


def check_ollama_embeddings(base_url: Optional[str] = None, *, timeout: float = 1.2) -> Dict[str, Any]:
    """Non-blocking probe (<= 1.5s) for local Ollama dense embeddings (`bge-m3` / `nomic-embed-text`)."""
    raw_url = (base_url or os.environ.get("KAS_OLLAMA_URL") or os.environ.get("OLLAMA_HOST") or OLLAMA_DEFAULT_URL).strip()
    if raw_url and not raw_url.startswith(("http://", "https://")):
        raw_url = f"http://{raw_url}"
    eff_url = (raw_url or OLLAMA_DEFAULT_URL).rstrip("/")
    eff_timeout = max(0.2, min(1.5, float(timeout)))

    result: Dict[str, Any] = {
        "reachable": False,
        "base_url": eff_url,
        "models": [],
        "has_bge_m3": False,
        "has_nomic_embed_text": False,
        "recommended_ready": False,
        "active_fallback": "local_vi_nfc:256",
        "status": "offline",
        "hint": "ollama pull bge-m3",
    }
    try:
        req = urllib.request.Request(f"{eff_url}/api/tags", method="GET")
        with urllib.request.urlopen(req, timeout=eff_timeout) as resp:
            raw_body = resp.read().decode("utf-8", errors="replace")
        payload = json.loads(raw_body) if raw_body.strip() else {}
        models_raw = payload.get("models") if isinstance(payload, dict) else []
        names: List[str] = []
        base_names: List[str] = []
        for entry in models_raw or []:
            mname = str((entry.get("name") or entry.get("model") or "") if isinstance(entry, dict) else entry).strip()
            if mname:
                names.append(mname)
                base_names.append(mname.split(":", 1)[0].strip().lower())
        has_bge = any(b == "bge-m3" or b.endswith("/bge-m3") for b in base_names)
        has_nomic = any(b == "nomic-embed-text" or b.endswith("/nomic-embed-text") for b in base_names)
        ready = has_bge or has_nomic
        result.update(
            {
                "reachable": True,
                "models": names,
                "has_bge_m3": has_bge,
                "has_nomic_embed_text": has_nomic,
                "recommended_ready": ready,
                "status": "ready" if ready else "missing_model",
                "hint": "" if ready else "ollama pull bge-m3",
            }
        )
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        pass
    return result


def check_scientific_engines() -> Dict[str, Any]:
    """Probe built-in pure-Python scientific engines plus optional formula/translation/audio extras."""
    optional_pkgs = {
        "latex2mathml": _check_python_pkg("latex2mathml", "latex2mathml"),
        "mathml2omml": _check_python_pkg("mathml2omml", "mathml2omml"),
        "sympy": _check_python_pkg("sympy", "sympy"),
        "argostranslate": _check_python_pkg("argostranslate", "argostranslate"),
        "faster_whisper": _check_python_pkg("faster_whisper", "faster-whisper"),
        "pypdfium2": _check_python_pkg("pypdfium2", "pypdfium2"),
        "sqlite_vec": _check_python_pkg("sqlite_vec", "sqlite-vec"),
    }
    builtin_formulas_ok, _ = _probe_python_package("karius_academic_system.studio.core.formulas", "karius-academic-system")
    builtin_translator_ok, _ = _probe_python_package("karius_academic_system.studio.core.translator", "karius-academic-system")
    builtin_visuals_ok, _ = _probe_python_package("karius_academic_system.studio.visuals", "karius-academic-system")
    return {
        "formulas": {
            "builtin_stdlib_ready": builtin_formulas_ok,
            "omml_bidirectional": builtin_formulas_ok,
            "optional_latex2mathml": optional_pkgs["latex2mathml"]["ok"],
            "optional_mathml2omml": optional_pkgs["mathml2omml"]["ok"],
            "optional_sympy": optional_pkgs["sympy"]["ok"],
        },
        "translator": {
            "builtin_host_ai_ready": builtin_translator_ok,
            "optional_argostranslate": optional_pkgs["argostranslate"]["ok"],
        },
        "visuals": {
            "builtin_stdlib_ready": builtin_visuals_ok,
        },
        "optional_packages": optional_pkgs,
    }


def check_experience_store(
    experience_dir: Optional[Path | str] = None,
    cache_dir: Optional[Path | str] = None,
) -> Dict[str, Any]:
    """Check Accumulated Experience Store (`KAS_EXPERIENCE_DIR`), separate local cache & Zero-Leak gate."""
    settings = load_app_settings()
    exp_dir = resolve_experience_dir(experience_dir, settings=settings).resolve()
    eff_cache = resolve_experience_cache_dir(cache_dir, settings=settings).resolve()
    cache_isolated = eff_cache != exp_dir and exp_dir not in eff_cache.parents
    dir_hash = hashlib.sha256(str(exp_dir).encode("utf-8")).hexdigest()[:16]
    index_db = eff_cache / f"experience_index_{dir_hash}.sqlite"

    initialized = (exp_dir / "manifest.json").is_file() or any(
        (exp_dir / sub).is_dir()
        for sub in ("01_decisions", "02_postmortems", "03_playbooks", "04_lexicons_glossaries", "05_benchmarks")
    )
    lesson_count = (
        sum(
            1
            for sub in ("01_decisions", "02_postmortems", "03_playbooks", "04_lexicons_glossaries", "05_benchmarks")
            if (exp_dir / sub).is_dir()
            for _ in (exp_dir / sub).glob("*.md")
        )
        if exp_dir.is_dir()
        else 0
    )
    redaction_ok, _ = _probe_python_package("karius_academic_system.foundation.redaction", "karius-academic-system")
    return {
        "ok": cache_isolated and redaction_ok,
        "env_override": os.environ.get("KAS_EXPERIENCE_DIR", "").strip(),
        "experience_dir": str(exp_dir),
        "cache_dir": str(eff_cache),
        "cache_isolated": cache_isolated,
        "index_db_path": str(index_db),
        "index_db_exists": index_db.is_file(),
        "initialized": initialized,
        "lesson_count": lesson_count,
        "zero_leak_gate_ready": redaction_ok,
    }


def _build_pillars_health(
    db_stats: Dict[str, Any],
    sci: Dict[str, Any],
    ollama_info: Dict[str, Any],
    exp_info: Dict[str, Any],
) -> Dict[str, Any]:
    return {
        "pillar_1_vault_explorer": {
            "status": "ready" if db_stats.get("db_exists") else "uninitialized",
            "sqlite_wal_ready": bool(db_stats.get("db_exists")),
            "files_indexed": int(db_stats.get("files") or 0),
        },
        "pillar_2_digitizer_studio": {
            "status": "ready" if (sci["formulas"]["builtin_stdlib_ready"] and sci["translator"]["builtin_host_ai_ready"]) else "degraded",
            "formulas_omml_ready": bool(sci["formulas"]["omml_bidirectional"]),
            "translator_ready": bool(sci["translator"]["builtin_host_ai_ready"]),
            "visuals_ready": bool(sci["visuals"]["builtin_stdlib_ready"]),
        },
        "pillar_3_knowledge_graph_rag": {
            "status": "dense_ready" if ollama_info.get("recommended_ready") else "fallback_ready",
            "embedding_backend": "ollama" if ollama_info.get("recommended_ready") else ollama_info.get("active_fallback", "local_vi_nfc:256"),
            "sqlite_vec_installed": bool(sci["optional_packages"]["sqlite_vec"]["ok"]),
        },
        "accumulated_experience_store": {
            "status": "ready" if exp_info["ok"] else "misconfigured",
            "cache_isolated": exp_info["cache_isolated"],
            "lesson_count": exp_info["lesson_count"],
        },
    }


def run_doctor() -> Dict[str, Any]:
    """Diagnose Python deps, CLI tools, OCR, Drive backends, 3 Core Pillars, Scientific Engines, and Experience Store."""
    sc.refresh_system_path()

    py_pkgs = [
        _check_python_pkg("openpyxl", "openpyxl", required=True),
        _check_python_pkg("PIL", "Pillow", required=False),
        _check_python_pkg("numpy", "numpy", required=False),
        _check_python_pkg("googleapiclient", "google-api-python-client", required=False),
        _check_python_pkg("google_auth_oauthlib", "google-auth-oauthlib", required=False),
    ]
    cli_tools = [
        _check_cli_tool("ffmpeg", "Audio/video processing"),
        _check_cli_tool("ffprobe", "Media metadata inspection"),
        _check_cli_tool("tesseract", "OCR engine"),
        _check_cli_tool("pdftotext", "PDF text extraction"),
        _check_cli_tool("pdfinfo", "PDF metadata inspection"),
        _check_cli_tool("pdftoppm", "PDF page rasterization"),
        _check_cli_tool("7z", "Archive inspection (ZIP/RAR/7Z)"),
        _check_cli_tool("git", "Git version control"),
        _check_cli_tool("gh", "GitHub CLI (PR, Releases, Repo)"),
    ]

    ocr_lang, ocr_prefix = sc.resolve_tesseract_lang(force_refresh=True)
    vie_file_exists = (sc.shared_tessdata_dir() / "vie.traineddata").exists() or (
        sc.tessdata_dir() / "vie.traineddata"
    ).exists()
    drive_info = sc.detect_drive_backends()
    gh_info = _check_gh()
    fonts_info = _check_fonts()
    ollama_info = check_ollama_embeddings()
    sci_info = check_scientific_engines()
    exp_info = check_experience_store()

    db_file = sc.db_path()
    idx_file = sc.index_path()
    db_stats: Dict[str, Any] = {"db_exists": db_file.exists(), "json_exists": idx_file.exists()}
    if db_file.exists():
        try:
            with sc.StorageDB(db_file) as db:
                st = db.stats_summary()
                db_stats.update(
                    {
                        "folders": st["total_folders"],
                        "files": st["total_files"],
                        "total_size": sc.human_size(st["total_bytes"]),
                        "db_size": sc.human_size(st["db_size_bytes"]),
                        "last_import_utc": st["last_import_utc"],
                    }
                )
        except Exception as exc:
            db_stats["error"] = str(exc)

    req_ok = all(p["ok"] for p in py_pkgs if p["required"])
    overall_ok = req_ok and bool(exp_info["cache_isolated"])
    reg = sc.get_vault_registry()
    vc = sc.active_vault()
    vault_info = {
        "total_vaults": len(reg.list_vaults()),
        "active": vc.to_dict() if vc is not None else None,
        "registry_path": str(reg.path),
    }

    return {
        "app_name": sc.APP_NAME,
        "app_short": sc.APP_SHORT,
        "version": __version__,
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "runtime_flavor": "python_ai_platform",
        "is_android_apk": False,
        "data_dir": str(sc.data_dir()),
        "overall_ok": overall_ok,
        "vaults": vault_info,
        "pillars": _build_pillars_health(db_stats, sci_info, ollama_info, exp_info),
        "scientific_engines": sci_info,
        "experience_store": exp_info,
        "python_packages": py_pkgs,
        "cli_tools": cli_tools,
        "ocr": {
            "ok": bool(ocr_lang),
            "lang": ocr_lang,
            "vietnamese_ready": ("vie" in (ocr_lang or "")),
            "vie_traineddata_downloaded": vie_file_exists,
            "tessdata_prefix": ocr_prefix or str(sc.shared_tessdata_dir()),
        },
        "fonts": fonts_info,
        "ollama_embeddings": ollama_info,
        "drive": drive_info,
        "github": gh_info,
        "storage_db": db_stats,
        "setup_plan": {"needs_setup": not req_ok},
    }


def _format_ollama_line(ollama: Dict[str, Any]) -> str:
    if ollama.get("recommended_ready"):
        ready_models = [
            m
            for m, flag in (("bge-m3", ollama.get("has_bge_m3")), ("nomic-embed-text", ollama.get("has_nomic_embed_text")))
            if flag
        ]
        return f"Ready ({', '.join(ready_models)} @ {ollama.get('base_url', OLLAMA_DEFAULT_URL)})"
    if ollama.get("reachable"):
        return f"Running ({ollama.get('base_url', OLLAMA_DEFAULT_URL)}), missing dense model -> run `{ollama.get('hint') or 'ollama pull bge-m3'}`"
    return f"Offline (fallback local_vi_nfc:256) -> install Ollama & run `{ollama.get('hint') or 'ollama pull bge-m3'}`"


def _format_pillars_section(res: Dict[str, Any]) -> List[str]:
    pillars = res.get("pillars") or {}
    sci = res.get("scientific_engines") or {}
    exp = res.get("experience_store") or {}
    lines = ["\n[Core Pillars & Experience Store]"]
    p1 = pillars.get("pillar_1_vault_explorer") or {}
    p2 = pillars.get("pillar_2_digitizer_studio") or {}
    p3 = pillars.get("pillar_3_knowledge_graph_rag") or {}
    lines.append(f"  - Pillar 1 (SQLite Vault Explorer) : {p1.get('status', 'unknown')} (files={p1.get('files_indexed', 0)})")
    lines.append(
        f"  - Pillar 2 (Digitizer Studio)      : {p2.get('status', 'unknown')} "
        f"(OMML={p2.get('formulas_omml_ready')}, translator={p2.get('translator_ready')}, visuals={p2.get('visuals_ready')})"
    )
    lines.append(
        f"  - Pillar 3 (GraphRAG v2)           : {p3.get('status', 'unknown')} "
        f"(backend={p3.get('embedding_backend')}, sqlite-vec={p3.get('sqlite_vec_installed')})"
    )
    if sci:
        opt = sci.get("optional_packages") or {}
        installed_opt = [k for k, v in opt.items() if isinstance(v, dict) and v.get("ok")]
        lines.append(
            "  - Scientific & Translation Extras  : "
            + (", ".join(installed_opt) if installed_opt else "builtin pure-Python fallbacks active")
        )
    if exp:
        iso_label = "ISOLATED" if exp.get("cache_isolated") else "CONFLICT (cache inside sync dir)"
        lines.append(
            f"  - Experience Store (ADR-006)       : dir={exp.get('experience_dir')} | "
            f"cache={exp.get('cache_dir')} [{iso_label}] | lessons={exp.get('lesson_count', 0)}"
        )
    return lines


def _format_packages_and_tools(res: Dict[str, Any]) -> List[str]:
    lines = ["\n[Python Packages]"]
    for p in res["python_packages"]:
        mark = "[OK]" if p["ok"] else ("[MISSING]" if p["required"] else "[OPT]")
        ver_txt = p["version"] if p["ok"] else "not installed"
        tag = "(required)" if p["required"] else "(optional)"
        lines.append(f"  {mark:9s} {p['name']:26s} {ver_txt:16s} {tag}")

    lines.append("\n[System CLI Tools]")
    for t in res["cli_tools"]:
        mark = "[OK]" if t["ok"] else "[OPT]"
        status_txt = t["path"] if t["ok"] else "not installed"
        lines.append(f"  {mark:9s} {t['name']:12s} {t['purpose']:34s} {status_txt}")
    return lines


def format_doctor_report(res: Dict[str, Any]) -> str:
    """Format doctor diagnostic results as clean plain-text report (zero emojis)."""
    vi = res.get("vaults") or {}
    act = vi.get("active")
    vault_line = (
        f"{act['slug']} ('{act['name']}' | {act['source_kind']} | mode={act['effective_mode']})"
        if act
        else "No active vault (run `kas vault add` to connect)"
    )
    drv = res["drive"]
    gh = res["github"]
    gh_line = (
        f"Authenticated ({gh['path']})"
        if gh.get("cli_authenticated")
        else (f"Installed ({gh['path']}), not authenticated" if gh.get("available") else "Not installed")
    )
    ocr = res["ocr"]
    ocr_vie = (
        "Ready"
        if ocr["vietnamese_ready"]
        else ("vie.traineddata present (install tesseract)" if ocr.get("vie_traineddata_downloaded") else "Missing vie.traineddata")
    )
    st = res["storage_db"]
    db_line = (
        f"{st.get('folders', 0)} folders | {st.get('files', 0)} files | {st.get('total_size', '0 B')} | DB={st.get('db_size', '0 B')}"
        if st.get("db_exists")
        else f"Not initialized (JSON={'present' if st.get('json_exists') else 'missing'})"
    )

    lines = [
        "==========================================================================",
        f"KARIUS ACADEMIC SYSTEM (KAS) v{res['version']} -- SYSTEM DIAGNOSTICS (DOCTOR)",
        "==========================================================================",
        f"- Python / OS           : {res['python']} ({res['platform']})",
        f"- Active Vault          : {vault_line} | Total vaults: {vi.get('total_vaults', 0)}",
        f"- Data Directory        : {res['data_dir']}",
        f"- Drive Backend         : selected={drv['selected']} (preference={drv['preference']})",
        f"- GitHub CLI (`gh`)     : {gh_line}",
        f"- OCR Tesseract         : {ocr['lang'] or 'Not installed'} | Vietnamese: {ocr_vie}",
        f"- Unicode Fonts         : {'OK' if res['fonts']['ok'] else 'Not found'}",
        f"- Ollama Embeddings     : {_format_ollama_line(res.get('ollama_embeddings') or {})}",
        f"- SQLite Store (WAL)    : {db_line}",
    ]
    lines.extend(_format_pillars_section(res))
    lines.extend(_format_packages_and_tools(res))
    lines.append("==========================================================================")
    lines.append(f"Overall Status: {'READY [PASS]' if res['overall_ok'] else 'NEEDS CONFIGURATION [WARN]'}")
    return "\n".join(lines)


def main(argv: List[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="kas doctor",
        description=f"System diagnostics for Karius Academic System (KAS) v{__version__}.",
        epilog=(
            "subcommands:\n"
            "  db-snapshot <output.db>   Create an online SQLite snapshot with SHA-256 verification\n"
            "  db-restore <snapshot.db>  Restore SQLite database after SHA-256 and integrity verification"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    ap.add_argument("--json", action="store_true", dest="as_json", help="Emit diagnostics as JSON")
    args = ap.parse_args(argv)
    res = run_doctor()
    if args.as_json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        sc.log(format_doctor_report(res))
    return 0 if res["overall_ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

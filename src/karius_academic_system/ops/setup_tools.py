"""Trình tự động cài đặt công cụ hệ thống, thư viện Python & dữ liệu OCR tiếng Việt (`kas setup`)."""

from __future__ import annotations

import argparse
import hashlib
import importlib
import importlib.metadata
import io
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import threading
import urllib.request
import uuid
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Set, Tuple

from karius_academic_system import APP_NAME, APP_SHORT, __version__
from karius_academic_system import core as sc
from karius_academic_system.core.tools_env import (
    add_dirs_to_windows_user_path,
    find_cli_tool,
    refresh_system_path,
    shared_tessdata_dir,
)

TESSDATA_FAST_BASE_URL = "https://github.com/tesseract-ocr/tessdata_fast/raw/main"
PYPI_JSON_URL_TEMPLATE = "https://pypi.org/pypi/{name}/json"


@dataclass(frozen=True)
class PythonPkgSpec:
    import_name: str
    pip_name: str
    group: str  # core | recommended | optional
    purpose: str
    android_apk_applicable: bool = True
    requires_native_wheel: bool = False


@dataclass(frozen=True)
class SystemToolSpec:
    id: str
    binaries: Tuple[str, ...]
    purpose: str
    winget_id: str
    apt_pkg: str
    termux_pkg: str = ""


PYTHON_PACKAGE_SPECS: Tuple[PythonPkgSpec, ...] = (
    PythonPkgSpec("openpyxl", "openpyxl", "core", "Đọc/ghi bảng tính Excel (.xlsx)"),
    PythonPkgSpec("googleapiclient", "google-api-python-client", "core", "Kết nối Google Drive API trực tiếp"),
    PythonPkgSpec("google_auth_oauthlib", "google-auth-oauthlib", "core", "Đăng nhập Google OAuth 2.0"),
    PythonPkgSpec("google_auth_httplib2", "google-auth-httplib2", "core", "Kênh HTTP xác thực Google API"),
    PythonPkgSpec(
        "PIL",
        "Pillow",
        "recommended",
        "Phân tích hình ảnh, EXIF, dHash/pHash, Contact Sheet",
        requires_native_wheel=True,
    ),
    PythonPkgSpec(
        "numpy",
        "numpy",
        "recommended",
        "Phân tích độ nét Laplacian, pHash & thống kê ảnh",
        requires_native_wheel=True,
    ),
    PythonPkgSpec(
        "fastapi",
        "fastapi",
        "recommended",
        "Web API hiệu năng cao (tự dự phòng --stdlib nếu SAC chặn)",
        android_apk_applicable=False,
    ),
    PythonPkgSpec(
        "uvicorn",
        "uvicorn",
        "recommended",
        "Máy chủ ASGI cho FastAPI",
        android_apk_applicable=False,
    ),
    PythonPkgSpec(
        "webview",
        "pywebview",
        "optional",
        "Cửa sổ Desktop gốc (không bắt buộc trên Windows 11 SAC)",
        android_apk_applicable=False,
    ),
)

SYSTEM_TOOL_SPECS: Tuple[SystemToolSpec, ...] = (
    SystemToolSpec("gh", ("gh",), "GitHub CLI (quản lý repo, PR, Releases)", "GitHub.cli", "gh", "gh"),
    SystemToolSpec("git", ("git",), "Quản lý phiên bản Git", "Git.Git", "git", "git"),
    SystemToolSpec("7z", ("7z",), "Kiểm tra tệp nén ZIP/RAR/7Z", "7zip.7zip", "p7zip-full", "p7zip"),
    SystemToolSpec("ffmpeg", ("ffmpeg", "ffprobe"), "Xử lý & đọc metadata âm thanh/video", "Gyan.FFmpeg", "ffmpeg", "ffmpeg"),
    SystemToolSpec("tesseract", ("tesseract",), "Nhận dạng chữ OCR (tiếng Việt & tiếng Anh)", "UB-Mannheim.TesseractOCR", "tesseract-ocr", "tesseract"),
    SystemToolSpec("poppler", ("pdftotext", "pdfinfo", "pdftoppm"), "Đọc văn bản & kết xuất ảnh trang PDF", "oschwartz10612.Poppler", "poppler-utils", "poppler"),
)

_SETUP_LOCK = threading.Lock()
_SETUP_JOBS: Dict[str, Dict[str, Any]] = {}
_LAST_SETUP_JOB_ID: str = ""


def detect_runtime_flavor() -> str:
    """Phân biệt môi trường đang chạy: `chaquopy_apk`, `termux`, hoặc `desktop_host`."""
    try:
        from karius_academic_system.web.android_bridge import detect_runtime_flavor as _detect

        return _detect()
    except Exception:
        return "desktop_host"


def android_site_packages_dir(*, create: bool = True) -> Path:
    """Thư mục lưu gói thuần Python cài bổ sung lúc chạy cho Android APK (`chaquopy_apk`)."""
    d = sc.data_dir() / "android_site_packages"
    if create:
        d.mkdir(parents=True, exist_ok=True)
    return d


def ensure_android_site_packages_on_path(*, create: bool = True) -> Path:
    """Đảm bảo thư mục gói bổ sung Android nằm trong `sys.path` để Python nạp được ngay."""
    d = android_site_packages_dir(create=create)
    if d.is_dir():
        d_str = str(d)
        if d_str not in sys.path:
            sys.path.insert(0, d_str)
    return d


def _in_virtualenv() -> bool:
    return bool(os.environ.get("VIRTUAL_ENV")) or (getattr(sys, "base_prefix", sys.prefix) != sys.prefix)


def probe_python_package(mod_name: str) -> Tuple[bool, str, bool]:
    """Kiểm tra gói Python có nạp được không. Trả về `(ok, version_or_reason, blocked_by_sac)`."""
    if detect_runtime_flavor() == "chaquopy_apk":
        ensure_android_site_packages_on_path(create=False)
    try:
        mod = importlib.import_module(mod_name)
        return True, str(getattr(mod, "__version__", "installed")), False
    except ImportError:
        return False, "", False
    except OSError as exc:
        # Windows Smart App Control thường trả WinError 4551 khi nạp .pyd/.dll chưa ký số
        return False, f"bị Smart App Control / OS chặn ({exc})", True


def _normalize_dist_name(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name.strip()).lower()


def _parse_ver_tuple(ver_str: str) -> Tuple[int, ...]:
    nums = re.findall(r"\d+", ver_str)
    return tuple(int(x) for x in nums[:3]) if nums else (0,)


def _check_requires_python(spec_expr: str) -> bool:
    """Kiểm tra sơ bộ `requires_python` (vd `>=3.8`, `<3.13`) với phiên bản Python hiện tại."""
    expr = (spec_expr or "").strip()
    if not expr:
        return True
    cur = (sys.version_info.major, sys.version_info.minor, sys.version_info.micro)
    for part in expr.split(","):
        part = part.strip()
        m = re.match(r"^(>=|<=|!=|==|>|<)\s*([0-9][0-9.]*)", part)
        if not m:
            continue
        op, raw_ver = m.group(1), m.group(2)
        target = _parse_ver_tuple(raw_ver)
        cur_cmp = cur[: len(target)]
        if op == ">=" and not (cur_cmp >= target):
            return False
        if op == "<=" and not (cur_cmp <= target):
            return False
        if op == ">" and not (cur_cmp > target):
            return False
        if op == "<" and not (cur_cmp < target):
            return False
        if op == "==" and not (cur_cmp == target):
            return False
        if op == "!=" and not (cur_cmp != target):
            return False
    return True


def _marker_applies_android(marker: str) -> bool:
    """Đánh giá môi trường PEP 508 tối giản cho Android/Linux (bỏ qua mọi `extra ==`)."""
    mk = (marker or "").strip()
    if not mk:
        return True
    # Bỏ qua mọi phụ thuộc tùy chọn (extra == '...')
    if re.search(r"\bextra\s*==", mk):
        return False
    # Loại phụ thuộc dành riêng Windows/macOS
    if re.search(r"""sys_platform\s*==\s*['"](win32|cygwin|darwin)['"]""", mk):
        return False
    if re.search(r"""platform_system\s*==\s*['"](Windows|Darwin)['"]""", mk):
        return False
    if re.search(r"""os_name\s*==\s*['"]nt['"]""", mk):
        return False
    # Kiểm tra ràng buộc python_version
    cur_py = (sys.version_info.major, sys.version_info.minor)
    for op, ver_s in re.findall(r"""python_version\s*(>=|<=|!=|==|>|<)\s*['"]([0-9.]+)['"]""", mk):
        tgt = _parse_ver_tuple(ver_s)
        cur_cmp = cur_py[: len(tgt)]
        if op == "<" and not (cur_cmp < tgt):
            return False
        if op == "<=" and not (cur_cmp <= tgt):
            return False
        if op == ">" and not (cur_cmp > tgt):
            return False
        if op == ">=" and not (cur_cmp >= tgt):
            return False
        if op == "==" and not (cur_cmp == tgt):
            return False
        if op == "!=" and not (cur_cmp != tgt):
            return False
    return True


def _parse_requires_dist(requires_dist: Sequence[str]) -> List[str]:
    deps: List[str] = []
    for raw in requires_dist or ():
        if ";" in raw:
            req_part, marker_part = raw.split(";", 1)
            if not _marker_applies_android(marker_part):
                continue
        else:
            req_part = raw
        m = re.match(r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)", req_part)
        if m:
            deps.append(m.group(1))
    return deps


def _pick_pure_python_wheel(meta: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Chọn tệp wheel thuần Python (`*-none-any.whl`) tương thích Python 3 từ JSON PyPI."""

    def _is_pure_py3_wheel(item: Dict[str, Any]) -> bool:
        if item.get("packagetype") != "bdist_wheel" or item.get("yanked"):
            return False
        fname = str(item.get("filename") or "")
        if not fname.endswith("-none-any.whl"):
            return False
        if not ("-py3-" in fname or "-py2.py3-" in fname):
            return False
        req_py = str(item.get("requires_python") or "")
        return _check_requires_python(req_py)

    for item in meta.get("urls") or ():
        if _is_pure_py3_wheel(item):
            return item

    # Dự phòng: tìm bản phát hành gần nhất có wheel thuần Python tương thích
    releases = meta.get("releases") or {}
    for ver in reversed(list(releases.keys())):
        if re.search(r"(a|b|rc|dev)\d*$", str(ver), re.IGNORECASE):
            continue
        for item in releases.get(ver) or ():
            if _is_pure_py3_wheel(item):
                return item
    return None


def _is_dist_installed(dist_name: str, site_dir: Path) -> bool:
    norm = _normalize_dist_name(dist_name)
    try:
        importlib.metadata.distribution(dist_name)
        return True
    except importlib.metadata.PackageNotFoundError:
        pass
    if site_dir.is_dir():
        for info_dir in site_dir.glob("*.dist-info"):
            base = info_dir.name.rsplit("-", 1)[0]
            if _normalize_dist_name(base) == norm:
                return True
    return False


def _extract_wheel_safely(whl_bytes: bytes, dest_dir: Path) -> None:
    dest_resolved = dest_dir.resolve()
    with zipfile.ZipFile(io.BytesIO(whl_bytes)) as zf:
        for info in zf.infolist():
            name = info.filename
            if not name or name.endswith("/"):
                continue
            # Bỏ qua thư mục scripts / headers không cần trong site-packages
            if ".data/" in name and not (".data/purelib/" in name or ".data/platlib/" in name):
                continue
            rel_name = name
            for prefix in (".data/purelib/", ".data/platlib/"):
                if prefix in rel_name:
                    rel_name = rel_name.split(prefix, 1)[1]
                    break
            target = (dest_dir / rel_name).resolve()
            if not target.is_relative_to(dest_resolved):
                raise ValueError(f"Đường dẫn không an toàn trong tệp wheel: {name}")
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info, "r") as src, open(target, "wb") as dst:
                shutil.copyfileobj(src, dst)


def _install_pure_python_wheel_android(
    pip_name: str,
    *,
    timeout: int = 45,
    max_packages: int = 45,
    log_cb: Optional[Callable[[str], None]] = None,
) -> Tuple[bool, str, List[str]]:
    """Tải & giải nén wheel thuần Python trực tiếp từ PyPI vào `android_site_packages` (không cần `pip` CLI)."""
    emit = log_cb or (lambda _m: None)
    site_dir = ensure_android_site_packages_on_path(create=True)
    queue: List[str] = [pip_name]
    visited: Set[str] = set()
    extracted: List[str] = []

    while queue:
        cur_name = queue.pop(0)
        norm = _normalize_dist_name(cur_name)
        if norm in visited:
            continue
        visited.add(norm)
        if len(visited) > max_packages:
            return False, f"Vượt giới hạn số gói phụ thuộc ({max_packages}) khi cài `{pip_name}`", extracted
        if norm != _normalize_dist_name(pip_name) and _is_dist_installed(cur_name, site_dir):
            continue

        meta_url = PYPI_JSON_URL_TEMPLATE.format(name=cur_name)
        try:
            req = urllib.request.Request(meta_url, headers={"User-Agent": f"{APP_SHORT}/{__version__}"})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                meta = json.loads(resp.read().decode("utf-8"))
        except Exception as exc:
            return False, f"Không truy vấn được PyPI cho `{cur_name}`: {exc}", extracted

        wheel = _pick_pure_python_wheel(meta)
        if not wheel:
            return (
                False,
                f"`{cur_name}` không có bản wheel thuần Python (`none-any.whl`) cho Android — cần bản `kas-android.apk` mới nhất",
                extracted,
            )

        whl_url = str(wheel.get("url") or "")
        whl_name = str(wheel.get("filename") or cur_name)
        expected_sha256 = str((wheel.get("digests") or {}).get("sha256") or "").strip().lower()
        try:
            wreq = urllib.request.Request(whl_url, headers={"User-Agent": f"{APP_SHORT}/{__version__}"})
            with urllib.request.urlopen(wreq, timeout=timeout) as wresp:
                whl_bytes = wresp.read()
        except Exception as exc:
            return False, f"Không tải được `{whl_name}`: {exc}", extracted

        if expected_sha256:
            actual_sha256 = hashlib.sha256(whl_bytes).hexdigest().lower()
            if actual_sha256 != expected_sha256:
                return False, f"Sai mã kiểm chứng SHA-256 cho `{whl_name}`", extracted

        try:
            _extract_wheel_safely(whl_bytes, site_dir)
        except Exception as exc:
            return False, f"Lỗi giải nén `{whl_name}`: {exc}", extracted

        extracted.append(whl_name)
        if norm != _normalize_dist_name(pip_name):
            emit(f"    + Đã nạp gói phụ thuộc thuần Python: `{whl_name}`")

        info_block = meta.get("info") or {}
        for dep in _parse_requires_dist(info_block.get("requires_dist") or ()):
            dep_norm = _normalize_dist_name(dep)
            if dep_norm not in visited and not _is_dist_installed(dep, site_dir):
                queue.append(dep)

    importlib.invalidate_caches()
    return True, f"Đã nạp {len(extracted)} gói wheel thuần Python vào {site_dir}", extracted


def download_ocr_traineddata(
    langs: Sequence[str] = ("vie", "eng"),
    *,
    force: bool = False,
    timeout: int = 45,
    log_cb: Optional[Callable[[str], None]] = None,
) -> Dict[str, Any]:
    """Tải dữ liệu OCR chính thức (`vie.traineddata`, `eng.traineddata`) vào `~/.local/share/kas/tessdata` (không cần Admin)."""
    emit = log_cb or (lambda _m: None)
    dest_dir = shared_tessdata_dir()
    downloaded: List[str] = []
    skipped: List[str] = []
    errors: List[str] = []

    for lang in langs:
        fname = f"{lang}.traineddata"
        target = dest_dir / fname
        if target.exists() and target.stat().st_size > 100_000 and not force:
            skipped.append(str(target))
            emit(f"  ✓ Đã có sẵn {fname} tại {target}")
            continue
        url = f"{TESSDATA_FAST_BASE_URL}/{fname}"
        emit(f"  ↓ Đang tải {fname} từ {url} ...")
        tmp = target.with_suffix(".traineddata.tmp")
        try:
            req = urllib.request.Request(url, headers={"User-Agent": f"{APP_SHORT}/{__version__}"})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = resp.read()
            if len(data) < 100_000:
                raise ValueError(f"Kích thước tệp tải về bất thường ({len(data)} bytes)")
            tmp.write_bytes(data)
            tmp.replace(target)
            downloaded.append(str(target))
            emit(f"  ✓ Đã tải {fname} ({sc.human_size(len(data))}) → {target}")
        except Exception as exc:
            try:
                if tmp.exists():
                    tmp.unlink()
            except OSError:
                pass
            msg = f"Không tải được {fname}: {exc}"
            errors.append(msg)
            emit(f"  ✗ {msg}")

    sc.reset_ocr_cache()
    return {
        "ok": len(errors) == 0,
        "tessdata_dir": str(dest_dir),
        "downloaded": downloaded,
        "skipped": skipped,
        "errors": errors,
    }


def _build_pip_install_cmd(pip_name: str, *, runtime_flavor: str = "") -> List[str]:
    flavor = runtime_flavor or detect_runtime_flavor()
    cmd = [sys.executable, "-m", "pip", "install", "--upgrade", "--no-warn-script-location"]
    if not _in_virtualenv() and flavor != "termux":
        cmd.append("--user")
    if os.name != "nt" and not _in_virtualenv() and flavor != "termux":
        # Tránh PEP 668 externally-managed-environment trên Debian/Ubuntu
        cmd.append("--break-system-packages")
    cmd.append(pip_name)
    return cmd


def install_python_packages(
    *,
    include_pywebview: bool = False,
    dry_run: bool = False,
    log_cb: Optional[Callable[[str], None]] = None,
) -> Dict[str, Any]:
    """Tự động cài các thư viện Python còn thiếu (hỗ trợ Windows/Linux/Termux qua pip & Android APK thuần wheel)."""
    emit = log_cb or (lambda _m: None)
    flavor = detect_runtime_flavor()
    is_android_apk = flavor == "chaquopy_apk"

    installed: List[str] = []
    already_ok: List[str] = []
    blocked_sac: List[str] = []
    skipped_platform: List[str] = []
    errors: List[str] = []

    if is_android_apk:
        ensure_android_site_packages_on_path(create=not dry_run)
        emit("  ℹ Môi trường Android APK gốc (Chaquopy Python 3.11 — không dùng pip CLI; tự động nạp wheel thuần Python từ PyPI).")

    for spec in PYTHON_PACKAGE_SPECS:
        if spec.group == "optional" and not include_pywebview:
            continue
        if is_android_apk and not spec.android_apk_applicable:
            skipped_platform.append(spec.pip_name)
            emit(f"  ○ Bỏ qua `{spec.pip_name}` (không cần trên Android APK — KAS chạy máy chủ `stdlib-http` nhúng & WebView gốc)")
            continue
        ok, ver, sac = probe_python_package(spec.import_name)
        if ok:
            already_ok.append(spec.pip_name)
            emit(f"  ✓ {spec.pip_name} ({ver}) đã sẵn sàng")
            continue
        if sac:
            blocked_sac.append(spec.pip_name)
            emit(f"  ⚠ {spec.pip_name}: {ver} — bỏ qua (KAS tự chạy dự phòng thuần Python)")
            continue

        if is_android_apk:
            if spec.requires_native_wheel:
                skipped_platform.append(spec.pip_name)
                emit(
                    f"  ℹ Bỏ qua `{spec.pip_name}` (thư viện biên dịch C/native — hãy cập nhật lên `kas-android.apk` bản mới nhất đã đóng gói sẵn `{spec.pip_name}`)"
                )
                continue
            if dry_run:
                emit(f"  [CHẠY THỬ] Tải wheel thuần Python `{spec.pip_name}` từ PyPI vào {android_site_packages_dir(create=False)}")
                installed.append(spec.pip_name)
                continue
            emit(f"  ↓ Đang tải & nạp wheel thuần Python `{spec.pip_name}` cho Android...")
            ok_whl, detail, _ = _install_pure_python_wheel_android(spec.pip_name, log_cb=emit)
            if not ok_whl:
                msg = f"Cài `{spec.pip_name}` trên Android thất bại: {detail}"
                errors.append(msg)
                emit(f"  ✗ {msg}")
                continue
            ok2, ver2, _ = probe_python_package(spec.import_name)
            if ok2:
                installed.append(spec.pip_name)
                emit(f"  ✓ Đã cài `{spec.pip_name}` ({ver2})")
            else:
                installed.append(spec.pip_name)
                emit(f"  ✓ Đã nạp `{spec.pip_name}` ({detail}; có hiệu lực đầy đủ sau khi khởi động lại KAS)")
            continue

        cmd = _build_pip_install_cmd(spec.pip_name, runtime_flavor=flavor)
        if dry_run:
            emit(f"  [CHẠY THỬ] {' '.join(cmd)}")
            installed.append(spec.pip_name)
            continue
        emit(f"  ↓ Đang cài thư viện Python `{spec.pip_name}`...")
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=240)
            if proc.returncode != 0 and "--break-system-packages" in cmd:
                # pip phiên bản cũ không có cờ --break-system-packages
                retry_cmd = [c for c in cmd if c != "--break-system-packages"]
                proc = subprocess.run(retry_cmd, capture_output=True, text=True, timeout=240)
            if proc.returncode != 0:
                tail = (proc.stderr or proc.stdout or "").strip().splitlines()[-1:] or ["mã lỗi " + str(proc.returncode)]
                msg = f"Cài `{spec.pip_name}` thất bại: {tail[0]}"
                errors.append(msg)
                emit(f"  ✗ {msg}")
                continue
            importlib.invalidate_caches()
            ok2, ver2, sac2 = probe_python_package(spec.import_name)
            if ok2:
                installed.append(spec.pip_name)
                emit(f"  ✓ Đã cài `{spec.pip_name}` ({ver2})")
            elif sac2:
                blocked_sac.append(spec.pip_name)
                emit(f"  ⚠ Đã cài `{spec.pip_name}` nhưng Windows Smart App Control chặn nạp .pyd — KAS sẽ tự dùng chế độ thuần Python.")
            else:
                installed.append(spec.pip_name)
                emit(f"  ✓ Đã cài `{spec.pip_name}` (có hiệu lực sau khi khởi động lại KAS)")
        except Exception as exc:
            msg = f"Lỗi khi cài `{spec.pip_name}`: {exc}"
            errors.append(msg)
            emit(f"  ✗ {msg}")

    return {
        "ok": len(errors) == 0,
        "runtime_flavor": flavor,
        "installed": installed,
        "already_ok": already_ok,
        "blocked_sac": blocked_sac,
        "skipped_platform": skipped_platform,
        "errors": errors,
    }


def _detect_pkg_manager() -> str:
    flavor = detect_runtime_flavor()
    if flavor == "chaquopy_apk":
        return "android_sandbox"
    if flavor == "termux" and shutil.which("pkg"):
        return "pkg"
    if os.name == "nt":
        return "winget" if find_cli_tool("winget") else ""
    if shutil.which("apt-get"):
        return "apt"
    return ""


def _tool_install_command(pkg_mgr: str, spec: SystemToolSpec) -> Optional[List[str]]:
    if pkg_mgr == "winget" and spec.winget_id:
        return [
            "winget",
            "install",
            "--exact",
            "--id",
            spec.winget_id,
            "--accept-package-agreements",
            "--accept-source-agreements",
            "--disable-interactivity",
            "--silent",
        ]
    if pkg_mgr == "pkg" and spec.termux_pkg:
        return ["pkg", "install", "-y", spec.termux_pkg]
    if pkg_mgr == "apt" and spec.apt_pkg:
        if hasattr(os, "geteuid") and os.geteuid() == 0:
            return ["apt-get", "install", "-y", spec.apt_pkg]
    return None


def install_system_tools(
    *,
    dry_run: bool = False,
    log_cb: Optional[Callable[[str], None]] = None,
) -> Dict[str, Any]:
    """Tự động cài công cụ hệ thống còn thiếu (`gh`, `git`, `7z`, `ffmpeg`, `tesseract`, `poppler`) & tự cập nhật PATH."""
    emit = log_cb or (lambda _m: None)
    refresh_system_path()

    flavor = detect_runtime_flavor()
    pkg_mgr = _detect_pkg_manager()
    already_ok: List[str] = []
    installed: List[str] = []
    skipped_manual: List[str] = []
    errors: List[str] = []

    missing_specs: List[SystemToolSpec] = []
    for spec in SYSTEM_TOOL_SPECS:
        if all(bool(find_cli_tool(b, refresh=False)) for b in spec.binaries):
            already_ok.append(spec.id)
            emit(f"  ✓ {spec.id} ({', '.join(spec.binaries)}) đã có sẵn")
        else:
            missing_specs.append(spec)

    if not missing_specs:
        return {
            "ok": True,
            "package_manager": pkg_mgr,
            "unsupported_on_platform": False,
            "installed": [],
            "already_ok": already_ok,
            "skipped_manual": [],
            "persisted_path_dirs": [],
            "errors": [],
        }

    if flavor == "chaquopy_apk":
        note = (
            "Ứng dụng Android APK chạy trong hộp cát bảo mật Android (SELinux/W^X) nên không thể cài trực tiếp "
            "các công cụ CLI máy tính (gh, git, 7z, ffmpeg, tesseract, poppler)."
        )
        emit(f"  ℹ {note}")
        emit("    • GitHub: Kết nối bằng GitHub PAT trong Cài đặt → Tài khoản & Kết nối (không cần `gh` CLI).")
        emit("    • OCR / PDF / Âm thanh-Video nặng: Ghép nối PC qua Wi-Fi LAN (`kas android serve`) hoặc dùng AI Vision trong Studio.")
        emit("    • Nếu cần toàn bộ công cụ CLI ngay trên điện thoại: Cài bản Android Termux (`pkg install python git gh tesseract ffmpeg p7zip poppler`).")
        return {
            "ok": True,
            "package_manager": "android_sandbox",
            "unsupported_on_platform": True,
            "note": note,
            "installed": [],
            "already_ok": already_ok,
            "skipped_manual": [s.id for s in missing_specs],
            "persisted_path_dirs": [],
            "errors": [],
        }

    if not pkg_mgr:
        msg = "Không tìm thấy trình quản lý gói tự động (winget/apt/pkg). Vui lòng cài thủ công các công cụ còn thiếu."
        emit(f"  ⚠ {msg}")
        return {
            "ok": False,
            "package_manager": "",
            "unsupported_on_platform": False,
            "installed": [],
            "already_ok": already_ok,
            "skipped_manual": [s.id for s in missing_specs],
            "persisted_path_dirs": [],
            "errors": [msg],
        }

    for spec in missing_specs:
        cmd = _tool_install_command(pkg_mgr, spec)
        if not cmd:
            skipped_manual.append(spec.id)
            emit(f"  ○ Bỏ qua `{spec.id}` (cần quyền quản trị / cài thủ công trên {platform.system()}: {spec.apt_pkg})")
            continue
        if dry_run:
            emit(f"  [CHẠY THỬ] {' '.join(cmd)}")
            installed.append(spec.id)
            continue
        emit(f"  ↓ Đang cài `{spec.id}` qua `{pkg_mgr}` ({spec.purpose})...")
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=420)
            # WinGet có thể trả mã -1978335189 (0x8A15002B: đã cài sẵn phiên bản mới nhất)
            if proc.returncode in (0, -1978335189, 2316632107):
                installed.append(spec.id)
                emit(f"  ✓ Hoàn tất cài đặt `{spec.id}`")
            else:
                lines = [ln.strip() for ln in (proc.stdout + "\n" + proc.stderr).splitlines() if ln.strip()]
                tail = lines[-1] if lines else f"mã lỗi {proc.returncode}"
                msg = f"Cài `{spec.id}` qua `{pkg_mgr}` thất bại: {tail}"
                errors.append(msg)
                emit(f"  ✗ {msg}")
        except Exception as exc:
            msg = f"Lỗi cài `{spec.id}`: {exc}"
            errors.append(msg)
            emit(f"  ✗ {msg}")

    # Tự động quét lại WinGet/Program Files & ghi bền vững vào User PATH trên Windows
    persisted_dirs: List[str] = []
    if not dry_run:
        refresh_system_path()
        discovered_dirs: List[str] = []
        for spec in SYSTEM_TOOL_SPECS:
            for b in spec.binaries:
                found = find_cli_tool(b, refresh=False)
                if found:
                    parent = str(Path(found).parent)
                    if parent not in discovered_dirs:
                        discovered_dirs.append(parent)
        if os.name == "nt" and discovered_dirs:
            persisted_dirs = add_dirs_to_windows_user_path(discovered_dirs)
            if persisted_dirs:
                emit(f"  ✓ Đã tự thêm {len(persisted_dirs)} thư mục công cụ vào PATH Windows: {', '.join(persisted_dirs)}")
        sc.reset_ocr_cache()

    return {
        "ok": len(errors) == 0,
        "package_manager": pkg_mgr,
        "unsupported_on_platform": False,
        "installed": installed,
        "already_ok": already_ok,
        "skipped_manual": skipped_manual,
        "persisted_path_dirs": persisted_dirs,
        "errors": errors,
    }


def build_setup_plan() -> Dict[str, Any]:
    """Lập danh sách các thành phần còn thiếu có thể tự động cài đặt ngay."""
    refresh_system_path()
    flavor = detect_runtime_flavor()
    is_android_apk = flavor == "chaquopy_apk"

    missing_py = []
    sac_blocked_py = []
    skipped_platform_py = []
    apk_native_update_py = []
    for spec in PYTHON_PACKAGE_SPECS:
        if spec.group == "optional":
            continue
        if is_android_apk and not spec.android_apk_applicable:
            skipped_platform_py.append(spec.pip_name)
            continue
        ok, _ver, sac = probe_python_package(spec.import_name)
        if not ok:
            if sac:
                sac_blocked_py.append(spec.pip_name)
            elif is_android_apk and spec.requires_native_wheel:
                apk_native_update_py.append({"name": spec.pip_name, "group": spec.group, "purpose": spec.purpose})
            else:
                missing_py.append({"name": spec.pip_name, "group": spec.group, "purpose": spec.purpose})

    missing_tools = []
    platform_unavailable_tools = []
    for spec in SYSTEM_TOOL_SPECS:
        missing_bins = [b for b in spec.binaries if not find_cli_tool(b, refresh=False)]
        if missing_bins:
            entry = {
                "id": spec.id,
                "missing_binaries": missing_bins,
                "purpose": spec.purpose,
                "winget_id": spec.winget_id,
                "apt_pkg": spec.apt_pkg,
                "termux_pkg": spec.termux_pkg,
            }
            if is_android_apk:
                platform_unavailable_tools.append(entry)
            else:
                missing_tools.append(entry)

    td = shared_tessdata_dir()
    missing_ocr_files = [f"{lg}.traineddata" for lg in ("vie", "eng") if not (td / f"{lg}.traineddata").exists()]

    return {
        "platform": platform.system(),
        "runtime_flavor": flavor,
        "is_android_apk": is_android_apk,
        "package_manager": _detect_pkg_manager(),
        "tessdata_dir": str(td),
        "missing_python": missing_py,
        "sac_blocked_python": sac_blocked_py,
        "skipped_platform_python": skipped_platform_py,
        "apk_native_update_python": apk_native_update_py,
        "missing_tools": missing_tools,
        "platform_unavailable_tools": platform_unavailable_tools,
        "missing_ocr_files": missing_ocr_files,
        "needs_setup": bool(missing_py or missing_tools or missing_ocr_files),
    }


def run_auto_setup(
    *,
    install_python: bool = True,
    install_tools: bool = True,
    install_ocr_data: bool = True,
    include_pywebview: bool = False,
    dry_run: bool = False,
    log_cb: Optional[Callable[[str], None]] = None,
) -> Dict[str, Any]:
    """Thực thi quy trình tự động cài đặt trọn bộ công cụ, thư viện Python và dữ liệu OCR tiếng Việt."""
    logs: List[str] = []

    def _emit(msg: str) -> None:
        logs.append(msg)
        if log_cb:
            log_cb(msg)

    flavor = detect_runtime_flavor()
    _emit(f"=== {APP_NAME} ({APP_SHORT}) v{__version__} — TỰ ĐỘNG CÀI ĐẶT CÔNG CỤ & THƯ VIỆN ===")
    result: Dict[str, Any] = {
        "ok": True,
        "dry_run": dry_run,
        "runtime_flavor": flavor,
        "started_utc": sc.now_utc_iso(),
        "python": None,
        "tools": None,
        "ocr_data": None,
        "logs": logs,
    }

    if install_python:
        _emit("\n[1/3] Kiểm tra & cài đặt thư viện Python...")
        py_res = install_python_packages(include_pywebview=include_pywebview, dry_run=dry_run, log_cb=_emit)
        result["python"] = py_res
        if not py_res["ok"]:
            result["ok"] = False

    if install_tools:
        _emit("\n[2/3] Kiểm tra & cài đặt công cụ hệ thống (gh, git, 7z, ffmpeg, tesseract, poppler)...")
        tl_res = install_system_tools(dry_run=dry_run, log_cb=_emit)
        result["tools"] = tl_res
        if not tl_res["ok"]:
            result["ok"] = False

    if install_ocr_data:
        _emit("\n[3/3] Kiểm tra & tải dữ liệu OCR Tiếng Việt + Tiếng Anh (vie.traineddata, eng.traineddata)...")
        if dry_run:
            _emit(f"  [CHẠY THỬ] Tải vie.traineddata & eng.traineddata vào {shared_tessdata_dir()}")
            result["ocr_data"] = {"ok": True, "tessdata_dir": str(shared_tessdata_dir()), "downloaded": ["vie", "eng"], "skipped": [], "errors": []}
        else:
            ocr_res = download_ocr_traineddata(("vie", "eng"), log_cb=_emit)
            result["ocr_data"] = ocr_res
            if not ocr_res["ok"]:
                result["ok"] = False

    result["finished_utc"] = sc.now_utc_iso()
    _emit("\n=== HOÀN TẤT TỰ ĐỘNG CÀI ĐẶT ===")
    return result


def start_setup_job(
    *,
    install_python: bool = True,
    install_tools: bool = True,
    install_ocr_data: bool = True,
    include_pywebview: bool = False,
    dry_run: bool = False,
) -> Tuple[int, Dict[str, Any]]:
    """Khởi chạy nền tác vụ tự động cài đặt để Web/Desktop UI theo dõi trực tiếp theo thời gian thực."""
    global _LAST_SETUP_JOB_ID
    with _SETUP_LOCK:
        for existing in _SETUP_JOBS.values():
            if existing["status"] == "running":
                return 200, dict(existing)
        jid = uuid.uuid4().hex[:10]
        job: Dict[str, Any] = {
            "id": jid,
            "status": "running",
            "started_utc": sc.now_utc_iso(),
            "finished_utc": "",
            "ok": None,
            "logs": [],
            "result": None,
        }
        _SETUP_JOBS[jid] = job
        _LAST_SETUP_JOB_ID = jid

    def _cb(line: str) -> None:
        with _SETUP_LOCK:
            _SETUP_JOBS[jid]["logs"].append(line)

    def _worker() -> None:
        try:
            res = run_auto_setup(
                install_python=install_python,
                install_tools=install_tools,
                install_ocr_data=install_ocr_data,
                include_pywebview=include_pywebview,
                dry_run=dry_run,
                log_cb=_cb,
            )
            with _SETUP_LOCK:
                _SETUP_JOBS[jid].update({
                    "status": "done" if res.get("ok") else "done_with_warnings",
                    "ok": bool(res.get("ok")),
                    "finished_utc": sc.now_utc_iso(),
                    "result": res,
                })
        except Exception as exc:
            with _SETUP_LOCK:
                _SETUP_JOBS[jid]["logs"].append(f"[LỖI] {exc}")
                _SETUP_JOBS[jid].update({
                    "status": "failed",
                    "ok": False,
                    "finished_utc": sc.now_utc_iso(),
                })

    threading.Thread(target=_worker, daemon=True).start()
    return 200, dict(job)


def get_setup_job(job_id: str) -> Optional[Dict[str, Any]]:
    with _SETUP_LOCK:
        j = _SETUP_JOBS.get(job_id)
        if not j:
            return None
        out = dict(j)
        out["logs"] = list(j["logs"])
        return out


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(
        prog="kas setup",
        description=f"Tự động cài đặt công cụ hệ thống, thư viện Python & OCR tiếng Việt cho {APP_NAME} ({APP_SHORT}).",
    )
    ap.add_argument("--python", action="store_true", help="Chỉ cài thư viện Python còn thiếu")
    ap.add_argument("--tools", action="store_true", help="Chỉ cài công cụ hệ thống (gh, git, 7z, ffmpeg, tesseract, poppler)")
    ap.add_argument("--ocr-data", action="store_true", help="Chỉ tải dữ liệu OCR tiếng Việt & tiếng Anh (vie+eng)")
    ap.add_argument("--include-pywebview", action="store_true", help="Cài thêm pywebview (không cần trên Windows 11 SAC)")
    ap.add_argument("--chay-thu", "--dry-run", action="store_true", dest="dry_run", help="Chỉ hiển thị lệnh sẽ chạy, không cài thật")
    ap.add_argument("--json", action="store_true", dest="as_json", help="Xuất kết quả dạng JSON")
    args = ap.parse_args(argv)

    any_specific = args.python or args.tools or args.ocr_data
    do_py = args.python if any_specific else True
    do_tools = args.tools if any_specific else True
    do_ocr = args.ocr_data if any_specific else True

    res = run_auto_setup(
        install_python=do_py,
        install_tools=do_tools,
        install_ocr_data=do_ocr,
        include_pywebview=args.include_pywebview,
        dry_run=args.dry_run,
        log_cb=(None if args.as_json else sc.log),
    )
    if args.as_json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())

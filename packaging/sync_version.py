#!/usr/bin/env python3
"""Single Source of Truth đồng bộ phiên bản KAS trên mọi nền tảng (Python, Web/PWA, Android APK, Windows SAC).

Cách dùng:
- Kiểm tra tính đồng nhất trong CI (không sửa tệp):
    python3 packaging/sync_version.py --check
- Đồng bộ phiên bản từ `pyproject.toml` ra toàn bộ tệp đích:
    python3 packaging/sync_version.py
- Nâng phiên bản đồng loạt lên `X.Y.Z`:
    python3 packaging/sync_version.py --set 2.4.0
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import tomllib
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, List, Tuple

REPO_ROOT = Path(__file__).resolve().parent.parent
SEMVER_RE = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")


def parse_semver(ver: str) -> Tuple[int, int, int]:
    m = SEMVER_RE.match((ver or "").strip())
    if not m:
        raise ValueError(f"Phiên bản không đúng định dạng SemVer X.Y.Z: `{ver}`")
    return int(m.group(1)), int(m.group(2)), int(m.group(3))


def compute_android_version_code(ver: str) -> int:
    maj, mn, pt = parse_semver(ver)
    return maj * 10000 + mn * 100 + pt


def read_pyproject_version(root: Path = REPO_ROOT) -> str:
    data = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
    ver = str(data["project"]["version"]).strip()
    parse_semver(ver)
    return ver


def _regex_replace_all(text: str, pattern: str, repl: str) -> str:
    return re.sub(pattern, repl, text, flags=re.MULTILINE)


def _sync_website_release_fallback_json(text: str, ver: str, vcode: int) -> str:
    """Cập nhật có cấu trúc `website/data/release-fallback.json` (bảo toàn metadata SHA-256 & định dạng JSON)."""
    data: Any = json.loads(text)
    if not isinstance(data, dict):
        return text
    data["tag_name"] = f"v{ver}"
    if isinstance(data.get("name"), str):
        data["name"] = _regex_replace_all(data["name"], r"KAS v\d+\.\d+\.\d+", f"KAS v{ver}")
    if isinstance(data.get("html_url"), str):
        data["html_url"] = _regex_replace_all(data["html_url"], r"/releases/tag/v\d+\.\d+\.\d+", f"/releases/tag/v{ver}")
    cert = data.get("android_cert")
    if isinstance(cert, dict) and "version_code" in cert:
        cert["version_code"] = vcode
    assets = data.get("assets")
    if isinstance(assets, list):
        for asset in assets:
            if not isinstance(asset, dict):
                continue
            if isinstance(asset.get("name"), str):
                asset["name"] = _regex_replace_all(
                    asset["name"], r"karius_academic_system-\d+\.\d+\.\d+", f"karius_academic_system-{ver}"
                )
            if isinstance(asset.get("browser_download_url"), str):
                url = _regex_replace_all(
                    asset["browser_download_url"],
                    r"/releases/download/v\d+\.\d+\.\d+/",
                    f"/releases/download/v{ver}/",
                )
                asset["browser_download_url"] = _regex_replace_all(
                    url, r"karius_academic_system-\d+\.\d+\.\d+", f"karius_academic_system-{ver}"
                )
    eol = "\r\n" if "\r\n" in text else "\n"
    rendered = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
    return rendered.replace("\n", eol) if eol != "\n" else rendered


def _sync_website_prose_versions(text: str, ver: str, vcode: int) -> str:
    """Đồng bộ số phiên bản hiện hành trong HTML/i18n của `website/` mà không làm hỏng mốc lịch sử `v1.9.0`."""
    s = _regex_replace_all(text, r"KAS v\d+\.\d+\.\d+", f"KAS v{ver}")
    s = _regex_replace_all(s, r'class="brand-ver">v\d+\.\d+\.\d+<', f'class="brand-ver">v{ver}<')
    s = _regex_replace_all(
        s,
        r'(id="releaseVersionBadge"[^>]*>)v\d+\.\d+\.\d+',
        rf"\g<1>v{ver}",
    )
    s = _regex_replace_all(s, r'"softwareVersion":\s*"\d+\.\d+\.\d+"', f'"softwareVersion": "{ver}"')
    s = _regex_replace_all(s, r"/releases/(tag|download)/v\d+\.\d+\.\d+", rf"/releases/\1/v{ver}")
    s = _regex_replace_all(s, r"karius-academic-system\.git@v\d+\.\d+\.\d+", f"karius-academic-system.git@v{ver}")
    s = _regex_replace_all(s, r"versionCode \d+", f"versionCode {vcode}")
    s = _regex_replace_all(s, r"\(v\d{5}\)", f"(v{vcode})")
    s = _regex_replace_all(s, r"(→|đến|through|to) v\d+\.\d+\.\d+", rf"\1 v{ver}")
    s = _regex_replace_all(s, r"TRỤ CỘT KIẾN TRÚC v\d+\.\d+\.\d+", f"TRỤ CỘT KIẾN TRÚC v{ver}")
    s = _regex_replace_all(s, r"ARCHITECTURAL PILLARS · v\d+\.\d+\.\d+", f"ARCHITECTURAL PILLARS · v{ver}")
    s = _regex_replace_all(s, r"(chuẩn|verified) v\d+\.\d+\.\d+", rf"\1 v{ver}")
    return s


def _compute_expected_contents(root: Path, ver: str) -> List[Tuple[Path, bytes, bool]]:
    """Trả về danh sách `(path, expected_bytes, enforce_ascii_crlf)` cho mọi tệp mang số phiên bản."""
    maj, mn, pt = parse_semver(ver)
    vcode = compute_android_version_code(ver)
    out: List[Tuple[Path, bytes, bool]] = []

    def _plan_utf8(rel: str, transform) -> None:
        p = root / rel
        if not p.is_file():
            return
        with p.open("r", encoding="utf-8", newline="") as fh:
            cur = fh.read()
        nxt = transform(cur)
        out.append((p, nxt.encode("utf-8"), False))

    def _plan_ascii_crlf(rel: str, transform) -> None:
        p = root / rel
        if not p.is_file():
            return
        raw = p.read_bytes()
        cur = raw.decode("ascii")
        nxt = transform(cur).replace("\r\n", "\n").replace("\n", "\r\n")
        out.append((p, nxt.encode("ascii"), True))

    # 1. pyproject.toml
    _plan_utf8(
        "pyproject.toml",
        lambda s: _regex_replace_all(s, r'^version\s*=\s*"\d+\.\d+\.\d+"', f'version = "{ver}"'),
    )
    # 2. src/karius_academic_system/__init__.py
    _plan_utf8(
        "src/karius_academic_system/__init__.py",
        lambda s: _regex_replace_all(
            _regex_replace_all(s, r'^__version__\s*=\s*"\d+\.\d+\.\d+"', f'__version__ = "{ver}"'),
            r"KAS\) v\d+\.\d+\.\d+",
            f"KAS) v{ver}",
        ),
    )
    # 3. src/karius_academic_system/data/kas_config.json
    _plan_utf8(
        "src/karius_academic_system/data/kas_config.json",
        lambda s: _regex_replace_all(s, r'"version":\s*"\d+\.\d+\.\d+"', f'"version": "{ver}"'),
    )
    # 4. Web UI index.html & sw.js
    _plan_utf8(
        "src/karius_academic_system/web/static/index.html",
        lambda s: _regex_replace_all(
            _regex_replace_all(
                _regex_replace_all(s, r"Karius Academic System v\d+\.\d+\.\d+", f"Karius Academic System v{ver}"),
                r"\?v=\d+\.\d+\.\d+",
                f"?v={ver}",
            ),
            r'id="verTag">v\d+\.\d+\.\d+<',
            f'id="verTag">v{ver}<',
        ),
    )
    _plan_utf8(
        "src/karius_academic_system/web/static/sw.js",
        lambda s: _regex_replace_all(
            _regex_replace_all(
                _regex_replace_all(s, r"KAS\) v\d+\.\d+\.\d+", f"KAS) v{ver}"),
                r"kas-pwa-v\d+\.\d+\.\d+",
                f"kas-pwa-v{ver}",
            ),
            r"\?v=\d+\.\d+\.\d+",
            f"?v={ver}",
        ),
    )
    # 5. Android APK build.gradle, MainActivity.java, kas_android_boot.py, install_android_termux.sh
    _plan_utf8(
        "packaging/android/app/build.gradle",
        lambda s: _regex_replace_all(
            _regex_replace_all(s, r"versionCode\s+\d+", f"versionCode {vcode}"),
            r'versionName\s+"\d+\.\d+\.\d+"',
            f'versionName "{ver}"',
        ),
    )
    _plan_utf8(
        "packaging/android/app/src/main/java/io/github/kariusnocr/kas/MainActivity.java",
        lambda s: _regex_replace_all(s, r'KAS_VERSION\s*=\s*"\d+\.\d+\.\d+"', f'KAS_VERSION = "{ver}"'),
    )
    _plan_utf8(
        "packaging/android/app/src/main/python/kas_android_boot.py",
        lambda s: _regex_replace_all(s, r"KAS v\d+\.\d+\.\d+", f"KAS v{ver}"),
    )
    _plan_utf8(
        "packaging/android/install_android_termux.sh",
        lambda s: _regex_replace_all(s, r"KAS\) v\d+\.\d+\.\d+", f"KAS) v{ver}"),
    )
    # 6. Windows version info + SAC-safe scripts (100% pure 7-bit ASCII + CRLF)
    _plan_utf8(
        "packaging/windows_version_info.txt",
        lambda s: _regex_replace_all(
            _regex_replace_all(
                _regex_replace_all(
                    _regex_replace_all(s, r"filevers=\(\d+,\s*\d+,\s*\d+,\s*0\)", f"filevers=({maj}, {mn}, {pt}, 0)"),
                    r"prodvers=\(\d+,\s*\d+,\s*\d+,\s*0\)",
                    f"prodvers=({maj}, {mn}, {pt}, 0)",
                ),
                r"u'FileVersion',\s*u'\d+\.\d+\.\d+\.0'",
                f"u'FileVersion', u'{ver}.0'",
            ),
            r"u'ProductVersion',\s*u'\d+\.\d+\.\d+'",
            f"u'ProductVersion', u'{ver}'",
        ),
    )
    _plan_ascii_crlf(
        "packaging/windows/install_windows_sac_safe.ps1",
        lambda s: _regex_replace_all(
            _regex_replace_all(s, r"KAS\) v\d+\.\d+\.\d+", f"KAS) v{ver}"),
            r'(\$Version\s*=\s*")\d+\.\d+\.\d+(")',
            rf"\g<1>{ver}\g<2>",
        ),
    )
    _plan_ascii_crlf(
        "packaging/windows/Cai_Dat_KAS_Windows11.cmd",
        lambda s: _regex_replace_all(s, r"KAS\) v\d+\.\d+\.\d+", f"KAS) v{ver}"),
    )
    _plan_ascii_crlf(
        "packaging/windows/Go_Cai_Dat_KAS_Windows11.cmd",
        lambda s: _regex_replace_all(s, r"KAS\) v\d+\.\d+\.\d+", f"KAS) v{ver}"),
    )
    _plan_utf8(
        "packaging/windows/README_WINDOWS_SAC.txt",
        lambda s: _regex_replace_all(s, r"KAS\) v\d+\.\d+\.\d+", f"KAS) v{ver}"),
    )

    # 7. Official GitHub Pages Website (`website/`) — Single Source of Truth
    _plan_utf8(
        "website/data/release-fallback.json",
        lambda s: _sync_website_release_fallback_json(s, ver, vcode),
    )
    _plan_utf8(
        "website/data/mcp-tools.json",
        lambda s: _regex_replace_all(s, r'"version":\s*"\d+\.\d+\.\d+"', f'"version": "{ver}"'),
    )
    _plan_utf8(
        "website/data/cli-commands.json",
        lambda s: _regex_replace_all(
            _regex_replace_all(
                _regex_replace_all(s, r'^(\s*"version":\s*")\d+\.\d+\.\d+(")', rf"\g<1>{ver}\g<2>"),
                r"(hiện hành )\(v\d+\.\d+\.\d+\)",
                rf"\1(v{ver})",
            ),
            r"(installed KAS version )\(v\d+\.\d+\.\d+\)",
            rf"\1(v{ver})",
        ),
    )
    for html_rel in (
        "website/index.html",
        "website/download.html",
        "website/docs.html",
        "website/changelog.html",
    ):
        _plan_utf8(html_rel, lambda s: _sync_website_prose_versions(s, ver, vcode))

    for i18n_rel in (
        "website/data/i18n-common.js",
        "website/data/i18n-home.js",
        "website/data/i18n-download.js",
        "website/data/i18n-docs.js",
        "website/data/i18n-changelog.js",
    ):
        _plan_utf8(i18n_rel, lambda s: _sync_website_prose_versions(s, ver, vcode))

    _plan_utf8(
        "website/js/releases.js",
        lambda s: _regex_replace_all(
            _regex_replace_all(s, r"KAS v\d+\.\d+\.\d+", f"KAS v{ver}"),
            r'(release\?\.tag_name \|\| ")v\d+\.\d+\.\d+(")',
            rf"\g<1>v{ver}\g<2>",
        ),
    )
    _plan_utf8(
        "website/js/workspace-preview.js",
        lambda s: _regex_replace_all(
            _regex_replace_all(
                _regex_replace_all(
                    _regex_replace_all(
                        _regex_replace_all(s, r"KAS v\d+\.\d+\.\d+", f"KAS v{ver}"),
                        r"APK v\d+\.\d+\.\d+",
                        f"APK v{ver}",
                    ),
                    r"\(v\d+\.\d+\.\d+\)",
                    f"(v{ver})",
                ),
                r"versionCode \d+",
                f"versionCode {vcode}",
            ),
            r"· v\d{5}\)",
            f"· v{vcode})",
        ),
    )
    for header_rel in (
        "website/js/changelog.js",
        "website/js/cli-explorer.js",
        "website/js/i18n.js",
        "website/js/mcp-config.js",
        "website/js/nav.js",
        "website/js/theme.js",
        "website/js/v6-simulator.js",
        "website/css/base.css",
        "website/css/changelog.css",
        "website/css/components.css",
        "website/css/docs.css",
        "website/css/download.css",
        "website/css/home.css",
        "website/css/tokens.css",
    ):
        _plan_utf8(header_rel, lambda s: _regex_replace_all(s, r"KAS v\d+\.\d+\.\d+", f"KAS v{ver}"))

    _plan_utf8(
        "website/assets/og-card.svg",
        lambda s: _regex_replace_all(
            _regex_replace_all(s, r"KAS v\d+\.\d+\.\d+", f"KAS v{ver}"),
            r"RELEASE v\d+\.\d+\.\d+",
            f"RELEASE v{ver}",
        ),
    )

    # 8. Tài liệu kỹ thuật & hướng dẫn chính thức (`docs/*.md` — ADR-01 chống trôi dạt phiên bản tài liệu)
    def _sync_doc_header_version(s: str) -> str:
        # Chỉ đồng bộ 8 dòng đầu tiêu đề/siêu dữ liệu để không làm thay đổi bảng lịch sử phiên bản cũ trong nội dung
        lines = s.splitlines(keepends=True)
        head = "".join(lines[:8])
        tail = "".join(lines[8:])
        head = _regex_replace_all(head, r"KAS `v\d+\.\d+\.\d+`", f"KAS `v{ver}`")
        head = _regex_replace_all(head, r"KAS v\d+\.\d+\.\d+", f"KAS v{ver}")
        head = _regex_replace_all(head, r"versionCode \d+", f"versionCode {vcode}")
        return head + tail

    for doc_rel in (
        "docs/DEVELOPER_GUIDE.md",
        "docs/USER_GUIDE.md",
        "docs/Tổng Quan Hệ Thống - Quản Lý.md",
        "docs/Hướng Dẫn Cài Đặt Phần Mềm - Storage.md",
        "docs/Tổng Quan Hệ Thống - Quy Ước Danh Mục V7.md",
    ):
        _plan_utf8(doc_rel, _sync_doc_header_version)

    return out


def verify_guardrails(root: Path = REPO_ROOT) -> List[str]:
    """Kiểm tra thêm các nguyên tắc bất biến (ASCII+CRLF cho script Windows, không hardcode ID cá nhân, sitemap website)."""
    errors: List[str] = []
    win_dir = root / "packaging" / "windows"
    if win_dir.is_dir():
        for f in sorted(list(win_dir.glob("*.ps1")) + list(win_dir.glob("*.cmd"))):
            raw = f.read_bytes()
            if any(b >= 128 for b in raw):
                errors.append(f"Tệp Windows chứa byte không phải 7-bit ASCII: {f.relative_to(root)}")
            if b"\n" in raw.replace(b"\r\n", b""):
                errors.append(f"Tệp Windows chứa dòng LF thay vì CRLF: {f.relative_to(root)}")
    cfg_path = root / "src" / "karius_academic_system" / "data" / "kas_config.json"
    if cfg_path.is_file():
        cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
        if cfg.get("root_id") or cfg.get("master_sheet_id"):
            errors.append("kas_config.json không được chứa ID cá nhân cứng (`root_id` / `master_sheet_id`).")
    sitemap_path = root / "website" / "sitemap.xml"
    if sitemap_path.is_file():
        try:
            tree = ET.fromstring(sitemap_path.read_text(encoding="utf-8"))
            locs = [el.text.strip() for el in tree.iter() if el.tag.endswith("loc") and el.text]
            required_suffixes = ("/", "download.html", "docs.html", "changelog.html")
            for suf in required_suffixes:
                if not any(loc.endswith(suf) for loc in locs):
                    errors.append(f"website/sitemap.xml thiếu trang bắt buộc kết thúc bằng `{suf}`.")
        except ET.ParseError as exc:
            errors.append(f"website/sitemap.xml không hợp lệ về cú pháp XML: {exc}")
    return errors


def sync_or_check(ver: str, *, check_only: bool = False, root: Path = REPO_ROOT) -> Tuple[bool, List[str]]:
    plan = _compute_expected_contents(root, ver)
    drifted: List[str] = []
    for path, expected, _ in plan:
        cur = path.read_bytes()
        if cur != expected:
            rel = path.relative_to(root).as_posix()
            drifted.append(rel)
            if not check_only:
                path.write_bytes(expected)
    guard_errs = verify_guardrails(root)
    if check_only:
        msgs = [f"Lệch phiên bản ({ver}): {p}" for p in drifted] + guard_errs
        return (len(msgs) == 0), msgs
    return (len(guard_errs) == 0), [f"Đã đồng bộ ({ver}): {p}" for p in drifted] + guard_errs


def main(argv: List[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Đồng bộ hoặc kiểm tra phiên bản KAS từ nguồn chân lý duy nhất (pyproject.toml).")
    ap.add_argument("--set", dest="set_ver", default="", help="Đặt phiên bản mới X.Y.Z và đồng bộ toàn kho")
    ap.add_argument("--check", action="store_true", help="Chỉ kiểm tra đồng nhất phiên bản & quy tắc Windows SAC (dùng trong CI)")
    args = ap.parse_args(argv)

    target_ver = args.set_ver.strip() if args.set_ver else read_pyproject_version(REPO_ROOT)
    ok, msgs = sync_or_check(target_ver, check_only=args.check, root=REPO_ROOT)
    if args.check:
        if ok:
            print(f"[OK] Toàn bộ tệp dự án đồng nhất phiên bản KAS v{target_ver} (versionCode {compute_android_version_code(target_ver)}) & đạt chuẩn Windows SAC ASCII+CRLF.")
            return 0
        for m in msgs:
            print(f"[FAIL] {m}", file=sys.stderr)
        return 1

    for m in msgs:
        print(f"[SYNC] {m}")
    if not ok:
        return 1
    print(f"[OK] Đã đồng bộ hoàn tất toàn bộ dự án lên KAS v{target_ver} (versionCode {compute_android_version_code(target_ver)}).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

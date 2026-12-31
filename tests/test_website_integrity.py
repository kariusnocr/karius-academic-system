"""Kiểm thử toàn vẹn trang web chính thức (`website/`) cho KAS v3.0.0 AI-Platform-First.

Chạy thuần Python không cần Playwright: kiểm tra 4 trang HTML, tài nguyên SVG,
dữ liệu JSON (`mcp-tools.json`, `cli-commands.json`, `release-fallback.json`),
đủ 46 công cụ MCP lõi + cấu hình OpenAI Codex TOML, chống lệch phiên bản/chỉ số
và kiến trúc CSS/JS tinh gọn.
"""

from __future__ import annotations

import json
import re
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

from karius_academic_system import __version__

REPO_ROOT = Path(__file__).resolve().parent.parent
WEBSITE_DIR = REPO_ROOT / "website"

SHA256_HEX_RE = re.compile(r"^[0-9a-f]{64}$")
JSON_LD_RE = re.compile(
    r'<script\s+type="application/ld\+json"\s*>(.*?)</script>',
    re.DOTALL | re.IGNORECASE,
)

RETIRED_WEBSITE_FILES = (
    "js/workspace-preview.js",
    "js/v6-simulator.js",
    "css/home.css",
    "css/components.css",
)

STALE_LEGACY_STRINGS = (
    "50 MCP",
    "50 công cụ",
    "50 tools",
    "96 Kỹ năng",
    "96 skills",
    "25/25",
    "SQLite WAL v9",
    "4 Hooks",
)


class TestWebsiteIntegrityV100(unittest.TestCase):
    def test_html_pages_and_svgs_are_present_and_synced(self) -> None:
        for page in ("index.html", "download.html", "docs.html", "changelog.html"):
            p = WEBSITE_DIR / page
            self.assertTrue(p.is_file(), f"Thiếu trang {page}")
            txt = p.read_text(encoding="utf-8")
            self.assertIn(f"v{__version__}", txt, f"{page} chưa đồng bộ v{__version__}")
            self.assertIn('id="themeToggleBtn"', txt)
            self.assertIn('id="langToggleBtn"', txt)
            self.assertIn("Dual-Track", txt)

        for svg in ("assets/icon.svg", "assets/og-card.svg"):
            raw = (WEBSITE_DIR / svg).read_text(encoding="utf-8")
            root = ET.fromstring(raw)
            self.assertTrue(root.tag.endswith("svg"))
        self.assertIn(f"v{__version__}", (WEBSITE_DIR / "assets" / "og-card.svg").read_text(encoding="utf-8"))

        for seo_file in (".nojekyll", "robots.txt", "sitemap.xml"):
            self.assertTrue((WEBSITE_DIR / seo_file).is_file(), f"Thiếu {seo_file}")

    def test_json_data_files_match_v1_ai_platform_hub(self) -> None:
        mcp = json.loads((WEBSITE_DIR / "data" / "mcp-tools.json").read_text(encoding="utf-8"))
        self.assertEqual(mcp["server_info"]["version"], __version__)
        self.assertEqual(len(mcp["tools"]), 54)
        for client in ("antigravity", "codex", "claude_code", "claude_desktop", "cursor", "gemini_cli", "windsurf"):
            self.assertIn(client, mcp["client_configs"], f"Thiếu client config {client}")
        self.assertIn("[mcp_servers.karius-academic-system]", mcp["client_configs"]["codex"]["raw"])

        cli = json.loads((WEBSITE_DIR / "data" / "cli-commands.json").read_text(encoding="utf-8"))
        self.assertEqual(cli["version"], __version__)
        cmds = {c["cmd"] for c in cli["commands"]}
        self.assertIn("connect", cmds)
        self.assertIn("mcp", cmds)
        self.assertIn("studio", cmds)
        for retired in ("setup", "update", "uninstall", "shell", "android", "ui", "desktop"):
            self.assertNotIn(retired, cmds)

        rel = json.loads((WEBSITE_DIR / "data" / "release-fallback.json").read_text(encoding="utf-8"))
        self.assertEqual(rel["tag_name"], f"v{__version__}")
        self.assertNotIn("archived_apps", rel)

        assets = rel.get("assets", [])
        self.assertGreaterEqual(len(assets), 10, "release-fallback.json phải có >= 10 tài nguyên phát hành")
        asset_names = {a.get("name") for a in assets}
        pub_whl = f"kas_plugin_publishers-{__version__}-py3-none-any.whl"
        cloud_whl = f"kas_plugin_cloud_backends-{__version__}-py3-none-any.whl"
        self.assertIn(
            pub_whl,
            asset_names,
            f"Thiếu wheel {pub_whl} trong release-fallback.json",
        )
        self.assertIn(
            cloud_whl,
            asset_names,
            f"Thiếu wheel {cloud_whl} trong release-fallback.json",
        )
        for asset in assets:
            name = str(asset.get("name") or "")
            digest = str(asset.get("sha256") or "")
            if name == "SHA256SUMS.txt" or name.startswith("SHA256SUMS-"):
                if digest:
                    self.assertRegex(digest, SHA256_HEX_RE, f"SHA-256 không hợp lệ cho {name}")
                continue
            self.assertRegex(
                digest,
                SHA256_HEX_RE,
                f"Tài nguyên {name} trong release-fallback.json phải có digest sha256 64 ký tự hex",
            )

    def test_minimalist_css_and_retired_files_absent(self) -> None:
        self.assertTrue((WEBSITE_DIR / "css" / "tokens.css").is_file(), "Thiếu website/css/tokens.css")
        self.assertTrue((WEBSITE_DIR / "css" / "style.css").is_file(), "Thiếu website/css/style.css")
        for rel_path in RETIRED_WEBSITE_FILES:
            self.assertFalse(
                (WEBSITE_DIR / rel_path).exists(),
                f"Tệp cũ đã loại bỏ vẫn còn tồn tại: website/{rel_path}",
            )

    def test_index_json_ld_and_i18n_version_parity(self) -> None:
        index_html = (WEBSITE_DIR / "index.html").read_text(encoding="utf-8")
        match = JSON_LD_RE.search(index_html)
        self.assertIsNotNone(match, "Thiếu khối JSON-LD trong website/index.html")
        assert match is not None
        json_ld = json.loads(match.group(1))
        self.assertEqual(
            json_ld.get("softwareVersion"),
            __version__,
            f"JSON-LD softwareVersion ({json_ld.get('softwareVersion')}) != {__version__}",
        )

        for i18n_rel in ("data/i18n-common.js", "data/i18n-home.js"):
            i18n_path = WEBSITE_DIR / i18n_rel
            self.assertTrue(i18n_path.is_file(), f"Thiếu website/{i18n_rel}")
            self.assertIn(
                f"v{__version__}",
                i18n_path.read_text(encoding="utf-8"),
                f"website/{i18n_rel} chưa đồng bộ v{__version__}",
            )

    def test_zero_stale_legacy_metrics_in_active_website_files(self) -> None:
        active_files: list[Path] = []
        active_files.extend(sorted(WEBSITE_DIR.glob("*.html")))
        active_files.extend(sorted((WEBSITE_DIR / "data").glob("i18n-*.js")))
        active_files.extend(
            p for p in sorted((WEBSITE_DIR / "js").glob("*.js")) if p.name != "changelog.js"
        )

        violations: list[str] = []
        for path in active_files:
            content = path.read_text(encoding="utf-8")
            rel = path.relative_to(REPO_ROOT).as_posix()
            violations.extend(f"{rel}: chứa chuỗi lỗi thời '{stale}'" for stale in STALE_LEGACY_STRINGS if stale in content)

        self.assertEqual(violations, [], "Phát hiện chuỗi chỉ số cũ trong website:\n" + "\n".join(violations))


if __name__ == "__main__":
    unittest.main()

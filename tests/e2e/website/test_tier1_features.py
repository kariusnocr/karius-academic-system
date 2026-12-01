"""Tier 1 — Isolated Feature Coverage (Happy Paths) for the official KAS website (`website/`).

Covers all 12 browser-facing website features (#1–#12) and all 29 stable DOM IDs defined in `PROJECT.md`
(Feature #13 is CI/workflow/repo sync).
"""

from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
from typing import Any, Callable

import pytest

from .conftest import (
    ANDROID_CERT_SHA1,
    ANDROID_CERT_SHA256,
    ANDROID_PACKAGE_ID,
    EXPECTED_DOCKER_IMAGE,
    EXPECTED_V240_TAG,
    PAGES,
    UA_LINUX,
    UA_WINDOWS,
    V6_PRESET_IDS,
    VERIFIED_MCP_TEMPLATES,
    VERIFIED_MCP_TOOLS,
    VERIFIED_PLUGIN_HOOKS,
    VERIFIED_V7_AUDIT_CODES,
    VERIFIED_V240_SHA256,
    PageGuard,
    expand_all_accordions,
    get_body_luminance,
    get_enclosing_section,
    get_tab_items,
    has_vietnamese_diacritics,
    http_get,
    read_text_or_value,
    select_sha_asset,
    select_v6_preset,
    toggle_v6_type,
    wait_for_i18n_ready,
)

pytestmark = pytest.mark.e2e


# ---------------------------------------------------------------------------
# Feature 1 & 3: All 4 Pages Baseline, SEO Metadata, Brand Assets & Data JSON
# ---------------------------------------------------------------------------


def test_all_four_pages_render_baseline_seo_and_single_h1(
    website_page: Callable[..., PageGuard],
) -> None:
    """All 4 HTML pages return HTTP 200, default to VI + Light, have unique titles, OG/JSON-LD, and 1 visible H1."""
    seen_titles: dict[str, str] = {}
    for page_name in PAGES:
        guard = website_page()
        page = guard.goto(page_name)
        wait_for_i18n_ready(page)

        html_lang = page.evaluate("() => document.documentElement.getAttribute('lang')")
        html_theme = page.evaluate("() => document.documentElement.getAttribute('data-theme')")
        assert html_lang == "vi", f"{page_name}: expected default <html lang='vi'>, got {html_lang!r}"
        assert html_theme == "light", f"{page_name}: expected default data-theme='light', got {html_theme!r}"

        title = page.title().strip()
        assert title, f"{page_name}: <title> must be non-empty"
        seen_titles[page_name] = title

        meta_desc = page.locator('meta[name="description"]').get_attribute("content") or ""
        assert len(meta_desc.strip()) >= 20, f"{page_name}: meta description too short: {meta_desc!r}"

        for og_prop in ("og:title", "og:description", "og:image"):
            og_val = page.locator(f'meta[property="{og_prop}"]').get_attribute("content") or ""
            assert og_val.strip(), f"{page_name}: missing OpenGraph meta {og_prop}"

        ld_scripts = page.locator('script[type="application/ld+json"]')
        assert ld_scripts.count() >= 1, f"{page_name}: expected at least one JSON-LD <script>"
        for idx in range(ld_scripts.count()):
            raw_ld = (ld_scripts.nth(idx).text_content() or "").strip()
            parsed_ld = json.loads(raw_ld)
            assert isinstance(parsed_ld, (dict, list)), f"{page_name}: JSON-LD must parse to object/array"

        visible_h1s = page.locator("h1:visible")
        assert visible_h1s.count() == 1, f"{page_name}: expected exactly 1 visible <h1>, found {visible_h1s.count()}"
        assert visible_h1s.first.inner_text().strip(), f"{page_name}: visible <h1> text must be non-empty"

        # Shared header IDs must exist on every page
        for header_id in ("#themeToggleBtn", "#langToggleBtn", "#mobileNavToggle", "#primaryNav"):
            assert page.locator(header_id).count() == 1, f"{page_name}: missing {header_id}"

        guard.assert_clean()

    assert len(set(seen_titles.values())) == len(PAGES), f"Each page should have a unique <title>: {seen_titles}"


def test_brand_assets_seo_files_and_static_json_schemas(
    website_url: str,
    website_page: Callable[..., PageGuard],
) -> None:
    """Static brand SVGs, SEO files (robots.txt, sitemap.xml, .nojekyll), and data JSON schemas are valid."""
    # 1. Brand SVGs
    for svg_path in ("assets/icon.svg", "assets/og-card.svg"):
        status, _, body = http_get(f"{website_url}/{svg_path}")
        assert status == 200, f"{svg_path} returned HTTP {status}"
        svg_text = body.decode("utf-8")
        assert "<svg" in svg_text and "</svg>" in svg_text, f"{svg_path} is not a valid SVG document"
        root = ET.fromstring(svg_text)
        assert root.tag.endswith("svg"), f"{svg_path} XML root is not <svg>"

    # Verify icon.svg renders visibly via loaded <img> OR favicon <link> + visible header <svg>
    guard = website_page()
    page = guard.goto("index.html")
    icon_imgs = page.locator('img[src*="icon.svg"]')
    if icon_imgs.count() >= 1:
        loaded_ok = icon_imgs.first.evaluate("img => img.complete && img.naturalWidth > 0")
        assert loaded_ok, "Homepage assets/icon.svg image failed to load (naturalWidth == 0)"
    else:
        favicon_link = page.locator('link[rel*="icon"][href*="icon.svg"]')
        header_svg = page.locator("header svg:visible")
        assert favicon_link.count() >= 1 and header_svg.count() >= 1, (
            "Homepage must display assets/icon.svg via loaded <img> OR "
            "<link rel*='icon' href*='icon.svg'> + visible header <svg>"
        )

    # 2. SEO root files
    status, _, body = http_get(f"{website_url}/robots.txt")
    assert status == 200 and body.decode("utf-8").strip(), "robots.txt must return HTTP 200 and be non-empty"

    status, _, _ = http_get(f"{website_url}/.nojekyll")
    assert status == 200, ".nojekyll must return HTTP 200"

    status, _, body = http_get(f"{website_url}/sitemap.xml")
    assert status == 200, "sitemap.xml must return HTTP 200"
    sitemap_root = ET.fromstring(body.decode("utf-8"))
    locs = [el.text.strip() for el in sitemap_root.iter() if el.tag.endswith("loc") and el.text]
    assert len(locs) >= 4, f"sitemap.xml should list all 4 pages, found {locs}"
    joined_locs = "\n".join(locs)
    for page_name in ("download.html", "docs.html", "changelog.html"):
        assert page_name in joined_locs, f"sitemap.xml missing reference to {page_name}"
    assert any(loc.endswith("/") or loc.endswith("index.html") for loc in locs), (
        f"sitemap.xml missing homepage URL: {locs}"
    )

    # 3. release-fallback.json schema & v2.4.0 invariants
    status, _, body = http_get(f"{website_url}/data/release-fallback.json")
    assert status == 200, "data/release-fallback.json must return HTTP 200"
    rel_data = json.loads(body.decode("utf-8"))
    assert rel_data["tag_name"] == EXPECTED_V240_TAG
    assert rel_data["docker_image"] == EXPECTED_DOCKER_IMAGE
    assert rel_data["android_cert"]["package"] == ANDROID_PACKAGE_ID
    assert rel_data["android_cert"]["sha1"] == ANDROID_CERT_SHA1
    assert rel_data["android_cert"]["sha256"] == ANDROID_CERT_SHA256
    asset_map = {a["name"]: a for a in rel_data["assets"]}
    for asset_name, expected_sha in VERIFIED_V240_SHA256.items():
        assert asset_name in asset_map, f"release-fallback.json missing asset {asset_name}"
        assert asset_map[asset_name]["sha256"].lower() == expected_sha

    # 4. cli-commands.json schema
    status, _, body = http_get(f"{website_url}/data/cli-commands.json")
    assert status == 200, "data/cli-commands.json must return HTTP 200"
    cli_data = json.loads(body.decode("utf-8"))
    commands_blob = json.dumps(cli_data, ensure_ascii=False)
    for must_have_cmd in ("kas setup", "kas duyet", "kas android", "kas mcp", "kas rules", "kas so-hoa"):
        assert must_have_cmd in commands_blob, f"cli-commands.json missing verified command {must_have_cmd!r}"

    # 5. mcp-tools.json schema (19 tools + 3 kas:// templates)
    status, _, body = http_get(f"{website_url}/data/mcp-tools.json")
    assert status == 200, "data/mcp-tools.json must return HTTP 200"
    mcp_data = json.loads(body.decode("utf-8"))
    mcp_blob = json.dumps(mcp_data, ensure_ascii=False)
    for tool_name in VERIFIED_MCP_TOOLS:
        assert tool_name in mcp_blob, f"mcp-tools.json missing tool {tool_name}"
    for tpl in VERIFIED_MCP_TEMPLATES:
        assert tpl in mcp_blob, f"mcp-tools.json missing resource template {tpl}"
    if isinstance(mcp_data, dict) and isinstance(mcp_data.get("tools"), list):
        assert len(mcp_data["tools"]) == 19, f"Expected 19 MCP tools, got {len(mcp_data['tools'])}"


# ---------------------------------------------------------------------------
# Feature 1: Dual-Theme Design System (Archival Paper Light Default ↔ Obsidian Ink Dark)
# ---------------------------------------------------------------------------


def test_dual_theme_defaults_to_light_even_with_dark_os_and_toggles_to_dark(
    website_page: Callable[..., PageGuard],
) -> None:
    """Default theme is strictly Archival Paper Light even if OS prefers dark; toggle switches to Obsidian Ink Dark."""
    guard = website_page(color_scheme="dark")
    page = guard.goto("index.html")

    assert page.evaluate("() => document.documentElement.getAttribute('data-theme')") == "light"
    light_lum = get_body_luminance(page)
    assert light_lum > 0.85, f"Expected Archival Paper Light luminance > 0.85, got {light_lum:.3f}"

    theme_btn = page.locator("#themeToggleBtn")
    initial_pressed = theme_btn.get_attribute("aria-pressed")
    assert initial_pressed in {"false", "true"}, f"#themeToggleBtn must set aria-pressed, got {initial_pressed!r}"

    theme_btn.click()
    page.wait_for_timeout(80)

    assert page.evaluate("() => document.documentElement.getAttribute('data-theme')") == "dark"
    dark_lum = get_body_luminance(page)
    assert dark_lum < 0.08, f"Expected Obsidian Ink Dark luminance < 0.08, got {dark_lum:.3f}"
    assert page.evaluate("() => localStorage.getItem('kas_site_theme')") == "dark"
    toggled_pressed = theme_btn.get_attribute("aria-pressed")
    assert toggled_pressed != initial_pressed, "#themeToggleBtn aria-pressed must toggle on click"

    # Toggle back to Light
    theme_btn.click()
    page.wait_for_timeout(80)
    assert page.evaluate("() => document.documentElement.getAttribute('data-theme')") == "light"
    assert page.evaluate("() => localStorage.getItem('kas_site_theme')") == "light"
    assert get_body_luminance(page) > 0.85


# ---------------------------------------------------------------------------
# Feature 2: Bilingual VI / EN Engine (`window.KASI18n` & `kas:langchange`)
# ---------------------------------------------------------------------------


def test_bilingual_engine_switches_vi_to_en_updates_meta_and_dispatches_event(
    website_page: Callable[..., PageGuard],
) -> None:
    """Clicking `#langToggleBtn` switches VI → EN, updates title/description/DOM/localStorage, and fires `kas:langchange`."""
    guard = website_page()
    page = guard.goto("index.html")
    wait_for_i18n_ready(page)

    assert page.evaluate("() => document.documentElement.lang") == "vi"
    assert page.evaluate("() => window.KASI18n.getLang()") == "vi"

    title_vi = page.title()
    desc_vi = page.locator('meta[name="description"]').get_attribute("content") or ""
    h1_vi = page.locator("h1:visible").first.inner_text().strip()
    nav_vi = page.locator("#primaryNav").inner_text().strip()

    # Listen for CustomEvent("kas:langchange") on window and document
    page.evaluate(
        """() => {
            window.__langEvents = [];
            const handler = (ev) => window.__langEvents.push(ev.detail ? ev.detail.lang : null);
            window.addEventListener('kas:langchange', handler);
            document.addEventListener('kas:langchange', handler);
        }"""
    )

    page.locator("#langToggleBtn").click()
    page.wait_for_timeout(120)

    assert page.evaluate("() => document.documentElement.lang") == "en"
    assert page.evaluate("() => window.KASI18n.getLang()") == "en"
    assert page.evaluate("() => localStorage.getItem('kas_site_lang')") == "en"

    title_en = page.title()
    desc_en = page.locator('meta[name="description"]').get_attribute("content") or ""
    h1_en = page.locator("h1:visible").first.inner_text().strip()
    nav_en = page.locator("#primaryNav").inner_text().strip()

    assert title_en != title_vi, f"Document title did not change on VI -> EN: {title_vi!r}"
    assert desc_en != desc_vi, f"Meta description did not change on VI -> EN: {desc_vi!r}"
    assert h1_en != h1_vi, f"Visible H1 did not translate on VI -> EN: {h1_vi!r}"
    assert nav_en != nav_vi, f"Primary navigation did not translate on VI -> EN: {nav_vi!r}"

    events = page.evaluate("() => window.__langEvents")
    assert "en" in events, f"Expected CustomEvent('kas:langchange') with detail.lang='en', got {events}"


# ---------------------------------------------------------------------------
# Feature 4: Editorial Hero & 4-Mode Workspace Switcher
# ---------------------------------------------------------------------------


def test_homepage_hero_cta_and_four_mode_workspace_switcher(
    website_page: Callable[..., PageGuard],
) -> None:
    """`#heroPrimaryCta` links cleanly and `#workspaceSwitcher` cycles through all 4 workspace preview modes."""
    guard = website_page()
    page = guard.goto("index.html")

    cta = page.locator("#heroPrimaryCta")
    assert cta.is_visible(), "#heroPrimaryCta must be visible"
    cta_href = cta.get_attribute("href") or ""
    assert "download.html" in cta_href or cta_href.startswith("#"), f"Unexpected hero CTA href: {cta_href!r}"

    switcher = page.locator("#workspaceSwitcher")
    assert switcher.is_visible(), "#workspaceSwitcher must be visible"
    tabs = get_tab_items(switcher)
    assert tabs.count() == 4, f"Expected 4 workspace preview mode tabs, found {tabs.count()}"

    captured_views: list[str] = []
    # Measure switcher enclosing section/main text so both internal & adjacent preview panes are captured
    preview_scope = get_enclosing_section(switcher, page)
    for idx in range(tabs.count()):
        tab = tabs.nth(idx)
        tab.click()
        page.wait_for_timeout(100)
        selected = tab.get_attribute("aria-selected")
        pressed = tab.get_attribute("aria-pressed")
        cls = tab.get_attribute("class") or ""
        assert (
            selected == "true" or pressed == "true" or "active" in cls.lower() or "selected" in cls.lower()
        ), f"Workspace tab {idx} did not mark active state after click"
        captured_views.append(preview_scope.inner_text())

    assert len(set(captured_views)) == 4, "Clicking through all 4 workspace modes must render 4 distinct views"
    combined = "\n".join(captured_views)
    for expected_term in ("Explorer", "RAG", "Android", "2026-07-28"):
        assert expected_term.lower() in combined.lower(), (
            f"Expected workspace switcher previews to mention {expected_term!r}"
        )


# ---------------------------------------------------------------------------
# Feature 5: 5-Pillar Tabbed Feature Showcase
# ---------------------------------------------------------------------------


def test_homepage_five_pillar_showcase_covers_verified_domain_facts(
    website_page: Callable[..., PageGuard],
) -> None:
    """`#pillarTabs` has 5 selectable pillars surfacing verified KAS domain facts (5 backends, OCR/Whisper, RAG, MCP, Android)."""
    guard = website_page()
    page = guard.goto("index.html")

    pillar_tabs_container = page.locator("#pillarTabs")
    assert pillar_tabs_container.is_visible(), "#pillarTabs must be visible"
    tabs = get_tab_items(pillar_tabs_container)
    assert tabs.count() == 5, f"Expected 5 pillar tabs in #pillarTabs, found {tabs.count()}"

    section = get_enclosing_section(pillar_tabs_container, page)
    pillar_texts: list[str] = []
    for idx in range(tabs.count()):
        tabs.nth(idx).click()
        page.wait_for_timeout(100)
        pillar_texts.append(section.inner_text())

    assert len(set(pillar_texts)) == 5, "All 5 pillar tabs must render distinct content"
    combined = "\n".join(pillar_texts).lower()

    for keyword in (
        "google drive",
        "webdav",
        "s3",
        "rclone",
        "ocr",
        "whisper",
        "rag",
        "study studio",
        "2026-07-28",
        "19",
        "android",
    ):
        assert keyword in combined, f"5-Pillar showcase missing verified KAS domain keyword: {keyword!r}"


# ---------------------------------------------------------------------------
# Feature 6: Live Chuẩn V6 Naming Simulator
# ---------------------------------------------------------------------------


def test_homepage_v6_simulator_all_four_presets_and_file_folder_toggle(
    website_page: Callable[..., PageGuard],
) -> None:
    """Live Chuẩn V6 Simulator supports all 4 verified presets and File ↔ Folder mode with semantic invariants."""
    guard = website_page()
    page = guard.goto("index.html")

    v6_input = page.locator("#v6Input")
    v6_output = page.locator("#v6Output")
    v6_rules = page.locator("#v6RulesList")
    preset_select = page.locator("#v6PresetSelect")

    assert v6_input.is_visible()
    assert v6_output.is_visible()
    assert v6_rules.is_visible()

    # Verify all 4 exact preset IDs exist in #v6PresetSelect
    select_html = preset_select.evaluate("el => el.innerHTML")
    for preset_id in V6_PRESET_IDS:
        assert preset_id in select_html, f"#v6PresetSelect missing verified preset ID {preset_id!r}"

    # Test messy file input across all 4 presets
    messy_file = "  [01]  giao_trinh_triet_hoc_vnu.PDF  "
    toggle_v6_type(page, "file")
    v6_input.fill(messy_file)
    page.wait_for_timeout(80)

    # 1. academic_v6 (file): lowercase .pdf, removes [01] prefix & underscores, non-empty audit rules
    select_v6_preset(page, "academic_v6")
    out_v6 = read_text_or_value(v6_output)
    assert out_v6.endswith(".pdf"), f"academic_v6 should lowercase .PDF -> .pdf, got {out_v6!r}"
    assert "_" not in out_v6, f"academic_v6 file should replace underscores, got {out_v6!r}"
    assert not out_v6.startswith("[01]"), f"academic_v6 file should strip leading [01], got {out_v6!r}"
    assert v6_rules.inner_text().strip(), "#v6RulesList must explain triggered rules for messy input"

    # 2. general_clean (file): lowercase .pdf, collapses excess spaces
    select_v6_preset(page, "general_clean")
    out_clean = read_text_or_value(v6_output)
    assert out_clean.endswith(".pdf"), f"general_clean should lowercase .pdf, got {out_clean!r}"
    assert "  " not in out_clean and out_clean == out_clean.strip(), (
        f"general_clean should collapse edge/double spaces, got {out_clean!r}"
    )

    # 3. snake_case_dev (Vietnamese input): strips diacritics, lowercase snake_case
    viet_file = "Đồ án tốt nghiệp 2026.PDF"
    v6_input.fill(viet_file)
    select_v6_preset(page, "snake_case_dev")
    out_snake = read_text_or_value(v6_output)
    assert not has_vietnamese_diacritics(out_snake), f"snake_case_dev must strip diacritics: {out_snake!r}"
    assert re.fullmatch(r"[a-z0-9]+(?:_[a-z0-9]+)*\.pdf", out_snake), f"Unexpected snake_case_dev output: {out_snake!r}"

    # 4. kebab_web (Vietnamese input): strips diacritics, lowercase kebab-case
    select_v6_preset(page, "kebab_web")
    out_kebab = read_text_or_value(v6_output)
    assert not has_vietnamese_diacritics(out_kebab), f"kebab_web must strip diacritics: {out_kebab!r}"
    assert re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*\.pdf", out_kebab), f"Unexpected kebab_web output: {out_kebab!r}"

    # 5. Folder mode with academic_v6 preserves Vietnamese diacritics and uppercases folder body
    v6_input.fill("Đồ án tốt nghiệp 2026")
    select_v6_preset(page, "academic_v6")
    toggle_v6_type(page, "folder")
    out_folder = read_text_or_value(v6_output)
    assert "ĐỒ ÁN TỐT NGHIỆP 2026" in out_folder, (
        f"academic_v6 folder mode should preserve diacritics & uppercase body, got {out_folder!r}"
    )
    rules_folder = v6_rules.inner_text()
    assert rules_folder.strip(), "#v6RulesList should display folder audit explanations (e.g. THIEU_STT)"


# ---------------------------------------------------------------------------
# Feature 7: Platform & Security Trust Matrix (No macOS)
# ---------------------------------------------------------------------------


def test_homepage_platform_and_security_trust_matrix(
    website_page: Callable[..., PageGuard],
) -> None:
    """Homepage lists Windows, Linux, Android (no macOS installer) and KAS security guarantees."""
    guard = website_page()
    page = guard.goto("index.html")
    body_text = page.locator("body").inner_text()
    body_lower = body_text.lower()

    for platform_name in ("windows", "linux", "android"):
        assert platform_name in body_lower, f"Homepage missing supported platform {platform_name!r}"

    # Security trust guarantees from PROJECT.md Feature #7
    for security_fact in ("pbkdf2", "200", "sha-256", "pin", "undo"):
        assert security_fact in body_lower, f"Homepage missing security guarantee token {security_fact!r}"
    assert any(tok in body_lower for tok in ("telemetry", "theo dõi", "không thu thập")), (
        "Homepage should state zero-telemetry privacy guarantee"
    )
    assert any(tok in body_lower for tok in ("quarantine", "kiểm tra", "cách ly")), (
        "Homepage should state Safe Quarantine protection"
    )

    # Strict no-macOS binary installer link policy
    bad_mac_links = page.evaluate(
        """() => Array.from(document.querySelectorAll('a[href]'))
            .map(a => a.getAttribute('href') || '')
            .filter(href => /\\.(dmg|pkg)(\\?|$)/i.test(href) || /macos|darwin/i.test(href))"""
    )
    assert bad_mac_links == [], f"Homepage must NOT offer macOS installer links, found: {bad_mac_links}"


# ---------------------------------------------------------------------------
# Feature 8 & 9: Download Hub Fallback v2.4.0, Platform Tabs, Android Cert & SHA-256 Verifier
# ---------------------------------------------------------------------------


def test_download_hub_v240_fallback_platform_tabs_and_android_cert(
    website_page: Callable[..., PageGuard],
) -> None:
    """`download.html` renders v2.4.0 fallback assets, platform tabs, Docker GHCR, and exact Android cert fingerprints."""
    guard = website_page(user_agent=UA_WINDOWS, github_mode="fallback_403")
    page = guard.goto("download.html")

    assert page.locator("#osDetectBanner").is_visible()
    badge_text = page.locator("#releaseVersionBadge").inner_text()
    assert EXPECTED_V240_TAG in badge_text, f"Expected {EXPECTED_V240_TAG} in #releaseVersionBadge, got {badge_text!r}"

    # Iterate through all platform install tabs and aggregate rendered text
    tabs_container = page.locator("#downloadPlatformTabs")
    assert tabs_container.is_visible()
    tabs = get_tab_items(tabs_container)
    assert tabs.count() >= 3, f"Expected >= 3 platform tabs (Windows/Linux/Android), found {tabs.count()}"

    section = get_enclosing_section(tabs_container, page)
    all_tab_content: list[str] = []
    for idx in range(tabs.count()):
        tabs.nth(idx).click()
        page.wait_for_timeout(100)
        all_tab_content.append(section.inner_text())

    full_download_text = page.locator("body").inner_text() + "\n" + "\n".join(all_tab_content)
    for asset_or_ref in (
        "kas-windows-sac-safe.zip",
        "kas-windows-x64.exe",
        "kas-linux-x64",
        "kas-android.apk",
        EXPECTED_DOCKER_IMAGE,
    ):
        assert asset_or_ref in full_download_text, f"download.html missing verified release artifact {asset_or_ref!r}"

    cert_text = page.locator("#androidCertBox").inner_text()
    assert ANDROID_PACKAGE_ID in cert_text, f"#androidCertBox missing package {ANDROID_PACKAGE_ID}"
    assert ANDROID_CERT_SHA1 in cert_text, "#androidCertBox missing permanent SHA-1 fingerprint"
    assert ANDROID_CERT_SHA256 in cert_text, "#androidCertBox missing permanent SHA-256 fingerprint"


def test_download_hub_sha256_integrity_verifier_all_assets_and_copy(
    website_page: Callable[..., PageGuard],
) -> None:
    """`#shaAssetSelect` exposes >= 6 verified v2.4.0 binaries with exact 64-hex hashes, commands, and copy button."""
    guard = website_page(user_agent=UA_WINDOWS, github_mode="fallback_403")
    page = guard.goto("download.html")

    asset_select = page.locator("#shaAssetSelect")
    expected_hash_el = page.locator("#shaExpectedHash")
    cmd_box = page.locator("#shaCommandBox")
    copy_btn = page.locator("#copyShaCmdBtn")

    assert asset_select.is_visible()
    page.wait_for_function(
        "() => document.querySelectorAll('#shaAssetSelect option').length >= 6",
        timeout=5000,
    )
    options = asset_select.locator("option")
    assert options.count() >= 6, f"Expected >= 6 selectable assets in #shaAssetSelect, found {options.count()}"

    observed_commands: list[str] = []
    for asset_name, expected_sha in VERIFIED_V240_SHA256.items():
        select_sha_asset(page, asset_name)

        shown_hash = read_text_or_value(expected_hash_el).lower()
        assert expected_sha in shown_hash, (
            f"Mismatch for {asset_name}: expected SHA-256 {expected_sha}, got {shown_hash!r}"
        )
        assert re.search(r"[0-9a-f]{64}", shown_hash), f"Expected 64-char hex hash, got {shown_hash!r}"

        cmd_text = read_text_or_value(cmd_box)
        assert asset_name in cmd_text, f"#shaCommandBox should reference selected asset {asset_name!r}"
        assert "Get-FileHash" in cmd_text or "sha256sum" in cmd_text, (
            f"#shaCommandBox must display Get-FileHash or sha256sum for {asset_name!r}: {cmd_text!r}"
        )
        observed_commands.append(cmd_text)

    # Confirm BOTH Get-FileHash (PowerShell) and sha256sum (Linux) are covered:
    # directly in #shaCommandBox, via shell/OS controls in the verifier container, or across Windows vs Linux UAs.
    all_cmds = "\n".join(observed_commands)
    if not ("Get-FileHash" in all_cmds and "sha256sum" in all_cmds):
        verifier_section = get_enclosing_section(asset_select, page)
        shell_controls = verifier_section.locator('button:not(#copyShaCmdBtn), [role="tab"]')
        for idx in range(shell_controls.count()):
            ctrl = shell_controls.nth(idx)
            label = (ctrl.inner_text() or "").lower()
            if any(tok in label for tok in ("powershell", "windows", "linux", "bash", "sh", "sha256sum")):
                ctrl.click()
                page.wait_for_timeout(80)
                observed_commands.append(read_text_or_value(cmd_box))
        all_cmds = "\n".join(observed_commands)

    if not ("Get-FileHash" in all_cmds and "sha256sum" in all_cmds):
        linux_guard = website_page(user_agent=UA_LINUX, github_mode="fallback_403")
        linux_page = linux_guard.goto("download.html")
        select_sha_asset(linux_page, "kas-linux-x64")
        observed_commands.append(read_text_or_value(linux_page.locator("#shaCommandBox")))
        all_cmds = "\n".join(observed_commands)

    assert "Get-FileHash" in all_cmds, f"Verifier must cover PowerShell Get-FileHash: {all_cmds!r}"
    assert "sha256sum" in all_cmds, f"Verifier must cover Linux sha256sum: {all_cmds!r}"

    # Verify clicking #copyShaCmdBtn copies command to clipboard
    select_sha_asset(page, "kas-windows-sac-safe.zip")
    copy_btn.click()
    page.wait_for_timeout(100)

    copied = guard.copied_texts()
    assert len(copied) >= 1, "Clicking #copyShaCmdBtn should copy verification command to clipboard"
    assert (
        "kas-windows-sac-safe.zip" in copied[-1]
        or VERIFIED_V240_SHA256["kas-windows-sac-safe.zip"] in copied[-1].lower()
    )


# ---------------------------------------------------------------------------
# Feature 10: Docs Hub TOC, Quickstart & Searchable CLI Explorer
# ---------------------------------------------------------------------------


def test_docs_hub_toc_and_cli_explorer_search_and_category_filter(
    website_page: Callable[..., PageGuard],
) -> None:
    """`docs.html` renders `#docsToc` and filters `#cliCommandList` via `#cliSearchInput` and `#cliCategoryFilter`."""
    guard = website_page()
    page = guard.goto("docs.html")

    toc = page.locator("#docsToc")
    assert toc.is_visible()
    assert toc.locator("a").count() >= 4, "#docsToc should link to major documentation sections"

    search_input = page.locator("#cliSearchInput")
    category_filter = page.locator("#cliCategoryFilter")
    cmd_list = page.locator("#cliCommandList")

    assert search_input.is_visible()
    assert category_filter.is_visible()
    assert cmd_list.is_visible()

    full_text = cmd_list.inner_text()
    assert len(full_text.strip()) > 100, "#cliCommandList should render the full CLI command catalog initially"

    # Search representative verified commands
    for query in ("mcp", "duyet", "android", "rules", "so-hoa"):
        search_input.fill(query)
        page.wait_for_timeout(100)
        filtered_text = cmd_list.inner_text().lower()
        assert query in filtered_text, f"Searching {query!r} in #cliSearchInput did not display matching command"
        assert len(filtered_text) < len(full_text), (
            f"Searching {query!r} should narrow #cliCommandList compared to unfiltered catalog"
        )

    # Reset search and test category filter
    search_input.fill("")
    page.wait_for_timeout(100)
    unfiltered_len = len(cmd_list.inner_text())

    cat_tag = str(category_filter.evaluate("el => el.tagName.toLowerCase()"))
    if cat_tag == "select":
        opt_count = category_filter.locator("option").count()
        assert opt_count >= 3, f"Expected multiple CLI categories in #cliCategoryFilter, found {opt_count}"
        category_filter.select_option(index=1)
        page.wait_for_timeout(100)
        narrowed_len = len(cmd_list.inner_text())
        assert 0 < narrowed_len < unfiltered_len, "Selecting a CLI category should narrow #cliCommandList"
        category_filter.select_option(index=0)
        page.wait_for_timeout(100)
        assert len(cmd_list.inner_text()) >= unfiltered_len - 5
    else:
        cat_btns = get_tab_items(category_filter)
        assert cat_btns.count() >= 3, f"Expected >= 3 category filter buttons, found {cat_btns.count()}"
        cat_btns.nth(1).click()
        page.wait_for_timeout(100)
        narrowed_len = len(cmd_list.inner_text())
        assert 0 < narrowed_len < unfiltered_len, "Clicking a CLI category pill should narrow #cliCommandList"
        cat_btns.nth(0).click()
        page.wait_for_timeout(100)
        assert len(cmd_list.inner_text()) >= unfiltered_len - 5


# ---------------------------------------------------------------------------
# Feature 11: Docs Hub Chuẩn V6/V7, MCP 2026-07-28 Switcher, 19 Tools & Plugin SDK
# ---------------------------------------------------------------------------


def test_docs_hub_mcp_switcher_19_tools_v7_codes_and_plugin_sdk(
    website_page: Callable[..., PageGuard],
) -> None:
    """`docs.html` switches valid MCP JSON configs, exposes all 19 tools + 3 `kas://` templates, 5 V7 codes, and 5 plugin hooks."""
    guard = website_page()
    page = guard.goto("docs.html")

    mcp_tabs = get_tab_items(page.locator("#mcpClientTabs"))
    mcp_code = page.locator("#mcpConfigCode")
    assert mcp_tabs.count() >= 3, f"Expected >= 3 MCP client tabs (Claude Desktop, Cursor, Antigravity), got {mcp_tabs.count()}"

    configs_seen: list[str] = []
    for idx in range(mcp_tabs.count()):
        mcp_tabs.nth(idx).click()
        page.wait_for_timeout(100)
        raw_cfg = read_text_or_value(mcp_code)
        assert raw_cfg, f"MCP client tab {idx} produced empty #mcpConfigCode"
        parsed = json.loads(raw_cfg)
        assert isinstance(parsed, dict), f"MCP client tab {idx} config must be a JSON object"
        raw_lower = raw_cfg.lower()
        assert "karius-academic-system" in raw_lower or "mcp" in raw_lower, (
            f"MCP client tab {idx} config missing KAS server / MCP reference: {raw_cfg}"
        )
        configs_seen.append(raw_cfg)

    assert len(set(configs_seen)) >= 2, "Switching MCP client tabs should produce client-specific JSON configs"

    # Expand #mcpToolsAccordion and verify all 19 verified tools + 3 kas:// templates
    accordion = page.locator("#mcpToolsAccordion")
    assert accordion.is_visible()
    expand_all_accordions(accordion)
    page.wait_for_timeout(100)

    accordion_text = accordion.inner_text()
    for tool_name in VERIFIED_MCP_TOOLS:
        assert tool_name in accordion_text, f"#mcpToolsAccordion missing verified MCP tool: {tool_name}"

    docs_full_text = page.locator("body").inner_text()
    assert "2026-07-28" in docs_full_text, "docs.html must specify MCP protocol version 2026-07-28"
    for template_uri in VERIFIED_MCP_TEMPLATES:
        assert template_uri in docs_full_text, f"docs.html missing MCP resource template: {template_uri}"

    # Verify all 5 Danh Mục V7 specialized audit codes
    for code in VERIFIED_V7_AUDIT_CODES:
        assert code in docs_full_text, f"docs.html missing Danh Mục V7 audit code: {code}"

    # Verify KasPlugin base class and all 5 extension hooks
    assert "KasPlugin" in docs_full_text, "docs.html missing KasPlugin SDK documentation"
    for hook in VERIFIED_PLUGIN_HOOKS:
        assert hook in docs_full_text, f"docs.html missing KasPlugin hook: {hook}"


# ---------------------------------------------------------------------------
# Feature 12: Changelog & 5-Layer Architecture SVG Diagram
# ---------------------------------------------------------------------------


def test_changelog_architecture_svg_and_release_timeline(
    website_page: Callable[..., PageGuard],
) -> None:
    """`changelog.html` renders a non-zero inline `#architectureDiagram` SVG and `v1.9.0`..`v2.4.0` in `#releaseTimeline`."""
    guard = website_page(github_mode="fallback_403")
    page = guard.goto("changelog.html")

    diagram = page.locator("#architectureDiagram")
    assert diagram.is_visible()
    svg = page.locator("svg#architectureDiagram, #architectureDiagram svg").first
    assert svg.is_visible(), "#architectureDiagram must render an inline <svg>"

    box: dict[str, Any] | None = svg.bounding_box()
    assert box is not None, "#architectureDiagram <svg> has no layout bounding box"
    assert box["width"] > 200 and box["height"] > 100, (
        f"#architectureDiagram <svg> too small: {box}"
    )

    svg_text = (svg.text_content() or "").lower()
    assert len(svg_text.strip()) >= 20, "#architectureDiagram <svg> must contain readable layer labels"
    assert any(tok in svg_text for tok in ("sqlite", "fts5", "mcp", "vault", "android", "rag")), (
        f"#architectureDiagram SVG labels should mention KAS architecture layers, got: {svg_text!r}"
    )

    timeline = page.locator("#releaseTimeline")
    assert timeline.is_visible()
    timeline_text = timeline.inner_text()
    assert "v1.9.0" in timeline_text, "#releaseTimeline must include v1.9.0"
    assert "v2.4.0" in timeline_text, "#releaseTimeline must include v2.4.0"

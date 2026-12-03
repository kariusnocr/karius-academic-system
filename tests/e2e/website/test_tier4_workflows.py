"""Tier 4 — Real-World End-User Workflows & Whole-Site Visual/Link Hygiene Audit for `website/`."""

from __future__ import annotations

import json
from typing import Callable
from urllib.parse import urljoin, urlparse

import pytest

from .conftest import (
    ANDROID_CERT_SHA1,
    ANDROID_CERT_SHA256,
    ANDROID_PACKAGE_ID,
    PAGES,
    UA_ANDROID,
    UA_LINUX,
    UA_WINDOWS,
    VERIFIED_MCP_TEMPLATES,
    VERIFIED_MCP_TOOLS,
    VERIFIED_PLUGIN_HOOKS,
    VERIFIED_V290_SHA256,
    VIEWPORT_DESKTOP,
    VIEWPORT_MOBILE,
    PageGuard,
    assert_no_horizontal_overflow,
    click_nav_link_and_wait,
    expand_all_accordions,
    get_body_bg_rgb,
    get_body_luminance,
    get_enclosing_section,
    get_tab_items,
    http_get,
    is_purple_hue,
    parse_rgb,
    read_text_or_value,
    select_sha_asset,
    select_v6_preset,
    toggle_v6_type,
    wait_for_i18n_ready,
)

pytestmark = pytest.mark.e2e


# ---------------------------------------------------------------------------
# Journey 1: Vietnamese Windows 11 Student
# ---------------------------------------------------------------------------


def test_journey_vietnamese_windows11_student_showcase_to_sha256_verify(
    website_page: Callable[..., PageGuard],
) -> None:
    """VN Windows 11 student explores homepage demos, tests V6 simulator, downloads SAC-Safe ZIP & copies SHA-256 cmd."""
    guard = website_page(viewport=VIEWPORT_DESKTOP, user_agent=UA_WINDOWS, github_mode="fallback_403")
    page = guard.goto("index.html")
    wait_for_i18n_ready(page)

    # Defaults to Vietnamese + Archival Paper Light
    assert page.evaluate("() => document.documentElement.lang") == "vi"
    assert page.evaluate("() => document.documentElement.getAttribute('data-theme')") == "light"
    assert get_body_luminance(page) > 0.85

    # Explores Hero Workspace Switcher & 5-Pillar showcase
    ws_tabs = get_tab_items(page.locator("#workspaceSwitcher"))
    for idx in range(ws_tabs.count()):
        ws_tabs.nth(idx).click()
        page.wait_for_timeout(60)

    pillar_tabs = get_tab_items(page.locator("#pillarTabs"))
    for idx in range(pillar_tabs.count()):
        pillar_tabs.nth(idx).click()
        page.wait_for_timeout(60)

    # Tests Chuẩn V6 Simulator with a messy Vietnamese essay filename
    toggle_v6_type(page, "file")
    select_v6_preset(page, "academic_v6")
    page.locator("#v6Input").fill("  [02]  tieu_luan_triet_hoc_mac_lenin.PDF  ")
    page.wait_for_timeout(80)
    out = read_text_or_value(page.locator("#v6Output"))
    assert out.endswith(".pdf") and "_" not in out and not out.startswith("[02]")
    assert page.locator("#v6RulesList").inner_text().strip()

    # Navigates to Download Hub via primary CTA or nav link
    cta = page.locator("#heroPrimaryCta")
    cta_href = cta.get_attribute("href") or ""
    dl_link = cta if "download.html" in cta_href else page.locator('#primaryNav a[href*="download.html"]').first
    click_nav_link_and_wait(page, dl_link, expected_fragment="download.html")

    # Sees Windows detection + SAC-Safe PowerShell/ZIP install guide
    banner_text = page.locator("#osDetectBanner").inner_text().lower()
    assert "windows" in banner_text, f"Expected Windows detection in #osDetectBanner, got {banner_text!r}"

    page_text = page.locator("body").inner_text()
    assert "kas-windows-sac-safe.zip" in page_text
    assert "install_windows_sac_safe.ps1" in page_text or "PowerShell" in page_text

    # Selects kas-windows-sac-safe.zip in SHA-256 verifier & copies verification command
    select_sha_asset(page, "kas-windows-sac-safe.zip")
    expected_sha = VERIFIED_V290_SHA256["kas-windows-sac-safe.zip"]
    assert expected_sha in read_text_or_value(page.locator("#shaExpectedHash")).lower()

    cmd_text = read_text_or_value(page.locator("#shaCommandBox"))
    assert "Get-FileHash" in cmd_text and "kas-windows-sac-safe.zip" in cmd_text

    page.locator("#copyShaCmdBtn").click()
    page.wait_for_timeout(100)
    copied = guard.copied_texts()
    assert copied and ("Get-FileHash" in copied[-1] or "kas-windows-sac-safe.zip" in copied[-1])


# ---------------------------------------------------------------------------
# Journey 2: Mobile Android User (390x844, Android UA)
# ---------------------------------------------------------------------------


def test_journey_mobile_android_user_apk_and_permanent_cert_verification(
    website_page: Callable[..., PageGuard],
) -> None:
    """Android user on 390x844 opens mobile nav drawer, verifies Android APK, Termux, LAN pairing & permanent SHA cert."""
    guard = website_page(viewport=VIEWPORT_MOBILE, user_agent=UA_ANDROID, github_mode="fallback_403")
    page = guard.goto("index.html")
    assert_no_horizontal_overflow(page, context_label="Android mobile index.html")

    # Open mobile drawer and navigate to download.html
    toggle = page.locator("#mobileNavToggle")
    assert toggle.is_visible()
    toggle.click()
    page.wait_for_timeout(100)
    assert toggle.get_attribute("aria-expanded") == "true"

    click_nav_link_and_wait(
        page,
        page.locator('#primaryNav a[href*="download.html"]').first,
        expected_fragment="download.html",
    )
    assert_no_horizontal_overflow(page, context_label="Android mobile download.html")

    # Verify Android detection in #osDetectBanner
    banner_text = page.locator("#osDetectBanner").inner_text().lower()
    assert "android" in banner_text, f"Expected Android detection in #osDetectBanner, got {banner_text!r}"

    # Ensure Android tab is activated if tabbed
    platform_tabs = get_tab_items(page.locator("#downloadPlatformTabs"))
    for idx in range(platform_tabs.count()):
        tab = platform_tabs.nth(idx)
        if "android" in tab.inner_text().lower():
            tab.click()
            page.wait_for_timeout(100)
            break

    body_text = page.locator("body").inner_text()
    assert "kas-android.apk" in body_text
    assert "termux" in body_text.lower()
    assert "lan" in body_text.lower() or "8766" in body_text or "qr" in body_text.lower()

    cert_text = page.locator("#androidCertBox").inner_text()
    assert ANDROID_PACKAGE_ID in cert_text
    assert ANDROID_CERT_SHA1 in cert_text
    assert ANDROID_CERT_SHA256 in cert_text
    assert_no_horizontal_overflow(page, context_label="Android mobile download.html after Android tab")


# ---------------------------------------------------------------------------
# Journey 3: AI Developer Setting Up MCP 2026-07-28 & Plugins
# ---------------------------------------------------------------------------


def test_journey_ai_developer_mcp_2026_setup_and_plugin_sdk(
    website_page: Callable[..., PageGuard],
) -> None:
    """AI dev navigates `docs.html` via `#docsToc`, searches CLI (`mcp`, `plugins`), switches MCP clients & checks 50 tools."""
    guard = website_page(viewport=VIEWPORT_DESKTOP)
    page = guard.goto("docs.html")

    # Use #docsToc anchor navigation
    toc_links = page.locator("#docsToc a")
    assert toc_links.count() >= 4
    toc_links.first.click()
    page.wait_for_timeout(60)

    # Search `mcp` and `plugins` in CLI Explorer
    search = page.locator("#cliSearchInput")
    cmd_list = page.locator("#cliCommandList")
    for kw in ("mcp", "plugins"):
        search.fill(kw)
        page.wait_for_timeout(100)
        assert kw in cmd_list.inner_text().lower(), f"Expected CLI search result for {kw!r}"

    # Switch through Claude Desktop, Cursor, Antigravity configs in #mcpClientTabs
    mcp_tabs = get_tab_items(page.locator("#mcpClientTabs"))
    tab_labels = [mcp_tabs.nth(i).inner_text().lower() for i in range(mcp_tabs.count())]
    joined_labels = " ".join(tab_labels)
    for client_name in ("claude", "cursor", "antigravity"):
        assert client_name in joined_labels, f"#mcpClientTabs missing client {client_name!r} (got {tab_labels})"

    for idx in range(mcp_tabs.count()):
        mcp_tabs.nth(idx).click()
        page.wait_for_timeout(80)
        cfg_raw = read_text_or_value(page.locator("#mcpConfigCode"))
        parsed = json.loads(cfg_raw)
        assert isinstance(parsed, dict)

    # Expand #mcpToolsAccordion and verify 50 tools + key RAG/Studio tools + 4 kas:// templates + 5 KasPlugin hooks
    accordion = page.locator("#mcpToolsAccordion")
    expand_all_accordions(accordion)
    page.wait_for_timeout(100)
    acc_text = accordion.inner_text()
    for tool_name in VERIFIED_MCP_TOOLS:
        assert tool_name in acc_text, f"Missing MCP tool in accordion: {tool_name}"
    assert "kas_hybrid_search" in acc_text and "kas_study_studio" in acc_text

    docs_text = page.locator("body").inner_text()
    assert "2026-07-28" in docs_text
    for tpl in VERIFIED_MCP_TEMPLATES:
        assert tpl in docs_text
    for hook in VERIFIED_PLUGIN_HOOKS:
        assert hook in docs_text


# ---------------------------------------------------------------------------
# Journey 4: International English-Speaking Researcher (Dark Mode + Unsupported Linux Notice)
# ---------------------------------------------------------------------------


def test_journey_english_researcher_dark_mode_architecture_and_windows_android(
    website_page: Callable[..., PageGuard],
) -> None:
    """English researcher switches to EN + Dark, inspects 5 backends & RAG, views Architecture SVG, then Download Hub."""
    guard = website_page(viewport=VIEWPORT_DESKTOP, user_agent=UA_LINUX, github_mode="fallback_403")
    page = guard.goto("index.html")
    wait_for_i18n_ready(page)

    # Switch to English + Obsidian Ink Dark
    page.locator("#langToggleBtn").click()
    page.locator("#themeToggleBtn").click()
    page.wait_for_timeout(120)
    assert page.evaluate("() => document.documentElement.lang") == "en"
    assert page.evaluate("() => document.documentElement.getAttribute('data-theme')") == "dark"
    assert get_body_luminance(page) < 0.08

    # Inspect 5-Pillar showcase for 5 storage backends & Hybrid RAG / Study Studio
    pillar_tabs = get_tab_items(page.locator("#pillarTabs"))
    pillar_section = get_enclosing_section(page.locator("#pillarTabs"), page)
    collected = []
    for idx in range(pillar_tabs.count()):
        pillar_tabs.nth(idx).click()
        page.wait_for_timeout(80)
        collected.append(pillar_section.inner_text().lower())
    joined_pillars = "\n".join(collected)
    for term in ("local", "google drive", "webdav", "s3", "rclone", "hybrid rag", "study studio"):
        assert term in joined_pillars, f"English 5-pillar view missing {term!r}"

    # Navigate to changelog.html and verify Architecture SVG + v1.9.0..v2.9.0 timeline in EN + Dark
    click_nav_link_and_wait(
        page,
        page.locator('#primaryNav a[href*="changelog.html"]').first,
        expected_fragment="changelog.html",
    )
    assert page.evaluate("() => document.documentElement.lang") == "en"
    assert page.evaluate("() => document.documentElement.getAttribute('data-theme')") == "dark"

    svg_box = page.locator("svg#architectureDiagram, #architectureDiagram svg").first.bounding_box()
    assert svg_box is not None and svg_box["width"] > 200 and svg_box["height"] > 100
    timeline_text = page.locator("#releaseTimeline").inner_text()
    assert "v1.9.0" in timeline_text and "v2.8.0" in timeline_text and "v2.9.0" in timeline_text

    # Navigate to download.html and verify Linux unsupported warning + Windows & Android packages
    click_nav_link_and_wait(
        page,
        page.locator('#primaryNav a[href*="download.html"]').first,
        expected_fragment="download.html",
    )
    assert page.evaluate("() => document.documentElement.lang") == "en"
    assert page.evaluate("() => document.documentElement.getAttribute('data-theme')") == "dark"
    banner_lower = page.locator("#osDetectBanner").inner_text().lower()
    assert "linux" in banner_lower and any(tok in banner_lower for tok in ("not", "no longer", "unsupported"))

    platform_tabs = get_tab_items(page.locator("#downloadPlatformTabs"))
    dl_snapshots: list[str] = [page.locator("body").inner_text()]
    for idx in range(platform_tabs.count()):
        platform_tabs.nth(idx).click()
        page.wait_for_timeout(80)
        dl_snapshots.append(page.locator("body").inner_text())

    dl_text = "\n".join(dl_snapshots)
    assert "kas-windows-sac-safe.zip" in dl_text
    assert "kas-android.apk" in dl_text
    assert "kas-linux-x64" not in dl_text


# ---------------------------------------------------------------------------
# Journey 5: Whole-Site Integrity, Link Hygiene, Anti-Cliché Visual & No-macOS Audit
# ---------------------------------------------------------------------------


def test_whole_site_link_hygiene_images_anti_cliche_palette_and_no_macos(
    website_url: str,
    website_page: Callable[..., PageGuard],
) -> None:
    """Crawls all 4 pages: all local links/assets return 200, all images load, palette is non-cliché, zero macOS installers."""
    checked_local_urls: dict[str, int] = {}
    base_origin = urlparse(website_url)

    for page_name in PAGES:
        guard = website_page(viewport=VIEWPORT_DESKTOP, github_mode="fallback_403")
        page = guard.goto(page_name)

        # 1. Verify Light default background luminance (Archival Paper #f6f5f1 family)
        light_lum = get_body_luminance(page)
        assert light_lum > 0.85, f"{page_name}: default light bg luminance should be > 0.85, got {light_lum:.3f}"

        # 2. Verify all <img> elements loaded cleanly (no broken placeholder boxes)
        broken_imgs = page.evaluate(
            """() => Array.from(document.querySelectorAll('img'))
                .filter(img => !img.complete || img.naturalWidth === 0)
                .map(img => img.getAttribute('src') || '(no src)')"""
        )
        assert broken_imgs == [], f"{page_name}: broken <img> elements found: {broken_imgs}"

        # 3. Collect all internal links/resources (`<a href>`, `<link href>`, `<script src>`, `<img src>`)
        refs = page.evaluate(
            """() => {
                const out = [];
                for (const el of document.querySelectorAll('a[href], link[href], script[src], img[src]')) {
                    const attr = el.hasAttribute('href') ? 'href' : 'src';
                    const raw = (el.getAttribute(attr) || '').trim();
                    if (!raw || raw.startsWith('#') || raw.startsWith('mailto:') || raw.startsWith('javascript:') || raw.startsWith('data:')) {
                        continue;
                    }
                    out.push(raw);
                }
                return out;
            }"""
        )

        # Zero macOS binary downloads anywhere on site
        for raw in refs:
            assert not (
                raw.lower().endswith(".dmg")
                or raw.lower().endswith(".pkg")
                or "kas-macos" in raw.lower()
                or "kas-darwin" in raw.lower()
            ), f"{page_name}: forbidden macOS installer link found: {raw!r}"

            resolved = urljoin(page.url, raw)
            parsed = urlparse(resolved)
            if parsed.scheme in {"http", "https"} and parsed.netloc == base_origin.netloc:
                clean_url = parsed._replace(fragment="").geturl()
                if clean_url not in checked_local_urls:
                    status, _, _ = http_get(clean_url)
                    checked_local_urls[clean_url] = status

        # 4. Toggle to Dark mode and audit Obsidian Ink bg + anti-cliché accent (no purple-on-dark!)
        page.locator("#themeToggleBtn").click()
        page.wait_for_timeout(100)
        dark_rgb = get_body_bg_rgb(page)
        dark_lum = get_body_luminance(page)
        assert dark_lum < 0.08, f"{page_name}: dark bg luminance should be < 0.08, got {dark_lum:.3f}"
        assert not is_purple_hue(dark_rgb), f"{page_name}: dark background must not be purple: {dark_rgb}"

        # Check computed color, backgroundColor, and borderColor of visible links, buttons, and primary CTAs
        # in dark mode FIRST (so purple UI elements fail even if --accent is unset or misconfigured).
        interactive_colors: list[dict[str, str]] = page.evaluate(
            """() => {
                const selector = 'a, button, [role="button"], #heroPrimaryCta, [class*="cta" i], [class*="primary" i]';
                const samples = [];
                for (const el of document.querySelectorAll(selector)) {
                    const style = getComputedStyle(el);
                    const rect = el.getBoundingClientRect();
                    if (style.display === 'none' || style.visibility === 'hidden' || rect.width === 0 || rect.height === 0) {
                        continue;
                    }
                    const label = el.tagName.toLowerCase() + (el.id ? '#' + el.id : '');
                    samples.push({
                        label,
                        color: style.color,
                        backgroundColor: style.backgroundColor,
                        borderTopColor: style.borderTopColor,
                    });
                }
                return samples;
            }"""
        )
        for sample in interactive_colors:
            for prop in ("color", "backgroundColor", "borderTopColor"):
                val = sample.get(prop, "")
                if not val or val == "transparent":
                    continue
                r, g, b, alpha = parse_rgb(val)
                if alpha > 0.05:
                    assert not is_purple_hue((r, g, b)), (
                        f"{page_name}: dark-mode {sample['label']} uses forbidden cliché purple {prop}="
                        f"rgb({r}, {g}, {b})"
                    )

        # Also assert :root defines --accent (PROJECT.md dual-theme token) with NO fallback mask and non-purple hue
        raw_accent_token = str(
            page.evaluate("() => getComputedStyle(document.documentElement).getPropertyValue('--accent').trim()")
        )
        assert raw_accent_token, (
            f"{page_name}: dark mode must define CSS token --accent on :root (per PROJECT.md dual-theme contract)"
        )
        accent_css = page.evaluate(
            """() => {
                const probe = document.createElement('span');
                probe.style.color = 'var(--accent)';
                document.body.appendChild(probe);
                const computed = getComputedStyle(probe).color;
                probe.remove();
                return computed;
            }"""
        )
        accent_r, accent_g, accent_b, _ = parse_rgb(str(accent_css))
        assert not is_purple_hue((accent_r, accent_g, accent_b)), (
            f"{page_name}: dark-mode --accent must NOT be purple/violet cliché, got rgb({accent_r}, {accent_g}, {accent_b})"
        )

        guard.assert_clean()

    assert len(checked_local_urls) >= 8, f"Expected to crawl >= 8 local URLs across 4 pages, got {checked_local_urls}"
    broken_local = {u: s for u, s in checked_local_urls.items() if s != 200}
    assert broken_local == {}, f"Broken internal site links/assets detected: {broken_local}"

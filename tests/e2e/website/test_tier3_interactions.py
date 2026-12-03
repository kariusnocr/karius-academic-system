"""Tier 3 — Cross-Feature Interaction Tests for the official KAS website (`website/`)."""

from __future__ import annotations

import json
from typing import Callable

import pytest

from .conftest import (
    VERIFIED_V290_SHA256,
    VIEWPORT_DESKTOP,
    VIEWPORT_MOBILE,
    PageGuard,
    assert_no_horizontal_overflow,
    click_nav_link_and_wait,
    get_body_luminance,
    get_tab_items,
    read_text_or_value,
    select_sha_asset,
    select_v6_preset,
    toggle_v6_type,
    wait_for_i18n_ready,
)

pytestmark = pytest.mark.e2e


# ---------------------------------------------------------------------------
# 1. Theme + Language Persistence Across Full Multi-Page Navigation & Reload
# ---------------------------------------------------------------------------


def test_theme_and_language_persist_across_multi_page_navigation_and_reload(
    website_page: Callable[..., PageGuard],
) -> None:
    """Switching to Dark + English on `index.html` persists across real `#primaryNav` hops and reload."""
    guard = website_page(viewport=VIEWPORT_DESKTOP, github_mode="fallback_403")
    page = guard.goto("index.html")
    wait_for_i18n_ready(page)

    # Toggle Dark mode and English
    page.locator("#themeToggleBtn").click()
    page.locator("#langToggleBtn").click()
    page.wait_for_timeout(120)

    assert page.evaluate("() => document.documentElement.getAttribute('data-theme')") == "dark"
    assert page.evaluate("() => document.documentElement.getAttribute('lang')") == "en"
    assert get_body_luminance(page) < 0.08

    # Traverse real navigation links across all remaining pages and back to index.html
    for target_href in ("download.html", "docs.html", "changelog.html", "index.html"):
        if target_href == "index.html":
            nav_link = page.locator(
                '#primaryNav a[href*="index.html"], #primaryNav a[href="./"], #primaryNav a[href="/"]'
            ).first
            if nav_link.count() == 0:
                nav_link = page.locator(
                    'header a[href*="index.html"], header a[href="./"], header a[href="/"]'
                ).first
        else:
            nav_link = page.locator(f'#primaryNav a[href*="{target_href}"]').first
        assert nav_link.count() >= 1, f"Could not find navigation link to {target_href!r}"
        click_nav_link_and_wait(page, nav_link, expected_fragment=target_href)

        assert page.evaluate("() => document.documentElement.getAttribute('data-theme')") == "dark", (
            f"Dark theme reverted on navigation to {target_href}"
        )
        assert page.evaluate("() => document.documentElement.getAttribute('lang')") == "en", (
            f"English language reverted on navigation to {target_href}"
        )
        assert get_body_luminance(page) < 0.08, f"Body luminance did not stay dark on {target_href}"

    # Hard reload and confirm persistence from localStorage
    page.reload(wait_until="networkidle")
    page.wait_for_timeout(120)
    assert page.evaluate("() => document.documentElement.getAttribute('data-theme')") == "dark"
    assert page.evaluate("() => document.documentElement.getAttribute('lang')") == "en"
    assert page.evaluate("() => localStorage.getItem('kas_site_theme')") == "dark"
    assert page.evaluate("() => localStorage.getItem('kas_site_lang')") == "en"


# ---------------------------------------------------------------------------
# 2. Live VI <-> EN Toggling Inside Stateful Interactive Widgets
# ---------------------------------------------------------------------------


def test_live_lang_toggle_preserves_state_in_v6_simulator(
    website_page: Callable[..., PageGuard],
) -> None:
    """Toggling VI ↔ EN on `index.html` keeps `#v6Input` & preset intact while re-translating `#v6RulesList`/UI."""
    guard = website_page()
    page = guard.goto("index.html")
    wait_for_i18n_ready(page)

    custom_input = "  [01]  giao_trinh_triet_hoc_vnu.PDF  "
    toggle_v6_type(page, "file")
    select_v6_preset(page, "academic_v6")
    page.locator("#v6Input").fill(custom_input)
    page.wait_for_timeout(100)

    out_vi = read_text_or_value(page.locator("#v6Output"))
    rules_vi = page.locator("#v6RulesList").inner_text().strip()
    assert out_vi.endswith(".pdf") and rules_vi

    page.locator("#langToggleBtn").click()
    page.wait_for_timeout(120)

    assert page.evaluate("() => document.documentElement.lang") == "en"
    assert page.locator("#v6Input").input_value() == custom_input, "#v6Input value lost on language toggle"
    assert read_text_or_value(page.locator("#v6Output")) == out_vi, "#v6Output unexpectedly changed on language toggle"
    rules_en = page.locator("#v6RulesList").inner_text().strip()
    assert rules_en and rules_en != rules_vi, (
        f"#v6RulesList should re-translate dynamically on kas:langchange: vi={rules_vi!r}, en={rules_en!r}"
    )


def test_live_lang_toggle_preserves_selected_asset_in_sha256_verifier(
    website_page: Callable[..., PageGuard],
) -> None:
    """Toggling VI ↔ EN on `download.html` keeps `kas-android.apk` selected and preserves its 64-char SHA-256 hash."""
    guard = website_page(github_mode="fallback_403")
    page = guard.goto("download.html")
    wait_for_i18n_ready(page)

    asset_select = page.locator("#shaAssetSelect")
    selected_token = select_sha_asset(page, "kas-android.apk")

    expected_apk_sha = VERIFIED_V290_SHA256["kas-android.apk"]
    assert expected_apk_sha in read_text_or_value(page.locator("#shaExpectedHash")).lower()
    h1_vi = page.locator("h1:visible").first.inner_text().strip()
    banner_vi = page.locator("#osDetectBanner").inner_text().strip()

    page.locator("#langToggleBtn").click()
    page.wait_for_timeout(120)

    assert page.evaluate("() => document.documentElement.lang") == "en"
    current_val, current_label = asset_select.evaluate(
        "el => [el.value || '', (el.options[el.selectedIndex]?.textContent || '').trim()]"
    )
    assert (
        current_val == selected_token
        or "kas-android.apk" in current_val.lower()
        or "kas-android.apk" in current_label.lower()
    ), f"Selected asset reset after VI -> EN toggle: value={current_val!r}, label={current_label!r}"
    assert expected_apk_sha in read_text_or_value(page.locator("#shaExpectedHash")).lower()
    assert page.locator("h1:visible").first.inner_text().strip() != h1_vi
    assert page.locator("#osDetectBanner").inner_text().strip() != banner_vi


def test_live_lang_toggle_preserves_cli_search_and_mcp_tab_on_docs(
    website_page: Callable[..., PageGuard],
) -> None:
    """Toggling VI ↔ EN on `docs.html` preserves `#cliSearchInput` query and `#mcpConfigCode` validity while translating."""
    guard = website_page()
    page = guard.goto("docs.html")
    wait_for_i18n_ready(page)

    page.locator("#cliSearchInput").fill("mcp")
    page.wait_for_timeout(100)
    assert "mcp" in page.locator("#cliCommandList").inner_text().lower()

    mcp_tabs = get_tab_items(page.locator("#mcpClientTabs"))
    if mcp_tabs.count() >= 2:
        mcp_tabs.nth(1).click()
        page.wait_for_timeout(80)
    cfg_before = read_text_or_value(page.locator("#mcpConfigCode"))
    assert json.loads(cfg_before)

    h1_vi = page.locator("h1:visible").first.inner_text().strip()
    page.locator("#langToggleBtn").click()
    page.wait_for_timeout(120)

    assert page.evaluate("() => document.documentElement.lang") == "en"
    assert page.locator("h1:visible").first.inner_text().strip() != h1_vi
    assert page.locator("#cliSearchInput").input_value() == "mcp", "#cliSearchInput cleared after VI -> EN toggle"
    assert "mcp" in page.locator("#cliCommandList").inner_text().lower()
    cfg_after = read_text_or_value(page.locator("#mcpConfigCode"))
    assert json.loads(cfg_after), "#mcpConfigCode must remain valid JSON after language toggle"
    if mcp_tabs.count() >= 2:
        tab1 = mcp_tabs.nth(1)
        tab1_active = (
            tab1.get_attribute("aria-selected") == "true"
            or tab1.get_attribute("aria-pressed") == "true"
            or "active" in (tab1.get_attribute("class") or "").lower()
            or "selected" in (tab1.get_attribute("class") or "").lower()
        )
        assert cfg_after == cfg_before or tab1_active, (
            f"Selected MCP client tab was not preserved across VI -> EN toggle: before={cfg_before!r}, after={cfg_after!r}"
        )


# ---------------------------------------------------------------------------
# 3. Dark Mode + Mobile Nav Drawer (390x844) + Viewport Resize -> Desktop
# ---------------------------------------------------------------------------


def test_dark_mode_mobile_nav_drawer_and_resize_to_desktop(
    website_page: Callable[..., PageGuard],
) -> None:
    """Dark mode + mobile drawer toggle + navigation + resizing 390x844 -> 1280x800 causes zero breakage."""
    guard = website_page(viewport=VIEWPORT_MOBILE)
    page = guard.goto("index.html")

    # Enable Dark mode on Mobile
    page.locator("#themeToggleBtn").click()
    page.wait_for_timeout(100)
    assert page.evaluate("() => document.documentElement.getAttribute('data-theme')") == "dark"
    assert get_body_luminance(page) < 0.08
    assert_no_horizontal_overflow(page, context_label="mobile dark index.html")

    # Open mobile drawer, verify nav visible, close, re-open and click docs.html
    toggle = page.locator("#mobileNavToggle")
    assert toggle.is_visible()
    toggle.click()
    page.wait_for_timeout(100)
    assert toggle.get_attribute("aria-expanded") == "true"
    assert page.locator("#primaryNav").is_visible()

    toggle.click()
    page.wait_for_timeout(100)
    assert toggle.get_attribute("aria-expanded") == "false"

    toggle.click()
    page.wait_for_timeout(100)
    click_nav_link_and_wait(
        page,
        page.locator('#primaryNav a[href*="docs.html"]').first,
        expected_fragment="docs.html",
    )
    assert page.evaluate("() => document.documentElement.getAttribute('data-theme')") == "dark"
    assert_no_horizontal_overflow(page, context_label="mobile dark docs.html")

    # Resize viewport dynamically from Mobile to Desktop
    page.set_viewport_size(VIEWPORT_DESKTOP)
    page.wait_for_timeout(150)
    assert page.locator("#primaryNav").is_visible(), "#primaryNav must be visible after resizing to desktop"
    assert_no_horizontal_overflow(page, context_label="resized desktop dark docs.html")


# ---------------------------------------------------------------------------
# 4. Live Mocked Newer GitHub Release (v2.10.0) + sessionStorage Caching
# ---------------------------------------------------------------------------


def test_live_mocked_v2100_release_and_session_storage_cache_across_pages(
    website_page: Callable[..., PageGuard],
) -> None:
    """Mocked GitHub `v2.10.0` updates `#releaseVersionBadge`, caches in `kas_latest_release_v1`, and renders on `changelog.html`."""
    guard = website_page(github_mode="mock_v2100")
    page = guard.goto("download.html")

    # Wait for async live GitHub release hydration
    page.wait_for_function(
        "() => (document.querySelector('#releaseVersionBadge')?.textContent || '').includes('v2.10.0')",
        timeout=5000,
    )
    assert "v2.10.0" in page.locator("#releaseVersionBadge").inner_text()

    cached_raw = page.evaluate("() => sessionStorage.getItem('kas_latest_release_v1')")
    assert cached_raw, "Expected sessionStorage['kas_latest_release_v1'] to be populated after live fetch"
    assert "v2.10.0" in cached_raw, f"Expected cached sessionStorage payload to contain v2.10.0, got: {cached_raw[:200]}"

    # Navigate to changelog.html in the same session and verify v2.10.0 appears in #releaseTimeline
    page = guard.goto("changelog.html")
    page.wait_for_function(
        "() => (document.querySelector('#releaseTimeline')?.textContent || '').includes('v2.10.0')",
        timeout=5000,
    )
    assert "v2.10.0" in page.locator("#releaseTimeline").inner_text()

    # Now simulate GitHub API outage ("abort") and return to download.html: cached sessionStorage must serve v2.10.0 cleanly
    guard.set_github_mode("abort")
    page = guard.goto("download.html")
    page.wait_for_timeout(200)
    assert "v2.10.0" in page.locator("#releaseVersionBadge").inner_text(), (
        "Cached sessionStorage release v2.10.0 should continue working when subsequent API requests fail"
    )

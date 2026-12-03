"""Tier 2 — Boundary, Edge, Resilience, Accessibility & Responsive Tests for the KAS website (`website/`)."""

from __future__ import annotations

from typing import Callable

import pytest

from .conftest import (
    EXPECTED_V290_TAG,
    PAGES,
    UA_ANDROID,
    UA_LINUX,
    UA_MACOS,
    UA_WINDOWS,
    VIEWPORT_DESKTOP,
    VIEWPORT_MOBILE,
    VIEWPORT_TABLET,
    PageGuard,
    assert_no_horizontal_overflow,
    get_tab_items,
    has_vietnamese_diacritics,
    read_text_or_value,
    select_v6_preset,
    toggle_v6_type,
)

pytestmark = pytest.mark.e2e


# ---------------------------------------------------------------------------
# 1. Chuẩn V6 Simulator Edge, Forbidden Chars, XSS & Long-String Boundaries
# ---------------------------------------------------------------------------


def test_v6_simulator_edge_inputs_forbidden_chars_xss_and_long_strings(
    website_page: Callable[..., PageGuard],
) -> None:
    """`#v6Input` safely handles empty, whitespace, OS-forbidden chars, XSS payloads, heavy diacritics, and 260+ chars."""
    guard = website_page()
    page = guard.goto("index.html")

    v6_input = page.locator("#v6Input")
    v6_output = page.locator("#v6Output")
    v6_rules = page.locator("#v6RulesList")

    toggle_v6_type(page, "file")
    select_v6_preset(page, "academic_v6")

    # Empty string & whitespace-only: zero JS errors, #v6Output stays attached and not display:none
    for blank in ("", "     "):
        v6_input.fill(blank)
        page.wait_for_timeout(80)
        assert v6_output.count() == 1, "#v6Output detached on empty/whitespace input"
        display_val = str(v6_output.evaluate("el => getComputedStyle(el).display"))
        assert display_val != "none", f"#v6Output unexpectedly hidden (display: none) on blank input {blank!r}"

    # OS-forbidden chars <>:"/\|?* must NEVER survive in #v6Output across presets
    forbidden_input = 'file<>:"/\\|?*.txt'
    for preset in ("academic_v6", "general_clean", "snake_case_dev", "kebab_web"):
        select_v6_preset(page, preset)
        v6_input.fill(forbidden_input)
        page.wait_for_timeout(80)
        out = read_text_or_value(v6_output)
        for bad_ch in '<>:"/\\|?*':
            assert bad_ch not in out, f"Preset {preset!r} leaked forbidden OS char {bad_ch!r} in output: {out!r}"

    # XSS injection attempt must NEVER execute or inject live DOM elements
    xss_payload = '<img src=x onerror="window.__xss=1">.pdf'
    select_v6_preset(page, "academic_v6")
    v6_input.fill(xss_payload)
    page.wait_for_timeout(120)
    assert page.evaluate("() => window.__xss === undefined"), "XSS payload executed in V6 simulator!"
    assert v6_output.locator("img").count() == 0, "Raw HTML <img> was injected into #v6Output"
    assert v6_rules.locator("img").count() == 0, "Raw HTML <img> was injected into #v6RulesList"

    # Heavy Vietnamese diacritics
    heavy_vi = "Đường Đến Đỉnh Vinh Quang — Nghiên Cứu Khảo Cổ Học 2026.PDF"
    v6_input.fill(heavy_vi)
    select_v6_preset(page, "academic_v6")
    out_vi = read_text_or_value(v6_output)
    assert out_vi.endswith(".pdf")
    assert has_vietnamese_diacritics(out_vi), f"academic_v6 lost Vietnamese diacritics: {out_vi!r}"

    select_v6_preset(page, "kebab_web")
    out_kebab = read_text_or_value(v6_output)
    assert not has_vietnamese_diacritics(out_kebab), f"kebab_web failed to strip heavy diacritics: {out_kebab!r}"
    assert "duong" in out_kebab and out_kebab.endswith(".pdf")

    # Very long string (260+ chars) handled cleanly without crashing or horizontal overflow
    long_name = "tai_lieu_nghien_cuu_hoc_thuat_" * 9 + "tong_hop.PDF"
    assert len(long_name) > 250
    select_v6_preset(page, "academic_v6")
    v6_input.fill(long_name)
    page.wait_for_timeout(100)
    out_long = read_text_or_value(v6_output)
    assert out_long.endswith(".pdf"), f"Long input should still produce .pdf output: {out_long!r}"
    assert_no_horizontal_overflow(page, context_label="index.html after 260+ char V6 input")


# ---------------------------------------------------------------------------
# 2. Docs CLI Search Edge Inputs & XSS Resilience
# ---------------------------------------------------------------------------


def test_cli_search_edge_inputs_case_insensitivity_xss_and_empty_state(
    website_page: Callable[..., PageGuard],
) -> None:
    """`#cliSearchInput` handles empty, whitespace, uppercase, XSS payloads, and nonexistent queries gracefully."""
    guard = website_page()
    page = guard.goto("docs.html")

    search = page.locator("#cliSearchInput")
    cmd_list = page.locator("#cliCommandList")
    initial_text = cmd_list.inner_text()
    assert len(initial_text.strip()) > 100

    # Uppercase / mixed-case search must match case-insensitively
    for query, expected_sub in (("MCP", "mcp"), ("DUYET", "duyet")):
        search.fill(query)
        page.wait_for_timeout(100)
        assert expected_sub in cmd_list.inner_text().lower(), (
            f"Case-insensitive search failed for query {query!r}"
        )

    # XSS payload must not execute or inject <script> tags
    search.fill("<script>window.__xss=1</script>")
    page.wait_for_timeout(120)
    assert page.evaluate("() => window.__xss === undefined"), "XSS executed inside #cliSearchInput!"
    assert cmd_list.locator("script").count() == 0, "Injected <script> element inside #cliCommandList"

    # Nonexistent query shows graceful empty-state feedback (and does not show unrelated commands)
    search.fill("zzz_nonexistent_command_99999")
    page.wait_for_timeout(100)
    empty_state_text = cmd_list.inner_text().lower()
    assert "kas setup" not in empty_state_text, "Nonexistent CLI query still rendered unrelated commands"
    assert empty_state_text.strip(), "Nonexistent CLI query should show graceful empty-state feedback"

    # Whitespace-only and empty string restore full command list
    for reset_q in ("   ", ""):
        search.fill(reset_q)
        page.wait_for_timeout(100)
        assert len(cmd_list.inner_text()) >= len(initial_text) - 10


# ---------------------------------------------------------------------------
# 3. Corrupt / Invalid `localStorage` Resilience Across All 4 Pages
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("page_name", PAGES)
def test_corrupt_local_storage_falls_back_safely_to_light_vi(
    website_page: Callable[..., PageGuard],
    page_name: str,
) -> None:
    """Pre-seeded invalid `kas_site_theme` and `kas_site_lang` fall back safely to `light` and `vi`."""
    corrupt_seed = """
    (() => {
      try {
        localStorage.setItem('kas_site_theme', 'neon-purple');
        localStorage.setItem('kas_site_lang', 'xx-invalid');
      } catch (_e) {}
    })();
    """
    guard = website_page(init_scripts=[corrupt_seed])
    page = guard.goto(page_name)

    assert page.evaluate("() => document.documentElement.getAttribute('data-theme')") == "light"
    assert page.evaluate("() => document.documentElement.getAttribute('lang')") == "vi"
    guard.assert_clean()


# ---------------------------------------------------------------------------
# 4. GitHub API Failure Modes (403, 500, Network Abort) Fallback Gracefully
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("github_mode", ["fallback_403", "fallback_500", "abort"])
def test_github_api_failures_fallback_gracefully_on_download_and_changelog(
    website_page: Callable[..., PageGuard],
    github_mode: str,
) -> None:
    """HTTP 403, HTTP 500, and network aborts from GitHub API fall back to `v2.9.0` with zero JS errors."""
    guard = website_page(github_mode=github_mode)

    page = guard.goto("download.html")
    assert EXPECTED_V290_TAG in page.locator("#releaseVersionBadge").inner_text()
    assert page.locator("#shaAssetSelect option").count() >= 5

    page = guard.goto("changelog.html")
    timeline_text = page.locator("#releaseTimeline").inner_text()
    assert "v2.9.0" in timeline_text and "v1.9.0" in timeline_text

    guard.assert_clean()


# ---------------------------------------------------------------------------
# 5. OS Detection Matrix Across Windows, Android (Supported) and Linux / macOS (Unsupported)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("ua", "expected_tokens"),
    [
        (UA_WINDOWS, ("windows",)),
        (UA_ANDROID, ("android",)),
    ],
)
def test_download_os_detection_supported_platforms(
    website_page: Callable[..., PageGuard],
    ua: str,
    expected_tokens: tuple[str, ...],
) -> None:
    """`#osDetectBanner` detects Windows and Android User-Agents accurately."""
    guard = website_page(user_agent=ua, github_mode="fallback_403")
    page = guard.goto("download.html")
    banner_text = page.locator("#osDetectBanner").inner_text().lower()
    assert any(tok in banner_text for tok in expected_tokens), (
        f"Expected one of {expected_tokens} in #osDetectBanner for UA {ua!r}, got: {banner_text!r}"
    )


@pytest.mark.parametrize(
    ("ua", "os_token"),
    [
        (UA_MACOS, "mac"),
        (UA_LINUX, "linux"),
    ],
)
def test_download_os_detection_unsupported_platforms_show_polite_notice(
    website_page: Callable[..., PageGuard],
    ua: str,
    os_token: str,
) -> None:
    """macOS and Linux UAs display a polite unsupported notice in `#osDetectBanner` and offer NO `.dmg`/Linux binary links."""
    guard = website_page(user_agent=ua, github_mode="fallback_403")
    page = guard.goto("download.html")

    banner_text = page.locator("#osDetectBanner").inner_text().lower()
    assert os_token in banner_text, (
        f"Unsupported UA should mention {os_token!r} in #osDetectBanner, got: {banner_text!r}"
    )
    assert any(
        hint in banner_text
        for hint in ("chưa hỗ trợ", "không hỗ trợ", "ngừng hỗ trợ", "not supported", "unsupported", "windows")
    ), f"Unsupported OS banner should politely explain unsupported status: {banner_text!r}"

    bad_links = page.evaluate(
        """() => Array.from(document.querySelectorAll('a[href]'))
            .map(a => a.getAttribute('href') || '')
            .filter(href => /\\.(dmg|pkg)(\\?|$)/i.test(href) || /kas-macos|kas-darwin|kas-linux/i.test(href))"""
    )
    assert bad_links == [], f"download.html must NOT offer macOS/Linux installer links: {bad_links}"


# ---------------------------------------------------------------------------
# 6. Responsive Layout Integrity (Zero Horizontal Overflow across 3 Viewports x 4 Pages)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("viewport_name", "viewport"),
    [
        ("desktop", VIEWPORT_DESKTOP),
        ("tablet", VIEWPORT_TABLET),
        ("mobile", VIEWPORT_MOBILE),
    ],
)
@pytest.mark.parametrize("page_name", PAGES)
def test_responsive_zero_horizontal_overflow(
    website_page: Callable[..., PageGuard],
    viewport_name: str,
    viewport: dict[str, int],
    page_name: str,
) -> None:
    """Every page renders with zero horizontal overflow across Desktop (1280x800), Tablet (768x1024), Mobile (390x844)."""
    guard = website_page(viewport=viewport)
    page = guard.goto(page_name)
    assert_no_horizontal_overflow(page, context_label=f"{page_name} @ {viewport_name}")


# ---------------------------------------------------------------------------
# 7. Keyboard Accessibility & ARIA Contracts
# ---------------------------------------------------------------------------


def test_keyboard_activation_and_aria_contracts_desktop_and_mobile(
    website_page: Callable[..., PageGuard],
) -> None:
    """Theme toggle, language toggle, tab controls, and mobile nav drawer support keyboard activation & valid ARIA."""
    # Desktop keyboard activation on #themeToggleBtn and #langToggleBtn
    guard = website_page(viewport=VIEWPORT_DESKTOP)
    page = guard.goto("index.html")

    theme_btn = page.locator("#themeToggleBtn")
    lang_btn = page.locator("#langToggleBtn")

    theme_btn.focus()
    assert page.evaluate("() => document.activeElement && document.activeElement.id") == "themeToggleBtn"
    before_pressed = theme_btn.get_attribute("aria-pressed")
    page.keyboard.press("Enter")
    page.wait_for_timeout(100)
    assert page.evaluate("() => document.documentElement.getAttribute('data-theme')") == "dark"
    assert theme_btn.get_attribute("aria-pressed") != before_pressed

    page.keyboard.press("Space")
    page.wait_for_timeout(100)
    assert page.evaluate("() => document.documentElement.getAttribute('data-theme')") == "light"

    lang_btn.focus()
    assert page.evaluate("() => document.activeElement && document.activeElement.id") == "langToggleBtn"
    page.keyboard.press("Enter")
    page.wait_for_timeout(100)
    assert page.evaluate("() => document.documentElement.getAttribute('lang')") == "en"

    # Tab controls expose observable active ARIA / state attributes
    tabs = get_tab_items(page.locator("#pillarTabs"))
    tabs.nth(2).focus()
    page.keyboard.press("Enter")
    page.wait_for_timeout(80)
    tab2 = tabs.nth(2)
    tab2_active = (
        tab2.get_attribute("aria-selected") == "true"
        or tab2.get_attribute("aria-pressed") == "true"
        or "active" in (tab2.get_attribute("class") or "").lower()
    )
    assert tab2_active, "Keyboard Enter on pillar tab must activate it"

    # Mobile navigation drawer (#mobileNavToggle aria-expanded + keyboard Space/Enter)
    m_guard = website_page(viewport=VIEWPORT_MOBILE)
    m_page = m_guard.goto("index.html")
    nav_toggle = m_page.locator("#mobileNavToggle")
    assert nav_toggle.is_visible(), "#mobileNavToggle must be visible on mobile (390x844)"
    initial_expanded = nav_toggle.get_attribute("aria-expanded")
    assert initial_expanded in {"false", "true"}, (
        f"#mobileNavToggle must set aria-expanded, got {initial_expanded!r}"
    )

    nav_toggle.focus()
    m_page.keyboard.press("Enter")
    m_page.wait_for_timeout(100)
    assert nav_toggle.get_attribute("aria-expanded") == "true", (
        "#mobileNavToggle aria-expanded must become 'true' when opened via keyboard"
    )
    assert m_page.locator("#primaryNav").is_visible(), "#primaryNav must be visible when mobile drawer is open"

    nav_toggle.focus()
    m_page.keyboard.press("Space")
    m_page.wait_for_timeout(100)
    assert nav_toggle.get_attribute("aria-expanded") == "false", (
        "#mobileNavToggle aria-expanded must return to 'false' when closed via keyboard"
    )

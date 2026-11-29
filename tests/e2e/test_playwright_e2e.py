"""Kiểm thử E2E trên trình duyệt thật bằng Playwright (`@pytest.mark.e2e`) cho Karius Academic System (KAS) v2.4.0.

Chạy cục bộ hoặc trong CI khi có Playwright:
    pip install -e ".[web,e2e]"
    playwright install chromium
    pytest -m e2e tests/e2e/test_playwright_e2e.py
"""

from __future__ import annotations

import os
import socket
import tempfile
from pathlib import Path
from typing import Iterator

import pytest

from karius_academic_system import core as sc
from karius_academic_system.web.app import start_embedded_server

playwright_sync = pytest.importorskip("playwright.sync_api")


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@pytest.fixture()
def live_kas_url() -> Iterator[str]:
    with tempfile.TemporaryDirectory() as td:
        base = Path(td)
        vault_dir = base / "e2e_vault"
        (vault_dir / "[01] HỌC THUẬT").mkdir(parents=True)
        (vault_dir / "[01] HỌC THUẬT" / "DeCuongTrietHoc.md").write_text("# Triết học Kant\nNội dung E2E\n", encoding="utf-8")

        prev_env = {k: os.environ.get(k) for k in ("KAS_CONFIG_DIR", "KAS_DATA_DIR")}
        os.environ["KAS_CONFIG_DIR"] = str(base / "cfg")
        os.environ["KAS_DATA_DIR"] = str(base / "data")
        sc.get_vault_registry().add_vault(str(vault_dir), slug="e2e-vault", name="Kho E2E", activate=True)
        sc.reload_config("e2e-vault")

        port = _free_port()
        _, stop_fn, _ = start_embedded_server("127.0.0.1", port, prefer_stdlib=True)
        try:
            yield f"http://127.0.0.1:{port}"
        finally:
            stop_fn()
            for k, v in prev_env.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
            sc.reload_config()


@pytest.mark.e2e
def test_playwright_desktop_and_mobile_workspace_flows(live_kas_url: str) -> None:
    """Mở giao diện Web KAS v2.4.0 trên Chromium không đầu, kiểm tra không có lỗi JS và thao tác các mô-đun cốt lõi."""
    with playwright_sync.sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        try:
            # 1. Desktop viewport (1280x800)
            page = browser.new_page(viewport={"width": 1280, "height": 800})
            page_errors = []
            page.on("pageerror", lambda err: page_errors.append(str(err)))

            page.goto(live_kas_url, wait_until="networkidle")
            assert "KAS" in page.title()
            ver_badge = page.locator("#verTag").inner_text()
            assert ver_badge.startswith("v2.")

            # Xác nhận các nút công cụ Học thuật & Đồng bộ đã khởi tạo không lỗi
            page.wait_for_timeout(600)
            assert page.evaluate("typeof globalThis.KASVirtual === 'object'")
            assert page.evaluate("typeof globalThis.KASEvents === 'object'")
            assert page.evaluate("typeof globalThis.KASRagStudio === 'object'")
            assert page.evaluate("typeof globalThis.KASSyncCenter === 'object'")

            # Mở Trung tâm Đồng bộ & Mã QR ghép nối
            page.evaluate("globalThis.KASSyncCenter.openSyncCenterModal('qr')")
            page.wait_for_selector("#kasSyncCenterModal", state="visible", timeout=5000)
            assert page.locator("#kasSyncCenterModal svg").count() >= 1
            page.locator("#kasSyncModalClose").click()

            assert page_errors == [], f"Phát hiện lỗi JS trên Desktop: {page_errors}"
            page.close()

            # 2. Android Mobile viewport (390x844)
            mobile = browser.new_page(viewport={"width": 390, "height": 844})
            mobile_errors = []
            mobile.on("pageerror", lambda err: mobile_errors.append(str(err)))
            mobile.goto(live_kas_url, wait_until="networkidle")
            assert "KAS" in mobile.title()
            assert mobile_errors == [], f"Phát hiện lỗi JS trên Mobile: {mobile_errors}"
            mobile.close()
        finally:
            browser.close()

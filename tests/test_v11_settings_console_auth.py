"""Bộ kiểm thử cho Cài đặt phần mềm KAS (`AppSettings`, ghi đè cấu hình, kiểm tra cập nhật, CLI `kas settings`)."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from karius_academic_system import __version__
from karius_academic_system import core as sc
from karius_academic_system.cli.main import main as kas_cli


class _FakeHTTPResponse:
    def __init__(self, body: dict, headers: dict[str, str] | None = None) -> None:
        self._bytes = json.dumps(body).encode("utf-8")
        self.headers = headers or {}

    def read(self) -> bytes:
        return self._bytes

    def __enter__(self) -> "_FakeHTTPResponse":
        return self

    def __exit__(self, *args) -> None:
        return None


class TestKASv11Settings(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self._env_backup = {
            k: os.environ.get(k)
            for k in (
                "KAS_CONFIG_DIR",
                "KAS_DATA_DIR",
                "KAS_ROOT_ID",
                "KAS_ROOT_NAME",
                "KAS_BACKEND",
                "GITHUB_TOKEN",
            )
        }
        os.environ["KAS_CONFIG_DIR"] = str(self.root / "cfg")
        os.environ["KAS_DATA_DIR"] = str(self.root / "data")
        for k in ("KAS_ROOT_ID", "KAS_ROOT_NAME", "KAS_BACKEND", "GITHUB_TOKEN"):
            os.environ.pop(k, None)
        sc.reload_config()

        self.vault_dir = self.root / "KhoKiemThu"
        (self.vault_dir / "Mon Hoc").mkdir(parents=True)
        (self.vault_dir / "Mon Hoc" / "Tai Lieu - 2026.pdf").write_text("noi dung", encoding="utf-8")
        self.assertEqual(kas_cli(["vault", "add", "Kho v11", str(self.vault_dir)]), 0)
        self.assertEqual(kas_cli(["quet"]), 0)

    def tearDown(self) -> None:
        for k, v in self._env_backup.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        sc.reload_config()
        self._tmp.cleanup()

    def test_app_settings_persistence_overrides_update_check_and_cli(self) -> None:
        self.assertEqual(__version__, __version__)
        default_st = sc.load_app_settings()
        self.assertEqual(default_st.theme, "dark")
        self.assertEqual(default_st.drive_backend, "auto")

        custom_data = self.root / "custom_data"
        st = sc.AppSettings(
            theme="light",
            language="en",
            default_tab="console",
            drive_backend="api",
            scan_workers=16,
            catalog_default_mode="full",
            ui_port=9123,
            data_dir_override=str(custom_data),
        )
        sc.save_app_settings(st)

        loaded = sc.load_app_settings()
        self.assertEqual(loaded.theme, "light")
        self.assertEqual(loaded.default_tab, "console")
        self.assertEqual(loaded.drive_backend, "api")
        self.assertEqual(loaded.scan_workers, 16)
        self.assertEqual(loaded.ui_port, 9123)
        self.assertEqual(sc.drive_backend_preference(), "api")

        os.environ.pop("KAS_DATA_DIR", None)
        sc.reload_config()
        self.assertEqual(sc.data_dir(), custom_data / "vaults" / "kho-v11")
        os.environ["KAS_DATA_DIR"] = str(self.root / "data")
        sc.reload_config()

        self.assertEqual(kas_cli(["settings", "show"]), 0)
        self.assertEqual(kas_cli(["settings", "set", "scan_workers", "24"]), 0)
        self.assertEqual(sc.load_app_settings().scan_workers, 24)
        self.assertEqual(kas_cli(["settings", "set", "invalid_key_xyz", "1"]), 1)

        fake_release = {
            "tag_name": "v9.9.9",
            "name": "KAS v9.9.9",
            "html_url": "https://github.com/kariusnocr/karius-academic-system/releases/tag/v9.9.9",
            "published_at": "2026-11-22T00:00:00Z",
        }
        with mock.patch("urllib.request.urlopen", return_value=_FakeHTTPResponse(fake_release)):
            upd = sc.check_latest_release()
        self.assertTrue(upd["ok"])
        self.assertTrue(upd["update_available"])
        self.assertEqual(upd["latest_version"], "9.9.9")

        self.assertEqual(kas_cli(["settings", "reset"]), 0)
        self.assertEqual(sc.load_app_settings().theme, "dark")


if __name__ == "__main__":
    unittest.main()

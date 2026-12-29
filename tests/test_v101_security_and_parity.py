"""KAS v1.0.1 Security & Parity Tests: LocalFSBackend traversal/symlink hardening and Security Gate."""

from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from karius_academic_system.core.drive_base import DriveError
from karius_academic_system.core.local_fs import LocalFSBackend, _safe_child_path, make_local_id

REPO_ROOT = Path(__file__).resolve().parents[1]
SECURITY_GATE_SCRIPT = REPO_ROOT / "scripts" / "verify_security_gate.py"


def _load_security_gate_module() -> Any:
    spec = importlib.util.spec_from_file_location("kas_verify_security_gate", SECURITY_GATE_SCRIPT)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class TestLocalFSPathTraversalAndSymlinks(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.base = Path(self._tmp.name)
        self.vault = self.base / "vault"
        self.outside = self.base / "outside"
        self.vault.mkdir()
        self.outside.mkdir()
        (self.outside / "secret.txt").write_text("top-secret-outside", encoding="utf-8")
        self.fs = LocalFSBackend(self.vault)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_safe_child_path_rejects_malicious_names(self) -> None:
        bad_names = [
            "",
            "   ",
            ".",
            "..",
            "../outside",
            "..\\outside",
            "nested/file.txt",
            "nested\\file.txt",
            "null\x00byte.txt",
        ]
        for bad in bad_names:
            with self.assertRaises(DriveError, msg=f"Expected DriveError for {bad!r}"):
                _safe_child_path(self.vault, self.vault, bad)

        good = _safe_child_path(self.vault, self.vault, "valid_note.md")
        self.assertEqual(good, (self.vault / "valid_note.md").resolve())

    def test_traversal_rejected_on_all_write_and_lookup_methods(self) -> None:
        sub_id = self.fs.mkdir("notes", self.fs.root_id)
        src_file = self.vault / "notes" / "doc.txt"
        src_file.write_text("hello", encoding="utf-8")
        doc_id = make_local_id(self.vault, src_file)

        bad_names = [
            "",
            ".",
            "..",
            "../escape",
            "..\\escape",
            "a/b",
            "a\\b",
            "evil\x00.txt",
        ]

        for bad in bad_names:
            with self.assertRaises(DriveError, msg=f"mkdir should reject {bad!r}"):
                self.fs.mkdir(bad, sub_id)
            with self.assertRaises(DriveError, msg=f"find_child should reject {bad!r}"):
                self.fs.find_child(sub_id, bad)
            with self.assertRaises(DriveError, msg=f"rename should reject {bad!r}"):
                self.fs.rename(doc_id, bad)
            with self.assertRaises(DriveError, msg=f"copy should reject {bad!r}"):
                self.fs.copy(doc_id, bad, sub_id)
            with self.assertRaises(DriveError, msg=f"create_shortcut should reject {bad!r}"):
                self.fs.create_shortcut(doc_id, sub_id, shortcut_name=bad)

        # Renaming the vault root itself must be rejected.
        with self.assertRaises(DriveError):
            self.fs.rename(self.fs.root_id, "renamed_root")

        # Upload rejects empty/dot/dotdot names and traversal names, while allowing normal external files.
        for bad_path in (Path(""), Path("."), Path("..")):
            with self.assertRaises(DriveError, msg=f"upload should reject {bad_path!r}"):
                self.fs.upload(bad_path, sub_id)

        with (
            mock.patch("karius_academic_system.core.local_fs.Path", return_value=types.SimpleNamespace(name="../escaped.txt")),
            self.assertRaises(DriveError),
        ):
            self.fs.upload(Path("dummy"), sub_id)

        # Legitimate upload and shortcut creation still succeed inside the vault.
        ext_src = self.outside / "legit.txt"
        ext_src.write_text("legit-content", encoding="utf-8")
        uploaded_id = self.fs.upload(ext_src, sub_id)
        self.assertTrue((self.vault / "notes" / "legit.txt").is_file())
        self.assertEqual(uploaded_id, "loc:notes/legit.txt")

        shortcut_id = self.fs.create_shortcut(doc_id, sub_id)
        self.assertEqual(shortcut_id, "loc:notes/doc.txt.url")
        self.assertFalse((self.base / "escape").exists())
        self.assertFalse((self.base / "escaped.txt").exists())

    def test_ls_and_search_skip_external_symlinks_when_os_permits(self) -> None:
        (self.vault / "inside.txt").write_text("inside", encoding="utf-8")
        link_file = self.vault / "ext_link.txt"
        link_dir = self.vault / "ext_dir"
        try:
            os.symlink(self.outside / "secret.txt", link_file)
            os.symlink(self.outside, link_dir, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("OS/user privileges do not allow creating symlinks")

        ls_names = [e["name"] for e in self.fs.ls(self.fs.root_id)]
        self.assertIn("inside.txt", ls_names)
        self.assertNotIn("ext_link.txt", ls_names)
        self.assertNotIn("ext_dir", ls_names)

        search_names = [e["name"] for e in self.fs.search()]
        self.assertIn("inside.txt", search_names)
        self.assertNotIn("ext_link.txt", search_names)
        self.assertNotIn("ext_dir", search_names)
        self.assertNotIn("secret.txt", search_names)

        with self.assertRaises(DriveError):
            self.fs.find_child(self.fs.root_id, "ext_link.txt")

    def test_ls_and_search_skip_outside_resolution_via_mock_resolve(self) -> None:
        (self.vault / "inside.txt").write_text("inside", encoding="utf-8")
        evil_entry = self.vault / "escaped_link.txt"
        evil_entry.write_text("placeholder", encoding="utf-8")
        evil_dir = self.vault / "escaped_dir"
        evil_dir.mkdir()
        (evil_dir / "hidden.txt").write_text("hidden", encoding="utf-8")

        outside_secret = (self.outside / "secret.txt").resolve()
        outside_dir = self.outside.resolve()
        orig_resolve = Path.resolve

        def fake_resolve(path_self: Path, strict: bool = False) -> Path:
            if path_self.name == "escaped_link.txt":
                return outside_secret
            if path_self.name == "escaped_dir":
                return outside_dir
            return orig_resolve(path_self, strict=strict)

        with mock.patch.object(Path, "resolve", fake_resolve):
            ls_names = [e["name"] for e in self.fs.ls(self.fs.root_id)]
            self.assertEqual(ls_names, ["inside.txt"])

            search_names = [e["name"] for e in self.fs.search()]
            self.assertEqual(search_names, ["inside.txt"])

    def test_ls_and_search_catch_value_error_from_make_local_id(self) -> None:
        (self.vault / "safe.txt").write_text("safe", encoding="utf-8")
        (self.vault / "bad.txt").write_text("bad", encoding="utf-8")

        orig_make_id = make_local_id

        def flaky_make_id(root: Path, target: Path) -> str:
            if target.name == "bad.txt":
                raise ValueError("outside vault root")
            return orig_make_id(root, target)

        with mock.patch("karius_academic_system.core.local_fs.make_local_id", side_effect=flaky_make_id):
            ls_names = [e["name"] for e in self.fs.ls(self.fs.root_id)]
            self.assertEqual(ls_names, ["safe.txt"])

            search_names = [e["name"] for e in self.fs.search()]
            self.assertEqual(search_names, ["safe.txt"])


class TestSecurityGateScript(unittest.TestCase):
    def test_verify_security_gate_exits_zero(self) -> None:
        proc = subprocess.run(
            [sys.executable, str(SECURITY_GATE_SCRIPT)],
            cwd=str(REPO_ROOT),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(
            proc.returncode,
            0,
            f"verify_security_gate.py failed (rc={proc.returncode}):\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}",
        )
        self.assertIn("[PASS]", proc.stdout)

    def test_security_gate_uses_hashed_drive_id_and_synthetic_whitelist(self) -> None:
        mod = _load_security_gate_module()

        self.assertTrue(mod.BLOCKED_DRIVE_ID_SHA256)
        for digest in mod.BLOCKED_DRIVE_ID_SHA256:
            self.assertEqual(len(digest), 64)
            int(digest, 16)

        # Synthetic test token prefixes are whitelisted.
        for tok in (
            "TEST_token_value",
            "FAKE_token_value",
            "sk-test-1234567890123456",
            "sk-fake-1234567890123456",
            "AIzaFake12345678901234567890",
            "ghp_test12345678901234567890",
            "AKIAIOSFODNN7EXAMPLE",
        ):
            self.assertTrue(mod._is_synthetic_test_token(tok), f"Should whitelist {tok}")

        # Non-synthetic secret shapes are NOT whitelisted.
        non_synthetic = [
            "sk-" + "prodRealKey998877665544",
            "AIza" + "RealProdKey99887766554433",
            "ghp_" + "RealProdToken998877665544",
            "AKIA" + "9988776655443322",
        ]
        for tok in non_synthetic:
            self.assertFalse(mod._is_synthetic_test_token(tok), f"Must NOT whitelist {tok}")


if __name__ == "__main__":
    unittest.main()

"""Verification suite for Core Detachment & the 2 official optional plugins (`plugins/kas-plugin-*`).

Verifies:
1. Core KAS operates cleanly WITHOUT optional plugins installed and raises clear,
   actionable error messages (`pip install -e plugins/kas-plugin-*`) when detached features are invoked.
2. Both official plugins load cleanly, register via `PluginRegistry`, and pass functional smoke tests:
   - `kas-plugin-cloud-backends`: `PluginRegistry.get_backend_factory()` + `drive_factory.create_backend()`
     resolution for `webdav`, `s3`, `r2`, and `rclone`.
   - `kas-plugin-publishers`: EPUB 3.3, PPTX 16:9 (with Speaker Notes), LaTeX/BibTeX builders & verifiers,
     `studio.builders.export_document()` & `export_academic_3a_bundle(..., formats=("docx","pdf","pptx","md"))`.
"""

from __future__ import annotations

import contextlib
import os
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from typing import Any, Dict, Iterator, List

from karius_academic_system import core as sc
from karius_academic_system.ai.tools import execute_agent_tool, get_agent_tool_schemas
from karius_academic_system.core.drive_base import DriveError
from karius_academic_system.core.drive_factory import create_backend, detect_drive_backends
from karius_academic_system.core.plugins import get_plugin_registry
from karius_academic_system.studio.builders import (
    build_epub,
    build_latex,
    build_pptx,
    export_document,
    verify_epub,
    verify_latex,
    verify_pptx,
)
from karius_academic_system.studio.builders.academic_3a_exporter import export_academic_3a_bundle
from karius_academic_system.studio.core.ir import (
    BlockType,
    CanonicalDocument,
    DocBlock,
    DocumentMetadata,
    FootnoteItem,
    SlideHint,
    TableData,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
PLUGINS_ROOT = REPO_ROOT / "plugins"
PLUGIN_DIRS = (
    PLUGINS_ROOT / "kas-plugin-cloud-backends",
    PLUGINS_ROOT / "kas-plugin-publishers",
)
PLUGIN_PKG_PREFIXES = (
    "kas_plugin_cloud_backends",
    "kas_plugin_publishers",
)


@contextlib.contextmanager
def _with_plugin_paths(enabled: bool) -> Iterator[None]:
    """Temporarily add or hide `plugins/kas-plugin-*` from `sys.path`, `sys.modules` & `PluginRegistry`."""
    saved_path = list(sys.path)
    saved_mods: Dict[str, Any] = {}
    reg = get_plugin_registry()
    for mod_name in list(sys.modules):
        if any(mod_name == p or mod_name.startswith(p + ".") for p in PLUGIN_PKG_PREFIXES):
            saved_mods[mod_name] = sys.modules.pop(mod_name)

    try:
        if enabled:
            for pdir in reversed(PLUGIN_DIRS):
                p_str = str(pdir)
                if p_str not in sys.path:
                    sys.path.insert(0, p_str)
        else:
            sys.path = [p for p in sys.path if not any(str(pd) == p for pd in PLUGIN_DIRS)]
            for pkg in PLUGIN_PKG_PREFIXES:
                sys.modules[pkg] = None  # type: ignore[assignment]
        reg.discover(force=True)
        yield
    finally:
        for mod_name in list(sys.modules):
            if any(mod_name == p or mod_name.startswith(p + ".") for p in PLUGIN_PKG_PREFIXES):
                sys.modules.pop(mod_name, None)
        sys.modules.update(saved_mods)
        sys.path[:] = saved_path
        reg.discover(force=True)


def _sample_canonical_doc() -> CanonicalDocument:
    return CanonicalDocument(
        metadata=DocumentMetadata(
            title="Giáo trình Kiểm thử Plugin KAS",
            subtitle="EPUB 3.3, PPTX 16:9 & LaTeX/BibTeX",
            authors=["Karius Academic System"],
            organization="KAS Research Lab",
            date="2026-12-27",
            language="vi",
            tags=["plugin", "hoc-thuat"],
        ),
        blocks=[
            DocBlock(block_type=BlockType.HEADING_1, text="Chương 1. Kiến trúc Mô-đun Lõi & Plugin"),
            DocBlock(
                block_type=BlockType.PARAGRAPH,
                text="Karius Academic System tách các phần mở rộng thành 2 plugin chuẩn `kas.plugins`.",
                slide_hint=SlideHint(speaker_notes="Ghi chú diễn giả nguyên văn cho slide chương 1."),
            ),
            DocBlock(
                block_type=BlockType.TABLE,
                table_data=TableData(
                    table_id="tbl_plugins",
                    caption="Danh mục 2 plugin chính thức",
                    rows=[
                        ["Plugin", "Chức năng"],
                        ["kas-plugin-cloud-backends", "WebDAV / S3 / R2 / rclone"],
                        ["kas-plugin-publishers", "EPUB / PPTX / LaTeX"],
                    ],
                ),
            ),
        ],
        footnotes=[FootnoteItem(footnote_id="1", text="Chuẩn entry_points `kas.plugins`.")],
    )


def _sample_ir_v22() -> Dict[str, Any]:
    return {
        "ir_version": "2.2.0",
        "document_id": "kasdoc_plugin_pub_01",
        "created_at": "2026-12-27T00:00:00Z",
        "metadata": {"title": "Kiểm thử Xuất bản Plugin 3A", "author": "KAS", "language": "vi"},
        "source_assets": [
            {"asset_id": "a1", "media_type": "text/markdown", "name": "src.md", "sha256": "a" * 64, "size_bytes": 128}
        ],
        "content": [
            {
                "unit_id": "u1",
                "unit_type": "page",
                "page_index": 0,
                "blocks": [
                    {
                        "block_id": "b1",
                        "block_type": "heading",
                        "reading_order": 0,
                        "text_raw": "Chương 1: Tổng quan",
                        "text_normalized": "Chương 1: Tổng quan",
                        "language": "vi",
                        "confidence": {"calibrated_probability": 0.99, "engine": "test"},
                        "provenance": {"asset_id": "a1", "page_index": 0},
                    },
                    {
                        "block_id": "b2",
                        "block_type": "paragraph",
                        "reading_order": 1,
                        "text_raw": "Nội dung học thuật phục vụ kiểm thử Stage 3A kèm PPTX.",
                        "text_normalized": "Nội dung học thuật phục vụ kiểm thử Stage 3A kèm PPTX.",
                        "language": "vi",
                        "confidence": {"calibrated_probability": 0.98, "engine": "test"},
                        "provenance": {"asset_id": "a1", "page_index": 0},
                    },
                ],
            }
        ],
    }


class TestCoreWithoutOptionalPlugins(unittest.TestCase):
    """Verify core KAS works cleanly and gives clear install hints when optional plugins are absent."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self._env_backup = {k: os.environ.get(k) for k in ("KAS_CONFIG_DIR", "KAS_DATA_DIR", "KAS_VAULT")}
        os.environ["KAS_CONFIG_DIR"] = str(self.root / "cfg")
        os.environ["KAS_DATA_DIR"] = str(self.root / "data")
        os.environ.pop("KAS_VAULT", None)
        sc.reload_config()

    def tearDown(self) -> None:
        for k, v in self._env_backup.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        sc.reload_config()
        self._tmp.cleanup()

    def test_core_raises_helpful_errors_when_plugins_missing(self) -> None:
        doc = _sample_canonical_doc()
        with _with_plugin_paths(enabled=False):
            # 1. Cloud Backends: DriveError points to kas-plugin-cloud-backends
            for kind, target in (
                ("webdav", "https://cloud.example.test/remote.php/dav/files/u/"),
                ("s3", "s3://bucket/prefix"),
                ("r2", "s3://r2-bucket/prefix"),
                ("rclone", "rclone:gdrive:Academic"),
            ):
                with self.assertRaises(DriveError) as ctx:
                    create_backend(kind, root_dir=target)
                self.assertIn("pip install -e plugins/kas-plugin-cloud-backends", str(ctx.exception))

            det = detect_drive_backends()
            self.assertFalse(det["webdav"]["available"])
            self.assertFalse(det["s3"]["available"])
            self.assertFalse(det["rclone"]["plugin_installed"])

            # 2. Extended Publishers: RuntimeError points to kas-plugin-publishers
            for fn, fname in (
                (build_epub, "out.epub"),
                (build_pptx, "out.pptx"),
                (build_latex, "out.tex"),
            ):
                with self.assertRaises(RuntimeError) as ctx_pub:
                    fn(doc, self.root / fname)
                self.assertIn("pip install -e plugins/kas-plugin-publishers", str(ctx_pub.exception))

            # Core academic_3a_exporter succeeds cleanly with core DOCX/PDF/MD without plugins
            rep_core = export_academic_3a_bundle(_sample_ir_v22(), self.root / "core_3a")
            self.assertTrue(rep_core.ok)
            self.assertEqual(set(rep_core.artifacts.keys()), {"docx", "pdf", "md"})

            # Requesting pptx explicitly without plugin raises helpful RuntimeError
            with self.assertRaises(RuntimeError) as ctx_3a:
                export_academic_3a_bundle(_sample_ir_v22(), self.root / "pptx_3a", formats=("pptx",))
            self.assertIn("pip install -e plugins/kas-plugin-publishers", str(ctx_3a.exception))

            # 3. Core MCP tools preserve exact 54-tool contract
            core_tool_names = {t["name"] for t in get_agent_tool_schemas()}
            self.assertNotIn("kas_studio_analyze_media", core_tool_names)
            self.assertNotIn("kas_publishers_info", core_tool_names)
            self.assertEqual(len(core_tool_names), 54)


class TestOfficialPluginsLoaded(unittest.TestCase):
    """Load both official plugins from `plugins/kas-plugin-*`, register via `PluginRegistry`, and run smoke tests."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self._env_backup = {k: os.environ.get(k) for k in ("KAS_CONFIG_DIR", "KAS_DATA_DIR", "KAS_VAULT")}
        os.environ["KAS_CONFIG_DIR"] = str(self.root / "cfg")
        os.environ["KAS_DATA_DIR"] = str(self.root / "data")
        os.environ.pop("KAS_VAULT", None)
        self.vault_dir = self.root / "KhoPlugins"
        (self.vault_dir / "[01] HỌC THUẬT").mkdir(parents=True)
        (self.vault_dir / "[01] HỌC THUẬT" / "Triết Học - 2026.md").write_text("# Triết học\nNội dung mẫu.", encoding="utf-8")
        sc.reload_config()
        sc.get_vault_registry().add_vault(
            str(self.vault_dir),
            slug="kho-plugins",
            name="Kho Plugins",
            mode="academic_v7",
            activate=True,
        )
        sc.reload_config("kho-plugins")
        self._registered_names: List[str] = []

    def tearDown(self) -> None:
        reg = get_plugin_registry()
        for nm in self._registered_names:
            reg.unregister_plugin(nm)
        reg.discover(force=True)
        for k, v in self._env_backup.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        sc.reload_config()
        self._tmp.cleanup()

    def _register_official_plugins(self) -> Dict[str, Any]:
        from kas_plugin_cloud_backends.plugin import create_plugin as create_cloud
        from kas_plugin_publishers.plugin import create_plugin as create_pub

        reg = get_plugin_registry()
        loaded = {}
        for factory in (create_cloud, create_pub):
            inst = factory()
            rec = reg.register_plugin(inst, source="programmatic")
            self.assertTrue(rec.loaded and rec.enabled, f"Plugin failed to load: {rec}")
            self._registered_names.append(rec.name)
            loaded[rec.name] = inst
        return loaded

    def test_official_plugins_register_and_pass_functional_smoke_tests(self) -> None:
        with _with_plugin_paths(enabled=True):
            loaded = self._register_official_plugins()
            self.assertEqual(
                set(loaded.keys()),
                {"kas-cloud-backends", "kas-publishers"},
            )

            # 54 core + 2 publisher plugin tools = 56
            all_tool_names = {t["name"] for t in get_agent_tool_schemas()}
            self.assertTrue({"kas_publishers_info", "kas_publishers_verify"}.issubset(all_tool_names))
            self.assertEqual(len(all_tool_names), 56)

            # --- 1. kas-plugin-cloud-backends: PluginRegistry + drive_factory dynamic wiring ---
            reg = get_plugin_registry()
            for kind in ("webdav", "s3", "r2", "rclone"):
                self.assertIsNotNone(reg.get_backend_factory(kind))

            wd = create_backend("webdav", root_dir="https://cloud.example.test/remote.php/dav/files/alice/")
            self.assertEqual(wd.backend_name, "webdav")
            s3 = create_backend(
                "s3",
                root_dir="s3://my-academic-bucket/vault",
                access_key="AKIA_TEST_LOCAL",
                secret_key="secret_local_only",
            )
            self.assertEqual(s3.backend_name, "s3")
            det_loaded = detect_drive_backends()
            self.assertTrue(det_loaded["webdav"]["available"])
            self.assertTrue(det_loaded["s3"]["available"])

            # --- 2. kas-plugin-publishers: EPUB 3.3, PPTX 16:9, LaTeX & Academic 3A with PPTX ---
            doc = _sample_canonical_doc()
            ep = build_epub(doc, self.root / "smoke.epub")
            self.assertTrue(verify_epub(ep)["ok"])

            pp = build_pptx(doc, self.root / "smoke.pptx", theme="academic_navy")
            pchk = verify_pptx(pp)
            self.assertTrue(pchk["ok"] and pchk["notes_slides"] >= 1)
            with zipfile.ZipFile(pp, "r") as zf:
                self.assertTrue(any(n.startswith("ppt/notesSlides/") for n in zf.namelist()))

            tex = build_latex(doc, self.root / "smoke.tex", template="article_vn")
            self.assertTrue(verify_latex(tex)["ok"])

            self.assertTrue(export_document(doc, self.root / "auto.epub").is_file())
            rep_3a = export_academic_3a_bundle(
                _sample_ir_v22(),
                self.root / "full_3a",
                formats=("docx", "pdf", "pptx", "md"),
            )
            self.assertTrue(rep_3a.ok)
            self.assertEqual(set(rep_3a.artifacts.keys()), {"docx", "pdf", "pptx", "md"})
            self.assertTrue(rep_3a.verifications["pptx"]["ok"])
            self.assertTrue(execute_agent_tool("kas_publishers_info", {})["ok"])
            self.assertTrue(execute_agent_tool("kas_publishers_verify", {"path": str(ep)})["ok"])


if __name__ == "__main__":
    unittest.main()

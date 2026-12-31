"""Kiểm thử toàn diện Web Ingestor, Universal Ingestor, Vision-LLM Fallback & MCP/CLI Studio."""

from __future__ import annotations

import gzip
import io
import json
import math
import struct
import tempfile
import unittest
import wave
import zipfile
from contextlib import redirect_stdout
from pathlib import Path
from typing import Any, Dict, List, Tuple

from karius_academic_system.ai.tools import assemble_core_tools, execute_agent_tool, get_agent_tool_schemas
from karius_academic_system.studio.audio.transcriber import transcribe_audio_file
from karius_academic_system.studio.cli import main as studio_cli_main
from karius_academic_system.studio.ingestors.universal_ingestor import (
    detect_universal_kind,
    extract_rtf_text,
    process_universal_content,
)
from karius_academic_system.studio.ingestors.web_ingestor import (
    extract_web_content,
    fetch_web_url,
    ingest_web_to_canonical,
    is_web_url,
)
from karius_academic_system.studio.pipelines.studio import run_studio_pipeline
from karius_academic_system.studio.vision.vision_llm import (
    VisionLLMClient,
    VisionLLMConfig,
    detect_provider_refusal,
)


def _make_wav(path: Path, duration_sec: float = 1.0, freq: float = 440.0) -> Path:
    sr = 16000
    n = int(sr * duration_sec)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        frames = bytearray()
        for i in range(n):
            v = int(12000 * math.sin(2.0 * math.pi * freq * (i / sr)))
            frames.extend(struct.pack("<h", v))
        wf.writeframes(bytes(frames))
    return path


class TestVisionLLMRefusalAndLocalFallback(unittest.TestCase):
    def test_local_ollama_fallback_on_cloud_refusal(self) -> None:
        calls: List[Tuple[str, Dict[str, Any]]] = []

        def fake_transport(url: str, headers: Dict[str, str], payload: Dict[str, Any], timeout: int) -> Dict[str, Any]:
            calls.append((url, payload))
            if "generativelanguage.googleapis.com" in url:
                return {"candidates": [{"finishReason": "PROHIBITED_CONTENT", "content": {"parts": []}}]}
            return {"response": '{"summary": "Mô tả chi tiết từ mô hình cục bộ."}'}

        with tempfile.TemporaryDirectory() as tmp:
            img_path = Path(tmp) / "sample.png"
            img_path.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 64)

            cfg = VisionLLMConfig(
                provider="gemini",
                api_key="TEST_FAKE_KEY",
                allow_cloud_egress=True,
                fallback_to_local=True,
                local_model="qwen2.5vl:7b",
                local_base_url="http://127.0.0.1:11434",
            )
            client = VisionLLMClient(cfg, transport=fake_transport)
            res = client.analyze_image(img_path, prompt="Mô tả chi tiết")

            self.assertTrue(res["ok"])
            self.assertTrue(res["fallback_used"])
            self.assertEqual(res["provider"], "ollama_local_fallback")
            self.assertEqual(len(calls), 2)
            self.assertIn("/api/generate", calls[1][0])

            txt_res = client.analyze_text("Nội dung học thuật cần phân tích.")
            self.assertTrue(txt_res["ok"])
            self.assertTrue(txt_res["fallback_used"])

    def test_detect_provider_refusal_patterns(self) -> None:
        self.assertTrue(detect_provider_refusal("I'm sorry, I cannot assist with this request."))
        self.assertTrue(detect_provider_refusal("", {"choices": [{"finish_reason": "content_filter"}]}))
        self.assertFalse(detect_provider_refusal("Bản mô tả chi tiết đầy đủ tài liệu học thuật."))


class TestWebAndFeedIngestor(unittest.TestCase):
    def test_fetch_and_extract_gzip_html_with_metadata_media_links_and_ssrf_guard(self) -> None:
        self.assertTrue(is_web_url("https://example.org/article/1"))
        self.assertFalse(is_web_url("/local/path/file.html"))

        with self.assertRaises(PermissionError):
            fetch_web_url("http://127.0.0.1:8080/internal", allow_private_hosts=False)

        html = """<!doctype html>
        <html lang="vi">
        <head>
          <meta charset="utf-8">
          <title>Hồ sơ Nghiên cứu Học thuật 2026</title>
          <meta name="description" content="Phân tích nguyên bản tài liệu.">
          <meta property="og:title" content="OG Title">
          <meta name="twitter:card" content="summary_large_image">
          <link rel="canonical" href="https://example.org/posts/academic-2026">
          <script type="application/ld+json">{"@type":"Article","author":{"name":"Tác giả Lab"},"datePublished":"2026-12-27"}</script>
        </head>
        <body>
          <nav><a href="/menu">Menu bỏ qua</a></nav>
          <article>
            <h1>Chương 1: Toàn văn gốc</h1>
            <p>Đoạn nghiên cứu bảo toàn 100% nguyên văn và dữ liệu bảng biểu.</p>
            <table><tr><th>Cột A</th><th>Cột B</th></tr><tr><td>Dữ liệu 1</td><td>Dữ liệu 2</td></tr></table>
            <img src="/assets/frame01.jpg" alt="Khung hình minh họa">
            <video src="/media/clip01.mp4" poster="/assets/poster.jpg"></video>
            <a href="/ref/source.html">Nguồn tham khảo</a>
          </article>
          <footer>Bản quyền footer bỏ qua</footer>
        </body>
        </html>"""
        gz_bytes = gzip.compress(html.encode("utf-8"))

        def fake_web_transport(url: str, headers: Dict[str, str], timeout: int) -> Tuple[int, str, Dict[str, str], bytes]:
            return 200, url, {"Content-Type": "text/html; charset=utf-8", "Content-Encoding": "gzip"}, gz_bytes

        doc, res = ingest_web_to_canonical(
            "https://example.org/posts/raw",
            transport=fake_web_transport,
        )
        self.assertEqual(res.kind, "web_html")
        self.assertEqual(res.canonical_url, "https://example.org/posts/academic-2026")
        self.assertEqual(res.author, "Tác giả Lab")
        self.assertEqual(res.published_at, "2026-12-27")
        link_texts = [x["text"] for x in res.links]
        self.assertNotIn("Menu bỏ qua", link_texts)
        self.assertIn("Nguồn tham khảo", link_texts)
        self.assertNotIn("Menu bỏ qua", res.plain_text)
        self.assertNotIn("Bản quyền footer bỏ qua", res.plain_text)
        self.assertEqual(res.images[0]["src"], "https://example.org/assets/frame01.jpg")
        self.assertEqual(res.media_embeds[0]["src"], "https://example.org/media/clip01.mp4")
        self.assertEqual(doc.metadata.extra["canonical_url"], "https://example.org/posts/academic-2026")

    def test_rss_and_mhtml_extraction(self) -> None:
        rss = """<?xml version="1.0" encoding="UTF-8"?>
        <rss version="2.0"><channel>
          <title>Kênh Tin Tổng Hợp</title>
          <description>Mô tả nguồn RSS</description>
          <item><title>Bài viết 1</title><link>https://example.org/1</link><description>&lt;p&gt;Nội dung bài 1.&lt;/p&gt;</description></item>
        </channel></rss>"""
        doc_rss, res_rss = extract_web_content(rss, base_url="https://example.org/rss.xml")
        self.assertEqual(res_rss.kind, "rss_feed")
        self.assertEqual(len(res_rss.feed_entries), 1)
        self.assertIn("Nội dung bài 1.", doc_rss.plain_text())

        mhtml = (
            "MIME-Version: 1.0\r\n"
            "Snapshot-Content-Location: https://example.org/saved\r\n"
            'Content-Type: multipart/related; boundary="BOUND"\r\n\r\n'
            "--BOUND\r\n"
            "Content-Type: text/html; charset=utf-8\r\n\r\n"
            "<html><body><h1>Trang MHTML</h1><p>Nội dung lưu ngoại tuyến.</p></body></html>\r\n"
            "--BOUND--\r\n"
        )
        doc_m, res_m = extract_web_content(mhtml)
        self.assertEqual(res_m.kind, "web_mhtml")
        self.assertIn("Nội dung lưu ngoại tuyến.", doc_m.plain_text())


class TestUniversalAndMcpIntegration(unittest.TestCase):
    def test_rtf_eml_svg_code_zip_and_raw_text_processing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)

            # 1. RTF with Unicode Vietnamese
            rtf_p = root / "doc.rtf"
            rtf_p.write_text(r"{\rtf1\ansi{\fonttbl{\f0 Arial;}}Xin ch\u224?o h\u7885?c thu\u7853?t\par D\u242?ng hai.}", encoding="ascii")
            self.assertEqual(detect_universal_kind(rtf_p), "rtf")
            self.assertIn("Xin chào", extract_rtf_text(rtf_p.read_text(encoding="ascii")))
            doc_rtf, res_rtf = process_universal_content(rtf_p)
            self.assertEqual(res_rtf.detected_kind, "rtf")
            self.assertIn("Dòng hai.", doc_rtf.plain_text())

            # 2. EML email
            eml_p = root / "mail.eml"
            eml_p.write_text(
                "From: alice@example.org\r\nTo: bob@example.org\r\nSubject: Bao cao nghien cuu\r\n"
                "Content-Type: text/plain; charset=utf-8\r\n\r\nNội dung thư giữ nguyên văn bản gốc.",
                encoding="utf-8",
            )
            doc_eml, res_eml = process_universal_content(eml_p)
            self.assertEqual(res_eml.detected_kind, "eml")
            self.assertIn("Nội dung thư giữ nguyên văn bản gốc.", doc_eml.plain_text())

            # 3. SVG vector image
            svg_p = root / "diagram.svg"
            svg_p.write_text('<svg xmlns="http://www.w3.org/2000/svg"><title>Sơ đồ</title><text>Nhãn văn bản SVG</text></svg>', encoding="utf-8")
            doc_svg, res_svg = process_universal_content(svg_p)
            self.assertEqual(res_svg.detected_kind, "svg")
            self.assertIn("Nhãn văn bản SVG", doc_svg.plain_text())

            # 4. Source code & JSON
            py_p = root / "script.py"
            py_p.write_text("def hello():\n    return 'ok'\n", encoding="utf-8")
            _, res_py = process_universal_content(py_p)
            self.assertEqual(res_py.detected_kind, "code")

            # 5. ZIP archive with zip-slip attack entry safely skipped
            zip_p = root / "bundle.zip"
            with zipfile.ZipFile(zip_p, "w") as zf:
                zf.writestr("../escape.txt", "evil")
                zf.writestr("notes/chapter1.md", "# Chương 1\nNội dung hợp lệ trong ZIP.")
            doc_zip, res_zip = process_universal_content(zip_p)
            self.assertEqual(res_zip.detected_kind, "zip_archive")
            self.assertIn("Nội dung hợp lệ trong ZIP.", doc_zip.plain_text())
            self.assertTrue(any("zip-slip" in w for w in res_zip.warnings))

            # 6. Raw text direct
            doc_raw, res_raw = process_universal_content(raw_text="Đoạn văn bản học thuật trực tiếp.")
            self.assertEqual(res_raw.detected_kind, "raw_text")
            self.assertIn("học thuật trực tiếp", doc_raw.plain_text())

            # 7. Pipeline end-to-end on RTF -> Markdown + IR JSON
            out_dir = root / "pipe_out"
            pres = run_studio_pipeline(rtf_p, out_dir, formats=("md",))
            self.assertEqual(pres.detected_kind, "rtf")
            self.assertTrue(Path(pres.outputs["md"]).is_file())

    def test_audio_wav_and_subtitle_transcription(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)

            wav_p = _make_wav(root / "tone.wav", duration_sec=0.8)
            doc_wav, tr_wav = transcribe_audio_file(wav_p)
            self.assertGreater(tr_wav.duration_sec, 0.5)
            self.assertIn("audio_info", doc_wav.metadata.extra)

            srt_p = root / "dialogue.srt"
            srt_p.write_text("1\n00:00:01,000 --> 00:00:04,000\nDiễn giả A: Lời thoại nguyên văn học thuật.\n", encoding="utf-8")
            doc_srt, _ = transcribe_audio_file(srt_p)
            self.assertIn("Lời thoại nguyên văn học thuật.", doc_srt.plain_text())

    def test_mcp_45_core_tools_preserved_and_cli_universal_works(self) -> None:
        schemas = get_agent_tool_schemas()
        self.assertEqual(len(assemble_core_tools()), 54)
        self.assertGreaterEqual(len(schemas), 54)

        eng = execute_agent_tool("kas_studio_engines", {})
        self.assertTrue(eng["ok"])
        self.assertIn("web_url", eng["supported_sources"])

        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = studio_cli_main(["universal", "--raw-text", "Kiểm thử CLI tài liệu học thuật"])
        self.assertEqual(rc, 0)
        parsed = json.loads(buf.getvalue())
        self.assertEqual(parsed["result"]["detected_kind"], "raw_text")


if __name__ == "__main__":
    unittest.main()

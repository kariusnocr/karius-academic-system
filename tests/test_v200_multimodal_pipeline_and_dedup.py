"""Bộ kiểm thử toàn diện KAS — File Reader Consolidation, Web Ingestor v2 & Explorer Contract.

Bao phủ 3 hạng mục:
A. Hợp nhất `media/file_reader.py` <-> `ops/file_studio_pkg/readers.py` & chú thích kiểu đầy đủ.
B. Web Ingestor v2: `crawl_web_sources()` (batch URL, `sitemap.xml`, RSS/Atom, rate-limit, canonical URL + SHA-256 dedup, chống SSRF) + code/table/MathML/LaTeX.
C. Kiểm toán `ops/explorer.py` giữ nguyên 100% hợp đồng CLI/MCP/tests.
"""

from __future__ import annotations

import tempfile
import unittest
import zipfile
from pathlib import Path
from typing import Dict, List, Tuple

from karius_academic_system.media import file_reader as fr
from karius_academic_system.ops import explorer
from karius_academic_system.ops.file_studio_pkg import readers as fs_readers
from karius_academic_system.studio.ingestors.web_ingestor import (
    crawl_web_sources,
    extract_web_content,
    normalize_canonical_url,
    parse_sitemap_xml,
)


class TestFileReaderConsolidation(unittest.TestCase):
    def test_shared_primitives_parity_across_docx_pptx_xlsx_epub_csv_zip(self) -> None:
        self.assertIn("return", fr._HTMLTextExtractor.__init__.__annotations__)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)

            # 1. DOCX
            docx_p = root / "sample.docx"
            with zipfile.ZipFile(docx_p, "w") as zf:
                zf.writestr(
                    "docProps/core.xml",
                    '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
                    'xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>Hợp Nhất KAS</dc:title><dc:creator>Karius</dc:creator></cp:coreProperties>',
                )
                zf.writestr(
                    "word/document.xml",
                    '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>'
                    '<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>Chương 1</w:t></w:r></w:p>'
                    '<w:p><w:r><w:rPr><w:b/></w:rPr><w:t>Nội dung đậm</w:t></w:r></w:p>'
                    "</w:body></w:document>",
                )
            fr_docx = fr.read_docx_file(docx_p)
            fs_docx = fs_readers._read_docx_as_markdown(docx_p)
            self.assertEqual(fr_docx["status"], "ok")
            self.assertIn("Chương 1", fr_docx["outline"])
            self.assertIn("# Chương 1", fs_docx["markdown"])
            self.assertIn("**Nội dung đậm**", fs_docx["markdown"])

            # 2. PPTX
            pptx_p = root / "deck.pptx"
            with zipfile.ZipFile(pptx_p, "w") as zf:
                zf.writestr("ppt/presentation.xml", "<p:presentation xmlns:p='http://schemas.openxmlformats.org/presentationml/2006/main'/>")
                zf.writestr(
                    "ppt/slides/slide1.xml",
                    "<p:sld xmlns:p='http://schemas.openxmlformats.org/presentationml/2006/main' "
                    "xmlns:a='http://schemas.openxmlformats.org/drawingml/2006/main'>"
                    "<a:p><a:r><a:t>Tiêu đề Slide 1</a:t></a:r></a:p></p:sld>",
                )
            self.assertEqual(fr.read_pptx_file(pptx_p)["stats"]["slides"], 1)
            self.assertIn("Tiêu đề Slide 1", fs_readers._read_pptx_slides(pptx_p, slide=1)["text"])

            # 3. XLSX (minimal OOXML)
            xlsx_p = root / "sheet.xlsx"
            with zipfile.ZipFile(xlsx_p, "w") as zf:
                zf.writestr(
                    "xl/workbook.xml",
                    "<workbook xmlns='http://schemas.openxmlformats.org/spreadsheetml/2006/main'>"
                    "<sheets><sheet name='Bảng 1' sheetId='1'/></sheets></workbook>",
                )
                zf.writestr(
                    "xl/sharedStrings.xml",
                    "<sst xmlns='http://schemas.openxmlformats.org/spreadsheetml/2006/main'>"
                    "<si><t>Tên</t></si><si><t>Điểm</t></si><si><t>An</t></si></sst>",
                )
                zf.writestr(
                    "xl/worksheets/sheet1.xml",
                    "<worksheet xmlns='http://schemas.openxmlformats.org/spreadsheetml/2006/main'><sheetData>"
                    "<row r='1'><c r='A1' t='s'><v>0</v></c><c r='B1' t='s'><v>1</v></c></row>"
                    "<row r='2'><c r='A2' t='s'><v>2</v></c><c r='B2'><v>9.5</v></c></row>"
                    "</sheetData></worksheet>",
                )
            fr_xlsx = fr.read_xlsx_file(xlsx_p)
            fs_xlsx = fs_readers._read_xlsx_sheets(xlsx_p)
            self.assertIn("Bảng 1", fr_xlsx["outline"])
            self.assertEqual(fs_xlsx["headers"], ["Tên", "Điểm"])
            self.assertEqual(fs_xlsx["rows"][0], ["An", "9.5"])

            # 4. EPUB
            epub_p = root / "book.epub"
            with zipfile.ZipFile(epub_p, "w") as zf:
                zf.writestr(
                    "META-INF/container.xml",
                    '<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
                    '<rootfiles><rootfile full-path="OEBPS/content.opf"/></rootfiles></container>',
                )
                zf.writestr(
                    "OEBPS/content.opf",
                    '<package xmlns="http://www.idpf.org/2007/opf">'
                    '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>Sách Thử</dc:title></metadata>'
                    '<manifest><item id="c1" href="c1.xhtml"/></manifest>'
                    '<spine><itemref idref="c1"/></spine></package>',
                )
                zf.writestr("OEBPS/c1.xhtml", "<html><body><h1>Chương Một</h1><p>Văn bản EPUB dùng chung.</p></body></html>")
            self.assertIn("Văn bản EPUB dùng chung", fr.read_epub_file(epub_p)["text"])
            self.assertEqual(fs_readers._read_epub_chapters(epub_p, chapter=1)["page_title"], "Chương Một")

            # 5. CSV & ZIP
            csv_p = root / "data.csv"
            csv_p.write_text("CotA,CotB\n1,Hai\n", encoding="utf-8")
            self.assertEqual(fr.read_text_like_file(csv_p, "csv")["outline"], ["CotA", "CotB"])
            self.assertEqual(fs_readers._read_csv_table(csv_p)["rows"][0], ["1", "Hai"])

            zip_p = root / "pkg.zip"
            with zipfile.ZipFile(zip_p, "w") as zf:
                zf.writestr("a/hello.txt", "Xin chào ZIP")
            self.assertEqual(fr.read_archive_file(zip_p, "zip")["stats"]["archive_entries"], 1)
            self.assertIn("Xin chào ZIP", fs_readers._read_archive_entries(zip_p, inner_path="a/hello.txt")["inner_content"])


class TestWebIngestorV2(unittest.TestCase):
    def test_html_preserves_code_blocks_tables_mathml_and_latex(self) -> None:
        html = """<!doctype html>
        <html lang="vi">
        <head><title>Bài báo Khoa học v2</title></head>
        <body>
          <article>
            <h1>Thuật toán & Toán học</h1>
            <p>Phương trình nội dòng \\(E = mc^2\\) và hàm sóng.</p>
            <p>$$\\int_{0}^{\\infty} e^{-x^2}\\,dx = \\frac{\\sqrt{\\pi}}{2}$$</p>
            <math display="block">
              <semantics>
                <mrow><mi>a</mi><mo>+</mo><mi>b</mi></mrow>
                <annotation encoding="application/x-tex">a^2 + b^2 = c^2</annotation>
              </semantics>
            </math>
            <pre><code class="language-python">def fib(n: int) -> int:
    return n if n &lt; 2 else fib(n - 1) + fib(n - 2)
</code></pre>
            <table>
              <caption>Bảng so sánh độ phức tạp</caption>
              <tr><th>Thuật toán</th><th>Thời gian</th></tr>
              <tr><td>MergeSort</td><td>O(n log n)</td></tr>
            </table>
          </article>
        </body>
        </html>"""

        doc, res = extract_web_content(html, base_url="https://lab.example.org/math")
        self.assertEqual(len(res.code_blocks), 1)
        self.assertEqual(res.code_blocks[0]["language"], "python")
        self.assertIn("    return n if n < 2", res.code_blocks[0]["code"])

        self.assertIn("E = mc^2", res.equations)
        self.assertIn("a^2 + b^2 = c^2", res.equations)
        self.assertTrue(any("\\int_{0}^{\\infty}" in eq for eq in res.equations))

        eq_blocks = [b for b in doc.blocks if b.block_type == "equation"]
        code_blocks = [b for b in doc.blocks if b.block_type == "code"]
        tbl_blocks = [b for b in doc.blocks if b.block_type == "table"]
        self.assertGreaterEqual(len(eq_blocks), 2)
        self.assertEqual(len(code_blocks), 1)
        self.assertEqual(code_blocks[0].language, "python")
        self.assertEqual(len(tbl_blocks), 1)
        assert tbl_blocks[0].table_data is not None
        self.assertEqual(tbl_blocks[0].table_data.caption, "Bảng so sánh độ phức tạp")

    def test_crawl_web_sources_sitemap_rss_dedup_ratelimit_and_ssrf(self) -> None:
        self.assertEqual(
            normalize_canonical_url("HTTPS://Example.ORG:443/docs/page/?b=2&utm_source=x&a=1#top"),
            "https://example.org/docs/page?a=1&b=2",
        )

        pages: Dict[str, Tuple[int, str, bytes]] = {
            "https://example.org/sitemap_index.xml": (
                200,
                "application/xml",
                (
                    b'<?xml version="1.0" encoding="UTF-8"?>'
                    b'<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
                    b"<sitemap><loc>https://example.org/sitemap_posts.xml</loc></sitemap>"
                    b"</sitemapindex>"
                ),
            ),
            "https://example.org/sitemap_posts.xml": (
                200,
                "application/xml",
                (
                    b'<?xml version="1.0" encoding="UTF-8"?>'
                    b'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
                    b"<url><loc>https://example.org/post-1</loc></url>"
                    b"<url><loc>https://example.org/post-1?utm_medium=social#sec</loc></url>"
                    b"<url><loc>https://example.org/post-1-mirror</loc></url>"
                    b"<url><loc>http://127.0.0.1:9000/internal-secret</loc></url>"
                    b"</urlset>"
                ),
            ),
            "https://example.org/feed.xml": (
                200,
                "application/rss+xml",
                (
                    '<?xml version="1.0" encoding="UTF-8"?>'
                    "<rss version='2.0'><channel><title>Feed Lab</title>"
                    "<item><title>Post 2</title><link>https://example.org/post-2</link><description>Tóm tắt</description></item>"
                    "</channel></rss>"
                ).encode(),
            ),
            "https://example.org/post-1": (
                200,
                "text/html; charset=utf-8",
                "<html><head><title>Bài 1</title></head><body><article><h1>Bài 1</h1><p>Nội dung duy nhất số một.</p></article></body></html>".encode(),
            ),
            "https://example.org/post-1-mirror": (
                200,
                "text/html; charset=utf-8",
                "<html><head><title>Bài 1 Mirror</title></head><body><article><h1>Bài 1</h1><p>Nội dung duy nhất số một.</p></article></body></html>".encode(),
            ),
            "https://example.org/post-2": (
                200,
                "text/html; charset=utf-8",
                "<html><head><title>Bài 2</title></head><body><article><h1>Bài 2</h1><p>Nội dung hoàn toàn khác số hai.</p></article></body></html>".encode(),
            ),
        }

        fetched_urls: List[str] = []
        sleeps: List[float] = []

        def fake_transport(url: str, headers: Dict[str, str], timeout: int) -> Tuple[int, str, Dict[str, str], bytes]:
            fetched_urls.append(url)
            if url not in pages:
                raise ValueError(f"404: {url}")
            code, ct, body = pages[url]
            return code, url, {"Content-Type": ct}, body

        pgs, sms = parse_sitemap_xml(pages["https://example.org/sitemap_index.xml"][2].decode("utf-8"))
        self.assertEqual(pgs, [])
        self.assertEqual(sms, ["https://example.org/sitemap_posts.xml"])

        rep = crawl_web_sources(
            ["https://example.org/sitemap_index.xml", "https://example.org/feed.xml"],
            delay_sec=0.25,
            allow_private_hosts=False,
            transport=fake_transport,
            sleep_fn=sleeps.append,
        )
        self.assertEqual(rep.unique_count, 2)
        self.assertEqual(len(rep.documents), 2)
        self.assertEqual(rep.duplicate_content_count, 1)
        self.assertEqual(rep.error_count, 1)
        self.assertFalse(any("127.0.0.1" in u for u in fetched_urls))
        self.assertGreaterEqual(len(sleeps), 4)
        self.assertTrue(all(s == 0.25 for s in sleeps))


class TestExplorerAuditContract(unittest.TestCase):
    def test_explorer_public_helpers_intact(self) -> None:
        self.assertEqual(explorer.classify_item("notes.md"), ("text", "md"))
        self.assertEqual(explorer.normalize_rel_path("A/B/C", root_name="A"), "B/C")
        self.assertEqual(len(explorer.build_breadcrumbs("x/y", "Root")), 3)


if __name__ == "__main__":
    unittest.main()

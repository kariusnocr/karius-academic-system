"""Bộ kiểm thử toàn diện cho Giai đoạn 2 — KAS v2.1.0:
- SQLite Schema v3 migration (vector_f32, locator, annotations, ai_conversations, ai_messages)
- Động cơ Hybrid RAG cục bộ (FTS5 BM25 + Vector KNN + Reciprocal Rank Fusion k=60, See Also)
- Study Studio 1 chạm (Tóm tắt có trích dẫn, Ma trận so sánh CSV/XLSX, Mind Map Mermaid, Flashcards + Anki TSV)
- Chatbot AI v2 (SSE streaming, lịch sử SQLite, phạm vi nguồn, trích dẫn bấm nhảy)
- MCP Server chuẩn 2026-07-28 (thương lượng phiên bản, 19 công cụ + Tool Annotations, Resource Templates, Streamable HTTP)
- OCRmyPDF PDF/A an toàn + Docling/MarkItDown + faster-whisper phiên âm vào FTS5/RAG
- Tương đương 100% tuyến Web API v2.1 giữa `stdlib-http` và `FastAPI`
"""

from __future__ import annotations

import base64
import io
import json
import os
import socket
import tempfile
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from karius_academic_system import __version__
from karius_academic_system import core as sc
from karius_academic_system.ai import bridge, mcp_server, rag, study_studio, tools
from karius_academic_system.core import ocr as core_ocr
from karius_academic_system.media import transcriber
from karius_academic_system.store.sqlite_store import SCHEMA_VERSION, StorageDB
from karius_academic_system.web.app import create_app, start_embedded_server


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _http_req(
    url: str,
    *,
    method: str = "GET",
    body: object = None,
    headers: dict | None = None,
) -> tuple[int, dict, bytes]:
    raw = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    hdrs = {"Content-Type": "application/json", **(headers or {})} if raw is not None else dict(headers or {})
    req = urllib.request.Request(url, data=raw, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return resp.status, {k.lower(): v for k, v in resp.headers.items()}, resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, {k.lower(): v for k, v in exc.headers.items()}, exc.read()


class _IsolatedVaultTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.vault_dir = self.root / "KhoHocThuat"
        (self.vault_dir / "TrietHoc").mkdir(parents=True)
        (self.vault_dir / "VatLy").mkdir(parents=True)
        (self.vault_dir / "TrietHoc" / "Kant_PhePhanLyTinh.pdf").write_bytes(b"%PDF-1.4\n%%EOF\n")
        (self.vault_dir / "TrietHoc" / "Hegel_HienTuongHoc.epub").write_bytes(b"EPUB")
        (self.vault_dir / "VatLy" / "CoHocLuongTu.pdf").write_bytes(b"%PDF-1.4\n%%EOF\n")

        self._env_patch = mock.patch.dict(
            os.environ,
            {
                "KAS_CONFIG_DIR": str(self.root / "cfg"),
                "KAS_DATA_DIR": str(self.root / "data"),
            },
        )
        self._env_patch.start()
        sc.reload_config()
        reg = sc.get_vault_registry()
        vc = reg.add_vault(str(self.vault_dir), slug="kho-hoc-thuat", name="Kho Học Thuật", activate=True)
        sc.activate_vault(vc.slug, persist=True)
        self.slug = vc.slug

        # Nạp chỉ mục 3 tài liệu học thuật & phân đoạn nội dung có trang/tiêu đề
        with StorageDB() as db:
            db.import_index_dict(
                {
                    "Kho Học Thuật": {
                        "id": "loc:.",
                        "depth": 0,
                        "items": [
                            {"id": "loc:TrietHoc", "name": "TrietHoc", "mimeType": sc.FOLDER_MIME},
                            {"id": "loc:VatLy", "name": "VatLy", "mimeType": sc.FOLDER_MIME},
                        ],
                    },
                    "Kho Học Thuật/TrietHoc": {
                        "id": "loc:TrietHoc",
                        "depth": 1,
                        "items": [
                            {
                                "id": "doc_kant",
                                "name": "Kant_PhePhanLyTinh.pdf",
                                "mimeType": "application/pdf",
                                "size": 20480,
                                "modifiedTime": "2026-11-28T10:00:00Z",
                            },
                            {
                                "id": "doc_hegel",
                                "name": "Hegel_HienTuongHoc.epub",
                                "mimeType": "application/epub+zip",
                                "size": 15360,
                                "modifiedTime": "2026-11-28T11:00:00Z",
                            },
                        ],
                    },
                    "Kho Học Thuật/VatLy": {
                        "id": "loc:VatLy",
                        "depth": 1,
                        "items": [
                            {
                                "id": "doc_quantum",
                                "name": "CoHocLuongTu.pdf",
                                "mimeType": "application/pdf",
                                "size": 30720,
                                "modifiedTime": "2026-11-28T12:00:00Z",
                            },
                        ],
                    },
                }
            )
            r1 = db.upsert_doc_chunks(
                "doc_kant",
                "",
                chunks=rag.split_academic_chunks(
                    "# Chương 1: Siêu Hình Học Tiên Nghiệm\n\n"
                    "Immanuel Kant phân tích tri thức tiên nghiệm tổng hợp và phạm trù giác tính trong Phê phán Lý tính Thuần túy.\f"
                    "# Chương 2: Biện Chứng Siêu Nghiệm\n\n"
                    "Lý tính thuần túy đặt câu hỏi về tự do, bất tử và khái niệm siêu hình học vượt ngoài kinh nghiệm cảm tính.",
                    source_ext="pdf",
                ),
            )
            r2 = db.upsert_doc_chunks(
                "doc_hegel",
                "",
                chunks=rag.split_academic_chunks(
                    "# Chương 1: Phép Biện Chứng Tinh Thần\n\n"
                    "Hegel kế thừa và phê phán triết học siêu hình học tiên nghiệm của Immanuel Kant bằng phép biện chứng lịch sử và ý thức tự giác.",
                    source_ext="epub",
                ),
            )
            r3 = db.upsert_doc_chunks(
                "doc_quantum",
                "",
                chunks=rag.split_academic_chunks(
                    "# Chương 1: Hàm Sóng Schrödinger\n\n"
                    "Phương trình Schrödinger mô tả tiến hóa theo thời gian của hàm sóng lượng tử và nguyên lý bất định Heisenberg trong cơ học lượng tử.",
                    source_ext="pdf",
                ),
            )
            self.kant_uid = r1["doc_uid"]
            self.hegel_uid = r2["doc_uid"]
            self.quantum_uid = r3["doc_uid"]

    def tearDown(self) -> None:
        self._env_patch.stop()
        sc.reload_config()
        self._tmp.cleanup()


class TestV210HybridRagAndSchemaV3(_IsolatedVaultTestCase):
    def test_schema_v3_migration_locators_and_hybrid_rrf_search(self) -> None:
        with StorageDB() as db:
            self.assertEqual(db.schema_version(), SCHEMA_VERSION)
            self.assertGreaterEqual(SCHEMA_VERSION, 3)
            # EPUB CFI & PDF page locator được bảo toàn
            hegel_chunks = db.get_doc_chunks(self.hegel_uid)
            self.assertTrue(hegel_chunks[0]["locator"].startswith("epubcfi("))
            kant_chunks = db.get_doc_chunks(self.kant_uid)
            self.assertEqual(kant_chunks[0]["locator"], "page:1")
            self.assertEqual(kant_chunks[1]["locator"], "page:2")

            # Tạo chỉ mục vector cục bộ (local_tfidf) & xác minh lưu vào vector_f32
            idx_res = rag.index_embeddings(db=db, provider="local_tfidf")
            self.assertTrue(idx_res["ok"])
            self.assertEqual(idx_res["indexed_chunks"], 4)
            st = db.rag_stats()
            self.assertEqual(st["embedded_chunks"], 4)

            # Tìm kiếm lai BM25 + Vector RRF (k=60) không dấu tiếng Việt
            hs = rag.hybrid_search("ham song schrodinger bat dinh heisenberg", db=db, limit=5, rrf_k=60)
            self.assertTrue(hs["ok"])
            self.assertGreaterEqual(hs["count"], 1)
            self.assertEqual(hs["results"][0]["item_id"], "doc_quantum")
            self.assertEqual(hs["results"][0]["match"], "hybrid")
            self.assertGreater(hs["results"][0]["rrf_score"], 0.0)

            # Tìm kiếm có phạm vi nhánh thư mục
            scoped = rag.hybrid_search("bien chung tien nghiem", db=db, branch="Kho Học Thuật/TrietHoc")
            self.assertTrue(all("TrietHoc" in r["parent_path"] for r in scoped["results"]))

            # Tài liệu liên quan (See Also): Kant liên quan chặt với Hegel hơn Cơ học Lượng tử
            rel = rag.find_related_documents(self.kant_uid, db=db, limit=5)
            self.assertTrue(rel["ok"])
            self.assertGreaterEqual(rel["count"], 1)
            self.assertEqual(rel["related"][0]["item_id"], "doc_hegel")
            self.assertGreater(rel["related"][0]["similarity"], 0.1)

    def test_pluggable_ollama_and_openai_embedding_adapters(self) -> None:
        with mock.patch("karius_academic_system.ai.rag._post_json", return_value={"embeddings": [[3.0, 4.0], [0.0, 1.0]]}):
            mdl, vecs = rag.embed_texts(["a", "b"], provider="ollama", model="bge-m3", allow_fallback=False)
        self.assertEqual(mdl, "ollama:bge-m3")
        self.assertAlmostEqual(vecs[0][0], 0.6, places=5)
        self.assertAlmostEqual(vecs[0][1], 0.8, places=5)

        openai_resp = {"data": [{"index": 1, "embedding": [0.0, 2.0]}, {"index": 0, "embedding": [1.0, 0.0]}]}
        with mock.patch("karius_academic_system.ai.rag._post_json", return_value=openai_resp):
            mdl2, vecs2 = rag.embed_texts(["x", "y"], provider="openai_compat", api_key="sk-test", allow_fallback=False)
        self.assertTrue(mdl2.startswith("openai:"))
        self.assertAlmostEqual(vecs2[0][0], 1.0, places=5)
        self.assertAlmostEqual(vecs2[1][1], 1.0, places=5)


class TestV210StudyStudioAndChatbotV2(_IsolatedVaultTestCase):
    def test_study_studio_all_four_modes_and_exports(self) -> None:
        rag.index_embeddings()

        # 1. Tóm tắt có trích dẫn
        s = study_studio.run_study_studio("summary", topic="triết học Kant biện chứng")
        self.assertTrue(s["ok"])
        self.assertIn("[1]", s["markdown"])
        self.assertGreaterEqual(len(s["citations"]), 1)

        # 2. Ma trận so sánh + CSV + XLSX
        m = study_studio.run_study_studio("matrix")
        self.assertTrue(m["ok"])
        self.assertEqual(len(m["rows"]), 3)
        self.assertIn("Kant_PhePhanLyTinh.pdf", m["csv"])
        xlsx_bytes = study_studio.export_matrix_xlsx(m["headers"], m["rows"])
        self.assertTrue(xlsx_bytes.startswith(b"PK"))
        from openpyxl import load_workbook

        wb = load_workbook(io.BytesIO(xlsx_bytes))
        self.assertEqual(wb.active.max_row, 4)

        # 3. Mind Map Mermaid
        mm = study_studio.run_study_studio("mindmap", topic="Ôn tập Học kỳ")
        self.assertTrue(mm["ok"])
        self.assertIn("flowchart TD", mm["mermaid"])
        self.assertIn("ROOT --> D1", mm["mermaid"])

        # 4. Flashcards + Quiz + Anki TSV
        fc = study_studio.run_study_studio("flashcards", count=6)
        self.assertTrue(fc["ok"])
        self.assertGreaterEqual(len(fc["cards"]), 2)
        self.assertIn("\t", fc["anki_tsv"])
        self.assertTrue(all("quiz" in c and len(c["quiz"]["choices"]) >= 2 for c in fc["cards"]))

    def test_chatbot_v2_rag_citations_sqlite_history_and_sse_streaming(self) -> None:
        rag.index_embeddings()
        # Hỏi kiến thức ngoại tuyến → tự kích hoạt Hybrid RAG có trích dẫn & lưu hội thoại SQLite
        res = bridge.chat_with_agent(
            "Phương trình Schrödinger và nguyên lý bất định Heisenberg nói gì?",
            scope={"mode": "folder", "branch": "Kho Học Thuật/VatLy"},
            persist=True,
        )
        self.assertTrue(res["ok"])
        self.assertTrue(res["conversation_id"])
        self.assertGreaterEqual(len(res["citations"]), 1)
        self.assertEqual(res["citations"][0]["item_id"], "doc_quantum")

        with StorageDB() as db:
            conv = db.get_conversation(res["conversation_id"])
            self.assertIsNotNone(conv)
            self.assertEqual(len(conv["messages"]), 2)
            self.assertEqual(conv["messages"][1]["citations"][0]["item_id"], "doc_quantum")

        # SSE token streaming (mở rộng phạm vi ra toàn kho trong cùng hội thoại)
        frames = b"".join(
            bridge.stream_chat_with_agent(
                "Tư tưởng siêu hình học của Immanuel Kant là gì?",
                conversation_id=res["conversation_id"],
                scope={"mode": "vault"},
                persist=True,
            )
        ).decode("utf-8")
        self.assertIn("event: meta", frames)
        self.assertIn("event: token", frames)
        self.assertIn("event: done", frames)
        self.assertIn("Kant_PhePhanLyTinh.pdf", frames)


class TestV210Mcp2026AndOcrParsing(_IsolatedVaultTestCase):
    def test_mcp_2026_07_28_negotiation_19_annotated_tools_and_resource_templates(self) -> None:
        # 1. Thương lượng phiên bản 2026-07-28, 2025-11-25 và 2024-11-05
        for ver in ("2026-07-28", "2025-11-25", "2024-11-05"):
            r = mcp_server.handle_mcp_jsonrpc(
                {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": ver}}
            )
            self.assertEqual(r["result"]["protocolVersion"], ver)
        r_def = mcp_server.handle_mcp_jsonrpc({"jsonrpc": "2.0", "id": 2, "method": "initialize", "params": {}})
        self.assertEqual(r_def["result"]["protocolVersion"], "2026-07-28")

        # 2. 19+ công cụ kèm MCP Tool Annotations
        t_resp = mcp_server.handle_mcp_jsonrpc({"jsonrpc": "2.0", "id": 3, "method": "tools/list"})
        tool_list = t_resp["result"]["tools"]
        self.assertGreaterEqual(len(tool_list), 19)
        for t in tool_list:
            ann = t.get("annotations") or {}
            for k in ("title", "readOnlyHint", "destructiveHint", "idempotentHint", "openWorldHint"):
                self.assertIn(k, ann, f"Thiếu Tool Annotation `{k}` ở công cụ `{t['name']}`")

        # 3. Resource Templates: file, content, annotations
        tpl_resp = mcp_server.handle_mcp_jsonrpc({"jsonrpc": "2.0", "id": 4, "method": "resources/templates/list"})
        tpls = {x["uriTemplate"] for x in tpl_resp["result"]["resourceTemplates"]}
        self.assertIn("kas://vault/{slug}/file/{doc_uid}", tpls)
        self.assertIn("kas://vault/{slug}/content/{doc_uid}", tpls)
        self.assertIn("kas://vault/{slug}/annotations/{doc_uid}", tpls)

        # Thêm annotation qua công cụ MCP rồi đọc lại qua Resource Template
        add_ann = tools.execute_agent_tool(
            "kas_annotations_manage",
            {
                "action": "add",
                "doc_uid": self.kant_uid,
                "locator": "page:1",
                "quote_text": "tri thức tiên nghiệm tổng hợp",
                "note_md": "Khái niệm trung tâm của Kant",
                "color": "green",
            },
        )
        self.assertTrue(add_ann["ok"])

        for kind, expected in (
            ("file", "Kant_PhePhanLyTinh.pdf"),
            ("content", "Siêu Hình Học Tiên Nghiệm"),
            ("annotations", "Khái niệm trung tâm của Kant"),
        ):
            uri = f"kas://vault/{self.slug}/{kind}/{self.kant_uid}"
            rr = mcp_server.handle_mcp_jsonrpc({"jsonrpc": "2.0", "id": 5, "method": "resources/read", "params": {"uri": uri}})
            self.assertIn(expected, rr["result"]["contents"][0]["text"])

        # 4. Stateless Streamable HTTP batch + notification 202
        st_n, _, hdr_n = mcp_server.handle_mcp_http({"jsonrpc": "2.0", "method": "notifications/initialized"})
        self.assertEqual(st_n, 202)
        self.assertEqual(hdr_n["MCP-Protocol-Version"], "2026-07-28")

        st_b, body_b, _ = mcp_server.handle_mcp_http(
            [
                {"jsonrpc": "2.0", "id": 10, "method": "ping"},
                {"jsonrpc": "2.0", "id": 11, "method": "prompts/list"},
            ]
        )
        self.assertEqual(st_b, 200)
        self.assertEqual(len(body_b), 2)

    def test_ocrmypdf_searchable_pdfa_and_transcriber_engines(self) -> None:
        pdf_src = self.root / "scan_sample.pdf"
        pdf_src.write_bytes(b"%PDF-1.4\n1 0 obj<<>>endobj\n%%EOF\n")

        # Mock ocrmypdf subprocess: tạo file PDF đầu ra + sidecar và giữ nguyên bản gốc
        def _fake_run(cmd, **kwargs):
            out_file = Path(cmd[-1])
            out_file.write_bytes(b"%PDF-1.4\n%PDF/A-2B searchable\n%%EOF\n")
            if "--sidecar" in cmd:
                sc_idx = cmd.index("--sidecar") + 1
                Path(cmd[sc_idx]).write_text("Nội dung OCR tiếng Việt chuẩn PDF/A", encoding="utf-8")
            return SimpleNamespace(returncode=0, stdout="", stderr="")

        with (
            mock.patch("karius_academic_system.core.ocr.find_cli_tool", return_value="/usr/bin/ocrmypdf"),
            mock.patch("karius_academic_system.core.ocr.resolve_tesseract_lang", return_value=("vie+eng", None)),
            mock.patch("karius_academic_system.core.ocr.subprocess.run", side_effect=_fake_run),
        ):
            res = core_ocr.make_searchable_pdfa(pdf_src)
        self.assertTrue(res["ok"])
        self.assertTrue(res["preserved_original"])
        self.assertTrue(Path(res["output_path"]).is_file())
        self.assertTrue(pdf_src.is_file())
        self.assertIn("chuẩn PDF/A", res["sidecar_text"])
        self.assertIn("--deskew", res["command"])

        # Kiểm tra detect_v21_engines và định dạng phiên âm + nạp FTS5/RAG
        eng = transcriber.detect_v21_engines()
        for k in ("ocrmypdf", "docling", "markitdown", "faster_whisper", "sqlite_vec"):
            self.assertIn(k, eng)

        formatted = transcriber.format_transcript_segments(
            [
                {"start": 5.0, "end": 12.0, "text": "Xin chào các bạn đến với bài giảng giải tích."},
                {"start": 75.0, "end": 88.0, "text": "Hôm nay chúng ta học tích phân suy rộng."},
            ]
        )
        self.assertIn("[00:05]", formatted)
        self.assertIn("[01:15]", formatted)

        # Mock faster_whisper phiên âm & nạp trực tiếp vào SQLite FTS5/RAG
        audio_f = self.root / "bai_giang.mp3"
        audio_f.write_bytes(b"ID3fake")

        class _FakeWhisper:
            def __init__(self, *a, **kw):
                pass

            def transcribe(self, *a, **kw):
                segs = [SimpleNamespace(start=10.0, end=20.0, text="Định lý cơ bản của giải tích hàm thực")]
                return segs, SimpleNamespace(language="vi", duration=20.0)

        fake_mod = SimpleNamespace(WhisperModel=_FakeWhisper)
        with (
            mock.patch("karius_academic_system.media.transcriber._has_module", return_value=True),
            mock.patch.dict("sys.modules", {"faster_whisper": fake_mod}),
        ):
            tr = transcriber.transcribe_media_file(audio_f, item_id="lecture_01", index_into_db=True)
        self.assertTrue(tr["ok"])
        self.assertEqual(tr["language"], "vi")
        self.assertEqual(tr["indexed"]["item_id"], "lecture_01")
        hs = rag.hybrid_search("giai tich ham thuc")
        self.assertTrue(any(r["item_id"] == "lecture_01" for r in hs["results"]))


class TestV210WebParityStdlibAndFastAPI(_IsolatedVaultTestCase):
    def test_v21_endpoints_parity_on_stdlib_and_fastapi(self) -> None:
        # 1. Kiểm thử toàn bộ tuyến v2.1 trên stdlib-http (Windows SAC-safe)
        port = _free_port()
        _, stop_fn, engine = start_embedded_server("127.0.0.1", port, prefer_stdlib=True)
        self.assertEqual(engine, "stdlib-http")
        try:
            base = f"http://127.0.0.1:{port}"
            st, _, raw = _http_req(f"{base}/api/rag/status")
            self.assertEqual(st, 200)
            self.assertIn("engines_v21", json.loads(raw))

            st, _, raw = _http_req(f"{base}/api/rag/index", method="POST", body={})
            self.assertEqual(st, 200)
            self.assertGreaterEqual(json.loads(raw)["indexed_chunks"], 4)

            st, _, raw = _http_req(f"{base}/api/rag/search", method="POST", body={"query": "schrodinger"})
            self.assertEqual(st, 200)
            self.assertEqual(json.loads(raw)["results"][0]["item_id"], "doc_quantum")

            st, _, raw = _http_req(f"{base}/api/rag/related?item_id=doc_kant")
            self.assertEqual(st, 200)
            self.assertEqual(json.loads(raw)["related"][0]["item_id"], "doc_hegel")

            st, _, raw = _http_req(f"{base}/api/study/generate", method="POST", body={"kind": "matrix", "export_xlsx": True})
            self.assertEqual(st, 200)
            mdata = json.loads(raw)
            self.assertTrue(base64.b64decode(mdata["xlsx_base64"]).startswith(b"PK"))

            st, hdrs, raw = _http_req(f"{base}/api/ai/chat/stream", method="POST", body={"message": "Hàm sóng Schrödinger là gì?"})
            self.assertEqual(st, 200)
            self.assertIn("text/event-stream", hdrs.get("content-type", ""))
            sse_txt = raw.decode("utf-8")
            self.assertIn("event: token", sse_txt)
            self.assertIn("event: done", sse_txt)

            st, _, raw = _http_req(f"{base}/api/ai/conversations")
            convs = json.loads(raw)["conversations"]
            self.assertGreaterEqual(len(convs), 1)
            cid = convs[0]["conv_id"]
            st_del, _, _ = _http_req(f"{base}/api/ai/conversations/{cid}", method="DELETE")
            self.assertEqual(st_del, 200)

            # MCP 2026-07-28 Stateless Streamable HTTP (/mcp)
            st_m, hdrs_m, raw_m = _http_req(
                f"{base}/mcp",
                method="POST",
                body={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2026-07-28"}},
            )
            self.assertEqual(st_m, 200)
            self.assertEqual(hdrs_m.get("mcp-protocol-version"), "2026-07-28")
            self.assertEqual(json.loads(raw_m)["result"]["protocolVersion"], "2026-07-28")
        finally:
            stop_fn()

        # 2. Kiểm thử tương đương 100% trên FastAPI
        from fastapi.testclient import TestClient

        client = TestClient(create_app())
        self.assertEqual(client.get("/api/rag/status").status_code, 200)
        self.assertEqual(client.post("/api/rag/search", json={"query": "kant"}).json()["results"][0]["item_id"], "doc_kant")
        self.assertEqual(client.get("/api/rag/related?item_id=doc_kant").json()["related"][0]["item_id"], "doc_hegel")
        self.assertTrue(client.post("/api/study/generate", json={"kind": "flashcards"}).json()["anki_tsv"])
        r_sse = client.post("/api/ai/chat/stream", json={"message": "Phép biện chứng Hegel là gì?"})
        self.assertEqual(r_sse.status_code, 200)
        self.assertIn("event: done", r_sse.text)
        r_mcp = client.post("/mcp", json={"jsonrpc": "2.0", "id": 9, "method": "tools/list"})
        self.assertEqual(r_mcp.status_code, 200)
        self.assertEqual(r_mcp.headers.get("mcp-protocol-version"), "2026-07-28")
        self.assertGreaterEqual(len(r_mcp.json()["result"]["tools"]), 19)
        self.assertEqual(client.get("/mcp").json()["protocolVersion"], "2026-07-28")
        self.assertEqual(client.delete("/mcp").status_code, 204)

    def test_v210_version_and_frontend_rag_studio_assets(self) -> None:
        self.assertGreaterEqual(tuple(int(x) for x in __version__.split(".")[:3]), (2, 1, 0))
        root = Path(__file__).resolve().parent.parent
        rag_js = (root / "src" / "karius_academic_system" / "web" / "static" / "js" / "rag_studio.js").read_text(encoding="utf-8")
        self.assertIn("/api/ai/chat/stream", rag_js)
        self.assertIn("/api/study/generate", rag_js)
        self.assertIn("/api/rag/related", rag_js)
        sw = (root / "src" / "karius_academic_system" / "web" / "static" / "sw.js").read_text(encoding="utf-8")
        self.assertIn("/static/js/rag_studio.js", sw)


if __name__ == "__main__":
    unittest.main()

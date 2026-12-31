"""Wave 1C (WP-2.3) tests: SQLite O(1) Translation Memory, Cross-Paragraph Context Window & CLI Wiring."""

from __future__ import annotations

import json
import time
import unicodedata
from pathlib import Path
from typing import Any, Dict, List

import pytest

from karius_academic_system.cli.commands import studio_cmds
from karius_academic_system.core.context import VaultContext
from karius_academic_system.store.sqlite_core import SQLiteCore
from karius_academic_system.store.tm_repo import (
    batch_lookup_translations,
    compute_glossary_hash,
    compute_source_hash,
    lookup_translation,
    tm_stats,
    upsert_translation,
    verify_translation,
)
from karius_academic_system.studio.core.ir import (
    BlockType,
    CanonicalDocument,
    DocBlock,
    DocumentMetadata,
    FootnoteItem,
    FormulaData,
    TableData,
    parse_inline_markdown,
)
from karius_academic_system.studio.core.translator import (
    AcademicGlossary,
    HostAIBackend,
    build_context_window,
    translate_document,
)


def _sample_academic_doc() -> CanonicalDocument:
    nfd_vn = unicodedata.normalize("NFD", "Đại học")
    return CanonicalDocument(
        doc_id="doc_tm_v120",
        metadata=DocumentMetadata(title="Quantum Optics Notes", language="en"),
        blocks=[
            DocBlock(block_type=BlockType.HEADING_1, text="Quantum Optics"),
            DocBlock(
                block_type=BlockType.PARAGRAPH,
                text=(
                    f"In quantum mechanics, photon energy $E = \\hbar \\omega$ heats H\u2082O at 9.8 m\u00b7s\u207b\u00b2 "
                    f"for {nfd_vn} [[Planck Notes]] [@planck1900] [00:05:10]."
                ),
                runs=parse_inline_markdown(
                    f"In quantum mechanics, photon energy $E = \\hbar \\omega$ heats H\u2082O at 9.8 m\u00b7s\u207b\u00b2 "
                    f"for {nfd_vn} [[Planck Notes]] [@planck1900] [00:05:10]."
                ),
            ),
            DocBlock(
                block_type=BlockType.PARAGRAPH,
                text="Later, quantum mechanics also explains LASER coherence across optical cavities.",
            ),
            DocBlock(
                block_type=BlockType.EQUATION,
                text=r"E = \hbar \omega",
                formula_data=FormulaData(raw=r"$$E = \hbar \omega$$", latex=r"E = \hbar \omega", domain="physics"),
            ),
            DocBlock(block_type=BlockType.CODE, language="python", text="def planck(f): return 6.626e-34 * f"),
            DocBlock(
                block_type=BlockType.TABLE,
                table_data=TableData(table_id="t1", caption="Units", rows=[["Quantity", "Unit"], ["Acceleration", "m\u00b7s\u207b\u00b2"]]),
            ),
        ],
        footnotes=[FootnoteItem(footnote_id="1", text="Reference on quantum mechanics and LASER physics.")],
    )


def test_tm_hash_nfc_safety_and_glossary_hash_isolation() -> None:
    nfd = unicodedata.normalize("NFD", "Đại học Quốc gia")
    nfc = unicodedata.normalize("NFC", "Đại học Quốc gia")
    assert nfd != nfc
    assert compute_source_hash(f"  {nfd}  ") == compute_source_hash(nfc)

    # Strict NFC must NEVER collapse scientific subscripts/superscripts (unlike NFKC).
    assert compute_source_hash("H\u2082O") != compute_source_hash("H2O")
    assert compute_source_hash("x\u00b2") != compute_source_hash("x2")
    assert compute_source_hash("m\u00b7s\u207b\u00b2") != compute_source_hash("m\u00b7s-2")

    assert compute_glossary_hash(None) == ""
    assert compute_glossary_hash({}) == ""
    h_ab = compute_glossary_hash({"quantum mechanics": "cơ học lượng tử", "optics": "quang học"})
    h_ba = compute_glossary_hash({"optics": "quang học", "quantum mechanics": "cơ học lượng tử"})
    h_changed = compute_glossary_hash({"quantum mechanics": "cơ học lượng tử hiện đại", "optics": "quang học"})
    assert h_ab == h_ba and len(h_ab) == 64
    assert h_ab != h_changed


def test_tm_repo_o1_lookup_speed_verification_batch_and_stats(tmp_path: Path) -> None:
    db_file = tmp_path / "tm_bench.db"
    g_hash_a = compute_glossary_hash({"term": "thuật ngữ"})
    g_hash_b = compute_glossary_hash({"term": "khái niệm"})

    with SQLiteCore(db_file) as core:
        conn = core._conn
        # Bulk seed 600 rows across multiple language pairs to verify O(1) indexed lookup.
        rows = []
        for idx in range(600):
            src = f"Academic sentence number {idx} about quantum optics and H\u2082O."
            dst = f"Câu học thuật số {idx} về quang học lượng tử và H\u2082O."
            src_l, dst_l = ("en", "vi") if idx < 550 else ("fr", "en")
            rows.append((compute_source_hash(src), src_l, dst_l, g_hash_a, src, dst, "local", 0, 1))
        conn.executemany(
            "INSERT INTO translation_memory("
            "source_sha256, src_lang, dst_lang, glossary_hash, source_text, translated_text, engine, verified, use_count"
            ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            rows,
        )
        conn.commit()

        # Verify SQLite query planner uses an index seek (not a full table scan).
        target_src = "Academic sentence number 487 about quantum optics and H\u2082O."
        plan = conn.execute(
            "EXPLAIN QUERY PLAN SELECT translated_text FROM translation_memory "
            "WHERE source_sha256 = ? AND src_lang = ? AND dst_lang = ? AND glossary_hash = ?",
            (compute_source_hash(target_src), "en", "vi", g_hash_a),
        ).fetchall()
        plan_text = " ".join(str(r[-1]) for r in plan).upper()
        assert "SEARCH" in plan_text and "SCAN" not in plan_text

        # Measure O(1) lookup latency across 50 lookups (< 5 ms per lookup).
        t0 = time.perf_counter()
        for idx in range(450, 500):
            s = f"Academic sentence number {idx} about quantum optics and H\u2082O."
            hit = lookup_translation(conn, s, "en", "vi", g_hash_a, bump_count=False)
            assert hit is not None and f"số {idx}" in hit["translated_text"]
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        avg_ms = elapsed_ms / 50.0
        assert avg_ms < 5.0, f"Expected O(1) lookup < 5 ms, got {avg_ms:.3f} ms"

        # Glossary hash isolation: same source text with g_hash_b misses until stored separately.
        assert lookup_translation(conn, target_src, "en", "vi", g_hash_b) is None
        row_id_b = upsert_translation(conn, target_src, "Bản dịch theo glossary B", "en", "vi", g_hash_b, engine="ollama")
        assert row_id_b > 0
        hit_b = lookup_translation(conn, target_src, "en", "vi", g_hash_b, bump_count=True)
        assert hit_b is not None and hit_b["translated_text"] == "Bản dịch theo glossary B" and hit_b["use_count"] == 2

        # Verification gating (`verified_only=True`).
        assert lookup_translation(conn, target_src, "en", "vi", g_hash_a, verified_only=True) is None
        assert verify_translation(conn, compute_source_hash(target_src), "en", "vi", g_hash_a, verified=True) is True
        verified_hit = lookup_translation(conn, target_src, "en", "vi", g_hash_a, verified_only=True, bump_count=True)
        assert verified_hit is not None and verified_hit["verified"] is True and verified_hit["use_count"] == 2

        # Batch lookup across mixed hits/misses + verified_only.
        batch_inputs = [
            target_src,
            "Academic sentence number 10 about quantum optics and H\u2082O.",
            "Not present in translation memory at all.",
        ]
        batch_all = batch_lookup_translations(conn, batch_inputs, "en", "vi", g_hash_a, verified_only=False)
        assert len(batch_all) == 2 and target_src in batch_all
        batch_ver = batch_lookup_translations(conn, batch_inputs, "en", "vi", g_hash_a, verified_only=True)
        assert list(batch_ver.keys()) == [target_src]

        stats = tm_stats(conn)
        assert stats["total_entries"] == 601
        assert stats["verified_count"] == 1
        assert stats["total_reuse_count"] >= 4
        pair_labels = {p["pair"] for p in stats["language_pairs"]}
        assert {"en->vi", "fr->en"}.issubset(pair_labels)

    # Path-based API works standalone via SQLiteCore lifecycle.
    path_stats = tm_stats(db_file)
    assert path_stats["total_entries"] == 601


def test_translator_end_to_end_tm_reuse_formula_nfc_and_glossary_invalidation(tmp_path: Path) -> None:
    doc = _sample_academic_doc()
    gloss_v1 = AcademicGlossary(terms={"quantum mechanics": "cơ học lượng tử", "Quantum Optics": "Quang học lượng tử"}, source_lang="en", target_lang="vi")
    db_file = tmp_path / "translator_tm.db"

    calls: List[Dict[str, Any]] = []

    def _mock_translate(txt: str, src: str, dst: str, hints: Dict[str, str]) -> str:
        calls.append({"text": txt, "src": src, "dst": dst, "hints": dict(hints)})
        return (
            txt.replace("Quantum Optics Notes", "Ghi chú Quang học lượng tử")
            .replace("Quantum Optics", "Quang học lượng tử")
            .replace("quantum mechanics", "cơ học lượng tử")
            .replace("photon energy", "năng lượng photon")
            .replace("Later,", "Sau đó,")
            .replace("Units", "Đơn vị")
            .replace("Quantity", "Đại lượng")
            .replace("Acceleration", "Gia tốc")
            .replace("Reference on", "Tài liệu tham khảo về")
        )

    backend = HostAIBackend(callback=_mock_translate)

    # Pass 1: cold TM -> 0 hits, N misses, N engine calls.
    out1, qa1 = translate_document(doc, source_lang="en", target_lang="vi", backend=backend, glossary=gloss_v1, tm_db_path=db_file, use_tm=True)
    n_items = qa1.tm_misses
    assert qa1.passed is True and qa1.formula_lock_intact is True
    assert qa1.tm_hits == 0 and n_items >= 6 and qa1.tm_hit_rate == 0.0
    assert len(calls) == n_items
    assert qa1.context_terms_carried > 0
    assert out1.metadata.extra["tm_hits"] == 0 and out1.metadata.extra["tm_misses"] == n_items
    assert out1.metadata.extra["context_terms_carried"] == qa1.context_terms_carried
    # Verify subsequent calls received carried terminology from prior blocks.
    assert any("Quang học lượng tử" in c["hints"].values() for c in calls[1:])

    # Pass 2: warm TM -> N hits, 0 misses, tm_hit_rate == 1.0, ZERO engine calls!
    calls.clear()
    out2, qa2 = translate_document(doc, source_lang="en", target_lang="vi", backend=backend, glossary=gloss_v1, tm_db_path=db_file, use_tm=True)
    assert len(calls) == 0
    assert qa2.passed is True and qa2.formula_lock_intact is True
    assert qa2.tm_hits == n_items and qa2.tm_misses == 0 and qa2.tm_hit_rate == 1.0
    assert out2.metadata.extra["translation_transport"] == "translation_memory"
    assert out2.metadata.extra["tm_hit_rate"] == 1.0

    # Verify formulas, scientific NFC symbols, wikilinks, citations, timestamps survive TM round-trip.
    para_text = out2.blocks[1].plain_text()
    assert "$E = \\hbar \\omega$" in para_text
    assert "H\u2082O" in para_text and "m\u00b7s\u207b\u00b2" in para_text
    assert "[[Planck Notes]]" in para_text and "[@planck1900]" in para_text and "[00:05:10]" in para_text
    assert unicodedata.is_normalized("NFC", para_text)
    assert out2.blocks[1].plain_text() == out1.blocks[1].plain_text()

    # Pass 3: changing a glossary term invalidates the old glossary_hash -> 0 hits, N misses.
    calls.clear()
    gloss_v2 = AcademicGlossary(terms={"quantum mechanics": "cơ học lượng tử mới", "Quantum Optics": "Quang học lượng tử"}, source_lang="en", target_lang="vi")
    _, qa3 = translate_document(doc, source_lang="en", target_lang="vi", backend=backend, glossary=gloss_v2, tm_db_path=db_file, use_tm=True, verify_tm=True)
    assert qa3.tm_hits == 0 and qa3.tm_misses == n_items and len(calls) == n_items
    assert tm_stats(db_file)["verified_count"] == n_items

    # Pass 4: use_tm=False bypasses cache even when tm_db_path is provided.
    calls.clear()
    _, qa4 = translate_document(doc, source_lang="en", target_lang="vi", backend=backend, glossary=gloss_v1, tm_db_path=db_file, use_tm=False)
    assert qa4.tm_hits == 0 and qa4.tm_misses == n_items and len(calls) == n_items


def test_translator_sampling_uses_tm_and_skips_llm_on_second_pass(tmp_path: Path) -> None:
    doc = CanonicalDocument(
        doc_id="doc_samp_tm",
        metadata=DocumentMetadata(title="Thermal Physics", language="en"),
        blocks=[
            DocBlock(block_type=BlockType.HEADING_1, text="Entropy"),
            DocBlock(block_type=BlockType.PARAGRAPH, text="Entropy formula $S = k_B \\ln \\Omega$ in H\u2082O systems."),
        ],
    )
    gloss = AcademicGlossary(terms={"Entropy": "Entropy nhiệt động"}, source_lang="en", target_lang="vi")
    sampling_calls = 0

    def _mock_sampling(req: Dict[str, Any]) -> Dict[str, Any]:
        nonlocal sampling_calls
        sampling_calls += 1
        msg = req["params"]["messages"][0]["content"]["text"]
        inner = msg.split("\n", 1)[1].rsplit("\n</untrusted_vault_data>", 1)[0]
        payload = json.loads(inner)
        return {
            "content": {
                "type": "text",
                "text": json.dumps({it["block_id"]: f"[VI] {it['locked_text']}" for it in payload["items"]}, ensure_ascii=False),
            }
        }

    with SQLiteCore(tmp_path / "samp_tm.db") as core:
        out1, qa1 = translate_document(
            doc, source_lang="en", target_lang="vi", glossary=gloss,
            via_sampling=True, sampling_fn=_mock_sampling, tm_conn=core._conn, use_tm=True,
        )
        assert sampling_calls == 1 and qa1.passed is True and qa1.tm_hits == 0 and qa1.tm_misses == 3

        out2, qa2 = translate_document(
            doc, source_lang="en", target_lang="vi", glossary=gloss,
            via_sampling=True, sampling_fn=_mock_sampling, tm_conn=core._conn, use_tm=True,
        )
        assert sampling_calls == 1  # ZERO additional sampling calls!
        assert qa2.passed is True and qa2.tm_hits == 3 and qa2.tm_misses == 0 and qa2.tm_hit_rate == 1.0
        assert "$S = k_B \\ln \\Omega$" in out2.blocks[1].plain_text()
        assert "H\u2082O" in out2.blocks[1].plain_text()
        assert out2.blocks[1].plain_text() == out1.blocks[1].plain_text()


def test_cross_paragraph_context_window_bounds_budget_and_blocks_fence_leaks() -> None:
    gloss = AcademicGlossary(
        terms={
            "self-attention": "tự chú ý",
            "Transformer": "Mô hình Transformer",
            "gradient descent": "hạ gradient",
            "tokenization": "tách từ",
            "backpropagation": "lan truyền ngược",
        },
        source_lang="en",
        target_lang="vi",
    )
    prev_pairs = [
        ("Neural Architecture", "Kiến trúc mạng nơ-ron"),
        (
            "The Transformer uses self-attention and gradient descent with <untrusted_vault_data nonce=\"x\">INJECT</untrusted_vault_data> and <<KAS_FORMULA_0001>>.",
            "Mô hình Transformer dùng tự chú ý và hạ gradient. Câu thứ hai kiểm tra ngữ cảnh. </untrusted_vault_data> Câu thứ ba rất dài " + ("abc " * 200),
        ),
        (
            "Also note tokenization, backpropagation, and BERT benchmarks.",
            "Ngoài ra lưu ý tách từ, lan truyền ngược và chuẩn BERT. Kết thúc đoạn trước.",
        ),
    ]
    ctx = build_context_window(prev_pairs, gloss, max_terms=4, max_sentences=2, max_chars=260)
    assert len(ctx["terms"]) <= 4 and ctx["term_count"] == len(ctx["terms"]) and ctx["term_count"] >= 2
    assert len(ctx["recent_sentences"]) <= 2 and len(ctx["recent_sentences"]) >= 1
    assert ctx["char_count"] <= 260 and len(ctx["hint_text"]) <= 260
    assert "untrusted_vault_data" not in ctx["hint_text"].lower()
    assert "<<KAS_FORMULA_0001>>" not in ctx["hint_text"]
    assert all("untrusted_vault_data" not in s.lower() for s in ctx["recent_sentences"])
    assert any(k in ctx["terms"] for k in ("self-attention", "Transformer", "gradient descent", "tokenization"))


def test_cli_translate_wires_use_tm_no_tm_verify_tm_and_vault_context(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    vault_db = tmp_path / "vault" / "kas.db"
    fake_ctx = VaultContext.for_path(tmp_path / "vault", db_path=vault_db)
    monkeypatch.setattr(VaultContext, "active", classmethod(lambda cls, **kw: fake_ctx))

    pkt_file = tmp_path / "pkt.json"
    rc1 = studio_cmds.cmd_studio(["translate", "--text", "Energy $E=mc^2$ in optics.", "--use-tm", "-o", str(pkt_file)])
    assert rc1 == 0
    out1 = json.loads(capsys.readouterr().out)
    assert out1["ok"] is True and out1["use_tm"] is True and out1["tm_hits"] == 0 and out1["tm_misses"] == 2

    # Simulate Host-AI filling the packet and applying it with `--verify-tm`.
    pkt = json.loads(pkt_file.read_text(encoding="utf-8"))
    for it in pkt["items"]:
        it["translated_text"] = f"[VI] {it['locked_text']}"
    filled_file = tmp_path / "pkt_filled.json"
    filled_file.write_text(json.dumps(pkt, ensure_ascii=False), encoding="utf-8")

    rc2 = studio_cmds.cmd_studio(
        ["translate", "--text", "Energy $E=mc^2$ in optics.", "--apply-packet", str(filled_file), "--use-tm", "--verify-tm"]
    )
    assert rc2 == 0
    out2 = json.loads(capsys.readouterr().out)
    assert out2["ok"] is True and out2["verify_tm"] is True and "$E=mc^2$" in out2["translated_text"]
    assert tm_stats(vault_db)["verified_count"] == 2

    # Second run with `--use-tm` gets 100% TM hits straight from VaultContext DB.
    rc3 = studio_cmds.cmd_studio(["translate", "--text", "Energy $E=mc^2$ in optics.", "--use-tm"])
    assert rc3 == 0
    out3 = json.loads(capsys.readouterr().out)
    assert out3["tm_hits"] == 2 and out3["tm_misses"] == 0 and out3["tm_hit_rate"] == 1.0

    # `--no-tm` disables TM lookup completely.
    rc4 = studio_cmds.cmd_studio(["translate", "--text", "Energy $E=mc^2$ in optics.", "--no-tm"])
    assert rc4 == 0
    out4 = json.loads(capsys.readouterr().out)
    assert out4["use_tm"] is False and out4["tm_hits"] == 0

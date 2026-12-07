#!/usr/bin/env python3
"""Generate deterministic legacy KAS SQLite fixtures (v5, v8, v9) & Golden FSRS v1 vectors.

Uses the REAL DDL from `src/karius_academic_system/store/sqlite_store.py` and the REAL
FSRS scheduler from `src/karius_academic_system/ops/spaced_repetition.py` so Dart M3 tests
verify bit-exact migration and 100% FSRS legacy replay fidelity.
"""

from __future__ import annotations

import datetime as dt
import json
import pathlib
import sqlite3
import struct
import sys

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "src"))

from karius_academic_system.ops.spaced_repetition import fsrs_schedule  # noqa: E402
from karius_academic_system.store import sqlite_store as ss  # noqa: E402

FIXTURES_DIR = REPO_ROOT / "migration" / "fixtures"
VECTORS_DIR = REPO_ROOT / "migration" / "test_vectors"


def _make_vector_blob(seed: int, dim: int = 256) -> bytes:
    vals = [((seed * 31 + i * 17) % 1000) / 1000.0 for i in range(dim)]
    norm = sum(v * v for v in vals) ** 0.5
    unit = [v / norm for v in vals]
    return struct.pack(f"<{dim}f", *unit)


def _create_base(path: pathlib.Path, target_version: int) -> sqlite3.Connection:
    if path.exists():
        path.unlink()
    conn = sqlite3.connect(str(path))
    conn.executescript(ss._SCHEMA_SQL)
    conn.executescript(ss._FTS5_SCHEMA_SQL)
    if target_version >= 2:
        conn.executescript(ss._SCHEMA_V2_SQL)
    if target_version >= 3:
        conn.executescript(ss._SCHEMA_V3_SQL)
    if target_version >= 4:
        conn.executescript(ss._SCHEMA_V4_SQL)
    if target_version >= 5:
        conn.executescript(ss._SCHEMA_V5_SQL)
    if target_version >= 6:
        conn.executescript(ss._SCHEMA_V6_SQL)
        for col_sql in [
            "ALTER TABLE notes ADD COLUMN note_type TEXT NOT NULL DEFAULT 'permanent'",
            "ALTER TABLE notes ADD COLUMN aliases_json TEXT NOT NULL DEFAULT '[]'",
            "ALTER TABLE notes ADD COLUMN tags_json TEXT NOT NULL DEFAULT '[]'",
            "ALTER TABLE notes ADD COLUMN properties_json TEXT NOT NULL DEFAULT '{}'",
            "ALTER TABLE notes ADD COLUMN folder_path TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE notes ADD COLUMN word_count INTEGER NOT NULL DEFAULT 0",
            "ALTER TABLE notes ADD COLUMN is_pinned INTEGER NOT NULL DEFAULT 0",
            "ALTER TABLE notes ADD COLUMN daily_date TEXT NOT NULL DEFAULT ''",
        ]:
            conn.execute(col_sql)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_notes_type ON notes(note_type)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_notes_daily ON notes(daily_date)")
    if target_version >= 7:
        conn.executescript(ss._SCHEMA_V7_SQL)
    if target_version >= 8:
        conn.executescript(ss._SCHEMA_V8_SQL)
    if target_version >= 9:
        conn.executescript(ss._SCHEMA_V9_SQL)
    conn.executescript(ss._CHUNKS_FTS5_SQL)
    conn.executescript(ss._NOTES_FTS5_SQL)
    conn.execute(f"PRAGMA user_version = {target_version}")
    return conn


def _seed_v5_data(conn: sqlite3.Connection) -> None:
    now = "2026-10-01T08:00:00Z"
    conn.execute(
        "INSERT INTO kv_meta(key, value, updated_at) VALUES (?, ?, ?)",
        ("vault_slug", '"hoc_tap_v5"', now),
    )
    conn.execute(
        "INSERT INTO folders(path, id, depth, parent_path, name, modified_time) VALUES (?, ?, ?, ?, ?, ?)",
        ("Toán học", "loc:Toán học", 1, "", "Toán học", now),
    )
    conn.execute(
        """INSERT INTO items(id, parent_path, name, name_ascii, mime_type, size, modified_time, extra_json)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            "loc:Toán học/Giải tích 1.pdf",
            "Toán học",
            "Giải tích 1.pdf",
            "giai tich 1.pdf",
            "application/pdf",
            204800,
            now,
            '{"source":"local"}',
        ),
    )
    conn.execute(
        """INSERT INTO documents(doc_uid, item_id, size, modified_time, sha256, content_status,
           chunk_count, is_starred, thumb_path, reading_status, reading_locator, reading_progress, created_at, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            "0192a3b4c5d670008000112233445566",
            "loc:Toán học/Giải tích 1.pdf",
            204800,
            now,
            "a" * 64,
            "ok",
            1,
            1,
            "thumbs/giai_tich_1.jpg",
            "reading",
            "page:12",
            0.35,
            now,
            now,
        ),
    )
    conn.execute(
        """INSERT INTO doc_chunks(chunk_id, item_id, doc_uid, chunk_index, page_no, heading,
           text_content, text_ascii, locator, embed_model, vector_f32, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            1,
            "loc:Toán học/Giải tích 1.pdf",
            "0192a3b4c5d670008000112233445566",
            0,
            12,
            "Chương 1: Giới hạn",
            "Định lý kẹp về giới hạn dãy số trong Giải tích thực.",
            "dinh ly kep ve gioi han day so trong giai tich thuc.",
            "page:12",
            "local_vi_nfc:256",
            _make_vector_blob(7, 256),
            now,
        ),
    )
    conn.execute(
        """INSERT INTO annotations(ann_id, doc_uid, item_id, locator, quote_text, note_md, color, created_at, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            "ann_0192a3b4c5d67000",
            "0192a3b4c5d670008000112233445566",
            "loc:Toán học/Giải tích 1.pdf",
            "page:12",
            "Định lý kẹp",
            "Rất quan trọng cho thi giữa kỳ",
            "yellow",
            now,
            now,
        ),
    )
    conn.execute(
        "INSERT INTO tags(tag_id, name, color, parent_tag, created_at) VALUES (1, 'giải-tích', '#2563eb', 'toán', ?)",
        (now,),
    )
    conn.execute(
        "INSERT INTO document_tags(doc_uid, tag_id, created_at) VALUES (?, 1, ?)",
        ("0192a3b4c5d670008000112233445566", now),
    )
    conn.execute(
        "INSERT INTO collections(col_id, name, description, filter_json, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
        ("col_11223344556677", "Ôn thi Giải tích", "Bộ sưu tập cốt lõi", "{}", now, now),
    )
    conn.execute(
        "INSERT INTO collection_items(col_id, doc_uid, added_at) VALUES (?, ?, ?)",
        ("col_11223344556677", "0192a3b4c5d670008000112233445566", now),
    )
    conn.execute(
        """INSERT INTO citations(doc_uid, cite_key, doi, isbn, arxiv_id, title, authors_json, year,
           venue, publisher, url, bibtex_raw, source_api, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            "0192a3b4c5d670008000112233445566",
            "nguyen2024giaitich",
            "10.1000/kas.2024.001",
            "978-604-0-00001-1",
            "",
            "Giáo trình Giải tích 1",
            '["Nguyễn Văn A"]',
            2024,
            "NXB ĐHQG",
            "NXB ĐHQG",
            "",
            "@book{nguyen2024giaitich, title={Giáo trình Giải tích 1}}",
            "manual",
            now,
        ),
    )
    conn.execute(
        """INSERT INTO notes(note_id, doc_uid, title, body_md, links_json, obsidian_rel_path, created_at, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            "note_aabbccddeeff01",
            "0192a3b4c5d670008000112233445566",
            "Tóm tắt Giới hạn dãy số",
            "Liên kết tới [[Định lý kẹp]] và tích phân Riemann.",
            '["Định lý kẹp"]',
            "Toan/TomTatGioiHan.md",
            now,
            now,
        ),
    )
    conn.execute(
        """INSERT INTO sync_peers(peer_id, peer_name, peer_kind, endpoint_url, device_id,
           changes_page_token, last_sync_at, meta_json)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        ("peer-gdrive-1", "Google Drive Chính", "gdrive", "", "dev-win-01", "tok-42", now, "{}"),
    )
    conn.execute(
        """INSERT INTO sync_states(peer_id, rel_path, doc_uid, base_local_sha256, base_remote_id,
           base_remote_hash, base_remote_mtime, pinned, last_synced_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            "peer-gdrive-1",
            "Toán học/Giải tích 1.pdf",
            "0192a3b4c5d670008000112233445566",
            "a" * 64,
            "gd-file-01",
            "md5-01",
            now,
            1,
            now,
        ),
    )
    conn.execute(
        "INSERT INTO undo_batches(batch_id, kind, description, created_at, undone_at, action_count) VALUES (?, ?, ?, ?, ?, ?)",
        ("rename_20261001_080000", "rename", "Đổi tên chuẩn hóa", now, "", 1),
    )
    conn.execute(
        """INSERT INTO undo_actions(seq, batch_id, op, item_id, old_name, new_name, old_parent_id, new_parent_id, path, extra_json)
           VALUES (1, ?, 'rename', ?, 'gt1.pdf', 'Giải tích 1.pdf', '', '', 'Toán học/Giải tích 1.pdf', '{}')""",
        ("rename_20261001_080000", "loc:Toán học/Giải tích 1.pdf"),
    )


def _seed_v8_extras(conn: sqlite3.Connection) -> None:
    now = "2026-11-15T09:30:00Z"
    conn.execute(
        """UPDATE notes SET note_type='literature', aliases_json='["Gioi han"]', tags_json='["#toan"]',
           properties_json='{"course":"MI1111"}', folder_path='Toán học', word_count=12, is_pinned=1, daily_date='2026-11-15'
           WHERE note_id='note_aabbccddeeff01'"""
    )
    conn.execute(
        """INSERT INTO knowledge_links(link_id, source_kind, source_id, target_kind, target_id, target_raw,
           target_heading, alias_text, relation, context_snippet, weight, is_manual, created_at, updated_at)
           VALUES (1, 'note', 'note_aabbccddeeff01', 'doc', '0192a3b4c5d670008000112233445566',
                   'Giải tích 1', 'Chương 1', '', 'cites', 'Tham chiếu chương 1', 1.5, 0, ?, ?)""",
        (now, now),
    )
    conn.execute(
        "INSERT INTO note_templates(template_id, name, note_type, description, body_md, is_builtin, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
        ("tpl_0192a3b4c5d6", "Literature Note", "literature", "Mẫu ghi chú bài báo", "# {{title}}", 1, now),
    )
    conn.execute(
        "INSERT INTO graph_views(view_id, name, filter_json, layout_json, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
        ("gview_0192a3b4c5d6", "Toán học Core", '{"tag":"toán"}', '{"zoom":1.2}', now, now),
    )
    conn.execute(
        "INSERT INTO canvas_boards(canvas_id, title, description, nodes_json, edges_json, viewport_json, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        ("canvas_11223344556677", "Bản đồ Giải tích", "JSON Canvas 1.0", '[{"id":"n1","type":"text","text":"Giới hạn"}]', "[]", '{"x":0,"y":0,"zoom":1}', now, now),
    )
    conn.execute(
        """INSERT INTO flashcards(card_id, source_kind, source_id, deck, card_type, front_md, back_md,
           tags_json, stability, difficulty, elapsed_days, scheduled_days, reps, lapses, state,
           due_at, last_review_at, suspended, created_at, updated_at)
           VALUES (?, 'note', 'note_aabbccddeeff01', 'Giải tích', 'qa',
                   'Phát biểu Định lý kẹp?', 'Nếu a_n <= b_n <= c_n và lim a_n = lim c_n = L thì lim b_n = L',
                   '["toán"]', 3.1262, 4.93, 0.0, 3.1, 1, 0, 'review',
                   '2026-11-18T09:30:00Z', ?, 0, ?, ?)""",
        ("fc_legacy_card_001", now, now, now),
    )
    conn.execute(
        """INSERT INTO flashcard_reviews(review_id, card_id, rating, prev_state, next_state, scheduled_days, reviewed_at)
           VALUES (1, 'fc_legacy_card_001', 3, 'new', 'review', 3.1, ?)""",
        (now,),
    )
    conn.execute(
        """INSERT INTO file_revisions(rev_id, item_id, rel_path, sha256, size_bytes, mime_type,
           encoding, snapshot_path, summary, diff_preview, created_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            "rev_20261115_093000_abcdef012345",
            "loc:Toán học/Giải tích 1.pdf",
            "Toán học/Giải tích 1.pdf",
            "a" * 64,
            204800,
            "application/pdf",
            "binary",
            "file_revisions/rev_20261115_093000_abcdef012345.bin",
            "Bản sao đầu tiên",
            "",
            now,
        ),
    )


def _seed_v9_extras(conn: sqlite3.Connection) -> None:
    now = "2026-12-01T10:00:00Z"
    conn.execute(
        """INSERT INTO sync_oplog(op_id, hlc_wall_ms, hlc_logical, device_id, entity_type, entity_id,
           merge_strategy, is_deleted, payload_json, schema_rev, created_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            "op_0123456789abcdef01234567",
            1796119200000,
            1,
            "dev-win-legacy-01",
            "note",
            "note_aabbccddeeff01",
            "lww_register",
            0,
            '{"title":"Tóm tắt Giới hạn dãy số"}',
            9,
            now,
        ),
    )
    conn.execute(
        """INSERT INTO sync_peer_watermarks(peer_id, last_hlc_wall_ms, last_hlc_logical, last_device_id, updated_at)
           VALUES (?, ?, ?, ?, ?)""",
        ("peer-lan-android-1", 1796119200000, 1, "dev-win-legacy-01", now),
    )
    conn.execute(
        """INSERT INTO mcp_audit_log(audit_id, ts_utc, method, target, args_sha256, policy, decision, ipi_flagged, detail)
           VALUES (1, ?, 'tools/call', 'kas_search', ?, 'read_only', 'allowed', 0, 'ok')""",
        (now, "b" * 64),
    )
    conn.execute(
        "INSERT INTO ai_conversations(conv_id, title, scope_json, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
        ("conv_0192a3b4c5d67000", "Hỏi đáp Giải tích", '{"branch":"Toán học"}', now, now),
    )
    conn.execute(
        """INSERT INTO ai_messages(msg_id, conv_id, role, content, citations_json, tool_calls_json, created_at)
           VALUES (1, 'conv_0192a3b4c5d67000', 'user', 'Giải thích định lý kẹp', '[]', '[]', ?)""",
        (now,),
    )
    conn.execute(
        """INSERT INTO sync_conflicts(conflict_id, peer_id, rel_path, doc_uid, local_sha256, remote_sha256,
           local_mtime, remote_mtime, remote_id, reason, status, resolution, backup_path, created_at, resolved_at)
           VALUES ('conf_001', 'peer-gdrive-1', 'Toán học/Giải tích 1.pdf', '0192a3b4c5d670008000112233445566',
                   'a1', 'b2', ?, ?, 'gd-file-01', 'both_modified', 'open', '', '', ?, '')""",
        (now, now, now),
    )
    conn.execute(
        """INSERT INTO sync_runs(run_id, peer_id, mode, execute, pushed, pulled, conflicts, pinned_synced,
           status, started_at, finished_at, summary_json)
           VALUES ('run_001', 'peer-gdrive-1', 'bisync', 1, 2, 1, 1, 1, 'ok', ?, ?, '{"ok":true}')""",
        (now, now),
    )


def _seed_orphans_and_extra_blobs(conn: sqlite3.Connection) -> None:
    now = "2026-12-05T12:00:00Z"
    # Orphan annotation + orphan note + orphan citation referencing a missing doc_uid (R-01 scenario!)
    # Migration MUST preserve all of these and flag them in ConflictReport — NEVER auto-delete!
    orphan_uid = "deadbeef000000000000000000000099"
    conn.execute(
        """INSERT INTO annotations(ann_id, doc_uid, item_id, locator, quote_text, note_md, color, created_at, updated_at)
           VALUES ('ann_orphan_01', ?, '', 'page:3', 'Trích đoạn mồ côi', 'Cần bảo toàn', 'pink', ?, ?)""",
        (orphan_uid, now, now),
    )
    conn.execute(
        """INSERT INTO notes(note_id, doc_uid, title, body_md, links_json, obsidian_rel_path,
           created_at, updated_at, note_type, aliases_json, tags_json, properties_json, folder_path, word_count, is_pinned, daily_date)
           VALUES ('note_orphan_01', ?, 'Ghi chú mồ côi', 'Không được phép xóa ghi chú này', '[]', '',
                   ?, ?, 'permanent', '[]', '[]', '{}', '', 7, 0, '')""",
        (orphan_uid, now, now),
    )
    conn.execute(
        """INSERT INTO doc_chunks(chunk_id, item_id, doc_uid, chunk_index, page_no, heading,
           text_content, text_ascii, locator, embed_model, vector_f32, updated_at)
           VALUES (2, 'loc:Toán học/Giải tích 1.pdf', '0192a3b4c5d670008000112233445566', 1, 13,
                   'Chương 2: Chuỗi số', 'Tiêu chuẩn hội tụ Cauchy và D-Alembert.',
                   'tieu chuan hoi tu cauchy va d-alembert.', 'page:13', 'local_vi_nfc:256', ?, ?)""",
        (_make_vector_blob(42, 256), now),
    )


def generate_golden_fsrs_vectors() -> None:
    VECTORS_DIR.mkdir(parents=True, exist_ok=True)
    sequences = [
        ("new_all_ratings_good_chain", [3, 3, 3, 3]),
        ("new_again_hard_good_easy", [1, 2, 3, 4]),
        ("new_easy_then_lapse_recovery", [4, 3, 1, 3, 2, 4]),
        ("new_hard_repeated_then_good", [2, 2, 3, 3]),
        ("same_day_and_delayed_mix", [3, 2, 4, 1, 1, 3]),
    ]
    day_offsets = [0.0, 1.0, 3.5, 7.0, 14.0, 0.25]

    out = {"scheduler_version": "fsrs_kas_legacy_v1", "cases": []}
    base_time = dt.datetime(2026, 1, 1, 9, 0, 0, tzinfo=dt.timezone.utc)

    for name, ratings in sequences:
        card = {
            "state": "new",
            "stability": 0.0,
            "difficulty": 5.0,
            "reps": 0,
            "lapses": 0,
            "last_review_at": "",
        }
        cur_time = base_time
        steps = []
        for idx, rating in enumerate(ratings):
            if idx > 0:
                cur_time = cur_time + dt.timedelta(days=day_offsets[idx % len(day_offsets)])
            result = fsrs_schedule(card, rating, now=cur_time)
            steps.append(
                {
                    "rating": rating,
                    "reviewed_at_utc": cur_time.isoformat().replace("+00:00", "Z"),
                    "expected": result,
                }
            )
            card = dict(result)
        out["cases"].append({"name": name, "steps": steps})

    target = VECTORS_DIR / "fsrs_legacy_v1_golden.json"
    target.write_text(json.dumps(out, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Generated golden FSRS vectors: {target} ({len(out['cases'])} sequences)")


def main() -> None:
    FIXTURES_DIR.mkdir(parents=True, exist_ok=True)

    # 1. Schema v5 fixture
    c5 = _create_base(FIXTURES_DIR / "kas_v5.db", 5)
    _seed_v5_data(c5)
    c5.commit()
    c5.close()

    # 2. Schema v8 fixture
    c8 = _create_base(FIXTURES_DIR / "kas_v8.db", 8)
    _seed_v5_data(c8)
    _seed_v8_extras(c8)
    c8.commit()
    c8.close()

    # 3. Schema v9 full fixture
    c9 = _create_base(FIXTURES_DIR / "kas_v9_full.db", 9)
    _seed_v5_data(c9)
    _seed_v8_extras(c9)
    _seed_v9_extras(c9)
    c9.commit()
    c9.close()

    # 4. Schema v9 fixture with orphan references & multiple vector_f32 BLOBs
    c9o = _create_base(FIXTURES_DIR / "kas_v9_orphans_and_blobs.db", 9)
    _seed_v5_data(c9o)
    _seed_v8_extras(c9o)
    _seed_v9_extras(c9o)
    _seed_orphans_and_extra_blobs(c9o)
    c9o.commit()
    c9o.close()

    generate_golden_fsrs_vectors()
    print("Generated SQLite fixtures: kas_v5.db, kas_v8.db, kas_v9_full.db, kas_v9_orphans_and_blobs.db")


if __name__ == "__main__":
    main()

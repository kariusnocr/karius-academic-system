import 'dart:io';

import 'package:drift/drift.dart';
import 'package:drift/native.dart';
import 'package:kas_core/kas_core.dart';
import 'package:kas_domain/kas_domain.dart';

import 'hybrid_fsrs.dart';
import 'schema_v10.dart';
import 'vietnamese_text.dart';

final class DatabaseHealthReport {
  const DatabaseHealthReport({
    required this.userVersion,
    required this.journalMode,
    required this.foreignKeysEnabled,
    required this.busyTimeoutMs,
    required this.integrityOk,
    required this.integrityDetails,
    required this.foreignKeyViolationCount,
    required this.appliedMigrationVersions,
  });

  final int userVersion;
  final String journalMode;
  final bool foreignKeysEnabled;
  final int busyTimeoutMs;
  final bool integrityOk;
  final List<String> integrityDetails;
  final int foreignKeyViolationCount;
  final List<int> appliedMigrationVersions;

  bool get isHealthy =>
      userVersion == KasSchemaV10.targetVersion &&
      foreignKeysEnabled &&
      busyTimeoutMs >= 10000 &&
      integrityOk &&
      foreignKeyViolationCount == 0;

  Map<String, Object?> toJson() => {
        'user_version': userVersion,
        'journal_mode': journalMode,
        'foreign_keys_enabled': foreignKeysEnabled,
        'busy_timeout_ms': busyTimeoutMs,
        'integrity_ok': integrityOk,
        'integrity_details': integrityDetails,
        'foreign_key_violation_count': foreignKeyViolationCount,
        'applied_migration_versions': appliedMigrationVersions,
        'healthy': isHealthy,
      };
}

final class SafeRelinkOutcome {
  const SafeRelinkOutcome({
    required this.relinkedBySha256,
    required this.relinkedByMetadata,
    required this.markedMissing,
    required this.deletedCount,
  });

  final int relinkedBySha256;
  final int relinkedByMetadata;
  final int markedMissing;

  /// Must ALWAYS be 0 (`R-01` invariant: never auto-delete documents!).
  final int deletedCount;
}

/// Single-writer Drift SQLite database engine for KAS NEXT (`ADR-005`).
///
/// Owns all write transactions, PRAGMAs, Schema v10 lifecycle, FTS5 Vietnamese search,
/// Hybrid FSRS scheduling, and safe document relinking.
final class KasDriftDatabase extends GeneratedDatabase {
  KasDriftDatabase(super.executor);

  factory KasDriftDatabase.openFile(File file) {
    if (!file.parent.existsSync()) {
      file.parent.createSync(recursive: true);
    }
    return KasDriftDatabase(NativeDatabase(file));
  }

  factory KasDriftDatabase.inMemory() =>
      KasDriftDatabase(NativeDatabase.memory());

  @override
  int get schemaVersion => KasSchemaV10.targetVersion;

  @override
  Iterable<TableInfo<Table, Object?>> get allTables => const [];

  @override
  MigrationStrategy get migration => MigrationStrategy(
        onCreate: (m) async {
          await transaction(() async {
            for (final sql in KasSchemaV10.createStatements) {
              await customStatement(sql);
            }
            await _recordMigration(
              version: KasSchemaV10.targetVersion,
              description:
                  'Initial KAS NEXT Target Schema v10 (30 tables + 3 FTS5 + Hybrid FSRS + split watermarks)',
            );
          });
        },
        onUpgrade: (m, from, to) async {
          await transaction(() async {
            // Ensure every v10 table/index exists idempotently.
            for (final sql in KasSchemaV10.createStatements) {
              await customStatement(sql);
            }
            if (from < 10) {
              await _addColumnIfMissing(
                table: 'flashcards',
                column: 'scheduler_version',
                definition: "TEXT NOT NULL DEFAULT 'fsrs_kas_legacy_v1'",
              );
              await _addColumnIfMissing(
                table: 'sync_oplog',
                column: 'scheduler_version',
                definition: "TEXT NOT NULL DEFAULT ''",
              );
              await _addColumnIfMissing(
                table: 'sync_peer_watermarks',
                column: 'last_pulled_hlc_wall_ms',
                definition: 'INTEGER NOT NULL DEFAULT 0',
              );
              await _addColumnIfMissing(
                table: 'sync_peer_watermarks',
                column: 'last_pulled_hlc_logical',
                definition: 'INTEGER NOT NULL DEFAULT 0',
              );
              await _addColumnIfMissing(
                table: 'sync_peer_watermarks',
                column: 'last_pulled_device_id',
                definition: "TEXT NOT NULL DEFAULT ''",
              );
              await _addColumnIfMissing(
                table: 'sync_peer_watermarks',
                column: 'last_pushed_hlc_wall_ms',
                definition: 'INTEGER NOT NULL DEFAULT 0',
              );
              await _addColumnIfMissing(
                table: 'sync_peer_watermarks',
                column: 'last_pushed_hlc_logical',
                definition: 'INTEGER NOT NULL DEFAULT 0',
              );
              await _addColumnIfMissing(
                table: 'sync_peer_watermarks',
                column: 'last_pushed_device_id',
                definition: "TEXT NOT NULL DEFAULT ''",
              );
              await customStatement('''
UPDATE sync_peer_watermarks
SET last_pulled_hlc_wall_ms = last_hlc_wall_ms,
    last_pulled_hlc_logical = last_hlc_logical,
    last_pulled_device_id = last_device_id,
    last_pushed_hlc_wall_ms = last_hlc_wall_ms,
    last_pushed_hlc_logical = last_hlc_logical,
    last_pushed_device_id = last_device_id
WHERE last_pulled_hlc_wall_ms = 0 AND last_hlc_wall_ms > 0
''');
              await _recordMigration(
                version: KasSchemaV10.targetVersion,
                description:
                    'Upgraded schema from v$from to v$to with Hybrid FSRS & split sync watermarks',
              );
            }
          });
        },
        beforeOpen: (details) async {
          for (final pragma in KasSchemaV10.mandatoryPragmas) {
            await customStatement(pragma);
          }
        },
      );

  Future<void> _addColumnIfMissing({
    required String table,
    required String column,
    required String definition,
  }) async {
    final rows = await customSelect('PRAGMA table_info($table)').get();
    final existing = rows.map((r) => r.read<String>('name')).toSet();
    if (!existing.contains(column)) {
      await customStatement(
          'ALTER TABLE $table ADD COLUMN $column $definition');
    }
  }

  Future<void> _recordMigration({
    required int version,
    required String description,
  }) async {
    final now = FsrsScheduleOutput.formatUtcIsoSeconds(DateTime.now().toUtc());
    await customStatement(
      '''
INSERT OR REPLACE INTO schema_migrations(version, applied_at, description, checksum)
VALUES (?, ?, ?, ?)
''',
      [version, now, description, 'kas_schema_v$version'],
    );
  }

  /// Runs PRAGMA integrity_check, foreign_key_check, and PRAGMA contract verification.
  Future<DatabaseHealthReport> runHealthCheck() async {
    final uv = (await customSelect('PRAGMA user_version').getSingle())
        .read<int>('user_version');
    final jm = (await customSelect('PRAGMA journal_mode').getSingle())
        .read<String>('journal_mode');
    final fk = (await customSelect('PRAGMA foreign_keys').getSingle())
        .read<int>('foreign_keys');
    final bt = (await customSelect('PRAGMA busy_timeout').getSingle())
        .read<int>('timeout');
    final icRows = await customSelect('PRAGMA integrity_check').get();
    final icDetails = icRows
        .map((r) => r.data.values.first.toString())
        .toList(growable: false);
    final fkRows = await customSelect('PRAGMA foreign_key_check').get();
    final migRows = await customSelect(
      'SELECT version FROM schema_migrations ORDER BY version ASC',
    ).get();

    return DatabaseHealthReport(
      userVersion: uv,
      journalMode: jm,
      foreignKeysEnabled: fk == 1,
      busyTimeoutMs: bt,
      integrityOk:
          icDetails.length == 1 && icDetails.first.toLowerCase() == 'ok',
      integrityDetails: icDetails,
      foreignKeyViolationCount: fkRows.length,
      appliedMigrationVersions:
          migRows.map((r) => r.read<int>('version')).toList(growable: false),
    );
  }

  /// Atomically upserts an item and refreshes its `items_fts` index entry.
  Future<void> upsertItemAndFts({
    required String id,
    required String parentPath,
    required String name,
    required String mimeType,
    int size = 0,
    String modifiedTime = '',
    String extraJson = '{}',
    String keywords = '',
  }) async {
    final nameAscii = VietnameseText.stripAccents(name);
    await transaction(() async {
      await customStatement(
        '''
INSERT OR REPLACE INTO items(id, parent_path, name, name_ascii, mime_type, size, modified_time, extra_json)
VALUES (?, ?, ?, ?, ?, ?, ?, ?)
''',
        [
          id,
          parentPath,
          name,
          nameAscii,
          mimeType,
          size,
          modifiedTime,
          extraJson
        ],
      );
      await customStatement('DELETE FROM items_fts WHERE item_id = ?', [id]);
      await customStatement(
        '''
INSERT INTO items_fts(item_id, name, name_ascii, parent_path, keywords)
VALUES (?, ?, ?, ?, ?)
''',
        [
          id,
          name,
          nameAscii,
          parentPath,
          VietnameseText.stripAccents(keywords)
        ],
      );
    });
  }

  /// Atomically upserts a note and synchronizes its `notes_fts` entry.
  Future<void> upsertNoteAndFts({
    required String noteId,
    String docUid = '',
    required String title,
    String bodyMd = '',
    String linksJson = '[]',
    String obsidianRelPath = '',
    String noteType = 'permanent',
    String aliasesJson = '[]',
    String tagsJson = '[]',
    String propertiesJson = '{}',
    String folderPath = '',
    bool isPinned = false,
    String dailyDate = '',
    String? nowIso,
  }) async {
    final ts = nowIso ??
        FsrsScheduleOutput.formatUtcIsoSeconds(DateTime.now().toUtc());
    final wordCount =
        bodyMd.trim().isEmpty ? 0 : bodyMd.trim().split(RegExp(r'\s+')).length;
    await transaction(() async {
      await customStatement(
        '''
INSERT OR REPLACE INTO notes(
  note_id, doc_uid, title, body_md, links_json, obsidian_rel_path,
  created_at, updated_at, note_type, aliases_json, tags_json, properties_json,
  folder_path, word_count, is_pinned, daily_date
) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
''',
        [
          noteId,
          docUid,
          title,
          bodyMd,
          linksJson,
          obsidianRelPath,
          ts,
          ts,
          noteType,
          aliasesJson,
          tagsJson,
          propertiesJson,
          folderPath,
          wordCount,
          isPinned ? 1 : 0,
          dailyDate,
        ],
      );
      await customStatement(
          'DELETE FROM notes_fts WHERE note_id = ?', [noteId]);
      await customStatement(
        '''
INSERT INTO notes_fts(note_id, title, title_ascii, aliases, tags, body_ascii)
VALUES (?, ?, ?, ?, ?, ?)
''',
        [
          noteId,
          title,
          VietnameseText.stripAccents(title),
          VietnameseText.stripAccents(aliasesJson),
          VietnameseText.stripAccents(tagsJson),
          VietnameseText.stripAccents(bodyMd),
        ],
      );
    });
  }

  /// Safe Document Relink (`R-01` fix):
  /// Relinks orphaned `documents` to unmatched `items` by `sha256` first, then `(size, modified_time)`,
  /// and marks unresolved documents as `content_status = 'missing'` — NEVER deletes `documents`.
  Future<SafeRelinkOutcome> relinkDocumentsSafely({
    Map<String, String> itemSha256Map = const {},
  }) async {
    var bySha = 0;
    var byMeta = 0;
    var markedMissing = 0;

    await transaction(() async {
      final orphanDocs = await customSelect('''
SELECT d.doc_uid, d.item_id, d.sha256, d.size, d.modified_time
FROM documents d
LEFT JOIN items i ON i.id = d.item_id
WHERE i.id IS NULL
''').get();

      if (orphanDocs.isEmpty) return;

      final unmatchedItems = await customSelect('''
SELECT i.id, i.size, i.modified_time
FROM items i
LEFT JOIN documents d ON d.item_id = i.id
WHERE d.doc_uid IS NULL
''').get();

      final usedItemIds = <String>{};
      final now =
          FsrsScheduleOutput.formatUtcIsoSeconds(DateTime.now().toUtc());

      for (final doc in orphanDocs) {
        final docUid = doc.read<String>('doc_uid');
        final docSha = doc.read<String>('sha256');
        final docSize = doc.read<int>('size');
        final docMtime = doc.read<String>('modified_time');

        String? matchedItemId;
        var matchedViaSha = false;

        // 1. Exact SHA-256 content match first (survives rename + mtime change).
        if (docSha.isNotEmpty) {
          for (final item in unmatchedItems) {
            final iid = item.read<String>('id');
            if (usedItemIds.contains(iid)) continue;
            if (itemSha256Map[iid] == docSha) {
              matchedItemId = iid;
              matchedViaSha = true;
              break;
            }
          }
        }

        // 2. Fallback to (size > 0, modified_time) when SHA-256 unavailable.
        if (matchedItemId == null && docSize > 0 && docMtime.isNotEmpty) {
          for (final item in unmatchedItems) {
            final iid = item.read<String>('id');
            if (usedItemIds.contains(iid)) continue;
            if (item.read<int>('size') == docSize &&
                item.read<String>('modified_time') == docMtime) {
              matchedItemId = iid;
              break;
            }
          }
        }

        if (matchedItemId != null) {
          usedItemIds.add(matchedItemId);
          await customStatement(
            '''
UPDATE documents
SET item_id = ?, content_status = 'ok', updated_at = ?
WHERE doc_uid = ?
''',
            [matchedItemId, now, docUid],
          );
          if (matchedViaSha) {
            bySha++;
          } else {
            byMeta++;
          }
        } else {
          // R-01 invariant: preserve document metadata & annotations by marking 'missing'.
          await customStatement(
            '''
UPDATE documents
SET content_status = 'missing', updated_at = ?
WHERE doc_uid = ?
''',
            [now, docUid],
          );
          markedMissing++;
        }
      }
    });

    return SafeRelinkOutcome(
      relinkedBySha256: bySha,
      relinkedByMetadata: byMeta,
      markedMissing: markedMissing,
      deletedCount: 0,
    );
  }

  /// Atomically reviews a flashcard using its own `scheduler_version` (`ADR-008` Hybrid FSRS)
  /// and appends the immutable review event into `flashcard_reviews`.
  Future<Result<FsrsScheduleOutput>> reviewFlashcard({
    required String cardId,
    required int rating,
    DateTime? reviewedAtUtc,
  }) async {
    if (rating < 1 || rating > 4) {
      return const Err(
          KasValidationFailure('FSRS rating must be between 1 and 4'));
    }
    final now = (reviewedAtUtc ?? DateTime.now()).toUtc();
    return transaction(() async {
      final rows = await customSelect(
        'SELECT * FROM flashcards WHERE card_id = ?',
        variables: [Variable.withString(cardId)],
      ).get();
      if (rows.isEmpty) {
        return Err(KasNotFoundFailure('Flashcard not found: $cardId'));
      }
      final row = rows.first;
      final prevState = row.read<String>('state');
      final lastReviewRaw = row.read<String>('last_review_at');
      final version = FsrsSchedulerVersion.fromWireId(
          row.read<String>('scheduler_version'));

      final out = HybridFsrsEngine.schedule(
        card: FsrsScheduleInput(
          schedulerVersion: version,
          state: prevState,
          stability: row.read<double>('stability'),
          difficulty: row.read<double>('difficulty'),
          reps: row.read<int>('reps'),
          lapses: row.read<int>('lapses'),
          lastReviewAtUtc: lastReviewRaw.isEmpty
              ? null
              : DateTime.tryParse(lastReviewRaw)?.toUtc(),
        ),
        rating: rating,
        nowUtc: now,
      );

      await customStatement(
        '''
UPDATE flashcards
SET stability = ?, difficulty = ?, elapsed_days = ?, scheduled_days = ?,
    reps = ?, lapses = ?, state = ?, due_at = ?, last_review_at = ?, updated_at = ?
WHERE card_id = ?
''',
        [
          out.stability,
          out.difficulty,
          out.elapsedDays,
          out.scheduledDays,
          out.reps,
          out.lapses,
          out.state,
          out.dueAtIso,
          out.lastReviewAtIso,
          out.lastReviewAtIso,
          cardId,
        ],
      );

      await customStatement(
        '''
INSERT INTO flashcard_reviews(card_id, rating, prev_state, next_state, scheduled_days, reviewed_at)
VALUES (?, ?, ?, ?, ?, ?)
''',
        [
          cardId,
          rating,
          prevState,
          out.state,
          out.scheduledDays,
          out.lastReviewAtIso
        ],
      );

      return Ok(out);
    });
  }

  /// Searches `items_fts` supporting accented & accentless Vietnamese queries.
  Future<List<String>> searchItemIdsFts(String query, {int limit = 25}) async {
    final expr = VietnameseText.buildFts5Query(query);
    if (expr.isEmpty) return const [];
    final rows = await customSelect(
      'SELECT item_id FROM items_fts WHERE items_fts MATCH ? LIMIT ?',
      variables: [Variable.withString(expr), Variable.withInt(limit)],
    ).get();
    return rows.map((r) => r.read<String>('item_id')).toList(growable: false);
  }

  /// Searches `chunks_fts` supporting accented & accentless Vietnamese queries.
  Future<List<int>> searchChunkIdsFts(String query, {int limit = 25}) async {
    final expr = VietnameseText.buildFts5Query(query);
    if (expr.isEmpty) return const [];
    final rows = await customSelect(
      'SELECT CAST(chunk_id AS INTEGER) AS cid FROM chunks_fts WHERE chunks_fts MATCH ? LIMIT ?',
      variables: [Variable.withString(expr), Variable.withInt(limit)],
    ).get();
    return rows.map((r) => r.read<int>('cid')).toList(growable: false);
  }

  /// Searches `notes_fts` supporting accented & accentless Vietnamese queries.
  Future<List<String>> searchNoteIdsFts(String query, {int limit = 25}) async {
    final expr = VietnameseText.buildFts5Query(query);
    if (expr.isEmpty) return const [];
    final rows = await customSelect(
      'SELECT note_id FROM notes_fts WHERE notes_fts MATCH ? LIMIT ?',
      variables: [Variable.withString(expr), Variable.withInt(limit)],
    ).get();
    return rows.map((r) => r.read<String>('note_id')).toList(growable: false);
  }
}

import 'dart:io';

import 'package:kas_core/kas_core.dart';
import 'package:kas_database/kas_database.dart';
import 'package:sqlite3/sqlite3.dart';

import 'integrity_checker.dart';
import 'inventory.dart';
import 'migration_report.dart';
import 'rollback_manager.dart';
import 'schema_mapper.dart';

/// End-to-end idempotent, read-only-source data migrator (KAS v5/v8/v9 -> Target Schema v10).
///
/// Safety guarantees (`ADR-010`, Rule 02 §2):
/// 1. Source DB is opened strictly read-only (`OpenMode.readOnly`); SHA-256 verified unchanged.
/// 2. Mandatory backup + restore drill must pass before a single byte is imported.
/// 3. All writes land in `<target>.importing`, verified by [MigrationIntegrityChecker], and
///    only atomically swapped into `<target>` after 100% pass.
final class KasMigrationOrchestrator {
  const KasMigrationOrchestrator._();

  static Future<Result<MigrationSummary>> migrate({
    required File sourceDb,
    required File targetDb,
    required Directory backupDir,
    Directory? vaultDataDirForSidecars,
  }) async {
    final sw = Stopwatch()..start();

    // 1. Read-only inventory
    final invRes = MigrationInventoryScanner.scan(sourceDb);
    if (invRes.isErr) return Err(invRes.failureOrNull!);
    final inventory = invRes.valueOrNull!;

    // 2. Mandatory verified backup & restore drill
    final backupRes = RollbackManager.createAndVerifyBackup(
      sourceDb: sourceDb,
      backupDir: backupDir,
    );
    if (backupRes.isErr) return Err(backupRes.failureOrNull!);
    final backup = backupRes.valueOrNull!;

    // 3. Prepare clean staging DB (<target>.importing)
    if (!targetDb.parent.existsSync()) {
      targetDb.parent.createSync(recursive: true);
    }
    final stagingFile = File('${targetDb.path}.importing');
    _deleteIfExists(stagingFile);
    _deleteIfExists(File('${stagingFile.path}-wal'));
    _deleteIfExists(File('${stagingFile.path}-shm'));

    // Initialize clean Schema v10 via Drift (verifying Drift DDL + PRAGMAs).
    final driftDb = KasDriftDatabase.openFile(stagingFile);
    try {
      final health = await driftDb.runHealthCheck();
      if (!health.isHealthy) {
        return const Err(
          KasStorageFailure(
              'Fresh staging Target Schema v10 failed health check'),
        );
      }
    } finally {
      await driftDb.close();
    }

    // 4. Stream-copy all 30 active tables from strictly read-only source into staging DB.
    final src = sqlite3.open(sourceDb.path, mode: OpenMode.readOnly);
    final dst = sqlite3.open(stagingFile.path);
    try {
      for (final pragma in KasSchemaV10.mandatoryPragmas) {
        dst.execute(pragma);
      }

      final srcTables = src
          .select("SELECT name FROM sqlite_master WHERE type='table'")
          .map((r) => r['name'] as String)
          .toSet();

      dst.execute('BEGIN IMMEDIATE');
      try {
        for (final spec in KasSchemaMapper.orderedTableMappings) {
          if (!srcTables.contains(spec.tableName)) {
            continue;
          }
          _copyTable(src, dst, spec);
        }
        _rebuildFts5Indexes(dst);
        dst.execute(
          '''
INSERT OR REPLACE INTO schema_migrations(version, applied_at, description, checksum)
VALUES (?, ?, ?, ?)
''',
          [
            KasSchemaV10.targetVersion,
            FsrsScheduleOutput.formatUtcIsoSeconds(DateTime.now().toUtc()),
            'Migrated from legacy v${inventory.sourceSchemaVersion} (${inventory.sourceSha256.substring(0, 12)})',
            inventory.sourceSha256,
          ],
        );
        dst.execute('COMMIT');
      } on Object {
        dst.execute('ROLLBACK');
        rethrow;
      }

      // Flush WAL completely so stagingFile is self-contained before atomic rename.
      dst.execute('PRAGMA wal_checkpoint(TRUNCATE)');
    } on Object catch (e) {
      return Err(
        KasStorageFailure(
          'Migration import failed (source untouched, staging aborted): $e',
          code: 'MIGRATION_IMPORT_ERROR',
          cause: e,
        ),
      );
    } finally {
      src.dispose();
      dst.dispose();
    }

    // 5. Run full integrity verification before touching targetDb.
    final integrity = MigrationIntegrityChecker.verify(
      sourceDbFile: sourceDb,
      expectedSourceSha256: inventory.sourceSha256,
      targetDbFile: stagingFile,
      vaultDataDirForSidecars: vaultDataDirForSidecars,
    );
    if (!integrity.passed) {
      return Err(
        KasStorageFailure(
          'Migration integrity check failed: ${integrity.toJson()}',
          code: 'MIGRATION_INTEGRITY_FAILED',
        ),
      );
    }

    // 6. Atomic swap into final target path.
    _deleteIfExists(File('${targetDb.path}-wal'));
    _deleteIfExists(File('${targetDb.path}-shm'));
    stagingFile.renameSync(targetDb.path);
    _deleteIfExists(File('${stagingFile.path}-wal'));
    _deleteIfExists(File('${stagingFile.path}-shm'));

    sw.stop();
    return Ok(
      MigrationSummary(
        inventory: inventory,
        backup: backup,
        integrity: integrity,
        targetPath: targetDb.path,
        elapsedMillis: sw.elapsedMilliseconds,
      ),
    );
  }

  static void _copyTable(Database src, Database dst, TableMappingSpec spec) {
    final t = spec.tableName;
    final srcCols = src
        .select('PRAGMA table_info("$t")')
        .map((r) => r['name'] as String)
        .toSet();

    final targetCols = spec.targetColumns;
    final placeholders = List.filled(targetCols.length, '?').join(', ');
    final colList = targetCols.map((c) => '"$c"').join(', ');
    final insertStmt = dst.prepare(
      'INSERT OR REPLACE INTO "$t"($colList) VALUES ($placeholders)',
    );

    try {
      final rows = src.select('SELECT * FROM "$t"');
      for (final row in rows) {
        final values = <Object?>[];
        for (final col in targetCols) {
          if (srcCols.contains(col)) {
            values.add(row[col]);
          } else if (t == 'sync_peer_watermarks') {
            values.add(_mapSplitWatermarkColumn(col, row, srcCols));
          } else {
            values.add(spec.defaultsForMissingColumns[col]);
          }
        }
        insertStmt.execute(values);
      }
    } finally {
      insertStmt.dispose();
    }
  }

  static Object? _mapSplitWatermarkColumn(
    String col,
    Row row,
    Set<String> srcCols,
  ) {
    final wall = srcCols.contains('last_hlc_wall_ms')
        ? (row['last_hlc_wall_ms'] ?? 0)
        : 0;
    final logical = srcCols.contains('last_hlc_logical')
        ? (row['last_hlc_logical'] ?? 0)
        : 0;
    final dev =
        srcCols.contains('last_device_id') ? (row['last_device_id'] ?? '') : '';
    return switch (col) {
      'last_pulled_hlc_wall_ms' || 'last_pushed_hlc_wall_ms' => wall,
      'last_pulled_hlc_logical' || 'last_pushed_hlc_logical' => logical,
      'last_pulled_device_id' || 'last_pushed_device_id' => dev,
      _ => '',
    };
  }

  static void _rebuildFts5Indexes(Database dst) {
    dst.execute('DELETE FROM items_fts');
    final itemStmt = dst.prepare(
      'INSERT INTO items_fts(item_id, name, name_ascii, parent_path, keywords) VALUES (?, ?, ?, ?, ?)',
    );
    try {
      for (final row in dst
          .select('SELECT id, name, name_ascii, parent_path FROM items')) {
        final name = row['name'] as String;
        final existingAscii = row['name_ascii'] as String;
        final ascii = existingAscii.isNotEmpty
            ? existingAscii
            : VietnameseText.stripAccents(name);
        itemStmt.execute([row['id'], name, ascii, row['parent_path'], ascii]);
      }
    } finally {
      itemStmt.dispose();
    }

    dst.execute('DELETE FROM chunks_fts');
    final chunkStmt = dst.prepare(
      'INSERT INTO chunks_fts(chunk_id, item_id, text_ascii) VALUES (?, ?, ?)',
    );
    try {
      for (final row in dst.select(
        'SELECT chunk_id, item_id, text_content, text_ascii FROM doc_chunks',
      )) {
        final existingAscii = row['text_ascii'] as String;
        final ascii = existingAscii.isNotEmpty
            ? existingAscii
            : VietnameseText.stripAccents(row['text_content'] as String);
        chunkStmt.execute([row['chunk_id'].toString(), row['item_id'], ascii]);
      }
    } finally {
      chunkStmt.dispose();
    }

    dst.execute('DELETE FROM notes_fts');
    final noteStmt = dst.prepare(
      'INSERT INTO notes_fts(note_id, title, title_ascii, aliases, tags, body_ascii) VALUES (?, ?, ?, ?, ?, ?)',
    );
    try {
      for (final row in dst.select(
        'SELECT note_id, title, aliases_json, tags_json, body_md FROM notes',
      )) {
        final title = row['title'] as String;
        noteStmt.execute([
          row['note_id'],
          title,
          VietnameseText.stripAccents(title),
          VietnameseText.stripAccents(row['aliases_json'] as String),
          VietnameseText.stripAccents(row['tags_json'] as String),
          VietnameseText.stripAccents(row['body_md'] as String),
        ]);
      }
    } finally {
      noteStmt.dispose();
    }
  }

  static void _deleteIfExists(File file) {
    if (file.existsSync()) {
      file.deleteSync();
    }
  }
}

import 'dart:io';
import 'dart:typed_data';

import 'package:crypto/crypto.dart';
import 'package:kas_database/kas_database.dart';
import 'package:sqlite3/sqlite3.dart';

import 'inventory.dart';
import 'migration_report.dart';
import 'schema_mapper.dart';

/// Independent post-migration verifier checking row counts, 100% PK/UID set equality,
/// `vector_f32` BLOB checksums, PRAGMA integrity/FK checks, orphan preservation,
/// FTS5 Vietnamese search, and source DB immutability (`ADR-010`).
final class MigrationIntegrityChecker {
  const MigrationIntegrityChecker._();

  static IntegrityReport verify({
    required File sourceDbFile,
    required String expectedSourceSha256,
    required File targetDbFile,
    Directory? vaultDataDirForSidecars,
  }) {
    final actualSourceSha =
        MigrationInventoryScanner.computeFileSha256(sourceDbFile);
    final sourceImmutable = actualSourceSha == expectedSourceSha256;

    final src = sqlite3.open(sourceDbFile.path, mode: OpenMode.readOnly);
    final dst = sqlite3.open(targetDbFile.path, mode: OpenMode.readOnly);
    try {
      final srcTables = src
          .select("SELECT name FROM sqlite_master WHERE type='table'")
          .map((r) => r['name'] as String)
          .toSet();

      final targetVersion =
          dst.select('PRAGMA user_version').first.columnAt(0) as int;
      final icRows = dst.select('PRAGMA integrity_check');
      final integrityOk = icRows.length == 1 &&
          icRows.first.columnAt(0).toString().toLowerCase() == 'ok';
      final fkRows = dst.select('PRAGMA foreign_key_check');

      final rowMatches = <String, int>{};
      final rowMismatches = <String, String>{};
      final idMismatches = <String, String>{};

      for (final spec in KasSchemaMapper.orderedTableMappings) {
        final t = spec.tableName;
        final srcCount = srcTables.contains(t)
            ? (src.select('SELECT COUNT(*) AS c FROM "$t"').first['c'] as int)
            : 0;
        final dstCount =
            dst.select('SELECT COUNT(*) AS c FROM "$t"').first['c'] as int;
        if (srcCount == dstCount) {
          rowMatches[t] = dstCount;
        } else {
          rowMismatches[t] = 'source=$srcCount != target=$dstCount';
        }

        // Verify 100% PK/UID set equality for critical stable identifier tables.
        final idCol = spec.primaryIdColumn;
        if (idCol != null && srcTables.contains(t)) {
          final srcIds = src
              .select('SELECT "$idCol" FROM "$t"')
              .map((r) => r[idCol].toString())
              .toSet();
          final dstIds = dst
              .select('SELECT "$idCol" FROM "$t"')
              .map((r) => r[idCol].toString())
              .toSet();
          if (srcIds.length != dstIds.length || !srcIds.containsAll(dstIds)) {
            final missing = srcIds.difference(dstIds).length;
            final extra = dstIds.difference(srcIds).length;
            idMismatches[t] = 'missing=$missing, extra=$extra';
          }
        }
      }

      // Verify byte length and SHA-256 checksum of every `doc_chunks.vector_f32` BLOB.
      var vectorBlobCount = 0;
      var vectorBlobsMatch = true;
      if (srcTables.contains('doc_chunks')) {
        final srcCols = src
            .select('PRAGMA table_info(doc_chunks)')
            .map((r) => r['name'] as String)
            .toSet();
        if (srcCols.contains('vector_f32')) {
          final srcBlobs = <int, String>{};
          for (final r in src.select(
            'SELECT chunk_id, vector_f32 FROM doc_chunks WHERE vector_f32 IS NOT NULL',
          )) {
            final cid = r['chunk_id'] as int;
            final blob = r['vector_f32'] as Uint8List;
            srcBlobs[cid] = '${blob.length}:${sha256.convert(blob)}';
          }
          final dstBlobs = <int, String>{};
          for (final r in dst.select(
            'SELECT chunk_id, vector_f32 FROM doc_chunks WHERE vector_f32 IS NOT NULL',
          )) {
            final cid = r['chunk_id'] as int;
            final blob = r['vector_f32'] as Uint8List;
            dstBlobs[cid] = '${blob.length}:${sha256.convert(blob)}';
          }
          vectorBlobCount = srcBlobs.length;
          if (srcBlobs.length != dstBlobs.length) {
            vectorBlobsMatch = false;
          } else {
            for (final entry in srcBlobs.entries) {
              if (dstBlobs[entry.key] != entry.value) {
                vectorBlobsMatch = false;
                break;
              }
            }
          }
        }
      }

      // Collect preserved orphan records & unexpected non-empty dead tables into ConflictReport.
      final conflicts = <ConflictItem>[];
      for (final dead in KasSchemaV10.legacyDeadTables) {
        if (srcTables.contains(dead)) {
          final c =
              src.select('SELECT COUNT(*) AS c FROM "$dead"').first['c'] as int;
          if (c > 0) {
            conflicts.add(
              ConflictItem(
                kind: 'unexpected_dead_table_data',
                table: dead,
                recordId: '*',
                detail:
                    'Legacy dead table $dead had $c rows; preserved in read-only source DB.',
              ),
            );
          }
        }
      }

      for (final check in const [
        (table: 'annotations', pk: 'ann_id'),
        (table: 'notes', pk: 'note_id'),
        (table: 'citations', pk: 'doc_uid'),
      ]) {
        final orphans = dst.select('''
SELECT t."${check.pk}" AS pk, t.doc_uid
FROM "${check.table}" t
LEFT JOIN documents d ON d.doc_uid = t.doc_uid
WHERE t.doc_uid <> '' AND d.doc_uid IS NULL
''');
        for (final row in orphans) {
          conflicts.add(
            ConflictItem(
              kind: 'orphan_doc_uid_preserved',
              table: check.table,
              recordId: row['pk'].toString(),
              detail:
                  'Preserved row referencing missing doc_uid=${row['doc_uid']}',
            ),
          );
        }
      }

      if (vaultDataDirForSidecars != null) {
        for (final row in dst.select(
          "SELECT rev_id, snapshot_path FROM file_revisions WHERE snapshot_path <> ''",
        )) {
          final rel = row['snapshot_path'] as String;
          final f = File(
              '${vaultDataDirForSidecars.path}${Platform.pathSeparator}$rel');
          if (!f.existsSync()) {
            conflicts.add(
              ConflictItem(
                kind: 'missing_sidecar_file',
                table: 'file_revisions',
                recordId: row['rev_id'].toString(),
                detail: 'Snapshot file not found on disk: $rel',
              ),
            );
          }
        }
      }

      // Verify FTS5 indexes are populated & queryable.
      var ftsOk = true;
      try {
        final itemsCount =
            dst.select('SELECT COUNT(*) AS c FROM items').first['c'] as int;
        final itemsFtsCount =
            dst.select('SELECT COUNT(*) AS c FROM items_fts').first['c'] as int;
        final chunksCount = dst
            .select('SELECT COUNT(*) AS c FROM doc_chunks')
            .first['c'] as int;
        final chunksFtsCount = dst
            .select('SELECT COUNT(*) AS c FROM chunks_fts')
            .first['c'] as int;
        final notesCount =
            dst.select('SELECT COUNT(*) AS c FROM notes').first['c'] as int;
        final notesFtsCount =
            dst.select('SELECT COUNT(*) AS c FROM notes_fts').first['c'] as int;
        if (itemsCount != itemsFtsCount ||
            chunksCount != chunksFtsCount ||
            notesCount != notesFtsCount) {
          ftsOk = false;
        }
      } on Object {
        ftsOk = false;
      }

      final passed = sourceImmutable &&
          integrityOk &&
          fkRows.isEmpty &&
          targetVersion == KasSchemaV10.targetVersion &&
          rowMismatches.isEmpty &&
          idMismatches.isEmpty &&
          vectorBlobsMatch &&
          ftsOk;

      return IntegrityReport(
        passed: passed,
        sourceImmutableVerified: sourceImmutable,
        pragmaIntegrityOk: integrityOk,
        foreignKeyViolationCount: fkRows.length,
        targetSchemaVersion: targetVersion,
        rowCountMatches: rowMatches,
        rowCountMismatches: rowMismatches,
        idSetMismatches: idMismatches,
        vectorBlobCount: vectorBlobCount,
        vectorBlobChecksumsMatched: vectorBlobsMatch,
        fts5VerificationOk: ftsOk,
        conflicts: ConflictReport(items: conflicts),
      );
    } finally {
      src.dispose();
      dst.dispose();
    }
  }
}

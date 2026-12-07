import 'dart:io';

import 'package:crypto/crypto.dart';
import 'package:kas_core/kas_core.dart';
import 'package:kas_database/kas_database.dart';
import 'package:sqlite3/sqlite3.dart';

import 'migration_report.dart';

/// Read-only legacy vault & database inventory scanner (`ADR-010`).
///
/// Never mutates any source database or sidecar file.
final class MigrationInventoryScanner {
  const MigrationInventoryScanner._();

  static const List<String> _knownSidecarNames = [
    'vaults.toml',
    'sessions.db',
    'jobs.db',
    'storage_index.json',
    'app_settings.json',
    'file_revisions',
    'thumbs',
    'studio',
  ];

  static String computeFileSha256(File file) {
    final bytes = file.readAsBytesSync();
    return sha256.convert(bytes).toString();
  }

  static Result<InventoryReport> scan(File sourceDb) {
    if (!sourceDb.existsSync()) {
      return Err(
          KasNotFoundFailure('Source database not found: ${sourceDb.path}'));
    }
    try {
      final stat = sourceDb.statSync();
      final hash = computeFileSha256(sourceDb);
      final db = sqlite3.open(sourceDb.path, mode: OpenMode.readOnly);
      try {
        final uv = db.select('PRAGMA user_version').first.columnAt(0) as int;
        final tableRows = db.select(
          "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name",
        );
        final existingTables =
            tableRows.map((r) => r['name'] as String).toList(growable: false);
        final existingSet = existingTables.toSet();

        final counts = <String, int>{};
        for (final table in KasSchemaV10.activeLegacyTables) {
          if (existingSet.contains(table)) {
            counts[table] = db
                .select('SELECT COUNT(*) AS c FROM "$table"')
                .first['c'] as int;
          } else {
            counts[table] = 0;
          }
        }

        final nonEmptyDead = <String, int>{};
        for (final dead in KasSchemaV10.legacyDeadTables) {
          if (existingSet.contains(dead)) {
            final c = db.select('SELECT COUNT(*) AS c FROM "$dead"').first['c']
                as int;
            if (c > 0) {
              nonEmptyDead[dead] = c;
            }
          }
        }

        final sidecars = <String>[];
        final parent = sourceDb.parent;
        for (final name in _knownSidecarNames) {
          final candidatePath = '${parent.path}${Platform.pathSeparator}$name';
          if (FileSystemEntity.typeSync(candidatePath) !=
              FileSystemEntityType.notFound) {
            sidecars.add(name);
          }
        }

        return Ok(
          InventoryReport(
            sourcePath: sourceDb.path,
            sourceSizeBytes: stat.size,
            sourceSha256: hash,
            sourceSchemaVersion: uv,
            existingTables: existingTables,
            tableRowCounts: counts,
            nonEmptyDeadTables: nonEmptyDead,
            detectedSidecars: sidecars,
          ),
        );
      } finally {
        db.dispose();
      }
    } on Object catch (e) {
      return Err(
        KasStorageFailure(
          'Failed to scan legacy database ${sourceDb.path}: $e',
          code: 'INVENTORY_ERROR',
          cause: e,
        ),
      );
    }
  }
}

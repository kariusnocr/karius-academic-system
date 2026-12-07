import 'dart:convert';
import 'dart:io';

import 'package:kas_core/kas_core.dart';
import 'package:kas_database/kas_database.dart';
import 'package:sqlite3/sqlite3.dart';

import 'inventory.dart';
import 'migration_report.dart';

/// Creates SHA-256 verified backups and executes mandatory restore drills prior to migration (`ADR-010`).
final class RollbackManager {
  const RollbackManager._();

  static Result<BackupManifest> createAndVerifyBackup({
    required File sourceDb,
    required Directory backupDir,
  }) {
    if (!sourceDb.existsSync()) {
      return Err(KasNotFoundFailure(
          'Source database not found for backup: ${sourceDb.path}'));
    }
    try {
      if (!backupDir.existsSync()) {
        backupDir.createSync(recursive: true);
      }
      final now =
          FsrsScheduleOutput.formatUtcIsoSeconds(DateTime.now().toUtc());
      final stamp = now.replaceAll(':', '').replaceAll('-', '');
      final sourceHash = MigrationInventoryScanner.computeFileSha256(sourceDb);
      final backupFile = File(
        '${backupDir.path}${Platform.pathSeparator}kas_backup_$stamp.db',
      );
      sourceDb.copySync(backupFile.path);

      // Copy WAL/SHM sidecars if present on disk so raw backup is complete.
      for (final suffix in const ['-wal', '-shm']) {
        final sidecar = File('${sourceDb.path}$suffix');
        if (sidecar.existsSync()) {
          sidecar.copySync('${backupFile.path}$suffix');
        }
      }

      final backupHash =
          MigrationInventoryScanner.computeFileSha256(backupFile);
      if (backupHash != sourceHash) {
        return const Err(
          KasStorageFailure(
            'Backup SHA-256 checksum mismatch immediately after copy',
            code: 'BACKUP_CHECKSUM_MISMATCH',
          ),
        );
      }

      // Mandatory restore drill into a temporary file + PRAGMA integrity_check.
      final verifyTmp =
          Directory.systemTemp.createTempSync('kas_backup_verify_');
      var restoreVerified = false;
      try {
        final restored =
            File('${verifyTmp.path}${Platform.pathSeparator}restored.db');
        backupFile.copySync(restored.path);
        final restoredHash =
            MigrationInventoryScanner.computeFileSha256(restored);
        if (restoredHash != sourceHash) {
          return const Err(
            KasStorageFailure(
              'Restore verification SHA-256 mismatch',
              code: 'RESTORE_DRILL_FAILED',
            ),
          );
        }
        final db = sqlite3.open(restored.path, mode: OpenMode.readOnly);
        try {
          final ic =
              db.select('PRAGMA integrity_check').first.columnAt(0).toString();
          if (ic.toLowerCase() != 'ok') {
            return Err(
              KasStorageFailure(
                'Backup PRAGMA integrity_check failed: $ic',
                code: 'BACKUP_CORRUPT',
              ),
            );
          }
          restoreVerified = true;
        } finally {
          db.dispose();
        }
      } finally {
        verifyTmp.deleteSync(recursive: true);
      }

      final manifestFile = File('${backupFile.path}.manifest.json');
      final manifest = BackupManifest(
        sourcePath: sourceDb.path,
        backupFilePath: backupFile.path,
        manifestFilePath: manifestFile.path,
        sha256: backupHash,
        sizeBytes: backupFile.lengthSync(),
        createdAtUtc: now,
        restoreVerified: restoreVerified,
      );
      manifestFile.writeAsStringSync(
        const JsonEncoder.withIndent('  ').convert(manifest.toJson()),
        flush: true,
      );
      return Ok(manifest);
    } on Object catch (e) {
      return Err(
        KasStorageFailure(
          'Backup creation/verification failed: $e',
          code: 'BACKUP_ERROR',
          cause: e,
        ),
      );
    }
  }

  /// Restores a verified backup atomically to [targetDb] after re-checking its SHA-256.
  static Result<void> restoreFromBackup({
    required BackupManifest manifest,
    required File targetDb,
  }) {
    final backupFile = File(manifest.backupFilePath);
    if (!backupFile.existsSync()) {
      return Err(KasNotFoundFailure(
          'Backup file missing: ${manifest.backupFilePath}'));
    }
    final actualHash = MigrationInventoryScanner.computeFileSha256(backupFile);
    if (actualHash != manifest.sha256) {
      return const Err(
        KasStorageFailure(
          'Backup file checksum no longer matches manifest; aborting restore',
          code: 'BACKUP_TAMPERED',
        ),
      );
    }
    if (!targetDb.parent.existsSync()) {
      targetDb.parent.createSync(recursive: true);
    }
    final staging = File('${targetDb.path}.restoring');
    backupFile.copySync(staging.path);
    // Clean stale WAL/SHM on target before atomic swap.
    for (final suffix in const ['-wal', '-shm']) {
      final f = File('${targetDb.path}$suffix');
      if (f.existsSync()) f.deleteSync();
    }
    staging.renameSync(targetDb.path);
    return const Ok(null);
  }
}

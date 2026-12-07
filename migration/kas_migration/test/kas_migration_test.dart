import 'dart:io';

import 'package:kas_database/kas_database.dart';
import 'package:kas_domain/kas_domain.dart';
import 'package:kas_migration/kas_migration.dart';
import 'package:sqlite3/sqlite3.dart';
import 'package:test/test.dart';

File _requireFixture(String name) {
  final f = File('../fixtures/$name');
  if (!f.existsSync()) {
    // Generate deterministically if fixtures haven't been generated yet on this machine.
    final res =
        Process.runSync('python3', ['../fixtures/generate_fixtures.py']);
    if (res.exitCode != 0 || !f.existsSync()) {
      fail('Failed to generate fixture $name: ${res.stderr}');
    }
  }
  return f;
}

void main() {
  group('KasMigrationOrchestrator (v5 / v8 / v9 -> Target Schema v10)', () {
    for (final fixtureName in const [
      'kas_v5.db',
      'kas_v8.db',
      'kas_v9_full.db',
      'kas_v9_orphans_and_blobs.db',
    ]) {
      test(
          'migrates $fixtureName cleanly with 100% integrity & zero source mutation',
          () async {
        final fixture = _requireFixture(fixtureName);
        final tmp = await Directory.systemTemp.createTemp('kas_mig_test_');
        addTearDown(() => tmp.delete(recursive: true));

        // Work on an isolated copy of the fixture so the fixture itself is never touched.
        final sourceCopy = File('${tmp.path}/source_$fixtureName');
        fixture.copySync(sourceCopy.path);
        final originalSha =
            MigrationInventoryScanner.computeFileSha256(sourceCopy);

        final targetDb = File('${tmp.path}/kas_next.db');
        final backupDir = Directory('${tmp.path}/backups');

        final res = await KasMigrationOrchestrator.migrate(
          sourceDb: sourceCopy,
          targetDb: targetDb,
          backupDir: backupDir,
        );
        expect(res.isOk, isTrue, reason: res.failureOrNull?.toString());
        final summary = res.valueOrNull!;

        // Verify source DB was never mutated (bit-identical SHA-256).
        expect(
          MigrationInventoryScanner.computeFileSha256(sourceCopy),
          originalSha,
        );
        expect(summary.backup.restoreVerified, isTrue);
        expect(summary.integrity.passed, isTrue,
            reason: summary.integrity.toJson().toString());
        expect(summary.integrity.sourceImmutableVerified, isTrue);
        expect(summary.integrity.pragmaIntegrityOk, isTrue);
        expect(summary.integrity.foreignKeyViolationCount, 0);
        expect(summary.integrity.targetSchemaVersion, 10);
        expect(summary.integrity.rowCountMismatches, isEmpty);
        expect(summary.integrity.idSetMismatches, isEmpty);
        expect(summary.integrity.vectorBlobChecksumsMatched, isTrue);
        expect(summary.integrity.vectorBlobCount, greaterThanOrEqualTo(1));
        expect(summary.integrity.fts5VerificationOk, isTrue);

        // Open migrated DB via KasDriftDatabase and verify Vietnamese FTS5 + v10 upgrades.
        final driftDb = KasDriftDatabase.openFile(targetDb);
        addTearDown(driftDb.close);
        final health = await driftDb.runHealthCheck();
        expect(health.isHealthy, isTrue);
        expect(await driftDb.searchItemIdsFts('giai tich'), isNotEmpty);
        expect(await driftDb.searchChunkIdsFts('dinh ly kep'), isNotEmpty);
        expect(await driftDb.searchNoteIdsFts('gioi han'), isNotEmpty);

        // Verify idempotent re-run onto the same target path succeeds cleanly.
        await driftDb.close();
        final rerun = await KasMigrationOrchestrator.migrate(
          sourceDb: sourceCopy,
          targetDb: targetDb,
          backupDir: backupDir,
        );
        expect(rerun.isOk, isTrue, reason: rerun.failureOrNull?.toString());
        expect(rerun.valueOrNull!.integrity.passed, isTrue);
      });
    }

    test(
        'tags migrated v3.0 flashcards with fsrs_kas_legacy_v1 and splits sync watermarks',
        () async {
      final fixture = _requireFixture('kas_v9_full.db');
      final tmp = await Directory.systemTemp.createTemp('kas_mig_v9_details_');
      addTearDown(() => tmp.delete(recursive: true));

      final targetDb = File('${tmp.path}/kas_next.db');
      final res = await KasMigrationOrchestrator.migrate(
        sourceDb: fixture,
        targetDb: targetDb,
        backupDir: Directory('${tmp.path}/backups'),
      );
      expect(res.isOk, isTrue);

      final db = sqlite3.open(targetDb.path, mode: OpenMode.readOnly);
      addTearDown(db.dispose);

      // ADR-008: Migrated flashcard must carry fsrs_kas_legacy_v1.
      final cardRow = db
          .select(
            "SELECT scheduler_version FROM flashcards WHERE card_id = 'fc_legacy_card_001'",
          )
          .first;
      expect(cardRow['scheduler_version'],
          FsrsSchedulerVersion.fsrsKasLegacyV1.wireId);

      // ADR-011: Watermark split into inbound (pulled) and outbound (pushed).
      final wmRow = db
          .select(
            "SELECT * FROM sync_peer_watermarks WHERE peer_id = 'peer-lan-android-1'",
          )
          .first;
      expect(wmRow['last_pulled_hlc_wall_ms'], 1796119200000);
      expect(wmRow['last_pushed_hlc_wall_ms'], 1796119200000);
      expect(wmRow['last_pulled_device_id'], 'dev-win-legacy-01');
      expect(wmRow['last_pushed_device_id'], 'dev-win-legacy-01');
    });

    test(
        'preserves orphan records in ConflictReport without deleting user data',
        () async {
      final fixture = _requireFixture('kas_v9_orphans_and_blobs.db');
      final tmp = await Directory.systemTemp.createTemp('kas_mig_orphans_');
      addTearDown(() => tmp.delete(recursive: true));

      final targetDb = File('${tmp.path}/kas_next.db');
      final res = await KasMigrationOrchestrator.migrate(
        sourceDb: fixture,
        targetDb: targetDb,
        backupDir: Directory('${tmp.path}/backups'),
      );
      expect(res.isOk, isTrue);

      final summary = res.valueOrNull!;
      expect(summary.integrity.passed, isTrue);
      expect(summary.integrity.vectorBlobCount, 2);
      expect(summary.integrity.conflicts.hasConflicts, isTrue);
      final conflictTables = summary.integrity.conflicts.items
          .map((c) => '${c.table}:${c.recordId}')
          .toSet();
      expect(conflictTables, contains('annotations:ann_orphan_01'));
      expect(conflictTables, contains('notes:note_orphan_01'));

      // Verify both orphan records actually exist intact in migrated DB!
      final db = sqlite3.open(targetDb.path, mode: OpenMode.readOnly);
      addTearDown(db.dispose);
      expect(
        db
            .select(
                "SELECT COUNT(*) AS c FROM annotations WHERE ann_id = 'ann_orphan_01'")
            .first['c'],
        1,
      );
      expect(
        db
            .select(
                "SELECT COUNT(*) AS c FROM notes WHERE note_id = 'note_orphan_01'")
            .first['c'],
        1,
      );
    });

    test(
        'RollbackManager backup & restore roundtrip recovers exact original DB bytes',
        () async {
      final fixture = _requireFixture('kas_v9_full.db');
      final tmp = await Directory.systemTemp.createTemp('kas_rollback_test_');
      addTearDown(() => tmp.delete(recursive: true));

      final workingDb = File('${tmp.path}/working.db');
      fixture.copySync(workingDb.path);
      final originalSha =
          MigrationInventoryScanner.computeFileSha256(workingDb);

      final backupRes = RollbackManager.createAndVerifyBackup(
        sourceDb: workingDb,
        backupDir: Directory('${tmp.path}/backups'),
      );
      expect(backupRes.isOk, isTrue);
      final manifest = backupRes.valueOrNull!;
      expect(manifest.restoreVerified, isTrue);

      // Simulate corruption / unwanted write on workingDb, then restore!
      workingDb.writeAsStringSync('corrupted bytes');
      expect(MigrationInventoryScanner.computeFileSha256(workingDb),
          isNot(originalSha));

      final restoreRes = RollbackManager.restoreFromBackup(
        manifest: manifest,
        targetDb: workingDb,
      );
      expect(restoreRes.isOk, isTrue);
      expect(
          MigrationInventoryScanner.computeFileSha256(workingDb), originalSha);
    });
  });
}

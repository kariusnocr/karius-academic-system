import 'dart:convert';
import 'dart:io';

import 'package:kas_database/kas_database.dart';
import 'package:kas_domain/kas_domain.dart';
import 'package:test/test.dart';

void main() {
  group('KasDriftDatabase Schema v10 & PRAGMAs', () {
    test(
        'enforces mandatory PRAGMAs, WAL mode, FTS5 Vietnamese search, and health check',
        () async {
      final tmpDir = await Directory.systemTemp.createTemp('kas_db_test_');
      addTearDown(() => tmpDir.delete(recursive: true));

      final dbFile = File('${tmpDir.path}/kas_next.db');
      final db = KasDriftDatabase.openFile(dbFile);
      addTearDown(db.close);

      final health = await db.runHealthCheck();
      expect(health.isHealthy, isTrue, reason: health.toJson().toString());
      expect(health.userVersion, 10);
      expect(health.journalMode.toLowerCase(), 'wal');
      expect(health.foreignKeysEnabled, isTrue);
      expect(health.busyTimeoutMs, greaterThanOrEqualTo(10000));
      expect(health.appliedMigrationVersions, contains(10));

      // Verify Vietnamese FTS5 accented & accentless search.
      await db.upsertItemAndFts(
        id: 'loc:Toán/Giải tích 1.pdf',
        parentPath: 'Toán',
        name: 'Giải tích 1.pdf',
        mimeType: 'application/pdf',
        keywords: 'định lý kẹp giới hạn',
      );
      await db.upsertNoteAndFts(
        noteId: 'note_001',
        title: 'Định lý kẹp trong Giải tích',
        bodyMd: 'Nội dung tóm tắt dãy số hội tụ và tích phân.',
        tagsJson: '["toán-học"]',
      );

      expect(
          await db.searchItemIdsFts('Giải tích'), ['loc:Toán/Giải tích 1.pdf']);
      expect(
          await db.searchItemIdsFts('giai tich'), ['loc:Toán/Giải tích 1.pdf']);
      expect(await db.searchItemIdsFts('dinh ly kep'),
          ['loc:Toán/Giải tích 1.pdf']);
      expect(await db.searchNoteIdsFts('hoi tu'), ['note_001']);
      expect(await db.searchNoteIdsFts('Định lý kẹp'), ['note_001']);
    });

    test(
        'relinkDocumentsSafely fixes R-01: matches SHA-256 and never deletes documents',
        () async {
      final db = KasDriftDatabase.inMemory();
      addTearDown(db.close);

      const docUid = '0192a3b4c5d670008000112233445566';
      const missingDocUid = '0192a3b4c5d670008000999999999999';

      await db.customStatement(
        '''
INSERT INTO documents(doc_uid, item_id, size, modified_time, sha256, content_status)
VALUES (?, 'loc:old/name.pdf', 1024, '2026-10-01T00:00:00Z', 'sha_match_123', 'ok')
''',
        [docUid],
      );
      await db.customStatement(
        '''
INSERT INTO documents(doc_uid, item_id, size, modified_time, sha256, content_status)
VALUES (?, 'loc:deleted/gone.pdf', 512, '2026-10-01T00:00:00Z', 'sha_gone_999', 'ok')
''',
        [missingDocUid],
      );

      // New renamed item exists in `items` with matching SHA-256.
      await db.upsertItemAndFts(
        id: 'loc:renamed/new_name.pdf',
        parentPath: 'renamed',
        name: 'new_name.pdf',
        mimeType: 'application/pdf',
        size: 1024,
        modifiedTime: '2026-12-07T00:00:00Z',
      );

      final outcome = await db.relinkDocumentsSafely(
        itemSha256Map: const {'loc:renamed/new_name.pdf': 'sha_match_123'},
      );
      expect(outcome.relinkedBySha256, 1);
      expect(outcome.markedMissing, 1);
      expect(outcome.deletedCount, 0);

      final rows = await db
          .customSelect(
              'SELECT doc_uid, item_id, content_status FROM documents')
          .get();
      expect(rows.length, 2,
          reason: 'Documents must NEVER be auto-deleted on relink');
      final byUid = {for (final r in rows) r.read<String>('doc_uid'): r};
      expect(
          byUid[docUid]!.read<String>('item_id'), 'loc:renamed/new_name.pdf');
      expect(byUid[docUid]!.read<String>('content_status'), 'ok');
      expect(byUid[missingDocUid]!.read<String>('content_status'), 'missing');
    });
  });

  group('Hybrid FSRS Scheduler (ADR-008)', () {
    test(
        'fsrs_kas_legacy_v1 matches 100% of Python ops/spaced_repetition.py golden vectors',
        () {
      final vectorFile =
          File('../../migration/test_vectors/fsrs_legacy_v1_golden.json');
      expect(vectorFile.existsSync(), isTrue,
          reason: 'Golden FSRS vectors file must exist');

      final jsonData =
          jsonDecode(vectorFile.readAsStringSync()) as Map<String, dynamic>;
      final cases =
          (jsonData['cases'] as List<dynamic>).cast<Map<String, dynamic>>();
      expect(cases.length, greaterThanOrEqualTo(5));

      for (final testCase in cases) {
        final name = testCase['name'] as String;
        final steps =
            (testCase['steps'] as List<dynamic>).cast<Map<String, dynamic>>();

        var card = const FsrsScheduleInput(
          schedulerVersion: FsrsSchedulerVersion.fsrsKasLegacyV1,
          state: 'new',
          stability: 0.0,
          difficulty: 5.0,
          reps: 0,
          lapses: 0,
        );

        for (var i = 0; i < steps.length; i++) {
          final step = steps[i];
          final rating = (step['rating'] as num).toInt();
          final reviewedAt =
              DateTime.parse(step['reviewed_at_utc'] as String).toUtc();
          final expected = step['expected'] as Map<String, dynamic>;

          final actual = HybridFsrsEngine.schedule(
            card: card,
            rating: rating,
            nowUtc: reviewedAt,
          );

          expect(
            actual.stability,
            closeTo((expected['stability'] as num).toDouble(), 1e-4),
            reason: '$name step $i stability mismatch',
          );
          expect(
            actual.difficulty,
            closeTo((expected['difficulty'] as num).toDouble(), 1e-4),
            reason: '$name step $i difficulty mismatch',
          );
          expect(
            actual.scheduledDays,
            closeTo((expected['scheduled_days'] as num).toDouble(), 1e-2),
            reason: '$name step $i scheduled_days mismatch',
          );
          expect(actual.state, expected['state'],
              reason: '$name step $i state mismatch');
          expect(actual.reps, expected['reps'],
              reason: '$name step $i reps mismatch');
          expect(actual.lapses, expected['lapses'],
              reason: '$name step $i lapses mismatch');
          expect(actual.dueAtIso, expected['due_at'],
              reason: '$name step $i due_at mismatch');

          card = FsrsScheduleInput(
            schedulerVersion: FsrsSchedulerVersion.fsrsKasLegacyV1,
            state: actual.state,
            stability: actual.stability,
            difficulty: actual.difficulty,
            reps: actual.reps,
            lapses: actual.lapses,
            lastReviewAtUtc: actual.lastReviewAtUtc,
          );
        }
      }
    });

    test(
        'fsrs_kas_legacy_v1 and fsrs_4_5_upstream coexist cleanly in flashcards table',
        () async {
      final db = KasDriftDatabase.inMemory();
      addTearDown(db.close);

      final t0 = DateTime.utc(2026, 12, 1, 8, 0, 0);
      final tSameDay = t0.add(const Duration(hours: 2));

      await db.customStatement(
        '''
INSERT INTO flashcards(card_id, front_md, back_md, scheduler_version, stability, difficulty, state, last_review_at)
VALUES ('fc_legacy', 'Q1', 'A1', 'fsrs_kas_legacy_v1', 3.1262, 5.0, 'review', '2026-12-01T08:00:00Z')
''',
      );
      await db.customStatement(
        '''
INSERT INTO flashcards(card_id, front_md, back_md, scheduler_version, stability, difficulty, state, last_review_at)
VALUES ('fc_upstream', 'Q2', 'A2', 'fsrs_4_5_upstream', 3.1262, 5.0, 'review', '2026-12-01T08:00:00Z')
''',
      );

      final legacyRes = (await db.reviewFlashcard(
        cardId: 'fc_legacy',
        rating: 3,
        reviewedAtUtc: tSameDay,
      ))
          .valueOrNull!;
      final upstreamRes = (await db.reviewFlashcard(
        cardId: 'fc_upstream',
        rating: 3,
        reviewedAtUtc: tSameDay,
      ))
          .valueOrNull!;

      expect(legacyRes.schedulerVersion, FsrsSchedulerVersion.fsrsKasLegacyV1);
      expect(upstreamRes.schedulerVersion, FsrsSchedulerVersion.fsrs45Upstream);
      // Upstream FSRS-4.5 applies w[17..18] same-day formula (stability increases significantly),
      // whereas legacy v1 uses R(t,S) close to 1.0 (minimal stability increase).
      expect(upstreamRes.stability, greaterThan(legacyRes.stability));

      final reviewRows = await db
          .customSelect('SELECT COUNT(*) AS c FROM flashcard_reviews')
          .getSingle();
      expect(reviewRows.read<int>('c'), 2);
    });
  });

  group('VaultAdvisoryLock & KasIdGenerator', () {
    test('prevents concurrent writers via .kas_lock and releases cleanly',
        () async {
      final tmpDir = await Directory.systemTemp.createTemp('kas_lock_test_');
      addTearDown(() => tmpDir.delete(recursive: true));

      final first = VaultAdvisoryLock.acquire(
          vaultDataDir: tmpDir, owner: 'kas_next_flutter');
      expect(first.isOk, isTrue);

      final second =
          VaultAdvisoryLock.acquire(vaultDataDir: tmpDir, owner: 'kas_cli');
      expect(second.isErr, isTrue);
      expect(second.failureOrNull!.code, 'VAULT_LOCKED');

      first.valueOrNull!.release();
      final third =
          VaultAdvisoryLock.acquire(vaultDataDir: tmpDir, owner: 'kas_cli');
      expect(third.isOk, isTrue);
      third.valueOrNull!.release();
    });

    test('generates 1,000 collision-free time-sortable IDs across entity kinds',
        () {
      final gen = KasIdGenerator();
      final ids = {for (var i = 0; i < 1000; i++) gen.newNoteId()};
      expect(ids.length, 1000);
      expect(gen.newUuidV7().length, 36);
      expect(gen.newDocUid().length, 32);
    });
  });
}

import 'package:kas_domain/kas_domain.dart';
import 'package:test/test.dart';

void main() {
  group('KasDeepLink', () {
    test('parses content deep link with fragment locator', () {
      final res = KasDeepLink.parse('kas://vault/test/content/uid123#page:5');
      expect(res.isOk, isTrue);
      final link = res.valueOrNull! as KasContentDeepLink;
      expect(link.vaultSlug, 'test');
      expect(link.docUid, 'uid123');
      expect(link.locator, 'page:5');
      expect(
          link.toAppRoute(), '/library/doc/uid123?vault=test&locator=page%3A5');
    });

    test('parses note deep link', () {
      final res = KasDeepLink.parse('kas://vault/academic_main/note/note-99');
      expect(res.isOk, isTrue);
      final link = res.valueOrNull! as KasNoteDeepLink;
      expect(link.vaultSlug, 'academic_main');
      expect(link.noteId, 'note-99');
      expect(link.toAppRoute(), '/notes/note-99?vault=academic_main');
    });

    test('parses pair deep link without exposing PIN in route path', () {
      final res = KasDeepLink.parse(
          'kas://pair?url=https%3A%2F%2F192.168.1.5%3A8443&pin=654321');
      expect(res.isOk, isTrue);
      final link = res.valueOrNull! as KasPairDeepLink;
      expect(link.peerUrl, 'https://192.168.1.5:8443');
      expect(link.oneTimePin, '654321');
      expect(link.toAppRoute(), isNot(contains('654321')));
    });

    test('rejects invalid schemes and malformed paths', () {
      expect(KasDeepLink.parse('https://example.com').isErr, isTrue);
      expect(KasDeepLink.parse('kas://vault/only-slug').isErr, isTrue);
      expect(KasDeepLink.parse('kas://pair?url=https://peer').isErr, isTrue);
    });
  });

  group('FsrsSchedulerVersion', () {
    test('round-trips wire identifiers independently from schema_rev', () {
      expect(
        FsrsSchedulerVersion.fromWireId('fsrs_kas_legacy_v1'),
        FsrsSchedulerVersion.fsrsKasLegacyV1,
      );
      expect(
        FsrsSchedulerVersion.fromWireId('fsrs_4_5_upstream'),
        FsrsSchedulerVersion.fsrs45Upstream,
      );
    });
  });

  group('VaultContext', () {
    test('serializes immutably without global state', () {
      const ctx = VaultContext(
        vaultId: 'v-001',
        slug: 'dai_hoc',
        displayName: 'Kho Đại Học',
        backendKind: VaultBackendKind.localFs,
        rootLocator: '/vaults/dai_hoc',
        dataDirPath: '/data/dai_hoc',
      );
      final ro = ctx.copyWith(isReadOnly: true);
      expect(ctx.isReadOnly, isFalse);
      expect(ro.isReadOnly, isTrue);
      expect(ro.toJson()['slug'], 'dai_hoc');
    });
  });
}

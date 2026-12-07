import 'package:kas_brain/kas_brain.dart';
import 'package:kas_database/kas_database.dart';
import 'package:kas_domain/kas_domain.dart';
import 'package:test/test.dart';

void main() {
  group('BrainMarkdownParser', () {
    test(
        'parses frontmatter, Obsidian wikilinks, typed semantic links, tags, and flashcards',
        () {
      const md = '''---
type: literature
aliases: [Giới hạn dãy số, Squeeze Theorem]
tags: [toán-học/giải-tích]
course: MI1111
---

# Định lý kẹp

Nội dung liên kết tới [[Tích phân Riemann#Định nghĩa|Tích phân]] và ![[Sơ đồ kẹp]].
- supports:: [[Hội tụ dãy số]]
- phan_bien:: [[Phản ví dụ phân kỳ]]

#ôn-thi/giữa-kỳ #ff00aa

Q: Khi nào áp dụng định lý kẹp?
A: Khi dãy bị kẹp giữa hai dãy có cùng giới hạn L.

- Định lý Bolzano-Weierstrass :: Mọi dãy bị chặn đều có dãy con hội tụ.
- Một dãy ==đơn điệu và bị chặn== thì luôn hội tụ.
- Tích phân {{c1::Riemann::tên nhà toán học}} xác định trên đoạn đóng.
''';

      final parsed = BrainMarkdownParser.parse(md);
      expect(parsed.noteType, 'literature');
      expect(
          parsed.aliases, containsAll(['Giới hạn dãy số', 'Squeeze Theorem']));
      expect(
          parsed.tags, containsAll(['toán-học/giải-tích', 'ôn-thi/giữa-kỳ']));
      expect(parsed.tags, isNot(contains('ff00aa')));
      expect(parsed.properties['course'], 'MI1111');

      final relByTarget = {for (final l in parsed.links) l.target: l.relation};
      expect(relByTarget['Tích phân Riemann'], 'wikilink');
      expect(relByTarget['Sơ đồ kẹp'], 'embed');
      expect(relByTarget['Hội tụ dãy số'], 'supports');
      expect(relByTarget['Phản ví dụ phân kỳ'], 'contradicts');

      final cards = BrainMarkdownParser.extractFlashcards(
        noteTitle: 'Định lý kẹp',
        rawMarkdown: md,
      );
      expect(cards.length, 4);
      expect(cards.where((c) => c.cardType == 'qa').length, 2);
      expect(cards.where((c) => c.cardType == 'cloze').length, 2);
    });
  });

  group('KnowledgeGraphEngine (Drift SQLite v10)', () {
    test(
        'maintains backlinks, resolves ghost links, refactors on rename, computes PageRank & BFS, and syncs FSRS-4.5 cards',
        () async {
      final db = KasDriftDatabase.inMemory();
      addTearDown(db.close);
      final engine = KnowledgeGraphEngine(db);

      // Note A links to Note B BEFORE Note B exists (creates ghost link), plus Ghost C.
      final a = (await engine.saveNote(
        title: 'Giải tích 1',
        bodyMd: 'Xem [[Định lý kẹp]] và [[Chủ đề chưa viết]].\n'
            'Định lý kẹp :: Công cụ tìm giới hạn.',
        syncFlashcards: true,
      ))
          .valueOrNull!;

      // Creating Note B automatically resolves ghost link from Note A!
      final b = (await engine.saveNote(
        title: 'Định lý kẹp',
        bodyMd: 'extends:: [[Giới hạn dãy số]]',
      ))
          .valueOrNull!;

      final c = (await engine.saveNote(
        title: 'Giới hạn dãy số',
        bodyMd: 'Khái niệm trung tâm của Giải tích.',
      ))
          .valueOrNull!;

      final orphan = (await engine.saveNote(
        title: 'Ghi chú cô lập',
        bodyMd: 'Không nối đi đâu cả.',
      ))
          .valueOrNull!;

      final backlinksB = await engine.getBacklinks(b.noteId);
      expect(backlinksB.length, 1);
      expect(backlinksB.single.sourceNoteId, a.noteId);

      // Shortest path A -> B -> C
      final path = await engine.shortestPath(a.noteId, c.noteId);
      expect(path, [a.noteId, b.noteId, c.noteId]);

      // Graph analytics: PageRank, orphans, ghost topics
      final analytics = await engine.analyzeGraph();
      expect(analytics.totalNotes, 4);
      expect(analytics.orphanNoteIds, [orphan.noteId]);
      expect(analytics.ghostTopics.single.topic, 'Chủ đề chưa viết');
      expect(analytics.pageRankTopHubs.first.noteId, c.noteId);

      // Rename Note B and verify automatic wikilink refactoring inside Note A!
      final refactored = (await engine.renameNoteAndRefactorLinks(
        noteId: b.noteId,
        newTitle: 'Định lý Hai Cảnh sát',
      ))
          .valueOrNull!;
      expect(refactored, 1);
      final updatedA = (await engine.getNote(a.noteId)).valueOrNull!;
      expect(updatedA.bodyMd, contains('[[Định lý Hai Cảnh sát]]'));

      // Daily Note creation is idempotent
      final d1 = (await engine.openOrCreateDailyNote(DateTime.utc(2026, 12, 7)))
          .valueOrNull!;
      final d2 = (await engine.openOrCreateDailyNote(DateTime.utc(2026, 12, 7)))
          .valueOrNull!;
      expect(d1.noteId, d2.noteId);
      expect(d1.dailyDate, '2026-12-07');

      // Verify synced flashcard defaults to official upstream FSRS-4.5 (ADR-008)
      final cards = await db
          .customSelect('SELECT card_id, scheduler_version FROM flashcards')
          .get();
      expect(cards.length, 1);
      expect(cards.single.read<String>('scheduler_version'),
          FsrsSchedulerVersion.fsrs45Upstream.wireId);
    });
  });
}

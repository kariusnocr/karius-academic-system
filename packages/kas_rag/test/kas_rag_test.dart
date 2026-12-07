import 'package:kas_database/kas_database.dart';
import 'package:kas_rag/kas_rag.dart';
import 'package:test/test.dart';

void main() {
  group('kas_rag — Hybrid RAG, Vietnamese NFC Reranking & Centroids (M7)', () {
    late KasDriftDatabase db;
    late HybridRagEngine rag;

    setUp(() async {
      db = KasDriftDatabase.inMemory();
      await db.customSelect('SELECT 1').get();
      rag = HybridRagEngine(db: db, scanPageSize: 2);

      // Seed 3 academic documents across 2 branches.
      final now = DateTime.now().toUtc().toIso8601String();
      final docs = [
        (
          uid: 'doc_giai_tich',
          itemId: 'item_gt',
          parent: '01_TOAN/GiaiTich',
          name: 'GiaiTich1.pdf',
          text: '''
# Chương 1: Giới hạn dãy số

Định lý kẹp (Squeeze Theorem) phát biểu rằng nếu hai dãy số hội tụ về cùng một giới hạn L và dãy ở giữa bị kẹp bởi hai dãy đó thì dãy ở giữa cũng hội tụ về L.

# Chương 2: Hàm số liên tục

Hàm số liên tục trên đoạn đóng [a, b] đạt giá trị lớn nhất và giá trị nhỏ nhất theo định lý Weierstrass.
''',
        ),
        (
          uid: 'doc_giai_tich_2',
          itemId: 'item_gt2',
          parent: '01_TOAN/GiaiTich',
          name: 'BaiTapGioiHan.pdf',
          text: '''
# Bài tập Giải tích

Áp dụng định lý kẹp để chứng minh giới hạn của dãy số chứa sin(n)/n hội tụ về 0 khi n tiến ra vô cực.
''',
        ),
        (
          uid: 'doc_linux',
          itemId: 'item_os',
          parent: '02_CNTT/HeDieuHanh',
          name: 'LinuxKernel.pdf',
          text: '''
# Bộ lập lịch tiến trình Linux

Hệ điều hành Linux sử dụng bộ lập lịch CFS (Completely Fair Scheduler) dựa trên cây đỏ-đen (Red-Black Tree) để phân bổ CPU công bằng giữa các tiến trình.
''',
        ),
      ];

      for (final d in docs) {
        await db.customStatement(
          'INSERT INTO items(id, parent_path, name, name_ascii, mime_type, size, modified_time) VALUES (?, ?, ?, ?, ?, ?, ?)',
          [
            d.itemId,
            d.parent,
            d.name,
            VietnameseText.stripAccents(d.name),
            'application/pdf',
            1024,
            now,
          ],
        );
        await db.customStatement(
          'INSERT INTO documents(doc_uid, item_id, size, modified_time, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)',
          [d.uid, d.itemId, 1024, now, now, now],
        );
        final res = await rag.upsertDocumentText(
          docUid: d.uid,
          itemId: d.itemId,
          text: d.text,
        );
        expect(res.isOk, isTrue);
        expect(res.valueOrNull!.chunkCount, greaterThan(0));
      }
    });

    tearDown(() async {
      await db.close();
    });

    test(
        'Hybrid search retrieves Vietnamese accented and accentless queries via RRF k=60',
        () async {
      final accRes = await rag.searchHybrid(query: 'Định lý kẹp giới hạn');
      expect(accRes.isOk, isTrue);
      final accHits = accRes.valueOrNull!;
      expect(accHits, isNotEmpty);
      expect(
        accHits.first.docUid,
        anyOf(equals('doc_giai_tich'), equals('doc_giai_tich_2')),
      );
      expect(accHits.first.ftsRank, isNotNull);
      expect(accHits.first.vectorRank, isNotNull);

      // Accentless Vietnamese query must still retrieve via FTS5 text_ascii leg.
      final asciiRes =
          await rag.searchHybrid(query: 'bo lap lich tien trinh linux');
      expect(asciiRes.isOk, isTrue);
      final asciiHits = asciiRes.valueOrNull!;
      expect(asciiHits, isNotEmpty);
      expect(asciiHits.first.docUid, equals('doc_linux'));
    });

    test(
        'Hybrid search enforces branchPrefix and docUids scope filters strictly',
        () async {
      final scopedBranch = await rag.searchHybrid(
        query: 'định lý kẹp',
        branchPrefix: '02_CNTT',
      );
      expect(scopedBranch.isOk, isTrue);
      for (final hit in scopedBranch.valueOrNull!) {
        expect(hit.docUid, equals('doc_linux'));
      }

      final scopedDoc = await rag.searchHybrid(
        query: 'định lý kẹp',
        docUids: const ['doc_giai_tich_2'],
      );
      expect(scopedDoc.isOk, isTrue);
      expect(scopedDoc.valueOrNull, isNotEmpty);
      expect(
        scopedDoc.valueOrNull!.every((h) => h.docUid == 'doc_giai_tich_2'),
        isTrue,
      );
    });

    test(
        'findRelatedDocuments uses precomputed document_centroids without loading raw text',
        () async {
      final rel = await rag.findRelatedDocuments(docUid: 'doc_giai_tich');
      expect(rel.isOk, isTrue);
      final hits = rel.valueOrNull!;
      expect(hits, isNotEmpty);
      expect(hits.first.docUid, equals('doc_giai_tich_2'));
      expect(hits.first.similarity, greaterThan(0.2));
    });

    test(
        '100 repeated upsert/delete cycles leave ZERO orphan rows in doc_chunks, chunks_fts, and document_centroids',
        () async {
      for (var i = 0; i < 100; i++) {
        final res = await rag.upsertDocumentText(
          docUid: 'doc_giai_tich',
          itemId: 'item_gt',
          text:
              '# Phiên bản $i\n\nNội dung giải tích vòng lặp cập nhật lần thứ $i về định lý kẹp.',
        );
        expect(res.isOk, isTrue);
      }

      final chunkRows = await db
          .customSelect(
            "SELECT COUNT(*) AS c FROM doc_chunks WHERE doc_uid = 'doc_giai_tich'",
          )
          .getSingle();
      final ftsRows = await db
          .customSelect(
            "SELECT COUNT(*) AS c FROM chunks_fts WHERE item_id = 'item_gt'",
          )
          .getSingle();
      final centroidRows = await db
          .customSelect(
            "SELECT COUNT(*) AS c FROM document_centroids WHERE doc_uid = 'doc_giai_tich'",
          )
          .getSingle();

      expect(chunkRows.read<int>('c'), equals(1));
      expect(ftsRows.read<int>('c'), equals(1));
      expect(centroidRows.read<int>('c'), equals(1));

      await rag.deleteDocumentChunks(
          docUid: 'doc_giai_tich', itemId: 'item_gt');

      final afterChunks = await db
          .customSelect(
            "SELECT COUNT(*) AS c FROM doc_chunks WHERE doc_uid = 'doc_giai_tich'",
          )
          .getSingle();
      final afterFts = await db
          .customSelect(
            "SELECT COUNT(*) AS c FROM chunks_fts WHERE item_id = 'item_gt'",
          )
          .getSingle();
      final afterCentroids = await db
          .customSelect(
            "SELECT COUNT(*) AS c FROM document_centroids WHERE doc_uid = 'doc_giai_tich'",
          )
          .getSingle();

      expect(afterChunks.read<int>('c'), equals(0));
      expect(afterFts.read<int>('c'), equals(0));
      expect(afterCentroids.read<int>('c'), equals(0));
    });
  });
}

import 'dart:io';

import 'package:kas_academic/kas_academic.dart';
import 'package:kas_database/kas_database.dart';
import 'package:kas_vault/kas_vault.dart';
import 'package:test/test.dart';

void main() {
  test(
      'AcademicVaultIndexer indexes files, preserves doc_uid across rename via SHA-256, and marks missing without deleting',
      () async {
    final vaultDir = await Directory.systemTemp.createTemp('kas_acad_vault_');
    addTearDown(() => vaultDir.delete(recursive: true));

    final adapter = LocalFsStorageAdapter(vaultDir);
    await adapter.writeStream(
      'Toán/Giải tích 1.pdf',
      Stream.value('Nội dung Giải tích 1 - duy nhất'.codeUnits),
    );
    await adapter.writeStream(
      'Vật lý/Cơ học.pdf',
      Stream.value('Nội dung Cơ học'.codeUnits),
    );

    final db = KasDriftDatabase.inMemory();
    addTearDown(db.close);
    final indexer = AcademicVaultIndexer(db: db, adapter: adapter);
    final lib = AcademicLibraryService(db);

    final first = (await indexer.indexVault()).valueOrNull!;
    expect(first.filesIndexed, 2);
    expect(first.newDocumentsCreated, 2);

    final docsBefore = await lib.listDocuments();
    final gtDoc = docsBefore.firstWhere((d) => d.name == 'Giải tích 1.pdf');
    final originalUid = gtDoc.docUid;

    // Attach annotation, tag, collection, and BibTeX citation to gtDoc.
    await lib.addAnnotation(
      docUid: originalUid,
      locator: 'page:12',
      quoteText: 'Định lý kẹp',
      noteMd: 'Cần nhớ',
    );
    await lib.attachTagToDocument(docUid: originalUid, tagName: 'toán-học');
    final colId = await lib.createCollection(name: 'Ôn thi Cuối kỳ');
    await lib.addDocumentToCollection(colId: colId, docUid: originalUid);
    await lib.upsertCitation(
      docUid: originalUid,
      citeKey: 'nguyen2024giaitich',
      title: 'Giáo trình Giải tích 1',
      authors: const ['Nguyễn Văn A'],
      year: 2024,
    );

    // Rename Giải tích 1.pdf AND quarantine Cơ học.pdf, then re-index!
    await adapter.move(
        'Toán/Giải tích 1.pdf', 'Toán/2024_GiaiTich_1_Renamed.pdf');
    await adapter.quarantine('Vật lý/Cơ học.pdf');

    final second = (await indexer.indexVault()).valueOrNull!;
    expect(second.relinkedBySha256, 1);
    expect(second.markedMissing, 1);
    expect(second.newDocumentsCreated, 0);

    // Verify original doc_uid, annotations, tags, collections, and BibTeX all survived intact!
    final filtered =
        await lib.listDocuments(tagName: 'toán-học', collectionId: colId);
    expect(filtered.single.docUid, originalUid);
    expect(filtered.single.name, '2024_GiaiTich_1_Renamed.pdf');
    expect((await lib.listAnnotations(originalUid)).length, 1);
    expect(await lib.exportBibtex(docUids: [originalUid]),
        contains('@article{nguyen2024giaitich'));

    final metrics = await lib.computeDashboardMetrics();
    expect(metrics.documentCount, 2);
    expect(metrics.missingDocumentCount, 1);
    expect(metrics.annotationCount, 1);
    expect(metrics.tagCount, 1);
    expect(metrics.collectionCount, 1);
  });

  test(
      'AcademicNamingV8 and SmartRulesEvaluator format archival names and classify files',
      () {
    final name = AcademicNamingV8.formatFileName(
      year: 2026,
      author: 'Nguyễn Văn A',
      title: 'Giải tích: Chương 1/2?',
      tag: 'MI1111',
      extension: '.PDF',
      asciiSlug: true,
    );
    expect(name, '2026_nguyen_van_a_giai_tich_chuong_1_2_mi1111.pdf');

    final rules = [
      const SmartRule(
        ruleId: 'r_math_pdf',
        name: 'Tài liệu Giải tích PDF',
        extensionEquals: 'pdf',
        nameContains: 'giai tich',
        assignTags: ['toán-học', 'giải-tích'],
        suggestFolder: 'Toán học/Giải tích',
      ),
    ];
    final match = SmartRulesEvaluator.evaluate(
      rules: rules,
      relPath: 'Inbox/Giải tích 1.pdf',
      fileName: 'Giải tích 1.pdf',
      sizeBytes: 50000,
    );
    expect(match.matchedRuleIds, ['r_math_pdf']);
    expect(match.tagsToAssign, ['giải-tích', 'toán-học']);
    expect(match.suggestedFolder, 'Toán học/Giải tích');
  });
}

import 'dart:convert';
import 'dart:io';

import 'package:kas_database/kas_database.dart';
import 'package:kas_ffi/kas_ffi.dart';
import 'package:kas_file_studio/kas_file_studio.dart';
import 'package:kas_vault/kas_vault.dart';
import 'package:test/test.dart';

void main() {
  test(
      'FileStudioService edits with Rust Myers diff, creates verified snapshots, undoes, prunes, and searches with ReDoS-safe linear regex',
      () async {
    final tmp = await Directory.systemTemp.createTemp('kas_studio_test_');
    addTearDown(() => tmp.delete(recursive: true));

    final vaultDir = Directory('${tmp.path}/vault')..createSync();
    final dataDir = Directory('${tmp.path}/data')..createSync();
    final adapter = LocalFsStorageAdapter(vaultDir);
    final db = KasDriftDatabase.inMemory();
    addTearDown(db.close);

    final engine = KasFileEngineFactory.create();
    final studio = FileStudioService(
      db: db,
      adapter: adapter,
      fileEngine: engine,
      vaultDataDir: dataDir,
    );

    // Seed v1 file
    await adapter.writeStream(
        'notes/ch1.md', Stream.value(utf8.encode('Line 1\nLine 2\n')));

    // Edit v1 -> v2 (saves snapshot of v1 + Myers diff preview)
    final rev1 = (await studio.saveTextWithRevision(
      relPath: 'notes/ch1.md',
      newContent: 'Line 1\nLine 2 edited\nĐịnh lý kẹp\n',
      summary: 'Cập nhật chương 1',
    ))
        .valueOrNull!;
    expect(rev1.diffPreview, contains('+2 -1 =1'));

    // Edit v2 -> v3
    final rev2 = (await studio.saveTextWithRevision(
      relPath: 'notes/ch1.md',
      newContent: 'Line 1\nLine 2 edited\nĐịnh lý kẹp\nLine 4\n',
      summary: 'Bổ sung dòng 4',
    ))
        .valueOrNull!;
    expect(rev2.revId, isNot(rev1.revId));

    // Bounded text preview reads current v3 content
    final preview = (await studio.readTextBounded('notes/ch1.md')).valueOrNull!;
    expect(preview.text, contains('Line 4'));
    expect(preview.truncated, isFalse);

    // Undo last batch reverts v3 -> v2 automatically!
    final undoneBatch = (await studio.undoLastBatch()).valueOrNull!;
    expect(undoneBatch, startsWith('edit_'));
    final afterUndo =
        (await studio.readTextBounded('notes/ch1.md')).valueOrNull!;
    expect(afterUndo.text, isNot(contains('Line 4')));
    expect(afterUndo.text, contains('Định lý kẹp'));

    // Linear regex search finds Vietnamese match without ReDoS risk
    final hits = (await studio.searchVaultRegex(
            pattern: 'định lý', caseInsensitive: true))
        .valueOrNull!;
    expect(hits.length, 1);
    expect(hits.single.relPath, 'notes/ch1.md');
    expect(hits.single.report.totalMatches, 1);

    // Prune older revisions keeping only 1 latest snapshot
    final pruned = await studio.pruneRevisions('notes/ch1.md', keepLatest: 1);
    expect(pruned, 1);
    expect((await studio.listRevisions('notes/ch1.md')).length, 1);
  });
}

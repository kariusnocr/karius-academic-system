import 'package:crypto/crypto.dart';
import 'package:drift/drift.dart';
import 'package:kas_core/kas_core.dart';
import 'package:kas_database/kas_database.dart';
import 'package:kas_domain/kas_domain.dart';
import 'package:kas_vault/kas_vault.dart';

final class VaultIndexReport {
  const VaultIndexReport({
    required this.foldersIndexed,
    required this.filesIndexed,
    required this.newDocumentsCreated,
    required this.relinkedBySha256,
    required this.relinkedByMetadata,
    required this.markedMissing,
    required this.elapsedMillis,
  });

  final int foldersIndexed;
  final int filesIndexed;
  final int newDocumentsCreated;
  final int relinkedBySha256;
  final int relinkedByMetadata;
  final int markedMissing;
  final int elapsedMillis;

  Map<String, Object?> toJson() => {
        'folders_indexed': foldersIndexed,
        'files_indexed': filesIndexed,
        'new_documents_created': newDocumentsCreated,
        'relinked_by_sha256': relinkedBySha256,
        'relinked_by_metadata': relinkedByMetadata,
        'marked_missing': markedMissing,
        'elapsed_ms': elapsedMillis,
      };
}

/// Scans any [StorageAdapter] (LocalFS, Android SAF, Google Drive) into [KasDriftDatabase],
/// preserving stable 32-hex `doc_uid`s and running [KasDriftDatabase.relinkDocumentsSafely] (`R-01` fix).
final class AcademicVaultIndexer {
  AcademicVaultIndexer({
    required KasDriftDatabase db,
    required StorageAdapter adapter,
    KasIdGenerator? idGenerator,
  })  : _db = db,
        _adapter = adapter,
        _ids = idGenerator ?? KasIdGenerator();

  final KasDriftDatabase _db;
  final StorageAdapter _adapter;
  final KasIdGenerator _ids;

  Future<Result<VaultIndexReport>> indexVault({
    bool computeSha256 = true,
    KasCancellationToken? cancelToken,
  }) async {
    final sw = Stopwatch()..start();
    final listRes =
        await _adapter.list(recursive: true, cancelToken: cancelToken);
    if (listRes.isErr) return Err(listRes.failureOrNull!);
    final entries = listRes.valueOrNull!;

    final nowIso =
        FsrsScheduleOutput.formatUtcIsoSeconds(DateTime.now().toUtc());
    var foldersCount = 0;
    var filesCount = 0;
    var newDocs = 0;

    final fileShaMap = <String, String>{};
    if (computeSha256) {
      for (final e in entries) {
        if (cancelToken?.isCancelled ?? false) {
          return const Err(KasCancelledFailure());
        }
        if (e.isFolder) continue;
        if (e.contentHash != null && e.contentHash!.length == 64) {
          fileShaMap[e.id] = e.contentHash!;
        } else {
          final hash = await _streamSha256(e.relPath);
          if (hash != null) {
            fileShaMap[e.id] = hash;
          }
        }
      }
    }

    await _db.transaction(() async {
      await _db.customStatement('DELETE FROM folders');
      await _db.customStatement('DELETE FROM items');
      await _db.customStatement('DELETE FROM items_fts');

      for (final e in entries) {
        final parentPath = StoragePathNormalizer.parentOf(e.relPath);
        final modIso = e.modifiedAtUtc == null
            ? ''
            : FsrsScheduleOutput.formatUtcIsoSeconds(e.modifiedAtUtc!);
        if (e.isFolder) {
          foldersCount++;
          final depth = e.relPath.split('/').length;
          await _db.customStatement(
            '''
INSERT OR REPLACE INTO folders(path, id, depth, parent_path, name, modified_time)
VALUES (?, ?, ?, ?, ?, ?)
''',
            [e.relPath, e.id, depth, parentPath, e.name, modIso],
          );
        } else {
          filesCount++;
          await _db.upsertItemAndFts(
            id: e.id,
            parentPath: parentPath,
            name: e.name,
            mimeType: e.mimeType,
            size: e.sizeBytes,
            modifiedTime: modIso,
            keywords: '$parentPath ${e.name}',
          );
        }
      }
    });

    // Run R-01 safe relink BEFORE creating new doc_uids so renamed files keep their original doc_uid!
    final relink = await _db.relinkDocumentsSafely(itemSha256Map: fileShaMap);

    await _db.transaction(() async {
      for (final e in entries) {
        if (e.isFolder) continue;
        final existing = await _db.customSelect(
          'SELECT doc_uid FROM documents WHERE item_id = ?',
          variables: [Variable.withString(e.id)],
        ).get();
        final sha = fileShaMap[e.id] ?? '';
        final modIso = e.modifiedAtUtc == null
            ? ''
            : FsrsScheduleOutput.formatUtcIsoSeconds(e.modifiedAtUtc!);
        if (existing.isEmpty) {
          newDocs++;
          await _db.customStatement(
            '''
INSERT INTO documents(
  doc_uid, item_id, size, modified_time, sha256, content_status,
  created_at, updated_at
) VALUES (?, ?, ?, ?, ?, 'ok', ?, ?)
''',
            [_ids.newDocUid(), e.id, e.sizeBytes, modIso, sha, nowIso, nowIso],
          );
        } else {
          await _db.customStatement(
            '''
UPDATE documents
SET size = ?, modified_time = ?, sha256 = CASE WHEN ? <> '' THEN ? ELSE sha256 END,
    content_status = 'ok', updated_at = ?
WHERE item_id = ?
''',
            [e.sizeBytes, modIso, sha, sha, nowIso, e.id],
          );
        }
      }
    });

    sw.stop();
    return Ok(
      VaultIndexReport(
        foldersIndexed: foldersCount,
        filesIndexed: filesCount,
        newDocumentsCreated: newDocs,
        relinkedBySha256: relink.relinkedBySha256,
        relinkedByMetadata: relink.relinkedByMetadata,
        markedMissing: relink.markedMissing,
        elapsedMillis: sw.elapsedMilliseconds,
      ),
    );
  }

  Future<String?> _streamSha256(String relPath) async {
    try {
      Digest? captured;
      final outSink = _SingleDigestSink((d) => captured = d);
      final byteSink = sha256.startChunkedConversion(outSink);
      await for (final chunk in _adapter.openRead(relPath)) {
        byteSink.add(chunk);
      }
      byteSink.close();
      return captured?.toString();
    } on Object {
      return null;
    }
  }
}

final class _SingleDigestSink implements Sink<Digest> {
  _SingleDigestSink(this._onDigest);
  final void Function(Digest) _onDigest;

  @override
  void add(Digest data) => _onDigest(data);

  @override
  void close() {}
}

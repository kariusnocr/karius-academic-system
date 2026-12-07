import 'dart:convert';
import 'dart:io';

import 'package:crypto/crypto.dart';
import 'package:drift/drift.dart';
import 'package:kas_core/kas_core.dart';
import 'package:kas_database/kas_database.dart';
import 'package:kas_domain/kas_domain.dart';
import 'package:kas_vault/kas_vault.dart';

final class FileRevisionRecord {
  const FileRevisionRecord({
    required this.revId,
    required this.itemId,
    required this.relPath,
    required this.sha256Hex,
    required this.sizeBytes,
    required this.mimeType,
    required this.snapshotPath,
    required this.summary,
    required this.diffPreview,
    required this.createdAt,
  });

  final String revId;
  final String itemId;
  final String relPath;
  final String sha256Hex;
  final int sizeBytes;
  final String mimeType;
  final String snapshotPath;
  final String summary;
  final String diffPreview;
  final String createdAt;

  Map<String, Object?> toJson() => {
        'rev_id': revId,
        'item_id': itemId,
        'rel_path': relPath,
        'sha256': sha256Hex,
        'size_bytes': sizeBytes,
        'mime_type': mimeType,
        'snapshot_path': snapshotPath,
        'summary': summary,
        'diff_preview': diffPreview,
        'created_at': createdAt,
      };
}

final class TextPreviewResult {
  const TextPreviewResult({
    required this.relPath,
    required this.text,
    required this.totalBytesRead,
    required this.truncated,
  });

  final String relPath;
  final String text;
  final int totalBytesRead;
  final bool truncated;
}

final class VaultRegexSearchHit {
  const VaultRegexSearchHit({
    required this.relPath,
    required this.report,
  });

  final String relPath;
  final RegexSearchReport report;
}

/// Streaming File Studio engine backed by [StorageAdapter], [KasDriftDatabase], and [FileEnginePort] (Rust FFI).
///
/// Fixes legacy `file_studio.py` issues:
/// - Bounded preview reads (prevents OOM on large files)
/// - Rust FFI Myers diff & linear-time ReDoS-safe regex
/// - Verified SHA-256 snapshot revisions + non-destructive restore + retention pruning
/// - Collision-free UUIDv7 Undo Journal batches (`R-13`)
final class FileStudioService {
  FileStudioService({
    required KasDriftDatabase db,
    required StorageAdapter adapter,
    required FileEnginePort fileEngine,
    required Directory vaultDataDir,
    KasIdGenerator? idGenerator,
  })  : _db = db,
        _adapter = adapter,
        _fileEngine = fileEngine,
        _vaultDataDir = vaultDataDir,
        _ids = idGenerator ?? KasIdGenerator();

  final KasDriftDatabase _db;
  final StorageAdapter _adapter;
  final FileEnginePort _fileEngine;
  final Directory _vaultDataDir;
  final KasIdGenerator _ids;

  Directory get revisionsDir =>
      Directory('${_vaultDataDir.path}${Platform.pathSeparator}file_revisions');

  /// Reads UTF-8 text safely with a hard byte budget [maxBytes] (default 2 MiB) to prevent OOM.
  Future<Result<TextPreviewResult>> readTextBounded(
    String relPath, {
    int maxBytes = 2 * 1024 * 1024,
  }) async {
    final normRes = StoragePathNormalizer.normalize(relPath);
    if (normRes.isErr) return Err(normRes.failureOrNull!);
    final norm = normRes.valueOrNull!;

    final buffer = <int>[];
    var truncated = false;
    try {
      await for (final chunk in _adapter.openRead(norm)) {
        if (buffer.length + chunk.length > maxBytes) {
          final remaining = maxBytes - buffer.length;
          if (remaining > 0) {
            buffer.addAll(chunk.sublist(0, remaining));
          }
          truncated = true;
          break;
        }
        buffer.addAll(chunk);
      }
      final text = utf8.decode(buffer, allowMalformed: true);
      return Ok(
        TextPreviewResult(
          relPath: norm,
          text: text,
          totalBytesRead: buffer.length,
          truncated: truncated,
        ),
      );
    } on KasFailure catch (f) {
      return Err(f);
    } on Object catch (e) {
      return Err(KasStorageFailure('Failed to preview "$norm": $e', cause: e));
    }
  }

  /// Atomically edits a text file, capturing a SHA-256 snapshot of the previous version in
  /// `file_revisions`, computing a Myers diff preview via Rust FFI, and logging an Undo batch.
  Future<Result<FileRevisionRecord>> saveTextWithRevision({
    required String relPath,
    required String newContent,
    String summary = 'File Studio edit',
    String mimeType = 'text/plain',
  }) async {
    final normRes = StoragePathNormalizer.normalize(relPath);
    if (normRes.isErr) return Err(normRes.failureOrNull!);
    final norm = normRes.valueOrNull!;

    // Capture previous version (if file already exists) for snapshot + diff preview.
    var oldText = '';
    List<int> oldBytes = const [];
    final existingStat = await _adapter.stat(norm);
    if (existingStat.isOk) {
      final chunks = await _adapter.openRead(norm).toList();
      oldBytes = chunks.expand((c) => c).toList();
      oldText = utf8.decode(oldBytes, allowMalformed: true);
    }

    // Compute diff preview via Rust FFI (or Dart fallback).
    var diffSummary = '';
    final diffRes = await _fileEngine.diffTexts(
      oldText: oldText,
      newText: newContent,
      maxOutputLines: 200,
    );
    if (diffRes.isOk) {
      final d = diffRes.valueOrNull!;
      diffSummary =
          '+${d.insertions} -${d.deletions} =${d.unchanged} (${d.engineName})';
    }

    // Persist snapshot of the previous bytes (or initial bytes if new file).
    if (!revisionsDir.existsSync()) {
      revisionsDir.createSync(recursive: true);
    }
    final newBytes = utf8.encode(newContent);
    final snapshotBytes = oldBytes.isNotEmpty ? oldBytes : newBytes;
    final snapSha = sha256.convert(snapshotBytes).toString();
    final revId = 'rev_${_ids.newHex32()}';
    final snapRel = 'file_revisions/$revId.snap';
    final snapFile =
        File('${revisionsDir.path}${Platform.pathSeparator}$revId.snap');
    await snapFile.writeAsBytes(snapshotBytes, flush: true);

    // Write new content atomically via StorageAdapter.
    final writeRes = await _adapter.writeStream(
      norm,
      Stream.value(newBytes),
      mimeType: mimeType,
      overwrite: true,
    );
    if (writeRes.isErr) return Err(writeRes.failureOrNull!);
    final entry = writeRes.valueOrNull!;

    final nowIso =
        FsrsScheduleOutput.formatUtcIsoSeconds(DateTime.now().toUtc());
    final batchId = _ids.newUndoBatchId('edit');

    await _db.transaction(() async {
      await _db.customStatement(
        '''
INSERT INTO file_revisions(
  rev_id, item_id, rel_path, sha256, size_bytes, mime_type,
  encoding, snapshot_path, summary, diff_preview, created_at
) VALUES (?, ?, ?, ?, ?, ?, 'utf-8', ?, ?, ?, ?)
''',
        [
          revId,
          entry.id,
          norm,
          snapSha,
          snapshotBytes.length,
          mimeType,
          snapRel,
          summary,
          diffSummary,
          nowIso,
        ],
      );

      await _db.customStatement(
        '''
INSERT INTO undo_batches(batch_id, kind, description, created_at, undone_at, action_count)
VALUES (?, 'edit', ?, ?, '', 1)
''',
        [batchId, '$summary: $norm', nowIso],
      );
      await _db.customStatement(
        '''
INSERT INTO undo_actions(batch_id, op, item_id, old_name, new_name, path, extra_json)
VALUES (?, 'edit', ?, ?, ?, ?, ?)
''',
        [
          batchId,
          entry.id,
          norm,
          norm,
          norm,
          jsonEncode(
              {'rev_id': revId, 'snapshot_path': snapRel, 'sha256': snapSha}),
        ],
      );
    });

    return Ok(
      FileRevisionRecord(
        revId: revId,
        itemId: entry.id,
        relPath: norm,
        sha256Hex: snapSha,
        sizeBytes: snapshotBytes.length,
        mimeType: mimeType,
        snapshotPath: snapRel,
        summary: summary,
        diffPreview: diffSummary,
        createdAt: nowIso,
      ),
    );
  }

  /// Lists revisions for [relPath] newest first.
  Future<List<FileRevisionRecord>> listRevisions(String relPath,
      {int limit = 50}) async {
    final normRes = StoragePathNormalizer.normalize(relPath);
    if (normRes.isErr) return const [];
    final rows = await _db.customSelect(
      'SELECT * FROM file_revisions WHERE rel_path = ? ORDER BY created_at DESC, rowid DESC LIMIT ?',
      variables: [
        Variable.withString(normRes.valueOrNull!),
        Variable.withInt(limit)
      ],
    ).get();
    return rows.map(_hydrateRevision).toList(growable: false);
  }

  /// Restores a verified SHA-256 snapshot revision back to its vault path non-destructively.
  Future<Result<VaultEntry>> restoreRevision(String revId) async {
    final rows = await _db.customSelect(
      'SELECT * FROM file_revisions WHERE rev_id = ?',
      variables: [Variable.withString(revId)],
    ).get();
    if (rows.isEmpty) {
      return Err(KasNotFoundFailure('Revision not found: $revId'));
    }
    final rev = _hydrateRevision(rows.first);
    final snapFile = File(
      '${_vaultDataDir.path}${Platform.pathSeparator}${rev.snapshotPath.replaceAll('/', Platform.pathSeparator)}',
    );
    if (!snapFile.existsSync()) {
      return Err(KasNotFoundFailure(
          'Snapshot file missing on disk: ${rev.snapshotPath}'));
    }

    final bytes = await snapFile.readAsBytes();
    final actualSha = sha256.convert(bytes).toString();
    if (actualSha != rev.sha256Hex) {
      return const Err(
        KasStorageFailure(
          'Snapshot SHA-256 verification failed; aborting revision restore',
          code: 'SNAPSHOT_CHECKSUM_MISMATCH',
        ),
      );
    }

    return _adapter.writeStream(
      rev.relPath,
      Stream.value(bytes),
      mimeType: rev.mimeType,
      overwrite: true,
    );
  }

  /// Undoes the most recent un-undone Undo Journal batch (supports `edit` snapshot rollback & `move`/`rename`).
  Future<Result<String>> undoLastBatch() async {
    final batches = await _db
        .customSelect(
          "SELECT batch_id, kind FROM undo_batches WHERE undone_at = '' ORDER BY created_at DESC, rowid DESC LIMIT 1",
        )
        .get();
    if (batches.isEmpty) {
      return const Err(KasNotFoundFailure('No undoable batch available'));
    }
    final batchId = batches.first.read<String>('batch_id');
    final actions = await _db.customSelect(
      'SELECT * FROM undo_actions WHERE batch_id = ? ORDER BY seq DESC',
      variables: [Variable.withString(batchId)],
    ).get();

    for (final act in actions) {
      final op = act.read<String>('op');
      final extra =
          jsonDecode(act.read<String>('extra_json')) as Map<String, dynamic>;
      if (op == 'edit') {
        final revId = extra['rev_id'] as String?;
        if (revId != null) {
          final res = await restoreRevision(revId);
          if (res.isErr) return Err(res.failureOrNull!);
        }
      } else if (op == 'rename' || op == 'move') {
        final oldPath = act.read<String>('old_name');
        final newPath = act.read<String>('new_name');
        final moveRes = await _adapter.move(newPath, oldPath, overwrite: true);
        if (moveRes.isErr) return Err(moveRes.failureOrNull!);
      }
    }

    final nowIso =
        FsrsScheduleOutput.formatUtcIsoSeconds(DateTime.now().toUtc());
    await _db.customStatement(
      'UPDATE undo_batches SET undone_at = ? WHERE batch_id = ?',
      [nowIso, batchId],
    );
    return Ok(batchId);
  }

  /// Prunes older snapshots for [relPath], keeping the [keepLatest] most recent snapshots.
  Future<int> pruneRevisions(String relPath, {int keepLatest = 20}) async {
    final all = await listRevisions(relPath, limit: 10000);
    if (all.length <= keepLatest) return 0;
    final toDrop = all.sublist(keepLatest);
    var deleted = 0;
    for (final rev in toDrop) {
      await _db.customStatement(
          'DELETE FROM file_revisions WHERE rev_id = ?', [rev.revId]);
      final snapFile = File(
        '${_vaultDataDir.path}${Platform.pathSeparator}${rev.snapshotPath.replaceAll('/', Platform.pathSeparator)}',
      );
      if (snapFile.existsSync()) {
        await snapFile.delete();
      }
      deleted++;
    }
    return deleted;
  }

  /// Linear-time ReDoS-safe regex search across text files in the vault via Rust FFI.
  Future<Result<List<VaultRegexSearchHit>>> searchVaultRegex({
    required String pattern,
    bool caseInsensitive = false,
    Set<String> allowedExtensions = const {
      'md',
      'txt',
      'json',
      'yaml',
      'yml',
      'csv',
      'xml',
      'dart',
      'py'
    },
    int maxFileBytes = 1024 * 1024,
  }) async {
    final listRes = await _adapter.list(recursive: true);
    if (listRes.isErr) return Err(listRes.failureOrNull!);

    final hits = <VaultRegexSearchHit>[];
    for (final entry in listRes.valueOrNull!) {
      if (entry.isFolder || entry.sizeBytes > maxFileBytes) continue;
      final dot = entry.name.lastIndexOf('.');
      final ext = dot < 0 ? '' : entry.name.substring(dot + 1).toLowerCase();
      if (!allowedExtensions.contains(ext)) continue;

      final previewRes =
          await readTextBounded(entry.relPath, maxBytes: maxFileBytes);
      if (previewRes.isErr) continue;

      final searchRes = await _fileEngine.searchRegex(
        pattern: pattern,
        haystack: previewRes.valueOrNull!.text,
        caseInsensitive: caseInsensitive,
      );
      if (searchRes.isErr) return Err(searchRes.failureOrNull!);
      final report = searchRes.valueOrNull!;
      if (report.totalMatches > 0) {
        hits.add(VaultRegexSearchHit(relPath: entry.relPath, report: report));
      }
    }
    return Ok(hits);
  }

  static FileRevisionRecord _hydrateRevision(QueryRow r) => FileRevisionRecord(
        revId: r.read<String>('rev_id'),
        itemId: r.read<String>('item_id'),
        relPath: r.read<String>('rel_path'),
        sha256Hex: r.read<String>('sha256'),
        sizeBytes: r.read<int>('size_bytes'),
        mimeType: r.read<String>('mime_type'),
        snapshotPath: r.read<String>('snapshot_path'),
        summary: r.read<String>('summary'),
        diffPreview: r.read<String>('diff_preview'),
        createdAt: r.read<String>('created_at'),
      );
}

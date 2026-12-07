import 'dart:typed_data';

import 'package:kas_core/kas_core.dart';
import 'package:kas_domain/kas_domain.dart';

import 'storage_adapter.dart';

/// Platform-agnostic bridge contract for Android Storage Access Framework (`content://` tree URIs).
///
/// Implemented in Flutter via `MethodChannel('io.github.kariusnocr.kas/saf')` (`FlutterSafBridge`)
/// backed by Kotlin `DocumentsContract` + `ContentResolver`, and mockable in pure Dart tests.
abstract interface class SafBridgeClient {
  Future<List<Map<String, Object?>>> listChildren({
    required String treeUri,
    required String relPath,
  });

  Future<Map<String, Object?>?> statEntry({
    required String treeUri,
    required String relPath,
  });

  Future<Uint8List> readChunk({
    required String treeUri,
    required String relPath,
    required int offset,
    required int length,
  });

  Future<void> beginWrite({
    required String treeUri,
    required String relPath,
    required String mimeType,
    required bool overwrite,
  });

  Future<void> appendWriteChunk({
    required String treeUri,
    required String relPath,
    required Uint8List bytes,
  });

  Future<Map<String, Object?>> finishWrite({
    required String treeUri,
    required String relPath,
  });

  Future<Map<String, Object?>> createFolder({
    required String treeUri,
    required String relPath,
  });

  Future<Map<String, Object?>> moveEntry({
    required String treeUri,
    required String fromRelPath,
    required String toRelPath,
    required bool overwrite,
  });

  Future<String> quarantineEntry({
    required String treeUri,
    required String relPath,
  });
}

/// Android SAF [StorageAdapter] (`ADR-009`) supporting chunked streaming over `content://` trees.
final class AndroidSafStorageAdapter implements StorageAdapter {
  AndroidSafStorageAdapter({
    required this.treeUri,
    required SafBridgeClient bridge,
    this.chunkSizeBytes = 256 * 1024,
  }) : _bridge = bridge;

  final String treeUri;
  final SafBridgeClient _bridge;
  final int chunkSizeBytes;

  @override
  VaultBackendKind get backendKind => VaultBackendKind.androidSaf;

  @override
  StorageCapabilities get capabilities => const StorageCapabilities(
        supportsStreaming: true,
        supportsChangesFeed: false,
        supportsTrash: true,
        supportsRangeRead: true,
        isCaseSensitive: false,
        supportsServerSideMove: true,
      );

  @override
  Future<Result<List<VaultEntry>>> list({
    String relPath = '',
    bool recursive = false,
    KasCancellationToken? cancelToken,
  }) async {
    final normRes = StoragePathNormalizer.normalize(relPath, allowRoot: true);
    if (normRes.isErr) return Err(normRes.failureOrNull!);
    final baseRel = normRes.valueOrNull!;

    try {
      final out = <VaultEntry>[];
      await _walk(baseRel,
          recursive: recursive, cancelToken: cancelToken, out: out);
      if (cancelToken?.isCancelled ?? false) {
        return const Err(KasCancelledFailure());
      }
      out.sort((a, b) => a.relPath.compareTo(b.relPath));
      return Ok(out);
    } on KasFailure catch (f) {
      return Err(f);
    } on Object catch (e) {
      return Err(
          KasStorageFailure('SAF list failed for "$baseRel": $e', cause: e));
    }
  }

  Future<void> _walk(
    String relPath, {
    required bool recursive,
    required KasCancellationToken? cancelToken,
    required List<VaultEntry> out,
  }) async {
    final rawChildren =
        await _bridge.listChildren(treeUri: treeUri, relPath: relPath);
    for (final map in rawChildren) {
      if (cancelToken?.isCancelled ?? false) return;
      final entry = _parseEntry(map);
      if (entry.name == '.kas_quarantine' || entry.name == '.kas_lock') {
        continue;
      }
      out.add(entry);
      if (recursive && entry.isFolder) {
        await _walk(entry.relPath,
            recursive: true, cancelToken: cancelToken, out: out);
      }
    }
  }

  @override
  Future<Result<VaultEntry>> stat(String relPath) async {
    final normRes = StoragePathNormalizer.normalize(relPath);
    if (normRes.isErr) return Err(normRes.failureOrNull!);
    final norm = normRes.valueOrNull!;
    try {
      final map = await _bridge.statEntry(treeUri: treeUri, relPath: norm);
      if (map == null) {
        return Err(KasNotFoundFailure('SAF entry not found: $norm'));
      }
      return Ok(_parseEntry(map));
    } on KasFailure catch (f) {
      return Err(f);
    } on Object catch (e) {
      return Err(
          KasStorageFailure('SAF stat failed for "$norm": $e', cause: e));
    }
  }

  @override
  Stream<List<int>> openRead(String relPath, {int? start, int? end}) async* {
    final normRes = StoragePathNormalizer.normalize(relPath);
    if (normRes.isErr) {
      throw normRes.failureOrNull!;
    }
    final norm = normRes.valueOrNull!;
    var offset = start ?? 0;
    final limit = end;

    while (true) {
      if (limit != null && offset >= limit) break;
      final toRead = limit == null
          ? chunkSizeBytes
          : (limit - offset < chunkSizeBytes ? limit - offset : chunkSizeBytes);
      if (toRead <= 0) break;

      final chunk = await _bridge.readChunk(
        treeUri: treeUri,
        relPath: norm,
        offset: offset,
        length: toRead,
      );
      if (chunk.isEmpty) break;
      yield chunk;
      offset += chunk.length;
      if (chunk.length < toRead) break;
    }
  }

  @override
  Future<Result<VaultEntry>> writeStream(
    String relPath,
    Stream<List<int>> data, {
    String? mimeType,
    bool overwrite = false,
    KasCancellationToken? cancelToken,
  }) async {
    final normRes = StoragePathNormalizer.normalize(relPath);
    if (normRes.isErr) return Err(normRes.failureOrNull!);
    final norm = normRes.valueOrNull!;
    try {
      await _bridge.beginWrite(
        treeUri: treeUri,
        relPath: norm,
        mimeType: mimeType ?? 'application/octet-stream',
        overwrite: overwrite,
      );
      await for (final chunk in data) {
        if (cancelToken?.isCancelled ?? false) {
          return const Err(KasCancelledFailure());
        }
        if (chunk.isEmpty) continue;
        await _bridge.appendWriteChunk(
          treeUri: treeUri,
          relPath: norm,
          bytes: chunk is Uint8List ? chunk : Uint8List.fromList(chunk),
        );
      }
      final finished =
          await _bridge.finishWrite(treeUri: treeUri, relPath: norm);
      return Ok(_parseEntry(finished));
    } on KasFailure catch (f) {
      return Err(f);
    } on Object catch (e) {
      return Err(KasStorageFailure('SAF writeStream failed for "$norm": $e',
          cause: e));
    }
  }

  @override
  Future<Result<VaultEntry>> createFolder(String relPath) async {
    final normRes = StoragePathNormalizer.normalize(relPath);
    if (normRes.isErr) return Err(normRes.failureOrNull!);
    try {
      final created = await _bridge.createFolder(
        treeUri: treeUri,
        relPath: normRes.valueOrNull!,
      );
      return Ok(_parseEntry(created));
    } on KasFailure catch (f) {
      return Err(f);
    } on Object catch (e) {
      return Err(KasStorageFailure('SAF createFolder failed: $e', cause: e));
    }
  }

  @override
  Future<Result<VaultEntry>> move(
    String fromRelPath,
    String toRelPath, {
    bool overwrite = false,
  }) async {
    final fromRes = StoragePathNormalizer.normalize(fromRelPath);
    if (fromRes.isErr) return Err(fromRes.failureOrNull!);
    final toRes = StoragePathNormalizer.normalize(toRelPath);
    if (toRes.isErr) return Err(toRes.failureOrNull!);
    try {
      final moved = await _bridge.moveEntry(
        treeUri: treeUri,
        fromRelPath: fromRes.valueOrNull!,
        toRelPath: toRes.valueOrNull!,
        overwrite: overwrite,
      );
      return Ok(_parseEntry(moved));
    } on KasFailure catch (f) {
      return Err(f);
    } on Object catch (e) {
      return Err(KasStorageFailure('SAF move failed: $e', cause: e));
    }
  }

  @override
  Future<Result<String>> quarantine(String relPath) async {
    final normRes = StoragePathNormalizer.normalize(relPath);
    if (normRes.isErr) return Err(normRes.failureOrNull!);
    try {
      final qPath = await _bridge.quarantineEntry(
        treeUri: treeUri,
        relPath: normRes.valueOrNull!,
      );
      return Ok(qPath);
    } on KasFailure catch (f) {
      return Err(f);
    } on Object catch (e) {
      return Err(KasStorageFailure('SAF quarantine failed: $e', cause: e));
    }
  }

  @override
  Future<Result<ChangesFeedPage>> listChanges(
          {String? pageToken, int pageSize = 200}) async =>
      const Err(
        KasValidationFailure(
          'AndroidSafStorageAdapter does not support a server-side Changes API feed',
          code: 'UNSUPPORTED_OPERATION',
        ),
      );

  static VaultEntry _parseEntry(Map<String, Object?> map) {
    final modifiedMs = (map['modified_ms'] as num?)?.toInt();
    return VaultEntry(
      id: map['id'] as String,
      relPath: map['rel_path'] as String,
      name: map['name'] as String,
      isFolder: map['is_folder'] as bool,
      mimeType: (map['mime_type'] as String?) ?? 'application/octet-stream',
      sizeBytes: (map['size_bytes'] as num?)?.toInt() ?? 0,
      modifiedAtUtc: modifiedMs == null
          ? null
          : DateTime.fromMillisecondsSinceEpoch(modifiedMs, isUtc: true),
    );
  }
}

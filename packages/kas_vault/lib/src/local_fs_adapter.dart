import 'dart:io';

import 'package:kas_core/kas_core.dart';
import 'package:kas_database/kas_database.dart';
import 'package:kas_domain/kas_domain.dart';

import 'storage_adapter.dart';

/// Local Filesystem [StorageAdapter] with strict `VaultRootJail`, streaming I/O,
/// atomic writes (`.kas.part`), and non-destructive `.kas_quarantine/` support (`ADR-009`).
final class LocalFsStorageAdapter implements StorageAdapter {
  LocalFsStorageAdapter(Directory rootDir)
      : _canonicalRoot = _ensureCanonicalRoot(rootDir);

  static const String quarantineDirName = '.kas_quarantine';

  final String _canonicalRoot;

  static String _ensureCanonicalRoot(Directory dir) {
    if (!dir.existsSync()) {
      dir.createSync(recursive: true);
    }
    return dir.resolveSymbolicLinksSync();
  }

  String get canonicalRootPath => _canonicalRoot;

  @override
  VaultBackendKind get backendKind => VaultBackendKind.localFs;

  @override
  StorageCapabilities get capabilities => StorageCapabilities(
        supportsStreaming: true,
        supportsChangesFeed: false,
        supportsTrash: true,
        supportsRangeRead: true,
        isCaseSensitive: !Platform.isWindows,
        supportsServerSideMove: true,
      );

  /// Resolves [relPath] strictly inside [_canonicalRoot], blocking both `..` traversal and symlink escapes.
  Result<String> resolveJailedPath(String relPath, {bool allowRoot = false}) {
    final normRes =
        StoragePathNormalizer.normalize(relPath, allowRoot: allowRoot);
    if (normRes.isErr) return Err(normRes.failureOrNull!);
    final normalized = normRes.valueOrNull!;
    if (normalized.isEmpty) {
      return Ok(_canonicalRoot);
    }

    final sep = Platform.pathSeparator;
    var currentPath = _canonicalRoot;
    for (final segment in normalized.split('/')) {
      final nextPath = '$currentPath$sep$segment';
      final entityType =
          FileSystemEntity.typeSync(nextPath, followLinks: false);
      if (entityType == FileSystemEntityType.link) {
        // Resolve the symlink target and verify it stays strictly inside _canonicalRoot!
        try {
          final resolved = File(nextPath).resolveSymbolicLinksSync();
          if (!_isInsideRoot(resolved)) {
            return Err(
              KasPermissionFailure(
                'Symlink escape rejected by VaultRootJail: $relPath',
                code: 'VAULT_JAIL_VIOLATION',
              ),
            );
          }
          currentPath = resolved;
        } on FileSystemException {
          return Err(
            KasPermissionFailure(
              'Dangling or unreadable symlink rejected by VaultRootJail: $relPath',
              code: 'VAULT_JAIL_VIOLATION',
            ),
          );
        }
      } else {
        currentPath = nextPath;
      }
    }

    if (!_isInsideRoot(currentPath)) {
      return Err(
        KasPermissionFailure(
          'Resolved path escaped VaultRootJail: $relPath',
          code: 'VAULT_JAIL_VIOLATION',
        ),
      );
    }
    return Ok(currentPath);
  }

  bool _isInsideRoot(String candidate) {
    if (candidate == _canonicalRoot) return true;
    final prefix = _canonicalRoot.endsWith(Platform.pathSeparator)
        ? _canonicalRoot
        : '$_canonicalRoot${Platform.pathSeparator}';
    return candidate.startsWith(prefix);
  }

  @override
  Future<Result<List<VaultEntry>>> list({
    String relPath = '',
    bool recursive = false,
    KasCancellationToken? cancelToken,
  }) async {
    final normRes = StoragePathNormalizer.normalize(relPath, allowRoot: true);
    if (normRes.isErr) return Err(normRes.failureOrNull!);
    final baseRel = normRes.valueOrNull!;

    final resolvedRes = resolveJailedPath(baseRel, allowRoot: true);
    if (resolvedRes.isErr) return Err(resolvedRes.failureOrNull!);
    final dir = Directory(resolvedRes.valueOrNull!);
    if (!await dir.exists()) {
      return Err(KasNotFoundFailure('Directory not found: $relPath'));
    }

    final results = <VaultEntry>[];
    await _walkDir(
      dir: dir,
      baseRel: baseRel,
      recursive: recursive,
      cancelToken: cancelToken,
      out: results,
    );
    if (cancelToken?.isCancelled ?? false) {
      return const Err(KasCancelledFailure());
    }
    results.sort((a, b) => a.relPath.compareTo(b.relPath));
    return Ok(results);
  }

  Future<void> _walkDir({
    required Directory dir,
    required String baseRel,
    required bool recursive,
    required KasCancellationToken? cancelToken,
    required List<VaultEntry> out,
  }) async {
    await for (final entity in dir.list(followLinks: false)) {
      if (cancelToken?.isCancelled ?? false) return;
      final name = _basename(entity.path);
      if (name == quarantineDirName ||
          name == '.kas_lock' ||
          name.endsWith('.kas.part')) {
        continue;
      }
      final childRel = baseRel.isEmpty ? name : '$baseRel/$name';
      // Enforce VaultRootJail on symlinks encountered during directory listing.
      final jailCheck = resolveJailedPath(childRel);
      if (jailCheck.isErr) continue;

      final stat = await entity.stat();
      final isDir = stat.type == FileSystemEntityType.directory;
      out.add(_entryFromStat(childRel, name, isDir, stat));

      if (recursive && isDir) {
        await _walkDir(
          dir: Directory(jailCheck.valueOrNull!),
          baseRel: childRel,
          recursive: true,
          cancelToken: cancelToken,
          out: out,
        );
      }
    }
  }

  @override
  Future<Result<VaultEntry>> stat(String relPath) async {
    final normRes = StoragePathNormalizer.normalize(relPath);
    if (normRes.isErr) return Err(normRes.failureOrNull!);
    final norm = normRes.valueOrNull!;
    final resolvedRes = resolveJailedPath(norm);
    if (resolvedRes.isErr) return Err(resolvedRes.failureOrNull!);

    final path = resolvedRes.valueOrNull!;
    final fStat = await FileStat.stat(path);
    if (fStat.type == FileSystemEntityType.notFound) {
      return Err(KasNotFoundFailure('Vault entry not found: $norm'));
    }
    return Ok(
      _entryFromStat(
        norm,
        StoragePathNormalizer.basenameOf(norm),
        fStat.type == FileSystemEntityType.directory,
        fStat,
      ),
    );
  }

  @override
  Stream<List<int>> openRead(String relPath, {int? start, int? end}) async* {
    final resolvedRes = resolveJailedPath(relPath);
    if (resolvedRes.isErr) {
      throw resolvedRes.failureOrNull!;
    }
    final file = File(resolvedRes.valueOrNull!);
    if (!await file.exists()) {
      throw KasNotFoundFailure('File not found: $relPath');
    }
    yield* file.openRead(start, end);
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
    final resolvedRes = resolveJailedPath(norm);
    if (resolvedRes.isErr) return Err(resolvedRes.failureOrNull!);

    final targetFile = File(resolvedRes.valueOrNull!);
    if (!overwrite && await targetFile.exists()) {
      return Err(
        KasValidationFailure(
          'Destination already exists and overwrite=false: $norm',
          code: 'ALREADY_EXISTS',
        ),
      );
    }

    if (!await targetFile.parent.exists()) {
      await targetFile.parent.create(recursive: true);
    }

    final staging = File('${targetFile.path}.kas.part');
    final sink = staging.openWrite();
    try {
      await for (final chunk in data) {
        if (cancelToken?.isCancelled ?? false) {
          await sink.close();
          if (await staging.exists()) await staging.delete();
          return const Err(KasCancelledFailure());
        }
        sink.add(chunk);
      }
      await sink.flush();
      await sink.close();
      await staging.rename(targetFile.path);
    } on Object catch (e) {
      await sink.close();
      if (await staging.exists()) await staging.delete();
      return Err(
          KasStorageFailure('Failed to write stream to $norm: $e', cause: e));
    }

    return stat(norm);
  }

  @override
  Future<Result<VaultEntry>> createFolder(String relPath) async {
    final normRes = StoragePathNormalizer.normalize(relPath);
    if (normRes.isErr) return Err(normRes.failureOrNull!);
    final norm = normRes.valueOrNull!;
    final resolvedRes = resolveJailedPath(norm);
    if (resolvedRes.isErr) return Err(resolvedRes.failureOrNull!);

    final dir = Directory(resolvedRes.valueOrNull!);
    await dir.create(recursive: true);
    return stat(norm);
  }

  @override
  Future<Result<VaultEntry>> move(
    String fromRelPath,
    String toRelPath, {
    bool overwrite = false,
  }) async {
    final fromNormRes = StoragePathNormalizer.normalize(fromRelPath);
    if (fromNormRes.isErr) return Err(fromNormRes.failureOrNull!);
    final toNormRes = StoragePathNormalizer.normalize(toRelPath);
    if (toNormRes.isErr) return Err(toNormRes.failureOrNull!);

    final fromPathRes = resolveJailedPath(fromNormRes.valueOrNull!);
    if (fromPathRes.isErr) return Err(fromPathRes.failureOrNull!);
    final toPathRes = resolveJailedPath(toNormRes.valueOrNull!);
    if (toPathRes.isErr) return Err(toPathRes.failureOrNull!);

    final srcPath = fromPathRes.valueOrNull!;
    final dstPath = toPathRes.valueOrNull!;
    final srcType = FileSystemEntity.typeSync(srcPath, followLinks: false);
    if (srcType == FileSystemEntityType.notFound) {
      return Err(KasNotFoundFailure('Move source not found: $fromRelPath'));
    }

    final dstExists = FileSystemEntity.typeSync(dstPath, followLinks: false) !=
        FileSystemEntityType.notFound;
    if (dstExists && !overwrite) {
      return Err(
        KasValidationFailure(
          'Move destination already exists and overwrite=false: $toRelPath',
          code: 'ALREADY_EXISTS',
        ),
      );
    }

    final dstParent = File(dstPath).parent;
    if (!await dstParent.exists()) {
      await dstParent.create(recursive: true);
    }
    if (srcType == FileSystemEntityType.directory) {
      await Directory(srcPath).rename(dstPath);
    } else {
      await File(srcPath).rename(dstPath);
    }
    return stat(toNormRes.valueOrNull!);
  }

  @override
  Future<Result<String>> quarantine(String relPath) async {
    final normRes = StoragePathNormalizer.normalize(relPath);
    if (normRes.isErr) return Err(normRes.failureOrNull!);
    final norm = normRes.valueOrNull!;
    final resolvedRes = resolveJailedPath(norm);
    if (resolvedRes.isErr) return Err(resolvedRes.failureOrNull!);

    final srcPath = resolvedRes.valueOrNull!;
    final srcType = FileSystemEntity.typeSync(srcPath, followLinks: false);
    if (srcType == FileSystemEntityType.notFound) {
      return Err(KasNotFoundFailure('Quarantine target not found: $norm'));
    }

    final stamp = FsrsScheduleOutput.formatUtcIsoSeconds(DateTime.now().toUtc())
        .replaceAll(':', '')
        .replaceAll('-', '');
    final qRel = '$quarantineDirName/$stamp/$norm';
    final qAbs =
        '$_canonicalRoot${Platform.pathSeparator}${qRel.replaceAll('/', Platform.pathSeparator)}';
    final qParent = File(qAbs).parent;
    if (!await qParent.exists()) {
      await qParent.create(recursive: true);
    }
    if (srcType == FileSystemEntityType.directory) {
      await Directory(srcPath).rename(qAbs);
    } else {
      await File(srcPath).rename(qAbs);
    }
    return Ok(qRel);
  }

  @override
  Future<Result<ChangesFeedPage>> listChanges(
          {String? pageToken, int pageSize = 200}) async =>
      const Err(
        KasValidationFailure(
          'LocalFsStorageAdapter does not support a server-side Changes API feed',
          code: 'UNSUPPORTED_OPERATION',
        ),
      );

  static VaultEntry _entryFromStat(
          String relPath, String name, bool isDir, FileStat stat) =>
      VaultEntry(
        id: 'loc:$relPath',
        relPath: relPath,
        name: name,
        isFolder: isDir,
        mimeType: isDir ? 'application/vnd.kas.folder' : _guessMime(name),
        sizeBytes: isDir ? 0 : stat.size,
        modifiedAtUtc: stat.modified.toUtc(),
      );

  static String _basename(String fullPath) {
    final sep = Platform.pathSeparator;
    final idx = fullPath.lastIndexOf(sep);
    return idx < 0 ? fullPath : fullPath.substring(idx + 1);
  }

  static String _guessMime(String name) {
    final lower = name.toLowerCase();
    if (lower.endsWith('.pdf')) return 'application/pdf';
    if (lower.endsWith('.md')) return 'text/markdown';
    if (lower.endsWith('.txt')) return 'text/plain';
    if (lower.endsWith('.json')) return 'application/json';
    if (lower.endsWith('.png')) return 'image/png';
    if (lower.endsWith('.jpg') || lower.endsWith('.jpeg')) return 'image/jpeg';
    return 'application/octet-stream';
  }
}

import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';

import 'package:dio/dio.dart';
import 'package:kas_core/kas_core.dart';
import 'package:kas_domain/kas_domain.dart';
import 'package:kas_vault/kas_vault.dart';
import 'package:test/test.dart';

/// Shared M4 StorageAdapter contract test suite (`ADR-009`) executed identically across
/// LocalFS, Android SAF, and Google Drive API v3 adapters.
void runStorageAdapterContractSuite(
  String adapterLabel,
  Future<StorageAdapter> Function() createAdapter,
) {
  group('$adapterLabel — Unified StorageAdapter Contract', () {
    test(
        'supports createFolder, writeStream, no silent overwrite, openRead, range, list, move, quarantine',
        () async {
      final adapter = await createAdapter();

      final mkRes = await adapter.createFolder('Toán học/Giải tích');
      expect(mkRes.isOk, isTrue, reason: mkRes.failureOrNull?.toString());
      expect(mkRes.valueOrNull!.isFolder, isTrue);

      final payload =
          utf8.encode('Định lý kẹp — Karius Academic System M4 Streaming');
      final writeRes = await adapter.writeStream(
        'Toán học/Giải tích/bai_1.txt',
        Stream.fromIterable([payload.sublist(0, 12), payload.sublist(12)]),
        mimeType: 'text/plain',
      );
      expect(writeRes.isOk, isTrue, reason: writeRes.failureOrNull?.toString());
      expect(writeRes.valueOrNull!.sizeBytes, payload.length);

      // Must refuse silent overwrite when overwrite=false.
      final dupRes = await adapter.writeStream(
        'Toán học/Giải tích/bai_1.txt',
        Stream.value(utf8.encode('overwritten')),
        overwrite: false,
      );
      expect(dupRes.isErr, isTrue);
      expect(dupRes.failureOrNull!.code, 'ALREADY_EXISTS');

      // Streaming full read matches exact bytes.
      final readChunks =
          await adapter.openRead('Toán học/Giải tích/bai_1.txt').toList();
      final readBytes = readChunks.expand((c) => c).toList();
      expect(readBytes, payload);

      // Streaming byte range read (bytes 0..8).
      final rangeChunks = await adapter
          .openRead('Toán học/Giải tích/bai_1.txt', start: 0, end: 8)
          .toList();
      expect(rangeChunks.expand((c) => c).toList(), payload.sublist(0, 8));

      // Recursive listing discovers folder and file.
      final listRes = await adapter.list(recursive: true);
      expect(listRes.isOk, isTrue);
      final relPaths = listRes.valueOrNull!.map((e) => e.relPath).toSet();
      expect(relPaths, contains('Toán học'));
      expect(relPaths, contains('Toán học/Giải tích/bai_1.txt'));

      // Move file across folders.
      final moveRes = await adapter.move(
        'Toán học/Giải tích/bai_1.txt',
        'Toán học/bai_1_renamed.txt',
      );
      expect(moveRes.isOk, isTrue, reason: moveRes.failureOrNull?.toString());
      expect((await adapter.stat('Toán học/bai_1_renamed.txt')).isOk, isTrue);
      expect(
          (await adapter.stat('Toán học/Giải tích/bai_1.txt')).isErr, isTrue);

      // Safe quarantine removes entry from active tree without permanent destruction.
      final qRes = await adapter.quarantine('Toán học/bai_1_renamed.txt');
      expect(qRes.isOk, isTrue, reason: qRes.failureOrNull?.toString());
      expect((await adapter.stat('Toán học/bai_1_renamed.txt')).isErr, isTrue);
    });

    test(
        'rejects path traversal, absolute paths, drive letters, and null bytes',
        () async {
      final adapter = await createAdapter();
      for (final evil in const [
        '../outside.txt',
        'sub/../../etc/passwd',
        '/etc/passwd',
        r'C:\Windows\System32\cmd.exe',
        'bad\u0000name.pdf',
      ]) {
        final statRes = await adapter.stat(evil);
        expect(statRes.isErr, isTrue, reason: 'stat must reject $evil');
        expect(statRes.failureOrNull!.code, 'VAULT_JAIL_VIOLATION');

        final writeRes =
            await adapter.writeStream(evil, Stream.value([1, 2, 3]));
        expect(writeRes.isErr, isTrue, reason: 'writeStream must reject $evil');
        expect(writeRes.failureOrNull!.code, 'VAULT_JAIL_VIOLATION');
      }
    });
  });
}

void main() {
  // 1. LocalFsStorageAdapter contract + symlink escape test
  runStorageAdapterContractSuite('LocalFsStorageAdapter', () async {
    final dir = await Directory.systemTemp.createTemp('kas_local_adapter_');
    addTearDown(() => dir.delete(recursive: true));
    return LocalFsStorageAdapter(dir);
  });

  test(
      'LocalFsStorageAdapter blocks symlink escape outside canonical vault root',
      () async {
    final vaultDir = await Directory.systemTemp.createTemp('kas_jail_vault_');
    final outsideDir =
        await Directory.systemTemp.createTemp('kas_jail_outside_');
    addTearDown(() => vaultDir.delete(recursive: true));
    addTearDown(() => outsideDir.delete(recursive: true));

    final secret = File('${outsideDir.path}/secret.txt')
      ..writeAsStringSync('top-secret');
    Link('${vaultDir.path}/escape_link.txt').createSync(secret.path);

    final adapter = LocalFsStorageAdapter(vaultDir);
    final statRes = await adapter.stat('escape_link.txt');
    expect(statRes.isErr, isTrue);
    expect(statRes.failureOrNull!.code, 'VAULT_JAIL_VIOLATION');

    final listRes = await adapter.list();
    expect(listRes.isOk, isTrue);
    expect(listRes.valueOrNull!.where((e) => e.name == 'escape_link.txt'),
        isEmpty);
  });

  // 2. AndroidSafStorageAdapter contract (chunked streaming over mock SafBridgeClient)
  runStorageAdapterContractSuite('AndroidSafStorageAdapter', () async {
    return AndroidSafStorageAdapter(
      treeUri:
          'content://com.android.externalstorage.documents/tree/primary%3AKAS',
      bridge: _InMemorySafBridge(),
      chunkSizeBytes: 8, // Force multi-chunk streaming verification!
    );
  });

  // 3. GoogleDriveStorageAdapter contract + pagination + 429 retry + 401 refresh + Changes API
  late _FakeGoogleDriveBackend fakeDrive;
  late _FakeDriveAuth auth;

  runStorageAdapterContractSuite('GoogleDriveStorageAdapter', () async {
    fakeDrive = _FakeGoogleDriveBackend();
    auth = _FakeDriveAuth();
    final dio = Dio()..httpClientAdapter = fakeDrive;
    return GoogleDriveStorageAdapter(
      rootFolderId: 'drive_root_001',
      authProvider: auth,
      dio: dio,
      baseBackoff: const Duration(milliseconds: 1),
    );
  });

  test(
      'GoogleDriveStorageAdapter handles multi-page listing, HTTP 429 backoff, HTTP 401 refresh, and Changes API',
      () async {
    final backend = _FakeGoogleDriveBackend(
      maxPageSize: 2,
      failFirstWith401: true,
      failNextWith429: true,
    );
    final authProvider = _FakeDriveAuth();
    final dio = Dio()..httpClientAdapter = backend;
    final adapter = GoogleDriveStorageAdapter(
      rootFolderId: 'drive_root_001',
      authProvider: authProvider,
      dio: dio,
      baseBackoff: const Duration(milliseconds: 1),
    );

    // Seed 5 files so pageSize=2 forces 3 pages of pagination.
    for (var i = 1; i <= 5; i++) {
      final w =
          await adapter.writeStream('doc_$i.pdf', Stream.value([i, i + 1]));
      expect(w.isOk, isTrue, reason: w.failureOrNull?.toString());
    }

    final listRes = await adapter.list();
    expect(listRes.isOk, isTrue);
    expect(listRes.valueOrNull!.length, 5);
    expect(authProvider.refreshCount, 1);
    expect(backend.rateLimitHits, 1);

    // Verify Changes API startPageToken & delta feed.
    final start = (await adapter.listChanges()).valueOrNull!;
    expect(start.newStartPageToken, isNotEmpty);

    final delta =
        (await adapter.listChanges(pageToken: start.newStartPageToken))
            .valueOrNull!;
    expect(delta.events, isNotEmpty);
    expect(delta.newStartPageToken, isNotEmpty);
  });

  // 4. VaultRegistry immutable vault_id isolation & legacy vaults.toml import
  test(
      'VaultRegistry assigns unique immutable UUIDv7 vault_id and isolated dataDirPath per vault',
      () async {
    final tmp = await Directory.systemTemp.createTemp('kas_registry_test_');
    addTearDown(() => tmp.delete(recursive: true));

    final registry = VaultRegistry(
      configDir: Directory('${tmp.path}/config'),
      dataRootDir: Directory('${tmp.path}/data'),
    );

    final v1 = registry
        .registerVault(
          slug: 'Kho Chính',
          displayName: 'Kho Chính',
          backendKind: VaultBackendKind.localFs,
          rootLocator: '/vaults/chinh',
        )
        .valueOrNull!;
    final v2 = registry
        .registerVault(
          slug: 'Kho Drive',
          displayName: 'Kho Google Drive',
          backendKind: VaultBackendKind.googleDrive,
          rootLocator: 'gdrive://folder_abc',
        )
        .valueOrNull!;

    expect(v1.vaultId, isNot(v2.vaultId));
    expect(v1.dataDirPath, isNot(v2.dataDirPath));
    expect(v1.dataDirPath, contains(v1.vaultId));
    expect(v2.dataDirPath, contains(v2.vaultId));

    // Reject duplicate slug.
    final dup = registry.registerVault(
      slug: 'Kho Chính',
      displayName: 'Duplicate',
      backendKind: VaultBackendKind.localFs,
      rootLocator: '/vaults/dup',
    );
    expect(dup.isErr, isTrue);
    expect(dup.failureOrNull!.code, 'DUPLICATE_VAULT_SLUG');

    // Import legacy vaults.toml without modifying it.
    final toml = File('${tmp.path}/vaults.toml')..writeAsStringSync('''
[vaults.research_legacy]
name = "Nghiên cứu Legacy"
kind = "gdrive"
folder_id = "legacy_drive_folder"
''');
    final imported = registry.importLegacyVaultsToml(toml);
    expect(imported.isOk, isTrue);
    expect(imported.valueOrNull!.single.slug, 'research_legacy');
    expect(
        imported.valueOrNull!.single.backendKind, VaultBackendKind.googleDrive);
    expect(registry.loadAll().valueOrNull!.length, 3);
  });
}

// ---------------------------------------------------------------------------
// Test Doubles: In-memory SAF Bridge & In-memory Google Drive REST v3 Server
// ---------------------------------------------------------------------------

final class _InMemorySafBridge implements SafBridgeClient {
  final Set<String> _folders = {'/'};
  final Map<String, List<int>> _files = {};
  final Map<String, String> _mimes = {};
  final Map<String, List<int>> _staging = {};

  @override
  Future<List<Map<String, Object?>>> listChildren({
    required String treeUri,
    required String relPath,
  }) async {
    final prefix = relPath.isEmpty ? '' : '$relPath/';
    final out = <Map<String, Object?>>[];
    for (final f in _folders) {
      if (f == '/') continue;
      if (StoragePathNormalizer.parentOf(f) == relPath) {
        out.add(_folderMap(f));
      }
    }
    for (final entry in _files.entries) {
      if (StoragePathNormalizer.parentOf(entry.key) == relPath &&
          entry.key.startsWith(prefix)) {
        out.add(_fileMap(entry.key, entry.value.length));
      }
    }
    return out;
  }

  @override
  Future<Map<String, Object?>?> statEntry({
    required String treeUri,
    required String relPath,
  }) async {
    if (_folders.contains(relPath)) return _folderMap(relPath);
    if (_files.containsKey(relPath)) {
      return _fileMap(relPath, _files[relPath]!.length);
    }
    return null;
  }

  @override
  Future<Uint8List> readChunk({
    required String treeUri,
    required String relPath,
    required int offset,
    required int length,
  }) async {
    final data = _files[relPath];
    if (data == null) throw KasNotFoundFailure('Not found: $relPath');
    if (offset >= data.length) return Uint8List(0);
    final end = offset + length > data.length ? data.length : offset + length;
    return Uint8List.fromList(data.sublist(offset, end));
  }

  @override
  Future<void> beginWrite({
    required String treeUri,
    required String relPath,
    required String mimeType,
    required bool overwrite,
  }) async {
    if (!overwrite && _files.containsKey(relPath)) {
      throw const KasValidationFailure('Exists', code: 'ALREADY_EXISTS');
    }
    await createFolder(
        treeUri: treeUri, relPath: StoragePathNormalizer.parentOf(relPath));
    _mimes[relPath] = mimeType;
    _staging[relPath] = <int>[];
  }

  @override
  Future<void> appendWriteChunk({
    required String treeUri,
    required String relPath,
    required Uint8List bytes,
  }) async {
    _staging[relPath]!.addAll(bytes);
  }

  @override
  Future<Map<String, Object?>> finishWrite({
    required String treeUri,
    required String relPath,
  }) async {
    final bytes = _staging.remove(relPath)!;
    _files[relPath] = bytes;
    return _fileMap(relPath, bytes.length);
  }

  @override
  Future<Map<String, Object?>> createFolder({
    required String treeUri,
    required String relPath,
  }) async {
    if (relPath.isEmpty) return _folderMap('');
    final parts = relPath.split('/');
    for (var i = 1; i <= parts.length; i++) {
      _folders.add(parts.sublist(0, i).join('/'));
    }
    return _folderMap(relPath);
  }

  @override
  Future<Map<String, Object?>> moveEntry({
    required String treeUri,
    required String fromRelPath,
    required String toRelPath,
    required bool overwrite,
  }) async {
    final bytes = _files.remove(fromRelPath);
    if (bytes == null) throw KasNotFoundFailure('Missing: $fromRelPath');
    if (!overwrite && _files.containsKey(toRelPath)) {
      throw const KasValidationFailure('Exists', code: 'ALREADY_EXISTS');
    }
    _files[toRelPath] = bytes;
    _mimes[toRelPath] =
        _mimes.remove(fromRelPath) ?? 'application/octet-stream';
    return _fileMap(toRelPath, bytes.length);
  }

  @override
  Future<String> quarantineEntry({
    required String treeUri,
    required String relPath,
  }) async {
    final removed = _files.remove(relPath);
    if (removed == null) throw KasNotFoundFailure('Missing: $relPath');
    return '.kas_quarantine/saf/$relPath';
  }

  Map<String, Object?> _folderMap(String rel) => {
        'id': 'saf_dir:$rel',
        'rel_path': rel,
        'name': StoragePathNormalizer.basenameOf(rel),
        'is_folder': true,
        'mime_type': 'vnd.android.document/directory',
        'size_bytes': 0,
        'modified_ms': DateTime.utc(2026, 12, 7).millisecondsSinceEpoch,
      };

  Map<String, Object?> _fileMap(String rel, int size) => {
        'id': 'saf_file:$rel',
        'rel_path': rel,
        'name': StoragePathNormalizer.basenameOf(rel),
        'is_folder': false,
        'mime_type': _mimes[rel] ?? 'application/octet-stream',
        'size_bytes': size,
        'modified_ms': DateTime.utc(2026, 12, 7).millisecondsSinceEpoch,
      };
}

final class _FakeDriveAuth implements GoogleDriveAuthProvider {
  int refreshCount = 0;
  String _token = 'initial_valid_token';

  @override
  Future<String> getAccessToken() async => _token;

  @override
  Future<String> refreshAccessToken() async {
    refreshCount++;
    _token = 'refreshed_token_$refreshCount';
    return _token;
  }
}

final class _FakeDriveItem {
  _FakeDriveItem({
    required this.id,
    required this.name,
    required this.parentId,
    required this.mimeType,
    this.bytes = const [],
  });

  final String id;
  String name;
  String parentId;
  String mimeType;
  List<int> bytes;
  bool trashed = false;

  Map<String, Object?> toJson() => {
        'id': id,
        'name': name,
        'mimeType': mimeType,
        'size': bytes.length.toString(),
        'modifiedTime': '2026-12-07T12:00:00Z',
        'trashed': trashed,
      };
}

final class _FakeGoogleDriveBackend implements HttpClientAdapter {
  _FakeGoogleDriveBackend({
    this.maxPageSize = 100,
    this.failFirstWith401 = false,
    this.failNextWith429 = false,
  });

  final int maxPageSize;
  bool failFirstWith401;
  bool failNextWith429;
  int rateLimitHits = 0;
  int _seq = 1;

  final Map<String, _FakeDriveItem> _items = {};
  final Map<String,
          ({String? existingId, String parentId, String name, String mime})>
      _sessions = {};

  @override
  void close({bool force = false}) {}

  @override
  Future<ResponseBody> fetch(
    RequestOptions options,
    Stream<Uint8List>? requestStream,
    Future<void>? cancelFuture,
  ) async {
    if (failFirstWith401) {
      failFirstWith401 = false;
      return _jsonResponse(401, {'error': 'expired token'});
    }
    if (failNextWith429) {
      failNextWith429 = false;
      rateLimitHits++;
      return _jsonResponse(429, {'error': 'rate limit'});
    }

    final uri = options.uri;
    final method = options.method.toUpperCase();
    final path = uri.path;

    // Resumable upload completion PUT
    if (method == 'PUT' && path.startsWith('/upload_session/')) {
      final sid = path.substring('/upload_session/'.length);
      final meta = _sessions.remove(sid)!;
      final chunks =
          requestStream == null ? <Uint8List>[] : await requestStream.toList();
      final allBytes = chunks.expand((c) => c).toList();
      final item = meta.existingId != null
          ? (_items[meta.existingId!]!
            ..bytes = allBytes
            ..mimeType = meta.mime)
          : _FakeDriveItem(
              id: 'gd_${_seq++}',
              name: meta.name,
              parentId: meta.parentId,
              mimeType: meta.mime,
              bytes: allBytes,
            );
      _items[item.id] = item;
      return _jsonResponse(200, item.toJson());
    }

    // Resumable upload initiation POST/PATCH
    if (path.startsWith('/upload/drive/v3/files') &&
        uri.queryParameters['uploadType'] == 'resumable') {
      final raw = await _readBodyString(options, requestStream);
      final meta = jsonDecode(raw) as Map<String, dynamic>;
      final sid = 'sess_${_seq++}';
      String? existingId;
      if (method == 'PATCH') {
        existingId = path.split('/').last;
      }
      final parents = (meta['parents'] as List<dynamic>?);
      _sessions[sid] = (
        existingId: existingId,
        parentId: parents?.first as String? ?? 'drive_root_001',
        name: meta['name'] as String,
        mime: meta['mimeType'] as String? ?? 'application/octet-stream',
      );
      return ResponseBody.fromString(
        '',
        200,
        headers: {
          'location': ['https://www.googleapis.com/upload_session/$sid'],
        },
      );
    }

    // Changes API
    if (method == 'GET' && path == '/drive/v3/changes/startPageToken') {
      return _jsonResponse(200, {'startPageToken': 'token_100'});
    }
    if (method == 'GET' && path == '/drive/v3/changes') {
      return _jsonResponse(200, {
        'newStartPageToken': 'token_101',
        'changes': _items.values
            .map((it) => {
                  'fileId': it.id,
                  'removed': it.trashed,
                  'time': '2026-12-07T12:01:00Z',
                  'file': it.toJson(),
                })
            .toList(),
      });
    }

    // Media download
    if (method == 'GET' &&
        path.startsWith('/drive/v3/files/') &&
        uri.queryParameters['alt'] == 'media') {
      final id = path.split('/').last;
      final item = _items[id];
      if (item == null || item.trashed) {
        return _jsonResponse(404, {'error': 'not found'});
      }
      var slice = item.bytes;
      final rangeHeader = options.headers['Range'] as String?;
      if (rangeHeader != null && rangeHeader.startsWith('bytes=')) {
        final parts = rangeHeader.substring(6).split('-');
        final start = int.parse(parts[0]);
        final end = parts[1].isEmpty ? slice.length - 1 : int.parse(parts[1]);
        slice = slice.sublist(start, end + 1);
      }
      return ResponseBody.fromBytes(slice, 200);
    }

    // Files list with pagination
    if (method == 'GET' && path == '/drive/v3/files') {
      final q = uri.queryParameters['q'] ?? '';
      final parentMatch = RegExp(r"'([^']+)' in parents").firstMatch(q);
      final nameMatch = RegExp(r"name = '([^']+)'").firstMatch(q);
      final folderOnly = q.contains(GoogleDriveStorageAdapter.driveFolderMime);

      var matched = _items.values.where((it) {
        if (it.trashed) return false;
        if (parentMatch != null && it.parentId != parentMatch.group(1)) {
          return false;
        }
        if (nameMatch != null && it.name != nameMatch.group(1)) {
          return false;
        }
        if (folderOnly &&
            it.mimeType != GoogleDriveStorageAdapter.driveFolderMime) {
          return false;
        }
        return true;
      }).toList()
        ..sort((a, b) => a.id.compareTo(b.id));

      final offset = int.tryParse(uri.queryParameters['pageToken'] ?? '') ?? 0;
      final page = matched.skip(offset).take(maxPageSize).toList();
      final nextOffset = offset + page.length;
      return _jsonResponse(200, {
        'files': page.map((e) => e.toJson()).toList(),
        if (nextOffset < matched.length) 'nextPageToken': '$nextOffset',
      });
    }

    // Folder creation POST
    if (method == 'POST' && path == '/drive/v3/files') {
      final raw = await _readBodyString(options, requestStream);
      final meta = jsonDecode(raw) as Map<String, dynamic>;
      final item = _FakeDriveItem(
        id: 'gd_${_seq++}',
        name: meta['name'] as String,
        parentId: (meta['parents'] as List<dynamic>).first as String,
        mimeType: meta['mimeType'] as String,
      );
      _items[item.id] = item;
      return _jsonResponse(200, item.toJson());
    }

    // Move / Rename / Trash PATCH
    if (method == 'PATCH' && path.startsWith('/drive/v3/files/')) {
      final id = path.split('/').last;
      final item = _items[id];
      if (item == null) return _jsonResponse(404, {'error': 'not found'});
      final raw = await _readBodyString(options, requestStream);
      final meta = jsonDecode(raw) as Map<String, dynamic>;
      if (meta['name'] is String) item.name = meta['name'] as String;
      if (meta['trashed'] is bool) item.trashed = meta['trashed'] as bool;
      final addParent = uri.queryParameters['addParents'];
      if (addParent != null && addParent.isNotEmpty) item.parentId = addParent;
      return _jsonResponse(200, item.toJson());
    }

    return _jsonResponse(404, {'error': 'unhandled $method $path'});
  }

  Future<String> _readBodyString(
      RequestOptions opts, Stream<Uint8List>? stream) async {
    if (opts.data is String) return opts.data as String;
    if (stream == null) return '{}';
    final bytes = (await stream.toList()).expand((c) => c).toList();
    return utf8.decode(bytes);
  }

  ResponseBody _jsonResponse(int status, Map<String, Object?> body) =>
      ResponseBody.fromString(
        jsonEncode(body),
        status,
        headers: const {
          Headers.contentTypeHeader: ['application/json; charset=utf-8'],
        },
      );
}

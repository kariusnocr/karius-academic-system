import 'dart:async';
import 'dart:convert';
import 'dart:math';

import 'package:dio/dio.dart';
import 'package:kas_core/kas_core.dart';
import 'package:kas_domain/kas_domain.dart';

import 'storage_adapter.dart';

/// OAuth 2.0 PKCE access-token provider contract (`ADR-004`, `ADR-009`).
///
/// Never hardcodes tokens or client secrets; implementations load/refresh tokens via OS SecretStore.
abstract interface class GoogleDriveAuthProvider {
  Future<String> getAccessToken();
  Future<String> refreshAccessToken();
}

/// Priority Cloud Storage Adapter #1: Google Drive API v3 (`ADR-009`, Owner Decision #5).
///
/// Features:
/// - Full `nextPageToken` pagination on `files.list` (never truncates large folders)
/// - Exponential backoff with jitter on `HTTP 429 / 5xx` + automatic single-retry on `HTTP 401` token refresh
/// - Streaming downloads (`ResponseType.stream` with optional HTTP `Range`)
/// - Resumable streaming uploads (`uploadType=resumable`, no full-file buffering required)
/// - Google Drive Changes API (`changes/startPageToken` & `changes.list`) for incremental sync
/// - Safe `quarantine` via `trashed: true` (never permanently deletes user files)
/// - Strict secret redaction on all logged/surfaced error messages (`KasLogRedactor`)
final class GoogleDriveStorageAdapter implements StorageAdapter {
  GoogleDriveStorageAdapter({
    required this.rootFolderId,
    required GoogleDriveAuthProvider authProvider,
    Dio? dio,
    this.maxRetries = 4,
    this.baseBackoff = const Duration(milliseconds: 250),
    Random? random,
  })  : _authProvider = authProvider,
        _random = random ?? Random(),
        _dio = dio ??
            Dio(
              BaseOptions(
                connectTimeout: const Duration(seconds: 20),
                receiveTimeout: const Duration(seconds: 60),
                sendTimeout: const Duration(seconds: 60),
                headers: const {'Accept-Encoding': 'gzip'},
              ),
            );

  static const String driveFolderMime = 'application/vnd.google-apps.folder';
  static const String apiBaseUrl = 'https://www.googleapis.com/drive/v3';
  static const String uploadBaseUrl =
      'https://www.googleapis.com/upload/drive/v3';

  final String rootFolderId;
  final GoogleDriveAuthProvider _authProvider;
  final Dio _dio;
  final int maxRetries;
  final Duration baseBackoff;
  final Random _random;

  @override
  VaultBackendKind get backendKind => VaultBackendKind.googleDrive;

  @override
  StorageCapabilities get capabilities => const StorageCapabilities(
        supportsStreaming: true,
        supportsChangesFeed: true,
        supportsTrash: true,
        supportsRangeRead: true,
        isCaseSensitive: true,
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
      final parentId = baseRel.isEmpty
          ? rootFolderId
          : (await _resolvePathToId(baseRel, cancelToken: cancelToken))?.id;
      if (parentId == null) {
        return Err(KasNotFoundFailure('Drive folder not found: $baseRel'));
      }

      final out = <VaultEntry>[];
      await _listFolderRecursive(
        folderId: parentId,
        baseRel: baseRel,
        recursive: recursive,
        cancelToken: cancelToken,
        out: out,
      );
      if (cancelToken?.isCancelled ?? false) {
        return const Err(KasCancelledFailure());
      }
      out.sort((a, b) => a.relPath.compareTo(b.relPath));
      return Ok(out);
    } on KasFailure catch (f) {
      return Err(f);
    } on Object catch (e) {
      return Err(_wrapError('Drive list failed for "$baseRel"', e));
    }
  }

  Future<void> _listFolderRecursive({
    required String folderId,
    required String baseRel,
    required bool recursive,
    required KasCancellationToken? cancelToken,
    required List<VaultEntry> out,
  }) async {
    String? pageToken;
    do {
      if (cancelToken?.isCancelled ?? false) return;
      final resp = await _sendWithRetry<Map<String, dynamic>>(
        method: 'GET',
        url: '$apiBaseUrl/files',
        queryParameters: {
          'q':
              "'${_escapeDriveQuery(folderId)}' in parents and trashed = false",
          'fields':
              'nextPageToken,files(id,name,mimeType,size,modifiedTime,md5Checksum,sha256Checksum)',
          'pageSize': 1000,
          if (pageToken != null) 'pageToken': pageToken,
          'supportsAllDrives': true,
          'includeItemsFromAllDrives': true,
        },
        cancelToken: cancelToken,
      );

      final files = (resp['files'] as List<dynamic>? ?? const <dynamic>[])
          .cast<Map<String, dynamic>>();
      for (final fileJson in files) {
        final name = fileJson['name'] as String;
        final childRel = baseRel.isEmpty ? name : '$baseRel/$name';
        final entry = _entryFromDriveJson(fileJson, relPath: childRel);
        out.add(entry);
        if (recursive && entry.isFolder) {
          await _listFolderRecursive(
            folderId: entry.id,
            baseRel: childRel,
            recursive: true,
            cancelToken: cancelToken,
            out: out,
          );
        }
      }
      pageToken = resp['nextPageToken'] as String?;
    } while (pageToken != null && pageToken.isNotEmpty);
  }

  @override
  Future<Result<VaultEntry>> stat(String relPath) async {
    final normRes = StoragePathNormalizer.normalize(relPath);
    if (normRes.isErr) return Err(normRes.failureOrNull!);
    final norm = normRes.valueOrNull!;
    try {
      final entry = await _resolvePathToId(norm);
      if (entry == null) {
        return Err(KasNotFoundFailure('Drive entry not found: $norm'));
      }
      return Ok(entry);
    } on KasFailure catch (f) {
      return Err(f);
    } on Object catch (e) {
      return Err(_wrapError('Drive stat failed for "$norm"', e));
    }
  }

  @override
  Stream<List<int>> openRead(String relPath, {int? start, int? end}) async* {
    final normRes = StoragePathNormalizer.normalize(relPath);
    if (normRes.isErr) {
      throw normRes.failureOrNull!;
    }
    final norm = normRes.valueOrNull!;
    final entry = await _resolvePathToId(norm);
    if (entry == null) {
      throw KasNotFoundFailure('Drive file not found: $norm');
    }

    final headers = <String, Object?>{};
    if (start != null || end != null) {
      final s = start ?? 0;
      final e = end != null ? '${end - 1}' : '';
      headers['Range'] = 'bytes=$s-$e';
    }

    final token = await _authProvider.getAccessToken();
    headers['Authorization'] = 'Bearer $token';

    final response = await _dio.get<ResponseBody>(
      '$apiBaseUrl/files/${Uri.encodeComponent(entry.id)}',
      queryParameters: const {'alt': 'media', 'supportsAllDrives': true},
      options: Options(
        responseType: ResponseType.stream,
        headers: headers,
      ),
    );
    final stream = response.data?.stream;
    if (stream == null) return;
    await for (final chunk in stream) {
      yield chunk;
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
      final existing = await _resolvePathToId(norm, cancelToken: cancelToken);
      if (existing != null && !overwrite) {
        return Err(
          KasValidationFailure(
            'Drive file already exists and overwrite=false: $norm',
            code: 'ALREADY_EXISTS',
          ),
        );
      }

      final parentRel = StoragePathNormalizer.parentOf(norm);
      final fileName = StoragePathNormalizer.basenameOf(norm);
      final parentId = parentRel.isEmpty
          ? rootFolderId
          : await _ensureFolderHierarchy(parentRel, cancelToken: cancelToken);

      final effectiveMime = mimeType ?? 'application/octet-stream';

      // Initiate Drive resumable upload session (metadata only).
      final initUrl = existing != null
          ? '$uploadBaseUrl/files/${Uri.encodeComponent(existing.id)}'
          : '$uploadBaseUrl/files';
      final initMethod = existing != null ? 'PATCH' : 'POST';
      final initMetadata = existing != null
          ? <String, Object?>{'name': fileName, 'mimeType': effectiveMime}
          : <String, Object?>{
              'name': fileName,
              'mimeType': effectiveMime,
              'parents': [parentId],
            };

      final initResp = await _sendRawWithRetry(
        method: initMethod,
        url: initUrl,
        queryParameters: const {
          'uploadType': 'resumable',
          'supportsAllDrives': true
        },
        data: jsonEncode(initMetadata),
        extraHeaders: {
          'Content-Type': 'application/json; charset=UTF-8',
          'X-Upload-Content-Type': effectiveMime,
        },
        cancelToken: cancelToken,
      );

      final uploadUri = initResp.headers.value('location');
      if (uploadUri == null || uploadUri.isEmpty) {
        return const Err(
          KasStorageFailure(
            'Drive resumable upload did not return Location header',
            code: 'DRIVE_UPLOAD_INIT_FAILED',
          ),
        );
      }

      // Stream payload directly to the resumable session URI (no full-file copy).
      final uploadResp = await _sendRawWithRetry(
        method: 'PUT',
        url: uploadUri,
        data: data,
        extraHeaders: {'Content-Type': effectiveMime},
        cancelToken: cancelToken,
      );

      final body = uploadResp.data is String
          ? jsonDecode(uploadResp.data as String) as Map<String, dynamic>
          : (uploadResp.data as Map<String, dynamic>);
      return Ok(_entryFromDriveJson(body, relPath: norm));
    } on KasFailure catch (f) {
      return Err(f);
    } on Object catch (e) {
      return Err(_wrapError('Drive writeStream failed for "$norm"', e));
    }
  }

  @override
  Future<Result<VaultEntry>> createFolder(String relPath) async {
    final normRes = StoragePathNormalizer.normalize(relPath);
    if (normRes.isErr) return Err(normRes.failureOrNull!);
    final norm = normRes.valueOrNull!;
    try {
      await _ensureFolderHierarchy(norm);
      final created = await _resolvePathToId(norm);
      if (created == null) {
        return Err(KasStorageFailure(
            'Drive folder creation could not be verified: $norm'));
      }
      return Ok(created);
    } on KasFailure catch (f) {
      return Err(f);
    } on Object catch (e) {
      return Err(_wrapError('Drive createFolder failed for "$norm"', e));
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
    final fromNorm = fromRes.valueOrNull!;
    final toNorm = toRes.valueOrNull!;

    try {
      final src = await _resolvePathToId(fromNorm);
      if (src == null) {
        return Err(
            KasNotFoundFailure('Drive move source not found: $fromNorm'));
      }
      final existingDst = await _resolvePathToId(toNorm);
      if (existingDst != null && !overwrite) {
        return Err(
          KasValidationFailure(
            'Drive move destination exists and overwrite=false: $toNorm',
            code: 'ALREADY_EXISTS',
          ),
        );
      }

      final oldParentRel = StoragePathNormalizer.parentOf(fromNorm);
      final newParentRel = StoragePathNormalizer.parentOf(toNorm);
      final newName = StoragePathNormalizer.basenameOf(toNorm);

      final oldParentId = oldParentRel.isEmpty
          ? rootFolderId
          : (await _resolvePathToId(oldParentRel))?.id ?? rootFolderId;
      final newParentId = newParentRel.isEmpty
          ? rootFolderId
          : await _ensureFolderHierarchy(newParentRel);

      final query = <String, Object?>{
        'fields':
            'id,name,mimeType,size,modifiedTime,md5Checksum,sha256Checksum',
        'supportsAllDrives': true,
        if (oldParentId != newParentId) 'addParents': newParentId,
        if (oldParentId != newParentId) 'removeParents': oldParentId,
      };

      final updated = await _sendWithRetry<Map<String, dynamic>>(
        method: 'PATCH',
        url: '$apiBaseUrl/files/${Uri.encodeComponent(src.id)}',
        queryParameters: query,
        data: jsonEncode({'name': newName}),
        extraHeaders: const {'Content-Type': 'application/json; charset=UTF-8'},
      );
      return Ok(_entryFromDriveJson(updated, relPath: toNorm));
    } on KasFailure catch (f) {
      return Err(f);
    } on Object catch (e) {
      return Err(
          _wrapError('Drive move failed from "$fromNorm" to "$toNorm"', e));
    }
  }

  @override
  Future<Result<String>> quarantine(String relPath) async {
    final normRes = StoragePathNormalizer.normalize(relPath);
    if (normRes.isErr) return Err(normRes.failureOrNull!);
    final norm = normRes.valueOrNull!;

    try {
      final src = await _resolvePathToId(norm);
      if (src == null) {
        return Err(
            KasNotFoundFailure('Drive quarantine target not found: $norm'));
      }
      await _sendWithRetry<Map<String, dynamic>>(
        method: 'PATCH',
        url: '$apiBaseUrl/files/${Uri.encodeComponent(src.id)}',
        queryParameters: const {'supportsAllDrives': true},
        data: jsonEncode({'trashed': true}),
        extraHeaders: const {'Content-Type': 'application/json; charset=UTF-8'},
      );
      return Ok('trash:${src.id}:$norm');
    } on KasFailure catch (f) {
      return Err(f);
    } on Object catch (e) {
      return Err(_wrapError('Drive quarantine failed for "$norm"', e));
    }
  }

  @override
  Future<Result<ChangesFeedPage>> listChanges({
    String? pageToken,
    int pageSize = 200,
  }) async {
    try {
      var token = pageToken;
      if (token == null || token.isEmpty) {
        final startResp = await _sendWithRetry<Map<String, dynamic>>(
          method: 'GET',
          url: '$apiBaseUrl/changes/startPageToken',
          queryParameters: const {'supportsAllDrives': true},
        );
        return Ok(
          ChangesFeedPage(
            events: const [],
            newStartPageToken: startResp['startPageToken'] as String?,
          ),
        );
      }

      final resp = await _sendWithRetry<Map<String, dynamic>>(
        method: 'GET',
        url: '$apiBaseUrl/changes',
        queryParameters: {
          'pageToken': token,
          'pageSize': pageSize,
          'fields':
              'nextPageToken,newStartPageToken,changes(fileId,removed,time,file(id,name,mimeType,size,modifiedTime,trashed,md5Checksum,sha256Checksum))',
          'supportsAllDrives': true,
          'includeItemsFromAllDrives': true,
        },
      );

      final rawChanges =
          (resp['changes'] as List<dynamic>? ?? const <dynamic>[])
              .cast<Map<String, dynamic>>();
      final events = rawChanges.map((c) {
        final fileJson = c['file'] as Map<String, dynamic>?;
        final isRemoved = (c['removed'] as bool? ?? false) ||
            (fileJson?['trashed'] as bool? ?? false);
        final timeRaw = c['time'] as String?;
        return StorageChangeEvent(
          entryId: c['fileId'] as String,
          removed: isRemoved,
          entry: fileJson == null
              ? null
              : _entryFromDriveJson(fileJson,
                  relPath: fileJson['name'] as String? ?? ''),
          changedAtUtc:
              timeRaw == null ? null : DateTime.tryParse(timeRaw)?.toUtc(),
        );
      }).toList(growable: false);

      return Ok(
        ChangesFeedPage(
          events: events,
          nextPageToken: resp['nextPageToken'] as String?,
          newStartPageToken: resp['newStartPageToken'] as String?,
        ),
      );
    } on KasFailure catch (f) {
      return Err(f);
    } on Object catch (e) {
      return Err(_wrapError('Drive listChanges failed', e));
    }
  }

  Future<VaultEntry?> _resolvePathToId(
    String normalizedRelPath, {
    KasCancellationToken? cancelToken,
  }) async {
    var parentId = rootFolderId;
    VaultEntry? current;
    final segments = normalizedRelPath.split('/');
    final built = <String>[];

    for (final segment in segments) {
      built.add(segment);
      final resp = await _sendWithRetry<Map<String, dynamic>>(
        method: 'GET',
        url: '$apiBaseUrl/files',
        queryParameters: {
          'q': "'${_escapeDriveQuery(parentId)}' in parents and "
              "name = '${_escapeDriveQuery(segment)}' and trashed = false",
          'fields':
              'files(id,name,mimeType,size,modifiedTime,md5Checksum,sha256Checksum)',
          'pageSize': 2,
          'supportsAllDrives': true,
          'includeItemsFromAllDrives': true,
        },
        cancelToken: cancelToken,
      );
      final files = (resp['files'] as List<dynamic>? ?? const <dynamic>[])
          .cast<Map<String, dynamic>>();
      if (files.isEmpty) return null;
      current = _entryFromDriveJson(files.first, relPath: built.join('/'));
      parentId = current.id;
    }
    return current;
  }

  Future<String> _ensureFolderHierarchy(
    String normalizedRelPath, {
    KasCancellationToken? cancelToken,
  }) async {
    var parentId = rootFolderId;
    for (final segment in normalizedRelPath.split('/')) {
      final resp = await _sendWithRetry<Map<String, dynamic>>(
        method: 'GET',
        url: '$apiBaseUrl/files',
        queryParameters: {
          'q': "'${_escapeDriveQuery(parentId)}' in parents and "
              "name = '${_escapeDriveQuery(segment)}' and "
              "mimeType = '$driveFolderMime' and trashed = false",
          'fields': 'files(id,name,mimeType)',
          'pageSize': 2,
          'supportsAllDrives': true,
          'includeItemsFromAllDrives': true,
        },
        cancelToken: cancelToken,
      );
      final files = (resp['files'] as List<dynamic>? ?? const <dynamic>[])
          .cast<Map<String, dynamic>>();
      if (files.isNotEmpty) {
        parentId = files.first['id'] as String;
      } else {
        final created = await _sendWithRetry<Map<String, dynamic>>(
          method: 'POST',
          url: '$apiBaseUrl/files',
          queryParameters: const {
            'fields': 'id,name,mimeType',
            'supportsAllDrives': true
          },
          data: jsonEncode({
            'name': segment,
            'mimeType': driveFolderMime,
            'parents': [parentId],
          }),
          extraHeaders: const {
            'Content-Type': 'application/json; charset=UTF-8'
          },
          cancelToken: cancelToken,
        );
        parentId = created['id'] as String;
      }
    }
    return parentId;
  }

  Future<T> _sendWithRetry<T>({
    required String method,
    required String url,
    Map<String, Object?>? queryParameters,
    Object? data,
    Map<String, Object?> extraHeaders = const {},
    KasCancellationToken? cancelToken,
  }) async {
    final resp = await _sendRawWithRetry(
      method: method,
      url: url,
      queryParameters: queryParameters,
      data: data,
      extraHeaders: extraHeaders,
      cancelToken: cancelToken,
    );
    final payload = resp.data;
    if (payload is T) return payload;
    if (payload is String) return jsonDecode(payload) as T;
    throw KasStorageFailure(
        'Unexpected Drive JSON payload type: ${payload.runtimeType}');
  }

  Future<Response<dynamic>> _sendRawWithRetry({
    required String method,
    required String url,
    Map<String, Object?>? queryParameters,
    Object? data,
    Map<String, Object?> extraHeaders = const {},
    KasCancellationToken? cancelToken,
  }) async {
    var token = await _authProvider.getAccessToken();
    var refreshedAuth = false;

    for (var attempt = 0; attempt <= maxRetries; attempt++) {
      if (cancelToken?.isCancelled ?? false) {
        throw const KasCancelledFailure();
      }
      final dioCancel = CancelToken();
      cancelToken?.addListener(() {
        if (!dioCancel.isCancelled) {
          dioCancel.cancel('cancelled by KasCancellationToken');
        }
      });

      try {
        return await _dio.request<dynamic>(
          url,
          data: data,
          queryParameters: queryParameters,
          cancelToken: dioCancel,
          options: Options(
            method: method,
            headers: {
              ...extraHeaders,
              'Authorization': 'Bearer $token',
            },
          ),
        );
      } on DioException catch (e) {
        if (CancelToken.isCancel(e)) {
          throw const KasCancelledFailure();
        }
        final status = e.response?.statusCode ?? 0;
        if (status == 401 && !refreshedAuth) {
          refreshedAuth = true;
          token = await _authProvider.refreshAccessToken();
          continue;
        }
        final retryable = status == 429 || (status >= 500 && status <= 599);
        if (retryable && attempt < maxRetries) {
          final jitterMs = _random.nextInt(50);
          final delayMs =
              baseBackoff.inMilliseconds * (1 << attempt) + jitterMs;
          await Future<void>.delayed(Duration(milliseconds: delayMs));
          continue;
        }
        throw KasStorageFailure(
          KasLogRedactor.redact(
              'Google Drive HTTP $status on $method $url: ${e.message ?? e}'),
          code: status == 404 ? 'NOT_FOUND' : 'DRIVE_HTTP_$status',
          cause: e,
        );
      }
    }

    throw const KasStorageFailure('Google Drive request exhausted retries',
        code: 'DRIVE_RETRY_EXHAUSTED');
  }

  static VaultEntry _entryFromDriveJson(
    Map<String, dynamic> map, {
    required String relPath,
  }) {
    final mime = (map['mimeType'] as String?) ?? 'application/octet-stream';
    final isFolder = mime == driveFolderMime;
    final sizeRaw = map['size'];
    final sizeBytes = sizeRaw is int
        ? sizeRaw
        : (sizeRaw is String ? (int.tryParse(sizeRaw) ?? 0) : 0);
    final modRaw = map['modifiedTime'] as String?;
    return VaultEntry(
      id: map['id'] as String,
      relPath: relPath,
      name:
          (map['name'] as String?) ?? StoragePathNormalizer.basenameOf(relPath),
      isFolder: isFolder,
      mimeType: mime,
      sizeBytes: isFolder ? 0 : sizeBytes,
      modifiedAtUtc: modRaw == null ? null : DateTime.tryParse(modRaw)?.toUtc(),
      contentHash:
          (map['sha256Checksum'] as String?) ?? (map['md5Checksum'] as String?),
    );
  }

  static String _escapeDriveQuery(String raw) =>
      raw.replaceAll('\\', r'\\').replaceAll("'", r"\'");

  static KasFailure _wrapError(String context, Object err) => KasStorageFailure(
        KasLogRedactor.redact('$context: $err'),
        code: 'DRIVE_ERROR',
        cause: err,
      );
}

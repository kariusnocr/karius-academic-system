import 'dart:convert';
import 'dart:io';
import 'dart:math';
import 'dart:typed_data';

import 'package:crypto/crypto.dart';
import 'package:kas_core/kas_core.dart';

import 'lan_pairing.dart';
import 'sync_oplog_engine.dart';

final class LanDeltaExchangeResult {
  const LanDeltaExchangeResult({
    required this.pushedOps,
    required this.pulledOps,
    required this.quarantinedSkewOps,
    required this.fsrsReplayedCards,
  });

  final int pushedOps;
  final int pulledOps;
  final int quarantinedSkewOps;
  final int fsrsReplayedCards;
}

final class LanBlobUploadResult {
  const LanBlobUploadResult({
    required this.relPath,
    required this.totalBytes,
    required this.sha256Hex,
    required this.chunksTransferred,
    required this.resumedFromOffset,
  });

  final String relPath;
  final int totalBytes;
  final String sha256Hex;
  final int chunksTransferred;
  final int resumedFromOffset;
}

/// Computes the canonical lowercase SHA-256 fingerprint of an [X509Certificate]'s DER bytes.
String certificateSha256Fingerprint(X509Certificate cert) =>
    sha256.convert(cert.der).toString().toLowerCase();

/// TLS 1.3 LAN Sync HTTPS Server (`ADR-011`):
/// - Strictly encrypted over TLS (`HttpServer.bindSecure`) with per-device certificate.
/// - One-time PAKE PIN pairing (`/api/sync/v2/pair/challenge` & `/api/sync/v2/pair/verify`).
/// - Authenticated bidirectional HLC/CRDT delta exchange (`/api/sync/v2/delta/exchange`).
/// - Chunked streaming file upload with per-chunk SHA-256 verification, `.kas.part` resume,
///   path-traversal jail, and atomic `rename` (`/api/sync/v2/blob/status`, `/chunk`, `/commit`).
final class LanSyncServer {
  LanSyncServer._({
    required HttpServer server,
    required this.syncEngine,
    required this.pairingManager,
    required this.vaultRoot,
  }) : _server = server;

  final HttpServer _server;
  final SyncOplogEngine syncEngine;
  final LanPairingManager pairingManager;
  final Directory vaultRoot;

  int get port => _server.port;
  String get host => _server.address.address;

  static Future<LanSyncServer> startTls({
    required SyncOplogEngine syncEngine,
    required Directory vaultRoot,
    required SecurityContext securityContext,
    required String certFingerprintSha256,
    InternetAddress? bindAddress,
    int port = 0,
    LanPairingManager? pairingManager,
  }) async {
    final server = await HttpServer.bindSecure(
      bindAddress ?? InternetAddress.loopbackIPv4,
      port,
      securityContext,
    );
    final mgr = pairingManager ??
        LanPairingManager(
          serverCertFingerprintSha256: certFingerprintSha256.toLowerCase(),
        );
    final instance = LanSyncServer._(
      server: server,
      syncEngine: syncEngine,
      pairingManager: mgr,
      vaultRoot: vaultRoot,
    );
    instance._listen();
    return instance;
  }

  void _listen() {
    _server.listen((req) async {
      try {
        await _handleRequest(req);
      } on Object catch (e) {
        final safe = KasLogRedactor.redact('$e');
        await _writeJson(req.response, HttpStatus.internalServerError, {
          'ok': false,
          'error_code': 'LAN_SYNC_SERVER_ERROR',
          'error_message': safe,
        });
      }
    });
  }

  Future<void> close({bool force = true}) => _server.close(force: force);

  Future<void> _handleRequest(HttpRequest req) async {
    final path = req.uri.path;
    final method = req.method.toUpperCase();

    if (method == 'POST' && path == '/api/sync/v2/pair/challenge') {
      final body = await _readJsonBody(req);
      final sid = (body['session_id'] as String? ?? '').trim();
      final res = pairingManager.getChallenge(sid);
      if (res.isErr) {
        await _writeJson(req.response, HttpStatus.forbidden, {
          'ok': false,
          'error_code': res.failureOrNull!.code,
          'error_message': res.failureOrNull!.message,
        });
        return;
      }
      await _writeJson(req.response, HttpStatus.ok, {
        'ok': true,
        'challenge': res.valueOrNull,
      });
      return;
    }

    if (method == 'POST' && path == '/api/sync/v2/pair/verify') {
      final body = await _readJsonBody(req);
      final res = pairingManager.verifyAndConsume(
        sessionId: (body['session_id'] as String? ?? '').trim(),
        clientDeviceId: (body['client_device_id'] as String? ?? '').trim(),
        clientDeviceName:
            (body['client_device_name'] as String? ?? 'Peer').trim(),
        clientNonceHex: (body['client_nonce'] as String? ?? '').trim(),
        clientProofHex: (body['client_proof'] as String? ?? '').trim(),
      );
      if (res.isErr) {
        await _writeJson(req.response, HttpStatus.unauthorized, {
          'ok': false,
          'error_code': res.failureOrNull!.code,
          'error_message': res.failureOrNull!.message,
        });
        return;
      }
      final paired = res.valueOrNull!;
      await _writeJson(req.response, HttpStatus.ok, {
        'ok': true,
        'server_device_id': syncEngine.deviceId,
        'session_token': paired.sessionToken,
        'cert_sha256': paired.pinnedCertFingerprintSha256,
      });
      return;
    }

    // All sync & blob routes require a valid paired Bearer session token.
    final peer = pairingManager.authenticateBearer(
      req.headers.value(HttpHeaders.authorizationHeader),
    );
    if (peer == null) {
      await _writeJson(req.response, HttpStatus.unauthorized, {
        'ok': false,
        'error_code': 'UNAUTHORIZED',
        'error_message': 'Valid paired Bearer token required.',
      });
      return;
    }

    if (method == 'POST' && path == '/api/sync/v2/delta/exchange') {
      final body = await _readJsonBody(req);
      final rawOps = (body['ops'] as List<dynamic>? ?? const []);
      final incomingOps = [
        for (final item in rawOps)
          SyncOp.fromJson(item as Map<String, dynamic>),
      ];

      // 1. Export server's outbound ops for this peer BEFORE applying incoming ops,
      //    so we don't echo back ops just received from this peer.
      final serverOutbound = await syncEngine.exportDeltaForPeer(peer.deviceId);
      final applyReport = await syncEngine.applyRemoteOps(
        incomingOps,
        peerId: peer.deviceId,
      );

      // Advance server's outbound watermark once response is emitted.
      if (serverOutbound.isNotEmpty) {
        await syncEngine.ackPushedWatermark(
          peer.deviceId,
          serverOutbound.last.hlc,
        );
      }

      await _writeJson(req.response, HttpStatus.ok, {
        'ok': true,
        'server_device_id': syncEngine.deviceId,
        'applied': {
          'inserted_ops': applyReport.insertedOps,
          'duplicate_ops': applyReport.duplicateOps,
          'quarantined_skew_ops': applyReport.quarantinedSkewOps,
          'fsrs_replayed_cards': applyReport.fsrsReplayedCards,
        },
        'ops': [for (final op in serverOutbound) op.toJson()],
      });
      return;
    }

    if (method == 'GET' && path == '/api/sync/v2/blob/status') {
      final relPath = req.uri.queryParameters['path'] ?? '';
      final partRes = _resolvePartFile(relPath);
      if (partRes.isErr) {
        await _writeJson(req.response, HttpStatus.badRequest, {
          'ok': false,
          'error_code': partRes.failureOrNull!.code,
          'error_message': partRes.failureOrNull!.message,
        });
        return;
      }
      final partFile = partRes.valueOrNull!;
      final existingLen = partFile.existsSync() ? partFile.lengthSync() : 0;
      await _writeJson(req.response, HttpStatus.ok, {
        'ok': true,
        'received_bytes': existingLen,
      });
      return;
    }

    if (method == 'PUT' && path == '/api/sync/v2/blob/chunk') {
      final relPath = req.uri.queryParameters['path'] ?? '';
      final offset =
          int.tryParse(req.uri.queryParameters['offset'] ?? '') ?? -1;
      final expectedChunkSha =
          (req.headers.value('x-kas-chunk-sha256') ?? '').trim().toLowerCase();
      if (offset < 0 || expectedChunkSha.isEmpty) {
        await _writeJson(req.response, HttpStatus.badRequest, {
          'ok': false,
          'error_code': 'INVALID_CHUNK_HEADERS',
          'error_message': 'Missing valid offset or x-kas-chunk-sha256 header.',
        });
        return;
      }

      final partRes = _resolvePartFile(relPath);
      if (partRes.isErr) {
        await _writeJson(req.response, HttpStatus.badRequest, {
          'ok': false,
          'error_code': partRes.failureOrNull!.code,
          'error_message': partRes.failureOrNull!.message,
        });
        return;
      }
      final partFile = partRes.valueOrNull!;
      await partFile.parent.create(recursive: true);

      final bytesBuilder = BytesBuilder(copy: false);
      await for (final chunk in req) {
        bytesBuilder.add(chunk);
      }
      final chunkBytes = bytesBuilder.takeBytes();
      final actualSha = sha256.convert(chunkBytes).toString().toLowerCase();
      if (actualSha != expectedChunkSha) {
        await _writeJson(req.response, HttpStatus.badRequest, {
          'ok': false,
          'error_code': 'CHUNK_CHECKSUM_MISMATCH',
          'error_message': 'Per-chunk SHA-256 verification failed.',
        });
        return;
      }

      final raf = await partFile.open(mode: FileMode.writeOnlyAppend);
      try {
        final curLen = await raf.length();
        if (offset > curLen) {
          await _writeJson(req.response, HttpStatus.conflict, {
            'ok': false,
            'error_code': 'CHUNK_OFFSET_GAP',
            'error_message':
                'Offset $offset exceeds current part length $curLen.',
          });
          return;
        }
        await raf.setPosition(offset);
        await raf.writeFrom(chunkBytes);
        await raf.flush();
      } finally {
        await raf.close();
      }

      await _writeJson(req.response, HttpStatus.ok, {
        'ok': true,
        'written_bytes': chunkBytes.length,
        'next_offset': offset + chunkBytes.length,
      });
      return;
    }

    if (method == 'POST' && path == '/api/sync/v2/blob/commit') {
      final body = await _readJsonBody(req);
      final relPath = (body['path'] as String? ?? '').trim();
      final expectedSha =
          (body['sha256'] as String? ?? '').trim().toLowerCase();
      final partRes = _resolvePartFile(relPath);
      final targetRes = _resolveTargetFile(relPath);
      if (partRes.isErr || targetRes.isErr) {
        await _writeJson(req.response, HttpStatus.badRequest, {
          'ok': false,
          'error_code': 'INVALID_VAULT_PATH',
          'error_message': 'Path escapes vault boundary.',
        });
        return;
      }
      final partFile = partRes.valueOrNull!;
      final targetFile = targetRes.valueOrNull!;
      if (!partFile.existsSync()) {
        await _writeJson(req.response, HttpStatus.notFound, {
          'ok': false,
          'error_code': 'PART_NOT_FOUND',
          'error_message': 'Staging .kas.part file does not exist.',
        });
        return;
      }

      // Stream-hash the staged .kas.part file (zero full-file RAM buffering).
      final digest = await sha256.bind(partFile.openRead()).first;
      final actualSha = digest.toString().toLowerCase();
      if (expectedSha.isNotEmpty && actualSha != expectedSha) {
        await _writeJson(req.response, HttpStatus.badRequest, {
          'ok': false,
          'error_code': 'FILE_CHECKSUM_MISMATCH',
          'error_message':
              'Full-file SHA-256 verification failed before atomic commit.',
        });
        return;
      }

      await targetFile.parent.create(recursive: true);
      await partFile.rename(targetFile.path);
      final size = await targetFile.length();
      await _writeJson(req.response, HttpStatus.ok, {
        'ok': true,
        'path': relPath,
        'size_bytes': size,
        'sha256': actualSha,
      });
      return;
    }

    await _writeJson(req.response, HttpStatus.notFound, {
      'ok': false,
      'error_code': 'NOT_FOUND',
      'error_message': 'Unknown LAN Sync route: $method $path',
    });
  }

  Result<File> _resolveTargetFile(String relPath) {
    final norm = relPath.replaceAll('\\', '/').trim();
    if (norm.isEmpty ||
        norm.startsWith('/') ||
        norm.split('/').contains('..') ||
        norm.contains('\u0000')) {
      return const Err(
        KasPermissionFailure(
          'Relative sync path violates vault jail.',
          code: 'PATH_TRAVERSAL_BLOCKED',
        ),
      );
    }
    final rootCanonical = vaultRoot.absolute.path;
    final candidate =
        File('$rootCanonical${Platform.pathSeparator}$norm').absolute;
    if (!candidate.path.startsWith(rootCanonical)) {
      return const Err(
        KasPermissionFailure(
          'Resolved path escapes vault root.',
          code: 'PATH_TRAVERSAL_BLOCKED',
        ),
      );
    }
    return Ok(candidate);
  }

  Result<File> _resolvePartFile(String relPath) {
    final target = _resolveTargetFile(relPath);
    if (target.isErr) return target;
    final f = target.valueOrNull!;
    return Ok(File('${f.path}.kas.part'));
  }

  static Future<Map<String, dynamic>> _readJsonBody(HttpRequest req) async {
    final raw = await utf8.decoder.bind(req).join();
    if (raw.trim().isEmpty) return const {};
    final decoded = jsonDecode(raw);
    return decoded is Map<String, dynamic> ? decoded : const {};
  }

  static Future<void> _writeJson(
    HttpResponse resp,
    int statusCode,
    Map<String, Object?> payload,
  ) async {
    resp.statusCode = statusCode;
    resp.headers.contentType = ContentType.json;
    resp.write(jsonEncode(payload));
    await resp.close();
  }
}

/// TLS 1.3 LAN Sync Client with strict SHA-256 certificate pinning (`ADR-011`).
///
/// Any certificate whose DER SHA-256 fingerprint does NOT exactly match
/// [expectedServerCertSha256] is rejected immediately (preventing LAN MITM attacks).
final class LanSyncClient {
  LanSyncClient({
    required this.host,
    required this.port,
    required this.expectedServerCertSha256,
    this.timeout = const Duration(seconds: 30),
  });

  final String host;
  final int port;
  final String expectedServerCertSha256;
  final Duration timeout;

  HttpClient _buildPinnedClient() {
    final expected = expectedServerCertSha256.trim().toLowerCase();
    final client = HttpClient()..connectionTimeout = timeout;
    client.badCertificateCallback = (X509Certificate cert, String h, int p) {
      final actual = certificateSha256Fingerprint(cert);
      return LanPairingManager.constantTimeEquals(actual, expected);
    };
    return client;
  }

  /// Performs one-time PAKE PIN pairing over pinned TLS (never sends plaintext PIN).
  Future<Result<({String serverDeviceId, String sessionToken})>> pairWithPin({
    required String sessionId,
    required String pin,
    required String clientDeviceId,
    required String clientDeviceName,
  }) async {
    final challengeRes = await _postJson(
      '/api/sync/v2/pair/challenge',
      body: {'session_id': sessionId},
    );
    if (challengeRes.isErr) return Err(challengeRes.failureOrNull!);

    final ch = (challengeRes.valueOrNull!['challenge'] as Map<String, dynamic>);
    final salt = ch['salt'] as String;
    final serverNonce = ch['server_nonce'] as String;
    final certSha = (ch['cert_sha256'] as String).toLowerCase();
    if (!LanPairingManager.constantTimeEquals(
      certSha,
      expectedServerCertSha256.toLowerCase(),
    )) {
      return const Err(
        KasPermissionFailure(
          'Server pairing certificate fingerprint mismatch.',
          code: 'CERT_PIN_MISMATCH',
        ),
      );
    }

    final rng = Random.secure();
    final clientNonce = [
      for (var i = 0; i < 16; i++)
        rng.nextInt(256).toRadixString(16).padLeft(2, '0'),
    ].join();

    final proof = LanPairingManager.computeClientProof(
      pin: pin,
      saltHex: salt,
      serverNonceHex: serverNonce,
      clientNonceHex: clientNonce,
      serverCertFingerprintSha256: certSha,
      clientDeviceId: clientDeviceId,
    );

    final verifyRes = await _postJson(
      '/api/sync/v2/pair/verify',
      body: {
        'session_id': sessionId,
        'client_device_id': clientDeviceId,
        'client_device_name': clientDeviceName,
        'client_nonce': clientNonce,
        'client_proof': proof,
      },
    );
    if (verifyRes.isErr) return Err(verifyRes.failureOrNull!);
    final data = verifyRes.valueOrNull!;
    return Ok((
      serverDeviceId: data['server_device_id'] as String,
      sessionToken: data['session_token'] as String,
    ));
  }

  /// Runs a full bidirectional HLC/CRDT delta exchange using split watermarks.
  Future<Result<LanDeltaExchangeResult>> exchangeDeltas({
    required SyncOplogEngine localEngine,
    required String peerDeviceId,
    required String sessionToken,
  }) async {
    final outbound = await localEngine.exportDeltaForPeer(peerDeviceId);
    final resp = await _postJson(
      '/api/sync/v2/delta/exchange',
      bearerToken: sessionToken,
      body: {
        'ops': [for (final op in outbound) op.toJson()],
      },
    );
    if (resp.isErr) return Err(resp.failureOrNull!);

    if (outbound.isNotEmpty) {
      await localEngine.ackPushedWatermark(peerDeviceId, outbound.last.hlc);
    }

    final map = resp.valueOrNull!;
    final remoteOps = [
      for (final raw in (map['ops'] as List<dynamic>? ?? const []))
        SyncOp.fromJson(raw as Map<String, dynamic>),
    ];
    final applied = await localEngine.applyRemoteOps(
      remoteOps,
      peerId: peerDeviceId,
    );
    return Ok(
      LanDeltaExchangeResult(
        pushedOps: outbound.length,
        pulledOps: applied.insertedOps,
        quarantinedSkewOps: applied.quarantinedSkewOps,
        fsrsReplayedCards: applied.fsrsReplayedCards,
      ),
    );
  }

  /// Streams [localFile] in bounded chunks with per-chunk SHA-256 verification,
  /// automatic resume from existing `.kas.part` offset, and atomic server rename.
  Future<Result<LanBlobUploadResult>> uploadFileStreaming({
    required File localFile,
    required String targetRelPath,
    required String sessionToken,
    int chunkSizeBytes = 256 * 1024,
    int? simulateDropAfterChunks,
  }) async {
    if (!localFile.existsSync()) {
      return Err(KasNotFoundFailure('Local file not found: ${localFile.path}'));
    }

    // 1. Query resume offset on server.
    final statusRes = await _getJson(
      '/api/sync/v2/blob/status?path=${Uri.encodeQueryComponent(targetRelPath)}',
      bearerToken: sessionToken,
    );
    if (statusRes.isErr) return Err(statusRes.failureOrNull!);
    final resumeOffset =
        (statusRes.valueOrNull!['received_bytes'] as num? ?? 0).toInt();

    final totalBytes = await localFile.length();
    final fullSha = (await sha256.bind(localFile.openRead()).first)
        .toString()
        .toLowerCase();

    var offset = resumeOffset <= totalBytes ? resumeOffset : 0;
    var chunksSent = 0;

    final raf = await localFile.open(mode: FileMode.read);
    try {
      await raf.setPosition(offset);
      while (offset < totalBytes) {
        if (simulateDropAfterChunks != null &&
            chunksSent >= simulateDropAfterChunks) {
          return const Err(
            KasStorageFailure(
              'Simulated Wi-Fi drop mid-stream (partial .kas.part preserved for resume).',
              code: 'STREAM_INTERRUPTED',
            ),
          );
        }
        final remaining = totalBytes - offset;
        final toRead = remaining < chunkSizeBytes ? remaining : chunkSizeBytes;
        final chunk = await raf.read(toRead);
        final chunkSha = sha256.convert(chunk).toString().toLowerCase();

        final putRes = await _putChunk(
          targetRelPath: targetRelPath,
          offset: offset,
          chunkBytes: chunk,
          chunkSha256: chunkSha,
          bearerToken: sessionToken,
        );
        if (putRes.isErr) return Err(putRes.failureOrNull!);
        offset += chunk.length;
        chunksSent++;
      }
    } finally {
      await raf.close();
    }

    final commitRes = await _postJson(
      '/api/sync/v2/blob/commit',
      bearerToken: sessionToken,
      body: {
        'path': targetRelPath,
        'sha256': fullSha,
      },
    );
    if (commitRes.isErr) return Err(commitRes.failureOrNull!);

    return Ok(
      LanBlobUploadResult(
        relPath: targetRelPath,
        totalBytes: totalBytes,
        sha256Hex: fullSha,
        chunksTransferred: chunksSent,
        resumedFromOffset: resumeOffset,
      ),
    );
  }

  Future<Result<Map<String, dynamic>>> _getJson(
    String pathAndQuery, {
    String? bearerToken,
  }) async {
    final client = _buildPinnedClient();
    try {
      final uri = Uri.parse('https://$host:$port$pathAndQuery');
      final req = await client.getUrl(uri).timeout(timeout);
      if (bearerToken != null) {
        req.headers.set(HttpHeaders.authorizationHeader, 'Bearer $bearerToken');
      }
      final resp = await req.close().timeout(timeout);
      return await _decodeResponse(resp);
    } on HandshakeException catch (e) {
      return Err(
        KasPermissionFailure(
          KasLogRedactor.redact('TLS certificate pinning failed: $e'),
          code: 'TLS_PIN_REJECTED',
        ),
      );
    } on Object catch (e) {
      return Err(
        KasStorageFailure(
          KasLogRedactor.redact('LAN TLS GET error: $e'),
          code: 'LAN_TRANSPORT_ERROR',
        ),
      );
    } finally {
      client.close(force: true);
    }
  }

  Future<Result<Map<String, dynamic>>> _postJson(
    String path, {
    required Map<String, Object?> body,
    String? bearerToken,
  }) async {
    final client = _buildPinnedClient();
    try {
      final uri = Uri.parse('https://$host:$port$path');
      final req = await client.postUrl(uri).timeout(timeout);
      req.headers.contentType = ContentType.json;
      if (bearerToken != null) {
        req.headers.set(HttpHeaders.authorizationHeader, 'Bearer $bearerToken');
      }
      req.add(utf8.encode(jsonEncode(body)));
      final resp = await req.close().timeout(timeout);
      return await _decodeResponse(resp);
    } on HandshakeException catch (e) {
      return Err(
        KasPermissionFailure(
          KasLogRedactor.redact('TLS certificate pinning failed: $e'),
          code: 'TLS_PIN_REJECTED',
        ),
      );
    } on Object catch (e) {
      return Err(
        KasStorageFailure(
          KasLogRedactor.redact('LAN TLS POST error: $e'),
          code: 'LAN_TRANSPORT_ERROR',
        ),
      );
    } finally {
      client.close(force: true);
    }
  }

  Future<Result<Map<String, dynamic>>> _putChunk({
    required String targetRelPath,
    required int offset,
    required List<int> chunkBytes,
    required String chunkSha256,
    required String bearerToken,
  }) async {
    final client = _buildPinnedClient();
    try {
      final uri = Uri.parse(
        'https://$host:$port/api/sync/v2/blob/chunk?path=${Uri.encodeQueryComponent(targetRelPath)}&offset=$offset',
      );
      final req = await client.putUrl(uri).timeout(timeout);
      req.headers.set(HttpHeaders.authorizationHeader, 'Bearer $bearerToken');
      req.headers.set('x-kas-chunk-sha256', chunkSha256);
      req.add(chunkBytes);
      final resp = await req.close().timeout(timeout);
      return await _decodeResponse(resp);
    } on HandshakeException catch (e) {
      return Err(
        KasPermissionFailure(
          KasLogRedactor.redact('TLS certificate pinning failed: $e'),
          code: 'TLS_PIN_REJECTED',
        ),
      );
    } on Object catch (e) {
      return Err(
        KasStorageFailure(
          KasLogRedactor.redact('LAN TLS PUT chunk error: $e'),
          code: 'LAN_TRANSPORT_ERROR',
        ),
      );
    } finally {
      client.close(force: true);
    }
  }

  static Future<Result<Map<String, dynamic>>> _decodeResponse(
    HttpClientResponse resp,
  ) async {
    final text = await utf8.decoder.bind(resp).join();
    Map<String, dynamic> map;
    try {
      final parsed = jsonDecode(text);
      map = parsed is Map<String, dynamic> ? parsed : const {};
    } on Object {
      map = const {};
    }
    if (resp.statusCode < 200 || resp.statusCode >= 300 || map['ok'] != true) {
      final code =
          (map['error_code'] as String?) ?? 'LAN_HTTP_${resp.statusCode}';
      final msg = KasLogRedactor.redact(
        (map['error_message'] as String?) ?? 'LAN sync HTTP ${resp.statusCode}',
      );
      if (resp.statusCode == HttpStatus.unauthorized ||
          resp.statusCode == HttpStatus.forbidden) {
        return Err(KasPermissionFailure(msg, code: code));
      }
      return Err(KasStorageFailure(msg, code: code));
    }
    return Ok(map);
  }
}

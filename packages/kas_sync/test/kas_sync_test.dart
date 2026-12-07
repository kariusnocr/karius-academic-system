import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';

import 'package:crypto/crypto.dart';
import 'package:drift/drift.dart' show driftRuntimeOptions;
import 'package:kas_database/kas_database.dart';
import 'package:kas_sync/kas_sync.dart';
import 'package:test/test.dart';

/// Generates an ephemeral self-signed PEM certificate + private key in [dir] using `openssl`
/// and returns its DER SHA-256 fingerprint for real TLS 1.3 certificate-pinning tests.
Future<({File certFile, File keyFile, String fingerprintSha256})>
    _generateEphemeralTlsCert(Directory dir) async {
  final certFile = File('${dir.path}${Platform.pathSeparator}server.crt');
  final keyFile = File('${dir.path}${Platform.pathSeparator}server.key');
  final res = await Process.run('openssl', [
    'req',
    '-x509',
    '-newkey',
    'rsa:2048',
    '-keyout',
    keyFile.path,
    '-out',
    certFile.path,
    '-days',
    '1',
    '-nodes',
    '-subj',
    '/CN=127.0.0.1',
  ]);
  if (res.exitCode != 0) {
    throw StateError('openssl failed: ${res.stderr}');
  }

  final pem = certFile.readAsStringSync();
  final b64 = pem
      .split('\n')
      .where((line) => !line.startsWith('-----') && line.trim().isNotEmpty)
      .join();
  final derBytes = base64Decode(b64);
  final fp = sha256.convert(derBytes).toString().toLowerCase();
  return (certFile: certFile, keyFile: keyFile, fingerprintSha256: fp);
}

void main() {
  driftRuntimeOptions.dontWarnAboutMultipleDatabases = true;

  group('M8 Shared Test Vectors — HLC/CRDT Parity with Python v3.0 (ADR-011)',
      () {
    test(
        'HLC tick/receive, deterministic op_id, tie-breaking, and clock-skew guard match vectors_v1.json',
        () {
      final vectorFile = File('../../tests/vectors/hlc_crdt/vectors_v1.json');
      expect(vectorFile.existsSync(), isTrue);
      final data =
          jsonDecode(vectorFile.readAsStringSync()) as Map<String, dynamic>;

      // 1. HLC sequence parity
      final clk = HybridLogicalClock(
        deviceId: 'dev-alpha-1111',
        wallMs: 1700000000000,
        logical: 0,
        maxDriftMs: (data['max_drift_ms'] as num).toInt(),
      );
      for (final rawStep in data['hlc_sequence'] as List<dynamic>) {
        final step = rawStep as Map<String, dynamic>;
        final exp = step['expected'] as Map<String, dynamic>;
        final HlcTimestamp actual;
        if (step['op'] == 'tick') {
          actual = clk.tick(nowMs: (step['now_ms'] as num).toInt());
        } else {
          final r = clk.receive(
            remoteWallMs: (step['remote_wall_ms'] as num).toInt(),
            remoteLogical: (step['remote_logical'] as num).toInt(),
            nowMs: (step['now_ms'] as num).toInt(),
          );
          expect(r.isOk, isTrue);
          actual = r.valueOrNull!;
        }
        expect(actual.wallMs, equals((exp['wall_ms'] as num).toInt()));
        expect(actual.logical, equals((exp['logical'] as num).toInt()));
        expect(actual.deviceId, equals(exp['device_id'] as String));
      }

      // 2. Deterministic op_id parity with Python _deterministic_op_id
      for (final rawCase in data['deterministic_op_ids'] as List<dynamic>) {
        final c = rawCase as Map<String, dynamic>;
        final id = deterministicOpId(
          hlcWallMs: (c['hlc_wall_ms'] as num).toInt(),
          hlcLogical: (c['hlc_logical'] as num).toInt(),
          deviceId: c['device_id'] as String,
          entityType: c['entity_type'] as String,
          entityId: c['entity_id'] as String,
          isDeleted: (c['is_deleted'] as num).toInt(),
          payloadJson: c['payload_json'] as String,
        );
        expect(id, equals(c['expected_op_id'] as String));
      }

      // 3. Tie-breaking order
      for (final rawTie in data['tie_breaking'] as List<dynamic>) {
        final t = rawTie as Map<String, dynamic>;
        final aRaw = t['a'] as List<dynamic>;
        final bRaw = t['b'] as List<dynamic>;
        final a = HlcTimestamp(
          wallMs: (aRaw[0] as num).toInt(),
          logical: (aRaw[1] as num).toInt(),
          deviceId: aRaw[2] as String,
        );
        final b = HlcTimestamp(
          wallMs: (bRaw[0] as num).toInt(),
          logical: (bRaw[1] as num).toInt(),
          deviceId: bRaw[2] as String,
        );
        final winner = a > b ? 'a' : 'b';
        expect(winner, equals(t['winner'] as String));
      }

      // 4. Clock-skew guard (+400s rejected, +299.999s accepted)
      final skew = data['clock_skew_guard'] as Map<String, dynamic>;
      final skewClk = HybridLogicalClock(
        deviceId: 'dev-skew-guard',
        maxDriftMs: (skew['max_drift_ms'] as num).toInt(),
      );
      final okRes = skewClk.receive(
        remoteWallMs: (skew['accepted_remote_wall_ms'] as num).toInt(),
        remoteLogical: 0,
        nowMs: (skew['local_now_ms'] as num).toInt(),
      );
      expect(okRes.isOk, isTrue);

      final badRes = skewClk.receive(
        remoteWallMs: (skew['rejected_remote_wall_ms'] as num).toInt(),
        remoteLogical: 0,
        nowMs: (skew['local_now_ms'] as num).toInt(),
      );
      expect(badRes.isErr, isTrue);
      expect(badRes.failureOrNull!.code, equals('CLOCK_SKEW_EXCEEDED'));

      // 5. Forbidden legacy fallback device IDs rejected
      expect(
        () => HybridLogicalClock(deviceId: 'kas-local'),
        throwsArgumentError,
      );
      expect(
        () => HybridLogicalClock(deviceId: 'kas-device'),
        throwsArgumentError,
      );
    });
  });

  group(
      'M8 SyncOplogEngine — Split Watermarks, Safe Compaction & Hybrid FSRS Replay',
      () {
    test(
        'Bidirectional offline sync never drops local ops when pull happens before push',
        () async {
      final dbA = KasDriftDatabase.inMemory();
      final dbB = KasDriftDatabase.inMemory();
      try {
        final devA = await DeviceIdentityManager.getOrCreate(dbA);
        final devB = await DeviceIdentityManager.getOrCreate(dbB);
        expect(devA, isNot(equals(devB)));
        expect(devA, startsWith('dev-'));

        final engA = await SyncOplogEngine.open(dbA);
        final engB = await SyncOplogEngine.open(dbB);

        // Device A creates note_a offline at t=1000
        await engA.appendOp(
          entityType: 'note',
          entityId: 'note_a',
          payload: {'title': 'Ghi chú từ Windows', 'body_md': 'Nội dung A'},
          nowMs: 1700000001000,
        );

        // Device B creates note_b offline at a LATER wall clock t=5000
        await engB.appendOp(
          entityType: 'note',
          entityId: 'note_b',
          payload: {'title': 'Ghi chú từ Android', 'body_md': 'Nội dung B'},
          nowMs: 1700000005000,
        );

        // Step 1: Device A pulls from Device B FIRST (in v3.0 single-watermark bug,
        // this jumped A's watermark to t=5000 and silently skipped pushing note_a at t=1000!).
        final bToA = await engB.exportDeltaForPeer(devA);
        expect(bToA.length, equals(1));
        final pullReport = await engA.applyRemoteOps(
          bToA,
          peerId: devB,
          nowMs: 1700000005000,
        );
        expect(pullReport.insertedOps, equals(1));

        // Step 2: Now Device A exports outbound delta for Device B — MUST still include note_a!
        final aToB = await engA.exportDeltaForPeer(devB);
        expect(aToB.any((op) => op.entityId == 'note_a'), isTrue);
        await engB.applyRemoteOps(aToB, peerId: devA, nowMs: 1700000005000);
        await engA.ackPushedWatermark(devB, aToB.last.hlc);

        // Both DBs must have BOTH notes converged identically!
        final notesA = await dbA
            .customSelect('SELECT note_id, title FROM notes ORDER BY note_id')
            .get();
        final notesB = await dbB
            .customSelect('SELECT note_id, title FROM notes ORDER BY note_id')
            .get();
        expect(notesA.map((r) => r.read<String>('note_id')).toList(),
            equals(['note_a', 'note_b']));
        expect(notesB.map((r) => r.read<String>('note_id')).toList(),
            equals(['note_a', 'note_b']));
      } finally {
        await dbA.close();
        await dbB.close();
      }
    });

    test(
        'Tombstones prevent resurrection and compactOplog protects un-synced peers',
        () async {
      final db = KasDriftDatabase.inMemory();
      try {
        final eng =
            await SyncOplogEngine.open(db, explicitDeviceId: 'dev-compact-a');
        await eng.appendOp(
          entityType: 'note',
          entityId: 'note_del',
          payload: {'title': 'Tài liệu tạm', 'body_md': 'v1'},
          nowMs: 1700000001000,
        );
        final delRes = await eng.appendOp(
          entityType: 'note',
          entityId: 'note_del',
          isDeleted: true,
          nowMs: 1700000002000,
        );
        expect(delRes.isOk, isTrue);

        // Stale remote edit at t=1500 MUST NOT resurrect deleted note.
        await eng.applyRemoteOps(
          [
            SyncOp.fromJson({
              'hlc_wall_ms': 1700000001500,
              'hlc_logical': 0,
              'device_id': 'dev-compact-b',
              'entity_type': 'note',
              'entity_id': 'note_del',
              'is_deleted': 0,
              'payload_json': '{"title":"Resurrect attempt"}',
            }),
          ],
          peerId: 'dev-compact-b',
          nowMs: 1700000002000,
        );
        final rowsAfterStale = await db
            .customSelect("SELECT * FROM notes WHERE note_id = 'note_del'")
            .get();
        expect(rowsAfterStale, isEmpty);

        // Register lagging peer whose pushed watermark is still t=1000 (before tombstone t=2000).
        await eng.ackPushedWatermark(
          'dev-lagging-peer',
          const HlcTimestamp(
              wallMs: 1700000001000, logical: 0, deviceId: 'dev-compact-a'),
        );

        // Compaction MUST preserve the tombstone while lagging peer has not received it!
        final c1 = await eng.compactOplog(retentionCutoffMs: 1700000099000);
        expect(c1.preservedTombstones, equals(1));

        // Once ALL registered peers catch up past t=2000, compaction may safely prune the tombstone.
        await eng.ackPushedWatermark(
          'dev-lagging-peer',
          const HlcTimestamp(
            wallMs: 1700000003000,
            logical: 0,
            deviceId: 'dev-compact-a',
          ),
        );
        await eng.ackPushedWatermark(
          'dev-compact-b',
          const HlcTimestamp(
            wallMs: 1700000003000,
            logical: 0,
            deviceId: 'dev-compact-a',
          ),
        );
        final c2 = await eng.compactOplog(retentionCutoffMs: 1700000099000);
        expect(c2.preservedTombstones, equals(0));
        expect(c2.prunedOps, greaterThanOrEqualTo(1));
      } finally {
        await db.close();
      }
    });

    test(
        'Hybrid FSRS replay preserves scheduler_version and prevents LWW clobbering',
        () async {
      final db = KasDriftDatabase.inMemory();
      try {
        final eng =
            await SyncOplogEngine.open(db, explicitDeviceId: 'dev-fsrs-sync');
        // Create legacy v1 card + review
        await eng.appendOp(
          entityType: 'flashcard',
          entityId: 'card_legacy_1',
          schedulerVersion: 'fsrs_kas_legacy_v1',
          payload: {
            'front_md': 'Định lý kẹp là gì?',
            'back_md': 'Squeeze theorem',
            'scheduler_version': 'fsrs_kas_legacy_v1',
          },
          nowMs: 1700000001000,
        );
        await eng.appendOp(
          entityType: 'flashcard_review',
          entityId: 'rev_001',
          payload: {
            'card_id': 'card_legacy_1',
            'rating': 3,
            'reviewed_at': '2026-12-01T10:00:00Z',
          },
          nowMs: 1700000002000,
        );

        final afterRev = await db
            .customSelect(
                "SELECT reps, stability, scheduler_version FROM flashcards WHERE card_id = 'card_legacy_1'")
            .getSingle();
        expect(afterRev.read<int>('reps'), equals(1));
        expect(afterRev.read<double>('stability'), greaterThan(0.0));
        expect(afterRev.read<String>('scheduler_version'),
            equals('fsrs_kas_legacy_v1'));
        final expectedStability = afterRev.read<double>('stability');

        // Remote device edits card front_md with stale stability=0, reps=0 in LWW payload:
        // Replay MUST keep reps=1 and exact replayed stability!
        await eng.appendOp(
          entityType: 'flashcard',
          entityId: 'card_legacy_1',
          schedulerVersion: 'fsrs_kas_legacy_v1',
          payload: {
            'front_md': 'Định lý kẹp (đã chỉnh sửa)',
            'back_md': 'Squeeze theorem',
            'scheduler_version': 'fsrs_kas_legacy_v1',
            'reps': 0,
            'stability': 0.0,
          },
          nowMs: 1700000003000,
        );

        final afterEdit = await db
            .customSelect(
                "SELECT front_md, reps, stability FROM flashcards WHERE card_id = 'card_legacy_1'")
            .getSingle();
        expect(afterEdit.read<String>('front_md'),
            equals('Định lý kẹp (đã chỉnh sửa)'));
        expect(afterEdit.read<int>('reps'), equals(1));
        expect(afterEdit.read<double>('stability'),
            closeTo(expectedStability, 1e-6));
      } finally {
        await db.close();
      }
    });
  });

  group(
      'M8 LAN Sync Transport — TLS 1.3 Pinning, One-Time PAKE PIN & Resumable Streaming',
      () {
    test(
        'One-time PAKE PIN enforces 120s TTL, 5-attempt lockout, and single-use burn',
        () {
      var now = DateTime.utc(2026, 12, 7, 10, 0, 0);
      final mgr = LanPairingManager(
        serverCertFingerprintSha256: 'deadbeef' * 8,
        ttl: const Duration(seconds: 120),
        maxAttempts: 5,
        clock: () => now,
      );

      // Test TTL expiry
      final sExp = mgr.createOneTimeSession();
      now = now.add(const Duration(seconds: 121));
      final expRes = mgr.getChallenge(sExp.sessionId);
      expect(expRes.isErr, isTrue);
      expect(expRes.failureOrNull!.code, equals('PAIRING_EXPIRED'));

      // Test 5-attempt lockout
      final sLock = mgr.createOneTimeSession();
      for (var i = 0; i < 4; i++) {
        final r = mgr.verifyAndConsume(
          sessionId: sLock.sessionId,
          clientDeviceId: 'dev-attacker',
          clientDeviceName: 'Attacker',
          clientNonceHex: 'aa' * 16,
          clientProofHex: '00' * 32,
        );
        expect(r.failureOrNull!.code, equals('PAIRING_PROOF_MISMATCH'));
      }
      final fifth = mgr.verifyAndConsume(
        sessionId: sLock.sessionId,
        clientDeviceId: 'dev-attacker',
        clientDeviceName: 'Attacker',
        clientNonceHex: 'aa' * 16,
        clientProofHex: '00' * 32,
      );
      expect(fifth.failureOrNull!.code, equals('PAIRING_LOCKED_OUT'));

      // Test valid PAKE proof + immediate single-use burn
      final sOk = mgr.createOneTimeSession();
      final proof = LanPairingManager.computeClientProof(
        pin: sOk.pin,
        saltHex: sOk.saltHex,
        serverNonceHex: sOk.serverNonceHex,
        clientNonceHex: 'bb' * 16,
        serverCertFingerprintSha256: sOk.serverCertFingerprintSha256,
        clientDeviceId: 'dev-android-1',
      );
      final paired = mgr.verifyAndConsume(
        sessionId: sOk.sessionId,
        clientDeviceId: 'dev-android-1',
        clientDeviceName: 'Pixel',
        clientNonceHex: 'bb' * 16,
        clientProofHex: proof,
      );
      expect(paired.isOk, isTrue);

      // Replaying the exact same valid PIN/proof MUST fail (single-use)
      final reuse = mgr.verifyAndConsume(
        sessionId: sOk.sessionId,
        clientDeviceId: 'dev-android-1',
        clientDeviceName: 'Pixel',
        clientNonceHex: 'bb' * 16,
        clientProofHex: proof,
      );
      expect(reuse.isErr, isTrue);
      expect(reuse.failureOrNull!.code, equals('PAIRING_SESSION_INVALID'));
    });

    test(
        'End-to-end TLS LAN sync: cert pinning, PAKE pairing, delta convergence, and interrupted stream resume',
        () async {
      final tmpDir = await Directory.systemTemp.createTemp('kas_m8_lan_');
      final serverVault =
          Directory('${tmpDir.path}${Platform.pathSeparator}server_vault')
            ..createSync();
      final clientVault =
          Directory('${tmpDir.path}${Platform.pathSeparator}client_vault')
            ..createSync();
      final dbServer = KasDriftDatabase.inMemory();
      final dbClient = KasDriftDatabase.inMemory();

      LanSyncServer? server;
      try {
        final certInfo = await _generateEphemeralTlsCert(tmpDir);
        final ctx = SecurityContext()
          ..useCertificateChain(certInfo.certFile.path)
          ..usePrivateKey(certInfo.keyFile.path);

        final engServer = await SyncOplogEngine.open(
          dbServer,
          explicitDeviceId: 'dev-windows-server',
        );
        final engClient = await SyncOplogEngine.open(
          dbClient,
          explicitDeviceId: 'dev-android-client',
        );

        await engServer.appendOp(
          entityType: 'note',
          entityId: 'note_win',
          payload: {'title': 'Tài liệu Windows', 'body_md': 'TLS 1.3 LAN Sync'},
        );
        await engClient.appendOp(
          entityType: 'note',
          entityId: 'note_and',
          payload: {'title': 'Ghi chú Android', 'body_md': 'Offline edit'},
        );

        server = await LanSyncServer.startTls(
          syncEngine: engServer,
          vaultRoot: serverVault,
          securityContext: ctx,
          certFingerprintSha256: certInfo.fingerprintSha256,
        );

        final session = server.pairingManager.createOneTimeSession();

        // 1. Spoofed / wrong certificate fingerprint MUST be rejected at TLS handshake!
        final spoofClient = LanSyncClient(
          host: server.host,
          port: server.port,
          expectedServerCertSha256: '0' * 64,
        );
        final rejectedTls = await spoofClient.pairWithPin(
          sessionId: session.sessionId,
          pin: session.pin,
          clientDeviceId: engClient.deviceId,
          clientDeviceName: 'Android',
        );
        expect(rejectedTls.isErr, isTrue);
        expect(rejectedTls.failureOrNull!.code, equals('TLS_PIN_REJECTED'));

        // 2. Correctly pinned client pairs via one-time PAKE PIN
        final pinnedClient = LanSyncClient(
          host: server.host,
          port: server.port,
          expectedServerCertSha256: certInfo.fingerprintSha256,
        );
        final pairRes = await pinnedClient.pairWithPin(
          sessionId: session.sessionId,
          pin: session.pin,
          clientDeviceId: engClient.deviceId,
          clientDeviceName: 'Android',
        );
        expect(pairRes.isOk, isTrue);
        final paired = pairRes.valueOrNull!;
        expect(paired.serverDeviceId, equals('dev-windows-server'));

        // 3. Bidirectional HLC/CRDT delta exchange over TLS
        final exchange = await pinnedClient.exchangeDeltas(
          localEngine: engClient,
          peerDeviceId: paired.serverDeviceId,
          sessionToken: paired.sessionToken,
        );
        expect(exchange.isOk, isTrue);
        expect(exchange.valueOrNull!.pushedOps, equals(1));
        expect(exchange.valueOrNull!.pulledOps, equals(1));

        final srvNotes = await dbServer
            .customSelect('SELECT note_id FROM notes ORDER BY note_id')
            .get();
        final cliNotes = await dbClient
            .customSelect('SELECT note_id FROM notes ORDER BY note_id')
            .get();
        expect(srvNotes.map((r) => r.read<String>('note_id')).toList(),
            equals(['note_and', 'note_win']));
        expect(cliNotes.map((r) => r.read<String>('note_id')).toList(),
            equals(['note_and', 'note_win']));

        // 4. Chunked streaming upload (1.2 MB) with simulated Wi-Fi drop & resume + atomic rename
        final bigFile =
            File('${clientVault.path}${Platform.pathSeparator}lecture.pdf');
        final rawData = Uint8List(1200 * 1024);
        for (var i = 0; i < rawData.length; i++) {
          rawData[i] = (i * 31 + 7) & 0xFF;
        }
        await bigFile.writeAsBytes(rawData);
        final expectedSha = sha256.convert(rawData).toString();

        // First attempt drops mid-stream after 2 chunks (512 KB)
        final dropRes = await pinnedClient.uploadFileStreaming(
          localFile: bigFile,
          targetRelPath: '01_TOAN/lecture.pdf',
          sessionToken: paired.sessionToken,
          chunkSizeBytes: 256 * 1024,
          simulateDropAfterChunks: 2,
        );
        expect(dropRes.isErr, isTrue);
        expect(dropRes.failureOrNull!.code, equals('STREAM_INTERRUPTED'));

        final finalServerFile = File(
            '${serverVault.path}${Platform.pathSeparator}01_TOAN${Platform.pathSeparator}lecture.pdf');
        final partServerFile = File('${finalServerFile.path}.kas.part');
        expect(finalServerFile.existsSync(), isFalse,
            reason: 'Target file must not exist before atomic commit');
        expect(partServerFile.existsSync(), isTrue);
        expect(partServerFile.lengthSync(), equals(512 * 1024));

        // Second attempt automatically resumes from 512 KB and atomically commits!
        final resumeRes = await pinnedClient.uploadFileStreaming(
          localFile: bigFile,
          targetRelPath: '01_TOAN/lecture.pdf',
          sessionToken: paired.sessionToken,
          chunkSizeBytes: 256 * 1024,
        );
        expect(resumeRes.isOk, isTrue);
        expect(resumeRes.valueOrNull!.resumedFromOffset, equals(512 * 1024));
        expect(resumeRes.valueOrNull!.sha256Hex, equals(expectedSha));
        expect(finalServerFile.existsSync(), isTrue);
        expect(partServerFile.existsSync(), isFalse);
        expect(
          sha256.convert(await finalServerFile.readAsBytes()).toString(),
          equals(expectedSha),
        );
      } finally {
        await server?.close();
        await dbServer.close();
        await dbClient.close();
        if (tmpDir.existsSync()) {
          await tmpDir.delete(recursive: true);
        }
      }
    });
  });
}

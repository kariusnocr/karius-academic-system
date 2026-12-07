import 'dart:convert';
import 'dart:math';

import 'package:crypto/crypto.dart';
import 'package:kas_core/kas_core.dart';

/// Active one-time pairing challenge bound to a server TLS certificate fingerprint (`ADR-011`).
///
/// Security invariants:
/// - 6-digit PIN is cryptographically random, single-use, and expires in 120 seconds.
/// - Plaintext PIN is NEVER transmitted over the network; client proves knowledge using
///   a PAKE-style HMAC-SHA256 transcript bound to `(certFingerprint, salt, serverNonce, clientNonce)`.
/// - Lockout after [maxAttempts] failed verifications destroys the session immediately.
final class LanPairingSession {
  LanPairingSession({
    required this.sessionId,
    required this.pin,
    required this.saltHex,
    required this.serverNonceHex,
    required this.serverCertFingerprintSha256,
    required this.createdAt,
    required this.expiresAt,
    this.maxAttempts = 5,
  });

  final String sessionId;
  final String pin;
  final String saltHex;
  final String serverNonceHex;
  final String serverCertFingerprintSha256;
  final DateTime createdAt;
  final DateTime expiresAt;
  final int maxAttempts;

  int _attempts = 0;
  bool _consumed = false;

  int get attempts => _attempts;
  bool get isConsumed => _consumed;
  bool isExpiredAt(DateTime now) => now.isAfter(expiresAt);

  /// Safe QR / deep-link metadata (explicitly omits the one-time PIN from URI query).
  String toSafePinningSummary() =>
      'session=$sessionId cert_sha256=$serverCertFingerprintSha256 expires=${expiresAt.toUtc().toIso8601String()}';
}

final class LanPairedDevice {
  const LanPairedDevice({
    required this.deviceId,
    required this.deviceName,
    required this.sessionToken,
    required this.pinnedCertFingerprintSha256,
    required this.pairedAt,
  });

  final String deviceId;
  final String deviceName;
  final String sessionToken;
  final String pinnedCertFingerprintSha256;
  final DateTime pairedAt;
}

/// Manages one-time PAKE-style PIN pairing & bearer token authentication for LAN Sync (`ADR-011`).
final class LanPairingManager {
  LanPairingManager({
    required this.serverCertFingerprintSha256,
    this.ttl = const Duration(seconds: 120),
    this.maxAttempts = 5,
    DateTime Function()? clock,
  }) : _clock = clock ?? (() => DateTime.now().toUtc());

  final String serverCertFingerprintSha256;
  final Duration ttl;
  final int maxAttempts;
  final DateTime Function() _clock;

  final Map<String, LanPairingSession> _activeSessions = {};
  final Map<String, LanPairedDevice> _pairedByToken = {};

  /// Starts a fresh one-time pairing session (valid for [ttl], default 120s).
  LanPairingSession createOneTimeSession() {
    final now = _clock();
    final pinInt = Random.secure().nextInt(1000000);
    final pin = pinInt.toString().padLeft(6, '0');
    final session = LanPairingSession(
      sessionId: _randomHex(16),
      pin: pin,
      saltHex: _randomHex(16),
      serverNonceHex: _randomHex(16),
      serverCertFingerprintSha256: serverCertFingerprintSha256,
      createdAt: now,
      expiresAt: now.add(ttl),
      maxAttempts: maxAttempts,
    );
    _activeSessions[session.sessionId] = session;
    return session;
  }

  /// Public challenge parameters sent to a connecting client (never includes the PIN).
  Result<Map<String, Object?>> getChallenge(String sessionId) {
    final session = _activeSessions[sessionId];
    if (session == null || session.isConsumed) {
      return const Err(
        KasPermissionFailure(
          'Pairing session does not exist or was already consumed.',
          code: 'PAIRING_SESSION_INVALID',
        ),
      );
    }
    if (session.isExpiredAt(_clock())) {
      _activeSessions.remove(sessionId);
      return const Err(
        KasPermissionFailure(
          'One-time pairing PIN expired.',
          code: 'PAIRING_EXPIRED',
        ),
      );
    }
    return Ok({
      'session_id': session.sessionId,
      'salt': session.saltHex,
      'server_nonce': session.serverNonceHex,
      'cert_sha256': session.serverCertFingerprintSha256,
    });
  }

  /// Computes the zero-plaintext-PIN PAKE proof transcript on client or server.
  static String computeClientProof({
    required String pin,
    required String saltHex,
    required String serverNonceHex,
    required String clientNonceHex,
    required String serverCertFingerprintSha256,
    required String clientDeviceId,
  }) {
    final keyMaterial = sha256
        .convert(utf8
            .encode('kas-pake-v2|$pin|$saltHex|$serverCertFingerprintSha256'))
        .bytes;
    final mac = Hmac(sha256, keyMaterial).convert(
      utf8.encode(
          'client-proof|$serverNonceHex|$clientNonceHex|$clientDeviceId'),
    );
    return mac.toString();
  }

  /// Verifies client PAKE proof, burns the one-time PIN immediately on success,
  /// and enforces TTL + brute-force lockout.
  Result<LanPairedDevice> verifyAndConsume({
    required String sessionId,
    required String clientDeviceId,
    required String clientDeviceName,
    required String clientNonceHex,
    required String clientProofHex,
  }) {
    final session = _activeSessions[sessionId];
    if (session == null || session.isConsumed) {
      return const Err(
        KasPermissionFailure(
          'Pairing session is invalid or already used.',
          code: 'PAIRING_SESSION_INVALID',
        ),
      );
    }
    final now = _clock();
    if (session.isExpiredAt(now)) {
      _activeSessions.remove(sessionId);
      return const Err(
        KasPermissionFailure(
          'One-time pairing PIN expired (120s TTL exceeded).',
          code: 'PAIRING_EXPIRED',
        ),
      );
    }

    final expected = computeClientProof(
      pin: session.pin,
      saltHex: session.saltHex,
      serverNonceHex: session.serverNonceHex,
      clientNonceHex: clientNonceHex,
      serverCertFingerprintSha256: session.serverCertFingerprintSha256,
      clientDeviceId: clientDeviceId,
    );

    if (!constantTimeEquals(expected, clientProofHex)) {
      session._attempts++;
      if (session._attempts >= session.maxAttempts) {
        session._consumed = true;
        _activeSessions.remove(sessionId);
        return const Err(
          KasPermissionFailure(
            'Pairing session locked out after maximum failed PIN attempts.',
            code: 'PAIRING_LOCKED_OUT',
          ),
        );
      }
      return const Err(
        KasPermissionFailure(
          'Invalid PAKE pairing proof (wrong PIN).',
          code: 'PAIRING_PROOF_MISMATCH',
        ),
      );
    }

    // Burn one-time session immediately so PIN can NEVER be reused.
    session._consumed = true;
    _activeSessions.remove(sessionId);

    final token = _randomHex(32);
    final paired = LanPairedDevice(
      deviceId: clientDeviceId,
      deviceName: clientDeviceName,
      sessionToken: token,
      pinnedCertFingerprintSha256: serverCertFingerprintSha256,
      pairedAt: now,
    );
    _pairedByToken[token] = paired;
    return Ok(paired);
  }

  /// Validates an inbound `Authorization: Bearer <token>` header in constant time.
  LanPairedDevice? authenticateBearer(String? authHeader) {
    if (authHeader == null) return null;
    final trimmed = authHeader.trim();
    if (!trimmed.toLowerCase().startsWith('bearer ')) return null;
    final candidate = trimmed.substring(7).trim();
    if (candidate.isEmpty) return null;

    LanPairedDevice? matched;
    for (final entry in _pairedByToken.entries) {
      if (constantTimeEquals(entry.key, candidate)) {
        matched = entry.value;
      }
    }
    return matched;
  }

  static bool constantTimeEquals(String a, String b) {
    final ba = utf8.encode(a);
    final bb = utf8.encode(b);
    if (ba.length != bb.length) return false;
    var diff = 0;
    for (var i = 0; i < ba.length; i++) {
      diff |= ba[i] ^ bb[i];
    }
    return diff == 0;
  }

  static String _randomHex(int byteCount) {
    final rng = Random.secure();
    return [
      for (var i = 0; i < byteCount; i++)
        rng.nextInt(256).toRadixString(16).padLeft(2, '0'),
    ].join();
  }
}

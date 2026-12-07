import 'dart:convert';
import 'dart:math';

import 'package:crypto/crypto.dart';
import 'package:drift/drift.dart';
import 'package:kas_core/kas_core.dart';
import 'package:kas_database/kas_database.dart';

/// Total-ordered Hybrid Logical Clock timestamp `(wallMs, logical, deviceId)`
/// following Kulkarni et al. (2014) and matching KAS v3.0 Shared Test Vectors (`ADR-011`).
final class HlcTimestamp implements Comparable<HlcTimestamp> {
  const HlcTimestamp({
    required this.wallMs,
    required this.logical,
    required this.deviceId,
  });

  static const HlcTimestamp zero = HlcTimestamp(
    wallMs: 0,
    logical: 0,
    deviceId: '',
  );

  final int wallMs;
  final int logical;
  final String deviceId;

  bool get isZero => wallMs == 0 && logical == 0 && deviceId.isEmpty;

  @override
  int compareTo(HlcTimestamp other) {
    final wCmp = wallMs.compareTo(other.wallMs);
    if (wCmp != 0) return wCmp;
    final lCmp = logical.compareTo(other.logical);
    if (lCmp != 0) return lCmp;
    return deviceId.compareTo(other.deviceId);
  }

  bool operator >(HlcTimestamp other) => compareTo(other) > 0;
  bool operator >=(HlcTimestamp other) => compareTo(other) >= 0;
  bool operator <(HlcTimestamp other) => compareTo(other) < 0;
  bool operator <=(HlcTimestamp other) => compareTo(other) <= 0;

  @override
  bool operator ==(Object other) =>
      other is HlcTimestamp &&
      wallMs == other.wallMs &&
      logical == other.logical &&
      deviceId == other.deviceId;

  @override
  int get hashCode => Object.hash(wallMs, logical, deviceId);

  Map<String, Object?> toJson() => {
        'wall_ms': wallMs,
        'logical': logical,
        'device_id': deviceId,
      };

  @override
  String toString() => 'Hlc($wallMs:$logical@$deviceId)';
}

/// Hybrid Logical Clock with strict future clock-skew guard (`maxDriftMs = 300_000` / 5 min)
/// and prohibition of legacy static fallback IDs (`kas-local`, `kas-device`).
final class HybridLogicalClock {
  HybridLogicalClock({
    required String deviceId,
    int wallMs = 0,
    int logical = 0,
    this.maxDriftMs = defaultMaxDriftMs,
  })  : deviceId = _validateDeviceId(deviceId),
        _wallMs = wallMs,
        _logical = logical;

  static const int defaultMaxDriftMs = 300000; // 5 minutes (`ADR-011`)
  static const Set<String> forbiddenDeviceIds = {'kas-local', 'kas-device'};

  final String deviceId;
  final int maxDriftMs;
  int _wallMs;
  int _logical;

  int get wallMs => _wallMs;
  int get logical => _logical;

  HlcTimestamp get current => HlcTimestamp(
        wallMs: _wallMs,
        logical: _logical,
        deviceId: deviceId,
      );

  static String _validateDeviceId(String raw) {
    final trimmed = raw.trim();
    if (trimmed.isEmpty || forbiddenDeviceIds.contains(trimmed.toLowerCase())) {
      throw ArgumentError.value(
        raw,
        'deviceId',
        'deviceId must be a unique persistent device UUID (legacy fallback IDs like "kas-local" are forbidden by ADR-011).',
      );
    }
    return trimmed;
  }

  /// Strictly monotonic local event tick.
  HlcTimestamp tick({int? nowMs}) {
    final pt = nowMs ?? DateTime.now().toUtc().millisecondsSinceEpoch;
    final lOld = _wallMs;
    final lNew = pt > lOld ? pt : lOld;
    final cNew = (lNew == lOld) ? (_logical + 1) : 0;
    _wallMs = lNew;
    _logical = cNew;
    return current;
  }

  /// Advances local HLC upon receiving a remote event while enforcing the future clock-skew guard.
  Result<HlcTimestamp> receive({
    required int remoteWallMs,
    required int remoteLogical,
    int? nowMs,
  }) {
    final pt = nowMs ?? DateTime.now().toUtc().millisecondsSinceEpoch;
    if (remoteWallMs > pt + maxDriftMs) {
      return Err(
        KasValidationFailure(
          'Remote HLC physical clock ($remoteWallMs ms) exceeds local clock ($pt ms) by more than $maxDriftMs ms.',
          code: 'CLOCK_SKEW_EXCEEDED',
        ),
      );
    }

    final lOld = _wallMs;
    var lNew = lOld;
    if (remoteWallMs > lNew) lNew = remoteWallMs;
    if (pt > lNew) lNew = pt;

    final int cNew;
    if (lNew == lOld && lNew == remoteWallMs) {
      cNew = (_logical > remoteLogical ? _logical : remoteLogical) + 1;
    } else if (lNew == lOld) {
      cNew = _logical + 1;
    } else if (lNew == remoteWallMs) {
      cNew = remoteLogical + 1;
    } else {
      cNew = 0;
    }

    _wallMs = lNew;
    _logical = cNew;
    return Ok(current);
  }
}

/// Manages a permanent per-installation UUIDv4 `device_identity` stored in `kv_meta` (`ADR-011`).
final class DeviceIdentityManager {
  const DeviceIdentityManager._();

  static const String kvKey = 'device_identity';

  static Future<String> getOrCreate(KasDriftDatabase db) async {
    final rows = await db.customSelect(
      'SELECT value FROM kv_meta WHERE key = ?',
      variables: [const Variable<String>(kvKey)],
    ).get();

    if (rows.isNotEmpty) {
      final existing = rows.first.read<String>('value').trim();
      if (existing.isNotEmpty &&
          !HybridLogicalClock.forbiddenDeviceIds
              .contains(existing.toLowerCase())) {
        return existing;
      }
    }

    final generated = generateDeviceUuidV4();
    final nowIso = DateTime.now().toUtc().toIso8601String();
    await db.customStatement(
      'INSERT OR REPLACE INTO kv_meta(key, value, updated_at) VALUES (?, ?, ?)',
      [kvKey, generated, nowIso],
    );
    return generated;
  }

  static String generateDeviceUuidV4() {
    final rng = Random.secure();
    final bytes = List<int>.generate(16, (_) => rng.nextInt(256));
    bytes[6] = (bytes[6] & 0x0f) | 0x40; // version 4
    bytes[8] = (bytes[8] & 0x3f) | 0x80; // RFC 4122 variant
    String hex(int start, int end) => [
          for (var i = start; i < end; i++)
            bytes[i].toRadixString(16).padLeft(2, '0'),
        ].join();
    return 'dev-${hex(0, 4)}-${hex(4, 6)}-${hex(6, 8)}-${hex(8, 10)}-${hex(10, 16)}';
  }
}

/// Deterministic `op_id` matching Python `sync/hlc_crdt.py:_deterministic_op_id` bit-for-bit.
String deterministicOpId({
  required int hlcWallMs,
  required int hlcLogical,
  required String deviceId,
  required String entityType,
  required String entityId,
  required int isDeleted,
  required String payloadJson,
}) {
  final raw =
      '$hlcWallMs|$hlcLogical|$deviceId|$entityType|$entityId|$isDeleted|$payloadJson';
  final digest = sha256.convert(utf8.encode(raw)).toString();
  return 'op_${digest.substring(0, 24)}';
}

/// Canonical JSON encoder with recursively sorted keys matching Python `json.dumps(sort_keys=True, ensure_ascii=False)`.
String canonicalJsonEncode(Object? value) {
  return jsonEncode(_sortKeysRecursive(value));
}

Object? _sortKeysRecursive(Object? value) {
  if (value is Map) {
    final sortedKeys = value.keys.map((k) => k.toString()).toList()..sort();
    return <String, Object?>{
      for (final k in sortedKeys) k: _sortKeysRecursive(value[k]),
    };
  }
  if (value is List) {
    return [for (final item in value) _sortKeysRecursive(item)];
  }
  return value;
}

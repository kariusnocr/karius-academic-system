import 'dart:convert';

import 'package:drift/drift.dart';
import 'package:kas_core/kas_core.dart';
import 'package:kas_database/kas_database.dart';
import 'package:kas_domain/kas_domain.dart';

import 'hlc.dart';

const Set<String> kSyncSupportedEntityTypes = {
  'annotation',
  'note',
  'collection',
  'collection_item',
  'knowledge_link',
  'canvas_board',
  'flashcard',
  'flashcard_review',
  'file_revision',
};

const Set<String> kSyncGSetEntityTypes = {
  'flashcard_review',
  'file_revision',
};

final class SyncOp {
  const SyncOp({
    required this.opId,
    required this.hlcWallMs,
    required this.hlcLogical,
    required this.deviceId,
    required this.entityType,
    required this.entityId,
    required this.mergeStrategy,
    required this.isDeleted,
    required this.payloadJson,
    required this.schemaRev,
    required this.schedulerVersion,
    required this.createdAt,
  });

  final String opId;
  final int hlcWallMs;
  final int hlcLogical;
  final String deviceId;
  final String entityType;
  final String entityId;
  final String mergeStrategy;
  final bool isDeleted;
  final String payloadJson;
  final int schemaRev;
  final String schedulerVersion;
  final String createdAt;

  HlcTimestamp get hlc => HlcTimestamp(
        wallMs: hlcWallMs,
        logical: hlcLogical,
        deviceId: deviceId,
      );

  Map<String, Object?> toJson() => {
        'op_id': opId,
        'hlc_wall_ms': hlcWallMs,
        'hlc_logical': hlcLogical,
        'device_id': deviceId,
        'entity_type': entityType,
        'entity_id': entityId,
        'merge_strategy': mergeStrategy,
        'is_deleted': isDeleted ? 1 : 0,
        'payload_json': payloadJson,
        'schema_rev': schemaRev,
        'scheduler_version': schedulerVersion,
        'created_at': createdAt,
      };

  static SyncOp fromJson(Map<String, dynamic> map) {
    final wall = (map['hlc_wall_ms'] as num? ?? 0).toInt();
    final logical = (map['hlc_logical'] as num? ?? 0).toInt();
    final dev = (map['device_id'] as String? ?? '').trim();
    final etype = (map['entity_type'] as String? ?? '').trim().toLowerCase();
    final eid = (map['entity_id'] as String? ?? '').trim();
    final delInt = (map['is_deleted'] is bool)
        ? ((map['is_deleted'] as bool) ? 1 : 0)
        : ((map['is_deleted'] as num? ?? 0).toInt() != 0 ? 1 : 0);
    final pjson = (map['payload_json'] as String? ?? '{}');
    final rawOpId = (map['op_id'] as String? ?? '').trim();
    final opId = rawOpId.isNotEmpty
        ? rawOpId
        : deterministicOpId(
            hlcWallMs: wall,
            hlcLogical: logical,
            deviceId: dev,
            entityType: etype,
            entityId: eid,
            isDeleted: delInt,
            payloadJson: pjson,
          );
    final defaultStrat =
        kSyncGSetEntityTypes.contains(etype) ? 'gset_append' : 'lww_register';
    return SyncOp(
      opId: opId,
      hlcWallMs: wall,
      hlcLogical: logical,
      deviceId: dev,
      entityType: etype,
      entityId: eid,
      mergeStrategy: (map['merge_strategy'] as String? ?? defaultStrat),
      isDeleted: delInt != 0,
      payloadJson: pjson,
      schemaRev:
          (map['schema_rev'] as num? ?? KasSchemaV10.targetVersion).toInt(),
      schedulerVersion: (map['scheduler_version'] as String? ?? ''),
      createdAt: (map['created_at'] as String? ?? ''),
    );
  }
}

final class SyncApplyReport {
  const SyncApplyReport({
    required this.insertedOps,
    required this.duplicateOps,
    required this.quarantinedSkewOps,
    required this.materializedEntities,
    required this.fsrsReplayedCards,
    required this.clock,
  });

  final int insertedOps;
  final int duplicateOps;
  final int quarantinedSkewOps;
  final int materializedEntities;
  final int fsrsReplayedCards;
  final HlcTimestamp clock;
}

final class SyncCompactionReport {
  const SyncCompactionReport({
    required this.prunedOps,
    required this.preservedTombstones,
    required this.minPeerWatermark,
  });

  final int prunedOps;
  final int preservedTombstones;
  final HlcTimestamp minPeerWatermark;
}

/// Deterministic HLC/CRDT Sync Engine (`ADR-011`, Schema v10):
/// - Fixes all 7 legacy CRDT bugs identified in M0:
///   1. Single-transaction atomic `appendOp` + target table materialization.
///   2. Split bidirectional peer watermarks (`last_pulled_hlc_*` vs `last_pushed_hlc_*`).
///   3. Permanent UUIDv4 `device_identity` (no `"kas-local"` fallback).
///   4. Future clock-skew guard (`maxDriftMs = 300_000` ms) quarantining skewed remote ops.
///   5. Deterministic Hybrid FSRS replay preserving `scheduler_version` (`fsrs_kas_legacy_v1` / `fsrs_4_5_upstream`).
///   6. Mandatory `is_deleted = 1` tombstones preventing deleted-entity resurrection.
///   7. Watermark-safe `compactOplog()` preserving tombstones newer than `min(peer_watermark)`.
final class SyncOplogEngine {
  SyncOplogEngine._({
    required KasDriftDatabase db,
    required this.clock,
  }) : _db = db;

  final KasDriftDatabase _db;
  final HybridLogicalClock clock;

  String get deviceId => clock.deviceId;

  static Future<SyncOplogEngine> open(
    KasDriftDatabase db, {
    String? explicitDeviceId,
    int maxDriftMs = HybridLogicalClock.defaultMaxDriftMs,
  }) async {
    final devId =
        (explicitDeviceId != null && explicitDeviceId.trim().isNotEmpty)
            ? explicitDeviceId.trim()
            : await DeviceIdentityManager.getOrCreate(db);

    final rows = await db
        .customSelect(
          'SELECT hlc_wall_ms, hlc_logical FROM sync_oplog '
          'ORDER BY hlc_wall_ms DESC, hlc_logical DESC LIMIT 1',
        )
        .get();

    final wallMs = rows.isEmpty ? 0 : rows.first.read<int>('hlc_wall_ms');
    final logical = rows.isEmpty ? 0 : rows.first.read<int>('hlc_logical');

    return SyncOplogEngine._(
      db: db,
      clock: HybridLogicalClock(
        deviceId: devId,
        wallMs: wallMs,
        logical: logical,
        maxDriftMs: maxDriftMs,
      ),
    );
  }

  /// Appends a local mutation (or tombstone deletion) and materializes it inside ONE SQLite transaction.
  Future<Result<SyncOp>> appendOp({
    required String entityType,
    required String entityId,
    Map<String, Object?> payload = const {},
    String? mergeStrategy,
    bool isDeleted = false,
    String schedulerVersion = '',
    int? nowMs,
    bool applyMaterialized = true,
  }) async {
    final etype = entityType.trim().toLowerCase();
    final eid = entityId.trim();
    if (!kSyncSupportedEntityTypes.contains(etype)) {
      return Err(
        KasValidationFailure(
          'Unsupported CRDT entity_type: $etype',
          code: 'UNSUPPORTED_ENTITY_TYPE',
        ),
      );
    }
    if (eid.isEmpty) {
      return const Err(
        KasValidationFailure(
          'entity_id must not be empty',
          code: 'EMPTY_ENTITY_ID',
        ),
      );
    }

    final strat =
        (mergeStrategy == 'gset_append' || kSyncGSetEntityTypes.contains(etype))
            ? 'gset_append'
            : 'lww_register';
    final ts = clock.tick(nowMs: nowMs);
    final delInt = isDeleted ? 1 : 0;
    final pjson = canonicalJsonEncode(payload);
    final opId = deterministicOpId(
      hlcWallMs: ts.wallMs,
      hlcLogical: ts.logical,
      deviceId: ts.deviceId,
      entityType: etype,
      entityId: eid,
      isDeleted: delInt,
      payloadJson: pjson,
    );
    final createdAt = DateTime.fromMillisecondsSinceEpoch(
      ts.wallMs,
      isUtc: true,
    ).toIso8601String();

    final op = SyncOp(
      opId: opId,
      hlcWallMs: ts.wallMs,
      hlcLogical: ts.logical,
      deviceId: ts.deviceId,
      entityType: etype,
      entityId: eid,
      mergeStrategy: strat,
      isDeleted: isDeleted,
      payloadJson: pjson,
      schemaRev: KasSchemaV10.targetVersion,
      schedulerVersion: schedulerVersion,
      createdAt: createdAt,
    );

    await _db.transaction(() async {
      await _insertOpTx(op);
      if (applyMaterialized) {
        final replayCard = await _materializeEntityTx(etype, eid);
        if (replayCard != null) {
          await _replayFlashcardFsrsStateTx(replayCard);
        }
      }
    });

    return Ok(op);
  }

  /// Exports strictly outbound ops newer than [peerId]'s `last_pushed_hlc_*` watermark (`ADR-011`).
  ///
  /// Because inbound pulls only advance `last_pulled_hlc_*`, offline local ops are NEVER skipped!
  Future<List<SyncOp>> exportDeltaForPeer(
    String peerId, {
    int limit = 5000,
  }) async {
    final wm = await getOutboundWatermark(peerId);
    final rows = await _db.customSelect(
      '''
      SELECT op_id, hlc_wall_ms, hlc_logical, device_id, entity_type, entity_id,
             merge_strategy, is_deleted, payload_json, schema_rev, scheduler_version, created_at
      FROM sync_oplog
      WHERE (hlc_wall_ms > ?)
         OR (hlc_wall_ms = ? AND hlc_logical > ?)
         OR (hlc_wall_ms = ? AND hlc_logical = ? AND device_id > ?)
      ORDER BY hlc_wall_ms ASC, hlc_logical ASC, device_id ASC
      LIMIT ?
      ''',
      variables: [
        Variable<int>(wm.wallMs),
        Variable<int>(wm.wallMs),
        Variable<int>(wm.logical),
        Variable<int>(wm.wallMs),
        Variable<int>(wm.logical),
        Variable<String>(wm.deviceId),
        Variable<int>(limit < 1 ? 1 : limit),
      ],
    ).get();

    return [for (final r in rows) _rowToOp(r)];
  }

  /// Advances ONLY `last_pushed_hlc_*` after [peerId] acknowledges receipt of pushed ops.
  Future<void> ackPushedWatermark(String peerId, HlcTimestamp pushedMax) async {
    final pid = peerId.trim();
    if (pid.isEmpty || pushedMax.isZero) return;
    final current = await getOutboundWatermark(pid);
    final best = pushedMax > current ? pushedMax : current;
    final nowIso = DateTime.now().toUtc().toIso8601String();
    await _db.customStatement(
      '''
      INSERT INTO sync_peer_watermarks(
        peer_id, last_pushed_hlc_wall_ms, last_pushed_hlc_logical, last_pushed_device_id, updated_at
      ) VALUES (?, ?, ?, ?, ?)
      ON CONFLICT(peer_id) DO UPDATE SET
        last_pushed_hlc_wall_ms = excluded.last_pushed_hlc_wall_ms,
        last_pushed_hlc_logical = excluded.last_pushed_hlc_logical,
        last_pushed_device_id = excluded.last_pushed_device_id,
        updated_at = excluded.updated_at
      ''',
      [pid, best.wallMs, best.logical, best.deviceId, nowIso],
    );
  }

  Future<HlcTimestamp> getOutboundWatermark(String peerId) async {
    final pid = peerId.trim();
    if (pid.isEmpty) return HlcTimestamp.zero;
    final rows = await _db.customSelect(
      'SELECT last_pushed_hlc_wall_ms, last_pushed_hlc_logical, last_pushed_device_id '
      'FROM sync_peer_watermarks WHERE peer_id = ?',
      variables: [Variable<String>(pid)],
    ).get();
    if (rows.isEmpty) return HlcTimestamp.zero;
    final r = rows.first;
    return HlcTimestamp(
      wallMs: r.read<int>('last_pushed_hlc_wall_ms'),
      logical: r.read<int>('last_pushed_hlc_logical'),
      deviceId: r.read<String>('last_pushed_device_id'),
    );
  }

  Future<HlcTimestamp> getInboundWatermark(String peerId) async {
    final pid = peerId.trim();
    if (pid.isEmpty) return HlcTimestamp.zero;
    final rows = await _db.customSelect(
      'SELECT last_pulled_hlc_wall_ms, last_pulled_hlc_logical, last_pulled_device_id '
      'FROM sync_peer_watermarks WHERE peer_id = ?',
      variables: [Variable<String>(pid)],
    ).get();
    if (rows.isEmpty) return HlcTimestamp.zero;
    final r = rows.first;
    return HlcTimestamp(
      wallMs: r.read<int>('last_pulled_hlc_wall_ms'),
      logical: r.read<int>('last_pulled_hlc_logical'),
      deviceId: r.read<String>('last_pulled_device_id'),
    );
  }

  /// Applies remote ops commutatively, associatively, and idempotently while advancing ONLY
  /// `last_pulled_hlc_*` and quarantining ops that violate the future clock-skew guard.
  Future<SyncApplyReport> applyRemoteOps(
    List<SyncOp> ops, {
    String peerId = '',
    int? nowMs,
  }) async {
    var inserted = 0;
    var duplicates = 0;
    var quarantinedSkew = 0;
    final touched = <({String entityType, String entityId})>[];
    final seenKeys = <String>{};
    var maxPulled = HlcTimestamp.zero;
    final replayedCards = <String>{};

    await _db.transaction(() async {
      for (final op in ops) {
        if (!kSyncSupportedEntityTypes.contains(op.entityType) ||
            op.entityId.isEmpty) {
          continue;
        }

        final recvRes = clock.receive(
          remoteWallMs: op.hlcWallMs,
          remoteLogical: op.hlcLogical,
          nowMs: nowMs,
        );
        if (recvRes.isErr) {
          quarantinedSkew++;
          continue;
        }

        final wasInserted = await _insertOpTx(op);
        if (wasInserted) {
          inserted++;
        } else {
          duplicates++;
        }

        if (op.hlc > maxPulled) {
          maxPulled = op.hlc;
        }
        final key = '${op.entityType}|${op.entityId}';
        if (seenKeys.add(key)) {
          touched.add((entityType: op.entityType, entityId: op.entityId));
        }
      }

      // FK-safe materialization order (parents before children & review replays).
      const orderRank = <String, int>{
        'collection': 0,
        'flashcard': 0,
        'note': 1,
        'annotation': 1,
        'canvas_board': 1,
        'knowledge_link': 2,
        'collection_item': 2,
        'flashcard_review': 3,
        'file_revision': 3,
      };
      touched.sort((a, b) {
        final rCmp = (orderRank[a.entityType] ?? 5)
            .compareTo(orderRank[b.entityType] ?? 5);
        return rCmp != 0 ? rCmp : a.entityId.compareTo(b.entityId);
      });

      for (final item in touched) {
        final cardId =
            await _materializeEntityTx(item.entityType, item.entityId);
        if (cardId != null) {
          replayedCards.add(cardId);
        }
      }

      for (final cardId in replayedCards.toList()..sort()) {
        await _replayFlashcardFsrsStateTx(cardId);
      }

      final pid = peerId.trim();
      if (pid.isNotEmpty && !maxPulled.isZero) {
        final current = await getInboundWatermark(pid);
        final best = maxPulled > current ? maxPulled : current;
        final nowIso = DateTime.now().toUtc().toIso8601String();
        await _db.customStatement(
          '''
          INSERT INTO sync_peer_watermarks(
            peer_id, last_pulled_hlc_wall_ms, last_pulled_hlc_logical, last_pulled_device_id, updated_at
          ) VALUES (?, ?, ?, ?, ?)
          ON CONFLICT(peer_id) DO UPDATE SET
            last_pulled_hlc_wall_ms = excluded.last_pulled_hlc_wall_ms,
            last_pulled_hlc_logical = excluded.last_pulled_hlc_logical,
            last_pulled_device_id = excluded.last_pulled_device_id,
            updated_at = excluded.updated_at
          ''',
          [pid, best.wallMs, best.logical, best.deviceId, nowIso],
        );
      }
    });

    return SyncApplyReport(
      insertedOps: inserted,
      duplicateOps: duplicates,
      quarantinedSkewOps: quarantinedSkew,
      materializedEntities: touched.length,
      fsrsReplayedCards: replayedCards.length,
      clock: clock.current,
    );
  }

  /// Watermark-safe oplog compaction (`ADR-011`):
  /// - Prunes superseded LWW history older than both [retentionCutoffMs] AND `min(last_pushed_hlc)`
  ///   across all registered peers so tombstones are NEVER dropped before every peer has synced them.
  Future<SyncCompactionReport> compactOplog({
    required int retentionCutoffMs,
  }) async {
    final peerRows = await _db
        .customSelect(
          'SELECT last_pushed_hlc_wall_ms, last_pushed_hlc_logical, last_pushed_device_id '
          'FROM sync_peer_watermarks',
        )
        .get();

    var minWatermark = HlcTimestamp(
      wallMs: retentionCutoffMs,
      logical: 0,
      deviceId: '',
    );
    if (peerRows.isNotEmpty) {
      HlcTimestamp? smallest;
      for (final r in peerRows) {
        final wm = HlcTimestamp(
          wallMs: r.read<int>('last_pushed_hlc_wall_ms'),
          logical: r.read<int>('last_pushed_hlc_logical'),
          deviceId: r.read<String>('last_pushed_device_id'),
        );
        if (smallest == null || wm < smallest) {
          smallest = wm;
        }
      }
      if (smallest != null && smallest < minWatermark) {
        minWatermark = smallest;
      }
    }

    var pruned = 0;
    var preservedTombstones = 0;

    await _db.transaction(() async {
      final entities = await _db
          .customSelect(
            "SELECT DISTINCT entity_type, entity_id FROM sync_oplog WHERE merge_strategy = 'lww_register'",
          )
          .get();

      for (final e in entities) {
        final etype = e.read<String>('entity_type');
        final eid = e.read<String>('entity_id');
        final ops = await _db.customSelect(
          '''
          SELECT op_id, hlc_wall_ms, hlc_logical, device_id, is_deleted
          FROM sync_oplog
          WHERE entity_type = ? AND entity_id = ?
          ORDER BY hlc_wall_ms DESC, hlc_logical DESC, device_id DESC
          ''',
          variables: [Variable<String>(etype), Variable<String>(eid)],
        ).get();

        if (ops.isEmpty) continue;
        final latest = ops.first;
        final latestHlc = HlcTimestamp(
          wallMs: latest.read<int>('hlc_wall_ms'),
          logical: latest.read<int>('hlc_logical'),
          deviceId: latest.read<String>('device_id'),
        );
        final latestIsTombstone = latest.read<int>('is_deleted') != 0;

        // Always keep latest op if live, OR if it's a tombstone not yet confirmed by all peers.
        if (latestIsTombstone) {
          if (latestHlc <= minWatermark &&
              latestHlc.wallMs <= retentionCutoffMs) {
            await _db.customStatement(
              'DELETE FROM sync_oplog WHERE op_id = ?',
              [latest.read<String>('op_id')],
            );
            pruned++;
          } else {
            preservedTombstones++;
          }
        }

        // Superseded historical ops older than minWatermark & retentionCutoff can be pruned safely.
        for (var i = 1; i < ops.length; i++) {
          final hist = ops[i];
          final histHlc = HlcTimestamp(
            wallMs: hist.read<int>('hlc_wall_ms'),
            logical: hist.read<int>('hlc_logical'),
            deviceId: hist.read<String>('device_id'),
          );
          if (histHlc <= minWatermark && histHlc.wallMs <= retentionCutoffMs) {
            await _db.customStatement(
              'DELETE FROM sync_oplog WHERE op_id = ?',
              [hist.read<String>('op_id')],
            );
            pruned++;
          }
        }
      }
    });

    return SyncCompactionReport(
      prunedOps: pruned,
      preservedTombstones: preservedTombstones,
      minPeerWatermark: minWatermark,
    );
  }

  Future<bool> _insertOpTx(SyncOp op) async {
    final existing = await _db.customSelect(
      'SELECT 1 FROM sync_oplog WHERE op_id = ? LIMIT 1',
      variables: [Variable<String>(op.opId)],
    ).get();
    if (existing.isNotEmpty) return false;

    await _db.customStatement(
      '''
      INSERT INTO sync_oplog(
        op_id, hlc_wall_ms, hlc_logical, device_id, entity_type, entity_id,
        merge_strategy, is_deleted, payload_json, schema_rev, scheduler_version, created_at
      ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
      ''',
      [
        op.opId,
        op.hlcWallMs,
        op.hlcLogical,
        op.deviceId,
        op.entityType,
        op.entityId,
        op.mergeStrategy,
        op.isDeleted ? 1 : 0,
        op.payloadJson,
        op.schemaRev,
        op.schedulerVersion,
        op.createdAt,
      ],
    );
    return true;
  }

  Future<String?> _materializeEntityTx(String etype, String eid) async {
    if (etype == 'flashcard_review') {
      return _materializeFlashcardReviewTx(eid);
    }
    if (etype == 'file_revision') {
      await _materializeFileRevisionTx(eid);
      return null;
    }

    final rows = await _db.customSelect(
      '''
      SELECT is_deleted, payload_json, scheduler_version, created_at
      FROM sync_oplog
      WHERE entity_type = ? AND entity_id = ?
      ORDER BY hlc_wall_ms DESC, hlc_logical DESC, device_id DESC
      LIMIT 1
      ''',
      variables: [Variable<String>(etype), Variable<String>(eid)],
    ).get();
    if (rows.isEmpty) return null;

    final win = rows.first;
    final isDel = win.read<int>('is_deleted') != 0;
    final p = _decodeMap(win.read<String>('payload_json'));
    final tsIso = win.read<String>('created_at');

    switch (etype) {
      case 'annotation':
        await _matAnnotationTx(eid, isDel, p, tsIso);
        return null;
      case 'note':
        await _matNoteTx(eid, isDel, p, tsIso);
        return null;
      case 'collection':
        await _matCollectionTx(eid, isDel, p, tsIso);
        return null;
      case 'collection_item':
        await _matCollectionItemTx(eid, isDel, p, tsIso);
        return null;
      case 'knowledge_link':
        await _matKnowledgeLinkTx(eid, isDel, p, tsIso);
        return null;
      case 'canvas_board':
        await _matCanvasBoardTx(eid, isDel, p, tsIso);
        return null;
      case 'flashcard':
        return _matFlashcardTx(
          eid,
          isDel,
          p,
          win.read<String>('scheduler_version'),
          tsIso,
        );
      default:
        return null;
    }
  }

  Future<String?> _materializeFlashcardReviewTx(String eid) async {
    final rows = await _db.customSelect(
      '''
      SELECT payload_json, created_at
      FROM sync_oplog
      WHERE entity_type = 'flashcard_review' AND entity_id = ? AND is_deleted = 0
      ORDER BY hlc_wall_ms ASC, hlc_logical ASC, device_id ASC
      ''',
      variables: [Variable<String>(eid)],
    ).get();

    String? affectedCard;
    for (final r in rows) {
      final p = _decodeMap(r.read<String>('payload_json'));
      final cid = (p['card_id'] as String? ?? '').trim();
      final rating = (p['rating'] as num? ?? 0).toInt();
      final revAt =
          (p['reviewed_at'] as String? ?? r.read<String>('created_at')).trim();
      if (cid.isEmpty || rating < 1 || rating > 4 || revAt.isEmpty) continue;

      final cardExists = await _db.customSelect(
        'SELECT 1 FROM flashcards WHERE card_id = ? LIMIT 1',
        variables: [Variable<String>(cid)],
      ).get();
      if (cardExists.isEmpty) continue;

      final dup = await _db.customSelect(
        'SELECT 1 FROM flashcard_reviews WHERE card_id = ? AND rating = ? AND reviewed_at = ? LIMIT 1',
        variables: [
          Variable<String>(cid),
          Variable<int>(rating),
          Variable<String>(revAt),
        ],
      ).get();
      if (dup.isEmpty) {
        await _db.customStatement(
          '''
          INSERT INTO flashcard_reviews(card_id, rating, prev_state, next_state, scheduled_days, reviewed_at)
          VALUES (?, ?, ?, ?, ?, ?)
          ''',
          [
            cid,
            rating,
            (p['prev_state'] as String? ?? ''),
            (p['next_state'] as String? ?? ''),
            (p['scheduled_days'] as num? ?? 0.0).toDouble(),
            revAt,
          ],
        );
      }
      affectedCard = cid;
    }
    return affectedCard;
  }

  Future<void> _materializeFileRevisionTx(String eid) async {
    final rows = await _db.customSelect(
      '''
      SELECT payload_json, created_at
      FROM sync_oplog
      WHERE entity_type = 'file_revision' AND entity_id = ? AND is_deleted = 0
      ORDER BY hlc_wall_ms ASC, hlc_logical ASC, device_id ASC
      ''',
      variables: [Variable<String>(eid)],
    ).get();
    for (final r in rows) {
      final p = _decodeMap(r.read<String>('payload_json'));
      await _db.customStatement(
        '''
        INSERT OR IGNORE INTO file_revisions(
          rev_id, item_id, rel_path, sha256, size_bytes, mime_type, encoding,
          snapshot_path, summary, diff_preview, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ''',
        [
          eid,
          p['item_id'] as String? ?? '',
          p['rel_path'] as String? ?? '',
          p['sha256'] as String? ?? '',
          (p['size_bytes'] as num? ?? 0).toInt(),
          p['mime_type'] as String? ?? '',
          p['encoding'] as String? ?? 'utf-8',
          p['snapshot_path'] as String? ?? '',
          p['summary'] as String? ?? '',
          p['diff_preview'] as String? ?? '',
          p['created_at'] as String? ?? r.read<String>('created_at'),
        ],
      );
    }
  }

  Future<void> _matAnnotationTx(
    String eid,
    bool isDel,
    Map<String, dynamic> p,
    String tsIso,
  ) async {
    if (isDel) {
      await _db
          .customStatement('DELETE FROM annotations WHERE ann_id = ?', [eid]);
      return;
    }
    await _db.customStatement(
      '''
      INSERT INTO annotations(ann_id, doc_uid, item_id, locator, quote_text, note_md, color, created_at, updated_at)
      VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
      ON CONFLICT(ann_id) DO UPDATE SET
        doc_uid = excluded.doc_uid,
        item_id = excluded.item_id,
        locator = excluded.locator,
        quote_text = excluded.quote_text,
        note_md = excluded.note_md,
        color = excluded.color,
        updated_at = excluded.updated_at
      ''',
      [
        eid,
        p['doc_uid'] as String? ?? '',
        p['item_id'] as String? ?? '',
        p['locator'] as String? ?? '',
        p['quote_text'] as String? ?? '',
        p['note_md'] as String? ?? '',
        p['color'] as String? ?? 'yellow',
        p['created_at'] as String? ?? tsIso,
        tsIso,
      ],
    );
  }

  Future<void> _matNoteTx(
    String eid,
    bool isDel,
    Map<String, dynamic> p,
    String tsIso,
  ) async {
    if (isDel) {
      await _db.customStatement('DELETE FROM notes WHERE note_id = ?', [eid]);
      await _db
          .customStatement('DELETE FROM notes_fts WHERE note_id = ?', [eid]);
      return;
    }
    final title = p['title'] as String? ?? '';
    final bodyMd = p['body_md'] as String? ?? '';
    final aliasesJson = p['aliases_json'] as String? ?? '[]';
    final tagsJson = p['tags_json'] as String? ?? '[]';
    final wordCount = (p['word_count'] as num?)?.toInt() ??
        bodyMd.trim().split(RegExp(r'\s+')).where((w) => w.isNotEmpty).length;

    await _db.customStatement(
      '''
      INSERT INTO notes(
        note_id, doc_uid, title, body_md, links_json, obsidian_rel_path, created_at, updated_at,
        note_type, aliases_json, tags_json, properties_json, folder_path, word_count, is_pinned, daily_date
      ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
      ON CONFLICT(note_id) DO UPDATE SET
        doc_uid = excluded.doc_uid,
        title = excluded.title,
        body_md = excluded.body_md,
        links_json = excluded.links_json,
        obsidian_rel_path = excluded.obsidian_rel_path,
        updated_at = excluded.updated_at,
        note_type = excluded.note_type,
        aliases_json = excluded.aliases_json,
        tags_json = excluded.tags_json,
        properties_json = excluded.properties_json,
        folder_path = excluded.folder_path,
        word_count = excluded.word_count,
        is_pinned = excluded.is_pinned,
        daily_date = excluded.daily_date
      ''',
      [
        eid,
        p['doc_uid'] as String? ?? '',
        title,
        bodyMd,
        p['links_json'] as String? ?? '[]',
        p['obsidian_rel_path'] as String? ?? '',
        p['created_at'] as String? ?? tsIso,
        tsIso,
        p['note_type'] as String? ?? 'permanent',
        aliasesJson,
        tagsJson,
        p['properties_json'] as String? ?? '{}',
        p['folder_path'] as String? ?? '',
        wordCount,
        (p['is_pinned'] as num? ?? 0).toInt(),
        p['daily_date'] as String? ?? '',
      ],
    );

    await _db.customStatement('DELETE FROM notes_fts WHERE note_id = ?', [eid]);
    await _db.customStatement(
      'INSERT INTO notes_fts(note_id, title, title_ascii, aliases, tags, body_ascii) VALUES (?, ?, ?, ?, ?, ?)',
      [
        eid,
        title,
        VietnameseText.stripAccents(title).toLowerCase(),
        _joinJsonList(aliasesJson),
        _joinJsonList(tagsJson),
        VietnameseText.stripAccents(bodyMd).toLowerCase(),
      ],
    );
  }

  Future<void> _matCollectionTx(
    String eid,
    bool isDel,
    Map<String, dynamic> p,
    String tsIso,
  ) async {
    if (isDel) {
      await _db
          .customStatement('DELETE FROM collections WHERE col_id = ?', [eid]);
      return;
    }
    await _db.customStatement(
      '''
      INSERT INTO collections(col_id, name, description, filter_json, created_at, updated_at)
      VALUES (?, ?, ?, ?, ?, ?)
      ON CONFLICT(col_id) DO UPDATE SET
        name = excluded.name,
        description = excluded.description,
        filter_json = excluded.filter_json,
        updated_at = excluded.updated_at
      ''',
      [
        eid,
        p['name'] as String? ?? '',
        p['description'] as String? ?? '',
        p['filter_json'] as String? ?? '{}',
        p['created_at'] as String? ?? tsIso,
        tsIso,
      ],
    );
  }

  Future<void> _matCollectionItemTx(
    String eid,
    bool isDel,
    Map<String, dynamic> p,
    String tsIso,
  ) async {
    final parts = eid.split('::');
    final colId =
        (p['col_id'] as String? ?? (parts.isNotEmpty ? parts[0] : '')).trim();
    final docUid =
        (p['doc_uid'] as String? ?? (parts.length > 1 ? parts[1] : '')).trim();
    if (colId.isEmpty || docUid.isEmpty) return;

    if (isDel) {
      await _db.customStatement(
        'DELETE FROM collection_items WHERE col_id = ? AND doc_uid = ?',
        [colId, docUid],
      );
      return;
    }
    final colExists = await _db.customSelect(
      'SELECT 1 FROM collections WHERE col_id = ? LIMIT 1',
      variables: [Variable<String>(colId)],
    ).get();
    if (colExists.isEmpty) return;

    await _db.customStatement(
      'INSERT OR REPLACE INTO collection_items(col_id, doc_uid, added_at) VALUES (?, ?, ?)',
      [colId, docUid, p['added_at'] as String? ?? tsIso],
    );
  }

  Future<void> _matKnowledgeLinkTx(
    String eid,
    bool isDel,
    Map<String, dynamic> p,
    String tsIso,
  ) async {
    final srcKind = (p['source_kind'] as String? ?? 'note').trim();
    final srcId = (p['source_id'] as String? ?? '').trim();
    final tgtKind = (p['target_kind'] as String? ?? 'note').trim();
    final tgtId = (p['target_id'] as String? ?? '').trim();
    final rel = (p['relation'] as String? ?? 'wikilink').trim();
    if (srcId.isEmpty || tgtId.isEmpty) return;

    await _db.customStatement(
      'DELETE FROM knowledge_links WHERE source_kind = ? AND source_id = ? AND target_kind = ? AND target_id = ? AND relation = ?',
      [srcKind, srcId, tgtKind, tgtId, rel],
    );
    if (isDel) return;

    await _db.customStatement(
      '''
      INSERT INTO knowledge_links(
        source_kind, source_id, target_kind, target_id, target_raw, target_heading,
        alias_text, relation, context_snippet, weight, is_manual, created_at, updated_at
      ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
      ''',
      [
        srcKind,
        srcId,
        tgtKind,
        tgtId,
        p['target_raw'] as String? ?? '',
        p['target_heading'] as String? ?? '',
        p['alias_text'] as String? ?? '',
        rel,
        p['context_snippet'] as String? ?? '',
        (p['weight'] as num? ?? 1.0).toDouble(),
        (p['is_manual'] as num? ?? 0).toInt(),
        p['created_at'] as String? ?? tsIso,
        tsIso,
      ],
    );
  }

  Future<void> _matCanvasBoardTx(
    String eid,
    bool isDel,
    Map<String, dynamic> p,
    String tsIso,
  ) async {
    if (isDel) {
      await _db.customStatement(
          'DELETE FROM canvas_boards WHERE canvas_id = ?', [eid]);
      return;
    }
    await _db.customStatement(
      '''
      INSERT INTO canvas_boards(canvas_id, title, description, nodes_json, edges_json, viewport_json, created_at, updated_at)
      VALUES (?, ?, ?, ?, ?, ?, ?, ?)
      ON CONFLICT(canvas_id) DO UPDATE SET
        title = excluded.title,
        description = excluded.description,
        nodes_json = excluded.nodes_json,
        edges_json = excluded.edges_json,
        viewport_json = excluded.viewport_json,
        updated_at = excluded.updated_at
      ''',
      [
        eid,
        p['title'] as String? ?? '',
        p['description'] as String? ?? '',
        p['nodes_json'] as String? ?? '[]',
        p['edges_json'] as String? ?? '[]',
        p['viewport_json'] as String? ?? '{}',
        p['created_at'] as String? ?? tsIso,
        tsIso,
      ],
    );
  }

  Future<String?> _matFlashcardTx(
    String eid,
    bool isDel,
    Map<String, dynamic> p,
    String opSchedulerVersion,
    String tsIso,
  ) async {
    if (isDel) {
      await _db
          .customStatement('DELETE FROM flashcards WHERE card_id = ?', [eid]);
      return null;
    }
    final schedRaw =
        (p['scheduler_version'] as String? ?? opSchedulerVersion).trim();
    final schedWire = schedRaw.isEmpty
        ? FsrsSchedulerVersion.fsrs45Upstream.wireId
        : FsrsSchedulerVersion.fromWireId(schedRaw).wireId;

    // Preserve FSRS schedule fields via replay (ADR-011): only metadata fields are LWW-updated;
    // scheduling state is re-derived deterministically from the merged `flashcard_reviews` G-Set.
    await _db.customStatement(
      '''
      INSERT INTO flashcards(
        card_id, source_kind, source_id, deck, card_type, front_md, back_md, tags_json,
        scheduler_version, stability, difficulty, elapsed_days, scheduled_days, reps, lapses,
        state, due_at, last_review_at, suspended, created_at, updated_at
      ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
      ON CONFLICT(card_id) DO UPDATE SET
        source_kind = excluded.source_kind,
        source_id = excluded.source_id,
        deck = excluded.deck,
        card_type = excluded.card_type,
        front_md = excluded.front_md,
        back_md = excluded.back_md,
        tags_json = excluded.tags_json,
        scheduler_version = excluded.scheduler_version,
        suspended = excluded.suspended,
        updated_at = excluded.updated_at
      ''',
      [
        eid,
        p['source_kind'] as String? ?? 'manual',
        p['source_id'] as String? ?? '',
        p['deck'] as String? ?? 'Mặc định',
        p['card_type'] as String? ?? 'qa',
        p['front_md'] as String? ?? '',
        p['back_md'] as String? ?? '',
        p['tags_json'] as String? ?? '[]',
        schedWire,
        (p['stability'] as num? ?? 0.0).toDouble(),
        (p['difficulty'] as num? ?? 5.0).toDouble(),
        (p['elapsed_days'] as num? ?? 0.0).toDouble(),
        (p['scheduled_days'] as num? ?? 0.0).toDouble(),
        (p['reps'] as num? ?? 0).toInt(),
        (p['lapses'] as num? ?? 0).toInt(),
        p['state'] as String? ?? 'new',
        p['due_at'] as String? ?? '',
        p['last_review_at'] as String? ?? '',
        (p['suspended'] as num? ?? 0).toInt(),
        p['created_at'] as String? ?? tsIso,
        tsIso,
      ],
    );
    return eid;
  }

  /// Deterministically replays all merged `flashcard_reviews` for [cardId] using the exact
  /// `scheduler_version` (`fsrs_kas_legacy_v1` or `fsrs_4_5_upstream`, `ADR-008` + `ADR-011`).
  Future<void> _replayFlashcardFsrsStateTx(String cardId) async {
    final cardRows = await _db.customSelect(
      'SELECT scheduler_version FROM flashcards WHERE card_id = ? LIMIT 1',
      variables: [Variable<String>(cardId)],
    ).get();
    if (cardRows.isEmpty) return;

    final schedVersion = FsrsSchedulerVersion.fromWireId(
      cardRows.first.read<String>('scheduler_version'),
    );

    final reviewRows = await _db.customSelect(
      '''
      SELECT rating, reviewed_at
      FROM flashcard_reviews
      WHERE card_id = ?
      ORDER BY reviewed_at ASC, review_id ASC
      ''',
      variables: [Variable<String>(cardId)],
    ).get();
    if (reviewRows.isEmpty) return;

    var state = FsrsScheduleInput(
      schedulerVersion: schedVersion,
      state: 'new',
      stability: 0.0,
      difficulty: 5.0,
      reps: 0,
      lapses: 0,
      lastReviewAtUtc: null,
    );
    FsrsScheduleOutput? lastOut;

    for (final r in reviewRows) {
      final rating = r.read<int>('rating');
      final revAtRaw = r.read<String>('reviewed_at');
      final revAt = DateTime.tryParse(revAtRaw)?.toUtc();
      if (revAt == null || rating < 1 || rating > 4) continue;

      final out = HybridFsrsEngine.schedule(
        card: state,
        rating: rating,
        nowUtc: revAt,
      );
      lastOut = out;
      state = FsrsScheduleInput(
        schedulerVersion: schedVersion,
        state: out.state,
        stability: out.stability,
        difficulty: out.difficulty,
        reps: out.reps,
        lapses: out.lapses,
        lastReviewAtUtc: out.lastReviewAtUtc,
      );
    }

    if (lastOut != null) {
      await _db.customStatement(
        '''
        UPDATE flashcards
        SET stability = ?, difficulty = ?, elapsed_days = ?, scheduled_days = ?,
            reps = ?, lapses = ?, state = ?, due_at = ?, last_review_at = ?
        WHERE card_id = ?
        ''',
        [
          lastOut.stability,
          lastOut.difficulty,
          lastOut.elapsedDays,
          lastOut.scheduledDays,
          lastOut.reps,
          lastOut.lapses,
          lastOut.state,
          lastOut.dueAtIso,
          lastOut.lastReviewAtIso,
          cardId,
        ],
      );
    }
  }

  static SyncOp _rowToOp(QueryRow r) => SyncOp(
        opId: r.read<String>('op_id'),
        hlcWallMs: r.read<int>('hlc_wall_ms'),
        hlcLogical: r.read<int>('hlc_logical'),
        deviceId: r.read<String>('device_id'),
        entityType: r.read<String>('entity_type'),
        entityId: r.read<String>('entity_id'),
        mergeStrategy: r.read<String>('merge_strategy'),
        isDeleted: r.read<int>('is_deleted') != 0,
        payloadJson: r.read<String>('payload_json'),
        schemaRev: r.read<int>('schema_rev'),
        schedulerVersion: r.read<String>('scheduler_version'),
        createdAt: r.read<String>('created_at'),
      );

  static Map<String, dynamic> _decodeMap(String raw) {
    try {
      final decoded = jsonDecode(raw);
      return decoded is Map<String, dynamic> ? decoded : const {};
    } on Object {
      return const {};
    }
  }

  static String _joinJsonList(String raw) {
    try {
      final decoded = jsonDecode(raw);
      if (decoded is List) {
        return decoded.where((e) => e != null).map((e) => '$e').join(' ');
      }
      return '';
    } on Object {
      return '';
    }
  }
}

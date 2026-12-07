import 'dart:ffi' as ffi;
import 'dart:math' as math;
import 'dart:typed_data';

import 'package:drift/drift.dart';
import 'package:ffi/ffi.dart';
import 'package:kas_ai/kas_ai.dart';
import 'package:kas_core/kas_core.dart';
import 'package:kas_database/kas_database.dart';
import 'package:kas_domain/kas_domain.dart';
import 'package:kas_ffi/kas_ffi.dart';

import 'text_chunker.dart';
import 'vector_codec.dart';

final class HybridRagHit {
  const HybridRagHit({
    required this.chunkId,
    required this.docUid,
    required this.itemId,
    required this.heading,
    required this.locator,
    required this.textContent,
    required this.rrfScore,
    required this.vectorScore,
    required this.ftsRank,
    required this.vectorRank,
  });

  final int chunkId;
  final String docUid;
  final String itemId;
  final String heading;
  final String locator;
  final String textContent;
  final double rrfScore;
  final double vectorScore;
  final int? ftsRank;
  final int? vectorRank;
}

final class RelatedDocumentHit {
  const RelatedDocumentHit({
    required this.docUid,
    required this.itemId,
    required this.similarity,
    required this.chunkCount,
  });

  final String docUid;
  final String itemId;
  final double similarity;
  final int chunkCount;
}

final class RagIndexSummary {
  const RagIndexSummary({
    required this.docUid,
    required this.chunkCount,
    required this.embedModel,
    required this.dim,
  });

  final String docUid;
  final int chunkCount;
  final String embedModel;
  final int dim;
}

/// Local-first Hybrid RAG engine combining SQLite FTS5 BM25 + Rust SIMD Vector KNN +
/// Vietnamese NFC exact-tone reranking + Reciprocal Rank Fusion (`RRF k = 60`) (`ADR-012`).
///
/// Key invariants:
/// - `doc_chunks.vector_f32` (IEEE-754 LE float32 BLOB) is the single source of truth.
/// - Atomic `upsertDocumentChunks` purges stale `doc_chunks`, `chunks_fts`, and `document_centroids`
///   within the same SQLite transaction (0 orphan rows guaranteed).
/// - Bounded paged vector scanning keeps peak RAM well below Android's 120 MB budget even on 200k+ chunks.
/// - `findRelatedDocuments` queries only `document_centroids` (O(num_docs) vectors, zero raw text load).
final class HybridRagEngine {
  HybridRagEngine({
    required KasDriftDatabase db,
    KasAiProviderService? aiService,
    VectorEnginePort? vectorEngine,
    this.chunker = const AcademicTextChunker(),
    this.rrfK = 60,
    this.scanPageSize = 4096,
  })  : _db = db,
        _vectorEngine = vectorEngine ?? KasVectorEngineFactory.create(),
        _aiService = aiService ??
            KasAiProviderService(
              vectorEngine: vectorEngine ?? KasVectorEngineFactory.create(),
            );

  final KasDriftDatabase _db;
  final KasAiProviderService _aiService;
  final VectorEnginePort _vectorEngine;
  final AcademicTextChunker chunker;
  final int rrfK;
  final int scanPageSize;

  /// Atomically replaces all chunks, FTS5 entries, and the document centroid for [docUid].
  Future<Result<RagIndexSummary>> upsertDocumentText({
    required String docUid,
    required String itemId,
    required String text,
    AiProviderConfig embedConfig = const AiProviderConfig(
      kind: AiProviderKind.localOffline,
    ),
    int defaultPageNo = 1,
  }) async {
    final drafts = chunker.split(text, defaultPageNo: defaultPageNo);
    return upsertDocumentChunks(
      docUid: docUid,
      itemId: itemId,
      chunks: drafts,
      embedConfig: embedConfig,
    );
  }

  /// Atomically replaces pre-split [chunks] for [docUid], embeds them, and updates `document_centroids`.
  Future<Result<RagIndexSummary>> upsertDocumentChunks({
    required String docUid,
    required String itemId,
    required List<TextChunkDraft> chunks,
    AiProviderConfig embedConfig = const AiProviderConfig(
      kind: AiProviderKind.localOffline,
    ),
  }) async {
    final nowIso = DateTime.now().toUtc().toIso8601String();
    if (chunks.isEmpty) {
      await deleteDocumentChunks(docUid: docUid, itemId: itemId);
      return Ok(
        RagIndexSummary(
          docUid: docUid,
          chunkCount: 0,
          embedModel: embedConfig.canonicalEmbedModelId,
          dim: embedConfig.localDim,
        ),
      );
    }

    final embedRes = await _aiService.embedTexts(
      config: embedConfig,
      texts: [for (final c in chunks) c.text],
    );
    if (embedRes.isErr) return Err(embedRes.failureOrNull!);
    final batch = embedRes.valueOrNull!;
    final canonicalModel = CanonicalEmbeddingModelId.format(
      embedConfig.kind == AiProviderKind.localOffline
          ? 'local_vi_nfc'
          : batch.modelId.split(':').first,
      batch.modelId,
      localDim: batch.dim,
    );
    final centroid = VectorBlobCodec.computeCentroid(batch.vectors);

    await _db.transaction(() async {
      await _deleteChunksTx(docUid: docUid, itemId: itemId);

      for (var i = 0; i < chunks.length; i++) {
        final draft = chunks[i];
        final textAscii = VietnameseText.stripAccents(draft.text);
        final blob = VectorBlobCodec.pack(batch.vectors[i]);
        final chunkId = await _db.customInsert(
          '''
          INSERT INTO doc_chunks(
            item_id, doc_uid, chunk_index, page_no, heading,
            text_content, text_ascii, locator, embed_model, vector_f32, updated_at
          ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
          ''',
          variables: [
            Variable<String>(itemId),
            Variable<String>(docUid),
            Variable<int>(draft.chunkIndex),
            Variable<int>(draft.pageNo),
            Variable<String>(draft.heading),
            Variable<String>(draft.text),
            Variable<String>(textAscii),
            Variable<String>(draft.locator),
            Variable<String>(canonicalModel),
            Variable<Uint8List>(blob),
            Variable<String>(nowIso),
          ],
        );

        await _db.customStatement(
          'INSERT INTO chunks_fts(chunk_id, item_id, text_ascii) VALUES (?, ?, ?)',
          [chunkId, itemId, textAscii],
        );
      }

      if (centroid.isNotEmpty) {
        await _db.customStatement(
          '''
          INSERT OR REPLACE INTO document_centroids(
            doc_uid, item_id, embed_model, chunk_count, dim, centroid_f32, updated_at
          ) VALUES (?, ?, ?, ?, ?, ?, ?)
          ''',
          [
            docUid,
            itemId,
            canonicalModel,
            chunks.length,
            batch.dim,
            VectorBlobCodec.pack(centroid),
            nowIso,
          ],
        );
      }

      await _db.customStatement(
        'UPDATE documents SET chunk_count = ?, updated_at = ? WHERE doc_uid = ?',
        [chunks.length, nowIso, docUid],
      );
    });

    return Ok(
      RagIndexSummary(
        docUid: docUid,
        chunkCount: chunks.length,
        embedModel: canonicalModel,
        dim: batch.dim,
      ),
    );
  }

  /// Atomically deletes all chunks, FTS5 entries, and centroids belonging to [docUid]/[itemId].
  Future<void> deleteDocumentChunks({
    required String docUid,
    String itemId = '',
  }) async {
    await _db.transaction(() async {
      await _deleteChunksTx(docUid: docUid, itemId: itemId);
      await _db.customStatement(
        'UPDATE documents SET chunk_count = 0 WHERE doc_uid = ?',
        [docUid],
      );
    });
  }

  Future<void> _deleteChunksTx({
    required String docUid,
    required String itemId,
  }) async {
    final existing = await _db
        .customSelect(
          itemId.isEmpty
              ? 'SELECT chunk_id FROM doc_chunks WHERE doc_uid = ?'
              : 'SELECT chunk_id FROM doc_chunks WHERE doc_uid = ? OR item_id = ?',
          variables: itemId.isEmpty
              ? [Variable<String>(docUid)]
              : [Variable<String>(docUid), Variable<String>(itemId)],
        )
        .get();

    for (final row in existing) {
      final cid = row.read<int>('chunk_id');
      await _db.customStatement(
        'DELETE FROM chunks_fts WHERE chunk_id = ?',
        [cid],
      );
    }
    if (itemId.isEmpty) {
      await _db.customStatement(
        'DELETE FROM doc_chunks WHERE doc_uid = ?',
        [docUid],
      );
    } else {
      await _db.customStatement(
        'DELETE FROM doc_chunks WHERE doc_uid = ? OR item_id = ?',
        [docUid, itemId],
      );
    }
    await _db.customStatement(
      'DELETE FROM document_centroids WHERE doc_uid = ?',
      [docUid],
    );
  }

  /// Executes Hybrid RAG retrieval combining FTS5 BM25 + paged Rust SIMD Vector KNN + RRF (`k = 60`).
  Future<Result<List<HybridRagHit>>> searchHybrid({
    required String query,
    int limit = 10,
    List<String>? docUids,
    List<String>? itemIds,
    String? branchPrefix,
    AiProviderConfig embedConfig = const AiProviderConfig(
      kind: AiProviderKind.localOffline,
    ),
  }) async {
    final trimmed = query.trim();
    if (trimmed.isEmpty || limit <= 0) {
      return const Ok(<HybridRagHit>[]);
    }

    final candidateK = math.max(limit * 4, 40);

    // 1. FTS5 BM25 lexical retrieval (accentless Vietnamese support + scope filters).
    final ftsRanks = await _searchFts5(
      query: trimmed,
      limit: candidateK,
      docUids: docUids,
      itemIds: itemIds,
      branchPrefix: branchPrefix,
    );

    // 2. Embed query and run bounded paged Vector KNN (Rust SIMD or Dart fallback).
    final queryEmbedRes = await _aiService.embedTexts(
      config: embedConfig,
      texts: [trimmed],
    );
    if (queryEmbedRes.isErr) return Err(queryEmbedRes.failureOrNull!);
    final queryBatch = queryEmbedRes.valueOrNull!;
    final queryVec = queryBatch.vectors.first;
    final expectedModel = CanonicalEmbeddingModelId.format(
      embedConfig.kind == AiProviderKind.localOffline
          ? 'local_vi_nfc'
          : queryBatch.modelId.split(':').first,
      queryBatch.modelId,
      localDim: queryBatch.dim,
    );

    final vecHits = await _searchVectorPaged(
      queryVec: queryVec,
      embedModel: expectedModel,
      topK: candidateK,
      docUids: docUids,
      itemIds: itemIds,
      branchPrefix: branchPrefix,
    );

    final vecRanks = <int, int>{};
    final vecScores = <int, double>{};
    for (var i = 0; i < vecHits.length; i++) {
      vecRanks[vecHits[i].chunkId] = i + 1;
      vecScores[vecHits[i].chunkId] = vecHits[i].score;
    }

    // 3. Reciprocal Rank Fusion (RRF k=60) + Vietnamese NFC exact-tone boost.
    final candidateIds = <int>{...ftsRanks.keys, ...vecRanks.keys};
    if (candidateIds.isEmpty) return const Ok(<HybridRagHit>[]);

    final placeholders = List.filled(candidateIds.length, '?').join(', ');
    final idList = candidateIds.toList(growable: false);
    final rows = await _db.customSelect(
      '''
      SELECT chunk_id, doc_uid, item_id, heading, locator, text_content
      FROM doc_chunks
      WHERE chunk_id IN ($placeholders)
      ''',
      variables: [for (final id in idList) Variable<int>(id)],
    ).get();

    final queryNfcLower = trimmed.toLowerCase();
    final queryTokensNfc = _extractNfcTokens(queryNfcLower);
    final hits = <HybridRagHit>[];

    for (final row in rows) {
      final chunkId = row.read<int>('chunk_id');
      final text = row.read<String>('text_content');
      final fRank = ftsRanks[chunkId];
      final vRank = vecRanks[chunkId];

      var rrf = 0.0;
      if (fRank != null) rrf += 1.0 / (rrfK + fRank);
      if (vRank != null) rrf += 1.0 / (rrfK + vRank);

      // Vietnamese NFC exact-tone reranking boost (`ADR-012`).
      final textLower = text.toLowerCase();
      if (queryNfcLower.length >= 3 && textLower.contains(queryNfcLower)) {
        rrf += 0.012;
      } else if (queryTokensNfc.isNotEmpty) {
        var matched = 0;
        for (final tok in queryTokensNfc) {
          if (textLower.contains(tok)) matched++;
        }
        rrf += 0.006 * (matched / queryTokensNfc.length);
      }

      hits.add(
        HybridRagHit(
          chunkId: chunkId,
          docUid: row.read<String>('doc_uid'),
          itemId: row.read<String>('item_id'),
          heading: row.read<String>('heading'),
          locator: row.read<String>('locator'),
          textContent: text,
          rrfScore: rrf,
          vectorScore: vecScores[chunkId] ?? 0.0,
          ftsRank: fRank,
          vectorRank: vRank,
        ),
      );
    }

    hits.sort((a, b) {
      final cmp = b.rrfScore.compareTo(a.rrfScore);
      if (cmp != 0) return cmp;
      final vCmp = b.vectorScore.compareTo(a.vectorScore);
      return vCmp != 0 ? vCmp : a.chunkId.compareTo(b.chunkId);
    });

    return Ok(hits.take(limit).toList(growable: false));
  }

  /// Finds semantically related documents using ONLY precomputed `document_centroids`
  /// (O(num_docs) vectors, permanently fixing v3.0's full-vault RAM load OOM bug).
  Future<Result<List<RelatedDocumentHit>>> findRelatedDocuments({
    required String docUid,
    int limit = 8,
    double minSimilarity = 0.05,
  }) async {
    if (limit <= 0) return const Ok(<RelatedDocumentHit>[]);

    final targetRows = await _db.customSelect(
      '''
      SELECT embed_model, dim, centroid_f32
      FROM document_centroids
      WHERE doc_uid = ?
      ''',
      variables: [Variable<String>(docUid)],
    ).get();
    if (targetRows.isEmpty) {
      return const Ok(<RelatedDocumentHit>[]);
    }

    final targetModel = targetRows.first.read<String>('embed_model');
    final dim = targetRows.first.read<int>('dim');
    final targetVec = VectorBlobCodec.unpack(
        targetRows.first.read<Uint8List>('centroid_f32'));
    if (dim <= 0 || targetVec.length != dim) {
      return const Ok(<RelatedDocumentHit>[]);
    }

    final otherRows = await _db.customSelect(
      '''
      SELECT doc_uid, item_id, chunk_count, centroid_f32
      FROM document_centroids
      WHERE embed_model = ? AND dim = ? AND doc_uid != ?
      ''',
      variables: [
        Variable<String>(targetModel),
        Variable<int>(dim),
        Variable<String>(docUid),
      ],
    ).get();
    if (otherRows.isEmpty) return const Ok(<RelatedDocumentHit>[]);

    final count = otherRows.length;
    final ids = Int64List(count);
    final matrix = Float32List(count * dim);
    final meta = <int, ({String docUid, String itemId, int chunkCount})>{};

    var valid = 0;
    for (var i = 0; i < count; i++) {
      final row = otherRows[i];
      final vec = VectorBlobCodec.unpack(row.read<Uint8List>('centroid_f32'));
      if (vec.length != dim) continue;
      ids[valid] = valid;
      matrix.setRange(valid * dim, (valid + 1) * dim, vec);
      meta[valid] = (
        docUid: row.read<String>('doc_uid'),
        itemId: row.read<String>('item_id'),
        chunkCount: row.read<int>('chunk_count'),
      );
      valid++;
    }
    if (valid == 0) return const Ok(<RelatedDocumentHit>[]);

    final knnRes = await _vectorEngine.knnSearchFlat(
      chunkIds: Int64List.sublistView(ids, 0, valid),
      matrix: Float32List.sublistView(matrix, 0, valid * dim),
      dim: dim,
      query: targetVec,
      topK: limit,
      minScore: minSimilarity,
    );
    if (knnRes.isErr) return Err(knnRes.failureOrNull!);

    return Ok([
      for (final hit in knnRes.valueOrNull!)
        if (meta[hit.chunkId] case final m?)
          RelatedDocumentHit(
            docUid: m.docUid,
            itemId: m.itemId,
            similarity: hit.score,
            chunkCount: m.chunkCount,
          ),
    ]);
  }

  Future<Map<int, int>> _searchFts5({
    required String query,
    required int limit,
    List<String>? docUids,
    List<String>? itemIds,
    String? branchPrefix,
  }) async {
    final ftsQuery = VietnameseText.buildFts5Query(query);
    if (ftsQuery.isEmpty) return const {};

    final whereClauses = <String>['chunks_fts MATCH ?'];
    final vars = <Variable<Object>>[Variable<String>(ftsQuery)];

    _appendScopeFilters(
      whereClauses: whereClauses,
      vars: vars,
      docUids: docUids,
      itemIds: itemIds,
      branchPrefix: branchPrefix,
      chunkAlias: 'dc',
      itemAlias: 'it',
    );

    final joinItems = (branchPrefix != null && branchPrefix.trim().isNotEmpty)
        ? 'JOIN items it ON it.id = dc.item_id'
        : '';

    final rows = await _db.customSelect(
      '''
      SELECT dc.chunk_id
      FROM chunks_fts
      JOIN doc_chunks dc ON dc.chunk_id = chunks_fts.chunk_id
      $joinItems
      WHERE ${whereClauses.join(' AND ')}
      ORDER BY bm25(chunks_fts) ASC
      LIMIT ?
      ''',
      variables: [...vars, Variable<int>(limit)],
    ).get();

    final ranks = <int, int>{};
    for (var i = 0; i < rows.length; i++) {
      ranks[rows[i].read<int>('chunk_id')] = i + 1;
    }
    return ranks;
  }

  Future<List<VectorKnnHit>> _searchVectorPaged({
    required Float32List queryVec,
    required String embedModel,
    required int topK,
    List<String>? docUids,
    List<String>? itemIds,
    String? branchPrefix,
  }) async {
    final dim = queryVec.length;
    if (dim == 0) return const [];

    final whereClauses = <String>[
      'dc.vector_f32 IS NOT NULL',
      'dc.embed_model = ?',
      'dc.chunk_id > ?',
    ];
    final baseScopeClauses = <String>[];
    final baseScopeVars = <Variable<Object>>[];
    _appendScopeFilters(
      whereClauses: baseScopeClauses,
      vars: baseScopeVars,
      docUids: docUids,
      itemIds: itemIds,
      branchPrefix: branchPrefix,
      chunkAlias: 'dc',
      itemAlias: 'it',
    );
    whereClauses.addAll(baseScopeClauses);

    final joinItems = (branchPrefix != null && branchPrefix.trim().isNotEmpty)
        ? 'JOIN items it ON it.id = dc.item_id'
        : '';

    final rustEngine = _vectorEngine is RustVectorEngine ? _vectorEngine : null;

    // Allocate a SINGLE bounded page buffer (e.g., 4096 * 256 * 4 = 4 MB) reused across all pages.
    ffi.Pointer<ffi.Int64>? nativeIds;
    ffi.Pointer<ffi.Float>? nativeMatrix;
    ffi.Pointer<ffi.Float>? nativeQuery;
    if (rustEngine != null) {
      nativeIds = calloc<ffi.Int64>(scanPageSize);
      nativeMatrix = calloc<ffi.Float>(scanPageSize * dim);
      nativeQuery = calloc<ffi.Float>(dim);
      nativeQuery.asTypedList(dim).setAll(0, queryVec);
    }

    final dartIds = rustEngine == null ? Int64List(scanPageSize) : null;
    final dartMatrix =
        rustEngine == null ? Float32List(scanPageSize * dim) : null;

    final merged = <VectorKnnHit>[];
    var lastChunkId = 0;

    try {
      while (true) {
        final rows = await _db.customSelect(
          '''
          SELECT dc.chunk_id, dc.vector_f32
          FROM doc_chunks dc
          $joinItems
          WHERE ${whereClauses.join(' AND ')}
          ORDER BY dc.chunk_id ASC
          LIMIT ?
          ''',
          variables: [
            Variable<String>(embedModel),
            Variable<int>(lastChunkId),
            ...baseScopeVars,
            Variable<int>(scanPageSize),
          ],
        ).get();

        if (rows.isEmpty) break;
        lastChunkId = rows.last.read<int>('chunk_id');

        var pageCount = 0;
        if (rustEngine != null) {
          final idView = nativeIds!.asTypedList(scanPageSize);
          final matView = nativeMatrix!.asTypedList(scanPageSize * dim);
          for (final row in rows) {
            final blob = row.readNullable<Uint8List>('vector_f32');
            if (blob == null || blob.lengthInBytes != dim * 4) continue;
            final vec = VectorBlobCodec.unpack(blob);
            idView[pageCount] = row.read<int>('chunk_id');
            matView.setRange(pageCount * dim, (pageCount + 1) * dim, vec);
            pageCount++;
          }
          if (pageCount > 0) {
            final pageRes = rustEngine.knnSearchNativeBuffers(
              idsPtr: nativeIds,
              matrixPtr: nativeMatrix,
              count: pageCount,
              dim: dim,
              queryPtr: nativeQuery!,
              topK: topK,
              minScore: 0.0,
            );
            if (pageRes.isOk) {
              merged.addAll(pageRes.valueOrNull!);
            }
          }
        } else {
          for (final row in rows) {
            final blob = row.readNullable<Uint8List>('vector_f32');
            if (blob == null || blob.lengthInBytes != dim * 4) continue;
            final vec = VectorBlobCodec.unpack(blob);
            dartIds![pageCount] = row.read<int>('chunk_id');
            dartMatrix!.setRange(pageCount * dim, (pageCount + 1) * dim, vec);
            pageCount++;
          }
          if (pageCount > 0) {
            merged.addAll(
              DartVectorEngine.knnSearchFlatSync(
                chunkIds: Int64List.sublistView(dartIds!, 0, pageCount),
                matrix:
                    Float32List.sublistView(dartMatrix!, 0, pageCount * dim),
                dim: dim,
                query: queryVec,
                topK: topK,
                minScore: 0.0,
              ),
            );
          }
        }

        if (rows.length < scanPageSize) break;
      }
    } finally {
      if (nativeIds != null) calloc.free(nativeIds);
      if (nativeMatrix != null) calloc.free(nativeMatrix);
      if (nativeQuery != null) calloc.free(nativeQuery);
    }

    merged.sort((a, b) {
      final cmp = b.score.compareTo(a.score);
      return cmp != 0 ? cmp : a.chunkId.compareTo(b.chunkId);
    });
    return merged.take(topK).toList(growable: false);
  }

  static void _appendScopeFilters({
    required List<String> whereClauses,
    required List<Variable<Object>> vars,
    required List<String>? docUids,
    required List<String>? itemIds,
    required String? branchPrefix,
    required String chunkAlias,
    required String itemAlias,
  }) {
    if (docUids != null && docUids.isNotEmpty) {
      final ph = List.filled(docUids.length, '?').join(', ');
      whereClauses.add('$chunkAlias.doc_uid IN ($ph)');
      for (final uid in docUids) {
        vars.add(Variable<String>(uid));
      }
    }
    if (itemIds != null && itemIds.isNotEmpty) {
      final ph = List.filled(itemIds.length, '?').join(', ');
      whereClauses.add('$chunkAlias.item_id IN ($ph)');
      for (final iid in itemIds) {
        vars.add(Variable<String>(iid));
      }
    }
    if (branchPrefix != null && branchPrefix.trim().isNotEmpty) {
      final norm = branchPrefix.trim().replaceAll(RegExp(r'/+$'), '');
      whereClauses.add(
        '($itemAlias.parent_path = ? OR $itemAlias.parent_path LIKE ?)',
      );
      vars.add(Variable<String>(norm));
      vars.add(Variable<String>('$norm/%'));
    }
  }

  static List<String> _extractNfcTokens(String lowerText) {
    final re = RegExp(r'[\p{L}\p{N}]+', unicode: true);
    return [
      for (final m in re.allMatches(lowerText))
        if (m.group(0)!.length >= 2) m.group(0)!,
    ];
  }
}

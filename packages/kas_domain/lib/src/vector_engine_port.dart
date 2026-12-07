import 'dart:typed_data';

import 'package:kas_core/kas_core.dart';

/// A single nearest-neighbor result returned by vector KNN search (`ADR-012`).
final class VectorKnnHit {
  const VectorKnnHit({
    required this.chunkId,
    required this.score,
  });

  final int chunkId;
  final double score;
}

/// Result of a coarse-grained batch embedding operation.
final class VectorEmbedBatch {
  const VectorEmbedBatch({
    required this.modelId,
    required this.dim,
    required this.vectors,
  });

  final String modelId;
  final int dim;
  final List<Float32List> vectors;
}

/// Domain port for high-throughput vector similarity search and local Vietnamese NFC embeddings.
abstract interface class VectorEnginePort {
  String get engineName;
  bool get isNativeBacked;

  /// Generates L2-normalized `local_vi_nfc:<dim>` embeddings bit-compatible with KAS v3.0.
  Future<Result<VectorEmbedBatch>> embedLocalViNfc({
    required List<String> texts,
    int dim = 256,
  });

  /// Exact top-K dot-product KNN search over contiguous L2-normalized `f32` rows (`count * dim`).
  Future<Result<List<VectorKnnHit>>> knnSearchFlat({
    required Int64List chunkIds,
    required Float32List matrix,
    required int dim,
    required Float32List query,
    int topK = 20,
    double minScore = 0.0,
  });
}

import 'dart:math' as math;
import 'dart:typed_data';

/// IEEE-754 little-endian `float32` BLOB codec compatible 100% with KAS v3.0 `doc_chunks.vector_f32`.
final class VectorBlobCodec {
  const VectorBlobCodec._();

  static Uint8List pack(Float32List vec) {
    final bd = ByteData(vec.length * 4);
    for (var i = 0; i < vec.length; i++) {
      bd.setFloat32(i * 4, vec[i], Endian.little);
    }
    return bd.buffer.asUint8List();
  }

  static Float32List unpack(Uint8List blob) {
    final count = blob.lengthInBytes ~/ 4;
    final out = Float32List(count);
    final bd = ByteData.sublistView(blob);
    for (var i = 0; i < count; i++) {
      out[i] = bd.getFloat32(i * 4, Endian.little);
    }
    return out;
  }

  /// Computes the L2-normalized centroid (mean unit vector) of [vectors].
  static Float32List computeCentroid(List<Float32List> vectors) {
    if (vectors.isEmpty) return Float32List(0);
    final dim = vectors.first.length;
    if (dim == 0) return Float32List(0);
    final acc = Float64List(dim);
    var validCount = 0;
    for (final v in vectors) {
      if (v.length != dim) continue;
      for (var i = 0; i < dim; i++) {
        acc[i] += v[i];
      }
      validCount++;
    }
    final out = Float32List(dim);
    if (validCount == 0) return out;
    var normSq = 0.0;
    for (var i = 0; i < dim; i++) {
      final m = acc[i] / validCount;
      acc[i] = m;
      normSq += m * m;
    }
    final norm = math.sqrt(normSq);
    if (norm <= 1e-12) return out;
    final inv = 1.0 / norm;
    for (var i = 0; i < dim; i++) {
      out[i] = acc[i] * inv;
    }
    return out;
  }
}

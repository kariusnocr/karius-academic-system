import 'dart:convert';
import 'dart:io';
import 'dart:math' as math;
import 'dart:typed_data';

import 'package:kas_ffi/kas_ffi.dart';
import 'package:test/test.dart';

void main() {
  group('M7 VectorEnginePort (Rust SIMD + Dart baseline)', () {
    test(
        'RustVectorEngine matches Python local_vi_nfc:256 golden vectors (< 1e-6)',
        () async {
      final engine = KasVectorEngineFactory.create();
      expect(engine.isNativeBacked, isTrue,
          reason: 'Expected compiled rust/target/release/libkas_ffi.so');

      final goldenFile =
          File('../../migration/test_vectors/local_vi_nfc_golden.json');
      expect(goldenFile.existsSync(), isTrue);
      final payload =
          jsonDecode(goldenFile.readAsStringSync()) as Map<String, dynamic>;
      final cases = payload['cases'] as List<dynamic>;
      final texts = [
        for (final c in cases) (c as Map<String, dynamic>)['text'] as String
      ];

      final res = await engine.embedLocalViNfc(texts: texts, dim: 256);
      expect(res.isOk, isTrue);
      final batch = res.valueOrNull!;
      expect(batch.modelId, equals('local_vi_nfc:256'));
      expect(batch.vectors.length, equals(cases.length));

      var maxErr = 0.0;
      for (var i = 0; i < cases.length; i++) {
        final expected =
            ((cases[i] as Map<String, dynamic>)['vector'] as List<dynamic>)
                .map((e) => (e as num).toDouble())
                .toList();
        final actual = batch.vectors[i];
        for (var j = 0; j < 256; j++) {
          final diff = (expected[j] - actual[j]).abs();
          if (diff > maxErr) maxErr = diff;
        }
      }
      expect(maxErr, lessThan(1e-6));
    });

    test(
        'DartVectorEngine Blake2b-64 matches Python NFC golden vectors (< 1e-6)',
        () async {
      const dartEngine = DartVectorEngine();
      final goldenFile =
          File('../../migration/test_vectors/local_vi_nfc_golden.json');
      final payload =
          jsonDecode(goldenFile.readAsStringSync()) as Map<String, dynamic>;
      final cases = payload['cases'] as List<dynamic>;

      // Skip index 1 (raw NFD combining marks) since pure-Dart fallback assumes NFC input
      // (while Rust engine runs full Unicode NFC normalization automatically).
      final nfcIndices = [0, 2, 3, 4, 5, 6, 7, 8, 9, 10];
      final texts = [
        for (final idx in nfcIndices)
          (cases[idx] as Map<String, dynamic>)['text'] as String,
      ];

      final res = await dartEngine.embedLocalViNfc(texts: texts, dim: 256);
      expect(res.isOk, isTrue);
      final batch = res.valueOrNull!;

      var maxErr = 0.0;
      for (var k = 0; k < nfcIndices.length; k++) {
        final expected = ((cases[nfcIndices[k]]
                as Map<String, dynamic>)['vector'] as List<dynamic>)
            .map((e) => (e as num).toDouble())
            .toList();
        final actual = batch.vectors[k];
        for (var j = 0; j < 256; j++) {
          final diff = (expected[j] - actual[j]).abs();
          if (diff > maxErr) maxErr = diff;
        }
      }
      expect(maxErr, lessThan(1e-6));
    });

    test('Rust SIMD KNN and Dart baseline achieve 100% Recall@10 parity',
        () async {
      final rustEngine = KasVectorEngineFactory.create();
      const dartEngine = DartVectorEngine();
      const count = 2000;
      const dim = 256;

      final rng = math.Random(42);
      final ids = Int64List(count);
      final matrix = Float32List(count * dim);
      for (var i = 0; i < count; i++) {
        ids[i] = 10000 + i;
        var normSq = 0.0;
        for (var j = 0; j < dim; j++) {
          final v = rng.nextDouble() * 2.0 - 1.0;
          matrix[i * dim + j] = v;
          normSq += v * v;
        }
        final inv = 1.0 / math.sqrt(normSq);
        for (var j = 0; j < dim; j++) {
          matrix[i * dim + j] = matrix[i * dim + j] * inv;
        }
      }

      final query = Float32List(dim);
      var qNorm = 0.0;
      for (var j = 0; j < dim; j++) {
        final v = rng.nextDouble() * 2.0 - 1.0;
        query[j] = v;
        qNorm += v * v;
      }
      final qInv = 1.0 / math.sqrt(qNorm);
      for (var j = 0; j < dim; j++) {
        query[j] = query[j] * qInv;
      }

      final rustRes = await rustEngine.knnSearchFlat(
        chunkIds: ids,
        matrix: matrix,
        dim: dim,
        query: query,
        topK: 10,
        minScore: -1.0,
      );
      final dartRes = await dartEngine.knnSearchFlat(
        chunkIds: ids,
        matrix: matrix,
        dim: dim,
        query: query,
        topK: 10,
        minScore: -1.0,
      );

      expect(rustRes.isOk, isTrue);
      expect(dartRes.isOk, isTrue);
      final rustHits = rustRes.valueOrNull!;
      final dartHits = dartRes.valueOrNull!;
      expect(rustHits.length, equals(10));
      expect(dartHits.length, equals(10));

      for (var k = 0; k < 10; k++) {
        expect(rustHits[k].chunkId, equals(dartHits[k].chunkId));
        expect((rustHits[k].score - dartHits[k].score).abs(), lessThan(1e-5));
      }
    });
  });
}

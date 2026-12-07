import 'dart:ffi' as ffi;
import 'dart:io';
import 'dart:math' as math;
import 'dart:typed_data';

import 'package:ffi/ffi.dart';
import 'package:kas_ffi/kas_ffi.dart';

/// M7 Vector Search PoC Benchmark (`ADR-012`):
/// Compares Candidate B (Rust SIMD `kas_vector_engine` over contiguous `f32` buffers)
/// against Candidate C (Pure Dart `Float32List` baseline) on 50k & 200k chunks (256d & 768d).
Future<void> main() async {
  final engine = KasVectorEngineFactory.create();
  if (engine is! RustVectorEngine) {
    stderr.writeln(
        'ERROR: RustVectorEngine not found. Build rust/target/release/libkas_ffi.so first.');
    exit(1);
  }

  stdout.writeln('=== KAS NEXT M7 Vector Search Benchmark (ADR-012) ===');
  stdout.writeln(
      'Platform: ${Platform.operatingSystem} (${Platform.version.split(' ').first})');
  stdout.writeln('Rust Engine: ${engine.engineName} (${engine.libraryPath})');
  stdout.writeln('');

  final scenarios = [
    (label: '50k x 256d (local_vi_nfc:256)', count: 50000, dim: 256, runs: 15),
    (
      label: '200k x 256d (target large vault)',
      count: 200000,
      dim: 256,
      runs: 11
    ),
    (
      label: '50k x 768d (multilingual dense)',
      count: 50000,
      dim: 768,
      runs: 11
    ),
    (
      label: '200k x 768d (worst-case large dense)',
      count: 200000,
      dim: 768,
      runs: 7
    ),
  ];

  for (final s in scenarios) {
    final rng = math.Random(1337 + s.count + s.dim);
    final ids = Int64List(s.count);
    final matrix = Float32List(s.count * s.dim);
    for (var i = 0; i < s.count; i++) {
      ids[i] = i + 1;
    }
    // Fill with deterministic L2-normalized rows (fast strided generator).
    final baseVec = Float32List(s.dim);
    var baseNormSq = 0.0;
    for (var j = 0; j < s.dim; j++) {
      final v = rng.nextDouble() * 2.0 - 1.0;
      baseVec[j] = v;
      baseNormSq += v * v;
    }
    final inv = 1.0 / math.sqrt(baseNormSq);
    for (var j = 0; j < s.dim; j++) {
      baseVec[j] *= inv;
    }
    for (var i = 0; i < s.count; i++) {
      final rowOff = i * s.dim;
      final shift = i % s.dim;
      for (var j = 0; j < s.dim; j++) {
        matrix[rowOff + j] = baseVec[(j + shift) % s.dim];
      }
    }

    final query = Float32List.fromList(baseVec);

    // Pre-allocate native buffers (simulating warm in-memory vector slab / mmap buffer).
    final idsPtr = calloc<ffi.Int64>(s.count);
    final matrixPtr = calloc<ffi.Float>(s.count * s.dim);
    final queryPtr = calloc<ffi.Float>(s.dim);
    idsPtr.asTypedList(s.count).setAll(0, ids);
    matrixPtr.asTypedList(s.count * s.dim).setAll(0, matrix);
    queryPtr.asTypedList(s.dim).setAll(0, query);

    try {
      // Warmup
      DartVectorEngine.knnSearchFlatSync(
        chunkIds: ids,
        matrix: matrix,
        dim: s.dim,
        query: query,
        topK: 10,
        minScore: -1.0,
      );
      engine.knnSearchNativeBuffers(
        idsPtr: idsPtr,
        matrixPtr: matrixPtr,
        count: s.count,
        dim: s.dim,
        queryPtr: queryPtr,
        topK: 10,
        minScore: -1.0,
      );

      final dartTimesMs = <double>[];
      final rustWarmTimesMs = <double>[];
      final rustCopyTimesMs = <double>[];

      List<int> dartTopIds = const [];
      List<int> rustTopIds = const [];

      for (var r = 0; r < s.runs; r++) {
        final swDart = Stopwatch()..start();
        final dHits = DartVectorEngine.knnSearchFlatSync(
          chunkIds: ids,
          matrix: matrix,
          dim: s.dim,
          query: query,
          topK: 10,
          minScore: -1.0,
        );
        swDart.stop();
        dartTimesMs.add(swDart.elapsedMicroseconds / 1000.0);
        dartTopIds = dHits.map((h) => h.chunkId).toList();

        final swRustWarm = Stopwatch()..start();
        final rHits = engine
            .knnSearchNativeBuffers(
              idsPtr: idsPtr,
              matrixPtr: matrixPtr,
              count: s.count,
              dim: s.dim,
              queryPtr: queryPtr,
              topK: 10,
              minScore: -1.0,
            )
            .valueOrNull!;
        swRustWarm.stop();
        rustWarmTimesMs.add(swRustWarm.elapsedMicroseconds / 1000.0);
        rustTopIds = rHits.map((h) => h.chunkId).toList();
      }

      // Measure one-shot Isolate+copy Rust FFI latency (3 runs)
      for (var r = 0; r < 3; r++) {
        final swCopy = Stopwatch()..start();
        await engine.knnSearchFlat(
          chunkIds: ids,
          matrix: matrix,
          dim: s.dim,
          query: query,
          topK: 10,
          minScore: -1.0,
        );
        swCopy.stop();
        rustCopyTimesMs.add(swCopy.elapsedMicroseconds / 1000.0);
      }

      final dartSet = dartTopIds.toSet();
      final recall =
          rustTopIds.where(dartSet.contains).length / dartTopIds.length;

      final dartP50 = _percentile(dartTimesMs, 0.50);
      final dartP95 = _percentile(dartTimesMs, 0.95);
      final rustP50 = _percentile(rustWarmTimesMs, 0.50);
      final rustP95 = _percentile(rustWarmTimesMs, 0.95);
      final copyP50 = _percentile(rustCopyTimesMs, 0.50);
      final speedup = dartP50 / rustP50;
      final rssMb = ProcessInfo.currentRss / (1024 * 1024);

      stdout.writeln(
        '${s.label}:\n'
        '  Dart Float32List baseline : p50=${dartP50.toStringAsFixed(2)} ms | p95=${dartP95.toStringAsFixed(2)} ms\n'
        '  Rust SIMD (warm buffer)   : p50=${rustP50.toStringAsFixed(2)} ms | p95=${rustP95.toStringAsFixed(2)} ms (${speedup.toStringAsFixed(2)}x speedup)\n'
        '  Rust SIMD (copy+Isolate)  : p50=${copyP50.toStringAsFixed(2)} ms\n'
        '  Recall@10 vs Exact        : ${(recall * 100).toStringAsFixed(1)}% | RSS=${rssMb.toStringAsFixed(1)} MB\n',
      );
    } finally {
      calloc.free(idsPtr);
      calloc.free(matrixPtr);
      calloc.free(queryPtr);
    }
  }
}

double _percentile(List<double> values, double p) {
  final sorted = List<double>.of(values)..sort();
  final idx = ((sorted.length - 1) * p).round().clamp(0, sorted.length - 1);
  return sorted[idx];
}

import 'dart:io';
import 'dart:typed_data';

import 'package:kas_domain/kas_domain.dart';
import 'package:kas_ffi/kas_ffi.dart';

/// M2.5 Reproducible Benchmark Harness: Pure Dart Baseline vs Rust FFI (`kas_ffi`).
Future<void> main() async {
  const dartEngine = DartFileEngine();
  final rustEngine = KasFileEngineFactory.create();

  if (!rustEngine.isNativeBacked) {
    stderr.writeln(
        'ERROR: Rust libkas_ffi.so was not found. Build rust/kas_ffi in --release first.');
    exitCode = 2;
    return;
  }

  final tmp = await Directory.systemTemp.createTemp('kas_m25_bench_');
  try {
    stdout.writeln(
        '=== KAS NEXT M2.5 Benchmark: Dart Baseline vs Rust FFI (${rustEngine.engineName}) ===');
    stdout.writeln(
        'Host OS: ${Platform.operatingSystem} (${Platform.operatingSystemVersion})');
    stdout.writeln('CPUs: ${Platform.numberOfProcessors}');

    // 1. 100 MiB streaming single-file hash
    final bigFile = File('${tmp.path}/big_100mb.bin');
    final chunk = Uint8List(1024 * 1024);
    for (var i = 0; i < chunk.length; i++) {
      chunk[i] = (i * 31 + 17) & 0xFF;
    }
    final sink = bigFile.openWrite();
    for (var mb = 0; mb < 100; mb++) {
      sink.add(chunk);
    }
    await sink.flush();
    await sink.close();

    final d100 =
        (await dartEngine.hashFilesBatch(paths: [bigFile.path])).valueOrNull!;
    final r100Sha = (await rustEngine.hashFilesBatch(
      paths: [bigFile.path],
      algorithm: FileHashAlgorithm.sha256,
    ))
        .valueOrNull!;
    final r100B3 = (await rustEngine.hashFilesBatch(
      paths: [bigFile.path],
      algorithm: FileHashAlgorithm.blake3,
    ))
        .valueOrNull!;
    assert(d100.entries.first.sha256 == r100Sha.entries.first.sha256);

    stdout.writeln(
      '[1] 100 MiB Streaming Hash | Dart SHA-256: ${_fmtMs(d100.elapsedMicros)} '
      '(${_mbps(100, d100.elapsedMicros)} MiB/s) | '
      'Rust SHA-256: ${_fmtMs(r100Sha.elapsedMicros)} (${_mbps(100, r100Sha.elapsedMicros)} MiB/s, '
      '${(d100.elapsedMicros / r100Sha.elapsedMicros).toStringAsFixed(2)}x) | '
      'Rust BLAKE3: ${_fmtMs(r100B3.elapsedMicros)} (${_mbps(100, r100B3.elapsedMicros)} MiB/s, '
      '${(d100.elapsedMicros / r100B3.elapsedMicros).toStringAsFixed(2)}x)',
    );

    // 2. 5,000-file batch hash (4 KiB each = ~20 MiB)
    final batchDir = await Directory('${tmp.path}/batch_5k').create();
    final batchPaths = <String>[];
    final smallPayload = Uint8List(4096);
    for (var i = 0; i < 5000; i++) {
      smallPayload[0] = i & 0xFF;
      smallPayload[1] = (i >> 8) & 0xFF;
      final f = File('${batchDir.path}/doc_$i.bin');
      await f.writeAsBytes(smallPayload, flush: false);
      batchPaths.add(f.path);
    }

    final d5k =
        (await dartEngine.hashFilesBatch(paths: batchPaths)).valueOrNull!;
    final r5kSha = (await rustEngine.hashFilesBatch(
      paths: batchPaths,
      algorithm: FileHashAlgorithm.sha256,
    ))
        .valueOrNull!;
    final r5kB3 = (await rustEngine.hashFilesBatch(
      paths: batchPaths,
      algorithm: FileHashAlgorithm.blake3,
    ))
        .valueOrNull!;

    stdout.writeln(
      '[2] 5,000-file Batch Hash  | Dart SHA-256: ${_fmtMs(d5k.elapsedMicros)} | '
      'Rust SHA-256: ${_fmtMs(r5kSha.elapsedMicros)} '
      '(${(d5k.elapsedMicros / r5kSha.elapsedMicros).toStringAsFixed(2)}x) | '
      'Rust BLAKE3: ${_fmtMs(r5kB3.elapsedMicros)} '
      '(${(d5k.elapsedMicros / r5kB3.elapsedMicros).toStringAsFixed(2)}x)',
    );

    // 3. Line Diff (1,500 lines & 10,000 lines)
    String makeDoc(int lines, int modStep) {
      final sb = StringBuffer();
      for (var i = 0; i < lines; i++) {
        sb.writeln(i % modStep == 0
            ? 'Edited academic paragraph #$i - phiên bản B'
            : 'Unchanged scholarly line #$i');
      }
      return sb.toString();
    }

    final old1500 = makeDoc(1500, 999999);
    final new1500 = makeDoc(1500, 15);
    final dDiff =
        (await dartEngine.diffTexts(oldText: old1500, newText: new1500))
            .valueOrNull!;
    final rDiff =
        (await rustEngine.diffTexts(oldText: old1500, newText: new1500))
            .valueOrNull!;

    final old10k = makeDoc(10000, 999999);
    final new10k = makeDoc(10000, 20);
    final dDiff10k =
        await dartEngine.diffTexts(oldText: old10k, newText: new10k);
    final rDiff10k =
        (await rustEngine.diffTexts(oldText: old10k, newText: new10k))
            .valueOrNull!;

    stdout.writeln(
      '[3] 1,500-line Diff        | Dart DP: ${_fmtMs(dDiff.elapsedMicros)} | '
      'Rust Myers: ${_fmtMs(rDiff.elapsedMicros)} '
      '(${(dDiff.elapsedMicros / rDiff.elapsedMicros).toStringAsFixed(2)}x)',
    );
    stdout.writeln(
      '[4] 10,000-line Diff       | Dart DP: ${dDiff10k.isErr ? dDiff10k.failureOrNull!.code : _fmtMs(dDiff10k.valueOrNull!.elapsedMicros)} | '
      'Rust Myers: ${_fmtMs(rDiff10k.elapsedMicros)} (+${rDiff10k.insertions}/-${rDiff10k.deletions})',
    );

    // 4. Pathological ReDoS Regex test (safe 24-char cap for Dart backtracking vs 50,000-char for Rust linear)
    final smallEvil = '${'a' * 24}!';
    final hugeEvil = '${'a' * 50000}!';
    final dRedos =
        (await dartEngine.searchRegex(pattern: r'(a+)+$', haystack: smallEvil))
            .valueOrNull!;
    final rRedosSmall =
        (await rustEngine.searchRegex(pattern: r'(a+)+$', haystack: smallEvil))
            .valueOrNull!;
    final rRedosHuge =
        (await rustEngine.searchRegex(pattern: r'(a+)+$', haystack: hugeEvil))
            .valueOrNull!;

    stdout.writeln(
      '[5] ReDoS `(a+)+\\\$`        | Dart (n=24): ${_fmtMs(dRedos.elapsedMicros)} | '
      'Rust (n=24): ${_fmtMs(rRedosSmall.elapsedMicros)} | '
      'Rust (n=50,000): ${_fmtMs(rRedosHuge.elapsedMicros)}',
    );
  } finally {
    if (await tmp.exists()) {
      await tmp.delete(recursive: true);
    }
  }
}

String _fmtMs(int micros) => '${(micros / 1000.0).toStringAsFixed(2)} ms';
String _mbps(int mib, int micros) =>
    (mib / (micros / 1000000.0)).toStringAsFixed(1);

import 'dart:io';

import 'package:kas_core/kas_core.dart';
import 'package:kas_domain/kas_domain.dart';
import 'package:kas_ffi/kas_ffi.dart';
import 'package:test/test.dart';

void main() {
  late Directory tmpDir;
  late File sampleA;
  late File sampleB;

  setUp(() async {
    tmpDir = await Directory.systemTemp.createTemp('kas_ffi_test_');
    sampleA = File('${tmpDir.path}/alpha.txt');
    sampleB = File('${tmpDir.path}/beta.txt');
    await sampleA.writeAsString('Karius Academic System - KAS NEXT\n');
    await sampleB.writeAsString('Tài liệu Học Thuật tiếng Việt NFC\n');
  });

  tearDown(() async {
    if (await tmpDir.exists()) {
      await tmpDir.delete(recursive: true);
    }
  });

  test(
      'RustFileEngine and DartFileEngine produce identical SHA-256 digests and diff stats',
      () async {
    const dartEngine = DartFileEngine();
    final rustEngine = KasFileEngineFactory.create();

    expect(
      rustEngine.isNativeBacked,
      isTrue,
      reason:
          'Expected compiled rust/target/release/libkas_ffi.so to be discovered',
    );
    expect(rustEngine.engineName,
        'rust_ffi_v${KasBuildInfo.expectedFfiApiVersion}');

    final paths = [sampleA.path, sampleB.path, '${tmpDir.path}/missing.bin'];

    final dartHash =
        (await dartEngine.hashFilesBatch(paths: paths)).valueOrNull!;
    final rustHash = (await rustEngine.hashFilesBatch(
      paths: paths,
      algorithm: FileHashAlgorithm.both,
    ))
        .valueOrNull!;

    expect(rustHash.succeededFiles, 2);
    expect(rustHash.failedFiles, 1);
    expect(rustHash.entries[0].sha256, dartHash.entries[0].sha256);
    expect(rustHash.entries[1].sha256, dartHash.entries[1].sha256);
    expect(rustHash.entries[0].blake3, isNotNull);
    expect(rustHash.entries[2].errorCode, 'NOT_FOUND');

    const oldText = 'line 1\nline 2\nline 3\n';
    const newText = 'line 1\nline 2 edited\nline 3\nline 4\n';
    final dartDiff =
        (await dartEngine.diffTexts(oldText: oldText, newText: newText))
            .valueOrNull!;
    final rustDiff =
        (await rustEngine.diffTexts(oldText: oldText, newText: newText))
            .valueOrNull!;

    expect(rustDiff.insertions, dartDiff.insertions);
    expect(rustDiff.deletions, dartDiff.deletions);
    expect(rustDiff.unchanged, dartDiff.unchanged);
  });

  test('RustFileEngine honors cancellation token across FFI boundary',
      () async {
    final rustEngine = KasFileEngineFactory.create();
    expect(rustEngine.isNativeBacked, isTrue);

    final token = KasCancellationToken()..cancel();
    final res = await rustEngine.hashFilesBatch(
      paths: [sampleA.path, sampleB.path],
      cancelToken: token,
    );
    expect(res.isOk, isTrue);
    expect(res.valueOrNull!.cancelled, isTrue);
    expect(res.valueOrNull!.succeededFiles, 0);
  });

  test(
      'RustFileEngine linear regex is immune to ReDoS catastrophic backtracking',
      () async {
    final rustEngine = KasFileEngineFactory.create();
    expect(rustEngine.isNativeBacked, isTrue);

    final evil = '${'a' * 50000}!';
    final sw = Stopwatch()..start();
    final res =
        await rustEngine.searchRegex(pattern: r'(a+)+$', haystack: evil);
    sw.stop();

    expect(res.isOk, isTrue);
    expect(res.valueOrNull!.totalMatches, 0);
    expect(sw.elapsedMilliseconds, lessThan(500));
  });
}

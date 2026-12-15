import 'dart:io';

import 'package:kas_ffi/kas_ffi.dart';
import 'package:test/test.dart';

String? _resolveNativeLib() {
  final fileName = Platform.isWindows
      ? 'kas_ffi.dll'
      : (Platform.isMacOS ? 'libkas_ffi.dylib' : 'libkas_ffi.so');
  for (final candidate in [
    '../../rust/target/release/$fileName',
    'rust/target/release/$fileName',
  ]) {
    if (File(candidate).existsSync()) return File(candidate).absolute.path;
  }
  return null;
}

void main() {
  test(
      'R7 RustDigitizerFidelityEngine evaluates Vietnamese FPR/CER/WER & catches omission via native FFI',
      () async {
    final libPath = _resolveNativeLib();
    expect(
      libPath,
      isNotNull,
      reason: 'Build rust/target/release/libkas_ffi.so before running FFI test',
    );

    final openRes = RustDigitizerFidelityEngine.open(libPath!);
    expect(openRes.isOk, isTrue, reason: openRes.failureOrNull?.toString());
    final engine = openRes.valueOrNull!;

    final res = await engine.evalFprBatch(const [
      NativeFprPair(
        reference:
            'Chương 1 (năm 1010): Lý Công Uẩn dời đô về Thăng Long gồm 214 chữ Hán.',
        hypothesis:
            'Chương 1 (năm 1010): Lý Công Uẩn dời đô về Thăng Long gồm 214 chữ Hán.',
        minFpr: 0.95,
      ),
      NativeFprPair(
        reference:
            'Chương 1 (năm 1010): Lý Công Uẩn dời đô về Thăng Long gồm 214 chữ Hán.',
        hypothesis: 'Lý Công Uẩn dời đô.',
        minFpr: 0.92,
      ),
    ]);

    expect(res.isOk, isTrue, reason: res.failureOrNull?.toString());
    final items = res.valueOrNull!;
    expect(items.length, 2);

    expect(items[0].passed, isTrue);
    expect(items[0].fpr, 1.0);
    expect(items[0].cer, 0.0);
    expect(items[0].omissionSuspected, isFalse);

    expect(items[1].passed, isFalse);
    expect(items[1].omissionSuspected, isTrue);
    expect(items[1].missingNumbers, containsAll(['1', '1010', '214']));
  });
}

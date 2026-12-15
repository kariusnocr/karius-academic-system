import 'dart:convert';
import 'dart:io';

import 'package:kas_ffi/kas_ffi.dart';

/// Pure-Dart baseline Levenshtein + FPR matching `packages/kas_digitizer` for
/// apples-to-apples head-to-head benchmarking against Rust `kas_ffi_eval_fpr_batch` (`ADR-013` Pha 2).
double _dartBaselineFpr(String reference, String hypothesis) {
  final refNorm = reference.trim().replaceAll(RegExp(r'\s+'), ' ');
  final hypNorm = hypothesis.trim().replaceAll(RegExp(r'\s+'), ' ');
  final a = refNorm.runes.toList(growable: false);
  final b = hypNorm.runes.toList(growable: false);
  if (a.isEmpty) return b.isEmpty ? 1.0 : 0.0;
  var prev = List<int>.generate(b.length + 1, (i) => i);
  var curr = List<int>.filled(b.length + 1, 0);
  for (var i = 1; i <= a.length; i++) {
    curr[0] = i;
    for (var j = 1; j <= b.length; j++) {
      final cost = a[i - 1] == b[j - 1] ? 0 : 1;
      final del = prev[j] + 1;
      final ins = curr[j - 1] + 1;
      final sub = prev[j - 1] + cost;
      var best = del < ins ? del : ins;
      if (sub < best) best = sub;
      curr[j] = best;
    }
    final tmp = prev;
    prev = curr;
    curr = tmp;
  }
  final cer = prev[b.length] / a.length;
  final charRatio = b.length / a.length;
  final fpr =
      (1.0 - (cer > 1.0 ? 1.0 : cer)) * (charRatio > 1.0 ? 1.0 : charRatio);
  return fpr.clamp(0.0, 1.0);
}

Future<void> main() async {
  final fileName = Platform.isWindows
      ? 'kas_ffi.dll'
      : (Platform.isMacOS ? 'libkas_ffi.dylib' : 'libkas_ffi.so');
  final libPath = File('../../rust/target/release/$fileName').absolute.path;
  final engine = RustDigitizerFidelityEngine.open(libPath).valueOrNull!;

  // Build 40 realistic Vietnamese academic paragraphs (~1,050 chars each = ~42,000 chars total).
  const basePara =
      'Chương 1 (năm 1010): Lý Công Uẩn dời đô từ Hoa Lư ra Đại La và đổi tên thành Thăng Long theo Chiếu dời đô gồm 214 chữ Hán. '
      'Quy chuẩn trình bày học thuật KAS Digitizer Studio: phông chữ Times New Roman cỡ 12pt màu đen căn đều hai bên, bảo toàn 100% số liệu năm 2026. ';
  final longRef = List.filled(4, basePara).join();
  final longHyp = longRef.replaceFirst('214 chữ Hán', '214 chữ Hán cổ');

  final pairs = List<NativeFprPair>.generate(
    40,
    (i) => NativeFprPair(
      reference: '$longRef [Đoạn ${i + 1}]',
      hypothesis: '$longHyp [Đoạn ${i + 1}]',
    ),
  );

  // Warmup
  _dartBaselineFpr(pairs.first.reference, pairs.first.hypothesis);
  engine.evalFprBatchSync([pairs.first]);

  final swDart = Stopwatch()..start();
  final dartFprs = [
    for (final p in pairs) _dartBaselineFpr(p.reference, p.hypothesis),
  ];
  swDart.stop();

  final swRust = Stopwatch()..start();
  final rustRes = engine.evalFprBatchSync(pairs).valueOrNull!;
  swRust.stop();

  var maxDelta = 0.0;
  for (var i = 0; i < pairs.length; i++) {
    final d = (dartFprs[i] - rustRes[i].fpr).abs();
    if (d > maxDelta) maxDelta = d;
  }

  final dartMs = swDart.elapsedMicroseconds / 1000.0;
  final rustMs = swRust.elapsedMicroseconds / 1000.0;
  final speedup = rustMs > 0 ? dartMs / rustMs : 0.0;

  stdout.writeln(
    const JsonEncoder.withIndent('  ').convert({
      'benchmark': 'R7_ADR013_Pha2_Rust_vs_Dart_FPR',
      'pairs': pairs.length,
      'chars_per_pair': pairs.first.reference.length,
      'total_chars': pairs.length * pairs.first.reference.length,
      'dart_baseline_ms': double.parse(dartMs.toStringAsFixed(2)),
      'rust_ffi_ms': double.parse(rustMs.toStringAsFixed(2)),
      'speedup_x': double.parse(speedup.toStringAsFixed(2)),
      'max_fpr_parity_delta': double.parse(maxDelta.toStringAsFixed(6)),
    }),
  );
}

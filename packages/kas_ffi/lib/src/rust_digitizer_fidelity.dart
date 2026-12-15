import 'dart:convert';
import 'dart:ffi' as ffi;
import 'dart:isolate';

import 'package:ffi/ffi.dart';
import 'package:kas_core/kas_core.dart';

typedef _ApiVersionNative = ffi.Uint32 Function();
typedef _ApiVersionDart = int Function();

typedef _UnaryJsonNative = ffi.Pointer<Utf8> Function(ffi.Pointer<Utf8>);
typedef _UnaryJsonDart = ffi.Pointer<Utf8> Function(ffi.Pointer<Utf8>);

typedef _StringFreeNative = ffi.Void Function(ffi.Pointer<Utf8>);
typedef _StringFreeDart = void Function(ffi.Pointer<Utf8>);

final class NativeFprPair {
  const NativeFprPair({
    required this.reference,
    required this.hypothesis,
    this.minFpr = 0.92,
  });

  final String reference;
  final String hypothesis;
  final double minFpr;

  Map<String, Object?> toJson() => {
        'reference': reference,
        'hypothesis': hypothesis,
        'min_fpr': minFpr,
      };
}

final class NativeFprMetrics {
  const NativeFprMetrics({
    required this.referenceChars,
    required this.hypothesisChars,
    required this.charEdits,
    required this.wordEdits,
    required this.cer,
    required this.wer,
    required this.charRatio,
    required this.fpr,
    required this.missingNumbers,
    required this.omissionSuspected,
    required this.passed,
  });

  final int referenceChars;
  final int hypothesisChars;
  final int charEdits;
  final int wordEdits;
  final double cer;
  final double wer;
  final double charRatio;
  final double fpr;
  final List<String> missingNumbers;
  final bool omissionSuspected;
  final bool passed;

  static NativeFprMetrics fromJson(Map<String, dynamic> map) =>
      NativeFprMetrics(
        referenceChars: (map['reference_chars'] as num).toInt(),
        hypothesisChars: (map['hypothesis_chars'] as num).toInt(),
        charEdits: (map['char_edits'] as num).toInt(),
        wordEdits: (map['word_edits'] as num).toInt(),
        cer: (map['cer'] as num).toDouble(),
        wer: (map['wer'] as num).toDouble(),
        charRatio: (map['char_ratio'] as num).toDouble(),
        fpr: (map['fpr'] as num).toDouble(),
        missingNumbers: (map['missing_numbers'] as List<dynamic>? ?? const [])
            .map((e) => e.toString())
            .toList(growable: false),
        omissionSuspected: map['omission_suspected'] == true,
        passed: map['pass'] == true,
      );
}

/// Native Rust FFI accelerator for batch Faithful Preservation Rate (FPR) & CER/WER
/// (`ADR-013` Pha 2 / `R7`).
final class RustDigitizerFidelityEngine {
  RustDigitizerFidelityEngine._({
    required this.libraryPath,
    required this.apiVersion,
  });

  final String libraryPath;
  final int apiVersion;

  String get engineName => 'rust_digitizer_fpr_v$apiVersion';

  static Result<RustDigitizerFidelityEngine> open(String libraryPath) {
    try {
      final lib = ffi.DynamicLibrary.open(libraryPath);
      final versionFn = lib.lookupFunction<_ApiVersionNative, _ApiVersionDart>(
        'kas_ffi_api_version',
      );
      final actualVersion = versionFn();
      if (actualVersion != KasBuildInfo.expectedFfiApiVersion) {
        return Err(
          KasNativeFailure(
            'FFI API version mismatch: expected ${KasBuildInfo.expectedFfiApiVersion}, got $actualVersion',
            code: 'FFI_VERSION_MISMATCH',
          ),
        );
      }
      lib.lookupFunction<_UnaryJsonNative, _UnaryJsonDart>(
        'kas_ffi_eval_fpr_batch',
      );
      return Ok(
        RustDigitizerFidelityEngine._(
          libraryPath: libraryPath,
          apiVersion: actualVersion,
        ),
      );
    } on Object catch (e) {
      return Err(
        KasNativeFailure(
          'Failed to open kas_ffi digitizer fidelity engine at $libraryPath: $e',
          code: 'FFI_DIGITIZER_LOAD_ERROR',
          cause: e,
        ),
      );
    }
  }

  /// Evaluates a batch of `(reference, hypothesis)` pairs synchronously in native Rust.
  Result<List<NativeFprMetrics>> evalFprBatchSync(List<NativeFprPair> pairs) {
    final payload = jsonEncode({
      'pairs': pairs.map((p) => p.toJson()).toList(growable: false),
    });
    final rawJson = _invokeNativeEval(libraryPath, payload);
    return _decode(rawJson);
  }

  /// Evaluates a batch off the UI thread via [Isolate.run].
  Future<Result<List<NativeFprMetrics>>> evalFprBatch(
    List<NativeFprPair> pairs,
  ) async {
    final payload = jsonEncode({
      'pairs': pairs.map((p) => p.toJson()).toList(growable: false),
    });
    final libPath = libraryPath;
    final rawJson = await Isolate.run(
      () => _invokeNativeEval(libPath, payload),
    );
    return _decode(rawJson);
  }

  static String _invokeNativeEval(String libPath, String payload) {
    final lib = ffi.DynamicLibrary.open(libPath);
    final fn = lib.lookupFunction<_UnaryJsonNative, _UnaryJsonDart>(
      'kas_ffi_eval_fpr_batch',
    );
    final freeFn = lib.lookupFunction<_StringFreeNative, _StringFreeDart>(
      'kas_ffi_string_free',
    );
    final reqPtr = payload.toNativeUtf8();
    try {
      final respPtr = fn(reqPtr);
      if (respPtr == ffi.nullptr) return '';
      try {
        return respPtr.toDartString();
      } finally {
        freeFn(respPtr);
      }
    } finally {
      calloc.free(reqPtr);
    }
  }

  static Result<List<NativeFprMetrics>> _decode(String rawJson) {
    if (rawJson.isEmpty) {
      return const Err(
        KasNativeFailure(
          'Empty response from kas_ffi_eval_fpr_batch',
          code: 'EMPTY_FFI_RESPONSE',
        ),
      );
    }
    try {
      final map = jsonDecode(rawJson) as Map<String, dynamic>;
      if (map['ok'] == true) {
        final list = map['data'] as List<dynamic>;
        return Ok(
          list
              .map(
                (item) => NativeFprMetrics.fromJson(
                  Map<String, dynamic>.from(item as Map<Object?, Object?>),
                ),
              )
              .toList(growable: false),
        );
      }
      return Err(
        KasNativeFailure(
          (map['error_message'] as String?) ?? 'Native FPR error',
          code: (map['error_code'] as String?) ?? 'NATIVE_FPR_ERROR',
        ),
      );
    } on Object catch (e) {
      return Err(
        KasNativeFailure(
          'Failed to decode native FPR response: $e',
          code: 'FFI_DECODE_ERROR',
          cause: e,
        ),
      );
    }
  }
}

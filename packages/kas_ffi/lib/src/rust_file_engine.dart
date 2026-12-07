import 'dart:convert';
import 'dart:ffi' as ffi;
import 'dart:isolate';

import 'package:ffi/ffi.dart';
import 'package:kas_core/kas_core.dart';
import 'package:kas_domain/kas_domain.dart';

typedef _ApiVersionNative = ffi.Uint32 Function();
typedef _ApiVersionDart = int Function();

typedef _CancelNewNative = ffi.Uint64 Function();
typedef _CancelNewDart = int Function();

typedef _CancelSignalNative = ffi.Uint8 Function(ffi.Uint64);
typedef _CancelSignalDart = int Function(int);

typedef _CancelFreeNative = ffi.Void Function(ffi.Uint64);
typedef _CancelFreeDart = void Function(int);

typedef _HashBatchNative = ffi.Pointer<Utf8> Function(
    ffi.Pointer<Utf8>, ffi.Uint64);
typedef _HashBatchDart = ffi.Pointer<Utf8> Function(ffi.Pointer<Utf8>, int);

typedef _UnaryJsonNative = ffi.Pointer<Utf8> Function(ffi.Pointer<Utf8>);
typedef _UnaryJsonDart = ffi.Pointer<Utf8> Function(ffi.Pointer<Utf8>);

typedef _StringFreeNative = ffi.Void Function(ffi.Pointer<Utf8>);
typedef _StringFreeDart = void Function(ffi.Pointer<Utf8>);

/// Native Rust FFI implementation of [FileEnginePort] (`ADR-013`, M2.5 PoC).
///
/// Key invariants:
/// - Verifies `kas_ffi_api_version() == KasBuildInfo.expectedFfiApiVersion` on load.
/// - Executes heavy FFI calls inside [Isolate.run] so Flutter UI thread is never blocked.
/// - Bridges [KasCancellationToken] to a thread-safe Rust `AtomicBool` token handle.
/// - Releases every allocated C string deterministically via `kas_ffi_string_free`.
final class RustFileEngine implements FileEnginePort {
  RustFileEngine._({
    required this.libraryPath,
    required this.apiVersion,
    required _CancelNewDart cancelNew,
    required _CancelSignalDart cancelSignal,
    required _CancelFreeDart cancelFree,
  })  : _cancelNew = cancelNew,
        _cancelSignal = cancelSignal,
        _cancelFree = cancelFree;

  final String libraryPath;
  final int apiVersion;
  final _CancelNewDart _cancelNew;
  final _CancelSignalDart _cancelSignal;
  final _CancelFreeDart _cancelFree;

  @override
  String get engineName => 'rust_ffi_v$apiVersion';

  @override
  bool get isNativeBacked => true;

  @override
  bool get supportsBlake3 => true;

  /// Loads `kas_ffi` from [libraryPath] and validates ABI version compatibility.
  static Result<RustFileEngine> open(String libraryPath) {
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

      final cancelNew = lib.lookupFunction<_CancelNewNative, _CancelNewDart>(
        'kas_ffi_cancel_token_new',
      );
      final cancelSignal =
          lib.lookupFunction<_CancelSignalNative, _CancelSignalDart>(
        'kas_ffi_cancel_token_cancel',
      );
      final cancelFree = lib.lookupFunction<_CancelFreeNative, _CancelFreeDart>(
        'kas_ffi_cancel_token_free',
      );

      return Ok(
        RustFileEngine._(
          libraryPath: libraryPath,
          apiVersion: actualVersion,
          cancelNew: cancelNew,
          cancelSignal: cancelSignal,
          cancelFree: cancelFree,
        ),
      );
    } on Object catch (e) {
      return Err(
        KasNativeFailure(
          'Failed to open native kas_ffi library at $libraryPath: $e',
          code: 'FFI_LOAD_ERROR',
          cause: e,
        ),
      );
    }
  }

  @override
  Future<Result<BatchHashReport>> hashFilesBatch({
    required List<String> paths,
    FileHashAlgorithm algorithm = FileHashAlgorithm.sha256,
    KasCancellationToken? cancelToken,
  }) async {
    final handle = cancelToken == null ? 0 : _cancelNew();
    if (cancelToken != null && handle != 0) {
      cancelToken.addListener(() => _cancelSignal(handle));
    }

    final reqJson = jsonEncode({
      'paths': paths,
      'algorithm': algorithm.wireName,
    });
    final libPath = libraryPath;

    try {
      final rawJson = await Isolate.run(
        () => _invokeHashBatchInIsolate(libPath, reqJson, handle),
      );
      return _decodeEnvelope(rawJson, (data) {
        final entries = (data['entries'] as List<dynamic>)
            .cast<Map<String, dynamic>>()
            .map(
              (m) => FileHashEntry(
                path: m['path'] as String,
                sizeBytes: (m['size_bytes'] as num).toInt(),
                sha256: m['sha256'] as String?,
                blake3: m['blake3'] as String?,
                elapsedMicros: (m['elapsed_micros'] as num).toInt(),
                errorCode: m['error_code'] as String?,
                errorMessage: m['error_message'] as String?,
              ),
            )
            .toList(growable: false);
        return BatchHashReport(
          engineName: engineName,
          algorithm:
              FileHashAlgorithm.fromWireName(data['algorithm'] as String),
          totalFiles: (data['total_files'] as num).toInt(),
          succeededFiles: (data['succeeded_files'] as num).toInt(),
          failedFiles: (data['failed_files'] as num).toInt(),
          totalBytes: (data['total_bytes'] as num).toInt(),
          elapsedMicros: (data['elapsed_micros'] as num).toInt(),
          cancelled: data['cancelled'] as bool,
          entries: entries,
        );
      });
    } finally {
      if (handle != 0) {
        _cancelFree(handle);
      }
    }
  }

  @override
  Future<Result<TextDiffReport>> diffTexts({
    required String oldText,
    required String newText,
    int maxInputBytes = 8 * 1024 * 1024,
    int maxOutputLines = 50000,
  }) async {
    final reqJson = jsonEncode({
      'old_text': oldText,
      'new_text': newText,
      'max_input_bytes': maxInputBytes,
      'max_output_lines': maxOutputLines,
    });
    final libPath = libraryPath;
    final rawJson = await Isolate.run(
      () => _invokeUnaryInIsolate(libPath, 'kas_ffi_diff_texts', reqJson),
    );
    return _decodeEnvelope(rawJson, (data) {
      final lines = (data['lines'] as List<dynamic>)
          .cast<Map<String, dynamic>>()
          .map(
            (m) => DiffLine(
              kind: switch (m['kind'] as String) {
                'insert' => DiffOpKind.insert,
                'delete' => DiffOpKind.delete,
                _ => DiffOpKind.equal,
              },
              oldLine: (m['old_line'] as num?)?.toInt(),
              newLine: (m['new_line'] as num?)?.toInt(),
              text: m['text'] as String,
            ),
          )
          .toList(growable: false);
      return TextDiffReport(
        engineName: engineName,
        insertions: (data['insertions'] as num).toInt(),
        deletions: (data['deletions'] as num).toInt(),
        unchanged: (data['unchanged'] as num).toInt(),
        truncated: data['truncated'] as bool,
        elapsedMicros: (data['elapsed_micros'] as num).toInt(),
        lines: lines,
      );
    });
  }

  @override
  Future<Result<RegexSearchReport>> searchRegex({
    required String pattern,
    required String haystack,
    bool caseInsensitive = false,
    int maxMatches = 10000,
  }) async {
    final reqJson = jsonEncode({
      'pattern': pattern,
      'haystack': haystack,
      'case_insensitive': caseInsensitive,
      'max_matches': maxMatches,
    });
    final libPath = libraryPath;
    final rawJson = await Isolate.run(
      () => _invokeUnaryInIsolate(libPath, 'kas_ffi_regex_search', reqJson),
    );
    return _decodeEnvelope(rawJson, (data) {
      final matches = (data['matches'] as List<dynamic>)
          .cast<Map<String, dynamic>>()
          .map(
            (m) => RegexMatchItem(
              lineNumber: (m['line_number'] as num).toInt(),
              byteStart: (m['byte_start'] as num).toInt(),
              byteEnd: (m['byte_end'] as num).toInt(),
              matchedText: m['matched_text'] as String,
              linePreview: m['line_preview'] as String,
            ),
          )
          .toList(growable: false);
      return RegexSearchReport(
        engineName: engineName,
        pattern: data['pattern'] as String,
        totalMatches: (data['total_matches'] as num).toInt(),
        truncated: data['truncated'] as bool,
        elapsedMicros: (data['elapsed_micros'] as num).toInt(),
        matches: matches,
      );
    });
  }

  Result<T> _decodeEnvelope<T>(
    String rawJson,
    T Function(Map<String, dynamic> data) parser,
  ) {
    try {
      final map = jsonDecode(rawJson) as Map<String, dynamic>;
      final ok = map['ok'] as bool? ?? false;
      if (!ok) {
        final code = map['error_code'] as String? ?? 'NATIVE_ERROR';
        final msg = map['error_message'] as String? ?? 'Unknown native error';
        if (code == 'CANCELLED') {
          return Err(KasCancelledFailure(msg));
        }
        return Err(KasNativeFailure(msg, code: code));
      }
      final data = map['data'] as Map<String, dynamic>;
      return Ok(parser(data));
    } on Object catch (e) {
      return Err(
        KasNativeFailure(
          'Failed to decode kas_ffi response envelope: $e',
          code: 'FFI_DECODE_ERROR',
          cause: e,
        ),
      );
    }
  }
}

String _invokeHashBatchInIsolate(
    String libPath, String reqJson, int cancelHandle) {
  final lib = ffi.DynamicLibrary.open(libPath);
  final fn = lib.lookupFunction<_HashBatchNative, _HashBatchDart>(
      'kas_ffi_hash_files_batch');
  final freeFn = lib.lookupFunction<_StringFreeNative, _StringFreeDart>(
      'kas_ffi_string_free');

  final reqPtr = reqJson.toNativeUtf8();
  ffi.Pointer<Utf8>? respPtr;
  try {
    respPtr = fn(reqPtr, cancelHandle);
    if (respPtr == ffi.nullptr) {
      return '{"api_version":1,"ok":false,"error_code":"NULL_RESPONSE","error_message":"kas_ffi returned null"}';
    }
    return respPtr.toDartString();
  } finally {
    calloc.free(reqPtr);
    if (respPtr != null && respPtr != ffi.nullptr) {
      freeFn(respPtr);
    }
  }
}

String _invokeUnaryInIsolate(
    String libPath, String symbolName, String reqJson) {
  final lib = ffi.DynamicLibrary.open(libPath);
  final fn = lib.lookupFunction<_UnaryJsonNative, _UnaryJsonDart>(symbolName);
  final freeFn = lib.lookupFunction<_StringFreeNative, _StringFreeDart>(
      'kas_ffi_string_free');

  final reqPtr = reqJson.toNativeUtf8();
  ffi.Pointer<Utf8>? respPtr;
  try {
    respPtr = fn(reqPtr);
    if (respPtr == ffi.nullptr) {
      return '{"api_version":1,"ok":false,"error_code":"NULL_RESPONSE","error_message":"kas_ffi returned null"}';
    }
    return respPtr.toDartString();
  } finally {
    calloc.free(reqPtr);
    if (respPtr != null && respPtr != ffi.nullptr) {
      freeFn(respPtr);
    }
  }
}

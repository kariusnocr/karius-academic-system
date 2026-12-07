import 'dart:convert';
import 'dart:ffi' as ffi;
import 'dart:isolate';
import 'dart:typed_data';

import 'package:ffi/ffi.dart';
import 'package:kas_core/kas_core.dart';
import 'package:kas_domain/kas_domain.dart';

typedef _ApiVersionNative = ffi.Uint32 Function();
typedef _ApiVersionDart = int Function();

typedef _UnaryJsonNative = ffi.Pointer<Utf8> Function(ffi.Pointer<Utf8>);
typedef _UnaryJsonDart = ffi.Pointer<Utf8> Function(ffi.Pointer<Utf8>);

typedef _VectorKnnNative = ffi.Pointer<Utf8> Function(
  ffi.Pointer<ffi.Int64>,
  ffi.Pointer<ffi.Float>,
  ffi.Size,
  ffi.Size,
  ffi.Pointer<ffi.Float>,
  ffi.Size,
  ffi.Float,
);
typedef _VectorKnnDart = ffi.Pointer<Utf8> Function(
  ffi.Pointer<ffi.Int64>,
  ffi.Pointer<ffi.Float>,
  int,
  int,
  ffi.Pointer<ffi.Float>,
  int,
  double,
);

typedef _StringFreeNative = ffi.Void Function(ffi.Pointer<Utf8>);
typedef _StringFreeDart = void Function(ffi.Pointer<Utf8>);

/// Native Rust SIMD FFI implementation of [VectorEnginePort] (`ADR-012`, Candidate B).
final class RustVectorEngine implements VectorEnginePort {
  RustVectorEngine._({
    required this.libraryPath,
    required this.apiVersion,
  });

  final String libraryPath;
  final int apiVersion;

  @override
  String get engineName => 'rust_simd_vector_v$apiVersion';

  @override
  bool get isNativeBacked => true;

  static Result<RustVectorEngine> open(String libraryPath) {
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
      // Verify M7 vector symbols are present in the loaded shared library.
      lib.lookupFunction<_UnaryJsonNative, _UnaryJsonDart>(
        'kas_ffi_embed_local_vi_nfc',
      );
      lib.lookupFunction<_VectorKnnNative, _VectorKnnDart>(
        'kas_ffi_vector_knn_f32',
      );
      return Ok(
        RustVectorEngine._(
          libraryPath: libraryPath,
          apiVersion: actualVersion,
        ),
      );
    } on Object catch (e) {
      return Err(
        KasNativeFailure(
          'Failed to open kas_ffi vector engine at $libraryPath: $e',
          code: 'FFI_VECTOR_LOAD_ERROR',
          cause: e,
        ),
      );
    }
  }

  @override
  Future<Result<VectorEmbedBatch>> embedLocalViNfc({
    required List<String> texts,
    int dim = 256,
  }) async {
    final payload = jsonEncode({'texts': texts, 'dim': dim});
    final libPath = libraryPath;
    final rawJson = await Isolate.run(() {
      final lib = ffi.DynamicLibrary.open(libPath);
      final fn = lib.lookupFunction<_UnaryJsonNative, _UnaryJsonDart>(
        'kas_ffi_embed_local_vi_nfc',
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
    });

    return _decodeEnvelope(rawJson, (data) {
      final map = data as Map<String, dynamic>;
      final rawVectors = map['vectors'] as List<dynamic>;
      final vectors = <Float32List>[
        for (final row in rawVectors)
          Float32List.fromList(
            [for (final v in (row as List<dynamic>)) (v as num).toDouble()],
          ),
      ];
      return VectorEmbedBatch(
        modelId: map['model'] as String,
        dim: (map['dim'] as num).toInt(),
        vectors: vectors,
      );
    });
  }

  @override
  Future<Result<List<VectorKnnHit>>> knnSearchFlat({
    required Int64List chunkIds,
    required Float32List matrix,
    required int dim,
    required Float32List query,
    int topK = 20,
    double minScore = 0.0,
  }) async {
    final count = chunkIds.length;
    if (count == 0 || topK <= 0) {
      return const Ok(<VectorKnnHit>[]);
    }
    if (dim <= 0 || query.length != dim || matrix.length < count * dim) {
      return Err(
        KasValidationFailure(
          'Matrix/query dimensions do not match count=$count dim=$dim',
          code: 'DIMENSION_MISMATCH',
        ),
      );
    }

    final libPath = libraryPath;
    final rawJson = await Isolate.run(() {
      final lib = ffi.DynamicLibrary.open(libPath);
      final knnFn = lib.lookupFunction<_VectorKnnNative, _VectorKnnDart>(
        'kas_ffi_vector_knn_f32',
      );
      final freeFn = lib.lookupFunction<_StringFreeNative, _StringFreeDart>(
        'kas_ffi_string_free',
      );

      final idsPtr = calloc<ffi.Int64>(count);
      final matrixPtr = calloc<ffi.Float>(count * dim);
      final queryPtr = calloc<ffi.Float>(dim);
      try {
        idsPtr.asTypedList(count).setAll(0, chunkIds);
        matrixPtr.asTypedList(count * dim).setRange(0, count * dim, matrix);
        queryPtr.asTypedList(dim).setAll(0, query);

        final respPtr = knnFn(
          idsPtr,
          matrixPtr,
          count,
          dim,
          queryPtr,
          topK,
          minScore,
        );
        if (respPtr == ffi.nullptr) return '';
        try {
          return respPtr.toDartString();
        } finally {
          freeFn(respPtr);
        }
      } finally {
        calloc.free(idsPtr);
        calloc.free(matrixPtr);
        calloc.free(queryPtr);
      }
    });

    return _decodeEnvelope(rawJson, (data) {
      final list = data as List<dynamic>;
      return [
        for (final item in list)
          VectorKnnHit(
            chunkId:
                ((item as Map<String, dynamic>)['chunk_id'] as num).toInt(),
            score: (item['score'] as num).toDouble(),
          ),
      ];
    });
  }

  /// Synchronous zero-copy KNN search on the current isolate (ideal when caller
  /// already owns pre-allocated native buffers or is inside a worker isolate).
  Result<List<VectorKnnHit>> knnSearchNativeBuffers({
    required ffi.Pointer<ffi.Int64> idsPtr,
    required ffi.Pointer<ffi.Float> matrixPtr,
    required int count,
    required int dim,
    required ffi.Pointer<ffi.Float> queryPtr,
    int topK = 20,
    double minScore = 0.0,
  }) {
    final lib = ffi.DynamicLibrary.open(libraryPath);
    final knnFn = lib.lookupFunction<_VectorKnnNative, _VectorKnnDart>(
      'kas_ffi_vector_knn_f32',
    );
    final freeFn = lib.lookupFunction<_StringFreeNative, _StringFreeDart>(
      'kas_ffi_string_free',
    );
    final respPtr =
        knnFn(idsPtr, matrixPtr, count, dim, queryPtr, topK, minScore);
    if (respPtr == ffi.nullptr) {
      return const Err(
        KasNativeFailure('Null response from kas_ffi_vector_knn_f32'),
      );
    }
    final rawJson = respPtr.toDartString();
    freeFn(respPtr);
    return _decodeEnvelope(rawJson, (data) {
      final list = data as List<dynamic>;
      return [
        for (final item in list)
          VectorKnnHit(
            chunkId:
                ((item as Map<String, dynamic>)['chunk_id'] as num).toInt(),
            score: (item['score'] as num).toDouble(),
          ),
      ];
    });
  }

  static Result<T> _decodeEnvelope<T>(
    String rawJson,
    T Function(dynamic data) parse,
  ) {
    if (rawJson.isEmpty) {
      return const Err(
        KasNativeFailure(
          'Empty response from native kas_ffi vector engine',
          code: 'EMPTY_FFI_RESPONSE',
        ),
      );
    }
    try {
      final map = jsonDecode(rawJson) as Map<String, dynamic>;
      if (map['ok'] == true) {
        return Ok(parse(map['data']));
      }
      return Err(
        KasNativeFailure(
          (map['error_message'] as String?) ?? 'Native vector error',
          code: (map['error_code'] as String?) ?? 'NATIVE_VECTOR_ERROR',
        ),
      );
    } on Object catch (e) {
      return Err(
        KasNativeFailure(
          'Failed to decode native vector response: $e',
          code: 'FFI_DECODE_ERROR',
          cause: e,
        ),
      );
    }
  }
}

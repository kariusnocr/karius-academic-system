import 'dart:io';

import 'package:kas_domain/kas_domain.dart';

import 'dart_vector_engine.dart';
import 'file_engine_factory.dart';
import 'rust_vector_engine.dart';

/// Discovers and constructs the active [VectorEnginePort] (Rust SIMD FFI with Dart fallback).
final class KasVectorEngineFactory {
  const KasVectorEngineFactory._();

  static VectorEnginePort create({
    String? explicitLibraryPath,
    bool preferDart = false,
  }) {
    if (preferDart) {
      return const DartVectorEngine();
    }

    for (final path in KasFileEngineFactory.candidateLibraryPaths(
      explicitPath: explicitLibraryPath,
    )) {
      final isBareAndroidName =
          Platform.isAndroid && !path.contains(Platform.pathSeparator);
      if (!isBareAndroidName && !File(path).existsSync()) {
        continue;
      }
      final opened = RustVectorEngine.open(path);
      if (opened.isOk) {
        return opened.valueOrNull!;
      }
    }
    return const DartVectorEngine();
  }
}

import 'dart:io';

import 'package:kas_domain/kas_domain.dart';

import 'dart_file_engine.dart';
import 'rust_file_engine.dart';

/// Discovers and constructs the active [FileEnginePort] (Rust FFI with Dart fallback).
final class KasFileEngineFactory {
  const KasFileEngineFactory._();

  static String get platformLibraryFileName {
    if (Platform.isWindows) return 'kas_ffi.dll';
    if (Platform.isAndroid || Platform.isLinux) return 'libkas_ffi.so';
    return 'libkas_ffi.so';
  }

  /// Resolves candidate paths for `libkas_ffi.so` / `kas_ffi.dll`.
  static List<String> candidateLibraryPaths({String? explicitPath}) {
    final candidates = <String>[];
    if (explicitPath != null && explicitPath.trim().isNotEmpty) {
      candidates.add(explicitPath.trim());
    }
    final envPath = Platform.environment['KAS_FFI_LIB_PATH'];
    if (envPath != null && envPath.trim().isNotEmpty) {
      candidates.add(envPath.trim());
    }

    final libName = platformLibraryFileName;
    if (Platform.isAndroid) {
      // Android PackageManager extracts or maps APK jniLibs by bare soname.
      candidates.add(libName);
    }

    // Alongside the compiled executable (Windows MSIX/exe or Dart AOT CLI).
    final exeDir = File(Platform.resolvedExecutable).parent.path;
    candidates.add('$exeDir${Platform.pathSeparator}$libName');

    // Development / CI workspace relative paths (walking up to 4 parent directories).
    var dir = Directory.current;
    for (var depth = 0; depth < 5; depth++) {
      candidates.add(
          '${dir.path}${Platform.pathSeparator}rust${Platform.pathSeparator}target${Platform.pathSeparator}release${Platform.pathSeparator}$libName');
      candidates.add(
          '${dir.path}${Platform.pathSeparator}rust${Platform.pathSeparator}target${Platform.pathSeparator}debug${Platform.pathSeparator}$libName');
      final parent = dir.parent;
      if (parent.path == dir.path) break;
      dir = parent;
    }

    return candidates.toSet().toList(growable: false);
  }

  /// Attempts to load [RustFileEngine]; falls back to [DartFileEngine] unless [preferDart] is true.
  static FileEnginePort create({
    String? explicitLibraryPath,
    bool preferDart = false,
  }) {
    if (preferDart) {
      return const DartFileEngine();
    }

    for (final path
        in candidateLibraryPaths(explicitPath: explicitLibraryPath)) {
      final isBareAndroidName =
          Platform.isAndroid && !path.contains(Platform.pathSeparator);
      if (!isBareAndroidName && !File(path).existsSync()) {
        continue;
      }
      final opened = RustFileEngine.open(path);
      if (opened.isOk) {
        return opened.valueOrNull!;
      }
    }
    return const DartFileEngine();
  }
}

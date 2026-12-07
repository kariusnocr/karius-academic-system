import 'package:kas_core/kas_core.dart';
import 'package:kas_domain/kas_domain.dart';

import 'providers.dart';

final class InspectSystemUseCase {
  const InspectSystemUseCase({
    required this.fileEngine,
    required this.activeVault,
  });

  final FileEnginePort fileEngine;
  final VaultContext activeVault;

  SystemDiagnosticSnapshot execute() => SystemDiagnosticSnapshot(
        appVersion: KasBuildInfo.appVersion,
        legacyBaselineVersion: KasBuildInfo.legacyBaselineVersion,
        targetSchemaVersion: KasBuildInfo.targetSchemaVersion,
        expectedFfiApiVersion: KasBuildInfo.expectedFfiApiVersion,
        activeEngineName: fileEngine.engineName,
        isNativeFfiActive: fileEngine.isNativeBacked,
        supportsBlake3: fileEngine.supportsBlake3,
        activeVaultSlug: activeVault.slug,
        activeVaultBackend: activeVault.backendKind,
      );
}

final class ResolveDeepLinkUseCase {
  const ResolveDeepLinkUseCase();

  Result<KasDeepLink> execute(String rawUri) => KasDeepLink.parse(rawUri);
}

final class HashFilesBatchUseCase {
  const HashFilesBatchUseCase(this._fileEngine);

  final FileEnginePort _fileEngine;

  Future<Result<BatchHashReport>> execute({
    required List<String> paths,
    FileHashAlgorithm algorithm = FileHashAlgorithm.sha256,
    KasCancellationToken? cancelToken,
  }) async {
    if (paths.isEmpty) {
      return const Err(
          KasValidationFailure('At least one file path is required'));
    }
    return _fileEngine.hashFilesBatch(
      paths: paths,
      algorithm: algorithm,
      cancelToken: cancelToken,
    );
  }
}

final class DiffTextsUseCase {
  const DiffTextsUseCase(this._fileEngine);

  final FileEnginePort _fileEngine;

  Future<Result<TextDiffReport>> execute({
    required String oldText,
    required String newText,
    int maxInputBytes = 8 * 1024 * 1024,
    int maxOutputLines = 50000,
  }) =>
      _fileEngine.diffTexts(
        oldText: oldText,
        newText: newText,
        maxInputBytes: maxInputBytes,
        maxOutputLines: maxOutputLines,
      );
}

final class SearchRegexLinearUseCase {
  const SearchRegexLinearUseCase(this._fileEngine);

  final FileEnginePort _fileEngine;

  Future<Result<RegexSearchReport>> execute({
    required String pattern,
    required String haystack,
    bool caseInsensitive = false,
    int maxMatches = 10000,
  }) =>
      _fileEngine.searchRegex(
        pattern: pattern,
        haystack: haystack,
        caseInsensitive: caseInsensitive,
        maxMatches: maxMatches,
      );
}

import 'package:kas_application/kas_application.dart';
import 'package:kas_core/kas_core.dart';
import 'package:kas_domain/kas_domain.dart';
import 'package:riverpod/riverpod.dart';
import 'package:test/test.dart';

final class _FakeFileEngine implements FileEnginePort {
  @override
  String get engineName => 'fake_engine';

  @override
  bool get isNativeBacked => false;

  @override
  bool get supportsBlake3 => false;

  @override
  Future<Result<TextDiffReport>> diffTexts({
    required String oldText,
    required String newText,
    int maxInputBytes = 8 * 1024 * 1024,
    int maxOutputLines = 50000,
  }) async =>
      const Ok(
        TextDiffReport(
          engineName: 'fake_engine',
          insertions: 1,
          deletions: 0,
          unchanged: 1,
          truncated: false,
          elapsedMicros: 10,
          lines: [],
        ),
      );

  @override
  Future<Result<BatchHashReport>> hashFilesBatch({
    required List<String> paths,
    FileHashAlgorithm algorithm = FileHashAlgorithm.sha256,
    KasCancellationToken? cancelToken,
  }) async =>
      Ok(
        BatchHashReport(
          engineName: 'fake_engine',
          algorithm: algorithm,
          totalFiles: paths.length,
          succeededFiles: paths.length,
          failedFiles: 0,
          totalBytes: 12,
          elapsedMicros: 5,
          cancelled: false,
          entries: const [],
        ),
      );

  @override
  Future<Result<RegexSearchReport>> searchRegex({
    required String pattern,
    required String haystack,
    bool caseInsensitive = false,
    int maxMatches = 10000,
  }) async =>
      Ok(
        RegexSearchReport(
          engineName: 'fake_engine',
          pattern: pattern,
          totalMatches: 0,
          truncated: false,
          elapsedMicros: 5,
          matches: const [],
        ),
      );
}

void main() {
  test(
      'ProviderContainer wires VaultContext, AppLock, and UseCases without Flutter',
      () async {
    final container = ProviderContainer(
      overrides: [
        fileEngineProvider.overrideWithValue(_FakeFileEngine()),
      ],
    );
    addTearDown(container.dispose);

    final diag = container.read(systemDiagnosticProvider);
    expect(diag.activeEngineName, 'fake_engine');
    expect(diag.targetSchemaVersion, KasBuildInfo.targetSchemaVersion);

    final lockNotifier = container.read(appLockProvider.notifier);
    lockNotifier.lock(redirectAfterUnlock: '/notes');
    expect(container.read(appLockProvider).isLocked, isTrue);
    expect(container.read(appLockProvider).pendingRedirectLocation, '/notes');
    lockNotifier.unlock();
    expect(container.read(appLockProvider).isLocked, isFalse);

    final hashUseCase = container.read(hashFilesBatchUseCaseProvider);
    final emptyErr = await hashUseCase.execute(paths: const []);
    expect(emptyErr.isErr, isTrue);

    final ok = await hashUseCase.execute(paths: const ['a.pdf']);
    expect(ok.isOk, isTrue);
    expect(ok.valueOrNull!.succeededFiles, 1);
  });
}

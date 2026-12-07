import 'package:kas_core/kas_core.dart';
import 'package:kas_domain/kas_domain.dart';
import 'package:riverpod/riverpod.dart';

import 'app_lock_state.dart';
import 'use_cases.dart';

/// Sample local vaults seeded in M2 shell before M3 Drift database wiring.
final List<VaultSummary> _defaultM2Vaults = [
  const VaultSummary(
    context: VaultContext(
      vaultId: 'vault-academic-primary',
      slug: 'hoc_tap_chinh',
      displayName: 'Kho Học Tập Chính',
      backendKind: VaultBackendKind.localFs,
      rootLocator: '~/KAS/hoc_tap_chinh',
      dataDirPath: '~/KAS/.kas_data/hoc_tap_chinh',
    ),
    documentCount: 0,
    noteCount: 0,
    dueFlashcardCount: 0,
  ),
  const VaultSummary(
    context: VaultContext(
      vaultId: 'vault-research-drive',
      slug: 'nghien_cuu_drive',
      displayName: 'Nghiên Cứu (Google Drive)',
      backendKind: VaultBackendKind.googleDrive,
      rootLocator: 'gdrive://pending-m4-oauth',
      dataDirPath: '~/KAS/.kas_data/nghien_cuu_drive',
      isReadOnly: false,
    ),
    documentCount: 0,
    noteCount: 0,
    dueFlashcardCount: 0,
  ),
];

/// Provides the injected [FileEnginePort] implementation (Rust FFI or Dart baseline).
///
/// Must be overridden at the composition root (`apps/kas_app` or `apps/kas_cli`).
final fileEngineProvider = Provider<FileEnginePort>(
  (ref) => throw UnimplementedError(
    'fileEngineProvider must be overridden at the application composition root',
  ),
);

/// Manages the active immutable [VaultContext] without global mutable variables (`ADR-006`).
final activeVaultContextProvider =
    NotifierProvider<ActiveVaultNotifier, VaultContext>(
  ActiveVaultNotifier.new,
);

final class ActiveVaultNotifier extends Notifier<VaultContext> {
  @override
  VaultContext build() => _defaultM2Vaults.first.context;

  void selectVault(VaultContext next) {
    state = next;
  }
}

/// Provides available vaults for the Dashboard and Vault Explorer.
final availableVaultsProvider =
    Provider<List<VaultSummary>>((ref) => _defaultM2Vaults);

/// Manages centralized App Lock state for `go_router` redirect protection (`ADR-007`).
final appLockProvider = NotifierProvider<AppLockNotifier, AppLockState>(
  AppLockNotifier.new,
);

final class AppLockNotifier extends Notifier<AppLockState> {
  @override
  AppLockState build() => const AppLockState.unlocked();

  void setLockEnabled(bool enabled) {
    state = state.copyWith(
      isEnabled: enabled,
      isLocked: enabled ? state.isLocked : false,
      clearPendingRedirect: !enabled,
    );
  }

  void lock({String? redirectAfterUnlock}) {
    state = state.copyWith(
      isEnabled: true,
      isLocked: true,
      pendingRedirectLocation:
          redirectAfterUnlock ?? state.pendingRedirectLocation,
    );
  }

  void unlock() {
    state = state.copyWith(isLocked: false, clearPendingRedirect: true);
  }
}

/// Shared application use-case providers consumed identically by Flutter UI and `apps/kas_cli`.
final inspectSystemUseCaseProvider = Provider<InspectSystemUseCase>(
  (ref) => InspectSystemUseCase(
    fileEngine: ref.watch(fileEngineProvider),
    activeVault: ref.watch(activeVaultContextProvider),
  ),
);

final resolveDeepLinkUseCaseProvider = Provider<ResolveDeepLinkUseCase>(
  (ref) => const ResolveDeepLinkUseCase(),
);

final hashFilesBatchUseCaseProvider = Provider<HashFilesBatchUseCase>(
  (ref) => HashFilesBatchUseCase(ref.watch(fileEngineProvider)),
);

final diffTextsUseCaseProvider = Provider<DiffTextsUseCase>(
  (ref) => DiffTextsUseCase(ref.watch(fileEngineProvider)),
);

final searchRegexLinearUseCaseProvider = Provider<SearchRegexLinearUseCase>(
  (ref) => SearchRegexLinearUseCase(ref.watch(fileEngineProvider)),
);

/// Diagnostic snapshot exposed to both Settings UI and `kas doctor`.
final systemDiagnosticProvider = Provider<SystemDiagnosticSnapshot>(
  (ref) => ref.watch(inspectSystemUseCaseProvider).execute(),
);

final class SystemDiagnosticSnapshot {
  const SystemDiagnosticSnapshot({
    required this.appVersion,
    required this.legacyBaselineVersion,
    required this.targetSchemaVersion,
    required this.expectedFfiApiVersion,
    required this.activeEngineName,
    required this.isNativeFfiActive,
    required this.supportsBlake3,
    required this.activeVaultSlug,
    required this.activeVaultBackend,
  });

  final String appVersion;
  final String legacyBaselineVersion;
  final int targetSchemaVersion;
  final int expectedFfiApiVersion;
  final String activeEngineName;
  final bool isNativeFfiActive;
  final bool supportsBlake3;
  final String activeVaultSlug;
  final VaultBackendKind activeVaultBackend;

  Map<String, Object?> toJson() => {
        'app_name': KasBuildInfo.appName,
        'app_version': appVersion,
        'legacy_baseline_version': legacyBaselineVersion,
        'target_schema_version': targetSchemaVersion,
        'expected_ffi_api_version': expectedFfiApiVersion,
        'file_engine': activeEngineName,
        'native_ffi_active': isNativeFfiActive,
        'supports_blake3': supportsBlake3,
        'active_vault_slug': activeVaultSlug,
        'active_vault_backend': activeVaultBackend.name,
      };
}

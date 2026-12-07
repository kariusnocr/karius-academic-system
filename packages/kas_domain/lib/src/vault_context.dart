/// Supported multi-vault storage backend kinds (`ADR-009`).
enum VaultBackendKind {
  localFs,
  androidSaf,
  googleDrive,
  webDav,
  s3Compatible,
  rcloneBridge,
}

/// Immutable context representing the currently active vault.
///
/// Replaces legacy mutable global state (`core/config.py:ROOT_NAME`) per `ADR-006` and Rule 01.
final class VaultContext {
  const VaultContext({
    required this.vaultId,
    required this.slug,
    required this.displayName,
    required this.backendKind,
    required this.rootLocator,
    required this.dataDirPath,
    this.isReadOnly = false,
  });

  final String vaultId;
  final String slug;
  final String displayName;
  final VaultBackendKind backendKind;
  final String rootLocator;
  final String dataDirPath;
  final bool isReadOnly;

  VaultContext copyWith({
    String? displayName,
    String? rootLocator,
    String? dataDirPath,
    bool? isReadOnly,
  }) =>
      VaultContext(
        vaultId: vaultId,
        slug: slug,
        displayName: displayName ?? this.displayName,
        backendKind: backendKind,
        rootLocator: rootLocator ?? this.rootLocator,
        dataDirPath: dataDirPath ?? this.dataDirPath,
        isReadOnly: isReadOnly ?? this.isReadOnly,
      );

  Map<String, Object?> toJson() => {
        'vault_id': vaultId,
        'slug': slug,
        'display_name': displayName,
        'backend_kind': backendKind.name,
        'root_locator': rootLocator,
        'data_dir_path': dataDirPath,
        'is_read_only': isReadOnly,
      };
}

/// Lightweight vault overview displayed in the Dashboard and Vault Switcher.
final class VaultSummary {
  const VaultSummary({
    required this.context,
    required this.documentCount,
    required this.noteCount,
    required this.dueFlashcardCount,
  });

  final VaultContext context;
  final int documentCount;
  final int noteCount;
  final int dueFlashcardCount;
}

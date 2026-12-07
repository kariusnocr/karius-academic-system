import 'dart:convert';
import 'dart:io';

import 'package:kas_core/kas_core.dart';
import 'package:kas_database/kas_database.dart';
import 'package:kas_domain/kas_domain.dart';

/// Multi-vault registry enforcing immutable UUIDv7 `vault_id` and per-vault data directory isolation.
///
/// Permanently prevents legacy `R-02` (multiple vaults colliding onto a single `kas.db` on Android/Windows).
final class VaultRegistry {
  VaultRegistry({
    required this.configDir,
    required this.dataRootDir,
    KasIdGenerator? idGenerator,
  }) : _idGenerator = idGenerator ?? KasIdGenerator();

  final Directory configDir;
  final Directory dataRootDir;
  final KasIdGenerator _idGenerator;

  File get registryFile =>
      File('${configDir.path}${Platform.pathSeparator}vaults_registry.json');

  /// Loads all registered vaults (returns empty list if registry does not exist yet).
  Result<List<VaultContext>> loadAll() {
    if (!registryFile.existsSync()) {
      return const Ok(<VaultContext>[]);
    }
    try {
      final raw =
          jsonDecode(registryFile.readAsStringSync()) as Map<String, dynamic>;
      final list = (raw['vaults'] as List<dynamic>? ?? const <dynamic>[])
          .cast<Map<String, dynamic>>()
          .map(_fromJson)
          .toList(growable: false);
      return Ok(list);
    } on Object catch (e) {
      return Err(
        KasStorageFailure(
          'Failed to parse vaults_registry.json: $e',
          code: 'VAULT_REGISTRY_CORRUPT',
          cause: e,
        ),
      );
    }
  }

  /// Registers a new vault with a fresh immutable UUIDv7 `vault_id` and strictly isolated `dataDirPath`.
  Result<VaultContext> registerVault({
    required String slug,
    required String displayName,
    required VaultBackendKind backendKind,
    required String rootLocator,
    bool isReadOnly = false,
  }) {
    final normalizedSlug = normalizeSlug(slug);
    if (normalizedSlug.isEmpty) {
      return const Err(KasValidationFailure(
          'Vault slug must contain at least one valid character'));
    }

    final existingRes = loadAll();
    if (existingRes.isErr) return Err(existingRes.failureOrNull!);
    final existing = List<VaultContext>.of(existingRes.valueOrNull!);

    if (existing.any((v) => v.slug == normalizedSlug)) {
      return Err(
        KasValidationFailure(
          'A vault with slug "$normalizedSlug" is already registered',
          code: 'DUPLICATE_VAULT_SLUG',
        ),
      );
    }

    final vaultId = _idGenerator.newUuidV7();
    final isolatedDataDir =
        '${dataRootDir.path}${Platform.pathSeparator}vaults${Platform.pathSeparator}$vaultId';
    Directory(isolatedDataDir).createSync(recursive: true);

    final created = VaultContext(
      vaultId: vaultId,
      slug: normalizedSlug,
      displayName:
          displayName.trim().isEmpty ? normalizedSlug : displayName.trim(),
      backendKind: backendKind,
      rootLocator: rootLocator.trim(),
      dataDirPath: isolatedDataDir,
      isReadOnly: isReadOnly,
    );

    existing.add(created);
    final saveRes = _saveAtomic(existing);
    if (saveRes.isErr) return Err(saveRes.failureOrNull!);
    return Ok(created);
  }

  Result<VaultContext> findBySlug(String slug) {
    final normalized = normalizeSlug(slug);
    final res = loadAll();
    if (res.isErr) return Err(res.failureOrNull!);
    for (final v in res.valueOrNull!) {
      if (v.slug == normalized) return Ok(v);
    }
    return Err(KasNotFoundFailure('Vault not found: $slug'));
  }

  /// Read-only import of legacy KAS v3.0 `vaults.toml` entries into isolated UUIDv7 contexts.
  Result<List<VaultContext>> importLegacyVaultsToml(File legacyTomlFile) {
    if (!legacyTomlFile.existsSync()) {
      return Err(KasNotFoundFailure(
          'Legacy vaults.toml not found: ${legacyTomlFile.path}'));
    }
    try {
      final lines = legacyTomlFile.readAsLinesSync();
      final imported = <VaultContext>[];
      String? currentSlug;
      final fields = <String, String>{};

      void flush() {
        final slug = currentSlug;
        if (slug == null) return;
        final existing = findBySlug(slug);
        if (existing.isOk) {
          imported.add(existing.valueOrNull!);
          return;
        }
        final kindStr =
            (fields['kind'] ?? fields['backend'] ?? 'local').toLowerCase();
        final kind = switch (kindStr) {
          'gdrive' || 'google_drive' => VaultBackendKind.googleDrive,
          'saf' || 'android_saf' => VaultBackendKind.androidSaf,
          'webdav' => VaultBackendKind.webDav,
          's3' || 'r2' => VaultBackendKind.s3Compatible,
          'rclone' => VaultBackendKind.rcloneBridge,
          _ => VaultBackendKind.localFs,
        };
        final root =
            fields['root'] ?? fields['root_path'] ?? fields['folder_id'] ?? '';
        final label = fields['name'] ?? fields['display_name'] ?? slug;
        final reg = registerVault(
          slug: slug,
          displayName: label,
          backendKind: kind,
          rootLocator: root,
        );
        if (reg.isOk) {
          imported.add(reg.valueOrNull!);
        }
      }

      final sectionRe = RegExp(r'^\[vaults\.([A-Za-z0-9_\-]+)\]\s*$');
      final kvRe = RegExp(r'^([A-Za-z0-9_]+)\s*=\s*"([^"]*)"\s*$');

      for (final rawLine in lines) {
        final line = rawLine.trim();
        if (line.isEmpty || line.startsWith('#')) continue;
        final secMatch = sectionRe.firstMatch(line);
        if (secMatch != null) {
          flush();
          currentSlug = secMatch.group(1);
          fields.clear();
          continue;
        }
        final kvMatch = kvRe.firstMatch(line);
        if (kvMatch != null && currentSlug != null) {
          fields[kvMatch.group(1)!] = kvMatch.group(2)!;
        }
      }
      flush();
      return Ok(imported);
    } on Object catch (e) {
      return Err(
        KasStorageFailure(
          'Failed to import legacy vaults.toml: $e',
          code: 'LEGACY_TOML_IMPORT_ERROR',
          cause: e,
        ),
      );
    }
  }

  Result<void> _saveAtomic(List<VaultContext> vaults) {
    try {
      if (!configDir.existsSync()) {
        configDir.createSync(recursive: true);
      }
      final payload = const JsonEncoder.withIndent('  ').convert({
        'schema': 2,
        'updated_at_utc': DateTime.now().toUtc().toIso8601String(),
        'vaults': vaults.map((v) => v.toJson()).toList(growable: false),
      });
      final staging = File('${registryFile.path}.tmp');
      staging.writeAsStringSync('$payload\n', flush: true);
      staging.renameSync(registryFile.path);
      return const Ok(null);
    } on Object catch (e) {
      return Err(
        KasStorageFailure('Failed to persist vaults_registry.json: $e',
            cause: e),
      );
    }
  }

  static VaultContext _fromJson(Map<String, dynamic> map) => VaultContext(
        vaultId: map['vault_id'] as String,
        slug: map['slug'] as String,
        displayName: map['display_name'] as String,
        backendKind: VaultBackendKind.values.firstWhere(
          (k) => k.name == map['backend_kind'],
          orElse: () => VaultBackendKind.localFs,
        ),
        rootLocator: map['root_locator'] as String,
        dataDirPath: map['data_dir_path'] as String,
        isReadOnly: (map['is_read_only'] as bool?) ?? false,
      );

  static String normalizeSlug(String raw) {
    final ascii = VietnameseText.stripAccents(raw);
    return ascii
        .replaceAll(RegExp(r'[^a-z0-9_\-]+'), '_')
        .replaceAll(RegExp(r'^_+|_+$'), '');
  }
}

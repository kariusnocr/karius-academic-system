import 'package:kas_core/kas_core.dart';
import 'package:kas_domain/kas_domain.dart';

/// Explicit capability flags replacing legacy monolithic 21-method DriveProtocol (`ADR-009`).
final class StorageCapabilities {
  const StorageCapabilities({
    required this.supportsStreaming,
    required this.supportsChangesFeed,
    required this.supportsTrash,
    required this.supportsRangeRead,
    required this.isCaseSensitive,
    required this.supportsServerSideMove,
  });

  final bool supportsStreaming;
  final bool supportsChangesFeed;
  final bool supportsTrash;
  final bool supportsRangeRead;
  final bool isCaseSensitive;
  final bool supportsServerSideMove;

  Map<String, Object?> toJson() => {
        'supports_streaming': supportsStreaming,
        'supports_changes_feed': supportsChangesFeed,
        'supports_trash': supportsTrash,
        'supports_range_read': supportsRangeRead,
        'is_case_sensitive': isCaseSensitive,
        'supports_server_side_move': supportsServerSideMove,
      };
}

/// Unified metadata entry returned by every [StorageAdapter].
final class VaultEntry {
  const VaultEntry({
    required this.id,
    required this.relPath,
    required this.name,
    required this.isFolder,
    required this.mimeType,
    required this.sizeBytes,
    this.modifiedAtUtc,
    this.contentHash,
    this.extra = const {},
  });

  final String id;
  final String relPath;
  final String name;
  final bool isFolder;
  final String mimeType;
  final int sizeBytes;
  final DateTime? modifiedAtUtc;
  final String? contentHash;
  final Map<String, Object?> extra;

  Map<String, Object?> toJson() => {
        'id': id,
        'rel_path': relPath,
        'name': name,
        'is_folder': isFolder,
        'mime_type': mimeType,
        'size_bytes': sizeBytes,
        if (modifiedAtUtc != null)
          'modified_at_utc': modifiedAtUtc!.toUtc().toIso8601String(),
        if (contentHash != null) 'content_hash': contentHash,
        if (extra.isNotEmpty) 'extra': extra,
      };
}

final class StorageChangeEvent {
  const StorageChangeEvent({
    required this.entryId,
    required this.removed,
    this.entry,
    this.changedAtUtc,
  });

  final String entryId;
  final bool removed;
  final VaultEntry? entry;
  final DateTime? changedAtUtc;
}

final class ChangesFeedPage {
  const ChangesFeedPage({
    required this.events,
    this.nextPageToken,
    this.newStartPageToken,
  });

  final List<StorageChangeEvent> events;
  final String? nextPageToken;
  final String? newStartPageToken;
}

/// Strict relative-path validator blocking path traversal, null bytes, drive prefixes, and UNC escapes.
final class StoragePathNormalizer {
  const StoragePathNormalizer._();

  static final RegExp _windowsDrivePrefix = RegExp(r'^[a-zA-Z]:');

  /// Normalizes a vault-relative path to canonical POSIX `/` form without leading/trailing slashes.
  ///
  /// Returns `Ok('')` for the vault root when [allowRoot] is true.
  static Result<String> normalize(String rawPath, {bool allowRoot = false}) {
    if (rawPath.contains('\u0000')) {
      return const Err(
        KasPermissionFailure('Null byte is forbidden in vault path',
            code: 'VAULT_JAIL_VIOLATION'),
      );
    }
    final unified = rawPath.replaceAll('\\', '/').trim();
    if (unified.isEmpty || unified == '.' || unified == '/') {
      if (allowRoot) return const Ok('');
      return const Err(
          KasValidationFailure('Relative vault path must not be empty'));
    }
    if (unified.startsWith('/') || _windowsDrivePrefix.hasMatch(unified)) {
      return Err(
        KasPermissionFailure(
          'Absolute or drive-prefixed path rejected by VaultRootJail: $rawPath',
          code: 'VAULT_JAIL_VIOLATION',
        ),
      );
    }

    final cleanSegments = <String>[];
    for (final segment in unified.split('/')) {
      if (segment.isEmpty || segment == '.') {
        continue;
      }
      if (segment == '..') {
        return Err(
          KasPermissionFailure(
            'Parent traversal ("..") rejected by VaultRootJail: $rawPath',
            code: 'VAULT_JAIL_VIOLATION',
          ),
        );
      }
      cleanSegments.add(segment);
    }

    if (cleanSegments.isEmpty) {
      if (allowRoot) return const Ok('');
      return const Err(
          KasValidationFailure('Relative vault path resolved to empty'));
    }
    return Ok(cleanSegments.join('/'));
  }

  static String parentOf(String normalizedRelPath) {
    final idx = normalizedRelPath.lastIndexOf('/');
    return idx < 0 ? '' : normalizedRelPath.substring(0, idx);
  }

  static String basenameOf(String normalizedRelPath) {
    final idx = normalizedRelPath.lastIndexOf('/');
    return idx < 0 ? normalizedRelPath : normalizedRelPath.substring(idx + 1);
  }
}

/// Unified streaming multi-vault storage adapter contract (`ADR-009`).
abstract interface class StorageAdapter {
  VaultBackendKind get backendKind;
  StorageCapabilities get capabilities;

  Future<Result<List<VaultEntry>>> list({
    String relPath = '',
    bool recursive = false,
    KasCancellationToken? cancelToken,
  });

  Future<Result<VaultEntry>> stat(String relPath);

  /// Streams file bytes without loading the full file into RAM.
  Stream<List<int>> openRead(String relPath, {int? start, int? end});

  /// Streams file bytes atomically. Refuses silent overwrite unless [overwrite] is true.
  Future<Result<VaultEntry>> writeStream(
    String relPath,
    Stream<List<int>> data, {
    String? mimeType,
    bool overwrite = false,
    KasCancellationToken? cancelToken,
  });

  Future<Result<VaultEntry>> createFolder(String relPath);

  Future<Result<VaultEntry>> move(
    String fromRelPath,
    String toRelPath, {
    bool overwrite = false,
  });

  /// Moves [relPath] safely into quarantine/trash instead of destructive hard deletion.
  Future<Result<String>> quarantine(String relPath);

  /// Incremental change feed for backends supporting `supportsChangesFeed` (e.g., Google Drive).
  Future<Result<ChangesFeedPage>> listChanges({
    String? pageToken,
    int pageSize = 200,
  });
}

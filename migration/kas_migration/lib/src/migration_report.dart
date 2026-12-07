/// Structured reports produced during M3 versioned data migration (`ADR-010`).
final class InventoryReport {
  const InventoryReport({
    required this.sourcePath,
    required this.sourceSizeBytes,
    required this.sourceSha256,
    required this.sourceSchemaVersion,
    required this.existingTables,
    required this.tableRowCounts,
    required this.nonEmptyDeadTables,
    required this.detectedSidecars,
  });

  final String sourcePath;
  final int sourceSizeBytes;
  final String sourceSha256;
  final int sourceSchemaVersion;
  final List<String> existingTables;
  final Map<String, int> tableRowCounts;
  final Map<String, int> nonEmptyDeadTables;
  final List<String> detectedSidecars;

  Map<String, Object?> toJson() => {
        'source_path': sourcePath,
        'source_size_bytes': sourceSizeBytes,
        'source_sha256': sourceSha256,
        'source_schema_version': sourceSchemaVersion,
        'existing_tables': existingTables,
        'table_row_counts': tableRowCounts,
        'non_empty_dead_tables': nonEmptyDeadTables,
        'detected_sidecars': detectedSidecars,
      };
}

final class BackupManifest {
  const BackupManifest({
    required this.sourcePath,
    required this.backupFilePath,
    required this.manifestFilePath,
    required this.sha256,
    required this.sizeBytes,
    required this.createdAtUtc,
    required this.restoreVerified,
  });

  final String sourcePath;
  final String backupFilePath;
  final String manifestFilePath;
  final String sha256;
  final int sizeBytes;
  final String createdAtUtc;
  final bool restoreVerified;

  Map<String, Object?> toJson() => {
        'source_path': sourcePath,
        'backup_file_path': backupFilePath,
        'manifest_file_path': manifestFilePath,
        'sha256': sha256,
        'size_bytes': sizeBytes,
        'created_at_utc': createdAtUtc,
        'restore_verified': restoreVerified,
      };
}

final class ConflictItem {
  const ConflictItem({
    required this.kind,
    required this.table,
    required this.recordId,
    required this.detail,
  });

  final String kind;
  final String table;
  final String recordId;
  final String detail;

  Map<String, Object?> toJson() => {
        'kind': kind,
        'table': table,
        'record_id': recordId,
        'detail': detail,
      };
}

final class ConflictReport {
  const ConflictReport({required this.items});

  final List<ConflictItem> items;

  bool get hasConflicts => items.isNotEmpty;

  Map<String, Object?> toJson() => {
        'total_conflicts': items.length,
        'items': items.map((e) => e.toJson()).toList(growable: false),
      };
}

final class IntegrityReport {
  const IntegrityReport({
    required this.passed,
    required this.sourceImmutableVerified,
    required this.pragmaIntegrityOk,
    required this.foreignKeyViolationCount,
    required this.targetSchemaVersion,
    required this.rowCountMatches,
    required this.rowCountMismatches,
    required this.idSetMismatches,
    required this.vectorBlobCount,
    required this.vectorBlobChecksumsMatched,
    required this.fts5VerificationOk,
    required this.conflicts,
  });

  final bool passed;
  final bool sourceImmutableVerified;
  final bool pragmaIntegrityOk;
  final int foreignKeyViolationCount;
  final int targetSchemaVersion;
  final Map<String, int> rowCountMatches;
  final Map<String, String> rowCountMismatches;
  final Map<String, String> idSetMismatches;
  final int vectorBlobCount;
  final bool vectorBlobChecksumsMatched;
  final bool fts5VerificationOk;
  final ConflictReport conflicts;

  Map<String, Object?> toJson() => {
        'passed': passed,
        'source_immutable_verified': sourceImmutableVerified,
        'pragma_integrity_ok': pragmaIntegrityOk,
        'foreign_key_violation_count': foreignKeyViolationCount,
        'target_schema_version': targetSchemaVersion,
        'row_count_matches': rowCountMatches,
        'row_count_mismatches': rowCountMismatches,
        'id_set_mismatches': idSetMismatches,
        'vector_blob_count': vectorBlobCount,
        'vector_blob_checksums_matched': vectorBlobChecksumsMatched,
        'fts5_verification_ok': fts5VerificationOk,
        'conflicts': conflicts.toJson(),
      };
}

final class MigrationSummary {
  const MigrationSummary({
    required this.inventory,
    required this.backup,
    required this.integrity,
    required this.targetPath,
    required this.elapsedMillis,
  });

  final InventoryReport inventory;
  final BackupManifest backup;
  final IntegrityReport integrity;
  final String targetPath;
  final int elapsedMillis;

  Map<String, Object?> toJson() => {
        'target_path': targetPath,
        'elapsed_ms': elapsedMillis,
        'inventory': inventory.toJson(),
        'backup': backup.toJson(),
        'integrity': integrity.toJson(),
      };
}

import 'dart:convert';
import 'dart:io';

import 'package:kas_core/kas_core.dart';

/// Advisory single-writer lockfile (`.kas_lock`) preventing concurrent writes between
/// legacy Python v3.0 and KAS NEXT Flutter/CLI on the same vault directory (Rule 02 §1.3).
final class VaultAdvisoryLock {
  VaultAdvisoryLock._(this.lockFile, this.owner);

  final File lockFile;
  final String owner;
  bool _released = false;

  static Result<VaultAdvisoryLock> acquire({
    required Directory vaultDataDir,
    required String owner,
  }) {
    if (!vaultDataDir.existsSync()) {
      vaultDataDir.createSync(recursive: true);
    }
    final file = File('${vaultDataDir.path}${Platform.pathSeparator}.kas_lock');
    try {
      file.createSync(exclusive: true);
      final payload = jsonEncode({
        'owner': owner,
        'pid': pid,
        'acquired_at_utc': DateTime.now().toUtc().toIso8601String(),
      });
      file.writeAsStringSync(payload, flush: true);
      return Ok(VaultAdvisoryLock._(file, owner));
    } on FileSystemException catch (e) {
      final holder = file.existsSync() ? file.readAsStringSync() : 'unknown';
      return Err(
        KasPermissionFailure(
          'Vault is currently locked by another writer ($holder)',
          code: 'VAULT_LOCKED',
          cause: e,
        ),
      );
    }
  }

  void release() {
    if (_released) return;
    _released = true;
    if (lockFile.existsSync()) {
      try {
        lockFile.deleteSync();
      } on FileSystemException {
        // Best-effort cleanup if removed externally.
      }
    }
  }
}

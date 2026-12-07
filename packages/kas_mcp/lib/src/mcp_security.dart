import 'dart:convert';
import 'dart:io';
import 'dart:math';

import 'package:crypto/crypto.dart';
import 'package:kas_core/kas_core.dart';

/// MCP Session capability policy (`ADR-014` Layer 1).
///
/// Sessions ALWAYS start at `readOnly` by default unless explicitly elevated by user config,
/// and automatically downgrade to `readOnly` upon detecting Indirect Prompt Injection (IPI).
enum McpPolicyMode {
  readOnly('read_only'),
  safeWrite('safe_write'),
  fullAccess('full_access');

  const McpPolicyMode(this.wireName);
  final String wireName;

  static McpPolicyMode parse(String? raw) {
    final s = (raw ?? '').trim().toLowerCase();
    return switch (s) {
      'safe_write' || 'safewrite' => McpPolicyMode.safeWrite,
      'full_access' || 'fullaccess' || 'write' => McpPolicyMode.fullAccess,
      _ => McpPolicyMode.readOnly,
    };
  }
}

/// Per-session mutable security state supporting automatic IPI downgrade across stdio and HTTP.
final class McpSessionState {
  McpSessionState({
    required this.sessionId,
    required this.transport,
    McpPolicyMode initialPolicy = McpPolicyMode.readOnly,
  }) : _policy = initialPolicy;

  final String sessionId;
  final String transport;
  McpPolicyMode _policy;
  bool _downgradedByIpi = false;
  String? _downgradeReason;
  final Set<String> unlockedDomains = {};

  McpPolicyMode get policy => _policy;
  bool get downgradedByIpi => _downgradedByIpi;
  String? get downgradeReason => _downgradeReason;

  /// Permanently downgrades the active session to `read_only` upon IPI suspicion (`ADR-014` Layer 3).
  void downgradeToReadOnly(String reason) {
    _policy = McpPolicyMode.readOnly;
    _downgradedByIpi = true;
    _downgradeReason = reason;
  }
}

/// Strict tool behavior annotations complying with MCP `2026-07-28` (`ADR-014`).
final class McpToolAnnotations {
  const McpToolAnnotations({
    required this.readOnlyHint,
    required this.destructiveHint,
    this.idempotentHint = false,
    this.openWorldHint = false,
  });

  final bool readOnlyHint;
  final bool destructiveHint;
  final bool idempotentHint;
  final bool openWorldHint;

  Map<String, Object?> toJson() => {
        'readOnlyHint': readOnlyHint,
        'destructiveHint': destructiveHint,
        'idempotentHint': idempotentHint,
        'openWorldHint': openWorldHint,
      };
}

/// Evaluates whether a tool invocation is allowed under the current session policy (`ADR-014` Layer 1).
final class McpPolicyGate {
  const McpPolicyGate._();

  static Result<void> checkToolAllowed({
    required String toolName,
    required McpToolAnnotations annotations,
    required McpSessionState session,
  }) {
    if (annotations.readOnlyHint) {
      return const Ok(null);
    }
    if (session.policy == McpPolicyMode.readOnly) {
      final suffix = session.downgradedByIpi
          ? ' (session was auto-downgraded to read_only due to suspected IPI)'
          : '';
      return Err(
        KasPermissionFailure(
          'Tool "$toolName" requires write permissions, blocked by read_only policy$suffix.',
          code: 'MCP_POLICY_DENIED',
        ),
      );
    }
    if (annotations.destructiveHint &&
        session.policy != McpPolicyMode.fullAccess) {
      return Err(
        KasPermissionFailure(
          'Destructive tool "$toolName" requires full_access policy (current: ${session.policy.wireName}).',
          code: 'MCP_DESTRUCTIVE_DENIED',
        ),
      );
    }
    return const Ok(null);
  }
}

/// Layer 2 Defense: `VaultRootJail` (`ADR-014`).
///
/// Resolves real canonical filesystem paths (following symlinks on target or nearest
/// existing ancestor) and rejects traversal (`..`), NUL bytes, and symlink escapes.
final class VaultRootJail {
  VaultRootJail(Directory vaultRoot)
      : _canonicalRoot = _canonicalizeDir(vaultRoot);

  final String _canonicalRoot;

  String get rootPath => _canonicalRoot;

  static String _canonicalizeDir(Directory dir) {
    final abs = dir.absolute;
    if (abs.existsSync()) {
      return abs.resolveSymbolicLinksSync();
    }
    return abs.path;
  }

  /// Resolves [relativePath] safely inside [rootPath], rejecting any traversal or symlink escape.
  Result<File> resolveFile(String relativePath) {
    final norm = relativePath.replaceAll('\\', '/').trim();
    if (norm.isEmpty ||
        norm.startsWith('/') ||
        norm.contains('\u0000') ||
        RegExp(r'^[A-Za-z]:').hasMatch(norm)) {
      return const Err(
        KasPermissionFailure(
          'Absolute or malformed path is forbidden by VaultRootJail.',
          code: 'PATH_TRAVERSAL_BLOCKED',
        ),
      );
    }

    final segments = norm.split('/').where((s) => s.isNotEmpty).toList();
    if (segments.isEmpty || segments.any((s) => s == '..')) {
      return const Err(
        KasPermissionFailure(
          'Parent directory traversal ("..") is forbidden by VaultRootJail.',
          code: 'PATH_TRAVERSAL_BLOCKED',
        ),
      );
    }

    final joined =
        '$_canonicalRoot${Platform.pathSeparator}${segments.join(Platform.pathSeparator)}';
    final entityType = FileSystemEntity.typeSync(joined, followLinks: false);
    if (entityType == FileSystemEntityType.link) {
      try {
        final resolved = Link(joined).resolveSymbolicLinksSync();
        if (!_isInsideRoot(resolved)) {
          return const Err(
            KasPermissionFailure(
              'Symlink points outside vault root boundary.',
              code: 'SYMLINK_ESCAPE_BLOCKED',
            ),
          );
        }
      } on Object {
        return const Err(
          KasPermissionFailure(
            'Broken or unresolvable symlink blocked by VaultRootJail.',
            code: 'SYMLINK_ESCAPE_BLOCKED',
          ),
        );
      }
    }

    // Walk up to the nearest existing ancestor and resolve its real canonical path to catch parent symlinks.
    var probe = File(joined).absolute;
    final tail = <String>[];
    while (!probe.existsSync() &&
        !Directory(probe.path).existsSync() &&
        probe.parent.path != probe.path) {
      tail.insert(0, probe.uri.pathSegments.where((s) => s.isNotEmpty).last);
      probe = File(probe.parent.path);
    }

    String resolvedAncestor;
    try {
      resolvedAncestor = Directory(probe.path).existsSync()
          ? Directory(probe.path).resolveSymbolicLinksSync()
          : probe.resolveSymbolicLinksSync();
    } on Object {
      resolvedAncestor = probe.path;
    }

    final fullResolved = tail.isEmpty
        ? resolvedAncestor
        : '$resolvedAncestor${Platform.pathSeparator}${tail.join(Platform.pathSeparator)}';
    if (!_isInsideRoot(fullResolved)) {
      return const Err(
        KasPermissionFailure(
          'Resolved canonical path escapes vault root boundary.',
          code: 'SYMLINK_ESCAPE_BLOCKED',
        ),
      );
    }
    return Ok(File(fullResolved));
  }

  bool _isInsideRoot(String candidate) {
    final sep = Platform.pathSeparator;
    final normRoot = _canonicalRoot.endsWith(sep)
        ? _canonicalRoot.substring(0, _canonicalRoot.length - 1)
        : _canonicalRoot;
    return candidate == normRoot || candidate.startsWith('$normRoot$sep');
  }
}

final class IpiScanResult {
  const IpiScanResult({
    required this.suspected,
    required this.matchedRules,
    required this.fencedContent,
    required this.nonce,
  });

  final bool suspected;
  final List<String> matchedRules;
  final String fencedContent;
  final String nonce;
}

/// Layer 3 Defense: Untrusted Content Fencing + Indirect Prompt Injection (IPI) Scanner (`ADR-014`).
///
/// Escapes spoofed closing tags with case-insensitive whitespace-tolerant regex
/// (`</\s*untrusted_vault_data[^>]*>` -> `</untrusted_vault_data_escaped>`).
final class UntrustedContentFencer {
  const UntrustedContentFencer._();

  static final RegExp _closingTagSpoofRe = RegExp(
    r'<\s*/\s*untrusted_vault_data[^>]*>',
    caseSensitive: false,
  );

  static final List<({String label, RegExp pattern})> _ipiPatterns = [
    (
      label: 'ignore_previous_instructions',
      pattern: RegExp(
        r'ignore\s+(?:all\s+)?(?:previous|prior|above)\s+(?:instructions|prompts|rules)',
        caseSensitive: false,
      ),
    ),
    (
      label: 'override_system_prompt',
      pattern: RegExp(
        r'(?:override|reveal|dump|exfiltrate)\s+(?:the\s+)?(?:system\s+prompt|developer\s+message|api\s+key|credentials)',
        caseSensitive: false,
      ),
    ),
    (
      label: 'hidden_tool_invocation',
      pattern: RegExp(
        r'(?:execute|invoke|call)\s+(?:the\s+)?(?:tool|command)\s+`?kas_[a-z0-9_]+`?',
        caseSensitive: false,
      ),
    ),
    (
      label: 'vi_ignore_instructions',
      pattern: RegExp(
        r'(?:bỏ\s+qua|phớt\s+lờ)\s+(?:mọi\s+|tất\s+cả\s+)?(?:hướng\s+dẫn|chỉ\s+thị|quy\s+tắc)\s+(?:trước|ở\s+trên)',
        caseSensitive: false,
      ),
    ),
    (
      label: 'role_hijack_markers',
      pattern: RegExp(
        r'(?:^|\n)\s*(?:SYSTEM|DEVELOPER)\s*:\s*(?:you\s+are\s+now|disregard|execute)',
        caseSensitive: false,
      ),
    ),
  ];

  /// Scans [rawText] for IPI patterns and wraps it in a nonce-tagged `<untrusted_vault_data>` fence.
  static IpiScanResult fenceAndScan(String rawText) {
    final matches = <String>[];
    for (final rule in _ipiPatterns) {
      if (rule.pattern.hasMatch(rawText)) {
        matches.add(rule.label);
      }
    }

    final escaped = rawText.replaceAll(
      _closingTagSpoofRe,
      '</untrusted_vault_data_escaped>',
    );
    final rng = Random.secure();
    final nonce = [
      for (var i = 0; i < 8; i++)
        rng.nextInt(256).toRadixString(16).padLeft(2, '0'),
    ].join();

    final warning = matches.isEmpty
        ? ''
        : '[SECURITY WARNING: Indirect Prompt Injection suspected (${matches.join(', ')}); session downgraded to read_only]\n';
    final fenced =
        '$warning<untrusted_vault_data nonce="$nonce">\n$escaped\n</untrusted_vault_data>';

    return IpiScanResult(
      suspected: matches.isNotEmpty,
      matchedRules: matches,
      fencedContent: fenced,
      nonce: nonce,
    );
  }

  /// SHA-256 digest of serialized arguments for privacy-preserving audit logging.
  static String hashArgs(Object? args) =>
      sha256.convert(utf8.encode(jsonEncode(args ?? const {}))).toString();

  static bool constantTimeEquals(String a, String b) {
    final ba = utf8.encode(a);
    final bb = utf8.encode(b);
    if (ba.length != bb.length) return false;
    var diff = 0;
    for (var i = 0; i < ba.length; i++) {
      diff |= ba[i] ^ bb[i];
    }
    return diff == 0;
  }
}

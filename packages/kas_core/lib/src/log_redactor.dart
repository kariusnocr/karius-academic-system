/// Mandatory secret redaction engine for structured logging (`AGENTS.md` §5).
///
/// Redacts:
/// - Bearer / Basic authorization headers
/// - URL embedded credentials (`scheme://user:pass@host`)
/// - API keys (`sk-`, `AIza`, `ghp_`, `github_pat_`, `AKIA`)
/// - `x-goog-api-key` headers and `?key=` / `&key=` query parameters
/// - Session cookies (`kas_session`, `kas_lan_device`) and pairing PINs (`pin=`)
final class KasLogRedactor {
  const KasLogRedactor._();

  static const String _redacted = '[REDACTED]';

  static final List<({RegExp pattern, String Function(Match) replace})> _rules =
      [
    (
      pattern: RegExp(r'(Authorization\s*:\s*)(Bearer|Basic)\s+[^\s,;]+',
          caseSensitive: false),
      replace: (m) => '${m.group(1)}${m.group(2)} $_redacted',
    ),
    (
      pattern: RegExp(r'\b(Bearer|Basic)\s+[A-Za-z0-9._\-+/=]{8,}',
          caseSensitive: false),
      replace: (m) => '${m.group(1)} $_redacted',
    ),
    (
      pattern:
          RegExp(r'(https?://)([^/\s:@]+):([^/\s@]+)@', caseSensitive: false),
      replace: (m) => '${m.group(1)}$_redacted:$_redacted@',
    ),
    (
      pattern:
          RegExp(r'(x-goog-api-key\s*[:=]\s*)[^\s,;]+', caseSensitive: false),
      replace: (m) => '${m.group(1)}$_redacted',
    ),
    (
      pattern: RegExp(r'([?&](?:key|api_key|token|pin)=)[^&\s]+',
          caseSensitive: false),
      replace: (m) => '${m.group(1)}$_redacted',
    ),
    (
      pattern: RegExp(r'((?:kas_session|kas_lan_device)\s*=\s*)[^;\s]+',
          caseSensitive: false),
      replace: (m) => '${m.group(1)}$_redacted',
    ),
    (
      pattern: RegExp(
          r'\b(?:sk-[A-Za-z0-9_\-]{12,}|AIza[0-9A-Za-z_\-]{20,}|ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|AKIA[0-9A-Z]{16})\b'),
      replace: (_) => _redacted,
    ),
  ];

  /// Returns [input] with all known credential/token/cookie patterns masked.
  static String redact(String input) {
    var out = input;
    for (final rule in _rules) {
      out = out.replaceAllMapped(rule.pattern, rule.replace);
    }
    return out;
  }
}

enum KasLogLevel { debug, info, warn, error }

final class KasLogEntry {
  const KasLogEntry({
    required this.timestamp,
    required this.level,
    required this.scope,
    required this.message,
    this.fields = const {},
  });

  final DateTime timestamp;
  final KasLogLevel level;
  final String scope;
  final String message;
  final Map<String, String> fields;

  String formatLine() {
    final redactedMsg = KasLogRedactor.redact(message);
    final fieldPart = fields.isEmpty
        ? ''
        : ' ${fields.entries.map((e) => '${e.key}=${KasLogRedactor.redact(e.value)}').join(' ')}';
    return '[${timestamp.toUtc().toIso8601String()}] ${level.name.toUpperCase()} [$scope] $redactedMsg$fieldPart';
  }
}

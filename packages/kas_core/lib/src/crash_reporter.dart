import 'dart:collection';

import 'build_info.dart';
import 'log_redactor.dart';

/// Privacy-controlled local crash & error reporter (`M10`, `ADR-004`).
///
/// Guarantees:
/// - **Zero automatic telemetry:** `externalUploadOptIn` defaults to `false`; crash events stay
///   strictly in a bounded local ring buffer unless the user explicitly exports or opts in.
/// - **Mandatory scrubbing:** Strips credentials/API keys via [KasLogRedactor] AND anonymizes
///   local OS user home directory paths (`C:\Users\<user>`, `/home/<user>`, `/Users/<user>`).
final class KasCrashReport {
  const KasCrashReport({
    required this.timestampUtc,
    required this.scope,
    required this.errorType,
    required this.redactedMessage,
    required this.redactedStackTrace,
    required this.appVersion,
  });

  final DateTime timestampUtc;
  final String scope;
  final String errorType;
  final String redactedMessage;
  final String redactedStackTrace;
  final String appVersion;

  Map<String, Object?> toJson() => {
        'timestamp_utc': timestampUtc.toUtc().toIso8601String(),
        'app_version': appVersion,
        'scope': scope,
        'error_type': errorType,
        'message': redactedMessage,
        'stack_trace': redactedStackTrace,
      };
}

final class KasPrivacyCrashReporter {
  KasPrivacyCrashReporter({
    this.maxBufferedReports = 50,
    this.externalUploadOptIn = false,
  });

  final int maxBufferedReports;
  bool externalUploadOptIn;
  final ListQueue<KasCrashReport> _buffer = ListQueue<KasCrashReport>();

  static final RegExp _winHomeRe = RegExp(
    r'[A-Za-z]:\\Users\\[^\\\s/]+',
    caseSensitive: false,
  );
  static final RegExp _unixHomeRe = RegExp(r'/(?:home|Users)/[^/\s\\]+');

  List<KasCrashReport> get recentReports => List.unmodifiable(_buffer);

  /// Scrubs both secrets (`KasLogRedactor`) and local machine username paths.
  static String scrubForPrivacy(String raw) {
    var out = KasLogRedactor.redact(raw);
    out = out.replaceAll(_winHomeRe, r'C:\Users\<USER>');
    out = out.replaceAll(_unixHomeRe, '/home/<USER>');
    return out;
  }

  /// Captures an error locally in the bounded ring buffer (never emits network traffic).
  KasCrashReport capture({
    required String scope,
    required Object error,
    StackTrace? stackTrace,
    DateTime? nowUtc,
  }) {
    final report = KasCrashReport(
      timestampUtc: (nowUtc ?? DateTime.now()).toUtc(),
      scope: scope,
      errorType: error.runtimeType.toString(),
      redactedMessage: scrubForPrivacy('$error'),
      redactedStackTrace: scrubForPrivacy('${stackTrace ?? ''}'),
      appVersion: KasBuildInfo.appVersion,
    );
    while (_buffer.length >= maxBufferedReports) {
      _buffer.removeFirst();
    }
    _buffer.addLast(report);
    return report;
  }

  /// Exports a sanitized diagnostic bundle only upon explicit user action.
  Map<String, Object?> exportSanitizedBundle() => {
        'app_version': KasBuildInfo.appVersion,
        'external_upload_opt_in': externalUploadOptIn,
        'report_count': _buffer.length,
        'reports': [for (final r in _buffer) r.toJson()],
      };

  void clear() => _buffer.clear();
}

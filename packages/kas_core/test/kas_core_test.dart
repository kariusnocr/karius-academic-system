import 'package:kas_core/kas_core.dart';
import 'package:test/test.dart';

void main() {
  group('KasLogRedactor', () {
    test(
        'redacts Bearer/Basic auth, URL credentials, API keys, cookies and PINs',
        () {
      const raw = 'Authorization: Bearer secret_jwt_token_12345 '
          'url=https://alice:hunter2@dav.example.com/vault?key=AIzaSyDummyKeyValue1234567890&pin=482910 '
          'x-goog-api-key: AIzaSyAnotherSecretValue123456 '
          'Cookie: kas_session=sess_abc999; kas_lan_device=dev_xyz '
          'openai=sk-proj-1234567890abcdef gh=ghp_1234567890123456789012 aws=AKIAIOSFODNN7EXAMPLE';

      final safe = KasLogRedactor.redact(raw);

      expect(safe, isNot(contains('secret_jwt_token_12345')));
      expect(safe, isNot(contains('hunter2')));
      expect(safe, isNot(contains('AIzaSy')));
      expect(safe, isNot(contains('482910')));
      expect(safe, isNot(contains('sess_abc999')));
      expect(safe, isNot(contains('dev_xyz')));
      expect(safe, isNot(contains('sk-proj-1234567890abcdef')));
      expect(safe, isNot(contains('ghp_1234567890123456789012')));
      expect(safe, isNot(contains('AKIAIOSFODNN7EXAMPLE')));
      expect(safe, contains('[REDACTED]'));
    });

    test('formats structured log entries with redacted fields', () {
      final entry = KasLogEntry(
        timestamp: DateTime.utc(2026, 12, 7, 12, 0, 0),
        level: KasLogLevel.warn,
        scope: 'sync',
        message: 'Pairing request https://host/?pin=999111',
        fields: {'header': 'x-goog-api-key: AIzaSy12345678901234567890'},
      );
      final line = entry.formatLine();
      expect(line, contains('WARN [sync]'));
      expect(line, isNot(contains('999111')));
      expect(line, isNot(contains('AIzaSy')));
    });
  });

  group('Result & KasFailure', () {
    test('fold dispatches Ok and Err cleanly', () {
      const Result<int> ok = Ok(42);
      const Result<int> err = Err(KasValidationFailure('bad input'));

      expect(ok.isOk, isTrue);
      expect(ok.valueOrNull, 42);
      expect(ok.fold(onOk: (v) => v * 2, onErr: (_) => -1), 84);

      expect(err.isErr, isTrue);
      expect(err.failureOrNull?.code, 'VALIDATION_ERROR');
      expect(err.fold(onOk: (_) => 'ok', onErr: (f) => f.code),
          'VALIDATION_ERROR');
    });
  });

  group('KasPrivacyCrashReporter (M10)', () {
    test('defaults to zero telemetry and scrubs secrets + OS home paths', () {
      final reporter = KasPrivacyCrashReporter(maxBufferedReports: 2);
      expect(reporter.externalUploadOptIn, isFalse);

      final report = reporter.capture(
        scope: 'sync',
        error: Exception(
          r'Failed reading C:\Users\minh\vault with key sk-proj-1234567890abcdef and /home/alice/kas.db',
        ),
      );
      expect(report.redactedMessage, isNot(contains('minh')));
      expect(report.redactedMessage, isNot(contains('alice')));
      expect(report.redactedMessage, isNot(contains('sk-proj-')));
      expect(report.redactedMessage, contains(r'C:\Users\<USER>'));
      expect(report.redactedMessage, contains('/home/<USER>'));
      expect(report.redactedMessage, contains('[REDACTED]'));

      final bundle = reporter.exportSanitizedBundle();
      expect(bundle['external_upload_opt_in'], isFalse);
      expect(bundle['report_count'], 1);
    });
  });
}

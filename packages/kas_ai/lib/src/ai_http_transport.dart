import 'dart:convert';
import 'dart:io';

import 'package:kas_core/kas_core.dart';

/// Raw HTTP response returned by [AiHttpTransport].
final class AiHttpResponse {
  const AiHttpResponse({
    required this.statusCode,
    required this.body,
  });

  final int statusCode;
  final String body;
}

/// Injectable HTTP transport enabling deterministic offline testing of all AI providers.
abstract interface class AiHttpTransport {
  Future<Result<AiHttpResponse>> postJson({
    required Uri uri,
    required Map<String, String> headers,
    required Map<String, Object?> body,
    Duration timeout = const Duration(seconds: 30),
  });
}

/// Production `dart:io` HTTP transport with automatic secret redaction on all failures.
final class DartIoAiHttpTransport implements AiHttpTransport {
  const DartIoAiHttpTransport();

  @override
  Future<Result<AiHttpResponse>> postJson({
    required Uri uri,
    required Map<String, String> headers,
    required Map<String, Object?> body,
    Duration timeout = const Duration(seconds: 30),
  }) async {
    final client = HttpClient()..connectionTimeout = timeout;
    try {
      final req = await client.postUrl(uri).timeout(timeout);
      req.headers.contentType = ContentType.json;
      headers.forEach((k, v) => req.headers.set(k, v));
      req.add(utf8.encode(jsonEncode(body)));

      final resp = await req.close().timeout(timeout);
      final respBody =
          await resp.transform(utf8.decoder).join().timeout(timeout);
      if (resp.statusCode < 200 || resp.statusCode >= 300) {
        final safeSnippet = KasLogRedactor.redact(
          respBody.length > 400 ? respBody.substring(0, 400) : respBody,
        );
        return Err(
          KasStorageFailure(
            'AI HTTP ${resp.statusCode} from ${uri.host}: $safeSnippet',
            code: 'AI_HTTP_${resp.statusCode}',
          ),
        );
      }
      return Ok(AiHttpResponse(statusCode: resp.statusCode, body: respBody));
    } on Object catch (e) {
      return Err(
        KasStorageFailure(
          KasLogRedactor.redact('AI transport error (${uri.host}): $e'),
          code: 'AI_TRANSPORT_ERROR',
        ),
      );
    } finally {
      client.close(force: true);
    }
  }
}

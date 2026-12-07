import 'dart:convert';

import 'package:kas_ai/kas_ai.dart';
import 'package:kas_core/kas_core.dart';
import 'package:test/test.dart';

final class _RecordingTransport implements AiHttpTransport {
  Uri? lastUri;
  Map<String, String> lastHeaders = const {};
  Map<String, Object?> lastBody = const {};
  String responseBody = '{}';
  int callCount = 0;

  @override
  Future<Result<AiHttpResponse>> postJson({
    required Uri uri,
    required Map<String, String> headers,
    required Map<String, Object?> body,
    Duration timeout = const Duration(seconds: 30),
  }) async {
    callCount++;
    lastUri = uri;
    lastHeaders = Map.of(headers);
    lastBody = Map.of(body);
    return Ok(AiHttpResponse(statusCode: 200, body: responseBody));
  }
}

void main() {
  group('kas_ai — Egress Guard & Providers (M7)', () {
    test('CanonicalEmbeddingModelId unifies openai_compat and openai prefixes',
        () {
      expect(
        CanonicalEmbeddingModelId.format(
            'openai_compat', 'text-embedding-3-small'),
        equals('openai:text-embedding-3-small'),
      );
      expect(
        CanonicalEmbeddingModelId.format('openai', 'text-embedding-3-small'),
        equals('openai:text-embedding-3-small'),
      );
      expect(
        CanonicalEmbeddingModelId.format(
            'openai', 'openai_compat:text-embedding-3-small'),
        equals('openai:text-embedding-3-small'),
      );
      expect(
        CanonicalEmbeddingModelId.format('local_tfidf', ''),
        equals('local_vi_nfc:256'),
      );
    });

    test(
        'AiEgressGuard blocks external endpoints when strictOffline is active (ADR-004)',
        () async {
      final transport = _RecordingTransport();
      final service = KasAiProviderService(
        egressPolicy: AiEgressPolicy.strictOffline,
        transport: transport,
      );

      final res = await service.embedTexts(
        config: const AiProviderConfig(
          kind: AiProviderKind.openaiCompat,
          apiKey: 'sk-testsecretkey123456',
        ),
        texts: const ['Định lý kẹp'],
      );
      expect(res.isErr, isTrue);
      expect(res.failureOrNull!.code, equals('EGRESS_CONSENT_REQUIRED'));
      expect(transport.callCount, equals(0));
    });

    test('Ollama localhost is permitted under strictOffline policy', () async {
      final transport = _RecordingTransport()
        ..responseBody = jsonEncode({
          'embeddings': [
            [3.0, 4.0],
          ],
        });
      final service = KasAiProviderService(
        egressPolicy: AiEgressPolicy.strictOffline,
        transport: transport,
      );

      final res = await service.embedTexts(
        config: const AiProviderConfig(kind: AiProviderKind.ollama),
        texts: const ['Giải tích 1'],
      );
      expect(res.isOk, isTrue);
      expect(transport.callCount, equals(1));
      final vec = res.valueOrNull!.vectors.first;
      expect(vec[0], closeTo(0.6, 1e-5));
      expect(vec[1], closeTo(0.8, 1e-5));
    });

    test(
        'Gemini sends API key strictly in x-goog-api-key header, NEVER in URL query (R-02)',
        () async {
      final transport = _RecordingTransport()
        ..responseBody = jsonEncode({
          'embedding': {
            'values': [0.0, 5.0],
          },
        });
      final service = KasAiProviderService(
        egressPolicy: const AiEgressPolicy(allowExternalEgress: true),
        transport: transport,
      );

      final res = await service.embedTexts(
        config: const AiProviderConfig(
          kind: AiProviderKind.gemini,
          apiKey: 'AIzaSyFakeSecretKeyValue1234567890',
        ),
        texts: const ['Tích phân bội'],
      );
      expect(res.isOk, isTrue);
      expect(transport.lastUri!.query, isEmpty);
      expect(
        transport.lastHeaders['x-goog-api-key'],
        equals('AIzaSyFakeSecretKeyValue1234567890'),
      );
      expect(res.valueOrNull!.modelId, equals('gemini:text-embedding-004'));
    });

    test(
        'AiEgressGuard rejects URLs containing ?key= or non-HTTPS external endpoints',
        () {
      const guard = AiEgressGuard(AiEgressPolicy(allowExternalEgress: true));
      final qKey = guard.checkEndpoint(
        Uri.parse(
            'https://generativelanguage.googleapis.com/v1beta/models/x?key=AIza123'),
      );
      expect(qKey.isErr, isTrue);
      expect(qKey.failureOrNull!.code, equals('FORBIDDEN_QUERY_CREDENTIAL'));

      final httpExt = guard.checkEndpoint(
        Uri.parse('http://api.openai.com/v1/embeddings'),
      );
      expect(httpExt.isErr, isTrue);
      expect(httpExt.failureOrNull!.code, equals('INSECURE_EXTERNAL_URL'));
    });
  });
}

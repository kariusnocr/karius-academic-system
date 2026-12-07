import 'dart:convert';
import 'dart:math' as math;
import 'dart:typed_data';

import 'package:kas_core/kas_core.dart';
import 'package:kas_domain/kas_domain.dart';
import 'package:kas_ffi/kas_ffi.dart';

import 'ai_http_transport.dart';
import 'egress_guard.dart';

/// Canonical embedding model identifier normalizer (`ADR-012`).
///
/// Eliminates the legacy v3.0 `openai_compat:` vs `openai:` prefix mismatch bug
/// (`ai/rag.py:231`) that triggered unnecessary full-vault re-embedding.
final class CanonicalEmbeddingModelId {
  const CanonicalEmbeddingModelId._();

  static String normalizeProvider(String provider) {
    final p = provider.trim().toLowerCase();
    if (p.isEmpty ||
        p == 'local' ||
        p == 'local_tfidf' ||
        p == 'local_vi_nfc') {
      return 'local_vi_nfc';
    }
    if (p == 'openai_compat' || p == 'openai-compatible' || p == 'openai') {
      return 'openai';
    }
    if (p == 'ollama') return 'ollama';
    if (p == 'gemini' || p == 'google' || p == 'google_gemini') return 'gemini';
    return p;
  }

  /// Produces a stable `<provider>:<model>` key (e.g. `local_vi_nfc:256`, `openai:text-embedding-3-small`).
  static String format(String provider, String model, {int localDim = 256}) {
    final normProv = normalizeProvider(provider);
    final trimmedModel = model.trim();
    if (normProv == 'local_vi_nfc') {
      if (trimmedModel.startsWith('local_vi_nfc:')) return trimmedModel;
      return 'local_vi_nfc:$localDim';
    }
    // Strip redundant provider prefix if already present (e.g. "openai_compat:foo" -> "openai:foo").
    final colonIdx = trimmedModel.indexOf(':');
    if (colonIdx > 0) {
      final prefix = normalizeProvider(trimmedModel.substring(0, colonIdx));
      final rest = trimmedModel.substring(colonIdx + 1).trim();
      if (prefix == normProv && rest.isNotEmpty) {
        return '$normProv:$rest';
      }
    }
    return '$normProv:$trimmedModel';
  }
}

enum AiProviderKind {
  localOffline,
  ollama,
  openaiCompat,
  gemini,
}

final class AiProviderConfig {
  const AiProviderConfig({
    required this.kind,
    this.model = '',
    this.baseUrl = '',
    this.apiKey = '',
    this.localDim = 256,
    this.timeout = const Duration(seconds: 30),
  });

  final AiProviderKind kind;
  final String model;
  final String baseUrl;
  final String apiKey;
  final int localDim;
  final Duration timeout;

  String get effectiveBaseUrl {
    final custom = baseUrl.trim().replaceAll(RegExp(r'/+$'), '');
    if (custom.isNotEmpty) return custom;
    return switch (kind) {
      AiProviderKind.localOffline => '',
      AiProviderKind.ollama => 'http://127.0.0.1:11434',
      AiProviderKind.openaiCompat => 'https://api.openai.com/v1',
      AiProviderKind.gemini =>
        'https://generativelanguage.googleapis.com/v1beta',
    };
  }

  String get effectiveEmbedModel {
    final m = model.trim();
    if (m.isNotEmpty) return m;
    return switch (kind) {
      AiProviderKind.localOffline => 'local_vi_nfc:$localDim',
      AiProviderKind.ollama => 'bge-m3',
      AiProviderKind.openaiCompat => 'text-embedding-3-small',
      AiProviderKind.gemini => 'text-embedding-004',
    };
  }

  String get effectiveChatModel {
    final m = model.trim();
    if (m.isNotEmpty) return m;
    return switch (kind) {
      AiProviderKind.localOffline => 'local-extractive',
      AiProviderKind.ollama => 'qwen2.5:7b',
      AiProviderKind.openaiCompat => 'gpt-4o-mini',
      AiProviderKind.gemini => 'gemini-2.5-flash',
    };
  }

  String get canonicalEmbedModelId {
    final providerName = switch (kind) {
      AiProviderKind.localOffline => 'local_vi_nfc',
      AiProviderKind.ollama => 'ollama',
      AiProviderKind.openaiCompat => 'openai_compat',
      AiProviderKind.gemini => 'gemini',
    };
    return CanonicalEmbeddingModelId.format(
      providerName,
      effectiveEmbedModel,
      localDim: localDim,
    );
  }
}

final class AiChatMessage {
  const AiChatMessage({
    required this.role,
    required this.content,
  });

  final String role; // 'system' | 'user' | 'assistant'
  final String content;
}

final class AiChatResponse {
  const AiChatResponse({
    required this.modelId,
    required this.content,
  });

  final String modelId;
  final String content;
}

/// Unified local-first AI embedding & chat provider facade (`M7`).
final class KasAiProviderService {
  KasAiProviderService({
    AiEgressPolicy egressPolicy = AiEgressPolicy.strictOffline,
    AiHttpTransport? transport,
    VectorEnginePort? vectorEngine,
  })  : _guard = AiEgressGuard(egressPolicy),
        _transport = transport ?? const DartIoAiHttpTransport(),
        _vectorEngine = vectorEngine ?? KasVectorEngineFactory.create();

  final AiEgressGuard _guard;
  final AiHttpTransport _transport;
  final VectorEnginePort _vectorEngine;

  /// Embeds [texts] into L2-normalized `Float32List` vectors using [config].
  Future<Result<VectorEmbedBatch>> embedTexts({
    required AiProviderConfig config,
    required List<String> texts,
  }) async {
    if (texts.isEmpty) {
      return Ok(
        VectorEmbedBatch(
          modelId: config.canonicalEmbedModelId,
          dim: config.localDim,
          vectors: const [],
        ),
      );
    }

    switch (config.kind) {
      case AiProviderKind.localOffline:
        return _vectorEngine.embedLocalViNfc(
          texts: texts,
          dim: config.localDim,
        );

      case AiProviderKind.ollama:
        final uri = Uri.parse('${config.effectiveBaseUrl}/api/embed');
        final checked = _guard.checkEndpoint(uri);
        if (checked.isErr) return Err(checked.failureOrNull!);

        final resp = await _transport.postJson(
          uri: checked.valueOrNull!,
          headers: const {},
          body: {'model': config.effectiveEmbedModel, 'input': texts},
          timeout: config.timeout,
        );
        if (resp.isErr) return Err(resp.failureOrNull!);
        return _parseOllamaEmbed(
          resp.valueOrNull!.body,
          config.canonicalEmbedModelId,
          texts.length,
        );

      case AiProviderKind.openaiCompat:
        final uri = Uri.parse('${config.effectiveBaseUrl}/embeddings');
        final checked = _guard.checkEndpoint(uri);
        if (checked.isErr) return Err(checked.failureOrNull!);

        final headers = <String, String>{
          if (config.apiKey.trim().isNotEmpty)
            'Authorization': 'Bearer ${config.apiKey.trim()}',
        };
        final resp = await _transport.postJson(
          uri: checked.valueOrNull!,
          headers: headers,
          body: {'model': config.effectiveEmbedModel, 'input': texts},
          timeout: config.timeout,
        );
        if (resp.isErr) return Err(resp.failureOrNull!);
        return _parseOpenAiEmbed(
          resp.valueOrNull!.body,
          config.canonicalEmbedModelId,
          texts.length,
        );

      case AiProviderKind.gemini:
        if (config.apiKey.trim().isEmpty) {
          return const Err(
            KasValidationFailure(
              'Missing API key for Google Gemini embeddings.',
              code: 'MISSING_API_KEY',
            ),
          );
        }
        final uri = Uri.parse(
          '${config.effectiveBaseUrl}/models/${config.effectiveEmbedModel}:embedContent',
        );
        final checked = _guard.checkEndpoint(uri);
        if (checked.isErr) return Err(checked.failureOrNull!);

        // Security invariant (R-02): pass Gemini API key strictly in x-goog-api-key header.
        final headers = <String, String>{
          'x-goog-api-key': config.apiKey.trim(),
        };
        final vectors = <Float32List>[];
        for (final text in texts) {
          final resp = await _transport.postJson(
            uri: checked.valueOrNull!,
            headers: headers,
            body: {
              'content': {
                'parts': [
                  {'text': text},
                ],
              },
            },
            timeout: config.timeout,
          );
          if (resp.isErr) return Err(resp.failureOrNull!);
          final parsed = _parseGeminiEmbedSingle(resp.valueOrNull!.body);
          if (parsed.isErr) return Err(parsed.failureOrNull!);
          vectors.add(parsed.valueOrNull!);
        }
        final dim = vectors.isEmpty ? 0 : vectors.first.length;
        return Ok(
          VectorEmbedBatch(
            modelId: config.canonicalEmbedModelId,
            dim: dim,
            vectors: vectors,
          ),
        );
    }
  }

  /// Sends a chat completion request using [config], respecting [AiEgressGuard].
  Future<Result<AiChatResponse>> completeChat({
    required AiProviderConfig config,
    required List<AiChatMessage> messages,
    double temperature = 0.2,
  }) async {
    switch (config.kind) {
      case AiProviderKind.localOffline:
        final lastUser = messages.lastWhere(
          (m) => m.role == 'user',
          orElse: () => const AiChatMessage(role: 'user', content: ''),
        );
        return Ok(
          AiChatResponse(
            modelId: 'local:extractive',
            content:
                'Chế độ ngoại tuyến (local-first): đã nhận truy vấn "${lastUser.content}". Bật Ollama cục bộ hoặc cấp quyền egress cho AI đám mây để sinh câu trả lời.',
          ),
        );

      case AiProviderKind.ollama:
        final uri = Uri.parse('${config.effectiveBaseUrl}/api/chat');
        final checked = _guard.checkEndpoint(uri);
        if (checked.isErr) return Err(checked.failureOrNull!);

        final resp = await _transport.postJson(
          uri: checked.valueOrNull!,
          headers: const {},
          body: {
            'model': config.effectiveChatModel,
            'stream': false,
            'options': {'temperature': temperature},
            'messages': [
              for (final m in messages) {'role': m.role, 'content': m.content},
            ],
          },
          timeout: config.timeout,
        );
        if (resp.isErr) return Err(resp.failureOrNull!);
        final map = jsonDecode(resp.valueOrNull!.body) as Map<String, dynamic>;
        final msg = (map['message'] as Map<String, dynamic>?) ?? const {};
        return Ok(
          AiChatResponse(
            modelId: 'ollama:${config.effectiveChatModel}',
            content: (msg['content'] as String?) ?? '',
          ),
        );

      case AiProviderKind.openaiCompat:
        final uri = Uri.parse('${config.effectiveBaseUrl}/chat/completions');
        final checked = _guard.checkEndpoint(uri);
        if (checked.isErr) return Err(checked.failureOrNull!);

        final headers = <String, String>{
          if (config.apiKey.trim().isNotEmpty)
            'Authorization': 'Bearer ${config.apiKey.trim()}',
        };
        final resp = await _transport.postJson(
          uri: checked.valueOrNull!,
          headers: headers,
          body: {
            'model': config.effectiveChatModel,
            'temperature': temperature,
            'messages': [
              for (final m in messages) {'role': m.role, 'content': m.content},
            ],
          },
          timeout: config.timeout,
        );
        if (resp.isErr) return Err(resp.failureOrNull!);
        final map = jsonDecode(resp.valueOrNull!.body) as Map<String, dynamic>;
        final choices = (map['choices'] as List<dynamic>?) ?? const [];
        final first = choices.isEmpty
            ? const <String, dynamic>{}
            : (choices.first as Map<String, dynamic>);
        final msg = (first['message'] as Map<String, dynamic>?) ?? const {};
        return Ok(
          AiChatResponse(
            modelId: 'openai:${config.effectiveChatModel}',
            content: (msg['content'] as String?) ?? '',
          ),
        );

      case AiProviderKind.gemini:
        if (config.apiKey.trim().isEmpty) {
          return const Err(
            KasValidationFailure(
              'Missing API key for Google Gemini chat.',
              code: 'MISSING_API_KEY',
            ),
          );
        }
        final uri = Uri.parse(
          '${config.effectiveBaseUrl}/models/${config.effectiveChatModel}:generateContent',
        );
        final checked = _guard.checkEndpoint(uri);
        if (checked.isErr) return Err(checked.failureOrNull!);

        final headers = <String, String>{
          'x-goog-api-key': config.apiKey.trim(),
        };
        final systemParts = <Map<String, Object?>>[];
        final contents = <Map<String, Object?>>[];
        for (final m in messages) {
          if (m.role == 'system') {
            systemParts.add({'text': m.content});
          } else {
            contents.add({
              'role': m.role == 'assistant' ? 'model' : 'user',
              'parts': [
                {'text': m.content},
              ],
            });
          }
        }
        final body = <String, Object?>{
          'contents': contents,
          'generationConfig': {'temperature': temperature},
          if (systemParts.isNotEmpty)
            'systemInstruction': {'parts': systemParts},
        };
        final resp = await _transport.postJson(
          uri: checked.valueOrNull!,
          headers: headers,
          body: body,
          timeout: config.timeout,
        );
        if (resp.isErr) return Err(resp.failureOrNull!);
        final map = jsonDecode(resp.valueOrNull!.body) as Map<String, dynamic>;
        final candidates = (map['candidates'] as List<dynamic>?) ?? const [];
        final first = candidates.isEmpty
            ? const <String, dynamic>{}
            : (candidates.first as Map<String, dynamic>);
        final content = (first['content'] as Map<String, dynamic>?) ?? const {};
        final parts = (content['parts'] as List<dynamic>?) ?? const [];
        final text = parts
            .map((p) => ((p as Map<String, dynamic>)['text'] as String?) ?? '')
            .join();
        return Ok(
          AiChatResponse(
            modelId: 'gemini:${config.effectiveChatModel}',
            content: text,
          ),
        );
    }
  }

  static Result<VectorEmbedBatch> _parseOllamaEmbed(
    String rawBody,
    String modelId,
    int expectedCount,
  ) {
    try {
      final map = jsonDecode(rawBody) as Map<String, dynamic>;
      final embs = map['embeddings'] as List<dynamic>?;
      if (embs == null || embs.length != expectedCount) {
        return const Err(
          KasStorageFailure(
            'Ollama embedding response count mismatch.',
            code: 'EMBED_COUNT_MISMATCH',
          ),
        );
      }
      final vectors = [
        for (final row in embs)
          _l2Normalize([
            for (final v in (row as List<dynamic>)) (v as num).toDouble(),
          ]),
      ];
      return Ok(
        VectorEmbedBatch(
          modelId: modelId,
          dim: vectors.isEmpty ? 0 : vectors.first.length,
          vectors: vectors,
        ),
      );
    } on Object catch (e) {
      return Err(
        KasStorageFailure(
          KasLogRedactor.redact('Failed to parse Ollama embedding: $e'),
          code: 'EMBED_PARSE_ERROR',
        ),
      );
    }
  }

  static Result<VectorEmbedBatch> _parseOpenAiEmbed(
    String rawBody,
    String modelId,
    int expectedCount,
  ) {
    try {
      final map = jsonDecode(rawBody) as Map<String, dynamic>;
      final data = List<Map<String, dynamic>>.from(
        (map['data'] as List<dynamic>? ?? const [])
            .map((e) => e as Map<String, dynamic>),
      )..sort(
          (a, b) =>
              ((a['index'] as num?) ?? 0).compareTo((b['index'] as num?) ?? 0),
        );
      if (data.length != expectedCount) {
        return const Err(
          KasStorageFailure(
            'OpenAI embedding response count mismatch.',
            code: 'EMBED_COUNT_MISMATCH',
          ),
        );
      }
      final vectors = [
        for (final item in data)
          _l2Normalize([
            for (final v in (item['embedding'] as List<dynamic>))
              (v as num).toDouble(),
          ]),
      ];
      return Ok(
        VectorEmbedBatch(
          modelId: modelId,
          dim: vectors.isEmpty ? 0 : vectors.first.length,
          vectors: vectors,
        ),
      );
    } on Object catch (e) {
      return Err(
        KasStorageFailure(
          KasLogRedactor.redact('Failed to parse OpenAI embedding: $e'),
          code: 'EMBED_PARSE_ERROR',
        ),
      );
    }
  }

  static Result<Float32List> _parseGeminiEmbedSingle(String rawBody) {
    try {
      final map = jsonDecode(rawBody) as Map<String, dynamic>;
      final emb = (map['embedding'] as Map<String, dynamic>?) ?? const {};
      final values = (emb['values'] as List<dynamic>?) ?? const [];
      if (values.isEmpty) {
        return const Err(
          KasStorageFailure(
            'Gemini returned an empty embedding vector.',
            code: 'EMPTY_EMBEDDING',
          ),
        );
      }
      return Ok(
        _l2Normalize([for (final v in values) (v as num).toDouble()]),
      );
    } on Object catch (e) {
      return Err(
        KasStorageFailure(
          KasLogRedactor.redact('Failed to parse Gemini embedding: $e'),
          code: 'EMBED_PARSE_ERROR',
        ),
      );
    }
  }

  static Float32List _l2Normalize(List<double> raw) {
    var normSq = 0.0;
    for (final v in raw) {
      normSq += v * v;
    }
    final norm = math.sqrt(normSq);
    final out = Float32List(raw.length);
    if (norm <= 1e-12) return out;
    final inv = 1.0 / norm;
    for (var i = 0; i < raw.length; i++) {
      out[i] = raw[i] * inv;
    }
    return out;
  }
}

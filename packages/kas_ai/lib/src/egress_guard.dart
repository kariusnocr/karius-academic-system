import 'package:kas_core/kas_core.dart';

/// Enforces `ADR-004` (Local-First & Zero Telemetry):
/// - Loopback targets (`localhost`, `127.0.0.1`, `::1`) are local and permitted offline.
/// - Any remote endpoint requires explicit `allowExternalEgress == true` user consent.
/// - Remote endpoints must use HTTPS and must never embed API keys in URL query parameters.
final class AiEgressPolicy {
  const AiEgressPolicy({
    this.allowExternalEgress = false,
    this.requireHttpsForExternal = true,
  });

  final bool allowExternalEgress;
  final bool requireHttpsForExternal;

  static const AiEgressPolicy strictOffline = AiEgressPolicy(
    allowExternalEgress: false,
    requireHttpsForExternal: true,
  );
}

final class AiEgressGuard {
  const AiEgressGuard(this.policy);

  final AiEgressPolicy policy;

  static bool isLoopbackHost(String host) {
    final normalized = host.trim().toLowerCase();
    return normalized == 'localhost' ||
        normalized == '127.0.0.1' ||
        normalized == '::1' ||
        normalized == '[::1]';
  }

  /// Validates [uri] before any AI HTTP request is dispatched.
  Result<Uri> checkEndpoint(Uri uri) {
    if (!uri.hasScheme || (uri.scheme != 'http' && uri.scheme != 'https')) {
      return Err(
        KasValidationFailure(
          'Unsupported AI endpoint scheme: ${uri.scheme}',
          code: 'INVALID_AI_ENDPOINT',
        ),
      );
    }

    // Security invariant (R-02): API keys must NEVER be passed via query parameters.
    final forbiddenParams = {'key', 'api_key', 'apikey', 'token'};
    for (final k in uri.queryParameters.keys) {
      if (forbiddenParams.contains(k.toLowerCase())) {
        return const Err(
          KasPermissionFailure(
            'Refusing to dispatch AI request with credential in URL query string; use HTTP headers instead.',
            code: 'FORBIDDEN_QUERY_CREDENTIAL',
          ),
        );
      }
    }

    final isLocal = isLoopbackHost(uri.host);
    if (!isLocal && !policy.allowExternalEgress) {
      return Err(
        KasPermissionFailure(
          'External AI egress to ${uri.host} is blocked by local-first policy (explicit user consent required).',
          code: 'EGRESS_CONSENT_REQUIRED',
        ),
      );
    }

    if (!isLocal && policy.requireHttpsForExternal && uri.scheme != 'https') {
      return Err(
        KasPermissionFailure(
          'External AI endpoint ${uri.host} must use HTTPS.',
          code: 'INSECURE_EXTERNAL_URL',
        ),
      );
    }

    return Ok(uri);
  }
}

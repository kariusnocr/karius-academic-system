import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:math';

import 'package:kas_core/kas_core.dart';

import 'mcp_catalog.dart';
import 'mcp_protocol.dart';
import 'mcp_security.dart';

enum McpStdioFraming { ndjson, contentLength }

/// Stdio transport supporting BOTH NDJSON and LSP `Content-Length` framing (`ADR-014`).
///
/// Never emits diagnostic logs to stdout; maintains a single persistent [McpSessionState]
/// so an IPI detection immediately downgrades the remaining session to `read_only`.
final class McpStdioTransport {
  McpStdioTransport({
    required this.server,
    McpPolicyMode initialPolicy = McpPolicyMode.readOnly,
  }) : session = McpSessionState(
          sessionId: 'stdio_${DateTime.now().millisecondsSinceEpoch}',
          transport: 'stdio',
          initialPolicy: initialPolicy,
        );

  final KasMcpServer server;
  final McpSessionState session;

  /// Processes a raw byte stream containing either NDJSON lines or LSP `Content-Length` frames
  /// and writes responses in the matching framing format.
  Future<void> serveStream({
    required Stream<List<int>> input,
    required StreamSink<List<int>> output,
  }) async {
    final buffer = <int>[];
    await for (final chunk in input) {
      buffer.addAll(chunk);
      while (true) {
        final parsed = _tryExtractFrame(buffer);
        if (parsed == null) break;
        final (payloadJson, framing) = parsed;
        final decoded = jsonDecode(payloadJson);
        if (decoded is! Map<String, dynamic>) continue;
        final response = await server.handleJsonRpc(decoded, session: session);
        if (response != null) {
          final bodyBytes = utf8.encode(jsonEncode(response));
          if (framing == McpStdioFraming.contentLength) {
            output.add(
                utf8.encode('Content-Length: ${bodyBytes.length}\r\n\r\n'));
            output.add(bodyBytes);
          } else {
            output.add(bodyBytes);
            output.add(const [10]); // \n
          }
        }
      }
    }
  }

  static (String, McpStdioFraming)? _tryExtractFrame(List<int> buffer) {
    // Strip leading CR/LF whitespace between frames.
    while (buffer.isNotEmpty && (buffer.first == 10 || buffer.first == 13)) {
      buffer.removeAt(0);
    }
    if (buffer.isEmpty) return null;

    // Auto-detect LSP Content-Length header framing.
    final prefix = utf8.decode(
      buffer.length > 32 ? buffer.sublist(0, 32) : buffer,
      allowMalformed: true,
    );
    if (prefix.toLowerCase().startsWith('content-length:')) {
      final headerEnd = _indexOfHeaderTerminator(buffer);
      if (headerEnd < 0) return null;
      final headerStr = utf8.decode(buffer.sublist(0, headerEnd));
      final match = RegExp(r'content-length\s*:\s*(\d+)', caseSensitive: false)
          .firstMatch(headerStr);
      if (match == null) {
        buffer.removeRange(0, headerEnd + 4);
        return null;
      }
      final contentLen = int.parse(match.group(1)!);
      final bodyStart = headerEnd + 4;
      if (buffer.length < bodyStart + contentLen) return null;
      final bodyStr =
          utf8.decode(buffer.sublist(bodyStart, bodyStart + contentLen));
      buffer.removeRange(0, bodyStart + contentLen);
      return (bodyStr, McpStdioFraming.contentLength);
    }

    // Otherwise parse newline-delimited JSON (NDJSON).
    final nlIdx = buffer.indexOf(10);
    if (nlIdx < 0) return null;
    final line = utf8.decode(buffer.sublist(0, nlIdx)).trim();
    buffer.removeRange(0, nlIdx + 1);
    if (line.isEmpty) return null;
    return (line, McpStdioFraming.ndjson);
  }

  static int _indexOfHeaderTerminator(List<int> buf) {
    for (var i = 0; i <= buf.length - 4; i++) {
      if (buf[i] == 13 &&
          buf[i + 1] == 10 &&
          buf[i + 2] == 13 &&
          buf[i + 3] == 10) {
        return i;
      }
    }
    return -1;
  }
}

/// Streamable HTTP MCP `2026-07-28` Server (`GET / POST / DELETE /mcp`, `ADR-014`):
/// - Loopback-only (`127.0.0.1`) by default.
/// - Bearer token authentication (constant-time).
/// - Strict `Origin` validation rejecting `Origin: null` and any non-allowlisted external Origin (`403`).
/// - Strict RFC `204 No Content` with ZERO body bytes for notifications.
/// - Full `Mcp-Session-Id` session lifecycle with persistent IPI auto-downgrade across HTTP calls.
final class McpStreamableHttpServer {
  McpStreamableHttpServer._({
    required HttpServer server,
    required this.mcpServer,
    required this.bearerToken,
    required this.defaultPolicy,
    required this.allowedOrigins,
  }) : _server = server;

  final HttpServer _server;
  final KasMcpServer mcpServer;
  final String bearerToken;
  final McpPolicyMode defaultPolicy;
  final Set<String> allowedOrigins;

  final Map<String, McpSessionState> _sessions = {};

  int get port => _server.port;
  String get host => _server.address.address;

  static Future<McpStreamableHttpServer> start({
    required KasMcpServer mcpServer,
    required String bearerToken,
    McpPolicyMode defaultPolicy = McpPolicyMode.readOnly,
    InternetAddress? bindAddress,
    int port = 0,
    Set<String> allowedOrigins = const {
      'http://127.0.0.1',
      'http://localhost',
      'https://127.0.0.1',
      'https://localhost',
    },
  }) async {
    final httpServer = await HttpServer.bind(
      bindAddress ?? InternetAddress.loopbackIPv4,
      port,
    );
    final instance = McpStreamableHttpServer._(
      server: httpServer,
      mcpServer: mcpServer,
      bearerToken: bearerToken,
      defaultPolicy: defaultPolicy,
      allowedOrigins: allowedOrigins,
    );
    instance._listen();
    return instance;
  }

  Future<void> close({bool force = true}) async {
    _sessions.clear();
    await _server.close(force: force);
  }

  void _listen() {
    _server.listen((req) async {
      try {
        await _handleHttp(req);
      } on Object catch (e) {
        req.response.statusCode = HttpStatus.internalServerError;
        req.response.headers.contentType = ContentType.json;
        req.response.write(jsonEncode({
          'error': KasLogRedactor.redact('$e'),
        }));
        await req.response.close();
      }
    });
  }

  Future<void> _handleHttp(HttpRequest req) async {
    if (req.uri.path != '/mcp') {
      req.response.statusCode = HttpStatus.notFound;
      await req.response.close();
      return;
    }

    // 1. Strict Origin validation (`ADR-014`: reject `Origin: null` and non-allowlisted origins).
    final origin = req.headers.value('origin');
    if (origin != null && !_isOriginAllowed(origin)) {
      req.response.statusCode = HttpStatus.forbidden;
      req.response.headers.contentType = ContentType.json;
      req.response.write(jsonEncode({
        'error_code': 'FORBIDDEN_ORIGIN',
        'error_message': 'Origin is not permitted for MCP Streamable HTTP.',
      }));
      await req.response.close();
      return;
    }

    // 2. Constant-time Bearer token check.
    final auth = req.headers.value(HttpHeaders.authorizationHeader) ?? '';
    final expectedAuth = 'Bearer $bearerToken';
    if (!UntrustedContentFencer.constantTimeEquals(auth, expectedAuth)) {
      req.response.statusCode = HttpStatus.unauthorized;
      req.response.headers.contentType = ContentType.json;
      req.response.write(jsonEncode({
        'error_code': 'UNAUTHORIZED',
        'error_message': 'Valid Bearer token required.',
      }));
      await req.response.close();
      return;
    }

    final method = req.method.toUpperCase();
    final sessionHeader = req.headers.value('mcp-session-id')?.trim();

    if (method == 'DELETE') {
      if (sessionHeader != null && _sessions.remove(sessionHeader) != null) {
        req.response.statusCode = HttpStatus.noContent;
      } else {
        req.response.statusCode = HttpStatus.notFound;
      }
      await req.response.close();
      return;
    }

    if (method == 'GET') {
      req.response.statusCode = HttpStatus.ok;
      req.response.headers.contentType = ContentType.json;
      req.response.headers
          .set('MCP-Protocol-Version', KasMcpCatalog.protocolVersion);
      req.response.write(jsonEncode({
        'ok': true,
        'protocolVersion': KasMcpCatalog.protocolVersion,
        'active_sessions': _sessions.length,
      }));
      await req.response.close();
      return;
    }

    if (method != 'POST') {
      req.response.statusCode = HttpStatus.methodNotAllowed;
      await req.response.close();
      return;
    }

    final rawBody = await utf8.decoder.bind(req).join();
    final decoded = jsonDecode(rawBody);
    if (decoded is! Map<String, dynamic>) {
      req.response.statusCode = HttpStatus.badRequest;
      req.response.headers.contentType = ContentType.json;
      req.response.write(jsonEncode({'error': 'Expected JSON-RPC object'}));
      await req.response.close();
      return;
    }

    // Resolve or initialize Mcp-Session-Id
    McpSessionState session;
    if (sessionHeader != null && sessionHeader.isNotEmpty) {
      final existing = _sessions[sessionHeader];
      if (existing == null) {
        req.response.statusCode = HttpStatus.notFound;
        req.response.headers.contentType = ContentType.json;
        req.response.write(jsonEncode({'error_code': 'SESSION_NOT_FOUND'}));
        await req.response.close();
        return;
      }
      session = existing;
    } else {
      final sid = _newSessionId();
      session = McpSessionState(
        sessionId: sid,
        transport: 'streamable_http',
        initialPolicy: defaultPolicy,
      );
      _sessions[sid] = session;
    }

    final respPayload =
        await mcpServer.handleJsonRpc(decoded, session: session);
    req.response.headers.set('Mcp-Session-Id', session.sessionId);
    req.response.headers
        .set('MCP-Protocol-Version', KasMcpCatalog.protocolVersion);

    if (respPayload == null) {
      // RFC HTTP compliance (`ADR-014`): 204 No Content MUST send ZERO body bytes!
      req.response.statusCode = HttpStatus.noContent;
      await req.response.close();
      return;
    }

    req.response.statusCode = HttpStatus.ok;
    req.response.headers.contentType = ContentType.json;
    req.response.write(jsonEncode(respPayload));
    await req.response.close();
  }

  bool _isOriginAllowed(String origin) {
    final trimmed = origin.trim();
    if (trimmed.isEmpty || trimmed.toLowerCase() == 'null') return false;
    final parsed = Uri.tryParse(trimmed);
    if (parsed == null || !parsed.hasScheme || parsed.host.isEmpty)
      return false;
    final base =
        '${parsed.scheme.toLowerCase()}://${parsed.host.toLowerCase()}';
    return allowedOrigins.contains(base) || allowedOrigins.contains(trimmed);
  }

  static String _newSessionId() {
    final rng = Random.secure();
    final hex = [
      for (var i = 0; i < 16; i++)
        rng.nextInt(256).toRadixString(16).padLeft(2, '0'),
    ].join();
    return 'mcp_$hex';
  }
}

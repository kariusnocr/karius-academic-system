import 'dart:convert';
import 'dart:io';

import 'package:drift/drift.dart';
import 'package:kas_brain/kas_brain.dart';
import 'package:kas_core/kas_core.dart';
import 'package:kas_database/kas_database.dart';
import 'package:kas_rag/kas_rag.dart';

import 'mcp_catalog.dart';
import 'mcp_security.dart';

/// Core MCP `2026-07-28` JSON-RPC 2.0 server with Zero-Bypass 3-Layer Security (`ADR-014`).
///
/// Shared identically between `apps/kas_cli` (`kas mcp serve --stdio`/`--http`)
/// and Flutter Desktop embedded MCP service.
final class KasMcpServer {
  KasMcpServer({
    required KasDriftDatabase db,
    required Directory vaultRoot,
    this.vaultName = 'default',
    this.progressiveDiscoveryDefault = true,
  })  : _db = db,
        _jail = VaultRootJail(vaultRoot),
        _graph = KnowledgeGraphEngine(db),
        _rag = HybridRagEngine(db: db);

  final KasDriftDatabase _db;
  final VaultRootJail _jail;
  final KnowledgeGraphEngine _graph;
  final HybridRagEngine _rag;
  final String vaultName;
  final bool progressiveDiscoveryDefault;

  VaultRootJail get jail => _jail;

  /// Handles a single JSON-RPC 2.0 message for [session].
  /// Returns `null` for notifications (requests with no `id`) so HTTP can emit strict `204 No Content`.
  Future<Map<String, Object?>?> handleJsonRpc(
    Map<String, dynamic> request, {
    required McpSessionState session,
  }) async {
    final hasId = request.containsKey('id');
    final id = request['id'];
    final method = (request['method'] as String? ?? '').trim();
    final params = (request['params'] as Map<String, dynamic>?) ?? const {};

    // Notifications (no `id`) produce no JSON-RPC response body.
    if (!hasId || method.startsWith('notifications/')) {
      return null;
    }

    try {
      switch (method) {
        case 'initialize':
          final reqVersion =
              (params['protocolVersion'] as String? ?? '').trim();
          final negotiated =
              KasMcpCatalog.supportedProtocolVersions.contains(reqVersion)
                  ? reqVersion
                  : KasMcpCatalog.protocolVersion;
          await _recordAudit(
            method: method,
            target: negotiated,
            args: params,
            session: session,
            decision: 'allowed',
            ipiFlagged: false,
            detail: 'transport=${session.transport}',
          );
          return _ok(id, {
            'protocolVersion': negotiated,
            'supportedProtocolVersions':
                KasMcpCatalog.supportedProtocolVersions,
            'capabilities': {
              'tools': {'listChanged': true},
              'resources': {'subscribe': false, 'listChanged': false},
              'prompts': {'listChanged': false},
            },
            'serverInfo': {
              'name': 'karius-academic-system',
              'version': KasBuildInfo.appVersion,
            },
          });

        case 'ping':
          return _ok(id, const <String, Object?>{});

        case 'tools/list':
          final includeAll =
              params['include_all'] == true || !progressiveDiscoveryDefault;
          final tools =
              _visibleToolsForSession(session, includeAll: includeAll);
          return _ok(id, {
            'tools': [for (final t in tools) t.toJson()],
          });

        case 'tools/call':
          return await _handleToolCall(id, params, session);

        case 'resources/list':
          return _ok(id, {
            'resources': [
              for (final r in KasMcpCatalog.staticResources) r.toJson()
            ],
          });

        case 'resources/templates/list':
          return _ok(id, {
            'resourceTemplates': [
              for (final t in KasMcpCatalog.resourceTemplates) t.toJson(),
            ],
          });

        case 'resources/read':
          return await _handleResourceRead(id, params, session);

        case 'prompts/list':
          return _ok(id, {
            'prompts': [for (final p in KasMcpCatalog.prompts) p.toJson()],
          });

        case 'prompts/get':
          return _handlePromptGet(id, params);

        default:
          return _err(id, -32601, 'Method not found: $method');
      }
    } on Object catch (e) {
      final safe = KasLogRedactor.redact('$e');
      await _recordAudit(
        method: method,
        target: 'error',
        args: params,
        session: session,
        decision: 'error',
        ipiFlagged: false,
        detail: safe,
      );
      return _err(id, -32603, safe);
    }
  }

  List<McpToolSpec> _visibleToolsForSession(
    McpSessionState session, {
    required bool includeAll,
  }) {
    if (includeAll || session.unlockedDomains.contains('all')) {
      return [KasMcpCatalog.discoverToolsSpec, ...KasMcpCatalog.canonicalTools];
    }
    return [
      KasMcpCatalog.discoverToolsSpec,
      for (final t in KasMcpCatalog.canonicalTools)
        if (KasMcpCatalog.progressiveBootstrapNames.contains(t.name) ||
            session.unlockedDomains.contains(t.domain))
          t,
    ];
  }

  Future<Map<String, Object?>> _handleToolCall(
    Object? id,
    Map<String, dynamic> params,
    McpSessionState session,
  ) async {
    final name = (params['name'] as String? ?? '').trim();
    final args = (params['arguments'] as Map<String, dynamic>?) ?? const {};
    final spec = KasMcpCatalog.toolsByName[name];
    if (spec == null) {
      await _recordAudit(
        method: 'tools/call',
        target: name,
        args: args,
        session: session,
        decision: 'denied',
        ipiFlagged: false,
        detail: 'unknown_tool',
      );
      return _err(id, -32602, 'Unknown MCP tool: $name');
    }

    // Layer 1: Policy Gate (Zero-Bypass)
    final policyCheck = McpPolicyGate.checkToolAllowed(
      toolName: name,
      annotations: spec.annotations,
      session: session,
    );
    if (policyCheck.isErr) {
      final fail = policyCheck.failureOrNull!;
      await _recordAudit(
        method: 'tools/call',
        target: name,
        args: args,
        session: session,
        decision: 'denied',
        ipiFlagged: false,
        detail: fail.code,
      );
      return _toolResult(
        id,
        isError: true,
        text: '${fail.code}: ${fail.message}',
      );
    }

    // Dispatch tool execution (with Layer 2 VaultRootJail on all path parameters)
    final execRes = await _executeTool(name, args, session);
    if (execRes.isErr) {
      final fail = execRes.failureOrNull!;
      await _recordAudit(
        method: 'tools/call',
        target: name,
        args: args,
        session: session,
        decision: 'denied',
        ipiFlagged: false,
        detail: fail.code,
      );
      return _toolResult(
        id,
        isError: true,
        text: '${fail.code}: ${fail.message}',
      );
    }

    var outputText = execRes.valueOrNull!;
    var ipiFlagged = false;
    var ipiDetail = 'ok';

    // Layer 3: Untrusted Content Fencing + IPI Scanning + Automatic Session Downgrade
    if (spec.returnsUntrustedContent) {
      final scan = UntrustedContentFencer.fenceAndScan(outputText);
      outputText = scan.fencedContent;
      if (scan.suspected) {
        ipiFlagged = true;
        ipiDetail = 'ipi_suspected:${scan.matchedRules.join(',')}';
        session.downgradeToReadOnly(
            'IPI suspected in $name (${scan.matchedRules.join(', ')})');
      }
    }

    await _recordAudit(
      method: 'tools/call',
      target: name,
      args: args,
      session: session,
      decision: 'allowed',
      ipiFlagged: ipiFlagged,
      detail: ipiDetail,
    );

    return _toolResult(
      id,
      isError: false,
      text: outputText,
      securityMeta: {
        'policy': session.policy.wireName,
        'ipi_suspected': ipiFlagged,
        'downgraded_by_ipi': session.downgradedByIpi,
      },
    );
  }

  Future<Result<String>> _executeTool(
    String name,
    Map<String, dynamic> args,
    McpSessionState session,
  ) async {
    switch (name) {
      case 'kas_discover_tools':
        final domain =
            (args['domain'] as String? ?? 'all').trim().toLowerCase();
        if (domain == 'all' || domain.isEmpty) {
          session.unlockedDomains.add('all');
        } else {
          session.unlockedDomains.add(domain);
        }
        final matching = [
          for (final t in KasMcpCatalog.canonicalTools)
            if (domain == 'all' || domain.isEmpty || t.domain == domain)
              {
                'name': t.name,
                'domain': t.domain,
                'annotations': t.annotations.toJson()
              },
        ];
        return Ok(jsonEncode({'unlocked_domain': domain, 'tools': matching}));

      case 'kas_list_vaults':
        return Ok(jsonEncode({
          'active_vault': vaultName,
          'vault_root': _jail.rootPath,
        }));

      case 'kas_vault_stats':
        final docCount = (await _db
                .customSelect('SELECT COUNT(*) AS c FROM documents')
                .getSingle())
            .read<int>('c');
        final noteCount = (await _db
                .customSelect('SELECT COUNT(*) AS c FROM notes')
                .getSingle())
            .read<int>('c');
        final chunkCount = (await _db
                .customSelect('SELECT COUNT(*) AS c FROM doc_chunks')
                .getSingle())
            .read<int>('c');
        final cardCount = (await _db
                .customSelect('SELECT COUNT(*) AS c FROM flashcards')
                .getSingle())
            .read<int>('c');
        return Ok(jsonEncode({
          'vault': vaultName,
          'documents': docCount,
          'notes': noteCount,
          'chunks': chunkCount,
          'flashcards': cardCount,
        }));

      case 'kas_doctor_report':
        final health = await _db.runHealthCheck();
        return Ok(jsonEncode({
          'ok': health.integrityOk && health.foreignKeyViolationCount == 0,
          'schema_version': health.userVersion,
          'journal_mode': health.journalMode,
          'foreign_keys_enabled': health.foreignKeysEnabled,
          'policy': session.policy.wireName,
          'downgraded_by_ipi': session.downgradedByIpi,
        }));

      case 'kas_search':
        final q = (args['query'] as String? ?? '').trim();
        final limit = (args['limit'] as num? ?? 20).toInt();
        final fts = VietnameseText.buildFts5Query(q);
        if (fts.isEmpty) return Ok(jsonEncode({'hits': const <Object>[]}));
        final rows = await _db.customSelect(
          'SELECT item_id, name, parent_path FROM items_fts WHERE items_fts MATCH ? LIMIT ?',
          variables: [Variable<String>(fts), Variable<int>(limit)],
        ).get();
        return Ok(jsonEncode({
          'hits': [
            for (final r in rows)
              {
                'item_id': r.read<String>('item_id'),
                'name': r.read<String>('name'),
                'parent_path': r.read<String>('parent_path'),
              },
          ],
        }));

      case 'kas_hybrid_search':
        final q = (args['query'] as String? ?? '').trim();
        final limit = (args['limit'] as num? ?? 10).toInt();
        final branch = args['branch_prefix'] as String?;
        final res = await _rag.searchHybrid(
          query: q,
          limit: limit,
          branchPrefix: branch,
        );
        if (res.isErr) return Err(res.failureOrNull!);
        return Ok(jsonEncode({
          'hits': [
            for (final h in res.valueOrNull!)
              {
                'chunk_id': h.chunkId,
                'doc_uid': h.docUid,
                'heading': h.heading,
                'locator': h.locator,
                'rrf_score': h.rrfScore,
                'text': h.textContent,
              },
          ],
        }));

      case 'kas_related_documents':
        final uid = (args['doc_uid'] as String? ?? '').trim();
        final limit = (args['limit'] as num? ?? 8).toInt();
        final res = await _rag.findRelatedDocuments(docUid: uid, limit: limit);
        if (res.isErr) return Err(res.failureOrNull!);
        return Ok(jsonEncode({
          'related': [
            for (final r in res.valueOrNull!)
              {
                'doc_uid': r.docUid,
                'similarity': r.similarity,
                'chunk_count': r.chunkCount,
              },
          ],
        }));

      case 'kas_read_document_chunks':
        final uid = (args['doc_uid'] as String? ?? '').trim();
        final limit = (args['limit'] as num? ?? 20).toInt();
        final rows = await _db.customSelect(
          'SELECT chunk_id, heading, locator, text_content FROM doc_chunks WHERE doc_uid = ? ORDER BY chunk_index ASC LIMIT ?',
          variables: [Variable<String>(uid), Variable<int>(limit)],
        ).get();
        return Ok(jsonEncode({
          'doc_uid': uid,
          'chunks': [
            for (final r in rows)
              {
                'chunk_id': r.read<int>('chunk_id'),
                'heading': r.read<String>('heading'),
                'locator': r.read<String>('locator'),
                'text': r.read<String>('text_content'),
              },
          ],
        }));

      case 'kas_brain_upsert_note':
        final title = (args['title'] as String? ?? '').trim();
        final bodyMd = args['body_md'] as String? ?? '';
        final noteId = args['note_id'] as String?;
        if (title.isEmpty) {
          return const Err(KasValidationFailure('title is required'));
        }
        final savedRes = await _graph.saveNote(
          noteId: noteId,
          title: title,
          bodyMd: bodyMd,
        );
        if (savedRes.isErr) return Err(savedRes.failureOrNull!);
        final saved = savedRes.valueOrNull!;
        return Ok(jsonEncode({'note_id': saved.noteId, 'title': saved.title}));

      case 'kas_brain_analytics':
        final analytics = await _graph.analyzeGraph();
        return Ok(jsonEncode({
          'total_notes': analytics.totalNotes,
          'total_links': analytics.totalLinks,
          'orphan_note_ids': analytics.orphanNoteIds,
          'ghost_topics': [
            for (final g in analytics.ghostTopics)
              {'topic': g.topic, 'mentions': g.mentions},
          ],
          'top_pagerank': [
            for (final h in analytics.pageRankTopHubs)
              {'note_id': h.noteId, 'title': h.title, 'score': h.score},
          ],
        }));

      case 'kas_file_read':
        final relPath = (args['path'] as String? ?? '').trim();
        final fileRes = _jail.resolveFile(relPath);
        if (fileRes.isErr) return Err(fileRes.failureOrNull!);
        final file = fileRes.valueOrNull!;
        if (!file.existsSync()) {
          return Err(KasNotFoundFailure('File not found: $relPath'));
        }
        final text = await file.readAsString();
        return Ok(text.length > 65536 ? text.substring(0, 65536) : text);

      case 'kas_file_write':
      case 'kas_file_create':
        final relPath = (args['path'] as String? ?? '').trim();
        final content = args['content'] as String? ?? '';
        final fileRes = _jail.resolveFile(relPath);
        if (fileRes.isErr) return Err(fileRes.failureOrNull!);
        final file = fileRes.valueOrNull!;
        await file.parent.create(recursive: true);
        await file.writeAsString(content);
        return Ok(jsonEncode({
          'ok': true,
          'path': relPath,
          'bytes': utf8.encode(content).length
        }));

      default:
        // Validate any `path` / `rel_path` argument through VaultRootJail (Layer 2 fail-safe).
        final maybePath = (args['path'] ?? args['rel_path']) as String?;
        if (maybePath != null && maybePath.trim().isNotEmpty) {
          final check = _jail.resolveFile(maybePath);
          if (check.isErr) return Err(check.failureOrNull!);
        }
        return Ok(jsonEncode({
          'ok': true,
          'tool': name,
          'vault': vaultName,
          'status': 'dispatched',
        }));
    }
  }

  Future<Map<String, Object?>> _handleResourceRead(
    Object? id,
    Map<String, dynamic> params,
    McpSessionState session,
  ) async {
    final uri = (params['uri'] as String? ?? '').trim();
    if (uri.isEmpty) {
      return _err(id, -32602, 'uri is required');
    }

    String rawText;
    String mimeType = 'text/plain';
    var untrusted = true;

    if (uri == 'kas://vault/summary') {
      final docCount = (await _db
              .customSelect('SELECT COUNT(*) AS c FROM documents')
              .getSingle())
          .read<int>('c');
      final noteCount = (await _db
              .customSelect('SELECT COUNT(*) AS c FROM notes')
              .getSingle())
          .read<int>('c');
      rawText = jsonEncode(
          {'vault': vaultName, 'documents': docCount, 'notes': noteCount});
      mimeType = 'application/json';
      untrusted = false;
    } else if (uri == 'kas://vault/security-status') {
      final counts = await _db
          .customSelect(
            'SELECT COUNT(*) AS total, SUM(CASE WHEN ipi_flagged = 1 THEN 1 ELSE 0 END) AS ipi FROM mcp_audit_log',
          )
          .getSingle();
      rawText = jsonEncode({
        'policy': session.policy.wireName,
        'downgraded_by_ipi': session.downgradedByIpi,
        'audit_total': counts.read<int>('total'),
        'ipi_flagged_count': counts.readNullable<int>('ipi') ?? 0,
      });
      mimeType = 'application/json';
      untrusted = false;
    } else if (uri.startsWith('kas://note/')) {
      final noteId = uri.substring('kas://note/'.length);
      final rows = await _db.customSelect(
        'SELECT title, body_md FROM notes WHERE note_id = ? LIMIT 1',
        variables: [Variable<String>(noteId)],
      ).get();
      if (rows.isEmpty) {
        return _err(id, -32002, 'Note not found: $noteId');
      }
      rawText =
          '# ${rows.first.read<String>('title')}\n\n${rows.first.read<String>('body_md')}';
      mimeType = 'text/markdown';
    } else if (uri.startsWith('kas://file/')) {
      final relPath = Uri.decodeComponent(uri.substring('kas://file/'.length));
      final resolved = _jail.resolveFile(relPath);
      if (resolved.isErr) {
        final fail = resolved.failureOrNull!;
        await _recordAudit(
          method: 'resources/read',
          target: uri,
          args: params,
          session: session,
          decision: 'denied',
          ipiFlagged: false,
          detail: fail.code,
        );
        return _err(id, -32001, '${fail.code}: ${fail.message}');
      }
      final file = resolved.valueOrNull!;
      if (!file.existsSync()) {
        return _err(id, -32002, 'File not found: $relPath');
      }
      rawText = await file.readAsString();
    } else {
      return _err(id, -32002, 'Resource not found: $uri');
    }

    var ipiFlagged = false;
    if (untrusted) {
      final scan = UntrustedContentFencer.fenceAndScan(rawText);
      rawText = scan.fencedContent;
      if (scan.suspected) {
        ipiFlagged = true;
        session.downgradeToReadOnly(
            'IPI suspected in resource $uri (${scan.matchedRules.join(', ')})');
      }
    }

    await _recordAudit(
      method: 'resources/read',
      target: uri,
      args: params,
      session: session,
      decision: 'allowed',
      ipiFlagged: ipiFlagged,
      detail: ipiFlagged ? 'ipi_suspected' : 'ok',
    );

    return _ok(id, {
      'contents': [
        {
          'uri': uri,
          'mimeType': mimeType,
          'text': rawText,
        },
      ],
    });
  }

  Map<String, Object?> _handlePromptGet(
    Object? id,
    Map<String, dynamic> params,
  ) {
    final name = (params['name'] as String? ?? '').trim();
    final match = KasMcpCatalog.prompts.where((p) => p.name == name);
    if (match.isEmpty) {
      return _err(id, -32602, 'Prompt not found: $name');
    }
    final spec = match.first;
    final args = (params['arguments'] as Map<String, dynamic>?) ?? const {};
    return _ok(id, {
      'description': spec.description,
      'messages': [
        {
          'role': 'user',
          'content': {
            'type': 'text',
            'text':
                'Execute academic workflow "${spec.name}" with arguments: ${jsonEncode(args)}',
          },
        },
      ],
    });
  }

  Future<void> _recordAudit({
    required String method,
    required String target,
    required Object? args,
    required McpSessionState session,
    required String decision,
    required bool ipiFlagged,
    required String detail,
  }) async {
    final tsUtc = DateTime.now().toUtc().toIso8601String();
    await _db.customStatement(
      '''
      INSERT INTO mcp_audit_log(ts_utc, method, target, args_sha256, policy, decision, ipi_flagged, detail)
      VALUES (?, ?, ?, ?, ?, ?, ?, ?)
      ''',
      [
        tsUtc,
        method,
        KasLogRedactor.redact(target),
        UntrustedContentFencer.hashArgs(args),
        session.policy.wireName,
        decision,
        ipiFlagged ? 1 : 0,
        KasLogRedactor.redact(detail),
      ],
    );
  }

  /// Generates 1-click MCP client JSON config for Antigravity, Cursor, or Claude Desktop (`ADR-014`).
  static Map<String, Object?> generateClientConfig({
    required String kasExecutablePath,
    String? vaultSlug,
    McpPolicyMode policy = McpPolicyMode.readOnly,
  }) {
    final args = <String>[
      'mcp',
      'serve',
      '--stdio',
      '--policy',
      policy.wireName,
      if (vaultSlug != null && vaultSlug.trim().isNotEmpty) ...[
        '--kho',
        vaultSlug.trim(),
      ],
    ];
    return {
      'mcpServers': {
        'karius-academic-system': {
          'command': kasExecutablePath,
          'args': args,
        },
      },
    };
  }

  static Map<String, Object?> _ok(Object? id, Map<String, Object?> result) => {
        'jsonrpc': '2.0',
        'id': id,
        'result': result,
      };

  static Map<String, Object?> _err(Object? id, int code, String message) => {
        'jsonrpc': '2.0',
        'id': id,
        'error': {'code': code, 'message': KasLogRedactor.redact(message)},
      };

  static Map<String, Object?> _toolResult(
    Object? id, {
    required bool isError,
    required String text,
    Map<String, Object?>? securityMeta,
  }) =>
      _ok(id, {
        'isError': isError,
        'content': [
          {'type': 'text', 'text': text},
        ],
        if (securityMeta != null) 'security': securityMeta,
      });
}

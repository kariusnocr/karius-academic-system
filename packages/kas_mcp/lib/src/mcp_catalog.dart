import 'mcp_security.dart';

/// Complete MCP `2026-07-28` catalog preserving 100% parity with KAS v3.0:
/// - **50 canonical tools** + meta-tool **`kas_discover_tools`**
/// - **6 static resources**
/// - **4 resource templates**
/// - **5 prompts**
/// - Corrected `destructiveHint` annotations per `ADR-014` Layer 1.
final class McpToolSpec {
  const McpToolSpec({
    required this.name,
    required this.domain,
    required this.description,
    required this.annotations,
    required this.returnsUntrustedContent,
    this.inputSchema = const {
      'type': 'object',
      'properties': <String, Object?>{},
    },
  });

  final String name;
  final String domain;
  final String description;
  final McpToolAnnotations annotations;

  /// Fail-safe flag: true for every tool that returns vault-derived text/document content.
  final bool returnsUntrustedContent;
  final Map<String, Object?> inputSchema;

  Map<String, Object?> toJson() => {
        'name': name,
        'description': description,
        'inputSchema': inputSchema,
        'annotations': annotations.toJson(),
      };
}

final class McpResourceSpec {
  const McpResourceSpec({
    required this.uri,
    required this.name,
    required this.description,
    required this.mimeType,
  });

  final String uri;
  final String name;
  final String description;
  final String mimeType;

  Map<String, Object?> toJson() => {
        'uri': uri,
        'name': name,
        'description': description,
        'mimeType': mimeType,
      };
}

final class McpResourceTemplateSpec {
  const McpResourceTemplateSpec({
    required this.uriTemplate,
    required this.name,
    required this.description,
    required this.mimeType,
  });

  final String uriTemplate;
  final String name;
  final String description;
  final String mimeType;

  Map<String, Object?> toJson() => {
        'uriTemplate': uriTemplate,
        'name': name,
        'description': description,
        'mimeType': mimeType,
      };
}

final class McpPromptSpec {
  const McpPromptSpec({
    required this.name,
    required this.description,
    required this.arguments,
  });

  final String name;
  final String description;
  final List<Map<String, Object?>> arguments;

  Map<String, Object?> toJson() => {
        'name': name,
        'description': description,
        'arguments': arguments,
      };
}

final class KasMcpCatalog {
  const KasMcpCatalog._();

  static const String protocolVersion = '2026-07-28';
  static const List<String> supportedProtocolVersions = [
    '2026-07-28',
    '2025-11-25',
    '2024-11-05',
  ];

  static const Set<String> progressiveBootstrapNames = {
    'kas_list_vaults',
    'kas_vault_stats',
    'kas_hybrid_search',
  };

  static const McpToolSpec discoverToolsSpec = McpToolSpec(
    name: 'kas_discover_tools',
    domain: 'meta',
    description:
        'Progressive tool discovery: unlock domain-specific KAS MCP tools (vault, rag, brain, studio, files, academic) on demand.',
    annotations: McpToolAnnotations(
      readOnlyHint: true,
      destructiveHint: false,
      idempotentHint: true,
    ),
    returnsUntrustedContent: false,
    inputSchema: {
      'type': 'object',
      'properties': {
        'domain': {
          'type': 'string',
          'description':
              'Domain to unlock (vault, rag, brain, studio, files, academic, all)',
        },
        'query': {'type': 'string'},
      },
    },
  );

  static const McpToolAnnotations _ro = McpToolAnnotations(
    readOnlyHint: true,
    destructiveHint: false,
    idempotentHint: true,
  );

  static const McpToolAnnotations _safeWrite = McpToolAnnotations(
    readOnlyHint: false,
    destructiveHint: false,
    idempotentHint: false,
  );

  static const McpToolAnnotations _destructive = McpToolAnnotations(
    readOnlyHint: false,
    destructiveHint: true,
    idempotentHint: false,
  );

  /// All 50 canonical KAS MCP tools (100% name parity with KAS v3.0 `ai/mcp_server.py`).
  static const List<McpToolSpec> canonicalTools = [
    // 1. Vault & Explorer (10 tools)
    McpToolSpec(
      name: 'kas_list_vaults',
      domain: 'vault',
      description: 'List configured vaults and active vault metadata.',
      annotations: _ro,
      returnsUntrustedContent: false,
    ),
    McpToolSpec(
      name: 'kas_switch_vault',
      domain: 'vault',
      description: 'Switch active vault context by immutable vault_id or slug.',
      annotations: _safeWrite,
      returnsUntrustedContent: false,
    ),
    McpToolSpec(
      name: 'kas_vault_stats',
      domain: 'vault',
      description:
          'Return vault document, note, flashcard, and chunk statistics.',
      annotations: _ro,
      returnsUntrustedContent: false,
    ),
    McpToolSpec(
      name: 'kas_search',
      domain: 'vault',
      description:
          'Search vault files and folders via SQLite FTS5 (accentless Vietnamese supported).',
      annotations: _ro,
      returnsUntrustedContent: true,
      inputSchema: {
        'type': 'object',
        'properties': {
          'query': {'type': 'string'},
          'limit': {'type': 'integer'},
        },
        'required': ['query'],
      },
    ),
    McpToolSpec(
      name: 'kas_list_folder',
      domain: 'vault',
      description: 'List items and subfolders inside a vault folder path.',
      annotations: _ro,
      returnsUntrustedContent: true,
    ),
    McpToolSpec(
      name: 'kas_audit',
      domain: 'vault',
      description:
          'Audit vault structure, naming compliance, and database integrity.',
      annotations: _ro,
      returnsUntrustedContent: true,
    ),
    McpToolSpec(
      name: 'kas_preview_rename',
      domain: 'academic',
      description:
          'Preview Academic Naming v8 canonical rename plan without mutating disk.',
      annotations: _ro,
      returnsUntrustedContent: true,
    ),
    McpToolSpec(
      name: 'kas_naming_rules_get',
      domain: 'academic',
      description: 'Read current Academic Naming v8 rules.',
      annotations: _ro,
      returnsUntrustedContent: false,
    ),
    McpToolSpec(
      name: 'kas_naming_rules_set',
      domain: 'academic',
      description: 'Update Academic Naming v8 rules configuration.',
      annotations: _safeWrite,
      returnsUntrustedContent: false,
    ),
    McpToolSpec(
      name: 'kas_undo_list',
      domain: 'vault',
      description: 'List recent reversible undo batches.',
      annotations: _ro,
      returnsUntrustedContent: false,
    ),

    // 2. Hybrid RAG, Study Studio & Diagnostics (9 tools)
    McpToolSpec(
      name: 'kas_hybrid_search',
      domain: 'rag',
      description:
          'Hybrid RAG retrieval combining FTS5 BM25 + Rust SIMD Vector KNN + RRF k=60.',
      annotations: _ro,
      returnsUntrustedContent: true,
      inputSchema: {
        'type': 'object',
        'properties': {
          'query': {'type': 'string'},
          'limit': {'type': 'integer'},
          'branch_prefix': {'type': 'string'},
        },
        'required': ['query'],
      },
    ),
    McpToolSpec(
      name: 'kas_related_documents',
      domain: 'rag',
      description:
          'Find semantically related documents via precomputed document_centroids.',
      annotations: _ro,
      returnsUntrustedContent: true,
      inputSchema: {
        'type': 'object',
        'properties': {
          'doc_uid': {'type': 'string'},
          'limit': {'type': 'integer'},
        },
        'required': ['doc_uid'],
      },
    ),
    McpToolSpec(
      name: 'kas_read_document_chunks',
      domain: 'rag',
      description: 'Read indexed text chunks of a document by doc_uid.',
      annotations: _ro,
      returnsUntrustedContent: true,
      inputSchema: {
        'type': 'object',
        'properties': {
          'doc_uid': {'type': 'string'},
          'limit': {'type': 'integer'},
        },
        'required': ['doc_uid'],
      },
    ),
    McpToolSpec(
      name: 'kas_rag_index_embeddings',
      domain: 'rag',
      description:
          'Chunk and index document text into doc_chunks, chunks_fts, and document_centroids.',
      annotations: _safeWrite,
      returnsUntrustedContent: false,
    ),
    McpToolSpec(
      name: 'kas_study_studio',
      domain: 'rag',
      description:
          'Generate study guide, quiz, or due FSRS flashcard overview.',
      annotations: _ro,
      returnsUntrustedContent: true,
    ),
    McpToolSpec(
      name: 'kas_cross_vault_search',
      domain: 'rag',
      description: 'Search across multiple registered vaults.',
      annotations: _ro,
      returnsUntrustedContent: true,
    ),
    McpToolSpec(
      name: 'kas_jobs_status',
      domain: 'vault',
      description: 'Inspect background indexing and digitizer job status.',
      annotations: _ro,
      returnsUntrustedContent: false,
    ),
    McpToolSpec(
      name: 'kas_doctor_report',
      domain: 'vault',
      description:
          'Run KAS NEXT health diagnostics (SQLite WAL, FTS5, Rust FFI, security policy).',
      annotations: _ro,
      returnsUntrustedContent: false,
    ),
    McpToolSpec(
      name: 'kas_annotations_manage',
      domain: 'academic',
      description: 'List, add, or update document highlights and annotations.',
      annotations: _safeWrite,
      returnsUntrustedContent: true,
    ),

    // 3. Digitizer Studio & Naming Pipelines (14 tools)
    McpToolSpec(
      name: 'kas_studio_engines',
      domain: 'studio',
      description: 'List available PDF/OCR/HTR/ASR digitizer engines.',
      annotations: _ro,
      returnsUntrustedContent: false,
    ),
    McpToolSpec(
      name: 'kas_studio_ocr',
      domain: 'studio',
      description: 'Run isolated OCR extraction on a vault-jailed document.',
      annotations: _ro,
      returnsUntrustedContent: true,
    ),
    McpToolSpec(
      name: 'kas_studio_htr',
      domain: 'studio',
      description: 'Run handwriting recognition on a vault-jailed scan.',
      annotations: _ro,
      returnsUntrustedContent: true,
    ),
    McpToolSpec(
      name: 'kas_studio_transcribe',
      domain: 'studio',
      description:
          'Run speech-to-text transcription on a vault-jailed audio/video file.',
      annotations: _ro,
      returnsUntrustedContent: true,
    ),
    McpToolSpec(
      name: 'kas_studio_analyze_media',
      domain: 'studio',
      description: 'Analyze media metadata inside the vault jail.',
      annotations: _ro,
      returnsUntrustedContent: true,
    ),
    McpToolSpec(
      name: 'kas_studio_build_document',
      domain: 'studio',
      description: 'Build/write output document from Digitizer IR v2.',
      annotations: _destructive,
      returnsUntrustedContent: true,
    ),
    McpToolSpec(
      name: 'kas_studio_pipeline',
      domain: 'studio',
      description:
          'Execute end-to-end digitizer pipeline and emit output files.',
      annotations: _destructive,
      returnsUntrustedContent: true,
    ),
    McpToolSpec(
      name: 'kas_studio_batch_project',
      domain: 'studio',
      description: 'Run batch digitization project over vault folder.',
      annotations: _destructive,
      returnsUntrustedContent: true,
    ),
    McpToolSpec(
      name: 'kas_studio_review_apply',
      domain: 'studio',
      description:
          'Apply human-reviewed digitizer edits onto target vault files.',
      annotations: _destructive,
      returnsUntrustedContent: true,
    ),
    McpToolSpec(
      name: 'kas_studio_export_second_brain',
      domain: 'studio',
      description: 'Export Digitizer IR v2 into Second Brain notes.',
      annotations: _safeWrite,
      returnsUntrustedContent: true,
    ),
    McpToolSpec(
      name: 'kas_studio_lexicon',
      domain: 'studio',
      description: 'Query or update domain academic lexicon terms.',
      annotations: _safeWrite,
      returnsUntrustedContent: true,
    ),
    McpToolSpec(
      name: 'kas_ai_suggest_name',
      domain: 'academic',
      description:
          'Suggest canonical Academic Naming v8 filename for a vault-jailed file.',
      annotations: _ro,
      returnsUntrustedContent: true,
    ),
    McpToolSpec(
      name: 'kas_catalog_taxonomy_plan',
      domain: 'academic',
      description: 'Generate taxonomy classification plan for vault documents.',
      annotations: _ro,
      returnsUntrustedContent: true,
    ),
    McpToolSpec(
      name: 'kas_naming_pipeline_batch',
      domain: 'academic',
      description: 'Execute batch file rename pipeline on vault files.',
      annotations: _destructive,
      returnsUntrustedContent: true,
    ),

    // 4. Second Brain & Knowledge Graph (12 tools)
    McpToolSpec(
      name: 'kas_brain_graph',
      domain: 'brain',
      description: 'Return Knowledge Graph nodes and edges.',
      annotations: _ro,
      returnsUntrustedContent: true,
    ),
    McpToolSpec(
      name: 'kas_brain_analytics',
      domain: 'brain',
      description: 'Compute PageRank, orphans, dead-ends, and ghost topics.',
      annotations: _ro,
      returnsUntrustedContent: true,
    ),
    McpToolSpec(
      name: 'kas_brain_node_context',
      domain: 'brain',
      description:
          'Fetch a Second Brain note with its backlinks and outgoing links.',
      annotations: _ro,
      returnsUntrustedContent: true,
    ),
    McpToolSpec(
      name: 'kas_brain_upsert_note',
      domain: 'brain',
      description:
          'Create or update a Second Brain note and rebuild knowledge links.',
      annotations: _safeWrite,
      returnsUntrustedContent: false,
      inputSchema: {
        'type': 'object',
        'properties': {
          'note_id': {'type': 'string'},
          'title': {'type': 'string'},
          'body_md': {'type': 'string'},
        },
        'required': ['title', 'body_md'],
      },
    ),
    McpToolSpec(
      name: 'kas_brain_create_link',
      domain: 'brain',
      description:
          'Create a typed semantic relation between two knowledge nodes.',
      annotations: _safeWrite,
      returnsUntrustedContent: false,
    ),
    McpToolSpec(
      name: 'kas_brain_shortest_path',
      domain: 'brain',
      description:
          'Find shortest BFS semantic path between two knowledge graph nodes.',
      annotations: _ro,
      returnsUntrustedContent: true,
    ),
    McpToolSpec(
      name: 'kas_brain_generate_moc',
      domain: 'brain',
      description: 'Generate a Map of Content (MOC) note for a topic cluster.',
      annotations: _safeWrite,
      returnsUntrustedContent: true,
    ),
    McpToolSpec(
      name: 'kas_brain_graphrag',
      domain: 'brain',
      description:
          'Execute GraphRAG 2-hop context expansion around query hits.',
      annotations: _ro,
      returnsUntrustedContent: true,
    ),
    McpToolSpec(
      name: 'kas_brain_dataview',
      domain: 'brain',
      description: 'Run declarative Dataview query over Second Brain notes.',
      annotations: _ro,
      returnsUntrustedContent: true,
    ),
    McpToolSpec(
      name: 'kas_brain_gaps',
      domain: 'brain',
      description: 'Identify knowledge gaps, ghost links, and isolated notes.',
      annotations: _ro,
      returnsUntrustedContent: true,
    ),
    McpToolSpec(
      name: 'kas_brain_cards_sync',
      domain: 'brain',
      description:
          'Sync Q::A and cloze flashcards from notes into Hybrid FSRS.',
      annotations: _safeWrite,
      returnsUntrustedContent: false,
    ),
    McpToolSpec(
      name: 'kas_brain_canvas_from_graph',
      domain: 'brain',
      description:
          'Generate a JSON Canvas 1.0 board from a Knowledge Graph subgraph.',
      annotations: _safeWrite,
      returnsUntrustedContent: false,
    ),

    // 5. File Studio (5 tools)
    McpToolSpec(
      name: 'kas_file_read',
      domain: 'files',
      description:
          'Read bounded text preview of a file strictly inside VaultRootJail.',
      annotations: _ro,
      returnsUntrustedContent: true,
      inputSchema: {
        'type': 'object',
        'properties': {
          'path': {'type': 'string'},
        },
        'required': ['path'],
      },
    ),
    McpToolSpec(
      name: 'kas_file_create',
      domain: 'files',
      description: 'Create a new file inside VaultRootJail.',
      annotations: _destructive,
      returnsUntrustedContent: false,
    ),
    McpToolSpec(
      name: 'kas_file_write',
      domain: 'files',
      description:
          'Overwrite a file inside VaultRootJail with verified revision snapshot.',
      annotations: _destructive,
      returnsUntrustedContent: false,
      inputSchema: {
        'type': 'object',
        'properties': {
          'path': {'type': 'string'},
          'content': {'type': 'string'},
        },
        'required': ['path', 'content'],
      },
    ),
    McpToolSpec(
      name: 'kas_file_replace',
      domain: 'files',
      description:
          'Replace text inside a VaultRootJail file with Myers diff snapshot.',
      annotations: _destructive,
      returnsUntrustedContent: false,
    ),
    McpToolSpec(
      name: 'kas_file_revisions',
      domain: 'files',
      description: 'List verified SHA-256 revision history of a file.',
      annotations: _ro,
      returnsUntrustedContent: true,
    ),
  ];

  static final Map<String, McpToolSpec> toolsByName = {
    discoverToolsSpec.name: discoverToolsSpec,
    for (final t in canonicalTools) t.name: t,
  };

  /// 6 static MCP resources matching KAS v3.0 contract.
  static const List<McpResourceSpec> staticResources = [
    McpResourceSpec(
      uri: 'kas://vault/summary',
      name: 'Vault Summary',
      description: 'Active vault overview, counts, and health summary.',
      mimeType: 'application/json',
    ),
    McpResourceSpec(
      uri: 'kas://vault/list',
      name: 'Registered Vaults',
      description: 'List of configured KAS vaults.',
      mimeType: 'application/json',
    ),
    McpResourceSpec(
      uri: 'kas://vault/naming-rules',
      name: 'Academic Naming v8 Rules',
      description: 'Active Academic Naming v8 specification.',
      mimeType: 'application/json',
    ),
    McpResourceSpec(
      uri: 'kas://vault/recent-documents',
      name: 'Recent Documents',
      description: 'Most recently updated documents in the active vault.',
      mimeType: 'application/json',
    ),
    McpResourceSpec(
      uri: 'kas://vault/brain-overview',
      name: 'Second Brain Overview',
      description: 'Knowledge Graph metrics, orphans, and ghost topics.',
      mimeType: 'application/json',
    ),
    McpResourceSpec(
      uri: 'kas://vault/security-status',
      name: 'MCP 3-Layer Security Status',
      description: 'Active session policy, IPI audit counters, and jail root.',
      mimeType: 'application/json',
    ),
  ];

  /// 4 MCP resource templates matching KAS v3.0 contract.
  static const List<McpResourceTemplateSpec> resourceTemplates = [
    McpResourceTemplateSpec(
      uriTemplate: 'kas://document/{doc_uid}/chunks',
      name: 'Document Indexed Chunks',
      description:
          'Read indexed text chunks of a document (fenced & IPI-scanned).',
      mimeType: 'text/plain',
    ),
    McpResourceTemplateSpec(
      uriTemplate: 'kas://note/{note_id}',
      name: 'Second Brain Note',
      description: 'Read a Second Brain Markdown note (fenced & IPI-scanned).',
      mimeType: 'text/markdown',
    ),
    McpResourceTemplateSpec(
      uriTemplate: 'kas://file/{rel_path}',
      name: 'Vault File Preview',
      description:
          'Read a file strictly within VaultRootJail (fenced & IPI-scanned).',
      mimeType: 'text/plain',
    ),
    McpResourceTemplateSpec(
      uriTemplate: 'kas://folder/{rel_path}',
      name: 'Vault Folder Listing',
      description: 'List entries under a vault folder path.',
      mimeType: 'application/json',
    ),
  ];

  /// 5 MCP prompts matching KAS v3.0 contract.
  static const List<McpPromptSpec> prompts = [
    McpPromptSpec(
      name: 'kas_academic_literature_review',
      description:
          'Synthesize a structured academic literature review with verbatim citations.',
      arguments: [
        {'name': 'topic', 'required': true},
      ],
    ),
    McpPromptSpec(
      name: 'kas_study_flashcard_pack',
      description:
          'Generate FSRS-4.5 Q::A and cloze flashcards from a vault topic.',
      arguments: [
        {'name': 'topic', 'required': true},
      ],
    ),
    McpPromptSpec(
      name: 'kas_vault_triage_plan',
      description:
          'Audit and propose Academic Naming v8 renames for unorganized files.',
      arguments: [
        {'name': 'folder', 'required': false},
      ],
    ),
    McpPromptSpec(
      name: 'kas_knowledge_gap_analysis',
      description:
          'Analyze Second Brain ghost links, orphans, and missing concept bridges.',
      arguments: [],
    ),
    McpPromptSpec(
      name: 'kas_citation_verification',
      description:
          'Verify BibTeX/DOI metadata and detect uncited claims in a note.',
      arguments: [
        {'name': 'note_id', 'required': true},
      ],
    ),
  ];
}

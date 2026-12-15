import 'dart:convert';
import 'dart:io';

import 'package:args/args.dart';
import 'package:args/command_runner.dart';
import 'package:kas_academic/kas_academic.dart';
import 'package:kas_application/kas_application.dart';
import 'package:kas_brain/kas_brain.dart';
import 'package:kas_core/kas_core.dart';
import 'package:kas_database/kas_database.dart';
import 'package:kas_digitizer/kas_digitizer.dart';
import 'package:kas_domain/kas_domain.dart';
import 'package:kas_ffi/kas_ffi.dart';
import 'package:kas_mcp/kas_mcp.dart';
import 'package:kas_migration/kas_migration.dart';
import 'package:kas_vault/kas_vault.dart';
import 'package:riverpod/riverpod.dart';

/// Runs the KAS NEXT Dart CLI with explicit I/O sinks (testable without global stdout mutation).
///
/// Honors POSIX exit codes (`0` = success, non-zero = error), supports `--vault` / `--kho`,
/// `--json`, and `--engine auto|rust|dart` without pulling any Flutter SDK dependency.
Future<int> runKasCli(
  List<String> args, {
  required StringSink out,
  required StringSink err,
  FileEnginePort? engineOverride,
}) async {
  final runner =
      KasCliRunner(out: out, err: err, engineOverride: engineOverride);
  try {
    final code = await runner.run(args);
    return code ?? 0;
  } on UsageException catch (e) {
    err.writeln(e.message);
    err.writeln(e.usage);
    return 64; // EX_USAGE
  } on Object catch (e) {
    err.writeln('ERROR: ${KasLogRedactor.redact(e.toString())}');
    return 1;
  }
}

final class KasCliRunner extends CommandRunner<int> {
  KasCliRunner({
    required this.out,
    required this.err,
    this.engineOverride,
  }) : super(
          'kas',
          'Karius Academic System (KAS NEXT ${KasBuildInfo.appVersion}) — Full Dart CLI',
        ) {
    argParser
      ..addOption(
        'vault',
        abbr: 'v',
        help: 'Target vault slug (compatible with legacy --kho).',
      )
      ..addOption(
        'kho',
        help: 'Legacy Vietnamese alias for --vault.',
      )
      ..addOption(
        'engine',
        allowed: const ['auto', 'rust', 'dart'],
        defaultsTo: 'auto',
        help:
            'File engine selection (auto prefers Rust FFI, falls back to Dart).',
      )
      ..addFlag(
        'json',
        negatable: false,
        help: 'Emit machine-readable JSON output.',
      );

    addCommand(_VersionCommand(this));
    addCommand(_DoctorCommand(this));
    addCommand(_HashCommand(this));
    addCommand(_DiffCommand(this));
    addCommand(_RegexCommand(this));
    addCommand(_DeepLinkCommand(this));
    addCommand(_MigrateCommand(this));
    addCommand(_DbCheckCommand(this));
    addCommand(_VaultLsCommand(this));
    addCommand(_IndexCommand(this));
    addCommand(_NoteAddCommand(this));
    addCommand(_SearchCommand(this));
    addCommand(_GraphCommand(this));
    addCommand(_McpCommand(this));
    addCommand(_DigitizerCommand(this));
  }

  final StringSink out;
  final StringSink err;
  final FileEnginePort? engineOverride;

  ArgResults? _topLevelResults;

  @override
  Future<int?> runCommand(ArgResults topLevelResults) async {
    _topLevelResults = topLevelResults;
    return super.runCommand(topLevelResults);
  }

  bool get jsonMode => (_topLevelResults?['json'] as bool?) ?? false;

  String? get requestedVaultSlug {
    final v = _topLevelResults?['vault'] as String?;
    final k = _topLevelResults?['kho'] as String?;
    if (v != null && v.trim().isNotEmpty) return v.trim();
    if (k != null && k.trim().isNotEmpty) return k.trim();
    return null;
  }

  ProviderContainer createContainer() {
    final mode = (_topLevelResults?['engine'] as String?) ?? 'auto';
    final FileEnginePort engine;
    if (engineOverride != null) {
      engine = engineOverride!;
    } else if (mode == 'dart') {
      engine = const DartFileEngine();
    } else {
      final created = KasFileEngineFactory.create(preferDart: false);
      if (mode == 'rust' && !created.isNativeBacked) {
        throw const KasNativeFailure(
          'Rust native library libkas_ffi was requested (--engine rust) but could not be loaded.',
          code: 'RUST_ENGINE_UNAVAILABLE',
        );
      }
      engine = created;
    }

    final container = ProviderContainer(
      overrides: [fileEngineProvider.overrideWithValue(engine)],
    );

    final slug = requestedVaultSlug;
    if (slug != null) {
      final current = container.read(activeVaultContextProvider);
      container.read(activeVaultContextProvider.notifier).selectVault(
            VaultContext(
              vaultId: 'cli-$slug',
              slug: slug,
              displayName: slug,
              backendKind: current.backendKind,
              rootLocator: current.rootLocator,
              dataDirPath: current.dataDirPath,
            ),
          );
    }
    return container;
  }

  void writeJson(Map<String, Object?> payload) {
    out.writeln(const JsonEncoder.withIndent('  ').convert(payload));
  }
}

final class _VersionCommand extends Command<int> {
  _VersionCommand(this._cli);
  final KasCliRunner _cli;

  @override
  String get name => 'version';

  @override
  String get description =>
      'Display KAS NEXT version, schema target, and FFI ABI version.';

  @override
  Future<int> run() async {
    final payload = <String, Object?>{
      'app_name': KasBuildInfo.appName,
      'app_version': KasBuildInfo.appVersion,
      'legacy_baseline_version': KasBuildInfo.legacyBaselineVersion,
      'target_schema_version': KasBuildInfo.targetSchemaVersion,
      'ffi_api_version': KasBuildInfo.expectedFfiApiVersion,
      'android_application_id': KasBuildInfo.androidApplicationId,
      'android_version_code': KasBuildInfo.androidVersionCode,
    };
    if (_cli.jsonMode) {
      _cli.writeJson(payload);
    } else {
      _cli.out.writeln(
        '${KasBuildInfo.appName} v${KasBuildInfo.appVersion} '
        '(target schema v${KasBuildInfo.targetSchemaVersion}, FFI v${KasBuildInfo.expectedFfiApiVersion})',
      );
    }
    return 0;
  }
}

final class _DoctorCommand extends Command<int> {
  _DoctorCommand(this._cli);
  final KasCliRunner _cli;

  @override
  String get name => 'doctor';

  @override
  String get description =>
      'Inspect active file engine, FFI status, and vault configuration.';

  @override
  Future<int> run() async {
    final container = _cli.createContainer();
    try {
      final diag = container.read(systemDiagnosticProvider);
      if (_cli.jsonMode) {
        _cli.writeJson(diag.toJson());
      } else {
        _cli.out.writeln('KAS NEXT Doctor');
        _cli.out.writeln(
          '  Version        : ${diag.appVersion} (legacy ${diag.legacyBaselineVersion})',
        );
        _cli.out.writeln('  Target Schema  : v${diag.targetSchemaVersion}');
        _cli.out.writeln(
          '  File Engine    : ${diag.activeEngineName} (native=${diag.isNativeFfiActive}, blake3=${diag.supportsBlake3})',
        );
        _cli.out.writeln(
          '  Active Vault   : ${diag.activeVaultSlug} (${diag.activeVaultBackend.name})',
        );
      }
      return 0;
    } finally {
      container.dispose();
    }
  }
}

final class _HashCommand extends Command<int> {
  _HashCommand(this._cli) {
    argParser.addOption(
      'algo',
      abbr: 'a',
      allowed: const ['sha256', 'blake3', 'both'],
      defaultsTo: 'sha256',
      help: 'Hash algorithm to compute.',
    );
  }

  final KasCliRunner _cli;

  @override
  String get name => 'hash';

  @override
  String get description =>
      'Stream-hash one or more files using Rust FFI or Dart baseline.';

  @override
  Future<int> run() async {
    final paths = argResults?.rest ?? const <String>[];
    if (paths.isEmpty) {
      usageException('Provide at least one file path to hash.');
    }
    final algo = FileHashAlgorithm.fromWireName(argResults!['algo'] as String);
    final container = _cli.createContainer();
    try {
      final useCase = container.read(hashFilesBatchUseCaseProvider);
      final res = await useCase.execute(paths: paths, algorithm: algo);
      final code = res.fold<int>(
        onOk: (report) {
          if (_cli.jsonMode) {
            _cli.writeJson(report.toJson());
          } else {
            for (final entry in report.entries) {
              if (entry.errorCode != null) {
                _cli.err.writeln(
                  'ERR [${entry.errorCode}] ${entry.path}: ${entry.errorMessage}',
                );
              } else {
                final digest = entry.blake3 ?? entry.sha256 ?? '-';
                _cli.out.writeln(
                  '$digest  ${entry.path} (${entry.sizeBytes} bytes, ${report.engineName})',
                );
              }
            }
          }
          return report.failedFiles == 0 ? 0 : 2;
        },
        onErr: (failure) {
          _cli.err.writeln('${failure.code}: ${failure.message}');
          return 1;
        },
      );
      return code;
    } finally {
      container.dispose();
    }
  }
}

final class _DiffCommand extends Command<int> {
  _DiffCommand(this._cli);
  final KasCliRunner _cli;

  @override
  String get name => 'diff';

  @override
  String get description =>
      'Compute bounded line-level diff between two UTF-8 text files.';

  @override
  Future<int> run() async {
    final rest = argResults?.rest ?? const <String>[];
    if (rest.length != 2) {
      usageException('Usage: kas diff <old_file> <new_file>');
    }
    final oldFile = File(rest[0]);
    final newFile = File(rest[1]);
    if (!await oldFile.exists() || !await newFile.exists()) {
      _cli.err.writeln('NOT_FOUND: both input files must exist.');
      return 2;
    }
    final oldText = await oldFile.readAsString();
    final newText = await newFile.readAsString();

    final container = _cli.createContainer();
    try {
      final useCase = container.read(diffTextsUseCaseProvider);
      final res = await useCase.execute(oldText: oldText, newText: newText);
      final code = res.fold<int>(
        onOk: (report) {
          if (_cli.jsonMode) {
            _cli.writeJson(report.toJson());
          } else {
            _cli.out.writeln(
              'Diff (${report.engineName}): +${report.insertions} -${report.deletions} =${report.unchanged}',
            );
            for (final line in report.lines) {
              final prefix = switch (line.kind) {
                DiffOpKind.insert => '+',
                DiffOpKind.delete => '-',
                DiffOpKind.equal => ' ',
              };
              _cli.out.writeln('$prefix${line.text}');
            }
          }
          return 0;
        },
        onErr: (failure) {
          _cli.err.writeln('${failure.code}: ${failure.message}');
          return 1;
        },
      );
      return code;
    } finally {
      container.dispose();
    }
  }
}

final class _RegexCommand extends Command<int> {
  _RegexCommand(this._cli) {
    argParser.addFlag(
      'ignore-case',
      abbr: 'i',
      negatable: false,
      help: 'Case-insensitive matching.',
    );
  }

  final KasCliRunner _cli;

  @override
  String get name => 'regex';

  @override
  String get description =>
      'Linear-time ReDoS-safe regex search over a text file.';

  @override
  Future<int> run() async {
    final rest = argResults?.rest ?? const <String>[];
    if (rest.length != 2) {
      usageException('Usage: kas regex <pattern> <file>');
    }
    final pattern = rest[0];
    final file = File(rest[1]);
    if (!await file.exists()) {
      _cli.err.writeln('NOT_FOUND: ${rest[1]}');
      return 2;
    }
    final content = await file.readAsString();
    final ignoreCase = (argResults?['ignore-case'] as bool?) ?? false;

    final container = _cli.createContainer();
    try {
      final useCase = container.read(searchRegexLinearUseCaseProvider);
      final res = await useCase.execute(
        pattern: pattern,
        haystack: content,
        caseInsensitive: ignoreCase,
      );
      final code = res.fold<int>(
        onOk: (report) {
          if (_cli.jsonMode) {
            _cli.writeJson(report.toJson());
          } else {
            for (final m in report.matches) {
              _cli.out.writeln('${m.lineNumber}: ${m.linePreview}');
            }
            _cli.out.writeln(
                'Matches: ${report.totalMatches} (${report.engineName})');
          }
          return 0;
        },
        onErr: (failure) {
          _cli.err.writeln('${failure.code}: ${failure.message}');
          return 1;
        },
      );
      return code;
    } finally {
      container.dispose();
    }
  }
}

final class _DeepLinkCommand extends Command<int> {
  _DeepLinkCommand(this._cli);
  final KasCliRunner _cli;

  @override
  String get name => 'deeplink';

  @override
  String get description =>
      'Parse and resolve a kas:// deep link into an internal app route.';

  @override
  Future<int> run() async {
    final rest = argResults?.rest ?? const <String>[];
    if (rest.length != 1) {
      usageException('Usage: kas deeplink <kas://...>');
    }
    final container = _cli.createContainer();
    try {
      final useCase = container.read(resolveDeepLinkUseCaseProvider);
      final res = useCase.execute(rest.first);
      final code = res.fold<int>(
        onOk: (link) {
          final route = link.toAppRoute();
          if (_cli.jsonMode) {
            _cli.writeJson({
              'ok': true,
              'route': route,
              'kind': link.runtimeType.toString()
            });
          } else {
            _cli.out.writeln(route);
          }
          return 0;
        },
        onErr: (failure) {
          _cli.err.writeln('${failure.code}: ${failure.message}');
          return 1;
        },
      );
      return code;
    } finally {
      container.dispose();
    }
  }
}

final class _MigrateCommand extends Command<int> {
  _MigrateCommand(this._cli) {
    argParser.addOption(
      'backup-dir',
      help: 'Directory for mandatory SHA-256 verified pre-migration backups.',
    );
  }

  final KasCliRunner _cli;

  @override
  String get name => 'migrate';

  @override
  String get description =>
      'Migrate a legacy KAS SQLite database (v5/v8/v9) to Target Schema v10 with verified backup & integrity check.';

  @override
  Future<int> run() async {
    final rest = argResults?.rest ?? const <String>[];
    if (rest.length != 2) {
      usageException(
        'Usage: kas migrate [--backup-dir <dir>] <source_db> <target_db>',
      );
    }
    final sourceFile = File(rest[0]);
    final targetFile = File(rest[1]);
    final backupDirRaw = argResults?['backup-dir'] as String?;
    final backupDir = backupDirRaw != null && backupDirRaw.trim().isNotEmpty
        ? Directory(backupDirRaw.trim())
        : Directory(
            '${targetFile.parent.path}${Platform.pathSeparator}kas_migration_backups');

    final res = await KasMigrationOrchestrator.migrate(
      sourceDb: sourceFile,
      targetDb: targetFile,
      backupDir: backupDir,
    );
    return res.fold<int>(
      onOk: (summary) {
        if (_cli.jsonMode) {
          _cli.writeJson(summary.toJson());
        } else {
          _cli.out.writeln(
            'Migration PASSED (${summary.elapsedMillis} ms): '
            'v${summary.inventory.sourceSchemaVersion} -> v${summary.integrity.targetSchemaVersion} '
            '(${summary.targetPath})',
          );
          _cli.out
              .writeln('  Backup verified : ${summary.backup.backupFilePath}');
          _cli.out.writeln(
              '  Vector BLOBs    : ${summary.integrity.vectorBlobCount}');
          _cli.out.writeln(
              '  Conflicts kept  : ${summary.integrity.conflicts.items.length}');
        }
        return 0;
      },
      onErr: (failure) {
        _cli.err.writeln('${failure.code}: ${failure.message}');
        return 1;
      },
    );
  }
}

final class _DbCheckCommand extends Command<int> {
  _DbCheckCommand(this._cli);
  final KasCliRunner _cli;

  @override
  String get name => 'db-check';

  @override
  String get description =>
      'Verify SQLite WAL PRAGMAs, schema_migrations, integrity_check, and foreign_key_check on a KAS NEXT DB.';

  @override
  Future<int> run() async {
    final rest = argResults?.rest ?? const <String>[];
    if (rest.length != 1) {
      usageException('Usage: kas db-check <target_db>');
    }
    final dbFile = File(rest.first);
    if (!dbFile.existsSync()) {
      _cli.err.writeln('NOT_FOUND: ${dbFile.path}');
      return 2;
    }
    final db = KasDriftDatabase.openFile(dbFile);
    try {
      final health = await db.runHealthCheck();
      if (_cli.jsonMode) {
        _cli.writeJson(health.toJson());
      } else {
        _cli.out.writeln(
            'KAS DB Check (${dbFile.path}): ${health.isHealthy ? "HEALTHY" : "UNHEALTHY"}');
        _cli.out.writeln(
          '  Schema v${health.userVersion} | journal=${health.journalMode} | '
          'fk=${health.foreignKeysEnabled} | busy_timeout=${health.busyTimeoutMs}ms',
        );
      }
      return health.isHealthy ? 0 : 1;
    } finally {
      await db.close();
    }
  }
}

final class _VaultLsCommand extends Command<int> {
  _VaultLsCommand(this._cli) {
    argParser.addFlag(
      'recursive',
      abbr: 'r',
      negatable: false,
      help: 'List entries recursively inside the vault.',
    );
  }

  final KasCliRunner _cli;

  @override
  String get name => 'vault-ls';

  @override
  String get description =>
      'List files inside a local vault root using LocalFsStorageAdapter (enforces VaultRootJail).';

  @override
  Future<int> run() async {
    final rest = argResults?.rest ?? const <String>[];
    if (rest.isEmpty || rest.length > 2) {
      usageException('Usage: kas vault-ls [-r] <vault_root_dir> [rel_path]');
    }
    final rootDir = Directory(rest[0]);
    if (!rootDir.existsSync()) {
      _cli.err.writeln('NOT_FOUND: ${rootDir.path}');
      return 2;
    }
    final relPath = rest.length == 2 ? rest[1] : '';
    final recursive = (argResults?['recursive'] as bool?) ?? false;
    final adapter = LocalFsStorageAdapter(rootDir);
    final res = await adapter.list(relPath: relPath, recursive: recursive);

    return res.fold<int>(
      onOk: (entries) {
        if (_cli.jsonMode) {
          _cli.writeJson({
            'backend': adapter.backendKind.name,
            'root': adapter.canonicalRootPath,
            'count': entries.length,
            'entries': entries.map((e) => e.toJson()).toList(growable: false),
          });
        } else {
          for (final e in entries) {
            final tag = e.isFolder ? '[DIR] ' : '[FILE]';
            _cli.out.writeln('$tag ${e.relPath} (${e.sizeBytes} bytes)');
          }
        }
        return 0;
      },
      onErr: (failure) {
        _cli.err.writeln('${failure.code}: ${failure.message}');
        return 1;
      },
    );
  }
}

final class _IndexCommand extends Command<int> {
  _IndexCommand(this._cli);
  final KasCliRunner _cli;

  @override
  String get name => 'index';

  @override
  String get description =>
      'Index a local vault directory into a KAS NEXT SQLite v10 database (with R-01 safe relink).';

  @override
  Future<int> run() async {
    final rest = argResults?.rest ?? const <String>[];
    if (rest.length != 2) {
      usageException('Usage: kas index <vault_dir> <db_path>');
    }
    final vaultDir = Directory(rest[0]);
    if (!vaultDir.existsSync()) {
      _cli.err.writeln('NOT_FOUND: ${vaultDir.path}');
      return 2;
    }
    final db = KasDriftDatabase.openFile(File(rest[1]));
    try {
      final indexer = AcademicVaultIndexer(
        db: db,
        adapter: LocalFsStorageAdapter(vaultDir),
      );
      final res = await indexer.indexVault();
      return res.fold<int>(
        onOk: (report) {
          if (_cli.jsonMode) {
            _cli.writeJson(report.toJson());
          } else {
            _cli.out.writeln(
              'Indexed ${report.filesIndexed} files, ${report.foldersIndexed} folders '
              '(new=${report.newDocumentsCreated}, relinked_sha=${report.relinkedBySha256}, missing=${report.markedMissing})',
            );
          }
          return 0;
        },
        onErr: (f) {
          _cli.err.writeln('${f.code}: ${f.message}');
          return 1;
        },
      );
    } finally {
      await db.close();
    }
  }
}

final class _NoteAddCommand extends Command<int> {
  _NoteAddCommand(this._cli);
  final KasCliRunner _cli;

  @override
  String get name => 'note-add';

  @override
  String get description =>
      'Create a Second Brain note in a KAS NEXT SQLite v10 database (indexes FTS5, wikilinks & FSRS cards).';

  @override
  Future<int> run() async {
    final rest = argResults?.rest ?? const <String>[];
    if (rest.length != 3) {
      usageException('Usage: kas note-add <db_path> <title> <body_md>');
    }
    final db = KasDriftDatabase.openFile(File(rest[0]));
    try {
      final brain = KnowledgeGraphEngine(db);
      final res = await brain.saveNote(
        title: rest[1],
        bodyMd: rest[2],
        syncFlashcards: true,
      );
      return res.fold<int>(
        onOk: (note) {
          if (_cli.jsonMode) {
            _cli.writeJson(note.toJson());
          } else {
            _cli.out.writeln('Saved note ${note.noteId}: ${note.title}');
          }
          return 0;
        },
        onErr: (f) {
          _cli.err.writeln('${f.code}: ${f.message}');
          return 1;
        },
      );
    } finally {
      await db.close();
    }
  }
}

final class _SearchCommand extends Command<int> {
  _SearchCommand(this._cli);
  final KasCliRunner _cli;

  @override
  String get name => 'search';

  @override
  String get description =>
      'Unified Vietnamese FTS5 search across indexed documents and Second Brain notes.';

  @override
  Future<int> run() async {
    final rest = argResults?.rest ?? const <String>[];
    if (rest.length != 2) {
      usageException('Usage: kas search <db_path> <query>');
    }
    final dbFile = File(rest[0]);
    if (!dbFile.existsSync()) {
      _cli.err.writeln('NOT_FOUND: ${dbFile.path}');
      return 2;
    }
    final db = KasDriftDatabase.openFile(dbFile);
    try {
      final lib = AcademicLibraryService(db);
      final brain = KnowledgeGraphEngine(db);
      final query = rest[1];
      final docs = await lib.listDocuments(searchQuery: query);
      final noteIds = await db.searchNoteIdsFts(query);
      final notes = <BrainNoteRecord>[];
      for (final nid in noteIds) {
        final r = await brain.getNote(nid);
        if (r.isOk) notes.add(r.valueOrNull!);
      }
      if (_cli.jsonMode) {
        _cli.writeJson({
          'query': query,
          'documents': docs.map((d) => d.toJson()).toList(growable: false),
          'notes': notes.map((n) => n.toJson()).toList(growable: false),
        });
      } else {
        _cli.out.writeln(
            'Documents (${docs.length}): ${docs.map((d) => d.name).join(", ")}');
        _cli.out.writeln(
            'Notes (${notes.length}): ${notes.map((n) => n.title).join(", ")}');
      }
      return 0;
    } finally {
      await db.close();
    }
  }
}

final class _GraphCommand extends Command<int> {
  _GraphCommand(this._cli);
  final KasCliRunner _cli;

  @override
  String get name => 'graph';

  @override
  String get description =>
      'Analyze the Second Brain Knowledge Graph (PageRank hubs, orphans, dead-ends, ghost topics).';

  @override
  Future<int> run() async {
    final rest = argResults?.rest ?? const <String>[];
    if (rest.length != 1) {
      usageException('Usage: kas graph <db_path>');
    }
    final dbFile = File(rest.first);
    if (!dbFile.existsSync()) {
      _cli.err.writeln('NOT_FOUND: ${dbFile.path}');
      return 2;
    }
    final db = KasDriftDatabase.openFile(dbFile);
    try {
      final report = await KnowledgeGraphEngine(db).analyzeGraph();
      if (_cli.jsonMode) {
        _cli.writeJson(report.toJson());
      } else {
        _cli.out.writeln(
          'Graph: ${report.totalNotes} notes, ${report.totalLinks} links, '
          '${report.orphanNoteIds.length} orphans, ${report.ghostTopics.length} ghost topics',
        );
      }
      return 0;
    } finally {
      await db.close();
    }
  }
}

final class _McpCommand extends Command<int> {
  _McpCommand(this._cli) {
    addSubcommand(_McpConfigSubcommand(_cli));
    addSubcommand(_McpServeSubcommand(_cli));
  }

  final KasCliRunner _cli;

  @override
  String get name => 'mcp';

  @override
  String get description =>
      'MCP 2026-07-28 server and 1-click IDE client configuration (Antigravity / Cursor / Claude Desktop).';
}

final class _McpConfigSubcommand extends Command<int> {
  _McpConfigSubcommand(this._cli) {
    argParser.addOption(
      'policy',
      allowed: const ['read_only', 'safe_write', 'full_access'],
      defaultsTo: 'read_only',
      help: 'Initial MCP capability policy (default: read_only).',
    );
  }

  final KasCliRunner _cli;

  @override
  String get name => 'config';

  @override
  String get description =>
      'Print 1-click MCP JSON configuration for Antigravity / Cursor / Claude Desktop.';

  @override
  Future<int> run() async {
    final policy = McpPolicyMode.parse(argResults?['policy'] as String?);
    final config = KasMcpServer.generateClientConfig(
      kasExecutablePath: Platform.resolvedExecutable,
      vaultSlug: _cli.requestedVaultSlug,
      policy: policy,
    );
    _cli.writeJson(config);
    return 0;
  }
}

final class _McpServeSubcommand extends Command<int> {
  _McpServeSubcommand(this._cli) {
    argParser
      ..addFlag(
        'stdio',
        defaultsTo: true,
        help:
            'Serve MCP 2026-07-28 over stdin/stdout (NDJSON & LSP Content-Length).',
      )
      ..addOption(
        'policy',
        allowed: const ['read_only', 'safe_write', 'full_access'],
        defaultsTo: 'read_only',
        help: 'Initial MCP capability policy (default: read_only).',
      );
  }

  final KasCliRunner _cli;

  @override
  String get name => 'serve';

  @override
  String get description =>
      'Run the MCP 2026-07-28 server for a local vault (stdio transport).';

  @override
  Future<int> run() async {
    final rest = argResults?.rest ?? const <String>[];
    if (rest.length != 2) {
      usageException(
          'Usage: kas mcp serve [--policy read_only] <db_path> <vault_root>');
    }
    final dbFile = File(rest[0]);
    final vaultRoot = Directory(rest[1]);
    if (!vaultRoot.existsSync()) {
      _cli.err.writeln('NOT_FOUND: ${vaultRoot.path}');
      return 2;
    }
    final policy = McpPolicyMode.parse(argResults?['policy'] as String?);
    final db = KasDriftDatabase.openFile(dbFile);
    try {
      final server = KasMcpServer(
        db: db,
        vaultRoot: vaultRoot,
        vaultName: _cli.requestedVaultSlug ?? 'default',
      );
      final transport = McpStdioTransport(
        server: server,
        initialPolicy: policy,
      );
      await transport.serveStream(input: stdin, output: stdout);
      return 0;
    } finally {
      await db.close();
    }
  }
}

String _resolveDigitizerWorkerScript(String? explicitPath) {
  if (explicitPath != null && explicitPath.trim().isNotEmpty) {
    return explicitPath.trim();
  }
  final envPath = Platform.environment['KAS_DIGITIZER_WORKER'];
  if (envPath != null && envPath.trim().isNotEmpty) {
    return envPath.trim();
  }
  for (final candidate in const [
    'scripts/kas_digitizer_worker.py',
    '../../scripts/kas_digitizer_worker.py',
  ]) {
    if (File(candidate).existsSync()) return candidate;
  }
  return 'scripts/kas_digitizer_worker.py';
}

final class _DigitizerCommand extends Command<int> {
  _DigitizerCommand(KasCliRunner cli) {
    addSubcommand(_DigitizerEnginesSubcommand(cli));
    addSubcommand(_DigitizerBudgetSubcommand(cli));
    addSubcommand(_DigitizerPlanSubcommand(cli));
    addSubcommand(_DigitizerRunSubcommand(cli));
    addSubcommand(_DigitizerExportSubcommand(cli));
    addSubcommand(_DigitizerInspectProjectSubcommand(cli));
    addSubcommand(_DigitizerDiffProjectSubcommand(cli));
    addSubcommand(_DigitizerReplaySubcommand(cli));
    addSubcommand(_DigitizerEvolveSubcommand(cli));
  }

  @override
  String get name => 'digitizer';

  @override
  List<String> get aliases => const ['studio', 'sohoa'];

  @override
  String get description =>
      'KAS Digitizer Studio CLI (Canonical IR v2.2, Token Budget, IPLCP Snapshot & Python Worker v2).';
}

final class _DigitizerEnginesSubcommand extends Command<int> {
  _DigitizerEnginesSubcommand(this._cli) {
    argParser.addOption(
      'worker-script',
      help: 'Optional path to scripts/kas_digitizer_worker.py.',
    );
  }

  final KasCliRunner _cli;

  @override
  String get name => 'engines';

  @override
  String get description =>
      'Handshake with Python Digitizer Worker v2 and inspect available engines.';

  @override
  Future<int> run() async {
    final script =
        _resolveDigitizerWorkerScript(argResults?['worker-script'] as String?);
    final client = PythonDigitizerWorkerClient(
      pythonExecutable: Platform.isWindows ? 'python' : 'python3',
      workerScriptPath: script,
    );
    try {
      final hs = await client.startAndHandshake();
      if (hs.isErr) {
        _cli.err.writeln('ERROR: ${hs.failureOrNull}');
        return 1;
      }
      final caps = hs.valueOrNull!;
      if (_cli.jsonMode) {
        _cli.writeJson(caps.toJson());
      } else {
        _cli.out.writeln(
          'Worker: ${caps.workerName} (protocol v${caps.protocolVersion}, IR v${caps.canonicalIrVersion}, egress=${caps.egressDefault})',
        );
        _cli.out.writeln('Pipelines: ${caps.supportedPipelines.join(', ')}');
      }
      return 0;
    } finally {
      await client.stop();
    }
  }
}

final class _DigitizerBudgetSubcommand extends Command<int> {
  _DigitizerBudgetSubcommand(this._cli) {
    argParser
      ..addOption('chars', defaultsTo: '10000', help: 'Estimated characters.')
      ..addOption('pages', defaultsTo: '10', help: 'Page count.')
      ..addOption('media', defaultsTo: '0', help: 'Non-verbal media count.')
      ..addOption(
        'edition',
        allowed: const ['compact', 'normal', 'advanced'],
        defaultsTo: 'normal',
      )
      ..addOption(
        'source-kind',
        allowed: const [
          'pdf_text',
          'pdf_scan',
          'handwriting',
          'audio',
          'video',
          'office',
        ],
        defaultsTo: 'pdf_text',
      );
  }

  final KasCliRunner _cli;

  @override
  String get name => 'budget';

  @override
  String get description =>
      'Deterministically estimate token budget and single- vs multi-agent orchestration.';

  @override
  Future<int> run() async {
    final plan = TokenBudgetEstimator.estimate(
      estimatedChars: int.tryParse(argResults?['chars'] as String? ?? '') ?? 0,
      pageCount: int.tryParse(argResults?['pages'] as String? ?? '') ?? 1,
      mediaAssetCount: int.tryParse(argResults?['media'] as String? ?? '') ?? 0,
      edition: (argResults?['edition'] as String?) ?? 'normal',
      sourceKind: (argResults?['source-kind'] as String?) ?? 'pdf_text',
    );
    if (_cli.jsonMode) {
      _cli.writeJson(plan.toJson());
    } else {
      _cli.out.writeln(
        'Mode=${plan.orchestrationMode} | Units=${plan.recommendedUnits} | TotalTokens=${plan.totalTokensWithMargin}',
      );
    }
    return 0;
  }
}

final class _DigitizerRunSubcommand extends Command<int> {
  _DigitizerRunSubcommand(this._cli) {
    argParser
      ..addOption(
        'pipeline',
        allowed: const ['ocr', 'htr', 'asr', 'vad'],
        defaultsTo: 'ocr',
      )
      ..addOption('lang', defaultsTo: 'vi')
      ..addOption('vault-root',
          help: 'Enforce VaultRootJail inside this directory.')
      ..addOption(
        'project-dir',
        help:
            'Optional project archive dir for unit IR + IPLCP 04_source_code_snapshot/.',
      )
      ..addOption(
        'worker-script',
        help: 'Optional path to scripts/kas_digitizer_worker.py.',
      )
      ..addFlag(
        'allow-cloud-egress',
        negatable: false,
        defaultsTo: false,
        help:
            'Explicit opt-in for cloud Vision/Audio egress (default: offline).',
      );
  }

  final KasCliRunner _cli;

  @override
  String get name => 'run';

  @override
  String get description =>
      'Run end-to-end digitization through Python Worker v2 and emit Canonical IR v2.2.';

  @override
  Future<int> run() async {
    final rest = argResults?.rest ?? const <String>[];
    if (rest.length != 1) {
      usageException(
        'Usage: kas digitizer run [--pipeline ocr] [--vault-root <dir>] [--project-dir <dir>] <source_path>',
      );
    }
    final script =
        _resolveDigitizerWorkerScript(argResults?['worker-script'] as String?);
    final client = PythonDigitizerWorkerClient(
      pythonExecutable: Platform.isWindows ? 'python' : 'python3',
      workerScriptPath: script,
    );
    try {
      final hs = await client.startAndHandshake();
      if (hs.isErr) {
        _cli.err.writeln('ERROR: ${hs.failureOrNull}');
        return 1;
      }
      final res = await client.runJobV22(
        sourcePath: rest.single,
        pipeline: DigitizerPipelineKind.fromWireName(
          (argResults?['pipeline'] as String?) ?? 'ocr',
        ),
        language: (argResults?['lang'] as String?) ?? 'vi',
        vaultRoot: argResults?['vault-root'] as String?,
        projectDir: argResults?['project-dir'] as String?,
        deliveryChannel: 'kas_cli',
        allowCloudEgress: (argResults?['allow-cloud-egress'] as bool?) ?? false,
      );
      return res.fold<int>(
        onOk: (out) {
          if (_cli.jsonMode) {
            _cli.writeJson(out.toJson());
          } else {
            _cli.out.writeln(
              'Job=${out.jobId} | Engine=${out.engineName} | IR=${out.irV22.irVersion} | Blocks=${out.irV22.allBlocks.length}',
            );
          }
          return 0;
        },
        onErr: (f) {
          _cli.err.writeln('ERROR [${f.code}]: ${f.message}');
          return f is KasPermissionFailure ? 13 : 1;
        },
      );
    } finally {
      await client.stop();
    }
  }
}

final class _DigitizerPlanSubcommand extends Command<int> {
  _DigitizerPlanSubcommand(this._cli) {
    argParser
      ..addOption(
        'edition',
        allowed: const ['compact', 'normal', 'advanced'],
        defaultsTo: 'normal',
      )
      ..addOption(
        'source-kind',
        allowed: const [
          'pdf_text',
          'pdf_scan',
          'handwriting',
          'audio',
          'video',
          'office',
        ],
        defaultsTo: 'pdf_text',
      )
      ..addOption('pages', defaultsTo: '1', help: 'Estimated page count.')
      ..addOption(
        'outputs',
        defaultsTo: 'docx,pdf,pptx',
        help: 'Comma-separated output formats.',
      );
  }

  final KasCliRunner _cli;

  @override
  String get name => 'plan';

  @override
  String get description =>
      'Compute progressive skill selection and bounded orchestration plan (R3 / ADR-016).';

  @override
  Future<int> run() async {
    final outputs = ((argResults?['outputs'] as String?) ?? 'docx,pdf')
        .split(',')
        .map((e) => e.trim())
        .where((e) => e.isNotEmpty)
        .toList(growable: false);
    final plan = SkillRuntimeRouter.route(
      edition: (argResults?['edition'] as String?) ?? 'normal',
      sourceKind: (argResults?['source-kind'] as String?) ?? 'pdf_text',
      outputFormats: outputs,
      pageCount: int.tryParse(argResults?['pages'] as String? ?? '') ?? 1,
    );
    if (_cli.jsonMode) {
      _cli.writeJson(plan.toJson());
    } else {
      _cli.out.writeln(
        'Edition=${plan.edition} | Mode=${plan.orchestrationMode} | Skills=${plan.selectedSkillIds.length} | Savings=${(plan.estimatedSavingsRatio * 100).toStringAsFixed(1)}%',
      );
      _cli.out.writeln('Selected: ${plan.selectedSkillIds.join(', ')}');
    }
    return 0;
  }
}

final class _DigitizerExportSubcommand extends Command<int> {
  _DigitizerExportSubcommand(this._cli) {
    argParser
      ..addOption('formats', defaultsTo: 'docx,pdf,pptx,md')
      ..addOption(
        'products',
        defaultsTo: 'second_brain_fsrs,outline,exam_bank,mindmap,video_script',
      )
      ..addOption('base-name', defaultsTo: 'tai_lieu_chuan_hoa')
      ..addOption('vault-root',
          help: 'Enforce VaultRootJail inside this directory.')
      ..addOption('worker-script',
          help: 'Optional path to kas_digitizer_worker.py.');
  }

  final KasCliRunner _cli;

  @override
  String get name => 'export';

  @override
  String get description =>
      'Export Canonical IR v2.2 into Stage 3A (.docx/.pdf/.pptx/.md) & Stage 3B study products.';

  @override
  Future<int> run() async {
    final rest = argResults?.rest ?? const <String>[];
    if (rest.length != 2) {
      usageException(
        'Usage: kas digitizer export [--formats docx,pdf,pptx,md] [--products ...] <ir_json_path> <output_dir>',
      );
    }
    final formats = ((argResults?['formats'] as String?) ?? 'docx,pdf,pptx,md')
        .split(',')
        .map((e) => e.trim())
        .where((e) => e.isNotEmpty)
        .toList(growable: false);
    final products = ((argResults?['products'] as String?) ??
            'second_brain_fsrs,outline,exam_bank,mindmap,video_script')
        .split(',')
        .map((e) => e.trim())
        .where((e) => e.isNotEmpty)
        .toList(growable: false);
    final script =
        _resolveDigitizerWorkerScript(argResults?['worker-script'] as String?);
    final client = PythonDigitizerWorkerClient(
      pythonExecutable: Platform.isWindows ? 'python' : 'python3',
      workerScriptPath: script,
    );
    try {
      final hs = await client.startAndHandshake();
      if (hs.isErr) {
        _cli.err.writeln('ERROR: ${hs.failureOrNull}');
        return 1;
      }
      final res = await client.buildOutputs(
        irPath: rest[0],
        outputDir: rest[1],
        vaultRoot: argResults?['vault-root'] as String?,
        baseName: (argResults?['base-name'] as String?) ?? 'tai_lieu_chuan_hoa',
        formats: formats,
        products: products,
      );
      return res.fold<int>(
        onOk: (data) {
          if (_cli.jsonMode) {
            _cli.writeJson(data);
          } else {
            final s3b = data['stage_3b'] as Map<String, dynamic>? ?? const {};
            _cli.out.writeln(
              'Export ok=${data['ok']} | ProvenanceCoverage=${s3b['provenance_coverage']}',
            );
          }
          return (data['ok'] == true) ? 0 : 1;
        },
        onErr: (f) {
          _cli.err.writeln('ERROR [${f.code}]: ${f.message}');
          return f is KasPermissionFailure ? 13 : 1;
        },
      );
    } finally {
      await client.stop();
    }
  }
}

final class _DigitizerInspectProjectSubcommand extends Command<int> {
  _DigitizerInspectProjectSubcommand(this._cli) {
    argParser
      ..addOption('vault-root',
          help: 'Enforce VaultRootJail inside this directory.')
      ..addOption('worker-script',
          help: 'Optional path to kas_digitizer_worker.py.');
  }

  final KasCliRunner _cli;

  @override
  String get name => 'inspect-project';

  @override
  String get description =>
      'Audit IPLCP 04_source_code_snapshot/ SHA-256 integrity, redaction cleanliness & units.';

  @override
  Future<int> run() async {
    final rest = argResults?.rest ?? const <String>[];
    if (rest.length != 1) {
      usageException(
        'Usage: kas digitizer inspect-project [--vault-root <dir>] <project_dir>',
      );
    }
    final client = PythonDigitizerWorkerClient(
      pythonExecutable: Platform.isWindows ? 'python' : 'python3',
      workerScriptPath: _resolveDigitizerWorkerScript(
          argResults?['worker-script'] as String?),
    );
    try {
      final hs = await client.startAndHandshake();
      if (hs.isErr) {
        _cli.err.writeln('ERROR: ${hs.failureOrNull}');
        return 1;
      }
      final res = await client.inspectProject(
        projectDir: rest.first,
        vaultRoot: argResults?['vault-root'] as String?,
      );
      return res.fold<int>(
        onOk: (data) {
          if (_cli.jsonMode) {
            _cli.writeJson(data);
          } else {
            _cli.out.writeln(
              'Project=${data['project_id']} | ok=${data['ok']} | verified=${data['files_verified']} | redaction_clean=${data['redaction_clean']}',
            );
          }
          return (data['ok'] == true) ? 0 : 1;
        },
        onErr: (f) {
          _cli.err.writeln('ERROR [${f.code}]: ${f.message}');
          return f is KasPermissionFailure ? 13 : 1;
        },
      );
    } finally {
      await client.stop();
    }
  }
}

final class _DigitizerDiffProjectSubcommand extends Command<int> {
  _DigitizerDiffProjectSubcommand(this._cli) {
    argParser
      ..addOption('vault-root',
          help: 'Enforce VaultRootJail inside this directory.')
      ..addOption('worker-script',
          help: 'Optional path to kas_digitizer_worker.py.');
  }

  final KasCliRunner _cli;

  @override
  String get name => 'diff-project';

  @override
  String get description =>
      'Compare a project IPLCP snapshot subprograms against the current digitizer_ssot baseline.';

  @override
  Future<int> run() async {
    final rest = argResults?.rest ?? const <String>[];
    if (rest.length != 1) {
      usageException(
        'Usage: kas digitizer diff-project [--vault-root <dir>] <project_dir>',
      );
    }
    final client = PythonDigitizerWorkerClient(
      pythonExecutable: Platform.isWindows ? 'python' : 'python3',
      workerScriptPath: _resolveDigitizerWorkerScript(
          argResults?['worker-script'] as String?),
    );
    try {
      final hs = await client.startAndHandshake();
      if (hs.isErr) {
        _cli.err.writeln('ERROR: ${hs.failureOrNull}');
        return 1;
      }
      final res = await client.diffProject(
        projectDir: rest.first,
        vaultRoot: argResults?['vault-root'] as String?,
      );
      return res.fold<int>(
        onOk: (data) {
          if (_cli.jsonMode) {
            _cli.writeJson(data);
          } else {
            _cli.out.writeln(
              'Compared=${data['compared_files']} | modified=${data['modified_count']} | ssot=${data['project_ssot_version']}->${data['current_ssot_version']}',
            );
          }
          return (data['ok'] == true) ? 0 : 1;
        },
        onErr: (f) {
          _cli.err.writeln('ERROR [${f.code}]: ${f.message}');
          return f is KasPermissionFailure ? 13 : 1;
        },
      );
    } finally {
      await client.stop();
    }
  }
}

final class _DigitizerReplaySubcommand extends Command<int> {
  _DigitizerReplaySubcommand(this._cli) {
    argParser
      ..addOption('vault-root',
          help: 'Enforce VaultRootJail inside this directory.')
      ..addOption('worker-script',
          help: 'Optional path to kas_digitizer_worker.py.');
  }

  final KasCliRunner _cli;

  @override
  String get name => 'replay';

  @override
  String get description =>
      'Deterministically replay a project archive from its preserved IR v2.2 & lexicon delta.';

  @override
  Future<int> run() async {
    final rest = argResults?.rest ?? const <String>[];
    if (rest.length != 2) {
      usageException(
        'Usage: kas digitizer replay [--vault-root <dir>] <project_dir> <output_dir>',
      );
    }
    final client = PythonDigitizerWorkerClient(
      pythonExecutable: Platform.isWindows ? 'python' : 'python3',
      workerScriptPath: _resolveDigitizerWorkerScript(
          argResults?['worker-script'] as String?),
    );
    try {
      final hs = await client.startAndHandshake();
      if (hs.isErr) {
        _cli.err.writeln('ERROR: ${hs.failureOrNull}');
        return 1;
      }
      final res = await client.replayProject(
        projectDir: rest[0],
        outputDir: rest[1],
        vaultRoot: argResults?['vault-root'] as String?,
      );
      return res.fold<int>(
        onOk: (data) {
          if (_cli.jsonMode) {
            _cli.writeJson(data);
          } else {
            _cli.out.writeln(
              'Replay ok=${data['ok']} | units=${data['units_replayed']} | replay_fpr=${data['replay_fpr']}',
            );
          }
          return (data['ok'] == true) ? 0 : 1;
        },
        onErr: (f) {
          _cli.err.writeln('ERROR [${f.code}]: ${f.message}');
          return f is KasPermissionFailure ? 13 : 1;
        },
      );
    } finally {
      await client.stop();
    }
  }
}

final class _DigitizerEvolveSubcommand extends Command<int> {
  _DigitizerEvolveSubcommand(this._cli) {
    argParser
      ..addOption('store-dir',
          help: 'Optional vault-local evolution store directory for proposals.')
      ..addOption('vault-root',
          help: 'Enforce VaultRootJail inside this directory.')
      ..addOption('worker-script',
          help: 'Optional path to kas_digitizer_worker.py.');
  }

  final KasCliRunner _cli;

  @override
  String get name => 'evolve';

  @override
  String get description =>
      'Harvest redacted 05_evolution_packet telemetry and stage governed Tier 2–4 draft proposals.';

  @override
  Future<int> run() async {
    final rest = argResults?.rest ?? const <String>[];
    if (rest.isEmpty) {
      usageException(
        'Usage: kas digitizer evolve [--store-dir <dir>] [--vault-root <dir>] <project_dir> [more_project_dirs...]',
      );
    }
    final client = PythonDigitizerWorkerClient(
      pythonExecutable: Platform.isWindows ? 'python' : 'python3',
      workerScriptPath: _resolveDigitizerWorkerScript(
          argResults?['worker-script'] as String?),
    );
    try {
      final hs = await client.startAndHandshake();
      if (hs.isErr) {
        _cli.err.writeln('ERROR: ${hs.failureOrNull}');
        return 1;
      }
      final res = await client.evolveHarvest(
        projectDirs: rest,
        storeDir: argResults?['store-dir'] as String?,
        vaultRoot: argResults?['vault-root'] as String?,
      );
      return res.fold<int>(
        onOk: (data) {
          if (_cli.jsonMode) {
            _cli.writeJson(data);
          } else {
            final h = data['harvest'] as Map<String, dynamic>? ?? const {};
            final props =
                data['created_proposals'] as List<dynamic>? ?? const [];
            _cli.out.writeln(
              'Harvested packets=${h['packets_loaded']} | avg_fpr=${h['avg_fpr']} | proposals=${props.length}',
            );
          }
          return 0;
        },
        onErr: (f) {
          _cli.err.writeln('ERROR [${f.code}]: ${f.message}');
          return f is KasPermissionFailure ? 13 : 1;
        },
      );
    } finally {
      await client.stop();
    }
  }
}

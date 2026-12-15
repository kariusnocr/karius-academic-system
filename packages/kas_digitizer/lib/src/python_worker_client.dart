import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:kas_core/kas_core.dart';
import 'package:kas_domain/kas_domain.dart';

import 'canonical_ir_v22.dart';
import 'digitizer_ir.dart';

final class WorkerCapabilities {
  const WorkerCapabilities({
    required this.protocolVersion,
    required this.workerName,
    required this.pythonVersion,
    required this.supportedPipelines,
    required this.legacyStudioAvailable,
    this.canonicalIrVersion = '2.2.0',
    this.egressDefault = 'offline',
    this.enginesSummary = const <String, Object?>{},
  });

  final int protocolVersion;
  final String workerName;
  final String pythonVersion;
  final List<String> supportedPipelines;
  final bool legacyStudioAvailable;
  final String canonicalIrVersion;
  final String egressDefault;
  final Map<String, Object?> enginesSummary;

  Map<String, Object?> toJson() => {
        'protocol_version': protocolVersion,
        'worker_name': workerName,
        'python_version': pythonVersion,
        'supported_pipelines': supportedPipelines,
        'legacy_studio_available': legacyStudioAvailable,
        'canonical_ir_version': canonicalIrVersion,
        'egress_default': egressDefault,
        'engines_summary': enginesSummary,
      };
}

final class DigitizerProgressEvent {
  const DigitizerProgressEvent({
    required this.jobId,
    required this.stage,
    required this.percent,
    required this.message,
    this.timestamp,
  });

  final String jobId;
  final String stage;
  final int percent;
  final String message;
  final String? timestamp;

  static DigitizerProgressEvent fromJson(Map<String, dynamic> map) =>
      DigitizerProgressEvent(
        jobId: (map['job_id'] as String?) ?? '',
        stage: (map['stage'] as String?) ?? 'running',
        percent: (map['percent'] as num?)?.toInt() ?? 0,
        message: (map['message'] as String?) ?? '',
        timestamp: map['timestamp'] as String?,
      );
}

final class DigitizerJobV22Result {
  const DigitizerJobV22Result({
    required this.jobId,
    required this.engineName,
    required this.irV22,
    required this.legacyIrV20,
    this.warnings = const <String>[],
    this.snapshotManifest,
  });

  final String jobId;
  final String engineName;
  final CanonicalIrV22 irV22;
  final DigitizerDocumentIr legacyIrV20;
  final List<String> warnings;
  final Map<String, Object?>? snapshotManifest;

  Map<String, Object?> toJson() => {
        'job_id': jobId,
        'engine': engineName,
        'ir_v22': irV22.toJson(),
        'warnings': warnings,
        if (snapshotManifest != null) 'snapshot_manifest': snapshotManifest,
      };
}

/// Out-of-process stdio JSON-RPC 2.0 client for the Python Compatibility Worker (`ADR-013` Pha 1 + `ADR-016` R1).
///
/// Guarantees:
/// - Versioned protocol handshake (`expectedProtocolVersion = 2`)
/// - Streaming progress notifications (`digitizer.progress`)
/// - VaultRootJail parameter propagation & Zero-Silent-Egress (`allowCloudEgress = false` default)
/// - Process crash isolation, timeout & cooperative cancellation support
/// - Strict secret redaction on captured stderr logs (`KasLogRedactor`)
final class PythonDigitizerWorkerClient {
  PythonDigitizerWorkerClient({
    required this.pythonExecutable,
    required this.workerScriptPath,
    this.defaultTimeout = const Duration(seconds: 60),
  });

  static const int expectedProtocolVersion = 2;

  final String pythonExecutable;
  final String workerScriptPath;
  final Duration defaultTimeout;

  Process? _process;
  StreamSubscription<String>? _stdoutSub;
  StreamSubscription<String>? _stderrSub;
  int _nextId = 1;
  final Map<int, Completer<Map<String, dynamic>>> _pending = {};
  final List<String> _redactedStderrTail = [];
  final StreamController<DigitizerProgressEvent> _progressController =
      StreamController<DigitizerProgressEvent>.broadcast();

  bool get isRunning => _process != null;
  List<String> get redactedStderrTail =>
      List<String>.unmodifiable(_redactedStderrTail);
  Stream<DigitizerProgressEvent> get progressStream =>
      _progressController.stream;

  Future<Result<WorkerCapabilities>> startAndHandshake() async {
    if (!File(workerScriptPath).existsSync()) {
      return Err(
        KasNotFoundFailure(
          'Digitizer worker script not found: $workerScriptPath',
        ),
      );
    }
    try {
      final proc = await Process.start(
        pythonExecutable,
        ['-u', workerScriptPath],
        environment: {'PYTHONDONTWRITEBYTECODE': '1'},
      );
      _process = proc;

      _stdoutSub = proc.stdout
          .transform(utf8.decoder)
          .transform(const LineSplitter())
          .listen(_handleStdoutLine);

      _stderrSub = proc.stderr
          .transform(utf8.decoder)
          .transform(const LineSplitter())
          .listen((line) {
        _redactedStderrTail.add(KasLogRedactor.redact(line));
        if (_redactedStderrTail.length > 50) {
          _redactedStderrTail.removeAt(0);
        }
      });

      unawaited(
        proc.exitCode.then((code) {
          _failAllPending(
            KasNativeFailure(
              'Python digitizer worker exited unexpectedly (code=$code)',
              code: 'WORKER_EXITED',
            ),
          );
          _process = null;
        }),
      );

      final pingRes = await _call('worker.ping', const {});
      if (pingRes.isErr) return Err(pingRes.failureOrNull!);
      final data = pingRes.valueOrNull!;
      final protoVer = (data['protocol_version'] as num?)?.toInt() ?? 0;
      if (protoVer != expectedProtocolVersion) {
        await stop();
        return Err(
          KasNativeFailure(
            'Worker protocol mismatch: expected v$expectedProtocolVersion, got v$protoVer',
            code: 'WORKER_PROTOCOL_MISMATCH',
          ),
        );
      }

      return Ok(
        WorkerCapabilities(
          protocolVersion: protoVer,
          workerName:
              (data['worker_name'] as String?) ?? 'kas_digitizer_worker',
          pythonVersion: (data['python_version'] as String?) ?? 'unknown',
          supportedPipelines: (data['supported_pipelines'] as List<dynamic>? ??
                  const <dynamic>[])
              .map((e) => e.toString())
              .toList(growable: false),
          legacyStudioAvailable:
              (data['legacy_studio_available'] as bool?) ?? false,
          canonicalIrVersion:
              (data['canonical_ir_version'] as String?) ?? '2.2.0',
          egressDefault: (data['egress_default'] as String?) ?? 'offline',
          enginesSummary: Map<String, Object?>.from(
            data['engines_summary'] as Map<Object?, Object?>? ??
                const <Object?, Object?>{},
          ),
        ),
      );
    } on Object catch (e) {
      return Err(
        KasNativeFailure(
          KasLogRedactor.redact('Failed to start Python digitizer worker: $e'),
          code: 'WORKER_START_ERROR',
          cause: e,
        ),
      );
    }
  }

  /// Queries live engine capabilities from the isolated Python worker.
  Future<Result<Map<String, dynamic>>> detectEngines({
    Duration? timeout,
  }) =>
      _call('worker.engines', const {}, timeout: timeout);

  /// Queries the SSOT token budget & orchestration planner from the worker.
  Future<Result<Map<String, dynamic>>> estimateBudget({
    required int estimatedChars,
    int pageCount = 1,
    int mediaAssetCount = 0,
    String edition = 'advanced',
    String sourceKind = 'pdf_text',
  }) =>
      _call('digitizer.estimate_budget', {
        'estimated_chars': estimatedChars,
        'page_count': pageCount,
        'media_asset_count': mediaAssetCount,
        'edition': edition,
        'source_kind': sourceKind,
      });

  /// Queries the SSOT Progressive Skill Loader & Plan Graph v1 from the worker (`R3`).
  Future<Result<Map<String, dynamic>>> planSkills({
    String edition = 'advanced',
    String sourceKind = 'pdf_text',
    List<String> outputFormats = const ['docx', 'pdf'],
    int pageCount = 1,
  }) =>
      _call('digitizer.plan_skills', {
        'edition': edition,
        'source_kind': sourceKind,
        'output_formats': outputFormats,
        'page_count': pageCount,
      });

  /// Builds Stage 3A academic documents (.docx/.pdf/.pptx/.md) & Stage 3B provenance-grounded
  /// study products (Second Brain + FSRS-4.5, Outline, Bloom Exam Bank, Mind Map, Video Script).
  Future<Result<Map<String, dynamic>>> buildOutputs({
    required String irPath,
    required String outputDir,
    String? vaultRoot,
    String baseName = 'tai_lieu_chuan_hoa',
    List<String> formats = const ['docx', 'pdf', 'pptx', 'md'],
    List<String> products = const [
      'second_brain_fsrs',
      'outline',
      'exam_bank',
      'mindmap',
      'video_script',
    ],
    Duration? timeout,
  }) =>
      _call(
        'digitizer.build_outputs',
        {
          'ir_path': irPath,
          'output_dir': outputDir,
          'base_name': baseName,
          'formats': formats,
          'products': products,
          if (vaultRoot != null && vaultRoot.isNotEmpty)
            'vault_root': vaultRoot,
        },
        timeout: timeout,
      );

  /// Audits IPLCP `04_source_code_snapshot/` integrity & redaction (`R5`).
  Future<Result<Map<String, dynamic>>> inspectProject({
    required String projectDir,
    String? vaultRoot,
    Duration? timeout,
  }) =>
      _call(
        'digitizer.inspect_project',
        {
          'project_dir': projectDir,
          if (vaultRoot != null && vaultRoot.isNotEmpty)
            'vault_root': vaultRoot,
        },
        timeout: timeout,
      );

  /// Compares preserved project subprograms against live `digitizer_ssot/` (`R5`).
  Future<Result<Map<String, dynamic>>> diffProject({
    required String projectDir,
    String? vaultRoot,
    Duration? timeout,
  }) =>
      _call(
        'digitizer.diff_project',
        {
          'project_dir': projectDir,
          if (vaultRoot != null && vaultRoot.isNotEmpty)
            'vault_root': vaultRoot,
        },
        timeout: timeout,
      );

  /// Deterministically replays a project archive from its preserved IR v2.2 & lexicon delta (`R5`).
  Future<Result<Map<String, dynamic>>> replayProject({
    required String projectDir,
    required String outputDir,
    String? vaultRoot,
    Duration? timeout,
  }) =>
      _call(
        'digitizer.replay_project',
        {
          'project_dir': projectDir,
          'output_dir': outputDir,
          if (vaultRoot != null && vaultRoot.isNotEmpty)
            'vault_root': vaultRoot,
        },
        timeout: timeout,
      );

  /// Harvests redacted `05_evolution_packet/` telemetry and creates Tier 2–4 draft proposals (`R5`).
  Future<Result<Map<String, dynamic>>> evolveHarvest({
    required List<String> projectDirs,
    String? storeDir,
    String? vaultRoot,
    Duration? timeout,
  }) =>
      _call(
        'digitizer.evolve_harvest',
        {
          'project_dirs': projectDirs,
          if (storeDir != null && storeDir.isNotEmpty) 'store_dir': storeDir,
          if (vaultRoot != null && vaultRoot.isNotEmpty)
            'vault_root': vaultRoot,
        },
        timeout: timeout,
      );

  /// Backward-compatible v2.0 dispatch helper (wraps [runJobV22]).
  Future<Result<DigitizerDocumentIr>> runJob({
    required String sourcePath,
    required DigitizerPipelineKind pipeline,
    String language = 'vi',
    String? vaultRoot,
    bool allowCloudEgress = false,
    Duration? timeout,
    KasCancellationToken? cancelToken,
  }) async {
    final res = await runJobV22(
      sourcePath: sourcePath,
      pipeline: pipeline,
      language: language,
      vaultRoot: vaultRoot,
      allowCloudEgress: allowCloudEgress,
      timeout: timeout,
      cancelToken: cancelToken,
    );
    return res.fold<Result<DigitizerDocumentIr>>(
      onOk: (v22) => Ok(v22.legacyIrV20),
      onErr: Err.new,
    );
  }

  /// Dispatches a full v2 digitization job returning Canonical IR v2.2.0, streaming progress,
  /// VaultRootJail enforcement, Zero-Silent-Egress, and optional IPLCP project snapshot.
  Future<Result<DigitizerJobV22Result>> runJobV22({
    required String sourcePath,
    required DigitizerPipelineKind pipeline,
    String language = 'vi',
    String? vaultRoot,
    String? projectDir,
    String deliveryChannel = 'kas_app',
    bool allowCloudEgress = false,
    void Function(DigitizerProgressEvent event)? onProgress,
    Duration? timeout,
    KasCancellationToken? cancelToken,
  }) async {
    if (cancelToken?.isCancelled ?? false) {
      return const Err(KasCancelledFailure());
    }
    StreamSubscription<DigitizerProgressEvent>? sub;
    if (onProgress != null) {
      sub = _progressController.stream.listen(onProgress);
    }
    try {
      final res = await _call(
        'digitizer.run_job',
        {
          'source_path': sourcePath,
          'pipeline': pipeline.wireName,
          'language': language,
          'allow_cloud_egress': allowCloudEgress,
          'delivery_channel': deliveryChannel,
          if (vaultRoot != null && vaultRoot.isNotEmpty)
            'vault_root': vaultRoot,
          if (projectDir != null && projectDir.isNotEmpty)
            'project_dir': projectDir,
        },
        timeout: timeout,
        cancelToken: cancelToken,
      );
      return res.fold<Result<DigitizerJobV22Result>>(
        onOk: (data) {
          final legacy = DigitizerDocumentIr.fromJson(data);
          final rawIrV22 = data['ir_v22'];
          final irV22 = rawIrV22 is Map<Object?, Object?>
              ? CanonicalIrV22.fromJson(Map<String, dynamic>.from(rawIrV22))
              : CanonicalIrV22.fromLegacyV20(
                  legacy,
                  documentId: (data['job_id'] as String?) ?? 'kasdoc_worker',
                );
          final snapRaw = data['snapshot_manifest'];
          return Ok(
            DigitizerJobV22Result(
              jobId: (data['job_id'] as String?) ?? '',
              engineName: (data['engine'] as String?) ?? legacy.engineName,
              irV22: irV22,
              legacyIrV20: legacy,
              warnings: (data['warnings'] as List<dynamic>? ?? const [])
                  .map((e) => e.toString())
                  .toList(growable: false),
              snapshotManifest: snapRaw is Map<Object?, Object?>
                  ? Map<String, Object?>.from(snapRaw)
                  : null,
            ),
          );
        },
        onErr: Err.new,
      );
    } finally {
      await sub?.cancel();
    }
  }

  Future<void> stop() async {
    final proc = _process;
    _process = null;
    if (proc != null) {
      try {
        proc.stdin.writeln(
          jsonEncode({
            'jsonrpc': '2.0',
            'id': _nextId++,
            'method': 'worker.shutdown',
          }),
        );
        await proc.stdin.flush();
      } on Object {
        // Ignore broken pipe during shutdown.
      }
      proc.kill();
    }
    await _stdoutSub?.cancel();
    await _stderrSub?.cancel();
    _stdoutSub = null;
    _stderrSub = null;
    _failAllPending(const KasCancelledFailure('Worker stopped'));
  }

  Future<Result<Map<String, dynamic>>> _call(
    String method,
    Map<String, Object?> params, {
    Duration? timeout,
    KasCancellationToken? cancelToken,
  }) async {
    final proc = _process;
    if (proc == null) {
      return const Err(
        KasNativeFailure(
          'Python digitizer worker is not running',
          code: 'WORKER_NOT_RUNNING',
        ),
      );
    }
    final id = _nextId++;
    final completer = Completer<Map<String, dynamic>>();
    _pending[id] = completer;

    cancelToken?.addListener(() {
      final pending = _pending.remove(id);
      if (pending != null && !pending.isCompleted) {
        pending.completeError(const KasCancelledFailure());
      }
    });

    final payload = jsonEncode({
      'jsonrpc': '2.0',
      'id': id,
      'method': method,
      'params': params,
    });
    proc.stdin.writeln(payload);
    await proc.stdin.flush();

    try {
      final result = await completer.future.timeout(timeout ?? defaultTimeout);
      return Ok(result);
    } on TimeoutException {
      _pending.remove(id);
      return Err(
        KasNativeFailure(
          'Worker RPC "$method" timed out',
          code: 'WORKER_TIMEOUT',
        ),
      );
    } on KasFailure catch (f) {
      return Err(f);
    } on Object catch (e) {
      return Err(
        KasNativeFailure(
          KasLogRedactor.redact('Worker RPC error: $e'),
          cause: e,
        ),
      );
    }
  }

  void _handleStdoutLine(String line) {
    if (line.trim().isEmpty) return;
    try {
      final decoded = jsonDecode(line) as Map<String, dynamic>;
      // Handle JSON-RPC 2.0 streaming notifications (no 'id' field).
      if (!decoded.containsKey('id') &&
          decoded['method'] == 'digitizer.progress') {
        final params = decoded['params'];
        if (params is Map<Object?, Object?> && !_progressController.isClosed) {
          _progressController.add(
            DigitizerProgressEvent.fromJson(Map<String, dynamic>.from(params)),
          );
        }
        return;
      }

      final id = (decoded['id'] as num?)?.toInt();
      if (id == null) return;
      final completer = _pending.remove(id);
      if (completer == null || completer.isCompleted) return;
      if (decoded.containsKey('error') && decoded['error'] != null) {
        final err = decoded['error'] as Map<String, dynamic>;
        final code = (err['code'] as num?)?.toInt();
        final msg = (err['message'] as String?) ?? 'Worker returned error';
        if (code == -32003) {
          completer.completeError(
            KasPermissionFailure(msg, code: 'VAULT_ROOT_JAIL_DENIED'),
          );
        } else {
          completer.completeError(
            KasNativeFailure(msg, code: 'WORKER_RPC_${code ?? 'ERR'}'),
          );
        }
      } else {
        completer.complete(
          Map<String, dynamic>.from(
            decoded['result'] as Map<Object?, Object?>? ??
                const <Object?, Object?>{},
          ),
        );
      }
    } on Object {
      // Ignore non-JSON diagnostic noise defensively.
    }
  }

  void _failAllPending(KasFailure failure) {
    for (final c in _pending.values) {
      if (!c.isCompleted) c.completeError(failure);
    }
    _pending.clear();
  }
}

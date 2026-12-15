import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:kas_core/kas_core.dart';
import 'package:kas_domain/kas_domain.dart';

import 'digitizer_ir.dart';

final class WorkerCapabilities {
  const WorkerCapabilities({
    required this.protocolVersion,
    required this.workerName,
    required this.pythonVersion,
    required this.supportedPipelines,
    required this.legacyStudioAvailable,
  });

  final int protocolVersion;
  final String workerName;
  final String pythonVersion;
  final List<String> supportedPipelines;
  final bool legacyStudioAvailable;

  Map<String, Object?> toJson() => {
        'protocol_version': protocolVersion,
        'worker_name': workerName,
        'python_version': pythonVersion,
        'supported_pipelines': supportedPipelines,
        'legacy_studio_available': legacyStudioAvailable,
      };
}

/// Out-of-process stdio JSON-RPC 2.0 client for the Python Compatibility Worker (`ADR-013` Pha 1).
///
/// Guarantees:
/// - Versioned protocol handshake (`expectedProtocolVersion = 1`)
/// - Process crash isolation (worker crash returns structured [KasNativeFailure], never crashes app)
/// - Timeout & cooperative cancellation support
/// - Strict secret redaction on captured stderr logs (`KasLogRedactor`)
final class PythonDigitizerWorkerClient {
  PythonDigitizerWorkerClient({
    required this.pythonExecutable,
    required this.workerScriptPath,
    this.defaultTimeout = const Duration(seconds: 30),
  });

  static const int expectedProtocolVersion = 1;

  final String pythonExecutable;
  final String workerScriptPath;
  final Duration defaultTimeout;

  Process? _process;
  StreamSubscription<String>? _stdoutSub;
  StreamSubscription<String>? _stderrSub;
  int _nextId = 1;
  final Map<int, Completer<Map<String, dynamic>>> _pending = {};
  final List<String> _redactedStderrTail = [];

  bool get isRunning => _process != null;
  List<String> get redactedStderrTail =>
      List<String>.unmodifiable(_redactedStderrTail);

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

  /// Dispatches a digitization job (`ocr`, `htr`, `asr`, `vad`) to the isolated worker process.
  Future<Result<DigitizerDocumentIr>> runJob({
    required String sourcePath,
    required DigitizerPipelineKind pipeline,
    String language = 'vi',
    Duration? timeout,
    KasCancellationToken? cancelToken,
  }) async {
    if (cancelToken?.isCancelled ?? false) {
      return const Err(KasCancelledFailure());
    }
    final res = await _call(
      'digitizer.run_job',
      {
        'source_path': sourcePath,
        'pipeline': pipeline.wireName,
        'language': language,
      },
      timeout: timeout,
      cancelToken: cancelToken,
    );
    return res.fold<Result<DigitizerDocumentIr>>(
      onOk: (data) => Ok(DigitizerDocumentIr.fromJson(data)),
      onErr: Err.new,
    );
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
      final id = (decoded['id'] as num?)?.toInt();
      if (id == null) return;
      final completer = _pending.remove(id);
      if (completer == null || completer.isCompleted) return;
      if (decoded.containsKey('error') && decoded['error'] != null) {
        final err = decoded['error'] as Map<String, dynamic>;
        completer.completeError(
          KasNativeFailure(
            (err['message'] as String?) ?? 'Worker returned error',
            code: 'WORKER_RPC_${err['code'] ?? 'ERR'}',
          ),
        );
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

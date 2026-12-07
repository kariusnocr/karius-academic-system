import 'dart:io';

import 'package:crypto/crypto.dart';
import 'package:kas_core/kas_core.dart';
import 'package:kas_domain/kas_domain.dart';

/// Pure Dart baseline implementation of [FileEnginePort].
///
/// Serves both as:
/// 1. Safe fallback when native `kas_ffi` shared library is absent.
/// 2. Baseline reference for M2.5 Rust FFI benchmarks (`ADR-013`).
final class DartFileEngine implements FileEnginePort {
  const DartFileEngine();

  @override
  String get engineName => 'dart_baseline';

  @override
  bool get isNativeBacked => false;

  @override
  bool get supportsBlake3 => false;

  @override
  Future<Result<BatchHashReport>> hashFilesBatch({
    required List<String> paths,
    FileHashAlgorithm algorithm = FileHashAlgorithm.sha256,
    KasCancellationToken? cancelToken,
  }) async {
    if (algorithm == FileHashAlgorithm.blake3) {
      return const Err(
        KasNativeFailure(
          'BLAKE3 requires the native Rust engine (dart_baseline supports SHA-256 only)',
          code: 'UNSUPPORTED_ALGORITHM',
        ),
      );
    }

    final batchWatch = Stopwatch()..start();
    final entries = <FileHashEntry>[];
    var succeeded = 0;
    var failed = 0;
    var totalBytes = 0;
    var cancelled = false;

    for (final rawPath in paths) {
      if (cancelToken?.isCancelled ?? false) {
        cancelled = true;
        break;
      }
      final file = File(rawPath);
      if (!await file.exists()) {
        failed++;
        entries.add(
          FileHashEntry(
            path: rawPath,
            sizeBytes: 0,
            elapsedMicros: 0,
            errorCode: 'NOT_FOUND',
            errorMessage: 'file not found: $rawPath',
          ),
        );
        continue;
      }

      final fileWatch = Stopwatch()..start();
      try {
        var bytesRead = 0;
        Digest? digest;
        final sink = _DigestCaptureSink((d) => digest = d);
        final byteSink = sha256.startChunkedConversion(sink);
        await for (final chunk in file.openRead()) {
          if (cancelToken?.isCancelled ?? false) {
            cancelled = true;
            break;
          }
          byteSink.add(chunk);
          bytesRead += chunk.length;
        }
        byteSink.close();
        if (cancelled) {
          break;
        }
        fileWatch.stop();
        totalBytes += bytesRead;
        succeeded++;
        entries.add(
          FileHashEntry(
            path: rawPath,
            sizeBytes: bytesRead,
            sha256: digest?.toString(),
            elapsedMicros: fileWatch.elapsedMicroseconds,
          ),
        );
      } on Object catch (e) {
        failed++;
        entries.add(
          FileHashEntry(
            path: rawPath,
            sizeBytes: 0,
            elapsedMicros: fileWatch.elapsedMicroseconds,
            errorCode: 'IO_ERROR',
            errorMessage: e.toString(),
          ),
        );
      }
    }

    batchWatch.stop();
    return Ok(
      BatchHashReport(
        engineName: engineName,
        algorithm: FileHashAlgorithm.sha256,
        totalFiles: paths.length,
        succeededFiles: succeeded,
        failedFiles: failed,
        totalBytes: totalBytes,
        elapsedMicros: batchWatch.elapsedMicroseconds,
        cancelled: cancelled,
        entries: entries,
      ),
    );
  }

  @override
  Future<Result<TextDiffReport>> diffTexts({
    required String oldText,
    required String newText,
    int maxInputBytes = 8 * 1024 * 1024,
    int maxOutputLines = 50000,
  }) async {
    if (oldText.length > maxInputBytes || newText.length > maxInputBytes) {
      return Err(
        KasValidationFailure(
          'Input exceeds maxInputBytes ($maxInputBytes)',
          code: 'INPUT_TOO_LARGE',
        ),
      );
    }

    final sw = Stopwatch()..start();
    final oldLines = _splitLines(oldText);
    final newLines = _splitLines(newText);

    // Classic DP LCS baseline (bounded to prevent OOM on massive inputs).
    final n = oldLines.length;
    final m = newLines.length;
    if (n * m > 4000000) {
      return const Err(
        KasValidationFailure(
          'dart_baseline DP diff cell budget exceeded (use Rust Myers engine for large diffs)',
          code: 'DIFF_BUDGET_EXCEEDED',
        ),
      );
    }

    final dp = List<List<int>>.generate(
      n + 1,
      (_) => List<int>.filled(m + 1, 0),
    );
    for (var i = n - 1; i >= 0; i--) {
      for (var j = m - 1; j >= 0; j--) {
        if (oldLines[i] == newLines[j]) {
          dp[i][j] = dp[i + 1][j + 1] + 1;
        } else {
          final down = dp[i + 1][j];
          final right = dp[i][j + 1];
          dp[i][j] = down >= right ? down : right;
        }
      }
    }

    var i = 0;
    var j = 0;
    var insertions = 0;
    var deletions = 0;
    var unchanged = 0;
    var truncated = false;
    final out = <DiffLine>[];

    void emit(DiffLine line) {
      if (out.length < maxOutputLines) {
        out.add(line);
      } else {
        truncated = true;
      }
    }

    while (i < n && j < m) {
      if (oldLines[i] == newLines[j]) {
        unchanged++;
        emit(DiffLine(
            kind: DiffOpKind.equal,
            oldLine: i + 1,
            newLine: j + 1,
            text: oldLines[i]));
        i++;
        j++;
      } else if (dp[i + 1][j] >= dp[i][j + 1]) {
        deletions++;
        emit(DiffLine(
            kind: DiffOpKind.delete, oldLine: i + 1, text: oldLines[i]));
        i++;
      } else {
        insertions++;
        emit(DiffLine(
            kind: DiffOpKind.insert, newLine: j + 1, text: newLines[j]));
        j++;
      }
    }
    while (i < n) {
      deletions++;
      emit(
          DiffLine(kind: DiffOpKind.delete, oldLine: i + 1, text: oldLines[i]));
      i++;
    }
    while (j < m) {
      insertions++;
      emit(
          DiffLine(kind: DiffOpKind.insert, newLine: j + 1, text: newLines[j]));
      j++;
    }

    sw.stop();
    return Ok(
      TextDiffReport(
        engineName: engineName,
        insertions: insertions,
        deletions: deletions,
        unchanged: unchanged,
        truncated: truncated,
        elapsedMicros: sw.elapsedMicroseconds,
        lines: out,
      ),
    );
  }

  @override
  Future<Result<RegexSearchReport>> searchRegex({
    required String pattern,
    required String haystack,
    bool caseInsensitive = false,
    int maxMatches = 10000,
  }) async {
    if (pattern.isEmpty) {
      return const Err(KasValidationFailure('regex pattern must not be empty'));
    }

    final sw = Stopwatch()..start();
    final RegExp regex;
    try {
      regex = RegExp(pattern, caseSensitive: !caseInsensitive, unicode: true);
    } on FormatException catch (e) {
      return Err(
          KasValidationFailure(e.message, code: 'INVALID_REGEX', cause: e));
    }

    final matches = <RegexMatchItem>[];
    var totalMatches = 0;
    var truncated = false;
    final lines = _splitLines(haystack);

    for (var idx = 0; idx < lines.length; idx++) {
      final line = lines[idx];
      for (final m in regex.allMatches(line)) {
        totalMatches++;
        if (matches.length < maxMatches) {
          matches.add(
            RegexMatchItem(
              lineNumber: idx + 1,
              byteStart: m.start,
              byteEnd: m.end,
              matchedText: m.group(0) ?? '',
              linePreview: line.length > 200 ? line.substring(0, 200) : line,
            ),
          );
        } else {
          truncated = true;
        }
      }
    }

    sw.stop();
    return Ok(
      RegexSearchReport(
        engineName: engineName,
        pattern: pattern,
        totalMatches: totalMatches,
        truncated: truncated,
        elapsedMicros: sw.elapsedMicroseconds,
        matches: matches,
      ),
    );
  }

  static List<String> _splitLines(String text) {
    if (text.isEmpty) return const [];
    final raw = text.split('\n');
    if (raw.isNotEmpty && raw.last.isEmpty) {
      raw.removeLast();
    }
    return raw
        .map((l) => l.endsWith('\r') ? l.substring(0, l.length - 1) : l)
        .toList();
  }
}

final class _DigestCaptureSink implements Sink<Digest> {
  _DigestCaptureSink(this._onDigest);
  final void Function(Digest) _onDigest;

  @override
  void add(Digest data) => _onDigest(data);

  @override
  void close() {}
}

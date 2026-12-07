import 'package:kas_core/kas_core.dart';

enum FileHashAlgorithm {
  sha256('sha256'),
  blake3('blake3'),
  both('both');

  const FileHashAlgorithm(this.wireName);
  final String wireName;

  static FileHashAlgorithm fromWireName(String raw) => values.firstWhere(
        (v) => v.wireName == raw.toLowerCase(),
        orElse: () => FileHashAlgorithm.sha256,
      );
}

final class FileHashEntry {
  const FileHashEntry({
    required this.path,
    required this.sizeBytes,
    this.sha256,
    this.blake3,
    required this.elapsedMicros,
    this.errorCode,
    this.errorMessage,
  });

  final String path;
  final int sizeBytes;
  final String? sha256;
  final String? blake3;
  final int elapsedMicros;
  final String? errorCode;
  final String? errorMessage;

  Map<String, Object?> toJson() => {
        'path': path,
        'size_bytes': sizeBytes,
        if (sha256 != null) 'sha256': sha256,
        if (blake3 != null) 'blake3': blake3,
        'elapsed_micros': elapsedMicros,
        if (errorCode != null) 'error_code': errorCode,
        if (errorMessage != null) 'error_message': errorMessage,
      };
}

final class BatchHashReport {
  const BatchHashReport({
    required this.engineName,
    required this.algorithm,
    required this.totalFiles,
    required this.succeededFiles,
    required this.failedFiles,
    required this.totalBytes,
    required this.elapsedMicros,
    required this.cancelled,
    required this.entries,
  });

  final String engineName;
  final FileHashAlgorithm algorithm;
  final int totalFiles;
  final int succeededFiles;
  final int failedFiles;
  final int totalBytes;
  final int elapsedMicros;
  final bool cancelled;
  final List<FileHashEntry> entries;

  Map<String, Object?> toJson() => {
        'engine': engineName,
        'algorithm': algorithm.wireName,
        'total_files': totalFiles,
        'succeeded_files': succeededFiles,
        'failed_files': failedFiles,
        'total_bytes': totalBytes,
        'elapsed_micros': elapsedMicros,
        'cancelled': cancelled,
        'entries': entries.map((e) => e.toJson()).toList(growable: false),
      };
}

enum DiffOpKind { equal, insert, delete }

final class DiffLine {
  const DiffLine({
    required this.kind,
    this.oldLine,
    this.newLine,
    required this.text,
  });

  final DiffOpKind kind;
  final int? oldLine;
  final int? newLine;
  final String text;

  Map<String, Object?> toJson() => {
        'kind': kind.name,
        if (oldLine != null) 'old_line': oldLine,
        if (newLine != null) 'new_line': newLine,
        'text': text,
      };
}

final class TextDiffReport {
  const TextDiffReport({
    required this.engineName,
    required this.insertions,
    required this.deletions,
    required this.unchanged,
    required this.truncated,
    required this.elapsedMicros,
    required this.lines,
  });

  final String engineName;
  final int insertions;
  final int deletions;
  final int unchanged;
  final bool truncated;
  final int elapsedMicros;
  final List<DiffLine> lines;

  Map<String, Object?> toJson() => {
        'engine': engineName,
        'insertions': insertions,
        'deletions': deletions,
        'unchanged': unchanged,
        'truncated': truncated,
        'elapsed_micros': elapsedMicros,
        'lines': lines.map((l) => l.toJson()).toList(growable: false),
      };
}

final class RegexMatchItem {
  const RegexMatchItem({
    required this.lineNumber,
    required this.byteStart,
    required this.byteEnd,
    required this.matchedText,
    required this.linePreview,
  });

  final int lineNumber;
  final int byteStart;
  final int byteEnd;
  final String matchedText;
  final String linePreview;

  Map<String, Object?> toJson() => {
        'line_number': lineNumber,
        'byte_start': byteStart,
        'byte_end': byteEnd,
        'matched_text': matchedText,
        'line_preview': linePreview,
      };
}

final class RegexSearchReport {
  const RegexSearchReport({
    required this.engineName,
    required this.pattern,
    required this.totalMatches,
    required this.truncated,
    required this.elapsedMicros,
    required this.matches,
  });

  final String engineName;
  final String pattern;
  final int totalMatches;
  final bool truncated;
  final int elapsedMicros;
  final List<RegexMatchItem> matches;

  Map<String, Object?> toJson() => {
        'engine': engineName,
        'pattern': pattern,
        'total_matches': totalMatches,
        'truncated': truncated,
        'elapsed_micros': elapsedMicros,
        'matches': matches.map((m) => m.toJson()).toList(growable: false),
      };
}

/// Cooperative cancellation token passed across async use cases and Rust FFI calls.
final class KasCancellationToken {
  bool _isCancelled = false;
  final List<void Function()> _listeners = [];

  bool get isCancelled => _isCancelled;

  void cancel() {
    if (_isCancelled) return;
    _isCancelled = true;
    for (final listener in List<void Function()>.of(_listeners)) {
      listener();
    }
    _listeners.clear();
  }

  void addListener(void Function() listener) {
    if (_isCancelled) {
      listener();
      return;
    }
    _listeners.add(listener);
  }
}

/// Domain port for coarse-grained file hashing, text diffing, and linear regex search (`ADR-013`).
abstract interface class FileEnginePort {
  String get engineName;
  bool get isNativeBacked;
  bool get supportsBlake3;

  Future<Result<BatchHashReport>> hashFilesBatch({
    required List<String> paths,
    FileHashAlgorithm algorithm = FileHashAlgorithm.sha256,
    KasCancellationToken? cancelToken,
  });

  Future<Result<TextDiffReport>> diffTexts({
    required String oldText,
    required String newText,
    int maxInputBytes = 8 * 1024 * 1024,
    int maxOutputLines = 50000,
  });

  Future<Result<RegexSearchReport>> searchRegex({
    required String pattern,
    required String haystack,
    bool caseInsensitive = false,
    int maxMatches = 10000,
  });
}

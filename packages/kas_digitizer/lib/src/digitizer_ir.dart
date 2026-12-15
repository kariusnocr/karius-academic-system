/// Digitizer Intermediate Representation v2 (`ADR-013`) bridging OCR/HTR/ASR/VAD pipelines to Markdown & RAG.
enum DigitizerPipelineKind {
  ocr('ocr'),
  htr('htr'),
  asr('asr'),
  vad('vad');

  const DigitizerPipelineKind(this.wireName);
  final String wireName;

  static DigitizerPipelineKind fromWireName(String raw) => values.firstWhere(
        (v) => v.wireName == raw.toLowerCase(),
        orElse: () => DigitizerPipelineKind.ocr,
      );
}

final class DigitizerBlock {
  const DigitizerBlock({
    required this.pageOrSegmentIndex,
    required this.kind,
    required this.text,
    this.confidence = 1.0,
    this.startSec,
    this.endSec,
  });

  final int pageOrSegmentIndex;
  final String kind; // 'heading' | 'paragraph' | 'formula' | 'transcript'
  final String text;
  final double confidence;
  final double? startSec;
  final double? endSec;

  Map<String, Object?> toJson() => {
        'index': pageOrSegmentIndex,
        'kind': kind,
        'text': text,
        'confidence': confidence,
        if (startSec != null) 'start_sec': startSec,
        if (endSec != null) 'end_sec': endSec,
      };

  static DigitizerBlock fromJson(Map<String, dynamic> map) => DigitizerBlock(
        pageOrSegmentIndex: (map['index'] as num?)?.toInt() ?? 1,
        kind: (map['kind'] as String?) ?? 'paragraph',
        text: (map['text'] as String?) ?? '',
        confidence: (map['confidence'] as num?)?.toDouble() ?? 1.0,
        startSec: (map['start_sec'] as num?)?.toDouble(),
        endSec: (map['end_sec'] as num?)?.toDouble(),
      );
}

final class DigitizerDocumentIr {
  const DigitizerDocumentIr({
    this.schemaVersion = '2.0',
    required this.sourcePath,
    required this.pipeline,
    required this.language,
    required this.engineName,
    required this.blocks,
    this.metadata = const {},
  });

  final String schemaVersion;
  final String sourcePath;
  final DigitizerPipelineKind pipeline;
  final String language;
  final String engineName;
  final List<DigitizerBlock> blocks;
  final Map<String, Object?> metadata;

  String toMarkdown() {
    final sb = StringBuffer()
      ..writeln('---')
      ..writeln('digitizer_ir: "$schemaVersion"')
      ..writeln('pipeline: ${pipeline.wireName}')
      ..writeln('language: $language')
      ..writeln('engine: $engineName')
      ..writeln('---')
      ..writeln();

    for (final b in blocks) {
      if (b.kind == 'heading') {
        sb.writeln('## ${b.text}');
      } else if (b.kind == 'transcript' && b.startSec != null) {
        sb.writeln('- [${b.startSec!.toStringAsFixed(1)}s] ${b.text}');
      } else {
        sb.writeln(b.text);
      }
      sb.writeln();
    }
    return sb.toString().trimRight();
  }

  Map<String, Object?> toJson() => {
        'schema_version': schemaVersion,
        'source_path': sourcePath,
        'pipeline': pipeline.wireName,
        'language': language,
        'engine': engineName,
        'blocks': blocks.map((b) => b.toJson()).toList(growable: false),
        'metadata': metadata,
      };

  static DigitizerDocumentIr fromJson(Map<String, dynamic> map) =>
      DigitizerDocumentIr(
        schemaVersion: (map['schema_version'] as String?) ?? '2.0',
        sourcePath: (map['source_path'] as String?) ?? '',
        pipeline: DigitizerPipelineKind.fromWireName(
          (map['pipeline'] as String?) ?? 'ocr',
        ),
        language: (map['language'] as String?) ?? 'vi',
        engineName: (map['engine'] as String?) ?? 'python_compat_worker',
        blocks: (map['blocks'] as List<dynamic>? ?? const <dynamic>[])
            .cast<Map<String, dynamic>>()
            .map(DigitizerBlock.fromJson)
            .toList(growable: false),
        metadata: Map<String, Object?>.from(
          map['metadata'] as Map<Object?, Object?>? ??
              const <Object?, Object?>{},
        ),
      );
}

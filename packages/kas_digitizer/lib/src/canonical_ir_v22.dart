import 'digitizer_ir.dart';

/// Platform-neutral Canonical Document IR v2.2.0 (`ADR-016` / `digitizer-ir-v2.2.schema.json`).
///
/// Serves as the single interchange contract shared across Flutter/Dart (`kas_digitizer`),
/// Python Studio (`studio/core/ir_v22.py`), and all four KAS Digitizer delivery channels.
final class IrSourceAsset {
  const IrSourceAsset({
    required this.assetId,
    required this.mediaType,
    required this.name,
    this.sha256,
    this.uri,
    this.sizeBytes,
    this.pageCount,
    this.durationMs,
    this.languageHints = const <String>[],
    this.scriptHints = const <String>[],
  });

  final String assetId;
  final String mediaType;
  final String name;
  final String? sha256;
  final String? uri;
  final int? sizeBytes;
  final int? pageCount;
  final int? durationMs;
  final List<String> languageHints;
  final List<String> scriptHints;

  Map<String, Object?> toJson() => {
        'asset_id': assetId,
        'media_type': mediaType,
        'name': name,
        if (sha256 != null) 'sha256': sha256,
        if (uri != null) 'uri': uri,
        if (sizeBytes != null) 'size_bytes': sizeBytes,
        if (pageCount != null) 'page_count': pageCount,
        if (durationMs != null) 'duration_ms': durationMs,
        if (languageHints.isNotEmpty) 'language_hints': languageHints,
        if (scriptHints.isNotEmpty) 'script_hints': scriptHints,
      };

  static IrSourceAsset fromJson(Map<String, dynamic> map) => IrSourceAsset(
        assetId: (map['asset_id'] as String?) ?? 'asset-1',
        mediaType: (map['media_type'] as String?) ?? 'other',
        name: (map['name'] as String?) ?? 'unknown',
        sha256: map['sha256'] as String?,
        uri: map['uri'] as String?,
        sizeBytes: (map['size_bytes'] as num?)?.toInt(),
        pageCount: (map['page_count'] as num?)?.toInt(),
        durationMs: (map['duration_ms'] as num?)?.toInt(),
        languageHints: (map['language_hints'] as List<dynamic>? ?? const [])
            .map((e) => e.toString())
            .toList(growable: false),
        scriptHints: (map['script_hints'] as List<dynamic>? ?? const [])
            .map((e) => e.toString())
            .toList(growable: false),
      );
}

final class IrTransformation {
  const IrTransformation({
    required this.name,
    this.version,
    this.timestamp,
    this.details,
  });

  final String name;
  final String? version;
  final String? timestamp;
  final String? details;

  Map<String, Object?> toJson() => {
        'name': name,
        if (version != null) 'version': version,
        if (timestamp != null) 'timestamp': timestamp,
        if (details != null) 'details': details,
      };

  static IrTransformation fromJson(Map<String, dynamic> map) =>
      IrTransformation(
        name: (map['name'] as String?) ?? 'transform',
        version: map['version'] as String?,
        timestamp: map['timestamp'] as String?,
        details: map['details'] as String?,
      );
}

final class IrConfidence {
  const IrConfidence({
    this.rawScore,
    this.scoreScale,
    this.calibratedProbability,
    this.engine,
    this.engineVersion,
    this.calibrationProfile,
  });

  final double? rawScore;
  final String? scoreScale;
  final double? calibratedProbability;
  final String? engine;
  final String? engineVersion;
  final String? calibrationProfile;

  Map<String, Object?> toJson() => {
        if (rawScore != null) 'raw_score': rawScore,
        if (scoreScale != null) 'score_scale': scoreScale,
        if (calibratedProbability != null)
          'calibrated_probability': calibratedProbability,
        if (engine != null) 'engine': engine,
        if (engineVersion != null) 'engine_version': engineVersion,
        if (calibrationProfile != null)
          'calibration_profile': calibrationProfile,
      };

  static IrConfidence fromJson(Map<String, dynamic> map) => IrConfidence(
        rawScore: (map['raw_score'] as num?)?.toDouble(),
        scoreScale: map['score_scale'] as String?,
        calibratedProbability:
            (map['calibrated_probability'] as num?)?.toDouble(),
        engine: map['engine'] as String?,
        engineVersion: map['engine_version'] as String?,
        calibrationProfile: map['calibration_profile'] as String?,
      );
}

final class IrProvenance {
  const IrProvenance({
    required this.assetId,
    this.pageIndex,
    this.printedPageLabel,
    this.startMs,
    this.endMs,
    this.frameIndex,
    this.bbox,
    this.engine,
    this.engineVersion,
    this.jobId,
    this.unitId,
    this.transformations = const <IrTransformation>[],
    this.writingDirection,
  });

  final String assetId;
  final int? pageIndex;
  final String? printedPageLabel;
  final int? startMs;
  final int? endMs;
  final int? frameIndex;
  final List<double>? bbox;
  final String? engine;
  final String? engineVersion;
  final String? jobId;
  final String? unitId;
  final List<IrTransformation> transformations;
  final String? writingDirection;

  Map<String, Object?> toJson() => {
        'asset_id': assetId,
        if (pageIndex != null) 'page_index': pageIndex,
        if (printedPageLabel != null) 'printed_page_label': printedPageLabel,
        if (startMs != null) 'start_ms': startMs,
        if (endMs != null) 'end_ms': endMs,
        if (frameIndex != null) 'frame_index': frameIndex,
        if (bbox != null) 'bbox': bbox,
        if (engine != null) 'engine': engine,
        if (engineVersion != null) 'engine_version': engineVersion,
        if (jobId != null) 'job_id': jobId,
        if (unitId != null) 'unit_id': unitId,
        if (transformations.isNotEmpty)
          'transformations':
              transformations.map((t) => t.toJson()).toList(growable: false),
        if (writingDirection != null) 'writing_direction': writingDirection,
      };

  static IrProvenance fromJson(Map<String, dynamic> map) => IrProvenance(
        assetId: (map['asset_id'] as String?) ?? 'asset-1',
        pageIndex: (map['page_index'] as num?)?.toInt(),
        printedPageLabel: map['printed_page_label'] as String?,
        startMs: (map['start_ms'] as num?)?.toInt(),
        endMs: (map['end_ms'] as num?)?.toInt(),
        frameIndex: (map['frame_index'] as num?)?.toInt(),
        bbox: (map['bbox'] as List<dynamic>?)
            ?.map((e) => (e as num).toDouble())
            .toList(growable: false),
        engine: map['engine'] as String?,
        engineVersion: map['engine_version'] as String?,
        jobId: map['job_id'] as String?,
        unitId: map['unit_id'] as String?,
        transformations: (map['transformations'] as List<dynamic>? ?? const [])
            .whereType<Map<Object?, Object?>>()
            .map((e) => IrTransformation.fromJson(Map<String, dynamic>.from(e)))
            .toList(growable: false),
        writingDirection: map['writing_direction'] as String?,
      );
}

final class IrBlock {
  const IrBlock({
    required this.blockId,
    required this.blockType,
    required this.readingOrder,
    required this.provenance,
    this.textRaw,
    this.textNormalized,
    this.language,
    this.bbox,
    this.parentBlockId,
    this.confidence,
    this.structure,
    this.tags = const <String>[],
    this.reviewStatus = 'unreviewed',
    this.script,
  });

  final String blockId;
  final String blockType;
  final int readingOrder;
  final IrProvenance provenance;
  final String? textRaw;
  final String? textNormalized;
  final String? language;
  final List<double>? bbox;
  final String? parentBlockId;
  final IrConfidence? confidence;
  final Map<String, Object?>? structure;
  final List<String> tags;
  final String reviewStatus;
  final String? script;

  String get effectiveText => textNormalized ?? textRaw ?? '';

  Map<String, Object?> toJson() => {
        'block_id': blockId,
        'block_type': blockType,
        'reading_order': readingOrder,
        'text_raw': textRaw,
        'text_normalized': textNormalized,
        if (language != null) 'language': language,
        if (bbox != null) 'bbox': bbox,
        if (parentBlockId != null) 'parent_block_id': parentBlockId,
        if (confidence != null) 'confidence': confidence!.toJson(),
        'provenance': provenance.toJson(),
        if (structure != null) 'structure': structure,
        if (tags.isNotEmpty) 'tags': tags,
        'review_status': reviewStatus,
        if (script != null) 'script': script,
      };

  static IrBlock fromJson(Map<String, dynamic> map) => IrBlock(
        blockId: (map['block_id'] as String?) ?? 'blk-0',
        blockType: (map['block_type'] as String?) ?? 'paragraph',
        readingOrder: (map['reading_order'] as num?)?.toInt() ?? 0,
        provenance: IrProvenance.fromJson(
          Map<String, dynamic>.from(
            map['provenance'] as Map<Object?, Object?>? ??
                const {'asset_id': 'asset-1'},
          ),
        ),
        textRaw: map['text_raw'] as String?,
        textNormalized: map['text_normalized'] as String?,
        language: map['language'] as String?,
        bbox: (map['bbox'] as List<dynamic>?)
            ?.map((e) => (e as num).toDouble())
            .toList(growable: false),
        parentBlockId: map['parent_block_id'] as String?,
        confidence: map['confidence'] is Map<Object?, Object?>
            ? IrConfidence.fromJson(
                Map<String, dynamic>.from(
                  map['confidence'] as Map<Object?, Object?>,
                ),
              )
            : null,
        structure: map['structure'] is Map<Object?, Object?>
            ? Map<String, Object?>.from(
                map['structure'] as Map<Object?, Object?>)
            : null,
        tags: (map['tags'] as List<dynamic>? ?? const [])
            .map((e) => e.toString())
            .toList(growable: false),
        reviewStatus: (map['review_status'] as String?) ?? 'unreviewed',
        script: map['script'] as String?,
      );
}

final class IrContentUnit {
  const IrContentUnit({
    required this.unitId,
    required this.unitType,
    required this.blocks,
    this.pageIndex,
    this.printedPageLabel,
    this.startMs,
    this.endMs,
    this.frameIndex,
  });

  final String unitId;
  final String unitType;
  final List<IrBlock> blocks;
  final int? pageIndex;
  final String? printedPageLabel;
  final int? startMs;
  final int? endMs;
  final int? frameIndex;

  Map<String, Object?> toJson() => {
        'unit_id': unitId,
        'unit_type': unitType,
        if (pageIndex != null) 'page_index': pageIndex,
        if (printedPageLabel != null) 'printed_page_label': printedPageLabel,
        if (startMs != null) 'start_ms': startMs,
        if (endMs != null) 'end_ms': endMs,
        if (frameIndex != null) 'frame_index': frameIndex,
        'blocks': blocks.map((b) => b.toJson()).toList(growable: false),
      };

  static IrContentUnit fromJson(Map<String, dynamic> map) => IrContentUnit(
        unitId: (map['unit_id'] as String?) ?? 'unit-0',
        unitType: (map['unit_type'] as String?) ?? 'page',
        pageIndex: (map['page_index'] as num?)?.toInt(),
        printedPageLabel: map['printed_page_label'] as String?,
        startMs: (map['start_ms'] as num?)?.toInt(),
        endMs: (map['end_ms'] as num?)?.toInt(),
        frameIndex: (map['frame_index'] as num?)?.toInt(),
        blocks: (map['blocks'] as List<dynamic>? ?? const [])
            .whereType<Map<Object?, Object?>>()
            .map((e) => IrBlock.fromJson(Map<String, dynamic>.from(e)))
            .toList(growable: false),
      );
}

final class IrReviewEvent {
  const IrReviewEvent({
    required this.eventId,
    required this.blockId,
    required this.decision,
    required this.timestamp,
    this.before,
    this.after,
    this.rationale,
    this.reviewerRole,
  });

  final String eventId;
  final String blockId;
  final String decision; // accept | edit | reject_suggestion | defer
  final String timestamp;
  final String? before;
  final String? after;
  final String? rationale;
  final String? reviewerRole;

  Map<String, Object?> toJson() => {
        'event_id': eventId,
        'block_id': blockId,
        'decision': decision,
        'timestamp': timestamp,
        if (before != null) 'before': before,
        if (after != null) 'after': after,
        if (rationale != null) 'rationale': rationale,
        if (reviewerRole != null) 'reviewer_role': reviewerRole,
      };

  static IrReviewEvent fromJson(Map<String, dynamic> map) => IrReviewEvent(
        eventId: (map['event_id'] as String?) ?? 'rev-0',
        blockId: (map['block_id'] as String?) ?? 'blk-0',
        decision: (map['decision'] as String?) ?? 'accept',
        timestamp: (map['timestamp'] as String?) ??
            DateTime.now().toUtc().toIso8601String(),
        before: map['before'] as String?,
        after: map['after'] as String?,
        rationale: map['rationale'] as String?,
        reviewerRole: map['reviewer_role'] as String?,
      );
}

final class IrLanguageProfile {
  const IrLanguageProfile({
    this.primaryLanguage,
    this.languagesPresent = const <String>[],
    this.scriptsPresent = const <String>[],
    this.scriptStatus = 'observed',
    this.writingDirection = 'horizontal_ltr',
  });

  final String? primaryLanguage;
  final List<String> languagesPresent;
  final List<String> scriptsPresent;
  final String scriptStatus;
  final String writingDirection;

  Map<String, Object?> toJson() => {
        'primary_language': primaryLanguage,
        'languages_present': languagesPresent,
        'scripts_present': scriptsPresent,
        'script_status': scriptStatus,
        'writing_direction': writingDirection,
        'conversion_applied': false,
      };

  static IrLanguageProfile fromJson(
    Map<String, dynamic> map,
  ) =>
      IrLanguageProfile(
        primaryLanguage: map['primary_language'] as String?,
        languagesPresent:
            (map['languages_present'] as List<dynamic>? ?? const [])
                .map((e) => e.toString())
                .toList(growable: false),
        scriptsPresent: (map['scripts_present'] as List<dynamic>? ?? const [])
            .map((e) => e.toString())
            .toList(growable: false),
        scriptStatus: (map['script_status'] as String?) ?? 'observed',
        writingDirection:
            (map['writing_direction'] as String?) ?? 'horizontal_ltr',
      );
}

final class CanonicalIrV22 {
  const CanonicalIrV22({
    this.irVersion = '2.2.0',
    required this.documentId,
    required this.createdAt,
    required this.sourceAssets,
    required this.content,
    this.metadata = const <String, Object?>{},
    this.reviewEvents = const <IrReviewEvent>[],
    this.warnings = const <String>[],
    this.extensions = const <String, Object?>{},
    this.languageProfile,
  });

  final String irVersion;
  final String documentId;
  final String createdAt;
  final List<IrSourceAsset> sourceAssets;
  final List<IrContentUnit> content;
  final Map<String, Object?> metadata;
  final List<IrReviewEvent> reviewEvents;
  final List<String> warnings;
  final Map<String, Object?> extensions;
  final IrLanguageProfile? languageProfile;

  List<IrBlock> get allBlocks =>
      content.expand((u) => u.blocks).toList(growable: false);

  String toMarkdown() {
    final sb = StringBuffer()
      ..writeln('---')
      ..writeln('ir_version: "$irVersion"')
      ..writeln('document_id: "$documentId"')
      ..writeln('created_at: "$createdAt"')
      ..writeln('---')
      ..writeln();

    for (final unit in content) {
      for (final block in unit.blocks) {
        final txt = block.effectiveText.trim();
        if (txt.isEmpty) continue;
        if (block.blockType == 'title') {
          sb.writeln('# $txt');
        } else if (block.blockType == 'heading') {
          sb.writeln('## $txt');
        } else if (block.blockType == 'equation') {
          sb.writeln('\$\$\n$txt\n\$\$');
        } else if (block.blockType == 'transcript' &&
            block.provenance.startMs != null) {
          final sec = (block.provenance.startMs! / 1000.0).toStringAsFixed(1);
          sb.writeln('- [${sec}s] $txt');
        } else {
          sb.writeln(txt);
        }
        sb.writeln();
      }
    }
    return sb.toString().trimRight();
  }

  /// Backward-compatible projection to legacy Dart `DigitizerDocumentIr` v2.0.
  DigitizerDocumentIr toLegacyV20({
    DigitizerPipelineKind pipeline = DigitizerPipelineKind.ocr,
  }) {
    final primaryAsset = sourceAssets.isNotEmpty ? sourceAssets.first : null;
    final legacyBlocks = <DigitizerBlock>[];
    for (final unit in content) {
      for (final b in unit.blocks) {
        final kind = switch (b.blockType) {
          'title' || 'heading' => 'heading',
          'equation' => 'formula',
          'transcript' => 'transcript',
          _ => 'paragraph',
        };
        legacyBlocks.add(
          DigitizerBlock(
            pageOrSegmentIndex: (unit.pageIndex ?? 0) + 1,
            kind: kind,
            text: b.effectiveText,
            confidence: b.confidence?.calibratedProbability ?? 1.0,
            startSec: b.provenance.startMs != null
                ? b.provenance.startMs! / 1000.0
                : null,
            endSec: b.provenance.endMs != null
                ? b.provenance.endMs! / 1000.0
                : null,
          ),
        );
      }
    }
    return DigitizerDocumentIr(
      schemaVersion: '2.0',
      sourcePath: primaryAsset?.uri ?? primaryAsset?.name ?? '',
      pipeline: pipeline,
      language: languageProfile?.primaryLanguage ??
          (metadata['language'] as String?) ??
          'vi',
      engineName: 'canonical_ir_v22_bridge',
      blocks: legacyBlocks,
      metadata: {
        ...metadata,
        'document_id': documentId,
        'upgraded_from_ir': irVersion,
      },
    );
  }

  /// Upgrades a legacy v2.0 `DigitizerDocumentIr` into full Canonical IR v2.2.0.
  static CanonicalIrV22 fromLegacyV20(
    DigitizerDocumentIr legacy, {
    required String documentId,
    String? createdAt,
  }) {
    final ts = createdAt ?? DateTime.now().toUtc().toIso8601String();
    const assetId = 'asset-1';
    final blocks = <IrBlock>[];
    for (var i = 0; i < legacy.blocks.length; i++) {
      final b = legacy.blocks[i];
      final blockType = switch (b.kind) {
        'heading' => 'heading',
        'formula' => 'equation',
        'transcript' => 'transcript',
        _ => 'paragraph',
      };
      blocks.add(
        IrBlock(
          blockId: 'blk-${i + 1}',
          blockType: blockType,
          readingOrder: i,
          textRaw: b.text,
          textNormalized: b.text,
          language: legacy.language,
          confidence: IrConfidence(
            calibratedProbability: b.confidence.clamp(0.0, 1.0),
            engine: legacy.engineName,
          ),
          provenance: IrProvenance(
            assetId: assetId,
            pageIndex: b.pageOrSegmentIndex > 0 ? b.pageOrSegmentIndex - 1 : 0,
            startMs: b.startSec != null ? (b.startSec! * 1000).round() : null,
            endMs: b.endSec != null ? (b.endSec! * 1000).round() : null,
            engine: legacy.engineName,
            unitId: 'unit-1',
          ),
        ),
      );
    }
    return CanonicalIrV22(
      documentId: documentId,
      createdAt: ts,
      metadata: {...legacy.metadata, 'language': legacy.language},
      sourceAssets: [
        IrSourceAsset(
          assetId: assetId,
          mediaType: legacy.pipeline == DigitizerPipelineKind.asr ||
                  legacy.pipeline == DigitizerPipelineKind.vad
              ? 'audio'
              : 'application/pdf',
          name: legacy.sourcePath.split(RegExp(r'[/\\]')).last,
          uri: legacy.sourcePath,
          languageHints: [legacy.language],
        ),
      ],
      content: [
        IrContentUnit(
          unitId: 'unit-1',
          unitType: legacy.pipeline == DigitizerPipelineKind.asr
              ? 'audio_segment'
              : 'page',
          pageIndex: 0,
          blocks: blocks,
        ),
      ],
      languageProfile: IrLanguageProfile(
        primaryLanguage: legacy.language,
        languagesPresent: [legacy.language],
        scriptsPresent: const ['Latn'],
      ),
    );
  }

  Map<String, Object?> toJson() => {
        'ir_version': irVersion,
        'document_id': documentId,
        'created_at': createdAt,
        'metadata': metadata,
        'source_assets':
            sourceAssets.map((a) => a.toJson()).toList(growable: false),
        'content': content.map((u) => u.toJson()).toList(growable: false),
        'review_events':
            reviewEvents.map((e) => e.toJson()).toList(growable: false),
        'warnings': warnings,
        'extensions': extensions,
        if (languageProfile != null)
          'language_profile': languageProfile!.toJson(),
      };

  static CanonicalIrV22 fromJson(Map<String, dynamic> map) => CanonicalIrV22(
        irVersion: (map['ir_version'] as String?) ?? '2.2.0',
        documentId: (map['document_id'] as String?) ?? 'doc-unknown',
        createdAt: (map['created_at'] as String?) ??
            DateTime.now().toUtc().toIso8601String(),
        metadata: Map<String, Object?>.from(
          map['metadata'] as Map<Object?, Object?>? ??
              const <Object?, Object?>{},
        ),
        sourceAssets: (map['source_assets'] as List<dynamic>? ?? const [])
            .whereType<Map<Object?, Object?>>()
            .map((e) => IrSourceAsset.fromJson(Map<String, dynamic>.from(e)))
            .toList(growable: false),
        content: (map['content'] as List<dynamic>? ?? const [])
            .whereType<Map<Object?, Object?>>()
            .map((e) => IrContentUnit.fromJson(Map<String, dynamic>.from(e)))
            .toList(growable: false),
        reviewEvents: (map['review_events'] as List<dynamic>? ?? const [])
            .whereType<Map<Object?, Object?>>()
            .map((e) => IrReviewEvent.fromJson(Map<String, dynamic>.from(e)))
            .toList(growable: false),
        warnings: (map['warnings'] as List<dynamic>? ?? const [])
            .map((e) => e.toString())
            .toList(growable: false),
        extensions: Map<String, Object?>.from(
          map['extensions'] as Map<Object?, Object?>? ??
              const <Object?, Object?>{},
        ),
        languageProfile: map['language_profile'] is Map<Object?, Object?>
            ? IrLanguageProfile.fromJson(
                Map<String, dynamic>.from(
                  map['language_profile'] as Map<Object?, Object?>,
                ),
              )
            : null,
      );
}

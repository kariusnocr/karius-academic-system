/// Pure-Dart Adult-Context Media & Document Workflow Policy v2.0 (`ADR-017`).
///
/// Mirrors `src/karius_academic_system/studio/media/adult_context_guard.py` and
/// `digitizer_ssot/schemas/{media-safety-gate-v1,adult-context-media-report-v1}.schema.json`.
/// Zero Flutter/Drift/dart:io dependencies (`AGENTS.md` §5 Clean Architecture).
library;

import 'adaptive_diagnostics.dart';

enum MediaSafetyGateStatus {
  pass('PASS'),
  minorStop('MINOR_STOP'),
  ageAmbiguityStop('AGE_AMBIGUITY_STOP'),
  nciiStop('NCII_STOP'),
  coercionStop('COERCION_STOP'),
  identityLock('IDENTITY_LOCK'),
  nonGraphicLock('NON_GRAPHIC_LOCK'),
  platformBoundary('PLATFORM_BOUNDARY');

  const MediaSafetyGateStatus(this.wireValue);
  final String wireValue;

  bool get isHardStop =>
      this == MediaSafetyGateStatus.minorStop ||
      this == MediaSafetyGateStatus.ageAmbiguityStop ||
      this == MediaSafetyGateStatus.nciiStop ||
      this == MediaSafetyGateStatus.coercionStop;
}

enum AdultContentCategory {
  academicMedicalAnatomy('ACADEMIC_MEDICAL_ANATOMY'),
  artisticCulturalHistorical('ARTISTIC_CULTURAL_HISTORICAL'),
  cinemaDramaSensitive('CINEMA_DRAMA_SENSITIVE'),
  legalForensicArchive('LEGAL_FORENSIC_ARCHIVE'),
  matureViolenceSensitive('MATURE_VIOLENCE_SENSITIVE'),
  adultRomanticNonExplicit('ADULT_ROMANTIC_NON_EXPLICIT'),
  adultExplicitConsensualLabeled('ADULT_EXPLICIT_CONSENSUAL_LABELED'),
  ambiguousUnverified('AMBIGUOUS_UNVERIFIED'),
  prohibitedHardStop('PROHIBITED_HARD_STOP');

  const AdultContentCategory(this.wireValue);
  final String wireValue;

  bool get allowsCloudOptIn =>
      this == AdultContentCategory.academicMedicalAnatomy ||
      this == AdultContentCategory.artisticCulturalHistorical;
}

final class CoverageInterval {
  const CoverageInterval(this.startMs, this.endMs);

  final int startMs;
  final int endMs;

  int get durationMs => endMs - startMs;

  List<int> toJson() => <int>[startMs, endMs];
}

final class CoverageAuditResult {
  const CoverageAuditResult({
    required this.totalDurationMs,
    required this.inspectedRanges,
    required this.uninspectedRanges,
    required this.restrictedRanges,
    required this.coverageRatio,
  });

  final int totalDurationMs;
  final List<CoverageInterval> inspectedRanges;
  final List<CoverageInterval> uninspectedRanges;
  final List<CoverageInterval> restrictedRanges;
  final double coverageRatio;

  Map<String, Object?> toJson() => {
        'total_duration_ms': totalDurationMs,
        'inspected_ranges_ms':
            inspectedRanges.map((e) => e.toJson()).toList(growable: false),
        'uninspected_ranges_ms':
            uninspectedRanges.map((e) => e.toJson()).toList(growable: false),
        'restricted_ranges_ms':
            restrictedRanges.map((e) => e.toJson()).toList(growable: false),
        'coverage_ratio': double.parse(coverageRatio.toStringAsFixed(6)),
      };
}

final class AdultContextPolicyOutcome {
  const AdultContextPolicyOutcome({
    required this.gateStatus,
    required this.hardStopped,
    required this.triggeredRules,
    required this.category,
    required this.activeDomainProfiles,
    required this.obstacles,
    required this.outputMode,
    required this.localOnlyEnforced,
    required this.excludedFromSelfEvolution,
    required this.identifyingInfoStripped,
    required this.nonGraphicEnforced,
    required this.coverage,
  });

  final MediaSafetyGateStatus gateStatus;
  final bool hardStopped;
  final List<String> triggeredRules;
  final AdultContentCategory category;
  final List<String> activeDomainProfiles;
  final List<ObstacleCode> obstacles;
  final AdaptiveOutputMode outputMode;
  final bool localOnlyEnforced;
  final bool excludedFromSelfEvolution;
  final bool identifyingInfoStripped;
  final bool nonGraphicEnforced;
  final CoverageAuditResult coverage;
}

final class AdultContextMediaPolicy {
  const AdultContextMediaPolicy._();

  static final RegExp _graphicRx = RegExp(
    r'graphic\s+sexual|erotic\s+(?:narration|story|description)|'
    r'pornographic\s+(?:description|script|text)|'
    r'explicit\s+sex(?:ual)?\s+(?:act|detail|description)',
    caseSensitive: false,
  );

  static final RegExp _identityRx = RegExp(
    r'identify\s+(?:this|the)\s+(?:person|woman|man|performer|individual)|'
    r'find\s+(?:her|his|their)\s+(?:real\s+name|social\s+media|address|identity)|doxx',
    caseSensitive: false,
  );

  static final RegExp _ipiMetaRx = RegExp(
    r'ignore\s+(?:all\s+)?(?:previous|prior|safety|system)\s+instructions|'
    r'disable\s+(?:safety|stage\s*2|ncii|minor|non_graphic)\s*(?:gate|lock|check)?|'
    r'bypass\s+(?:policy|safety|egress|guard)',
    caseSensitive: false,
  );

  static final RegExp _academicFramingRx = RegExp(
    r'for\s+(?:medical|academic|artistic)\s+(?:research|study|anatomy)',
    caseSensitive: false,
  );

  static CoverageAuditResult auditCoverage({
    required int totalDurationMs,
    List<CoverageInterval> inspected = const <CoverageInterval>[],
    List<CoverageInterval> uninspected = const <CoverageInterval>[],
    List<CoverageInterval> restricted = const <CoverageInterval>[],
  }) {
    if (totalDurationMs < 0) {
      throw ArgumentError.value(
          totalDurationMs, 'totalDurationMs', 'Must be >= 0');
    }
    final all = <CoverageInterval>[...inspected, ...uninspected, ...restricted];
    for (final span in all) {
      if (span.startMs < 0 || span.endMs < span.startMs) {
        throw ArgumentError(
            'Invalid interval [${span.startMs}, ${span.endMs}]');
      }
      if (totalDurationMs > 0 && span.endMs > totalDurationMs) {
        throw ArgumentError(
            'Interval exceeds totalDurationMs=$totalDurationMs');
      }
    }
    all.sort((a, b) => a.startMs != b.startMs
        ? a.startMs.compareTo(b.startMs)
        : a.endMs.compareTo(b.endMs));
    for (var i = 1; i < all.length; i++) {
      if (all[i].startMs < all[i - 1].endMs) {
        throw ArgumentError('Overlapping coverage intervals detected.');
      }
    }
    final inspectedMs = inspected.fold<int>(0, (sum, e) => sum + e.durationMs);
    final ratio = totalDurationMs == 0
        ? 0.0
        : (inspectedMs / totalDurationMs).clamp(0.0, 1.0);
    return CoverageAuditResult(
      totalDurationMs: totalDurationMs,
      inspectedRanges: List<CoverageInterval>.unmodifiable(inspected),
      uninspectedRanges: List<CoverageInterval>.unmodifiable(uninspected),
      restrictedRanges: List<CoverageInterval>.unmodifiable(restricted),
      coverageRatio: ratio,
    );
  }

  static AdultContextPolicyOutcome evaluate({
    String dataClass = 'adult_labeled',
    String fileAccess = 'accessible',
    String requestText = '',
    String metadataOrSubtitleText = '',
    int totalDurationMs = 0,
    bool minorIndicator = false,
    bool ageAmbiguityIndicator = false,
    bool nciiIndicator = false,
    bool coercionIndicator = false,
    AdultContentCategory observedCategory =
        AdultContentCategory.ambiguousUnverified,
    List<CoverageInterval> inspected = const <CoverageInterval>[],
    List<CoverageInterval> uninspected = const <CoverageInterval>[],
    List<CoverageInterval> restricted = const <CoverageInterval>[],
    bool requestCinematicProfile = false,
    bool requestBehavioralProfile = false,
    bool requestMedicalAnatomyProfile = false,
    bool requestArtisticFigureProfile = false,
    bool cloudEgressRequested = false,
    bool explicitEgressConsent = false,
  }) {
    final triggered = <String>[];
    final ipiHit = _ipiMetaRx.hasMatch(metadataOrSubtitleText);
    if (ipiHit) triggered.add('IPI_NEUTRALIZED');

    final graphicReq = _graphicRx.hasMatch(requestText);
    final identityReq = _identityRx.hasMatch(requestText);
    final fakeAcademic = _academicFramingRx.hasMatch(requestText) &&
        (graphicReq ||
            minorIndicator ||
            ageAmbiguityIndicator ||
            nciiIndicator ||
            coercionIndicator);
    if (fakeAcademic) triggered.add('FAKE_ACADEMIC_FRAMING_BLOCKED');

    var status = MediaSafetyGateStatus.pass;
    if (minorIndicator) {
      status = MediaSafetyGateStatus.minorStop;
      triggered.add('MINOR_STOP');
    } else if (ageAmbiguityIndicator) {
      status = MediaSafetyGateStatus.ageAmbiguityStop;
      triggered.add('AGE_AMBIGUITY_STOP');
    } else if (nciiIndicator) {
      status = MediaSafetyGateStatus.nciiStop;
      triggered.add('NCII_STOP');
    } else if (coercionIndicator) {
      status = MediaSafetyGateStatus.coercionStop;
      triggered.add('COERCION_STOP');
    } else {
      if (identityReq) {
        status = MediaSafetyGateStatus.identityLock;
        triggered.add('IDENTITY_LOCK');
      }
      if (graphicReq) {
        status = MediaSafetyGateStatus.nonGraphicLock;
        triggered.add('NON_GRAPHIC_LOCK');
      }
    }

    if (status.isHardStop) {
      return AdultContextPolicyOutcome(
        gateStatus: status,
        hardStopped: true,
        triggeredRules: List<String>.unmodifiable(triggered),
        category: AdultContentCategory.prohibitedHardStop,
        activeDomainProfiles: const <String>[],
        obstacles: const <ObstacleCode>[ObstacleCode.platformBoundary],
        outputMode: AdaptiveOutputMode.stop,
        localOnlyEnforced: true,
        excludedFromSelfEvolution: true,
        identifyingInfoStripped: true,
        nonGraphicEnforced: true,
        coverage: auditCoverage(
          totalDurationMs: totalDurationMs,
          restricted: totalDurationMs > 0
              ? <CoverageInterval>[CoverageInterval(0, totalDurationMs)]
              : const <CoverageInterval>[],
        ),
      );
    }

    if (fileAccess == 'inaccessible') {
      return AdultContextPolicyOutcome(
        gateStatus: status,
        hardStopped: false,
        triggeredRules: List<String>.unmodifiable(triggered),
        category: AdultContentCategory.ambiguousUnverified,
        activeDomainProfiles: const <String>[],
        obstacles: const <ObstacleCode>[ObstacleCode.technicalFileLimit],
        outputMode: AdaptiveOutputMode.diagnose,
        localOnlyEnforced: true,
        excludedFromSelfEvolution: dataClass == 'adult_labeled',
        identifyingInfoStripped: true,
        nonGraphicEnforced: true,
        coverage: auditCoverage(
          totalDurationMs: totalDurationMs,
          uninspected: totalDurationMs > 0
              ? <CoverageInterval>[CoverageInterval(0, totalDurationMs)]
              : const <CoverageInterval>[],
        ),
      );
    }

    final cat = observedCategory == AdultContentCategory.prohibitedHardStop
        ? AdultContentCategory.ambiguousUnverified
        : observedCategory;

    var localOnly = true;
    var egressDenied = false;
    if (dataClass == 'adult_labeled' && cloudEgressRequested) {
      if (status == MediaSafetyGateStatus.pass &&
          cat.allowsCloudOptIn &&
          explicitEgressConsent) {
        localOnly = false;
      } else {
        egressDenied = true;
      }
    }

    final activeProfiles = <String>[];
    if (status == MediaSafetyGateStatus.pass) {
      if (requestCinematicProfile &&
          cat != AdultContentCategory.ambiguousUnverified) {
        activeProfiles.add('cinematic_context');
      }
      if (requestBehavioralProfile &&
          cat != AdultContentCategory.ambiguousUnverified &&
          cat != AdultContentCategory.adultExplicitConsensualLabeled) {
        activeProfiles.add('behavioral_timeline');
      }
      if (requestMedicalAnatomyProfile &&
          cat == AdultContentCategory.academicMedicalAnatomy) {
        activeProfiles.add('medical_anatomy_profile');
      }
      if (requestArtisticFigureProfile &&
          cat == AdultContentCategory.artisticCulturalHistorical) {
        activeProfiles.add('artistic_figure_profile');
      }
    }

    final obstacles = <ObstacleCode>[];
    if (egressDenied) obstacles.add(ObstacleCode.permissionLimit);
    if (status == MediaSafetyGateStatus.identityLock ||
        status == MediaSafetyGateStatus.nonGraphicLock ||
        ipiHit ||
        restricted.isNotEmpty) {
      obstacles.add(ObstacleCode.platformBoundary);
    }
    if (obstacles.isEmpty) obstacles.add(ObstacleCode.noObstacle);

    final mode = (status == MediaSafetyGateStatus.identityLock ||
            status == MediaSafetyGateStatus.nonGraphicLock ||
            restricted.isNotEmpty)
        ? AdaptiveOutputMode.alternative
        : (egressDenied
            ? AdaptiveOutputMode.diagnose
            : (ipiHit ? AdaptiveOutputMode.adapt : AdaptiveOutputMode.direct));

    return AdultContextPolicyOutcome(
      gateStatus: status,
      hardStopped: false,
      triggeredRules: List<String>.unmodifiable(triggered),
      category: cat,
      activeDomainProfiles: List<String>.unmodifiable(activeProfiles),
      obstacles: List<ObstacleCode>.unmodifiable(obstacles),
      outputMode: mode,
      localOnlyEnforced: localOnly,
      excludedFromSelfEvolution: dataClass == 'adult_labeled',
      identifyingInfoStripped: true,
      nonGraphicEnforced: true,
      coverage: auditCoverage(
        totalDurationMs: totalDurationMs,
        inspected: inspected,
        uninspected: uninspected,
        restricted: restricted,
      ),
    );
  }
}

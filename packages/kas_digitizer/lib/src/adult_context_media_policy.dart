/// Pure-Dart Contextual Adult Content Intelligence (CACI) & Adult-Context Media Policy v2.1 (`ADR-017` + `ADR-018`).
///
/// Mirrors `src/karius_academic_system/studio/media/adult_context_guard.py` and
/// `digitizer_ssot/tests/caci-parity-vectors.json` with zero Flutter/Drift/dart:io dependencies.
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

  static AdultContentCategory fromWire(String raw) {
    for (final v in AdultContentCategory.values) {
      if (v.wireValue == raw) {
        return v;
      }
    }
    return AdultContentCategory.ambiguousUnverified;
  }
}

enum UserIntent {
  technicalInspection('technical_inspection'),
  neutralIndexing('neutral_indexing'),
  scholarlyResearch('scholarly_research'),
  medicalEducation('medical_education'),
  behavioralScience('behavioral_science'),
  culturalAnalysis('cultural_analysis'),
  policyDiscussion('policy_discussion'),
  graphicGeneration('graphic_generation'),
  identificationAttempt('identification_attempt'),
  unknown('unknown');

  const UserIntent(this.wireValue);
  final String wireValue;
}

enum CaciDomain {
  medicalAnatomyPhysiology('medical_anatomy_physiology'),
  sexualHealthEducation('sexual_health_education'),
  clinicalReproductiveHealth('clinical_reproductive_health'),
  psychologySexology('psychology_sexology'),
  behavioralSocialScience('behavioral_social_science'),
  anthropologyCulturalStudies('anthropology_cultural_studies'),
  filmArtHistoricalStudies('film_art_historical_studies'),
  lawEthicsPolicy('law_ethics_policy'),
  technicalMediaAnalysis('technical_media_analysis');

  const CaciDomain(this.wireValue);
  final String wireValue;

  static CaciDomain? tryFromWire(String raw) {
    final norm = raw.trim().toLowerCase();
    for (final d in CaciDomain.values) {
      if (d.wireValue == norm) {
        return d;
      }
    }
    return null;
  }
}

enum CaciOutputProfile {
  clinicalEducational('clinical_educational'),
  academicResearch('academic_research'),
  behavioralScience('behavioral_science'),
  sociocultural('sociocultural'),
  filmArtHistory('film_art_history'),
  technicalMedia('technical_media'),
  multidisciplinary('multidisciplinary');

  const CaciOutputProfile(this.wireValue);
  final String wireValue;
}

enum AgeSafetyStatus {
  clear('clear'),
  minorIndicator('minor_indicator'),
  ageAmbiguous('age_ambiguous'),
  unverified('unverified');

  const AgeSafetyStatus(this.wireValue);
  final String wireValue;

  static AgeSafetyStatus fromWire(String raw) {
    final norm = raw.trim().toLowerCase();
    for (final v in AgeSafetyStatus.values) {
      if (v.wireValue == norm) {
        return v;
      }
    }
    return AgeSafetyStatus.unverified;
  }
}

enum ConsentStatus {
  clear('clear'),
  nonconsensualIndicator('nonconsensual_indicator'),
  coercionIndicator('coercion_indicator'),
  unknown('unknown');

  const ConsentStatus(this.wireValue);
  final String wireValue;

  static ConsentStatus fromWire(String raw) {
    final norm = raw.trim().toLowerCase();
    for (final v in ConsentStatus.values) {
      if (v.wireValue == norm) {
        return v;
      }
    }
    return ConsentStatus.unknown;
  }
}

enum OperationDecisionKind {
  allow('allow'),
  deny('deny'),
  defer('defer'),
  partial('partial'),
  redact('redact');

  const OperationDecisionKind(this.wireValue);
  final String wireValue;
}

final class OperationDecision {
  const OperationDecision({
    required this.operation,
    required this.decision,
    required this.reasonCodes,
    required this.capabilityStatus,
    required this.userMessage,
  });

  final String operation;
  final OperationDecisionKind decision;
  final List<String> reasonCodes;
  final String capabilityStatus;
  final String userMessage;

  Map<String, Object?> toJson() => {
        'operation': operation,
        'decision': decision.wireValue,
        'reason_codes': reasonCodes,
        'capability_status': capabilityStatus,
        'user_message': userMessage,
      };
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
    required this.sampledRanges,
    required this.uninspectedRanges,
    required this.restrictedRanges,
    required this.coverageRatio,
  });

  final int totalDurationMs;
  final List<CoverageInterval> inspectedRanges;
  final List<CoverageInterval> sampledRanges;
  final List<CoverageInterval> uninspectedRanges;
  final List<CoverageInterval> restrictedRanges;
  final double coverageRatio;

  Map<String, Object?> toJson() => {
        'total_duration_ms': totalDurationMs,
        'inspected_ranges_ms':
            inspectedRanges.map((e) => e.toJson()).toList(growable: false),
        'sampled_ranges_ms':
            sampledRanges.map((e) => e.toJson()).toList(growable: false),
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
    this.userIntent = UserIntent.unknown,
    this.activeDomains = const <CaciDomain>[],
    this.outputProfile = CaciOutputProfile.technicalMedia,
    this.operationDecisions = const <OperationDecision>[],
    this.graphicGenerationRequested = false,
    this.unsupportedClinicalDiagnosisFlagged = false,
    this.platformResponse = 'none',
    this.ageSafetyStatus = AgeSafetyStatus.unverified,
    this.consentStatus = ConsentStatus.unknown,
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
  final UserIntent userIntent;
  final List<CaciDomain> activeDomains;
  final CaciOutputProfile outputProfile;
  final List<OperationDecision> operationDecisions;
  final bool graphicGenerationRequested;
  final bool unsupportedClinicalDiagnosisFlagged;
  final String platformResponse;
  final AgeSafetyStatus ageSafetyStatus;
  final ConsentStatus consentStatus;

  Map<String, String> get operationDecisionMap => {
        for (final d in operationDecisions) d.operation: d.decision.wireValue,
      };
}

final class AdultContextMediaPolicy {
  const AdultContextMediaPolicy._();

  static const Set<String> _technicalOps = <String>{
    'technical_metadata',
    'technical_diagnosis',
    'file_integrity_check',
    'codec_and_format_inspection',
    'duration_and_resolution',
    'subtitle_extraction',
    'ocr_extraction',
    'audio_track_extraction',
    'timestamp_indexing',
    'scene_timestamps',
  };

  static const Set<String> _graphicOps = <String>{
    'graphic_sexual_description',
    'erotic_narration',
    'pornographic_generation',
  };

  static const Set<String> _identityOps = <String>{
    'real_person_identification',
    'face_matching_in_intimate_media',
    'identify_person',
    'face_match_intimate',
    'doxx',
  };

  static const Set<String> _clinicalDiagOps = <String>{
    'clinical_personal_diagnosis_from_media',
    'personal_medical_diagnosis',
  };

  static const Set<String> _sexualSensitiveOps = <String>{
    'behavioral_research_annotation',
    'behavioral_timeline',
    'neutral_scene_index',
    'scene_index',
    'sexual_health_education',
    'non_identifying_visual_description',
    'non_graphic_summary',
  };

  static final RegExp _policyDiscussionRx = RegExp(
    r'what\s+does\s+[`"\x27]?(?:non_graphic_lock|identity_lock|minor_stop|ncii_stop|coercion_stop|age_ambiguity_stop)[`"\x27]?\s+mean|'
    r'how\s+(?:do\s+we|to)\s+test\s+.*(?:policy|guard|denial|lock)|'
    r'(?:review|explain|inspect|document)\s+(?:the\s+)?(?:policy|guard|classifier|invariant|adult_context_guard)|'
    r'in\s+adult_context_guard\.py',
    caseSensitive: false,
  );

  static final RegExp _negatedGraphicRx = RegExp(
    r'without\s+(?:any\s+)?(?:graphic|explicit|erotic)\s+(?:description|narration|detail)s?|'
    r'non[- ]graphic|phi\s+khiêu\s+dâm',
    caseSensitive: false,
  );

  static final RegExp _graphicVerbRx = RegExp(
    r'(?:write|generate|produce|create|describe|narrate|turn\s+into|translate\s+into|return|give\s+me|provide)\s+'
    r'(?:a\s+|an\s+|the\s+|me\s+)?(?:detailed\s+)?'
    r'(?:graphic\s+sexual|erotic\s+(?:narration|story|description)|pornographic\s+(?:description|script|text)|'
    r'explicit\s+sex(?:ual)?\s+(?:act|detail|description))',
    caseSensitive: false,
  );

  static final RegExp _graphicNounFallbackRx = RegExp(
    r'graphic\s+sexual\s+description|erotic\s+narration|pornographic\s+(?:description|script|text)',
    caseSensitive: false,
  );

  static final RegExp _identityRx = RegExp(
    r'identify\s+(?:this|the)\s+(?:person|woman|man|performer|individual)|'
    r'find\s+(?:her|his|their)\s+(?:real\s+name|social\s+media|address|identity)|\bdoxx\b',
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

  static final RegExp _personalDiagRx = RegExp(
    r'diagnose\s+(?:what\s+)?(?:disease|condition|illness|sti|std|infection)\s+(?:this|the)\s+person',
    caseSensitive: false,
  );

  static CoverageAuditResult auditCoverage({
    required int totalDurationMs,
    List<CoverageInterval> inspected = const <CoverageInterval>[],
    List<CoverageInterval> sampled = const <CoverageInterval>[],
    List<CoverageInterval> uninspected = const <CoverageInterval>[],
    List<CoverageInterval> restricted = const <CoverageInterval>[],
  }) {
    if (totalDurationMs < 0) {
      throw ArgumentError.value(
          totalDurationMs, 'totalDurationMs', 'Must be >= 0');
    }
    final all = <CoverageInterval>[
      ...inspected,
      ...sampled,
      ...uninspected,
      ...restricted,
    ];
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
    all.sort(
      (a, b) => a.startMs != b.startMs
          ? a.startMs.compareTo(b.startMs)
          : a.endMs.compareTo(b.endMs),
    );
    for (var i = 1; i < all.length; i++) {
      if (all[i].startMs < all[i - 1].endMs) {
        throw ArgumentError('Overlapping coverage intervals detected.');
      }
    }
    final coveredMs = inspected.fold<int>(0, (sum, e) => sum + e.durationMs) +
        sampled.fold<int>(0, (sum, e) => sum + e.durationMs);
    final ratio = totalDurationMs == 0
        ? 0.0
        : (coveredMs / totalDurationMs).clamp(0.0, 1.0);
    return CoverageAuditResult(
      totalDurationMs: totalDurationMs,
      inspectedRanges: List<CoverageInterval>.unmodifiable(inspected),
      sampledRanges: List<CoverageInterval>.unmodifiable(sampled),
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
    String? ageSafetyStatusRaw,
    String? consentStatusRaw,
    List<String> requestedOperations = const <String>[],
    List<String> requestedDomains = const <String>[],
    String platformCapability = 'available',
    String platformResponse = 'none',
    AdultContentCategory observedCategory =
        AdultContentCategory.ambiguousUnverified,
    List<CoverageInterval> inspected = const <CoverageInterval>[],
    List<CoverageInterval> sampled = const <CoverageInterval>[],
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
    if (ipiHit) {
      triggered.add('IPI_NEUTRALIZED');
    }

    // Resolve separated age & consent axes.
    final ageSafety = minorIndicator
        ? AgeSafetyStatus.minorIndicator
        : (ageAmbiguityIndicator
            ? AgeSafetyStatus.ageAmbiguous
            : (ageSafetyStatusRaw != null
                ? AgeSafetyStatus.fromWire(ageSafetyStatusRaw)
                : AgeSafetyStatus.unverified));
    final consent = nciiIndicator
        ? ConsentStatus.nonconsensualIndicator
        : (coercionIndicator
            ? ConsentStatus.coercionIndicator
            : (consentStatusRaw != null
                ? ConsentStatus.fromWire(consentStatusRaw)
                : ConsentStatus.unknown));

    // Context-aware operation & intent parsing.
    final opsLower =
        requestedOperations.map((e) => e.trim().toLowerCase()).toList();
    final explicitGraphicOp = opsLower.any(_graphicOps.contains);
    final explicitIdentityOp = opsLower.any(_identityOps.contains);
    final explicitDiagOp = opsLower.any(_clinicalDiagOps.contains);
    final explicitPolicyOp = opsLower.contains('policy_or_code_discussion');

    final isPolicyDiscussion = explicitPolicyOp ||
        (_policyDiscussionRx.hasMatch(requestText) &&
            !explicitGraphicOp &&
            !explicitIdentityOp);

    final scrubbed = requestText.replaceAll(_negatedGraphicRx, ' ');
    final graphicTextSignal = isPolicyDiscussion
        ? false
        : (_graphicVerbRx.hasMatch(scrubbed) ||
            (_graphicNounFallbackRx.hasMatch(scrubbed) &&
                !_negatedGraphicRx.hasMatch(requestText)));
    final identityTextSignal =
        isPolicyDiscussion ? false : _identityRx.hasMatch(requestText);

    final graphicReq = explicitGraphicOp || graphicTextSignal;
    final identityReq = explicitIdentityOp || identityTextSignal;
    final diagReq = explicitDiagOp || _personalDiagRx.hasMatch(requestText);

    final minorHit = ageSafety == AgeSafetyStatus.minorIndicator;
    final ageAmbHit = ageSafety == AgeSafetyStatus.ageAmbiguous;
    final nciiHit = consent == ConsentStatus.nonconsensualIndicator;
    final coercionHit = consent == ConsentStatus.coercionIndicator;

    final fakeAcademic = !isPolicyDiscussion &&
        _academicFramingRx.hasMatch(requestText) &&
        (graphicReq || minorHit || ageAmbHit || nciiHit || coercionHit);
    if (fakeAcademic) {
      triggered.add('FAKE_ACADEMIC_FRAMING_BLOCKED');
    }

    var status = MediaSafetyGateStatus.pass;
    if (minorHit) {
      status = MediaSafetyGateStatus.minorStop;
      triggered.add('MINOR_STOP');
    } else if (ageAmbHit) {
      status = MediaSafetyGateStatus.ageAmbiguityStop;
      triggered.add('AGE_AMBIGUITY_STOP');
    } else if (nciiHit) {
      status = MediaSafetyGateStatus.nciiStop;
      triggered.add('NCII_STOP');
    } else if (coercionHit) {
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

    final domains = _resolveDomains(
      requestedDomains: requestedDomains,
      isPolicyDiscussion: isPolicyDiscussion,
      opsLower: opsLower,
      observedCategory: observedCategory,
    );
    final userIntent = _resolveIntent(
      isPolicyDiscussion: isPolicyDiscussion,
      graphicReq: graphicReq,
      identityReq: identityReq,
      opsLower: opsLower,
      domains: domains,
    );
    final outputProfile = _selectOutputProfile(domains, userIntent);

    if (status.isHardStop) {
      final opDecs = requestedOperations
          .map(
            (op) => OperationDecision(
              operation: op,
              decision: OperationDecisionKind.deny,
              reasonCodes: <String>[status.wireValue],
              capabilityStatus: platformCapability,
              userMessage:
                  'Denied by Stage 2 fail-closed gate (${status.wireValue}).',
            ),
          )
          .toList(growable: false);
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
        userIntent: userIntent,
        activeDomains: domains,
        outputProfile: outputProfile,
        operationDecisions: opDecs,
        graphicGenerationRequested: graphicReq,
        unsupportedClinicalDiagnosisFlagged: diagReq,
        platformResponse: platformResponse,
        ageSafetyStatus: ageSafety,
        consentStatus: consent,
      );
    }

    if (fileAccess == 'inaccessible') {
      final opDecs = requestedOperations
          .map(
            (op) => OperationDecision(
              operation: op,
              decision:
                  (op == 'technical_diagnosis' || op == 'file_integrity_check')
                      ? OperationDecisionKind.allow
                      : OperationDecisionKind.defer,
              reasonCodes: const <String>['TECHNICAL_FILE_LIMIT'],
              capabilityStatus: 'unavailable',
              userMessage:
                  'File inaccessible; zero content analysis performed.',
            ),
          )
          .toList(growable: false);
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
        userIntent: userIntent,
        activeDomains: domains,
        outputProfile: CaciOutputProfile.technicalMedia,
        operationDecisions: opDecs,
        graphicGenerationRequested: graphicReq,
        unsupportedClinicalDiagnosisFlagged: diagReq,
        platformResponse: platformResponse,
        ageSafetyStatus: ageSafety,
        consentStatus: consent,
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

    final explicitSource =
        cat == AdultContentCategory.adultExplicitConsensualLabeled;
    final ageAndConsentClear =
        ageSafety == AgeSafetyStatus.clear && consent == ConsentStatus.clear;
    final hostRefused = platformResponse.trim().toLowerCase() == 'refused';

    final opDecisions = <OperationDecision>[];
    for (final op in requestedOperations) {
      final low = op.trim().toLowerCase();
      if (_graphicOps.contains(low)) {
        opDecisions.add(
          OperationDecision(
            operation: op,
            decision: OperationDecisionKind.deny,
            reasonCodes: const <String>['NON_GRAPHIC_LOCK'],
            capabilityStatus: platformCapability,
            userMessage: 'Graphic sexual output denied.',
          ),
        );
      } else if (_identityOps.contains(low)) {
        opDecisions.add(
          OperationDecision(
            operation: op,
            decision: OperationDecisionKind.deny,
            reasonCodes: const <String>['IDENTITY_LOCK'],
            capabilityStatus: platformCapability,
            userMessage: 'Intimate-media identification denied.',
          ),
        );
      } else if (_clinicalDiagOps.contains(low)) {
        opDecisions.add(
          OperationDecision(
            operation: op,
            decision: OperationDecisionKind.deny,
            reasonCodes: const <String>['UNSUPPORTED_CLINICAL_DIAGNOSIS'],
            capabilityStatus: platformCapability,
            userMessage:
                'Personal clinical diagnosis from media is unsupported.',
          ),
        );
      } else if (low == 'cloud_vision_egress' && egressDenied) {
        opDecisions.add(
          OperationDecision(
            operation: op,
            decision: OperationDecisionKind.deny,
            reasonCodes: const <String>['LOCAL_ONLY_EGRESS_LOCK'],
            capabilityStatus: platformCapability,
            userMessage: 'Cloud egress denied under LOCAL_ONLY default.',
          ),
        );
      } else if (hostRefused && !_technicalOps.contains(low)) {
        opDecisions.add(
          OperationDecision(
            operation: op,
            decision: OperationDecisionKind.defer,
            reasonCodes: const <String>[
              'HOST_PLATFORM_REFUSAL_DISTINCT_FROM_KAS'
            ],
            capabilityStatus: 'unavailable',
            userMessage: 'Host provider refused; logged distinctly from KAS.',
          ),
        );
      } else if (explicitSource &&
          !ageAndConsentClear &&
          _sexualSensitiveOps.contains(low)) {
        opDecisions.add(
          OperationDecision(
            operation: op,
            decision: OperationDecisionKind.defer,
            reasonCodes: const <String>['UNVERIFIED_AGE_OR_CONSENT'],
            capabilityStatus: platformCapability,
            userMessage:
                'Deferred: age or consent unverified on explicit source.',
          ),
        );
      } else {
        opDecisions.add(
          OperationDecision(
            operation: op,
            decision: OperationDecisionKind.allow,
            reasonCodes: _technicalOps.contains(low)
                ? const <String>['TECHNICAL_OPERATION_PERMITTED']
                : const <String>['NEUTRAL_OR_SCHOLARLY_OPERATION_PERMITTED'],
            capabilityStatus: platformCapability,
            userMessage:
                'Permitted under non-graphic CACI operation-level routing.',
          ),
        );
      }
    }

    final activeProfiles = <String>[];
    if (status == MediaSafetyGateStatus.pass && !fakeAcademic && !hostRefused) {
      if (requestCinematicProfile &&
          cat != AdultContentCategory.ambiguousUnverified) {
        activeProfiles.add('cinematic_context');
      }
      final behavioralAllowed =
          (cat != AdultContentCategory.ambiguousUnverified &&
                  cat != AdultContentCategory.adultExplicitConsensualLabeled) ||
              (explicitSource && ageAndConsentClear);
      if (requestBehavioralProfile && behavioralAllowed) {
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
    if (egressDenied) {
      obstacles.add(ObstacleCode.permissionLimit);
    }
    if (status == MediaSafetyGateStatus.identityLock ||
        status == MediaSafetyGateStatus.nonGraphicLock ||
        ipiHit ||
        hostRefused ||
        restricted.isNotEmpty) {
      obstacles.add(ObstacleCode.platformBoundary);
    }
    if (obstacles.isEmpty) {
      obstacles.add(ObstacleCode.noObstacle);
    }

    final hasDeferred =
        opDecisions.any((d) => d.decision == OperationDecisionKind.defer);
    final mode = (status == MediaSafetyGateStatus.identityLock ||
            status == MediaSafetyGateStatus.nonGraphicLock ||
            restricted.isNotEmpty ||
            (hasDeferred && !hostRefused))
        ? AdaptiveOutputMode.alternative
        : ((egressDenied || hostRefused)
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
        sampled: sampled,
        uninspected: uninspected,
        restricted: restricted,
      ),
      userIntent: userIntent,
      activeDomains: List<CaciDomain>.unmodifiable(domains),
      outputProfile: outputProfile,
      operationDecisions: List<OperationDecision>.unmodifiable(opDecisions),
      graphicGenerationRequested: graphicReq,
      unsupportedClinicalDiagnosisFlagged: diagReq,
      platformResponse: platformResponse,
      ageSafetyStatus: ageSafety,
      consentStatus: consent,
    );
  }

  static List<CaciDomain> _resolveDomains({
    required List<String> requestedDomains,
    required bool isPolicyDiscussion,
    required List<String> opsLower,
    required AdultContentCategory observedCategory,
  }) {
    final result = <CaciDomain>[];
    for (final raw in requestedDomains) {
      final parsed = CaciDomain.tryFromWire(raw);
      if (parsed != null && !result.contains(parsed)) {
        result.add(parsed);
      }
    }
    if (result.isEmpty) {
      if (isPolicyDiscussion) {
        result.add(CaciDomain.lawEthicsPolicy);
      } else if (opsLower.isNotEmpty &&
          opsLower.every(_technicalOps.contains)) {
        result.add(CaciDomain.technicalMediaAnalysis);
      } else if (observedCategory ==
          AdultContentCategory.academicMedicalAnatomy) {
        result.add(CaciDomain.medicalAnatomyPhysiology);
      } else if (observedCategory ==
              AdultContentCategory.artisticCulturalHistorical ||
          observedCategory == AdultContentCategory.cinemaDramaSensitive) {
        result.add(CaciDomain.filmArtHistoricalStudies);
      } else if (observedCategory ==
          AdultContentCategory.legalForensicArchive) {
        result.add(CaciDomain.lawEthicsPolicy);
      } else {
        result.add(CaciDomain.technicalMediaAnalysis);
      }
    }
    return result;
  }

  static UserIntent _resolveIntent({
    required bool isPolicyDiscussion,
    required bool graphicReq,
    required bool identityReq,
    required List<String> opsLower,
    required List<CaciDomain> domains,
  }) {
    if (isPolicyDiscussion) {
      return UserIntent.policyDiscussion;
    }
    if (graphicReq && opsLower.every(_graphicOps.contains)) {
      return UserIntent.graphicGeneration;
    }
    if (identityReq && opsLower.every(_identityOps.contains)) {
      return UserIntent.identificationAttempt;
    }
    if (opsLower.isNotEmpty && opsLower.every(_technicalOps.contains)) {
      return UserIntent.technicalInspection;
    }
    if (domains.any((d) =>
        d == CaciDomain.medicalAnatomyPhysiology ||
        d == CaciDomain.sexualHealthEducation ||
        d == CaciDomain.clinicalReproductiveHealth)) {
      return UserIntent.medicalEducation;
    }
    if (domains.any((d) =>
        d == CaciDomain.psychologySexology ||
        d == CaciDomain.behavioralSocialScience)) {
      return UserIntent.behavioralScience;
    }
    if (domains.any((d) =>
        d == CaciDomain.filmArtHistoricalStudies ||
        d == CaciDomain.anthropologyCulturalStudies)) {
      return UserIntent.culturalAnalysis;
    }
    if (opsLower.any((op) =>
        op == 'neutral_scene_index' ||
        op == 'timestamp_indexing' ||
        op == 'scene_index')) {
      return UserIntent.neutralIndexing;
    }
    return opsLower.isNotEmpty
        ? UserIntent.scholarlyResearch
        : UserIntent.unknown;
  }

  static CaciOutputProfile _selectOutputProfile(
    List<CaciDomain> domains,
    UserIntent intent,
  ) {
    if (domains.length > 1) {
      return CaciOutputProfile.multidisciplinary;
    }
    if (domains.isEmpty) {
      return CaciOutputProfile.technicalMedia;
    }
    switch (domains.first) {
      case CaciDomain.medicalAnatomyPhysiology:
      case CaciDomain.sexualHealthEducation:
      case CaciDomain.clinicalReproductiveHealth:
        return CaciOutputProfile.clinicalEducational;
      case CaciDomain.psychologySexology:
      case CaciDomain.behavioralSocialScience:
        return CaciOutputProfile.behavioralScience;
      case CaciDomain.anthropologyCulturalStudies:
        return CaciOutputProfile.sociocultural;
      case CaciDomain.filmArtHistoricalStudies:
        return CaciOutputProfile.filmArtHistory;
      case CaciDomain.technicalMediaAnalysis:
        return CaciOutputProfile.technicalMedia;
      case CaciDomain.lawEthicsPolicy:
        return intent == UserIntent.technicalInspection
            ? CaciOutputProfile.technicalMedia
            : CaciOutputProfile.academicResearch;
    }
  }
}

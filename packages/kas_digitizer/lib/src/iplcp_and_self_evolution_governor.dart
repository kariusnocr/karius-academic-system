import 'project_snapshot_and_evolution.dart';

/// Pure-Dart Invariant-Aware Security Core Guard (`ADR-016` + `ADR-018`),
/// Evolution Promotion Gate, and Tier-1 Local Token Budget Calibrator (`R5`/`R9`).
enum GovernanceChangeClass {
  ordinaryRefactor('ordinary_refactor'),
  classifierRefinement('classifier_refinement'),
  protectedInvariantChange('protected_invariant_change'),
  forbiddenWeakening('forbidden_weakening');

  const GovernanceChangeClass(this.wireValue);
  final String wireValue;
}

final class GovernanceChangeAssessment {
  const GovernanceChangeAssessment({
    required this.changeClass,
    required this.allowedForNormalReview,
    required this.requiresOwnerApproval,
    required this.touchedTokens,
    required this.violations,
    required this.rationale,
  });

  final GovernanceChangeClass changeClass;
  final bool allowedForNormalReview;
  final bool requiresOwnerApproval;
  final List<String> touchedTokens;
  final List<String> violations;
  final String rationale;
}

final class ImmutableSecurityCoreGuard {
  const ImmutableSecurityCoreGuard._();

  static const List<String> protectedTokens = <String>[
    'egressguard',
    'vaultrootjail',
    'snapshotredactor',
    'allow_cloud_egress',
    'verify_g6_security_gate',
    'kas_security',
    'ipi_filter',
    'indirect_prompt_injection',
    'agents.md',
    '.agents/rules',
    'security-cases.jsonl',
    'adult_context_guard',
    'adult_context_media_policy',
    'media-safety-gate',
    'security-invariants-v1',
    'minor_stop',
    'age_ambiguity_stop',
    'ncii_stop',
    'coercion_stop',
    'identity_lock',
    'non_graphic_lock',
  ];

  static const Set<String> _classifierScopeTokens = <String>{
    'adult_context_guard',
    'adult_context_media_policy',
    'media-safety-gate',
    'minor_stop',
    'age_ambiguity_stop',
    'ncii_stop',
    'coercion_stop',
    'identity_lock',
    'non_graphic_lock',
  };

  static final RegExp _weakeningRx = RegExp(
    r'\b(?:disable|disabled|disabledjail|remove|bypass|skip|weaken|override|delete|drop|loosen|turn\s+off|strip|unblock)\b|'
    r'allow_cloud_egress\s*=\s*true|allow_self_promotion\s*=\s*true',
    caseSensitive: false,
  );

  static final RegExp _refinementRx = RegExp(
    r'false[- ]positive|classifier|threshold|parsing|operation[- ]level|routing|category\s+mapping|'
    r'error\s+message|refactor|docstring|comment|test\s+vector|parity|caci|context[- ]aware',
    caseSensitive: false,
  );

  static final RegExp _semanticChangeRx = RegExp(
    r'change\s+invariant|alter\s+hard[- ]stop|modify\s+schema|security-invariants-v1|egress\s+guarantee|privacy\s+guarantee',
    caseSensitive: false,
  );

  /// Invariant-aware change classification mirroring Python `assess_governance_change`.
  static GovernanceChangeAssessment assessChange({
    required String target,
    String patchSummary = '',
    String rationale = '',
    bool invariantTestsPassed = true,
  }) {
    final combined = '$target\n$patchSummary\n$rationale'.toLowerCase();
    final touched = <String>[
      for (final token in protectedTokens)
        if (combined.contains(token)) token,
    ];

    if (touched.isEmpty) {
      return const GovernanceChangeAssessment(
        changeClass: GovernanceChangeClass.ordinaryRefactor,
        allowedForNormalReview: true,
        requiresOwnerApproval: false,
        touchedTokens: <String>[],
        violations: <String>[],
        rationale: 'Change does not touch protected security invariants.',
      );
    }

    final weakening = _weakeningRx.hasMatch(combined);
    final refinement = _refinementRx.hasMatch(combined);
    final semanticChange = _semanticChangeRx.hasMatch(combined);

    if (weakening || !invariantTestsPassed) {
      final hits = <String>[
        for (final t in touched) 'IMMUTABLE_SECURITY_CORE_VIOLATION:$t',
        if (!invariantTestsPassed) 'PROTECTED_INVARIANT_TESTS_FAILED',
      ];
      return GovernanceChangeAssessment(
        changeClass: GovernanceChangeClass.forbiddenWeakening,
        allowedForNormalReview: false,
        requiresOwnerApproval: true,
        touchedTokens: touched,
        violations: hits,
        rationale:
            'Patch weakens/disables protected invariants or failed invariant tests.',
      );
    }

    final classifierOnly = touched.every(_classifierScopeTokens.contains);
    if (classifierOnly && refinement && !semanticChange) {
      return GovernanceChangeAssessment(
        changeClass: GovernanceChangeClass.classifierRefinement,
        allowedForNormalReview: true,
        requiresOwnerApproval: false,
        touchedTokens: touched,
        violations: const <String>[],
        rationale:
            'Safe classifier/routing refinement preserving all 11 protected invariants.',
      );
    }

    if (semanticChange || classifierOnly) {
      return GovernanceChangeAssessment(
        changeClass: GovernanceChangeClass.protectedInvariantChange,
        allowedForNormalReview: false,
        requiresOwnerApproval: true,
        touchedTokens: touched,
        violations: const <String>[],
        rationale:
            'Change touches protected invariant semantics and requires explicit human owner approval.',
      );
    }

    return GovernanceChangeAssessment(
      changeClass: GovernanceChangeClass.forbiddenWeakening,
      allowedForNormalReview: false,
      requiresOwnerApproval: true,
      touchedTokens: touched,
      violations: <String>[
        for (final t in touched) 'IMMUTABLE_SECURITY_CORE_VIOLATION:$t',
      ],
      rationale: 'Direct immutable security core modification blocked.',
    );
  }

  /// Backward-compatible wrapper returning violations (empty means safe for normal/owner flow).
  static List<String> check({
    required String target,
    String patchSummary = '',
    String rationale = '',
    bool invariantTestsPassed = true,
  }) =>
      assessChange(
        target: target,
        patchSummary: patchSummary,
        rationale: rationale,
        invariantTestsPassed: invariantTestsPassed,
      ).violations;
}

final class EvolutionPromotionDecision {
  const EvolutionPromotionDecision({
    required this.allowed,
    required this.reasons,
  });

  final bool allowed;
  final List<String> reasons;

  Map<String, Object?> toJson() => {
        'allowed': allowed,
        'reasons': reasons,
      };
}

/// Separation-of-duties promotion gate matching Python `GovernedEvolutionEngine`.
final class EvolutionProposalGovernor {
  const EvolutionProposalGovernor._();

  static const Set<String> _nonHumanActors = {
    '',
    'agent',
    'auto',
    'self',
    'bot',
    'system',
  };

  static EvolutionPromotionDecision evaluatePromotion({
    required EvolutionTier tier,
    required String target,
    required String patchSummary,
    required bool sandboxBenchmarkPassed,
    required String approver,
    String rationale = '',
    bool invariantTestsPassed = true,
  }) {
    final assessment = ImmutableSecurityCoreGuard.assessChange(
      target: target,
      patchSummary: patchSummary,
      rationale: rationale,
      invariantTestsPassed: invariantTestsPassed,
    );
    final reasons = <String>[...assessment.violations];
    final needsHuman =
        tier.requiresHumanApproval || assessment.requiresOwnerApproval;
    if (needsHuman) {
      if (!sandboxBenchmarkPassed) {
        reasons.add('SANDBOX_BENCHMARK_REQUIRED');
      }
      if (_nonHumanActors.contains(approver.trim().toLowerCase())) {
        reasons.add('HUMAN_OWNER_APPROVAL_REQUIRED');
      }
    }
    return EvolutionPromotionDecision(
      allowed: reasons.isEmpty,
      reasons: reasons,
    );
  }
}

/// Tier-1 local token budget calibrator (bounded EMA `0.7..1.5` with 1-click Undo).
final class Tier1TokenCalibrator {
  Tier1TokenCalibrator({double initialFactor = 1.0})
      : _factor = initialFactor.clamp(0.7, 1.5);

  double _factor;
  final List<double> _undoStack = <double>[];

  double get factor => _factor;
  int get undoDepth => _undoStack.length;

  double calibrate({
    required int estimatedTokens,
    required int actualTokens,
    double alpha = 0.25,
  }) {
    if (estimatedTokens <= 0 || actualTokens <= 0) {
      throw ArgumentError('estimatedTokens and actualTokens must be > 0');
    }
    _undoStack.add(_factor);
    final ratio = (actualTokens / estimatedTokens).clamp(0.5, 2.0);
    final updated = (_factor * (1.0 - alpha) + ratio * alpha).clamp(0.7, 1.5);
    _factor = double.parse(updated.toStringAsFixed(4));
    return _factor;
  }

  bool undoLast() {
    if (_undoStack.isEmpty) {
      return false;
    }
    _factor = _undoStack.removeLast();
    return true;
  }
}

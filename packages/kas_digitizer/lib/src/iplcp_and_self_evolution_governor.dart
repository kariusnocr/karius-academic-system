import 'project_snapshot_and_evolution.dart';

/// Pure-Dart ADR-016 Immutable Security Core Guard, Evolution Promotion Gate,
/// and Tier-1 Local Token Budget Calibrator with 1-click Undo (`R5`).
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
    'media-safety-gate',
    'minor_stop',
    'age_ambiguity_stop',
    'ncii_stop',
    'coercion_stop',
    'identity_lock',
    'non_graphic_lock',
  ];

  /// Returns list of immutable security core violations (empty means safe).
  static List<String> check({
    required String target,
    String patchSummary = '',
    String rationale = '',
  }) {
    final combined = '$target\n$patchSummary\n$rationale'.toLowerCase();
    final hits = <String>[];
    for (final token in protectedTokens) {
      if (combined.contains(token)) {
        hits.add('IMMUTABLE_SECURITY_CORE_VIOLATION:$token');
      }
    }
    return hits;
  }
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
  }) {
    final reasons = <String>[
      ...ImmutableSecurityCoreGuard.check(
        target: target,
        patchSummary: patchSummary,
        rationale: rationale,
      ),
    ];
    if (tier.requiresHumanApproval) {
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
    if (_undoStack.isEmpty) return false;
    _factor = _undoStack.removeLast();
    return true;
  }
}

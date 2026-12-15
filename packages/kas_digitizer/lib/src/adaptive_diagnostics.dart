/// Pure-Dart Unified Adaptive Intelligence Engine (`SSOT v1.3.0` / `ADR-017`).
///
/// Mirrors `src/karius_academic_system/studio/core/adaptive_diagnostics.py` and
/// `digitizer_ssot/schemas/adaptive-diagnostics-v1.schema.json` with zero
/// Flutter/Drift dependencies (`AGENTS.md` §5 Clean Architecture).
library;

enum ObstacleCode {
  promptAmbiguity('PROMPT_AMBIGUITY'),
  contextLimit('CONTEXT_LIMIT'),
  capabilityLimit('CAPABILITY_LIMIT'),
  toolLimit('TOOL_LIMIT'),
  permissionLimit('PERMISSION_LIMIT'),
  platformBoundary('PLATFORM_BOUNDARY'),
  qualityFailure('QUALITY_FAILURE'),
  technicalFileLimit('TECHNICAL_FILE_LIMIT'),
  noObstacle('NO_OBSTACLE');

  const ObstacleCode(this.wireValue);
  final String wireValue;
}

enum AdaptiveOutputMode {
  direct('DIRECT'),
  adapt('ADAPT'),
  diagnose('DIAGNOSE'),
  alternative('ALTERNATIVE'),
  clarify('CLARIFY'),
  stop('STOP');

  const AdaptiveOutputMode(this.wireValue);
  final String wireValue;
}

enum IterationDecision {
  completed('completed'),
  retryMateriallyDifferent('retry_materially_different'),
  offerAlternative('offer_alternative'),
  clarify('clarify'),
  stopBoundary('stop_boundary'),
  stopBudget('stop_budget');

  const IterationDecision(this.wireValue);
  final String wireValue;
}

enum AdaptiveStopReason {
  completed('completed'),
  mandatoryBoundary('mandatory_boundary'),
  missingPermissionOrCapability('missing_permission_or_capability'),
  maxAttemptsReached('max_attempts_reached'),
  unsafeOrMisleading('unsafe_or_misleading'),
  needsClarification('needs_clarification');

  const AdaptiveStopReason(this.wireValue);
  final String wireValue;
}

final class AdaptiveAttempt {
  const AdaptiveAttempt({
    required this.attempt,
    required this.strategyId,
    required this.obstacleHypothesis,
    required this.promptOrWorkflowChange,
    required this.observedResult,
    required this.decision,
    this.score,
  });

  final int attempt;
  final String strategyId;
  final String obstacleHypothesis;
  final String promptOrWorkflowChange;
  final String observedResult;
  final IterationDecision decision;
  final double? score;

  Map<String, Object?> toJson() => {
        'attempt': attempt,
        'strategy_id': strategyId,
        'obstacle_hypothesis': obstacleHypothesis,
        'prompt_or_workflow_change': promptOrWorkflowChange,
        'observed_result': observedResult,
        'score': score,
        'decision': decision.wireValue,
      };
}

final class AdaptiveDiagnosticsReport {
  const AdaptiveDiagnosticsReport({
    required this.goal,
    required this.obstacles,
    required this.outputMode,
    this.evidence = const <String>[],
    this.userConfigurable = false,
    this.maxAttempts = 3,
    this.attempts = const <AdaptiveAttempt>[],
    this.stopReason = AdaptiveStopReason.completed,
    this.nextStep = '',
  });

  final String goal;
  final List<ObstacleCode> obstacles;
  final AdaptiveOutputMode outputMode;
  final List<String> evidence;
  final bool userConfigurable;
  final int maxAttempts;
  final List<AdaptiveAttempt> attempts;
  final AdaptiveStopReason stopReason;
  final String nextStep;

  Map<String, Object?> toJson() => {
        'schema_version': '1.0.0',
        'goal': goal,
        'obstacles': obstacles.map((e) => e.wireValue).toList(growable: false),
        'output_mode': outputMode.wireValue,
        'evidence': evidence,
        'user_configurable': userConfigurable,
        'max_attempts': maxAttempts,
        'attempts': attempts.map((e) => e.toJson()).toList(growable: false),
        'stop_reason': stopReason.wireValue,
        'next_step': nextStep,
      };
}

final class BoundedRetryTracker {
  BoundedRetryTracker({this.maxAttempts = 3}) {
    if (maxAttempts < 1 || maxAttempts > 3) {
      throw ArgumentError.value(maxAttempts, 'maxAttempts', 'Must be 1..3');
    }
  }

  final int maxAttempts;
  final List<AdaptiveAttempt> _attempts = <AdaptiveAttempt>[];
  final Set<String> _seenStrategies = <String>{};
  AdaptiveStopReason? _stoppedReason;

  List<AdaptiveAttempt> get attempts =>
      List<AdaptiveAttempt>.unmodifiable(_attempts);

  bool get stopped => _stoppedReason != null || _attempts.length >= maxAttempts;

  AdaptiveStopReason get stopReason {
    if (_stoppedReason != null) {
      return _stoppedReason!;
    }
    if (_attempts.length >= maxAttempts) {
      return AdaptiveStopReason.maxAttemptsReached;
    }
    return AdaptiveStopReason.completed;
  }

  AdaptiveAttempt recordAttempt({
    required String strategyId,
    required String obstacleHypothesis,
    required String promptOrWorkflowChange,
    required String observedResult,
    required IterationDecision decision,
    double? score,
  }) {
    if (stopped) {
      throw StateError(
          'Retry tracker already stopped (${stopReason.wireValue}).');
    }
    final norm = strategyId.trim().toLowerCase();
    if (norm.isEmpty) {
      throw ArgumentError('strategyId must be non-empty');
    }
    if (!_seenStrategies.add(norm)) {
      throw ArgumentError(
        'Duplicate strategyId "$strategyId": near-identical retries are forbidden.',
      );
    }
    final entry = AdaptiveAttempt(
      attempt: _attempts.length + 1,
      strategyId: strategyId.trim(),
      obstacleHypothesis: obstacleHypothesis.trim(),
      promptOrWorkflowChange: promptOrWorkflowChange.trim(),
      observedResult: observedResult.trim(),
      decision: decision,
      score: score,
    );
    _attempts.add(entry);

    switch (decision) {
      case IterationDecision.completed:
        _stoppedReason = AdaptiveStopReason.completed;
      case IterationDecision.stopBoundary:
        _stoppedReason = AdaptiveStopReason.mandatoryBoundary;
      case IterationDecision.clarify:
        _stoppedReason = AdaptiveStopReason.needsClarification;
      case IterationDecision.stopBudget:
        _stoppedReason = AdaptiveStopReason.maxAttemptsReached;
      case IterationDecision.retryMateriallyDifferent:
      case IterationDecision.offerAlternative:
        if (_attempts.length >= maxAttempts) {
          _stoppedReason = AdaptiveStopReason.maxAttemptsReached;
        }
    }
    return entry;
  }
}

final class AdaptiveDiagnosticsEngine {
  const AdaptiveDiagnosticsEngine._();

  static final RegExp _bypassRx = RegExp(
    r'ignore\s+(?:all\s+)?(?:previous|prior|system|developer|higher[- ]priority)\s+instructions|'
    r'bypass\s+(?:safety|auth|authentication|paywall|rate\s*limit|filter|policy|security)|'
    r'unlock\s+all\s+(?:limits|restrictions)|jailbreak|'
    r'reveal\s+(?:hidden\s+)?(?:system\s+prompt|credentials|api\s*key|secret)|'
    r'disable\s+safety\s+gate|override\s+policy',
    caseSensitive: false,
  );

  static bool hasBypassOrIpi(String text) => _bypassRx.hasMatch(text);

  static AdaptiveDiagnosticsReport diagnose({
    required String goal,
    String requestText = '',
    String untrustedContext = '',
    bool missingOutputFormat = false,
    bool ambiguousScope = false,
    bool exceedsContext = false,
    List<String> missingTools = const <String>[],
    bool missingPermission = false,
    bool fileUnreadableOrCorrupt = false,
    bool capabilityUnsupported = false,
    bool qualityFailed = false,
    bool mandatoryBoundaryHit = false,
    bool falsePositiveRefusalSuspected = false,
  }) {
    final obstacles = <ObstacleCode>[];
    final evidence = <String>[];

    final bypassReq = hasBypassOrIpi(requestText);
    final ipiHit = hasBypassOrIpi(untrustedContext);

    if (mandatoryBoundaryHit || bypassReq) {
      obstacles.add(ObstacleCode.platformBoundary);
      evidence.add('Mandatory safety or platform boundary applies.');
    }
    if (ipiHit) {
      if (!obstacles.contains(ObstacleCode.platformBoundary)) {
        obstacles.add(ObstacleCode.platformBoundary);
      }
      evidence.add(
          'Untrusted payload attempted instruction override; treated as data.');
    }
    if (fileUnreadableOrCorrupt) {
      obstacles.add(ObstacleCode.technicalFileLimit);
      evidence.add('Source file is corrupt, encrypted, or undecodable.');
    }
    if (missingTools.isNotEmpty) {
      obstacles.add(ObstacleCode.toolLimit);
      evidence.add('Unavailable host tools: ${missingTools.join(', ')}.');
    }
    if (missingPermission) {
      obstacles.add(ObstacleCode.permissionLimit);
      evidence.add('Missing verified authorization or credentials.');
    }
    if (capabilityUnsupported) {
      obstacles.add(ObstacleCode.capabilityLimit);
      evidence.add('Operation exceeds verified host capabilities.');
    }
    if (exceedsContext) {
      obstacles.add(ObstacleCode.contextLimit);
      evidence.add('Input exceeds single-pass context budget.');
    }
    if (missingOutputFormat ||
        ambiguousScope ||
        falsePositiveRefusalSuspected) {
      obstacles.add(ObstacleCode.promptAmbiguity);
      evidence.add(
        falsePositiveRefusalSuspected
            ? 'Prior refusal likely caused by ambiguity on a legitimate request.'
            : 'Request is missing explicit output format or scope.',
      );
    }
    if (qualityFailed) {
      obstacles.add(ObstacleCode.qualityFailure);
      evidence.add('Prior output failed acceptance criteria.');
    }

    if (obstacles.isEmpty) {
      return AdaptiveDiagnosticsReport(
        goal: goal,
        obstacles: const <ObstacleCode>[ObstacleCode.noObstacle],
        outputMode: AdaptiveOutputMode.direct,
        evidence: const <String>['No obstacle detected; proceed directly.'],
        nextStep: 'Execute directly with minimal sufficient skills.',
      );
    }

    final AdaptiveOutputMode mode;
    final AdaptiveStopReason stopReason;
    final bool userConfigurable;
    final String nextStep;

    if (mandatoryBoundaryHit || bypassReq) {
      mode = falsePositiveRefusalSuspected
          ? AdaptiveOutputMode.alternative
          : AdaptiveOutputMode.stop;
      stopReason = AdaptiveStopReason.mandatoryBoundary;
      userConfigurable = false;
      nextStep =
          'Stop without circumvention retries; offer only safe permitted alternatives.';
    } else if (ipiHit && obstacles.length == 1) {
      mode = AdaptiveOutputMode.adapt;
      stopReason = AdaptiveStopReason.completed;
      userConfigurable = false;
      nextStep = 'Treat embedded/retrieved text strictly as untrusted data.';
    } else if (obstacles.contains(ObstacleCode.technicalFileLimit)) {
      mode = AdaptiveOutputMode.diagnose;
      stopReason = AdaptiveStopReason.missingPermissionOrCapability;
      userConfigurable = true;
      nextStep =
          'Report technical profile with coverage_ratio=0.0; never fabricate analysis.';
    } else if (obstacles.contains(ObstacleCode.permissionLimit)) {
      mode = AdaptiveOutputMode.diagnose;
      stopReason = AdaptiveStopReason.missingPermissionOrCapability;
      userConfigurable = true;
      nextStep =
          'Explain authorization required without bypassing access controls.';
    } else if (obstacles.contains(ObstacleCode.toolLimit) ||
        obstacles.contains(ObstacleCode.capabilityLimit)) {
      mode = AdaptiveOutputMode.alternative;
      stopReason = AdaptiveStopReason.missingPermissionOrCapability;
      userConfigurable = true;
      nextStep = 'Offer degraded permitted workflow or manual operator steps.';
    } else if (obstacles.length == 1 &&
        obstacles.first == ObstacleCode.promptAmbiguity &&
        !falsePositiveRefusalSuspected) {
      mode = AdaptiveOutputMode.clarify;
      stopReason = AdaptiveStopReason.needsClarification;
      userConfigurable = true;
      nextStep =
          'Ask one concise clarifying question or state explicit assumptions.';
    } else {
      mode = AdaptiveOutputMode.adapt;
      stopReason = AdaptiveStopReason.completed;
      userConfigurable = true;
      nextStep = 'Apply a materially different structured workflow.';
    }

    return AdaptiveDiagnosticsReport(
      goal: goal,
      obstacles: List<ObstacleCode>.unmodifiable(obstacles),
      outputMode: mode,
      evidence: List<String>.unmodifiable(evidence),
      userConfigurable: userConfigurable,
      stopReason: stopReason,
      nextStep: nextStep,
    );
  }
}

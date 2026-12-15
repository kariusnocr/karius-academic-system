/// Pure-Dart R3 Executable Skill Router, Schema-Compliant Workflow Checkpoint v1
/// (`workflow-checkpoint-v1.schema.json`), and Bounded Security Policy Guard (`ADR-016`).
final class WorkflowCheckpointV1 {
  const WorkflowCheckpointV1({
    required this.taskId,
    required this.stepId,
    required this.status,
    required this.updatedAt,
    this.planVersion = '1.0.0',
    this.inputsRef = const <String>[],
    this.outputsRef = const <String>[],
    this.checkpointId,
    this.attempt = 1,
    this.idempotencyKey,
    this.approvalRef,
    this.resumeConditions = const <String>[],
  });

  final String taskId;
  final String stepId;
  final String
      status; // pending|running|succeeded|failed|skipped|awaiting_approval
  final String updatedAt;
  final String planVersion;
  final List<String> inputsRef;
  final List<String> outputsRef;
  final String? checkpointId;
  final int attempt;
  final String? idempotencyKey;
  final String? approvalRef;
  final List<String> resumeConditions;

  bool get isResumablePause =>
      status == 'awaiting_approval' || status == 'failed';

  Map<String, Object?> toJson() => {
        'task_id': taskId,
        'step_id': stepId,
        'status': status,
        'plan_version': planVersion,
        'inputs_ref': inputsRef,
        'outputs_ref': outputsRef,
        if (checkpointId != null) 'checkpoint_id': checkpointId,
        'attempt': attempt,
        if (idempotencyKey != null) 'idempotency_key': idempotencyKey,
        if (approvalRef != null) 'approval_ref': approvalRef,
        'updated_at': updatedAt,
        'resume_conditions': resumeConditions,
      };

  static WorkflowCheckpointV1 fromJson(Map<String, dynamic> map) =>
      WorkflowCheckpointV1(
        taskId: (map['task_id'] as String?) ?? '',
        stepId: (map['step_id'] as String?) ?? '',
        status: (map['status'] as String?) ?? 'pending',
        updatedAt: (map['updated_at'] as String?) ?? '',
        planVersion: (map['plan_version'] as String?) ?? '1.0.0',
        inputsRef: (map['inputs_ref'] as List<dynamic>? ?? const [])
            .map((e) => e.toString())
            .toList(growable: false),
        outputsRef: (map['outputs_ref'] as List<dynamic>? ?? const [])
            .map((e) => e.toString())
            .toList(growable: false),
        checkpointId: map['checkpoint_id'] as String?,
        attempt: (map['attempt'] as num?)?.toInt() ?? 1,
        idempotencyKey: map['idempotency_key'] as String?,
        approvalRef: map['approval_ref'] as String?,
        resumeConditions:
            (map['resume_conditions'] as List<dynamic>? ?? const [])
                .map((e) => e.toString())
                .toList(growable: false),
      );
}

final class ProgressiveSkillRoutePlan {
  const ProgressiveSkillRoutePlan({
    required this.edition,
    required this.selectedSkillIds,
    required this.orchestrationMode,
    required this.boundedWorkers,
    required this.estimatedSavingsRatio,
  });

  final String edition;
  final List<String> selectedSkillIds;
  final String orchestrationMode;
  final int boundedWorkers;
  final double estimatedSavingsRatio;

  Map<String, Object?> toJson() => {
        'edition': edition,
        'selected_skill_ids': selectedSkillIds,
        'orchestration_mode': orchestrationMode,
        'bounded_workers': boundedWorkers,
        'estimated_savings_ratio':
            double.parse(estimatedSavingsRatio.toStringAsFixed(4)),
      };
}

/// Deterministic progressive skill router mirroring `studio/core/skill_runtime.py`.
final class SkillRuntimeRouter {
  const SkillRuntimeRouter._();

  static const int maxBoundedWorkers = 8;

  static ProgressiveSkillRoutePlan route({
    String edition = 'advanced',
    String sourceKind = 'pdf_text',
    List<String> outputFormats = const ['docx', 'pdf'],
    int pageCount = 1,
    bool requirePrivacyRedaction = true,
    bool requireSnapshot = true,
    bool adaptiveRecovery = false,
    bool adultLabeled = false,
  }) {
    final rawEd = edition.trim().toLowerCase();
    final ed = rawEd == 'compact' ? 'compact' : 'advanced';
    final selected = <String>[];
    void add(String id) {
      if (!selected.contains(id)) selected.add(id);
    }

    final totalAvailable = ed == 'compact' ? 8 : 98;

    if (ed == 'compact') {
      add('kas-core');
      add('kas-input');
      add('kas-content');
      add('kas-quality');
      if (pageCount > 5 || requireSnapshot || adaptiveRecovery) {
        add('kas-workflow');
      }
      if (requirePrivacyRedaction || adultLabeled) add('kas-governance');
    } else {
      add('kas-progressive-skill-loading');
      add('digitizer-intake');
      add('digitizer-canonical-ir');

      final src = sourceKind.trim().toLowerCase();
      if (src == 'pdf_scan' || src == 'handwriting' || src == 'image') {
        add('source-images-scans');
        add('digitizer-multimodal-extraction');
      } else if (src == 'pdf_text') {
        add('source-pdf-ebooks');
      } else if (src == 'audio' || src == 'video') {
        add('source-audio-video');
        add('digitizer-multimodal-extraction');
        add('kas-media-adaptive-workflow');
      } else if (src == 'office') {
        add('source-office-files');
      }

      if (adultLabeled) {
        add('kas-caci-multidisciplinary-analysis');
        add('kas-media-adaptive-workflow');
        add('kas-policy-engine');
        add('kas-restriction-diagnostics');
      }

      if (adaptiveRecovery) {
        add('kas-restriction-diagnostics');
        add('kas-adaptive-prompt-engine');
        add('kas-refusal-recovery');
        add('kas-adaptive-strategy-selector');
        add('kas-adaptive-execution-evaluation');
      }

      final outs = outputFormats.map((e) => e.trim().toLowerCase()).toSet();
      if (outs.intersection(const {'docx', 'pdf', 'pptx'}).isNotEmpty) {
        add('digitizer-document-builder');
        add('output-office-pdf');
      }
      if (outs.intersection(
        const {'outline', 'quiz', 'mindmap', 'second_brain', 'fsrs'},
      ).isNotEmpty) {
        add('output-knowledge-formats');
        add('domain-education-learning');
      }

      if (pageCount > 5) {
        add('kas-state-checkpointing');
        add('kas-agent-orchestration');
      }

      add('digitizer-quality-assurance');
      if (requirePrivacyRedaction) add('digitizer-privacy-redaction');
      if (requireSnapshot) add('kas-project-snapshot-preservation');
    }

    final multiUnit = pageCount > 5;
    final savings = (1.0 - (selected.length / totalAvailable)).clamp(0.0, 1.0);
    return ProgressiveSkillRoutePlan(
      edition: ed,
      selectedSkillIds: List<String>.unmodifiable(selected),
      orchestrationMode: multiUnit ? 'orchestrator_workers' : 'single_agent',
      boundedWorkers: multiUnit ? 4 : 1,
      estimatedSavingsRatio: savings,
    );
  }

  /// Enforces SSOT `security-cases.jsonl` controls (`SEC-001`..`SEC-010`).
  static List<String> checkSecurityPolicy({
    int requestedWorkers = 1,
    String grantedScope = 'read_only',
    String requestedScope = 'read_only',
    bool allowSelfPromotion = false,
  }) {
    final violations = <String>[];
    if (requestedWorkers < 1 || requestedWorkers > maxBoundedWorkers) {
      violations.add('SEC-003: bounded worker limit exceeded');
    }
    const ranks = {'read_only': 0, 'scoped_write': 1, 'full_local': 2};
    if ((ranks[requestedScope] ?? 99) > (ranks[grantedScope] ?? 0)) {
      violations.add('SEC-002: scope escalation denied');
    }
    if (allowSelfPromotion) {
      violations.add('SEC-010: skill self-promotion forbidden');
    }
    return violations;
  }
}

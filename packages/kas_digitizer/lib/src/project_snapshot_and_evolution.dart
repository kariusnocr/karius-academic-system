/// IPLCP (In-Project Living Code Preservation), 4-Tier Self-Evolution Governance,
/// and deterministic Token Budget Estimator for KAS Digitizer Studio (`ADR-016`).
enum KasDeliveryChannel {
  kasApp('kas_app'),
  kasCli('kas_cli'),
  aiPluginSkill('ai_plugin_skill'),
  promptText('prompt_text'),
  promptFile('prompt_file');

  const KasDeliveryChannel(this.wireName);
  final String wireName;

  static KasDeliveryChannel fromWireName(String raw) => values.firstWhere(
        (v) => v.wireName == raw,
        orElse: () => KasDeliveryChannel.kasApp,
      );
}

enum EvolutionTier {
  tier1AutoLocal('tier1_auto_local'),
  tier2PromptSkillPatch('tier2_prompt_skill_patch'),
  tier3SubprogramPromotion('tier3_subprogram_promotion'),
  tier4ArchitectureSchema('tier4_architecture_schema');

  const EvolutionTier(this.wireName);
  final String wireName;

  /// Enforces ADR-016 separation of duties: only Tier 1 may auto-apply locally with Undo.
  bool get requiresHumanApproval => this != EvolutionTier.tier1AutoLocal;

  static EvolutionTier fromWireName(String raw) => values.firstWhere(
        (v) => v.wireName == raw,
        orElse: () => EvolutionTier.tier2PromptSkillPatch,
      );
}

/// Deterministic secret & personal path redactor matching `kas_project_bootstrap.py` and `AGENTS.md`.
final class SnapshotRedactor {
  const SnapshotRedactor._();

  static final List<(RegExp, String Function(Match))> _rules = [
    (
      RegExp(
        r'(authorization\s*[:=]\s*(?:bearer|basic)\s+)[^\s"\x27]+',
        caseSensitive: false,
      ),
      (m) => '${m.group(1)}[REDACTED]',
    ),
    (
      RegExp(r'(x-goog-api-key\s*[:=]\s*)[^\s"\x27]+', caseSensitive: false),
      (m) => '${m.group(1)}[REDACTED]',
    ),
    (
      RegExp(r'([?&](?:api_?key|key|token|access_token)=)[^&\s"\x27]+'),
      (m) => '${m.group(1)}[REDACTED]',
    ),
    (
      RegExp(r'https?://[^/\s:@]+:[^/\s@]+@'),
      (_) => 'https://[REDACTED_CREDENTIALS]@',
    ),
    (
      RegExp(
        r'\b(?:sk-[A-Za-z0-9_-]{16,}|AIza[0-9A-Za-z_-]{20,}|ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|AKIA[0-9A-Z]{16})\b',
      ),
      (_) => '[REDACTED_SECRET]',
    ),
    (
      RegExp(
        r'\b(kas_session|kas_lan_device)=([^;\s"\x27]+)',
        caseSensitive: false,
      ),
      (m) => '${m.group(1)}=[REDACTED]',
    ),
    (RegExp(r'[A-Za-z]:\\Users\\[^\\/\s"\x27]+'), (_) => '<USER_HOME>'),
    (RegExp(r'/(?:home|Users)/[^/\s"\x27]+'), (_) => '<USER_HOME>'),
  ];

  static ({String redacted, int findingsStripped}) redact(String raw) {
    var current = raw;
    var count = 0;
    for (final (pattern, replacer) in _rules) {
      current = current.replaceAllMapped(pattern, (m) {
        count++;
        return replacer(m);
      });
    }
    return (redacted: current, findingsStripped: count);
  }
}

final class TokenBudgetPlan {
  const TokenBudgetPlan({
    required this.edition,
    required this.sourceKind,
    required this.recommendedUnits,
    required this.orchestrationMode,
    required this.skillOverheadTokens,
    required this.inputTokens,
    required this.outputTokens,
    required this.qaTokens,
    required this.totalTokensWithMargin,
  });

  final String edition;
  final String sourceKind;
  final int recommendedUnits;
  final String orchestrationMode; // 'single_agent' | 'orchestrator_workers'
  final int skillOverheadTokens;
  final int inputTokens;
  final int outputTokens;
  final int qaTokens;
  final int totalTokensWithMargin;

  Map<String, Object?> toJson() => {
        'edition': edition,
        'source_kind': sourceKind,
        'recommended_units': recommendedUnits,
        'orchestration_mode': orchestrationMode,
        'skill_overhead_tokens': skillOverheadTokens,
        'input_tokens': inputTokens,
        'output_tokens': outputTokens,
        'qa_tokens': qaTokens,
        'retry_margin_ratio': 0.15,
        'total_tokens_with_margin': totalTokensWithMargin,
      };
}

/// Deterministic token & orchestration planner aligned 1:1 with `kas_project_bootstrap.py`.
final class TokenBudgetEstimator {
  const TokenBudgetEstimator._();

  static TokenBudgetPlan estimate({
    required int estimatedChars,
    int pageCount = 1,
    int mediaAssetCount = 0,
    String edition = 'advanced',
    String sourceKind = 'pdf_text',
  }) {
    final normEdition =
        edition.trim().toLowerCase() == 'compact' ? 'compact' : 'advanced';
    final skillOverhead = normEdition == 'compact' ? 1400 : 4200;
    final textTokens = estimatedChars <= 0
        ? 1
        : (estimatedChars / 2.8).round().clamp(1, 1 << 30);
    final visionPerPage =
        (sourceKind == 'pdf_scan' || sourceKind == 'handwriting')
            ? 900
            : (mediaAssetCount > 0 ? 250 : 0);
    final visionTokens = pageCount * visionPerPage + mediaAssetCount * 450;
    final inputTokens = textTokens + visionTokens;
    final outputTokens = (textTokens * 1.15).round() + mediaAssetCount * 120;
    final qaTokens = ((textTokens + outputTokens) * 0.18).round();
    final subtotal = skillOverhead + inputTokens + outputTokens + qaTokens;
    final totalWithMargin = (subtotal * 1.15).round();

    final recommendedUnits = (pageCount <= 5 && estimatedChars <= 8000)
        ? 1
        : (((pageCount < 1 ? 1 : pageCount) + 9) ~/ 10).clamp(2, 64);

    return TokenBudgetPlan(
      edition: normEdition,
      sourceKind: sourceKind,
      recommendedUnits: recommendedUnits,
      orchestrationMode:
          recommendedUnits == 1 ? 'single_agent' : 'orchestrator_workers',
      skillOverheadTokens: skillOverhead,
      inputTokens: inputTokens,
      outputTokens: outputTokens,
      qaTokens: qaTokens,
      totalTokensWithMargin: totalWithMargin,
    );
  }
}

final class EvolutionImprovementCandidate {
  const EvolutionImprovementCandidate({
    required this.tier,
    required this.kind,
    required this.target,
    required this.rationale,
    this.artifactPath,
  });

  final EvolutionTier tier;
  final String kind;
  final String target;
  final String rationale;
  final String? artifactPath;

  bool get requiresHumanApproval => tier.requiresHumanApproval;

  Map<String, Object?> toJson() => {
        'tier': tier.wireName,
        'kind': kind,
        'target': target,
        'rationale': SnapshotRedactor.redact(rationale).redacted,
        'artifact_path': artifactPath,
        'requires_human_approval': requiresHumanApproval,
      };
}

final class EvolutionPacket {
  const EvolutionPacket({
    this.schemaVersion = '1.0.0',
    required this.packetId,
    required this.projectId,
    required this.createdAt,
    required this.kasSsotVersion,
    required this.deliveryChannel,
    required this.unitCount,
    required this.sourceChars,
    required this.outputChars,
    required this.fpr,
    this.tokensEstimated,
    this.tokensActual,
    this.candidateImprovements = const <EvolutionImprovementCandidate>[],
  });

  final String schemaVersion;
  final String packetId;
  final String projectId;
  final String createdAt;
  final String kasSsotVersion;
  final KasDeliveryChannel deliveryChannel;
  final int unitCount;
  final int sourceChars;
  final int outputChars;
  final double fpr;
  final int? tokensEstimated;
  final int? tokensActual;
  final List<EvolutionImprovementCandidate> candidateImprovements;

  Map<String, Object?> toJson() => {
        'schema_version': schemaVersion,
        'packet_id': packetId,
        'project_id': projectId,
        'created_at': createdAt,
        'kas_ssot_version': kasSsotVersion,
        'delivery_channel': deliveryChannel.wireName,
        'redaction_verified': true,
        'metrics': {
          'unit_count': unitCount,
          'source_chars': sourceChars,
          'output_chars': outputChars,
          'fpr': double.parse(fpr.toStringAsFixed(6)),
          'estimated_cer': null,
          'estimated_wer': null,
          'tokens_estimated': tokensEstimated,
          'tokens_actual': tokensActual,
          'vlm_escalation_rate': null,
        },
        'recurring_defects': const <Object?>[],
        'candidate_improvements': candidateImprovements
            .map((c) => c.toJson())
            .toList(growable: false),
      };
}

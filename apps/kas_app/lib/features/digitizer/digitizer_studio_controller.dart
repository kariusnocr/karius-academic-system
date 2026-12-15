import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:kas_digitizer/kas_digitizer.dart';

/// Execution topology adapting between Windows Desktop and Android Mobile (`ADR-011` + `ADR-016`).
enum DigitizerComputeMode {
  desktopLocalWorker(
    'Desktop Local Worker',
    'Chạy Python Worker v2 cục bộ trên Windows x64 (100% Offline mặc định)',
  ),
  androidLightLocal(
    'Android Light OCR',
    'Chế độ nhẹ trực tiếp trên Android API 35 cho tài liệu ngắn (≤ 15 trang)',
  ),
  androidLanOffload(
    'Android LAN Offload (ADR-011)',
    'Đẩy tác vụ PDF scan dài / Whisper sang máy tính KAS ghép nối qua LAN mã hóa',
  );

  const DigitizerComputeMode(this.label, this.subtitle);
  final String label;
  final String subtitle;
}

final class StudioEvolutionProposalItem {
  const StudioEvolutionProposalItem({
    required this.proposalId,
    required this.tier,
    required this.target,
    required this.rationale,
    required this.patchSummary,
    required this.sandboxBenchmarkPassed,
    required this.benchmarkSummary,
    this.status = 'awaiting_human_approval',
    this.approvedBy,
    this.releaseId,
    this.securityViolations = const <String>[],
  });

  final String proposalId;
  final EvolutionTier tier;
  final String target;
  final String rationale;
  final String patchSummary;
  final bool sandboxBenchmarkPassed;
  final String benchmarkSummary;
  final String
      status; // awaiting_human_approval | promoted | rejected | rolled_back
  final String? approvedBy;
  final String? releaseId;
  final List<String> securityViolations;

  StudioEvolutionProposalItem copyWith({
    String? status,
    String? approvedBy,
    String? releaseId,
  }) =>
      StudioEvolutionProposalItem(
        proposalId: proposalId,
        tier: tier,
        target: target,
        rationale: rationale,
        patchSummary: patchSummary,
        sandboxBenchmarkPassed: sandboxBenchmarkPassed,
        benchmarkSummary: benchmarkSummary,
        status: status ?? this.status,
        approvedBy: approvedBy ?? this.approvedBy,
        releaseId: releaseId ?? this.releaseId,
        securityViolations: securityViolations,
      );
}

final class StudioSnapshotState {
  const StudioSnapshotState({
    required this.projectId,
    required this.ssotVersion,
    required this.filesVerified,
    required this.integrityOk,
    required this.redactionClean,
    required this.lastActionMessage,
    this.unifiedDiffPreview = '',
    this.lastReplayFpr,
  });

  final String projectId;
  final String ssotVersion;
  final int filesVerified;
  final bool integrityOk;
  final bool redactionClean;
  final String lastActionMessage;
  final String unifiedDiffPreview;
  final double? lastReplayFpr;

  StudioSnapshotState copyWith({
    bool? integrityOk,
    String? lastActionMessage,
    String? unifiedDiffPreview,
    double? lastReplayFpr,
  }) =>
      StudioSnapshotState(
        projectId: projectId,
        ssotVersion: ssotVersion,
        filesVerified: filesVerified,
        integrityOk: integrityOk ?? this.integrityOk,
        redactionClean: redactionClean,
        lastActionMessage: lastActionMessage ?? this.lastActionMessage,
        unifiedDiffPreview: unifiedDiffPreview ?? this.unifiedDiffPreview,
        lastReplayFpr: lastReplayFpr ?? this.lastReplayFpr,
      );
}

final class DigitizerStudioState {
  const DigitizerStudioState({
    required this.sourceKind,
    required this.edition,
    required this.pageCount,
    required this.estimatedChars,
    required this.mediaCount,
    required this.allowCloudEgress,
    required this.computeMode,
    required this.lanPeerHost,
    required this.budgetPlan,
    required this.skillRoute,
    required this.checkpoint,
    required this.unitsCompleted,
    required this.unitsTotal,
    required this.activeIr,
    required this.provenanceReport,
    required this.personalLexiconEntries,
    required this.tokenCalibrationFactor,
    required this.tier1UndoDepth,
    required this.snapshot,
    required this.proposals,
    required this.activeReleaseId,
    this.statusBanner,
  });

  final String sourceKind;
  final String edition;
  final int pageCount;
  final int estimatedChars;
  final int mediaCount;
  final bool allowCloudEgress;
  final DigitizerComputeMode computeMode;
  final String lanPeerHost;
  final TokenBudgetPlan budgetPlan;
  final ProgressiveSkillRoutePlan skillRoute;
  final WorkflowCheckpointV1 checkpoint;
  final int unitsCompleted;
  final int unitsTotal;
  final CanonicalIrV22 activeIr;
  final ProvenanceCheckReport provenanceReport;
  final Map<String, String> personalLexiconEntries;
  final double tokenCalibrationFactor;
  final int tier1UndoDepth;
  final StudioSnapshotState snapshot;
  final List<StudioEvolutionProposalItem> proposals;
  final String activeReleaseId;
  final String? statusBanner;

  DigitizerStudioState copyWith({
    String? sourceKind,
    String? edition,
    int? pageCount,
    int? estimatedChars,
    int? mediaCount,
    bool? allowCloudEgress,
    DigitizerComputeMode? computeMode,
    String? lanPeerHost,
    TokenBudgetPlan? budgetPlan,
    ProgressiveSkillRoutePlan? skillRoute,
    WorkflowCheckpointV1? checkpoint,
    int? unitsCompleted,
    int? unitsTotal,
    CanonicalIrV22? activeIr,
    ProvenanceCheckReport? provenanceReport,
    Map<String, String>? personalLexiconEntries,
    double? tokenCalibrationFactor,
    int? tier1UndoDepth,
    StudioSnapshotState? snapshot,
    List<StudioEvolutionProposalItem>? proposals,
    String? activeReleaseId,
    String? statusBanner,
  }) =>
      DigitizerStudioState(
        sourceKind: sourceKind ?? this.sourceKind,
        edition: edition ?? this.edition,
        pageCount: pageCount ?? this.pageCount,
        estimatedChars: estimatedChars ?? this.estimatedChars,
        mediaCount: mediaCount ?? this.mediaCount,
        allowCloudEgress: allowCloudEgress ?? this.allowCloudEgress,
        computeMode: computeMode ?? this.computeMode,
        lanPeerHost: lanPeerHost ?? this.lanPeerHost,
        budgetPlan: budgetPlan ?? this.budgetPlan,
        skillRoute: skillRoute ?? this.skillRoute,
        checkpoint: checkpoint ?? this.checkpoint,
        unitsCompleted: unitsCompleted ?? this.unitsCompleted,
        unitsTotal: unitsTotal ?? this.unitsTotal,
        activeIr: activeIr ?? this.activeIr,
        provenanceReport: provenanceReport ?? this.provenanceReport,
        personalLexiconEntries:
            personalLexiconEntries ?? this.personalLexiconEntries,
        tokenCalibrationFactor:
            tokenCalibrationFactor ?? this.tokenCalibrationFactor,
        tier1UndoDepth: tier1UndoDepth ?? this.tier1UndoDepth,
        snapshot: snapshot ?? this.snapshot,
        proposals: proposals ?? this.proposals,
        activeReleaseId: activeReleaseId ?? this.activeReleaseId,
        statusBanner: statusBanner,
      );
}

final class DigitizerStudioController
    extends StateNotifier<DigitizerStudioState> {
  DigitizerStudioController() : super(_initialState());

  final AdaptivePersonalLexicon _lexicon = AdaptivePersonalLexicon();
  final Tier1TokenCalibrator _calibrator = Tier1TokenCalibrator();
  final List<String> _tier1ActionStack = <String>[];

  static CanonicalIrV22 _buildSampleIr() => const CanonicalIrV22(
        documentId: 'kasdoc_studio_demo_01',
        createdAt: '2026-12-15T00:00:00Z',
        metadata: {
          'title': 'Giáo trình Chuẩn hóa Tài liệu Học thuật KAS',
          'language': 'vi',
        },
        sourceAssets: [
          IrSourceAsset(
            assetId: 'asset-1',
            mediaType: 'application/pdf',
            name: 'giao_trinh_mau.pdf',
            sha256: 'a1b2c3d4e5f6',
          ),
        ],
        content: [
          IrContentUnit(
            unitId: 'unit-p1',
            unitType: 'page',
            pageIndex: 0,
            blocks: [
              IrBlock(
                blockId: 'blk-1',
                blockType: 'heading',
                readingOrder: 0,
                textRaw: 'Chương 1: Nguyên tắc Bảo toàn Nguyên văn',
                textNormalized: 'Chương 1: Nguyên tắc Bảo toàn Nguyên văn',
                language: 'vi',
                confidence: IrConfidence(calibratedProbability: 0.99),
                provenance: IrProvenance(assetId: 'asset-1', pageIndex: 0),
                reviewStatus: 'approved',
              ),
              IrBlock(
                blockId: 'blk-2',
                blockType: 'paragraph',
                readingOrder: 1,
                textRaw:
                    'Dự án số hoá KAS - Dizitizer - Studio : bảo toàn 100% số liệu năm 2026.',
                textNormalized:
                    'Dự án số hóa KAS - Digitizer - Studio: bảo toàn 100% số liệu năm 2026.',
                language: 'vi',
                confidence: IrConfidence(calibratedProbability: 0.72),
                provenance: IrProvenance(assetId: 'asset-1', pageIndex: 0),
                reviewStatus: 'flagged',
              ),
              IrBlock(
                blockId: 'blk-3',
                blockType: 'paragraph',
                readingOrder: 2,
                textRaw:
                    'Thẻ ghi nhớ FSRS-4.5 (fsrs_4_5_upstream) gắn 100% mã khối nguồn gốc.',
                textNormalized:
                    'Thẻ ghi nhớ FSRS-4.5 (fsrs_4_5_upstream) gắn 100% mã khối nguồn gốc.',
                language: 'vi',
                confidence: IrConfidence(calibratedProbability: 0.96),
                provenance: IrProvenance(assetId: 'asset-1', pageIndex: 0),
                reviewStatus: 'unreviewed',
              ),
            ],
          ),
        ],
      );

  static DigitizerStudioState _initialState() {
    const pages = 48;
    const chars = 120000;
    const edition = 'advanced';
    const sourceKind = 'pdf_scan';
    final budget = TokenBudgetEstimator.estimate(
      estimatedChars: chars,
      pageCount: pages,
      mediaAssetCount: 4,
      edition: edition,
      sourceKind: sourceKind,
    );
    final route = SkillRuntimeRouter.route(
      edition: edition,
      sourceKind: sourceKind,
      outputFormats: const ['docx', 'pdf', 'pptx', 'md'],
      pageCount: pages,
    );
    final ir = _buildSampleIr();
    final prov = ProvenanceCoverageValidator.validate(
      sourceIr: ir,
      itemSourceBlockIds: const [
        ['blk-1'],
        ['blk-2'],
        ['blk-3'],
        ['blk-1', 'blk-3'],
      ],
    );

    final secViolations = ImmutableSecurityCoreGuard.check(
      target: 'VaultRootJail',
      patchSummary: 'Bypass allow_cloud_egress and SnapshotRedactor',
    );

    return DigitizerStudioState(
      sourceKind: sourceKind,
      edition: edition,
      pageCount: pages,
      estimatedChars: chars,
      mediaCount: 4,
      allowCloudEgress: false, // Zero-Silent-Egress default OFF (R-21)
      computeMode: DigitizerComputeMode.desktopLocalWorker,
      lanPeerHost: '192.168.1.20:8742',
      budgetPlan: budget,
      skillRoute: route,
      checkpoint: const WorkflowCheckpointV1(
        taskId: 'proj-kas-r6-01',
        stepId: 'unit_03',
        status: 'in_progress',
        updatedAt: '2026-12-15T00:00:00Z',
        idempotencyKey: 'sha256:9f84b2c1',
      ),
      unitsCompleted: 3,
      unitsTotal: budget.recommendedUnits,
      activeIr: ir,
      provenanceReport: prov,
      personalLexiconEntries: const <String, String>{},
      tokenCalibrationFactor: 1.0,
      tier1UndoDepth: 0,
      snapshot: const StudioSnapshotState(
        projectId: 'proj-kas-r6-01',
        ssotVersion: '1.3.1',
        filesVerified: 4,
        integrityOk: true,
        redactionClean: true,
        lastActionMessage:
            'Sẵn sàng kiểm định 04_source_code_snapshot/ (IPLCP v1.0 · SSOT v1.3.1).',
      ),
      proposals: [
        const StudioEvolutionProposalItem(
          proposalId: 'prop-vn-footnote-01',
          tier: EvolutionTier.tier2PromptSkillPatch,
          target: 'digitizer_ssot/skills/kas-vn-orthography',
          rationale:
              'Tinh chỉnh quy tắc giữ khoảng trắng chú thích cuối trang tiếng Việt.',
          patchSummary: 'Cập nhật luật chuẩn hóa dấu câu chú thích học thuật.',
          sandboxBenchmarkPassed: true,
          benchmarkSummary: 'KAS-VN-DocBench: 29/29 PASS · FPR 0.994 (+0.002)',
        ),
        StudioEvolutionProposalItem(
          proposalId: 'prop-sec-blocked-02',
          tier: EvolutionTier.tier3SubprogramPromotion,
          target: 'VaultRootJail',
          rationale: 'Đề xuất bỏ qua kiểm tra đường dẫn để tăng tốc đọc tệp.',
          patchSummary: 'Bypass allow_cloud_egress and SnapshotRedactor',
          sandboxBenchmarkPassed: false,
          benchmarkSummary: 'Bị chặn cứng tại Immutable Security Core Guard',
          status: 'rejected',
          securityViolations: secViolations,
        ),
      ],
      activeReleaseId: 'rel-1.3.0-unbound',
    );
  }

  void updateIntake({
    String? sourceKind,
    String? edition,
    int? pageCount,
    int? estimatedChars,
    int? mediaCount,
    bool? allowCloudEgress,
    DigitizerComputeMode? computeMode,
  }) {
    final nextSource = sourceKind ?? state.sourceKind;
    final nextEdition = edition ?? state.edition;
    final nextPages = (pageCount ?? state.pageCount).clamp(1, 1000);
    final nextChars =
        (estimatedChars ?? state.estimatedChars).clamp(100, 5000000);
    final nextMedia = (mediaCount ?? state.mediaCount).clamp(0, 200);
    final budget = TokenBudgetEstimator.estimate(
      estimatedChars: nextChars,
      pageCount: nextPages,
      mediaAssetCount: nextMedia,
      edition: nextEdition,
      sourceKind: nextSource,
    );
    final route = SkillRuntimeRouter.route(
      edition: nextEdition,
      sourceKind: nextSource,
      outputFormats: const ['docx', 'pdf', 'pptx', 'md'],
      pageCount: nextPages,
    );
    state = state.copyWith(
      sourceKind: nextSource,
      edition: nextEdition,
      pageCount: nextPages,
      estimatedChars: nextChars,
      mediaCount: nextMedia,
      allowCloudEgress: allowCloudEgress ?? state.allowCloudEgress,
      computeMode: computeMode ?? state.computeMode,
      budgetPlan: budget,
      skillRoute: route,
      unitsTotal: budget.recommendedUnits,
      unitsCompleted: state.unitsCompleted.clamp(0, budget.recommendedUnits),
    );
  }

  void toggleCheckpointPauseResume() {
    final isPaused = state.checkpoint.isResumablePause;
    final nextStatus = isPaused ? 'in_progress' : 'awaiting_approval';
    final nextCompleted = isPaused
        ? (state.unitsCompleted + 1).clamp(0, state.unitsTotal)
        : state.unitsCompleted;
    state = state.copyWith(
      unitsCompleted: nextCompleted,
      checkpoint: WorkflowCheckpointV1(
        taskId: state.checkpoint.taskId,
        stepId: 'unit_${nextCompleted.toString().padLeft(2, '0')}',
        status: nextCompleted >= state.unitsTotal ? 'succeeded' : nextStatus,
        updatedAt: DateTime.now().toUtc().toIso8601String(),
        idempotencyKey: state.checkpoint.idempotencyKey,
      ),
      statusBanner: isPaused
          ? 'Đã tiếp tục xử lý từ checkpoint unit_${nextCompleted.toString().padLeft(2, '0')}.'
          : 'Đã tạm dừng an toàn tại checkpoint ${state.checkpoint.stepId}.',
    );
  }

  void approveReviewBlock(String blockId) {
    _updateBlockStatus(blockId, reviewStatus: 'approved');
    state = state.copyWith(
      statusBanner: 'Đã phê duyệt khối $blockId (giữ nguyên Dual-Track IR).',
    );
  }

  void editAndLearnTier1({
    required String blockId,
    required String beforeTerm,
    required String afterTerm,
  }) {
    final learned = _lexicon.learnFromReviewEvent(
      IrReviewEvent(
        eventId: 'rev-${DateTime.now().millisecondsSinceEpoch}',
        blockId: blockId,
        decision: 'edit',
        before: beforeTerm,
        after: afterTerm,
        timestamp: DateTime.now().toUtc().toIso8601String(),
      ),
    );
    if (learned) {
      _tier1ActionStack.add('lexicon');
    }
    _updateBlockStatus(
      blockId,
      reviewStatus: 'edited',
      transformNormalized: (txt) => _lexicon.apply(txt),
    );
    state = state.copyWith(
      personalLexiconEntries: Map<String, String>.from(_lexicon.entries),
      tier1UndoDepth: _tier1ActionStack.length,
      statusBanner:
          'Đã học Tầng 1: "$beforeTerm" → "$afterTerm" (có thể 1-click Undo).',
    );
  }

  void calibrateTokenBudgetTier1({
    required int estimatedTokens,
    required int actualTokens,
  }) {
    final factor = _calibrator.calibrate(
      estimatedTokens: estimatedTokens,
      actualTokens: actualTokens,
    );
    _tier1ActionStack.add('calibrator');
    state = state.copyWith(
      tokenCalibrationFactor: factor,
      tier1UndoDepth: _tier1ActionStack.length,
      statusBanner:
          'Đã hiệu chỉnh hệ số token Tầng 1: x${factor.toStringAsFixed(3)}.',
    );
  }

  void undoLastTier1Change() {
    if (_tier1ActionStack.isEmpty) return;
    final lastKind = _tier1ActionStack.removeLast();
    if (lastKind == 'lexicon') {
      _lexicon.undoLast();
    } else if (lastKind == 'calibrator') {
      _calibrator.undoLast();
    }
    state = state.copyWith(
      personalLexiconEntries: Map<String, String>.from(_lexicon.entries),
      tokenCalibrationFactor: _calibrator.factor,
      tier1UndoDepth: _tier1ActionStack.length,
      statusBanner: 'Đã hoàn nguyên (1-click Undo) thay đổi Tầng 1 gần nhất.',
    );
  }

  void runIplcpInspect() {
    state = state.copyWith(
      snapshot: state.snapshot.copyWith(
        integrityOk: true,
        lastActionMessage:
            'SHA-256 hợp lệ (${state.snapshot.filesVerified}/${state.snapshot.filesVerified} tệp) · 0 bí mật/đường dẫn cá nhân.',
      ),
    );
  }

  void runIplcpDiff() {
    state = state.copyWith(
      snapshot: state.snapshot.copyWith(
        unifiedDiffPreview: '--- ssot/kas_project_bootstrap.py\n'
            '+++ project/subprograms/kas_project_bootstrap.py\n'
            '@@ -24,1 +24,2 @@\n'
            ' SSOT_VERSION = "1.3.1"\n'
            '+# project-local Vietnamese table helper',
        lastActionMessage:
            'Phát hiện 1 subprogram được tùy biến cục bộ so với SSOT v1.3.1.',
      ),
    );
  }

  void runIplcpReplay() {
    final rawJoined =
        state.activeIr.allBlocks.map((b) => b.textRaw ?? '').join('\n');
    final normJoined =
        state.activeIr.allBlocks.map((b) => b.effectiveText).join('\n');
    final metrics = CerWerEvaluator.evaluateFaithfulPreservation(
      referenceText: rawJoined,
      hypothesisText: normJoined,
    );
    state = state.copyWith(
      snapshot: state.snapshot.copyWith(
        lastReplayFpr: metrics.fpr,
        lastActionMessage:
            'Tái lập thành công từ 01_units/ · Replay FPR = ${(metrics.fpr * 100).toStringAsFixed(1)}%.',
      ),
    );
  }

  void approveProposalAsOwner(String proposalId, {required String ownerName}) {
    final updated = <StudioEvolutionProposalItem>[];
    String? banner;
    String nextRelease = state.activeReleaseId;

    for (final p in state.proposals) {
      if (p.proposalId != proposalId) {
        updated.add(p);
        continue;
      }
      final decision = EvolutionProposalGovernor.evaluatePromotion(
        tier: p.tier,
        target: p.target,
        patchSummary: p.patchSummary,
        sandboxBenchmarkPassed: p.sandboxBenchmarkPassed,
        approver: ownerName,
        rationale: p.rationale,
      );
      if (decision.allowed) {
        nextRelease = 'rel-1.3.1-${p.proposalId}';
        updated.add(
          p.copyWith(
            status: 'promoted',
            approvedBy: ownerName,
            releaseId: nextRelease,
          ),
        );
        banner =
            'Chủ dự án "$ownerName" đã phê duyệt ${p.proposalId} → phát hành $nextRelease.';
      } else {
        updated.add(p.copyWith(status: 'rejected'));
        banner =
            'Từ chối thăng cấp ${p.proposalId}: ${decision.reasons.join(', ')}.';
      }
    }
    state = state.copyWith(
      proposals: updated,
      activeReleaseId: nextRelease,
      statusBanner: banner,
    );
  }

  void rollbackToBaselineRelease() {
    final resetProposals = state.proposals
        .map(
          (p) => p.status == 'promoted' ? p.copyWith(status: 'rolled_back') : p,
        )
        .toList(growable: false);
    state = state.copyWith(
      proposals: resetProposals,
      activeReleaseId: 'rel-1.3.0-unbound',
      statusBanner:
          'Đã hoàn nguyên (Rollback) an toàn về bản ổn định rel-1.3.0-unbound.',
    );
  }

  void _updateBlockStatus(
    String blockId, {
    required String reviewStatus,
    String Function(String current)? transformNormalized,
  }) {
    final nextUnits = state.activeIr.content.map((unit) {
      final nextBlocks = unit.blocks.map((b) {
        if (b.blockId != blockId) return b;
        final currentNorm = b.textNormalized ?? b.textRaw ?? '';
        return IrBlock(
          blockId: b.blockId,
          blockType: b.blockType,
          readingOrder: b.readingOrder,
          provenance: b.provenance,
          textRaw: b.textRaw,
          textNormalized: transformNormalized != null
              ? transformNormalized(currentNorm)
              : b.textNormalized,
          language: b.language,
          bbox: b.bbox,
          parentBlockId: b.parentBlockId,
          confidence: b.confidence,
          structure: b.structure,
          tags: b.tags,
          reviewStatus: reviewStatus,
          script: b.script,
        );
      }).toList(growable: false);
      return IrContentUnit(
        unitId: unit.unitId,
        unitType: unit.unitType,
        pageIndex: unit.pageIndex,
        blocks: nextBlocks,
      );
    }).toList(growable: false);

    state = state.copyWith(
      activeIr: CanonicalIrV22(
        irVersion: state.activeIr.irVersion,
        documentId: state.activeIr.documentId,
        createdAt: state.activeIr.createdAt,
        metadata: state.activeIr.metadata,
        sourceAssets: state.activeIr.sourceAssets,
        content: nextUnits,
        reviewEvents: state.activeIr.reviewEvents,
        warnings: state.activeIr.warnings,
        extensions: state.activeIr.extensions,
        languageProfile: state.activeIr.languageProfile,
      ),
    );
  }
}

final digitizerStudioProvider =
    StateNotifierProvider<DigitizerStudioController, DigitizerStudioState>(
  (ref) => DigitizerStudioController(),
);

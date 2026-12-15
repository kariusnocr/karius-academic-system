import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:kas_application/kas_application.dart';
import 'package:kas_digitizer/kas_digitizer.dart';
import 'package:material_ui/material_ui.dart';

import 'digitizer_studio_controller.dart';

/// Mốc R6 — KAS Digitizer Studio UI (Windows x64 Desktop & Android API 35 Mobile).
///
/// Houses 4 integrated workspaces backed by `package:kas_digitizer`:
/// 1. Intake, Token Budget, Zero-Silent-Egress & Android LAN Offload (`ADR-011`)
/// 2. Side-by-Side Provenance Review Queue (Raw vs Normalized + Tier 1 Learning)
/// 3. IPLCP Snapshot Explorer (`04_source_code_snapshot/` Inspect / Diff / Replay)
/// 4. Governed Self-Evolution Inbox (Tier 1 1-click Undo & Tier 2–4 Sandbox Approval)
final class DigitizerStudioScreen extends ConsumerWidget {
  const DigitizerStudioScreen({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final studio = ref.watch(digitizerStudioProvider);
    final ctrl = ref.read(digitizerStudioProvider.notifier);
    final vault = ref.watch(activeVaultContextProvider);
    final width = MediaQuery.sizeOf(context).width;
    final isWide = width >= 840;
    final isCompactMobile = width < 600;
    final scheme = Theme.of(context).colorScheme;

    return DefaultTabController(
      length: 4,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Material(
            color: scheme.surfaceContainerLow,
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Padding(
                  padding: const EdgeInsets.fromLTRB(16, 10, 16, 4),
                  child: Wrap(
                    spacing: 8,
                    runSpacing: 6,
                    crossAxisAlignment: WrapCrossAlignment.center,
                    children: [
                      Semantics(
                        header: true,
                        child: Text(
                          'KAS Digitizer Studio',
                          style: Theme.of(context).textTheme.titleLarge,
                        ),
                      ),
                      Chip(
                        avatar:
                            const Icon(Icons.verified_user_outlined, size: 16),
                        label: Text(
                          studio.allowCloudEgress
                              ? 'Cloud AI: Đã bật'
                              : '100% Local Offline',
                        ),
                      ),
                      if (!isCompactMobile)
                        Chip(
                          avatar: const Icon(Icons.storage_outlined, size: 16),
                          label: Text('Kho: ${vault.displayName}'),
                        ),
                    ],
                  ),
                ),
                // Persistent liveRegion container so TalkBack/NVDA always announces status updates (WCAG 4.1.3).
                Semantics(
                  container: true,
                  liveRegion: true,
                  child: studio.statusBanner == null
                      ? const SizedBox.shrink()
                      : Padding(
                          padding: const EdgeInsets.fromLTRB(16, 0, 16, 6),
                          child: Container(
                            key: const Key('studio_status_banner'),
                            padding: const EdgeInsets.symmetric(
                              horizontal: 12,
                              vertical: 8,
                            ),
                            decoration: BoxDecoration(
                              color: scheme.secondaryContainer,
                              borderRadius: BorderRadius.circular(10),
                            ),
                            child: Text(
                              studio.statusBanner!,
                              style:
                                  TextStyle(color: scheme.onSecondaryContainer),
                            ),
                          ),
                        ),
                ),
                TabBar(
                  isScrollable: true,
                  tabAlignment: TabAlignment.start,
                  tabs: [
                    Tab(
                      key: const Key('studio_tab_intake'),
                      icon: isCompactMobile
                          ? null
                          : const Icon(Icons.tune_outlined),
                      text: 'Nạp & Dự toán',
                    ),
                    Tab(
                      key: const Key('studio_tab_review'),
                      icon: isCompactMobile
                          ? null
                          : const Icon(Icons.compare_outlined),
                      text: 'Kiểm duyệt',
                    ),
                    Tab(
                      key: const Key('studio_tab_iplcp'),
                      icon: isCompactMobile
                          ? null
                          : const Icon(Icons.code_outlined),
                      text: 'Mã nguồn Dự án',
                    ),
                    Tab(
                      key: const Key('studio_tab_evolution'),
                      icon: isCompactMobile
                          ? null
                          : const Icon(Icons.auto_fix_high_outlined),
                      text: 'Tự hoàn thiện',
                    ),
                  ],
                ),
              ],
            ),
          ),
          Expanded(
            child: TabBarView(
              children: [
                _IntakeAndCheckpointTab(
                  studio: studio,
                  ctrl: ctrl,
                  isWide: isWide,
                ),
                _SideBySideReviewTab(
                  studio: studio,
                  ctrl: ctrl,
                  isWide: isWide,
                ),
                _IplcpExplorerTab(studio: studio, ctrl: ctrl),
                _SelfEvolutionInboxTab(studio: studio, ctrl: ctrl),
              ],
            ),
          ),
        ],
      ),
    );
  }
}

final class _IntakeAndCheckpointTab extends StatelessWidget {
  const _IntakeAndCheckpointTab({
    required this.studio,
    required this.ctrl,
    required this.isWide,
  });

  final DigitizerStudioState studio;
  final DigitizerStudioController ctrl;
  final bool isWide;

  @override
  Widget build(BuildContext context) {
    final budget = studio.budgetPlan;
    final route = studio.skillRoute;
    final progress = studio.unitsTotal == 0
        ? 0.0
        : (studio.unitsCompleted / studio.unitsTotal).clamp(0.0, 1.0);
    final fieldConstraints = isWide
        ? const BoxConstraints(minWidth: 240, maxWidth: 340)
        : const BoxConstraints(minWidth: double.infinity);

    return ListView(
      padding: const EdgeInsets.all(16),
      children: [
        Card(
          child: Padding(
            padding: const EdgeInsets.all(16),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Semantics(
                  header: true,
                  child: Text(
                    'Cấu hình Nạp tài liệu & Nền tảng xử lý',
                    style: Theme.of(context).textTheme.titleMedium,
                  ),
                ),
                const SizedBox(height: 12),
                Wrap(
                  spacing: 12,
                  runSpacing: 12,
                  children: [
                    ConstrainedBox(
                      constraints: fieldConstraints,
                      child: DropdownButtonFormField<String>(
                        key: const Key('studio_source_kind_dropdown'),
                        isExpanded: true,
                        initialValue: studio.sourceKind,
                        decoration: const InputDecoration(
                          labelText: 'Loại tài liệu nguồn',
                          border: OutlineInputBorder(),
                        ),
                        items: const [
                          DropdownMenuItem(
                            value: 'pdf_scan',
                            child: Text(
                              'PDF Scan / Ảnh',
                              overflow: TextOverflow.ellipsis,
                            ),
                          ),
                          DropdownMenuItem(
                            value: 'pdf_text',
                            child: Text(
                              'PDF Văn bản số',
                              overflow: TextOverflow.ellipsis,
                            ),
                          ),
                          DropdownMenuItem(
                            value: 'handwriting',
                            child: Text(
                              'Chữ viết tay',
                              overflow: TextOverflow.ellipsis,
                            ),
                          ),
                          DropdownMenuItem(
                            value: 'audio',
                            child: Text(
                              'Âm thanh / Bài giảng',
                              overflow: TextOverflow.ellipsis,
                            ),
                          ),
                          DropdownMenuItem(
                            value: 'office',
                            child: Text(
                              'Word / PowerPoint',
                              overflow: TextOverflow.ellipsis,
                            ),
                          ),
                        ],
                        onChanged: (v) {
                          if (v != null) ctrl.updateIntake(sourceKind: v);
                        },
                      ),
                    ),
                    ConstrainedBox(
                      constraints: fieldConstraints,
                      child: DropdownButtonFormField<String>(
                        key: const Key('studio_edition_dropdown'),
                        isExpanded: true,
                        initialValue: studio.edition,
                        decoration: const InputDecoration(
                          labelText: 'Phiên bản Skill SSOT',
                          border: OutlineInputBorder(),
                        ),
                        items: const [
                          DropdownMenuItem(
                            value: 'compact',
                            child: Text(
                              'Compact (≤8 skills)',
                              overflow: TextOverflow.ellipsis,
                            ),
                          ),
                          DropdownMenuItem(
                            value: 'normal',
                            child: Text(
                              'Normal (Chuẩn)',
                              overflow: TextOverflow.ellipsis,
                            ),
                          ),
                          DropdownMenuItem(
                            value: 'advanced',
                            child: Text(
                              'Advanced (Đầy đủ)',
                              overflow: TextOverflow.ellipsis,
                            ),
                          ),
                        ],
                        onChanged: (v) {
                          if (v != null) ctrl.updateIntake(edition: v);
                        },
                      ),
                    ),
                    ConstrainedBox(
                      constraints: fieldConstraints,
                      child: DropdownButtonFormField<DigitizerComputeMode>(
                        key: const Key('studio_compute_mode_dropdown'),
                        isExpanded: true,
                        initialValue: studio.computeMode,
                        decoration: const InputDecoration(
                          labelText: 'Chế độ chạy (Windows / Android)',
                          border: OutlineInputBorder(),
                        ),
                        items: [
                          for (final m in DigitizerComputeMode.values)
                            DropdownMenuItem(
                              value: m,
                              child: Text(
                                m.label,
                                overflow: TextOverflow.ellipsis,
                              ),
                            ),
                        ],
                        onChanged: (v) {
                          if (v != null) ctrl.updateIntake(computeMode: v);
                        },
                      ),
                    ),
                  ],
                ),
                const SizedBox(height: 8),
                Text(
                  studio.computeMode == DigitizerComputeMode.androidLanOffload
                      ? '${studio.computeMode.subtitle} · Peer: ${studio.lanPeerHost}'
                      : studio.computeMode.subtitle,
                  style: Theme.of(context).textTheme.bodySmall,
                ),
                const SizedBox(height: 12),
                Row(
                  children: [
                    Expanded(
                      child: Semantics(
                        container: true,
                        liveRegion: true,
                        child: Text('Số trang: ${studio.pageCount} trang'),
                      ),
                    ),
                    IconButton(
                      key: const Key('studio_pages_dec_btn'),
                      constraints:
                          const BoxConstraints(minWidth: 48, minHeight: 48),
                      tooltip: 'Giảm 10 trang',
                      icon: const Icon(Icons.remove_circle_outline),
                      onPressed: studio.pageCount > 1
                          ? () => ctrl.updateIntake(
                                pageCount: studio.pageCount - 10,
                                estimatedChars:
                                    (studio.pageCount - 10).clamp(1, 1000) *
                                        2500,
                              )
                          : null,
                    ),
                    IconButton(
                      key: const Key('studio_pages_inc_btn'),
                      constraints:
                          const BoxConstraints(minWidth: 48, minHeight: 48),
                      tooltip: 'Tăng 10 trang',
                      icon: const Icon(Icons.add_circle_outline),
                      onPressed: studio.pageCount < 1000
                          ? () => ctrl.updateIntake(
                                pageCount: studio.pageCount + 10,
                                estimatedChars:
                                    (studio.pageCount + 10).clamp(1, 1000) *
                                        2500,
                              )
                          : null,
                    ),
                  ],
                ),
                const Divider(),
                SwitchListTile(
                  key: const Key('studio_cloud_egress_switch'),
                  contentPadding: EdgeInsets.zero,
                  title: const Text(
                      'Cho phép Cloud AI Egress (Opt-in tường minh)'),
                  subtitle: const Text(
                    'Mặc định TẮT (Zero-Silent-Egress R-21). Chỉ bật khi cần leo thang VLM cho vùng chữ viết tay khó.',
                  ),
                  value: studio.allowCloudEgress,
                  onChanged: (v) => ctrl.updateIntake(allowCloudEgress: v),
                ),
              ],
            ),
          ),
        ),
        const SizedBox(height: 12),
        Card(
          child: Padding(
            padding: const EdgeInsets.all(16),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Semantics(
                  header: true,
                  child: Text(
                    'Dự toán Ngân sách Token & Điều phối Kỹ năng (SSOT v1.2.0)',
                    style: Theme.of(context).textTheme.titleMedium,
                  ),
                ),
                const SizedBox(height: 10),
                Wrap(
                  spacing: 8,
                  runSpacing: 8,
                  children: [
                    _CompactBadge(
                      icon: Icons.account_tree_outlined,
                      label: 'Chế độ: ${budget.orchestrationMode}',
                    ),
                    _CompactBadge(
                      icon: Icons.token_outlined,
                      label: 'Token (+15%): ${budget.totalTokensWithMargin}',
                    ),
                    _CompactBadge(
                      icon: Icons.savings_outlined,
                      label:
                          'Tiết kiệm Skill: ${(route.estimatedSavingsRatio * 100).toStringAsFixed(0)}%',
                    ),
                    _CompactBadge(
                      icon: Icons.fact_check_outlined,
                      label:
                          'Truy xuất 3B: ${(studio.provenanceReport.coverage * 100).toStringAsFixed(0)}%',
                    ),
                  ],
                ),
                const SizedBox(height: 12),
                Text(
                  'Kỹ năng được nạp động (${route.selectedSkillIds.length} skills · ≤ ${route.boundedWorkers} workers): '
                  '${route.selectedSkillIds.take(6).join(', ')}',
                  style: Theme.of(context).textTheme.bodySmall,
                ),
              ],
            ),
          ),
        ),
        const SizedBox(height: 12),
        Card(
          child: Padding(
            padding: const EdgeInsets.all(16),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Semantics(
                  header: true,
                  child: Text(
                    'Tiến trình Unit & Checkpoint bền vững (workflow-checkpoint-v1)',
                    style: Theme.of(context).textTheme.titleMedium,
                  ),
                ),
                const SizedBox(height: 10),
                LinearProgressIndicator(
                  value: progress,
                  semanticsLabel:
                      'Tiến độ xử lý đơn vị tài liệu (${studio.unitsCompleted}/${studio.unitsTotal} đơn vị)',
                  semanticsValue: '${(progress * 100).round()}',
                ),
                const SizedBox(height: 8),
                Text(
                  'Đơn vị: ${studio.unitsCompleted}/${studio.unitsTotal} · '
                  'Bước: ${studio.checkpoint.stepId} · Trạng thái: ${studio.checkpoint.status}',
                ),
                const SizedBox(height: 12),
                FilledButton.tonalIcon(
                  key: const Key('studio_checkpoint_toggle_btn'),
                  onPressed: ctrl.toggleCheckpointPauseResume,
                  icon: Icon(
                    studio.checkpoint.isResumablePause
                        ? Icons.play_arrow
                        : Icons.pause,
                  ),
                  label: Text(
                    studio.checkpoint.isResumablePause
                        ? 'Tiếp tục từ Checkpoint'
                        : 'Tạm dừng an toàn (Checkpoint)',
                  ),
                ),
              ],
            ),
          ),
        ),
      ],
    );
  }
}

final class _CompactBadge extends StatelessWidget {
  const _CompactBadge({required this.icon, required this.label});

  final IconData icon;
  final String label;

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 6),
      decoration: BoxDecoration(
        color: scheme.surfaceContainerHighest,
        borderRadius: BorderRadius.circular(8),
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          Icon(icon, size: 16, color: scheme.onSurface),
          const SizedBox(width: 6),
          Flexible(
            child: Text(
              label,
              softWrap: true,
              style: Theme.of(context)
                  .textTheme
                  .bodySmall
                  ?.copyWith(color: scheme.onSurface),
            ),
          ),
        ],
      ),
    );
  }
}

final class _SideBySideReviewTab extends StatelessWidget {
  const _SideBySideReviewTab({
    required this.studio,
    required this.ctrl,
    required this.isWide,
  });

  final DigitizerStudioState studio;
  final DigitizerStudioController ctrl;
  final bool isWide;

  @override
  Widget build(BuildContext context) {
    final blocks = studio.activeIr.allBlocks;
    const escalationPolicy = HybridEscalationPolicy();
    final scheme = Theme.of(context).colorScheme;

    return ListView.builder(
      padding: const EdgeInsets.all(16),
      itemCount: blocks.length,
      itemBuilder: (context, index) {
        final b = blocks[index];
        final decision = escalationPolicy.evaluateBlock(b);
        final confPct =
            ((b.confidence?.calibratedProbability ?? 1.0) * 100).round();
        final isApproved = b.reviewStatus == 'approved';

        final rawPanel = _TextTrackBox(
          title: 'Nguyên văn (text_raw)',
          text: b.textRaw ?? '',
          background: scheme.surfaceContainerHighest,
          foreground: scheme.onSurface,
        );
        final normPanel = _TextTrackBox(
          title: 'Chuẩn hóa (text_normalized)',
          text: b.effectiveText,
          background: scheme.primaryContainer,
          foreground: scheme.onPrimaryContainer,
        );

        return Card(
          margin: const EdgeInsets.only(bottom: 12),
          child: Padding(
            padding: const EdgeInsets.all(16),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Wrap(
                  spacing: 8,
                  runSpacing: 6,
                  crossAxisAlignment: WrapCrossAlignment.center,
                  children: [
                    _CompactBadge(
                      icon: Icons.article_outlined,
                      label: '${b.blockId} · ${b.blockType}',
                    ),
                    _CompactBadge(
                      icon: Icons.verified_outlined,
                      label: 'Tin cậy: $confPct%',
                    ),
                    _CompactBadge(
                      icon: Icons.flag_outlined,
                      label: 'Trạng thái: ${b.reviewStatus}',
                    ),
                    if (decision.shouldEscalate)
                      _CompactBadge(
                        icon: Icons.warning_amber_rounded,
                        label:
                            'Cần kiểm duyệt (${decision.reasons.join(', ')})',
                      ),
                  ],
                ),
                const SizedBox(height: 12),
                if (isWide)
                  Row(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Expanded(child: rawPanel),
                      const SizedBox(width: 12),
                      Expanded(child: normPanel),
                    ],
                  )
                else ...[
                  rawPanel,
                  const SizedBox(height: 8),
                  normPanel,
                ],
                const SizedBox(height: 12),
                Wrap(
                  spacing: 8,
                  runSpacing: 8,
                  children: [
                    Semantics(
                      button: true,
                      label: isApproved
                          ? 'Khối ${b.blockId} đã phê duyệt'
                          : 'Phê duyệt khối ${b.blockId}',
                      excludeSemantics: true,
                      child: FilledButton.tonalIcon(
                        key: Key('studio_approve_${b.blockId}'),
                        onPressed: isApproved
                            ? null
                            : () => ctrl.approveReviewBlock(b.blockId),
                        icon: const Icon(Icons.check_circle_outline),
                        label: Text(
                          isApproved ? 'Đã phê duyệt' : 'Phê duyệt khối',
                        ),
                      ),
                    ),
                    if (b.blockId == 'blk-2')
                      OutlinedButton.icon(
                        key: const Key('studio_learn_tier1_blk2'),
                        onPressed: () => ctrl.editAndLearnTier1(
                          blockId: b.blockId,
                          beforeTerm: 'Dizitizer',
                          afterTerm: 'Digitizer',
                        ),
                        icon: const Icon(Icons.school_outlined),
                        label: const Text('Học Tầng 1: Dizitizer → Digitizer'),
                      ),
                  ],
                ),
              ],
            ),
          ),
        );
      },
    );
  }
}

final class _TextTrackBox extends StatelessWidget {
  const _TextTrackBox({
    required this.title,
    required this.text,
    required this.background,
    required this.foreground,
  });

  final String title;
  final String text;
  final Color background;
  final Color foreground;

  @override
  Widget build(BuildContext context) {
    return Semantics(
      container: true,
      label: title,
      child: Container(
        width: double.infinity,
        padding: const EdgeInsets.all(12),
        decoration: BoxDecoration(
          color: background,
          borderRadius: BorderRadius.circular(10),
        ),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Semantics(
              header: true,
              child: Text(
                title,
                style: Theme.of(context)
                    .textTheme
                    .labelMedium
                    ?.copyWith(color: foreground, fontWeight: FontWeight.w600),
              ),
            ),
            const SizedBox(height: 6),
            SelectionArea(
              child: Text(
                text,
                style: Theme.of(context)
                    .textTheme
                    .bodyMedium
                    ?.copyWith(color: foreground),
              ),
            ),
          ],
        ),
      ),
    );
  }
}

final class _IplcpExplorerTab extends StatelessWidget {
  const _IplcpExplorerTab({required this.studio, required this.ctrl});

  final DigitizerStudioState studio;
  final DigitizerStudioController ctrl;

  @override
  Widget build(BuildContext context) {
    final snap = studio.snapshot;
    final scheme = Theme.of(context).colorScheme;
    return ListView(
      padding: const EdgeInsets.all(16),
      children: [
        Card(
          child: Padding(
            padding: const EdgeInsets.all(16),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Semantics(
                  header: true,
                  child: Text(
                    'Kho Lưu giữ Mã nguồn Dự án (04_source_code_snapshot/)',
                    style: Theme.of(context).textTheme.titleMedium,
                  ),
                ),
                const SizedBox(height: 10),
                Wrap(
                  spacing: 8,
                  runSpacing: 8,
                  children: [
                    _CompactBadge(
                      icon: Icons.folder_outlined,
                      label: 'Dự án: ${snap.projectId}',
                    ),
                    _CompactBadge(
                      icon: Icons.tag_outlined,
                      label: 'SSOT: v${snap.ssotVersion}',
                    ),
                    _CompactBadge(
                      icon: snap.integrityOk
                          ? Icons.verified_outlined
                          : Icons.gpp_bad_outlined,
                      label: snap.integrityOk
                          ? 'SHA-256 hợp lệ (${snap.filesVerified} tệp)'
                          : 'Phát hiện chỉnh sửa trái phép',
                    ),
                    _CompactBadge(
                      icon: snap.redactionClean
                          ? Icons.shield_outlined
                          : Icons.warning_amber_rounded,
                      label: snap.redactionClean
                          ? 'Redaction: Sạch 100%'
                          : 'Cảnh báo rò rỉ bí mật',
                    ),
                    if (snap.lastReplayFpr != null)
                      _CompactBadge(
                        icon: Icons.replay_circle_filled_outlined,
                        label:
                            'Replay FPR: ${(snap.lastReplayFpr! * 100).toStringAsFixed(1)}%',
                      ),
                  ],
                ),
                const SizedBox(height: 12),
                Semantics(
                  container: true,
                  liveRegion: true,
                  child: Text(snap.lastActionMessage),
                ),
                const SizedBox(height: 12),
                Wrap(
                  spacing: 10,
                  runSpacing: 8,
                  children: [
                    FilledButton.tonalIcon(
                      key: const Key('studio_iplcp_inspect_btn'),
                      onPressed: ctrl.runIplcpInspect,
                      icon: const Icon(Icons.verified_outlined),
                      label: const Text('Kiểm định SHA-256'),
                    ),
                    OutlinedButton.icon(
                      key: const Key('studio_iplcp_diff_btn'),
                      onPressed: ctrl.runIplcpDiff,
                      icon: const Icon(Icons.difference_outlined),
                      label: const Text('So sánh SSOT (Diff)'),
                    ),
                    FilledButton.icon(
                      key: const Key('studio_iplcp_replay_btn'),
                      onPressed: ctrl.runIplcpReplay,
                      icon: const Icon(Icons.replay),
                      label: const Text('Tái lập Dự án (Replay)'),
                    ),
                  ],
                ),
                if (snap.unifiedDiffPreview.isNotEmpty) ...[
                  const SizedBox(height: 14),
                  Semantics(
                    container: true,
                    label: 'So sánh Unified Diff với SSOT',
                    child: Container(
                      key: const Key('studio_iplcp_diff_view'),
                      width: double.infinity,
                      padding: const EdgeInsets.all(12),
                      decoration: BoxDecoration(
                        color: scheme.surfaceContainerHighest,
                        borderRadius: BorderRadius.circular(10),
                      ),
                      child: SelectionArea(
                        child: Text(
                          snap.unifiedDiffPreview,
                          style: TextStyle(
                            fontFamily: 'monospace',
                            fontSize: 12,
                            color: scheme.onSurface,
                          ),
                        ),
                      ),
                    ),
                  ),
                ],
              ],
            ),
          ),
        ),
      ],
    );
  }
}

final class _SelfEvolutionInboxTab extends StatelessWidget {
  const _SelfEvolutionInboxTab({required this.studio, required this.ctrl});

  final DigitizerStudioState studio;
  final DigitizerStudioController ctrl;

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    return ListView(
      padding: const EdgeInsets.all(16),
      children: [
        Card(
          child: Padding(
            padding: const EdgeInsets.all(16),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Semantics(
                  header: true,
                  child: Text(
                    'Tầng 1 — Tự động Cục bộ (Personal Lexicon & Hiệu chỉnh Token)',
                    style: Theme.of(context).textTheme.titleMedium,
                  ),
                ),
                const SizedBox(height: 8),
                Text(
                  'Từ điển cá nhân: ${studio.personalLexiconEntries.length} mục · '
                  'Hệ số hiệu chỉnh token: x${studio.tokenCalibrationFactor.toStringAsFixed(3)} · '
                  'Lịch sử Undo: ${studio.tier1UndoDepth}',
                ),
                const SizedBox(height: 10),
                Wrap(
                  spacing: 8,
                  runSpacing: 8,
                  children: [
                    OutlinedButton.icon(
                      key: const Key('studio_tier1_calibrate_btn'),
                      onPressed: () => ctrl.calibrateTokenBudgetTier1(
                        estimatedTokens: 1000,
                        actualTokens: 1200,
                      ),
                      icon: const Icon(Icons.tune),
                      label: const Text('Hiệu chỉnh Token mẫu'),
                    ),
                    FilledButton.tonalIcon(
                      key: const Key('studio_tier1_undo_btn'),
                      onPressed: studio.tier1UndoDepth > 0
                          ? ctrl.undoLastTier1Change
                          : null,
                      icon: const Icon(Icons.undo),
                      label: const Text('1-Click Undo Tầng 1'),
                    ),
                  ],
                ),
              ],
            ),
          ),
        ),
        const SizedBox(height: 12),
        Card(
          child: Padding(
            padding: const EdgeInsets.all(16),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Wrap(
                  spacing: 8,
                  runSpacing: 8,
                  alignment: WrapAlignment.spaceBetween,
                  crossAxisAlignment: WrapCrossAlignment.center,
                  children: [
                    Semantics(
                      header: true,
                      child: Text(
                        'Tầng 2–4 — Hộp thư Phê duyệt Tiến hóa (Bản hoạt động: ${studio.activeReleaseId})',
                        style: Theme.of(context).textTheme.titleMedium,
                      ),
                    ),
                    OutlinedButton.icon(
                      key: const Key('studio_evo_rollback_btn'),
                      onPressed: ctrl.rollbackToBaselineRelease,
                      icon: const Icon(Icons.history),
                      label: const Text('Rollback'),
                    ),
                  ],
                ),
                const SizedBox(height: 12),
                for (final p in studio.proposals) ...[
                  Container(
                    margin: const EdgeInsets.only(bottom: 10),
                    padding: const EdgeInsets.all(12),
                    decoration: BoxDecoration(
                      borderRadius: BorderRadius.circular(10),
                      border: Border.all(color: scheme.outlineVariant),
                    ),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Wrap(
                          spacing: 8,
                          runSpacing: 6,
                          children: [
                            _CompactBadge(
                              icon: Icons.description_outlined,
                              label: p.proposalId,
                            ),
                            _CompactBadge(
                              icon: Icons.layers_outlined,
                              label: p.tier.wireName,
                            ),
                            _CompactBadge(
                              icon: Icons.info_outline,
                              label: 'Trạng thái: ${p.status}',
                            ),
                          ],
                        ),
                        const SizedBox(height: 6),
                        Text('Mục tiêu: ${p.target}'),
                        Text('Lý do: ${p.rationale}'),
                        Text('Sandbox A/B: ${p.benchmarkSummary}'),
                        if (p.securityViolations.isNotEmpty) ...[
                          const SizedBox(height: 6),
                          Row(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              Icon(
                                Icons.gpp_bad_outlined,
                                size: 18,
                                color: scheme.error,
                              ),
                              const SizedBox(width: 6),
                              Expanded(
                                child: Text(
                                  'Cảnh báo Security Core bất biến: ${p.securityViolations.join(', ')}',
                                  style: TextStyle(
                                    color: scheme.error,
                                    fontWeight: FontWeight.w600,
                                  ),
                                ),
                              ),
                            ],
                          ),
                        ],
                        const SizedBox(height: 10),
                        Semantics(
                          button: true,
                          label:
                              'Chủ dự án phê duyệt và phát hành đề xuất ${p.proposalId}',
                          excludeSemantics: true,
                          child: FilledButton.icon(
                            key: Key('studio_approve_prop_${p.proposalId}'),
                            onPressed: p.status == 'awaiting_human_approval'
                                ? () => ctrl.approveProposalAsOwner(
                                      p.proposalId,
                                      ownerName: 'karius-owner',
                                    )
                                : null,
                            icon: const Icon(Icons.how_to_reg_outlined),
                            label:
                                const Text('Chủ dự án Phê duyệt & Phát hành'),
                          ),
                        ),
                      ],
                    ),
                  ),
                ],
              ],
            ),
          ),
        ),
      ],
    );
  }
}

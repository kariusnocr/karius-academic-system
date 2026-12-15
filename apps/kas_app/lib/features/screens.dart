import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:kas_application/kas_application.dart';
import 'package:kas_core/kas_core.dart';
import 'package:kas_domain/kas_domain.dart';
import 'package:material_ui/material_ui.dart';

import '../router/kas_router.dart';
import 'mvp_providers.dart';
import 'pdf_reader_view.dart';

/// M5 Interactive MVP Screens wired to live [KasDriftDatabase], [AcademicLibraryService],
/// and [KnowledgeGraphEngine] via Riverpod DI.
final class DashboardScreen extends ConsumerStatefulWidget {
  const DashboardScreen({super.key});

  @override
  ConsumerState<DashboardScreen> createState() => _DashboardScreenState();
}

final class _DashboardScreenState extends ConsumerState<DashboardScreen> {
  int _quickScratchCounter = 0;

  @override
  Widget build(BuildContext context) {
    final diag = ref.watch(systemDiagnosticProvider);
    final vault = ref.watch(activeVaultContextProvider);
    final metricsAsync = ref.watch(dashboardMetricsProvider);

    return ListView(
      padding: const EdgeInsets.all(20),
      children: [
        Text(
          'Tổng quan học thuật — ${vault.displayName}',
          style: Theme.of(context).textTheme.headlineSmall,
        ),
        const SizedBox(height: 12),
        Wrap(
          spacing: 12,
          runSpacing: 12,
          children: [
            _MetricCard(
              title: 'Phiên bản đích',
              value: 'v${diag.appVersion}',
              subtitle:
                  'Schema v${diag.targetSchemaVersion} · Legacy v${diag.legacyBaselineVersion}',
              icon: Icons.verified_outlined,
            ),
            _MetricCard(
              title: 'Native File Engine',
              value: diag.activeEngineName,
              subtitle: diag.isNativeFfiActive
                  ? 'Rust FFI đang hoạt động (BLAKE3 + Linear Regex)'
                  : 'Dart Baseline Fallback (SHA-256)',
              icon: Icons.memory_outlined,
            ),
            metricsAsync.when(
              data: (m) => _MetricCard(
                title: 'Tri thức SQLite v10',
                value: '${m.documentCount} tài liệu · ${m.noteCount} ghi chú',
                subtitle:
                    '${m.linkCount} liên kết · ${m.dueFlashcardCount}/${m.flashcardCount} thẻ FSRS đến hạn',
                icon: Icons.hub_outlined,
              ),
              loading: () => const _MetricCard(
                title: 'Tri thức SQLite v10',
                value: 'Đang tải...',
                subtitle: 'Drift WAL Engine',
                icon: Icons.hub_outlined,
              ),
              error: (e, _) => _MetricCard(
                title: 'Tri thức SQLite v10',
                value: 'Lỗi',
                subtitle: '$e',
                icon: Icons.error_outline,
              ),
            ),
          ],
        ),
        const SizedBox(height: 20),
        Card(
          child: Padding(
            padding: const EdgeInsets.all(16),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  'Lối tắt kiểm chứng kiến trúc MVP',
                  style: Theme.of(context).textTheme.titleMedium,
                ),
                const SizedBox(height: 8),
                Text('Bộ đếm giữ trạng thái tab: $_quickScratchCounter'),
                const SizedBox(height: 12),
                Wrap(
                  spacing: 10,
                  runSpacing: 8,
                  children: [
                    FilledButton.tonalIcon(
                      key: const Key('dashboard_increment_btn'),
                      onPressed: () => setState(() => _quickScratchCounter++),
                      icon: const Icon(Icons.add),
                      label: const Text('Tăng bộ đếm nhánh'),
                    ),
                    OutlinedButton.icon(
                      key: const Key('dashboard_sample_deeplink_btn'),
                      onPressed: () {
                        final parsed =
                            ref.read(resolveDeepLinkUseCaseProvider).execute(
                                  'kas://vault/${vault.slug}/content/uid123#page:5',
                                );
                        if (parsed.isOk) {
                          context.go(parsed.valueOrNull!.toAppRoute());
                        }
                      },
                      icon: const Icon(Icons.link),
                      label: const Text('Mở thử deep link kas://'),
                    ),
                    FilledButton.icon(
                      key: const Key('dashboard_open_studio_btn'),
                      onPressed: () => context.go('/studio'),
                      icon: const Icon(Icons.document_scanner_outlined),
                      label: const Text('Mở Digitizer Studio'),
                    ),
                  ],
                ),
              ],
            ),
          ),
        ),
      ],
    );
  }
}

final class VaultExplorerScreen extends ConsumerWidget {
  const VaultExplorerScreen({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final vaults = ref.watch(availableVaultsProvider);
    final active = ref.watch(activeVaultContextProvider);

    return ListView(
      padding: const EdgeInsets.all(20),
      children: [
        Text('Vault Explorer',
            style: Theme.of(context).textTheme.headlineSmall),
        const SizedBox(height: 6),
        const Text(
          'Quản lý nhiều kho độc lập theo VaultContext bất biến (hỗ trợ Local FS, Android SAF & Google Drive API v3).',
        ),
        const SizedBox(height: 16),
        for (final item in vaults)
          Card(
            child: ListTile(
              leading: Icon(
                item.context.backendKind == VaultBackendKind.googleDrive
                    ? Icons.cloud_outlined
                    : Icons.folder_outlined,
              ),
              title: Text(item.context.displayName),
              subtitle:
                  Text('${item.context.slug} · ${item.context.rootLocator}'),
              trailing: item.context.vaultId == active.vaultId
                  ? const Chip(label: Text('Đang mở'))
                  : TextButton(
                      onPressed: () => ref
                          .read(activeVaultContextProvider.notifier)
                          .selectVault(item.context),
                      child: const Text('Chọn'),
                    ),
            ),
          ),
      ],
    );
  }
}

final class DocumentLibraryScreen extends ConsumerWidget {
  const DocumentLibraryScreen({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final docsAsync = ref.watch(mvpDocumentsProvider);
    final activeVault = ref.watch(activeVaultContextProvider);

    return ListView(
      padding: const EdgeInsets.all(20),
      children: [
        Text('Thư viện tài liệu',
            style: Theme.of(context).textTheme.headlineSmall),
        const SizedBox(height: 8),
        docsAsync.when(
          data: (docs) {
            if (docs.isEmpty) {
              return const Card(
                child: Padding(
                  padding: EdgeInsets.all(16),
                  child: Text(
                    'Chưa có tài liệu nào được lập chỉ mục trong kho này. Dùng `kas index` hoặc mở kho cục bộ ở M6.',
                  ),
                ),
              );
            }
            return Column(
              children: [
                for (final doc in docs)
                  Card(
                    child: ListTile(
                      leading: Icon(
                        doc.isStarred ? Icons.star : Icons.description_outlined,
                      ),
                      title: Text(doc.name),
                      subtitle: Text(
                        '${doc.parentPath.isEmpty ? "/" : doc.parentPath} · ${doc.readingStatus} · ${(doc.readingProgress * 100).round()}%',
                      ),
                      onTap: () => context.go(
                        '/library/doc/${Uri.encodeComponent(doc.docUid)}?vault=${Uri.encodeQueryComponent(activeVault.slug)}',
                      ),
                    ),
                  ),
              ],
            );
          },
          loading: () => const Center(child: CircularProgressIndicator()),
          error: (e, _) => Text('Lỗi đọc thư viện: $e'),
        ),
      ],
    );
  }
}

final class DocumentDetailScreen extends StatelessWidget {
  const DocumentDetailScreen({
    super.key,
    required this.docUid,
    this.vaultSlug,
    this.locator,
  });

  final String docUid;
  final String? vaultSlug;
  final String? locator;

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.all(20),
      child: Card(
        child: Padding(
          padding: const EdgeInsets.all(20),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            mainAxisSize: MainAxisSize.min,
            children: [
              Text(
                'Tài liệu: $docUid',
                style: Theme.of(context).textTheme.headlineSmall,
              ),
              const SizedBox(height: 8),
              Text('Kho: ${vaultSlug ?? "(mặc định)"}'),
              Text('Vị trí trích dẫn: ${locator ?? "(đầu tài liệu)"}'),
              const SizedBox(height: 16),
              KasPdfReaderView(
                docUid: docUid,
                locator: locator,
              ),
              const SizedBox(height: 16),
              OutlinedButton.icon(
                onPressed: () => context.go('/library'),
                icon: const Icon(Icons.arrow_back),
                label: const Text('Quay lại Thư viện'),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

final class NotesBrainScreen extends ConsumerStatefulWidget {
  const NotesBrainScreen({super.key, this.initialNoteId});
  final String? initialNoteId;

  @override
  ConsumerState<NotesBrainScreen> createState() => _NotesBrainScreenState();
}

final class _NotesBrainScreenState extends ConsumerState<NotesBrainScreen> {
  final TextEditingController _titleController = TextEditingController();
  final TextEditingController _bodyController = TextEditingController();
  String? _statusMessage;

  @override
  void dispose() {
    _titleController.dispose();
    _bodyController.dispose();
    super.dispose();
  }

  Future<void> _saveCurrentNote() async {
    final title = _titleController.text.trim();
    final body = _bodyController.text;
    if (title.isEmpty) {
      setState(() => _statusMessage = 'Vui lòng nhập tiêu đề ghi chú.');
      return;
    }
    final engine = ref.read(knowledgeGraphEngineProvider);
    final res = await engine.saveNote(
      title: title,
      bodyMd: body,
      syncFlashcards: true,
    );
    if (!mounted) return;
    res.fold(
      onOk: (saved) {
        ref.read(mvpDataRevisionProvider.notifier).state++;
        setState(() {
          _statusMessage = 'Đã lưu "${saved.title}" vào SQLite v10 + FTS5.';
        });
      },
      onErr: (f) => setState(() => _statusMessage = 'Lỗi: ${f.message}'),
    );
  }

  @override
  Widget build(BuildContext context) {
    final notesAsync = ref.watch(mvpNotesProvider);

    return ListView(
      padding: const EdgeInsets.all(20),
      children: [
        Text(
          widget.initialNoteId == null
              ? 'Ghi chú & Second Brain'
              : 'Ghi chú: ${widget.initialNoteId}',
          style: Theme.of(context).textTheme.headlineSmall,
        ),
        const SizedBox(height: 12),
        TextField(
          key: const Key('notes_title_field'),
          controller: _titleController,
          decoration: const InputDecoration(
            border: OutlineInputBorder(),
            labelText: 'Tiêu đề ghi chú',
            hintText: 'Ví dụ: Định lý kẹp',
          ),
        ),
        const SizedBox(height: 10),
        TextField(
          key: const Key('notes_draft_field'),
          controller: _bodyController,
          maxLines: 5,
          decoration: const InputDecoration(
            border: OutlineInputBorder(),
            labelText: 'Nội dung Markdown & [[Wikilinks]]',
            hintText:
                'Nhập nội dung ghi chú, supports:: [[Khái niệm]], hoặc Q :: A...',
          ),
        ),
        const SizedBox(height: 10),
        Wrap(
          spacing: 12,
          runSpacing: 8,
          crossAxisAlignment: WrapCrossAlignment.center,
          children: [
            FilledButton.icon(
              key: const Key('notes_save_button'),
              onPressed: _saveCurrentNote,
              icon: const Icon(Icons.save_outlined),
              label: const Text(
                'Lưu ghi chú (FTS5 + Graph)',
                overflow: TextOverflow.ellipsis,
              ),
            ),
            if (_statusMessage != null)
              Text(
                _statusMessage!,
                softWrap: true,
              ),
          ],
        ),
        const SizedBox(height: 16),
        notesAsync.when(
          data: (notes) {
            if (notes.isEmpty) {
              return const Text('Chưa có ghi chú đã lưu trong cơ sở dữ liệu.');
            }
            return Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  'Ghi chú đã lưu (${notes.length})',
                  style: Theme.of(context).textTheme.titleMedium,
                ),
                const SizedBox(height: 8),
                for (final n in notes)
                  Card(
                    child: ListTile(
                      leading: const Icon(Icons.article_outlined),
                      title: Text(n.title),
                      subtitle: Text(
                        '${n.noteType} · ${n.wordCount} từ · tags: ${n.tags.join(", ")}',
                      ),
                    ),
                  ),
              ],
            );
          },
          loading: () => const Center(child: CircularProgressIndicator()),
          error: (e, _) => Text('Lỗi tải ghi chú: $e'),
        ),
      ],
    );
  }
}

final class SearchScreen extends ConsumerStatefulWidget {
  const SearchScreen({super.key});

  @override
  ConsumerState<SearchScreen> createState() => _SearchScreenState();
}

final class _SearchScreenState extends ConsumerState<SearchScreen> {
  final TextEditingController _queryController = TextEditingController();

  @override
  void dispose() {
    _queryController.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final resultsAsync = ref.watch(mvpSearchResultsProvider);

    return ListView(
      padding: const EdgeInsets.all(20),
      children: [
        Text('Tìm kiếm học thuật (FTS5 Tiếng Việt)',
            style: Theme.of(context).textTheme.headlineSmall),
        const SizedBox(height: 12),
        TextField(
          key: const Key('search_query_field'),
          controller: _queryController,
          decoration: const InputDecoration(
            border: OutlineInputBorder(),
            prefixIcon: Icon(Icons.search),
            labelText: 'Tìm tài liệu & ghi chú (hỗ trợ có dấu / không dấu)',
            hintText: 'Ví dụ: giai tich, dinh ly kep...',
          ),
          onChanged: (value) =>
              ref.read(mvpSearchQueryProvider.notifier).state = value,
        ),
        const SizedBox(height: 16),
        resultsAsync.when(
          data: (res) {
            if (res.documents.isEmpty && res.notes.isEmpty) {
              return const Text(
                  'Nhập từ khóa để tìm kiếm toàn văn FTS5 trên SQLite v10.');
            }
            return Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                if (res.documents.isNotEmpty) ...[
                  Text('Tài liệu (${res.documents.length})',
                      style: Theme.of(context).textTheme.titleMedium),
                  for (final d in res.documents)
                    Card(
                      child: ListTile(
                        leading: const Icon(Icons.description_outlined),
                        title: Text(d.name),
                        subtitle: Text(d.parentPath),
                      ),
                    ),
                ],
                if (res.notes.isNotEmpty) ...[
                  const SizedBox(height: 8),
                  Text('Ghi chú (${res.notes.length})',
                      style: Theme.of(context).textTheme.titleMedium),
                  for (final n in res.notes)
                    Card(
                      child: ListTile(
                        leading: const Icon(Icons.edit_note_outlined),
                        title: Text(n.title),
                        subtitle: Text(n.bodyMd,
                            maxLines: 2, overflow: TextOverflow.ellipsis),
                      ),
                    ),
                ],
              ],
            );
          },
          loading: () => const Center(child: CircularProgressIndicator()),
          error: (e, _) => Text('Lỗi tìm kiếm FTS5: $e'),
        ),
      ],
    );
  }
}

final class SettingsScreen extends ConsumerWidget {
  const SettingsScreen({super.key, this.pairingPeerUrl});

  final String? pairingPeerUrl;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final diag = ref.watch(systemDiagnosticProvider);
    final themeMode = ref.watch(themeModeProvider);
    final lockState = ref.watch(appLockProvider);

    return ListView(
      padding: const EdgeInsets.all(20),
      children: [
        Text(
          'Cài đặt & Chẩn đoán hệ thống',
          style: Theme.of(context).textTheme.headlineSmall,
        ),
        if (pairingPeerUrl != null) ...[
          const SizedBox(height: 12),
          Card(
            child: ListTile(
              leading: const Icon(Icons.sync_lock),
              title: const Text('Yêu cầu ghép nối LAN TLS/PAKE'),
              subtitle: Text('Peer: $pairingPeerUrl'),
            ),
          ),
        ],
        const SizedBox(height: 16),
        Card(
          child: Column(
            children: [
              Padding(
                padding: const EdgeInsets.all(16),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      'Giao diện (Theme)',
                      style: Theme.of(context).textTheme.titleMedium,
                    ),
                    const SizedBox(height: 8),
                    SingleChildScrollView(
                      scrollDirection: Axis.horizontal,
                      child: SegmentedButton<ThemeMode>(
                        segments: const [
                          ButtonSegment(
                            value: ThemeMode.system,
                            label: Text('Hệ thống'),
                          ),
                          ButtonSegment(
                            value: ThemeMode.light,
                            label: Text('Sáng'),
                          ),
                          ButtonSegment(
                            value: ThemeMode.dark,
                            label: Text('Tối'),
                          ),
                        ],
                        selected: {themeMode},
                        onSelectionChanged: (set) => ref
                            .read(themeModeProvider.notifier)
                            .state = set.first,
                      ),
                    ),
                  ],
                ),
              ),
              const Divider(height: 1),
              SwitchListTile(
                title: const Text('Bật khóa ứng dụng (App Lock)'),
                subtitle:
                    const Text('Chuyển hướng bảo vệ tập trung qua go_router'),
                value: lockState.isEnabled,
                onChanged: (v) =>
                    ref.read(appLockProvider.notifier).setLockEnabled(v),
              ),
            ],
          ),
        ),
        const SizedBox(height: 16),
        Card(
          child: Padding(
            padding: const EdgeInsets.all(16),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  'Chẩn đoán M2.5 Native FFI & Nền tảng',
                  style: Theme.of(context).textTheme.titleMedium,
                ),
                const SizedBox(height: 8),
                Text(
                  'App ID Android: ${KasBuildInfo.androidApplicationId} (versionCode ${KasBuildInfo.androidVersionCode})',
                ),
                Text(
                  'Target Schema: v${diag.targetSchemaVersion} · Expected FFI ABI: v${diag.expectedFfiApiVersion}',
                ),
                Text(
                  'Active File Engine: ${diag.activeEngineName} (native=${diag.isNativeFfiActive})',
                ),
              ],
            ),
          ),
        ),
      ],
    );
  }
}

final class AppLockScreen extends ConsumerWidget {
  const AppLockScreen({super.key, this.nextLocation});

  final String? nextLocation;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    return Scaffold(
      body: Center(
        child: ConstrainedBox(
          constraints: const BoxConstraints(maxWidth: 400),
          child: Card(
            child: Padding(
              padding: const EdgeInsets.all(24),
              child: Column(
                mainAxisSize: MainAxisSize.min,
                children: [
                  const Icon(Icons.lock_outline, size: 48),
                  const SizedBox(height: 12),
                  Text(
                    'KAS NEXT đang được khóa',
                    style: Theme.of(context).textTheme.titleLarge,
                  ),
                  const SizedBox(height: 8),
                  const Text(
                    'Xác thực để quay lại không gian học thuật cục bộ của bạn.',
                    textAlign: TextAlign.center,
                  ),
                  const SizedBox(height: 20),
                  FilledButton.icon(
                    key: const Key('kas_unlock_button'),
                    onPressed: () =>
                        ref.read(appLockProvider.notifier).unlock(),
                    icon: const Icon(Icons.lock_open),
                    label: const Text('Mở khóa'),
                  ),
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }
}

final class _MetricCard extends StatelessWidget {
  const _MetricCard({
    required this.title,
    required this.value,
    required this.subtitle,
    required this.icon,
  });

  final String title;
  final String value;
  final String subtitle;
  final IconData icon;

  @override
  Widget build(BuildContext context) {
    return SizedBox(
      width: 280,
      child: Card(
        child: Padding(
          padding: const EdgeInsets.all(16),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Row(
                children: [
                  Icon(icon, size: 20),
                  const SizedBox(width: 8),
                  Expanded(
                    child: Text(
                      title,
                      style: Theme.of(context).textTheme.labelLarge,
                      overflow: TextOverflow.ellipsis,
                    ),
                  ),
                ],
              ),
              const SizedBox(height: 8),
              Text(value, style: Theme.of(context).textTheme.titleLarge),
              const SizedBox(height: 4),
              Text(subtitle, style: Theme.of(context).textTheme.bodySmall),
            ],
          ),
        ),
      ),
    );
  }
}

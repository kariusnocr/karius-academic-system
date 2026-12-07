import 'package:material_ui/material_ui.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:kas_application/kas_application.dart';
import 'package:kas_core/kas_core.dart';
import 'package:kas_domain/kas_domain.dart';

import '../router/kas_router.dart';

/// M2 MVP Shell Screens demonstrating Clean Architecture DI, stateful tab preservation,
/// deep-link routing, App Lock guard, and M2.5 Rust FFI engine diagnostics.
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
            _MetricCard(
              title: 'Kho hiện hành',
              value: vault.slug,
              subtitle: 'Backend: ${vault.backendKind.name}',
              icon: Icons.folder_special_outlined,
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
                  'Lối tắt kiểm chứng kiến trúc M2',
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
                        final parsed = ref
                            .read(resolveDeepLinkUseCaseProvider)
                            .execute(
                                'kas://vault/${vault.slug}/content/uid123#page:5');
                        if (parsed.isOk) {
                          context.go(parsed.valueOrNull!.toAppRoute());
                        }
                      },
                      icon: const Icon(Icons.link),
                      label: const Text('Mở thử deep link kas://'),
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
            'Quản lý nhiều kho độc lập theo VaultContext bất biến (M4 sẽ nối Local FS, Android SAF & Google Drive API).'),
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

final class DocumentLibraryScreen extends StatelessWidget {
  const DocumentLibraryScreen({super.key});

  @override
  Widget build(BuildContext context) {
    return ListView(
      padding: const EdgeInsets.all(20),
      children: [
        Text('Thư viện tài liệu',
            style: Theme.of(context).textTheme.headlineSmall),
        const SizedBox(height: 8),
        const Text(
            'Tầng Drift SQLite v10 (M3) và trình đọc PDF pdfrx (M6) sẽ gắn trực tiếp vào màn hình này.'),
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
              Text('Tài liệu: $docUid',
                  style: Theme.of(context).textTheme.headlineSmall),
              const SizedBox(height: 8),
              Text('Kho: ${vaultSlug ?? "(mặc định)"}'),
              Text('Vị trí trích dẫn: ${locator ?? "(đầu tài liệu)"}'),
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

final class NotesBrainScreen extends StatefulWidget {
  const NotesBrainScreen({super.key, this.initialNoteId});
  final String? initialNoteId;

  @override
  State<NotesBrainScreen> createState() => _NotesBrainScreenState();
}

final class _NotesBrainScreenState extends State<NotesBrainScreen> {
  final TextEditingController _controller = TextEditingController();

  @override
  void dispose() {
    _controller.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.all(20),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            widget.initialNoteId == null
                ? 'Ghi chú & Second Brain'
                : 'Ghi chú: ${widget.initialNoteId}',
            style: Theme.of(context).textTheme.headlineSmall,
          ),
          const SizedBox(height: 12),
          TextField(
            key: const Key('notes_draft_field'),
            controller: _controller,
            maxLines: 6,
            decoration: const InputDecoration(
              border: OutlineInputBorder(),
              labelText:
                  'Bản nháp ghi chú cục bộ (kiểm chứng giữ trạng thái nhánh)',
              hintText: 'Nhập nội dung ghi chú hoặc [[wikilink]]...',
            ),
          ),
        ],
      ),
    );
  }
}

final class SearchScreen extends StatelessWidget {
  const SearchScreen({super.key});

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.all(20),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text('Tìm kiếm học thuật',
              style: Theme.of(context).textTheme.headlineSmall),
          const SizedBox(height: 12),
          const SearchBar(
            hintText: 'Tìm tài liệu, ghi chú, FTS5 tiếng Việt NFC (M3/M7)...',
            leading: Icon(Icons.search),
          ),
        ],
      ),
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
        Text('Cài đặt & Chẩn đoán hệ thống',
            style: Theme.of(context).textTheme.headlineSmall),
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
              ListTile(
                title: const Text('Giao diện (Theme)'),
                trailing: SegmentedButton<ThemeMode>(
                  segments: const [
                    ButtonSegment(
                        value: ThemeMode.system, label: Text('Hệ thống')),
                    ButtonSegment(value: ThemeMode.light, label: Text('Sáng')),
                    ButtonSegment(value: ThemeMode.dark, label: Text('Tối')),
                  ],
                  selected: {themeMode},
                  onSelectionChanged: (set) =>
                      ref.read(themeModeProvider.notifier).state = set.first,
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
                    'App ID Android: ${KasBuildInfo.androidApplicationId} (versionCode ${KasBuildInfo.androidVersionCode})'),
                Text(
                    'Target Schema: v${diag.targetSchemaVersion} · Expected FFI ABI: v${diag.expectedFfiApiVersion}'),
                Text(
                    'Active File Engine: ${diag.activeEngineName} (native=${diag.isNativeFfiActive})'),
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

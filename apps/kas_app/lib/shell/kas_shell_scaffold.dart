import 'package:material_ui/material_ui.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:kas_application/kas_application.dart';
import 'package:kas_domain/kas_domain.dart';

/// Responsive shell adapting cleanly between Windows Desktop (`NavigationRail` >= 840px)
/// and Android Mobile (`NavigationBar` < 840px) per `ADR-007`.
final class KasShellScaffold extends ConsumerWidget {
  const KasShellScaffold({
    super.key,
    required this.navigationShell,
  });

  static const double desktopBreakpoint = 840;

  final StatefulNavigationShell navigationShell;

  static const List<({String label, IconData icon, IconData selectedIcon})>
      _destinations = [
    (
      label: 'Tổng quan',
      icon: Icons.dashboard_outlined,
      selectedIcon: Icons.dashboard
    ),
    (label: 'Kho tệp', icon: Icons.folder_outlined, selectedIcon: Icons.folder),
    (
      label: 'Thư viện',
      icon: Icons.menu_book_outlined,
      selectedIcon: Icons.menu_book
    ),
    (
      label: 'Ghi chú',
      icon: Icons.edit_note_outlined,
      selectedIcon: Icons.edit_note
    ),
    (
      label: 'Tìm kiếm',
      icon: Icons.search_outlined,
      selectedIcon: Icons.search
    ),
    (
      label: 'Cài đặt',
      icon: Icons.settings_outlined,
      selectedIcon: Icons.settings
    ),
    (
      label: 'Số hóa',
      icon: Icons.document_scanner_outlined,
      selectedIcon: Icons.document_scanner
    ),
  ];

  static const int _studioBranchIndex = 6;

  void _onSelect(int index) {
    navigationShell.goBranch(
      index,
      initialLocation: index == navigationShell.currentIndex,
    );
  }

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final activeVault = ref.watch(activeVaultContextProvider);
    final vaults = ref.watch(availableVaultsProvider);
    final width = MediaQuery.sizeOf(context).width;
    final isDesktopLayout = width >= desktopBreakpoint;
    final mobileDestinations = _destinations.take(6).toList(growable: false);

    final isStudioSelected = navigationShell.currentIndex == _studioBranchIndex;

    final appBar = AppBar(
      title: Row(
        children: [
          const Icon(Icons.auto_stories, size: 22),
          const SizedBox(width: 8),
          const Text('KAS'),
          const SizedBox(width: 10),
          Flexible(
            child: Semantics(
              header: false,
              button: true,
              label: 'Chuyển kho tài liệu: ${activeVault.displayName}',
              child: PopupMenuButton<VaultContext>(
                tooltip: 'Chuyển kho tài liệu',
                initialValue: activeVault,
                onSelected: (next) => ref
                    .read(activeVaultContextProvider.notifier)
                    .selectVault(next),
                itemBuilder: (context) => [
                  for (final summary in vaults)
                    PopupMenuItem<VaultContext>(
                      value: summary.context,
                      child: Text(
                        '${summary.context.displayName} (${summary.context.backendKind.name})',
                      ),
                    ),
                ],
                child: ConstrainedBox(
                  constraints:
                      const BoxConstraints(minWidth: 48, minHeight: 48),
                  child: Center(
                    widthFactor: 1.0,
                    child: Chip(
                      avatar: const Icon(Icons.storage_outlined, size: 16),
                      label: Text(
                        activeVault.displayName,
                        overflow: TextOverflow.ellipsis,
                      ),
                    ),
                  ),
                ),
              ),
            ),
          ),
        ],
      ),
      actions: [
        Semantics(
          selected: isStudioSelected,
          child: IconButton(
            key: const Key('kas_studio_action_button'),
            isSelected: isStudioSelected,
            tooltip: isStudioSelected
                ? 'KAS Digitizer Studio (đang mở — nhấn để về Tổng quan)'
                : 'Mở KAS Digitizer Studio',
            icon: const Icon(Icons.document_scanner_outlined),
            selectedIcon: const Icon(Icons.document_scanner),
            onPressed: () =>
                _onSelect(isStudioSelected ? 0 : _studioBranchIndex),
          ),
        ),
        IconButton(
          key: const Key('kas_lock_action_button'),
          tooltip: 'Khóa ứng dụng',
          icon: const Icon(Icons.lock_outline),
          onPressed: () {
            final loc = GoRouterState.of(context).uri.toString();
            ref.read(appLockProvider.notifier).lock(redirectAfterUnlock: loc);
          },
        ),
        const SizedBox(width: 8),
      ],
    );

    if (isDesktopLayout) {
      return Scaffold(
        appBar: appBar,
        body: Row(
          children: [
            FocusTraversalGroup(
              child: LayoutBuilder(
                builder: (context, constraints) => SingleChildScrollView(
                  child: ConstrainedBox(
                    constraints:
                        BoxConstraints(minHeight: constraints.maxHeight),
                    child: IntrinsicHeight(
                      child: NavigationRail(
                        key: const Key('kas_desktop_navigation_rail'),
                        selectedIndex: navigationShell.currentIndex,
                        onDestinationSelected: _onSelect,
                        extended: width >= 1180,
                        labelType: width >= 1180
                            ? NavigationRailLabelType.none
                            : NavigationRailLabelType.all,
                        destinations: [
                          for (final d in _destinations)
                            NavigationRailDestination(
                              icon: Icon(d.icon),
                              selectedIcon: Icon(d.selectedIcon),
                              label: Text(d.label),
                            ),
                        ],
                      ),
                    ),
                  ),
                ),
              ),
            ),
            const VerticalDivider(width: 1),
            Expanded(
              child: FocusTraversalGroup(child: navigationShell),
            ),
          ],
        ),
      );
    }

    return Scaffold(
      appBar: appBar,
      body: navigationShell,
      // On mobile, hide the 6-tab bottom bar while Digitizer Studio is open so no tab
      // falsely announces "selected" (WCAG 4.1.2) and mobile viewport gains vertical room.
      bottomNavigationBar: isStudioSelected
          ? null
          : NavigationBar(
              key: const Key('kas_mobile_navigation_bar'),
              selectedIndex: navigationShell.currentIndex,
              onDestinationSelected: _onSelect,
              destinations: [
                for (final d in mobileDestinations)
                  NavigationDestination(
                    icon: Icon(d.icon),
                    selectedIcon: Icon(d.selectedIcon),
                    label: d.label,
                  ),
              ],
            ),
    );
  }
}

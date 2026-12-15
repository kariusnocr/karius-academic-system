import 'package:material_ui/material_ui.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:kas_application/kas_application.dart';
import 'package:kas_domain/kas_domain.dart';

import '../features/digitizer/digitizer_studio_screen.dart';
import '../features/screens.dart';
import '../shell/kas_shell_scaffold.dart';

/// UI theme mode preference managed via Riverpod.
final themeModeProvider = StateProvider<ThemeMode>((ref) => ThemeMode.system);

/// Bridges Riverpod [appLockProvider] updates into [GoRouter.refreshListenable].
final class _RouterRefreshNotifier extends ChangeNotifier {
  _RouterRefreshNotifier(this._ref) {
    _sub = _ref.listen(appLockProvider, (_, __) => notifyListeners());
  }

  final Ref _ref;
  late final ProviderSubscription<AppLockState> _sub;

  @override
  void dispose() {
    _sub.close();
    super.dispose();
  }
}

/// Centralized `go_router` configuration (`ADR-007`):
/// - `StatefulShellRoute.indexedStack` across 7 branches preserving state (including `/studio`)
/// - Centralized App Lock redirect guard (`/lock`)
/// - Deep-link resolution (`kas://vault/<slug>/content/<doc_uid>#<locator>`, `kas://vault/<slug>/note/<note_id>`, `kas://pair`)
final kasRouterProvider = Provider<GoRouter>((ref) {
  final refreshNotifier = _RouterRefreshNotifier(ref);
  ref.onDispose(refreshNotifier.dispose);

  return GoRouter(
    initialLocation: '/dashboard',
    refreshListenable: refreshNotifier,
    redirect: (context, state) {
      final lockState = ref.read(appLockProvider);
      final location = state.uri.toString();
      final isOnLockPage = state.matchedLocation == '/lock';

      // Resolve incoming kas:// deep links before applying lock guard.
      if (state.uri.scheme == 'kas') {
        final parsed = KasDeepLink.parse(location);
        if (parsed.isOk) {
          final target = parsed.valueOrNull!.toAppRoute();
          if (lockState.isLocked) {
            return '/lock?next=${Uri.encodeQueryComponent(target)}';
          }
          return target;
        }
      }

      if (lockState.isLocked && !isOnLockPage) {
        return '/lock?next=${Uri.encodeQueryComponent(location)}';
      }
      if (!lockState.isLocked && isOnLockPage) {
        final next = state.uri.queryParameters['next'] ??
            lockState.pendingRedirectLocation;
        if (next != null && next.startsWith('/') && next != '/lock') {
          return next;
        }
        return '/dashboard';
      }
      return null;
    },
    routes: [
      GoRoute(
        path: '/lock',
        name: 'lock',
        builder: (context, state) => AppLockScreen(
          nextLocation: state.uri.queryParameters['next'],
        ),
      ),
      StatefulShellRoute.indexedStack(
        builder: (context, state, navigationShell) => KasShellScaffold(
          navigationShell: navigationShell,
        ),
        branches: [
          StatefulShellBranch(
            routes: [
              GoRoute(
                path: '/dashboard',
                name: 'dashboard',
                builder: (context, state) => const DashboardScreen(),
              ),
            ],
          ),
          StatefulShellBranch(
            routes: [
              GoRoute(
                path: '/explorer',
                name: 'explorer',
                builder: (context, state) => const VaultExplorerScreen(),
              ),
            ],
          ),
          StatefulShellBranch(
            routes: [
              GoRoute(
                path: '/library',
                name: 'library',
                builder: (context, state) => const DocumentLibraryScreen(),
                routes: [
                  GoRoute(
                    path: 'doc/:docUid',
                    name: 'document_detail',
                    builder: (context, state) => DocumentDetailScreen(
                      docUid: state.pathParameters['docUid'] ?? '',
                      vaultSlug: state.uri.queryParameters['vault'],
                      locator: state.uri.queryParameters['locator'],
                    ),
                  ),
                ],
              ),
            ],
          ),
          StatefulShellBranch(
            routes: [
              GoRoute(
                path: '/notes',
                name: 'notes',
                builder: (context, state) => const NotesBrainScreen(),
                routes: [
                  GoRoute(
                    path: ':noteId',
                    name: 'note_detail',
                    builder: (context, state) => NotesBrainScreen(
                      initialNoteId: state.pathParameters['noteId'],
                    ),
                  ),
                ],
              ),
            ],
          ),
          StatefulShellBranch(
            routes: [
              GoRoute(
                path: '/search',
                name: 'search',
                builder: (context, state) => const SearchScreen(),
              ),
            ],
          ),
          StatefulShellBranch(
            routes: [
              GoRoute(
                path: '/settings',
                name: 'settings',
                builder: (context, state) => const SettingsScreen(),
                routes: [
                  GoRoute(
                    path: 'sync',
                    name: 'settings_sync',
                    builder: (context, state) => SettingsScreen(
                      pairingPeerUrl: state.uri.queryParameters['peer'],
                    ),
                  ),
                ],
              ),
            ],
          ),
          StatefulShellBranch(
            routes: [
              GoRoute(
                path: '/studio',
                name: 'digitizer_studio',
                builder: (context, state) => const DigitizerStudioScreen(),
              ),
            ],
          ),
        ],
      ),
    ],
  );
});

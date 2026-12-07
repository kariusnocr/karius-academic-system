import 'package:material_ui/material_ui.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:kas_app/app.dart';
import 'package:kas_app/router/kas_router.dart';
import 'package:kas_application/kas_application.dart';
import 'package:kas_ffi/kas_ffi.dart';

Widget _buildTestApp({required Size surfaceSize}) {
  return ProviderScope(
    overrides: [
      fileEngineProvider.overrideWithValue(const DartFileEngine()),
    ],
    child: MediaQuery(
      data: MediaQueryData(size: surfaceSize),
      child: const KasNextApp(),
    ),
  );
}

void main() {
  testWidgets('Desktop 1320x860 renders NavigationRail and preserves tab state',
      (tester) async {
    await tester.binding.setSurfaceSize(const Size(1320, 860));
    addTearDown(() => tester.binding.setSurfaceSize(null));

    await tester.pumpWidget(_buildTestApp(surfaceSize: const Size(1320, 860)));
    await tester.pumpAndSettle();

    expect(
        find.byKey(const Key('kas_desktop_navigation_rail')), findsOneWidget);
    expect(find.byKey(const Key('kas_mobile_navigation_bar')), findsNothing);

    // Increment stateful counter on Dashboard tab.
    await tester.tap(find.byKey(const Key('dashboard_increment_btn')));
    await tester.pumpAndSettle();
    expect(find.textContaining('Bộ đếm giữ trạng thái tab: 1'), findsOneWidget);

    // Switch to Notes tab and type text.
    await tester.tap(find.text('Ghi chú'));
    await tester.pumpAndSettle();
    await tester.enterText(
        find.byKey(const Key('notes_draft_field')), 'Ghi chú [[Toán học]]');
    await tester.pumpAndSettle();

    // Switch back to Dashboard — verify Dashboard state is preserved!
    await tester.tap(find.text('Tổng quan'));
    await tester.pumpAndSettle();
    expect(find.textContaining('Bộ đếm giữ trạng thái tab: 1'), findsOneWidget);

    // Switch back to Notes — verify Notes text is preserved!
    await tester.tap(find.text('Ghi chú'));
    await tester.pumpAndSettle();
    expect(find.text('Ghi chú [[Toán học]]'), findsOneWidget);
  });

  testWidgets('Mobile 390x844 renders NavigationBar instead of NavigationRail',
      (tester) async {
    await tester.binding.setSurfaceSize(const Size(390, 844));
    addTearDown(() => tester.binding.setSurfaceSize(null));

    await tester.pumpWidget(_buildTestApp(surfaceSize: const Size(390, 844)));
    await tester.pumpAndSettle();

    expect(find.byKey(const Key('kas_mobile_navigation_bar')), findsOneWidget);
    expect(find.byKey(const Key('kas_desktop_navigation_rail')), findsNothing);
  });

  testWidgets(
      'App Lock redirect guard locks screen and returns to previous route on unlock',
      (tester) async {
    await tester.binding.setSurfaceSize(const Size(1320, 860));
    addTearDown(() => tester.binding.setSurfaceSize(null));

    await tester.pumpWidget(_buildTestApp(surfaceSize: const Size(1320, 860)));
    await tester.pumpAndSettle();

    // Navigate to Vault Explorer, then trigger App Lock.
    await tester.tap(find.text('Kho tệp'));
    await tester.pumpAndSettle();
    expect(find.text('Vault Explorer'), findsOneWidget);

    await tester.tap(find.byKey(const Key('kas_lock_action_button')));
    await tester.pumpAndSettle();
    expect(find.text('KAS NEXT đang được khóa'), findsOneWidget);

    // Unlock and verify return to Vault Explorer.
    await tester.tap(find.byKey(const Key('kas_unlock_button')));
    await tester.pumpAndSettle();
    expect(find.text('Vault Explorer'), findsOneWidget);
  });

  testWidgets(
      'Deep link kas://vault/test/content/uid123#page:5 resolves to DocumentDetailScreen',
      (tester) async {
    await tester.binding.setSurfaceSize(const Size(1320, 860));
    addTearDown(() => tester.binding.setSurfaceSize(null));

    final container = ProviderContainer(
      overrides: [
        fileEngineProvider.overrideWithValue(const DartFileEngine()),
      ],
    );
    addTearDown(container.dispose);

    await tester.pumpWidget(
      UncontrolledProviderScope(
        container: container,
        child: const KasNextApp(),
      ),
    );
    await tester.pumpAndSettle();

    container
        .read(kasRouterProvider)
        .go('kas://vault/test/content/uid123#page:5');
    await tester.pumpAndSettle();

    expect(find.text('Tài liệu: uid123'), findsOneWidget);
    expect(find.text('Kho: test'), findsOneWidget);
    expect(find.text('Vị trí trích dẫn: page:5'), findsOneWidget);
  });

  testWidgets(
      'M5 MVP: saves Second Brain note into live Drift SQLite v10 and finds it via accentless Vietnamese FTS5 Search',
      (tester) async {
    await tester.binding.setSurfaceSize(const Size(1320, 860));
    addTearDown(() => tester.binding.setSurfaceSize(null));

    await tester.pumpWidget(_buildTestApp(surfaceSize: const Size(1320, 860)));
    await tester.pumpAndSettle();

    // Go to Notes tab, create & save a Vietnamese note with [[Wikilink]].
    await tester.tap(find.text('Ghi chú'));
    await tester.pumpAndSettle();
    await tester.enterText(
        find.byKey(const Key('notes_title_field')), 'Định lý kẹp');
    await tester.enterText(
      find.byKey(const Key('notes_draft_field')),
      'Liên kết tới [[Giới hạn dãy số]] trong môn Giải tích.',
    );
    await tester.tap(find.byKey(const Key('notes_save_button')));
    await tester.pumpAndSettle();

    expect(find.textContaining('Ghi chú đã lưu (1)'), findsOneWidget);

    // Go to Search tab and search WITHOUT Vietnamese diacritics ("dinh ly kep").
    await tester.tap(find.text('Tìm kiếm'));
    await tester.pumpAndSettle();
    await tester.enterText(
        find.byKey(const Key('search_query_field')), 'dinh ly kep');
    await tester.pumpAndSettle();

    expect(find.text('Định lý kẹp'), findsOneWidget);
  });
}

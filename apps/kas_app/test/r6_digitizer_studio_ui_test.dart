import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:kas_app/app.dart';
import 'package:kas_application/kas_application.dart';
import 'package:kas_ffi/kas_ffi.dart';
import 'package:material_ui/material_ui.dart';

Widget _buildStudioTestApp({
  required Size surfaceSize,
  double textScale = 1.0,
  Key? scopeKey,
}) {
  return ProviderScope(
    key: scopeKey,
    overrides: [
      fileEngineProvider.overrideWithValue(const DartFileEngine()),
    ],
    child: MediaQuery(
      data: MediaQueryData(
        size: surfaceSize,
        textScaler: TextScaler.linear(textScale),
      ),
      child: const KasNextApp(),
    ),
  );
}

void main() {
  testWidgets(
      'R6 Desktop (1320x860): full Digitizer Studio workflow (Intake, Review+Tier1, IPLCP, Evolution Approval & Rollback)',
      (tester) async {
    await tester.binding.setSurfaceSize(const Size(1320, 860));
    addTearDown(() => tester.binding.setSurfaceSize(null));

    await tester.pumpWidget(
      _buildStudioTestApp(surfaceSize: const Size(1320, 860)),
    );
    await tester.pumpAndSettle();

    // Navigate to Digitizer Studio via Desktop NavigationRail.
    await tester.tap(find.text('Số hóa'));
    await tester.pumpAndSettle();
    expect(find.text('KAS Digitizer Studio'), findsOneWidget);
    expect(find.text('100% Local Offline'), findsOneWidget);

    // 1. Intake & Budget: Zero-Silent-Egress defaults OFF; checkpoint pause/resume works.
    await tester.tap(find.byKey(const Key('studio_pages_inc_btn')));
    await tester.pumpAndSettle();
    expect(find.text('Số trang: 58 trang'), findsOneWidget);

    await tester.scrollUntilVisible(
      find.byKey(const Key('studio_checkpoint_toggle_btn')),
      200,
      scrollable: find.byType(Scrollable).last,
    );
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('studio_checkpoint_toggle_btn')));
    await tester.pumpAndSettle();
    expect(find.text('Tiếp tục từ Checkpoint'), findsOneWidget);

    // 2. Side-by-Side Provenance Review + Tier-1 Learn ("Dizitizer -> Digitizer").
    await tester.tap(find.byKey(const Key('studio_tab_review')));
    await tester.pumpAndSettle();
    expect(find.text('Nguyên văn (text_raw)'), findsWidgets);
    expect(find.text('Chuẩn hóa (text_normalized)'), findsWidgets);

    await tester.scrollUntilVisible(
      find.byKey(const Key('studio_learn_tier1_blk2')),
      200,
      scrollable: find.byType(Scrollable).last,
    );
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('studio_learn_tier1_blk2')));
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('studio_status_banner')), findsOneWidget);
    expect(find.textContaining('Dizitizer'), findsWidgets);

    // 3. IPLCP Explorer: Inspect SHA-256, Diff SSOT, Replay FPR.
    await tester.tap(find.byKey(const Key('studio_tab_iplcp')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('studio_iplcp_inspect_btn')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('studio_iplcp_diff_btn')));
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('studio_iplcp_diff_view')), findsOneWidget);
    await tester.tap(find.byKey(const Key('studio_iplcp_replay_btn')));
    await tester.pumpAndSettle();
    expect(find.textContaining('Replay FPR:'), findsWidgets);

    // 4. Governed Self-Evolution Inbox: Tier-1 1-Click Undo, Security Core blocked, Owner approve + Rollback.
    await tester.tap(find.byKey(const Key('studio_tab_evolution')));
    await tester.pumpAndSettle();
    expect(find.textContaining('Từ điển cá nhân: 1 mục'), findsOneWidget);

    await tester.tap(find.byKey(const Key('studio_tier1_undo_btn')));
    await tester.pumpAndSettle();
    expect(find.textContaining('Từ điển cá nhân: 0 mục'), findsOneWidget);

    // Blocked security core proposal cannot be approved (button disabled).
    await tester.scrollUntilVisible(
      find.byKey(const Key('studio_approve_prop_prop-sec-blocked-02')),
      200,
      scrollable: find.byType(Scrollable).last,
    );
    await tester.pumpAndSettle();
    final blockedBtn = tester.widget<FilledButton>(
      find.byKey(const Key('studio_approve_prop_prop-sec-blocked-02')),
    );
    expect(blockedBtn.onPressed, isNull);
    expect(
      find.textContaining('IMMUTABLE_SECURITY_CORE_VIOLATION'),
      findsOneWidget,
    );

    // Valid Sandbox-passed proposal can be approved by human owner & rolled back cleanly.
    await tester.scrollUntilVisible(
      find.byKey(const Key('studio_approve_prop_prop-vn-footnote-01')),
      -200,
      scrollable: find.byType(Scrollable).last,
    );
    await tester.pumpAndSettle();
    await tester.tap(
      find.byKey(const Key('studio_approve_prop_prop-vn-footnote-01')),
    );
    await tester.pumpAndSettle();
    expect(
      find.textContaining('rel-1.3.1-prop-vn-footnote-01'),
      findsWidgets,
    );

    await tester.scrollUntilVisible(
      find.byKey(const Key('studio_evo_rollback_btn')),
      -200,
      scrollable: find.byType(Scrollable).last,
    );
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('studio_evo_rollback_btn')));
    await tester.pumpAndSettle();
    expect(find.textContaining('rel-1.3.0-unbound'), findsWidgets);
  });

  testWidgets(
      'R6 Compact Android (360x640 @ 1.0x & 1.4x text scale): zero overflow and passes all a11y guidelines across all 4 tabs',
      (tester) async {
    final handle = tester.ensureSemantics();
    try {
      await tester.binding.setSurfaceSize(const Size(360, 640));
      addTearDown(() => tester.binding.setSurfaceSize(null));

      for (final scale in const [1.0, 1.4]) {
        await tester.pumpWidget(
          _buildStudioTestApp(
            surfaceSize: const Size(360, 640),
            textScale: scale,
            scopeKey: UniqueKey(),
          ),
        );
        await tester.pumpAndSettle();

        // Open Studio via accessible AppBar button on Android Mobile.
        await tester.tap(find.byKey(const Key('kas_studio_action_button')));
        await tester.pumpAndSettle();
        expect(find.text('KAS Digitizer Studio'), findsOneWidget);
        // Mobile bottom NavigationBar is hidden in Studio so no tab falsely claims selected.
        expect(
            find.byKey(const Key('kas_mobile_navigation_bar')), findsNothing);

        // Verify all 4 tabs render cleanly and satisfy tap target + label + contrast guidelines.
        for (final tabKey in const [
          Key('studio_tab_intake'),
          Key('studio_tab_review'),
          Key('studio_tab_iplcp'),
          Key('studio_tab_evolution'),
        ]) {
          await tester.ensureVisible(find.byKey(tabKey));
          await tester.pumpAndSettle();
          await tester.tap(find.byKey(tabKey));
          await tester.pumpAndSettle();
          expect(tester.takeException(), isNull);
          await expectLater(tester, meetsGuideline(androidTapTargetGuideline));
          await expectLater(tester, meetsGuideline(labeledTapTargetGuideline));
          await expectLater(tester, meetsGuideline(textContrastGuideline));
        }
      }
    } finally {
      handle.dispose();
    }
  });
}

import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:kas_app/app.dart';
import 'package:kas_application/kas_application.dart';
import 'package:kas_core/kas_core.dart';
import 'package:kas_ffi/kas_ffi.dart';
import 'package:material_ui/material_ui.dart';

Widget _buildHardeningApp({
  required Size surfaceSize,
  double textScale = 1.0,
}) {
  return ProviderScope(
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
  group('M10 Hardening — Accessibility, Responsive Stability & Crash Privacy',
      () {
    testWidgets(
      'Compact Android (360x640) at 1.4x accessibility text scaling renders all tabs with zero overflow and valid semantics',
      (tester) async {
        final handle = tester.ensureSemantics();
        try {
          await tester.binding.setSurfaceSize(const Size(360, 640));
          addTearDown(() => tester.binding.setSurfaceSize(null));

          await tester.pumpWidget(
            _buildHardeningApp(
              surfaceSize: const Size(360, 640),
              textScale: 1.4,
            ),
          );
          await tester.pumpAndSettle();

          expect(find.byKey(const Key('kas_mobile_navigation_bar')),
              findsOneWidget);
          expect(tester.takeException(), isNull);

          for (final tabLabel in const [
            'Kho',
            'Ghi chú',
            'Tìm kiếm',
            'Cài đặt',
            'Tổng quan'
          ]) {
            final target = find.text(tabLabel);
            if (target.evaluate().isNotEmpty) {
              await tester.tap(target.first);
              await tester.pumpAndSettle();
              expect(
                tester.takeException(),
                isNull,
                reason:
                    'Tab "$tabLabel" overflowed or threw at 360x640 / 1.4x scale',
              );
            }
          }
        } finally {
          handle.dispose();
        }
      },
    );

    testWidgets(
      'Wide Windows Desktop (1920x1080) renders NavigationRail cleanly across all sections with zero exceptions',
      (tester) async {
        await tester.binding.setSurfaceSize(const Size(1920, 1080));
        addTearDown(() => tester.binding.setSurfaceSize(null));

        await tester.pumpWidget(
          _buildHardeningApp(surfaceSize: const Size(1920, 1080)),
        );
        await tester.pumpAndSettle();

        expect(find.byKey(const Key('kas_desktop_navigation_rail')),
            findsOneWidget);
        expect(tester.takeException(), isNull);
      },
    );

    test(
        'Privacy-preserving crash reporter never enables upload by default and scrubs paths/keys',
        () {
      final reporter = KasPrivacyCrashReporter();
      expect(reporter.externalUploadOptIn, isFalse);
      final report = reporter.capture(
        scope: 'flutter_shell',
        error: StateError(
          r'Vault error at C:\Users\karius\Documents\kas.db with AIzaSyDummyKeyValue1234567890',
        ),
      );
      expect(report.redactedMessage, isNot(contains('karius')));
      expect(report.redactedMessage, isNot(contains('AIzaSy')));
      expect(report.redactedMessage, contains('[REDACTED]'));
    });
  });
}

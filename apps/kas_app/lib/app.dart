import 'package:material_ui/material_ui.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'router/kas_router.dart';
import 'theme/kas_theme.dart';

final class KasNextApp extends ConsumerWidget {
  const KasNextApp({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final router = ref.watch(kasRouterProvider);
    final themeMode = ref.watch(themeModeProvider);

    return MaterialApp.router(
      title: 'Karius Academic System',
      debugShowCheckedModeBanner: false,
      theme: KasTheme.light(),
      darkTheme: KasTheme.dark(),
      themeMode: themeMode,
      routerConfig: router,
    );
  }
}

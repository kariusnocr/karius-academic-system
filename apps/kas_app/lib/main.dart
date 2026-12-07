import 'package:flutter/widgets.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:kas_application/kas_application.dart';
import 'package:kas_ffi/kas_ffi.dart';

import 'app.dart';

void main() {
  WidgetsFlutterBinding.ensureInitialized();
  final fileEngine = KasFileEngineFactory.create();

  runApp(
    ProviderScope(
      overrides: [
        fileEngineProvider.overrideWithValue(fileEngine),
      ],
      child: const KasNextApp(),
    ),
  );
}

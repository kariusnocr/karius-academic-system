import 'dart:io';

import 'package:kas_cli/kas_cli.dart';

Future<void> main(List<String> arguments) async {
  final exitStatus = await runKasCli(
    arguments,
    out: stdout,
    err: stderr,
  );
  exitCode = exitStatus;
}

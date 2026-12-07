import 'dart:io';

import 'package:kas_digitizer/kas_digitizer.dart';
import 'package:test/test.dart';

void main() {
  group('CerWerEvaluator (ADR-013 Pha 2 Gate)', () {
    test('computes exact Vietnamese CER and WER', () {
      final perfect = CerWerEvaluator.evaluate(
        referenceText: 'Định lý kẹp về giới hạn dãy số',
        hypothesisText: 'Định lý kẹp   về giới hạn dãy số',
      );
      expect(perfect.cer, 0.0);
      expect(perfect.wer, 0.0);

      final noisy = CerWerEvaluator.evaluate(
        referenceText: 'giải tích một',
        hypothesisText: 'giải tích hai',
      );
      expect(noisy.wordEdits, 1);
      expect(noisy.wer, closeTo(1 / 3, 1e-6));
      expect(noisy.cer, greaterThan(0.0));
    });
  });

  group('PythonDigitizerWorkerClient (Real Dart <-> Python stdio JSON-RPC)',
      () {
    test(
        'handshakes protocol v1, runs isolated digitizer job, exports IR v2 Markdown, and shuts down cleanly',
        () async {
      final workerScript = File('../../scripts/kas_digitizer_worker.py');
      expect(workerScript.existsSync(), isTrue);

      final tmp = await Directory.systemTemp.createTemp('kas_digitizer_test_');
      addTearDown(() => tmp.delete(recursive: true));
      final sampleTxt = File('${tmp.path}/scan_page_1.txt')
        ..writeAsStringSync('Chương 1: Giới hạn và liên tục của hàm số.');

      final client = PythonDigitizerWorkerClient(
        pythonExecutable: Platform.isWindows ? 'python' : 'python3',
        workerScriptPath: workerScript.path,
      );
      addTearDown(client.stop);

      final handshake = await client.startAndHandshake();
      expect(handshake.isOk, isTrue,
          reason: handshake.failureOrNull?.toString());
      final caps = handshake.valueOrNull!;
      expect(caps.protocolVersion, 1);
      expect(
          caps.supportedPipelines, containsAll(['ocr', 'htr', 'asr', 'vad']));

      final jobRes = await client.runJob(
        sourcePath: sampleTxt.path,
        pipeline: DigitizerPipelineKind.ocr,
        language: 'vi',
      );
      expect(jobRes.isOk, isTrue, reason: jobRes.failureOrNull?.toString());
      final ir = jobRes.valueOrNull!;
      expect(ir.schemaVersion, '2.0');
      expect(ir.blocks.single.text, contains('Giới hạn và liên tục'));
      expect(ir.toMarkdown(), contains('digitizer_ir: "2.0"'));

      // Missing source file returns structured error without crashing worker process!
      final missingRes = await client.runJob(
        sourcePath: '${tmp.path}/missing.pdf',
        pipeline: DigitizerPipelineKind.ocr,
      );
      expect(missingRes.isErr, isTrue);
      expect(client.isRunning, isTrue);
    });
  });
}

import 'dart:convert';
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

  group(
    'PythonDigitizerWorkerClient (Real Dart <-> Python stdio JSON-RPC)',
    () {
      test(
          'handshakes protocol v1, runs isolated digitizer job, exports IR v2 Markdown, and shuts down cleanly',
          () async {
        final workerScript = File('../../scripts/kas_digitizer_worker.py');
        expect(workerScript.existsSync(), isTrue);

        final tmp = await Directory.systemTemp.createTemp(
          'kas_digitizer_test_',
        );
        addTearDown(() => tmp.delete(recursive: true));
        final sampleTxt = File('${tmp.path}/scan_page_1.txt')
          ..writeAsStringSync('Chương 1: Giới hạn và liên tục của hàm số.');

        final client = PythonDigitizerWorkerClient(
          pythonExecutable: Platform.isWindows ? 'python' : 'python3',
          workerScriptPath: workerScript.path,
        );
        addTearDown(client.stop);

        final handshake = await client.startAndHandshake();
        expect(
          handshake.isOk,
          isTrue,
          reason: handshake.failureOrNull?.toString(),
        );
        final caps = handshake.valueOrNull!;
        expect(caps.protocolVersion, 1);
        expect(
          caps.supportedPipelines,
          containsAll(['ocr', 'htr', 'asr', 'vad']),
        );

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
    },
  );

  group('CanonicalIrV22, FPR Omission Guard, IPLCP & Self-Evolution (ADR-016)',
      () {
    test(
      'loads SSOT Canonical IR v2.2.0 golden examples and roundtrips cleanly',
      () {
        for (final exampleName in [
          'minimal.kasdoc.json',
          'chinese-mixed.kasdoc.json',
        ]) {
          final f = File('../../digitizer_ssot/examples/$exampleName');
          expect(f.existsSync(), isTrue, reason: 'Missing $exampleName');
          final rawMap =
              jsonDecode(f.readAsStringSync()) as Map<String, dynamic>;
          final ir = CanonicalIrV22.fromJson(rawMap);
          expect(ir.irVersion, '2.2.0');
          expect(ir.sourceAssets, isNotEmpty);
          expect(ir.content, isNotEmpty);

          final roundtrip = CanonicalIrV22.fromJson(ir.toJson());
          expect(roundtrip.documentId, ir.documentId);
          expect(roundtrip.allBlocks.length, ir.allBlocks.length);

          // Legacy v2.0 bridge keeps non-empty content intact.
          final v20 = ir.toLegacyV20();
          expect(v20.schemaVersion, '2.0');
          expect(v20.blocks.length, ir.allBlocks.length);
        }
      },
    );

    test('evaluates Faithful Preservation Rate (FPR) and flags silent omission',
        () {
      const ref =
          'GĐ 1: Số hóa tài liệu năm 2026 gồm 3 giai đoạn và 100% nguyên văn.';
      final faithful = CerWerEvaluator.evaluateFaithfulPreservation(
        referenceText: ref,
        hypothesisText:
            'GĐ 1: Số hóa tài liệu năm 2026 gồm 3 giai đoạn và 100% nguyên văn.',
      );
      expect(faithful.passed, isTrue);
      expect(faithful.omissionSuspected, isFalse);
      expect(faithful.fpr, closeTo(1.0, 1e-6));

      final summarized = CerWerEvaluator.evaluateFaithfulPreservation(
        referenceText: ref,
        hypothesisText: 'GĐ 1: Số hóa tài liệu.',
      );
      expect(summarized.passed, isFalse);
      expect(summarized.omissionSuspected, isTrue);
      expect(summarized.missingNumbers, containsAll(['2026', '3', '100']));
    });

    test('SnapshotRedactor strips credentials and personal home paths', () {
      const leaky =
          'Authorization: Bearer secret123 ?key=abc999 AIzaSyAbcDef12345678901234 '
          r'C:\Users\Alice\vault /home/bob/data sk-testsecretkey1234567890';
      final res = SnapshotRedactor.redact(leaky);
      expect(res.findingsStripped, greaterThanOrEqualTo(6));
      expect(res.redacted, isNot(contains('secret123')));
      expect(res.redacted, isNot(contains('abc999')));
      expect(res.redacted, isNot(contains('AIzaSy')));
      expect(res.redacted, isNot(contains('Alice')));
      expect(res.redacted, isNot(contains('/home/bob')));
      expect(res.redacted, isNot(contains('sk-testsecretkey')));
    });

    test(
      'TokenBudgetEstimator chooses single_agent vs orchestrator_workers',
      () {
        final small = TokenBudgetEstimator.estimate(
          estimatedChars: 619,
          pageCount: 1,
          edition: 'compact',
          sourceKind: 'handwriting',
        );
        expect(small.recommendedUnits, 1);
        expect(small.orchestrationMode, 'single_agent');
        expect(small.totalTokensWithMargin, greaterThan(1500));

        final book = TokenBudgetEstimator.estimate(
          estimatedChars: 300000,
          pageCount: 240,
          mediaAssetCount: 18,
          edition: 'normal',
          sourceKind: 'pdf_scan',
        );
        expect(book.recommendedUnits, 24);
        expect(book.orchestrationMode, 'orchestrator_workers');
      },
    );

    test(
      'EvolutionPacket enforces 4-tier human approval boundary (ADR-016)',
      () {
        const t1 = EvolutionImprovementCandidate(
          tier: EvolutionTier.tier1AutoLocal,
          kind: 'lexicon_entry',
          target: 'personal_lexicon',
          rationale: 'Dizitizer -> Digitizer confirmed by reviewer',
        );
        const t2 = EvolutionImprovementCandidate(
          tier: EvolutionTier.tier2PromptSkillPatch,
          kind: 'prompt_rule',
          target: 'digitizer_ssot',
          rationale: 'Add two-column footnote rule for /home/alice/file.pdf',
        );
        expect(t1.requiresHumanApproval, isFalse);
        expect(t2.requiresHumanApproval, isTrue);

        const pkt = EvolutionPacket(
          packetId: 'evo-1',
          projectId: 'proj-1',
          createdAt: '2026-12-14T00:00:00Z',
          kasSsotVersion: '1.2.0',
          deliveryChannel: KasDeliveryChannel.kasApp,
          unitCount: 4,
          sourceChars: 619,
          outputChars: 637,
          fpr: 0.99,
          candidateImprovements: [t1, t2],
        );
        final encoded = jsonEncode(pkt.toJson());
        expect(encoded, isNot(contains('/home/alice')));
        expect(encoded, contains('<USER_HOME>'));
      },
    );
  });
}

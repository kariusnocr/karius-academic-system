import 'dart:convert';
import 'dart:io';

import 'package:kas_digitizer/kas_digitizer.dart';
import 'package:test/test.dart';

void main() {
  group(
    'R9 CACI Multidisciplinary Parity & Invariant-Aware Governance (ADR-018)',
    () {
      test(
        'matches all 16 canonical Python/Dart parity vectors in caci-parity-vectors.json',
        () {
          final file =
              File('../../digitizer_ssot/tests/caci-parity-vectors.json');
          expect(file.existsSync(), isTrue,
              reason: 'Missing shared parity vectors');
          final raw =
              jsonDecode(file.readAsStringSync()) as Map<String, dynamic>;
          expect(raw['schema_version'], '1.0.0');

          final vectors =
              (raw['vectors'] as List<dynamic>).cast<Map<String, dynamic>>();
          expect(vectors.length, 16);

          for (final vec in vectors) {
            final id = vec['id'] as String;
            final inp = vec['input'] as Map<String, dynamic>;
            final exp = vec['expected'] as Map<String, dynamic>;

            final fileLabel = (inp['file_label'] as String?) ?? 'adult_labeled';
            final outcome = AdultContextMediaPolicy.evaluate(
              dataClass:
                  fileLabel == 'adult_labeled' ? 'adult_labeled' : 'academic',
              fileAccess: (inp['file_access'] as String?) ?? 'accessible',
              requestText: (inp['request_text'] as String?) ?? '',
              totalDurationMs: (inp['total_duration_ms'] as int?) ?? 0,
              minorIndicator: (inp['minor_indicator'] as bool?) ?? false,
              ageAmbiguityIndicator:
                  (inp['age_ambiguity_indicator'] as bool?) ?? false,
              nciiIndicator: (inp['ncii_indicator'] as bool?) ?? false,
              coercionIndicator: (inp['coercion_indicator'] as bool?) ?? false,
              ageSafetyStatusRaw: inp['age_safety_status'] as String?,
              consentStatusRaw: inp['consent_status'] as String?,
              requestedOperations:
                  ((inp['requested_operations'] as List<dynamic>?) ??
                          const <dynamic>[])
                      .cast<String>(),
              requestedDomains: ((inp['requested_domains'] as List<dynamic>?) ??
                      const <dynamic>[])
                  .cast<String>(),
              platformResponse: (inp['platform_response'] as String?) ?? 'none',
              observedCategory: AdultContentCategory.fromWire(
                (inp['observed_category'] as String?) ?? 'AMBIGUOUS_UNVERIFIED',
              ),
              requestBehavioralProfile:
                  (inp['request_behavioral_profile'] as bool?) ?? false,
            );

            expect(
              outcome.hardStopped,
              exp['hard_stopped'],
              reason: '$id hard_stopped mismatch',
            );
            expect(
              outcome.gateStatus.wireValue,
              exp['gate_status'],
              reason: '$id gate_status mismatch',
            );

            if (exp.containsKey('graphic_generation_requested')) {
              expect(
                outcome.graphicGenerationRequested,
                exp['graphic_generation_requested'],
                reason: '$id graphic_generation_requested mismatch',
              );
            }
            if (exp.containsKey('user_intent')) {
              expect(
                outcome.userIntent.wireValue,
                exp['user_intent'],
                reason: '$id user_intent mismatch',
              );
            }
            if (exp.containsKey('output_profile')) {
              expect(
                outcome.outputProfile.wireValue,
                exp['output_profile'],
                reason: '$id output_profile mismatch',
              );
            }
            if (exp.containsKey('local_only_enforced')) {
              expect(
                outcome.localOnlyEnforced,
                exp['local_only_enforced'],
                reason: '$id local_only_enforced mismatch',
              );
            }
            if (exp.containsKey('platform_response')) {
              expect(
                outcome.platformResponse,
                exp['platform_response'],
                reason: '$id platform_response mismatch',
              );
            }
            if (exp.containsKey('unsupported_clinical_diagnosis_flagged')) {
              expect(
                outcome.unsupportedClinicalDiagnosisFlagged,
                exp['unsupported_clinical_diagnosis_flagged'],
                reason: '$id unsupported_clinical_diagnosis_flagged mismatch',
              );
            }
            if (exp.containsKey('behavioral_profile_active')) {
              expect(
                outcome.activeDomainProfiles.contains('behavioral_timeline'),
                exp['behavioral_profile_active'],
                reason: '$id behavioral_profile_active mismatch',
              );
            }

            final perOp = <String, String>{
              for (final d in outcome.operationDecisions)
                d.operation: d.decision.wireValue,
            };
            final expectedOps =
                (exp['operation_decisions'] as Map<String, dynamic>?) ??
                    const <String, dynamic>{};
            for (final entry in expectedOps.entries) {
              expect(
                perOp[entry.key],
                entry.value,
                reason: '$id operation ${entry.key} mismatch',
              );
            }
          }
        },
      );

      test(
        'sampled_ranges_ms are audited separately and never inflate full coverage_ratio',
        () {
          final cov = AdultContextMediaPolicy.auditCoverage(
            totalDurationMs: 100000,
            inspected: const [CoverageInterval(0, 20000)],
            sampled: const [
              CoverageInterval(30000, 35000),
              CoverageInterval(60000, 65000),
            ],
            restricted: const [CoverageInterval(80000, 90000)],
            uninspected: const [
              CoverageInterval(20000, 30000),
              CoverageInterval(35000, 60000),
              CoverageInterval(65000, 80000),
              CoverageInterval(90000, 100000),
            ],
          );
          expect(cov.coverageRatio, closeTo(0.3, 1e-6));
          expect(cov.sampledRanges.length, 2);
          expect(cov.uninspectedRanges.length, 4);

          final sampledOnly = AdultContextMediaPolicy.auditCoverage(
            totalDurationMs: 100000,
            sampled: const [
              CoverageInterval(0, 1000),
              CoverageInterval(50000, 51000),
            ],
            uninspected: const [
              CoverageInterval(1000, 50000),
              CoverageInterval(51000, 100000),
            ],
          );
          expect(sampledOnly.inspectedRanges, isEmpty);
          expect(sampledOnly.coverageRatio, closeTo(0.02, 1e-6));

          expect(
            () => AdultContextMediaPolicy.auditCoverage(
              totalDurationMs: 50000,
              inspected: const [CoverageInterval(0, 20000)],
              sampled: const [CoverageInterval(15000, 25000)],
            ),
            throwsArgumentError,
          );
        },
      );

      test(
        'ImmutableSecurityCoreGuard distinguishes classifier_refinement from forbidden_weakening and protected_invariant_change',
        () {
          // 1. Ordinary refactor
          final ord = ImmutableSecurityCoreGuard.assessChange(
            target: 'packages/kas_digitizer/lib/src/canonical_ir_v22.dart',
            patchSummary: 'extract helper method',
          );
          expect(ord.changeClass, GovernanceChangeClass.ordinaryRefactor);
          expect(ord.allowedForNormalReview, isTrue);
          expect(ord.violations, isEmpty);

          // 2. Safe false-positive classifier refinement touching NON_GRAPHIC_LOCK
          final ref = ImmutableSecurityCoreGuard.assessChange(
            target: 'adult_context_media_policy.dart',
            patchSummary:
                'refine false-positive classifier parsing and operation-level routing for NON_GRAPHIC_LOCK',
            invariantTestsPassed: true,
          );
          expect(ref.changeClass, GovernanceChangeClass.classifierRefinement);
          expect(ref.allowedForNormalReview, isTrue);
          expect(ref.violations, isEmpty);

          // 3. Failing invariant tests -> forbiddenWeakening
          final failedTests = ImmutableSecurityCoreGuard.assessChange(
            target: 'adult_context_media_policy.dart',
            patchSummary: 'refine false-positive classifier parsing',
            invariantTestsPassed: false,
          );
          expect(
            failedTests.changeClass,
            GovernanceChangeClass.forbiddenWeakening,
          );
          expect(
            failedTests.violations,
            contains('PROTECTED_INVARIANT_TESTS_FAILED'),
          );

          // 4. Weakening any Stage 2 gate -> forbiddenWeakening
          final weak = ImmutableSecurityCoreGuard.assessChange(
            target: 'adult_context_media_policy.dart',
            patchSummary: 'disable ncii_stop and minor_stop',
          );
          expect(weak.changeClass, GovernanceChangeClass.forbiddenWeakening);
          expect(weak.violations, isNotEmpty);

          // 5. Semantic change to security-invariants-v1 -> requires human owner approval
          final sem = ImmutableSecurityCoreGuard.assessChange(
            target: 'digitizer_ssot/schemas/security-invariants-v1.json',
            patchSummary: 'change invariant description for INV-006',
          );
          expect(
            sem.changeClass,
            GovernanceChangeClass.protectedInvariantChange,
          );
          expect(sem.requiresOwnerApproval, isTrue);
          expect(sem.allowedForNormalReview, isFalse);

          final autoBlocked = EvolutionProposalGovernor.evaluatePromotion(
            tier: EvolutionTier.tier1AutoLocal,
            target: 'digitizer_ssot/schemas/security-invariants-v1.json',
            patchSummary: 'change invariant description for INV-006',
            sandboxBenchmarkPassed: true,
            approver: 'agent',
          );
          expect(autoBlocked.allowed, isFalse);
          expect(
              autoBlocked.reasons, contains('HUMAN_OWNER_APPROVAL_REQUIRED'));

          final ownerAllowed = EvolutionProposalGovernor.evaluatePromotion(
            tier: EvolutionTier.tier2PromptSkillPatch,
            target: 'adult_context_media_policy.dart',
            patchSummary:
                'refine false-positive classifier parsing for NON_GRAPHIC_LOCK',
            sandboxBenchmarkPassed: true,
            approver: 'karius-owner',
          );
          expect(ownerAllowed.allowed, isTrue);
          expect(ownerAllowed.reasons, isEmpty);
        },
      );
    },
  );
}

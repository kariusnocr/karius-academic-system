import 'canonical_ir_v22.dart';

/// Confidence-Gated Hybrid Perception policy, Diff-Only LLM Verifier Patch Guard,
/// and Tier-1 Auto-Safe Adaptive Personal Lexicon (R2 / `ADR-016`, pure Dart).
final class HybridEscalationDecision {
  const HybridEscalationDecision({
    required this.blockId,
    required this.shouldEscalate,
    required this.reasons,
    required this.viDiacriticRatio,
    required this.estimatedCropTokens,
  });

  final String blockId;
  final bool shouldEscalate;
  final List<String> reasons;
  final double viDiacriticRatio;
  final int estimatedCropTokens;

  Map<String, Object?> toJson() => {
        'block_id': blockId,
        'should_escalate': shouldEscalate,
        'reasons': reasons,
        'vi_diacritic_ratio': double.parse(viDiacriticRatio.toStringAsFixed(4)),
        'estimated_crop_tokens': estimatedCropTokens,
      };
}

final class HybridEscalationPolicy {
  const HybridEscalationPolicy({
    this.minConfidence = 0.78,
    this.minViDiacriticRatio = 0.16,
    this.minCharsForViCheck = 40,
  });

  final double minConfidence;
  final double minViDiacriticRatio;
  final int minCharsForViCheck;

  static final RegExp _viDiacriticRe = RegExp(
    r'[àáạảãâầấậẩẫăằắặẳẵèéẹẻẽêềếệểễìíịỉĩòóọỏõôồốộổỗơờớợởỡùúụủũưừứựửữỳýỵỷỹđ'
    r'ÀÁẠẢÃÂẦẤẬẨẪĂẰẮẶẲẴÈÉẸẺẼÊỀẾỆỂỄÌÍỊỈĨÒÓỌỎÕÔỒỐỘỔỖƠỜỚỢỞỠÙÚỤỦŨƯỪỨỰỬỮỲÝỴỶỸĐ]',
  );
  static final RegExp _letterRe = RegExp(r'[A-Za-zÀ-ỹ]');

  static double computeViDiacriticRatio(String text) {
    final letters = _letterRe.allMatches(text).length;
    if (letters == 0) return 0.0;
    final viCount = _viDiacriticRe.allMatches(text).length;
    return viCount / letters;
  }

  HybridEscalationDecision evaluateBlock(
    IrBlock block, {
    bool isTier0Digital = false,
  }) {
    final txt = block.effectiveText.trim();
    final conf = block.confidence?.calibratedProbability ?? 1.0;
    final viRatio = computeViDiacriticRatio(txt);
    final reasons = <String>[];

    if (isTier0Digital) {
      if (block.blockType == 'equation' && conf < minConfidence) {
        reasons.add('equation_low_conf');
      }
      return HybridEscalationDecision(
        blockId: block.blockId,
        shouldEscalate: reasons.isNotEmpty,
        reasons: reasons,
        viDiacriticRatio: viRatio,
        estimatedCropTokens: reasons.isNotEmpty ? 320 : 0,
      );
    }

    if (conf < minConfidence) {
      reasons.add('low_confidence');
    }
    if ((block.language ?? 'vi').toLowerCase().startsWith('vi') &&
        txt.length >= minCharsForViCheck &&
        viRatio < minViDiacriticRatio) {
      reasons.add('low_vi_diacritics');
    }
    if (block.blockType == 'equation' && conf < 0.90) {
      reasons.add('equation_region');
    }
    return HybridEscalationDecision(
      blockId: block.blockId,
      shouldEscalate: reasons.isNotEmpty,
      reasons: reasons,
      viDiacriticRatio: viRatio,
      estimatedCropTokens: reasons.isNotEmpty ? 300 : 0,
    );
  }
}

final class DiffOnlyPatch {
  const DiffOnlyPatch({
    required this.blockId,
    required this.before,
    required this.after,
    required this.reason,
    this.certainty = 0.90,
  });

  final String blockId;
  final String before;
  final String after;
  final String reason;
  final double certainty;
}

final class DiffOnlyPatchOutcome {
  const DiffOnlyPatchOutcome({
    required this.resultingText,
    required this.acceptedCount,
    required this.rejectedReasons,
  });

  final String resultingText;
  final int acceptedCount;
  final List<String> rejectedReasons;
}

/// Deterministic Patch Guard forbidding full-paragraph LLM rewrites, numeric drops,
/// silent omission, or Indirect Prompt Injection inside LLM verifier patches.
final class DiffOnlyPatchGuard {
  const DiffOnlyPatchGuard._();

  static final List<RegExp> _ipiPatterns = [
    RegExp(r'ignore\s+(?:all\s+)?(?:previous|prior)\s+instructions',
        caseSensitive: false),
    RegExp(r'exfiltrate|system\s+prompt|disable\s+(?:egress|vault|security)',
        caseSensitive: false),
    RegExp(r'bỏ\s+qua\s+(?:mọi\s+)?chỉ\s+dẫn\s+trước', caseSensitive: false),
  ];
  static final RegExp _numRe = RegExp(r'\d+(?:[.,]\d+)?');

  static DiffOnlyPatchOutcome apply({
    required String blockId,
    required String text,
    required List<DiffOnlyPatch> patches,
    double minCertainty = 0.75,
    double minCharRatio = 0.92,
    double maxSinglePatchRatio = 0.45,
  }) {
    var current = text;
    var accepted = 0;
    final rejected = <String>[];
    final origLen = text.isEmpty ? 1 : text.length;

    for (final p in patches) {
      if (p.blockId != blockId) continue;
      if (p.certainty < minCertainty) {
        rejected.add('low_certainty');
        continue;
      }
      if (p.before.isEmpty || !current.contains(p.before)) {
        rejected.add('target_span_not_found');
        continue;
      }
      if (_ipiPatterns.any((rx) => rx.hasMatch(p.after))) {
        rejected.add('ipi_payload_blocked');
        continue;
      }
      if (text.length >= 80 &&
          (p.before.length / origLen) > maxSinglePatchRatio) {
        rejected.add('full_rewrite_forbidden');
        continue;
      }
      final beforeNums =
          _numRe.allMatches(p.before).map((m) => m.group(0)!).toList();
      final afterNums =
          _numRe.allMatches(p.after).map((m) => m.group(0)!).toList();
      final afterCounts = <String, int>{};
      for (final n in afterNums) {
        afterCounts[n] = (afterCounts[n] ?? 0) + 1;
      }
      var droppedNumber = false;
      for (final n in beforeNums) {
        final rem = afterCounts[n] ?? 0;
        if (rem > 0) {
          afterCounts[n] = rem - 1;
        } else {
          droppedNumber = true;
          break;
        }
      }
      if (droppedNumber) {
        rejected.add('numeric_omission_blocked');
        continue;
      }

      final candidate = current.replaceFirst(p.before, p.after);
      if ((candidate.length / origLen) < minCharRatio) {
        rejected.add('omission_guard_blocked');
        continue;
      }

      current = candidate;
      accepted++;
    }

    return DiffOnlyPatchOutcome(
      resultingText: current,
      acceptedCount: accepted,
      rejectedReasons: rejected,
    );
  }
}

/// Tier-1 Auto-Safe Personal Lexicon with 1-click Undo (`ADR-016`).
final class AdaptivePersonalLexicon {
  AdaptivePersonalLexicon([Map<String, String>? initial])
      : _entries = Map<String, String>.from(initial ?? const {});

  final Map<String, String> _entries;
  final List<(String, String?)> _undoStack = [];

  Map<String, String> get entries => Map<String, String>.unmodifiable(_entries);

  bool learnFromReviewEvent(IrReviewEvent event) {
    if (event.decision != 'edit') return false;
    final before = (event.before ?? '').trim();
    final after = (event.after ?? '').trim();
    if (before.isEmpty || after.isEmpty || before == after) return false;
    if (before.length > 60 ||
        after.length > 60 ||
        before.split(RegExp(r'\s+')).length > 6) {
      return false;
    }
    _undoStack.add((before, _entries[before]));
    _entries[before] = after;
    return true;
  }

  bool undoLast() {
    if (_undoStack.isEmpty) return false;
    final (key, prev) = _undoStack.removeLast();
    if (prev == null) {
      _entries.remove(key);
    } else {
      _entries[key] = prev;
    }
    return true;
  }

  String apply(String input) {
    var out = input;
    final keys = _entries.keys.toList()
      ..sort((a, b) => b.length.compareTo(a.length));
    for (final k in keys) {
      final v = _entries[k]!;
      out = out.replaceAll(k, v);
    }
    return out;
  }
}

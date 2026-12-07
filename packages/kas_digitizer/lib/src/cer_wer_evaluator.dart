/// Quantitative Vietnamese CER (Character Error Rate) & WER (Word Error Rate) evaluator (`ADR-013` Pha 2 Gate).
final class CerWerMetrics {
  const CerWerMetrics({
    required this.cer,
    required this.wer,
    required this.charEdits,
    required this.referenceCharCount,
    required this.wordEdits,
    required this.referenceWordCount,
  });

  final double cer;
  final double wer;
  final int charEdits;
  final int referenceCharCount;
  final int wordEdits;
  final int referenceWordCount;

  Map<String, Object?> toJson() => {
        'cer': double.parse(cer.toStringAsFixed(6)),
        'wer': double.parse(wer.toStringAsFixed(6)),
        'char_edits': charEdits,
        'reference_chars': referenceCharCount,
        'word_edits': wordEdits,
        'reference_words': referenceWordCount,
      };
}

final class CerWerEvaluator {
  const CerWerEvaluator._();

  static CerWerMetrics evaluate({
    required String referenceText,
    required String hypothesisText,
    bool collapseWhitespace = true,
  }) {
    final refNorm =
        _normalize(referenceText, collapseWhitespace: collapseWhitespace);
    final hypNorm =
        _normalize(hypothesisText, collapseWhitespace: collapseWhitespace);

    final refChars = refNorm.runes.toList(growable: false);
    final hypChars = hypNorm.runes.toList(growable: false);
    final charEdits = _levenshtein(refChars, hypChars);
    final cer = refChars.isEmpty
        ? (hypChars.isEmpty ? 0.0 : 1.0)
        : charEdits / refChars.length;

    final refWords = refNorm.isEmpty ? const <String>[] : refNorm.split(' ');
    final hypWords = hypNorm.isEmpty ? const <String>[] : hypNorm.split(' ');
    final wordEdits = _levenshtein(refWords, hypWords);
    final wer = refWords.isEmpty
        ? (hypWords.isEmpty ? 0.0 : 1.0)
        : wordEdits / refWords.length;

    return CerWerMetrics(
      cer: cer,
      wer: wer,
      charEdits: charEdits,
      referenceCharCount: refChars.length,
      wordEdits: wordEdits,
      referenceWordCount: refWords.length,
    );
  }

  static String _normalize(String raw, {required bool collapseWhitespace}) {
    final trimmed = raw.trim();
    if (!collapseWhitespace) return trimmed;
    return trimmed.replaceAll(RegExp(r'\s+'), ' ');
  }

  static int _levenshtein<T>(List<T> a, List<T> b) {
    if (a.isEmpty) return b.length;
    if (b.isEmpty) return a.length;
    var prev = List<int>.generate(b.length + 1, (j) => j);
    var curr = List<int>.filled(b.length + 1, 0);

    for (var i = 1; i <= a.length; i++) {
      curr[0] = i;
      for (var j = 1; j <= b.length; j++) {
        final cost = a[i - 1] == b[j - 1] ? 0 : 1;
        final del = prev[j] + 1;
        final ins = curr[j - 1] + 1;
        final sub = prev[j - 1] + cost;
        curr[j] = del < ins ? (del < sub ? del : sub) : (ins < sub ? ins : sub);
      }
      final tmp = prev;
      prev = curr;
      curr = tmp;
    }
    return prev[b.length];
  }
}

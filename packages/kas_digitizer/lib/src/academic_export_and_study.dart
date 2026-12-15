import 'canonical_ir_v22.dart';

/// Pure-Dart Stage 3A/3B export configuration & 100% Provenance Coverage Validator (`R4 / ADR-016`).
final class ProvenanceCheckReport {
  const ProvenanceCheckReport({
    required this.totalItems,
    required this.groundedItems,
    required this.ungroundedItems,
    required this.coverage,
  });

  final int totalItems;
  final int groundedItems;
  final int ungroundedItems;
  final double coverage;

  bool get isFullyGrounded => ungroundedItems == 0 && coverage == 1.0;

  Map<String, Object?> toJson() => {
        'total_items': totalItems,
        'grounded_items': groundedItems,
        'ungrounded_items': ungroundedItems,
        'coverage': double.parse(coverage.toStringAsFixed(6)),
        'fully_grounded': isFullyGrounded,
      };
}

final class ProvenanceCoverageValidator {
  const ProvenanceCoverageValidator._();

  /// Verifies that every generated Stage 3B item's `source_block_ids` exists in [sourceIr].
  static ProvenanceCheckReport validate({
    required CanonicalIrV22 sourceIr,
    required List<List<String>> itemSourceBlockIds,
  }) {
    final validIds = sourceIr.allBlocks.map((b) => b.blockId).toSet();
    var grounded = 0;
    for (final ids in itemSourceBlockIds) {
      if (ids.isNotEmpty && ids.every(validIds.contains)) {
        grounded++;
      }
    }
    final total = itemSourceBlockIds.length;
    final cov = total == 0 ? 1.0 : grounded / total;
    return ProvenanceCheckReport(
      totalItems: total,
      groundedItems: grounded,
      ungroundedItems: total - grounded,
      coverage: cov,
    );
  }
}

/// Hybrid FSRS algorithm versions managed independently from `schema_rev` (`ADR-008`).
enum FsrsSchedulerVersion {
  /// Preserves 100% replay compatibility for flashcards migrated from KAS v3.0.
  fsrsKasLegacyV1('fsrs_kas_legacy_v1'),

  /// Official upstream FSRS-4.5 scheduler for newly created cards.
  fsrs45Upstream('fsrs_4_5_upstream');

  const FsrsSchedulerVersion(this.wireId);
  final String wireId;

  static FsrsSchedulerVersion fromWireId(String raw) => values.firstWhere(
        (v) => v.wireId == raw,
        orElse: () => FsrsSchedulerVersion.fsrsKasLegacyV1,
      );
}

enum FsrsRating { again, hard, good, easy }

final class FsrsCardState {
  const FsrsCardState({
    required this.cardId,
    required this.schedulerVersion,
    required this.stability,
    required this.difficulty,
    required this.reps,
    required this.lapses,
    this.dueAtUtc,
  });

  final String cardId;
  final FsrsSchedulerVersion schedulerVersion;
  final double stability;
  final double difficulty;
  final int reps;
  final int lapses;
  final DateTime? dueAtUtc;
}

abstract interface class FsrsScheduler {
  FsrsSchedulerVersion get version;

  FsrsCardState scheduleReview({
    required FsrsCardState current,
    required FsrsRating rating,
    required DateTime reviewedAtUtc,
  });
}

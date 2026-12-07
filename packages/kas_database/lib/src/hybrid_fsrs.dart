import 'dart:math' as math;

import 'package:kas_domain/kas_domain.dart';

/// Full flashcard scheduling record used by both Hybrid FSRS schedulers (`ADR-008`).
final class FsrsScheduleInput {
  const FsrsScheduleInput({
    required this.schedulerVersion,
    required this.state,
    required this.stability,
    required this.difficulty,
    required this.reps,
    required this.lapses,
    this.lastReviewAtUtc,
  });

  final FsrsSchedulerVersion schedulerVersion;
  final String state; // 'new' | 'learning' | 'review' | 'relearning'
  final double stability;
  final double difficulty;
  final int reps;
  final int lapses;
  final DateTime? lastReviewAtUtc;
}

final class FsrsScheduleOutput {
  const FsrsScheduleOutput({
    required this.schedulerVersion,
    required this.stability,
    required this.difficulty,
    required this.elapsedDays,
    required this.scheduledDays,
    required this.reps,
    required this.lapses,
    required this.state,
    required this.dueAtUtc,
    required this.lastReviewAtUtc,
  });

  final FsrsSchedulerVersion schedulerVersion;
  final double stability;
  final double difficulty;
  final double elapsedDays;
  final double scheduledDays;
  final int reps;
  final int lapses;
  final String state;
  final DateTime dueAtUtc;
  final DateTime lastReviewAtUtc;

  String get dueAtIso => formatUtcIsoSeconds(dueAtUtc);
  String get lastReviewAtIso => formatUtcIsoSeconds(lastReviewAtUtc);

  static String formatUtcIsoSeconds(DateTime dt) {
    final u = dt.toUtc();
    final sec =
        DateTime.utc(u.year, u.month, u.day, u.hour, u.minute, u.second);
    return '${sec.toIso8601String().split('.').first}Z';
  }
}

/// Hybrid FSRS Dispatcher (`ADR-008`, Owner Decision #6):
/// - `fsrs_kas_legacy_v1`: 100% mathematical parity with KAS v3.0 (`ops/spaced_repetition.py:29-168`)
/// - `fsrs_4_5_upstream`: Official Open Spaced Repetition FSRS-4.5 (including same-day `w[17..18]`)
///
/// Managed independently from SQLite `schema_rev`.
final class HybridFsrsEngine {
  const HybridFsrsEngine._();

  /// Standard 19 FSRS-4.5 weights (Open Spaced Repetition).
  static const List<double> weights = [
    0.4072,
    1.1829,
    3.1262,
    15.4722,
    7.2102,
    0.5316,
    1.0651,
    0.0234,
    1.616,
    0.1544,
    1.0824,
    1.9813,
    0.0953,
    0.2975,
    2.2042,
    0.2407,
    2.9466,
    0.5034,
    0.6567,
  ];

  static const double targetRetention = 0.90;
  static const double fsrsFactor = 19.0 / 81.0;
  static const double fsrsDecay = -0.5;

  static double retrievability(double elapsedDays, double stability) {
    if (stability <= 0.0) return 0.0;
    final t = elapsedDays < 0.0 ? 0.0 : elapsedDays;
    return math.pow(1.0 + fsrsFactor * t / stability, fsrsDecay).toDouble();
  }

  /// Dispatches to the exact scheduler version stored on the card (independent of `schema_rev`).
  static FsrsScheduleOutput schedule({
    required FsrsScheduleInput card,
    required int rating,
    required DateTime nowUtc,
  }) {
    if (rating < 1 || rating > 4) {
      throw ArgumentError.value(
          rating, 'rating', 'FSRS rating must be in 1..4');
    }
    return switch (card.schedulerVersion) {
      FsrsSchedulerVersion.fsrsKasLegacyV1 =>
        _scheduleLegacyV1(card, rating, nowUtc.toUtc()),
      FsrsSchedulerVersion.fsrs45Upstream =>
        _scheduleUpstream45(card, rating, nowUtc.toUtc()),
    };
  }

  /// Exact mathematical port of `ops/spaced_repetition.py:95-168` (`fsrs_kas_legacy_v1`).
  static FsrsScheduleOutput _scheduleLegacyV1(
    FsrsScheduleInput card,
    int r,
    DateTime curNow,
  ) {
    final s = card.stability;
    final d = card.difficulty == 0.0 ? 5.0 : card.difficulty;
    var lapses = card.lapses;
    final elapsed = card.lastReviewAtUtc == null
        ? 0.0
        : math.max(
            0.0,
            curNow.difference(card.lastReviewAtUtc!.toUtc()).inMicroseconds /
                Duration.microsecondsPerDay,
          );

    final w = weights;
    late double newS;
    late double newD;
    late String nextState;
    late double interval;

    if (card.state == 'new' || s <= 0.0) {
      newS = math.max(0.1, w[r - 1]);
      newD = _clamp(w[4] - math.exp(w[5] * (r - 1)) + 1.0, 1.0, 10.0);
      if (r == 1) {
        nextState = 'learning';
        interval = 0.01;
        lapses += 1;
      } else if (r == 2) {
        nextState = 'learning';
        interval = 0.5;
      } else if (r == 3) {
        nextState = 'review';
        interval = math.max(1.0, _roundPy(newS, 1));
      } else {
        nextState = 'review';
        interval = math.max(3.0, _nextIntervalLegacy(newS));
      }
    } else {
      final ret = retrievability(elapsed, s);
      final d0Easy = _clamp(w[4] - math.exp(w[5] * 3.0) + 1.0, 1.0, 10.0);
      final deltaD = -w[6] * (r - 3.0);
      final nextDRaw = d + deltaD * ((10.0 - d) / 9.0);
      newD = _clamp(w[7] * d0Easy + (1.0 - w[7]) * nextDRaw, 1.0, 10.0);

      if (r == 1) {
        newS = math.max(
          0.1,
          w[11] *
              math.pow(newD, -w[12]).toDouble() *
              (math.pow(s + 1.0, w[13]).toDouble() - 1.0) *
              math.exp(w[14] * (1.0 - ret)),
        );
        nextState = 'relearning';
        interval = 0.01;
        lapses += 1;
      } else {
        final hardPenalty = r == 2 ? w[15] : 1.0;
        final easyBonus = r == 4 ? w[16] : 1.0;
        final inc = math.exp(w[8]) *
            (11.0 - newD) *
            math.pow(s, -w[9]).toDouble() *
            (math.exp(w[10] * (1.0 - ret)) - 1.0) *
            hardPenalty *
            easyBonus;
        newS = math.max(0.1, s * (1.0 + inc));
        nextState = 'review';
        interval = _nextIntervalLegacy(newS);
        if (r == 2) {
          interval = math.max(1.0, _roundPy(interval * 0.8, 1));
        } else if (r == 4) {
          interval = math.max(2.0, _roundPy(interval * 1.25, 1));
        }
      }
    }

    final dueDt = curNow.add(Duration(
        microseconds: (interval * Duration.microsecondsPerDay).round()));
    return FsrsScheduleOutput(
      schedulerVersion: FsrsSchedulerVersion.fsrsKasLegacyV1,
      stability: _roundPy(newS, 4),
      difficulty: _roundPy(newD, 4),
      elapsedDays: _roundPy(elapsed, 3),
      scheduledDays: _roundPy(interval, 2),
      reps: card.reps + 1,
      lapses: lapses,
      state: nextState,
      dueAtUtc: dueDt,
      lastReviewAtUtc: curNow,
    );
  }

  /// Official upstream FSRS-4.5 specification (`fsrs_4_5_upstream`):
  /// - Uses `w[17..18]` for same-day reviews (`elapsed < 1.0` day)
  /// - No non-standard `0.8`/`1.25` post-multipliers on review intervals
  static FsrsScheduleOutput _scheduleUpstream45(
    FsrsScheduleInput card,
    int r,
    DateTime curNow,
  ) {
    final s = card.stability;
    final d = card.difficulty == 0.0 ? 5.0 : card.difficulty;
    var lapses = card.lapses;
    final elapsed = card.lastReviewAtUtc == null
        ? 0.0
        : math.max(
            0.0,
            curNow.difference(card.lastReviewAtUtc!.toUtc()).inMicroseconds /
                Duration.microsecondsPerDay,
          );

    final w = weights;
    late double newS;
    late double newD;
    late String nextState;
    late double interval;

    if (card.state == 'new' || s <= 0.0) {
      newS = math.max(0.1, w[r - 1]);
      newD = _clamp(w[4] - math.exp(w[5] * (r - 1)) + 1.0, 1.0, 10.0);
      if (r == 1) {
        nextState = 'learning';
        interval = 0.01;
        lapses += 1;
      } else if (r == 2) {
        nextState = 'learning';
        interval = 0.5;
      } else {
        nextState = 'review';
        interval = _nextIntervalUpstream(newS);
      }
    } else if (elapsed < 1.0) {
      // Upstream FSRS-4.5 short-term / same-day stability formula using w[17], w[18].
      newS = math.max(0.1, s * math.exp(w[17] * (r - 3.0 + w[18])));
      final d0Easy = _clamp(w[4] - math.exp(w[5] * 3.0) + 1.0, 1.0, 10.0);
      final deltaD = -w[6] * (r - 3.0);
      final nextDRaw = d + deltaD * ((10.0 - d) / 9.0);
      newD = _clamp(w[7] * d0Easy + (1.0 - w[7]) * nextDRaw, 1.0, 10.0);
      if (r == 1) {
        nextState = 'relearning';
        interval = 0.01;
        lapses += 1;
      } else {
        nextState = 'review';
        interval = _nextIntervalUpstream(newS);
      }
    } else {
      final ret = retrievability(elapsed, s);
      final d0Easy = _clamp(w[4] - math.exp(w[5] * 3.0) + 1.0, 1.0, 10.0);
      final deltaD = -w[6] * (r - 3.0);
      final nextDRaw = d + deltaD * ((10.0 - d) / 9.0);
      newD = _clamp(w[7] * d0Easy + (1.0 - w[7]) * nextDRaw, 1.0, 10.0);

      if (r == 1) {
        newS = math.max(
          0.1,
          w[11] *
              math.pow(newD, -w[12]).toDouble() *
              (math.pow(s + 1.0, w[13]).toDouble() - 1.0) *
              math.exp(w[14] * (1.0 - ret)),
        );
        nextState = 'relearning';
        interval = 0.01;
        lapses += 1;
      } else {
        final hardPenalty = r == 2 ? w[15] : 1.0;
        final easyBonus = r == 4 ? w[16] : 1.0;
        final inc = math.exp(w[8]) *
            (11.0 - newD) *
            math.pow(s, -w[9]).toDouble() *
            (math.exp(w[10] * (1.0 - ret)) - 1.0) *
            hardPenalty *
            easyBonus;
        newS = math.max(0.1, s * (1.0 + inc));
        nextState = 'review';
        interval = _nextIntervalUpstream(newS);
      }
    }

    final dueDt = curNow.add(Duration(
        microseconds: (interval * Duration.microsecondsPerDay).round()));
    return FsrsScheduleOutput(
      schedulerVersion: FsrsSchedulerVersion.fsrs45Upstream,
      stability: _roundPy(newS, 4),
      difficulty: _roundPy(newD, 4),
      elapsedDays: _roundPy(elapsed, 3),
      scheduledDays: _roundPy(interval, 2),
      reps: card.reps + 1,
      lapses: lapses,
      state: nextState,
      dueAtUtc: dueDt,
      lastReviewAtUtc: curNow,
    );
  }

  static double _nextIntervalLegacy(double stability) {
    final raw = (stability / fsrsFactor) *
        (math.pow(targetRetention, 1.0 / fsrsDecay).toDouble() - 1.0);
    return _clamp(_roundPy(raw, 2), 1.0, 3650.0);
  }

  static double _nextIntervalUpstream(double stability) {
    final raw = (stability / fsrsFactor) *
        (math.pow(targetRetention, 1.0 / fsrsDecay).toDouble() - 1.0);
    return _clamp(raw.roundToDouble(), 1.0, 3650.0);
  }

  static double _clamp(double v, double lo, double hi) =>
      v < lo ? lo : (v > hi ? hi : v);

  /// Rounds to [digits] decimal places matching Python's `round(x, digits)` (round half to even).
  static double _roundPy(double value, int digits) {
    final factor = math.pow(10, digits).toDouble();
    final scaled = value * factor;
    final floorVal = scaled.floorToDouble();
    final diff = scaled - floorVal;
    if ((diff - 0.5).abs() < 1e-12) {
      final evenFloor = floorVal.toInt().isEven ? floorVal : floorVal + 1.0;
      return evenFloor / factor;
    }
    return scaled.roundToDouble() / factor;
  }
}

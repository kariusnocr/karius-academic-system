import 'failure.dart';

/// Explicit success/failure return type for KAS domain and application use cases.
sealed class Result<T> {
  const Result();

  bool get isOk => this is Ok<T>;
  bool get isErr => this is Err<T>;

  T? get valueOrNull => switch (this) {
        Ok<T>(value: final v) => v,
        Err<T>() => null,
      };

  KasFailure? get failureOrNull => switch (this) {
        Ok<T>() => null,
        Err<T>(failure: final f) => f,
      };

  R fold<R>({
    required R Function(T value) onOk,
    required R Function(KasFailure failure) onErr,
  }) =>
      switch (this) {
        Ok<T>(value: final v) => onOk(v),
        Err<T>(failure: final f) => onErr(f),
      };
}

final class Ok<T> extends Result<T> {
  const Ok(this.value);
  final T value;
}

final class Err<T> extends Result<T> {
  const Err(this.failure);
  final KasFailure failure;
}

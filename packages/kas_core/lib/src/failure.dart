/// Sealed domain/application error hierarchy for KAS NEXT.
///
/// Replaces ad-hoc exception swallowing with explicit, structured failure codes.
sealed class KasFailure implements Exception {
  const KasFailure({
    required this.code,
    required this.message,
    this.cause,
  });

  final String code;
  final String message;
  final Object? cause;

  @override
  String toString() => 'KasFailure($code): $message';
}

final class KasValidationFailure extends KasFailure {
  const KasValidationFailure(
    String message, {
    super.code = 'VALIDATION_ERROR',
    super.cause,
  }) : super(message: message);
}

final class KasNotFoundFailure extends KasFailure {
  const KasNotFoundFailure(
    String message, {
    super.code = 'NOT_FOUND',
    super.cause,
  }) : super(message: message);
}

final class KasPermissionFailure extends KasFailure {
  const KasPermissionFailure(
    String message, {
    super.code = 'PERMISSION_DENIED',
    super.cause,
  }) : super(message: message);
}

final class KasStorageFailure extends KasFailure {
  const KasStorageFailure(
    String message, {
    super.code = 'STORAGE_ERROR',
    super.cause,
  }) : super(message: message);
}

final class KasNativeFailure extends KasFailure {
  const KasNativeFailure(
    String message, {
    super.code = 'NATIVE_ERROR',
    super.cause,
  }) : super(message: message);
}

final class KasCancelledFailure extends KasFailure {
  const KasCancelledFailure([String message = 'Operation cancelled'])
      : super(code: 'CANCELLED', message: message);
}

final class KasUnexpectedFailure extends KasFailure {
  const KasUnexpectedFailure(
    String message, {
    super.code = 'UNEXPECTED_ERROR',
    super.cause,
  }) : super(message: message);
}

/// Application lock state enforced centrally by `go_router` redirect guard (`ADR-007`).
final class AppLockState {
  const AppLockState({
    required this.isEnabled,
    required this.isLocked,
    this.pendingRedirectLocation,
  });

  const AppLockState.unlocked({bool isEnabled = false})
      : this(isEnabled: isEnabled, isLocked: false);

  final bool isEnabled;
  final bool isLocked;
  final String? pendingRedirectLocation;

  AppLockState copyWith({
    bool? isEnabled,
    bool? isLocked,
    String? pendingRedirectLocation,
    bool clearPendingRedirect = false,
  }) =>
      AppLockState(
        isEnabled: isEnabled ?? this.isEnabled,
        isLocked: isLocked ?? this.isLocked,
        pendingRedirectLocation: clearPendingRedirect
            ? null
            : (pendingRedirectLocation ?? this.pendingRedirectLocation),
      );
}

"""Backward-compatible facade re-exporting `karius_academic_system.core.drive`."""

from __future__ import annotations

from karius_academic_system.core.drive import (
    ANDROID_OAUTH_REDIRECT_URI,
    DRIVE_SCOPES,
    GOOGLE_AUTH_URI_DEFAULT,
    GOOGLE_TOKEN_URI_DEFAULT,
    DriveMutationsMixin,
    DriveSyncDeltaMixin,
    GoogleDriveAPIClient,
    GoogleDriveBaseClient,
    auth_login,
    auth_logout,
    auth_status,
    build_android_custom_scheme_auth_session,
    build_pkce_pair,
    exchange_oauth_code_for_token,
    inspect_oauth_credentials,
    is_google_api_installed,
)

__all__ = [
    "ANDROID_OAUTH_REDIRECT_URI",
    "DRIVE_SCOPES",
    "DriveMutationsMixin",
    "DriveSyncDeltaMixin",
    "GOOGLE_AUTH_URI_DEFAULT",
    "GOOGLE_TOKEN_URI_DEFAULT",
    "GoogleDriveAPIClient",
    "GoogleDriveBaseClient",
    "auth_login",
    "auth_logout",
    "auth_status",
    "build_android_custom_scheme_auth_session",
    "build_pkce_pair",
    "exchange_oauth_code_for_token",
    "inspect_oauth_credentials",
    "is_google_api_installed",
]

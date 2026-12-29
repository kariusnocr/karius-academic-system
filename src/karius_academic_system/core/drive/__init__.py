"""Google Drive API v3 modular package (`core/drive/`)."""

from karius_academic_system.core.drive.client import (
    ANDROID_OAUTH_REDIRECT_URI,
    DRIVE_SCOPES,
    GOOGLE_AUTH_URI_DEFAULT,
    GOOGLE_TOKEN_URI_DEFAULT,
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
from karius_academic_system.core.drive.mutations import DriveMutationsMixin
from karius_academic_system.core.drive.sync_delta import DriveSyncDeltaMixin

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

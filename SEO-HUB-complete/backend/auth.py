"""
backend/auth.py

Single OAuth login covering Search Console and GA4.

Scopes are baked into the token when it is minted and cannot be widened
afterwards. If you previously logged in with only the Search Console scope,
delete token.json and sign in again, otherwise every GA4 call fails with an
insufficient-scope error that looks like a permissions problem but is not.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

SCOPES = [
    "https://www.googleapis.com/auth/webmasters.readonly",
    "https://www.googleapis.com/auth/analytics.readonly",
]

TOKEN_FILE = Path(os.environ.get("GOOGLE_TOKEN_FILE", "token.json"))
CLIENT_SECRET_FILE = Path(
    os.environ.get("GOOGLE_CLIENT_SECRET_FILE", "client_secret.json"))


def _scopes_match(creds) -> bool:
    granted = set(getattr(creds, "scopes", None) or [])
    return set(SCOPES).issubset(granted) if granted else False


def load_credentials():
    """
    Return usable credentials, or None. Refreshes silently when possible.
    Returns None (rather than raising) when the stored token is missing, expired
    beyond refresh, or was minted without the scopes we now need.
    """
    if not TOKEN_FILE.exists():
        return None

    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials

    try:
        creds = Credentials.from_authorized_user_file(str(TOKEN_FILE), SCOPES)
    except (ValueError, json.JSONDecodeError, OSError):
        return None

    if creds and creds.expired and creds.refresh_token:
        try:
            creds.refresh(Request())
            TOKEN_FILE.write_text(creds.to_json(), encoding="utf-8")
        except Exception:  # noqa: BLE001
            return None

    if not creds or not creds.valid:
        return None
    if not _scopes_match(creds):
        return None
    return creds


def login_google(port: int = 0):
    """
    Opens a browser for consent and writes token.json. Raises with a readable
    message when the client secret is missing.
    """
    from google_auth_oauthlib.flow import InstalledAppFlow

    if not CLIENT_SECRET_FILE.exists():
        raise FileNotFoundError(
            f"OAuth client not found at {CLIENT_SECRET_FILE.resolve()}. Download it from "
            "Google Cloud Console under APIs & Services > Credentials > OAuth client ID "
            "(Desktop app), then set GOOGLE_CLIENT_SECRET_FILE in .env to its path.")

    flow = InstalledAppFlow.from_client_secrets_file(str(CLIENT_SECRET_FILE), SCOPES)
    creds = flow.run_local_server(port=port, prompt="consent")
    TOKEN_FILE.write_text(creds.to_json(), encoding="utf-8")
    return creds


def sign_out() -> bool:
    if TOKEN_FILE.exists():
        try:
            TOKEN_FILE.unlink()
            return True
        except OSError:
            return False
    return False


def status() -> dict:
    """For the sidebar: what state is auth actually in?"""
    if not TOKEN_FILE.exists():
        return {"signed_in": False, "reason": "No token.json yet."}

    from google.oauth2.credentials import Credentials
    try:
        creds = Credentials.from_authorized_user_file(str(TOKEN_FILE))
    except Exception:  # noqa: BLE001
        return {"signed_in": False, "reason": "token.json is unreadable. Delete it and sign in again."}

    if not _scopes_match(creds):
        return {"signed_in": False,
                "reason": "Token was minted without the Analytics scope. Delete token.json "
                          "and sign in again to enable GA4."}
    if creds.expired and not creds.refresh_token:
        return {"signed_in": False, "reason": "Token expired with no refresh token. Sign in again."}
    return {"signed_in": True, "reason": "", "scopes": list(getattr(creds, "scopes", []) or [])}

"""Fixed local session: there is no login, only a constant CSRF token."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from fastapi import Request
from gateway.auth_crypto import session_token_hash

from gateway import main as m


def open_session() -> dict[str, str]:
    return {
        "token_hash": session_token_hash("cockpit-login-disabled"),
        "csrf_token": m._LOCAL_CSRF,
        "expires_at": (datetime.now(UTC) + timedelta(days=3650)).isoformat(),
    }


def session_from_request(request: Request) -> dict[str, str]:
    return m.open_session()

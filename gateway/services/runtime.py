"""Local runtime bootstrap and CSRF protection without user authentication."""
from __future__ import annotations

import secrets

from gateway import main as m


_fallback_csrf_token = secrets.token_urlsafe(32)


def csrf_token() -> str:
    """Return a stable local token used only to reject cross-site mutations."""
    path = m.DATA_DIR / "secrets" / "csrf_token"
    try:
        token = path.read_text(encoding="utf-8").strip()
        if token:
            return token
    except OSError:
        pass

    token = secrets.token_urlsafe(32)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
    except OSError:
        return _fallback_csrf_token

    try:
        with path.open("x", encoding="utf-8") as handle:
            handle.write(token + "\n")
        return token
    except FileExistsError:
        try:
            existing = path.read_text(encoding="utf-8").strip()
        except OSError:
            return _fallback_csrf_token
        if existing:
            return existing
        try:
            path.write_text(token + "\n", encoding="utf-8")
        except OSError:
            return _fallback_csrf_token
        return token
    except OSError:
        return _fallback_csrf_token

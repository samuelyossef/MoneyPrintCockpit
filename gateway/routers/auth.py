"""Local session route: hands the browser the CSRF token for write requests."""
from __future__ import annotations

from typing import Any
from fastapi import APIRouter

from gateway import main as m

router = APIRouter()


@router.get("/api/auth/session")
def auth_session() -> dict[str, Any]:
    session = m.open_session()
    return {"csrf_token": session["csrf_token"], "expires_at": session["expires_at"]}

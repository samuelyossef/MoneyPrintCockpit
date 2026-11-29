"""Local runtime bootstrap route."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter

from gateway import main as m


router = APIRouter()


@router.get("/api/runtime/bootstrap")
def runtime_bootstrap() -> dict[str, Any]:
    return {
        "mode": "local",
        "name": "Cockpit local",
        "csrf_token": m.csrf_token(),
    }

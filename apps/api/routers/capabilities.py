"""GET /api/capabilities — live profile, chosen policy, improve queue."""

from __future__ import annotations

from fastapi import APIRouter, Query

from apps.api.services.capabilities.runtime import refresh_capabilities, snapshot_for_api

router = APIRouter(prefix="/api", tags=["capabilities"])


@router.get("/capabilities")
def capabilities(refresh: bool = Query(False, description="Force rediscovery")):
    if refresh:
        refresh_capabilities()
    return snapshot_for_api()

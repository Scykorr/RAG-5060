"""GET /api/capabilities — live profile, chosen policy, improve queue."""

from __future__ import annotations

from fastapi import APIRouter, Query

from apps.api.services.capabilities.runtime import refresh_capabilities, snapshot_for_api

router = APIRouter(prefix="/api", tags=["capabilities"])


@router.get("/capabilities")
def capabilities(
    refresh: bool = Query(False, description="Force rediscovery"),
    probe: bool = Query(False, description="Force LLM/embedder capability probes"),
):
    if refresh or probe:
        refresh_capabilities(force_probe=bool(probe))
    return snapshot_for_api()

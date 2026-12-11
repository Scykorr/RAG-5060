"""POST /api/reprocess — idempotent background catch-up (L1b Step 3)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query

from apps.api.auth import AuthUser, get_current_user
from apps.api.services.reprocess import get_reprocess_state, start_reprocess

router = APIRouter(prefix="/api", tags=["reprocess"])


@router.get("/reprocess")
def reprocess_status(user: Annotated[AuthUser, Depends(get_current_user)]):
    _ = user
    return get_reprocess_state()


@router.post("/reprocess")
def reprocess(
    user: Annotated[AuthUser, Depends(get_current_user)],
    scope: str = Query(..., description="embeddings|normalize|analysis|rechunk"),
    where: str = Query("all", description="all|pending|stub|prefix:<name>"),
):
    result = start_reprocess(scope=scope, where=where, tenant_id=user.tenant_id)
    if not result.get("ok"):
        raise HTTPException(status_code=409 if result.get("error") == "already_running" else 400, detail=result)
    return result

"""Discover resources from fast_aggregation — only FASTAGG_URL/OLLAMA_HOST is required."""

from __future__ import annotations

import hashlib
import json
import time
from typing import Any

import httpx
import structlog

from apps.api.settings import get_settings

log = structlog.get_logger()


def fastagg_base_url() -> str:
    settings = get_settings()
    # Prefer explicit FASTAGG_URL; fall back to OLLAMA_HOST (legacy wiring).
    base = (getattr(settings, "fastagg_url", None) or settings.ollama_host or "").rstrip("/")
    return base


def _get_json(client: httpx.Client, url: str) -> tuple[int | None, Any]:
    try:
        r = client.get(url)
        if r.status_code >= 500:
            return r.status_code, None
        try:
            return r.status_code, r.json()
        except Exception:  # noqa: BLE001
            return r.status_code, None
    except Exception as exc:  # noqa: BLE001
        return None, {"error": type(exc).__name__, "detail": str(exc)[:200]}


def discover_fastagg(*, timeout: float = 5.0) -> dict[str, Any]:
    """Read live fastagg profile. Missing fields → probe/empty, never hard fail."""

    base = fastagg_base_url()
    out: dict[str, Any] = {
        "base_url": base,
        "ok": False,
        "reachable": False,
        "fetched_at": time.time(),
        "health": None,
        "roles": {},
        "queue": None,
        "ports": None,
        "version": None,
        "models": [],
        "errors": [],
    }
    if not base:
        out["errors"].append("FASTAGG_URL/OLLAMA_HOST empty")
        return out

    with httpx.Client(timeout=timeout) as client:
        # Canonical: /api/health (also /fastagg/health alias)
        code, health = _get_json(client, f"{base}/api/health")
        if not isinstance(health, dict) or code != 200:
            code2, health2 = _get_json(client, f"{base}/fastagg/health")
            if isinstance(health2, dict) and code2 == 200:
                health = health2
                code = code2
            else:
                out["errors"].append(f"health unavailable code={code}")
                # Still try tags for reachability
                tcode, tags = _get_json(client, f"{base}/api/tags")
                out["reachable"] = tcode is not None and tcode < 500
                if isinstance(tags, dict):
                    out["models"] = [m.get("name") for m in (tags.get("models") or []) if isinstance(m, dict)]
                return out

        out["reachable"] = True
        out["ok"] = bool(health.get("ok", True))
        out["health"] = health
        out["roles"] = health.get("roles") or {}
        out["queue"] = health.get("queue")
        out["ports"] = health.get("ports")
        out["version"] = health.get("fastagg_version") or health.get("version")

        tcode, tags = _get_json(client, f"{base}/api/tags")
        if isinstance(tags, dict):
            out["models"] = [m.get("name") for m in (tags.get("models") or []) if isinstance(m, dict)]

        # Optional enrichment: OpenAI-style models list
        _, v1 = _get_json(client, f"{base}/v1/models")
        if isinstance(v1, dict):
            out["v1_models"] = v1.get("data") or v1.get("models") or []

    return out


def resource_profile_from_discovery(disc: dict[str, Any]) -> dict[str, Any]:
    """Normalize discovery into a resource profile for the policy engine (no model-name branching)."""

    from apps.api.services.capabilities.roles import extract_roles, failed_roles

    roles_norm = extract_roles(disc.get("roles") if isinstance(disc.get("roles"), dict) else {})
    llm = roles_norm["llm"]
    emb = roles_norm["embedding"]
    rer = roles_norm["reranker"]
    queue = disc.get("queue") if isinstance(disc.get("queue"), dict) else {}
    failed = failed_roles(roles_norm)

    llm_available = bool(llm.get("available"))
    emb_available = bool(emb.get("available"))
    rer_available = bool(rer.get("available"))

    effective_ctx = llm.get("effective_ctx")
    if isinstance(effective_ctx, (int, float)) and effective_ctx > 0:
        ctx = int(effective_ctx)
    else:
        ctx = None

    emb_dim = emb.get("dim")
    if not isinstance(emb_dim, int) or emb_dim <= 0:
        emb_dim = None

    waiting = int(queue.get("waiting") or 0)
    active = int(queue.get("active") or 0)
    limit = int(queue.get("limit") or 1)
    max_waiting = int(queue.get("max_waiting") or 8)
    free_slots = max(0, limit - active) + max(0, max_waiting - waiting)

    nodes = disc.get("nodes")
    node_count = 1
    total_vram_gb = disc.get("total_vram_gb")
    if isinstance(nodes, list) and nodes:
        node_count = len(nodes)
        if total_vram_gb is None:
            total_vram_gb = sum(float(n.get("vram_gb") or 0) for n in nodes if isinstance(n, dict))

    return {
        "reachable": bool(disc.get("reachable")),
        "ok": bool(disc.get("ok")) and not failed,
        "llm_available": llm_available,
        "embedding_available": emb_available,
        "reranker_available": rer_available,
        "effective_ctx": ctx,
        "embedding_dim": emb_dim,
        "embedding_status": emb.get("state") or emb.get("status"),
        "embedding_detail": emb.get("detail") or emb.get("error"),
        "llm_model_ref": llm.get("model"),
        "embedding_model_ref": emb.get("model"),
        "reranker_model_ref": rer.get("model"),
        "llm_state": llm.get("state"),
        "embedding_state": emb.get("state"),
        "reranker_state": rer.get("state"),
        "llm_node": llm.get("node"),
        "embedding_node": emb.get("node"),
        "reranker_node": rer.get("node"),
        "embedding_max_input_tokens": emb.get("max_input_tokens"),
        "embedding_max_batch": emb.get("max_batch"),
        "role_errors": failed,
        "halt_on_role_failure": bool(failed),
        "queue_active": active,
        "queue_waiting": waiting,
        "queue_limit": limit,
        "queue_free_slots": free_slots,
        "node_count": int(node_count),
        "total_vram_gb": float(total_vram_gb) if total_vram_gb is not None else None,
        "fastagg_version": disc.get("version"),
        "models_listed": disc.get("models") or [],
        "raw_roles": {
            "llm": llm.get("raw"),
            "embedding": emb.get("raw"),
            "reranker": rer.get("raw"),
        },
    }


def fingerprint_resources(profile: dict[str, Any]) -> str:
    """Stable fingerprint of capability-relevant fields (triggers reprocess when changed)."""

    keys = (
        "llm_available",
        "embedding_available",
        "reranker_available",
        "effective_ctx",
        "embedding_dim",
        "llm_model_ref",
        "embedding_model_ref",
        "reranker_model_ref",
        "node_count",
        "total_vram_gb",
        "fastagg_version",
    )
    payload = {k: profile.get(k) for k in keys}
    blob = json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:24]

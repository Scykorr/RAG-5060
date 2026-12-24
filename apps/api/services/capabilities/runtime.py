"""Cached capability snapshot + periodic refresh / change reaction hooks."""

from __future__ import annotations

import json
import threading
import time
from typing import Any

import structlog

from apps.api.services.capabilities.discover import (
    discover_fastagg,
    fingerprint_resources,
    resource_profile_from_discovery,
)
from apps.api.services.capabilities.policy import choose_policy

log = structlog.get_logger()

_LOCK = threading.RLock()
_SNAPSHOT: dict[str, Any] | None = None
_WATCHER_STARTED = False
_IMPROVE_QUEUE: list[dict[str, Any]] = []
_MIN_CTX_SYNCED = False


def rag_min_ctx() -> int:
    """Context floor requested from fastagg. Never below 8192; default 16384."""

    try:
        from apps.api.settings import get_settings

        raw = int(getattr(get_settings(), "rag_min_ctx", 16384) or 16384)
    except Exception:  # noqa: BLE001
        raw = 16384
    return max(8192, raw)


def sync_fastagg_min_ctx(*, force: bool = False) -> dict[str, Any]:
    """POST /fastagg/requirements so the aggregator does not drop the window to 4096."""

    global _MIN_CTX_SYNCED
    if _MIN_CTX_SYNCED and not force:
        return {"ok": True, "skipped": True}
    min_ctx = rag_min_ctx()
    try:
        import httpx

        from apps.api.services.capabilities.discover import fastagg_base_url

        base = (fastagg_base_url() or "").rstrip("/")
        if not base:
            return {"ok": False, "error": "no_fastagg_url", "min_ctx": min_ctx}
        with httpx.Client(timeout=8.0) as client:
            resp = client.post(
                f"{base}/fastagg/requirements",
                json={"min_ctx": min_ctx, "source": "rag5060"},
            )
        ok = 200 <= int(resp.status_code) < 300
        if ok:
            _MIN_CTX_SYNCED = True
        log.info("fastagg_min_ctx_sync", min_ctx=min_ctx, status=resp.status_code, ok=ok)
        return {"ok": ok, "min_ctx": min_ctx, "status": resp.status_code}
    except Exception as exc:  # noqa: BLE001
        log.warning("fastagg_min_ctx_sync_failed", error=type(exc).__name__, min_ctx=min_ctx)
        return {"ok": False, "error": type(exc).__name__, "min_ctx": min_ctx}


def _empty_snapshot(reason: str) -> dict[str, Any]:
    profile = resource_profile_from_discovery({"reachable": False, "ok": False, "roles": {}, "errors": [reason]})
    decision = choose_policy(profile)
    return {
        "updated_at": time.time(),
        "fingerprint": fingerprint_resources(profile),
        "discovery": {"ok": False, "reachable": False, "errors": [reason]},
        "profile": profile,
        "policy": decision.to_dict(),
        "probe": {},
        "improve_queue": list(_IMPROVE_QUEUE),
    }


def refresh_capabilities(*, force_probe: bool = False) -> dict[str, Any]:
    """Refresh discovery + probes + policy."""

    global _SNAPSHOT
    sync_fastagg_min_ctx()
    disc = discover_fastagg()
    profile = resource_profile_from_discovery(disc)
    # Optional: accept injected nodes for tests / future cluster API
    if isinstance(disc.get("nodes"), list):
        profile["nodes"] = disc["nodes"]

    with _LOCK:
        prev = _SNAPSHOT
        prev_probe = (prev or {}).get("probe") or {}

    try:
        from apps.api.services.capabilities.probe import run_probes

        if force_probe:
            prev_probe = {}
        probe = run_probes(profile, previous=prev_probe)
    except Exception as exc:  # noqa: BLE001
        log.warning("capabilities_probe_failed", error=type(exc).__name__)
        probe = prev_probe or {}

    # Prefer probed effective_ctx / embedding availability for policy.
    llm_probe = probe.get("llm") or {}
    emb_probe = probe.get("embedding") or {}
    if isinstance(llm_probe.get("effective_ctx"), int) and llm_probe["effective_ctx"] > 0:
        profile["effective_ctx"] = llm_probe["effective_ctx"]
    if emb_probe:
        # Probe may demote availability (e.g. zero vectors / HTTP 503)
        if "available" in emb_probe:
            profile["embedding_available"] = bool(emb_probe.get("available"))
        if isinstance(emb_probe.get("dim"), int) and emb_probe["dim"] > 0:
            profile["embedding_dim"] = emb_probe["dim"]

    if profile.get("halt_on_role_failure"):
        log.error("capabilities_halt_role_failed", errors=profile.get("role_errors"))
        decision = choose_policy(profile)
        # Force safe degradation: do not auto-reprocess or claim hybrid while a role is failed.
        decision.degradation = list(decision.degradation or []) + ["role_failed_halt"]
        if "role_failed" not in (decision.reasons or []):
            decision.reasons = list(decision.reasons or []) + ["role_failed"]
    else:
        decision = choose_policy(profile)
    fp = fingerprint_resources(profile)

    with _LOCK:
        prev = _SNAPSHOT
        prev_fp = (prev or {}).get("fingerprint")
        snap = {
            "updated_at": time.time(),
            "fingerprint": fp,
            "discovery": {
                "ok": disc.get("ok"),
                "reachable": disc.get("reachable"),
                "base_url": disc.get("base_url"),
                "version": disc.get("version"),
                "queue": disc.get("queue"),
                "ports": disc.get("ports"),
                "models": disc.get("models"),
                "errors": disc.get("errors") or [],
                "roles": disc.get("roles"),
                "role_errors": profile.get("role_errors") or [],
            },
            "profile": profile,
            "policy": decision.to_dict(),
            "probe": probe,
            "improve_queue": list(_IMPROVE_QUEUE),
            "halt_on_role_failure": bool(profile.get("halt_on_role_failure")),
            "role_errors": profile.get("role_errors") or [],
            "changed": prev_fp is not None and prev_fp != fp,
            "previous_fingerprint": prev_fp,
        }
        if snap["changed"] and not profile.get("halt_on_role_failure"):
            _on_profile_changed(prev, snap)
        _SNAPSHOT = snap
        log.info(
            "capabilities_refreshed",
            fingerprint=fp,
            changed=snap["changed"],
            degradation=decision.degradation,
            embedding_mode=decision.embedding_mode,
            halt=bool(profile.get("halt_on_role_failure")),
            adapter=llm_probe.get("adapter_id"),
        )
        return dict(snap)


def _on_profile_changed(prev: dict[str, Any] | None, snap: dict[str, Any]) -> None:
    """Mark improvement work when resources get better; degrade gracefully when worse."""

    prev_p = (prev or {}).get("profile") or {}
    cur_p = snap.get("profile") or {}
    prev_emb = bool(prev_p.get("embedding_available"))
    cur_emb = bool(cur_p.get("embedding_available"))
    if cur_emb and not prev_emb:
        item = {
            "kind": "reprocess_embeddings",
            "reason": "embedding role became available",
            "enqueued_at": time.time(),
            "status": "queued",
        }
        _IMPROVE_QUEUE.append(item)
        snap["improve_queue"] = list(_IMPROVE_QUEUE)
        log.info("capabilities_improve_queued", kind=item["kind"])
        try:
            from apps.api.db import SessionLocal
            from apps.api.services.reprocess import (
                decide_embedding_recovery,
                inspect_active_embedding_index,
                start_reprocess,
            )

            db = SessionLocal()
            try:
                health = inspect_active_embedding_index(db)
            finally:
                db.close()
            if health.get("inspect_error"):
                # A failed inspect must not be treated as an empty index.
                action = "skip"
                item["inspect_error"] = health.get("inspect_error")
            else:
                action = decide_embedding_recovery(
                    collection_exists=bool(health.get("collection_exists")),
                    points=int(health.get("points") or 0),
                    collection_model=health.get("collection_model"),
                    collection_dim=health.get("collection_dim"),
                    current_model=health.get("current_model"),
                    current_dim=health.get("current_dim"),
                    pending_chunks=int(health.get("pending_chunks") or 0),
                )
            item["recovery_action"] = action
            item["active_collection"] = health.get("collection")
            if action == "skip":
                item["status"] = (
                    "skipped_inspect_error" if health.get("inspect_error") else "skipped_healthy_index"
                )
                log.info(
                    "embedding_recovery_skipped",
                    collection=health.get("collection"),
                    points=health.get("points"),
                )
            elif action == "pending":
                start_reprocess(scope="embeddings", where="pending")
                item["status"] = "started_pending"
            else:
                start_reprocess(scope="embeddings", where="all")
                item["status"] = "started"
        except Exception as exc:  # noqa: BLE001
            item["status"] = f"start_failed:{type(exc).__name__}"
            log.warning("auto_reprocess_failed", error=type(exc).__name__)
    if prev_emb and not cur_emb:
        log.info("capabilities_degraded", reason="embedding lost → lexical-only, keep existing index")
    prev_llm = prev_p.get("llm_model_ref")
    cur_llm = cur_p.get("llm_model_ref")
    if prev_llm and cur_llm and prev_llm != cur_llm:
        item = {
            "kind": "mark_analysis_improvable",
            "reason": f"llm model_ref changed {prev_llm!r} → {cur_llm!r}",
            "enqueued_at": time.time(),
            "status": "queued",
        }
        _IMPROVE_QUEUE.append(item)
        snap["improve_queue"] = list(_IMPROVE_QUEUE)


def get_capabilities_snapshot(*, refresh_if_stale_sec: float = 30.0) -> dict[str, Any]:
    with _LOCK:
        snap = _SNAPSHOT
        age = None if snap is None else (time.time() - float(snap.get("updated_at") or 0))
    if snap is None or (age is not None and age > refresh_if_stale_sec):
        try:
            return refresh_capabilities()
        except Exception as exc:  # noqa: BLE001
            log.warning("capabilities_refresh_failed", error=type(exc).__name__)
            return snap or _empty_snapshot(type(exc).__name__)
    return dict(snap)


def enqueue_improve(item: dict[str, Any]) -> None:
    with _LOCK:
        _IMPROVE_QUEUE.append(item)
        if _SNAPSHOT is not None:
            _SNAPSHOT["improve_queue"] = list(_IMPROVE_QUEUE)


def start_capabilities_watcher(*, interval_sec: float = 20.0) -> None:
    global _WATCHER_STARTED
    with _LOCK:
        if _WATCHER_STARTED:
            return
        _WATCHER_STARTED = True

    def _loop() -> None:
        while True:
            try:
                refresh_capabilities()
            except Exception as exc:  # noqa: BLE001
                log.warning("capabilities_watcher_error", error=type(exc).__name__)
            time.sleep(interval_sec)

    t = threading.Thread(target=_loop, name="capabilities-watcher", daemon=True)
    t.start()
    log.info("capabilities_watcher_started", interval_sec=interval_sec)


def _missing_roles(profile: dict[str, Any]) -> list[dict[str, str]]:
    missing: list[dict[str, str]] = []
    if not profile.get("embedding_available"):
        missing.append(
            {
                "role": "embedding",
                "effect": "lexical_only",
                "how": "Run scripts/models/bootstrap.py (or place a GGUF from configs/models.yaml into RAG_MODELS_DIR and POST /fastagg/roles).",
            }
        )
    if not profile.get("llm_available"):
        missing.append(
            {
                "role": "llm",
                "effect": "chat_unavailable",
                "how": "Start the LLM in the fastagg dashboard. Bootstrap does not switch the cluster by itself.",
            }
        )
    if not profile.get("reranker_available"):
        missing.append(
            {
                "role": "reranker",
                "effect": "heuristic_rerank",
                "how": "Optional: python scripts/models/bootstrap.py --roles reranker",
            }
        )
    return missing


def _index_freshness(profile: dict[str, Any]) -> dict[str, Any]:
    """Compare live embedding role dim/model vs active Qdrant collection — never delete."""

    out: dict[str, Any] = {
        "state": "unknown",
        "hint": None,
        "collection": None,
        "collection_dim": None,
        "role_dim": profile.get("embedding_dim"),
        "role_model": profile.get("embedding_model_ref"),
    }
    try:
        from apps.api.db import SessionLocal
        from apps.api.services.qdrant_active import active_collection

        db = SessionLocal()
        try:
            coll = active_collection(db)
        finally:
            db.close()
        out["collection"] = coll
        # Infer dim from collection name chunks_*_<dim> when present
        import re

        m = re.search(r"_(\d{3,4})$", coll or "")
        if m:
            out["collection_dim"] = int(m.group(1))
        role_dim = profile.get("embedding_dim")
        if role_dim and out["collection_dim"] and int(role_dim) != int(out["collection_dim"]):
            out["state"] = "stale"
            out["hint"] = (
                f"Индекс {coll} dim={out['collection_dim']}, роль embedding dim={role_dim}. "
                "Предложите POST /api/reprocess (embeddings) — коллекции не удаляем."
            )
        elif profile.get("embedding_available"):
            out["state"] = "fresh"
        elif not profile.get("embedding_available"):
            out["state"] = "lexical_only"
            out["hint"] = "Роль embedding недоступна — поиск лексический."
        else:
            out["state"] = "fresh"
    except Exception as exc:  # noqa: BLE001
        out["state"] = "unknown"
        out["hint"] = f"index check failed: {type(exc).__name__}"
    return out


def snapshot_for_api() -> dict[str, Any]:
    snap = get_capabilities_snapshot()
    policy = snap.get("policy") or {}
    profile = snap.get("profile") or {}
    index = _index_freshness(profile)
    degradation = list(policy.get("degradation") or [])
    if index.get("state") == "stale" and "index_stale_dim_mismatch" not in degradation:
        degradation.append("index_stale_dim_mismatch")
    return {
        "fingerprint": snap.get("fingerprint"),
        "updated_at": snap.get("updated_at"),
        "changed": snap.get("changed"),
        "aggregator": {
            "base_url": (snap.get("discovery") or {}).get("base_url"),
            "reachable": profile.get("reachable"),
            "ok": profile.get("ok"),
            "version": (snap.get("discovery") or {}).get("version"),
            "queue": (snap.get("discovery") or {}).get("queue"),
        },
        "roles": {
            "llm": {
                "available": profile.get("llm_available"),
                "state": profile.get("llm_state"),
                "node": profile.get("llm_node"),
                "effective_ctx": profile.get("effective_ctx"),
                "model_ref": profile.get("llm_model_ref"),
            },
            "embedding": {
                "available": profile.get("embedding_available"),
                "state": profile.get("embedding_state"),
                "node": profile.get("embedding_node"),
                "dim": profile.get("embedding_dim"),
                "status": profile.get("embedding_status"),
                "model_ref": profile.get("embedding_model_ref"),
                "detail": profile.get("embedding_detail"),
                "max_input_tokens": profile.get("embedding_max_input_tokens"),
                "max_batch": profile.get("embedding_max_batch"),
            },
            "reranker": {
                "available": profile.get("reranker_available"),
                "state": profile.get("reranker_state"),
                "node": profile.get("reranker_node"),
                "model_ref": profile.get("reranker_model_ref"),
            },
        },
        "index": index,
        "policy": policy,
        "reasons": policy.get("reasons") or [],
        "degradation": degradation,
        "missing": _missing_roles(profile),
        "halt_on_role_failure": bool(snap.get("halt_on_role_failure")),
        "role_errors": snap.get("role_errors") or [],
        "improve_queue": snap.get("improve_queue") or [],
        "probe": {
            "llm": (snap.get("probe") or {}).get("llm"),
            "embedding": (snap.get("probe") or {}).get("embedding"),
            "probed_at": (snap.get("probe") or {}).get("probed_at"),
        },
        "policy_version": policy.get("policy_version"),
    }


def dump_snapshot_json() -> str:
    return json.dumps(snapshot_for_api(), ensure_ascii=False, indent=2, default=str)

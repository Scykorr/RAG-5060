"""RAG5060 API — health, admin, models, documents, chat."""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import Any

import httpx
import structlog
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from apps.api.bootstrap import init_db
from apps.api.routers import admin, auth, capabilities, chat, documents, graph, models, quality, reprocess
from apps.api.settings import get_settings

log = structlog.get_logger()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    try:
        from apps.api.services.capabilities import refresh_capabilities, start_capabilities_watcher

        refresh_capabilities()
        settings = get_settings()
        start_capabilities_watcher(interval_sec=float(settings.capabilities_watch_sec or 20.0))
    except Exception as exc:  # noqa: BLE001
        log.warning("capabilities_boot_failed", error=type(exc).__name__)
    try:
        from apps.api.db import SessionLocal
        from apps.api.services.work_catalog import get_work_index

        db = SessionLocal()
        try:
            idx = get_work_index(db, force=True)
            log.info("work_catalog_boot", works=len(idx))
        finally:
            db.close()
    except Exception as exc:  # noqa: BLE001
        log.warning("work_catalog_boot_failed", error=type(exc).__name__)
    try:
        from apps.api.services.inbox_watcher import start_inbox_watcher

        start_inbox_watcher(interval_sec=15.0)
    except Exception as exc:  # noqa: BLE001
        log.warning("inbox_watcher_boot_failed", error=type(exc).__name__)
    log.info("api_start")
    yield
    try:
        from apps.api.services.inbox_watcher import stop_inbox_watcher

        stop_inbox_watcher()
    except Exception:  # noqa: BLE001
        pass
    log.info("api_stop")


app = FastAPI(title="RAG5060 API", version="0.2.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://127.0.0.1:18080",
        "http://localhost:18080",
        "http://127.0.0.1:28080",
        "http://localhost:28080",
        "http://127.0.0.1:8080",
        "http://localhost:8080",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router)
app.include_router(admin.router)
app.include_router(models.router)
app.include_router(quality.router)
app.include_router(documents.router)
app.include_router(chat.router)
app.include_router(graph.router)
app.include_router(capabilities.router)
app.include_router(reprocess.router)


def _active_collection_name() -> str:
    try:
        from apps.api.db import SessionLocal
        from apps.api.services.qdrant_active import active_collection

        db = SessionLocal()
        try:
            return active_collection(db)
        finally:
            db.close()
    except Exception:  # noqa: BLE001
        return get_settings().qdrant_collection


@app.get("/api/health")
def health():
    settings = get_settings()
    from apps.api.services.capabilities.discover import resolve_llm_backend_status

    backend = resolve_llm_backend_status(timeout=2.0)
    llm_status = {"available": None, "degraded": False}
    emb_status = {"available": None, "degraded": False, "mode": "unknown"}
    policy = {}
    degradation: list[str] = []
    try:
        from apps.api.services.capabilities.runtime import get_capabilities_snapshot

        snap = get_capabilities_snapshot(refresh_if_stale_sec=60.0)
        profile = snap.get("profile") or {}
        policy = snap.get("policy") or {}
        degradation = list(policy.get("degradation") or [])
        llm_ok = bool(profile.get("llm_available"))
        emb_ok = bool(profile.get("embedding_available"))
        llm_status = {
            "available": llm_ok,
            "degraded": not llm_ok,
            "effective_ctx": profile.get("effective_ctx"),
            "model_ref": profile.get("llm_model_ref"),
        }
        emb_status = {
            "available": emb_ok,
            "degraded": not emb_ok,
            "mode": "remote" if emb_ok else "lexical_only",
            "dim": profile.get("embedding_dim"),
            "model_ref": profile.get("embedding_model_ref"),
            "status": profile.get("embedding_status"),
        }
    except Exception as exc:  # noqa: BLE001
        degradation = [f"capabilities_error:{type(exc).__name__}"]

    for w in backend.get("warnings") or []:
        if w not in degradation:
            degradation.append(w)
    if backend.get("llm_backend") == "none" and "llm_unavailable" not in degradation:
        degradation.append("llm_unavailable")

    # Process is always ready; missing LLM → degraded + hint (search/extractive still work).
    # VRAM contention warning alone does not force degraded when fastagg serves LLM.
    overall = "ok"
    if backend.get("llm_backend") == "none" or "aggregator_unreachable" in degradation:
        overall = "degraded"

    ollama_active = bool(backend.get("ollama_profile_active"))
    fa_url = backend.get("fastagg_url") or getattr(settings, "fastagg_url", None)
    # ollama_host only when compose Ollama profile is up — never mirror fastagg port here.
    ollama_host_out = None
    if ollama_active:
        ollama_host_out = settings.ollama_host or "http://ollama:11434"
    emb_device = getattr(settings, "embedding_device", None) or (
        "aggregator" if emb_status.get("available") else "none"
    )
    version = (getattr(settings, "rag_version", None) or "").strip()
    if not version:
        try:
            from pathlib import Path

            for cand in (Path("/app/VERSION"), Path("VERSION")):
                if cand.is_file():
                    version = cand.read_text(encoding="utf-8").strip()
                    break
        except Exception:  # noqa: BLE001
            version = ""
    version = version or "0.0.0-dev"

    # Weak/default secrets (pre-v0.3.0 installs or hand-edited .env)
    security_warnings: list[str] = []
    weak_admin = {"admin", "password", "changeme", "rag", "rag-local-change-me"}
    weak_session = {
        "change-me-long-random",
        "changeme",
        "secret",
        "dev-session-secret-change-me-32chars",
    }
    weak_pg = {"rag", "password", "postgres", "rag-local-change-me"}
    if (settings.admin_password or "").strip().lower() in weak_admin:
        # Intentional zero-touch default (admin/admin). Soft hint — change via UI Profile.
        security_warnings.append(
            "ADMIN_PASSWORD is the default (admin) — change it in UI: Профиль → Сменить пароль"
        )
    if (settings.session_secret or "").strip().lower() in weak_session:
        security_warnings.append(
            "SESSION_SECRET uses a known default — rotate via config\\rag.env"
        )
    try:
        db_url = settings.database_url_sync or ""
        # postgresql+psycopg://user:pass@host/db
        if "://" in db_url and "@" in db_url:
            creds = db_url.split("://", 1)[1].split("@", 1)[0]
            if ":" in creds:
                pg_pass = creds.split(":", 1)[1]
                if (pg_pass or "").strip().lower() in weak_pg:
                    security_warnings.append(
                        "POSTGRES_PASSWORD uses a known default — rotate via config\\rag.env"
                    )
    except Exception:  # noqa: BLE001
        pass
    for w in security_warnings:
        if w not in degradation:
            degradation.append(f"security:{w.split(' — ', 1)[0]}")

    return {
        "status": overall,
        "ready": True,
        "version": version,
        "llm_backend": backend.get("llm_backend"),
        "llm_backend_reason": backend.get("reason"),
        "hints": backend.get("hints") or [],
        "warnings": list(backend.get("warnings") or []) + security_warnings,
        "security_warnings": security_warnings,
        "ollama_profile_active": ollama_active,
        "ollama_host": ollama_host_out,
        "fastagg_url": fa_url,
        "ollama_model": settings.ollama_model if ollama_active else None,
        "llm": llm_status,
        "embeddings": emb_status,
        "degradation": degradation,
        "policy": {
            "embedding_mode": policy.get("embedding_mode"),
            "vector_rrf_weight": policy.get("vector_rrf_weight"),
            "answer_strategy_default": policy.get("answer_strategy_default"),
            "context_budget_tokens": policy.get("context_budget_tokens"),
            "policy_version": policy.get("policy_version"),
        },
        "embedding_model_id": (emb_status.get("model_ref") or getattr(settings, "embedding_model", None) or "unset"),
        "embedding_device": emb_device,
        "qdrant_collection": _active_collection_name(),
        "embedding_dim": emb_status.get("dim") or settings.embedding_dim,
    }


async def _check_http(url: str) -> dict[str, Any]:
    try:
        async with httpx.AsyncClient(timeout=3.0) as client:
            r = await client.get(url)
            return {"ok": r.status_code < 500, "status_code": r.status_code}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": type(exc).__name__}


@app.get("/api/ready")
async def ready() -> JSONResponse:
    settings = get_settings()
    checks: dict[str, Any] = {}
    checks["qdrant"] = await _check_http(f"{settings.qdrant_url.rstrip('/')}/readyz")
    llm_base = (getattr(settings, "fastagg_url", None) or settings.ollama_host or "").rstrip("/")
    if llm_base:
        checks["llm_endpoint"] = await _check_http(f"{llm_base}/api/tags")
    else:
        checks["llm_endpoint"] = {"ok": False, "error": "no FASTAGG_URL/OLLAMA_HOST"}

    try:
        import psycopg

        dsn = settings.database_url_sync.replace("postgresql+psycopg://", "postgresql://")
        with psycopg.connect(dsn, connect_timeout=3) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT 1")
                cur.fetchone()
        checks["postgres"] = {"ok": True}
    except Exception as exc:  # noqa: BLE001
        checks["postgres"] = {"ok": False, "error": type(exc).__name__}

    try:
        import redis.asyncio as redis

        client = redis.from_url(settings.valkey_url, socket_connect_timeout=2)
        pong = await client.ping()
        await client.aclose()
        checks["valkey"] = {"ok": bool(pong)}
    except Exception as exc:  # noqa: BLE001
        checks["valkey"] = {"ok": False, "error": type(exc).__name__}

    from apps.api.services.capabilities.discover import resolve_llm_backend_status

    backend = resolve_llm_backend_status(timeout=2.0)
    required = ("postgres", "valkey", "qdrant")
    all_ok = all(bool(checks.get(k, {}).get("ok")) for k in required)
    payload = {
        "status": "ready" if all_ok else "degraded",
        "ready": all_ok,
        "llm_backend": backend.get("llm_backend"),
        "hints": backend.get("hints") or [],
        "checks": checks,
    }
    return JSONResponse(
        status_code=200 if all_ok else 503,
        content=payload,
    )

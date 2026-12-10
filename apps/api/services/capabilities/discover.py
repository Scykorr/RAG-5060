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

# Compose service DNS name — reachable only when --profile ollama is up.
_COMPOSE_OLLAMA_URL = "http://ollama:11434"

_HINT_NO_LLM = (
    "LLM недоступен: включите fast_aggregation (FASTAGG_URL) "
    "или запустите стек с --profile ollama / -WithOllama."
)
_HINT_VRAM = (
    "Внимание: одновременно доступны fastagg и контейнер Ollama — "
    "возможна конкуренция за VRAM. Приоритет у fastagg; Ollama не нужен."
)


def _rewrite_loopback_for_container(url: str) -> str:
    """Inside Docker, 127.0.0.1 is the container — map host aggregator to host.docker.internal."""
    u = (url or "").strip().rstrip("/")
    if not u:
        return u
    low = u.lower()
    if "127.0.0.1:11435" in low or "localhost:11435" in low:
        return u.replace("127.0.0.1", "host.docker.internal").replace("localhost", "host.docker.internal")
    return u


# In-memory rediscovery (never writes rag.env — zero-touch).
_RESOLVED_FASTAGG: str | None = None
_RESOLVED_AT: float = 0.0
_RESOLVE_TTL_SEC = 30.0


def _fastagg_candidates(configured: str) -> list[str]:
    """Same order as Find-FastaggUrl -ForDocker, plus configured URL variants."""
    fa = _rewrite_loopback_for_container(configured)
    ordered = [
        fa,
        "http://host.docker.internal:11435",
        "http://127.0.0.1:11435",
        "http://localhost:11435",
        "http://gateway.docker.internal:11435",
    ]
    out: list[str] = []
    seen: set[str] = set()
    for c in ordered:
        c = (c or "").strip().rstrip("/")
        if not c or c in seen:
            continue
        seen.add(c)
        out.append(c)
    return out


def _probe_fastagg_base(base: str, *, timeout: float = 0.5) -> bool:
    if not base:
        return False
    return (
        _http_ok(f"{base}/api/health", timeout=timeout)
        or _http_ok(f"{base}/fastagg/health", timeout=timeout)
        or _http_ok(f"{base}/api/tags", timeout=timeout)
    )


def rediscover_fastagg_url(*, force: bool = False) -> str:
    """
    Find a reachable fastagg URL without editing rag.env.
    Prefers configured FASTAGG_URL; on failure walks known candidates.
    """
    global _RESOLVED_FASTAGG, _RESOLVED_AT
    now = time.time()
    if (
        not force
        and _RESOLVED_FASTAGG
        and (now - _RESOLVED_AT) < _RESOLVE_TTL_SEC
        and _probe_fastagg_base(_RESOLVED_FASTAGG, timeout=0.35)
    ):
        return _RESOLVED_FASTAGG

    settings = get_settings()
    configured = (getattr(settings, "fastagg_url", None) or "").strip()
    for cand in _fastagg_candidates(configured):
        if _probe_fastagg_base(cand, timeout=0.5):
            if cand != _RESOLVED_FASTAGG:
                log.info(
                    "fastagg_rediscovered",
                    configured=configured or None,
                    resolved=cand,
                    rewritten=(cand != configured),
                )
            _RESOLVED_FASTAGG = cand
            _RESOLVED_AT = now
            return cand
    _RESOLVED_FASTAGG = _rewrite_loopback_for_container(configured) or ""
    _RESOLVED_AT = now
    return _RESOLVED_FASTAGG


def fastagg_base_url() -> str:
    """Best LLM/embed HTTP base: rediscovered FASTAGG, else OLLAMA_HOST, else compose ollama."""
    settings = get_settings()
    fa = rediscover_fastagg_url()
    oh = _rewrite_loopback_for_container(settings.ollama_host or "")
    for candidate in (fa, oh, _COMPOSE_OLLAMA_URL if not fa else ""):
        if not candidate:
            continue
        if _http_ok(f"{candidate}/api/tags", timeout=0.4) or _probe_fastagg_base(candidate, timeout=0.4):
            return candidate
    return fa or oh or ""


def _looks_like_fastagg_url(url: str) -> bool:
    u = (url or "").lower()
    return any(x in u for x in ("11435", "fastagg", "host.docker.internal"))


def _http_ok(url: str, *, timeout: float = 0.8) -> bool:
    try:
        with httpx.Client(timeout=timeout) as client:
            r = client.get(url)
            return r.status_code < 500
    except Exception:  # noqa: BLE001
        return False


def probe_compose_ollama(*, timeout: float = 0.8) -> bool:
    """True if the optional compose Ollama service answers on the Docker network."""
    return _http_ok(f"{_COMPOSE_OLLAMA_URL}/api/tags", timeout=timeout)


def probe_configured_llm_host(*, timeout: float = 0.8) -> dict[str, Any]:
    """Probe FASTAGG_URL / OLLAMA_HOST without starting anything."""
    base = fastagg_base_url()
    out: dict[str, Any] = {
        "base_url": base,
        "reachable": False,
        "is_fastagg_url": _looks_like_fastagg_url(base),
        "health_ok": False,
        "tags_ok": False,
    }
    if not base:
        return out
    try:
        with httpx.Client(timeout=timeout) as client:
            for path in ("/api/health", "/fastagg/health"):
                try:
                    r = client.get(f"{base}{path}")
                    if r.status_code == 200:
                        out["reachable"] = True
                        out["health_ok"] = True
                        break
                except Exception:  # noqa: BLE001
                    continue
            try:
                r = client.get(f"{base}/api/tags")
                if r.status_code < 500:
                    out["reachable"] = True
                    out["tags_ok"] = True
            except Exception:  # noqa: BLE001
                pass
    except Exception:  # noqa: BLE001
        pass
    return out


def resolve_llm_backend_status(*, timeout: float = 0.8) -> dict[str, Any]:
    """
    Discovery-only backend choice. Never auto-starts Ollama.
    Priority: reachable fastagg > compose ollama > none.
    """
    settings = get_settings()
    configured = probe_configured_llm_host(timeout=timeout)
    ollama_up = probe_compose_ollama(timeout=timeout)

    ollama_host = (settings.ollama_host or "").rstrip("/")
    fa_candidate = rediscover_fastagg_url(force=False) or (
        ollama_host if _looks_like_fastagg_url(ollama_host) else ""
    )

    fa_up = False
    if fa_candidate:
        fa_up = _probe_fastagg_base(fa_candidate, timeout=timeout)

    warnings: list[str] = []
    hints: list[str] = []
    if fa_up and ollama_up:
        warnings.append("vram_contention_fastagg_and_ollama")
        hints.append(_HINT_VRAM)
        log.warning("llm_backend_vram_contention", fastagg=fa_candidate, ollama=_COMPOSE_OLLAMA_URL)

    if fa_up:
        backend = "fastagg"
        reason = "fastagg reachable — Ollama container not required"
    elif ollama_up:
        backend = "ollama"
        reason = "compose Ollama profile reachable"
    elif ollama_host and "ollama" in ollama_host.lower() and _http_ok(
        f"{ollama_host}/api/tags", timeout=timeout
    ):
        backend = "ollama"
        reason = "OLLAMA_HOST reachable"
    else:
        backend = "none"
        reason = "no LLM backend"
        hints.append(_HINT_NO_LLM)

    return {
        "llm_backend": backend,
        "fastagg_available": fa_up,
        "ollama_profile_active": ollama_up,
        "fastagg_url": fa_candidate or None,
        "ollama_compose_url": _COMPOSE_OLLAMA_URL if ollama_up else None,
        "reason": reason,
        "warnings": warnings,
        "hints": hints,
        "configured_probe": configured,
    }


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


def _discover_at(base: str, *, timeout: float) -> dict[str, Any]:
    """Probe one LLM base URL (fastagg or native Ollama)."""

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
        out["errors"].append("empty base url")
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
                # Native Ollama: /api/tags is enough — synthesize an llm role (no auto-pull).
                tcode, tags = _get_json(client, f"{base}/api/tags")
                out["reachable"] = tcode is not None and tcode < 500
                models: list[str] = []
                if isinstance(tags, dict):
                    models = [
                        m.get("name")
                        for m in (tags.get("models") or [])
                        if isinstance(m, dict) and m.get("name")
                    ]
                    out["models"] = models
                if out["reachable"] and models:
                    settings = get_settings()
                    preferred = settings.ollama_model
                    model = preferred if preferred in models else models[0]
                    out["ok"] = True
                    out["backend_kind"] = "ollama"
                    out["roles"] = {
                        "llm": {
                            "available": True,
                            "state": "ready",
                            "model": model,
                            "effective_ctx": settings.ollama_context_length,
                        }
                    }
                return out

        out["reachable"] = True
        out["ok"] = bool(health.get("ok", True))
        out["health"] = health
        roles = health.get("roles") or {}
        # Ollama may answer /api/health without fastagg roles — fall back to tags.
        if not isinstance(roles, dict) or not roles:
            tcode, tags = _get_json(client, f"{base}/api/tags")
            models = []
            if isinstance(tags, dict):
                models = [
                    m.get("name")
                    for m in (tags.get("models") or [])
                    if isinstance(m, dict) and m.get("name")
                ]
                out["models"] = models
            if models:
                settings = get_settings()
                preferred = settings.ollama_model
                model = preferred if preferred in models else models[0]
                out["backend_kind"] = "ollama"
                roles = {
                    "llm": {
                        "available": True,
                        "state": "ready",
                        "model": model,
                        "effective_ctx": settings.ollama_context_length,
                    }
                }
            out["roles"] = roles
        else:
            out["roles"] = roles
            out["backend_kind"] = "fastagg"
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


def discover_fastagg(*, timeout: float = 5.0) -> dict[str, Any]:
    """Read live LLM profile. Prefer reachable fastagg; else native/compose Ollama. Never auto-starts Ollama."""

    settings = get_settings()
    fa = (getattr(settings, "fastagg_url", None) or "").rstrip("/")
    oh = (settings.ollama_host or "").rstrip("/")
    candidates: list[str] = []
    for c in (fa, oh, _COMPOSE_OLLAMA_URL):
        if c and c not in candidates:
            candidates.append(c)
    if not candidates:
        return {
            "base_url": "",
            "ok": False,
            "reachable": False,
            "fetched_at": time.time(),
            "health": None,
            "roles": {},
            "queue": None,
            "ports": None,
            "version": None,
            "models": [],
            "errors": ["FASTAGG_URL/OLLAMA_HOST empty"],
        }

    last: dict[str, Any] | None = None
    for base in candidates:
        disc = _discover_at(base, timeout=timeout)
        last = disc
        if disc.get("reachable") and (disc.get("ok") or disc.get("models") or disc.get("roles")):
            return disc
        if disc.get("reachable") and disc.get("ok"):
            return disc
    return last or _discover_at(candidates[0], timeout=timeout)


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
        "embedding_n_batch": emb.get("n_batch") or emb.get("max_batch"),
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

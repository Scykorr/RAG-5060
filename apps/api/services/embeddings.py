"""Embedding client via aggregator — never invent stub zero vectors."""

from __future__ import annotations

import time
from typing import Any

import httpx
import structlog

from apps.api.services.capabilities.discover import fastagg_base_url
from apps.api.services.capabilities.runtime import get_capabilities_snapshot
from apps.api.services.embed_quality import validate_embedding_batch
from apps.api.settings import get_settings

log = structlog.get_logger()


def _embedding_http_base() -> str:
    """EMBEDDING_URL is an explicit override; otherwise discover via fastagg."""
    settings = get_settings()
    override = (getattr(settings, "embedding_url", None) or "").strip().rstrip("/")
    if override:
        return override
    return fastagg_base_url()

# Fallback only when role health omits n_ctx / max_input_tokens (common until re-assign).
_DEFAULT_MAX_INPUT_TOKENS = 512
_CHARS_PER_TOKEN_RU = 2.0  # conservative for Cyrillic BPE


def embedding_input_limit(*, margin: float = 0.05) -> dict[str, Any]:
    """Derive embed truncate/chunk caps from capability profile (95% of role limit)."""

    snap = get_capabilities_snapshot(refresh_if_stale_sec=60.0)
    profile = snap.get("profile") or {}
    probe = (snap.get("probe") or {}).get("embedding") or {}
    tokens = profile.get("embedding_max_input_tokens") or probe.get("max_input_tokens")
    try:
        tokens_i = int(tokens) if tokens is not None else _DEFAULT_MAX_INPUT_TOKENS
    except (TypeError, ValueError):
        tokens_i = _DEFAULT_MAX_INPUT_TOKENS
    if tokens_i <= 0:
        tokens_i = _DEFAULT_MAX_INPUT_TOKENS
    # Physical batch from role health (n_batch) wins over n_ctx-derived caps.
    n_batch = profile.get("embedding_n_batch") or probe.get("n_batch")
    try:
        n_batch_i = int(n_batch) if n_batch is not None else None
    except (TypeError, ValueError):
        n_batch_i = None
    source = "profile" if profile.get("embedding_max_input_tokens") else "default_512"
    if isinstance(n_batch_i, int) and n_batch_i > 0 and tokens_i > n_batch_i:
        tokens_i = n_batch_i
        source = "n_batch_cap"
    # Hard ceiling: never send >512 tok unless role explicitly allows a higher n_batch.
    if not (isinstance(n_batch_i, int) and n_batch_i > _DEFAULT_MAX_INPUT_TOKENS):
        tokens_i = min(tokens_i, _DEFAULT_MAX_INPUT_TOKENS)
    safe_tokens = max(64, int(tokens_i * (1.0 - margin)))
    max_chars = max(200, int(safe_tokens * _CHARS_PER_TOKEN_RU))
    return {
        "max_input_tokens": tokens_i,
        "safe_tokens": safe_tokens,
        "max_input_chars": max_chars,
        "source": source,
        "margin": margin,
        "n_batch": n_batch_i,
    }


def embedding_status() -> dict[str, Any]:
    snap = get_capabilities_snapshot(refresh_if_stale_sec=60.0)
    profile = snap.get("profile") or {}
    probe = (snap.get("probe") or {}).get("embedding") or {}
    policy = snap.get("policy") or {}
    available = bool(profile.get("embedding_available"))
    if not available and str(profile.get("embedding_status") or "").lower() in {"up", "available", "ready"}:
        available = False
    lim = embedding_input_limit()
    # Aggregator guidance: batches 16–32 texts ≤512 tok; 1–2 threads (MVP: single client loop).
    raw_batch = int(policy.get("index_batch_size") or 16)
    batch_size = max(16, min(32, raw_batch)) if available else 0
    return {
        "available": available,
        "model_ref": profile.get("embedding_model_ref") or probe.get("model_ref"),
        "dim": profile.get("embedding_dim") or probe.get("dim"),
        "allow_dense_index": bool(policy.get("allow_dense_index")) or available,
        "batch_size": batch_size,
        "max_input_chars": lim["max_input_chars"],
        "max_input_tokens": lim["max_input_tokens"],
        "limit_source": lim["source"],
    }


def _truncate(text: str, max_chars: int) -> str:
    if len(text) <= max_chars:
        return text
    cut = text[: max_chars - 1]
    # Prefer breaking on whitespace near the end.
    sp = cut.rfind(" ")
    if sp > max_chars // 2:
        cut = cut[:sp]
    return cut + "…"


def embed_texts(texts: list[str], *, model_ref: str | None = None, timeout: float = 120.0) -> dict[str, Any]:
    """Return {ok, vectors, model_ref, dim, errors, latency hints}."""

    st = embedding_status()
    if not st["available"] or not st["allow_dense_index"]:
        return {
            "ok": False,
            "vectors": [],
            "model_ref": st.get("model_ref"),
            "dim": st.get("dim"),
            "errors": ["embedding role unavailable"],
            "pending": True,
        }
    model = model_ref or st.get("model_ref")
    base = _embedding_http_base()
    if not base or not model or not texts:
        return {
            "ok": False,
            "vectors": [],
            "model_ref": model,
            "dim": st.get("dim"),
            "errors": ["missing base/model/texts"],
            "pending": True,
        }

    max_chars = int(st.get("max_input_chars") or embedding_input_limit()["max_input_chars"])
    prepared = [_truncate(t or "", max_chars) for t in texts]
    batch = max(1, int(st.get("batch_size") or 4))
    vectors: list[list[float]] = []
    errors: list[str] = []
    with httpx.Client(timeout=timeout) as client:
        for i in range(0, len(prepared), batch):
            chunk = prepared[i : i + batch]
            batch_vecs, err = _embed_batch_with_retry(client, base, model, chunk, max_chars=max_chars)
            if err:
                return {
                    "ok": False,
                    "vectors": [],
                    "model_ref": model,
                    "dim": st.get("dim"),
                    "errors": [err],
                    "pending": True,
                }
            gate = validate_embedding_batch(chunk, batch_vecs, expected_dim=st.get("dim"))
            if not gate["ok"]:
                log.warning("embed_quality_failed", errors=gate["errors"][:5])
                return {
                    "ok": False,
                    "vectors": [],
                    "model_ref": model,
                    "dim": st.get("dim"),
                    "errors": gate["errors"],
                    "pending": False,
                    "quality_failed": True,
                }
            vectors.extend(batch_vecs)

    dim = len(vectors[0]) if vectors else st.get("dim")
    return {
        "ok": True,
        "vectors": vectors,
        "model_ref": model,
        "dim": dim,
        "errors": errors,
        "pending": False,
    }


def _embed_batch_with_retry(
    client: httpx.Client,
    base: str,
    model: str,
    chunk: list[str],
    *,
    max_chars: int,
    attempts: int = 5,
) -> tuple[list[list[float]], str | None]:
    cur = list(chunk)
    last_err: str | None = None
    for attempt in range(attempts):
        try:
            r = client.post(f"{base}/v1/embeddings", json={"model": model, "input": cur})
        except Exception as exc:  # noqa: BLE001
            last_err = type(exc).__name__
            time.sleep(min(8.0, 0.8 * (2**attempt)))
            continue
        if r.status_code == 200:
            body = r.json()
            data = body.get("data") or body.get("embeddings") or []
            batch_vecs: list[list[float]] = []
            if isinstance(data, list):
                for row in data:
                    if isinstance(row, dict) and isinstance(row.get("embedding"), list):
                        batch_vecs.append([float(x) for x in row["embedding"]])
                    elif isinstance(row, list):
                        batch_vecs.append([float(x) for x in row])
            if len(batch_vecs) != len(cur):
                last_err = f"batch size mismatch got={len(batch_vecs)} want={len(cur)}"
                time.sleep(0.5)
                continue
            return batch_vecs, None

        try:
            detail = r.json().get("error") or r.text
        except Exception:  # noqa: BLE001
            detail = r.text[:200]
        detail_s = str(detail)
        last_err = f"HTTP {r.status_code}: {detail_s}"
        # Oversized input → shrink and retry one-by-one if needed.
        if "too large" in detail_s.lower() or "batch size" in detail_s.lower():
            if len(cur) > 1:
                # Fall back to singleton calls for this slice.
                out: list[list[float]] = []
                for one in cur:
                    vecs, err = _embed_batch_with_retry(
                        client, base, model, [one], max_chars=max(200, max_chars // 2), attempts=3
                    )
                    if err:
                        return [], err
                    out.extend(vecs)
                return out, None
            cur = [_truncate(cur[0], max(200, max_chars // 2))]
            continue
        # 429 → wait Retry-After; 503 with Retry-After → restart wait; else no blind retry.
        if r.status_code == 429:
            ra = None
            try:
                ra = r.headers.get("Retry-After") or r.headers.get("retry-after")
            except Exception:  # noqa: BLE001
                ra = None
            wait = float(ra) if ra is not None else min(10.0, 1.2 * (2**attempt))
            time.sleep(min(30.0, max(0.5, wait)))
            continue
        if r.status_code == 503:
            ra = None
            try:
                ra = r.headers.get("Retry-After") or r.headers.get("retry-after")
            except Exception:  # noqa: BLE001
                ra = None
            if ra is not None:
                time.sleep(min(30.0, max(0.5, float(ra))))
                continue
            # Embedding node down — fail fast (caller / reprocess reports failed).
            if "узел роли embedding" in detail_s.lower() or "embedding" in detail_s.lower():
                return [], last_err
            if "Loading model" in detail_s:
                time.sleep(min(10.0, 1.2 * (2**attempt)))
                continue
            return [], last_err
        if r.status_code == 502 or "Loading model" in detail_s:
            time.sleep(min(10.0, 1.2 * (2**attempt)))
            continue
        return [], last_err
    return [], last_err or "embedding failed"

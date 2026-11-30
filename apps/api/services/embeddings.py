"""Embedding client via aggregator — never invent stub zero vectors."""

from __future__ import annotations

import time
from typing import Any

import httpx
import structlog

from apps.api.services.capabilities.discover import fastagg_base_url
from apps.api.services.capabilities.runtime import get_capabilities_snapshot
from apps.api.services.embed_quality import validate_embedding_batch

log = structlog.get_logger()

# BGE-M3 / llama.cpp embedding servers advertise ~512 input tokens.
# Char heuristic stays under physical batch; RU+Latin BPE ≈ 2–4 chars/token.
# ~512 token n_batch: Cyrillic BPE often ≈2 chars/token → stay well under 512.
_DEFAULT_MAX_CHARS = 700
_SOFT_MAX_CHARS = 480


def embedding_status() -> dict[str, Any]:
    snap = get_capabilities_snapshot(refresh_if_stale_sec=60.0)
    profile = snap.get("profile") or {}
    probe = (snap.get("probe") or {}).get("embedding") or {}
    policy = snap.get("policy") or {}
    # Prefer live health over a stale demoted probe when status is still "up".
    available = bool(profile.get("embedding_available"))
    if not available and str(profile.get("embedding_status") or "").lower() in {"up", "available", "ready"}:
        # Probe may have demoted during a transient 503; allow a retry path to re-check.
        available = False
    return {
        "available": available,
        "model_ref": profile.get("embedding_model_ref") or probe.get("model_ref"),
        "dim": profile.get("embedding_dim") or probe.get("dim"),
        "allow_dense_index": bool(policy.get("allow_dense_index")) or available,
        # Singleton batches avoid llama.cpp n_batch explosions on long RU chunks.
        "batch_size": 1,
        "max_input_chars": int(profile.get("embedding_max_chars") or _DEFAULT_MAX_CHARS),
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
    base = fastagg_base_url()
    if not base or not model or not texts:
        return {
            "ok": False,
            "vectors": [],
            "model_ref": model,
            "dim": st.get("dim"),
            "errors": ["missing base/model/texts"],
            "pending": True,
        }

    max_chars = int(st.get("max_input_chars") or _DEFAULT_MAX_CHARS)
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
                        client, base, model, [one], max_chars=max(_SOFT_MAX_CHARS, max_chars // 2), attempts=3
                    )
                    if err:
                        return [], err
                    out.extend(vecs)
                return out, None
            cur = [_truncate(cur[0], max(_SOFT_MAX_CHARS, max_chars // 2))]
            continue
        # Loading / connection flaps
        if r.status_code in {503, 502, 429} or "Loading model" in detail_s:
            time.sleep(min(10.0, 1.2 * (2**attempt)))
            continue
        return [], last_err
    return [], last_err or "embedding failed"

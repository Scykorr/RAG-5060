"""Embedding client via aggregator — never invent stub zero vectors."""

from __future__ import annotations

from typing import Any

import httpx
import structlog

from apps.api.services.capabilities.discover import fastagg_base_url
from apps.api.services.capabilities.runtime import get_capabilities_snapshot
from apps.api.services.embed_quality import validate_embedding_batch

log = structlog.get_logger()


def embedding_status() -> dict[str, Any]:
    snap = get_capabilities_snapshot(refresh_if_stale_sec=60.0)
    profile = snap.get("profile") or {}
    probe = (snap.get("probe") or {}).get("embedding") or {}
    policy = snap.get("policy") or {}
    return {
        "available": bool(profile.get("embedding_available")),
        "model_ref": profile.get("embedding_model_ref") or probe.get("model_ref"),
        "dim": profile.get("embedding_dim") or probe.get("dim"),
        "allow_dense_index": bool(policy.get("allow_dense_index")),
        "batch_size": int(policy.get("index_batch_size") or 8) or 8,
    }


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

    batch = max(1, int(st.get("batch_size") or 8))
    vectors: list[list[float]] = []
    errors: list[str] = []
    with httpx.Client(timeout=timeout) as client:
        for i in range(0, len(texts), batch):
            chunk = texts[i : i + batch]
            try:
                r = client.post(f"{base}/v1/embeddings", json={"model": model, "input": chunk})
            except Exception as exc:  # noqa: BLE001
                return {
                    "ok": False,
                    "vectors": [],
                    "model_ref": model,
                    "dim": st.get("dim"),
                    "errors": [type(exc).__name__],
                    "pending": True,
                }
            if r.status_code >= 400:
                try:
                    detail = r.json().get("error") or r.text
                except Exception:  # noqa: BLE001
                    detail = r.text[:200]
                return {
                    "ok": False,
                    "vectors": [],
                    "model_ref": model,
                    "dim": st.get("dim"),
                    "errors": [f"HTTP {r.status_code}: {detail}"],
                    "pending": True,
                }
            body = r.json()
            data = body.get("data") or body.get("embeddings") or []
            batch_vecs: list[list[float]] = []
            if isinstance(data, list):
                for row in data:
                    if isinstance(row, dict) and isinstance(row.get("embedding"), list):
                        batch_vecs.append([float(x) for x in row["embedding"]])
                    elif isinstance(row, list):
                        batch_vecs.append([float(x) for x in row])
            if len(batch_vecs) != len(chunk):
                return {
                    "ok": False,
                    "vectors": [],
                    "model_ref": model,
                    "dim": st.get("dim"),
                    "errors": [f"batch size mismatch got={len(batch_vecs)} want={len(chunk)}"],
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

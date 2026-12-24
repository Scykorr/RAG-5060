"""Model reranker client for fastagg ``/v1/rerank``. Failures fall back to caller."""

from __future__ import annotations

from typing import Any

import httpx
import structlog

from apps.api.services.capabilities.discover import _rewrite_loopback_for_container
from apps.api.settings import get_settings

log = structlog.get_logger()

_DOC_CHAR_LIMIT = 1800
_POOL_LIMIT = 32
_TIMEOUT_SEC = 18.0


def rerank_endpoint(base: str | None) -> str:
    """Build ``/v1/rerank`` URL without duplicating the suffix."""

    raw = (base or "").strip().rstrip("/")
    if not raw:
        return ""
    if raw.lower().endswith("/v1/rerank"):
        return raw
    return raw + "/v1/rerank"


def resolve_rerank_url() -> str:
    settings = get_settings()
    override = (getattr(settings, "rerank_url", None) or "").strip()
    if override:
        return rerank_endpoint(_rewrite_loopback_for_container(override))
    return rerank_endpoint(_rewrite_loopback_for_container(getattr(settings, "fastagg_url", None) or ""))


def chunk_rerank_document(chunk: Any, *, limit: int = _DOC_CHAR_LIMIT) -> str:
    """Chunk text with section/title header, truncated for the reranker."""

    meta = getattr(chunk, "metadata_json", None) or {}
    header_parts: list[str] = []
    if isinstance(meta, dict):
        for key in ("title", "original_name", "section"):
            val = str(meta.get(key) or "").strip()
            if val and val not in header_parts:
                header_parts.append(val)
    section_path = getattr(chunk, "section_path", None) or []
    if section_path and not header_parts:
        header_parts.append(" > ".join(str(x) for x in section_path if x))
    body = str(getattr(chunk, "text", None) or "")
    text = ("\n".join(header_parts) + "\n" + body).strip() if header_parts else body
    cap = max(1500, min(2000, int(limit)))
    if len(text) > cap:
        return text[:cap]
    return text


def model_rerank(
    question: str,
    chunks: list[Any],
    *,
    model_ref: str | None = None,
    pool_limit: int = _POOL_LIMIT,
    timeout: float = _TIMEOUT_SEC,
) -> tuple[list[Any], dict[str, Any]]:
    """Reorder ``chunks`` by fastagg relevance logits.

    Returns ``(ordered, diag)``. On any transport/HTTP/payload failure the
    original order is returned and ``diag["rerank_error"]`` is set; the caller
    must fall back to heuristic rerank.
    """

    diag: dict[str, Any] = {"rerank_backend": "model"}
    if not chunks:
        return [], diag
    pool_n = max(1, min(32, int(pool_limit or _POOL_LIMIT)))
    pool = list(chunks[:pool_n])
    tail = list(chunks[pool_n:])
    url = resolve_rerank_url()
    if not url:
        diag["rerank_error"] = "rerank_url_missing"
        return list(chunks), diag
    payload = {
        "model": (model_ref or "").strip() or "reranker",
        "query": question or "",
        "documents": [chunk_rerank_document(ch) for ch in pool],
    }
    try:
        with httpx.Client(timeout=float(timeout)) as client:
            resp = client.post(url, json=payload)
    except Exception as exc:  # noqa: BLE001
        diag["rerank_error"] = f"{type(exc).__name__}:{exc}"[:240]
        log.warning("model_rerank_failed", error=diag["rerank_error"])
        return list(chunks), diag
    if resp.status_code != 200:
        diag["rerank_error"] = f"http_{resp.status_code}"
        return list(chunks), diag
    try:
        body = resp.json()
    except Exception as exc:  # noqa: BLE001
        diag["rerank_error"] = f"bad_json:{type(exc).__name__}"
        return list(chunks), diag
    results = body.get("results") if isinstance(body, dict) else None
    if not isinstance(results, list) or not results:
        diag["rerank_error"] = "empty_results"
        return list(chunks), diag
    scored: list[tuple[float, int]] = []
    seen: set[int] = set()
    for item in results:
        if not isinstance(item, dict):
            continue
        try:
            idx = int(item.get("index"))
            score = float(item.get("relevance_score"))
        except (TypeError, ValueError):
            continue
        if idx < 0 or idx >= len(pool) or idx in seen:
            continue
        seen.add(idx)
        scored.append((score, idx))
    if not scored:
        diag["rerank_error"] = "no_valid_scores"
        return list(chunks), diag
    scored.sort(key=lambda t: (-t[0], t[1]))
    ordered = [pool[i] for _score, i in scored]
    for i, ch in enumerate(pool):
        if i not in seen:
            ordered.append(ch)
    ordered.extend(tail)
    diag["rerank_scores_top"] = [round(s, 4) for s, _i in scored[:5]]
    log.info("model_rerank_ok", n=len(pool), top=diag["rerank_scores_top"][:3])
    return ordered, diag

"""Capability probes for LLM and embedder — cached per model_ref version."""

from __future__ import annotations

import math
import time
from typing import Any

import httpx
import structlog

from apps.api.services.capabilities.adapters import resolve_adapter
from apps.api.services.capabilities.discover import fastagg_base_url

log = structlog.get_logger()


def _post_json(client: httpx.Client, url: str, payload: dict[str, Any]) -> tuple[int, dict[str, Any] | None, float]:
    t0 = time.perf_counter()
    try:
        r = client.post(url, json=payload)
        dt = time.perf_counter() - t0
        try:
            body = r.json()
        except Exception:  # noqa: BLE001
            body = None
        return r.status_code, body if isinstance(body, dict) else None, dt
    except Exception as exc:  # noqa: BLE001
        return 0, {"error": type(exc).__name__, "detail": str(exc)[:200]}, time.perf_counter() - t0


def probe_llm(profile: dict[str, Any], *, timeout: float = 60.0) -> dict[str, Any]:
    """Determine chat/messages, think disable, stops, effective_ctx, rough tok/s."""

    base = fastagg_base_url()
    model_ref = profile.get("llm_model_ref") or "fastagg"
    adapter = resolve_adapter(str(model_ref))
    out: dict[str, Any] = {
        "role": "llm",
        "model_ref": model_ref,
        "adapter_id": adapter["id"],
        "probed_at": time.time(),
        "available": bool(profile.get("llm_available")),
        "effective_ctx": profile.get("effective_ctx"),
        "supports_chat_messages": None,
        "supports_generate": None,
        "supports_think_flag": adapter.get("supports_think_flag"),
        "think_default": adapter.get("think_default", False),
        "strip_reasoning_tags": adapter.get("strip_reasoning_tags", True),
        "reasoning_tag_pairs": adapter.get("reasoning_tag_pairs") or [],
        "stop_sequences": list(adapter.get("default_stops") or []),
        "chars_per_token_est": float(adapter.get("chars_per_token_est") or 4.0),
        "tokens_per_sec": None,
        "prefer_chat_messages": bool(adapter.get("prefer_chat_messages", True)),
        "supported_options": [],
        "errors": [],
    }
    if not out["available"] or not base:
        out["errors"].append("llm unavailable or no base url")
        return out

    with httpx.Client(timeout=timeout) as client:
        # Chat/messages probe
        code, body, dt = _post_json(
            client,
            f"{base}/api/chat",
            {
                "model": model_ref,
                "messages": [{"role": "user", "content": "ping"}],
                "stream": False,
                "think": False,
                "options": {"num_predict": 8, "repeat_penalty": 1.05},
            },
        )
        out["supports_chat_messages"] = code == 200 and isinstance(body, dict)
        if out["supports_chat_messages"]:
            out["supported_options"] = [
                "num_predict",
                "repeat_penalty",
                "stop",
                "temperature",
                "num_ctx",
            ]
        if out["supports_chat_messages"] and body:
            ctx = body.get("effective_ctx") or body.get("context_length")
            if isinstance(ctx, (int, float)) and ctx > 0:
                out["effective_ctx"] = int(ctx)
            content = ((body.get("message") or {}) if isinstance(body.get("message"), dict) else {}).get("content") or ""
            if content:
                est_tok = max(1, int(len(content) / out["chars_per_token_est"]))
                out["tokens_per_sec"] = round(est_tok / max(dt, 1e-3), 2)

        # Generate fallback probe
        code_g, body_g, dt_g = _post_json(
            client,
            f"{base}/api/generate",
            {
                "model": model_ref,
                "prompt": "ping",
                "stream": False,
                "think": False,
                "options": {"num_predict": 8},
            },
        )
        out["supports_generate"] = code_g == 200 and isinstance(body_g, dict)
        if out["supports_generate"] and not out["supported_options"]:
            out["supported_options"] = [
                "num_predict",
                "repeat_penalty",
                "stop",
                "temperature",
                "num_ctx",
            ]
        if out["supports_generate"] and body_g:
            ctx = body_g.get("effective_ctx") or body_g.get("context_length")
            if isinstance(ctx, (int, float)) and ctx > 0:
                out["effective_ctx"] = int(ctx)
            if out["tokens_per_sec"] is None:
                resp = body_g.get("response") or ""
                if resp:
                    est_tok = max(1, int(len(resp) / out["chars_per_token_est"]))
                    out["tokens_per_sec"] = round(est_tok / max(dt_g, 1e-3), 2)

        # Prefer chat if both work and adapter says so
        if out["supports_chat_messages"] is False and out["supports_generate"]:
            out["prefer_chat_messages"] = False
        if not out["supports_chat_messages"] and not out["supports_generate"]:
            out["errors"].append("neither chat nor generate succeeded")
            out["available"] = False

    return out


def _vector_stats(vec: list[float]) -> dict[str, Any]:
    if not vec:
        return {"dim": 0, "norm": 0.0, "zero": True, "nan": False}
    n = 0.0
    zero = True
    has_nan = False
    for x in vec:
        if isinstance(x, float) and math.isnan(x):
            has_nan = True
            continue
        fx = float(x)
        if fx != 0.0:
            zero = False
        n += fx * fx
    return {
        "dim": len(vec),
        "norm": math.sqrt(n),
        "zero": zero,
        "nan": has_nan,
        "normalized_unit": abs(math.sqrt(n) - 1.0) < 0.05 if not zero else False,
    }


def probe_embedding(profile: dict[str, Any], *, timeout: float = 60.0) -> dict[str, Any]:
    """Probe embedding dim/norm/batch/latency; fail soft when role unavailable."""

    base = fastagg_base_url()
    model_ref = profile.get("embedding_model_ref")
    out: dict[str, Any] = {
        "role": "embedding",
        "model_ref": model_ref,
        "probed_at": time.time(),
        "available": bool(profile.get("embedding_available")),
        "dim": profile.get("embedding_dim"),
        "norm_mean": None,
        "unit_normalized": None,
        "batch_ok": None,
        "latency_sec": None,
        "semantic_pairs_ok": None,
        "errors": [],
    }
    if not out["available"] or not base or not model_ref:
        out["errors"].append(profile.get("embedding_detail") or "embedding unavailable")
        return out

    texts = ["кот сидит на коврике", "кошка лежит на ковре", "квантовая хромодинамика"]
    with httpx.Client(timeout=timeout) as client:
        code, body, dt = _post_json(
            client,
            f"{base}/v1/embeddings",
            {"model": model_ref, "input": texts},
        )
        out["latency_sec"] = round(dt, 3)
        if code != 200 or not body:
            out["available"] = False
            out["errors"].append((body or {}).get("error") or f"embeddings HTTP {code}")
            return out

        data = body.get("data") or body.get("embeddings") or []
        vectors: list[list[float]] = []
        if isinstance(data, list):
            for row in data:
                if isinstance(row, dict) and isinstance(row.get("embedding"), list):
                    vectors.append([float(x) for x in row["embedding"]])
                elif isinstance(row, list):
                    vectors.append([float(x) for x in row])
        if not vectors:
            out["available"] = False
            out["errors"].append("empty embedding payload")
            return out

        stats = [_vector_stats(v) for v in vectors]
        out["dim"] = stats[0]["dim"]
        out["norm_mean"] = round(sum(s["norm"] for s in stats) / len(stats), 4)
        out["unit_normalized"] = all(s["normalized_unit"] for s in stats)
        out["batch_ok"] = len(vectors) == len(texts) and not any(s["zero"] or s["nan"] for s in stats)

        # Semantic ordering: close pair closer than distant (cosine)
        def cos(a: list[float], b: list[float]) -> float:
            dot = sum(x * y for x, y in zip(a, b))
            na = math.sqrt(sum(x * x for x in a)) or 1e-9
            nb = math.sqrt(sum(y * y for y in b)) or 1e-9
            return dot / (na * nb)

        if len(vectors) >= 3 and out["batch_ok"]:
            close = cos(vectors[0], vectors[1])
            far = cos(vectors[0], vectors[2])
            out["semantic_pairs_ok"] = close > far
            out["semantic_close"] = round(close, 4)
            out["semantic_far"] = round(far, 4)
            if not out["semantic_pairs_ok"]:
                out["errors"].append("semantic pair ordering failed")
        if any(s["zero"] for s in stats):
            out["available"] = False
            out["errors"].append("zero vectors in probe batch")
    return out


def run_probes(profile: dict[str, Any], *, previous: dict[str, Any] | None = None) -> dict[str, Any]:
    """Run probes when model_ref changed or missing; reuse cache otherwise."""

    prev = previous or {}
    prev_llm = (prev.get("llm") or {}).get("model_ref")
    prev_emb = (prev.get("embedding") or {}).get("model_ref")
    cur_llm = profile.get("llm_model_ref")
    cur_emb = profile.get("embedding_model_ref")

    need_llm = bool(profile.get("llm_available")) and (
        prev.get("llm") is None or prev_llm != cur_llm or not (prev.get("llm") or {}).get("probed_at")
    )
    need_emb = (
        prev.get("embedding") is None
        or prev_emb != cur_emb
        or bool(profile.get("embedding_available")) != bool((prev.get("embedding") or {}).get("available"))
        or not (prev.get("embedding") or {}).get("probed_at")
    )

    llm = probe_llm(profile) if need_llm else dict(prev.get("llm") or {})
    emb = probe_embedding(profile) if need_emb else dict(prev.get("embedding") or {})

    # If embedding flipped off, refresh stub probe without calling API
    if not profile.get("embedding_available") and need_emb:
        emb = probe_embedding(profile)

    if llm.get("effective_ctx"):
        # Feed back into profile consumers via probe block
        pass

    log.info(
        "capabilities_probed",
        llm_adapter=llm.get("adapter_id"),
        llm_ctx=llm.get("effective_ctx"),
        emb_available=emb.get("available"),
        emb_dim=emb.get("dim"),
        reused_llm=not need_llm,
        reused_emb=not need_emb,
    )
    return {
        "llm": llm,
        "embedding": emb,
        "probed_at": time.time(),
    }

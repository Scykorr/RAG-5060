"""Normalize fastagg role payloads — synonym keys, state/error/model/node."""

from __future__ import annotations

from typing import Any

# Logical role → keys that may appear in /fastagg/health["roles"].
ROLE_SYNONYMS: dict[str, tuple[str, ...]] = {
    "llm": ("llm", "generate", "chat"),
    "embedding": ("embedding", "embeddings", "embed"),
    "reranker": ("reranker", "rerank", "rank"),
}

AVAILABLE_STATES = frozenset({"available", "up", "ready", "running", "online"})
FAILED_STATES = frozenset({"failed", "error", "down", "dead"})


def pick_role(roles: dict[str, Any] | None, logical: str) -> dict[str, Any]:
    roles = roles or {}
    for key in ROLE_SYNONYMS.get(logical, (logical,)):
        raw = roles.get(key)
        if isinstance(raw, dict):
            return raw
    return {}


def normalize_role(raw: dict[str, Any], *, logical: str) -> dict[str, Any]:
    """Map vendor fields onto a stable shape used by policy/probe."""

    state = str(raw.get("state") or raw.get("status") or "").strip().lower() or None
    error = raw.get("error") or raw.get("detail") if state in FAILED_STATES else raw.get("error")
    if state in FAILED_STATES and not error:
        error = raw.get("detail") or f"{logical} role failed"
    available_flag = raw.get("available")
    if available_flag is None and state:
        available_flag = state in AVAILABLE_STATES
    available = bool(available_flag) and state not in FAILED_STATES
    if state in FAILED_STATES:
        available = False
    # Prefer opaque model id over gguf filename (OpenAI /v1/embeddings expects id).
    model = (
        raw.get("embedding_model_id")
        or raw.get("model_ref")
        or raw.get("model")
        or raw.get("gguf")
    )
    if isinstance(model, str) and model.lower().endswith(".gguf") and raw.get("embedding_model_id"):
        model = raw.get("embedding_model_id")
    node = raw.get("node") or raw.get("node_id")
    max_input = (
        raw.get("max_input_tokens")
        or raw.get("n_ctx")
        or raw.get("n_ubatch")
        or raw.get("context")
        or raw.get("ctx")
    )
    try:
        max_input_tokens = int(max_input) if max_input is not None else None
    except (TypeError, ValueError):
        max_input_tokens = None
    # llama-server rejects a single input larger than physical n_batch (often 512),
    # even when n_ctx is higher — cap the advertised max_input accordingly.
    n_batch_raw = raw.get("n_batch") or raw.get("max_batch")
    try:
        n_batch = int(n_batch_raw) if n_batch_raw is not None else None
    except (TypeError, ValueError):
        n_batch = None
    if isinstance(n_batch, int) and n_batch > 0:
        max_input_tokens = (
            min(max_input_tokens, n_batch) if isinstance(max_input_tokens, int) and max_input_tokens > 0 else n_batch
        )
    return {
        "logical": logical,
        "state": state,
        "status": raw.get("status") or state,
        "error": error,
        "failed": state in FAILED_STATES or bool(error and state in FAILED_STATES),
        "available": available,
        "model": model,
        "node": node,
        "dim": raw.get("dim"),
        "effective_ctx": raw.get("effective_ctx"),
        "max_input_tokens": max_input_tokens,
        "max_batch": raw.get("max_batch"),
        "n_batch": n_batch,
        "detail": raw.get("detail"),
        "port": raw.get("port"),
        "replacing": bool(raw.get("replacing")),
        "raw": {
            k: raw.get(k)
            for k in (
                "available",
                "state",
                "status",
                "error",
                "model",
                "node",
                "dim",
                "max_input_tokens",
                "n_ctx",
                "n_batch",
                "n_ubatch",
                "max_batch",
            )
        },
    }


def extract_roles(roles_blob: dict[str, Any] | None) -> dict[str, dict[str, Any]]:
    out = {}
    for logical in ("llm", "embedding", "reranker"):
        out[logical] = normalize_role(pick_role(roles_blob, logical), logical=logical)
    return out


def failed_roles(normalized: dict[str, dict[str, Any]]) -> list[dict[str, str]]:
    fails = []
    for logical, role in normalized.items():
        if role.get("failed") or (str(role.get("state") or "").lower() in FAILED_STATES):
            fails.append(
                {
                    "role": logical,
                    "state": str(role.get("state") or "failed"),
                    "error": str(role.get("error") or role.get("detail") or "role failed"),
                }
            )
    return fails

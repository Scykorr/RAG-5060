"""Embedding batch invariants — never accept zeros/NaNs into the index."""

from __future__ import annotations

import math
from typing import Any, Sequence


def _norm(vec: Sequence[float]) -> float:
    return math.sqrt(sum(float(x) * float(x) for x in vec))


def validate_embedding_batch(
    texts: list[str],
    vectors: list[list[float]],
    *,
    expected_dim: int | None = None,
    min_norm: float = 0.01,
    max_norm: float = 100.0,
    require_distinct: bool = True,
) -> dict[str, Any]:
    """Return {ok, errors, stats}. ok=False means do not upsert / do not mark ready."""

    errors: list[str] = []
    if len(texts) != len(vectors):
        errors.append(f"count mismatch texts={len(texts)} vectors={len(vectors)}")
        return {"ok": False, "errors": errors, "stats": {}}

    dims: list[int] = []
    norms: list[float] = []
    for i, vec in enumerate(vectors):
        if not isinstance(vec, list) or not vec:
            errors.append(f"empty vector at {i}")
            continue
        dims.append(len(vec))
        if expected_dim and len(vec) != expected_dim:
            errors.append(f"dim {len(vec)} != expected {expected_dim} at {i}")
        if any(isinstance(x, float) and math.isnan(x) for x in vec):
            errors.append(f"NaN at {i}")
        n = _norm(vec)
        norms.append(n)
        if n < min_norm:
            errors.append(f"near-zero norm {n:.6f} at {i}")
        if n > max_norm:
            errors.append(f"exploding norm {n:.4f} at {i}")

    if require_distinct and len(vectors) >= 2:
        # Identical vectors for different texts → stub/broken encoder
        for i in range(len(vectors)):
            for j in range(i + 1, len(vectors)):
                if texts[i] == texts[j]:
                    continue
                if vectors[i] == vectors[j]:
                    errors.append(f"duplicate vectors for distinct texts {i},{j}")
                    break
            if any(e.startswith("duplicate") for e in errors):
                break

    stats = {
        "n": len(vectors),
        "dim": dims[0] if dims else None,
        "norm_min": min(norms) if norms else None,
        "norm_max": max(norms) if norms else None,
        "norm_mean": (sum(norms) / len(norms)) if norms else None,
    }
    return {"ok": not errors, "errors": errors, "stats": stats}


def semantic_pair_check(
    vectors: list[list[float]],
    *,
    close_idx: tuple[int, int] = (0, 1),
    far_idx: tuple[int, int] = (0, 2),
) -> dict[str, Any]:
    """close pair must be more similar than far pair (cosine)."""

    def cos(a: list[float], b: list[float]) -> float:
        dot = sum(float(x) * float(y) for x, y in zip(a, b))
        na = _norm(a) or 1e-9
        nb = _norm(b) or 1e-9
        return dot / (na * nb)

    if max(close_idx + far_idx) >= len(vectors):
        return {"ok": False, "error": "not enough vectors"}
    close = cos(vectors[close_idx[0]], vectors[close_idx[1]])
    far = cos(vectors[far_idx[0]], vectors[far_idx[1]])
    return {"ok": close > far, "close": close, "far": far}

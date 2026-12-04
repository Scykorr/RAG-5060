"""Q2: Leiden clustering with automatic Louvain fallback (stdlib)."""

from __future__ import annotations

from typing import Any

_ALGO = "louvain"
_LEIDEN_ERR: str | None = None

try:
    import igraph  # noqa: F401
    import leidenalg  # noqa: F401

    _ALGO = "leiden"
except Exception as exc:  # noqa: BLE001
    _LEIDEN_ERR = f"{type(exc).__name__}: {exc}"[:240]
    _ALGO = "louvain"


def active_algorithm() -> dict[str, Any]:
    return {
        "algorithm": _ALGO,
        "leiden_available": _ALGO == "leiden",
        "fallback_reason": None if _ALGO == "leiden" else (_LEIDEN_ERR or "import_failed"),
    }


def cluster(
    nodes: list[str],
    edges: list[tuple[str, str, float]],
    *,
    resolution: float = 1.0,
    seed: int = 42,
    max_passes: int = 16,
    max_levels: int = 6,
) -> dict[str, int]:
    """Return node → community id. Prefer Leiden; fall back to deterministic Louvain."""
    if _ALGO == "leiden":
        try:
            return _leiden(nodes, edges, resolution=resolution, seed=seed)
        except Exception:  # noqa: BLE001
            pass
    from apps.api.services import graph_louvain

    return graph_louvain.louvain(
        nodes,
        edges,
        resolution=resolution,
        seed=seed,
        max_passes=max_passes,
        max_levels=max_levels,
    )


def _leiden(
    nodes: list[str],
    edges: list[tuple[str, str, float]],
    *,
    resolution: float,
    seed: int,
) -> dict[str, int]:
    import igraph as ig
    import leidenalg as la

    names = sorted({str(n) for n in nodes})
    if not names:
        return {}
    idx = {n: i for i, n in enumerate(names)}
    es: list[tuple[int, int]] = []
    ws: list[float] = []
    for u0, v0, w0 in edges:
        if w0 is None:
            continue
        w = float(w0)
        if w <= 0:
            continue
        u, v = str(u0), str(v0)
        if u not in idx or v not in idx or u == v:
            continue
        a, b = idx[u], idx[v]
        if a > b:
            a, b = b, a
        es.append((a, b))
        ws.append(w)
    g = ig.Graph(n=len(names), edges=es, directed=False)
    if ws:
        g.es["weight"] = ws
    part = la.find_partition(
        g,
        la.RBConfigurationVertexPartition,
        weights=ws or None,
        resolution_parameter=float(resolution),
        seed=int(seed),
    )
    out: dict[str, int] = {}
    for cid, members in enumerate(part):
        for vi in members:
            out[names[int(vi)]] = int(cid)
    return out

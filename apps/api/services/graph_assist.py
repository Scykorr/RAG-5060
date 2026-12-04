"""Q8: pull related document ids from existing connectivity graph for overview/link questions."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.orm import Session


def related_document_ids(
    db: Session,
    tenant_id: uuid.UUID,
    seed_document_ids: list[uuid.UUID],
    *,
    limit: int = 8,
) -> dict[str, Any]:
    """Return neighbor document ids from cached connectivity index; empty if graph missing."""
    out: dict[str, Any] = {"document_ids": [], "edges": [], "used_graph": False}
    if not seed_document_ids:
        return out
    try:
        from apps.api.services import graph_index as gidx

        cached = gidx.load_cached_index(db, tenant_id)
        if not cached:
            return out
        related: list[str] = []
        edges_meta: list[dict[str, Any]] = []
        seed_set = {str(x) for x in seed_document_ids}
        for did in seed_document_ids[:5]:
            try:
                nb = gidx.neighbors_for_document(cached, str(did), limit=limit)
            except Exception:  # noqa: BLE001
                continue
            by_type = (nb or {}).get("neighbors_by_type") or {}
            for etype, items in by_type.items():
                for it in items or []:
                    nid = it.get("neighbor_id") or it.get("document_id")
                    if not nid or str(nid) in seed_set or str(nid) in related:
                        continue
                    related.append(str(nid))
                    edges_meta.append(
                        {
                            "from": str(did),
                            "to": str(nid),
                            "weight": it.get("weight"),
                            "type": etype,
                        }
                    )
                    if len(related) >= limit:
                        break
                if len(related) >= limit:
                    break
            if len(related) >= limit:
                break
        out["document_ids"] = related[:limit]
        out["edges"] = edges_meta[:limit]
        out["used_graph"] = bool(related)
    except Exception:  # noqa: BLE001
        pass
    return out


def is_graph_intent(intent_name: str, question: str) -> bool:
    q = (question or "").lower()
    if intent_name in {"author_overview", "summarize"}:
        return True
    return any(k in q for k in ("связ", "связан", "тем", "граф", "рядом", "похож", "обзор"))

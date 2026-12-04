"""Q7: expand hit chunks with neighboring ordinals within a token budget."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.orm import Session

from apps.api.models import Chunk


def expand_with_neighbors(
    db: Session,
    chunks: list[Chunk],
    *,
    budget_chars: int = 8000,
    window: int = 1,
) -> list[Chunk]:
    """For each hit, include ±window ordinals from the same version; dedupe; respect budget."""
    if not chunks:
        return []
    by_id: dict[uuid.UUID, Chunk] = {}
    order: list[uuid.UUID] = []

    def _add(ch: Chunk) -> None:
        if ch.id in by_id:
            return
        by_id[ch.id] = ch
        order.append(ch.id)

    for ch in chunks:
        _add(ch)
        lo = max(0, int(ch.ordinal or 0) - window)
        hi = int(ch.ordinal or 0) + window
        neighbors = (
            db.query(Chunk)
            .filter(
                Chunk.tenant_id == ch.tenant_id,
                Chunk.version_id == ch.version_id,
                Chunk.ordinal >= lo,
                Chunk.ordinal <= hi,
            )
            .order_by(Chunk.ordinal.asc())
            .all()
        )
        for n in neighbors:
            _add(n)

    out: list[Chunk] = []
    used = 0
    for cid in order:
        ch = by_id[cid]
        piece = len(ch.text or "")
        if out and used + piece > budget_chars:
            break
        out.append(ch)
        used += piece
    return out or list(chunks)

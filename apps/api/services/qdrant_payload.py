"""Qdrant payload helpers: corpus filename fields + backfill (no re-embed)."""

from __future__ import annotations

import re
from typing import Any

# Known multi-corpus prefixes (trailing underscore). Used as keyword filter keys.
KNOWN_FILENAME_PREFIXES: tuple[str, ...] = (
    "normative_",
    "classic_",
    "wildlife_",
    "testkit_",
)


def filename_prefix_key(original_name: str | None) -> str:
    """Stable corpus prefix key for Qdrant payload filtering.

    ``normative_Title.md`` → ``normative_``; unknown / bare names → ``""``.
    """

    name = (original_name or "").replace("\\", "/").split("/")[-1].strip()
    if not name:
        return ""
    low = name.lower()
    for p in KNOWN_FILENAME_PREFIXES:
        if low.startswith(p):
            return p
    m = re.match(r"^([a-z][a-z0-9]{1,24}_)", low)
    return m.group(1) if m else ""


def chunk_payload_filename_fields(original_name: str | None) -> dict[str, str]:
    """Payload fragment written on every upsert."""

    name = (original_name or "").replace("\\", "/").split("/")[-1]
    return {
        "original_name": name,
        "filename_prefix_key": filename_prefix_key(name),
    }


def ensure_filename_payload_index(client: Any, collection: str) -> None:
    """Create keyword index for prefix filter (idempotent)."""

    try:
        from qdrant_client.http import models as qmodels

        client.create_payload_index(
            collection_name=collection,
            field_name="filename_prefix_key",
            field_schema=qmodels.PayloadSchemaType.KEYWORD,
        )
    except Exception:
        # Already exists or server too old — search still works; post-filter is backup.
        pass


def backfill_filename_payload(
    db: Any,
    *,
    collection: str | None = None,
    batch_size: int = 64,
) -> dict[str, int]:
    """set_payload original_name + filename_prefix_key for existing points (no re-embed)."""

    from apps.api.models import DocumentVersion
    from apps.api.services.qdrant_active import active_collection
    from apps.api.settings import get_settings
    from qdrant_client import QdrantClient

    settings = get_settings()
    coll = collection or active_collection(db)
    client = QdrantClient(url=settings.qdrant_url, timeout=60)
    ensure_filename_payload_index(client, coll)

    # version_id → original_name
    name_by_vid: dict[str, str] = {}
    for vid, oname in db.query(DocumentVersion.id, DocumentVersion.original_name).all():
        name_by_vid[str(vid)] = oname or ""

    updated = 0
    scanned = 0
    skipped = 0
    offset = None
    while True:
        points, offset = client.scroll(
            collection_name=coll,
            limit=batch_size,
            offset=offset,
            with_payload=True,
            with_vectors=False,
        )
        if not points:
            break
        for p in points:
            scanned += 1
            pl = p.payload or {}
            if pl.get("original_name") and "filename_prefix_key" in pl:
                skipped += 1
                continue
            vid = str(pl.get("version_id") or "")
            oname = name_by_vid.get(vid) or ""
            if not oname and pl.get("original_name"):
                oname = str(pl.get("original_name"))
            fields = chunk_payload_filename_fields(oname)
            if not fields.get("original_name") and not fields.get("filename_prefix_key"):
                # Still write empty key so filter can exclude unknowns consistently.
                fields = {"original_name": "", "filename_prefix_key": ""}
            client.set_payload(
                collection_name=coll,
                payload=fields,
                points=[p.id],
            )
            updated += 1
        if offset is None:
            break
    return {
        "collection": coll,
        "scanned": scanned,
        "updated": updated,
        "skipped": skipped,
    }

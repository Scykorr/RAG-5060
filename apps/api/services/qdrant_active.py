"""Active Qdrant collection pointer. Old collections are never deleted here."""

from __future__ import annotations

from apps.api.models import AppSetting
from apps.api.settings import get_settings

ACTIVE_KEY = "qdrant_active_collection"


def active_collection(db=None) -> str:
    settings = get_settings()
    if db is not None:
        row = db.get(AppSetting, ACTIVE_KEY)
        if row and (row.value or "").strip():
            return row.value.strip()
    return settings.qdrant_collection


def set_active_collection(db, name: str) -> None:
    row = db.get(AppSetting, ACTIVE_KEY)
    if row:
        row.value = name
    else:
        db.add(AppSetting(key=ACTIVE_KEY, value=name))
    db.commit()

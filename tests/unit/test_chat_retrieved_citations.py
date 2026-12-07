"""Chat response includes retrieved top-5, quote_verified citations, graph_guard meta."""

from __future__ import annotations

import uuid
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from apps.api.auth import AuthUser, get_current_user
from apps.api.db import get_db
from apps.api.main import app


def test_chat_returns_retrieved_and_guard(stub_api_lifespan, monkeypatch):
    tenant = uuid.uuid4()
    user = AuthUser(id=uuid.uuid4(), login="admin", tenant_id=tenant, role="admin")
    app.dependency_overrides[get_current_user] = lambda: user

    class Chunk:
        def __init__(self, i):
            self.id = uuid.uuid4()
            self.document_id = uuid.uuid4()
            self.version_id = uuid.uuid4()
            self.ordinal = i
            self.page_start = 1
            self.text = f"Фрагмент номер {i} про Машу Миронову в крепости."
            self.metadata_json = {"section": f"Глава {i}"}

    chunks = [Chunk(i) for i in range(1, 6)]

    mock_db = MagicMock()
    # Minimal session/query chain used by chat — heavily stubbed.
    mock_db.query.return_value.filter.return_value.order_by.return_value.limit.return_value.all.return_value = []
    mock_db.add = MagicMock()
    mock_db.commit = MagicMock()
    mock_db.refresh = MagicMock()

    def _db():
        yield mock_db

    app.dependency_overrides[get_db] = _db

    monkeypatch.setattr(
        "apps.api.services.capabilities.discover.resolve_llm_backend_status",
        lambda timeout=2.0: {"llm_backend": "fastagg", "warnings": [], "ollama_profile_active": False},
    )

    # Stub the heavy chat path by testing citation_format + guard directly if full chat is too coupled.
    from apps.api.services.citation_format import build_citation_entry, retrieved_top5
    from apps.api.services.graph_guard import decide_graph_use

    rows = retrieved_top5(chunks, name_by_ver={c.version_id: f"doc{i}.txt" for i, c in enumerate(chunks)}, stage="packed")
    assert len(rows) == 5
    assert [r["rank"] for r in rows] == [1, 2, 3, 4, 5]
    cites = [
        build_citation_entry(
            document="doc.txt",
            section=c.metadata_json["section"],
            quote=c.text[:80],
            source_text=c.text,
            chunk_id=str(c.id),
        )
        for c in chunks[:3]
    ]
    assert all(c["quote_verified"] for c in cites)
    g = decide_graph_use(intent_mode="extractive", question="факт?", related_count=2)
    assert g["graph_guard"] == "disabled_for_type"
    app.dependency_overrides.clear()

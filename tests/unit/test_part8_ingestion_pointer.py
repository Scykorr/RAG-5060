"""0.4.2-part8: ingestion upsert uses active_collection(db), same as retrieval."""

from __future__ import annotations

import uuid
from types import SimpleNamespace
from unittest.mock import MagicMock

import apps.api.services.ingestion as ingestion


class _FakeCollections:
    def __init__(self, names: list[str]):
        self.collections = [SimpleNamespace(name=n) for n in names]


class _FakeQdrant:
    def __init__(self):
        self.upserts: list[dict] = []
        self.created: list[str] = []

    def get_collections(self):
        return _FakeCollections(["chunks_pointer_live", "chunks_v1"])

    def create_collection(self, **kwargs):
        self.created.append(kwargs.get("collection_name"))

    def upsert(self, **kwargs):
        self.upserts.append(kwargs)

    def create_payload_index(self, **kwargs):
        return None


def test_upsert_uses_db_pointer_not_settings_default(monkeypatch):
    fake = _FakeQdrant()
    monkeypatch.setattr(
        "apps.api.services.ingestion.get_settings",
        lambda: SimpleNamespace(qdrant_url="http://qdrant:6333", qdrant_collection="chunks_v1"),
    )
    monkeypatch.setattr(
        "apps.api.services.qdrant_active.active_collection",
        lambda db=None: "chunks_pointer_live" if db is not None else "chunks_v1",
    )

    import qdrant_client

    monkeypatch.setattr(qdrant_client, "QdrantClient", lambda **kw: fake)

    version = SimpleNamespace(
        id=uuid.uuid4(),
        tenant_id=uuid.uuid4(),
        document_id=uuid.uuid4(),
        original_name="normative_Demo.md",
    )
    pieces = [{"text": "hello world " * 20, "ordinal": 0}]
    vectors = [[0.1] * 8]
    db = object()  # non-None sentinel

    n = ingestion._qdrant_upsert_vectors(
        version, pieces, vectors, model_ref="bge-m3-Q8_0", db=db
    )
    assert n == 1
    assert fake.upserts, "expected upsert call"
    assert fake.upserts[0]["collection_name"] == "chunks_pointer_live"
    payload = fake.upserts[0]["points"][0].payload
    assert payload.get("filename_prefix_key") == "normative_"
    assert payload.get("original_name") == "normative_Demo.md"


def test_retrieval_active_collection_matches_upsert_pointer(monkeypatch):
    """Search and upsert resolve the same name when db pointer ≠ settings default."""

    from apps.api.services.qdrant_active import active_collection

    class _Row:
        value = "chunks_pointer_live"

    class _Db:
        def get(self, model, key):
            return _Row()

    monkeypatch.setattr(
        "apps.api.services.qdrant_active.get_settings",
        lambda: SimpleNamespace(qdrant_collection="chunks_v1"),
    )
    assert active_collection(_Db()) == "chunks_pointer_live"
    assert active_collection() == "chunks_v1"

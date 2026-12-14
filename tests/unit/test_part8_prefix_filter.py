"""0.4.2-part8: dense filename_prefix goes into Qdrant query_filter."""

from __future__ import annotations

import uuid
from types import SimpleNamespace
from unittest.mock import MagicMock

import apps.api.services.retrieval as retrieval
from apps.api.services.qdrant_payload import chunk_payload_filename_fields, filename_prefix_key


def test_filename_prefix_key_known_and_empty():
    assert filename_prefix_key("normative_Law.md") == "normative_"
    assert filename_prefix_key("classic_001_Pushkin.md") == "classic_"
    assert filename_prefix_key("Bare.md") == ""
    fields = chunk_payload_filename_fields("normative_X.md")
    assert fields["filename_prefix_key"] == "normative_"
    assert fields["original_name"] == "normative_X.md"


def test_dense_rank_puts_prefix_in_query_filter(monkeypatch):
    captured: dict = {}

    class _Hit:
        def __init__(self, vid, ordinal, name_key, oname):
            self.payload = {
                "version_id": str(vid),
                "ordinal": ordinal,
                "filename_prefix_key": name_key,
                "original_name": oname,
            }

    target_vid = uuid.uuid4()
    target_chunk = SimpleNamespace(id=uuid.uuid4(), version_id=target_vid, ordinal=0)
    target_chunk2 = SimpleNamespace(id=uuid.uuid4(), version_id=target_vid, ordinal=1)

    class _FakeClient:
        def search(self, **kwargs):
            captured["filter"] = kwargs.get("query_filter")
            # Mixed hits as if ANN ignored prefix — post-filter + payload key must protect.
            return [
                _Hit(uuid.uuid4(), 0, "classic_", "classic_Other.md"),
                _Hit(target_vid, 0, "normative_", "normative_Doc.md"),
                _Hit(target_vid, 1, "normative_", "normative_Doc.md"),
            ]

    monkeypatch.setattr(
        retrieval,
        "get_capabilities_snapshot",
        lambda **kw: {"policy": {"vector_rrf_weight": 1.0}},
    )
    monkeypatch.setattr(
        "apps.api.services.embeddings.embed_texts",
        lambda texts: {"ok": True, "vectors": [[0.1, 0.2, 0.3]]},
    )
    monkeypatch.setattr(
        "apps.api.settings.get_settings",
        lambda: SimpleNamespace(qdrant_url="http://qdrant:6333"),
    )
    monkeypatch.setattr(
        "apps.api.services.qdrant_active.active_collection",
        lambda db=None: "chunks_v1",
    )

    import qdrant_client

    monkeypatch.setattr(qdrant_client, "QdrantClient", lambda **kw: _FakeClient())

    by_ord = {0: target_chunk, 1: target_chunk2}

    def _first():
        # last filter used Chunk.ordinal == N — recover from call args if possible
        return _first.next_chunk

    mq = MagicMock()
    mq.filter.return_value = mq

    def _filter(*args, **kwargs):
        # Detect ordinal from expression string
        blob = " ".join(str(a) for a in args)
        if "ordinal" in blob and "1" in blob and "version" in blob.lower():
            # fragile — use side_effect queue instead
            pass
        return mq

    mq.filter.side_effect = lambda *a, **k: mq
    ord_cycle = {"i": 0}

    def _first_side():
        # search order: classic (drop via key), normative0, normative1
        ord_cycle["i"] += 1
        if ord_cycle["i"] == 1:
            # classic payload key not in prefs → continue before query; never reaches first
            return None
        if ord_cycle["i"] == 2:
            return target_chunk
        return target_chunk2

    # Actually classic is skipped in post-filter when key not in prefs — no db.query.
    # Only normative hits call db.query.
    # Order: classic hit (fetched then dropped by prefix key), then two normative.
    foreign_chunk = SimpleNamespace(id=uuid.uuid4(), version_id=uuid.uuid4(), ordinal=0)
    mq.first.side_effect = [foreign_chunk, target_chunk, target_chunk2]
    db = MagicMock()
    db.query.return_value = mq
    db.get.return_value = SimpleNamespace(original_name="normative_Doc.md")

    ids = retrieval.dense_rank_ids(
        db, uuid.uuid4(), "вопрос про закон", limit=2, filename_prefix="normative_"
    )

    assert captured.get("filter") is not None
    keys = [getattr(c, "key", None) for c in (captured["filter"].must or [])]
    assert "filename_prefix_key" in keys
    match_cond = next(c for c in captured["filter"].must if getattr(c, "key", None) == "filename_prefix_key")
    any_vals = list(match_cond.match.any)
    assert "normative_" in any_vals
    assert target_chunk.id in ids
    assert target_chunk2.id in ids

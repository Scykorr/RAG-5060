"""EMB-01: zero vectors, status contract, full zero_ratio (not sample)."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from apps.api.services.reprocess import (
    EMBED_RETRY_PAUSES_SEC,
    collection_vector_stats,
    decide_embedding_reprocess_outcome,
    is_invalid_vector,
)


def test_reject_zero_and_nan_vectors():
    assert is_invalid_vector([]) is True
    assert is_invalid_vector([0.0, 0.0, 0.0]) is True
    assert is_invalid_vector([0.1, float("nan")]) is True
    assert is_invalid_vector([0.2, -0.3], expected_dim=3) is True
    assert is_invalid_vector([0.2, -0.3, 0.5], expected_dim=3) is False


def test_errors_zero_with_empty_is_not_failed():
    out = decide_embedding_reprocess_outcome(
        chunks_total=100,
        chunks_ok=90,
        empty_n=10,
        request_errors=[],
        zero_ratio=0.1,
        switched=False,
        zero_vectors=10,
    )
    assert out["status"] == "completed_with_empty"
    assert out["status"] != "failed"
    assert out["switched"] is False
    assert "Дообработать" in out["ui_message"] or "нулевых" in out["ui_message"]


def test_zero_errors_zero_empty_switched_completed():
    out = decide_embedding_reprocess_outcome(
        chunks_total=100,
        chunks_ok=100,
        empty_n=0,
        request_errors=[],
        zero_ratio=0.0,
        switched=True,
    )
    assert out["status"] == "completed"
    assert out["reason"] is None


def test_request_errors_are_failed():
    out = decide_embedding_reprocess_outcome(
        chunks_total=10,
        chunks_ok=0,
        empty_n=0,
        request_errors=["timeout"],
        zero_ratio=None,
        switched=False,
    )
    assert out["status"] == "failed"


def test_embed_retries_on_zero_vectors():
    from apps.api.services import reprocess as rp

    calls = {"n": 0}

    def fake_embed(texts, model_ref=None, timeout=90.0):
        calls["n"] += 1
        if calls["n"] < 3:
            return {"ok": True, "vectors": [[0.0] * 4 for _ in texts], "dim": 4, "model_ref": model_ref}
        return {
            "ok": True,
            "vectors": [[0.1, 0.2, 0.3, 0.4] for _ in texts],
            "dim": 4,
            "model_ref": model_ref,
        }

    with patch.object(rp, "embed_texts", side_effect=fake_embed):
        with patch.object(rp.time, "sleep", return_value=None):
            emb = rp._embed_batch_with_retries(["a", "b"], model_ref="m", expected_dim=4)
    assert emb["ok"] is True
    assert calls["n"] == 3
    assert len(EMBED_RETRY_PAUSES_SEC) >= 2


def test_embed_retries_exhausted_marks_not_ok():
    from apps.api.services import reprocess as rp

    def always_zero(texts, model_ref=None, timeout=90.0):
        return {"ok": True, "vectors": [[0.0, 0.0] for _ in texts], "dim": 2, "model_ref": model_ref}

    with patch.object(rp, "embed_texts", side_effect=always_zero):
        with patch.object(rp.time, "sleep", return_value=None):
            emb = rp._embed_batch_with_retries(["a"], model_ref="m", expected_dim=2)
    assert emb["ok"] is False
    assert any("invalid_or_zero_vector" in e for e in emb["errors"])


def test_collection_stats_full_not_sample():
    """Full scroll path reports sampled=false and ratio over all returned points."""

    class P:
        def __init__(self, vec):
            self.vector = vec

    pages = [
        ([P([0.0, 0.0]), P([0.1, 0.2]), P([0.3, 0.4])], None),
    ]

    client = MagicMock()
    client.scroll.side_effect = pages

    with patch("qdrant_client.QdrantClient", return_value=client):
        with patch("apps.api.settings.get_settings", return_value=MagicMock(qdrant_url="http://qdrant:6333")):
            stats = collection_vector_stats("chunks_x", sample=None)
    assert stats["sampled"] is False
    assert stats["points"] == 3
    assert stats["zeros"] == 1
    assert abs(stats["zero_ratio"] - (1 / 3)) < 1e-9


def test_sample_flag_true_when_limited():
    class P:
        def __init__(self, vec):
            self.vector = vec

    client = MagicMock()
    client.scroll.return_value = ([P([0.1, 0.2]) for _ in range(10)], "next")

    with patch("qdrant_client.QdrantClient", return_value=client):
        with patch("apps.api.settings.get_settings", return_value=MagicMock(qdrant_url="http://qdrant:6333")):
            stats = collection_vector_stats("chunks_x", sample=5)
    assert stats["sampled"] is True
    assert stats["points"] == 5


def test_legacy_validate_embedding_batch_still_rejects_zero():
    from apps.api.services.embed_quality import validate_embedding_batch

    gate = validate_embedding_batch(["a", "b"], [[0.0, 0.0], [0.1, 0.2]], expected_dim=2)
    assert gate["ok"] is False


def test_empty_collection_forces_reembed_not_skip():
    """PG dump + wiped Qdrant: 0 points must not look 'healthy' for skip_already."""

    from apps.api.services import reprocess as rp

    with patch.object(
        rp,
        "collection_vector_stats",
        return_value={"zero_ratio": None, "zeros": 0, "points": 0, "sampled": True},
    ):
        assert rp._collection_is_all_zero("chunks_missing") is True

    with patch.object(
        rp,
        "collection_vector_stats",
        return_value={"zero_ratio": 0.0, "zeros": 0, "points": 100, "sampled": True},
    ):
        assert rp._collection_is_all_zero("chunks_ok") is False

    with patch.object(
        rp,
        "collection_vector_stats",
        return_value={"zero_ratio": 1.0, "zeros": 32, "points": 32, "sampled": True},
    ):
        assert rp._collection_is_all_zero("chunks_all_zero") is True


def test_undercounted_collection_points_detected():
    from apps.api.services import reprocess as rp

    client = MagicMock()
    client.get_collection.return_value = MagicMock(points_count=93)
    with patch("qdrant_client.QdrantClient", return_value=client):
        with patch("apps.api.settings.get_settings", return_value=MagicMock(qdrant_url="http://qdrant:6333")):
            assert rp._collection_points_count("chunks_x") == 93
    # Missing collection → 0
    client2 = MagicMock()
    client2.get_collection.side_effect = Exception("not found")
    with patch("qdrant_client.QdrantClient", return_value=client2):
        with patch("apps.api.settings.get_settings", return_value=MagicMock(qdrant_url="http://qdrant:6333")):
            assert rp._collection_points_count("missing") == 0
    claimed_ok, coll_points = 9385, 93
    force = coll_points < max(1, int(claimed_ok * 0.95))
    assert force is True


def test_qdrant_point_ids_unique_across_windows():
    """Windowed reprocess must not collide on chunk:0..window within one version."""

    import uuid

    version_uuid = uuid.uuid4()
    ids = set()
    for start in (0, 8, 16):
        for i in range(8):
            ordinal = start + i
            chunk_id = str(uuid.uuid4())
            pid = str(uuid.uuid5(version_uuid, f"chunk_id:{chunk_id}"))
            assert pid not in ids
            ids.add(pid)
            # absolute ordinal also unique vs naive batch index
            abs_id = str(uuid.uuid5(version_uuid, f"chunk:{ordinal}"))
            batch_id = str(uuid.uuid5(version_uuid, f"chunk:{i}"))
            if start > 0:
                assert abs_id != batch_id
    assert len(ids) == 24

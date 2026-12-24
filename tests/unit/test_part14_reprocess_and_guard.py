"""0.4.2-part14: healthy index recovery, filename payload, measure subject, citations.

Synthetic texts only — no eval IDs, corpus filenames, or statute wording.
"""

from __future__ import annotations

from types import SimpleNamespace
from uuid import uuid4

from apps.api.services.answer_guard import (
    measure_subject_unsupported,
    post_filter_answer,
    question_measure_subject_anchors,
    validate_answer,
)
from apps.api.services.capabilities import runtime as cap_runtime
from apps.api.services.citation_format import citation_is_resolved, citations_from_packed_chunks
from apps.api.services.reprocess import decide_embedding_recovery


def test_decide_recovery_skips_healthy_same_model_index():
    assert (
        decide_embedding_recovery(
            collection_exists=True,
            points=120,
            collection_model="embed-demo-Q8_0",
            collection_dim=1024,
            current_model="embed-demo-Q8_0.gguf",
            current_dim=1024,
            pending_chunks=0,
        )
        == "skip"
    )
    assert (
        decide_embedding_recovery(
            collection_exists=True,
            points=120,
            collection_model="embed-demo-Q8_0",
            collection_dim=1024,
            current_model="embed-demo-Q8_0",
            current_dim=1024,
            pending_chunks=2,
        )
        == "pending"
    )


def test_profile_blink_does_not_reprocess_healthy_collection(monkeypatch):
    calls: list[dict] = []

    monkeypatch.setattr(
        "apps.api.services.reprocess.inspect_active_embedding_index",
        lambda _db: {
            "collection": "chunks_active_demo",
            "collection_exists": True,
            "points": 50,
            "collection_model": "embed-demo-Q8_0",
            "collection_dim": 1024,
            "current_model": "embed-demo-Q8_0",
            "current_dim": 1024,
            "pending_chunks": 0,
        },
    )
    monkeypatch.setattr(
        "apps.api.services.reprocess.start_reprocess",
        lambda **kwargs: calls.append(kwargs) or {"ok": True},
    )

    class _DB:
        def close(self):
            return None

    monkeypatch.setattr("apps.api.db.SessionLocal", lambda: _DB())
    snap = {"profile": {"embedding_available": True}, "improve_queue": []}
    prev = {"profile": {"embedding_available": False}}
    cap_runtime._on_profile_changed(prev, snap)
    assert calls == []
    assert snap.get("improve_queue")
    assert snap["improve_queue"][-1]["status"] == "skipped_healthy_index"
    assert snap["improve_queue"][-1]["active_collection"] == "chunks_active_demo"


def test_qdrant_upsert_writes_filename_payload(monkeypatch):
    captured: dict = {}

    class _Cols:
        collections = [SimpleNamespace(name="chunks_demo")]

    class _Client:
        def __init__(self, url=None, timeout=None):
            pass

        def get_collections(self):
            return _Cols()

        def create_payload_index(self, **kwargs):
            captured["index"] = kwargs

        def upsert(self, collection_name=None, points=None):
            captured["collection"] = collection_name
            captured["points"] = points

    monkeypatch.setattr("qdrant_client.QdrantClient", _Client)
    from apps.api.services.ingestion import _qdrant_upsert_vectors

    version = SimpleNamespace(
        id=uuid4(),
        tenant_id=uuid4(),
        document_id=uuid4(),
        original_name="demo_prefix_manual.txt",
    )
    n = _qdrant_upsert_vectors(
        version,
        [{"text": "фрагмент", "ordinal": 0, "chunk_id": str(uuid4())}],
        [[0.1, 0.2, 0.3]],
        model_ref="embed-demo",
        collection="chunks_demo",
    )
    assert n == 1
    payload = captured["points"][0].payload
    assert payload["original_name"] == "demo_prefix_manual.txt"
    assert payload["filename_prefix_key"] == "demo_"
    assert captured["index"]["field_name"] == "filename_prefix_key"


def test_upsert_clean_ensures_filename_index(monkeypatch):
    seen: dict = {}

    def _fake_upsert(version, pieces, vectors, **kwargs):
        seen["original_name"] = version.original_name
        seen["collection"] = kwargs.get("collection")
        return len(pieces)

    class _Client:
        def __init__(self, url=None, timeout=None):
            pass

    def _ensure(client, collection):
        seen["ensured"] = collection

    monkeypatch.setattr("apps.api.services.ingestion._qdrant_upsert_vectors", _fake_upsert)
    monkeypatch.setattr("qdrant_client.QdrantClient", _Client)
    monkeypatch.setattr(
        "apps.api.services.qdrant_payload.ensure_filename_payload_index",
        _ensure,
    )
    from apps.api.services.reprocess import _upsert_clean

    version = SimpleNamespace(original_name="demo_prefix_manual.txt", id=uuid4())
    chunk = SimpleNamespace(
        id=uuid4(),
        text="фрагмент",
        ordinal=0,
        metadata_json={},
    )
    n, empty = _upsert_clean(
        version,
        [chunk],
        {"vectors": [[0.2, 0.4]], "model_ref": "embed-demo", "dim": 2},
        new_coll="chunks_demo",
        model_ref="embed-demo",
        expected_dim=2,
    )
    assert n == 1
    assert empty == []
    assert seen["original_name"] == "demo_prefix_manual.txt"
    assert seen["ensured"] == "chunks_demo"


def test_measure_subject_missing_refuses_and_inflected_anchor_keeps():
    question = "Сколько составляет сервисный сбор за оформление пропуска?"
    anchors = question_measure_subject_anchors(question)
    assert anchors
    foreign = "Страховой депозит за хранение составляет 5000 рублей."
    assert measure_subject_unsupported(question, "5000 рублей. [1]", foreign)
    gate = validate_answer(
        "5000 рублей. [1]",
        prompt="q",
        sources=["[1] " + foreign],
        question=question,
        min_support=0.1,
    )
    assert gate.get("refuse") is True

    present = "Сервисного сбора за оформление пропуска составляет 700 рублей."
    assert not measure_subject_unsupported(
        question, "Сервисный сбор составляет 700 рублей. [1]", present
    )
    kept = validate_answer(
        "Сервисный сбор составляет 700 рублей. [1]",
        prompt="q",
        sources=["[1] " + present],
        question=question,
        min_support=0.1,
    )
    assert not kept.get("refuse"), kept


def test_measure_subject_accepts_length_synonym():
    question = "Сколько составляет длина кабеля?"
    blob = "Протяжённость кабеля равна 12 метров."
    assert not measure_subject_unsupported(question, "12 метров. [1]", blob)


def test_strip_leading_round_marker_and_resolve_citations():
    cleaned = post_filter_answer("1\n\n\n\nСрок хранения составляет 30 суток. [1]")
    assert cleaned.startswith("Срок хранения")
    assert not cleaned.startswith("1")

    chunk = SimpleNamespace(
        id=uuid4(),
        document_id=uuid4(),
        version_id=uuid4(),
        text="Срок хранения документов составляет 30 суток.",
        page_start=1,
        section_path=["Хранение"],
        metadata_json={"section": "Хранение"},
    )
    cites = citations_from_packed_chunks(
        [chunk],
        name_by_ver={chunk.version_id: "demo_rules.txt"},
        label_fn=lambda name, preferred_author=None: name,
    )
    assert len(cites) == 1
    assert citation_is_resolved(cites[0])
    assert cites[0]["document"] == "demo_rules.txt"
    assert cites[0]["quote"]
    assert cites[0]["label_index"] == 1
    broken = {"document": None, "quote": "", "label_index": None, "label": 1}
    assert citation_is_resolved(broken) is False

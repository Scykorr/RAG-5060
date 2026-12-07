import pytest
from fastapi.testclient import TestClient

from apps.api.main import app


@pytest.fixture
def client(stub_api_lifespan, monkeypatch):
    monkeypatch.setattr(
        "apps.api.services.capabilities.discover.resolve_llm_backend_status",
        lambda timeout=2.0: {
            "llm_backend": "fastagg",
            "llm_backend_reason": "unit-test stub",
            "warnings": [],
            "ollama_profile_active": False,
            "fastagg_url": "http://127.0.0.1:11435",
        },
    )
    with TestClient(app) as test_client:
        yield test_client


def test_health(client: TestClient, monkeypatch):
    monkeypatch.setattr("apps.api.main._active_collection_name", lambda: "chunks_test")
    monkeypatch.setattr(
        "apps.api.services.capabilities.runtime.get_capabilities_snapshot",
        lambda refresh_if_stale_sec=60.0: {
            "profile": {
                "reachable": True,
                "llm_available": True,
                "embedding_available": False,
                "effective_ctx": 4096,
                "llm_model_ref": "test",
                "embedding_model_ref": None,
                "embedding_status": "assigned",
                "embedding_dim": None,
            },
            "policy": {
                "embedding_mode": "none",
                "vector_rrf_weight": 0.0,
                "answer_strategy_default": "top_k",
                "context_budget_tokens": 3000,
                "policy_version": "l1b-policy-v1",
                "degradation": ["embedding_unavailable"],
            },
        },
    )
    r = client.get("/api/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] in {"ok", "degraded"}
    assert "llm" in body and "embeddings" in body
    assert body["embeddings"]["mode"] == "lexical_only"
    assert "embedding_unavailable" in body["degradation"]


def test_capabilities_endpoint(client: TestClient, monkeypatch):
    monkeypatch.setattr(
        "apps.api.routers.capabilities.refresh_capabilities",
        lambda: None,
    )
    monkeypatch.setattr(
        "apps.api.routers.capabilities.snapshot_for_api",
        lambda: {
            "fingerprint": "abc",
            "roles": {"llm": {"available": True}, "embedding": {"available": False}},
            "policy": {"embedding_mode": "none", "reasons": ["lexical"]},
            "reasons": ["lexical"],
            "degradation": ["embedding_unavailable"],
            "improve_queue": [],
        },
    )
    r = client.get("/api/capabilities")
    assert r.status_code == 200
    assert r.json()["policy"]["embedding_mode"] == "none"

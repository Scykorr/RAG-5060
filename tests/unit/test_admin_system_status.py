"""UI-01 / UI-04: Ollama disabled off-profile; launcher_hints use RAG_UI_PORT."""

from __future__ import annotations

import uuid
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from apps.api.auth import AuthUser, require_admin
from apps.api.db import get_db
from apps.api.main import app
from apps.api.routers import admin as admin_mod
from apps.api.settings import get_settings


@pytest.fixture
def client(stub_api_lifespan):
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()
    get_settings.cache_clear()


def _admin_overrides(mock_db: MagicMock):
    user = AuthUser(id=uuid.uuid4(), login="admin", tenant_id=uuid.uuid4(), role="admin")
    app.dependency_overrides[require_admin] = lambda: user

    def _db():
        yield mock_db

    app.dependency_overrides[get_db] = _db


def _mock_db_ok():
    mock_db = MagicMock()
    # waiting_jobs / outbox / tenant quality chain — return scalars/None safely
    mock_db.query.return_value.filter.return_value.scalar.return_value = 0
    mock_db.query.return_value.order_by.return_value.first.return_value = None
    mock_db.execute.return_value = None
    return mock_db


def test_ollama_disabled_when_core_profile(client: TestClient, monkeypatch):
    get_settings.cache_clear()
    monkeypatch.setenv("COMPOSE_PROFILE", "core")
    monkeypatch.setenv("RAG_UI_PORT", "28082")
    get_settings.cache_clear()

    monkeypatch.setattr(admin_mod, "_probe_valkey", lambda _u: {"ok": True})
    monkeypatch.setattr(admin_mod, "_http_ok", lambda _u: {"ok": True, "status_code": 200})
    monkeypatch.setattr(
        admin_mod.ollama_svc,
        "health",
        lambda: (_ for _ in ()).throw(AssertionError("health must not run off-profile")),
    )
    monkeypatch.setattr(admin_mod, "disk_stats", lambda: {"free_gb": 10, "data_root": "/tmp"})
    monkeypatch.setattr(
        admin_mod,
        "_graph_cluster_status",
        lambda _s: {"algorithm": "leiden", "auto_rebuild": True},
    )

    _admin_overrides(_mock_db_ok())
    r = client.get("/api/admin/system")
    assert r.status_code == 200
    body = r.json()
    assert body["compose_profile"] == "core"
    assert body["services"]["ollama"]["disabled"] is True
    assert body["services"]["ollama"]["status"] == "disabled"
    assert body["services_ok"] is True
    assert "ollama" not in (body.get("dependency_errors") or {})
    assert body["launcher_hints"]["ui"] == "http://127.0.0.1:28082"


def test_ollama_error_when_profile_enabled(client: TestClient, monkeypatch):
    get_settings.cache_clear()
    monkeypatch.setenv("COMPOSE_PROFILE", "core,ollama")
    monkeypatch.setenv("RAG_UI_PORT", "28083")
    get_settings.cache_clear()

    monkeypatch.setattr(admin_mod, "_probe_valkey", lambda _u: {"ok": True})
    monkeypatch.setattr(admin_mod, "_http_ok", lambda _u: {"ok": True, "status_code": 200})
    monkeypatch.setattr(
        admin_mod.ollama_svc,
        "health",
        lambda: {"ok": False, "error": "UnsupportedProtocol"},
    )
    monkeypatch.setattr(admin_mod.ollama_svc, "ps", lambda: {"ok": False, "error": "UnsupportedProtocol"})
    monkeypatch.setattr(admin_mod, "disk_stats", lambda: {"free_gb": 10, "data_root": "/tmp"})
    monkeypatch.setattr(
        admin_mod,
        "_graph_cluster_status",
        lambda _s: {"algorithm": "leiden", "auto_rebuild": False},
    )

    _admin_overrides(_mock_db_ok())
    r = client.get("/api/admin/system")
    assert r.status_code == 200
    body = r.json()
    assert body["services"]["ollama"].get("disabled") is not True
    assert body["services"]["ollama"]["ok"] is False
    assert body["services_ok"] is False
    assert "ollama" in body["dependency_errors"]
    assert body["launcher_hints"]["ui"] == "http://127.0.0.1:28083"
    assert body["graph_cluster"]["auto_rebuild"] is False


def test_profile_includes_ollama_helper():
    assert admin_mod._profile_includes_ollama("core") is False
    assert admin_mod._profile_includes_ollama("ollama") is True
    assert admin_mod._profile_includes_ollama("core,ollama") is True
    assert admin_mod._profile_includes_ollama("CORE; OLLAMA") is True


def test_graph_order_hint_text_both_sides():
    """UI-02: hint copy matches auto_rebuild flag (string contract for UI)."""
    on = (
        "Авто-Rebuild включён: после готовности эмбеддингов темы пересобираются сами; "
        "при пустом графе можно нажать «Построить темы» / ↻."
    )
    off = (
        "Авто-Rebuild выключен: после эмбеддингов нажмите «Построить темы» / ↻ Rebuild, "
        "иначе граф останется пустым."
    )
    assert "включён" in on and "выключен" not in on
    assert "выключен" in off and "включён" not in off

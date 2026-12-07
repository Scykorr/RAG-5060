"""Unit-test fixtures: stub API lifespan so TestClient never hangs on DB/network."""

from __future__ import annotations

from contextlib import asynccontextmanager

import pytest


@asynccontextmanager
async def _noop_lifespan(_app):
    yield


@pytest.fixture
def stub_api_lifespan(monkeypatch):
    """Replace FastAPI lifespan with a no-op (no DB, watchers, or network)."""

    from apps.api.main import app

    monkeypatch.setattr(app.router, "lifespan_context", _noop_lifespan)
    yield


@pytest.fixture
def client(stub_api_lifespan):
    """Shared TestClient with lifespan disabled."""

    from fastapi.testclient import TestClient

    from apps.api.main import app

    with TestClient(app) as test_client:
        yield test_client

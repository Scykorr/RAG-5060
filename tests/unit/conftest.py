"""Unit-test fixtures: stub lifespan/probes; one session TestClient (no thread storms)."""

from __future__ import annotations

import threading
from contextlib import asynccontextmanager
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient


@asynccontextmanager
async def _noop_lifespan(_app):
    yield


_PROBE_LLM = {
    "available": False,
    "model_ref": "unit-test-model",
    "adapter_id": None,
    "effective_ctx": None,
}
_SNAP = {
    "profile": {
        "reachable": True,
        "llm_available": False,
        "embedding_available": False,
        "llm_model_ref": "unit-test-model",
    },
    "policy": {},
    "roles": {"llm": {"model_ref": "unit-test-model"}},
    "probe": {},
}


@pytest.fixture(scope="session", autouse=True)
def _warmup_heavy_imports():
    """Import heavy deps once at session start (avoids mid-suite import stalls/KI)."""
    import numpy  # noqa: F401

    try:
        import qdrant_client  # noqa: F401
    except Exception:  # noqa: BLE001
        pass
    yield


def pytest_collection_modifyitems(items):
    """Run thread-spawning tests before the session TestClient portal starts.

    CPython 3.14 can hang on Thread.start() after Starlette's anyio portal is up.
    """
    early: list = []
    rest: list = []
    for item in items:
        if item.name == "test_generation_semaphore_serializes":
            early.append(item)
        else:
            rest.append(item)
    items[:] = early + rest


@pytest.fixture(scope="session", autouse=True)
def _session_network_stubs():
    """Process-wide stubs so TestClient startup never waits on fastagg probes."""
    with (
        patch(
            "apps.api.services.capabilities.probe.probe_llm",
            lambda profile, timeout=60.0: dict(_PROBE_LLM),
        ),
        patch(
            "apps.api.services.capabilities.probe.probe_embedding",
            lambda profile, timeout=60.0: {"available": False, "dim": None},
        ),
        patch(
            "apps.api.services.capabilities.runtime.refresh_capabilities",
            lambda force_probe=False: dict(_SNAP),
        ),
        patch(
            "apps.api.services.capabilities.runtime.get_capabilities_snapshot",
            lambda refresh_if_stale_sec=30.0: dict(_SNAP),
        ),
        patch(
            "apps.api.services.live_model.live_llm_model_ref",
            lambda fallback=None: "unit-test-model",
        ),
        patch(
            "apps.api.services.graph_topics.live_llm_model_ref",
            lambda fallback=None: "unit-test-model",
        ),
    ):
        yield


@pytest.fixture(scope="session")
def _session_app(_session_network_stubs):
    from apps.api.main import app

    app.router.lifespan_context = _noop_lifespan
    return app


@pytest.fixture(scope="session")
def session_client(_session_app):
    """Single Starlette TestClient for the whole unit session (one anyio portal)."""
    with TestClient(_session_app) as client:
        yield client


@pytest.fixture
def stub_api_lifespan(monkeypatch, _session_app):
    """Per-test lifespan noop + probe stubs (also covered session-wide)."""
    monkeypatch.setattr(_session_app.router, "lifespan_context", _noop_lifespan)
    monkeypatch.setattr(
        "apps.api.services.capabilities.probe.probe_llm",
        lambda profile, timeout=60.0: dict(_PROBE_LLM),
    )
    monkeypatch.setattr(
        "apps.api.services.capabilities.probe.probe_embedding",
        lambda profile, timeout=60.0: {"available": False, "dim": None},
    )
    monkeypatch.setattr(
        "apps.api.services.capabilities.runtime.refresh_capabilities",
        lambda force_probe=False: dict(_SNAP),
    )
    monkeypatch.setattr(
        "apps.api.services.capabilities.runtime.get_capabilities_snapshot",
        lambda refresh_if_stale_sec=30.0: dict(_SNAP),
    )
    monkeypatch.setattr(
        "apps.api.services.live_model.live_llm_model_ref",
        lambda fallback=None: "unit-test-model",
    )
    yield


@pytest.fixture
def client(stub_api_lifespan, session_client):
    """Shared TestClient (session portal) with per-test stub hooks applied."""
    yield session_client


def _asgi_client(app):
    """Compatibility helper for tests that open their own client context."""
    return TestClient(app)


@pytest.fixture(scope="session", autouse=True)
def _assert_no_nondemon_threads_left():
    """Regression: tests must not leave non-daemon threads after the session."""
    import time

    yield
    deadline = time.time() + 5.0
    while time.time() < deadline:
        anyio_workers = [
            t
            for t in threading.enumerate()
            if t.is_alive() and t.name.startswith("AnyIO worker")
        ]
        if not anyio_workers:
            break
        for t in anyio_workers:
            t.join(timeout=0.3)
    leftover = [
        t
        for t in threading.enumerate()
        if t.is_alive()
        and not t.daemon
        and t.name != "MainThread"
        and not t.name.startswith("AnyIO worker")
        and "portal" not in t.name.lower()
    ]
    assert not leftover, (
        "non-daemon threads still alive after unit session: "
        + ", ".join(f"{t.name!r}(ident={t.ident})" for t in leftover)
    )

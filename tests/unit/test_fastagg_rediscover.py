"""R3: fastagg rediscovery candidates without writing rag.env."""

from __future__ import annotations

from apps.api.services.capabilities import discover as disc


def test_fastagg_candidates_include_docker_host():
    cands = disc._fastagg_candidates("http://127.0.0.1:9999")
    assert "http://host.docker.internal:11435" in cands
    assert "http://127.0.0.1:11435" in cands
    # configured rewritten for container
    assert any("9999" in c for c in cands) or "http://127.0.0.1:9999" in cands


def test_rewrite_loopback():
    assert "host.docker.internal" in disc._rewrite_loopback_for_container(
        "http://127.0.0.1:11435"
    )

"""L1b Step 1: adapter resolution + probe helpers (no live aggregator required)."""

from __future__ import annotations

from apps.api.services.capabilities.adapters import resolve_adapter
from apps.api.services.capabilities.probe import _vector_stats


def test_adapter_fallback_generic():
    a = resolve_adapter("totally-unknown-model-xyz")
    assert a["id"] == "generic"
    assert a["prefer_chat_messages"] is True
    assert a["think_default"] is False


def test_adapter_qwen_family_by_ref_substring():
    a = resolve_adapter("qwen3-4b-Q4_K_M.gguf")
    assert a["id"] == "qwen-family"
    assert a["supports_think_flag"] is True
    assert any("think" in p[0] for p in a["reasoning_tag_pairs"])


def test_vector_stats_detects_zeros_and_norm():
    z = _vector_stats([0.0, 0.0, 0.0])
    assert z["zero"] is True
    assert z["dim"] == 3
    u = _vector_stats([1.0, 0.0, 0.0])
    assert u["zero"] is False
    assert abs(u["norm"] - 1.0) < 1e-6
    assert u["normalized_unit"] is True

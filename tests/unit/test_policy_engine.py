"""L1b Step 0: policy chooses mechanisms from resource profile, not model names."""

from __future__ import annotations

from apps.api.services.capabilities.policy import choose_policy


def test_no_embedding_means_lexical_only():
    d = choose_policy(
        {
            "reachable": True,
            "llm_available": True,
            "embedding_available": False,
            "reranker_available": False,
            "effective_ctx": 4096,
            "queue_free_slots": 1,
            "node_count": 1,
        }
    )
    assert d.embedding_mode == "none"
    assert d.vector_rrf_weight == 0.0
    assert d.lexical_rrf_weight == 1.0
    assert d.allow_dense_index is False
    assert "embedding_unavailable" in d.degradation
    assert d.answer_strategy_default == "top_k"
    assert any("lexical" in r.lower() or "vector_rrf_weight=0" in r for r in d.reasons)


def test_embedding_enables_hybrid():
    d = choose_policy(
        {
            "reachable": True,
            "llm_available": True,
            "embedding_available": True,
            "reranker_available": False,
            "effective_ctx": 4096,
            "embedding_dim": 1024,
            "queue_free_slots": 2,
            "node_count": 1,
        }
    )
    assert d.embedding_mode == "remote"
    assert d.vector_rrf_weight > 0
    assert d.allow_dense_index is True
    assert d.rerank_mode == "heuristic"


def test_cluster_3x16gb_selects_heavier_mechanisms():
    """Mock: 3 nodes × 16 GB VRAM → heavier strategy/parallelism (Step 0 matrix item)."""
    d = choose_policy(
        {
            "reachable": True,
            "llm_available": True,
            "embedding_available": True,
            "reranker_available": True,
            "effective_ctx": 8192,
            "embedding_dim": 1024,
            "queue_free_slots": 4,
            "node_count": 3,
            "total_vram_gb": 48.0,
        }
    )
    assert d.embedding_mode == "remote"
    assert d.rerank_mode == "model"
    assert d.answer_strategy_default in {"map_reduce", "hierarchical"}
    assert d.slice4_depth == "full"
    assert d.index_parallelism >= 2
    # Embed batches stay small (CPU llama.cpp); heavy VRAM only lifts floor to 8.
    assert d.index_batch_size >= 8
    assert any("node_count" in r for r in d.reasons)


def test_budget_formula_uses_effective_ctx():
    d = choose_policy(
        {
            "reachable": True,
            "llm_available": True,
            "embedding_available": False,
            "reranker_available": False,
            "effective_ctx": 4096,
            "queue_free_slots": 1,
            "node_count": 1,
        }
    )
    # Prompt share ~6000/8192 of ctx, answer≤1024, safety≥12% — excerpts ≤ that remainder.
    assert d.answer_reserve_tokens <= 1024
    assert d.context_budget_tokens >= 256
    assert d.context_budget_tokens <= int(4096 * 6000 / 8192)


def test_budget_scales_with_8192_and_other_ctx():
    d8 = choose_policy(
        {
            "reachable": True,
            "llm_available": True,
            "embedding_available": True,
            "reranker_available": False,
            "effective_ctx": 8192,
            "queue_free_slots": 1,
            "node_count": 1,
        }
    )
    d4 = choose_policy(
        {
            "reachable": True,
            "llm_available": True,
            "embedding_available": True,
            "reranker_available": False,
            "effective_ctx": 4096,
            "queue_free_slots": 1,
            "node_count": 1,
        }
    )
    assert d8.answer_reserve_tokens <= 1024
    assert d8.context_budget_tokens <= 6000
    assert d4.context_budget_tokens < d8.context_budget_tokens
    # Unknown ctx falls back to 8192 (aggregator guidance), not 4096.
    d_unk = choose_policy(
        {
            "reachable": True,
            "llm_available": True,
            "embedding_available": False,
            "reranker_available": False,
            "effective_ctx": None,
            "queue_free_slots": 1,
            "node_count": 1,
        }
    )
    assert d_unk.context_budget_tokens == d8.context_budget_tokens

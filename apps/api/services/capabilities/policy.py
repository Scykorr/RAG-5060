"""Declarative policy engine — thresholds/formulas, not model-name ifs."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass
class PolicyDecision:
    embedding_mode: str  # none | remote
    vector_rrf_weight: float
    lexical_rrf_weight: float
    rerank_mode: str  # none | heuristic | model
    context_budget_tokens: int
    answer_reserve_tokens: int
    system_reserve_tokens: int
    answer_strategy_default: str  # top_k | map_reduce | hierarchical
    retrieve_limit: int
    retrieve_scan: int
    index_batch_size: int
    index_parallelism: int
    slice4_depth: str  # off | light | full
    allow_dense_index: bool
    # Generation quality thresholds — not model-name branches
    copy_ngram_size: int = 10
    copy_overlap_ratio: float = 0.55
    min_support_ratio: float = 0.3
    # L1f: anti-repeat + citation hygiene (applied when backend advertises support)
    sentence_dedup_overlap: float = 0.72
    sentence_dedup_ngram: int = 4
    max_citations_per_sentence: int = 2
    citation_token_overlap_min: float = 0.12
    repeat_penalty: float = 1.15
    frequency_penalty: float = 0.35
    generation_stop_sequences: list[str] = field(
        default_factory=lambda: [
            "\n\nВопрос:",
            "\nUser:",
            "\nAssistant:",
            "<|im_start|>",
            "[n]",
            "[N]",
            " Ссылка.",
        ]
    )
    rag_system_prompt: str = (
        "Отвечай по-русски своими словами по нумерованным выдержкам. "
        "В конце предложения ставь номер выдержки в квадратных скобках (например 1). "
        "Без повторов, без копирования и без продолжения текста источников. "
        "Если факта нет — напиши: не найдено в документах."
    )
    # Min fraction of sentences that must be grounded; below → refuse / extractive.
    min_grounded_sentence_ratio: float = 0.5
    sentence_support_token_min: float = 0.15
    # Candidates per channel before RRF/rerank relative to retrieve_limit (2–8).
    retrieve_pool_mult: int = 4
    # Soft cap of chunks from one document in final diversified list.
    max_chunks_per_document: int = 3
    degradation: list[str] = field(default_factory=list)
    reasons: list[str] = field(default_factory=list)
    policy_version: str = "l1g-policy-v1"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


# Declarative thresholds (tuned for laptop + cluster growth; formulas use profile fields).
_THRESHOLDS = {
    "ctx_map_reduce_min": 8192,
    "ctx_hierarchical_min": 16384,
    "vram_heavy_gb": 24.0,
    "nodes_heavy": 3,
    "answer_reserve_ratio": 0.15,
    "answer_reserve_cap": 1024,
    "prompt_share_num": 6000,
    "prompt_share_den": 8192,
    "safety_ratio": 0.12,
    "system_reserve_floor": 256,
    "system_reserve_ratio": 0.08,
    "default_ctx_if_unknown": 8192,  # fastagg fallback when /api/show unavailable
    "retrieve_limit_floor": 4,
    "retrieve_limit_ceil": 24,
    "scan_floor": 400,
    "scan_ceil": 4000,
    # Pool ≈4× top-k: hybrid recall without oversized CPU rerank (30–50 cands ok on laptop).
    "retrieve_pool_mult_default": 4,
    # Mixed corpora: one doc must not fill the whole top-k.
    "max_chunks_per_document_default": 3,
}


def _budget(effective_ctx: int) -> tuple[int, int, int]:
    """Excerpts budget from live ctx: ≤~6000/8192 share, answer≤1024, safety≥12%."""
    from apps.api.services.token_budget import compute_prompt_budget

    caps = compute_prompt_budget(effective_ctx)
    return caps["excerpts_budget"], caps["answer_reserve"], caps["system_reserve"]


def _parallelism(free_slots: int, node_count: int) -> int:
    """parallelism = f(free queue slots, nodes); MVP caps at 1 LLM generation."""
    # Indexing/analysis can be >1 when free slots allow; generation stays 1 elsewhere.
    base = max(1, min(4, free_slots))
    if node_count >= _THRESHOLDS["nodes_heavy"]:
        base = min(8, base * 2)
    return base


def choose_policy(profile: dict[str, Any]) -> PolicyDecision:
    reasons: list[str] = []
    degradation: list[str] = []

    reachable = bool(profile.get("reachable"))
    llm_ok = bool(profile.get("llm_available"))
    emb_ok = bool(profile.get("embedding_available"))
    rer_ok = bool(profile.get("reranker_available"))
    ctx = profile.get("effective_ctx")
    if not isinstance(ctx, int) or ctx <= 0:
        ctx = int(_THRESHOLDS["default_ctx_if_unknown"])
        reasons.append(f"effective_ctx unknown → default {ctx}")
    else:
        reasons.append(f"effective_ctx={ctx} from aggregator health")

    budget, answer_r, system_r = _budget(ctx)
    reasons.append(f"context_budget={budget} (ctx−answer{answer_r}−system{system_r})")

    if not reachable:
        degradation.append("aggregator_unreachable")
        reasons.append("aggregator unreachable → lexical-only, no generation guarantee")
    if not llm_ok:
        degradation.append("llm_unavailable")
        reasons.append("llm role unavailable → answers may be extractive-only / error")
    if not emb_ok:
        degradation.append("embedding_unavailable")
        reasons.append("embedding role unavailable → lexical-only retrieval, vector_rrf_weight=0")

    embedding_mode = "remote" if emb_ok else "none"
    vector_w = 0.55 if emb_ok else 0.0
    lexical_w = 1.0 - vector_w if emb_ok else 1.0
    if emb_ok:
        reasons.append("embedding available → hybrid RRF with vector weight 0.55")
    else:
        reasons.append("no embedding → RRF lexical weight 1.0")

    if rer_ok:
        rerank_mode = "model"
        reasons.append("reranker available → model rerank")
    else:
        rerank_mode = "heuristic"
        reasons.append("no reranker → heuristic term/title coverage")

    # Answer strategy by context size (not by model name)
    if ctx >= _THRESHOLDS["ctx_hierarchical_min"]:
        strategy = "hierarchical"
        reasons.append(f"ctx>={_THRESHOLDS['ctx_hierarchical_min']} → hierarchical summaries")
    elif ctx >= _THRESHOLDS["ctx_map_reduce_min"]:
        strategy = "map_reduce"
        reasons.append(f"ctx>={_THRESHOLDS['ctx_map_reduce_min']} → map_reduce for summarize/overview")
    else:
        strategy = "top_k"
        reasons.append(f"ctx<{_THRESHOLDS['ctx_map_reduce_min']} → top_k within budget")

    # Retrieve sizing from budget (approx 4 chars/token for RU)
    chars_budget = budget * 4
    retrieve_limit = max(
        int(_THRESHOLDS["retrieve_limit_floor"]),
        min(int(_THRESHOLDS["retrieve_limit_ceil"]), max(4, chars_budget // 1200)),
    )
    retrieve_scan = max(
        int(_THRESHOLDS["scan_floor"]),
        min(int(_THRESHOLDS["scan_ceil"]), retrieve_limit * 80),
    )
    pool_mult = int(_THRESHOLDS["retrieve_pool_mult_default"])
    max_per_doc = int(_THRESHOLDS["max_chunks_per_document_default"])
    reasons.append(f"retrieve_limit={retrieve_limit}, scan={retrieve_scan} from budget")
    reasons.append(f"retrieve_pool_mult={pool_mult}, max_chunks_per_document={max_per_doc}")

    free_slots = int(profile.get("queue_free_slots") or 1)
    node_count = int(profile.get("node_count") or 1)
    total_vram = profile.get("total_vram_gb")
    parallelism = _parallelism(free_slots, node_count)
    # Embed batches 16–32 (≤512 tok/text); generation concurrency stays 1 elsewhere.
    batch = 16 if emb_ok else 0
    if isinstance(total_vram, (int, float)) and total_vram >= _THRESHOLDS["vram_heavy_gb"]:
        batch = 32
        reasons.append(f"total_vram_gb>={_THRESHOLDS['vram_heavy_gb']} → embed batch 32")
    elif emb_ok:
        reasons.append("embedding available → embed batch 16 (CPU-safe floor)")
    if node_count >= _THRESHOLDS["nodes_heavy"]:
        reasons.append(f"node_count>={_THRESHOLDS['nodes_heavy']} → heavier mechanisms enabled")
        if strategy == "top_k" and ctx >= 4096:
            strategy = "map_reduce"
            reasons.append("multi-node cluster upgrades strategy toward map_reduce")

    # Slice 4 depth
    if not llm_ok:
        slice4 = "off"
        reasons.append("slice4 off (no llm)")
    elif node_count >= _THRESHOLDS["nodes_heavy"] and (
        isinstance(total_vram, (int, float)) and total_vram >= _THRESHOLDS["vram_heavy_gb"]
    ):
        slice4 = "full"
        reasons.append("slice4 full (multi-node + VRAM)")
    elif llm_ok and ctx >= 4096:
        slice4 = "light"
        reasons.append("slice4 light")
    else:
        slice4 = "off"
        reasons.append("slice4 off (small ctx)")

    reasons.append("generation copy_ngram/overlap + min_support from policy thresholds")
    reasons.append(
        "l1f anti-repeat: sentence_dedup + citation align; "
        f"repeat_penalty/frequency_penalty when probe supports; num_predict≤{answer_r}"
    )
    return PolicyDecision(
        embedding_mode=embedding_mode,
        vector_rrf_weight=vector_w,
        lexical_rrf_weight=lexical_w,
        rerank_mode=rerank_mode,
        context_budget_tokens=budget,
        answer_reserve_tokens=answer_r,
        system_reserve_tokens=system_r,
        answer_strategy_default=strategy,
        retrieve_limit=retrieve_limit,
        retrieve_scan=retrieve_scan,
        retrieve_pool_mult=pool_mult,
        max_chunks_per_document=max_per_doc,
        index_batch_size=batch,
        index_parallelism=parallelism,
        slice4_depth=slice4,
        allow_dense_index=emb_ok,
        degradation=degradation,
        reasons=reasons,
    )

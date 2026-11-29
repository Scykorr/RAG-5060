"""Known LLM/embedder adapter hints — keyed by opaque capability flags, not pipeline ifs.

Pipeline code must only consume CapabilityProbe / PolicyDecision fields.
"""

from __future__ import annotations

from typing import Any

# Generic fallback when no adapter matches.
_FALLBACK: dict[str, Any] = {
    "id": "generic",
    "prefer_chat_messages": True,
    "supports_think_flag": True,
    "think_default": False,
    "strip_reasoning_tags": True,
    "reasoning_tag_pairs": [("<think>", "</think>"), ("<reasoning>", "</reasoning>")],
    "default_stops": ["</s>", "<|im_end|>", "<|endoftext|>"],
    "chars_per_token_est": 4.0,
}

# Optional known adapters: match on substrings in model_ref (opaque storage only).
_KNOWN: list[dict[str, Any]] = [
    {
        "id": "qwen-family",
        "match": ["qwen"],
        "prefer_chat_messages": True,
        "supports_think_flag": True,
        "think_default": False,
        "strip_reasoning_tags": True,
        "reasoning_tag_pairs": [("<think>", "</think>")],
        "default_stops": ["<|im_end|>", "<|endoftext|>", "</s>"],
        "chars_per_token_est": 3.5,
    },
    {
        "id": "llama-family",
        "match": ["llama", "meta-llama"],
        "prefer_chat_messages": True,
        "supports_think_flag": False,
        "think_default": False,
        "strip_reasoning_tags": False,
        "reasoning_tag_pairs": [],
        "default_stops": ["</s>", "<|eot_id|>"],
        "chars_per_token_est": 4.0,
    },
]


def resolve_adapter(model_ref: str | None) -> dict[str, Any]:
    ref = (model_ref or "").lower()
    for row in _KNOWN:
        if any(m in ref for m in row.get("match") or []):
            out = {k: v for k, v in row.items() if k != "match"}
            return out
    return dict(_FALLBACK)

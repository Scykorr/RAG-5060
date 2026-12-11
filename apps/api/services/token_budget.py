"""Conservative token budget for RAG → fastagg (no extra deps).

Prompt share tracks ~6000/8192 of the live context_length; answer reserve ≤1024.
"""

from __future__ import annotations

import re
import threading
import time
from typing import Any

# Recommended share from aggregator guidance (scale with live ctx).
_PROMPT_SHARE_NUM = 6000
_PROMPT_SHARE_DEN = 8192
_DEFAULT_CTX = 8192
_MAX_ANSWER = 1024
# Floors/ceils for fragment packing — scaled by ctx in compute_prompt_budget.
_MIN_FRAGMENTS = 2
_MAX_FRAGMENTS = 8
_MIN_FRAGMENT_TOKENS = 280
_MAX_FRAGMENT_TOKENS = 1000
_SAFETY_RATIO = 0.12
_CTX_CACHE_TTL_SEC = 300.0
# Answer reserve: 12–18% of window, clamped (small ctx keeps headroom for excerpts).
_ANSWER_RATIO = 0.15
_ANSWER_FLOOR = 128
_ANSWER_CEIL = 1024

_ctx_lock = threading.Lock()
_ctx_cache: dict[str, Any] = {"value": None, "at": 0.0, "source": "unset"}


class LLMCallError(Exception):
    """Typed LLM failure so chat/judge can show an honest message."""

    def __init__(
        self,
        message: str,
        *,
        kind: str,
        status_code: int | None = None,
        prompt_tokens: int | None = None,
        prompt_limit: int | None = None,
        retries: int = 0,
        detail: str | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.kind = kind  # context_overflow | busy_429 | restarting | unavailable | embedding_node
        self.status_code = status_code
        self.prompt_tokens = prompt_tokens
        self.prompt_limit = prompt_limit
        self.retries = retries
        self.detail = detail

    def as_meta(self) -> dict[str, Any]:
        return {
            "llm_error_kind": self.kind,
            "prompt_tokens": self.prompt_tokens,
            "prompt_limit": self.prompt_limit,
            "retries": self.retries,
            "detail": self.detail,
            "message": self.message,
        }


def estimate_tokens(text: str, *, chars_per_token: float | None = None) -> int:
    """Conservative estimate for Russian / mixed text (never under-count)."""

    t = text or ""
    if not t:
        return 0
    # Cyrillic often ≈ 2–3 chars/token; take the stricter of char and word heuristics.
    cpt = float(chars_per_token) if chars_per_token and chars_per_token > 0 else 2.5
    by_chars = int(len(t) / max(1.0, cpt))
    words = re.findall(r"\S+", t)
    by_words = int(len(words) * 1.35)  # BPE often splits RU stems
    return max(1, by_chars, by_words)


def clip_text_to_tokens(text: str, max_tokens: int) -> str:
    """Trim on paragraph/sentence boundary when over budget."""

    t = (text or "").strip()
    if not t or estimate_tokens(t) <= max_tokens:
        return t
    # Hard char ceiling from conservative cpt=2.5
    hard = max(80, int(max_tokens * 2.5))
    cut = t[:hard]
    # Prefer paragraph, then sentence
    for sep in ("\n\n", "\n", ". ", "! ", "? ", "; "):
        idx = cut.rfind(sep)
        if idx >= max(40, hard // 4):
            cut = cut[: idx + (0 if sep.startswith("\n") else len(sep))].rstrip()
            break
    if estimate_tokens(cut) > max_tokens:
        # Final squeeze by chars
        while cut and estimate_tokens(cut) > max_tokens:
            cut = cut[: max(0, len(cut) - 40)].rstrip()
    return cut.rstrip() + ("…" if cut != t else "")


def compute_prompt_budget(
    context_length: int,
    *,
    answer_reserve: int | None = None,
    system_reserve: int | None = None,
) -> dict[str, int]:
    """Return prompt/excerpts/answer budgets from live context_length.

    Fragment count/size scale with window so ctx 2048 still keeps most tokens for
    excerpts; larger windows allow more/longer fragments. No model-name branches.
    """

    ctx = int(context_length) if context_length and int(context_length) > 0 else _DEFAULT_CTX
    if answer_reserve is not None:
        answer = int(answer_reserve)
    else:
        answer = int(ctx * _ANSWER_RATIO)
    answer = max(_ANSWER_FLOOR, min(_ANSWER_CEIL, answer))
    # Tiny windows: prefer excerpts over a fat answer reserve
    if ctx <= 2048:
        answer = min(answer, max(_ANSWER_FLOOR, int(ctx * 0.12)))
    safety = max(128 if ctx <= 2048 else 256, int(ctx * _SAFETY_RATIO))
    system = max(128 if ctx <= 2048 else 256, int(system_reserve) if system_reserve else int(ctx * 0.08))
    if ctx <= 2048:
        system = min(system, 200)
    share = max(256, int(ctx * _PROMPT_SHARE_NUM / _PROMPT_SHARE_DEN))
    prompt_limit = min(share, max(256, ctx - answer - safety))
    # Excerpts get what remains after system+question reserve.
    question_reserve = 80 if ctx <= 2048 else 120
    excerpts = max(200 if ctx <= 2048 else 256, prompt_limit - system - question_reserve)
    # Scale fragments: ~1 per 700 excerpt tokens, clamped 2–8; each fragment ≤ excerpts/2.
    max_fragments = max(_MIN_FRAGMENTS, min(_MAX_FRAGMENTS, max(2, excerpts // 700 + 1)))
    max_fragment_tokens = max(
        _MIN_FRAGMENT_TOKENS,
        min(_MAX_FRAGMENT_TOKENS, max(_MIN_FRAGMENT_TOKENS, excerpts // max(1, max_fragments))),
    )
    return {
        "context_length": ctx,
        "prompt_limit": prompt_limit,
        "excerpts_budget": excerpts,
        "answer_reserve": answer,
        "system_reserve": system,
        "safety": safety,
        "max_fragments": int(max_fragments),
        "max_fragment_tokens": int(max_fragment_tokens),
    }


def invalidate_context_cache() -> None:
    with _ctx_lock:
        _ctx_cache["value"] = None
        _ctx_cache["at"] = 0.0
        _ctx_cache["source"] = "invalidated"


def resolve_context_length(
    *,
    probe_ctx: int | None = None,
    fallback: int = _DEFAULT_CTX,
    force_refresh: bool = False,
    fetch_show: bool = False,
    base_url: str | None = None,
) -> tuple[int, str]:
    """Resolve live context_length with a short TTL cache.

    Prefer probe/show; fallback 8192 when unavailable (not the settings default 4096).
    """

    now = time.time()
    with _ctx_lock:
        cached = _ctx_cache.get("value")
        at = float(_ctx_cache.get("at") or 0.0)
        if (
            not force_refresh
            and isinstance(cached, int)
            and cached > 0
            and (now - at) < _CTX_CACHE_TTL_SEC
        ):
            return cached, str(_ctx_cache.get("source") or "cache")

    if fetch_show and base_url:
        try:
            import httpx

            with httpx.Client(timeout=8.0) as client:
                r = client.post(f"{base_url.rstrip('/')}/api/show", json={"model": "fastagg"})
                if r.status_code < 400:
                    body = r.json() if r.content else {}
                    ctx = body.get("context_length") or body.get("effective_ctx")
                    if isinstance(ctx, (int, float)) and int(ctx) > 0:
                        val = int(ctx)
                        with _ctx_lock:
                            _ctx_cache.update({"value": val, "at": now, "source": "api_show"})
                        return val, "api_show"
        except Exception:  # noqa: BLE001
            pass

    if isinstance(probe_ctx, int) and probe_ctx > 0:
        with _ctx_lock:
            _ctx_cache.update({"value": probe_ctx, "at": now, "source": "probe"})
        return probe_ctx, "probe"

    fb = int(fallback) if fallback and int(fallback) > 0 else _DEFAULT_CTX
    with _ctx_lock:
        _ctx_cache.update({"value": fb, "at": now, "source": "fallback"})
    return fb, "fallback"


def is_context_overflow_body(text: str | None) -> bool:
    t = (text or "").lower()
    if not t:
        return False
    markers = (
        "exceeds the available context size",
        "available context size",
        "context size",
        "context length",
        "too many tokens",
        "n_keep",
        "llama-server ответил 400",
        "ответил 400",
    )
    return any(m in t for m in markers) or ("context" in t and ("overflow" in t or "exceed" in t))


def parse_retry_after(headers: Any) -> float | None:
    if headers is None:
        return None
    try:
        raw = headers.get("Retry-After") or headers.get("retry-after")
    except Exception:  # noqa: BLE001
        return None
    if raw is None:
        return None
    try:
        return max(0.0, float(raw))
    except (TypeError, ValueError):
        return None

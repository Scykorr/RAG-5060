"""Model-agnostic LLM calls via capability probe (L1b Step 5)."""

from __future__ import annotations

import re
import time
from typing import Any

import httpx
import structlog

from apps.api.services.capabilities.discover import fastagg_base_url
from apps.api.services.capabilities.runtime import get_capabilities_snapshot
from apps.api.settings import get_settings

log = structlog.get_logger()


def _probe_llm() -> dict[str, Any]:
    snap = get_capabilities_snapshot(refresh_if_stale_sec=60.0)
    return (snap.get("probe") or {}).get("llm") or {}


def _policy() -> dict[str, Any]:
    snap = get_capabilities_snapshot(refresh_if_stale_sec=60.0)
    return snap.get("policy") or {}


def strip_reasoning(text: str, tag_pairs: list | None = None) -> str:
    out = text or ""
    pairs = tag_pairs or [("<think>", "</think>"), ("<reasoning>", "</reasoning>")]
    for a, b in pairs:
        out = re.sub(re.escape(a) + r"[\s\S]*?" + re.escape(b), "", out, flags=re.I)
    # Leading orphan think dumps
    out = re.sub(r"^\s*(okay,|well,|let me think)[\s\S]{0,400}?\n\n", "", out, flags=re.I)
    return out.strip()


def pack_sources_for_budget(
    chunks: list[Any],
    *,
    budget_tokens: int,
    chars_per_token: float = 4.0,
    filenames: dict | None = None,
) -> list[str]:
    """Fit numbered sources into token budget (not a fixed char slice alone)."""

    budget_chars = max(400, int(budget_tokens * chars_per_token))
    out: list[str] = []
    used = 0
    for i, ch in enumerate(chunks, start=1):
        name = ""
        if filenames and getattr(ch, "version_id", None) in filenames:
            name = filenames[ch.version_id]
        header = f"[{i}]"
        if name:
            header += f" ({name})"
        body = (getattr(ch, "text", None) or str(ch))[:1200]
        block = f"{header} {body}"
        if used + len(block) > budget_chars and out:
            break
        out.append(block)
        used += len(block)
    return out


def estimate_tokens(text: str, chars_per_token: float = 3.5) -> int:
    return max(1, int(len(text or "") / max(1.0, chars_per_token)))


def fit_to_budget(prompt: str) -> str:
    """Never send more characters than the probed context budget allows."""

    probe = _probe_llm()
    policy = _policy()
    budget = int(policy.get("context_budget_tokens") or probe.get("effective_ctx") or 2048)
    cpt = float(probe.get("chars_per_token_est") or 3.5)
    cap = max(400, int(budget * cpt))
    if len(prompt) <= cap:
        return prompt
    log.info("llm_prompt_clamped", tokens_est=estimate_tokens(prompt, cpt), budget=budget)
    return prompt[:cap].rstrip() + "\n…"


def generate(
    prompt: str,
    model: str | None = None,
    *,
    think: bool = False,
    max_retries: int = 3,
) -> str:
    """Chat/messages if supported, else /api/generate. Retries 503 with backoff."""

    prompt = fit_to_budget(prompt)
    settings = get_settings()
    base = fastagg_base_url() or settings.ollama_host.rstrip("/")
    probe = _probe_llm()
    model_ref = model or probe.get("model_ref") or settings.ollama_model
    prefer_chat = bool(probe.get("prefer_chat_messages", True)) and probe.get("supports_chat_messages") is not False
    stops = list(probe.get("stop_sequences") or [])
    ctx = int(probe.get("effective_ctx") or _policy().get("context_budget_tokens") or settings.ollama_context_length)
    think_flag = bool(think) if probe.get("supports_think_flag") else False
    # Always prefer think off for RAG unless caller forces True
    if not think:
        think_flag = False

    last_err: Exception | None = None
    for attempt in range(max_retries):
        try:
            with httpx.Client(timeout=300.0) as client:
                if prefer_chat:
                    payload = {
                        "model": model_ref,
                        "messages": [{"role": "user", "content": prompt}],
                        "stream": False,
                        "think": think_flag,
                        "options": {"num_ctx": ctx, "stop": stops[:8]},
                    }
                    r = client.post(f"{base}/api/chat", json=payload)
                    if r.status_code == 404:
                        prefer_chat = False
                    else:
                        r.raise_for_status()
                        body = r.json()
                        msg = body.get("message") or {}
                        text = msg.get("content") if isinstance(msg, dict) else ""
                        text = strip_reasoning(text or "", probe.get("reasoning_tag_pairs"))
                        return text

                payload = {
                    "model": model_ref,
                    "prompt": prompt,
                    "stream": False,
                    "think": think_flag,
                    "options": {"num_ctx": ctx, "stop": stops[:8]},
                }
                r = client.post(f"{base}/api/generate", json=payload)
                r.raise_for_status()
                text = r.json().get("response", "")
                return strip_reasoning(text or "", probe.get("reasoning_tag_pairs"))
        except httpx.HTTPStatusError as exc:
            last_err = exc
            code = exc.response.status_code if exc.response is not None else 0
            if code in {503, 429, 502} and attempt + 1 < max_retries:
                # Queue busy: backoff. Overflow: shrink and retry instead of failing.
                prompt = fit_to_budget(prompt[: max(400, len(prompt) // 2)])
                time.sleep(0.6 * (2**attempt))
                continue
            raise
        except Exception as exc:  # noqa: BLE001
            last_err = exc
            if attempt + 1 < max_retries:
                time.sleep(0.6 * (2**attempt))
                continue
            raise
    if last_err:
        raise last_err
    return ""

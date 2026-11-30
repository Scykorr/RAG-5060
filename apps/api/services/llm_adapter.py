"""Model-agnostic LLM calls via capability probe (L1d chat-format)."""

from __future__ import annotations

import re
import time
from typing import Any

import httpx
import structlog

from apps.api.services.answer_guard import post_filter_answer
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
    out = re.sub(r"^\s*(okay,|well,|let me think)[\s\S]{0,400}?\n\n", "", out, flags=re.I)
    return out.strip()


def pack_sources_for_budget(
    chunks: list[Any],
    *,
    budget_tokens: int,
    chars_per_token: float = 4.0,
    filenames: dict | None = None,
) -> list[str]:
    """Fit numbered excerpts with author/title labels into the token budget."""

    from apps.api.services.answer_guard import source_label_from_filename

    budget_chars = max(400, int(budget_tokens * chars_per_token))
    out: list[str] = []
    used = 0
    for i, ch in enumerate(chunks, start=1):
        name = ""
        if filenames and getattr(ch, "version_id", None) in filenames:
            name = filenames[ch.version_id]
        pref = None
        md = getattr(ch, "metadata_json", None)
        if isinstance(md, dict):
            pref = md.get("preferred_author_key")
        label = source_label_from_filename(name, preferred_author=pref) if name else ""
        header = f"[{i}]"
        if label:
            header += f" {label}"
        elif name:
            header += f" ({name})"
        body = (getattr(ch, "text", None) or str(ch)).strip()
        # Drop ingest banners from the excerpt shown to the model
        lines = [ln for ln in body.splitlines() if ln.strip()]
        while lines and (
            lines[0].lstrip().startswith("#")
            or re.search(r"автор:|источник:|wikisource|произведение|жанр:", lines[0], flags=re.I)
        ):
            lines.pop(0)
        body = "\n".join(lines).strip()[:1100]
        block = f"{header}\n{body}"
        if used + len(block) > budget_chars and out:
            break
        out.append(block)
        used += len(block)
    return out


def estimate_tokens(text: str, chars_per_token: float = 3.5) -> int:
    return max(1, int(len(text or "") / max(1.0, chars_per_token)))


def fit_to_budget(prompt: str) -> str:
    probe = _probe_llm()
    policy = _policy()
    budget = int(policy.get("context_budget_tokens") or probe.get("effective_ctx") or 2048)
    cpt = float(probe.get("chars_per_token_est") or 3.5)
    cap = max(400, int(budget * cpt))
    if len(prompt) <= cap:
        return prompt
    log.info("llm_prompt_clamped", tokens_est=estimate_tokens(prompt, cpt), budget=budget)
    return prompt[:cap].rstrip() + "\n…"


def _system_prompt(*, strict: bool = False) -> str:
    pol = _policy()
    base = str(
        pol.get("rag_system_prompt")
        or (
            "Ты локальный RAG-ассистент. Отвечай своими словами по источникам на русском. "
            "Ставь ссылки [n]. Не продолжай текст источников."
        )
    )
    if strict:
        base += (
            " Строго: запрещено копировать и продолжать фразы из выдержек; "
            "только краткий ответ своими словами или «не найдено в документах»."
        )
    probe = _probe_llm()
    # Capability-driven thinking off (no model-name branch): append /no_think when think flag exists.
    if probe.get("supports_think_flag") and not bool(probe.get("think_default")):
        if "/no_think" not in base:
            base = base.rstrip() + "\n/no_think"
    return base


def build_user_message(question: str, numbered_sources: list[str]) -> str:
    excerpts = "\n\n".join(numbered_sources)
    return (
        "Выдержки из документов (нумерованные):\n"
        f"{excerpts}\n\n"
        f"Вопрос:\n{question}"
    )


def generate(
    prompt: str,
    model: str | None = None,
    *,
    think: bool = False,
    max_retries: int = 3,
) -> str:
    """Legacy single-string entry: treat whole prompt as user content with default system."""

    result = generate_rag(question=prompt, numbered_sources=[], model=model, think=think, max_retries=max_retries, legacy_user_blob=prompt)
    return result.get("text") or ""


def generate_rag(
    *,
    question: str,
    numbered_sources: list[str],
    model: str | None = None,
    think: bool = False,
    strict: bool = False,
    max_retries: int = 3,
    legacy_user_blob: str | None = None,
) -> dict[str, Any]:
    """Chat-format generation driven by capability probe (system + excerpts + question last)."""

    settings = get_settings()
    base = fastagg_base_url() or settings.ollama_host.rstrip("/")
    probe = _probe_llm()
    model_ref = model or probe.get("model_ref") or settings.ollama_model
    prefer_chat = bool(probe.get("prefer_chat_messages", True)) and probe.get("supports_chat_messages") is not False
    stops = list(probe.get("stop_sequences") or [])
    ctx = int(probe.get("effective_ctx") or _policy().get("context_budget_tokens") or settings.ollama_context_length)
    think_flag = False if not think else bool(probe.get("supports_think_flag"))

    system = _system_prompt(strict=strict)
    if legacy_user_blob is not None and not numbered_sources:
        user = fit_to_budget(legacy_user_blob)
    else:
        user = fit_to_budget(build_user_message(question, numbered_sources))

    messages = [
        {"role": "system", "content": system},
        {"role": "user", "content": user},
    ]
    out: dict[str, Any] = {
        "ok": False,
        "text": "",
        "raw": "",
        "endpoint": None,
        "request": {"model": model_ref, "messages": messages, "think": think_flag},
    }

    last_err: Exception | None = None
    for attempt in range(max_retries):
        try:
            with httpx.Client(timeout=300.0) as client:
                text = ""
                endpoint = None
                if prefer_chat:
                    payload: dict[str, Any] = {
                        "model": model_ref,
                        "messages": messages,
                        "stream": False,
                        "think": think_flag,
                        "options": {"num_ctx": ctx, "stop": stops[:8]},
                    }
                    # Optional OpenAI-style kwargs when the probe advertises think support
                    if probe.get("supports_think_flag") and not think_flag:
                        payload["chat_template_kwargs"] = {"enable_thinking": False}
                    r = client.post(f"{base}/api/chat", json=payload)
                    endpoint = f"{base}/api/chat"
                    if r.status_code == 404:
                        prefer_chat = False
                    else:
                        r.raise_for_status()
                        body = r.json()
                        msg = body.get("message") or {}
                        text = msg.get("content") if isinstance(msg, dict) else ""
                        out["request"] = payload
                if not prefer_chat or not text and endpoint is None:
                    # Fallback: try /v1/chat/completions then /api/generate
                    payload_v1 = {
                        "model": model_ref,
                        "messages": messages,
                        "stream": False,
                        "max_tokens": min(512, max(64, ctx // 8)),
                    }
                    if probe.get("supports_think_flag") and not think_flag:
                        payload_v1["chat_template_kwargs"] = {"enable_thinking": False}
                    r = client.post(f"{base}/v1/chat/completions", json=payload_v1)
                    if r.status_code == 200:
                        endpoint = f"{base}/v1/chat/completions"
                        body = r.json()
                        choices = body.get("choices") or []
                        if choices and isinstance(choices[0], dict):
                            msg = choices[0].get("message") or {}
                            text = (msg.get("content") if isinstance(msg, dict) else "") or ""
                        out["request"] = payload_v1
                    else:
                        payload_g = {
                            "model": model_ref,
                            "prompt": f"System: {system}\n\nUser: {user}\n\nAssistant:",
                            "stream": False,
                            "think": think_flag,
                            "options": {"num_ctx": ctx, "stop": stops[:8]},
                        }
                        r = client.post(f"{base}/api/generate", json=payload_g)
                        r.raise_for_status()
                        endpoint = f"{base}/api/generate"
                        text = r.json().get("response", "")
                        out["request"] = payload_g

                raw = text or ""
                cleaned = strip_reasoning(raw, probe.get("reasoning_tag_pairs"))
                cleaned = post_filter_answer(cleaned)
                out.update({"ok": True, "text": cleaned, "raw": raw, "endpoint": endpoint})
                return out
        except httpx.HTTPStatusError as exc:
            last_err = exc
            code = exc.response.status_code if exc.response is not None else 0
            if code in {503, 429, 502} and attempt + 1 < max_retries:
                user = fit_to_budget(user[: max(400, len(user) // 2)])
                messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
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
    return out

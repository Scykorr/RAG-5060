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

# re-export for callers
__all__ = [
    "generate",
    "generate_rag",
    "pack_sources_for_budget",
    "fit_to_budget",
    "estimate_tokens",
    "clip_truncated_answer",
]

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
    return_chunks: bool = False,
) -> list[str] | tuple[list[str], list[Any]]:
    """Fit numbered excerpts with author/title labels into the token budget."""

    from apps.api.services.answer_guard import _BOILERPLATE_LINE, is_boilerplate_text, source_label_from_filename

    budget_chars = max(400, int(budget_tokens * chars_per_token))
    out: list[str] = []
    used_chunks: list[Any] = []
    used = 0
    n = 0
    for ch in chunks:
        name = ""
        if filenames and getattr(ch, "version_id", None) in filenames:
            name = filenames[ch.version_id]
        pref = None
        disp_title = None
        md = getattr(ch, "metadata_json", None)
        if isinstance(md, dict):
            pref = md.get("preferred_author_key")
            disp_title = md.get("title") or md.get("work_title") or md.get("display_title")
        body = (getattr(ch, "text", None) or str(ch)).strip()
        if is_boilerplate_text(body):
            continue
        lines = [ln for ln in body.splitlines() if ln.strip() and not _BOILERPLATE_LINE.search(ln)]
        # Capture first markdown/heading title before stripping meta banners
        heading = None
        for ln in lines[:5]:
            m = re.match(r"^#\s*(.+)$", ln.strip())
            if m and not re.search(r"автор:|источник:|wikisource|жанр:", m.group(1), flags=re.I):
                heading = m.group(1).strip()
                break
        while lines and (
            lines[0].lstrip().startswith("#")
            or re.search(r"автор:|источник:|wikisource|произведение|жанр:", lines[0], flags=re.I)
        ):
            lines.pop(0)
        body = "\n".join(lines).strip()[:1100]
        label = (
            source_label_from_filename(
                name,
                preferred_author=pref,
                display_title=disp_title or heading,
            )
            if name
            else ""
        )
        if len(body) < 40:
            continue
        n += 1
        header = f"[{n}]"
        if label:
            header += f" {label}"
        elif name:
            header += f" ({name})"
        block = f"{header}\n{body}"
        if used + len(block) > budget_chars and out:
            break
        out.append(block)
        used_chunks.append(ch)
        used += len(block)
    if return_chunks:
        return out, used_chunks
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


def _system_prompt(*, strict: bool = False, intent: str | None = None) -> str:
    pol = _policy()
    # Keep system short: long anti-leak lines get echoed by some local GGUFs.
    # Never put the literal token "[n]" in prompts — small models copy it endlessly.
    intent_n = (intent or "").strip().lower()
    style = {
        "catalog": "Формат: сначала число, затем нумерованный список названий.",
        "author_overview": "Формат: краткий обзор по пунктам (темы, мотивы), без биографии вне выдержек.",
        "summarize": "Формат: связный пересказ 1–2 абзаца своими словами.",
        "extractive": "Формат: короткий фактический ответ одной-двумя фразами.",
        "cloze": "Формат: только заполнение пропуска, без лишнего текста.",
        "general": "Формат под вопрос: факт — коротко; сравнение — пунктами; список — списком.",
    }.get(intent_n, "Пиши естественным связным русским, без канцелярита и без продолжения исходника.")
    base = str(
        pol.get("rag_system_prompt")
        or (
            "Отвечай по-русски своими словами только по нумерованным выдержкам. "
            "После факта ставь номер выдержки в квадратных скобках. Не копируй исходник."
        )
    )
    if style and style not in base:
        base = (base.rstrip() + " " + style).strip()
    base = base.replace("[n]", "").replace("[N]", "")
    # Q10: slightly longer style guidance, still capped for small GGUFs.
    if len(base) > 480:
        base = base[:480].rstrip()
    if strict:
        base += " Только краткий ответ или «не найдено в документах»."
    probe = _probe_llm()
    if probe.get("supports_think_flag") and not bool(probe.get("think_default")):
        if "/no_think" not in base:
            base = base.rstrip() + "\n/no_think"
    return base


def build_excerpts_message(numbered_sources: list[str]) -> str:
    excerpts = "\n\n".join(numbered_sources)
    return "Выдержки из документов (нумерованные):\n" + excerpts


def build_question_message(question: str, *, strict: bool = False) -> str:
    tail = (
        "Ответь своими словами на русском одним-двумя абзацами. "
        "После факта укажи номер выдержки в квадратных скобках. "
        "Не копируй и не продолжай текст выдержек."
    )
    if strict:
        tail += " Если нельзя сформулировать кратко — напиши «не найдено в документах»."
    return f"Вопрос: {question}\n\n{tail}"


def clip_truncated_answer(text: str, *, finish_reason: str | None = None) -> tuple[str, dict]:
    """If generation hit length limit, keep only complete sentences; detect broken lists."""

    meta: dict = {"truncated": False, "incomplete_list": False, "finish_reason": finish_reason}
    a = (text or "").strip()
    if not a:
        return a, meta
    fr = (finish_reason or "").lower()
    hit_limit = fr in {"length", "max_tokens", "max_length"} or a.endswith(("…", "...", "—", "-", "ре", "и "))
    # Numbered list stopped after first item mid-sentence
    if re.search(r"(?m)^\s*1[\.\)]\s+\S", a) and not re.search(r"(?m)^\s*2[\.\)]\s+", a):
        if not re.search(r"[.!?…]\s*$", a):
            meta["incomplete_list"] = True
            meta["truncated"] = True
            return "", meta
    if not hit_limit and re.search(r"[.!?…»\"]\s*$", a):
        return a, meta
    # Truncate to last complete sentence
    parts = re.split(r"(?<=[.!?…])\s+", a)
    complete = [p for p in parts[:-1] if p.strip()] if len(parts) > 1 else []
    if complete:
        meta["truncated"] = True
        return " ".join(complete).strip(), meta
    if hit_limit or meta["incomplete_list"]:
        meta["truncated"] = True
        return "", meta
    return a, meta


def build_user_message(question: str, numbered_sources: list[str]) -> str:
    """Single-blob fallback (legacy). Prefer separate messages in generate_rag."""

    return build_excerpts_message(numbered_sources) + "\n\n" + build_question_message(question)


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
    intent: str | None = None,
) -> dict[str, Any]:
    """Chat-format generation driven by capability probe (system + excerpts + question last)."""

    settings = get_settings()
    base = fastagg_base_url() or (settings.ollama_host or "").rstrip("/")
    probe = _probe_llm()
    pol = _policy()
    # Prefer live probe (fastagg/ollama) over stale AppSetting / caller hint.
    model_ref = probe.get("model_ref") or model or settings.ollama_model
    prefer_chat = bool(probe.get("prefer_chat_messages", True)) and probe.get("supports_chat_messages") is not False
    stops = list(probe.get("stop_sequences") or [])
    for s in pol.get("generation_stop_sequences") or []:
        if s and s not in stops:
            stops.append(s)
    ctx = int(probe.get("effective_ctx") or pol.get("context_budget_tokens") or settings.ollama_context_length)
    think_flag = False if not think else bool(probe.get("supports_think_flag"))
    max_predict = max(64, int(pol.get("answer_reserve_tokens") or 256))
    # Capability-gated sampling knobs (never assume; only when probe advertises).
    supported_opts = set(probe.get("supported_options") or [])
    if not supported_opts:
        # Conservative defaults for llama.cpp / Ollama-style backends that accepted /api/chat.
        if probe.get("supports_chat_messages") or probe.get("supports_generate"):
            supported_opts = {"num_predict", "repeat_penalty", "stop", "temperature", "num_ctx"}
        if probe.get("supports_openai_chat"):
            supported_opts |= {"max_tokens", "frequency_penalty", "stop", "temperature"}

    system = _system_prompt(strict=strict, intent=intent)
    if legacy_user_blob is not None and not numbered_sources:
        messages = [
            {"role": "system", "content": system},
            {"role": "user", "content": fit_to_budget(legacy_user_blob)},
        ]
        user_blob = messages[-1]["content"]
    else:
        excerpts = fit_to_budget(build_excerpts_message(numbered_sources))
        qmsg = build_question_message(question, strict=strict)
        # Question is the last user turn; assistant prefill steers away from CoT dumps.
        messages = [
            {"role": "system", "content": system},
            {"role": "user", "content": excerpts},
            {"role": "user", "content": qmsg},
            {"role": "assistant", "content": "Краткий ответ: "},
        ]
        user_blob = excerpts + "\n\n" + qmsg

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
                finish_reason: str | None = None
                opts: dict[str, Any] = {"temperature": 0.2}
                if "num_ctx" in supported_opts:
                    opts["num_ctx"] = ctx
                if "stop" in supported_opts and stops:
                    opts["stop"] = stops[:8]
                if "num_predict" in supported_opts:
                    opts["num_predict"] = max_predict
                if "repeat_penalty" in supported_opts and pol.get("repeat_penalty") is not None:
                    opts["repeat_penalty"] = float(pol["repeat_penalty"])

                if prefer_chat:
                    payload: dict[str, Any] = {
                        "model": model_ref,
                        "messages": messages,
                        "stream": False,
                        "think": think_flag,
                        "options": opts,
                    }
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
                        finish_reason = body.get("done_reason") or body.get("finish_reason")
                        if body.get("done") is False:
                            finish_reason = finish_reason or "length"
                        # Prefer model string actually returned by fastagg/ollama.
                        actual = (body.get("model") or "").strip()
                        if actual:
                            model_ref = actual
                            payload["model"] = actual
                        out["request"] = payload
                        out["finish_reason"] = finish_reason
                if not prefer_chat or not text and endpoint is None:
                    payload_v1: dict[str, Any] = {
                        "model": model_ref,
                        "messages": messages,
                        "stream": False,
                        "temperature": 0.2,
                    }
                    if "max_tokens" in supported_opts or "num_predict" in supported_opts:
                        payload_v1["max_tokens"] = min(max_predict, max(64, ctx // 8))
                    if "frequency_penalty" in supported_opts and pol.get("frequency_penalty") is not None:
                        payload_v1["frequency_penalty"] = float(pol["frequency_penalty"])
                    if "stop" in supported_opts and stops:
                        payload_v1["stop"] = stops[:8]
                    if probe.get("supports_think_flag") and not think_flag:
                        payload_v1["chat_template_kwargs"] = {"enable_thinking": False}
                    r = client.post(f"{base}/v1/chat/completions", json=payload_v1)
                    if r.status_code == 200:
                        endpoint = f"{base}/v1/chat/completions"
                        body = r.json()
                        choices = body.get("choices") or []
                        finish_reason = None
                        if choices and isinstance(choices[0], dict):
                            msg = choices[0].get("message") or {}
                            text = (msg.get("content") if isinstance(msg, dict) else "") or ""
                            finish_reason = choices[0].get("finish_reason")
                        actual = (body.get("model") or "").strip()
                        if actual:
                            model_ref = actual
                            payload_v1["model"] = actual
                        out["request"] = payload_v1
                        out["finish_reason"] = finish_reason
                        probe["supports_openai_chat"] = True
                    else:
                        payload_g = {
                            "model": model_ref,
                            "prompt": f"System: {system}\n\nUser: {user_blob}\n\nAssistant:",
                            "stream": False,
                            "think": think_flag,
                            "options": opts,
                        }
                        r = client.post(f"{base}/api/generate", json=payload_g)
                        r.raise_for_status()
                        endpoint = f"{base}/api/generate"
                        body_g = r.json()
                        text = body_g.get("response", "")
                        actual = (body_g.get("model") or "").strip()
                        if actual:
                            model_ref = actual
                            payload_g["model"] = actual
                        out["finish_reason"] = body_g.get("done_reason") or body_g.get("finish_reason")
                        out["request"] = payload_g

                raw = text or ""
                cleaned = strip_reasoning(raw, probe.get("reasoning_tag_pairs"))
                cleaned = post_filter_answer(cleaned)
                clipped, trunc_meta = clip_truncated_answer(
                    cleaned, finish_reason=out.get("finish_reason")
                )
                out.update(
                    {
                        "ok": True,
                        "text": clipped,
                        "raw": raw,
                        "endpoint": endpoint,
                        "truncation": trunc_meta,
                        "model": model_ref,
                    }
                )
                # Keep request.model aligned with what we report to chat.
                if isinstance(out.get("request"), dict):
                    out["request"]["model"] = model_ref
                return out
        except httpx.HTTPStatusError as exc:
            last_err = exc
            code = exc.response.status_code if exc.response is not None else 0
            if code in {503, 429, 502} and attempt + 1 < max_retries:
                # Cluster model may be restarting — brief pause then retry same request.
                if len(messages) >= 2 and messages[1].get("role") == "user":
                    messages[1]["content"] = fit_to_budget(messages[1]["content"][: max(400, len(messages[1]["content"]) // 2)])
                    user_blob = messages[1]["content"]
                time.sleep(1.5 * (2**attempt))
                continue
            if code == 503:
                raise httpx.HTTPStatusError(
                    "модель кластера перезапускается",
                    request=exc.request,
                    response=exc.response,
                ) from exc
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

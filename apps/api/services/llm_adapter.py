"""Model-agnostic LLM calls via capability probe (L1d chat-format)."""

from __future__ import annotations

import re
import threading
import time
from typing import Any

import httpx
import structlog

from apps.api.services.answer_guard import post_filter_answer
from apps.api.services.capabilities.discover import fastagg_base_url
from apps.api.services.capabilities.runtime import get_capabilities_snapshot
from apps.api.services.token_budget import (
    LLMCallError,
    clip_text_to_tokens,
    compute_prompt_budget,
    estimate_tokens,
    invalidate_context_cache,
    is_context_overflow_body,
    parse_retry_after,
    resolve_context_length,
)
from apps.api.settings import get_settings

# re-export for callers
__all__ = [
    "generate",
    "generate_rag",
    "pack_sources_for_budget",
    "fit_to_budget",
    "estimate_tokens",
    "clip_truncated_answer",
    "LLMCallError",
]

log = structlog.get_logger()

# MVP: one LLM generation at a time across chat/judge/map-reduce/self-check.
_GEN_SEM = threading.Semaphore(1)

# Stop role-echo and prompt tails before the model fills n_predict with junk.
ROLE_ECHO_STOP_SEQUENCES: tuple[str, ...] = (
    "\nuser:",
    "\nassistant:",
    "\nsystem:",
    "\nВопрос:",
    "/no_think",
    "<|im_end|>",
)
_MAX_STOP_SEQUENCES = 16


def merge_generation_stops(existing: list[str] | None) -> list[str]:
    """Keep role-echo stops even when probe/policy already filled the stop list."""

    out: list[str] = []
    for s in list(ROLE_ECHO_STOP_SEQUENCES) + list(existing or []):
        if s and s not in out:
            out.append(s)
    return out[:_MAX_STOP_SEQUENCES]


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
    chars_per_token: float = 2.5,
    filenames: dict | None = None,
    return_chunks: bool = False,
    max_fragments: int = 4,
    max_fragment_tokens: int = 1000,
) -> list[str] | tuple[list[str], list[Any]]:
    """Fit ≤4 numbered excerpts (each ≤~1000 tok) into the token budget; renumber [1]…[n]."""

    from apps.api.services.answer_guard import _BOILERPLATE_LINE, is_boilerplate_text, source_label_from_filename

    budget = max(256, int(budget_tokens))
    out: list[str] = []
    used_chunks: list[Any] = []
    used_tok = 0
    n = 0
    for ch in chunks:
        if n >= max_fragments:
            break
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
        body = "\n".join(lines).strip()
        body = clip_text_to_tokens(body, max_fragment_tokens)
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
        block_tok = estimate_tokens(block, chars_per_token=chars_per_token)
        if used_tok + block_tok > budget and out:
            break
        out.append(block)
        used_chunks.append(ch)
        used_tok += block_tok
    if return_chunks:
        return out, used_chunks
    return out


def fit_to_budget(prompt: str, *, budget_tokens: int | None = None) -> str:
    probe = _probe_llm()
    policy = _policy()
    ctx, _src = resolve_context_length(
        probe_ctx=int(probe.get("effective_ctx") or 0) or None,
        fallback=8192,
    )
    caps = compute_prompt_budget(
        ctx,
        answer_reserve=policy.get("answer_reserve_tokens"),
        system_reserve=policy.get("system_reserve_tokens"),
    )
    budget = int(budget_tokens or policy.get("context_budget_tokens") or caps["prompt_limit"])
    est = estimate_tokens(prompt)
    if est <= budget:
        return prompt
    log.info("llm_prompt_clamped", tokens_est=est, budget=budget, ctx=ctx)
    return clip_text_to_tokens(prompt, budget)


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
    # Always disable Qwen3 thinking on 1.1.4 and 1.1.5+ (do not rely on server default).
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

    result = generate_rag(
        question=prompt,
        numbered_sources=[],
        model=model,
        think=False,
        max_retries=max_retries,
        legacy_user_blob=prompt,
    )
    return result.get("text") or ""


def _fastagg_health(base: str) -> dict[str, Any]:
    try:
        with httpx.Client(timeout=5.0) as client:
            r = client.get(f"{base.rstrip('/')}/api/health")
            if r.status_code >= 400:
                return {"ok": False, "status_code": r.status_code}
            return r.json() if r.content else {"ok": True}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": type(exc).__name__}


def _role_restarting(health: dict[str, Any]) -> bool:
    roles = health.get("roles") if isinstance(health, dict) else None
    if not isinstance(roles, dict):
        return False
    llm = roles.get("llm") if isinstance(roles.get("llm"), dict) else {}
    if llm.get("replacing") or llm.get("state") in {"starting", "stopping", "loading", "restarting"}:
        return True
    if llm.get("available") is False:
        return True
    return False


def _drop_last_excerpt(messages: list[dict[str, str]], numbered_sources: list[str]) -> list[str]:
    """Drop the last numbered excerpt and rebuild the excerpts user turn."""
    if len(numbered_sources) <= 1:
        return numbered_sources
    shortened = numbered_sources[:-1]
    # renumber
    renumbered: list[str] = []
    for i, block in enumerate(shortened, start=1):
        body = re.sub(r"^\[\d+\]", f"[{i}]", block, count=1)
        renumbered.append(body)
    for msg in messages:
        if msg.get("role") == "user" and str(msg.get("content") or "").startswith("Выдержки"):
            msg["content"] = fit_to_budget(build_excerpts_message(renumbered))
            break
    return renumbered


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

    del think  # always false toward fastagg; keep param for call-site compat
    settings = get_settings()
    base = fastagg_base_url() or (settings.ollama_host or "").rstrip("/")
    if not base:
        raise LLMCallError("LLM недоступен: нет URL агрегатора", kind="unavailable")

    probe = _probe_llm()
    pol = _policy()
    model_ref = probe.get("model_ref") or model or settings.ollama_model
    prefer_chat = bool(probe.get("prefer_chat_messages", True)) and probe.get("supports_chat_messages") is not False
    stops = list(probe.get("stop_sequences") or [])
    for s in pol.get("generation_stop_sequences") or []:
        if s and s not in stops:
            stops.append(s)
    stops = merge_generation_stops(stops)

    ctx, ctx_src = resolve_context_length(
        probe_ctx=int(probe.get("effective_ctx") or 0) or None,
        fallback=8192,
        fetch_show=True,
        base_url=base,
    )
    caps = compute_prompt_budget(
        ctx,
        answer_reserve=pol.get("answer_reserve_tokens"),
        system_reserve=pol.get("system_reserve_tokens"),
    )
    think_flag = False
    max_predict = min(1024, max(64, int(caps["answer_reserve"])))
    supported_opts = set(probe.get("supported_options") or [])
    if not supported_opts:
        if probe.get("supports_chat_messages") or probe.get("supports_generate"):
            supported_opts = {"num_predict", "repeat_penalty", "stop", "temperature", "num_ctx"}
        if probe.get("supports_openai_chat"):
            supported_opts |= {"max_tokens", "frequency_penalty", "stop", "temperature"}

    system = _system_prompt(strict=strict, intent=intent)
    sources_live = list(numbered_sources or [])
    if legacy_user_blob is not None and not sources_live:
        messages = [
            {"role": "system", "content": system},
            {"role": "user", "content": fit_to_budget(legacy_user_blob, budget_tokens=caps["prompt_limit"])},
        ]
        user_blob = messages[-1]["content"]
    else:
        excerpts = fit_to_budget(
            build_excerpts_message(sources_live),
            budget_tokens=caps["excerpts_budget"],
        )
        qmsg = build_question_message(question, strict=strict)
        messages = [
            {"role": "system", "content": system},
            {"role": "user", "content": excerpts},
            {"role": "user", "content": qmsg},
            {"role": "assistant", "content": "Краткий ответ: "},
        ]
        user_blob = excerpts + "\n\n" + qmsg

    prompt_tokens = estimate_tokens(system + "\n" + user_blob)
    # Keep answer within remaining context after prompt.
    remain = max(64, ctx - prompt_tokens - caps["safety"])
    max_predict = min(max_predict, remain)

    out: dict[str, Any] = {
        "ok": False,
        "text": "",
        "raw": "",
        "endpoint": None,
        "request": {"model": model_ref, "messages": messages, "think": think_flag},
        "budget": {
            "context_length": ctx,
            "context_source": ctx_src,
            "prompt_tokens": prompt_tokens,
            "prompt_limit": caps["prompt_limit"],
            "num_predict": max_predict,
            "fragments": len(sources_live),
        },
        "retries": 0,
    }

    acquired = _GEN_SEM.acquire(timeout=320.0)
    if not acquired:
        raise LLMCallError("LLM занят: очередь генерации", kind="busy_429", retries=0)

    retries_done = 0
    overflow_retried = False
    last_err: Exception | None = None
    try:
        for attempt in range(max(1, max_retries)):
            try:
                with httpx.Client(timeout=300.0) as client:
                    text = ""
                    endpoint = None
                    finish_reason: str | None = None
                    opts: dict[str, Any] = {"temperature": 0.2}
                    if "num_ctx" in supported_opts:
                        opts["num_ctx"] = ctx
                    if "stop" in supported_opts and stops:
                        opts["stop"] = stops[:_MAX_STOP_SEQUENCES]
                    if "num_predict" in supported_opts:
                        opts["num_predict"] = max_predict
                    if "repeat_penalty" in supported_opts and pol.get("repeat_penalty") is not None:
                        opts["repeat_penalty"] = float(pol["repeat_penalty"])

                    r: httpx.Response | None = None
                    if prefer_chat:
                        payload: dict[str, Any] = {
                            "model": model_ref,
                            "messages": messages,
                            "stream": False,
                            "think": False,
                            "options": opts,
                            "chat_template_kwargs": {"enable_thinking": False},
                        }
                        r = client.post(f"{base}/api/chat", json=payload)
                        endpoint = f"{base}/api/chat"
                        if r.status_code == 404:
                            prefer_chat = False
                            r = None
                        elif r.status_code >= 400:
                            r.raise_for_status()
                        else:
                            body = r.json()
                            msg = body.get("message") or {}
                            text = msg.get("content") if isinstance(msg, dict) else ""
                            finish_reason = body.get("done_reason") or body.get("finish_reason")
                            if body.get("done") is False:
                                finish_reason = finish_reason or "length"
                            actual = (body.get("model") or "").strip()
                            if actual:
                                model_ref = actual
                                payload["model"] = actual
                            out["request"] = payload
                            out["finish_reason"] = finish_reason
                    if r is None or (not prefer_chat and not text):
                        payload_v1: dict[str, Any] = {
                            "model": model_ref,
                            "messages": messages,
                            "stream": False,
                            "temperature": 0.2,
                            "think": False,
                            "chat_template_kwargs": {"enable_thinking": False},
                        }
                        if "max_tokens" in supported_opts or "num_predict" in supported_opts:
                            payload_v1["max_tokens"] = max_predict
                        if "frequency_penalty" in supported_opts and pol.get("frequency_penalty") is not None:
                            payload_v1["frequency_penalty"] = float(pol["frequency_penalty"])
                        if "stop" in supported_opts and stops:
                            payload_v1["stop"] = stops[:_MAX_STOP_SEQUENCES]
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
                                "think": False,
                                "options": opts,
                                "chat_template_kwargs": {"enable_thinking": False},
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
                            "retries": retries_done,
                        }
                    )
                    out["budget"]["prompt_tokens"] = estimate_tokens(
                        system + "\n" + (user_blob or "")
                    )
                    out["budget"]["num_predict"] = max_predict
                    out["budget"]["fragments"] = len(sources_live)
                    if isinstance(out.get("request"), dict):
                        out["request"]["model"] = model_ref
                        out["request"]["think"] = False
                    return out
            except httpx.HTTPStatusError as exc:
                last_err = exc
                code = exc.response.status_code if exc.response is not None else 0
                resp_text = ""
                try:
                    resp_text = exc.response.text if exc.response is not None else ""
                except Exception:  # noqa: BLE001
                    resp_text = ""
                retry_after = parse_retry_after(exc.response.headers if exc.response is not None else None)

                low = (resp_text or "").lower()
                if "узел роли embedding" in low or ("embedding" in low and "узел" in low):
                    raise LLMCallError(
                        "Узел роли embedding недоступен",
                        kind="embedding_node",
                        status_code=code,
                        prompt_tokens=prompt_tokens,
                        prompt_limit=caps["prompt_limit"],
                        retries=retries_done,
                        detail=resp_text[:400],
                    ) from exc

                if code == 429:
                    if attempt + 1 >= max_retries:
                        raise LLMCallError(
                            "Модель занята (очередь). Повторите через несколько секунд.",
                            kind="busy_429",
                            status_code=429,
                            prompt_tokens=prompt_tokens,
                            prompt_limit=caps["prompt_limit"],
                            retries=retries_done,
                            detail=resp_text[:400],
                        ) from exc
                    wait = retry_after if retry_after is not None else 2.0
                    retries_done += 1
                    out["retries"] = retries_done
                    time.sleep(min(30.0, max(0.5, wait)))
                    continue

                if code == 503 and retry_after is not None:
                    if attempt + 1 >= max_retries:
                        raise LLMCallError(
                            "модель кластера перезапускается",
                            kind="restarting",
                            status_code=503,
                            prompt_tokens=prompt_tokens,
                            prompt_limit=caps["prompt_limit"],
                            retries=retries_done,
                            detail=resp_text[:400],
                        ) from exc
                    retries_done += 1
                    out["retries"] = retries_done
                    time.sleep(min(30.0, max(0.5, retry_after)))
                    continue

                if code == 503 or (code >= 400 and is_context_overflow_body(resp_text)):
                    if is_context_overflow_body(resp_text) or code in {400, 413}:
                        invalidate_context_cache()
                        if not overflow_retried and len(sources_live) > 1:
                            overflow_retried = True
                            sources_live = _drop_last_excerpt(messages, sources_live)
                            # refresh user_blob / prompt_tokens
                            for msg in messages:
                                if msg.get("role") == "user" and str(msg.get("content") or "").startswith("Выдержки"):
                                    user_blob = msg["content"] + "\n\n" + build_question_message(question, strict=strict)
                                    break
                            prompt_tokens = estimate_tokens(system + "\n" + (user_blob or ""))
                            remain = max(64, ctx - prompt_tokens - caps["safety"])
                            max_predict = min(max_predict, remain)
                            retries_done += 1
                            out["retries"] = retries_done
                            log.info(
                                "llm_context_overflow_shrink",
                                fragments=len(sources_live),
                                prompt_tokens=prompt_tokens,
                            )
                            continue
                        raise LLMCallError(
                            (
                                f"Запрос слишком длинный для модели: промпт {prompt_tokens} токенов, "
                                f"лимит {caps['prompt_limit']}. Уменьшено число фрагментов / "
                                "попробуйте короче вопрос"
                            ),
                            kind="context_overflow",
                            status_code=code,
                            prompt_tokens=prompt_tokens,
                            prompt_limit=caps["prompt_limit"],
                            retries=retries_done,
                            detail=resp_text[:400],
                        ) from exc

                    # 503 without Retry-After: check health; retry only if restarting
                    health = _fastagg_health(base)
                    if _role_restarting(health) and attempt + 1 < max_retries:
                        retries_done += 1
                        out["retries"] = retries_done
                        time.sleep(2.0)
                        continue
                    if _role_restarting(health):
                        raise LLMCallError(
                            "модель кластера перезапускается",
                            kind="restarting",
                            status_code=503,
                            prompt_tokens=prompt_tokens,
                            prompt_limit=caps["prompt_limit"],
                            retries=retries_done,
                            detail=resp_text[:400],
                        ) from exc
                    raise LLMCallError(
                        f"Модель недоступна (HTTP {code})",
                        kind="unavailable",
                        status_code=code,
                        prompt_tokens=prompt_tokens,
                        prompt_limit=caps["prompt_limit"],
                        retries=retries_done,
                        detail=resp_text[:400],
                    ) from exc

                raise
            except LLMCallError:
                raise
            except Exception as exc:  # noqa: BLE001
                last_err = exc
                if attempt + 1 < max_retries:
                    retries_done += 1
                    out["retries"] = retries_done
                    time.sleep(0.6 * (2**attempt))
                    continue
                raise LLMCallError(
                    f"Ошибка LLM: {type(exc).__name__}",
                    kind="unavailable",
                    prompt_tokens=prompt_tokens,
                    prompt_limit=caps["prompt_limit"],
                    retries=retries_done,
                    detail=str(exc)[:400],
                ) from exc
        if last_err:
            raise last_err
        return out
    finally:
        _GEN_SEM.release()


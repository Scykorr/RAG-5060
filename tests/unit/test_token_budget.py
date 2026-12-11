"""fix3 step1: token budget, packing, 429/503 semantics, gen semaphore."""

from __future__ import annotations

import threading
import time
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import httpx
import pytest

from apps.api.services import llm_adapter
from apps.api.services.token_budget import (
    LLMCallError,
    compute_prompt_budget,
    estimate_tokens,
    is_context_overflow_body,
    parse_retry_after,
    resolve_context_length,
    invalidate_context_cache,
)


def test_estimate_tokens_does_not_undercount_russian():
    sample = "Действие рассказа Чехова «Дама с собачкой» происходит в Ялте и Москве."
    est = estimate_tokens(sample)
    # Naive latin cpt=4 would undercount; we must be stricter than len/4.
    assert est >= len(sample) / 3.0
    assert est >= len(sample.split())
    mixed = "Yalta " + sample
    assert estimate_tokens(mixed) >= estimate_tokens(sample)


def test_prompt_budget_from_context_length_8192_and_other():
    b8 = compute_prompt_budget(8192)
    assert b8["answer_reserve"] <= 1024
    assert b8["prompt_limit"] <= 6000
    assert b8["prompt_limit"] == min(6000, 8192 - b8["answer_reserve"] - b8["safety"])
    b4 = compute_prompt_budget(4096)
    share4 = int(4096 * 6000 / 8192)
    assert b4["prompt_limit"] <= share4
    assert b4["prompt_limit"] < b8["prompt_limit"]
    b16 = compute_prompt_budget(16384)
    share16 = int(16384 * 6000 / 8192)
    assert b16["prompt_limit"] <= share16
    assert b16["answer_reserve"] <= 1024


def test_resolve_context_length_fallback_8192():
    invalidate_context_cache()
    ctx, src = resolve_context_length(probe_ctx=None, fallback=8192, force_refresh=True)
    assert ctx == 8192
    assert src == "fallback"
    invalidate_context_cache()
    ctx2, src2 = resolve_context_length(probe_ctx=4096, force_refresh=True)
    assert ctx2 == 4096
    assert src2 == "probe"


def test_pack_sources_fits_budget_and_renumbers():
    chunks = []
    for i in range(8):
        chunks.append(
            SimpleNamespace(
                text=("Ялта набережная море. " * 80) + f" chunk{i}",
                version_id=i,
                metadata_json={},
                id=i,
                document_id=i,
                page_start=None,
            )
        )
    packed = llm_adapter.pack_sources_for_budget(
        chunks, budget_tokens=2000, max_fragments=4, max_fragment_tokens=400
    )
    assert 1 <= len(packed) <= 4
    joined = "\n".join(packed)
    assert estimate_tokens(joined) <= 2000 + 50  # small slack for headers
    for i, block in enumerate(packed, start=1):
        assert block.startswith(f"[{i}]")
    # no holes / no leftover high numbers from dropped tails
    assert "[5]" not in joined


def test_num_predict_capped_at_1024_in_budget():
    b = compute_prompt_budget(32768, answer_reserve=5000)
    assert b["answer_reserve"] <= 1024


def _http_error(code: int, body: str, headers: dict | None = None) -> httpx.HTTPStatusError:
    req = httpx.Request("POST", "http://fastagg/api/chat")
    resp = httpx.Response(code, request=req, text=body, headers=headers or {})
    return httpx.HTTPStatusError("err", request=req, response=resp)


def test_429_waits_retry_after(monkeypatch):
    sleeps: list[float] = []
    monkeypatch.setattr(llm_adapter.time, "sleep", lambda s: sleeps.append(s))
    calls = {"n": 0}

    def fake_post(url, json=None):  # noqa: A002
        calls["n"] += 1
        if calls["n"] == 1:
            raise _http_error(429, "busy", {"Retry-After": "2"})
        req = httpx.Request("POST", url)
        return httpx.Response(
            200,
            request=req,
            json={"message": {"content": "Ялта [1]"}, "model": "m", "done": True},
        )

    client = MagicMock()
    client.__enter__ = lambda s: s
    client.__exit__ = lambda *a: None
    client.post = fake_post

    with (
        patch.object(llm_adapter, "fastagg_base_url", return_value="http://fastagg"),
        patch.object(llm_adapter, "_probe_llm", return_value={"effective_ctx": 8192, "supports_chat_messages": True, "supported_options": ["num_predict", "num_ctx", "stop", "temperature"], "model_ref": "m"}),
        patch.object(llm_adapter, "_policy", return_value={"answer_reserve_tokens": 512, "system_reserve_tokens": 256, "context_budget_tokens": 4000}),
        patch.object(llm_adapter.httpx, "Client", return_value=client),
        patch.object(llm_adapter, "resolve_context_length", return_value=(8192, "probe")),
    ):
        out = llm_adapter.generate_rag(
            question="где действие?",
            numbered_sources=["[1] Ялта набережная."],
            think=False,
        )
    assert out["ok"] is True
    assert sleeps and sleeps[0] == 2.0
    assert out["retries"] >= 1


def test_503_with_retry_after_retries(monkeypatch):
    sleeps: list[float] = []
    monkeypatch.setattr(llm_adapter.time, "sleep", lambda s: sleeps.append(s))
    calls = {"n": 0}

    def fake_post(url, json=None):  # noqa: A002
        calls["n"] += 1
        if calls["n"] == 1:
            raise _http_error(503, "starting", {"Retry-After": "1.5"})
        req = httpx.Request("POST", url)
        return httpx.Response(
            200,
            request=req,
            json={"message": {"content": "ок [1]"}, "model": "m", "done": True},
        )

    client = MagicMock()
    client.__enter__ = lambda s: s
    client.__exit__ = lambda *a: None
    client.post = fake_post

    with (
        patch.object(llm_adapter, "fastagg_base_url", return_value="http://fastagg"),
        patch.object(llm_adapter, "_probe_llm", return_value={"effective_ctx": 8192, "supports_chat_messages": True, "supported_options": ["num_predict", "temperature"], "model_ref": "m"}),
        patch.object(llm_adapter, "_policy", return_value={"answer_reserve_tokens": 256, "system_reserve_tokens": 256, "context_budget_tokens": 3000}),
        patch.object(llm_adapter.httpx, "Client", return_value=client),
        patch.object(llm_adapter, "resolve_context_length", return_value=(8192, "probe")),
    ):
        out = llm_adapter.generate_rag(question="q", numbered_sources=["[1] текст про Ялту достаточно длинный для теста."])
    assert out["ok"]
    assert sleeps and abs(sleeps[0] - 1.5) < 0.01


def test_503_overflow_no_blind_retry_sets_kind(monkeypatch):
    monkeypatch.setattr(llm_adapter.time, "sleep", lambda s: None)
    calls = {"n": 0}

    def fake_post(url, json=None):  # noqa: A002
        calls["n"] += 1
        raise _http_error(503, '{"error":"llama-server ответил 400"}')

    client = MagicMock()
    client.__enter__ = lambda s: s
    client.__exit__ = lambda *a: None
    client.post = fake_post

    with (
        patch.object(llm_adapter, "fastagg_base_url", return_value="http://fastagg"),
        patch.object(llm_adapter, "_probe_llm", return_value={"effective_ctx": 8192, "supports_chat_messages": True, "supported_options": ["num_predict"], "model_ref": "m"}),
        patch.object(llm_adapter, "_policy", return_value={"answer_reserve_tokens": 1024, "system_reserve_tokens": 256, "context_budget_tokens": 5000}),
        patch.object(llm_adapter.httpx, "Client", return_value=client),
        patch.object(llm_adapter, "resolve_context_length", return_value=(8192, "probe")),
    ):
        with pytest.raises(LLMCallError) as ei:
            llm_adapter.generate_rag(
                question="q",
                numbered_sources=[
                    "[1] " + ("Ялта " * 40),
                    "[2] " + ("Москва " * 40),
                ],
            )
    assert ei.value.kind == "context_overflow"
    assert "слишком длинный" in ei.value.message.lower() or "токен" in ei.value.message.lower()
    # one shrink retry then fail → at most 2 posts, not blind 1.5*2^n loop
    assert calls["n"] <= 2


def test_503_without_retry_after_checks_health_no_blind(monkeypatch):
    monkeypatch.setattr(llm_adapter.time, "sleep", lambda s: None)
    calls = {"n": 0}

    def fake_post(url, json=None):  # noqa: A002
        calls["n"] += 1
        raise _http_error(503, "upstream error")

    client = MagicMock()
    client.__enter__ = lambda s: s
    client.__exit__ = lambda *a: None
    client.post = fake_post

    with (
        patch.object(llm_adapter, "fastagg_base_url", return_value="http://fastagg"),
        patch.object(llm_adapter, "_probe_llm", return_value={"effective_ctx": 8192, "supports_chat_messages": True, "supported_options": ["num_predict"], "model_ref": "m"}),
        patch.object(llm_adapter, "_policy", return_value={"answer_reserve_tokens": 256, "system_reserve_tokens": 256, "context_budget_tokens": 3000}),
        patch.object(llm_adapter.httpx, "Client", return_value=client),
        patch.object(llm_adapter, "resolve_context_length", return_value=(8192, "probe")),
        patch.object(llm_adapter, "_fastagg_health", return_value={"ok": True, "roles": {"llm": {"available": True, "replacing": False, "state": "available"}}}),
    ):
        with pytest.raises(LLMCallError) as ei:
            llm_adapter.generate_rag(question="q", numbered_sources=["[1] короткий фрагмент про место действия."])
    assert ei.value.kind == "unavailable"
    assert calls["n"] == 1


def test_503_restarting_by_health_message(monkeypatch):
    monkeypatch.setattr(llm_adapter.time, "sleep", lambda s: None)

    def fake_post(url, json=None):  # noqa: A002
        raise _http_error(503, "unavailable")

    client = MagicMock()
    client.__enter__ = lambda s: s
    client.__exit__ = lambda *a: None
    client.post = fake_post

    with (
        patch.object(llm_adapter, "fastagg_base_url", return_value="http://fastagg"),
        patch.object(llm_adapter, "_probe_llm", return_value={"effective_ctx": 8192, "supports_chat_messages": True, "supported_options": ["num_predict"], "model_ref": "m"}),
        patch.object(llm_adapter, "_policy", return_value={"answer_reserve_tokens": 256, "system_reserve_tokens": 256, "context_budget_tokens": 3000}),
        patch.object(llm_adapter.httpx, "Client", return_value=client),
        patch.object(llm_adapter, "resolve_context_length", return_value=(8192, "probe")),
        patch.object(llm_adapter, "_fastagg_health", return_value={"ok": True, "roles": {"llm": {"available": False, "replacing": True, "state": "loading"}}}),
    ):
        with pytest.raises(LLMCallError) as ei:
            llm_adapter.generate_rag(question="q", numbered_sources=["[1] фрагмент."], max_retries=1)
    assert ei.value.kind == "restarting"
    assert "перезапускается" in ei.value.message


def test_generation_semaphore_serializes():
    """Two generate_rag calls must not overlap inside the HTTP critical section."""

    order: list[str] = []
    a_started = threading.Event()
    release_a = threading.Event()
    thread_label = threading.local()

    def make_client(*_a, **_k):
        c = MagicMock()
        c.__enter__ = lambda s: s
        c.__exit__ = lambda *x: None

        def post(url, json=None):  # noqa: A002
            label = getattr(thread_label, "name", "?")
            order.append(f"{label}:start")
            if label == "a":
                a_started.set()
                assert release_a.wait(timeout=5)
            order.append(f"{label}:end")
            req = httpx.Request("POST", url)
            return httpx.Response(
                200,
                request=req,
                json={"message": {"content": label}, "model": "m", "done": True},
            )

        c.post = post
        return c

    def run_gen(label: str):
        thread_label.name = label
        return llm_adapter.generate_rag(
            question=label, numbered_sources=["[1] тест семафора генерации."]
        )

    with (
        patch.object(llm_adapter, "fastagg_base_url", return_value="http://fastagg"),
        patch.object(
            llm_adapter,
            "_probe_llm",
            return_value={
                "effective_ctx": 8192,
                "supports_chat_messages": True,
                "supported_options": ["num_predict"],
                "model_ref": "m",
            },
        ),
        patch.object(
            llm_adapter,
            "_policy",
            return_value={
                "answer_reserve_tokens": 128,
                "system_reserve_tokens": 128,
                "context_budget_tokens": 1000,
            },
        ),
        patch.object(llm_adapter, "resolve_context_length", return_value=(8192, "probe")),
        patch.object(llm_adapter.httpx, "Client", side_effect=make_client),
    ):
        t1 = threading.Thread(target=lambda: run_gen("a"), name="gen-sem-a", daemon=True)
        t1.start()
        assert a_started.wait(timeout=5)
        t2 = threading.Thread(target=lambda: run_gen("b"), name="gen-sem-b", daemon=True)
        t2.start()
        time.sleep(0.15)  # b should be blocked on _GEN_SEM
        assert order == ["a:start"]
        release_a.set()
        t1.join(timeout=5)
        t2.join(timeout=5)
        assert not t1.is_alive() and not t2.is_alive()
    assert order == ["a:start", "a:end", "b:start", "b:end"]


def test_overflow_marker_detection():
    assert is_context_overflow_body('{"error":"llama-server ответил 400"}')
    assert is_context_overflow_body("exceeds the available context size")
    assert not is_context_overflow_body("model loading")
    assert parse_retry_after({"Retry-After": "3"}) == 3.0

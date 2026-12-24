"""0.4.2-part13: model rerank client and general answer_guard fixes.

Synthetic texts only — no eval IDs, corpus filenames, or test-set wording.
"""

from __future__ import annotations

from types import SimpleNamespace
from uuid import uuid4

import httpx

from apps.api.services.answer_guard import (
    agent_focus_gate_ok,
    extract_sentence_numbers,
    polish_answer_citations,
    sentence_is_grounded,
    split_sentences,
    validate_answer,
)
from apps.api.services.rerank import chunk_rerank_document, model_rerank, rerank_endpoint
from apps.api.services.retrieval import apply_candidate_rerank, diversify_chunks


def _chunk(text: str, *, section: str = "") -> SimpleNamespace:
    return SimpleNamespace(
        id=uuid4(),
        document_id=uuid4(),
        version_id=uuid4(),
        ordinal=1,
        text=text,
        section_path=[section] if section else [],
        metadata_json={"section": section} if section else {},
    )


def test_rerank_endpoint_does_not_duplicate_suffix():
    assert rerank_endpoint("http://127.0.0.1:11435") == "http://127.0.0.1:11435/v1/rerank"
    assert (
        rerank_endpoint("http://127.0.0.1:11435/v1/rerank")
        == "http://127.0.0.1:11435/v1/rerank"
    )
    assert rerank_endpoint("http://127.0.0.1:11435/v1/rerank/") == "http://127.0.0.1:11435/v1/rerank"


def test_chunk_rerank_document_keeps_section_and_truncates():
    ch = _chunk("x" * 2500, section="Раздел учёта")
    doc = chunk_rerank_document(ch)
    assert doc.startswith("Раздел учёта")
    assert 1500 <= len(doc) <= 2000


def test_model_rerank_sorts_by_logit(monkeypatch):
    chunks = [_chunk("первый"), _chunk("второй"), _chunk("третий")]

    class _Resp:
        status_code = 200

        def json(self):
            return {
                "results": [
                    {"index": 0, "relevance_score": -3.2},
                    {"index": 2, "relevance_score": 1.5},
                    {"index": 1, "relevance_score": -0.4},
                ]
            }

    class _Client:
        def __init__(self, timeout=None):
            self.timeout = timeout

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def post(self, url, json=None):
            assert url.endswith("/v1/rerank")
            assert json["documents"]
            return _Resp()

    monkeypatch.setattr(httpx, "Client", _Client)
    monkeypatch.setattr(
        "apps.api.services.rerank.resolve_rerank_url",
        lambda: "http://rerank.test/v1/rerank",
    )
    ordered, diag = model_rerank("запрос", chunks, model_ref="reranker")
    assert [c.text for c in ordered] == ["третий", "второй", "первый"]
    assert diag["rerank_backend"] == "model"
    assert "rerank_error" not in diag


def test_model_rerank_http_error_sets_diag(monkeypatch):
    chunks = [_chunk("а"), _chunk("б")]

    class _Resp:
        status_code = 503

        def json(self):
            return {}

    class _Client:
        def __init__(self, timeout=None):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def post(self, url, json=None):
            return _Resp()

    monkeypatch.setattr(httpx, "Client", _Client)
    monkeypatch.setattr(
        "apps.api.services.rerank.resolve_rerank_url",
        lambda: "http://rerank.test/v1/rerank",
    )
    ordered, diag = model_rerank("запрос", chunks)
    assert [c.text for c in ordered] == ["а", "б"]
    assert diag["rerank_error"] == "http_503"


def test_apply_candidate_rerank_falls_back_and_model_order(monkeypatch):
    chunks = [_chunk("слабый текст про склад"), _chunk("точный текст про накладную склада")]

    def _fail(*_a, **_k):
        return list(chunks), {"rerank_backend": "model", "rerank_error": "timeout"}

    monkeypatch.setattr("apps.api.services.rerank.model_rerank", _fail)
    ordered, diag = apply_candidate_rerank(
        "накладная склада",
        chunks,
        rerank_mode="model",
        filenames={},
    )
    assert diag["rerank_backend"] == "heuristic_fallback"
    assert diag["rerank_error"] == "timeout"
    assert ordered[0].text.startswith("точный")

    def _ok(question, pool, model_ref=None):
        return list(reversed(pool)), {"rerank_backend": "model", "rerank_scores_top": [1.0]}

    monkeypatch.setattr("apps.api.services.rerank.model_rerank", _ok)
    ordered, diag = apply_candidate_rerank("запрос", chunks, rerank_mode="model")
    assert diag["rerank_backend"] == "model"
    assert ordered[0].text.startswith("точный")
    diversified = diversify_chunks(ordered, limit=2, max_per_document=1, max_per_section=2)
    assert len(diversified) == 2


def test_split_sentences_keeps_initials():
    sents = split_sentences("А. П. Кораблёв подписал акт. Затем акт убрали в архив.")
    assert len(sents) == 2
    assert sents[0].startswith("А. П. Кораблёв")


def test_spaced_thousands_are_one_number():
    assert extract_sentence_numbers("лимит 4 400 рублей") == ["4400"]
    src = ["[1] В правилах указан лимит 4400 рублей за одну заявку."]
    ok, _score, hits = sentence_is_grounded("Лимит 4 400 рублей.", src, token_min=0.12)
    assert ok
    assert hits


def test_short_numeric_claim_between_16_and_56():
    src = ["[1] Договор фиксирует неустойку 250 рублей за каждый день просрочки."]
    body = "Неустойка составляет 250 рублей."
    assert 16 <= len(body) <= 56
    ok, _score, hits = sentence_is_grounded(body, src, token_min=0.12)
    assert ok
    assert hits


def test_soft_refusal_any_word_order():
    sources = ["[1] В журнале описан порядок сдачи смены, без личных сведений."]
    a = "В выдержках имя дежурного не указано."
    b = "Не сообщается в документах, кто дежурил."
    for ans in (a, b):
        out = validate_answer(ans, prompt="prompt", sources=sources, polish=False)
        assert out["refuse"] is True
        assert "model_not_found" in out["reasons"]
        assert out["answer"] == "не найдено в документах"


def test_agent_focus_rejects_locative_toponym_only():
    sources = ["[1] Прибор собрали в городе Лесногорске. Мастер Иван Кораблёв руководил сборкой."]
    question = "Кто собрал прибор?"
    locative_only = "Сборку выполнили в Лесногорске."
    assert agent_focus_gate_ok(question, locative_only, sources) is False
    named = "Прибор собрал Иван Кораблёв."
    assert agent_focus_gate_ok(question, named, sources) is True


def test_polish_records_drop_reasons():
    sources = ["[1] Склад принял 12 ящиков крепежа."]
    polished = polish_answer_citations(
        "Склад принял 12 ящиков крепежа. [1] Отгрузка ушла в порт Марлин.",
        sources,
    )
    assert "drop_reasons" in polished["metrics"]
    assert polished["metrics"]["dropped_ungrounded"] >= 1

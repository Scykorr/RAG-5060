"""0.4.2-part2: judge Q-02 deterministic controls + JSON parse (synthetic)."""

from __future__ import annotations

from unittest.mock import patch

from apps.api.services.judge_parse import (
    extract_json_object,
    normalize_judge_obj,
    validate_judge_schema,
)
from apps.api.services.quality_scoring import aggregate_run, llm_judge
from apps.api.settings import get_settings


GOLD = [{"text": "В 1924 году Иван Петров открыл очистку воды озоном."}]
Q = "Когда и кто открыл очистку воды озоном?"
SRC = ["[1] В 1924 году Иван Петров открыл способ очистки воды озоном."]


def _mock_always_correct(*_a, **_k):
    return {"text": '{"label":"correct","supported":true,"missing":[],"reason":"mock"}', "ok": True}


def test_settings_judge_completeness_default():
    assert 0.5 <= get_settings().judge_gold_completeness_min <= 1.0


def test_parse_variants():
    cases = [
        '{"label":"correct","supported":true,"reason":"ok"}',
        'хорошо\n```json\n{"label":"partial","supported":true,"reason":"x"}\n```\nхвост',
        'преамбула {"label":"incorrect","supported":false,"reason":"bad"} хвост',
        '<think>hmm</think> {"label":"correct","supported":true,"reason":"ok"}',
        '<think>unclosed {"label":"partial","supported":true,"reason":"x"}',
        '{"label":"correct","supported":true,}',
        '{"label":"correct","supported":true}\n{"label":"incorrect","supported":false}',
    ]
    for raw in cases:
        obj = validate_judge_schema(extract_json_object(raw))
        assert obj is not None, raw
        assert normalize_judge_obj(obj)["label"] in {"correct", "partial", "incorrect"}


def test_parse_empty_and_non_json():
    assert extract_json_object("") is None
    assert extract_json_object("нет json здесь") is None


def test_schema_rejects_bad_verdict():
    assert validate_judge_schema({"label": "awesome", "supported": True}) is None
    assert validate_judge_schema({"verdict": "correct", "supported": True}) is not None


def test_control_empty_no_llm():
    calls = {"n": 0}

    def boom(*_a, **_k):
        calls["n"] += 1
        raise AssertionError("LLM must not run")

    with patch("apps.api.services.llm_adapter.generate_rag", boom):
        out = llm_judge(question=Q, answer="", golds=GOLD, sources=SRC)
    assert out["label"] == "incorrect"
    assert out["decided_by"] == "rule"
    assert out["judge_reason"] == "empty_or_refusal"
    assert calls["n"] == 0


def test_control_partial_capped_despite_mock_correct():
    # One of three key facts (year only) → rule forces partial (no LLM).
    ans = "Это произошло в 1924 году."
    calls = {"n": 0}

    def boom(*_a, **_k):
        calls["n"] += 1
        return _mock_always_correct()

    with patch("apps.api.services.llm_adapter.generate_rag", boom):
        out = llm_judge(question=Q, answer=ans, golds=GOLD, sources=SRC)
    assert out["label"] == "partial"
    assert out["ceiling"] == "partial"
    assert out["decided_by"] == "rule"
    assert out["judge_reason"] == "incomplete_vs_gold"
    assert calls["n"] == 0


def test_control_wrong_number_incorrect():
    ans = "В 1812 году Сергей Смирнов открыл очистку воды хлором."
    calls = {"n": 0}

    def boom(*_a, **_k):
        calls["n"] += 1
        return _mock_always_correct()

    with patch("apps.api.services.llm_adapter.generate_rag", boom):
        out = llm_judge(question=Q, answer=ans, golds=GOLD, sources=SRC)
    assert out["label"] == "incorrect"
    assert out["decided_by"] == "rule"
    assert calls["n"] == 0


def test_control_correct_paraphrase():
    ans = "Озонную очистку воды открыл Иван Петров в 1924 году."
    with patch("apps.api.services.llm_adapter.generate_rag", _mock_always_correct):
        out = llm_judge(question=Q, answer=ans, golds=GOLD, sources=SRC)
    assert out["label"] == "correct"
    assert out["judge_status"] == "ok"
    assert out["decided_by"] in {"llm", "rule"}


def test_refusal_with_gold_is_incorrect():
    calls = {"n": 0}

    def boom(*_a, **_k):
        calls["n"] += 1
        return _mock_always_correct()

    with patch("apps.api.services.llm_adapter.generate_rag", boom):
        out = llm_judge(
            question=Q,
            answer="не найдено в документах",
            golds=GOLD,
            sources=SRC,
        )
    assert out["label"] == "incorrect"
    assert out["decided_by"] == "rule"
    assert out["judge_reason"] == "empty_or_refusal"
    assert calls["n"] == 0


def test_unparseable_one_retry_then_flag():
    calls = {"n": 0}

    def junk(*_a, **_k):
        calls["n"] += 1
        return {"text": "1.0. полный бред без json", "ok": True}

    with patch("apps.api.services.llm_adapter.generate_rag", junk):
        out = llm_judge(
            question=Q,
            answer="Озонную очистку воды открыл Иван Петров в 1924 году.",
            golds=GOLD,
            sources=SRC,
        )
    assert calls["n"] == 2
    assert out["judge_reason"] == "unparseable_json"
    assert out["label"] == "error"
    assert out["score"] is None


def test_unparseable_excluded_from_aggregate_denominator():
    results = [
        {"quality_score": 1.0, "token_f1": 1.0, "retrieval": {"hit@5": 1, "hit@10": 1, "doc_hit@5": 1}, "judge": {"label": "correct"}},
        {
            "quality_score": 0.0,
            "token_f1": 0.0,
            "retrieval": {"hit@5": 0, "hit@10": 0, "doc_hit@5": 0},
            "judge": {
                "label": "error",
                "judge_status": "fallback",
                "judge_reason": "unparseable_json",
            },
        },
    ]
    agg = aggregate_run(results)
    assert agg["components"]["judge_unparseable"] == 1
    assert agg["components"]["judge_scored"] == 1
    assert abs(agg["components"]["judge_agreement_proxy"] - 1.0) < 1e-6

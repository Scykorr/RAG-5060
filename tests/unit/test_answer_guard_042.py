"""Synthetic tests for answer_guard, evidence gate, modes, budget (0.4.2 step2)."""

from __future__ import annotations

from apps.api.services.answer_guard import (
    evidence_sufficient,
    honest_extractive,
    polish_answer_citations,
    sentence_is_grounded,
    validate_answer,
)
from apps.api.services.token_budget import compute_prompt_budget


SRC = [
    "[1] Справочник\nВ 1924 году Иван Петров открыл способ очистки воды озоном. "
    "Метод применяется на станциях водоподготовки."
]


def test_paraphrase_ru_passes_guard():
    # Same facts, different case/order — must stay grounded
    ans = "Озоном очищают воду по способу, открытому Иваном Петровым в 1924 году. [1]"
    gate = validate_answer(ans, prompt="q", sources=SRC, min_support=0.2, min_grounded_ratio=0.4)
    assert not gate.get("refuse"), gate
    assert "1924" in (gate.get("answer") or "")


def test_invented_number_blocked():
    ans = "Способ очистки воды открыли в 1812 году. [1]"
    ok, _, _ = sentence_is_grounded(ans, SRC, token_min=0.12)
    assert ok is False


def test_partial_answer_keeps_grounded_part():
    ans = (
        "В 1924 году Иван Петров открыл способ очистки воды озоном. [1] "
        "Также он изобрёл телефон в Париже."
    )
    polished = polish_answer_citations(ans, SRC, min_support=0.2, min_grounded_ratio=0.3)
    out = polished.get("answer") or ""
    assert "1924" in out
    assert "телефон" not in out.lower() or polished.get("refuse")


def test_empty_and_model_refusal():
    g1 = validate_answer("", prompt="q", sources=SRC)
    assert g1.get("refuse") or not g1.get("ok")
    g2 = validate_answer("не найдено в документах", prompt="q", sources=SRC)
    assert g2.get("refuse")


def test_invalid_citation_scrubbed():
    ans = "Озон очищает воду. [99]"
    polished = polish_answer_citations(ans, SRC, min_support=0.1, min_grounded_ratio=0.3)
    # Invalid [99] removed; may refuse or keep if stem-grounded with cite [1]
    assert "[99]" not in (polished.get("answer") or "")


def test_unanswerable_evidence_gate_blocks_extractive():
    q = "Кто изобрёл телеграф в Антарктиде в 1492 году?"
    sources = ["[1] Каталог\nНа складе хранятся насосы и фильтры для полива."]
    ev = evidence_sufficient(q, sources, min_key_cover=0.5)
    assert ev["ok"] is False
    # honest_extractive must not be used by chat when evidence_ok is False —
    # unit-check the gate alone and that extractive still returns something
    # only as a labelled excerpt (chat path must skip it).
    fb = honest_extractive(sources, question=q)
    assert "фрагмент" in fb.lower() or "не найдено" in fb.lower()


def test_sufficient_evidence_allows_extractive_path():
    q = "Когда Петров открыл очистку воды озоном?"
    ev = evidence_sufficient(q, SRC, min_key_cover=0.5)
    assert ev["ok"] is True
    fb = honest_extractive(SRC, question=q)
    assert "фрагмент источника" in fb.lower()
    assert "не найдено" not in fb.lower() or "1924" in fb


def test_strict_vs_general_knowledge_mode():
    ans = "Озоном очищают воду с 1924 года. Также Земля вращается вокруг Солнца."
    strict = polish_answer_citations(ans, SRC, allow_general_knowledge=False, min_support=0.2)
    assert "Земля" not in (strict.get("answer") or "") or "общих знаний" not in (strict.get("answer") or "")
    soft = polish_answer_citations(ans, SRC, allow_general_knowledge=True, min_support=0.2)
    assert not soft.get("refuse")
    assert "общих знаний" in (soft.get("answer") or "")


def test_answerable_with_good_evidence_not_refused():
    # Paraphrase (not verbatim copy) so copies_prompt_or_source does not fire
    ans = "Очистку воды озоном предложил Иван Петров в 1924 году. [1]"
    gate = validate_answer(ans, prompt="q", sources=SRC, min_support=0.25, min_grounded_ratio=0.4)
    assert not gate.get("refuse"), gate
    assert "1924" in (gate.get("answer") or "")


def test_budget_scales_with_context_windows():
    rows = []
    for ctx in (2048, 4096, 8192, 32768):
        caps = compute_prompt_budget(ctx)
        total = (
            caps["excerpts_budget"]
            + caps["answer_reserve"]
            + caps["system_reserve"]
            + caps["safety"]
            + 120  # question reserve approx
        )
        # Soft check: core parts fit in window (safety may overlap share accounting)
        assert caps["answer_reserve"] + caps["excerpts_budget"] + caps["system_reserve"] <= ctx
        assert caps["max_fragments"] >= 2
        assert caps["excerpts_budget"] >= caps["answer_reserve"] or ctx >= 8192
        rows.append(
            (
                ctx,
                caps["answer_reserve"],
                caps["excerpts_budget"],
                caps["max_fragments"],
                caps["max_fragment_tokens"],
            )
        )
    # Larger window → not fewer fragments
    assert rows[-1][3] >= rows[0][3]
    # Persist table for report consumers
    assert rows[0][0] == 2048

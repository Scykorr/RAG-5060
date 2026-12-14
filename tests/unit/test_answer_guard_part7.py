"""Synthetic tests: answer_guard false-refusal fixes (0.4.2-part7).

No testkit Q-IDs / real corpus filenames — invented texts only.
"""

from __future__ import annotations

from apps.api.services.answer_guard import (
    digit_in_text,
    peel_final_answer,
    polish_answer_citations,
    sentence_is_grounded,
    validate_answer,
)


SRC = [
    "[1] Справочник вымышленного края\n"
    "Город Северск основан в 1612 году на реке Северной. "
    "Столицей края с 1801 года является город Северск. "
    "В 1982—1988 годах краем руководил Пётр Северный."
]


def test_paraphrase_with_context_passes():
    ans = (
        "Северск стал столицей края в 1801 году и был основан раньше, "
        "в 1612 году, на реке Северной. [1]"
    )
    gate = validate_answer(
        ans, prompt="q", sources=SRC, min_support=0.25, min_grounded_ratio=0.4
    )
    assert not gate.get("refuse"), gate
    assert "Северск" in (gate.get("answer") or "")


def test_year_alternate_format_passes():
    # Same year, different surface form around it
    ans = "Основание города относят к 1612 г. [1]"
    ok, _, ids = sentence_is_grounded(ans, SRC, token_min=0.12)
    assert ok is True
    assert ids
    gate = validate_answer(
        ans, prompt="q", sources=SRC, min_support=0.2, min_grounded_ratio=0.4
    )
    assert not gate.get("refuse"), gate


def test_short_year_answer_passes():
    ans = "1612 год [1]."
    ok, _, ids = sentence_is_grounded("1612 год", SRC, token_min=0.15)
    assert ok is True and ids
    gate = validate_answer(
        ans, prompt="q", sources=SRC, min_support=0.2, min_grounded_ratio=0.4
    )
    assert not gate.get("refuse"), gate
    assert "1612" in (gate.get("answer") or "")


def test_answer_with_citation_brackets_passes():
    ans = "Столицей края является Северск [1][2]."
    # only [1] valid; scrub keeps grounded body
    src2 = SRC + ["[2] Дубликат\nСеверск — столица края с 1801 года."]
    gate = validate_answer(
        ans, prompt="q", sources=src2, min_support=0.2, min_grounded_ratio=0.4
    )
    assert not gate.get("refuse"), gate
    out = gate.get("answer") or ""
    assert "Северск" in out
    assert "[1]" in out or "[2]" in out


def test_unsupported_claim_refused():
    ans = "Столицей края с 1801 года является город Востокск. [1]"
    gate = validate_answer(
        ans, prompt="q", sources=SRC, min_support=0.25, min_grounded_ratio=0.5
    )
    assert gate.get("refuse") is True


def test_plausible_world_fact_without_support_refused():
    # Well-known sounding claim absent from context
    ans = "Вода кипит при ста градусах Цельсия при нормальном давлении. [1]"
    gate = validate_answer(
        ans, prompt="q", sources=SRC, min_support=0.25, min_grounded_ratio=0.5
    )
    assert gate.get("refuse") is True


def test_empty_context_refused():
    ans = "Северск основан в 1612 году. [1]"
    gate = validate_answer(
        ans, prompt="q", sources=[], min_support=0.25, min_grounded_ratio=0.5
    )
    # No sources → cannot ground; polish/validate must not ship as supported
    assert gate.get("refuse") or not (gate.get("answer") or "").strip() or gate.get("ok") is False


def test_double_gate_does_not_refuse_after_polish_ok():
    """Polish keeps grounded+cites; validate must not re-refuse on low support score."""
    ans = (
        "Столицей края является город Северск [1]. "
        "Он был основан в 1612 году на реке Северной [1]."
    )
    pol = polish_answer_citations(
        ans, SRC, min_support=0.99, min_grounded_ratio=0.4  # absurdly high support bar
    )
    assert pol.get("refuse") is False, pol
    assert pol.get("labels")
    gate = validate_answer(
        ans, prompt="q", sources=SRC, min_support=0.99, min_grounded_ratio=0.4
    )
    assert not gate.get("refuse"), gate


def test_peel_keeps_short_head_before_full_answer():
    raw = (
        "1612 год [1].\n\n"
        "Полный ответ: Город Северск был основан в 1612 году на реке Северной. "
        "Далее длинные рассуждения про климат и торговлю."
    )
    peeled = peel_final_answer(raw)
    assert "1612" in peeled
    assert "климат" not in peeled.lower()


def test_year_inside_explicit_range_counts():
    assert digit_in_text("1985", "в 1982—1988 годах краем руководил Пётр") is True
    assert digit_in_text("1981", "в 1982—1988 годах") is False
    assert digit_in_text("8", "в 2018 году") is False

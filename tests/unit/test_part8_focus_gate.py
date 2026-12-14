"""0.4.2-part8: focus-gate stemming/initials + not_found refuse_reason + peel."""

from __future__ import annotations

from apps.api.services.answer_guard import (
    agent_focus_gate_ok,
    peel_final_answer,
    polish_answer_citations,
    strip_trailing_not_found,
    validate_answer,
)

SRC_HERSCHEL = [
    "[1] Хроника вымышленного неба\n"
    "Планету Урания открыл астроном Уильям Гершель 13 марта 1781 года "
    "при помощи телескопа."
]


def test_focus_gate_accepts_oblique_case_of_surname():
    # Source has «Гершель»; answer uses instrumental «Гершелем»
    ans = "Планету Урания открыл Уильям Гершелем в 1781 году. [1]"
    assert agent_focus_gate_ok(
        "Кто открыл планету Урания и когда?",
        ans,
        SRC_HERSCHEL,
    )
    gate = validate_answer(
        ans,
        prompt="q",
        sources=SRC_HERSCHEL,
        min_support=0.2,
        min_grounded_ratio=0.4,
        question="Кто открыл планету Урания и когда?",
    )
    assert not gate.get("refuse"), gate


def test_focus_gate_accepts_initial_plus_surname():
    ans = "У. Гершель открыл Уранию 13 марта 1781 года. [1]"
    gate = validate_answer(
        ans,
        prompt="q",
        sources=SRC_HERSCHEL,
        min_support=0.2,
        min_grounded_ratio=0.4,
        question="Кто открыл планету Урания?",
    )
    assert not gate.get("refuse"), gate


def test_strip_trailing_not_found_keeps_confirmed_head():
    raw = "4400 км. Не найдено в документах."
    assert "4400" in strip_trailing_not_found(raw)
    assert "не найдено" not in strip_trailing_not_found(raw).lower()
    peeled = peel_final_answer(raw)
    assert "4400" in peeled
    assert "не найдено" not in peeled.lower()


def test_strip_trailing_not_found_keeps_pure_refusal():
    raw = "не найдено в документах"
    assert "не найдено" in strip_trailing_not_found(raw).lower()


def test_validate_records_refuse_reason_on_model_not_found():
    gate = validate_answer(
        "не найдено в документах",
        prompt="q",
        sources=SRC_HERSCHEL,
        min_support=0.2,
        min_grounded_ratio=0.4,
        question="Кто открыл планету Урания?",
    )
    assert gate.get("refuse") is True
    assert (gate.get("polish") or {}).get("refuse_reason")


def test_focus_refuse_reason_is_agent_focus():
    ans = "Открытие произошло в 1781 году при помощи телескопа. [1]"
    pol = polish_answer_citations(
        ans,
        SRC_HERSCHEL,
        min_support=0.2,
        min_grounded_ratio=0.4,
        question="Кто открыл планету Урания?",
    )
    assert pol.get("refuse") is True
    assert pol.get("metrics", {}).get("refuse_reason") == "agent_focus_no_name"

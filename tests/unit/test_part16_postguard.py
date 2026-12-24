"""0.4.2-part16: calendar digits, arithmetic claims, mixed refusals, measure subject.

Synthetic wording only — no eval IDs or archive-specific phrases.
"""

from __future__ import annotations

from apps.api.services.answer_guard import (
    measure_subject_unsupported,
    missing_digit_anchors,
    polish_answer_citations,
    validate_answer,
)


def test_missing_digit_anchors_skips_calendar_day_when_sources_have_dates():
    question = "Какой статус объекта на 22.04.2038?"
    blob = "Правило действует с 01.03.2037 по 31.12.2037. Статус объекта: допущен."
    assert missing_digit_anchors(question, blob) == []
    polished = polish_answer_citations(
        "Статус объекта: допущен. [1]",
        ["[1] " + blob],
        question=question,
        min_support=0.1,
        min_grounded_ratio=0.4,
    )
    assert polished.get("refuse") is not True
    assert "digit_anchor_mismatch" not in str((polished.get("metrics") or {}).get("refuse_reason") or "")


def test_missing_digit_anchors_keeps_article_and_standalone_year_hard():
    assert "77" in missing_digit_anchors(
        "Что сказано в статье 77 о порядке хранения?",
        "Порядок хранения описан в статье 12 настоящего положения.",
    )
    assert "2038" in missing_digit_anchors(
        "Какой статус объекта в 2038 году?",
        "Порядок хранения описан в статье 12 настоящего положения.",
    )


def test_asked_difference_of_source_amounts_is_not_hallucinated():
    sources = ["[1] В акте указана сумма 41800 рублей. В выписке указана сумма 40800 рублей."]
    question = "Какова разница между суммой акта и суммой выписки?"
    answer = "В акте 41800 рублей, в выписке 40800 рублей, разница 1000 рублей. [1]"
    out = polish_answer_citations(
        answer,
        sources,
        question=question,
        min_support=0.1,
        min_grounded_ratio=0.3,
    )
    reason = str((out.get("metrics") or {}).get("refuse_reason") or "")
    assert "hallucinated_number" not in reason
    assert out.get("refuse") is not True


def test_invented_number_still_hallucinated_even_with_arithmetic_ask():
    sources = ["[1] В акте указана сумма 41800 рублей. В выписке указана сумма 40800 рублей."]
    question = "Какова разница между суммой акта и суммой выписки?"
    answer = "В акте 41800 рублей, в выписке 40800 рублей, разница 2500 рублей. [1]"
    out = polish_answer_citations(
        answer,
        sources,
        question=question,
        min_support=0.1,
        min_grounded_ratio=0.3,
    )
    assert out.get("refuse") is True
    reason = str((out.get("metrics") or {}).get("refuse_reason") or "")
    assert "hallucinated_number" in reason


def test_mixed_grounded_answer_with_gap_note_is_not_collapsed():
    sources = [
        "[1] Срок хранения акта составляет 30 суток. Причина расхождения сумм в журнале не описана."
    ]
    answer = (
        "Срок хранения акта составляет 30 суток. [1] "
        "Причина расхождения в документах не указана."
    )
    gate = validate_answer(
        answer,
        prompt="q",
        sources=sources,
        question="Какой срок хранения акта и указана ли причина расхождения?",
        min_support=0.1,
        min_grounded_ratio=0.4,
    )
    assert gate.get("refuse") is not True
    assert "30" in (gate.get("answer") or "")
    assert (gate.get("answer") or "").strip().lower() != "не найдено в документах"


def test_attribute_gap_with_unrelated_grounded_sentence_still_refuses():
    sources = [
        "[1] Складской комплекс расположен на северной окраине и влияет на движение транспорта."
    ]
    answer = (
        "Стоимость реконструкции склада не указана в документах. [1] "
        "Складской комплекс расположен на северной окраине. [1]"
    )
    gate = validate_answer(
        answer,
        prompt="q",
        sources=sources,
        question="Сколько стоила реконструкция склада?",
        min_support=0.1,
        min_grounded_ratio=0.4,
    )
    assert gate.get("refuse") is True
    assert gate.get("answer") == "не найдено в документах"


def test_quantity_gap_with_unrelated_grounded_sentence_still_refuses():
    sources = ["[1] Договор предусматривает ежегодный осмотр склада и отдельный график поставок."]
    answer = (
        "Количество дней хранения в документах не указано. [1] "
        "Договор предусматривает ежегодный осмотр склада. [1]"
    )
    gate = validate_answer(
        answer,
        prompt="q",
        sources=sources,
        question="Сколько дней хранения указано в договоре?",
        min_support=0.1,
        min_grounded_ratio=0.4,
        polish=False,
    )
    assert gate.get("refuse") is True
    assert gate.get("answer") == "не найдено в документах"


def test_pure_refusal_still_collapses_to_not_found():
    sources = ["[1] В журнале описан порядок сдачи смены, без личных сведений."]
    gate = validate_answer(
        "В выдержках имя дежурного не указано.",
        prompt="q",
        sources=sources,
        min_support=0.1,
        polish=False,
    )
    assert gate.get("refuse") is True
    assert gate.get("answer") == "не найдено в документах"
    assert "model_not_found" in (gate.get("reasons") or [])


def test_combined_measure_ask_keeps_both_confirmed_amounts():
    question = "Какая сумма указана в акте приемки, а какая в складской выписке?"
    blob = "Акт приемки подтверждает сумму 41800 рублей. Складская выписка подтверждает сумму 40800 рублей."
    answer = "В акте приемки 41800 рублей, в складской выписке 40800 рублей. [1]"
    assert not measure_subject_unsupported(question, answer, blob, sources_blob=blob)
    gate = validate_answer(
        answer,
        prompt="q",
        sources=["[1] " + blob],
        question=question,
        min_support=0.1,
        min_grounded_ratio=0.3,
    )
    assert gate.get("refuse") is not True


def test_measure_subject_swap_still_refuses():
    question = "Сколько составляет сервисный сбор за оформление пропуска?"
    foreign = "Страховой депозит за хранение составляет 5000 рублей."
    assert measure_subject_unsupported(question, "5000 рублей. [1]", foreign)
    gate = validate_answer(
        "5000 рублей. [1]",
        prompt="q",
        sources=["[1] " + foreign],
        question=question,
        min_support=0.1,
    )
    assert gate.get("refuse") is True
    assert (gate.get("polish") or {}).get("refuse_reason") == "measure_subject_mismatch"

"""0.4.2-part15: format-instruction split and calendar date evidence.

Synthetic wording only — no eval IDs or archive-specific phrases.
"""

from __future__ import annotations

from apps.api.services.answer_guard import evidence_sufficient
from apps.api.services.query_intent import analyze_query, split_question_and_instructions


def test_split_strips_trailing_format_paragraph():
    core, fmt = split_question_and_instructions(
        "Какой срок хранения акта приёмки?\n\n"
        "Отвечай кратко. Укажи имя документа и раздел. "
        "Если данных недостаточно, скажи, чего не хватает."
    )
    assert core == "Какой срок хранения акта приёмки?"
    assert "Отвечай кратко" in fmt
    assert "имя документа" in fmt


def test_split_keeps_plain_question_and_instruction_only():
    plain = "Когда был подписан договор поставки?"
    assert split_question_and_instructions(plain) == (plain, "")
    only = "Отвечай строго по документам и не выдумывай."
    assert split_question_and_instructions(only) == (only, "")


def test_format_appendix_does_not_force_catalog_intent():
    full = (
        "Какой номер складского акта?\n\n"
        "Отвечай кратко и укажи имя документа из коллекции. Выведи названия."
    )
    core, fmt = split_question_and_instructions(full)
    assert core == "Какой номер складского акта?"
    assert "коллекции" in fmt
    assert "документа" in fmt
    assert analyze_query(core).intent != "catalog"
    # Appendix words would otherwise look like a corpus inventory ask.
    assert analyze_query(full).intent == "catalog"


def test_split_strips_trailing_sentence_after_question_mark():
    core, fmt = split_question_and_instructions(
        "Когда подписан акт приёмки? Отвечай подробно и приведи цитату."
    )
    assert core == "Когда подписан акт приёмки?"
    assert "цитату" in fmt


def test_calendar_state_date_does_not_hard_fail_when_sources_have_dates():
    question = "Какой статус объекта на 22.04.2038?"
    sources = [
        "[1] Правило действует с 01.03.2037 по 31.12.2037. Статус объекта: допущен."
    ]
    ev = evidence_sufficient(question, sources, min_key_cover=0.3)
    assert "2038" not in (ev.get("digit_missing") or [])
    assert ev.get("ok") is True


def test_missing_article_number_still_digit_missing():
    question = "Что сказано в статье 77 о порядке хранения?"
    sources = ["[1] Порядок хранения описан в статье 12 настоящего положения."]
    ev = evidence_sufficient(question, sources, min_key_cover=0.3)
    assert "77" in (ev.get("digit_missing") or ev.get("missing") or [])
    assert ev.get("ok") is False


def test_standalone_year_without_calendar_context_still_digit_missing():
    question = "Какой статус объекта в 2038 году?"
    sources = ["[1] Порядок хранения описан в статье 12 настоящего положения."]
    ev = evidence_sufficient(question, sources, min_key_cover=0.3)
    assert "2038" in (ev.get("digit_missing") or [])
    assert ev.get("ok") is False

"""0.4.2-part10: extractive attribute gate + retrieval reformulate (synthetic)."""

from __future__ import annotations

from apps.api.services.answer_guard import (
    evidence_sufficient,
    excerpt_relevant_to_question,
    honest_extractive,
    question_attribute_cues,
)
from apps.api.services.query_rewrite import reformulate_for_retrieval


DOC_PHONE_NO_PRICE = (
    "[1] Каталог\n"
    "NovaPhone 8 поддерживает быструю зарядку. "
    "В апреле 2018 года вышло обновление прошивки."
)

DOC_PHONE_PRICE = (
    "[1] Каталог\n"
    "Розничная цена NovaPhone 8 на старте — 49 990 руб. "
    "Устройство поддерживает быструю зарядку."
)

DOC_BIO_NO_WIFE = (
    "[1] Биография\n"
    "Иван Северный окончил училище в 1804 году и поступил на филологическое отделение."
)

DOC_BIO_WIFE = (
    "[1] Биография\n"
    "Жену Ивана Северного звали Мария. Они жили в небольшом городе на Волге."
)

DOC_TEMP_C = (
    "[1] Планетология\n"
    "Минимальная температура на Авроре равна 90 К (−183,2 °C). Лёд возможен у полюсов."
)

DOC_TEMP_F = (
    "[1] Планетология\n"
    "Минимальная температура на Авроре по шкале Фаренгейта равна −297,8 °F."
)

DOC_BIRDS_NO_COUNT = (
    "[1] Фауна\n"
    "На берегах озера Синеводье гнездятся утки, гуси и лебеди, но точное число видов не указано."
)

DOC_BIRDS_COUNT = (
    "[1] Фауна\n"
    "На берегах озера Синеводье гнездится 42 вида птиц, в том числе утки и лебеди."
)


def test_price_ask_without_price_refuses_extractive():
    q = "Сколько стоил NovaPhone 8 на старте продаж?"
    assert "price" in question_attribute_cues(q)
    assert excerpt_relevant_to_question(q, DOC_PHONE_NO_PRICE)["ok"] is False
    out = honest_extractive([DOC_PHONE_NO_PRICE], question=q)
    assert "не найдено" in out.lower()
    assert "фрагмент источника" not in out.lower()


def test_price_ask_with_price_allows_extractive():
    q = "Сколько стоил NovaPhone 8 на старте продаж?"
    assert excerpt_relevant_to_question(q, DOC_PHONE_PRICE)["ok"] is True
    out = honest_extractive([DOC_PHONE_PRICE], question=q)
    assert "фрагмент источника" in out.lower()
    assert "49990" in out.replace(" ", "") or "49" in out


def test_relative_ask_without_spouse_refuses_extractive():
    q = "Как звали жену Ивана Северного?"
    assert "relative" in question_attribute_cues(q)
    assert excerpt_relevant_to_question(q, DOC_BIO_NO_WIFE)["ok"] is False
    out = honest_extractive([DOC_BIO_NO_WIFE], question=q)
    assert "не найдено" in out.lower()


def test_relative_ask_with_spouse_allows_extractive():
    q = "Как звали жену Ивана Северного?"
    assert excerpt_relevant_to_question(q, DOC_BIO_WIFE)["ok"] is True
    out = honest_extractive([DOC_BIO_WIFE], question=q)
    assert "фрагмент источника" in out.lower()
    assert "Мария" in out or "мария" in out.lower()


def test_temp_scale_mismatch_blocks_evidence_and_extractive():
    q = "Какая минимальная температура на поверхности планеты Аврора по шкале Фаренгейта?"
    assert "temp_scale" in question_attribute_cues(q)
    assert evidence_sufficient(q, [DOC_TEMP_C], min_key_cover=0.4)["ok"] is False
    assert excerpt_relevant_to_question(q, DOC_TEMP_C)["ok"] is False
    assert honest_extractive([DOC_TEMP_C], question=q).lower().startswith("не найдено")
    assert evidence_sufficient(q, [DOC_TEMP_F], min_key_cover=0.4)["ok"] is True


def test_count_ask_requires_number_in_evidence():
    q = "Сколько видов птиц гнездится на берегах озера Синеводье?"
    assert "count" in question_attribute_cues(q)
    assert evidence_sufficient(q, [DOC_BIRDS_NO_COUNT], min_key_cover=0.3)["ok"] is False
    assert evidence_sufficient(q, [DOC_BIRDS_COUNT], min_key_cover=0.3)["ok"] is True


def test_reformulate_changes_query_and_keeps_entities():
    q = "Скажи пожалуйста, когда основали город Северск?"
    out = reformulate_for_retrieval(q)
    assert out["changed"] is True
    assert "Северск" in out["rewritten"] or "северск" in out["rewritten"].lower()
    assert "пожалуйста" not in out["rewritten"].lower()


def test_reformulate_alternate_when_identical():
    q = "Столица края Северск"
    out = reformulate_for_retrieval(q, missing_stems=["столиц", "северск"])
    assert out["rewritten"]
    assert out["method"] == "retrieval_reformulate"


def test_agentic_short_path_on_success():
    from apps.api.services.agentic_retrieve import should_run_agentic_round

    for path in ("llm", "honest_extractive", "catalog", "llm_strict_retry"):
        run, trig = should_run_agentic_round(
            generation_path=path,
            refuse_reason=None,
            answer="Северск основан в 1612 году. [1]",
            retrieval_rounds=1,
        )
        assert run is False and trig is None


def test_agentic_triggers_exactly_once():
    from apps.api.services.agentic_retrieve import (
        MAX_RETRIEVAL_ROUNDS,
        agentic_telemetry,
        should_run_agentic_round,
    )

    for reason in ("evidence_gate", "not_found_unspecified", "no_grounded_sentences"):
        run, trig = should_run_agentic_round(
            generation_path="not_found",
            refuse_reason=reason,
            answer="не найдено в документах",
            retrieval_rounds=1,
        )
        assert run is True and trig == reason
        # Hard limit: second extra round forbidden
        run2, trig2 = should_run_agentic_round(
            generation_path="not_found",
            refuse_reason=reason,
            answer="не найдено в документах",
            retrieval_rounds=MAX_RETRIEVAL_ROUNDS,
        )
        assert run2 is False and trig2 is None

    tel = agentic_telemetry(
        original_query="Когда основан Северск?",
        rewritten_query="Северск дата год основан",
        trigger="evidence_gate",
        rounds=2,
    )
    assert tel["retrieval_rounds"] == 2
    assert tel["retry_trigger_reason"] == "evidence_gate"
    assert tel["rewritten_query"]
    assert tel["original_query"]

"""Synthetic tests: answer_guard false-refusal fixes (0.4.2-part9).

No testkit Q-IDs / real corpus filenames — invented texts only.
"""

from __future__ import annotations

from apps.api.services.answer_guard import (
    claim_number_in_sources,
    continues_source,
    copies_prompt_or_sources,
    extract_claim_numbers,
    polish_answer_citations,
    sentence_is_grounded,
    validate_answer,
)


SRC_CITY = [
    "[1] Справочник вымышленного края\n"
    "Столицей края с 1801 года является город Северск. "
    "В городе находится парламент и финансовый центр."
]

SRC_DATE = [
    "[1] Хроника приложений\n"
    "Сервис ОблакоМиг был выпущен в магазине 6 октября 2010 года. "
    "Позже появилась версия для планшетов."
]

SRC_HISTORY = [
    "[1] Архив строек\n"
    "Городской тоннель был открыт в 1935 году. "
    "Строительство третьей очереди началось в 1940 году."
]

SRC_TRAP = [
    "[1] Записки наблюдателя\n"
    "В 1671 году исследователь Оле Смотров оценил величину около 215000, "
    "наблюдая спутники вымышленной планеты Даль. "
    "Современное точное значение в этом фрагменте не приводится."
]


def test_peeled_grounded_ratio_keeps_fact():
    """Fluff sentences dropped → keep grounded remainder (do not grounded_ratio-refuse)."""

    ans = (
        "Столицей края является Северск [1]. "
        "Климат мягкий. Туризм растёт. Экономика разнообразна. "
        "История древняя. Культура богата."
    )
    out = polish_answer_citations(
        ans,
        SRC_CITY,
        min_support=0.2,
        min_grounded_ratio=0.5,
        question="Какой город является столицей края?",
    )
    assert out.get("refuse") is False, out
    assert "Северск" in (out.get("answer") or "")
    assert float((out.get("metrics") or {}).get("grounded_ratio") or 0) < 0.5


def test_short_date_copy_from_source_not_quality_refuse():
    ans = "6 октября 2010 года [1]."
    assert copies_prompt_or_sources(ans, "Вопрос: когда выпущен сервис?", SRC_DATE) is False
    assert continues_source(ans, SRC_DATE) is False
    gate = validate_answer(
        ans,
        prompt="Вопрос: когда выпущен сервис?",
        sources=SRC_DATE,
        min_support=0.2,
        min_grounded_ratio=0.4,
        question="Когда выпущен сервис ОблакоМиг?",
    )
    assert gate.get("ok") is True, gate
    assert not gate.get("refuse"), gate
    assert "2010" in (gate.get("answer") or "")


def test_short_name_answer_grounded():
    ok, _, ids = sentence_is_grounded("Северск", SRC_CITY, token_min=0.15)
    assert ok is True and ids
    gate = validate_answer(
        "Северск [1].",
        prompt="q",
        sources=SRC_CITY,
        min_support=0.2,
        min_grounded_ratio=0.4,
        question="Какой город является столицей края?",
    )
    assert not gate.get("refuse"), gate
    assert "Северск" in (gate.get("answer") or "")


def test_year_in_source_short_answer_passes():
    gate = validate_answer(
        "1935 [1]",
        prompt="q",
        sources=SRC_HISTORY,
        min_support=0.2,
        min_grounded_ratio=0.4,
        question="В каком году открыт тоннель?",
    )
    assert not gate.get("refuse"), gate
    assert "1935" in (gate.get("answer") or "")


def test_spaced_claim_number_extracted():
    nums = extract_claim_numbers("Современное значение — 299 792,458 км/с.")
    assert any(n.startswith("299792") for n in nums), nums


def test_parametric_spaced_number_without_source_refused():
    """Number absent from excerpts must refuse (parametric trap family)."""

    ans = (
        "299 792,458 км/с [1]. "
        "В 1671 году Оле Смотров оценил величину в 215 000 [1]."
    )
    assert "299792458" in extract_claim_numbers(ans) or any(
        n.startswith("299792") for n in extract_claim_numbers(ans)
    )
    assert claim_number_in_sources("299792458", SRC_TRAP) is False
    out = polish_answer_citations(
        ans,
        SRC_TRAP,
        min_support=0.2,
        min_grounded_ratio=0.4,
        question="Какие исследования проводились по планете Даль?",
    )
    assert out.get("refuse") is True, out
    reason = (out.get("metrics") or {}).get("refuse_reason") or ""
    assert "hallucinated_number" in reason


def test_grounded_history_number_still_passes():
    ans = (
        "В 1671 году Оле Смотров оценил величину около 215000, "
        "наблюдая спутники планеты Даль. [1]"
    )
    out = polish_answer_citations(
        ans,
        SRC_TRAP,
        min_support=0.2,
        min_grounded_ratio=0.4,
        question="Какие исследования проводились по планете Даль?",
    )
    assert out.get("refuse") is False, out
    assert "1671" in (out.get("answer") or "") or "215" in (out.get("answer") or "")


def test_long_verbatim_source_dump_still_flagged():
    # Verbatim dump of a long source span (not a short factual extract).
    src_long = [
        "[1] Хроника\n"
        "Сервис ОблакоМиг был выпущен в магазине 6 октября 2010 года. "
        "Позже появилась версия для планшетов. Затем авторы добавили фильтры, "
        "истории и прямые трансляции, а аудитория выросла до миллионов пользователей "
        "в вымышленной стране Северск."
    ]
    body = (
        "Сервис ОблакоМиг был выпущен в магазине 6 октября 2010 года. "
        "Позже появилась версия для планшетов. Затем авторы добавили фильтры, "
        "истории и прямые трансляции, а аудитория выросла до миллионов пользователей "
        "в вымышленной стране Северск."
    )
    ans = body + " [1]"
    assert copies_prompt_or_sources(ans, "prompt", src_long) is True

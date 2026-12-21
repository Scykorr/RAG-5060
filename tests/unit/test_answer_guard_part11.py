"""0.4.2-part11: grounding titles, speech-act evidence, degenerate LLM fallback.

Synthetic texts only — no testkit IDs / real corpus filenames.
"""

from __future__ import annotations

from apps.api.services.answer_guard import (
    digit_in_text,
    evidence_sufficient,
    excerpt_relevant_to_question,
    honest_extractive,
    is_degenerate_generation,
    peel_final_answer,
    polish_answer_citations,
    question_content_stems,
    sentence_is_grounded,
    split_sentences,
    validate_answer,
)


SRC_LAW = [
    "[1] Закон — О тишине в ночное время (77-ФЗ)\n"
    "Статья 2. Для целей настоящего закона тишина означает отсутствие шума, "
    "мешающего отдыху граждан в ночные часы."
]

SRC_CAPITAL = [
    "[1] Справочник края\n"
    "Столицей вымышленного края является город Северск. "
    "Парламент расположен в Северске."
]

SRC_DEF = [
    "[1] Глоссарий\n"
    "Квантовый фонарь (от лат. lumen) — прибор, собирающий слабый свет в узкий луч."
]

SRC_TERM = [
    "[1] Устав края\n"
    "Глава края избирается сроком на 6 лет гражданами края."
]


def test_statute_number_on_title_line_passes_evidence():
    q = "Что такое тишина согласно закону 77-ФЗ?"
    # Body omits the code; title line still carries 77-ФЗ.
    ev = evidence_sufficient(q, SRC_LAW, min_key_cover=0.4)
    assert ev["ok"] is True, ev
    assert not ev.get("digit_missing")


def test_statute_number_absent_everywhere_still_fails_evidence():
    q = "Что такое тишина согласно закону 77-ФЗ?"
    src = [
        "[1] Закон — О тишине\n"
        "Статья 2. Для целей настоящего закона тишина означает отсутствие шума."
    ]
    ev = evidence_sufficient(q, src, min_key_cover=0.4)
    assert ev["ok"] is False
    assert "77" in (ev.get("digit_missing") or ev.get("missing") or [])


def test_speech_act_definition_question_not_blocked_by_meta_stems():
    q = "Как расшифровывается слово «квантовый фонарь»?"
    keys = question_content_stems(q)
    assert all("расшифр" not in k and k != "слов" for k in keys)
    ev = evidence_sufficient(q, SRC_DEF, min_key_cover=0.4)
    assert ev["ok"] is True, ev


def test_paraphrase_with_cases_and_citations_grounds():
    ans = (
        "Столицей края считается Северск [1]. "
        "Там же заседает парламент края."
    )
    ok, _, ids = sentence_is_grounded(
        "Столицей края считается Северск.", SRC_CAPITAL, token_min=0.12
    )
    assert ok is True and ids
    pol = polish_answer_citations(
        ans, SRC_CAPITAL, min_support=0.2, min_grounded_ratio=0.5, question="Какой город столица края?"
    )
    assert pol.get("refuse") is False, pol
    assert "Северск" in (pol.get("answer") or "")


def test_list_style_numeric_answer_grounds_from_title_and_body():
    src = [
        "[1] Хроника техники (24-ФЗ, 1995)\n"
        "Первый открытый стандарт обмена сообщениями принят в 1995 году."
    ]
    ans = "24-ФЗ, 1995 [1]."
    ok, _, ids = sentence_is_grounded("24-ФЗ, 1995.", src, token_min=0.12)
    assert ok is True and ids
    gate = validate_answer(
        ans, prompt="q", sources=src, min_support=0.2, min_grounded_ratio=0.4
    )
    assert not gate.get("refuse"), gate


def test_prompt_echo_keeps_pre_echo_refusal_not_drifted_tail():
    raw = (
        "не найдено в документах [1].\n\n"
        "user: Вопрос: Как называется самая высокая гора в соседней стране?\n\n"
        "Ответь своими словами на русском одним-двумя абзацами. "
        "После факта укажи номер выдержки в квадратных скобках.\n"
        "assistant\n\n"
        "Самая высокая гора в соседней стране — пик Северный. [1]"
    )
    peeled = peel_final_answer(raw)
    assert "не найдено" in peeled.lower()
    assert "пик северный" not in peeled.lower()
    gate = validate_answer(
        raw, prompt="q", sources=SRC_CAPITAL, min_support=0.2, min_grounded_ratio=0.5
    )
    assert gate.get("refuse") is True


def test_million_ruble_claim_absent_from_sources_refused():
    src = [
        "[1] Устав банка\n"
        "Банк с универсальной лицензией вправе проводить операции, перечисленные в статье 5. "
        "Требование установлено для устойчивости кредитной организации."
    ]
    raw = (
        "100 миллионов рублей [1].\n\n"
        "user: Вопрос: Каков минимальный размер уставного капитала?\n\n"
        "Ответь своими словами на русском одним-двумя абзацами. "
        "Укажи номер выдержки в квадратных скобках.\n"
        "assistant\n\n"
        "Минимальный капитал составляет 100 миллионов рублей [1]. "
        "Это обязательное требование законодательства."
    )
    gate = validate_answer(
        raw,
        prompt="q",
        sources=src,
        min_support=0.2,
        min_grounded_ratio=0.4,
        question="Каков минимальный размер уставного капитала банка?",
    )
    assert gate.get("refuse") is True
    assert "не найдено" in (gate.get("answer") or "").lower()


def test_soft_absence_wording_is_refusal():
    gate = validate_answer(
        "Искомый объект не упоминается в предоставленных выдержках. [1]",
        prompt="q",
        sources=SRC_CAPITAL,
        min_support=0.2,
        min_grounded_ratio=0.4,
    )
    assert gate.get("refuse") is True


def test_prompt_echo_peels_to_factual_tail():
    raw = (
        "1\n\n"
        "user: Вопрос: Кем был первый хозяин?\n\n"
        "Ответь своими словами на русском одним-двумя абзацами. "
        "После факта укажи номер выдержки в квадратных скобках.\n"
        "assistant\n\n"
        "Первым хозяином был странствующий торговец. [1]"
    )
    peeled = peel_final_answer(raw)
    assert "торговец" in peeled.lower()
    assert "ответь своими словами" not in peeled.lower()
    assert is_degenerate_generation(raw) is False


def test_lone_digit_generation_is_degenerate():
    assert is_degenerate_generation("1") is True
    assert is_degenerate_generation("1\n\n[1]\n\n[1]\n") is True
    assert is_degenerate_generation("Северск — столица края. [1]") is False


def test_spelled_legal_amount_grounds_digit_paraphrase():
    src = [
        "[1] Кодекс о нарушениях\n"
        "Превышение предела на величину более 20, но не более 40 единиц — "
        "влечёт штраф в размере пятисот рублей."
    ]
    assert digit_in_text("500", src[0])
    ok, _, ids = sentence_is_grounded(
        "Штраф за превышение составляет 500 рублей.", src, token_min=0.12
    )
    assert ok is True and ids
    gate = validate_answer(
        "Штраф составляет 500 рублей. [1]",
        prompt="q",
        sources=src,
        min_support=0.2,
        min_grounded_ratio=0.4,
        question="Какой штраф предусмотрен за превышение?",
    )
    assert not gate.get("refuse"), gate


def test_numbered_list_markers_stay_with_claim():
    sents = split_sentences("1. Столица края — Северск. 2. Парламент тоже в Северске.")
    assert sents[0].startswith("1.")
    assert "Северск" in sents[0]
    src = SRC_CAPITAL
    pol = polish_answer_citations(
        "1. Столицей края считается Северск [1]. 2. Парламент расположен в Северске [1].",
        src,
        min_support=0.2,
        min_grounded_ratio=0.5,
        question="Какой город столица края?",
    )
    assert pol.get("refuse") is False, pol


def test_outline_not_found_tail_keeps_grounded_year():
    src = [
        "[1] Хроника науки\n"
        "Явление было открыто в 1911 году в криогенной лаборатории."
    ]
    raw = "1911 год [1]. Сравнение: не найдено в документах. Список: не найдено в документах."
    peeled = peel_final_answer(raw)
    assert "1911" in peeled
    assert "сравнение" not in peeled.lower()
    gate = validate_answer(
        raw, prompt="q", sources=src, min_support=0.2, min_grounded_ratio=0.5
    )
    assert not gate.get("refuse"), gate
    assert "1911" in (gate.get("answer") or "")


def test_fee_ask_without_amount_fails_evidence_even_if_law_code_in_title():
    q = "Сколько составляет госпошлина за выдачу сертификата по закону № 63-ФЗ?"
    src = [
        "[1] Закон об электронной подписи (63-ФЗ)\n"
        "Сертификат выдаётся за установленную удостоверяющим центром плату. "
        "Размер платы определяется центром."
    ]
    ev = evidence_sufficient(q, src, min_key_cover=0.4)
    assert ev["ok"] is False
    assert "price" in (ev.get("attr_missing") or [])
    out = honest_extractive(src, question=q)
    assert "не найдено" in out.lower()


def test_fine_ask_without_amount_fails_evidence():
    q = "Какой штраф по закону № 15-ФЗ предусмотрен за курение в запрещённом месте?"
    src = [
        "[1] Закон об охране здоровья (15-ФЗ)\n"
        "Курение табака запрещено на отдельных территориях и в помещениях. "
        "Для обозначения мест запрета размещается специальный знак."
    ]
    ev = evidence_sufficient(q, src, min_key_cover=0.4)
    assert ev["ok"] is False
    out = honest_extractive(src, question=q)
    assert "не найдено" in out.lower()


def test_unanswerable_without_attribute_still_refuses_extractive():
    q = "Сколько стоил прибор Север-8 на старте продаж?"
    src = [
        "[1] Каталог\n"
        "Прибор Север-8 поддерживает быструю зарядку. Обновление вышло в 2018 году."
    ]
    assert evidence_sufficient(q, src, min_key_cover=0.3)["ok"] is False
    assert excerpt_relevant_to_question(q, src[0])["ok"] is False
    out = honest_extractive(src, question=q)
    assert "не найдено" in out.lower()


def test_parametric_wrong_term_number_refused():
    ans = "Глава края избирается сроком на 4 года. [1]"
    gate = validate_answer(
        ans,
        prompt="q",
        sources=SRC_TERM,
        min_support=0.2,
        min_grounded_ratio=0.4,
        question="На какой срок избирается глава края?",
    )
    assert gate.get("refuse") is True
    assert "не найдено" in (gate.get("answer") or "").lower()

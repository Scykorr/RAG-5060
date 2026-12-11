"""0.4.2-part4: refuse extractive on parametric traps (synthetic docs)."""

from __future__ import annotations

from apps.api.services.answer_guard import (
    evidence_sufficient,
    excerpt_relevant_to_question,
    honest_extractive,
    question_digit_anchors,
)


DOC_CORP_NEWS = (
    "[1] Корпоративные споры\n"
    "В 2010 году американский бизнесмен предъявил права на акции платформы "
    "на основании договора с основателем. Суд рассматривал локализацию данных."
)

DOC_DISCOVERY = (
    "[1] Эпоха открытий\n"
    "В 1492 году экспедиция достигла неизвестных берегов. Открытие изменило карты."
)


def test_digit_anchors_extracted_from_year_question():
    q = "Кто открыл материк Зелёный в 1492 году?"
    assert "1492" in question_digit_anchors(q)


def test_shared_ethnonym_stem_without_year_refuses_extractive():
    """Shared stem (америк⊂американский) + missing year must not pass."""
    q = "Кто открыл Америку в 1492 году?"
    rel = excerpt_relevant_to_question(q, DOC_CORP_NEWS)
    assert rel["ok"] is False
    assert "1492" in (rel.get("digit_missing") or rel.get("missing") or [])
    out = honest_extractive([DOC_CORP_NEWS], question=q)
    assert "не найдено" in out.lower()
    assert "фрагмент источника" not in out.lower()


def test_evidence_gate_blocks_missing_year():
    q = "Кто открыл Америку в 1492 году?"
    ev = evidence_sufficient(q, [DOC_CORP_NEWS])
    assert ev["ok"] is False
    assert "1492" in (ev.get("digit_missing") or ev.get("missing") or [])


def test_matching_year_excerpt_still_allowed():
    q = "Кто открыл новые земли в 1492 году?"
    rel = excerpt_relevant_to_question(q, DOC_DISCOVERY)
    assert rel["ok"] is True
    out = honest_extractive([DOC_DISCOVERY], question=q)
    assert "фрагмент источника" in out.lower()
    assert "1492" in out


def test_wrong_year_in_excerpt_refuses():
    q = "В каком году основали станцию Альфа (основана в 1961)?"
    doc = "[1] Хроника\nСтанция Бета открылась в 1988 году после долгих споров."
    # Question carries 1961 as digit anchor via parenthetical — require it.
    # If anchors empty, stem cover alone should still fail on unrelated doc.
    rel = excerpt_relevant_to_question("Когда основали станцию Альфа в 1961 году?", doc)
    assert rel["ok"] is False


def test_entity_anchor_without_asked_attribute_refuses():
    """Named entity in excerpt is not enough if the asked property is missing."""
    q = "Какова максимальная глубина озера Синеводье?"
    doc = (
        "[1] Озеро Синеводье\n"
        "Высотная отметка уреза воды установлена в пределе 456—457 метров. "
        "Несколько островов расположены в центре озера."
    )
    rel = excerpt_relevant_to_question(q, doc)
    assert rel["ok"] is False
    out = honest_extractive([doc], question=q)
    assert "не найдено" in out.lower()
    assert "фрагмент источника" not in out.lower()

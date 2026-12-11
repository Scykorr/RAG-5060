"""0.4.2-part2-fix: honest_extractive relevance gate (synthetic, no testkit)."""

from __future__ import annotations

from apps.api.services.answer_guard import (
    excerpt_relevant_to_question,
    honest_extractive,
    question_anchor_stems,
)
from apps.api.settings import get_settings


DOC_WATER = (
    "[1] История очистки\n"
    "В 1924 году Иван Петров открыл способ очистки воды озоном. "
    "Метод быстро распространился на городские станции водоподготовки."
)

DOC_SOIL_UV = (
    "[1] Планета X\n"
    "Питательных веществ в почве достаточно для поддержания жизни, однако "
    "жизненные формы должны иметь защиту от интенсивного ультрафиолетового света. "
    "Первая космическая скорость составляет 3,6 км/с."
)

DOC_PHONE_HISTORY = (
    "[1] Империя\n"
    "В XVII веке титулами российских монархов были царь и великий князь. "
    "Телеграфные линии появились значительно позже."
)

DOC_DEVICE = (
    "[1] Каталог устройств\n"
    "NovaPhone 8 поддерживает быструю зарядку. В апреле 2018 года вышло обновление прошивки."
)

DOC_PERSON = (
    "[1] Биография\n"
    "Алексей Смирнов родился 9 марта 1934 года в небольшом городе на Волге."
)


def test_settings_extractive_thresholds_default():
    s = get_settings()
    assert 0.5 <= s.extractive_min_stem_cover <= 1.0
    assert s.extractive_min_stem_hits >= 2


def test_weak_single_stem_match_is_not_relevant():
    """Shared common nouns in unrelated prose must not pass without anchors."""
    q = "Какова скорость света в вакууме?"
    assert question_anchor_stems(q) == []
    rel = excerpt_relevant_to_question(q, DOC_SOIL_UV)
    assert rel["ok"] is False
    assert rel["mode"] == "stems"
    out = honest_extractive([DOC_SOIL_UV], question=q)
    assert "не найдено" in out.lower()
    assert "фрагмент источника" not in out.lower()


def test_strong_multi_stem_match_allows_extractive():
    q = "Когда Иван Петров открыл очистку воды озоном?"
    # Proper names are anchors; excerpt must cover a majority of them.
    anchors = question_anchor_stems(q)
    assert "петр" in anchors or "иван" in anchors
    rel = excerpt_relevant_to_question(q, DOC_WATER)
    assert rel["ok"] is True
    out = honest_extractive([DOC_WATER], question=q)
    assert "фрагмент источника" in out.lower()
    assert "1924" in out or "озон" in out.lower() or "петров" in out.lower()


def test_latin_anchor_allows_extractive_when_product_present():
    q = "Какая модель была представлена позже — NovaPhone 7 или NovaPhone 8?"
    anchors = question_anchor_stems(q)
    assert any("novaphone" in a for a in anchors)
    rel = excerpt_relevant_to_question(q, DOC_DEVICE)
    assert rel["ok"] is True
    assert rel["mode"] == "anchors"
    out = honest_extractive([DOC_DEVICE], question=q)
    assert "фрагмент источника" in out.lower()
    assert "novaphone" in out.lower()


def test_partial_topic_word_alone_refuses_extractive():
    """Shared topic noun without asked entity/place → not_found."""
    q = "Кто изобрёл телефон в Антарктиде?"
    rel = excerpt_relevant_to_question(q, DOC_PHONE_HISTORY)
    assert rel["ok"] is False
    out = honest_extractive([DOC_PHONE_HISTORY], question=q)
    assert "не найдено" in out.lower()


def test_person_anchor_majority_allows_one_sided_compare_excerpt():
    q = "Кто родился раньше — Алексей Смирнов или Мария Ковалева?"
    anchors = question_anchor_stems(q)
    assert any(a.startswith("смирн") for a in anchors)
    assert any(a.startswith("ковалев") for a in anchors)
    rel = excerpt_relevant_to_question(q, DOC_PERSON)
    # Majority of name anchors; excerpt has Алексей+Смирнов.
    assert rel["ok"] is True
    out = honest_extractive([DOC_PERSON], question=q)
    assert "фрагмент источника" in out.lower()

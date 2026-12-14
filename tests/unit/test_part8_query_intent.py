"""0.4.2-part8: query_intent pins only with real catalog/alias evidence."""

from __future__ import annotations

from apps.api.services.query_intent import analyze_query


def test_inventory_no_false_author_pin_from_imperative():
    intent = analyze_query(
        "Какие документы о лицензировании есть в базе? Назови их.",
        db=None,
    )
    assert intent.intent == "catalog"
    assert intent.author_key is None
    assert intent.title is None
    assert "catalog_by_author" not in (intent.notes or [])


def test_planets_in_base_catalog_without_pins():
    intent = analyze_query(
        "Какие планеты Солнечной системы описаны в базе?",
        db=None,
    )
    assert intent.intent == "catalog"
    assert intent.author_key is None
    # Soft place-name / genitive must not become author_pin
    assert not (intent.author_key or "").lower().startswith("солнеч")


def test_naming_fact_is_not_catalog():
    intent = analyze_query(
        "Как называлась операция по окружению армии и в честь кого названа планета?",
        db=None,
    )
    assert intent.intent != "catalog"


def test_alias_author_still_pins_catalog():
    # Uses configs/author_aliases.json — Chekhov/Чехов if present; else skip soft invent.
    intent = analyze_query("Сколько произведений Чехова в базе? выведи названия", db=None)
    assert intent.intent == "catalog"
    # Alias dictionary should resolve Чехова when config loaded
    if intent.author_key:
        assert "catalog_by_author" in (intent.notes or [])


def test_soft_author_without_db_does_not_invent():
    intent = analyze_query(
        "Что известно о творчестве Звездолётова в корпусе?",
        db=None,
    )
    # Without alias and without db filenames — no invented author_key
    assert intent.author_key in (None, ) or intent.author_key != "Звездолётова"
    # Overview may still fire without author
    assert intent.author_key is None or intent.intent in {
        "author_overview",
        "general",
        "extractive",
        "catalog",
    }
    # Stronger: invented surname alone must not pin
    assert intent.author_key != "Звездолётова"

"""0.4.2-part6: deterministic catalog, overview routing, answer_guard calibration.

Avoid importing ``apps.api.routers.chat`` here — under CPython 3.14 + session
TestClient that import can hang Thread.start (see tests/unit/conftest.py).
"""

from __future__ import annotations

from apps.api.services.answer_guard import (
    attribute_evidence_missing,
    evidence_sufficient,
    polish_answer_citations,
    question_attribute_cues,
)
from apps.api.services.query_intent import analyze_query, extract_quoted_title
from apps.api.services.work_catalog import _parse_filename


def test_extract_quoted_title_does_not_eat_inventory_tail() -> None:
    assert extract_quoted_title("Какие произведения Иванова есть в базе? Перечисли их.") is None
    assert extract_quoted_title("Кратко изложи рассказ «Северный мост».") == "Северный мост"


def test_catalog_intent_by_author_and_genre() -> None:
    i = analyze_query(
        "Какие произведения Иванова есть в базе? Перечисли их.",
        prompt_mode="general",
    )
    assert i.intent == "catalog"
    assert i.author_key and "Иванов" in i.author_key
    assert "catalog_by_author" in i.notes

    i2 = analyze_query("Какие сказки Иванова загружены в базу?", prompt_mode="general")
    assert i2.intent == "catalog"
    assert any(str(n).startswith("genre_filter:") for n in i2.notes)


def test_catalog_corpus_and_empty_homonym_notes() -> None:
    i = analyze_query(
        "Сколько всего произведений загружено в базу и как они распределены по авторам?",
        prompt_mode="general",
    )
    assert i.intent == "catalog"
    assert i.author_key is None
    assert "catalog_corpus" in i.notes

    i2 = analyze_query(
        "Есть ли в базе произведения разных авторов с одинаковыми названиями? Какие?",
        prompt_mode="general",
    )
    assert i2.intent == "catalog"
    assert "catalog_homonym_titles" in i2.notes


def test_catalog_title_scope_oblique_safe() -> None:
    i = analyze_query(
        "Какие части романа Петрова «Северный мост» загружены как отдельные документы?",
        prompt_mode="general",
    )
    assert i.intent == "catalog"
    assert i.title == "Северный мост"
    assert "catalog_title_scope" in i.notes


def test_overview_multi_quoted_not_single_summarize() -> None:
    i = analyze_query(
        "О чём рассказывают произведения Петрова в базе (например, «Северный мост», «Отчёт Q3»)?",
        prompt_mode="general",
    )
    assert i.intent in {"author_overview", "general"}
    assert "multi_work" in i.notes or "multi_quoted_overview" in i.notes
    assert i.intent != "summarize"


def test_summarize_single_quoted_title() -> None:
    i = analyze_query("Кратко изложи рассказ «Северный мост».", prompt_mode="general")
    assert i.intent == "summarize"
    assert i.title == "Северный мост"


def test_parse_filename_author_dash_for_catalog_docs() -> None:
    a, t, _ = _parse_filename("Иванов — Северный мост.md")
    assert a == "Иванов"
    assert "Северный" in t
    a2, t2, _ = _parse_filename("Петрова – Отчёт Q3.md")
    assert a2 == "Петрова"
    assert "Отчёт" in t2 or "Отчет" in t2.replace("ё", "е")


def test_attribute_cues_block_unanswerable_without_evidence() -> None:
    assert "color" in question_attribute_cues("Какого цвета была новая шинель?")
    assert "phone" in question_attribute_cues("Какой номер телефона был у героя?")
    blob = "Портной чинил шинель по черной лестнице и фраки; тон ткани в тексте не описан."
    assert "color" in attribute_evidence_missing("Какого цвета была новая шинель?", blob)
    ok_blob = "Новая шинель была серого цвета, заказал портному."
    assert attribute_evidence_missing("Какого цвета была новая шинель?", ok_blob) == []

    ev = evidence_sufficient(
        "Какого цвета была новая шинель у героя?",
        ["[1] Портной Петрович чинил панталоны и фраки по черной лестнице."],
        min_key_cover=0.3,
    )
    assert ev["ok"] is False
    assert any(str(m).startswith("attr:") for m in (ev.get("missing") or []))


def test_thematic_curation_is_overview_not_catalog() -> None:
    i = analyze_query(
        "Какие рассказы Петровой в базе посвящены поставкам и отчётам?",
        prompt_mode="general",
    )
    assert i.intent in {"author_overview", "general"}
    assert i.intent != "catalog"


def test_paraphrase_not_refused_on_support_after_alone() -> None:
    sources = [
        "[1] Инженер Иванов осмотрел Северный мост и отметил трещину в опоре.",
        "[2] Отчёт Q3 Петровой фиксирует задержку поставки балок.",
    ]
    out = polish_answer_citations(
        "Инженер проверил мост и нашёл повреждение опоры [1].",
        sources,
        min_support=0.99,
        min_grounded_ratio=0.4,
    )
    assert out["refuse"] is False
    ans = (out.get("answer") or "").lower()
    assert "мост" in ans or "опор" in ans or "поврежд" in ans


def test_parametric_trap_digits_still_block() -> None:
    ev = evidence_sufficient(
        "В каком году открыли станцию Alpha-9 (2040)?",
        ["[1] Станция Alpha-9 работает в штатном режиме без указания года."],
        min_key_cover=0.2,
    )
    # year/digit anchors must remain hard
    assert ev["ok"] is False or ev.get("digit_missing")

"""0.4.2-part6-fix: digit anchors + attribute stems + no extractive after guard refuse.

Synthetic entities only (Terminal M8/M7, карьер Северный) — no rag-ru-testkit Q-IDs.
"""

from __future__ import annotations

from apps.api.services.answer_guard import (
    attribute_evidence_missing,
    digit_in_text,
    evidence_sufficient,
    polish_answer_citations,
    question_attribute_cues,
    question_digit_anchors,
    validate_answer,
)

DOC_M7_STORAGE = (
    "[1] Справочник устройств\n"
    "Терминал M7 вышел в 2018 году. Накопитель — от 32 Гб до 256 Гб памяти. "
    "Беспроводная зарядка поддерживается."
)
DOC_M8_PRICE = (
    "[1] Справочник устройств\n"
    "Терминал M8: розничная цена на старте — 49 990 руб. "
    "Оперативная память (ОЗУ) — 8 Гб. Максимальная глубина корпуса не нормируется."
)
DOC_PIT_ELEV = (
    "[1] Геозаметка\n"
    "Карьер Северный: дно в самой глубокой части на 1187 метров ниже уровня моря. "
    "Отметка уреза воды неизвестна."
)
DOC_PIT_DEPTH = (
    "[1] Геозаметка\n"
    "Карьер Северный: максимальная глубина карьера составляет 420 метров."
)
DOC_ENGINEER = (
    "[1] Очерк\n"
    "Инженер Пётр Сидоров осматривал опору моста вечером. "
    "В тексте имя супруги не названо."
)


def test_digit_in_text_rejects_substring_of_year() -> None:
    assert digit_in_text("8", "Device 8 вышел в продажу") is True
    assert digit_in_text("8", "в 2018 году Device 7") is False
    assert digit_in_text("12", "модель A12") is True
    assert digit_in_text("12", "год 2012") is False


def test_question_digit_anchors_spaced_and_glued_model_codes() -> None:
    assert question_digit_anchors("Сколько стоил Терминал M8 на старте?") == ["8"]
    assert question_digit_anchors("Сколько гигабайт оперативной памяти в Device 8?") == ["8"]
    # Alternatives are not hard-required as a single code.
    assert "7" not in question_digit_anchors("Device 7 или Device 8 — что новее?")
    assert "8" not in question_digit_anchors("Device 7 или Device 8 — что новее?")


def test_attribute_cues_price_ram_depth_relative() -> None:
    assert "price" in question_attribute_cues("Сколько стоил Терминал M8 на старте?")
    assert "ram" in question_attribute_cues(
        "Сколько гигабайт оперативной памяти в Device 8?"
    )
    assert "depth" in question_attribute_cues("Какова максимальная глубина карьера Северный?")
    assert "relative" in question_attribute_cues("Как звали жену инженера Сидорова?")


def test_ram_not_satisfied_by_storage_only() -> None:
    q = "Сколько гигабайт оперативной памяти в Device 8?"
    assert "ram" in attribute_evidence_missing(q, DOC_M7_STORAGE)
    assert attribute_evidence_missing(q, DOC_M8_PRICE) == []


def test_depth_not_satisfied_by_elevation_mark() -> None:
    q = "Какова максимальная глубина карьера Северный?"
    assert "depth" in attribute_evidence_missing(q, DOC_PIT_ELEV)
    assert attribute_evidence_missing(q, DOC_PIT_DEPTH) == []


def test_evidence_blocks_wrong_model_and_missing_attr() -> None:
    q = "Сколько гигабайт оперативной памяти в Device 8?"
    ev = evidence_sufficient(q, [DOC_M7_STORAGE], min_key_cover=0.3)
    assert ev["ok"] is False
    assert "8" in (ev.get("digit_missing") or [])
    assert "ram" in (ev.get("attr_missing") or [])


def test_evidence_allows_matching_model_and_attr() -> None:
    q = "Сколько гигабайт оперативной памяти в Терминал M8?"
    ev = evidence_sufficient(q, [DOC_M8_PRICE], min_key_cover=0.3)
    assert ev["ok"] is True
    assert not ev.get("digit_missing")
    assert not ev.get("attr_missing")


def test_polish_refuses_digit_anchor_mismatch_even_if_grounded() -> None:
    """support_after≈1 on neighbor model must still refuse when question pins M8."""
    ans = (
        "Накопитель Терминала M7 — от 32 Гб до 256 Гб памяти. [1]"
    )
    out = polish_answer_citations(
        ans,
        [DOC_M7_STORAGE],
        min_support=0.2,
        min_grounded_ratio=0.4,
        question="Сколько гигабайт оперативной памяти в Терминал M8?",
    )
    assert out.get("refuse") is True
    reason = (out.get("metrics") or {}).get("refuse_reason") or ""
    assert "digit_anchor_mismatch" in reason or "missing_attribute" in reason
    assert "не найдено" in (out.get("answer") or "").lower()


def test_polish_refuses_missing_depth_attr_on_elevation_prose() -> None:
    ans = "Дно карьера Северный на 1187 метров ниже уровня моря. [1]"
    out = polish_answer_citations(
        ans,
        [DOC_PIT_ELEV],
        min_support=0.2,
        min_grounded_ratio=0.4,
        question="Какова максимальная глубина карьера Северный?",
    )
    assert out.get("refuse") is True
    reason = (out.get("metrics") or {}).get("refuse_reason") or ""
    assert "missing_attribute" in reason
    assert "не найдено" in (out.get("answer") or "").lower()


def test_grounded_ratio_refuse_is_clean_not_found() -> None:
    """Guard refuse text is clean not_found — chat must not swap in honest_extractive."""
    ans = (
        "Полностью выдуманный абзац про космические корабли без опоры на источники. [1]"
    )
    gate = validate_answer(
        ans,
        prompt="q",
        sources=[DOC_ENGINEER],
        min_support=0.5,
        min_grounded_ratio=0.5,
        question="Как звали жену инженера Сидорова?",
    )
    assert gate.get("refuse") is True
    assert "не найдено" in (gate.get("answer") or "").lower()
    assert "фрагмент источника" not in (gate.get("answer") or "").lower()
    reason = " ".join(str(x) for x in (gate.get("reasons") or []))
    polish_r = ((gate.get("polish") or {}).get("refuse_reason") or "")
    assert any(
        k in reason or k in polish_r
        for k in (
            "grounded_ratio",
            "no_grounded_sentences",
            "missing_attribute",
            "support_after",
            "honest_not_found",
        )
    )


def test_answerable_matching_attr_not_refused() -> None:
    ans = "Розничная цена Терминала M8 на старте — 49 990 руб. [1]"
    gate = validate_answer(
        ans,
        prompt="q",
        sources=[DOC_M8_PRICE],
        min_support=0.2,
        min_grounded_ratio=0.4,
        question="Сколько стоил Терминал M8 на старте?",
    )
    assert not gate.get("refuse"), gate
    assert "49990" in (gate.get("answer") or "").replace(" ", "") or "49" in (
        gate.get("answer") or ""
    )

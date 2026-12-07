from apps.api.services.answer_guard import (
    source_label_from_filename,
    starts_like_fragment,
    validate_answer,
)


def test_fragment_start_detected():
    assert starts_like_fragment("ут же молчание. — Кто вы?")
    assert not starts_like_fragment("Печорин — герой романа Лермонтова.")


def test_validate_rejects_source_copy():
    src = ["[1] Длинный уникальный абзац про капитанскую дочку и Гринева в крепости Белогорской."]
    ans = "Длинный уникальный абзац про капитанскую дочку и Гринева в крепости Белогорской."
    from apps.api.services.answer_guard import copies_prompt_or_sources

    assert copies_prompt_or_sources(ans, "Вопрос: x\nИсточники:", src) is True
    gate = validate_answer(ans, prompt="Вопрос: x\nИсточники:", sources=src)
    # Polish drops ungrounded verbatim copy → honest refuse (ok may stay True with refuse).
    assert gate["refuse"] is True or gate["ok"] is False
    assert ("copies_prompt_or_source" in gate["reasons"]) or ("не найдено" in (gate.get("answer") or "").lower())


def test_source_label():
    label = source_label_from_filename("classic_Tolstoy_Kavkazskiy_plennik.txt")
    assert ("Tolstoy" in label) or ("Толстой" in label)

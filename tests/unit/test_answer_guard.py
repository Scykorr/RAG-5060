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
    gate = validate_answer(ans, prompt="Вопрос: x\nИсточники:", sources=src)
    assert gate["ok"] is False
    assert "copies_prompt_or_source" in gate["reasons"]


def test_source_label():
    assert "Tolstoy" in source_label_from_filename("classic_Tolstoy_Kavkazskiy_plennik.txt")

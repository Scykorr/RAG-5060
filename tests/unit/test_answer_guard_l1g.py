"""L1g: invalid cites, hallucination gate, boilerplate extractive."""

from apps.api.services.answer_guard import (
    honest_extractive,
    is_boilerplate_text,
    polish_answer_citations,
    scrub_invalid_citation_tokens,
    validate_answer,
)
from apps.api.services.llm_adapter import clip_truncated_answer


SRC = [
    "[1] Гринев прибыл в Белогорскую крепость и познакомился с Машей Мироновой.",
    "[2] Пугачёв взял крепость; Швабрин перешёл на сторону мятежников.",
    "[3] Капитанская дочка — повесть Пушкина о крестьянской войне и чести.",
]


def test_scrub_literal_n_placeholders():
    text = "Повесть о чести. [1] [n] [n] [n] [99] [0]"
    out, meta = scrub_invalid_citation_tokens(text, max_label=3)
    assert "[n]" not in out
    assert "[99]" not in out
    assert "[0]" not in out
    assert "[1]" in out
    assert meta["invalid_citations"] >= 3


def test_hallucinated_1825_and_shvabrin_family_refused():
    ans = (
        "«Капитанская дочка» — роман Пушкина, написанный в 1825 году. "
        "В книге рассказывается о жизни семьи крестьянского помещика Швабрина. [1] [3] "
        + ("[n] " * 40)
    )
    gate = validate_answer(ans, prompt="Вопрос: о чём", sources=SRC, min_support=0.3)
    assert gate["refuse"] is True
    assert "не найдено" in gate["answer"].lower() or gate["polish"].get("dropped_ungrounded", 0) > 0


def test_voskresenie_tolstoy_hallucination_cut():
    ans = "Пушкин написал роман «Воскресение» в ссылке. [1]"
    gate = validate_answer(ans, prompt="q", sources=SRC, min_support=0.3, min_grounded_ratio=0.5)
    assert gate["refuse"] is True


def test_grounded_sentence_kept():
    ans = "Капитанская дочка — повесть Пушкина о крестьянской войне и чести. [3]"
    pol = polish_answer_citations(ans, SRC, min_support=0.2, min_grounded_ratio=0.4)
    assert pol["refuse"] is False
    assert "Капитанская дочка" in pol["answer"]
    assert pol["metrics"]["invalid_citations"] == 0


def test_digit_anchor_grounds_cross_lang_paraphrase():
    sources = [
        "[1] Счёт №42. Сумма к оплате: 12500 RUB. НДС: 20%.",
    ]
    # RU paraphrase sharing the long digit anchor (English-only lines are peeled by post_filter).
    ans = "Итого к оплате 12500, НДС 20%. [1]"
    pol = polish_answer_citations(ans, sources, min_support=0.2, min_grounded_ratio=0.4)
    assert pol["refuse"] is False
    assert "12500" in pol["answer"]
    # Cross-lang digit path still grounds at sentence level
    from apps.api.services.answer_guard import sentence_is_grounded

    ok, _, _ = sentence_is_grounded(
        "Invoice total is 12500 including VAT 20%.",
        sources,
        token_min=0.12,
    )
    assert ok is True


def test_clip_truncated_incomplete_list():
    text = "1. Онегин — романтизм, Печорин — ре"
    clipped, meta = clip_truncated_answer(text, finish_reason="length")
    assert meta["truncated"] or meta["incomplete_list"]
    assert clipped == "" or clipped.endswith((".", "!", "?", "…"))


def test_boilerplate_detected():
    toc = "Война и мир\n— Том 1\nТом 2 →\nДата создания: 1863—1869\nИсточник:\nТолстой Л."
    assert is_boilerplate_text(toc) is True


def test_honest_extractive_skips_boilerplate_prefers_question():
    class C:
        def __init__(self, text):
            self.text = text
            self.id = "x"
            self.document_id = "d"
            self.version_id = "v"
            self.page_start = None
            self.metadata_json = {}

    chunks = [
        C("Том 2 →\nДата создания: 1863\nИсточник:\nwikisource"),
        C(
            "Андрей Болконский думал о славе накануне Аустерлица. "
            "Война казалась ему путём к величию."
        ),
    ]
    out = honest_extractive(
        ["[1] meta", "[2] Андрей Болконский думал о славе накануне Аустерлица."],
        chunks=chunks,
        question="О чём думал Андрей Болконский?",
    )
    assert "Дата создания" not in out
    assert "Андрей" in out or "славе" in out

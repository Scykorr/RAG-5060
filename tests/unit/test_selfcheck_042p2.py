"""0.4.2-part2: selfcheck morphology, overview, entities (synthetic corpus)."""

from __future__ import annotations

from apps.api.services.answer_guard import evidence_sufficient, question_content_stems
from apps.api.services.retrieval_selfcheck import answer_supported, sources_cover_question
from apps.api.settings import Settings, get_settings


# Synthetic docs — not from testkit
DOC_WATER = (
    "[1] Справочник очистки\n"
    "В 1924 году Иван Петров открыл способ очистки воды озоном. "
    "Метод применяется на станциях водоподготовки в северных районах."
)
DOC_BRIDGE = (
    "[2] Городская хроника\n"
    "Мостовой пролёт через реку Нева был открыт в 1955 году. "
    "Инженерный проект подготовила группа под руководством Сидорова."
)
DOC_FOREST = (
    "[3] Лесная энциклопедия\n"
    "Белка обыкновенная запасает орехи на зиму. "
    "В хвойных лесах она строит гнёзда из веток и мха."
)
DOC_CLOCK = (
    "[4] Музей техники\n"
    "Маятниковые часы Гюйгенса измеряют время с высокой точностью для своей эпохи. "
    "Корпус изготовлен из дуба, циферблат украшен гравировкой."
)


def test_settings_selfcheck_defaults():
    s = get_settings()
    assert s.selfcheck_question_min_hits >= 1
    assert 0.0 < s.selfcheck_answer_stem_min_ratio <= 1.0
    assert isinstance(s.selfcheck_overview_skip_question_cover, bool)
    # Settings class exposes the same fields
    bare = Settings()
    assert bare.selfcheck_question_min_hits == 1


def test_question_meta_stems_exclude_overview_verbs():
    stems = question_content_stems("Кратко опишите сюжет рассказа про очистку воды озоном")
    joined = " ".join(stems)
    assert "озон" in joined or any("озон" in s for s in stems)
    assert "очист" in joined or any("очист" in s for s in stems)
    assert not any(s.startswith("сюжет") for s in stems)
    assert not any(s.startswith("опиши") for s in stems)


def test_paraphrase_fact_passes_selfcheck():
    q = "Когда Петров открыл очистку воды озоном?"
    cover = sources_cover_question(q, [DOC_WATER])
    assert cover["ok"], cover
    ans = "Способ озонной очистки воды открыл Иван Петров в 1924 году. [1]"
    sc = answer_supported(ans, [DOC_WATER])
    assert sc["ok"], sc


def test_overview_answer_passes_without_echoing_question_words():
    q = "Кратко опишите сюжет документа про маятниковые часы"
    # evidence must not demand «сюжет/опишите»
    ev = evidence_sufficient(q, [DOC_CLOCK], min_key_cover=0.5)
    assert ev["ok"], ev
    cover = sources_cover_question(q, [DOC_CLOCK], overview=True)
    assert cover["ok"], cover
    # Answer uses document facts, almost no question lemmas
    ans = (
        "Часы Гюйгенса с маятником измеряют время точно для своей эпохи; "
        "корпус из дуба, циферблат с гравировкой. [4]"
    )
    sc = answer_supported(ans, [DOC_CLOCK])
    assert sc["ok"], sc


def test_invented_number_rejected():
    ans = "Петров открыл очистку воды озоном в 1812 году. [1]"
    sc = answer_supported(ans, [DOC_WATER])
    assert sc["ok"] is False
    assert "ungrounded_entity" in (sc.get("reason") or "")


def test_half_grounded_invented_name_rejected():
    ans = (
        "В 1924 году Иван Петров открыл озонную очистку. "
        "Также он изобрёл телеграф вместе с Николой Теслой."
    )
    sc = answer_supported(ans, [DOC_WATER])
    assert sc["ok"] is False


def test_unanswerable_and_trap_evidence_still_block():
    q_ua = "Кто изобрёл телеграф в Антарктиде в 1492 году?"
    sources = [DOC_FOREST]
    ev = evidence_sufficient(q_ua, sources, min_key_cover=0.5)
    assert ev["ok"] is False
    cover = sources_cover_question(q_ua, sources)
    assert cover["ok"] is False

    q_trap = "Какова скорость света в вакууме?"
    ev2 = evidence_sufficient(q_trap, [DOC_BRIDGE], min_key_cover=0.5)
    assert ev2["ok"] is False
    cover2 = sources_cover_question(q_trap, [DOC_BRIDGE])
    assert cover2["ok"] is False


def test_citation_markers_do_not_break_support():
    ans = "Белка [1] запасает орехи [99] на зиму в хвойных лесах."
    # [99] invalid index ignored for stems; content still grounded
    sc = answer_supported(ans, [DOC_FOREST])
    assert sc["ok"], sc
    ans2 = "Белка запасает орехи на зиму."
    assert answer_supported(ans2, [DOC_FOREST])["ok"]


def test_already_refusal_not_treated_as_unsupported_cover_abort():
    """Honest refusal is ok for answer_supported; cover failure must not 'upgrade' it."""
    sc = answer_supported("недостаточно данных в найденных фрагментах", [DOC_WATER])
    assert sc["ok"] and sc["reason"] == "honest_refusal"
    sc2 = answer_supported("не найдено в документах", [DOC_BRIDGE])
    assert sc2["ok"] and sc2["reason"] == "honest_refusal"


def test_no_extra_llm_on_deterministic_verdict(monkeypatch):
    """Deterministic selfcheck must not call generate_rag."""
    calls = {"n": 0}

    def boom(*_a, **_k):
        calls["n"] += 1
        raise AssertionError("LLM must not be called")

    monkeypatch.setattr(
        "apps.api.services.llm_adapter.generate_rag",
        boom,
        raising=False,
    )
    cover = sources_cover_question("Когда открыли мост через Неву?", [DOC_BRIDGE])
    sc = answer_supported("Мостовой пролёт через реку Нева открыли в 1955 году.", [DOC_BRIDGE])
    assert cover["ok"] and sc["ok"], (cover, sc)
    assert calls["n"] == 0

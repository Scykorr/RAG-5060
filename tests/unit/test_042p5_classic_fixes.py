"""0.4.2-part5: general RU corpus fixes (cases, em-dash names, soft pin, labels)."""

from __future__ import annotations

from apps.api.services.graph_topic_labels import (
    dedupe_wordforms,
    default_label,
    is_prompt_echo_label,
    maybe_llm_label,
    wordform_stem_key,
)
from apps.api.services.retrieval import _boost_fused_by_filename
from apps.api.services.work_catalog import (
    WorkEntry,
    _parse_filename,
    authors_compatible,
    match_works_in_question,
)


def test_parse_filename_em_dash_en_dash_hyphen() -> None:
    a, t, stems = _parse_filename("Пушкин — Метель.md")
    assert a == "Пушкин"
    assert t == "Метель"
    assert "метель" in [s.lower() for s in stems]

    a2, t2, _ = _parse_filename("Чехов – Дама с собачкой.md")
    assert a2 == "Чехов"
    assert "Дама" in t2

    a3, t3, _ = _parse_filename("Гоголь - Шинель.md")
    assert a3 == "Гоголь"
    assert t3 == "Шинель"


def test_parse_filename_keeps_pack_double_underscore() -> None:
    a, t, stems = _parse_filename("testkit_topic__Some_Title.md")
    assert a is None
    assert "Some" in t or "Title" in t or stems


def test_oblique_quoted_title_matches_nominative() -> None:
    index = {
        "pushkin:metel": WorkEntry(
            work_key="pushkin:metel",
            title="Метель",
            author_key="Pushkin",
            filename_stems=["метель"],
            filenames=["Пушкин — Метель.md"],
            title_variants=["метель"],
        ),
        "tolstoy:metel": WorkEntry(
            work_key="tolstoy:metel",
            title="Метель",
            author_key="Tolstoy",
            filename_stems=["метель"],
            filenames=["Толстой — Метель.md"],
            title_variants=["метель"],
        ),
    }
    matches, _ = match_works_in_question(
        "Кем был Бурмин в пушкинской «Метели»?",
        index,
        quoted_title="Метели",
        author_key="Pushkin",
    )
    assert matches
    assert matches[0].author_key == "Pushkin"
    assert "Метель" in matches[0].title


def test_homonym_with_author_prefers_named_author() -> None:
    index = {
        "p:kavkaz": WorkEntry(
            work_key="p:kavkaz",
            title="Кавказский пленник",
            author_key="Pushkin",
            filename_stems=["кавказский", "пленник"],
            filenames=["Пушкин — Кавказский пленник.md"],
            title_variants=["кавказский пленник"],
        ),
        "t:kavkaz": WorkEntry(
            work_key="t:kavkaz",
            title="Кавказский пленник",
            author_key="Tolstoy",
            filename_stems=["кавказский", "пленник"],
            filenames=["Толстой — Кавказский пленник.md"],
            title_variants=["кавказский пленник"],
        ),
    }
    matches, _ = match_works_in_question(
        "Кто пришёл к пленному в поэме Пушкина «Кавказский пленник»?",
        index,
        quoted_title="Кавказский пленник",
        author_key="Pushkin",
    )
    assert matches
    assert all(m.author_key == "Pushkin" for m in matches)


def test_authors_compatible_ru_latin() -> None:
    assert authors_compatible("Пушкин", "Pushkin")
    assert authors_compatible("Чехов", "Chekhov")
    assert not authors_compatible("Пушкин", "Tolstoy")


def test_soft_work_pin_boosts_without_dropping_neighbors() -> None:
    import uuid

    a, b, c = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    fused = [(a, 1.0), (b, 0.9), (c, 0.8)]
    names = {
        a: "Other — Noise.md",
        b: "Автор — Целевое.md",
        c: "Ещё — Чужое.md",
    }
    out = _boost_fused_by_filename(
        "факт из целевое произведения",
        fused,
        names,
        work_stems=["целевое"],
        soft_work_boost=0.65,
    )
    ids = [cid for cid, _ in out]
    # Soft boost may reorder but must keep all three candidates.
    assert set(ids) == {a, b, c}
    assert ids[0] == b


def test_prompt_echo_label_rejected_and_bomb_dedupe() -> None:
    assert is_prompt_echo_label("Слова, которые не входят в")
    assert is_prompt_echo_label("Слова, не в топ-терминах: козак")
    assert is_prompt_echo_label("Термины: барон, браслет")
    assert is_prompt_echo_label("Конкретные термины: архиерей")
    assert is_prompt_echo_label("Требования: не использовать слова: княжна")
    assert is_prompt_echo_label("Найди в документах: 1) архиерей")
    assert is_prompt_echo_label("Следует учитывать, что: - доктор")
    assert not is_prompt_echo_label("Кавказ и война")
    assert not is_prompt_echo_label("алеко, гарем, хаджи")

    assert wordform_stem_key("бомбы") == wordform_stem_key("бомб")
    out = dedupe_wordforms(["бомбы", "бомб", "бомб", "бомб"])
    assert len(out) == 1

    label = default_label(["бомбы", "бомб", "бомб", "гайки"], n_terms=3)
    parts = [p.strip() for p in label.split(",")]
    assert len(parts) == 2  # bomb collapsed + гайки
    assert len({wordform_stem_key(p) for p in parts}) == 2


def test_maybe_llm_label_drops_echo() -> None:
    cache: dict[str, str] = {}
    out = maybe_llm_label(
        enabled=True,
        model="x",
        terms=["снег", "ямщик"],
        titles=["Метель"],
        lang="ru",
        cache_key="k1",
        cache=cache,
        generate=lambda _p, _m: "Слова, которые не входят в кластер",
    )
    assert out is None
    out2 = maybe_llm_label(
        enabled=True,
        model="x",
        terms=["снег", "ямщик", "лошадь"],
        titles=["Метель"],
        lang="ru",
        cache_key="k2",
        cache=cache,
        generate=lambda _p, _m: "Зимняя дорога и метель",
    )
    assert out2 is not None
    assert "слова" not in out2.lower()


def test_apply_recipe_preserves_chat_prompt_mode(monkeypatch) -> None:
    """Auto-improve must not force extractive and clobber operator mode."""
    from apps.api.services import quality_state as qstate

    store: dict[str, str] = {"chat_prompt_mode": "general", "retrieval_filename_prefix": ""}

    def _get(_db, key: str, default: str = "") -> str:
        return store.get(key, default)

    def _set(_db, key: str, value: str) -> None:
        store[key] = value

    class _DB:
        def commit(self) -> None:
            return None

    monkeypatch.setattr(qstate, "_get", _get)
    monkeypatch.setattr(qstate, "_set", _set)
    out = qstate.apply_recipe(_DB(), 1)
    assert store["chat_prompt_mode"] == "general"
    assert out["config"]["chat_prompt_mode"] == "general"
    assert store["retrieve_limit"] == "8"

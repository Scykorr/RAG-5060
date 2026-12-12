"""Unit tests for topic-label wordform deduplication (UI-06)."""

from __future__ import annotations

from apps.api.services.graph_topic_labels import (
    dedupe_wordforms,
    default_label,
    wordform_stem_key,
)


def test_wordform_stem_key_russian_inflections() -> None:
    assert wordform_stem_key("объект") == wordform_stem_key("объекты")
    assert wordform_stem_key("объект") == wordform_stem_key("объектов")
    assert wordform_stem_key("алюминий") == wordform_stem_key("алюминия")


def test_dedupe_wordforms_exact_and_inflected() -> None:
    assert dedupe_wordforms(["голова", "голова", "голова"]) == ["голова"]
    out = dedupe_wordforms(["объект", "объекты", "объектов", "сила"])
    assert out == ["объект", "сила"] or out == ["объекты", "сила"] or out[0].startswith("объект")
    assert len(out) == 2
    assert "сила" in out
    alum = dedupe_wordforms(["алюминия", "алюминий"])
    assert len(alum) == 1
    assert alum[0] in {"алюминий", "алюминия"}


def test_dedupe_wordforms_prefers_shortest() -> None:
    assert dedupe_wordforms(["объектов", "объект"]) == ["объект"]
    assert dedupe_wordforms(["objects", "object"]) == ["object"]


def test_default_label_uses_stem_dedupe() -> None:
    label = default_label(
        ["голова", "голова", "объект", "объекты", "объектов", "сила"],
        n_terms=3,
    )
    parts = [p.strip() for p in label.split(",")]
    assert len(parts) == 3
    assert parts[0] == "голова"
    assert parts[2] == "сила"
    assert len({wordform_stem_key(p) for p in parts}) == 3
    assert "голова, голова" not in label


def test_bomb_wordforms_collapse() -> None:
    assert wordform_stem_key("бомбы") == wordform_stem_key("бомб")
    assert dedupe_wordforms(["бомбы", "бомб", "бомб"]) == ["бомб"] or len(
        dedupe_wordforms(["бомбы", "бомб", "бомб"])
    ) == 1

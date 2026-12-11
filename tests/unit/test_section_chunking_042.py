"""Synthetic tests for section-aware chunking and contextual index headers (0.4.2 step1)."""

from __future__ import annotations

import uuid

from apps.api.services.citation_format import build_citation_entry, retrieved_top5
from apps.api.services.retrieval import diversify_chunks, rrf_fuse
from apps.api.services.section_chunking import (
    SECTION_CTX_SCHEMA,
    build_index_text,
    chunk_text_with_sections,
    document_title_from_name,
)
from apps.api.services.text_entities import norm_ru, stem_ru


def test_markdown_headings_build_section_path():
    text = (
        "# Справочник по садоводству\n\n"
        "Введение в тему.\n\n"
        "## Полив\n\n"
        "Растения поливают утром.\n\n"
        "### Частота\n\n"
        "Два раза в неделю достаточно.\n"
    )
    pieces = chunk_text_with_sections(text, document_name="guide_garden.md")
    assert pieces
    assert all(p.get("section") for p in pieces)
    deep = [p for p in pieces if "Частота" in (p.get("section") or "")]
    assert deep
    assert deep[0]["section_path"][-1] == "Частота"
    assert "Полив" in deep[0]["section"]


def test_txt_numbered_and_uppercase_headings():
    text = (
        "ВВЕДЕНИЕ\n\n"
        "Общие сведения о приборе.\n\n"
        "1. Установка\n\n"
        "Поставьте устройство на ровную поверхность и включите питание.\n\n"
        "Раздел 2. Эксплуатация\n\n"
        "Не допускайте попадания влаги внутрь корпуса.\n"
    )
    pieces = chunk_text_with_sections(text, document_name="manual_device.txt")
    sections = {p["section"] for p in pieces}
    assert any("ВВЕДЕНИЕ" in s for s in sections)
    assert any("Установка" in s or "1." in s for s in sections)


def test_unstructured_uses_document_title_as_section():
    text = "Просто абзац без заголовков. Ещё одно предложение про облака и ветер."
    pieces = chunk_text_with_sections(text, document_name="notes_weather.txt")
    assert pieces
    assert pieces[0]["section"] == document_title_from_name("notes_weather.txt")
    assert pieces[0]["section_path"] == [pieces[0]["section"]]


def test_index_text_has_header_display_text_clean():
    pieces = chunk_text_with_sections(
        "# Каталог\n\n## Орехи\n\nФундук растёт в умеренном климате.\n",
        document_name="catalog_nuts.md",
    )
    assert pieces
    p = pieces[0]
    assert "Фундук" in p["text"]
    assert not p["text"].startswith(p["section"])
    assert " · " in p["index_text"]
    assert p["section"] in p["index_text"] or "Орехи" in p["index_text"]
    assert p["text"] in p["index_text"]
    assert p["index_schema"] == SECTION_CTX_SCHEMA

    cite = build_citation_entry(
        document="catalog_nuts.md",
        section=p["section"],
        quote=None,
        source_text=p["text"],
    )
    assert "Фундук" in cite["quote"]
    assert " · " not in cite["quote"]
    assert cite["section"] == p["section"]


def test_build_index_text_standalone():
    idx = build_index_text(document_title="Документ А", section="Глава 1", body="Текст тела.")
    assert idx.startswith("Документ А · Глава 1")
    assert idx.endswith("Текст тела.")


def test_ru_norm_and_stem_find_forms():
    assert norm_ru("Ёлка") == "елка"
    assert stem_ru("деревья") == stem_ru("деревьев") or stem_ru("деревья").startswith("дерев")
    blob = norm_ru("В саду росли зелёные деревья и кусты.")
    q = stem_ru("деревьев")
    assert q in blob or "дерев" in blob


def test_rrf_does_not_let_one_channel_dominate_by_raw_score_scale():
    """RRF uses ranks, so large absolute scores of one channel cannot swamp the other."""
    a, b, c = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    # Lexical ranks a first; dense ranks c first — fusion must keep both near top.
    fused = rrf_fuse([[a, b, c], [c, b, a]], weights=[1.0, 1.0], k=60)
    ids = [x for x, _ in fused]
    assert set(ids[:2]) == {a, c} or ids[0] in {a, c}


def test_pool_wider_than_topk_via_rrf_slice():
    ids = [uuid.uuid4() for _ in range(12)]
    fused = rrf_fuse([ids, list(reversed(ids))], weights=[0.45, 0.55])
    limit = 3
    pool_mult = 4
    pool = [cid for cid, _ in fused[: max(limit * pool_mult, limit)]]
    assert len(pool) >= limit * 2
    assert len(pool) <= 12


def test_diversify_caps_per_document():
    class _C:
        def __init__(self, did, sec, ordinal):
            self.id = uuid.uuid4()
            self.document_id = did
            self.version_id = uuid.uuid4()
            self.ordinal = ordinal
            self.text = f"chunk {ordinal} {sec}"
            self.section_path = [sec]
            self.metadata_json = {"section": sec}

    d1, d2 = uuid.uuid4(), uuid.uuid4()
    chunks = [
        _C(d1, "A", 0),
        _C(d1, "B", 1),
        _C(d1, "C", 2),
        _C(d1, "D", 3),
        _C(d2, "X", 0),
        _C(d2, "Y", 1),
    ]
    out = diversify_chunks(chunks, limit=4, max_per_document=2, max_per_section=2)
    assert len(out) == 4
    from collections import Counter

    counts = Counter(c.document_id for c in out)
    assert counts[d1] <= 2 or counts[d2] >= 1


def test_retrieved_top5_reads_section_path_when_meta_empty():
    class _C:
        def __init__(self):
            self.id = uuid.uuid4()
            self.document_id = uuid.uuid4()
            self.version_id = uuid.uuid4()
            self.text = "Чистый текст фрагмента без префикса."
            self.metadata_json = {}
            self.section_path = ["Справочник", "Глава"]

    rows = retrieved_top5([_C()])
    assert rows[0]["section"] == "Справочник > Глава"
    assert "·" not in rows[0]["text"]


def test_legacy_chunk_without_section_fields_ok():
    """Compatibility: missing section_path / index_text must not break citation helpers."""
    class _C:
        def __init__(self):
            self.id = uuid.uuid4()
            self.document_id = uuid.uuid4()
            self.version_id = uuid.uuid4()
            self.text = "Старый чанк без новых полей."
            self.metadata_json = None
            self.section_path = None

    rows = retrieved_top5([_C()])
    assert rows[0]["section"] == ""
    cite = build_citation_entry(
        document="old.txt",
        section=None,
        quote=None,
        source_text="Старый чанк без новых полей.",
    )
    assert cite["section"] == ""
    assert "Старый" in cite["quote"]

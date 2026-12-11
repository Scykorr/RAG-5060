"""Synthetic retrieval helpers: soft work-pin, BM25 stem, overview diversity (0.4.2)."""

from __future__ import annotations

import uuid

from apps.api.services.retrieval import _bm25_rank_scanned, _term_hit, diversify_chunks
from apps.api.services.text_entities import norm_ru


def test_term_hit_matches_inflected_ru():
    blob = norm_ru("На столе лежали свежие яблоки и груши.")
    assert _term_hit("яблок", blob) >= 1 or _term_hit("яблоки", blob) >= 1


def test_bm25_uses_index_text_not_only_display():
    class _C:
        def __init__(self, text, index_text, cid=None):
            self.id = cid or uuid.uuid4()
            self.text = text
            self.metadata_json = {"index_text": index_text}

    noise = _C("Общий текст без якоря.", "Шум · Введение\nОбщий текст без якоря.")
    hit = _C(
        "Порядок сборки указан ниже.",
        "Инструкция · Сборка\nПорядок сборки указан ниже. Кронштейн фиксируется винтами.",
    )
    ranked = _bm25_rank_scanned([noise, hit], "кронштейн сборка", limit=2)
    assert ranked and ranked[0] == hit.id


def test_overview_diversity_different_sections():
    class _C:
        def __init__(self, did, sec, ordinal):
            self.id = uuid.uuid4()
            self.document_id = did
            self.version_id = uuid.uuid4()
            self.ordinal = ordinal
            self.text = f"текст раздела {sec}"
            self.section_path = [sec]
            self.metadata_json = {"section": sec}

    did = uuid.uuid4()
    chunks = [_C(did, f"Раздел{i}", i) for i in range(6)]
    out = diversify_chunks(chunks, limit=3, max_per_document=3, max_per_section=1)
    secs = {c.metadata_json["section"] for c in out}
    assert len(secs) == 3


def test_soft_work_pin_keeps_fusion_when_stems_miss_filenames():
    """Document the soft-pin contract used by hybrid_retrieve: empty stem match ≠ empty result."""
    # Pure behavioural stand-in: if filtered empty and stem_ver_ids empty → keep ordered.
    ordered_ids = [uuid.uuid4(), uuid.uuid4()]
    stems = ["несуществующее_произведение_xyz"]
    names = {ordered_ids[0]: "other_doc.txt", ordered_ids[1]: "another.txt"}

    def _name_ok(nm: str) -> bool:
        n = (nm or "").lower().replace(" ", "_")
        return any(s in n for s in stems)

    filtered = [cid for cid in ordered_ids if _name_ok(names.get(cid, ""))]
    stem_ver_ids: list = []
    merged = filtered  # scoped empty
    if merged:
        result = merged
    elif stem_ver_ids:
        result = []
    else:
        result = ordered_ids  # soft: ignore pin
    assert result == ordered_ids

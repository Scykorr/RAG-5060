"""0.4.2-part4: sibling version / law / multipart disambiguation (synthetic)."""

from __future__ import annotations

import uuid
from types import SimpleNamespace

from apps.api.services.retrieval import (
    extract_query_specifiers,
    heuristic_rerank,
    specifier_score_delta,
)


def _chunk(text: str, vid: uuid.UUID | None = None):
    return SimpleNamespace(
        id=uuid.uuid4(),
        version_id=vid or uuid.uuid4(),
        document_id=uuid.uuid4(),
        text=text,
        ordinal=0,
        section_path=[],
        metadata_json={},
    )


def test_extract_model_and_law_specifiers():
    s = extract_query_specifiers("Какой чип в Device 7 и что говорит ФЗ № 115?")
    assert ("device", "7") in [(a, b) for a, b in s["model_pairs"]]
    assert "115" in s["law_nums"]


def test_sibling_device_version_prefers_exact_model():
    v7, v8 = uuid.uuid4(), uuid.uuid4()
    chunks = [
        _chunk("Device 8 получил новый процессор Orion.", v8),
        _chunk("В Device 7 используется процессор Helios.", v7),
    ]
    names = {
        v7: "pack_tech__Device 7.md",
        v8: "pack_tech__Device 8.md",
    }
    out = heuristic_rerank("Какой процессор используется в Device 7?", chunks, filenames=names)
    assert out[0].version_id == v7
    assert specifier_score_delta("Device 7 specs", "pack_tech__Device 7.md") > 0
    assert specifier_score_delta("Device 7 specs", "pack_tech__Device 8.md") < 0


def test_sibling_law_number_prefers_exact_code():
    v115, v152 = uuid.uuid4(), uuid.uuid4()
    chunks = [
        _chunk("Статья о персональных данных в редакции ФЗ-152.", v152),
        _chunk("О противодействии легализации доходов — ФЗ № 115.", v115),
    ]
    names = {
        v115: "pack_law__ФЗ № 115 «О противодействии…».txt",
        v152: "pack_law__ФЗ № 152 «О персональных данных».txt",
    }
    out = heuristic_rerank(
        "Какие ограничения вводит ФЗ № 115 для участников?",
        chunks,
        filenames=names,
    )
    assert out[0].version_id == v115


def test_multipart_prefers_content_when_part_not_in_question():
    v1, v2 = uuid.uuid4(), uuid.uuid4()
    chunks = [
        _chunk("Во второй части герой уезжает в столицу без объяснений.", v2),
        _chunk(
            "Гаврила Гаврилович благословил дочь Марью на брак с соседом.",
            v1,
        ),
    ]
    names = {
        v1: "pack_lit__Повесть «Метель», часть 1.txt",
        v2: "pack_lit__Повесть «Метель», часть 2.txt",
    }
    out = heuristic_rerank(
        "Как звали дочь Гаврилы Гавриловича, героиню повести «Метель»?",
        chunks,
        filenames=names,
    )
    assert out[0].version_id == v1

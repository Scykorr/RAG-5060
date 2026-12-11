"""Synthetic tests: inbox filter, citation section/page (0.4.2 step3)."""

from __future__ import annotations

import uuid
from pathlib import Path

from apps.api.services.citation_format import (
    build_citation_entry,
    normalize_page,
    retrieved_top5,
    section_from_chunk,
)
from apps.api.services.inbox_filter import inbox_path_allowed, is_inbox_noise_name


def test_normalize_page_variants():
    assert normalize_page(3) == 3
    assert normalize_page("12") == 12
    assert normalize_page("7abc") == 7
    assert normalize_page(None) is None
    assert normalize_page("") is None
    assert normalize_page("нет") is None
    assert normalize_page(0) is None
    assert normalize_page(True) is None


def test_section_from_chunk_and_cite_paths():
    class _C:
        def __init__(self):
            self.id = uuid.uuid4()
            self.document_id = uuid.uuid4()
            self.version_id = uuid.uuid4()
            self.text = "Текст раздела про насосы."
            self.page_start = "4"
            self.metadata_json = {"section": "Глава > Насосы"}
            self.section_path = ["Глава", "Насосы"]

    ch = _C()
    assert section_from_chunk(ch) == "Глава > Насосы"
    cite = build_citation_entry(
        document="manual.md",
        section=section_from_chunk(ch),
        quote=None,
        source_text=ch.text,
        page=ch.page_start,
    )
    assert cite["section"] == "Глава > Насосы"
    assert cite["page"] == 4
    rows = retrieved_top5([ch])
    assert rows[0]["section"] == "Глава > Насосы"
    assert rows[0]["page"] == 4

    class _Legacy:
        def __init__(self):
            self.id = uuid.uuid4()
            self.document_id = uuid.uuid4()
            self.version_id = uuid.uuid4()
            self.text = "Старый чанк."
            self.page_start = None
            self.metadata_json = None
            self.section_path = None

    assert section_from_chunk(_Legacy()) == ""
    cite2 = build_citation_entry(
        document="old.txt",
        section="",
        quote=None,
        source_text="Старый чанк.",
        page="мусор",
    )
    assert cite2["section"] == ""
    assert cite2["page"] is None


def test_inbox_filter_tree(tmp_path: Path):
    root = tmp_path / "inbox"
    (root / "ok").mkdir(parents=True)
    (root / "_hold_test").mkdir()
    (root / ".tmp").mkdir()
    (root / "sub" / "_x").mkdir(parents=True)
    (root / "ok" / "doc.md").write_text("a", encoding="utf-8")
    (root / "_hold_test" / "secret.md").write_text("b", encoding="utf-8")
    (root / ".tmp" / "hidden.md").write_text("c", encoding="utf-8")
    (root / "sub" / "_x" / "nested.md").write_text("d", encoding="utf-8")
    (root / "ok" / "~$doc.md").write_text("e", encoding="utf-8")
    (root / "ok" / "file.tmp").write_text("f", encoding="utf-8")
    (root / "plain.txt").write_text("g", encoding="utf-8")

    allowed = []
    for p in root.rglob("*"):
        if p.is_file() and inbox_path_allowed(p, root=root):
            allowed.append(p.relative_to(root).as_posix())
    assert "ok/doc.md" in allowed
    assert "plain.txt" in allowed
    assert " _hold_test/secret.md".strip() not in allowed
    assert all("_hold" not in a and not a.startswith(".") for a in allowed)
    assert not any("~$" in a or a.endswith(".tmp") for a in allowed)
    assert is_inbox_noise_name("_hold_classic_ru")
    assert is_inbox_noise_name(".gitkeep")

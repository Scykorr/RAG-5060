"""Synthetic tests: eval document-name normalization for citation/source hit."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "eval" / "rag-ru-testkit"))

from eval_rag import citation_hit, doc_names_match, norm_doc_key, source_hit_at5  # noqa: E402


def test_norm_doc_key_unifies_prefix_underscore_and_ui_label():
    fname = "normative_Википедия — Уран (планета).md"
    ui = "normative Википедия — Уран (планета) — normative"
    assert norm_doc_key(fname) == norm_doc_key(ui)
    assert doc_names_match(fname, ui)


def test_citation_hit_matches_ui_label_to_prefixed_filename():
    q = {
        "source_files": ["normative_Википедия — Уран (элемент).md"],
    }
    citations = [
        {
            "document": "normative Википедия — Уран (элемент) — normative",
            "section": "Уран (элемент) > История",
            "label": "1",
        }
    ]
    assert citation_hit(q, citations) == 1


def test_citation_hit_rejects_unrelated_doc():
    q = {"source_files": ["normative_Википедия — Уран (планета).md"]}
    citations = [{"document": "normative Википедия — Нептун (планета) — normative"}]
    assert citation_hit(q, citations) == 0


def test_source_hit_still_matches_filename_style_retrieved():
    q = {"source_files": ["normative_Закон — О персональных данных (152-ФЗ).md"]}
    retrieved = [{"document": "normative_Закон — О персональных данных (152-ФЗ).md"}]
    sh = source_hit_at5(q, retrieved)
    assert sh["any"] == 1

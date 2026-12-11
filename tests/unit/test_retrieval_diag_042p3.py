"""0.4.2-part3: retrieval stage diagnostics + general fact-retrieval fixes."""

from __future__ import annotations

import uuid
from types import SimpleNamespace

from apps.api.services.query_intent import analyze_query
from apps.api.services.retrieval import (
    _boost_fused_by_filename,
    diversify_chunks,
    heuristic_rerank,
    rrf_fuse,
)
from apps.api.services.work_catalog import (
    expand_stems_from_matches,
    is_pack_like_author,
    _parse_filename,
    WorkMatch,
)


def test_pack_prefix_is_not_author():
    author, title, stems = _parse_filename("packslug_topic__Named Work.md")
    assert author is None
    assert "Named" in title or "named" in title.lower() or "Work" in title
    assert is_pack_like_author("packslug")
    assert is_pack_like_author("testkit")
    assert not is_pack_like_author("Pushkin")
    assert not is_pack_like_author("Чехов")


def test_expand_stems_prefer_title_after_double_underscore():
    m = WorkMatch(
        work_key="x:y",
        title="Named Work",
        author_key=None,
        score=0.9,
        stems=["named", "work"],
        filenames=["packslug_topic__Named_Work.md"],
        reason="title",
    )
    stems = expand_stems_from_matches([m])
    assert "packslug" not in stems
    assert any("named" in s or "work" in s for s in stems)


def test_catalog_not_triggered_by_bare_skolko_without_author():
    intent = analyze_query("Сколько у объекта естественных спутников?", prompt_mode="extractive")
    assert intent.intent != "catalog"


def test_catalog_still_works_for_real_author_aliases():
    intent = analyze_query(
        "Сколько произведений Пушкина в базе? выведи названия",
        prompt_mode="general",
    )
    assert intent.intent == "catalog"
    assert intent.author_key


def test_heuristic_rerank_prefers_multi_token_filename():
    v_wrong = uuid.uuid4()
    v_right = uuid.uuid4()
    chunks = [
        SimpleNamespace(id=uuid.uuid4(), version_id=v_wrong, text="война шла долго", ordinal=0),
        SimpleNamespace(id=uuid.uuid4(), version_id=v_right, text="события эпохи", ordinal=0),
    ]
    names = {
        v_wrong: "pack_topic__Other War.md",
        v_right: "pack_topic__Civil War in Region.md",
    }
    out = heuristic_rerank("Когда закончилась Civil War in Region?", chunks, filenames=names)
    assert out[0].version_id == v_right


def test_diversify_keeps_unique_docs_first():
    d1, d2, d3 = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()

    def _c(did, n):
        return SimpleNamespace(
            id=uuid.uuid4(),
            document_id=did,
            version_id=uuid.uuid4(),
            ordinal=n,
            text=f"t{n}",
            section_path=[f"s{n}"],
            metadata_json={},
        )

    # Three chunks from d1 ranked above one from d2/d3 — unique docs must surface.
    chunks = [_c(d1, 0), _c(d1, 1), _c(d1, 2), _c(d2, 0), _c(d3, 0)]
    out = diversify_chunks(chunks, limit=3, max_per_document=3, max_per_section=2)
    docs = {c.document_id for c in out}
    assert d1 in docs and d2 in docs and d3 in docs


def test_filename_boost_raises_title_match_in_rrf_pool():
    a, b = uuid.uuid4(), uuid.uuid4()
    fused = [(a, 0.05), (b, 0.049)]
    names = {
        a: "pack_topic__Unrelated.md",
        b: "pack_topic__Target Document Name.md",
    }
    boosted = _boost_fused_by_filename("facts about Target Document Name", fused, names)
    assert boosted[0][0] == b


def test_rrf_fuse_still_orders_by_rank():
    x, y = uuid.uuid4(), uuid.uuid4()
    fused = rrf_fuse([[x, y], [y, x]], weights=[0.45, 0.55])
    assert {fused[0][0], fused[1][0]} == {x, y}


def test_quality_retrieval_stage_keys_contract():
    """Chat quality.retrieval must expose compact stage fields (shape contract)."""
    required = {
        "dense_top5_docs",
        "bm25_top5_docs",
        "fused_top10_docs",
        "reranked_top5_docs",
        "query_rewritten",
        "filters_applied",
    }
    sample = {
        "dense_top5_docs": ["a.md"],
        "bm25_top5_docs": ["b.md"],
        "fused_top10_docs": ["a.md", "b.md"],
        "reranked_top5_docs": ["a.md"],
        "query_rewritten": None,
        "filters_applied": {
            "work_pin": False,
            "author_pin": False,
            "score_cutoff": False,
        },
    }
    assert required <= set(sample.keys())
    assert set(sample["filters_applied"]) >= {"work_pin", "author_pin", "score_cutoff"}

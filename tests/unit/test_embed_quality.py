from apps.api.services.embed_quality import semantic_pair_check, validate_embedding_batch
from apps.api.services.text_normalize import normalize_document_text


def test_reject_zero_vectors():
    r = validate_embedding_batch(["a", "b"], [[0.0, 0.0], [0.0, 0.0]])
    assert r["ok"] is False
    assert any("near-zero" in e for e in r["errors"])


def test_reject_duplicate_vectors_for_distinct_texts():
    v = [0.1, 0.2, 0.3]
    r = validate_embedding_batch(["one", "two"], [v, list(v)])
    assert r["ok"] is False
    assert any("duplicate" in e for e in r["errors"])


def test_accept_distinct_nonzero():
    r = validate_embedding_batch(["one", "two"], [[0.1, 0.0], [0.0, 0.2]], expected_dim=2)
    assert r["ok"] is True


def test_semantic_pair_order():
    # close: almost same; far: orthogonal-ish
    r = semantic_pair_check([[1.0, 0.0], [0.99, 0.01], [0.0, 1.0]])
    assert r["ok"] is True


def test_normalize_strips_markup_and_prereform():
    text, meta = normalize_document_text("__NOEDITSECTION__ Сказка о царѣ\nѣхалъ")
    assert "__NOEDITSECTION__" not in text
    assert "ѣ" not in text
    assert meta["markup_hits"] >= 1
    assert meta["prereform_hits"] >= 1
    assert meta["normalizer_version"]
    assert 0 <= meta["text_quality"] <= 1

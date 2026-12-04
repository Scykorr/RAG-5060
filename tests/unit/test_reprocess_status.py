from apps.api.services.embed_quality import validate_embedding_batch


def test_reject_zero_vectors():
    gate = validate_embedding_batch(["a", "b"], [[0.0, 0.0], [0.1, 0.2]], expected_dim=2)
    assert gate["ok"] is False
    assert any("near-zero" in e or "empty" in e for e in gate["errors"])


def test_accept_nonzero():
    gate = validate_embedding_batch(["a"], [[0.2, -0.3, 0.5]], expected_dim=3)
    assert gate["ok"] is True

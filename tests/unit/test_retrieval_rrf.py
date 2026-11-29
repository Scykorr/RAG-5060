import uuid

from apps.api.services.retrieval import heuristic_rerank, rrf_fuse


def test_rrf_prefers_items_high_in_both_lists():
    a, b, c = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    fused = rrf_fuse([[a, b, c], [a, c, b]], weights=[1.0, 1.0])
    assert fused[0][0] == a


def test_rrf_zero_vector_weight_ignores_dense_list():
    a, b = uuid.uuid4(), uuid.uuid4()
    fused = rrf_fuse([[a, b], [b, a]], weights=[1.0, 0.0])
    assert [x for x, _ in fused] == [a, b]


def test_heuristic_rerank_boosts_filename_terms():
    class _C:
        def __init__(self, text, ordinal, version_id):
            self.text = text
            self.ordinal = ordinal
            self.version_id = version_id

    v1, v2 = uuid.uuid4(), uuid.uuid4()
    chunks = [
        _C("общий текст без имени", 0, v1),
        _C("Печорин смотрит на море", 1, v2),
    ]
    out = heuristic_rerank("Кто такой Печорин?", chunks, filenames={v2: "classic_Lermontov_Geroy_nashego_vremeni.txt"})
    assert "Печорин" in out[0].text

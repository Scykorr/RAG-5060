"""0.4.2-part12: general fixes from laptop diagnosis (no question-specific rules)."""

from apps.api.services.agentic_retrieve import retry_pins_after_fallback
from apps.api.services.answer_guard import honest_extractive
from apps.api.services.llm_adapter import ROLE_ECHO_STOP_SEQUENCES, merge_generation_stops
from apps.api.services.retrieval import dense_scores_degenerate, rrf_fuse


class _Chunk:
    def __init__(self, text: str):
        self.text = text


def test_honest_extractive_cites_packed_fragment_not_hardcoded_one():
    chunks = [
        _Chunk("Первый фрагмент говорит о соседней модели и другом процессоре Alpha One."),
        _Chunk("Второй фрагмент: устройство использует процессор Beta Two и систему версии 10."),
    ]
    sources = [
        "[1] Сосед\nПервый фрагмент говорит о соседней модели и другом процессоре Alpha One.",
        "[2] Целевое\nВторой фрагмент: устройство использует процессор Beta Two и систему версии 10.",
    ]
    out = honest_extractive(
        sources,
        chunks=chunks,
        question="Какой процессор Beta Two используется в устройстве?",
    )
    assert "фрагмент источника" in out.lower()
    assert "Beta Two" in out
    assert out.rstrip().endswith("[2]")
    assert not out.rstrip().endswith("[1]")


def test_honest_extractive_omits_citation_when_fragment_is_ambiguous():
    shared = "Общий процессор Gamma Three указан в обоих фрагментах одинаковой фразой."
    chunks = [_Chunk(shared), _Chunk(shared)]
    sources = [f"[1] А\n{shared}", f"[2] Б\n{shared}"]
    out = honest_extractive(
        sources,
        chunks=chunks,
        question="Какой процессор Gamma Three указан?",
    )
    assert "фрагмент источника" in out.lower()
    assert "Gamma Three" in out
    assert "[1]" not in out
    assert "[2]" not in out


def test_retry_pins_do_not_restore_dropped_first_round_pins():
    kept = retry_pins_after_fallback(
        dropped_name=False,
        dropped_work=False,
        dropped_title=False,
        name_contains="автор",
        title_contains="Произведение",
    )
    assert kept["name_pin"] == "автор"
    assert kept["title_pin"] == "Произведение"
    assert kept["use_work_pin"] is True

    dropped = retry_pins_after_fallback(
        dropped_name=True,
        dropped_work=True,
        dropped_title=True,
        name_contains="автор",
        title_contains="Произведение",
    )
    assert dropped["name_pin"] is None
    assert dropped["title_pin"] is None
    assert dropped["use_work_pin"] is False


def test_dense_nonpositive_scores_are_degenerate():
    assert dense_scores_degenerate([0.0, 0.0, -0.1]) is True
    assert dense_scores_degenerate([0.0, 0.42]) is False
    assert dense_scores_degenerate([]) is False
    assert dense_scores_degenerate(None) is False


def test_rrf_lexical_only_when_dense_weight_zero():
    import uuid

    lex_a, lex_b = uuid.uuid4(), uuid.uuid4()
    dense_other = uuid.uuid4()
    fused = rrf_fuse([[lex_a, lex_b], [dense_other]], weights=[1.0, 0.0])
    assert [cid for cid, _ in fused] == [lex_a, lex_b]


def test_merge_generation_stops_keeps_role_echo_markers():
    merged = merge_generation_stops(["</s>", "<|im_end|>", "\n\nВопрос:"])
    for marker in ROLE_ECHO_STOP_SEQUENCES:
        assert marker in merged
    assert merged.index("\nuser:") < merged.index("</s>")
    assert len(merged) <= 16
    assert len(merged) == len(set(merged))

from apps.api.services.graph_guard import GRAPH_GUARD_TOLERANCE, decide_graph_use, question_type_from_intent


def test_tolerance_declared():
    assert GRAPH_GUARD_TOLERANCE == -0.02


def test_fact_disabled_by_default():
    d = decide_graph_use(intent_mode="extractive", question="Где родился Пушкин?", related_count=3)
    assert d["graph_guard"] == "disabled_for_type"
    assert d["graph_used"] is False
    assert d["fallback"] is True


def test_overview_enabled_when_related():
    d = decide_graph_use(intent_mode="author_overview", question="творчество", related_count=2)
    assert d["graph_used"] is True
    assert d["graph_guard"] == "enabled"


def test_empty_and_weak():
    d = decide_graph_use(intent_mode="summarize", question="обзор", related_count=0)
    assert d["graph_guard"] == "empty_graph"
    d2 = decide_graph_use(intent_mode="summarize", question="обзор", related_count=2, weak_edge=True)
    assert d2["graph_guard"] == "weak_graph"


def test_question_type_link():
    assert question_type_from_intent("general", "Сравни Онегина и Печорина") == "link"

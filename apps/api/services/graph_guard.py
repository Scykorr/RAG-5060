"""Graph-assist guard by question type (dev thresholds → AppSetting).

Default tolerance declared BEFORE measuring: Δ(with−without) CI lower bound ≥ -0.02
to keep graph on for a type; otherwise disabled_for_type.
"""

from __future__ import annotations

from typing import Any

# Declared before step-2 measurements (Q-03).
GRAPH_GUARD_TOLERANCE = -0.02

# Default policy until measured & written to AppSetting JSON.
# fact: off by default (past A/B showed slight regression); overview/link: on.
DEFAULT_TYPE_POLICY: dict[str, bool] = {
    "fact": False,
    "overview": True,
    "link": True,
    "dialog": False,
    "general": False,
}


def question_type_from_intent(intent_mode: str | None, question: str = "") -> str:
    mode = (intent_mode or "").strip().lower()
    q = (question or "").lower()
    if mode in {"author_overview", "summarize", "catalog"}:
        return "overview"
    if mode in {"cloze"}:
        return "fact"
    if any(x in q for x in ("связ", "отнош", "сравни", "versus", " vs ", "между")):
        return "link"
    if any(x in q for x in ("ты сказал", "а он", "уточни", "продолж", "а что насчёт")):
        return "dialog"
    if mode in {"extractive", "general"} or not mode:
        return "fact"
    return "general"


def load_type_policy(raw: str | None) -> dict[str, bool]:
    import json

    policy = dict(DEFAULT_TYPE_POLICY)
    if not raw:
        return policy
    try:
        obj = json.loads(raw)
        if isinstance(obj, dict):
            for k, v in obj.items():
                policy[str(k)] = bool(v)
    except Exception:  # noqa: BLE001
        pass
    return policy


def decide_graph_use(
    *,
    intent_mode: str | None,
    question: str,
    type_policy: dict[str, bool] | None = None,
    graph_assist_enabled: bool = True,
    related_count: int = 0,
    weak_edge: bool = False,
) -> dict[str, Any]:
    """Return graph_used / graph_guard / fallback meta (no side effects)."""

    qtype = question_type_from_intent(intent_mode, question)
    policy = type_policy or dict(DEFAULT_TYPE_POLICY)
    if not graph_assist_enabled:
        return {
            "question_type": qtype,
            "graph_used": False,
            "graph_guard": "disabled_global",
            "fallback": True,
            "reason": "graph_assist_enabled=false",
            "tolerance": GRAPH_GUARD_TOLERANCE,
        }
    if not policy.get(qtype, False):
        return {
            "question_type": qtype,
            "graph_used": False,
            "graph_guard": "disabled_for_type",
            "fallback": True,
            "reason": f"type={qtype} disabled by guard policy",
            "tolerance": GRAPH_GUARD_TOLERANCE,
        }
    if related_count <= 0:
        return {
            "question_type": qtype,
            "graph_used": False,
            "graph_guard": "empty_graph",
            "fallback": True,
            "reason": "no related documents",
            "tolerance": GRAPH_GUARD_TOLERANCE,
        }
    if weak_edge:
        return {
            "question_type": qtype,
            "graph_used": False,
            "graph_guard": "weak_graph",
            "fallback": True,
            "reason": "weak graph edges",
            "tolerance": GRAPH_GUARD_TOLERANCE,
        }
    return {
        "question_type": qtype,
        "graph_used": True,
        "graph_guard": "enabled",
        "fallback": False,
        "reason": None,
        "tolerance": GRAPH_GUARD_TOLERANCE,
    }

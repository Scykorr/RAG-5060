"""Controlled two-speed retrieval loop helpers (0.4.2-part10)."""

from __future__ import annotations

from typing import Any

# First-pass refuse families that may spend exactly one extra search round.
RETRY_TRIGGERS = frozenset(
    {
        "evidence_gate",
        "not_found_unspecified",
        "no_grounded_sentences",
        "measure_subject_mismatch",
    }
)

SUCCESS_PATHS = frozenset(
    {
        "llm",
        "llm_strict_retry",
        "honest_extractive",
        "catalog",
        "llm_unavailable",
    }
)

MAX_RETRIEVAL_ROUNDS = 2  # 1 first pass + at most 1 agentic retry


def agentic_trigger_reason(
    *,
    generation_path: str | None,
    refuse_reason: str | None,
    answer: str | None,
) -> str | None:
    """Return retry trigger family, or None when the short path must be kept."""

    path = (generation_path or "").strip()
    if path in SUCCESS_PATHS:
        return None
    low = (answer or "").lower()
    refused = path == "not_found" or any(
        x in low for x in ("не найдено в документах", "не найдено")
    )
    if not refused:
        return None
    rr = str(refuse_reason or "").strip()
    key = rr.split(":")[0] if rr else ""
    if key in RETRY_TRIGGERS:
        return key
    if key.startswith("no_grounded"):
        return "no_grounded_sentences"
    if path == "not_found" and (not key or key in {"model_not_found", "empty_not_found"}):
        return "not_found_unspecified"
    if refused and not key:
        return "not_found_unspecified"
    return None


def should_run_agentic_round(
    *,
    generation_path: str | None,
    refuse_reason: str | None,
    answer: str | None,
    retrieval_rounds: int = 1,
) -> tuple[bool, str | None]:
    """Hard-capped: only when trigger matches and rounds still < MAX_RETRIEVAL_ROUNDS."""

    if int(retrieval_rounds or 1) >= MAX_RETRIEVAL_ROUNDS:
        return False, None
    trigger = agentic_trigger_reason(
        generation_path=generation_path,
        refuse_reason=refuse_reason,
        answer=answer,
    )
    return (trigger is not None), trigger


def retry_pins_after_fallback(
    *,
    dropped_name: bool,
    dropped_work: bool,
    dropped_title: bool,
    name_contains: str | None,
    title_contains: str | None,
) -> dict[str, object]:
    """Round-2 pins: do not restore a pin that already produced an empty first pass."""

    return {
        "name_pin": None if dropped_name else name_contains,
        "title_pin": None if dropped_title else title_contains,
        "use_work_pin": not dropped_work,
    }


def agentic_telemetry(
    *,
    original_query: str,
    rewritten_query: str | None,
    trigger: str | None,
    rounds: int,
) -> dict[str, Any]:
    return {
        "retrieval_rounds": max(1, min(int(rounds or 1), MAX_RETRIEVAL_ROUNDS)),
        "original_query": (original_query or "").strip(),
        "rewritten_query": rewritten_query,
        "retry_trigger_reason": trigger,
    }

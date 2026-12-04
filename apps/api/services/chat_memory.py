"""F3: compress older chat turns into a short summary; keep recent messages full."""

from __future__ import annotations

from typing import Any


def compress_history(
    messages: list[dict[str, Any]],
    *,
    keep_recent: int = 6,
    max_summary_chars: int = 1200,
) -> list[dict[str, Any]]:
    """
    If history is long, replace the older prefix with one system/summary message.
    No new deps / no DB migration — operates on in-memory message dicts.
    """
    if not messages or len(messages) <= keep_recent + 1:
        return list(messages)
    older = messages[: -keep_recent]
    recent = messages[-keep_recent:]
    bits: list[str] = []
    for m in older:
        role = (m.get("role") or "user").strip()
        content = (m.get("content") or m.get("text") or "").strip()
        if not content:
            continue
        bits.append(f"{role}: {content[:240]}")
        if sum(len(b) for b in bits) > max_summary_chars:
            break
    summary = "Краткое содержание более раннего диалога:\n" + "\n".join(bits)
    if len(summary) > max_summary_chars:
        summary = summary[: max_summary_chars - 1] + "…"
    return [{"role": "system", "content": summary}, *recent]

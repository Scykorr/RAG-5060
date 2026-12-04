"""Q9: post-generation support check → optional second retrieval round."""

from __future__ import annotations

import re
from typing import Any


_STOP = {
    "этого",
    "который",
    "которая",
    "только",
    "также",
    "после",
    "какой",
    "какая",
    "какие",
    "этим",
    "этих",
    "документам",
    "документах",
    "расскажи",
    "кратко",
}


def _toks(text: str) -> list[str]:
    return [
        t
        for t in re.findall(r"[а-яa-zё]{4,}", (text or "").lower(), flags=re.I)
        if t not in _STOP
    ]


def sources_cover_question(question: str, sources: list[str], *, min_hits: int = 1) -> dict[str, Any]:
    """Require some content tokens from the question to appear in retrieved sources."""
    q_toks = _toks(question)
    blob = "\n".join(sources or "").lower()
    if not q_toks:
        return {"ok": True, "hits": 0, "reason": "no_question_terms"}
    hits = sum(1 for t in q_toks[:20] if t in blob)
    need = max(min_hits, 1 if len(q_toks) < 4 else 2)
    return {"ok": hits >= need, "hits": hits, "need": need, "tokens": len(q_toks), "reason": "question_cover"}


def answer_supported(answer: str, sources: list[str], *, min_hits: int = 1) -> dict[str, Any]:
    """Cheap lexical support: require several content tokens from answer to appear in sources."""
    a = (answer or "").strip()
    blob = "\n".join(sources or "").lower()
    if not a:
        return {"ok": False, "reason": "empty"}
    low = a.lower()
    if "не найдено" in low or "недостаточно данных" in low:
        return {"ok": True, "reason": "honest_refusal"}
    if "не удалось сформулировать" in low:
        return {"ok": False, "reason": "formulation_failed"}
    toks = _toks(a)
    hits = sum(1 for t in toks[:24] if t in blob)
    ok = hits >= max(min_hits, min(3, max(1, len(toks) // 8)))
    return {"ok": ok, "hits": hits, "tokens": len(toks), "reason": "lexical"}


INSUFFICIENT = "недостаточно данных в найденных фрагментах"

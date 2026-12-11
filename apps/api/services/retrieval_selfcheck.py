"""Q9: post-generation support check → optional second retrieval round."""

from __future__ import annotations

import re
from typing import Any


INSUFFICIENT = "недостаточно данных в найденных фрагментах"


def _settings():
    try:
        from apps.api.settings import get_settings

        return get_settings()
    except Exception:  # noqa: BLE001
        return None


def _stem_in_blob(stem: str, blob: str, blob_stems: set[str]) -> bool:
    if not stem:
        return False
    if stem in blob or stem in blob_stems:
        return True
    return any(stem in tok or tok.startswith(stem) for tok in blob_stems if len(tok) >= 4)


def sources_cover_question(
    question: str,
    sources: list[str],
    *,
    min_hits: int | None = None,
    overview: bool = False,
) -> dict[str, Any]:
    """Require distinctive question stems to appear in packed prompt sources.

    Uses the same stem_ru + meta-stop list as answer_guard.evidence_sufficient.
    Overview intents may skip the hard abort (caller sets overview=True); cover
    still reports hits for tracing.
    """
    from apps.api.services.answer_guard import _norm, content_stems, question_content_stems

    cfg = _settings()
    default_hits = int(getattr(cfg, "selfcheck_question_min_hits", 1) or 1)
    skip_overview = bool(getattr(cfg, "selfcheck_overview_skip_question_cover", True))
    q_stems = question_content_stems(question)
    blob = _norm("\n".join(sources or ""))
    blob_stems = set(content_stems(blob)) | set(
        re.findall(r"[\wа-яё0-9]{4,}", blob, flags=re.UNICODE)
    )
    if not q_stems:
        return {
            "ok": True,
            "hits": 0,
            "need": 0,
            "tokens": 0,
            "reason": "no_question_terms",
            "overview": overview,
        }
    hits = sum(1 for t in q_stems[:20] if _stem_in_blob(t, blob, blob_stems))
    need = max(int(min_hits if min_hits is not None else default_hits), 1)
    if len(q_stems) >= 4:
        need = max(need, int(min_hits if min_hits is not None else default_hits))
    ok = hits >= need
    if overview and skip_overview:
        # Soft: title/entity stem hit is enough; full need not enforced for abort.
        ok = hits >= 1 or not q_stems
        return {
            "ok": ok,
            "hits": hits,
            "need": 1,
            "tokens": len(q_stems),
            "reason": "question_cover_overview",
            "overview": True,
        }
    return {
        "ok": ok,
        "hits": hits,
        "need": need,
        "tokens": len(q_stems),
        "reason": "question_cover",
        "overview": overview,
    }


def answer_supported(
    answer: str,
    sources: list[str],
    *,
    min_hits: int = 1,
    min_ratio: float | None = None,
) -> dict[str, Any]:
    """Stem support of answer claims against packed sources; strict on numbers/names."""
    from apps.api.services.answer_guard import (
        _entity_in_source,
        _norm,
        _strict_entities,
        content_stems,
        is_question_meta_token,
    )
    from apps.api.services.text_entities import stem_ru

    cfg = _settings()
    ratio_thr = float(
        min_ratio
        if min_ratio is not None
        else getattr(cfg, "selfcheck_answer_stem_min_ratio", 0.25) or 0.25
    )
    a = (answer or "").strip()
    blob = _norm("\n".join(sources or ""))
    if not a:
        return {"ok": False, "reason": "empty"}
    low = a.lower()
    if "не найдено" in low or "недостаточно данных" in low:
        return {"ok": True, "reason": "honest_refusal"}
    if "не удалось сформулировать" in low:
        return {"ok": False, "reason": "formulation_failed"}

    # Strip citation markers so [n] placement does not affect stems.
    cleaned = re.sub(r"\[\d+\]", " ", a)
    raw = re.findall(r"[\wа-яё]{4,}", _norm(cleaned), flags=re.UNICODE)
    a_stems: list[str] = []
    seen: set[str] = set()
    for t in raw:
        if is_question_meta_token(t):
            continue
        st = stem_ru(t)
        if len(st) < 3 or st in seen:
            continue
        seen.add(st)
        a_stems.append(st)
    blob_stems = set(content_stems(blob)) | set(
        re.findall(r"[\wа-яё0-9]{4,}", blob, flags=re.UNICODE)
    )
    hits = sum(1 for t in a_stems[:24] if _stem_in_blob(t, blob, blob_stems))
    ratio = hits / max(1, min(24, len(a_stems))) if a_stems else 0.0
    need_hits = max(min_hits, min(3, max(1, len(a_stems) // 8)))
    ok = (hits >= need_hits) and (ratio >= ratio_thr or hits >= max(3, need_hits))
    if not a_stems:
        ok = False

    # Hallucinated numbers / proper names block support regardless of stem ratio.
    for ent in _strict_entities(cleaned):
        if not _entity_in_source(ent, blob):
            return {
                "ok": False,
                "hits": hits,
                "tokens": len(a_stems),
                "ratio": ratio,
                "reason": f"ungrounded_entity:{ent}",
            }
    return {
        "ok": ok,
        "hits": hits,
        "tokens": len(a_stems),
        "ratio": ratio,
        "reason": "lexical",
    }

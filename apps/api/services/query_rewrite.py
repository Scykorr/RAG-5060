"""Q6: history-aware query rewrite / light decomposition (fastagg chat-format)."""

from __future__ import annotations

import json
import re
from typing import Any


def _history_blob(messages: list[dict[str, Any]], *, max_chars: int = 900) -> str:
    bits: list[str] = []
    for m in messages[-8:]:
        role = (m.get("role") or "").strip()
        content = (m.get("content") or m.get("text") or "").strip()
        if role not in {"user", "assistant"} or not content:
            continue
        bits.append(f"{role}: {content[:220]}")
    text = "\n".join(bits)
    return text[:max_chars]


def _last_user(messages: list[dict[str, Any]]) -> str:
    for m in reversed(messages or []):
        if (m.get("role") or "") == "user":
            return (m.get("content") or m.get("text") or "").strip()
    return ""


_PRONOUNS = {
    "он",
    "она",
    "они",
    "это",
    "там",
    "тот",
    "та",
    "его",
    "её",
    "ее",
    "их",
    "другой",
    "другая",
    "ещё",
    "еще",
    "нём",
    "нем",
    "ней",
    "них",
}


def needs_rewrite(question: str, *, has_history: bool) -> bool:
    q = (question or "").strip().lower()
    if not q:
        return False
    if has_history:
        toks = re.findall(r"[а-яa-zё]+", q, flags=re.I)
        if any(t in _PRONOUNS for t in toks):
            return True
    if " и " in q and ("сравни" in q or "чем отличается" in q or len(q) > 120):
        return True
    return False


def _heuristic_rewrite(question: str, history: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Resolve pronouns via last user turn without an extra LLM call (MVP: one generation)."""
    prev = _last_user(history)
    if not prev:
        return None
    q = (question or "").strip()
    toks = re.findall(r"[а-яa-zё]+", q.lower(), flags=re.I)
    if not any(t in _PRONOUNS for t in toks):
        return None
    # Keep prev topic + current ask; strip greeting fluff from prev.
    prev_core = re.sub(r"^(кратко[:\s]*)", "", prev, flags=re.I).strip()
    rewritten = f"{prev_core} — уточнение: {q}"
    return {
        "rewritten": rewritten[:500],
        "subqueries": [prev_core, q][:3],
        "used_llm": False,
        "method": "heuristic",
    }


def _llm_rewrite(
    question: str,
    history: list[dict[str, Any]],
    *,
    model: str | None = None,
) -> dict[str, Any] | None:
    prompt = (
        "Перепиши пользовательский вопрос так, чтобы он был самодостаточным "
        "(раскрой местоимения по истории диалога). Если вопрос сложный — дай до 3 коротких подвопросов.\n"
        'Верни ТОЛЬКО JSON: {"rewritten":"...","subqueries":["..."]}.\n\n'
        f"История:\n{_history_blob(history)}\n\nВопрос: {question}"
    )
    try:
        from apps.api.services.llm_adapter import generate_rag

        raw = generate_rag(
            question=prompt,
            numbered_sources=["[1] (служебный контекст переписывания — не цитировать)"],
            model=model,
            think=False,
            intent="general",
        )
        text = (raw.get("text") or "") if isinstance(raw, dict) else str(raw or "")
        m = re.search(r"\{[\s\S]*\}", text)
        if not m:
            return None
        obj = json.loads(m.group(0))
        rw = str(obj.get("rewritten") or "").strip()
        subs = obj.get("subqueries") or []
        if isinstance(subs, str):
            subs = [subs]
        subs = [str(s).strip() for s in subs if str(s).strip()]
        if not rw and not subs:
            return None
        return {
            "rewritten": (rw or (subs[0] if subs else question))[:500],
            "subqueries": (subs[:3] if subs else [rw or question]),
            "used_llm": True,
            "method": "llm",
        }
    except Exception:  # noqa: BLE001
        return None


_FLUFF_RE = re.compile(
    r"(?i)\b("
    r"пожалуйста|скажи|расскажи|подскажи|кратко|пожалуйста|"
    r"можешь|можете|хочу\s+знать|интересно|"
    r"according\s+to|please|tell\s+me"
    r")\b"
)
_WH_MAP = (
    (re.compile(r"(?i)\bкто\b"), "имя"),
    (re.compile(r"(?i)\bкем\b"), "имя роль"),
    (re.compile(r"(?i)\bкогда\b"), "дата год"),
    (re.compile(r"(?i)\bгде\b"), "место"),
    (re.compile(r"(?i)\bскольк\w*\b"), "число количество"),
    (re.compile(r"(?i)\bкакова?\b|\bкакой\b|\bкакая\b|\bкакие\b"), ""),
)


def _norm_q(s: str) -> str:
    t = re.sub(r"\s+", " ", (s or "").strip().lower().replace("ё", "е"))
    return t.strip(" ?!.")


def reformulate_for_retrieval(
    question: str,
    *,
    missing_stems: list[str] | None = None,
) -> dict[str, Any]:
    """Heuristic search-query rewrite for a second retrieval round (no extra LLM).

    Strips conversational fluff, keeps entities/digits/attribute words, and if the
    cleaned form equals the original — builds an alternate lexico-semantic query
    (wh-word → attribute cue + missing stems) so the second search can diversify.
    """

    raw = (question or "").strip()
    cleaned = _FLUFF_RE.sub(" ", raw)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" ?!.") or raw
    alt = cleaned
    for pat, repl in _WH_MAP:
        alt = pat.sub(repl, alt)
    alt = re.sub(r"\s+", " ", alt).strip(" ?!.")
    miss = [m for m in (missing_stems or []) if m and len(m) >= 3]
    if miss:
        # Prefer missing content stems as explicit search terms (expand recall).
        extra = " ".join(dict.fromkeys(miss[:6]))
        if extra and extra.lower() not in alt.lower():
            alt = f"{alt} {extra}".strip()
    # If cleaning did nothing useful, force alternate phrasing.
    if _norm_q(alt) == _norm_q(raw) or _norm_q(alt) == _norm_q(cleaned):
        # Entity-first alternate: quoted/capitalized spans + digits + miss stems.
        ents = re.findall(
            r"[A-Za-z][A-Za-z0-9\-]{2,}|[А-ЯЁ][а-яё]{3,}|\d{3,}",
            raw,
        )
        core = " ".join(dict.fromkeys(ents))
        if miss:
            core = f"{core} {' '.join(dict.fromkeys(miss[:5]))}".strip()
        if core and _norm_q(core) != _norm_q(raw):
            alt = core
        elif not alt.endswith(" факты"):
            alt = f"{cleaned} ключевые факты".strip()
    if _norm_q(alt) == _norm_q(raw):
        alt = f"{cleaned} уточнение поиск".strip()
    return {
        "rewritten": alt[:500],
        "original": raw,
        "method": "retrieval_reformulate",
        "changed": _norm_q(alt) != _norm_q(raw),
    }


def rewrite_and_decompose(
    question: str,
    *,
    history: list[dict[str, Any]] | None = None,
    model: str | None = None,
    allow_llm: bool = False,
    mode: str | None = None,
) -> dict[str, Any]:
    """
    Returns {rewritten, subqueries: list[str], used_llm: bool, method}.
    mode: heuristic | llm (default heuristic). LLM errors fall back to heuristic.
    allow_llm=True also enables LLM for compare-style questions when mode is heuristic.
    """
    hist = history or []
    out: dict[str, Any] = {
        "rewritten": question,
        "subqueries": [question],
        "used_llm": False,
        "method": "none",
    }
    mode_l = (mode or "heuristic").strip().lower()
    if mode_l not in {"heuristic", "llm"}:
        mode_l = "heuristic"
    if not needs_rewrite(question, has_history=bool(hist)):
        return out

    want_llm = mode_l == "llm" or allow_llm
    if want_llm:
        llm = _llm_rewrite(question, hist, model=model)
        if llm:
            return llm

    heur = _heuristic_rewrite(question, hist)
    if heur:
        if want_llm:
            heur["fallback_from"] = "llm"
        return heur

    # Still attach last user topic for search without LLM.
    prev = _last_user(hist)
    if prev:
        out["rewritten"] = f"{prev} {question}"[:500]
        out["subqueries"] = [prev, question]
        out["method"] = "concat"
        if want_llm:
            out["fallback_from"] = "llm"
    return out

"""Local labels for graph topics: c-TF-IDF terms, optional Ollama, overrides.

Offline. If the local model is down, callers keep the term label and the build
still succeeds. No external APIs.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from typing import Any, Callable

from apps.api.services.text_entities import norm_ru, stem_ru

_LATIN_WORD = re.compile(r"^[a-z0-9]+$", re.IGNORECASE)
_LATIN_ENDS = ("ies", "es", "s", "ing", "ed")


def wordform_stem_key(token: str) -> str:
    """Shared stem key for RU/Latin wordforms used in topic label dedupe."""
    n = norm_ru(token)
    if not n:
        return ""
    if _LATIN_WORD.fullmatch(n):
        s = n
        if len(s) >= 5:
            for end in _LATIN_ENDS:
                if s.endswith(end) and len(s) - len(end) >= 4:
                    s = s[: -len(end)]
                    break
        return s
    s = stem_ru(n)
    # Aggressive collapse: strip trailing vowels repeatedly so «бомбы»/«бомб»
    # and «алюминий»/«алюминия» share one key.
    while len(s) >= 4 and s[-1] in "аяуюыиеоёьъ":
        s = s[:-1]
    # Soft consonants / doubled endings residue.
    while len(s) >= 5 and s.endswith(("ов", "ев", "ин", "ын")) and len(s) - 2 >= 4:
        # Do not strip productive roots; only peel if a shorter stem_ru agrees.
        shorter = stem_ru(s[:-2])
        if shorter and shorter == s[:-2]:
            break
        break
    return s


_LLM_LABEL_ECHO = re.compile(
    r"(?i)^\s*(?:"
    r"слова(?:\s*,?\s*которые)?|"
    r"слова(?:\s*,?\s*не\s+в\s+топ)|"
    r"требования\s*:|"
    r"термины\s*:|"
    r"конкретные\s+термины|"
    r"найди\s+в\s+документах|"
    r"следует\s+учитывать|"
    r"следующий\s+шаг|"
    r"характерные\s+термины|"
    r"центральные\s+произведения|"
    r"дай\s+короткое|"
    r"без\s+кавычек|"
    r"топ-?термин"
    r")"
)


def is_prompt_echo_label(text: str) -> bool:
    """True when an LLM label echoes the prompt or meta instructions."""
    t = (text or "").strip()
    if not t:
        return True
    low = t.lower().replace("ё", "е")
    if _LLM_LABEL_ECHO.search(low):
        return True
    # Inline echo fragments anywhere in the label.
    for frag in (
        "слова, которые",
        "слова которые",
        "слова, не в топ",
        "требования:",
        "найди в документах",
        "следует учитывать",
        "следующий шаг",
        "конкретные термины",
        "топ-термин",
        "слова:",
        "термины:",
    ):
        if frag in low:
            return True
    return False


def dedupe_wordforms(terms: list[str], *, max_n: int | None = None) -> list[str]:
    """Collapse same-stem surfaces to one form (prefer shortest, then earlier).

    Examples: ``голова, голова`` → one; ``объект, объекты, объектов`` → one;
    ``алюминия, алюминий`` → shortest unique surface.
    """
    best: dict[str, str] = {}
    order: list[str] = []
    for raw in terms:
        t = str(raw or "").strip()
        if not t:
            continue
        key = wordform_stem_key(t)
        if not key:
            key = t.casefold()
        prev = best.get(key)
        if prev is None:
            best[key] = t
            order.append(key)
            continue
        # Prefer shorter surface; keep earlier on ties.
        if len(t) < len(prev):
            best[key] = t
        elif len(t) == len(prev) and t.casefold() < prev.casefold():
            best[key] = t
    out = [best[k] for k in order]
    if max_n is not None:
        out = out[: max(0, max_n)]
    return out


def ctfidf(
    class_counts: dict[str, dict[str, int] | Counter],
    *,
    surfaces: dict[str, str] | None = None,
    top_n: int = 10,
    ban: set[str] | None = None,
    lang: str = "",
) -> dict[str, list[dict[str, Any]]]:
    """Class-based TF-IDF. Display term is the most common surface, not the stem."""
    ban_l = {str(x).casefold() for x in (ban or set())}
    surfaces = surfaces or {}
    n_classes = max(1, len(class_counts))
    df: Counter[str] = Counter()
    for counts in class_counts.values():
        for term, tf in counts.items():
            if int(tf) > 0:
                df[str(term)] += 1
    out: dict[str, list[dict[str, Any]]] = {}
    for cid, counts in class_counts.items():
        scored: list[dict[str, Any]] = []
        for term, tf in counts.items():
            stem = str(term)
            if int(tf) <= 0 or len(stem) < 4:
                continue
            if stem.casefold() in ban_l:
                continue
            # Drop terms that sit in almost every class (function-word residue).
            if n_classes >= 5 and df[stem] > 0.85 * n_classes:
                continue
            score = float(tf) * math.log((1.0 + n_classes) / (1.0 + df[stem]))
            if score <= 0:
                continue
            display = surfaces.get(stem) or stem
            scored.append(
                {
                    "stem": stem,
                    "term": display,
                    "score": round(score, 4),
                    "tf": int(tf),
                    "lang": lang,
                }
            )
        scored.sort(key=lambda r: (-float(r["score"]), str(r["stem"])))
        out[str(cid)] = scored[:top_n]
    return out


def default_label(
    terms: list[str],
    central_title: str | None = None,
    *,
    n_terms: int = 3,
    with_title: bool = False,
) -> str:
    """Fallback label: up to ``n_terms`` characteristic terms (no work title by default).

    Slice 2d: spare titles are ``term1, term2, term3`` — never ``terms — <work>``.
    Same-stem wordforms are collapsed before the join.
    """
    limit = max(1, min(4, n_terms))
    # Over-fetch then stem-dedupe so we still fill n_terms with distinct concepts.
    picked = dedupe_wordforms([str(raw or "").strip() for raw in terms], max_n=None)
    picked = picked[:limit]
    head = ", ".join(picked[:n_terms])
    if with_title:
        title = (central_title or "").strip()
        if len(title) > 64:
            title = title[:61].rstrip() + "…"
        if head and title:
            return f"{head} — {title}"
        if title and not head:
            return title
    return head or "Тема"


def maybe_llm_label(
    *,
    enabled: bool,
    model: str,
    terms: list[str],
    titles: list[str],
    lang: str,
    cache_key: str,
    cache: dict[str, str],
    generate: Callable[[str, str], str] | None = None,
) -> str | None:
    """Short local-model label (≤5 words). Returns None when disabled or unavailable."""
    if not enabled:
        return None
    cached = cache.get(cache_key)
    if cached:
        return cached
    lang_name = {"ru": "русском", "en": "английском"}.get(lang or "", "языке большинства документов")
    prompt = (
        f"Дай короткое тематическое название (2–5 слов) на {lang_name}. "
        "Это предмет/тема корпуса, не стиль и не имя автора. "
        "Примеры хороших названий: «Кавказ и война», «Крестьянская жизнь», "
        "«Религия и непротивление». Без кавычек, без имён авторов, только название.\n"
        f"Характерные термины: {', '.join(terms[:10]) or '—'}\n"
        f"Центральные произведения: {'; '.join(titles[:5]) or '—'}\n"
    )

    def _default_generate(prompt_text: str, model_name: str) -> str:
        # Unified LLM client (budget + 429/503 + gen semaphore=1).
        from apps.api.services import ollama as oll

        return oll.generate(prompt_text, model_name, think=False) or ""

    fn = generate or _default_generate
    try:
        raw = fn(prompt, model) or ""
    except Exception:
        return None
    text = str(raw)
    # Drop chain-of-thought wrappers if the model ignored think=false.
    lower = text.lower()
    for tag in ("</think>", "</thinking>"):
        if tag in lower:
            idx = lower.rfind(tag)
            text = text[idx + len(tag) :]
            lower = text.lower()
            break
    line = ""
    for part in text.splitlines():
        cleaned = part.strip().strip(" \t\"'«»“”„#-")
        if not cleaned:
            continue
        if cleaned.lower().startswith(("think", "thinking", "рассужд")):
            continue
        line = cleaned
        break
    if is_prompt_echo_label(line):
        return None
    # Strip leading meta «Слова:» if somehow partial.
    line = re.sub(r"(?i)^\s*слова\s*:\s*", "", line).strip()
    words = [w.strip(" ,;:«»\"'") for w in re.split(r"[\s,;]+", line) if w.strip(" ,;:«»\"'")]
    words = dedupe_wordforms(words, max_n=5)
    if not words or is_prompt_echo_label(" ".join(words)):
        return None
    label = ", ".join(words[:5]) if len(words) > 1 else (words[0] if words else "")
    label = label[:120]
    if not label or is_prompt_echo_label(label):
        return None
    cache[cache_key] = label
    return label

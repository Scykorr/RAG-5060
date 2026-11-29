"""Post-generation answer checks — refuse garbage instead of shipping it."""

from __future__ import annotations

import re
from typing import Any


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").strip().lower())


def clean_answer_text(answer: str) -> str:
    a = answer or ""
    a = a.replace("&nbsp;", " ").replace("&mdash;", "—").replace("&ndash;", "–")
    a = re.sub(r"<[^>]+>", "", a)
    return a.strip()


def starts_like_fragment(answer: str) -> bool:
    a = clean_answer_text(answer).lstrip()
    if not a:
        return True
    # Strip common dialogue dashes before judging
    a2 = re.sub(r"^(?:—|–)+\s*", "", a)
    if not a2:
        return True
    # leading lowercase continuation / mid-sentence junk (truncated chunk paste)
    if a2[0].islower() and not a2.startswith(("http", "e.g", "т.е", "т.д")):
        if re.match(r"^[a-zа-яё]", a2):
            # Allow short particles after dash already stripped
            if a2.split(" ", 1)[0] in {"и", "а", "но", "да", "нет", "ну"}:
                return False
            return True
    if a2.startswith(("ут ", "ный ", "осты ", "аза ")):
        return True
    return False


def copies_prompt_or_sources(answer: str, prompt: str, sources: list[str]) -> bool:
    an = _norm(answer)
    if not an or len(an) < 20:
        return False
    if "вопрос:" in an and "источники:" in an:
        return True
    # Large overlap with first source body
    for src in sources[:3]:
        body = _norm(re.sub(r"^\[\d+\]\s*", "", src))[:180]
        if len(body) >= 40 and body in an:
            return True
    # Echo of instruction lines
    for line in (prompt or "").splitlines():
        ln = _norm(line)
        if len(ln) >= 40 and ln in an:
            return True
    return False


def has_reasoning_leak(answer: str) -> bool:
    low = (answer or "").lower()
    return any(
        x in low
        for x in (
            "<think>",
            "let me think",
            "okay, the user",
            "я должен",
            "рассуждая шаг",
        )
    )


def citation_support_ratio(answer: str, sources: list[str]) -> float:
    """Crude: fraction of contentful sentences that share a 4+ gram with some source."""

    sents = [s.strip() for s in re.split(r"[.!?]\s+", answer or "") if len(s.strip()) >= 20]
    if not sents:
        return 1.0 if (answer or "").strip() else 0.0
    src_blob = _norm(" ".join(sources))
    ok = 0
    for s in sents:
        words = re.findall(r"[\wа-яё]{4,}", _norm(s), flags=re.UNICODE)
        hit = False
        for i in range(len(words) - 3):
            gram = " ".join(words[i : i + 4])
            if gram in src_blob:
                hit = True
                break
        if hit:
            ok += 1
    return ok / max(1, len(sents))


def validate_answer(
    answer: str,
    *,
    prompt: str,
    sources: list[str],
    min_support: float | None = None,
) -> dict[str, Any]:
    """Hard refuse on fragment/copy/reasoning. Support ratio is optional (None = skip)."""

    answer = clean_answer_text(answer)
    reasons: list[str] = []
    if not (answer or "").strip():
        reasons.append("empty")
    if starts_like_fragment(answer):
        reasons.append("fragment_start")
    if copies_prompt_or_sources(answer, prompt, sources):
        reasons.append("copies_prompt_or_source")
    if has_reasoning_leak(answer):
        reasons.append("reasoning_leak")
    # Wikisource / ingest banners / external URLs are not grounded local answers
    if re.search(
        r"#\s*автор:|#\s*источник:|wikisource|произведение русской класси|https?://",
        answer,
        flags=re.I,
    ):
        reasons.append("meta_banner")
    low = (answer or "").lower()
    if any(x in low for x in ("не найдено", "not found", "нет в источниках")):
        return {"ok": True, "refuse": True, "reasons": ["honest_not_found"], "support": 0.0, "answer": answer}
    support = citation_support_ratio(answer, sources)
    if min_support is not None and sources and support < min_support and len(answer or "") > 80:
        reasons.append(f"low_support:{support:.2f}")
    return {
        "ok": not reasons,
        "refuse": False,
        "reasons": reasons,
        "support": support,
        "answer": answer,
    }


def source_label_from_filename(name: str) -> str:
    """Human label: author / title from classic_* filename when possible."""

    raw = (name or "").replace("\\", "/").split("/")[-1]
    base = re.sub(r"\.(txt|pdf|docx)$", "", raw, flags=re.I)
    base = re.sub(r"^classic_", "", base, flags=re.I)
    parts = base.split("_")
    if len(parts) >= 2:
        author = parts[0]
        title = " ".join(parts[1:]).replace("-", " ")
        return f"{title} — {author}"
    return base or raw

"""Post-generation answer checks — refuse garbage instead of shipping it."""

from __future__ import annotations

import re
from typing import Any


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").strip().lower().replace("ё", "е"))


def clean_answer_text(answer: str) -> str:
    a = answer or ""
    a = a.replace("&nbsp;", " ").replace("&mdash;", "—").replace("&ndash;", "–")
    a = re.sub(r"<[^>]+>", "", a)
    a = re.sub(r"(?:\s*\[H\])+", "", a)
    a = re.sub(r"\s{2,}", " ", a)
    return a.strip()


def peel_final_answer(answer: str) -> str:
    """Pull the conclusive Russian answer out of visible chain-of-thought dumps."""

    a = clean_answer_text(answer)
    if not a:
        return a
    # Drop echoed system-prompt lines up front
    a = re.sub(
        r"(?im)^(не пиши рассуждения.*|отвечай своими словами.*|ставь ссылки.*|"
        r"не продолжай текст.*|если факта нет.*|/no_think.*)\s*",
        "",
        a,
    ).strip()
    # Prefill often yields a good first paragraph, then CoT — keep the head.
    cot_mid = re.search(
        r"(?is)(?:\n\s*)?(хорошо[,:]?\s+мне нужно|давай подумаем|сначала посмотр|"
        r"но я должен|я должен проверить|нужно проверить|проверю,?\s+что|"
        r"looking at|hmm,|okay,|the user|мне нужно ответить)",
        a,
    )
    if cot_mid and cot_mid.start() >= 30:
        head = a[: cot_mid.start()].strip()
        if len(head) >= 20 and not mostly_non_russian(head):
            return head
    markers = [
        r"(?is)(?:итоговый\s+ответ|краткий\s+ответ|финальный\s+ответ|"
        r"ответ\s+должен\s+быть|так\s+что\s+ответ|значит[,:]?\s*(?:ответ\s*)?)\s*[:\-–]?\s*",
        r"(?is)\bответ\s*:\s*",
    ]
    for mk in markers:
        matches = list(re.finditer(mk, a))
        if matches:
            tail = a[matches[-1].end() :].strip().strip("«»\"'")
            tail = re.split(r"\n\s*\n", tail)[0].strip()
            # Drop trailing planner residue
            tail = re.split(r"(?is)\b(?:нужно|теперь|провер|сначала)\b", tail)[0].strip()
            if len(tail) >= 20 and not mostly_non_russian(tail):
                return tail
    cot_start = re.match(
        r"(?is)^(хорошо|итак|давай|сначала|мне нужно|смотрю|вижу|hmm|okay|the user|"
        r"looking at|не пиши|в документе|в выдержке)",
        a,
    )
    if cot_start:
        paras = [p.strip() for p in re.split(r"\n\s*\n", a) if p.strip()]
        for p in reversed(paras):
            if re.match(
                r"(?is)^(хорошо|давай|сначала|мне нужно|смотрю|вижу|в выдержке|в документе|"
                r"looking|hmm|okay|the |не пиши|отвечай)",
                p,
            ):
                continue
            if mostly_non_russian(p):
                continue
            if len(p) >= 25:
                return p
        sents = [s.strip() for s in re.split(r"(?<=[.!?…])\s+", a) if s.strip()]
        good = [
            s
            for s in sents
            if re.search(r"[А-Яа-яЁё]", s)
            and len(s) >= 25
            and not re.match(
                r"(?is)^(хорошо|давай|в выдержке|в документе|мне нужно|сначала|смотрю|вижу)",
                s,
            )
            and not mostly_non_russian(s)
        ]
        if good:
            return " ".join(good[-2:]).strip()
        # Entire dump is CoT with no clean tail — refuse via empty for validate
        if re.search(r"(?is)(смотрю на выдерж|давай подумаем|мне нужно ответить)", a):
            return ""
    return a


def post_filter_answer(answer: str) -> str:
    """Strip role leaks, think tags leftovers, and English meta-reasoning blocks."""

    a = clean_answer_text(answer)
    a = re.sub(r"<think>[\s\S]*?</think>", "", a, flags=re.I)
    a = peel_final_answer(a)
    # Drop role-play prefixes / leaked turns
    a = re.sub(r"(?im)^\s*(user|assistant|system|answer)\s*:\s*", "", a)
    a = re.sub(r"(?i)\b(user|assistant)\s*:", " ", a)
    # Cut at first English meta marker (keep Russian prefix if any)
    cut_markers = (
        r"\bHmm,",
        r"\bLooking at source",
        r"\bThe question asks",
        r"\bThis tells us",
        r"\bI need to",
        r"\bLet me think",
        r"\bOkay,",
        r"\bSo I need",
        r"\bBased on the",
        r"\bAs an AI",
        r"\bThe problem is",
        r"\bAnswer:\s*",
    )
    for mk in cut_markers:
        m = re.search(mk, a, flags=re.I)
        if m and m.start() > 40:
            a = a[: m.start()].rstrip()
            break
        if m and m.start() <= 40:
            a = a[m.end() :].lstrip()
    # Drop English meta paragraphs common in failed Qwen traces
    lines = []
    for ln in a.splitlines():
        low = ln.lower().strip()
        if not low:
            lines.append(ln)
            continue
        if any(
            x in low
            for x in (
                "the problem is",
                "i need to",
                "let me analyze",
                "let me think",
                "okay,",
                "hmm,",
                "the user's request",
                "based on the provided",
                "as an ai",
                "looking at source",
                "this tells us",
                "the question asks",
                "so i need",
                "answer:",
                "источники:",
                "выдержки из документов",
            )
        ):
            continue
        # Drop mostly-Latin lines
        letters = re.findall(r"[A-Za-zА-Яа-яЁё]", ln)
        if letters:
            latin = sum(1 for c in letters if ("A" <= c <= "Z") or ("a" <= c <= "z"))
            if (latin / len(letters)) > 0.6 and len(letters) >= 12:
                continue
        lines.append(ln)
    a = "\n".join(lines).strip()
    return a.strip()


def starts_like_fragment(answer: str) -> bool:
    a = clean_answer_text(answer).lstrip()
    if not a:
        return True
    a2 = re.sub(r"^(?:—|–)+\s*", "", a)
    if not a2:
        return True
    if a2[0].islower() and not a2.startswith(("http", "e.g", "т.е", "т.д")):
        if re.match(r"^[a-zа-яё]", a2):
            if a2.split(" ", 1)[0] in {"и", "а", "но", "да", "нет", "ну"}:
                return False
            return True
    if a2.startswith(("ут ", "ный ", "осты ", "аза ", "у себя")):
        return True
    return False


def _words(s: str) -> list[str]:
    return re.findall(r"[\wа-яё]{3,}", _norm(s), flags=re.UNICODE)


def ngram_overlap_ratio(answer: str, sources: list[str], *, n: int = 8) -> float:
    """Fraction of answer n-grams that appear in sources (copy detector)."""

    aw = _words(answer)
    if len(aw) < n:
        return 0.0
    src = _norm(" ".join(sources))
    total = 0
    hits = 0
    for i in range(len(aw) - n + 1):
        total += 1
        gram = " ".join(aw[i : i + n])
        if gram in src:
            hits += 1
    return hits / max(1, total)


def continues_source(answer: str, sources: list[str]) -> bool:
    """True when answer looks like a mid-paragraph continuation of a source."""

    a = clean_answer_text(answer)
    if starts_like_fragment(a):
        return True
    # Opening overlaps the tail of a source excerpt
    head = _norm(a)[:80]
    if len(head) < 25:
        return False
    for src in sources[:4]:
        body = _norm(re.sub(r"^\[\d+\].*?\n", "", src, count=1))
        if len(body) < 40:
            continue
        # answer starts inside source
        if head[:40] in body:
            return True
        # source ends with answer start (continuation)
        for k in (30, 40, 50):
            if len(head) >= k and body.endswith(head[:k]):
                return True
    return False


def copies_prompt_or_sources(answer: str, prompt: str, sources: list[str], *, ngram: int = 8, ratio: float = 0.35) -> bool:
    an = _norm(answer)
    if not an or len(an) < 20:
        return False
    if "вопрос:" in an and "источники:" in an:
        return True
    if ngram_overlap_ratio(answer, sources, n=ngram) >= ratio:
        return True
    for src in sources[:3]:
        body = _norm(re.sub(r"^\[\d+\].*?\n", "", src, count=1))[:180]
        if len(body) >= 40 and body in an:
            return True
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
            "the problem is",
            "i need to",
            "я должен проверить",
            "мне нужно ответить",
            "давай подумаем",
            "рассуждая шаг",
            "user:",
            "assistant:",
        )
    )


def mostly_non_russian(answer: str) -> bool:
    letters = re.findall(r"[A-Za-zА-Яа-яЁё]", answer or "")
    if len(letters) < 20:
        return False
    latin = sum(1 for c in letters if ("A" <= c <= "Z") or ("a" <= c <= "z"))
    return (latin / len(letters)) > 0.55


def split_sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?…])\s+", (text or "").strip())
    return [p.strip() for p in parts if p and p.strip()]


def _token_set(s: str) -> set[str]:
    return set(re.findall(r"[\wа-яё]{3,}", _norm(s), flags=re.UNICODE))


def _ngram_set(s: str, n: int) -> set[str]:
    words = re.findall(r"[\wа-яё]{3,}", _norm(s), flags=re.UNICODE)
    if len(words) < n:
        return {" ".join(words)} if words else set()
    return {" ".join(words[i : i + n]) for i in range(len(words) - n + 1)}


def sentence_overlap_ratio(a: str, b: str, *, n: int = 4) -> float:
    """Normalized n-gram overlap between two sentences (Jaccard on n-grams)."""

    sa, sb = _ngram_set(a, n), _ngram_set(b, n)
    if not sa or not sb:
        return 0.0
    inter = len(sa & sb)
    union = len(sa | sb)
    return inter / max(1, union)


def dedupe_near_duplicate_sentences(
    answer: str,
    *,
    overlap_threshold: float = 0.72,
    ngram_n: int = 4,
) -> tuple[str, dict[str, Any]]:
    """Drop sentences that nearly repeat an earlier one; keep first occurrence."""

    sents = split_sentences(answer)
    kept: list[str] = []
    dropped = 0
    for s in sents:
        if any(sentence_overlap_ratio(s, prev, n=ngram_n) >= overlap_threshold for prev in kept):
            dropped += 1
            continue
        kept.append(s)
    return " ".join(kept).strip(), {"sentences_in": len(sents), "sentences_out": len(kept), "dropped": dropped}


def _source_body(src: str) -> str:
    return re.sub(r"^\[\d+\].*?\n", "", src or "", count=1).strip()


def _token_overlap(a: str, b: str) -> float:
    sa, sb = _token_set(a), _token_set(b)
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / max(1, min(len(sa), len(sb)))


def polish_answer_citations(
    answer: str,
    sources: list[str],
    *,
    max_per_sentence: int = 2,
    token_overlap_min: float = 0.12,
    dedup_overlap: float = 0.72,
    dedup_ngram: int = 4,
    min_support: float | None = 0.3,
) -> dict[str, Any]:
    """
    Remove near-duplicate sentences; keep at most max_per_sentence citations that
    lexically overlap the sentence+source. Ban citation piles. Low support → not found.
    """

    cleaned = post_filter_answer(answer or "")
    # Strip trailing citation piles first so dedupe compares content
    cleaned = re.sub(r"(?:\s*\[\d+\]){3,}", "", cleaned)
    deduped, dedup_meta = dedupe_near_duplicate_sentences(
        cleaned, overlap_threshold=dedup_overlap, ngram_n=dedup_ngram
    )
    bodies = [_source_body(s) for s in sources]
    out_sents: list[str] = []
    used_labels: set[int] = set()
    pile_blocked = 0
    for sent in split_sentences(deduped):
        # Existing markers in the sentence
        marked = [int(x) for x in re.findall(r"\[(\d+)\]", sent)]
        body_only = re.sub(r"\s*\[\d+\]", "", sent).strip()
        if not body_only:
            continue
        # Rank sources by lexical overlap with sentence body
        scored: list[tuple[float, int]] = []
        for i, src in enumerate(bodies, start=1):
            ov = _token_overlap(body_only, src)
            if ov >= token_overlap_min:
                scored.append((ov, i))
        scored.sort(key=lambda t: (-t[0], t[1]))
        # Prefer intersection with model-chosen markers when they also score
        chosen: list[int] = []
        for _ov, i in scored:
            if marked and i not in marked and len(chosen) >= max_per_sentence:
                break
            if i not in chosen:
                chosen.append(i)
            if len(chosen) >= max_per_sentence:
                break
        if not chosen and marked:
            # Model cited without lexical support — drop markers, keep text
            pile_blocked += 1
        if len(marked) > max_per_sentence:
            pile_blocked += 1
        used_labels.update(chosen)
        cite = "".join(f" [{i}]" for i in chosen)
        out_sents.append(body_only + cite)
    polished = " ".join(out_sents).strip()
    support = citation_support_ratio(polished, sources) if sources else 0.0
    refuse = False
    if min_support is not None and sources and support < float(min_support) and len(polished) > 40:
        # Soft: if no citation survived and support low — honest not found
        if not used_labels and support < float(min_support):
            refuse = True
            polished = "не найдено в документах"
    metrics = {
        **dedup_meta,
        "citation_labels": sorted(used_labels),
        "avg_cites_per_sentence": (len(used_labels) / max(1, len(out_sents))) if out_sents else 0.0,
        "pile_blocked": pile_blocked,
        "support_after": support,
        "dup_sentence_ratio": (dedup_meta["dropped"] / max(1, dedup_meta["sentences_in"])),
    }
    return {"answer": polished, "labels": used_labels, "refuse": refuse, "metrics": metrics}


def citation_support_ratio(answer: str, sources: list[str]) -> float:
    """Fraction of contentful sentences that share a 4+ gram with some source."""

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
    copy_ngram: int = 8,
    copy_overlap: float = 0.35,
    polish: bool = True,
    dedup_overlap: float = 0.72,
    dedup_ngram: int = 4,
    max_citations_per_sentence: int = 2,
    citation_token_overlap_min: float = 0.12,
) -> dict[str, Any]:
    """Hard refuse on fragment/copy/reasoning/continuation; optional L1f polish."""

    answer = post_filter_answer(answer)
    polish_meta: dict[str, Any] = {}
    citation_labels: set[int] = set()
    if polish and (answer or "").strip():
        polished = polish_answer_citations(
            answer,
            sources,
            max_per_sentence=max_citations_per_sentence,
            token_overlap_min=citation_token_overlap_min,
            dedup_overlap=dedup_overlap,
            dedup_ngram=dedup_ngram,
            min_support=min_support,
        )
        answer = polished.get("answer") or answer
        polish_meta = polished.get("metrics") or {}
        citation_labels = set(polished.get("labels") or [])
        if polished.get("refuse"):
            return {
                "ok": True,
                "refuse": True,
                "reasons": ["honest_not_found"],
                "support": 0.0,
                "answer": answer,
                "citation_labels": [],
                "polish": polish_meta,
            }
    reasons: list[str] = []
    if not (answer or "").strip():
        reasons.append("empty")
    if starts_like_fragment(answer):
        reasons.append("fragment_start")
    if continues_source(answer, sources):
        reasons.append("source_continuation")
    if copies_prompt_or_sources(answer, prompt, sources, ngram=copy_ngram, ratio=copy_overlap):
        reasons.append("copies_prompt_or_source")
    if has_reasoning_leak(answer):
        reasons.append("reasoning_leak")
    if mostly_non_russian(answer):
        reasons.append("non_russian")
    if re.search(
        r"#\s*автор:|#\s*источник:|wikisource|произведение русской класси|https?://",
        answer,
        flags=re.I,
    ):
        reasons.append("meta_banner")
    low = (answer or "").lower()
    if any(x in low for x in ("не найдено", "not found", "нет в источниках")):
        return {
            "ok": True,
            "refuse": True,
            "reasons": ["honest_not_found"],
            "support": 0.0,
            "answer": answer,
            "citation_labels": sorted(citation_labels),
            "polish": polish_meta,
        }
    support = citation_support_ratio(answer, sources)
    overlap = ngram_overlap_ratio(answer, sources, n=copy_ngram)
    soft: list[str] = []
    if min_support is not None and sources and support < min_support and len(answer or "") > 80:
        soft.append(f"low_support:{support:.2f}")
    return {
        "ok": not reasons,
        "refuse": False,
        "reasons": reasons,
        "soft_reasons": soft,
        "support": support,
        "copy_overlap": overlap,
        "answer": answer,
        "citation_labels": sorted(citation_labels),
        "polish": polish_meta,
    }


def honest_extractive(sources: list[str], *, chunks: list[Any] | None = None) -> str:
    """Labelled fallback when the model cannot formulate — short grounded snippet."""

    candidates: list[str] = []
    if chunks:
        for ch in chunks:
            raw = (getattr(ch, "text", None) or "").strip()
            lines = [ln for ln in raw.splitlines() if ln.strip()]
            while lines and (
                lines[0].lstrip().startswith("#")
                or re.search(r"автор:|источник:|wikisource|произведение|жанр:|^\s*\[H\]", lines[0], flags=re.I)
            ):
                lines.pop(0)
            cand = "\n".join(lines).strip()
            if len(cand) >= 60 and not starts_like_fragment(cand):
                candidates.append(cand)
    if not candidates and sources:
        for src in sources:
            body = re.sub(r"^\[\d+\].*?\n", "", src, count=1).strip()
            if len(body) >= 40 and not starts_like_fragment(body):
                candidates.append(body)
    if not candidates:
        return "не найдено в документах"
    text = candidates[0]
    parts = re.split(r"(?<=[.!?…])\s+", text)
    snippet = " ".join(parts[:2]).strip()
    if len(snippet) < 40:
        snippet = text[:400].strip()
    snippet = clean_answer_text(snippet[:420].rstrip())
    return f"не удалось сформулировать; фрагмент источника: {snippet} [1]"


def source_label_from_filename(name: str, *, preferred_author: str | None = None) -> str:
    """Human label: author / title from classic_* filename when possible."""

    raw = (name or "").replace("\\", "/").split("/")[-1]
    base = re.sub(r"\.(txt|pdf|docx)$", "", raw, flags=re.I)
    base = re.sub(r"^classic_", "", base, flags=re.I)
    parts = base.split("_")
    if len(parts) >= 2:
        author = preferred_author or parts[0]
        title = " ".join(parts[1:]).replace("-", " ")
        if preferred_author and parts[0].lower() != preferred_author.lower():
            # Drop wrong author token from title path classic_tolstoy_<work>
            if parts[0].lower() in {"tolstoy", "pushkin", "lermontov", "gogol", "chekhov"}:
                title = " ".join(parts[1:]).replace("-", " ")
        return f"{title} — {author}"
    return base or raw

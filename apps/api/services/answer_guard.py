"""Post-generation answer checks — refuse garbage instead of shipping it."""

from __future__ import annotations

import re
from typing import Any


def _norm(s: str) -> str:
    t = (s or "").strip().lower().replace("ё", "е")
    # Treat dashes/quotes as separators so n-grams match across «—» / "-"
    t = re.sub(r"[—–\-«»\"“”„‚'’]", " ", t)
    return re.sub(r"\s+", " ", t).strip()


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
        # Strip leading [n] cite whether or not a newline follows (UI sources are often one line).
        body = _norm(re.sub(r"^\[\d+\]\s*", "", src, count=1))[:180]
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
    # Numbered pack lines are "[k] label\\nbody" or "[k] body" on one line.
    s = src or ""
    s = re.sub(r"^\[\d+\][^\n]*\n", "", s, count=1)
    s = re.sub(r"^\[\d+\]\s*", "", s, count=1)
    return s.strip()


def _token_overlap(a: str, b: str) -> float:
    sa, sb = _token_set(a), _token_set(b)
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / max(1, min(len(sa), len(sb)))


def scrub_invalid_citation_tokens(text: str, *, max_label: int) -> tuple[str, dict[str, Any]]:
    """Remove [n]/[N]/[0]/out-of-range and collapse repeated valid markers."""

    invalid = 0
    valid_hits = 0

    def _repl(m: re.Match[str]) -> str:
        nonlocal invalid, valid_hits
        raw = m.group(1)
        if not raw.isdigit():
            invalid += 1
            return ""
        n = int(raw)
        if n < 1 or n > max_label:
            invalid += 1
            return ""
        valid_hits += 1
        return f"[{n}]"

    out = re.sub(r"\[([^\]]+)\]", _repl, text or "")
    # Drop literal leftover placeholders the model copied from prompts
    for ph in ("[n]", "[N]", "[x]", "[X]"):
        if ph in out:
            invalid += out.count(ph)
            out = out.replace(ph, "")
    # Collapse "Ссылка." noise and repeated adjacent same cite
    out = re.sub(r"(?i)\bссылка\.?\b", "", out)
    out = re.sub(r"(\[\d+\])(?:\s*\1)+", r"\1", out)
    out = re.sub(r"(?:\s*\[\d+\]){3,}", lambda m: " " + " ".join(dict.fromkeys(re.findall(r"\[\d+\]", m.group(0)))), out)
    out = re.sub(r"\s{2,}", " ", out).strip()
    return out, {"invalid_citations": invalid, "valid_citation_tokens": valid_hits}


def sentence_is_grounded(sent: str, sources: list[str], *, token_min: float) -> tuple[bool, float, list[int]]:
    """Return (grounded?, best_overlap, supporting_source_indices 1-based).

    Token overlap alone is too weak (shared names → hallucinations). Require a
    4-gram of content words in some source; years/numbers must appear in sources.
    """

    body = re.sub(r"\s*\[\d+\]", "", sent).strip()
    if len(body) < 12:
        return False, 0.0, []
    src_blob = _norm(" ".join(_source_body(s) for s in sources))
    # Numeric/year claims must be attested
    nums = re.findall(r"\b(?:1[5-9]\d{2}|20\d{2}|\d{4,})\b", body)
    for num in nums:
        if num not in src_blob and _norm(num) not in src_blob:
            return False, 0.0, []
    words = re.findall(r"[\wа-яё]{4,}", _norm(body), flags=re.UNICODE)
    has_4gram = False
    if len(words) >= 4:
        for i in range(len(words) - 3):
            if " ".join(words[i : i + 4]) in src_blob:
                has_4gram = True
                break
    elif len(words) >= 2:
        # Short sentence: require full token span in a source
        has_4gram = " ".join(words) in src_blob
    # Cross-lang paraphrase: shared long digit anchors (invoice 12500) ground the claim
    strong_digits = [n for n in nums if len(n) >= 4 and n in src_blob]
    digit_grounded = len(strong_digits) >= 1 and _token_overlap(body, src_blob) >= max(0.08, token_min * 0.5)
    scored: list[tuple[float, int]] = []
    for i, src in enumerate(sources, start=1):
        ov = _token_overlap(body, _source_body(src))
        if ov >= token_min or (digit_grounded and ov >= token_min * 0.4):
            scored.append((ov, i))
    scored.sort(key=lambda t: (-t[0], t[1]))
    if not scored or not (has_4gram or digit_grounded):
        return False, (scored[0][0] if scored else 0.0), []
    return True, scored[0][0], [i for _ov, i in scored]


def polish_answer_citations(
    answer: str,
    sources: list[str],
    *,
    max_per_sentence: int = 2,
    token_overlap_min: float = 0.12,
    dedup_overlap: float = 0.72,
    dedup_ngram: int = 4,
    min_support: float | None = 0.3,
    min_grounded_ratio: float = 0.5,
    sentence_support_token_min: float | None = None,
) -> dict[str, Any]:
    """
    Scrub invalid cites; drop ungrounded sentences; keep ≤max_per_sentence valid cites.
    If grounded ratio < min_grounded_ratio or support < min_support → refuse.
    """

    max_label = max(1, len(sources))
    tok_min = float(sentence_support_token_min if sentence_support_token_min is not None else token_overlap_min)
    cleaned = post_filter_answer(answer or "")
    cleaned, scrub_meta = scrub_invalid_citation_tokens(cleaned, max_label=max_label)
    cleaned = re.sub(r"(?:\s*\[\d+\]){3,}", "", cleaned)
    deduped, dedup_meta = dedupe_near_duplicate_sentences(
        cleaned, overlap_threshold=dedup_overlap, ngram_n=dedup_ngram
    )
    bodies = sources
    out_sents: list[str] = []
    dropped_ungrounded = 0
    used_labels: set[int] = set()
    pile_blocked = 0
    for sent in split_sentences(deduped):
        marked = [int(x) for x in re.findall(r"\[(\d+)\]", sent) if x.isdigit()]
        marked = [m for m in marked if 1 <= m <= max_label]
        body_only = re.sub(r"\s*\[\d+\]", "", sent).strip()
        body_only = re.sub(r"(?i)\bссылка\.?\b", "", body_only).strip(" .;")
        if not body_only or len(body_only) < 8:
            continue
        grounded, _best, support_ids = sentence_is_grounded(body_only, bodies, token_min=tok_min)
        if not grounded:
            dropped_ungrounded += 1
            continue
        chosen: list[int] = []
        # Prefer model markers that are also supported
        for i in marked:
            if i in support_ids and i not in chosen:
                chosen.append(i)
            if len(chosen) >= max_per_sentence:
                break
        for i in support_ids:
            if i not in chosen:
                chosen.append(i)
            if len(chosen) >= max_per_sentence:
                break
        if len(marked) > max_per_sentence:
            pile_blocked += 1
        used_labels.update(chosen)
        cite = "".join(f" [{i}]" for i in chosen)
        out_sents.append(body_only + cite)

    polished = " ".join(out_sents).strip()
    total_considered = len(out_sents) + dropped_ungrounded
    grounded_ratio = (len(out_sents) / total_considered) if total_considered else 0.0
    support = citation_support_ratio(polished, sources) if sources and polished else 0.0
    refuse = False
    refuse_reason = None
    if not polished:
        refuse = True
        refuse_reason = "no_grounded_sentences"
        polished = "не найдено в документах"
    elif min_grounded_ratio is not None and grounded_ratio < float(min_grounded_ratio):
        refuse = True
        refuse_reason = f"grounded_ratio:{grounded_ratio:.2f}"
        polished = "не найдено в документах"
    elif min_support is not None and support < float(min_support):
        refuse = True
        refuse_reason = f"support_after:{support:.2f}"
        polished = "не найдено в документах"

    cites_per = []
    for s in out_sents:
        cites_per.append(len(re.findall(r"\[\d+\]", s)))
    avg_cites = (sum(cites_per) / len(cites_per)) if cites_per else 0.0
    metrics = {
        **dedup_meta,
        **scrub_meta,
        "citation_labels": sorted(used_labels),
        "avg_cites_per_sentence": avg_cites,
        "pile_blocked": pile_blocked,
        "support_after": 0.0 if refuse else support,
        "grounded_ratio": grounded_ratio,
        "dropped_ungrounded": dropped_ungrounded,
        "dup_sentence_ratio": (dedup_meta["dropped"] / max(1, dedup_meta["sentences_in"])),
        "refuse_reason": refuse_reason,
        "invalid_citation_ratio": (
            scrub_meta["invalid_citations"]
            / max(1, scrub_meta["invalid_citations"] + scrub_meta["valid_citation_tokens"])
        ),
    }
    return {"answer": polished, "labels": used_labels, "refuse": refuse, "metrics": metrics}


def citation_support_ratio(answer: str, sources: list[str], *, token_min: float = 0.12) -> float:
    """Fraction of contentful sentences grounded in sources (token overlap or 4-gram)."""

    sents = [s.strip() for s in split_sentences(answer or "") if len(s.strip()) >= 16]
    if not sents:
        return 1.0 if (answer or "").strip() else 0.0
    src_blob = _norm(" ".join(sources))
    ok = 0
    for s in sents:
        grounded, _, _ = sentence_is_grounded(s, sources, token_min=token_min)
        if grounded:
            ok += 1
            continue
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
    min_grounded_ratio: float = 0.5,
    sentence_support_token_min: float | None = None,
) -> dict[str, Any]:
    """Hard refuse on fragment/copy/reasoning/continuation; blocking support gate."""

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
            min_grounded_ratio=min_grounded_ratio,
            sentence_support_token_min=sentence_support_token_min,
        )
        answer = polished.get("answer") or answer
        polish_meta = polished.get("metrics") or {}
        citation_labels = set(polished.get("labels") or [])
        if polished.get("refuse"):
            return {
                "ok": True,
                "refuse": True,
                "reasons": ["honest_not_found", polished.get("metrics", {}).get("refuse_reason") or "low_support"],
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
    # Blocking: low support after polish must refuse (no soft pass-through).
    if min_support is not None and sources and support < float(min_support) and len(answer or "") > 40:
        return {
            "ok": True,
            "refuse": True,
            "reasons": [f"low_support:{support:.2f}"],
            "support": support,
            "answer": "не найдено в документах",
            "citation_labels": [],
            "polish": polish_meta,
        }
    return {
        "ok": not reasons,
        "refuse": False,
        "reasons": reasons,
        "soft_reasons": [],
        "support": support,
        "copy_overlap": overlap,
        "answer": answer,
        "citation_labels": sorted(citation_labels),
        "polish": polish_meta,
    }


_BOILERPLATE_LINE = re.compile(
    r"(?i)^\s*("
    r"том\s+\d+\s*→|дата создания|источник\s*:|оглавление|содержание|"
    r"wikisource|навигаци|категори[яи]|автор\s*:|жанр\s*:|опубл\.|"
    r"см\.\s*также|copyright|лицензи|creative commons|"
    r"\[\s*H\s*\]|#\s*автор|#\s*источник"
    r")",
)


def is_boilerplate_text(text: str, *, ratio: float = 0.45) -> bool:
    """Heuristic: high share of nav/meta lines → boilerplate chunk (site-agnostic)."""

    lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip()]
    if not lines:
        return True
    bad = sum(1 for ln in lines if _BOILERPLATE_LINE.search(ln) or len(ln) < 8)
    return (bad / len(lines)) >= ratio


def honest_extractive(
    sources: list[str],
    *,
    chunks: list[Any] | None = None,
    question: str | None = None,
) -> str:
    """Most question-relevant non-boilerplate sentence/paragraph — not first chunk."""

    q = question or ""
    _q_stop = {
        "такой",
        "такая",
        "такое",
        "какие",
        "какой",
        "кто",
        "что",
        "этом",
        "этого",
        "скажи",
        "расскажи",
        "кратко",
        "сравни",
        "изложение",
        "рассказ",
        "роман",
        "повесть",
    }
    q_tokens = [t for t in sorted(_token_set(q)) if len(t) >= 4 and t not in _q_stop]

    def _keep_cand(cand: str) -> bool:
        if len(cand) < 40 or is_boilerplate_text(cand):
            return False
        # Mid-canto poetry often looks like a fragment; keep if query names appear.
        if starts_like_fragment(cand) and not any(t in _norm(cand) for t in q_tokens):
            return False
        return True

    candidates: list[str] = []
    if chunks:
        for ch in chunks:
            raw = (getattr(ch, "text", None) or "").strip()
            if is_boilerplate_text(raw):
                continue
            lines = [ln for ln in raw.splitlines() if ln.strip() and not _BOILERPLATE_LINE.search(ln)]
            while lines and (
                lines[0].lstrip().startswith("#")
                or re.search(r"автор:|источник:|wikisource|произведение|жанр:|^\s*\[H\]", lines[0], flags=re.I)
            ):
                lines.pop(0)
            cand = "\n".join(lines).strip()
            if _keep_cand(cand):
                candidates.append(cand)
    if not candidates and sources:
        for src in sources:
            body = re.sub(r"^\[\d+\].*?\n", "", src, count=1).strip()
            if _keep_cand(body):
                candidates.append(body)
    if not candidates:
        return "не найдено в документах"

    # Pick paragraph/sentence with best lexical overlap to the question
    best = candidates[0]
    best_score = -1.0
    for cand in candidates:
        sents = split_sentences(cand) or [cand]
        for s in sents:
            if len(s) < 30 or _BOILERPLATE_LINE.search(s):
                continue
            sn = _norm(s)
            sc = _token_overlap(q, s) if q else 0.1
            # Boost sentences that contain distinctive query tokens (names, titles)
            for t in q_tokens:
                if t in sn:
                    sc += 0.45
            if 40 <= len(s) <= 320:
                sc += 0.05
            if sc > best_score:
                best_score = sc
                best = s
    # If nothing lexical matched the query name, cut a window around the token
    if q_tokens and best_score < 0.45:
        for cand in candidates:
            sn = _norm(cand)
            for t in q_tokens:
                if t not in sn:
                    continue
                for s in split_sentences(cand) or [cand]:
                    if t in _norm(s) and len(s) >= 24:
                        best = s
                        best_score = 0.9
                        break
                if best_score >= 0.9:
                    break
            if best_score >= 0.9:
                break
    # Multi-name compares («Онегин и Печорин»): stitch one grounded sentence per name
    if len(q_tokens) >= 2:
        parts: list[str] = []
        for t in q_tokens:
            picked = None
            picked_sc = -1.0
            for cand in candidates:
                for s in split_sentences(cand) or [cand]:
                    if len(s) < 24 or t not in _norm(s):
                        continue
                    sc = _token_overlap(q, s) + 0.45
                    if sc > picked_sc:
                        picked_sc = sc
                        picked = s
            if picked:
                frag = clean_answer_text(picked[:240].rstrip())
                if frag and frag not in parts:
                    parts.append(frag)
        if len(parts) >= 2:
            joined = " ".join(parts)[:520].rstrip()
            return f"не удалось сформулировать; фрагмент источника: {joined} [1]"

    snippet = clean_answer_text(best[:420].rstrip())
    if len(snippet) < 30:
        return "не найдено в документах"
    return f"не удалось сформулировать; фрагмент источника: {snippet} [1]"


def source_label_from_filename(
    name: str,
    *,
    preferred_author: str | None = None,
    display_title: str | None = None,
) -> str:
    """Human label for prompts/UI: Russian title — author (no Latin filename stems when avoidable)."""

    from apps.api.services.query_intent import author_display_ru, display_title_for_document

    raw = (name or "").replace("\\", "/").split("/")[-1]
    title = display_title_for_document(filename=raw, work_title=display_title)
    author = author_display_ru(preferred_author)
    if not author:
        base = re.sub(r"\.(txt|pdf|docx)$", "", raw, flags=re.I)
        base = re.sub(r"^classic_", "", base, flags=re.I)
        parts = base.split("_")
        if parts:
            author = author_display_ru(parts[0]) or parts[0]
    if author:
        return f"{title} — {author}"
    return title or raw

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


def strip_trailing_not_found(answer: str) -> str:
    """If a confirmed factual head is followed by «не найдено…», keep the head.

    Otherwise leave refusal intact for validate_answer to record a reason.
    """

    a = (answer or "").strip()
    if not a:
        return a
    # Split on sentence boundary before a not-found clause.
    m = re.search(
        r"(?is)(?<=[.!?…])\s*((?:краткий\s+ответ\s*:\s*)?не\s+найдено\b.*)$"
        r"|^(?P<only>(?:краткий\s+ответ\s*:\s*)?не\s+найдено\b.*)$",
        a,
    )
    if not m:
        # Also: «4400 км. Не найдено в документах.» without relying on lookbehind alone
        m2 = re.search(
            r"(?is)^(?P<head>.+?[.!?…])\s+"
            r"(?:краткий\s+ответ\s*:\s*)?не\s+найдено\b.*$",
            a,
        )
        if not m2:
            return a
        head = (m2.group("head") or "").strip()
        if _peel_head_has_reliable_anchor(head) and "не найдено" not in head.lower():
            return head
        return a
    if m.groupdict().get("only"):
        return a
    head = a[: m.start()].strip()
    if _peel_head_has_reliable_anchor(head) and "не найдено" not in head.lower():
        return head
    return a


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
    # Lone leading digits / list markers (model prefill junk): "1\n\n\nСтолица…"
    a = re.sub(r"(?m)^\s*\d{1,3}\s*(?:[.)])?\s*\n+", "", a, count=1).strip()
    a = _strip_prompt_echo_keep_answer(a)
    a = _drop_outline_meta_sentences(a)
    a = strip_trailing_not_found(a)
    # Short cited/factual head before an explicit «полный ответ» dump — prefer the head
    # only when it has a reliable anchor (year / measure / long enough). Else take full answer.
    full_ans = re.search(
        r"(?is)(?:\n\s*)?(?:полный\s+ответ|развёрнутый\s+ответ|развернутый\s+ответ|"
        r"подробный\s+ответ)\s*[:\-–]",
        a,
    )
    if full_ans and full_ans.start() >= 4:
        head = a[: full_ans.start()].strip()
        tail = a[full_ans.end() :].strip().strip("«»\"'")
        tail = re.split(r"\n\s*\n", tail)[0].strip()
        tail = re.split(r"(?is)\b(?:нужно|теперь|провер|сначала|если бы)\b", tail)[0].strip()
        if _peel_head_has_reliable_anchor(head) and not mostly_non_russian(head):
            return head
        if len(tail) >= 12 and not mostly_non_russian(tail):
            return tail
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
        r"полный\s+ответ|развёрнутый\s+ответ|развернутый\s+ответ|"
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
            # Allow short factual tails («9 мая 1945 года.») as well as long ones
            if len(tail) >= 8 and not mostly_non_russian(tail):
                if len(tail) >= 20 or re.search(r"\d", tail) or re.search(r"\[\d+\]", tail):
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
                r"looking|hmm|okay|the |не пиши|отвечай|полный\s+ответ)",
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


def _echo_head_is_junk(head: str) -> bool:
    """True when the pre-echo span is only a list marker / cites / empty."""

    bare = re.sub(r"\s*\[\d+\]", "", head or "")
    bare = re.sub(r"(?m)^\s*\d{1,3}\s*(?:[.)])?\s*$", "", bare)
    bare = re.sub(r"\s+", " ", bare).strip(" .;:-")
    if not bare:
        return True
    if re.fullmatch(r"\d{1,3}", bare):
        return True
    return not re.search(r"[A-Za-zА-Яа-яЁё]", bare)


def _strip_prompt_echo_keep_answer(answer: str) -> str:
    """If the model echoed the prompt, keep a usable pre-echo head.

    The assistant tail after an echoed turn is untrusted: the echoed «Вопрос»
    may have drifted, and a hallucinated head must not be replaced by later fluff.
    A factual tail is kept only when the pre-echo head is junk (lone digit / cites).
    """

    a = (answer or "").strip()
    if not a:
        return a
    echo = re.search(
        r"(?is)(?:^|\s)(?:user\s*:|вопрос\s*:)",
        a,
    )
    instr = re.search(r"(?is)ответь своими словами|укажи номер выдержки|не копируй", a)
    if echo and instr:
        head = a[: echo.start()].strip()
        if not _echo_head_is_junk(head):
            return head
        m = re.search(r"(?is)(?:^|\n)\s*assistant\s*:?\s*(.*)$", a)
        if m:
            tail = (m.group(1) or "").strip()
            if len(tail) >= 8 and re.search(r"[А-Яа-яЁё]", tail):
                return tail
        return head
    m = re.search(r"(?is)(?:^|\n)\s*assistant\s*:?\s*(.*)$", a)
    if m:
        tail = (m.group(1) or "").strip()
        head = a[: m.start()].strip()
        if _echo_head_is_junk(head) and len(tail) >= 8 and re.search(r"[А-Яа-яЁё]", tail):
            return tail
    return a


def _drop_outline_meta_sentences(answer: str) -> str:
    """Drop LLM outline tails like «Сравнение: не найдено» / «Список: …»."""

    a = (answer or "").strip()
    if not a:
        return a
    parts = split_sentences(a)
    if len(parts) <= 1:
        return a
    kept = [
        p
        for p in parts
        if not re.match(r"(?is)^(сравнение|список|итог|примечание)\s*:", p.strip())
    ]
    if kept and len(kept) < len(parts):
        return " ".join(kept).strip()
    return a


def is_degenerate_generation(answer: str) -> bool:
    """True when the model produced no usable factual answer (digit/cite/prompt echo)."""

    a = post_filter_answer(answer or "")
    bare = re.sub(r"\s*\[\d+\]", "", a)
    bare = re.sub(r"\s+", " ", bare).strip(" .;:-")
    if not bare:
        return True
    if re.fullmatch(r"\d{1,3}", bare):
        return True
    if not re.search(r"[A-Za-zА-Яа-яЁё]", bare):
        return True
    # Instruction echo leftover with no independent claim.
    if re.search(r"(?is)ответь своими словами|укажи номер выдержки", bare) and len(bare) < 220:
        return True
    return False


def _peel_head_has_reliable_anchor(head: str) -> bool:
    """True when a short pre-«Полный ответ» head is safe to keep alone."""

    h = re.sub(r"\s*\[\d+\]", "", head or "").strip()
    if not h or mostly_non_russian(h):
        return False
    if len(h) >= 40:
        return True
    # 4-digit year / long id
    if re.search(r"\b\d{4,}\b", h):
        return True
    # Number of any length with a unit / measure word («74 км», «3 %», «12 лет»)
    if re.search(
        r"(?i)\b\d+(?:[.,]\d+)?\s*(?:"
        r"км|м|см|мм|кг|г|т|%|процент\w*|год\w*|лет|сутк\w*|час\w*|мин\w*|"
        r"сек\w*|чел\.?|тыс\.?|млн\.?|млрд\.?|руб\.?|usd|eur"
        r")\b",
        h,
    ):
        return True
    # Longer prose head with a citation marker left in original
    if len(h) >= 20 and re.search(r"\[\d+\]", head or ""):
        return True
    return False


def strip_leading_step_marker(answer: str) -> str:
    """Drop a leaked round/step index such as ``1\\n\\n`` or ``1 `` before prose."""

    a = answer or ""
    a = re.sub(r"^\s*\d{1,2}\s*(?:\r?\n\s*)+", "", a)
    # After whitespace collapse the same leak is a lone leading index before a capital.
    a = re.sub(r"^\s*\d{1,2}\s+(?=[A-ZА-ЯЁ«\"])", "", a)
    return a


def post_filter_answer(answer: str) -> str:
    """Strip role leaks, think tags leftovers, and English meta-reasoning blocks."""

    a = strip_leading_step_marker(answer)
    a = clean_answer_text(a)
    a = strip_leading_step_marker(a)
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
    head = _norm(re.sub(r"\s*\[\d+\]", "", a))[:80]
    if len(head) < 25:
        return False
    # Short self-contained factual spans quoted from a source are answers, not mid-paragraph continuations.
    if _is_short_factual_span(head) and len(head) <= 96:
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


def _is_short_factual_span(text: str) -> bool:
    """Brief extractive answers (date / measure / name) — not a prompt dump."""

    t = (text or "").strip()
    if not t or len(t) > 96:
        return False
    if re.search(r"\d", t):
        return True
    # Capitalized / proper-name heavy short span (RU/EN)
    caps = re.findall(r"\b[A-ZА-ЯЁ][\wа-яёA-ZА-ЯЁ\-]{2,}\b", t)
    return len(caps) >= 1 and len(t.split()) <= 12


def copies_prompt_or_sources(answer: str, prompt: str, sources: list[str], *, ngram: int = 8, ratio: float = 0.35) -> bool:
    an = _norm(re.sub(r"\s*\[\d+\]", "", answer or ""))
    if not an or len(an) < 20:
        return False
    if "вопрос:" in an and "источники:" in an:
        return True
    # Short fact copied from a source (date/name/measure) is grounded extractive,
    # not a prompt/source dump — do not refuse solely for containment.
    short_fact = _is_short_factual_span(an)
    if not short_fact and ngram_overlap_ratio(an, sources, n=min(ngram, 6)) >= ratio:
        return True
    for src in sources[:3]:
        # Strip leading [n] cite whether or not a newline follows (UI sources are often one line).
        body_full = _norm(re.sub(r"^\[\d+\]\s*", "", src, count=1)).rstrip(" .")
        body_head = body_full[:180]
        an_bare = an.rstrip(" .")
        if len(body_full) >= 40 and (
            body_head in an or an_bare in body_full or an_bare == body_full
        ):
            if short_fact and (an_bare in body_full or an_bare == body_full):
                continue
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
    raw = [p.strip() for p in parts if p and p.strip()]
    # «1. Факт…» must stay one sentence: a lone «1.» is not a grounded claim.
    numbered: list[str] = []
    i = 0
    while i < len(raw):
        if re.fullmatch(r"\d{1,2}[.)]", raw[i]) and i + 1 < len(raw):
            numbered.append(f"{raw[i]} {raw[i + 1]}")
            i += 2
            continue
        numbered.append(raw[i])
        i += 1
    # «А. П. Фамилия» — a single capital + period is an initial, not a sentence end.
    merged: list[str] = []
    for part in numbered:
        if (
            merged
            and re.search(r"(?:^|[\s«\"(])[A-ZА-ЯЁ]\.$", merged[-1])
            and re.match(r"[A-ZА-ЯЁ]", part)
        ):
            merged[-1] = f"{merged[-1]} {part}"
            continue
        merged.append(part)
    return merged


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
    """Body used for grounding/evidence: keep the title/label line, drop only [n].

    Packed excerpts are ``[k] label\\nbody``. The label often carries the work title
    or statute number that article text omits; stripping the whole first line
    made evidence_gate miss those identifiers.
    """

    s = src or ""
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


def _content_stems(text: str) -> list[str]:
    """Content stems for RU paraphrase grounding (shared stem_ru from text_entities)."""
    from apps.api.services.text_entities import stem_ru

    raw = re.findall(r"[\wа-яё]{3,}", _norm(text), flags=re.UNICODE)
    stop = {
        "это", "как", "что", "для", "или", "при", "без", "над", "под", "про",
        "кто", "где", "чем", "есть", "был", "была", "были", "этот", "эта", "эти",
        "того", "том", "также", "только", "можно", "нужно", "согласно",
        "документам", "источнику", "источникам", "выдержке", "the", "and", "for",
    }
    out: list[str] = []
    for t in raw:
        if t in stop or len(t) < 3:
            continue
        out.append(stem_ru(t))
    return out


_THOUSANDS_NUM_RE = re.compile(
    r"(?<!\d)\d{1,3}(?:[ \u00a0\u202f]\d{3})+(?:[.,]\d+)?(?!\d)"
)


def extract_sentence_numbers(text: str) -> list[str]:
    """Numbers in a sentence; spaced thousands stay one token («4 400» → «4400»)."""

    body = text or ""
    spans: list[tuple[int, int]] = []
    out: list[str] = []
    for m in _THOUSANDS_NUM_RE.finditer(body):
        raw = m.group(0)
        compact = re.sub(r"\D", "", raw.split(",")[0].split(".")[0])
        if compact:
            out.append(compact)
            spans.append(m.span())
    for m in re.finditer(r"\b\d+(?:[.,]\d+)?\b", body):
        if any(start <= m.start() < end for start, end in spans):
            continue
        out.append(m.group(0).replace(",", "."))
    return out


def _strict_entities(sent: str) -> list[str]:
    """Numbers and mid-sentence Capitalized tokens that must appear in sources."""
    body = sent or ""
    ents: list[str] = []
    for num in extract_sentence_numbers(body):
        ents.append(num)
    for m in re.finditer(r"(?<![.!?…]\s)(?<!^)\b([A-ZА-ЯЁ][\wа-яёA-ZА-ЯЁ\-]{2,})\b", body):
        tok = m.group(1)
        # Skip pure Latin ALLCAPS units (VAT/RUB) — digits carry the claim cross-lang.
        if re.fullmatch(r"[A-Z]{2,}", tok):
            continue
        ents.append(tok)
    # Cyrillic abbreviations only
    for m in re.finditer(r"\b([А-ЯЁ]{2,})\b", body):
        ents.append(m.group(1))
    return ents


def _entity_in_source(ent: str, src_blob: str) -> bool:
    from apps.api.services.text_entities import stem_ru

    e = _norm(ent)
    if not e:
        return True
    if e in src_blob:
        return True
    digits = re.sub(r"\D", "", e)
    # Pure / mostly-numeric tokens: whole-number match only (no digit-soup substring).
    # «299» must not pass because «12995» appears somewhere in the blob.
    if digits and len(digits) >= 2 and not re.search(r"[a-zа-яё]", e):
        if digit_in_text(digits, src_blob):
            return True
        # Spaced thousands («49 990», «299 792») — compare compact digit runs.
        if len(digits) >= 4:
            src_compact = re.sub(r"\D", "", src_blob)
            if re.search(rf"(?<!\d){re.escape(digits)}(?!\d)", src_compact):
                return True
            if digit_in_text(digits, re.sub(r"\s+", "", src_blob)):
                return True
        return False
    # Multi-word / initialed names: match on surname-like tokens (stemmed).
    parts = [p for p in re.findall(r"[a-zа-яё]{2,}", e, flags=re.UNICODE) if p]
    # Drop single-letter initials noise already removed by {2,}; keep longer stems.
    src_stems = {stem_ru(t) for t in re.findall(r"[\wа-яё]{3,}", src_blob, flags=re.UNICODE)}
    for part in parts:
        st = stem_ru(part)
        if len(st) >= 4 and (st in src_blob or st in src_stems):
            return True
        if len(part) >= 4 and part in src_blob:
            return True
    st = stem_ru(e)
    if len(st) >= 3 and (st in src_blob or st in src_stems):
        return True
    # Proper-name cases: Иваном/Петровым vs Иван/Петров — prefix ≥4 chars
    if len(e) >= 4:
        pref = e[: max(4, len(e) - 3)]
        if pref in src_blob:
            return True
        for tok in re.findall(r"[\wа-яё]{3,}", src_blob, flags=re.UNICODE):
            if tok.startswith(pref[:4]) or e.startswith(tok[:4]):
                return True
            if stem_ru(tok) == st and len(st) >= 4:
                return True
    return False


def _literal_digit_in_sources(num: str, sources: list[str]) -> list[int]:
    """1-based source indices where ``num`` appears as its own number token."""

    hits: list[int] = []
    for i, src in enumerate(sources, start=1):
        if digit_in_text(num, _source_body(src)):
            hits.append(i)
    return hits


_CLAIM_NUMBER_RE = re.compile(
    r"(?<!\d)"
    r"("
    r"\d{1,3}(?:[ \u00a0\u202f]\d{3})+(?:[.,]\d+)?"  # 299 792,458 / 49 990
    r"|\d{4,}(?:[.,]\d+)?"  # 1671 / 215000 / 1935
    r"|\d{3}(?:[.,]\d+)"  # 2.54-style measures with decimals (3+ int digits)
    r"|\d{2,3}(?=\s*(?:миллион|млн|миллиард|млрд|тысяч|тыс\.?|руб))"  # 100 миллионов
    r")"
    r"(?!\d)"
)


def extract_claim_numbers(text: str) -> list[str]:
    """Distinctive numbers from an answer, including spaced thousands.

    Returns compact digit strings (fractional part dropped) for grounding checks.
    Short 1–2 digit codes are ignored here — they are too ambiguous alone.
    """

    out: list[str] = []
    seen: set[str] = set()
    for m in _CLAIM_NUMBER_RE.finditer(text or ""):
        raw = m.group(1)
        if "," in raw or "." in raw:
            head, frac_part = re.split(r"[.,]", raw, maxsplit=1)
            compact = re.sub(r"\D", "", head)
            frac = re.sub(r"\D", "", frac_part)
            # Long significands (e.g. 299792458) keep fractional digits.
            if len(compact) + len(frac) >= 6:
                compact = compact + frac
        else:
            compact = re.sub(r"\D", "", raw)
        if len(compact) < 2:
            continue
        if len(compact) < 3 and not re.search(
            rf"{re.escape(compact)}\s*(?:миллион|млн|миллиард|млрд|тысяч|тыс\.?|руб)",
            text or "",
            flags=re.I,
        ):
            continue
        if compact not in seen:
            seen.add(compact)
            out.append(compact)
    return out


def claim_number_in_sources(num: str, sources: list[str]) -> bool:
    """True when compact claim digits appear as a whole number in some source."""

    if not num or not sources:
        return False
    for src in sources:
        body = _source_body(src)
        if _entity_in_source(num, _norm(body)):
            return True
        if digit_in_text(num, body):
            return True
    return False


_ARITH_ASK_RE = re.compile(
    r"(?i)разниц|разност|расхожден|на\s+сколько|итого|сумм|всего|остаток|долг|больше|меньше"
)
_SOURCE_VALUE_RE = re.compile(
    r"(?<!\d)(?:\d{1,3}(?:[ \u00a0\u202f]\d{3})+|\d+)(?:[.,]\d+)?(?!\d)"
)


def source_numeric_values(sources: list[str]) -> list[float]:
    """Numeric values that literally occur in source texts."""

    vals: list[float] = []
    for src in sources or []:
        body = _source_body(src)
        for m in _SOURCE_VALUE_RE.finditer(body):
            raw = (
                m.group(0)
                .replace("\u00a0", "")
                .replace("\u202f", "")
                .replace(" ", "")
                .replace(",", ".")
            )
            try:
                vals.append(float(raw))
            except ValueError:
                continue
    return vals


def arithmetic_claim_supported(num: str, question: str | None, sources: list[str]) -> bool:
    """True when an asked difference or sum equals a pair of source numbers."""

    if not num or not _ARITH_ASK_RE.search(question or ""):
        return False
    try:
        target = float(str(num).replace(",", "."))
    except ValueError:
        return False
    vals = source_numeric_values(sources)
    for i, left in enumerate(vals):
        for right in vals[i + 1 :]:
            if abs(abs(left - right) - target) <= 1e-6 or abs((left + right) - target) <= 1e-6:
                return True
    return False


_MONEY_CLAIM_RE = re.compile(
    r"(?<!\d)(\d{1,3}(?:[ \u00a0\u202f]\d{3})+|\d{2,})"
    r"\s*(миллион\w*|млн\.?|миллиард\w*|млрд\.?|тысяч\w*|тыс\.?)?"
    r"\s*(руб\w*|₽|usd|eur)?",
    re.I,
)


def unsupported_money_claims(answer: str, sources: list[str]) -> list[str]:
    """Money amounts in the answer must appear with the same scale in sources."""

    blob = " ".join(_source_body(s) for s in sources)
    bn = _norm(blob)
    missing: list[str] = []
    for m in _MONEY_CLAIM_RE.finditer(answer or ""):
        num, scale, cur = m.group(1), m.group(2), m.group(3)
        if not scale and not cur:
            continue
        compact = re.sub(r"\D", "", num)
        if not compact:
            continue
        scale_ok = True
        if scale:
            st = _norm(scale)[:4]
            scale_ok = st in bn or any(
                tok.startswith(st) for tok in re.findall(r"[а-яё]{3,}", bn)
            )
        num_ok = digit_in_text(compact, blob) or claim_number_in_sources(compact, sources)
        if not num_ok:
            compact_blob = re.sub(r"\D", "", blob)
            num_ok = bool(re.search(rf"(?<!\d){re.escape(compact)}(?!\d)", compact_blob))
        if not (num_ok and scale_ok):
            missing.append(compact)
    return missing


def _spaced_digit_in_sources(num: str, sources: list[str]) -> bool:
    compact = re.sub(r"\D", "", num or "")
    if len(compact) < 2:
        return False
    for src in sources:
        blob = _source_body(src)
        compact_blob = re.sub(r"\D", "", blob)
        if re.search(rf"(?<!\d){re.escape(compact)}(?!\d)", compact_blob):
            return True
    return False


def _short_numeric_support(body: str, src_blob: str) -> bool:
    stems = _content_stems(body)
    src_stems = set(_content_stems(src_blob))
    if any(s in src_stems for s in stems):
        return True
    for ent in _strict_entities(body):
        if _entity_in_source(ent, src_blob) or _stem_or_abbrev_in_source(ent, src_blob):
            return True
    units = re.findall(
        r"\b(?:км|мм|см|кг|мг|руб|год|года|лет|метр|метра|метров|процент|%)\b",
        _norm(body),
    )
    return any(u in src_blob for u in units)


def _stem_or_abbrev_in_source(ent: str, src_blob: str) -> bool:
    from apps.api.services.text_entities import stem_ru

    e = _norm(ent)
    if not e:
        return False
    st = stem_ru(e)
    if len(st) >= 3 and (st in src_blob or st in {_norm(t) for t in src_blob.split()}):
        return True
    src_stems = {stem_ru(t) for t in re.findall(r"[\wа-яё]{3,}", src_blob, flags=re.UNICODE)}
    if st and st in src_stems:
        return True
    compact = re.sub(r"[^a-zа-яё0-9]", "", e)
    if len(compact) >= 2 and compact in re.sub(r"[^a-zа-яё0-9]", "", src_blob):
        return True
    return False


def _entity_mentioned_in_question(ent: str, question: str | None) -> bool:
    from apps.api.services.text_entities import stem_ru

    if not question or not ent:
        return False
    q = _norm(question)
    e = _norm(ent)
    if e and e in q:
        return True
    st = stem_ru(e)
    if len(st) >= 4 and st in q:
        return True
    q_stems = {stem_ru(t) for t in re.findall(r"[\wа-яё]{3,}", q, flags=re.UNICODE)}
    return bool(st) and st in q_stems


def sentence_is_grounded(
    sent: str,
    sources: list[str],
    *,
    token_min: float,
    question: str | None = None,
) -> tuple[bool, float, list[int]]:
    """Return (grounded?, best_overlap, supporting_source_indices 1-based).

    RU stem overlap accepts paraphrase; numbers/proper names must match strictly.
    Exact 4-gram remains a strong positive signal but is not the only path.
    Brief numeric answers («1905 год», «74 км») pass when the number is literal in sources.
    """

    body = re.sub(r"\s*\[\d+\]", "", sent).strip()
    body = re.sub(r"(?i)\bссылка\.?\b", "", body).strip(" ;")
    # Numbered / dashed list markers are not claim numbers.
    body = re.sub(r"^\s*(?:\d{1,2}[.)]|[-–—*•])\s+", "", body).strip()
    if len(body) < 2:
        return False, 0.0, []
    src_blob = _norm(" ".join(_source_body(s) for s in sources))
    nums = extract_sentence_numbers(body)
    # Any-length number that literally appears in sources counts as a digit anchor.
    literal_digit_hits = [
        n
        for n in nums
        if _literal_digit_in_sources(n, sources)
        or _literal_digit_in_sources(re.sub(r"\D", "", n), sources)
        or _spaced_digit_in_sources(n, sources)
    ]
    strong_digit_hits = [
        n for n in nums if len(re.sub(r"\D", "", n)) >= 4 and _entity_in_source(n, src_blob)
    ]
    digit_anchor_hits = list(dict.fromkeys(literal_digit_hits + strong_digit_hits))
    unconfirmed_nums = [
        n
        for n in nums
        if n not in digit_anchor_hits
        and not _entity_in_source(n, src_blob)
        and not _literal_digit_in_sources(n, sources)
        and not _spaced_digit_in_sources(n, sources)
    ]
    # Short factual answers: number (+ optional unit/noun) attested in sources.
    # Brief claims up to 56 chars / 7 words pass when every number is attested and
    # a content stem, entity, or unit also matches the sources.
    short_numeric = bool(digit_anchor_hits) and not unconfirmed_nums and (
        len(body) < 16
        or (
            len(body) <= 56
            and len(body.split()) <= 7
            and _short_numeric_support(body, src_blob)
        )
    )
    if short_numeric:
        scored_short: list[tuple[float, int]] = []
        seen: set[int] = set()
        for n in digit_anchor_hits:
            for i in _literal_digit_in_sources(n, sources) or _literal_digit_in_sources(
                re.sub(r"\D", "", n), sources
            ):
                if i not in seen:
                    seen.add(i)
                    scored_short.append((1.0, i))
            if not scored_short:
                for i, src in enumerate(sources, start=1):
                    sb = _source_body(src)
                    if (
                        _entity_in_source(n, _norm(sb)) or _spaced_digit_in_sources(n, [sb])
                    ) and i not in seen:
                        seen.add(i)
                        scored_short.append((1.0, i))
        if scored_short:
            return True, 1.0, [i for _ov, i in scored_short]
        return False, 0.0, []
    # Ultra-short name answers («Рейкьявик», «Игорь Звонарёв») without digits.
    # Do not use this path for multi-entity claim sentences (one grounded name
    # must not green-light an ungrounded title/claim beside it).
    if len(body) < 40 and not nums and len(body.split()) <= 4:
        name_hits: list[int] = []
        candidates = _answer_name_candidates(body) or _strict_entities(body)
        if candidates and all(
            _entity_in_source(ent, src_blob) or _name_entity_in_source(ent, src_blob)
            for ent in candidates
        ):
            for ent in candidates:
                for i, src in enumerate(sources, start=1):
                    sb = _norm(_source_body(src))
                    if _name_entity_in_source(ent, sb) or _entity_in_source(ent, sb):
                        if i not in name_hits:
                            name_hits.append(i)
        if name_hits:
            return True, 1.0, name_hits
    if len(body) < 12:
        return False, 0.0, []
    confirmed_fact = bool(digit_anchor_hits) or _short_numeric_support(body, src_blob)
    for ent in _strict_entities(body):
        if _entity_in_source(ent, src_blob) or _stem_or_abbrev_in_source(ent, src_blob):
            continue
        # A capitalized word copied from the question must not drop a sentence
        # that already carries a source-attested fact.
        if confirmed_fact and _entity_mentioned_in_question(ent, question):
            continue
        if re.fullmatch(r"\d+(?:[.,]\d+)?", ent or "") and arithmetic_claim_supported(
            re.sub(r"\D", "", ent), question, sources
        ):
            continue
        return False, 0.0, []
    for num in nums:
        compact = re.sub(r"\D", "", num)
        if (
            not _entity_in_source(num, src_blob)
            and not _literal_digit_in_sources(num, sources)
            and not _spaced_digit_in_sources(num, sources)
            and not arithmetic_claim_supported(compact or num, question, sources)
        ):
            return False, 0.0, []

    stems = _content_stems(body)
    src_stems = set(_content_stems(src_blob))
    stem_hit = (sum(1 for s in stems if s in src_stems) / max(1, len(stems))) if stems else 0.0

    words = re.findall(r"[\wа-яё]{4,}", _norm(body), flags=re.UNICODE)
    has_4gram = False
    if len(words) >= 4:
        for i in range(len(words) - 3):
            if " ".join(words[i : i + 4]) in src_blob:
                has_4gram = True
                break
    elif len(words) >= 2:
        has_4gram = " ".join(words) in src_blob
    strong_digits = digit_anchor_hits
    digit_grounded = len(strong_digits) >= 1 and (
        _token_overlap(body, src_blob) >= max(0.08, token_min * 0.5) or len(body) < 40
    )
    # ≥~28% content stems in sources ≈ paraphrase OK (principle, not question-tuned)
    stem_grounded = stem_hit >= max(0.28, float(token_min))
    scored: list[tuple[float, int]] = []
    for i, src in enumerate(sources, start=1):
        sb = _source_body(src)
        ov = _token_overlap(body, sb)
        sst = set(_content_stems(sb))
        st_ov = (sum(1 for s in stems if s in sst) / max(1, len(stems))) if stems and sst else 0.0
        score = max(ov, st_ov)
        if score >= token_min * 0.7 or (digit_grounded and ov >= token_min * 0.35) or st_ov >= 0.28:
            scored.append((score, i))
        elif digit_grounded and (
            any(digit_in_text(n, sb) for n in strong_digits)
            or any(_entity_in_source(n, _norm(sb)) for n in strong_digits)
        ):
            scored.append((max(score, 0.5), i))
    scored.sort(key=lambda t: (-t[0], t[1]))
    if not scored or not (has_4gram or digit_grounded or stem_grounded):
        return False, (scored[0][0] if scored else stem_hit), []
    return True, scored[0][0], [i for _ov, i in scored]


_AGENT_NAME_QUESTION_RE = re.compile(
    r"(?is)(?:^|\b)(?:"
    r"кто|кем|кого|кому|"
    r"чь[еёяюих]|чей|чья|чьё|"
    r"как\s+зовут|как\s+звали|как\s+называ(?:ет|л|ют)\w*\s+(?:его|её|ее|их)|"
    r"изобр[её]л\w*|открыл\w*|основал\w*|написала?\w*|сочинил\w*|"
    r"создал\w*|придумал\w*|руководил\w*|возглавил\w*|автор\w*"
    r")\b"
)

_NAME_STOP = {
    "это", "также", "таким", "образом", "согласно", "документам", "источнику",
    "выдержке", "ссылка", "ответ", "полный", "вопрос", "однако", "поэтому",
    "планета", "планету", "планеты", "телескоп", "астроном", "год", "года",
    "документ", "источник", "время", "помощь", "системе", "система",
}


def question_asks_agent_or_name(question: str) -> bool:
    """True when the question asks for an agent / proper name (кто, изобрёл, …)."""

    q = (question or "").strip()
    if not q:
        return False
    return bool(_AGENT_NAME_QUESTION_RE.search(q))


def _answer_name_candidates(answer: str) -> list[str]:
    """Strict name/entity tokens from the answer (Capitals, multiword, initials, ALLCAPS)."""

    body = re.sub(r"\s*\[\d+\]", "", answer or "")
    body = re.sub(r"(?i)\bссылка\.?\b", "", body)
    out: list[str] = []
    seen: set[str] = set()

    def _add(tok: str) -> None:
        tok = (tok or "").strip(" .,;:«»\"'")
        low = _norm(tok)
        if not tok or low in _NAME_STOP or len(tok) < 2:
            return
        if low not in seen:
            seen.add(low)
            out.append(tok)

    # Initial + surname: «У. Гершель», «М. В. Ломоносов»
    for m in re.finditer(
        r"\b((?:[A-ZА-ЯЁ]\.\s*){1,3}[A-ZА-ЯЁ][\wа-яёA-ZА-ЯЁ\-]{2,})\b",
        body,
    ):
        _add(m.group(1))
        # Also expose bare surname for stem match against oblique cases in sources.
        parts = m.group(1).replace(".", " ").split()
        if parts:
            _add(parts[-1])
    # Multi-word Capitalized spans: «Александр Белл», «Пётр Северный»
    for m in re.finditer(
        r"\b([A-ZА-ЯЁ][\wа-яёA-ZА-ЯЁ\-]{1,}(?:\s+[A-ZА-ЯЁ][\wа-яёA-ZА-ЯЁ\-]{1,}){0,3})\b",
        body,
    ):
        _add(m.group(1))
        parts = m.group(1).split()
        if len(parts) >= 2:
            _add(parts[-1])
    for m in re.finditer(r"\b([А-ЯЁ]{2,})\b", body):
        _add(m.group(1))
    return out


def _name_entity_in_source(ent: str, src_blob: str) -> bool:
    """Stricter than ``_entity_in_source`` for person/agent names (cases + initials).

    Avoids loose 4-char prefixes that match verbs («Открытие»↔«открыл»).
    """

    from apps.api.services.text_entities import stem_ru

    e = _norm(ent)
    if not e or len(e) < 2:
        return False
    if e in src_blob:
        return True
    parts = [p for p in re.findall(r"[a-zа-яё]{3,}", e, flags=re.UNICODE)]
    src_toks = re.findall(r"[\wа-яё]{3,}", src_blob, flags=re.UNICODE)
    src_stems = {stem_ru(t) for t in src_toks}
    for part in parts:
        st = stem_ru(part)
        if len(st) < 4:
            continue
        if st in src_blob or st in src_stems:
            return True
        # Oblique cases: Гершелем ↔ Гершель — shared stem or long shared prefix
        for tok in src_toks:
            tst = stem_ru(tok)
            if st == tst:
                return True
            if len(st) >= 5 and len(tst) >= 5 and (st.startswith(tst) or tst.startswith(st)):
                return True
    return False


_LOCATIVE_PREP_RE = re.compile(
    r"(?i)\b(?:в|во|из|между|по|на|к|от|под|над|через|около|внутри)\s+"
    r"([A-ZА-ЯЁ][\wа-яёA-ZА-ЯЁ\-]{1,})\b"
)


def _locative_singleton_names(answer: str) -> set[str]:
    body = re.sub(r"\s*\[\d+\]", "", answer or "")
    return {_norm(m.group(1)) for m in _LOCATIVE_PREP_RE.finditer(body)}


def _source_has_capitalized_stem(ent: str, sources: list[str]) -> bool:
    from apps.api.services.text_entities import stem_ru

    st = stem_ru(_norm(ent))
    if len(st) < 3:
        return False
    for src in sources:
        for tok in re.findall(r"\b[A-ZА-ЯЁ][\wа-яёA-ZА-ЯЁ\-]{2,}\b", _source_body(src)):
            if stem_ru(_norm(tok)) == st or _norm(tok).startswith(st):
                return True
    return False


def _is_person_or_org_candidate(ent: str, locative: set[str], sources: list[str]) -> bool:
    raw = (ent or "").strip()
    if not raw:
        return False
    if re.search(r"(?:[A-ZА-ЯЁ]\.\s*)+[A-ZА-ЯЁ]", raw):
        return True
    parts = raw.split()
    if len(parts) >= 2:
        return True
    if _norm(raw) in locative:
        return False
    # Single token counts only when sources attest it as a capitalized name.
    return _source_has_capitalized_stem(raw, sources)


def answer_has_grounded_agent_entity(answer: str, sources: list[str]) -> bool:
    """At least one strict name/entity in the answer is attested in sources."""

    if not (answer or "").strip() or not sources:
        return False
    src_blob = _norm(" ".join(_source_body(s) for s in sources))
    locative = _locative_singleton_names(answer)
    for ent in _answer_name_candidates(answer):
        if not _is_person_or_org_candidate(ent, locative, sources):
            continue
        if _name_entity_in_source(ent, src_blob):
            return True
    return False


def agent_focus_gate_ok(question: str | None, answer: str, sources: list[str]) -> bool:
    """If question asks who/name, require a source-grounded name in the answer."""

    if not question or not question_asks_agent_or_name(question):
        return True
    return answer_has_grounded_agent_entity(answer, sources)


_GENERAL_KNOWLEDGE_MARK = " (из общих знаний, без источника)"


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
    allow_general_knowledge: bool = False,
    question: str | None = None,
) -> dict[str, Any]:
    """
    Scrub invalid cites; drop ungrounded sentences; keep ≤max_per_sentence valid cites.
    If grounded ratio < min_grounded_ratio or support < min_support → refuse.
    With allow_general_knowledge: ungrounded sentences kept with an explicit mark.
    Optional ``question``: refuse when cited evidence lacks asked digit anchors
    (model/version) or measurable attribute stems.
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
    drop_reasons: dict[str, int] = {}
    general_marked = 0
    used_labels: set[int] = set()
    pile_blocked = 0
    for sent in split_sentences(deduped):
        marked = [int(x) for x in re.findall(r"\[(\d+)\]", sent) if x.isdigit()]
        marked = [m for m in marked if 1 <= m <= max_label]
        body_only = re.sub(r"\s*\[\d+\]", "", sent).strip()
        body_only = re.sub(r"(?i)\bссылка\.?\b", "", body_only).strip()
        body_only = re.sub(r"^\s*(?:\d{1,2}[.)]|[-–—*•])\s+", "", body_only).strip()
        # Trim trailing separators but keep sentence-final .!? so later
        # citation_support_ratio can still split (was: strip(" .;") → amalgam).
        body_only = body_only.rstrip(" ;,")
        # Allow brief numeric answers («74 км», «1612 год»); keep 8+ for prose.
        min_body = 4 if re.search(r"\d", body_only) else 8
        if not body_only or len(body_only) < min_body:
            continue
        grounded, _best, support_ids = sentence_is_grounded(
            body_only, bodies, token_min=tok_min, question=question
        )
        if not grounded:
            drop_reasons[_drop_reason(body_only, bodies)] = (
                drop_reasons.get(_drop_reason(body_only, bodies), 0) + 1
            )
            if allow_general_knowledge:
                if _GENERAL_KNOWLEDGE_MARK not in body_only:
                    body_only = body_only.rstrip(". ") + _GENERAL_KNOWLEDGE_MARK
                out_sents.append(body_only)
                general_marked += 1
            else:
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
        if body_only and body_only[-1] not in ".!?…":
            body_only = body_only + "."
        cite = "".join(f" [{i}]" for i in chosen)
        out_sents.append(body_only + cite)

    polished = " ".join(out_sents).strip()
    grounded_only = max(0, len(out_sents) - general_marked)
    total_considered = grounded_only + dropped_ungrounded + general_marked
    grounded_ratio = (grounded_only / total_considered) if total_considered else 0.0
    support = citation_support_ratio(polished, sources) if sources and polished else 0.0
    # Load-bearing numbers in the raw answer that never appear in sources → hard refuse
    # (partial keep of other sentences would still ship a hallucinated date/amount).
    # Use claim extractor so «299 792,458» is one claim, not three weak 3-digit tokens.
    claim_nums = extract_claim_numbers(cleaned)
    halluc_nums = [n for n in claim_nums if not claim_number_in_sources(n, sources)]
    halluc_nums.extend(n for n in unsupported_money_claims(cleaned, sources) if n not in halluc_nums)
    halluc_nums = [
        n for n in halluc_nums if not arithmetic_claim_supported(n, question, sources)
    ]
    refuse = False
    refuse_reason = None
    # Surviving polished text is already ungrounded-peeled; a low ratio only means
    # the model added fluff that we dropped — keep the grounded remainder when it
    # still has cites (or a short digit/name fact).
    peeled_ok = bool(
        polished
        and grounded_only > 0
        and (
            used_labels
            or bool(extract_claim_numbers(polished))
            or answer_has_grounded_agent_entity(polished, sources)
        )
    )
    if halluc_nums and not allow_general_knowledge:
        refuse = True
        refuse_reason = f"hallucinated_number:{halluc_nums[0]}"
        polished = "не найдено в документах"
    elif not polished:
        refuse = True
        refuse_reason = "no_grounded_sentences"
        polished = "не найдено в документах"
    elif allow_general_knowledge and (grounded_only > 0 or general_marked > 0):
        refuse = False
    elif (
        min_grounded_ratio is not None
        and grounded_ratio < float(min_grounded_ratio)
        and not peeled_ok
    ):
        refuse = True
        refuse_reason = f"grounded_ratio:{grounded_ratio:.2f}"
        polished = "не найдено в документах"
    elif (
        min_support is not None
        and support < float(min_support)
        # Paraphrased literary answers often keep grounded sentences + cites while
        # citation_support_ratio under-scores; do not refuse solely on support_after
        # when grounded_ratio already cleared the bar and at least one cite remains.
        and not (
            (grounded_ratio >= float(min_grounded_ratio or 0.5) or peeled_ok)
            and used_labels
        )
    ):
        refuse = True
        refuse_reason = f"support_after:{support:.2f}"
        polished = "не найдено в документах"

    # Question-scoped checks on *cited* evidence (or all sources if no labels).
    if not refuse and question and not allow_general_knowledge and polished:
        cited_parts: list[str] = []
        if used_labels:
            for i in sorted(used_labels):
                if 1 <= i <= len(sources):
                    cited_parts.append(_source_body(sources[i - 1]))
        cited_blob = " ".join(cited_parts) if cited_parts else " ".join(
            _source_body(s) for s in sources
        )
        digit_miss = missing_digit_anchors(question, cited_blob)
        attr_miss = attribute_evidence_missing(question, cited_blob)
        if digit_miss:
            refuse = True
            refuse_reason = f"digit_anchor_mismatch:{digit_miss[0]}"
            polished = "не найдено в документах"
        elif attr_miss:
            refuse = True
            refuse_reason = f"missing_attribute:{attr_miss[0]}"
            polished = "не найдено в документах"
        elif measure_subject_unsupported(
            question, polished, cited_blob, sources_blob=" ".join(_source_body(s) for s in sources)
        ):
            # A number from the same document must still name the asked measure subject.
            refuse = True
            refuse_reason = "measure_subject_mismatch"
            polished = "не найдено в документах"
        elif not agent_focus_gate_ok(question, polished, sources):
            # Who/name questions must ship at least one source-grounded proper entity.
            refuse = True
            refuse_reason = "agent_focus_no_name"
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
        "drop_reasons": dict(drop_reasons),
        "general_knowledge_marked": general_marked,
        "dup_sentence_ratio": (dedup_meta["dropped"] / max(1, dedup_meta["sentences_in"])),
        "refuse_reason": refuse_reason,
        "invalid_citation_ratio": (
            scrub_meta["invalid_citations"]
            / max(1, scrub_meta["invalid_citations"] + scrub_meta["valid_citation_tokens"])
        ),
    }
    return {"answer": polished, "labels": used_labels, "refuse": refuse, "metrics": metrics}


def _drop_reason(body: str, sources: list[str]) -> str:
    src_blob = _norm(" ".join(_source_body(s) for s in sources))
    for ent in _strict_entities(body):
        if not _entity_in_source(ent, src_blob) and not _stem_or_abbrev_in_source(ent, src_blob):
            return "strict_entity"
    for num in extract_sentence_numbers(body):
        if not _entity_in_source(num, src_blob) and not _spaced_digit_in_sources(num, sources):
            return "unconfirmed_number"
    if len(body) < 12:
        return "too_short"
    return "low_overlap"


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


_SOFT_SOURCE_RE = re.compile(r"выдержк|фрагмент|документ|источник|текст", re.I)
_SOFT_NEG_RE = re.compile(
    r"не\s+упомян|не\s+указан|не\s+назван|не\s+сообщ|не\s+содерж|не\s+привед|"
    r"отсутств|нет\s+данн|нет\s+сведени|нет\s+информац",
    re.I,
)


def _soft_not_found_answer(answer: str, sources: list[str]) -> bool:
    """Source mention + missing-info negation, in any order, without an affirmative fact."""

    text = answer or ""
    if not text.strip():
        return False
    if not (_SOFT_SOURCE_RE.search(text) and _SOFT_NEG_RE.search(text)):
        return False
    # Keep answers that also state an attested fact beside the disclaimer.
    nums = extract_sentence_numbers(text)
    if nums and any(
        _spaced_digit_in_sources(n, sources) or _literal_digit_in_sources(n, sources) for n in nums
    ):
        # A disclaimer plus a grounded number is not a pure refusal.
        if not all(_SOFT_NEG_RE.search(s) or _SOFT_SOURCE_RE.search(s) for s in split_sentences(text)):
            return False
    sents = split_sentences(text)
    affirmative = False
    for sent in sents:
        if _SOFT_NEG_RE.search(sent):
            continue
        body = re.sub(r"\s*\[\d+\]", "", sent).strip()
        if len(body) >= 24 and not _SOFT_SOURCE_RE.search(body):
            affirmative = True
            break
    return not affirmative


_NOT_FOUND_PHRASES = (
    "не найдено",
    "not found",
    "нет в источниках",
    "не упомина",
    "не приводится информация",
    "не приведены конкрет",
    "не упомянут",
    "не указан",
    "не назван",
    "не сообщается",
    "нет информации",
    "не содержится",
    "отсутствует в выдержк",
    "отсутствует в документ",
    "отсутствует в источник",
)
_NOT_FOUND_SCOPE_RE = re.compile(
    r"в\s+(?:предоставленных|найденных)\s+(?:выдержках|фрагментах|документах).{0,48}не\s+",
    re.I,
)


def _sentence_has_not_found_phrase(sentence: str) -> bool:
    low = (sentence or "").lower()
    if any(phrase in low for phrase in _NOT_FOUND_PHRASES):
        return True
    return bool(_NOT_FOUND_SCOPE_RE.search(low))


def _sentence_is_grounded_fact(
    sentence: str,
    sources: list[str],
    citation_labels: set[int] | list[int] | None,
    grounded_ratio: float,
    *,
    polish_ran: bool,
) -> bool:
    """True when a non-refusal sentence carries a cited or source-confirmed fact."""

    if _sentence_has_not_found_phrase(sentence) or _SOFT_NEG_RE.search(sentence or ""):
        return False
    body = re.sub(r"\s*\[\d+\]", "", sentence or "").strip()
    if len(body) < 8:
        return False
    labels = [int(x) for x in re.findall(r"\[(\d+)\]", sentence or "") if x.isdigit()]
    known = {int(x) for x in (citation_labels or [])}
    has_cite = any(n in known for n in labels) if known else bool(labels)
    src_blob = " ".join(_source_body(s) for s in sources)
    num_ok = False
    for raw in extract_sentence_numbers(body):
        compact = re.sub(r"\D", "", str(raw).split(".")[0].split(",")[0])
        if compact and (claim_number_in_sources(compact, sources) or digit_in_text(compact, src_blob)):
            num_ok = True
            break
    ent_ok = answer_has_grounded_agent_entity(body, sources)
    grounded_sent = False
    try:
        grounded_sent, _score, _hits = sentence_is_grounded(body, sources, token_min=0.12)
    except Exception:  # noqa: BLE001
        grounded_sent = False
    ratio_ok = (not polish_ran) or float(grounded_ratio or 0.0) >= 0.5 or grounded_sent
    if not ratio_ok:
        return False
    if has_cite and (grounded_sent or num_ok or ent_ok or len(body) >= 24):
        return True
    return bool((num_ok or ent_ok) and grounded_sent)


def answer_collapses_to_not_found(
    answer: str,
    sources: list[str],
    *,
    citation_labels: set[int] | list[int] | None = None,
    polish_meta: dict[str, Any] | None = None,
    polish_ran: bool = False,
    question: str | None = None,
) -> bool:
    """Collapse only pure refusals. Keep a grounded cited remainder beside a gap note."""

    text = answer or ""
    phrase_hit = _soft_not_found_answer(text, sources) or _sentence_has_not_found_phrase(text)
    if not phrase_hit:
        return False
    sentences = split_sentences(text) or [text]
    grounded_ratio = float((polish_meta or {}).get("grounded_ratio") or 0.0)
    grounded_facts = 0
    refusal_sents = 0
    for sent in sentences:
        if _sentence_has_not_found_phrase(sent) or (
            _SOFT_NEG_RE.search(sent) and not re.search(r"\d", sent)
        ):
            refusal_sents += 1
            continue
        if _sentence_is_grounded_fact(
            sent,
            sources,
            citation_labels,
            grounded_ratio,
            polish_ran=polish_ran,
        ):
            grounded_facts += 1
    if grounded_facts >= 1 and grounded_facts + refusal_sents >= 1:
        # Neighboring grounded background does not answer an attribute ask
        # when the kept sentences never state the asked value.
        kept_sents = [
            sent for sent in sentences if not _sentence_has_not_found_phrase(sent)
        ]
        kept = " ".join(kept_sents)
        if question and question_attribute_cues(question) and attribute_evidence_missing(question, kept):
            return True
        quantity_ask = bool(
            question
            and re.search(r"(?i)скольк|какова\s+сумм|какая\s+сумм|каков\w*\s+размер|какой\s+срок", question)
        )
        if quantity_ask:
            confirmed = False
            src_blob = " ".join(_source_body(s) for s in sources)
            for sent in kept_sents:
                for raw in extract_sentence_numbers(sent):
                    compact = re.sub(r"\D", "", str(raw).split(".")[0].split(",")[0])
                    if compact and (
                        claim_number_in_sources(compact, sources) or digit_in_text(compact, src_blob)
                    ):
                        confirmed = True
                        break
                if confirmed:
                    break
            if not confirmed:
                return True
        return False
    return True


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
    allow_general_knowledge: bool = False,
    question: str | None = None,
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
            allow_general_knowledge=allow_general_knowledge,
            question=question,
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
    if answer_collapses_to_not_found(
        answer or "",
        sources,
        citation_labels=citation_labels,
        polish_meta=polish_meta,
        polish_ran=bool(polish),
        question=question,
    ):
        polish_meta = dict(polish_meta or {})
        polish_meta["refuse_reason"] = polish_meta.get("refuse_reason") or "model_not_found"
        return {
            "ok": True,
            "refuse": True,
            "reasons": ["honest_not_found", polish_meta["refuse_reason"]],
            "support": 0.0,
            "answer": "не найдено в документах",
            "citation_labels": sorted(citation_labels),
            "polish": polish_meta,
        }
    support = citation_support_ratio(answer, sources)
    overlap = ngram_overlap_ratio(answer, sources, n=copy_ngram)
    # Blocking: low support after polish must refuse — but mirror polish's
    # grounded_ratio+cites exception. Otherwise paraphrase that already passed
    # polish is double-refused when citation_support_ratio under-scores joined text.
    polish_gr = float(polish_meta.get("grounded_ratio") or 0.0)
    polish_peeled_ok = int(polish_meta.get("dropped_ungrounded") or 0) > 0 and bool(
        citation_labels
    )
    polish_ok_exception = (
        polish
        and bool(citation_labels)
        and not polish_meta.get("refuse_reason")
        and (
            polish_gr >= float(min_grounded_ratio or 0.5)
            or polish_peeled_ok
        )
    )
    if (
        min_support is not None
        and sources
        and support < float(min_support)
        and len(answer or "") > 40
        and not polish_ok_exception
    ):
        polish_meta = dict(polish_meta or {})
        polish_meta["refuse_reason"] = polish_meta.get("refuse_reason") or f"low_support:{support:.2f}"
        return {
            "ok": True,
            "refuse": True,
            "reasons": [f"low_support:{support:.2f}"],
            "support": support,
            "answer": "не найдено в документах",
            "citation_labels": [],
            "polish": polish_meta,
        }
    if reasons:
        # Non-refuse quality failure (fragment / leak / …) — still tag for callers
        # that map ok=False → not_found so refuse_reason is never empty.
        polish_meta = dict(polish_meta or {})
        if not polish_meta.get("refuse_reason"):
            polish_meta["refuse_reason"] = f"quality:{reasons[0]}"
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


# Speech-act / overview meta: not required as document evidence.
# Shared by evidence gate and retrieval_selfcheck (stem/prefix matched).
_QUESTION_META_RAW = {
    "такой",
    "такая",
    "такое",
    "какие",
    "какой",
    "какая",
    "каком",
    "какова",
    "каковы",
    "кто",
    "что",
    "этом",
    "этого",
    "скажи",
    "расскажи",
    "кратко",
    "сравни",
    "изложение",
    "опиши",
    "опишите",
    "описат",
    "перечисл",
    "пересказ",
    "сюжет",
    "содержание",
    "рассказ",
    "рассказа",
    "можно",
    "нужно",
    "есть",
    "было",
    "будет",
    "согласно",
    "документам",
    "документах",
    "который",
    "которая",
    "только",
    "также",
    "после",
    "этим",
    "этих",
    # Literary Q-frame words (must not force evidence miss when answer is paraphrased).
    "зовут",
    "звали",
    "герой",
    "героиня",
    "героя",
    "героиню",
    "главного",
    "главной",
    "должность",
    "должности",
    "произведении",
    "произведение",
    "стихотворении",
    "стихотворение",
    "поэме",
    "поэма",
    "рассказе",
    "повести",
    "романе",
    "одноименном",
    "одноимённом",
    "полностью",
    "ночью",
    "пришел",
    "пришёл",
    "появившийся",
    "тайно",
    # Speech-act / definition frames: require the *topic*, not the interrogative verb.
    "слово",
    "слова",
    "расшифровывается",
    "расшифровка",
    "определена",
    "определено",
    "определяет",
    "определяется",
    "определяют",
    "понимается",
    "понимают",
    "называется",
    "называют",
    "перескажите",
    "перескажи",
    "различаются",
    "различается",
    "начинается",
    "начинаются",
    "базы",
    "база",
}


def is_question_meta_token(tok: str) -> bool:
    """True for interrogative / overview speech-act tokens (stem-aware)."""
    from apps.api.services.text_entities import stem_ru

    t = _norm(tok)
    if len(t) < 3:
        return True
    st = stem_ru(t)
    if t in _QUESTION_META_RAW or st in _QUESTION_META_RAW:
        return True
    for m in _QUESTION_META_RAW:
        ms = stem_ru(m)
        if len(ms) >= 4 and (st.startswith(ms) or ms.startswith(st)):
            return True
    return False


def question_content_stems(question: str) -> list[str]:
    """Distinctive question stems for evidence/selfcheck (single shared list)."""
    from apps.api.services.text_entities import stem_ru

    raw = re.findall(r"[\wа-яё0-9]{4,}", _norm(question or ""), flags=re.UNICODE)
    out: list[str] = []
    seen: set[str] = set()
    for t in raw:
        if is_question_meta_token(t):
            continue
        st = stem_ru(t)
        if len(st) < 3 or st in seen:
            continue
        seen.add(st)
        out.append(st)
    return out


def content_stems(text: str) -> list[str]:
    """Public alias for RU content stems (used by selfcheck)."""
    return _content_stems(text)


def _stem_token_matches(key: str, tok: str) -> bool:
    """True when tok is the same stem / short inflection — not a longer unrelated compound.

    Blocks «америк» ⊂ «американский» while keeping «петров»↔«петрова».
    """

    k = (key or "").strip()
    t = (tok or "").strip()
    if not k or not t:
        return False
    if k == t:
        return True
    if t.startswith(k) or k.startswith(t):
        # Inflection / case ending only — reject long compound extensions.
        return abs(len(t) - len(k)) <= 3
    return False


def _stem_hits_in_text(keys: list[str], text: str) -> tuple[list[str], list[str]]:
    """Return (hits, missing) for distinctive stems against normalized text."""

    blob = _norm(text or "")
    blob_stems = set(_content_stems(blob)) | set(
        re.findall(r"[\wа-яё0-9]{4,}", blob, flags=re.UNICODE)
    )
    hits: list[str] = []
    missing: list[str] = []
    for k in keys:
        if k.isdigit() or re.fullmatch(r"\d{3,}", k or ""):
            # Digits must appear as whole numbers (8 ≠ inside 2018; 1492 ≠ 2010).
            if digit_in_text(k, blob):
                hits.append(k)
            else:
                missing.append(k)
            continue
        if k in blob_stems or any(_stem_token_matches(k, b) for b in blob.split() if len(b) >= 3):
            hits.append(k)
            continue
        if any(_stem_token_matches(k, tok) for tok in blob_stems if len(tok) >= 3):
            hits.append(k)
            continue
        # Literal whole-word / contiguous stem in blob (not bare substring of compounds).
        if re.search(rf"(?<![\wа-яё]){re.escape(k)}(?![\wа-яё])", blob):
            hits.append(k)
            continue
        missing.append(k)
    return hits, missing


_RU_NUM_WORDS: dict[str, int] = {
    "ноль": 0,
    "один": 1, "одна": 1, "одно": 1, "одного": 1, "одной": 1, "одним": 1, "одну": 1,
    "два": 2, "две": 2, "двух": 2, "двум": 2, "двумя": 2,
    "три": 3, "трех": 3, "трёх": 3, "трем": 3, "тремя": 3,
    "четыре": 4, "четырех": 4, "четырёх": 4, "четырем": 4, "четырьмя": 4,
    "пять": 5, "пяти": 5, "пятью": 5,
    "шесть": 6, "шести": 6, "шестью": 6,
    "семь": 7, "семи": 7, "семью": 7,
    "восемь": 8, "восьми": 8, "восемью": 8, "восьмью": 8,
    "девять": 9, "девяти": 9, "девятью": 9,
    "десять": 10, "десяти": 10, "десятью": 10,
    "одиннадцать": 11, "одиннадцати": 11,
    "двенадцать": 12, "двенадцати": 12,
    "тринадцать": 13, "тринадцати": 13,
    "четырнадцать": 14, "четырнадцати": 14,
    "пятнадцать": 15, "пятнадцати": 15,
    "шестнадцать": 16, "шестнадцати": 16,
    "семнадцать": 17, "семнадцати": 17,
    "восемнадцать": 18, "восемнадцати": 18,
    "девятнадцать": 19, "девятнадцати": 19,
    "двадцать": 20, "двадцати": 20,
    "тридцать": 30, "тридцати": 30,
    "сорок": 40, "сорока": 40,
    "пятьдесят": 50, "пятидесяти": 50,
    "шестьдесят": 60, "шестидесяти": 60,
    "семьдесят": 70, "семидесяти": 70,
    "восемьдесят": 80, "восьмидесяти": 80,
    "девяносто": 90, "девяноста": 90,
    "сто": 100, "ста": 100,
    "двести": 200, "двухсот": 200, "двумстам": 200, "двумястами": 200, "двухстах": 200,
    "триста": 300, "трехсот": 300, "трёхсот": 300, "тремстам": 300, "тремястами": 300,
    "четыреста": 400, "четырехсот": 400, "четырёхсот": 400, "четырьмястами": 400,
    "пятьсот": 500, "пятисот": 500, "пятистам": 500, "пятьюстами": 500, "пятистах": 500,
    "шестьсот": 600, "шестисот": 600, "шестистам": 600, "шестьюстами": 600,
    "семьсот": 700, "семисот": 700, "семистам": 700, "семьюстами": 700,
    "восемьсот": 800, "восьмисот": 800, "восьмистам": 800, "восемьюстами": 800,
    "девятьсот": 900, "девятисот": 900, "девятистам": 900, "девятьюстами": 900,
    "тысяча": 1000, "тысячи": 1000, "тысяче": 1000, "тысячу": 1000,
    "тысячей": 1000, "тысяч": 1000, "тысячам": 1000, "тысячами": 1000, "тысячах": 1000,
}


def ru_numbers_in_text(text: str) -> set[int]:
    """Parse Russian spelled numerals (incl. cases) into integers."""

    blob = _norm(text or "").replace("ё", "е")
    toks = re.findall(r"[а-я]+", blob, flags=re.UNICODE)
    found: set[int] = set()
    i = 0
    while i < len(toks):
        total = 0
        current = 0
        consumed = 0
        j = i
        while j < len(toks):
            key = toks[j].replace("ё", "е")
            val = _RU_NUM_WORDS.get(toks[j]) or _RU_NUM_WORDS.get(key)
            if val is None:
                break
            if val == 1000:
                current = (current or 1) * 1000
                total += current
                current = 0
            else:
                current += val
            consumed += 1
            j += 1
        if consumed:
            found.add(total + current)
            i = j
        else:
            i += 1
    return found


def text_has_numeric_amount(text: str) -> bool:
    """True when text contains a digit amount or a spelled Russian numeral."""

    raw = text or ""
    if re.search(r"(?<!\d)\d+(?!\d)", raw):
        return True
    return bool(ru_numbers_in_text(raw))


def text_has_money_amount(text: str) -> bool:
    """True when a money/fine amount is explicit (digit or spelled + currency/fine cue)."""

    raw = text or ""
    bn = _norm(raw)
    if re.search(r"(?<!\d)\d[\d\s]*\s*(?:руб|₽|usd|eur|\$)", bn):
        return True
    if re.search(r"(?:руб|штраф|пошлин|госпошлин|неустойк)", bn) and ru_numbers_in_text(raw):
        return True
    return False


def digit_in_text(digit: str, text: str) -> bool:
    """True if ``digit`` appears as its own number (not a substring of a longer id).

    «8» must not match inside «2018»; «12» must not match inside «2012».
    A 4-digit year also matches when the text has an explicit inclusive range
    ``YYYY—YYYY`` / ``YYYY-YYYY`` that contains the year (site-agnostic).
    Spelled Russian numerals («пятисот» → 500, «шести» → 6) count as the same number.
    """

    d = (digit or "").strip()
    if not d or not d.isdigit():
        return False
    raw = text or ""
    blob = _norm(raw)
    if re.search(rf"(?<!\d){re.escape(d)}(?!\d)", blob):
        return True
    try:
        as_int = int(d)
    except ValueError:
        as_int = None
    if as_int is not None and as_int in ru_numbers_in_text(raw):
        return True
    if len(d) == 4:
        try:
            year = int(d)
        except ValueError:
            return False
        # Match ranges on pre-norm text: _norm turns dashes into spaces.
        for m in re.finditer(
            r"(?<!\d)(\d{4})\s*[—–−\-]\s*(\d{4})(?!\d)",
            raw.replace("ё", "е").replace("Ё", "Е"),
        ):
            a, b = int(m.group(1)), int(m.group(2))
            lo, hi = (a, b) if a <= b else (b, a)
            if lo <= year <= hi:
                return True
    return False


_CAL_DATE_RE = re.compile(r"\b\d{1,2}\.\d{1,2}(?:\.\d{2,4})?\b")
_CAL_TIME_RE = re.compile(r"\b\d{1,2}:\d{2}\b")
_CAL_YEAR_RANGE_RE = re.compile(r"(?<!\d)\d{4}\s*[—–−\-]\s*\d{4}(?!\d)")


def calendar_digit_anchors(question: str) -> set[str]:
    """Digit tokens that belong to a calendar date or clock time in the question."""

    found: set[str] = set()
    q = question or ""
    for rx in (_CAL_DATE_RE, _CAL_TIME_RE):
        for m in rx.finditer(q):
            found.update(re.findall(r"\d+", m.group(0)))
            # Years are also stored without a leading-zero variant.
            for tok in re.findall(r"\d+", m.group(0)):
                found.add(str(int(tok)))
    return found


def missing_digit_anchors(question: str, blob: str) -> list[str]:
    """Digit anchors from the question that are absent from evidence.

    Calendar date/time anchors are skipped when the blob already has dates,
    periods, or the year of that date. Article numbers, codes, sums and
    standalone years stay hard.
    """

    calendar_anchors = calendar_digit_anchors(question)
    has_calendar = blob_has_calendar_context(blob, question)
    missing: list[str] = []
    for d in question_digit_anchors(question):
        if digit_in_text(d, blob):
            continue
        if d in calendar_anchors and has_calendar:
            continue
        missing.append(d)
    return missing


def blob_has_calendar_context(blob: str, question: str = "") -> bool:
    """True when evidence already contains a calendar date, clock time, period, or the date's year."""

    raw = blob or ""
    if _CAL_DATE_RE.search(raw) or _CAL_TIME_RE.search(raw) or _CAL_YEAR_RANGE_RE.search(raw):
        return True
    for m in _CAL_DATE_RE.finditer(question or ""):
        for tok in re.findall(r"\d{4}", m.group(0)):
            if re.search(rf"(?<!\d){tok}(?!\d)", raw):
                return True
    return False


def question_digit_anchors(question: str) -> list[str]:
    """Distinctive numbers/years from the question that must appear in evidence/excerpts.

    Years (4+ digits) are always hard anchors. Short model/law numbers are hard
    anchors only when the question names a *single* such code (not «7 или 8»).
    Covers spaced forms (``Device 8``) and glued codes (``M8``, ``А12``).
    """

    q = question or ""
    out: list[str] = []
    seen: set[str] = set()
    # Years and long ids (1492, 1905, article ranges stay as full token).
    for m in re.finditer(r"\b(\d{4,})\b", q):
        d = m.group(1)
        if d not in seen:
            seen.add(d)
            out.append(d)
    shorts: list[str] = []
    short_seen: set[str] = set()
    for m in re.finditer(
        r"(?i)(?:№\s*|фз\s*|fz\s*)(\d{1,4})\b|"
        r"([A-Za-zА-Яа-яЁё][A-Za-zА-Яа-яЁё0-9\-]{0,30})\s+(\d{1,3})\b|"
        r"\b([A-Za-zА-Яа-яЁё]+)(\d{1,3})\b",
        q,
    ):
        d = m.group(1) or m.group(3) or m.group(5)
        if d and d not in short_seen and d not in seen:
            short_seen.add(d)
            shorts.append(d)
    # Single focused code/model → hard require; alternatives (7 vs 8) → leave to anchors.
    if len(shorts) == 1:
        out.extend(shorts)
    return out


_ATTR_ASK_RE = re.compile(
    r"(?P<color>какого\s+цвет|какой\s+цвет|какого\s+колор)|"
    r"(?P<phone>номер\s+телефон|телефон\w*|мобильн\w*\s+номер|phone\s*number)|"
    r"(?P<email>e-?mail|электронн\w*\s+почт|адрес\s+почт)|"
    r"(?P<inn>\bинн\b)|"
    r"(?P<birth>дата\s+рожден|год\s+рожден|когда\s+родил)|"
    r"(?P<addr>домашн\w*\s+адрес|по\s+какому\s+адрес)|"
    r"(?P<price>скольк\w*\s+стоил|какова\s+цена|какая\s+цена|стоимост\w*|"
    r"цена\s+(?:на|у|устройства|прибор)|retail\s+price|"
    r"скольк\w*\s+(?:составляет\s+)?(?:госпошлин|пошлин|штраф|неустойк)|"
    r"како[йв]\s+(?:размер\s+)?(?:штраф|госпошлин|пошлин)|"
    r"размер\w*\s+(?:штраф|госпошлин|пошлин|неустойк)|"
    r"уставн\w*\s+капитал|минимальн\w*\s+размер\w*\s+уставн)|"
    r"(?P<ram>оперативн\w*\s+памят|\bозу\b|\bram\b|оперативн\w*\s+память)|"
    r"(?P<depth>макс\w*\s+глубин|какова\s+глубин|какая\s+глубин|глубин\w*\s+"
    r"(?:озер|мор|карьер|скважин|водоём|водоем)|глубин[аыуе]\b)|"
    r"(?P<weight>каков\w*\s+вес|какая\s+масса|скольк\w*\s+весит|\bвес\b\s+"
    r"(?:устройств|прибор|издели))|"
    r"(?P<relative>как\s+звали\s+жен|имя\s+жен[ыи]|как\s+звали\s+муж|"
    r"как\s+звали\s+(?:отц|мат|сын|доч|брат|сестр)|супруг[аи]?)|"
    # Temperature scale pin: Celsius prose must not answer a Fahrenheit ask.
    r"(?P<temp_scale>по\s+шкал\w*\s+фаренгейт|по\s+фаренгейт|шкал\w*\s+фаренгейт|"
    r"по\s+шкал\w*\s+цельси|по\s+цельси|шкал\w*\s+цельси|"
    r"по\s+шкал\w*\s+кельвин|по\s+кельвин)|"
    # Count/quantity asks need an explicit number in evidence (not a bare topic match).
    r"(?P<count>скольк\w*\s+видов|скольк\w*\s+(?:птиц|животн|растен|остров|озёр|озер|"
    r"реки|рек|город|стран|человек|жителен|сотрудник|глав))",
    re.I,
)

# Stems that must appear in evidence when the matching attribute is asked.
_ATTR_EVIDENCE_STEMS: dict[str, tuple[str, ...]] = {
    # Color asks need an explicit «цвет/color» cue in evidence — bare «черной лестнице»
    # must not count as answering «какого цвета».
    "color": ("цвет", "колор", "окраск", "оттенок"),
    "phone": ("телефон", "phone", "мобильн"),
    "email": ("email", "почт", "mail"),
    "inn": ("инн",),
    "birth": ("рожден", "родил", "родила", "родился"),
    "addr": ("адрес", "улиц", "переул"),
    # Price: dates/features alone must not count as answering «сколько стоил».
    "price": (
        "цен", "стоил", "стоимост", "руб", "usd", "dollar", "$",
        "штраф", "пошлин", "госпошлин", "плат", "неустойк",
    ),
    # RAM: storage/flash «Гб памяти» / накопитель must not count as ОЗУ.
    "ram": ("оперативн", "озу", "ram"),
    # Depth: elevation / «ниже уровня» without «глубин*» must not count.
    "depth": ("глубин",),
    "weight": ("вес", "масс", "килограмм", "грамм", "кг"),
    "relative": ("жен", "муж", "супруг", "супруга", "отец", "мать", "сын", "дочь", "брат", "сестр"),
    "temp_scale": ("фаренгейт", "цельси", "кельвин", "°f", "°c", "°k"),
    # Count: numeric token required separately in attribute_evidence_missing.
    "count": ("вид", "количеств", "число", "всего"),
}


def question_attribute_cues(question: str) -> list[str]:
    """Which concrete attribute families the question asks for (empty if none)."""
    q = question or ""
    found: list[str] = []
    for m in _ATTR_ASK_RE.finditer(q):
        for k, v in (m.groupdict() or {}).items():
            if v and k not in found:
                found.append(k)
    return found


_MEASURE_ASK_RE = re.compile(
    r"(?i)(?:"
    r"скольк\w*\s+составляет|"
    r"како[йв]\s+размер|"
    r"каков\w*\s+размер|"
    r"каков\w*\s+срок|"
    r"како[йв]\s+срок|"
    r"какова\s+сумм|"
    r"какая\s+сумм|"
    r"какова\s+величин|"
    r"скольк\w*\s+(?:стоит|составляет)"
    r")"
)

_MEASURE_STOP = {
    "сколько", "составляет", "какой", "какая", "каков", "какова", "каково",
    "размер", "размера", "срок", "срока", "сумма", "суммы", "величина",
    "закон", "закона", "закону", "законе", "кодекс", "кодекса", "статья",
    "статьи", "статье", "федеральный", "федерального", "документ", "документа",
    "номер", "пункт", "пункта", "российской", "федерации", "году", "года",
    "максимальный", "максимальная", "максимальное", "минимальный", "минимальная",
    "минимальное", "средний", "средняя", "среднее", "общий", "общая", "общее",
    "установленный", "установленная", "государственный", "государственная",
    "указана", "указано", "указан", "указаны", "приведена", "приведен",
    "названа", "назван", "сообщена", "документе", "документов", "документам",
    "файле", "файла", "источнике", "выдержке", "коллекции", "тексте",
}

_MEASURE_SYNONYMS: tuple[frozenset[str], ...] = (
    frozenset({"длин", "протяжен", "протяжён"}),
    frozenset({"срок", "период", "продолжительн"}),
    frozenset({"пошлин", "госпошлин", "сбор"}),
    frozenset({"штраф", "взыскан", "неустойк"}),
    frozenset({"цен", "стоимост", "стоим"}),
    frozenset({"сумм", "размер", "величин"}),
)


def question_measure_subject_anchors(question: str) -> list[str]:
    """Primary subject stems of a quantitative/money/time measure ask."""

    from apps.api.services.text_entities import stem_ru

    q = question or ""
    m = _MEASURE_ASK_RE.search(q)
    if not m:
        return []
    tail = q[m.end() :]
    # Drop document titles and statute numbers; they are not the measured subject.
    tail = re.sub(r"[«\"].*?[»\"]", " ", tail)
    tail = re.sub(r"(?i)(?:№|n)\s*\d[\d\-]*", " ", tail)
    tail = re.sub(r"\b\d{2,4}\s*[-–]?\s*(?:фз|fz)\b", " ", tail, flags=re.I)
    anchors: list[str] = []
    for tok in re.findall(r"[A-Za-zА-Яа-яЁё]{4,}", tail):
        low = tok.lower().replace("ё", "е")
        if low in _MEASURE_STOP:
            continue
        st = stem_ru(low)
        if st in _MEASURE_STOP or low in _MEASURE_STOP:
            continue
        if len(st) < 4 or st in anchors:
            continue
        anchors.append(st)
        if len(anchors) >= 3:
            break
    return anchors


def _stem_in_blob(stem: str, blob: str) -> bool:
    from apps.api.services.text_entities import stem_ru

    bn = _norm(blob or "")
    if not stem or not bn:
        return False
    if stem in bn:
        return True
    blob_stems = {stem_ru(t) for t in re.findall(r"[\wа-яё]{4,}", bn, flags=re.UNICODE)}
    if stem in blob_stems:
        return True
    for group in _MEASURE_SYNONYMS:
        if any(stem.startswith(g) or g.startswith(stem) for g in group):
            for g in group:
                if g in bn or any(bs.startswith(g) or g.startswith(bs) for bs in blob_stems):
                    return True
    return any(
        len(stem) >= 5 and len(bs) >= 5 and (bs.startswith(stem) or stem.startswith(bs))
        for bs in blob_stems
    )


_COMBINED_MEASURE_RE = re.compile(
    r"(?i)(?:а\s+как|и\s+как|а\s+какая|и\s+какая).{0,40}(?:сумм|размер|срок|величин)|"
    r"(?:сумм|размер|срок|величин)\w*.{0,48}(?:а\s+как|и\s+как)"
)


def measure_subject_unsupported(
    question: str,
    answer: str,
    cited_blob: str,
    sources_blob: str = "",
) -> bool:
    """True when a numeric answer never names the asked measure subject in evidence."""

    anchors = question_measure_subject_anchors(question)
    if not anchors:
        return False
    if not re.search(r"\d", answer or ""):
        return False
    combined = bool(_COMBINED_MEASURE_RE.search(question or "")) or len(
        _MEASURE_ASK_RE.findall(question or "")
    ) >= 2
    evidence = cited_blob or ""
    if combined and sources_blob:
        evidence = " ".join(part for part in (cited_blob or "", sources_blob) if part)
    if combined:
        # A two-document / two-measure ask is supported when the asked subjects
        # are present in the cited evidence, not only the first leftover token.
        return not any(_stem_in_blob(anchor, evidence) for anchor in anchors)
    # Primary subject is the first content noun after the measure cue.
    # A later noun may appear in the same document while the asked fee/term does not.
    return not _stem_in_blob(anchors[0], evidence)


def attribute_evidence_missing(question: str, blob: str) -> list[str]:
    """Return attribute families asked in the question but unsupported by evidence text."""
    from apps.api.services.text_entities import stem_ru

    cues = question_attribute_cues(question)
    if not cues:
        return []
    bn = _norm(blob or "")
    blob_stems = {stem_ru(t) for t in re.findall(r"[\wа-яё0-9]{3,}", bn, flags=re.UNICODE)}
    missing: list[str] = []
    for cue in cues:
        needles = _ATTR_EVIDENCE_STEMS.get(cue) or ()
        ok = False
        for n in needles:
            ns = stem_ru(n)
            if ns and (ns in bn or any(bs.startswith(ns) or ns.startswith(bs) for bs in blob_stems if len(bs) >= 3)):
                # phone: require digits in evidence too (avoid «телефон» prose without a number)
                if cue == "phone" and not re.search(r"\d{3,}", bn):
                    continue
                ok = True
                break
        # Count / quantity asks: lexical cue alone is not enough — need a number.
        if cue == "count" and ok and not text_has_numeric_amount(blob or ""):
            ok = False
        # Price / fine / fee: a topic word or article number is not an amount.
        if cue == "price" and ok and not text_has_money_amount(blob or ""):
            ok = False
        # Temperature scale: require the *asked* scale token, not a sibling unit.
        if cue == "temp_scale" and ok:
            qn = _norm(question or "")
            want = None
            for scale in ("фаренгейт", "цельси", "кельвин"):
                if scale in qn:
                    want = scale
                    break
            if want and want not in bn and not any(
                bs.startswith(want[:4]) for bs in blob_stems if len(bs) >= 4
            ):
                # °F / °C / °K aliases
                alias = {"фаренгейт": "°f", "цельси": "°c", "кельвин": "°k"}.get(want)
                if not (alias and alias in bn.replace(" ", "")):
                    ok = False
        if not ok:
            missing.append(cue)
    return missing


def evidence_sufficient(
    question: str,
    sources: list[str] | None = None,
    *,
    chunks: list[Any] | None = None,
    min_key_cover: float = 0.5,
) -> dict[str, Any]:
    """Unified evidence gate before LLM / extractive.

    Principle: distinctive question stems (len≥4, not stopwords) should appear in
    top excerpts. Missing key entity → insufficient. Borderline (≥ half of keys)
    still allows LLM+guard (prefer false answer risk over false refusal).
    Default min_key_cover=0.5: half of content stems attested → try answer path.
    Hard rule: digit/year anchors from the question must appear in sources.
    Attribute asks (color/phone/…) require matching attribute evidence in sources.
    """

    bodies: list[str] = []
    if sources:
        bodies.extend(_source_body(s) for s in sources)
    if chunks:
        for ch in chunks:
            bodies.append(getattr(ch, "text", None) or "")
            md = getattr(ch, "metadata_json", None)
            if isinstance(md, dict):
                for key in ("section", "title", "work_title", "display_title", "heading"):
                    val = md.get(key)
                    if val:
                        bodies.append(str(val))
            for attr in ("section", "title"):
                val = getattr(ch, attr, None)
                if val:
                    bodies.append(str(val))
    blob = " ".join(bodies)
    keys = question_content_stems(question)
    digits = question_digit_anchors(question)
    attr_missing = attribute_evidence_missing(question, blob)
    if not keys and not digits and not attr_missing:
        # No distinctive terms → do not hard-block (catalog/overview handled elsewhere)
        return {"ok": True, "cover": 1.0, "missing": [], "keys": [], "digits": []}
    hits, still_missing = _stem_hits_in_text(keys, blob) if keys else ([], [])
    cover = len(hits) / max(1, len(keys)) if keys else 1.0
    digit_missing = missing_digit_anchors(question, blob)
    ok = cover >= float(min_key_cover) and not digit_missing and not attr_missing
    return {
        "ok": ok,
        "cover": cover,
        "missing": still_missing + digit_missing + [f"attr:{a}" for a in attr_missing],
        "keys": keys,
        "digits": digits,
        "digit_missing": digit_missing,
        "attr_missing": attr_missing,
        "min_key_cover": float(min_key_cover),
    }


def question_anchor_stems(question: str) -> list[str]:
    """High-signal anchors: Latin/digit tokens and mid-sentence Capitalized Cyrillic names.

    Principle: brands/codes/proper names are stronger evidence than shared common nouns
    («свет», «скорость»). Sentence-initial capitalization alone is ignored.
    """

    from apps.api.services.text_entities import stem_ru

    q = question or ""
    out: list[str] = []
    seen: set[str] = set()

    def _add(raw: str) -> None:
        t = (raw or "").strip().lower().replace("ё", "е")
        if len(t) < 3 or is_question_meta_token(t):
            return
        st = stem_ru(t)
        if len(st) < 3 or st in seen:
            return
        seen.add(st)
        out.append(st)

    for t in re.findall(r"[A-Za-z][A-Za-z0-9\-]{2,}", q):
        _add(t)
    # Capitalized Cyrillic words after the first token (avoid «Какова» / «Какое»).
    caps = list(re.finditer(r"(?<![А-Яа-яЁёA-Za-z])[А-ЯЁ][а-яё]{3,}", q))
    for i, m in enumerate(caps):
        if m.start() == 0:
            continue
        _add(m.group(0))
    return out


def excerpt_relevant_to_question(
    question: str,
    excerpt: str,
    *,
    min_stem_cover: float | None = None,
    min_stem_hits: int | None = None,
) -> dict[str, Any]:
    """Stricter gate for honest_extractive: the *chosen* excerpt must match the question.

    Principle:
    - If the question has anchors (Latin tokens / proper names), require a majority of
      those anchors in the excerpt (one shared common noun is never enough).
    - Otherwise require majority content-stem cover (≥2/3) and ≥2 hits when ≥2 stems.
    Thresholds live in settings (not corpus-tuned).
    """

    try:
        from apps.api.settings import get_settings

        cfg = get_settings()
        cover_thr = float(
            min_stem_cover if min_stem_cover is not None else cfg.extractive_min_stem_cover
        )
        hits_thr = int(
            min_stem_hits if min_stem_hits is not None else cfg.extractive_min_stem_hits
        )
    except Exception:  # noqa: BLE001
        cover_thr = float(min_stem_cover if min_stem_cover is not None else 0.67)
        hits_thr = int(min_stem_hits if min_stem_hits is not None else 2)

    keys = question_content_stems(question)
    anchors = question_anchor_stems(question)
    digits = question_digit_anchors(question)
    if not keys and not anchors and not digits:
        return {
            "ok": True,
            "cover": 1.0,
            "hits": 0,
            "missing": [],
            "keys": [],
            "anchors": [],
            "digits": [],
            "min_stem_cover": cover_thr,
            "min_stem_hits": hits_thr,
            "mode": "empty",
        }
    digit_missing = [d for d in digits if not digit_in_text(d, excerpt or "")]
    attr_missing = attribute_evidence_missing(question, excerpt or "")
    hits, missing = _stem_hits_in_text(keys or anchors, excerpt)
    cover = len(hits) / max(1, len(keys or anchors)) if (keys or anchors) else 1.0
    need_hits = min(hits_thr, len(keys or anchors)) if (keys or anchors) else 0
    # Grounded year/code lowers lexical bar (opening verb may not match «открытие»).
    if digits and not digit_missing:
        cover_thr = min(cover_thr, 0.4)
        need_hits = min(need_hits, 1) if (keys or anchors) else 0
    mode = "stems"
    if anchors:
        a_hits, a_missing = _stem_hits_in_text(anchors, excerpt)
        need_anch = max(1, (len(anchors) + 1) // 2)
        # Anchors alone are not enough when the question names a year/code that the
        # excerpt does not carry (parametric traps with a shared proper-name stem).
        # Attribute families (price/relative/scale/count) must also appear in the excerpt —
        # a brand/name hit must not green-light an unanswered property.
        ok = len(a_hits) >= need_anch and not digit_missing and not attr_missing
        # Cyrillic entity/title alone is not enough if asked attribute stems are
        # absent (e.g. «глубина Байкала» vs elevation-only prose). Latin product
        # anchors / satisfied digit codes already pin the claim — but only when
        # attribute families from the question are also attested in the excerpt.
        non_anchor = [k for k in (keys or []) if k not in set(anchors)]
        na_hits: list[str] = []
        has_latin_anchor = any(re.search(r"[a-z]", a or "") for a in anchors)
        if ok and non_anchor and not digits and not has_latin_anchor:
            props = [k for k in non_anchor if len(k) >= 5]
            if props:
                na_hits, _na_miss = _stem_hits_in_text(props, excerpt)
                need_na = 1 if len(props) == 1 else max(1, (len(props) + 1) // 2)
                ok = len(na_hits) >= need_na
        mode = "anchors"
        return {
            "ok": ok,
            "cover": cover,
            "hits": len(hits),
            "hit_stems": hits,
            "missing": missing + digit_missing + [f"attr:{a}" for a in attr_missing],
            "keys": keys,
            "anchors": anchors,
            "anchor_hits": a_hits,
            "anchor_missing": a_missing,
            "non_anchor_hits": na_hits,
            "digits": digits,
            "digit_missing": digit_missing,
            "attr_missing": attr_missing,
            "min_stem_cover": cover_thr,
            "min_stem_hits": need_anch,
            "mode": mode,
        }
    ok = (
        cover >= cover_thr
        and len(hits) >= need_hits
        and not digit_missing
        and not attr_missing
    )
    return {
        "ok": ok,
        "cover": cover,
        "hits": len(hits),
        "hit_stems": hits,
        "missing": missing + digit_missing + [f"attr:{a}" for a in attr_missing],
        "keys": keys,
        "anchors": anchors,
        "digits": digits,
        "digit_missing": digit_missing,
        "attr_missing": attr_missing,
        "min_stem_cover": cover_thr,
        "min_stem_hits": need_hits,
        "mode": mode,
    }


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

    # (1-based packed fragment index or None, candidate text)
    candidates: list[tuple[int | None, str]] = []
    if chunks:
        for i, ch in enumerate(chunks, start=1):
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
                candidates.append((i, cand))
    if not candidates and sources:
        for i, src in enumerate(sources, start=1):
            header = re.match(r"^\[(\d+)\]", (src or "").strip())
            cite_idx = int(header.group(1)) if header else i
            body = re.sub(r"^\[\d+\].*?\n", "", src, count=1).strip()
            if _keep_cand(body):
                candidates.append((cite_idx, body))
    if not candidates:
        return "не найдено в документах"

    def _citation_suffix(snippet: str, preferred: int | None) -> str:
        """Cite the packed fragment that uniquely contains the sentence."""
        needle = _norm(snippet)
        if len(needle) < 20:
            return ""
        hits: list[int] = []
        for idx, cand in candidates:
            if idx is None:
                continue
            hay = _norm(cand)
            if needle in hay or (len(needle) >= 40 and needle[:80] in hay):
                hits.append(idx)
        uniq = sorted(set(hits))
        if len(uniq) == 1:
            return f" [{uniq[0]}]"
        if preferred is not None and preferred in uniq and len(uniq) == 1:
            return f" [{preferred}]"
        return ""

    # Pick paragraph/sentence with best lexical overlap to the question
    best = candidates[0][1]
    best_cite: int | None = candidates[0][0]
    best_score = -1.0
    for cite_idx, cand in candidates:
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
            # Prefer sentences that actually cover question stems (not one weak hit)
            rel = excerpt_relevant_to_question(q, s) if q else {"ok": True, "cover": 1.0}
            if rel.get("ok"):
                sc += 0.35 + 0.2 * float(rel.get("cover") or 0.0)
            if sc > best_score:
                best_score = sc
                best = s
                best_cite = cite_idx
    # Multi-name compares («Онегин и Печорин»): stitch one grounded sentence per name
    if len(q_tokens) >= 2:
        parts: list[str] = []
        part_cites: list[int | None] = []
        for t in q_tokens:
            picked = None
            picked_cite: int | None = None
            picked_sc = -1.0
            for cite_idx, cand in candidates:
                for s in split_sentences(cand) or [cand]:
                    if len(s) < 24 or t not in _norm(s):
                        continue
                    sc = _token_overlap(q, s) + 0.45
                    if sc > picked_sc:
                        picked_sc = sc
                        picked = s
                        picked_cite = cite_idx
            if picked:
                frag = clean_answer_text(picked[:240].rstrip())
                if frag and frag not in parts:
                    parts.append(frag)
                    part_cites.append(picked_cite)
        if len(parts) >= 2:
            joined = " ".join(parts)[:520].rstrip()
            # Joined multi-name excerpt must still cover the question stems.
            if not excerpt_relevant_to_question(q, joined).get("ok"):
                return "не найдено в документах"
            known = {c for c in part_cites if c is not None}
            suffix = f" [{next(iter(known))}]" if len(known) == 1 and None not in part_cites else ""
            if suffix:
                # Unique packed fragment only; mixed fragments stay uncited.
                suffix = _citation_suffix(parts[0], next(iter(known))) if len(known) == 1 else ""
                if suffix and any(_citation_suffix(p, next(iter(known))) != suffix for p in parts):
                    suffix = ""
            return f"не удалось сформулировать; фрагмент источника: {joined}{suffix}"

    snippet = clean_answer_text(best[:420].rstrip())
    if len(snippet) < 30:
        return "не найдено в документах"
    # Final relevance gate: refuse weak one-token traps (e.g. «свет» in unrelated prose).
    if q and not excerpt_relevant_to_question(q, snippet).get("ok"):
        return "не найдено в документах"
    return f"не удалось сформулировать; фрагмент источника: {snippet}{_citation_suffix(snippet, best_cite)}"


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

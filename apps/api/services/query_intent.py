"""Local query intent analysis for arbitrary RU questions (offline, no cloud).

Examples:
- «что можно сказать о творчестве Пушкина?» → author_overview
- «Сколько произведений Чехова в базе? выведи названия» → catalog
- «Краткое изложение рассказа «Дуэль»» → summarize
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from apps.api.services.author_catalog import (
    author_aliases as _load_author_aliases,
    author_display_ru as _load_display_ru,
    author_filename_token_map,
)

# Populated from configs/author_aliases.json (not hardcoded corpus).
AUTHOR_ALIASES: dict[str, str] = {}
AUTHOR_FILENAME_TOKENS: dict[str, tuple[str, ...]] = {}


def reload_author_dicts() -> None:
    """Reload aliases/tokens from JSON config (call on startup or tests)."""
    global AUTHOR_ALIASES, AUTHOR_FILENAME_TOKENS
    AUTHOR_ALIASES = _load_author_aliases()
    AUTHOR_FILENAME_TOKENS = author_filename_token_map()


reload_author_dicts()


def author_filename_tokens(author_key: str | None) -> list[str]:
    """Tokens that appear between underscores in classic_* filenames for an author."""
    if not author_key:
        return []
    if not AUTHOR_FILENAME_TOKENS:
        reload_author_dicts()
    canon = AUTHOR_FILENAME_TOKENS.get(author_key) or AUTHOR_FILENAME_TOKENS.get(
        author_key[:1].upper() + author_key[1:].lower()
    )
    if canon:
        return list(dict.fromkeys([*(canon), author_key.lower()]))
    return [author_key.lower()]

_CATALOG_RE = re.compile(
    r"(сколько|перечисл|список|вывед|"
    r"\bназвания\b|как(ие|ов\w*)\s+назван|назван\w*\s+(произведен|рассказ|книг|документ|файл|стать)|"
    r"каталог|какие\s+произведен|какие\s+рассказ|"
    r"какие\s+книг|какие\s+документ|какие\s+стать|какие\s+отч[её]т|какие\s+файл|"
    r"какие\s+сказк|какие\s+повест|какие\s+част|какие\s+планет|"
    r"что\s+есть\s+в\s+баз|в\s+базе|в\s+хран|индекс|загружен|"
    r"распредел\w*\s+по\s+автор|одинаков\w*\s+назван)",
    re.I,
)
_DOC_NOUN_RE = re.compile(
    r"(произведен|рассказ|книг|повеств|роман|сказк|поэм|стать|отч[её]т|документ|файл|"
    r"автор|писател|в\s+баз|в\s+хран|каталог|планет|"
    r"\bназвания\b|назван\w*\s+(произведен|рассказ|книг|документ|файл)|част\w*\s+роман)",
    re.I,
)
_OVERVIEW_RE = re.compile(
    r"(творчеств|о\s+писател|что\s+(можно\s+)?сказать|расскажи\s+о\s+(творчеств|писател|автор)|"
    r"характеристик\s+творчеств|стиль\s+писател|особенност\s+творчеств|биограф|"
    r"о\s+автор|о\s+ч[её]м\s+(рассказ|повеству|говорят|посвящен)|"
    r"главн\w*\s+тем|каков\w*\s+(сюжет|смысл)|кратко\s+(перескаж|обзор)|"
    r"посвящен\w*\s+\w+|высмеива|относят\w*\s+к)",
    re.I,
)
_SUMMARY_RE = re.compile(
    r"(излож|кратк(ое|ий)\s+(содержан|пересказ|обзор)|саммари|summary|"
    r"о\s+ч[её]м\s+(рассказ|повесть|роман|произведен)\b|перескаж|суммар)",
    re.I,
)
_GENRE_STEMS = {
    "сказк",
    "повест",
    "рассказ",
    "роман",
    "поэм",
    "стать",
    "отчет",
    "отчёт",
    "част",
}
_INTERROGATIVE_SURFACES = {
    "какие",
    "какой",
    "какая",
    "какое",
    "каким",
    "каких",
    "сколько",
    "есть",
    "нет",
    "зачем",
    "почему",
    "откуда",
    "куда",
}


def is_interrogative_surface(word: str) -> bool:
    return _norm(word) in _INTERROGATIVE_SURFACES
_INVENTORY_TAIL_RE = re.compile(
    r"(есть\s+в\s+баз|загружен|в\s+хран|перечисл|вывед|назов|список|"
    r"сколько|распредел|одинаков)",
    re.I,
)
_GENRE_FILTER_RE = re.compile(
    r"\b(сказк\w*|повест\w*|рассказ\w*|роман\w*|поэм\w*|стать\w*|отч[её]т\w*|"
    r"документ\w*|файл\w*|част\w*)\b",
    re.I,
)


def _norm(s: str) -> str:
    return (s or "").lower().replace("ё", "е")


@dataclass
class QueryIntent:
    intent: str  # catalog | author_overview | summarize | extractive | general | cloze
    author_ru: str | None = None
    author_key: str | None = None  # Latin token in filename
    title: str | None = None
    work_stem: str | None = None  # primary filename token for hard filter
    work_stems: list[str] = field(default_factory=list)  # OR tokens (multi-file / multi-work)
    work_keys: list[str] = field(default_factory=list)
    missing_work: bool = False
    nearest_works: list[dict[str, Any]] = field(default_factory=list)
    want_ending: bool = False
    want_titles: bool = False
    want_count: bool = False
    confidence: float = 0.0
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "intent": self.intent,
            "author_ru": self.author_ru,
            "author_key": self.author_key,
            "title": self.title,
            "work_stem": self.work_stem,
            "work_stems": list(self.work_stems or []),
            "work_keys": list(self.work_keys or []),
            "missing_work": self.missing_work,
            "nearest_works": list(self.nearest_works or []),
            "want_ending": self.want_ending,
            "want_titles": self.want_titles,
            "want_count": self.want_count,
            "confidence": self.confidence,
            "notes": self.notes,
        }


def expand_work_tokens(stem: str | None) -> list[str]:
    """Backward-compatible: a single stem expands to itself (cycles come from DB index)."""

    if not stem:
        return []
    return [stem.lower()]


def extract_all_quoted_titles(question: str) -> list[str]:
    """All explicitly quoted titles («…» / \"…\"), preserving order."""
    out: list[str] = []
    seen: set[str] = set()
    for m in re.finditer(r"[«\"]([^»\"]{2,120})[»\"]", question or ""):
        t = m.group(1).strip(" «»\"'.")
        key = _norm(t)
        if len(t) >= 2 and key not in seen:
            seen.add(key)
            out.append(t)
    return out


def _looks_like_inventory_false_title(cand: str) -> bool:
    """Reject unquoted genre-captures that ate «Author есть в базе…»."""
    t = (cand or "").strip()
    if not t or len(t) > 80:
        return True
    if _INVENTORY_TAIL_RE.search(t):
        return True
    if len(t.split()) > 8:
        return True
    # Lone author alias / surname in genitive is not a work title.
    if not AUTHOR_ALIASES:
        reload_author_dicts()
    tn = _norm(t)
    for ru in AUTHOR_ALIASES:
        if tn == _norm(ru) or tn.startswith(_norm(ru) + " "):
            # «Пушкина» or «Пушкина есть…»
            rest = tn[len(_norm(ru)) :].strip()
            if not rest or _INVENTORY_TAIL_RE.search(rest) or _DOC_NOUN_RE.search(rest):
                return True
    # Single Capitalized surname-like token after «произведения …».
    if len(t.split()) == 1 and re.fullmatch(
        r"[А-ЯЁA-Z][а-яёa-z]{2,}(?:ов|ев|ин|ын|ский|цкий|ая|а|я)?",
        t,
    ):
        return True
    return False


def extract_quoted_title(question: str) -> str | None:
    """Prefer explicit quotes; unquoted genre+Title only for short clean titles."""
    quoted = extract_all_quoted_titles(question)
    if quoted:
        return quoted[0]
    q = question or ""
    # Inventory asks («какие произведения X есть в базе») must not invent a title.
    if _INVENTORY_TAIL_RE.search(q) or re.search(r"\bкакие\b", q, flags=re.I):
        return None
    for pat in (
        r"рассказа\s+[«\"]?([А-ЯЁA-Z][^»\"\n.?!]{2,60})",
        r"повести\s+[«\"]?([А-ЯЁA-Z][^»\"\n.?!]{2,60})",
        r"романа\s+[«\"]?([А-ЯЁA-Z][^»\"\n.?!]{2,60})",
        r"произведения\s+[«\"]?([А-ЯЁA-Z][^»\"\n.?!]{2,60})",
    ):
        m = re.search(pat, q, flags=re.I)
        if not m:
            continue
        t = m.group(1).strip(" «»\"'.")
        # Cut inventory tails if the pattern still swallowed them.
        t = re.split(
            r"\s+(?:есть|загружен|в\s+баз|перечисл|вывед|назов|список)\b",
            t,
            maxsplit=1,
            flags=re.I,
        )[0].strip(" «»\"'.")
        if len(t) >= 2 and not _looks_like_inventory_false_title(t):
            return t
    return None


def detect_genre_filter(question: str) -> str | None:
    """Optional title/filename stem filter for catalog (сказк / стать / отчёт…)."""
    from apps.api.services.text_entities import stem_ru

    qn = _norm(question or "")
    # Prefer the noun right after «какие/какие ещё»
    m = re.search(
        r"(?:какие|какой|какая|какое)\s+(?:ещ[её]\s+)?([а-яё]{4,})",
        qn,
    )
    if m:
        raw = m.group(1)
        st = stem_ru(raw)
        if raw.startswith("произведен") or st in {"автор", "писател", "документ", "файл", "назван"}:
            return None
        if st in _GENRE_STEMS or any(st.startswith(g) for g in _GENRE_STEMS):
            return st
    # Only accept genre nouns as whole tokens (not «рассказывают» ⊃ рассказ).
    for tok in re.findall(r"[а-яё]{4,}", qn):
        st = stem_ru(tok)
        if st in _GENRE_STEMS:
            return st
    return None


def detect_author(question: str) -> tuple[str | None, str | None]:
    qn = _norm(question)
    if not AUTHOR_ALIASES:
        reload_author_dicts()
    # Longer aliases first
    for ru, key in sorted(AUTHOR_ALIASES.items(), key=lambda x: -len(x[0])):
        if re.search(rf"(?<![а-яa-z]){re.escape(ru)}(?![а-яa-z])", qn):
            return ru, key
    return None, None


def author_display_ru(author_key: str | None) -> str:
    if not author_key:
        return ""
    return _load_display_ru().get(author_key.lower(), author_key)


def parse_title_from_filename(name: str) -> str:
    """classic_0004_Pushkin_Евгений_Онегин_hash.txt → Евгений Онегин"""
    base = (name or "").rsplit(".", 1)[0]
    # drop trailing hash _[0-9a-f]{8,}
    base = re.sub(r"_[0-9a-f]{8,}$", "", base, flags=re.I)
    # drop fragment suffixes
    base = re.sub(r"__фрагмент_\d+.*$", "", base, flags=re.I)
    parts = base.split("_")
    # classic_NNNN_Author_Title…  OR  classic_Author_Title…
    if len(parts) >= 3 and parts[0].lower().startswith("classic"):
        if parts[1].isdigit() and len(parts) >= 4:
            title_parts = parts[3:]
        else:
            title_parts = parts[2:]
        return " ".join(title_parts).replace("  ", " ").strip(" _")
    # prefix_Author_Title
    if len(parts) >= 3:
        return " ".join(parts[2:]).replace("  ", " ").strip(" _")
    return base.replace("_", " ")


def display_title_for_document(
    *,
    filename: str,
    meta_title: str | None = None,
    first_heading: str | None = None,
    work_title: str | None = None,
) -> str:
    """Prefer corpus/meta title; never leak raw translit stems into UI/prompts when better exists."""
    for cand in (work_title, meta_title, first_heading):
        t = (cand or "").strip()
        if t and not re.fullmatch(r"[a-z0-9_\s\-]+", t, flags=re.I):
            return t
        if t and re.search(r"[А-Яа-яЁё]", t):
            return t
    # Filename stem → spaced tokens (last resort)
    return parse_title_from_filename(filename) or filename


def detect_work(question: str) -> tuple[str | None, str | None, str | None]:
    """Legacy stub without DB — prefer analyze_query(..., db=...)."""

    return None, None, None


_SOFT_AUTHOR_SKIP_STEMS = {
    "баз",
    "корпус",
    "хранил",
    "документ",
    "файл",
    "произведен",
    "автор",
    "писател",
    "назван",
    "скольк",
    "есть",
    "нет",
    "разн",
    "одинаков",
    "планет",
    "озер",
    "речен",
    "закон",
    "стать",
    "операц",
    "арми",
    "войн",
    "битв",
    "сражен",
    "загружен",
    "загруж",
    "распредел",
}
_IMPERATIVE_STEMS = {
    "назов",
    "укаж",
    "перечисл",
    "опиш",
    "расскаж",
    "поясн",
    "скаж",
    "привед",
    "покаж",
    "найд",
    "дай",
    "вывед",
    "перечисл",
}


def _soft_author_from_catalog(
    question: str,
    *,
    quoted_titles: list[str] | None = None,
    db: Any | None = None,
    tenant_id: Any | None = None,
) -> tuple[str | None, str | None]:
    """Capitalized RU token → author only with alias or live filename evidence."""

    from apps.api.services.text_entities import stem_ru as _stem_ru

    q = (question or "").strip()
    if not q:
        return None, None
    q_masked = q
    for qt in quoted_titles or []:
        q_masked = q_masked.replace(f"«{qt}»", " ").replace(f'"{qt}"', " ")

    def _ok_surface(raw: str) -> bool:
        st = _stem_ru(_norm(raw))
        if (
            st in _GENRE_STEMS
            or st in _SOFT_AUTHOR_SKIP_STEMS
            or st in _IMPERATIVE_STEMS
            or is_interrogative_surface(raw)
        ):
            return False
        if any(st.startswith(s) or s.startswith(st) for s in _IMPERATIVE_STEMS if len(st) >= 4):
            return False
        return len(st) >= 4

    # Explicit author markers — enough for pin without live catalog.
    # Do NOT use (?i) on [А-ЯЁ] groups (would accept «загружено» after «произведений»).
    for m in re.finditer(
        r"(?:(?i:\bавтор(?:а|у|ом|е)?\s+|\bу\s+))([А-ЯЁ][а-яё]{3,})"
        r"|(?:(?i:произведен\w*|рассказ\w*|сказк\w*|роман\w*|книг\w*|повест\w*|поэм\w*|"
        r"стать\w*|отч[её]т\w*|част\w*))\s+([А-ЯЁ][а-яё]{3,})"
        r"|([А-ЯЁ][а-яё]{3,})\s+[«\"]",
        q_masked,
    ):
        raw = next((g for g in m.groups() if g), None)
        if not raw or not _ok_surface(raw):
            continue
        alias_ru, alias_key = detect_author(raw)
        if alias_key:
            return alias_ru or raw, alias_key
        return raw, raw

    # Bare Capitalized token — only with live filename / alias evidence.
    bare: list[str] = []
    for m in re.finditer(r"(?<![А-Яа-яЁёA-Za-z])([А-ЯЁ][а-яё]{3,})(?![а-яё])", q_masked):
        if m.start() == 0:
            continue
        bare.append(m.group(1))

    file_blob = ""
    if db is not None:
        try:
            from apps.api.models import Document, DocumentVersion

            q_files = (
                db.query(DocumentVersion.original_name)
                .join(Document, Document.id == DocumentVersion.document_id)
                .filter(
                    Document.deleted_at.is_(None),
                    Document.status != "deleted",
                    Document.active_version_id == DocumentVersion.id,
                )
            )
            if tenant_id is not None:
                q_files = q_files.filter(Document.tenant_id == tenant_id)
            names = [r[0] or "" for r in q_files.limit(5000).all()]
            file_blob = _norm(" ".join(names).replace("_", " "))
        except Exception:  # noqa: BLE001
            file_blob = ""

    for raw in bare:
        if not _ok_surface(raw):
            continue
        alias_ru, alias_key = detect_author(raw)
        if alias_key:
            return alias_ru or raw, alias_key
        st = _stem_ru(_norm(raw))
        if file_blob and st in file_blob:
            return raw, raw
    return None, None


_FORMAT_INSTR_RE = re.compile(
    r"(?is)(?:"
    r"\b(?:отвечай|ответь|answer|reply)\b|"
    r"\b(?:дай|дайте|укажи|укажите|приведи|приведите|добавь|добавьте|включи|включите|"
    r"include|cite|list)\b.{0,120}"
    r"(?:документ|источник|ссылк|раздел|пункт|редакц|цитат|кратко|подробно|"
    r"списк|таблиц|по\s+пункт|русск|document|source|section|quote)|"
    r"\b(?:используй|используйте|use)\s+(?:только|only)\b.{0,60}"
    r"(?:документ|коллекц|баз|контекст|document|collection|context)|"
    r"если\s+(?:данных|информации|сведений)\s+(?:недостаточно|не\s+хватает|нет)\b|"
    r"if\s+(?:data|information|evidence)\s+(?:is\s+)?(?:insufficient|missing|unavailable)\b|"
    r"не\s+выдумывай|не\s+додумывай|не\s+подменяй|без\s+воды|строго\s+по\b|"
    r"do\s+not\s+(?:invent|fabricate|substitute)|don'?t\s+(?:invent|fabricate)"
    r")"
)


def _looks_like_format_instruction(text: str) -> bool:
    chunk = (text or "").strip()
    if not chunk or "?" in chunk:
        return False
    return bool(_FORMAT_INSTR_RE.search(chunk))


def _split_tail_sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!])\s+", (text or "").strip())
    return [p.strip() for p in parts if p.strip()]


def split_question_and_instructions(text: str) -> tuple[str, str]:
    """Separate the content question from trailing answer-format instructions."""

    raw = (text or "").strip()
    if not raw:
        return "", ""

    paragraphs = [p.strip() for p in re.split(r"\n\s*\n|\n", raw) if p.strip()]
    kept: list[str] = []
    instr: list[str] = []
    if len(paragraphs) >= 2:
        cut = len(paragraphs)
        while cut > 1 and _looks_like_format_instruction(paragraphs[cut - 1]):
            cut -= 1
        kept = paragraphs[:cut]
        instr = paragraphs[cut:]
    else:
        kept = paragraphs or [raw]

    core = "\n".join(kept).strip()
    # Trailing sentences after the content question, typically after «?».
    qpos = core.rfind("?")
    if qpos >= 0 and qpos < len(core) - 1:
        head = core[: qpos + 1].strip()
        tail = core[qpos + 1 :].strip()
        tail_parts = _split_tail_sentences(tail)
        if tail_parts and all(_looks_like_format_instruction(p) for p in tail_parts):
            instr = tail_parts + instr
            core = head
    elif "?" not in core:
        sentences = _split_tail_sentences(core)
        if len(sentences) >= 2:
            cut = len(sentences)
            while cut > 1 and _looks_like_format_instruction(sentences[cut - 1]):
                cut -= 1
            if cut < len(sentences):
                instr = sentences[cut:] + instr
                core = " ".join(sentences[:cut]).strip()

    core = core.strip()
    fmt = "\n".join(instr).strip()
    if not fmt or len(core) < 8:
        return raw, ""
    return core, fmt


def analyze_query(
    question: str,
    *,
    prompt_mode: str = "general",
    db: Any | None = None,
    tenant_id: Any | None = None,
) -> QueryIntent:
    q = (question or "").strip()
    if "_____" in q or "___" in q or re.search(r"заполни\s+пропуск", q, re.I):
        return QueryIntent(intent="cloze", confidence=0.95, notes=["blank"])

    if prompt_mode == "cloze":
        pass

    author_ru, author_key = detect_author(q)
    all_quoted = extract_all_quoted_titles(q)
    if not author_key:
        # Soft Capitalized token → author only when it matches aliases OR live
        # document filenames (never imperative «Назови», bare genitive place-names).
        author_ru, author_key = _soft_author_from_catalog(
            q, quoted_titles=all_quoted, db=db, tenant_id=tenant_id
        )
    quoted = extract_quoted_title(q)
    title = quoted
    qn = _norm(q)
    want_ending = bool(re.search(r"(чем\s+заканчив|концовк|финал|чем\s+кончает|последн(яя|ие)\s+глав)", qn))
    existence_ask = bool(re.search(r"(есть ли|нет ли|в корпус|в загружен)", qn))

    # Inventory «названия/какие», not every «названа/называлась» fact question.
    want_titles = bool(
        re.search(
            r"(список|перечисл|вывед|"
            r"\bназвания\b|как(ие|ов\w*)\s+назван|"
            r"назван\w*\s+(произведен|рассказ|книг|документ|файл|стать|их)|"
            r"\bкакие\b)",
            qn,
        )
    )
    want_count = bool(re.search(r"(сколько|число|количество|кол-во)", qn))
    genre_filter = detect_genre_filter(q)
    corpus_inventory = bool(
        re.search(
            r"(сколько\s+всего|распредел\w*\s+по\s+автор|одинаков\w*\s+назван|"
            r"разных\s+автор\w*\s+с\s+одинаков|все\s+произведен\w*\s+в\s+баз)",
            qn,
        )
    )

    # «Есть ли Мёртвые души в корпусе?» → treat phrase as title for catalog match
    # Skip «Есть ли в базе …» inventory (no concrete title between cue and corpus).
    if not title and existence_ask and not corpus_inventory:
        m_ex = re.search(
            r"(?:есть ли|нет ли)\s+(?!в\s+(?:корпус\w*|баз\w*|загружен\w*))(.+?)"
            r"(?:\s+в\s+(?:корпус\w*|баз\w*|загружен\w*)|\s*\?|$)",
            qn,
        )
        if m_ex:
            cand = m_ex.group(1).strip(" «»\"'")
            cand = re.sub(r"\s+(ли|же)$", "", cand).strip()
            if (
                len(cand) >= 4
                and not re.search(r"^(произведен|рассказ|роман|повесть|в\s+баз)", cand)
                and not _looks_like_inventory_false_title(cand)
            ):
                title = cand

    work_stem: str | None = None
    work_stems: list[str] = []
    work_keys: list[str] = []
    missing_work = False
    nearest_works: list[dict[str, Any]] = []
    notes: list[str] = []

    # Resolve works/characters from the live corpus index (no hardcoded title map).
    if db is not None:
        try:
            from apps.api.services.work_catalog import (
                expand_stems_from_matches,
                get_work_index,
                match_works_in_question,
            )

            index = get_work_index(db, tenant_id)
            # Latin/digit technical queries (invoices, IDs) — do not bind to literary works.
            mostly_latin = bool(re.search(r"[A-Za-z]", q)) and not re.search(r"[А-Яа-яЁё]", q)
            if mostly_latin and re.search(r"\d", q):
                notes.append("skip_work_index_latin_numeric")
                matches, nearest = [], []
            else:
                # Existence / quoted title → strict title match; else free character/title scan
                strict_title = title if (quoted or existence_ask) else None
                matches, nearest = match_works_in_question(
                    q,
                    index,
                    quoted_title=strict_title,
                    author_key=author_key,
                )
            if matches:
                work_stems = expand_stems_from_matches(matches)
                work_keys = [m.work_key for m in matches]
                work_stem = work_stems[0] if work_stems else None
                if not title:
                    title = matches[0].title
                # Never adopt pack/collection slug as literary author (breaks catalog/pins).
                from apps.api.services.work_catalog import is_pack_like_author

                if (
                    not author_key
                    and matches[0].author_key
                    and not is_pack_like_author(matches[0].author_key)
                ):
                    author_key = matches[0].author_key
                notes.append(f"work_index:{matches[0].reason}")
                # Distinct *real* authors across matches → multi-work compare
                authors = {
                    (_norm(m.author_key) if m.author_key else "")
                    for m in matches
                    if m.author_key and not is_pack_like_author(m.author_key)
                }
                authors.discard("")
                if len(authors) >= 2 or (len(matches) >= 2 and authors):
                    notes.append("multi_work")
                elif len(matches) >= 2 and not authors:
                    # Several files, no real author — keep stems but do not multi-pin flood
                    notes.append("multi_file")
            elif title or existence_ask:
                # Existence / titled ask with no corpus hit → honest miss (+ nearest list)
                missing_work = True
                nearest_works = [n.to_dict() for n in nearest]
                notes.append("work_missing_from_corpus")
        except Exception as exc:  # noqa: BLE001
            notes.append(f"work_index_error:{type(exc).__name__}")

    def _with_work(**kwargs: Any) -> QueryIntent:
        base = {
            "author_ru": author_ru,
            "author_key": author_key,
            "title": title,
            "work_stem": work_stem,
            "work_stems": work_stems,
            "work_keys": work_keys,
            "missing_work": missing_work,
            "nearest_works": nearest_works,
            "want_ending": want_ending,
            "notes": list(notes),
        }
        base.update(kwargs)
        if "notes" in kwargs:
            base["notes"] = list(notes) + list(kwargs.get("notes") or [])
        return QueryIntent(**base)

    # Catalog: inventory of docs/works — author-scoped or whole corpus.
    # Bare «сколько у Марса…» must stay fact/extractive, not catalog_by_author.
    strong_inventory = bool(
        want_count
        or want_titles
        or corpus_inventory
        or re.search(
            r"(перечисл|список|вывед\w*\s+назван|загружен\w*\s+в\s+баз|"
            r"какие\s+(произведен|рассказ|книг|сказк|повест|част|документ|стать|отч|файл))",
            qn,
        )
    )
    inventory_ask = bool(strong_inventory and _DOC_NOUN_RE.search(qn))
    thematic_overview = bool(
        _OVERVIEW_RE.search(q)
        or re.search(r"о\s+ч[её]м\b", qn)
        or re.search(r"(посвящен\w+|высмеива|относят\w*\s+к)", qn)
    )
    # Explicit quotes naming a *cycle/work* still allow catalog when the ask is inventory
    # («какие части романа «…»», «какие сказки»), but pure «о чём «Title»» stays summarize.
    summary_of_one = bool(
        title
        and len(all_quoted) <= 1
        and (_SUMMARY_RE.search(q) or re.search(r"(излож|перескаж|о\s+ч[её]м\s+[«\"])", qn))
        and not want_titles
        and not want_count
        and not genre_filter
    )
    # Thematic curation («какие рассказы … посвящены / высмеивают …») is overview,
    # not a bare filename inventory dump.
    thematic_curation = bool(
        thematic_overview
        and re.search(r"(посвящен|высмеива|относят\w*\s+к|фольклор|нравствен|вер[еы]|обывател)", qn)
    )
    # Thematic «о чём произведения…» / multi-quote overview beats weak inventory.
    if inventory_ask and not summary_of_one and not thematic_curation and not (
        thematic_overview and not want_titles and not want_count and not genre_filter
    ):
        cat_notes = ["catalog_by_author"] if author_key else ["catalog_corpus"]
        if genre_filter:
            cat_notes.append(f"genre_filter:{genre_filter}")
        if title and author_key:
            cat_notes.append("catalog_title_scope")
        if corpus_inventory and re.search(r"одинаков\w*\s+назван", qn):
            cat_notes.append("catalog_homonym_titles")
        return QueryIntent(
            intent="catalog",
            author_ru=author_ru,
            author_key=author_key,
            title=title if (title and author_key) else None,
            want_titles=want_titles or True,
            want_count=want_count or True,
            confidence=0.9,
            notes=cat_notes,
        )

    if missing_work and title:
        return _with_work(
            intent="general",
            confidence=0.9,
            notes=["missing_work"],
        )

    # Multi-quoted thematic ask → author/multi overview (do not pin a single title).
    if len(all_quoted) >= 2 and (_OVERVIEW_RE.search(q) or re.search(r"о\s+ч[её]м", qn)):
        if not work_stems:
            from apps.api.services.text_entities import stem_ru

            work_stems = [stem_ru(_norm(t)) for t in all_quoted if len(stem_ru(_norm(t))) >= 3]
            work_stem = work_stems[0] if work_stems else work_stem
        notes.append("multi_quoted_overview")
        return _with_work(
            intent="author_overview" if author_key else "general",
            author_ru=author_ru,
            author_key=author_key,
            title=None,
            confidence=0.84,
            notes=["author_overview", "multi_work"],
        )

    # Author overview beats accidental character/work binding («творчество Пушкина»).
    if (
        author_key
        and _OVERVIEW_RE.search(q)
        and not existence_ask
        and not want_ending
        and not summary_of_one
    ):
        return QueryIntent(
            intent="author_overview",
            author_ru=author_ru,
            author_key=author_key,
            confidence=0.85,
            notes=["author_overview"],
        )

    if title and summary_of_one:
        return _with_work(intent="summarize", confidence=0.88, notes=["summary_of_title"])

    if title and (_SUMMARY_RE.search(q) or re.search(r"(изложен|перескаж|о\s+ч[её]м)", qn)):
        return _with_work(intent="summarize", confidence=0.88, notes=["summary_of_title"])

    if (title or work_stem) and not _CATALOG_RE.search(q):
        if want_ending:
            return _with_work(
                intent="extractive" if prompt_mode == "extractive" else "general",
                want_ending=True,
                confidence=0.86,
                notes=["ending_of_work"],
            )
        if _SUMMARY_RE.search(q) or re.search(r"(изложен|содержан|сюжет)", qn):
            return _with_work(intent="summarize", confidence=0.8, notes=["title_focus"])
        return _with_work(
            intent="extractive" if prompt_mode == "extractive" else "general",
            confidence=0.75,
            notes=["title_mentioned"],
        )

    if prompt_mode == "extractive":
        return _with_work(intent="extractive", confidence=0.55)
    return _with_work(intent="general", confidence=0.5)


def prompt_for_intent(intent: QueryIntent, question: str, numbered: list[str]) -> str:
    sources = "\n\n".join(numbered)
    if intent.intent == "author_overview":
        who = intent.author_ru or intent.author_key or "автора"
        return (
            f"Ты локальный литературоведческий ассистент. Вопрос о творчестве: {who}.\n"
            "Ответь по-русски, опираясь ТОЛЬКО на приведённые фрагменты из корпуса.\n"
            "Кратко (6–12 предложений): темы, стиль, характерные мотивы, опираясь на цитаты.\n"
            "Не выдумывай биографию и факты вне источников. Указывай номер выдержки в скобках.\n"
            "Если фрагментов мало — скажи, что известно только по имеющимся текстам.\n"
            "think=false.\n\n"
            f"Вопрос: {question}\n\nИсточники:\n{sources}"
        )
    if intent.intent == "summarize":
        title = intent.title or "произведение"
        return (
            f"Составь краткое изложение произведения «{title}» по-русски.\n"
            "Используй ТОЛЬКО источники ниже (фрагменты корпуса). 5–10 предложений.\n"
            "Не добавляй сцены, которых нет в тексте. Указывай номер выдержки в скобках где уместно.\n"
            "Если текста недостаточно для полного изложения — так и напиши и изложи доступное.\n"
            "think=false.\n\n"
            f"Вопрос: {question}\n\nИсточники:\n{sources}"
        )
    if intent.intent == "extractive":
        return (
            "Ответь КОРОТКОЙ цитатой или точным фактом из источников.\n"
            "Без выдумок. Если нет в источниках — «не найдено в документах». think=false.\n\n"
            f"Вопрос: {question}\n\nИсточники:\n{sources}"
        )
    return (
        "Ты локальный RAG-ассистент. Отвечай по-русски только по источникам.\n"
        "Учитывай тип вопроса (факт / обзор / пересказ). Номер выдержки в скобках. think=false.\n"
        "Если ответа нет — «не найдено в документах».\n\n"
        f"Вопрос: {question}\n\nИсточники:\n{sources}"
    )

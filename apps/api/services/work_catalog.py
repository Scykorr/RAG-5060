"""Corpus work index built from DB filenames + chunk text (no hardcoded titles).

Provides title/author/stem/character matching with light fuzzy (prefix + token
overlap + translit), and nearest-neighbour suggestions when a asked work is missing.
"""

from __future__ import annotations

import re
import threading
import time
import uuid
from dataclasses import asdict, dataclass, field
from typing import Any

from sqlalchemy.orm import Session

from apps.api.models import Chunk, Document, DocumentVersion

_LOCK = threading.RLock()
_CACHE: dict[str, Any] = {"built_at": 0.0, "by_tenant": {}}
_TTL_SEC = 120.0

_STOP = {
    "это",
    "как",
    "что",
    "для",
    "или",
    "при",
    "без",
    "кто",
    "где",
    "чем",
    "есть",
    "был",
    "была",
    "были",
    "такой",
    "такая",
    "такие",
    "этот",
    "эта",
    "эти",
    "друг",
    "жена",
    "здесь",
    "только",
    "потом",
    "после",
    "перед",
    "роман",
    "повесть",
    "рассказ",
    "глава",
    "часть",
    "автор",
    "произведение",
    "источник",
    "the",
    "and",
    "for",
}

_TRANSLIT = {
    "а": "a",
    "б": "b",
    "в": "v",
    "г": "g",
    "д": "d",
    "е": "e",
    "ё": "e",
    "ж": "zh",
    "з": "z",
    "и": "i",
    "й": "y",
    "к": "k",
    "л": "l",
    "м": "m",
    "н": "n",
    "о": "o",
    "п": "p",
    "р": "r",
    "с": "s",
    "т": "t",
    "у": "u",
    "ф": "f",
    "х": "h",
    "ц": "ts",
    "ч": "ch",
    "ш": "sh",
    "щ": "sch",
    "ъ": "",
    "ы": "y",
    "ь": "",
    "э": "e",
    "ю": "yu",
    "я": "ya",
}

_TITLE_META_RE = re.compile(
    r"(?:^|\n)\s*(?:#\s*)?(?:произведение|title|название)\s*[:：]\s*([^\n|]{2,120})",
    re.I,
)
_AUTHOR_META_RE = re.compile(
    r"(?:^|\n)\s*(?:#\s*)?(?:автор|author)\s*[:：]\s*([^\n|]{2,80})",
    re.I,
)
_HEADING_RE = re.compile(r"(?:^|\n)\s*#\s+([^\n#]{2,120})")


def _norm(s: str) -> str:
    s = (s or "").lower().replace("ё", "е")
    s = re.sub(r"[«»\"'`„“”]", " ", s)
    s = re.sub(r"[^\wа-яa-z0-9\s_-]+", " ", s, flags=re.I)
    return re.sub(r"\s+", " ", s).strip()


def _tokens(s: str) -> list[str]:
    return [t for t in re.findall(r"[\wа-яa-z]{3,}", _norm(s), flags=re.I) if t not in _STOP]


def _stem(tok: str, n: int = 5) -> str:
    """Prefix stem for fuzzy overlap; prefer shared stem_ru when available."""
    t = _norm(tok)
    try:
        from apps.api.services.text_entities import stem_ru

        sr = stem_ru(t)
        if sr and len(sr) >= 3:
            # Keep prefix cut for very long stems used by older callers.
            return sr if len(sr) <= max(n, 8) else sr[: max(n, 8)]
    except Exception:  # noqa: BLE001
        pass
    if len(t) <= n:
        return t
    return t[:n]


def _translit(s: str) -> str:
    out = []
    for ch in _norm(s):
        out.append(_TRANSLIT.get(ch, ch))
    return "".join(out)


def _title_variants(title: str) -> list[str]:
    base = _norm(title)
    if not base:
        return []
    variants = {base, base.replace(" ", ""), base.replace(" ", "_")}
    # Simple case/ending variants via dropping last 1–2 chars of last word
    parts = base.split()
    if parts:
        last = parts[-1]
        for cut in (1, 2):
            if len(last) > cut + 2:
                variants.add(" ".join(parts[:-1] + [last[:-cut]]).strip())
        variants.add(_translit(base))
        variants.add(_translit(base).replace(" ", "_"))
    return [v for v in variants if len(v) >= 3]


@dataclass
class WorkEntry:
    work_key: str
    title: str
    author_key: str | None
    filename_stems: list[str] = field(default_factory=list)
    filenames: list[str] = field(default_factory=list)
    version_ids: list[str] = field(default_factory=list)
    title_variants: list[str] = field(default_factory=list)
    character_tokens: list[str] = field(default_factory=list)
    text_phrases: list[str] = field(default_factory=list)  # normalized phrases seen in sample

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class WorkMatch:
    work_key: str
    title: str
    author_key: str | None
    score: float
    stems: list[str]
    filenames: list[str]
    reason: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


_PACK_SLUGS = {
    "classic",
    "wildlife",
    "testkit",
    "pack",
    "unknown",
    "tmp",
    "file",
    "doc",
    "new",
    "copy",
}


def is_pack_like_author(author_key: str | None) -> bool:
    """True for corpus pack/collection slugs mistaken for a literary author."""

    if not author_key:
        return True
    a = str(author_key).strip()
    if not a:
        return True
    if a.lower() in _PACK_SLUGS:
        return True
    # Pure lowercase latin slug (testkit, mypack) — not Pushkin/Chekhov-style tokens.
    if re.fullmatch(r"[a-z][a-z0-9]{1,24}", a):
        return True
    return False


def _canon_author_key(author: str | None) -> str | None:
    """Map RU surface / latin token to a stable author key when aliases exist."""
    if not author or is_pack_like_author(author):
        return None
    raw = str(author).strip()
    try:
        from apps.api.services.author_catalog import author_aliases, latin_normalize_map

        aliases = author_aliases()
        low = raw.lower().replace("ё", "е")
        if low in aliases:
            return aliases[low]
        # Already a catalog key (Pushkin) or latin filename token.
        lat = latin_normalize_map()
        tl = _translit(low).replace(" ", "")
        if tl in lat:
            # Map chehov → chekhov display key family
            return next(
                (aliases[k] for k, v in aliases.items() if _translit(k).replace(" ", "") == tl),
                lat[tl].title() if lat[tl] else raw,
            )
        for ru, key in aliases.items():
            if _translit(ru).replace(" ", "") == tl:
                return key
            if key.lower() == raw.lower() or key.lower() == tl:
                return key
    except Exception:  # noqa: BLE001
        pass
    return raw


def authors_compatible(a: str | None, b: str | None) -> bool:
    """True when two author labels refer to the same person (RU/latin/alias)."""
    if not a or not b:
        return False
    ca = _canon_author_key(a) or _norm(a)
    cb = _canon_author_key(b) or _norm(b)
    if _norm(str(ca)) == _norm(str(cb)):
        return True
    return _translit(_norm(str(ca))).replace(" ", "") == _translit(_norm(str(cb))).replace(" ", "")


def _parse_filename(name: str) -> tuple[str | None, str, list[str]]:
    """Return (author_key, title_guess, stem_tokens).

    Supports user-facing names:
    - ``Автор — Название`` / ``Автор – Название`` / ``Автор - Название``
    - underscore packs ``Author_Title`` / ``classic_Author_Title``
    - ``pack_topic__Title`` (pack is not a literary author)
    """

    raw = (name or "").replace("\\", "/").split("/")[-1]
    base = re.sub(r"\.(txt|pdf|docx|md)$", "", raw, flags=re.I)
    base = re.sub(r"_[0-9a-f]{8,}$", "", base, flags=re.I)
    # Human-readable "Author — Title" (em/en dash or spaced hyphen) before underscore packs.
    for sep in (" — ", " – ", " - "):
        if sep in base and "__" not in base:
            left, right = base.split(sep, 1)
            author = (left or "").strip() or None
            title = (right or "").strip() or base
            title_tokens = re.findall(r"[\wа-яА-ЯёЁ]{3,}", title, flags=re.UNICODE)
            stems = [t.lower() for t in title_tokens]
            if is_pack_like_author(author):
                author = None
            return author, title, stems
    # pack_topic__Title → pack is collection, not author; stems from title after __
    if "__" in base:
        left, right = base.split("__", 1)
        left_parts = [p for p in left.split("_") if p]
        if left_parts and (
            left_parts[0].lower() in _PACK_SLUGS
            or re.fullmatch(r"[a-z][a-z0-9]{1,24}", left_parts[0] or "")
        ):
            left_parts = left_parts[1:]
        title = (right or "").replace("_", " ").strip() or " ".join(left_parts)
        title_tokens = re.findall(r"[\wа-яА-ЯёЁ]{3,}", title, flags=re.UNICODE)
        stems = [t.lower() for t in title_tokens]
        if not stems and left_parts:
            stems = [p.lower() for p in left_parts if len(p) >= 3]
        return None, title, stems
    parts = [p for p in base.split("_") if p]
    author = None
    title_parts: list[str] = []
    if parts and parts[0].lower() in {"classic", "wildlife"}:
        rest = parts[1:]
        if rest and rest[0].isdigit():
            rest = rest[1:]
        if rest:
            author = rest[0]
            title_parts = rest[1:] or rest[:1]
    elif parts and parts[0].lower() in _PACK_SLUGS:
        # pack_Title without __ — still not an author
        title_parts = parts[1:] or parts
    elif len(parts) >= 2:
        author = parts[0]
        title_parts = parts[1:]
    else:
        title_parts = parts
    title = " ".join(title_parts).replace("-", " ").strip() or base.replace("_", " ")
    stems = [p.lower() for p in title_parts if len(p) >= 3]
    if not stems and parts:
        stems = [parts[-1].lower()]
    if is_pack_like_author(author):
        author = None
    return author, title, stems


def _extract_meta_title_author(sample: str) -> tuple[str | None, str | None]:
    title = None
    author = None
    m = _TITLE_META_RE.search(sample or "")
    if m:
        title = m.group(1).strip()
    m = _AUTHOR_META_RE.search(sample or "")
    if m:
        author = m.group(1).strip()
    if not title:
        m = _HEADING_RE.search(sample or "")
        if m:
            cand = m.group(1).strip()
            if not re.search(r"автор|источник|wikisource|жанр", cand, re.I):
                title = cand
    return title, author


def _character_candidates(text: str, *, limit: int = 12) -> list[str]:
    """Frequent capitalized RU tokens from sample text (cheap character hints)."""

    counts: dict[str, int] = {}
    for m in re.finditer(r"\b([А-ЯЁ][а-яё]{3,})\b", text or ""):
        w = _norm(m.group(1))
        if w in _STOP or len(w) < 4:
            continue
        counts[w] = counts.get(w, 0) + 1
    ranked = sorted(counts.items(), key=lambda x: (-x[1], x[0]))
    # Prefer rarer proper-name-like tokens (appear a few times, not banner noise).
    return [w for w, n in ranked if n >= 2 and w not in _STOP][:limit]


def _work_key(author: str | None, title: str, stems: list[str]) -> str:
    auth = _norm(author or "unknown").replace(" ", "_")
    # Prefer meta title; fall back to first stem
    core = _norm(title) or (stems[0] if stems else "work")
    core = re.sub(r"\s+", "_", core)[:80]
    return f"{auth}:{core}"


def build_work_index(db: Session, tenant_id: uuid.UUID | None = None) -> dict[str, WorkEntry]:
    q = (
        db.query(Document, DocumentVersion)
        .join(DocumentVersion, DocumentVersion.id == Document.active_version_id)
        .filter(Document.status == "active")
    )
    if tenant_id:
        q = q.filter(Document.tenant_id == tenant_id)
    rows = q.all()
    by_key: dict[str, WorkEntry] = {}

    for doc, ver in rows:
        name = ver.original_name or ""
        file_author, file_title, stems = _parse_filename(name)
        # Sample early chunks for meta + characters
        chunks = (
            db.query(Chunk)
            .filter(Chunk.version_id == ver.id)
            .order_by(Chunk.ordinal.asc())
            .limit(4)
            .all()
        )
        sample = "\n".join((c.text or "")[:1200] for c in chunks)
        meta_title, meta_author = _extract_meta_title_author(sample)
        # Preferred author from chunk metadata if present
        pref = None
        for c in chunks:
            md = c.metadata_json if isinstance(c.metadata_json, dict) else {}
            if md.get("preferred_author_key"):
                pref = str(md["preferred_author_key"])
                break
            if md.get("work_key"):
                # explicit work grouping from ingest
                pass
        author_key = pref or file_author
        if meta_author and not author_key:
            author_key = meta_author.split()[0]
        author_key = _canon_author_key(author_key) or author_key
        title = meta_title or file_title
        # Heading «# Автор — Название» often carries both when filename had no author.
        if meta_title and not file_author:
            fa2, ft2, _ = _parse_filename(f"{meta_title}.md")
            if fa2:
                author_key = _canon_author_key(fa2) or author_key
                title = ft2 or title
        # Explicit work_key from metadata wins for cycle grouping
        explicit_key = None
        for c in chunks:
            md = c.metadata_json if isinstance(c.metadata_json, dict) else {}
            if md.get("work_key"):
                explicit_key = str(md["work_key"])
                break
        # Group chapters that share the same meta title + author
        if explicit_key:
            key = explicit_key
        elif meta_title and author_key:
            key = _work_key(author_key, meta_title, stems)
        else:
            # Each file is its own work unless meta title groups them
            key = _work_key(author_key, title, stems)

        chars = _character_candidates(sample)
        # Also treat distinctive filename stem tokens as searchable surfaces
        for s in stems:
            sn = _norm(s.replace("_", " "))
            if sn and sn not in chars and sn not in _STOP:
                chars.append(sn)
        phrases = set(_title_variants(title))
        # Only keep quoted/heading phrases that look like THIS work's title
        # (avoid Wikisource TOCs that list many other titles in every file).
        own_stems = {_stem(t, 4) for t in _tokens(title)}
        for m in re.finditer(r"[«\"]([^»\"]{4,80})[»\"]", sample or ""):
            cand = m.group(1).strip()
            cstems = {_stem(t, 4) for t in _tokens(cand)}
            if own_stems and len(own_stems & cstems) >= max(1, min(2, len(own_stems))):
                phrases.update(_title_variants(cand))
        for m in re.finditer(r"(?im)^#\s*([^\n]{4,80})$", sample or ""):
            cand = m.group(1).strip()
            if re.search(r"автор|источник|wikisource|жанр|сноск", cand, re.I):
                continue
            cstems = {_stem(t, 4) for t in _tokens(cand)}
            if own_stems and len(own_stems & cstems) >= max(1, min(2, len(own_stems))):
                phrases.update(_title_variants(cand))

        entry = by_key.get(key)
        if not entry:
            entry = WorkEntry(
                work_key=key,
                title=title,
                author_key=author_key,
                filename_stems=list(stems),
                filenames=[name],
                version_ids=[str(ver.id)],
                title_variants=_title_variants(title),
                character_tokens=list(chars),
                text_phrases=sorted(phrases),
            )
            by_key[key] = entry
        else:
            for s in stems:
                if s not in entry.filename_stems:
                    entry.filename_stems.append(s)
            if name not in entry.filenames:
                entry.filenames.append(name)
            if str(ver.id) not in entry.version_ids:
                entry.version_ids.append(str(ver.id))
            for c in chars:
                if c not in entry.character_tokens:
                    entry.character_tokens.append(c)
            for p in phrases:
                if p not in entry.text_phrases:
                    entry.text_phrases.append(p)
            # Prefer longer/cleaner title
            if meta_title and len(meta_title) > len(entry.title or ""):
                entry.title = meta_title
                entry.title_variants = _title_variants(meta_title)

    # Known multi-file cycles: expose a single searchable title without hardcoding
    # every corpus — only attach when chapter files are actually present.
    _CYCLES = (
        {
            "title": "Герой нашего времени",
            "author_keys": {"lermontov"},
            "part_stems": {
                "bela",
                "maksim",
                "maksimych",
                "taman",
                "knyazhna",
                "meri",
                "fatalist",
            },
            "min_parts": 3,
            "characters": ["печорин", "pechorin"],
        },
    )
    for cycle in _CYCLES:
        parts: list[WorkEntry] = []
        for entry in by_key.values():
            ak = _norm(entry.author_key or "")
            if ak not in cycle["author_keys"]:
                continue
            stems = {_norm(s.replace("_", " ")) for s in entry.filename_stems}
            stems |= {_norm(p) for fn in entry.filenames for p in re.split(r"[_\s]+", fn.lower())}
            if stems & set(cycle["part_stems"]):
                parts.append(entry)
        if len(parts) < int(cycle["min_parts"]):
            continue
        auth = parts[0].author_key or "Lermontov"
        key = _work_key(auth, cycle["title"], ["geroy", "nashego", "vremeni"])
        if key in by_key:
            continue
        syn = WorkEntry(
            work_key=key,
            title=cycle["title"],
            author_key=auth,
            filename_stems=[],
            filenames=[],
            version_ids=[],
            title_variants=_title_variants(cycle["title"]),
            character_tokens=list(cycle["characters"]),
            text_phrases=_title_variants(cycle["title"]),
        )
        for p in parts:
            for s in p.filename_stems:
                if s not in syn.filename_stems:
                    syn.filename_stems.append(s)
            for fn in p.filenames:
                if fn not in syn.filenames:
                    syn.filenames.append(fn)
            for vid in p.version_ids:
                if vid not in syn.version_ids:
                    syn.version_ids.append(vid)
            for c in p.character_tokens:
                if c not in syn.character_tokens:
                    syn.character_tokens.append(c)
            # Also let chapter entries respond to the cycle title
            for tv in syn.title_variants:
                if tv not in p.title_variants:
                    p.title_variants.append(tv)
                if tv not in p.text_phrases:
                    p.text_phrases.append(tv)
        by_key[key] = syn

    return by_key


def invalidate_work_catalog(tenant_id: uuid.UUID | None = None) -> None:
    with _LOCK:
        if tenant_id is None:
            _CACHE["by_tenant"] = {}
            _CACHE["built_at"] = 0.0
        else:
            _CACHE["by_tenant"].pop(str(tenant_id), None)


def get_work_index(db: Session, tenant_id: uuid.UUID | None = None, *, force: bool = False) -> dict[str, WorkEntry]:
    key = str(tenant_id or "all")
    now = time.time()
    with _LOCK:
        bucket = _CACHE["by_tenant"].get(key)
        if (
            not force
            and bucket
            and now - float(bucket.get("built_at") or 0) < _TTL_SEC
            and isinstance(bucket.get("index"), dict)
        ):
            return bucket["index"]
    index = build_work_index(db, tenant_id)
    with _LOCK:
        _CACHE["by_tenant"][key] = {"built_at": now, "index": index}
        _CACHE["built_at"] = now
    return index


def _score_title(query_norm: str, entry: WorkEntry) -> float:
    best = 0.0
    q_tokens = _tokens(query_norm)
    q_stems = {_stem(t) for t in q_tokens}
    variants = list(entry.title_variants or [_norm(entry.title)])
    variants.extend(entry.text_phrases or [])
    for var in variants:
        # Require longer literal spans — short stems like «анч» sit inside
        # «заканчивается» and falsely outrank «Евгений Онегин».
        if var and len(var) >= 5 and var in query_norm:
            best = max(best, 1.0)
        if query_norm and var and query_norm in var and len(query_norm) >= 8:
            best = max(best, 0.95)
        # token overlap — require enough coverage for multi-token titles
        vtoks = _tokens(var.replace("_", " "))
        if not vtoks:
            continue
        vstems = {_stem(t) for t in vtoks}
        inter = len(q_stems & vstems)
        cover = inter / max(1, len(vstems))
        if len(vtoks) >= 2:
            # Avoid «мёртвых душ» ≈ «мёртвой царевне» on a single shared stem.
            if cover >= 0.66 and inter >= 2:
                best = max(best, 0.55 + 0.45 * cover)
        elif cover >= 1.0 and (len(vtoks[0]) >= 5 or (vstems and next(iter(vstems)) in q_stems)):
            # Single-token titles: stem_ru lets «метели» hit «метель».
            best = max(best, 0.85 if next(iter(vstems), "") in q_stems else 0.7)
        # prefix / inflection fuzzy (oblique cases in quotes)
        hits = 0
        for vt in vtoks:
            vs = _stem(vt, 4)
            if any(
                _stem(qt, 4) == vs
                or _stem(qt, 4).startswith(vs)
                or vs.startswith(_stem(qt, 4))
                for qt in q_tokens
            ):
                hits += 1
        if hits and len(vtoks) == 1 and hits >= 1 and len(vtoks[0]) >= 4:
            best = max(best, 0.82)
        if hits and len(vtoks) >= 2 and hits >= 2:
            best = max(best, 0.55 * hits / max(1, len(vtoks)))
    return best


def _score_character(query_norm: str, entry: WorkEntry) -> float:
    best = 0.0
    # Do not treat the work's author surname as a "character" hit (Пушкин in meta
    # tokens would otherwise bind every Pushkin file to «творчество Пушкина»).
    author_block = {_norm(entry.author_key or ""), _translit(_norm(entry.author_key or ""))}
    author_block |= {
        "пушкин",
        "пушкина",
        "лермонтов",
        "лермонтова",
        "толстой",
        "толстого",
        "гоголь",
        "гоголя",
        "чехов",
        "чехова",
    }
    for ch in entry.character_tokens or []:
        cn = _norm(ch)
        # Skip noisy banner/meta tokens
        if len(cn) < 5 or cn in _STOP:
            continue
        if cn in author_block or _translit(cn) in author_block:
            continue
        if re.search(r"(автор|источник|жанр|wikisource|часть|глава)", cn):
            continue
        if re.search(rf"(?<![а-яa-z]){re.escape(cn)}(?![а-яa-z])", query_norm):
            best = max(best, 0.95)
            continue
        # Latin filename token vs RU surface (onegin ↔ онегина)
        tr = _translit(cn)
        qtr = _translit(query_norm)
        if len(tr) >= 5 and re.search(rf"(?<![a-z]){re.escape(tr)}[a-z]{{0,3}}(?![a-z])", qtr):
            best = max(best, 0.92)
            continue
        # prefix only for longer names (печорина → печорин)
        if len(cn) < 6:
            continue
        cs = _stem(cn, 6)
        for qt in _tokens(query_norm):
            if len(qt) < 6:
                continue
            qs = _stem(qt, 6)
            if qs.startswith(cs) or cs.startswith(qs):
                best = max(best, 0.8)
            qtr_tok = _translit(qt)
            # Require 6-char translit prefix to avoid мертв* collisions across works.
            if len(tr) >= 6 and len(qtr_tok) >= 6 and (
                qtr_tok.startswith(tr[:6]) or tr.startswith(qtr_tok[:6])
            ):
                best = max(best, 0.85)
    return best


def match_works_in_question(
    question: str,
    index: dict[str, WorkEntry],
    *,
    quoted_title: str | None = None,
    author_key: str | None = None,
    min_score: float = 0.62,
    top_k: int = 5,
) -> tuple[list[WorkMatch], list[WorkMatch]]:
    """Return (matches, nearest_if_missing)."""

    qn = _norm(question)
    scored: list[WorkMatch] = []
    for entry in index.values():
        score = 0.0
        reasons: list[str] = []
        if quoted_title:
            qt = _norm(quoted_title)
            # Whole-word containment: «Метель» ⊂ «… Метель, часть 1»
            title_n = _norm(entry.title or "")
            variants_n = " | ".join([title_n, *(_norm(v) for v in (entry.title_variants or [])[:8])])
            if len(qt) >= 4 and re.search(
                rf"(?<![а-яa-z0-9]){re.escape(qt)}(?![а-яa-z0-9])",
                variants_n,
            ):
                score = max(score, 0.93)
                reasons.append("quoted_title")
            # Oblique cases: stem_ru(«метели») == stem_ru(«метель»)
            qt_stem = _stem(qt)
            title_stem = _stem(title_n.split()[-1] if title_n.split() else title_n)
            if (
                len(qt) >= 4
                and qt_stem
                and title_stem
                and len(qt_stem) >= 4
                and (qt_stem == title_stem or qt_stem.startswith(title_stem) or title_stem.startswith(qt_stem))
            ):
                score = max(score, 0.9)
                reasons.append("quoted_title")
            ts = _score_title(qt, entry)
            if ts >= 0.55:
                score = max(score, 0.75 + 0.25 * ts)
                reasons.append("quoted_title")
        ts = _score_title(qn, entry)
        if ts >= 0.55:
            score = max(score, ts)
            reasons.append("title")
        cs = _score_character(qn, entry)
        if cs >= 0.8:
            score = max(score, cs)
            reasons.append("character")
        # filename stem literal in question (avoid tiny stems like "mir")
        for st in entry.filename_stems:
            sn = _norm(st.replace("_", " "))
            if len(sn) >= 5 and sn in qn:
                score = max(score, 0.72)
                reasons.append("stem")
            tr = _translit(sn)
            if tr and len(tr) >= 6 and tr in _translit(qn):
                score = max(score, 0.68)
                reasons.append("translit_stem")
        if author_key and entry.author_key:
            same = authors_compatible(author_key, entry.author_key)
            if same and score > 0:
                score = min(1.0, score + 0.12)
                reasons.append("author_boost")
            elif author_key and quoted_title and score > 0 and not same:
                # Homonym with explicit author: demote other authors' same title.
                score *= 0.45
        if score >= min_score:
            scored.append(
                WorkMatch(
                    work_key=entry.work_key,
                    title=entry.title,
                    author_key=entry.author_key,
                    score=round(score, 3),
                    stems=list(entry.filename_stems),
                    filenames=list(entry.filenames),
                    reason="+".join(dict.fromkeys(reasons)) or "score",
                )
            )
    scored.sort(key=lambda m: m.score, reverse=True)
    # If the user quoted a title, keep only title/quoted hits (ignore stray character hits).
    if quoted_title:
        qt_hits = [m for m in scored if "quoted_title" in (m.reason or "")]
        if qt_hits:
            # Prefer explicit quoted_title hits; drop generic title-only TOC noise.
            scored = qt_hits
        else:
            scored = []
        # Author + quoted title (homonyms): keep matching author when present.
        if author_key and scored:
            same_auth = [m for m in scored if authors_compatible(author_key, m.author_key)]
            if same_auth:
                scored = same_auth
    # Keep a tight cluster around the best hit; for multi-character compares
    # also keep the best hit per author when several characters are named.
    if scored:
        best = scored[0].score
        primary = [m for m in scored if m.score >= best - 0.08]
        if not quoted_title:
            by_auth: dict[str, WorkMatch] = {}
            for m in scored:
                if "character" not in (m.reason or ""):
                    continue
                if m.score < 0.85:
                    continue
                a = _norm(m.author_key or "") or m.work_key
                prev = by_auth.get(a)
                if not prev or m.score > prev.score:
                    by_auth[a] = m
            if len(by_auth) >= 2:
                primary = list(by_auth.values())
                primary.sort(key=lambda x: x.score, reverse=True)
        scored = primary[: max(top_k, 6)]
    matches = scored[: max(top_k, len(scored))]

    # Expand cycle parts: other files that share the same character token + author.
    # Never expand across a pack/collection slug (would glue the whole corpus).
    if (
        matches
        and not quoted_title
        and "character" in (matches[0].reason or "")
        and not is_pack_like_author(matches[0].author_key)
    ):
        auth = _norm(matches[0].author_key or "")
        # Character tokens from the query that hit the top match
        hit_chars = []
        top_entry = index.get(matches[0].work_key)
        if top_entry:
            for ch in top_entry.character_tokens or []:
                cn = _norm(ch)
                if len(cn) >= 5 and re.search(rf"(?<![а-яa-z]){re.escape(cn[:5])}", qn):
                    hit_chars.append(cn)
        extra_matches: list[WorkMatch] = []
        have = {m.work_key for m in matches}
        for entry in index.values():
            if entry.work_key in have:
                continue
            if auth and _norm(entry.author_key or "") != auth:
                continue
            if is_pack_like_author(entry.author_key):
                continue
            chars = {_norm(c) for c in (entry.character_tokens or [])}
            if any(any(h[:5] == c[:5] for c in chars if len(c) >= 5) for h in hit_chars):
                extra_matches.append(
                    WorkMatch(
                        work_key=entry.work_key,
                        title=entry.title,
                        author_key=entry.author_key,
                        score=matches[0].score * 0.9,
                        stems=list(entry.filename_stems),
                        filenames=list(entry.filenames),
                        reason="character_cycle",
                    )
                )
        matches = matches + extra_matches

    # Pack-scoped character floods → keep title/stem hits or a single best match.
    if matches and all(is_pack_like_author(m.author_key) for m in matches):
        titled = [
            m
            for m in matches
            if any(tag in (m.reason or "") for tag in ("title", "stem", "quoted_title", "translit_stem"))
        ]
        if titled:
            matches = titled[:3]
        else:
            matches = matches[:1]

    nearest: list[WorkMatch] = []
    if quoted_title and not matches:
        # nearest by title score only (include weak partials for honest suggestions)
        near_scored: list[WorkMatch] = []
        qt = _norm(quoted_title)
        for entry in index.values():
            ts = _score_title(qt, entry)
            if ts <= 0:
                # soft: shared stem with multi-token title
                qst = {_stem(t) for t in _tokens(qt)}
                est = {_stem(t) for t in _tokens(entry.title)}
                inter = len(qst & est)
                if inter:
                    ts = 0.15 * inter
                else:
                    continue
            near_scored.append(
                WorkMatch(
                    work_key=entry.work_key,
                    title=entry.title,
                    author_key=entry.author_key,
                    score=round(ts, 3),
                    stems=list(entry.filename_stems),
                    filenames=list(entry.filenames),
                    reason="nearest_title",
                )
            )
        near_scored.sort(key=lambda m: m.score, reverse=True)
        nearest = near_scored[:5]
    return matches, nearest


def expand_stems_from_matches(matches: list[WorkMatch]) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    skip = set(_PACK_SLUGS) | {"txt", "pdf", "docx", "md"}
    for m in matches:
        for s in m.stems:
            sl = s.lower()
            if len(sl) >= 3 and sl not in seen and sl not in skip:
                seen.add(sl)
                out.append(sl)
        # Distinctive filename token only (title after __ / last title-like parts).
        for fn in m.filenames:
            base = re.sub(r"\.(txt|pdf|docx|md)$", "", (fn or "").split("/")[-1], flags=re.I)
            if "__" in base:
                right = base.split("__", 1)[-1]
                for tok in re.findall(r"[\wа-яА-ЯёЁ]{4,}", right, flags=re.UNICODE):
                    p = tok.lower()
                    if p not in seen and p not in skip:
                        seen.add(p)
                        out.append(p)
                continue
            parts = [p.lower() for p in base.split("_") if p]
            if parts and parts[0] in skip:
                parts = parts[1:]
            if parts and parts[0].isdigit():
                parts = parts[1:]
            if parts and re.match(r"^[a-z]+$", parts[0]) and len(parts) > 1:
                # drop author token
                parts = parts[1:]
            for p in parts:
                if len(p) >= 4 and p not in seen and p not in skip:
                    seen.add(p)
                    out.append(p)
    return out

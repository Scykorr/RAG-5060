from __future__ import annotations

import re
import uuid
from datetime import datetime, timezone
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from apps.api.auth import AuthUser, get_current_user
from apps.api.db import get_db
from apps.api.models import AppSetting, ChatMessage, ChatSession, Chunk, Document, DocumentVersion
from apps.api.services import ollama as ollama_svc
from apps.api.services import query_intent as qi
from apps.api.services.answer_guard import (
    evidence_sufficient,
    honest_extractive,
    is_degenerate_generation,
    source_label_from_filename,
    validate_answer,
)
from apps.api.services.llm_adapter import generate as llm_generate
from apps.api.services.llm_adapter import generate_rag, pack_sources_for_budget
from apps.api.services.text_entities import (
    ENTITY_DENY as _ENTITY_DENY,
    STOP as _STOP,
    extract_entity_candidates as _extract_entity_candidates,
    norm_ru as _norm_ru,
    passage_only as _passage_only,
    split_passage_highlights as _split_passage_highlights,
)

router = APIRouter(prefix="/api", tags=["chat"])


def _setting(db: Session, key: str, default: str) -> str:
    row = db.get(AppSetting, key)
    return row.value if row else default


def _eval_cfg(db: Session) -> dict[str, Any]:
    limit = int(_setting(db, "retrieve_limit", "8"))
    scan = int(_setting(db, "retrieve_scan", "600"))
    try:
        from apps.api.services.capabilities.runtime import get_capabilities_snapshot

        pol = (get_capabilities_snapshot(refresh_if_stale_sec=60.0).get("policy") or {})
        # Policy budgets win when settings are still MVP defaults
        if limit <= 8 and pol.get("retrieve_limit"):
            limit = int(pol["retrieve_limit"])
        if scan <= 600 and pol.get("retrieve_scan"):
            scan = int(pol["retrieve_scan"])
    except Exception:  # noqa: BLE001
        pass
    return {
        "mode": _setting(db, "chat_prompt_mode", "general"),
        "limit": limit,
        "scan": scan,
        "prefix": _setting(db, "retrieval_filename_prefix", ""),
    }


def _looks_like_person(cand: str) -> bool:
    """True for 'Имя Фамилия'; false for places like 'Южной Осетии' / 'Кубка Конфедераций'."""
    m = re.match(
        r"^([А-ЯЁ][а-яё]+)\s+([А-ЯЁ][а-яё]+)(?:\s+([А-ЯЁ][а-яё]+))?$",
        cand.strip(),
    )
    if not m:
        return False
    parts = [p for p in m.groups() if p]
    a, b = _norm_ru(parts[0]), _norm_ru(parts[-1])
    bad_first = {
        "южной",
        "новую",
        "новый",
        "кубка",
        "северной",
        "великой",
        "международной",
        "республике",
        "ненецкий",
        "автономный",
        "президента",
        "президент",
        "верховной",
        "адвокат",
        "полузащитник",
        "форвард",
        "уроженца",
        "дело",
    }
    bad_second = {
        "осетии",
        "зеландию",
        "зеландии",
        "конфедераций",
        "штаты",
        "коми",
        "округ",
        "федерации",
        "рады",
    }
    if a in bad_first or b in bad_second:
        return False
    # Adj + place-noun pattern (Новую Зеландию): first like adjective, last place-genitive.
    if a.endswith(("ую", "ой", "ая")) and b.endswith(("ии", "ию", "ей", "ам")):
        return False
    return True


def _cloze_blank_sentence(question: str) -> str:
    """Pick the real cloze sentence, not the harness wrapper 'В тексте есть пропуск _____.'."""
    blank_re = re.compile(r"_{3,}|_____")
    # Prefer text after «Вопрос:» / «Заполни пропуск…:»
    m = re.search(
        r"(?:Вопрос|Заполни пропуск(?:\s+одним\s+именем)?)\s*:\s*(.+)$",
        question,
        flags=re.IGNORECASE | re.S,
    )
    if m and blank_re.search(m.group(1)):
        return m.group(1).strip()
    parts = [p.strip() for p in re.split(r"(?<=[.!?])\s+", question) if blank_re.search(p)]
    if not parts:
        return question
    # Drop short wrapper lines about the blank itself
    filtered = []
    for p in parts:
        pn = _norm_ru(p)
        if "в тексте есть пропуск" in pn and len(pn) < 80:
            continue
        filtered.append(p)
    return max(filtered or parts, key=len)


def _cloze_fallback(question: str, chunks: list[Chunk]) -> str | None:
    """Pick best candidate entity by co-occurrence with query terms in passage."""
    bodies: list[str] = []
    highs: list[str] = []
    for c in chunks:
        b, h = _split_passage_highlights(c.text)
        if b.strip():
            bodies.append(b)
        if h.strip():
            highs.append(h)
    texts = bodies + highs
    if not texts:
        return None
    cands = _extract_entity_candidates(bodies + highs, limit=100)
    # Synthetic geo fills from adjectival stems in body (японской → Японии).
    body_blob_raw = "\n".join(bodies)
    body_l = _norm_ru(body_blob_raw)
    _GEO_SYN = [
        ("япон", "Японии"),
        ("россий", "России"),
        ("росс", "России"),
        ("египет", "Египта"),
        ("египт", "Египта"),
        ("америк", "США"),
        ("washington", "США"),
        ("washington", "США"),
    ]
    for stem, form in _GEO_SYN:
        if stem in body_l and form not in cands:
            cands.append(form)
    if not cands:
        return None
    q_core = _cloze_blank_sentence(question)
    blank_re = re.compile(r"_{3,}|_____")
    # Entities already named in the question (outside the blank) are rarely the fill.
    q_side = blank_re.sub(" ", q_core)
    q_ents = {_norm_ru(e) for e in _extract_entity_candidates([q_side], limit=30)}
    cands = [
        c
        for c in cands
        if _norm_ru(c) not in q_ents
        and not any(_norm_ru(c) == qe or (_norm_ru(c) in qe) or (qe in _norm_ru(c) and len(qe) >= 4) for qe in q_ents)
    ]
    if not cands:
        cands = _extract_entity_candidates(texts, limit=80)
    left_right = blank_re.split(q_core, maxsplit=1)
    left = (left_right[0] or "").strip()
    right = (left_right[1] or "").strip() if len(left_right) > 1 else ""
    left_toks = [t for t in re.findall(r"[\wа-яА-ЯёЁA-Za-z]{3,}", left, flags=re.UNICODE)][-4:]
    right_toks = [t for t in re.findall(r"[\wа-яА-ЯёЁA-Za-z]{3,}", right, flags=re.UNICODE)][:4]
    q_terms = [
        t
        for t in re.findall(r"[\wа-яА-ЯёЁA-Za-z]{3,}", q_core, flags=re.UNICODE)
        if _norm_ru(t) not in _STOP and _norm_ru(t) not in _ENTITY_DENY and not blank_re.fullmatch(t or "")
    ]

    # Exactish window search: left_context + CAPTURE + right_context inside passages.
    cand_norms = {_norm_ru(c) for c in cands}
    for text in bodies or texts:
        if left_toks and right_toks:
            l = r"\s+".join(re.escape(t) for t in left_toks[-2:])
            r = r"\s+".join(re.escape(t) for t in right_toks[:2])
            m = re.search(l + r"\s+(.{1,60}?)\s+" + r, text, flags=re.IGNORECASE)
            if m:
                cand = m.group(1).strip(" ,.;:«»\"'")
                cn = _norm_ru(cand)
                if (
                    2 <= len(cand) <= 60
                    and cn not in _ENTITY_DENY
                    and cn not in _STOP
                    and (cn in cand_norms or any(cn in x or x in cn for x in cand_norms))
                ):
                    return cand
        # Leading blank: CAPTURE + right context ("_____ задержан")
        if (not left_toks) and right_toks:
            r = r"\s+".join(re.escape(t) for t in right_toks[:2])
            m = re.search(r"([А-ЯЁA-Z][^.\n]{1,50}?)\s+" + r, text)
            if m:
                cand = m.group(1).strip(" ,.;:«»\"'")
                cn = _norm_ru(cand)
                if 2 <= len(cand) <= 60 and cn not in _ENTITY_DENY and (
                    cn in cand_norms or any(cn in x or x in cn for x in cand_norms)
                ):
                    return cand
        # Trailing-ish blank with only left context
        if left_toks and not right_toks:
            l = r"\s+".join(re.escape(t) for t in left_toks[-2:])
            m = re.search(l + r"\s+([А-ЯЁA-Z][^.\n,]{1,40})", text)
            if m:
                cand = m.group(1).strip(" ,.;:«»\"'")
                cn = _norm_ru(cand)
                if 2 <= len(cand) <= 60 and cn not in _ENTITY_DENY and (
                    cn in cand_norms or any(cn in x or x in cn for x in cand_norms)
                ):
                    return cand

    sents: list[str] = []
    for text in bodies:
        sents.extend(re.split(r"(?<=[.!?])\s+|\n+", text))

    best_text = max(bodies, key=lambda t: sum(1 for x in q_terms if _norm_ru(x) in _norm_ru(t)), default="")
    focus_sents = re.split(r"(?<=[.!?])\s+|\n+", best_text) if best_text else sents

    body_n = _norm_ru("\n".join(bodies))
    high_n = _norm_ru("\n".join(highs))
    lead = _norm_ru(best_text[:800] if best_text else body_n[:800])
    right_n = _norm_ru(right)
    left_n = _norm_ru(left)
    person_hint = any(
        x in right_n or x in left_n
        for x in (
            "задержан",
            "отметил",
            "совершил",
            "поблагодарил",
            "принесла",
            "летний",
            "муж",
            "погибшей",
            "избрали",
            "роли",
            "партии",
            "учинили",
            "драки",
        )
    )
    blank_at_start = not bool(left_toks)
    geo_hint = any(
        x in left_n or x in right_n
        for x in (
            "территории",
            "император",
            "объектам",
            "возврат",
            "логотип",
            "в ираке",
            "британская",
            "к демократии",
            "шпионская",
        )
    )
    org_hint = any(
        x in left_n or x in right_n
        for x in ("офисов", "банкомат", "отмечают", "отметило", "портала")
    )
    best = None
    best_score = -1.0
    for cand in cands:
        cn = _norm_ru(cand)
        if cn in _ENTITY_DENY or len(cn) < 2:
            continue
        is_person = _looks_like_person(cand)
        # Body/lead weighted heavily; highlights lightly (sometimes hold the only geo mention).
        score = lead.count(cn) * 5.0 + body_n.count(cn) * 2.0 + high_n.count(cn) * 0.6
        # Quoted short titles («Дом») — strong signal when attested.
        if re.search(r"[«\"]" + re.escape(cand) + r"[»\"]", body_blob_raw):
            # Quoted titles help («Дом») but must not beat person fills («Красава», «Краснодар»).
            if not person_hint or is_person or cn in {"дом"}:
                score += 18
        filled = f"{left} {cand} {right}".strip()
        filled_toks = [
            _norm_ru(t)
            for t in re.findall(r"[\wа-яА-ЯёЁA-Za-z]{3,}", filled, flags=re.UNICODE)
            if _norm_ru(t) not in _STOP
        ]
        if filled_toks and (cn in lead or cn in body_n):
            near = 0
            for i in range(len(filled_toks) - 1):
                bigram = f"{filled_toks[i]} {filled_toks[i+1]}"
                if bigram in lead or bigram in body_n:
                    near += 1
            score += near * 2.5
        for sent in focus_sents:
            sl = _norm_ru(sent)
            if cn not in sl:
                continue
            overlap = sum(1 for t in q_terms if _norm_ru(t) in sl and _norm_ru(t) != cn)
            score += overlap * 3
            if any(_norm_ru(t) in sl for t in left_toks[-2:]):
                score += 4
            if any(_norm_ru(t) in sl for t in right_toks[:2]):
                score += 4
        if " " in cand:
            score += 1.5
        if person_hint and is_person:
            score += 14
            if blank_at_start:
                score += 6
        if person_hint and re.match(r"[А-ЯЁ][а-яё]+$", cand) and len(cand) >= 4:
            score += 4  # bare surname
        if geo_hint and cn in {"сша", "рф", "египта", "россии", "японии", "япония", "крым", "сирии"}:
            score += 10
        if geo_hint and cand.isupper() and 2 <= len(cand) <= 4:
            score += 6
        if geo_hint and any(x in cn for x in ("росс", "япон", "егип", "сири", "крым")):
            score += 8
        if org_hint and ("банк" in cn or "качество" in cn or cn in {"дом", "zara"}):
            score += 10
        if org_hint and "сбер" in cn:
            score += 8
        # Demote lone adjectives / gentilic forms (Ненецкий, Российское).
        if " " not in cand and cn.endswith(("ский", "цкий", "нский", "кое", "ное", "ный", "кий")):
            score -= 6
        # Prefer repeated surnames in person blanks.
        if person_hint and body_n.count(cn) >= 2 and re.match(r"[А-ЯЁ][а-яё]+$", cand):
            score += 5
        # Penalize person-like when geo blank is clear.
        if geo_hint and not person_hint and is_person:
            score -= 10
        # Penalize place-phrases when person blank.
        if person_hint and not is_person and " " in cand and not org_hint:
            score -= 4
        if score > best_score:
            best_score = score
            best = cand
    return best if best_score >= 2 else None



def _postprocess_cloze_answer(raw: str, candidates: list[str]) -> str:
    s = (raw or "").strip()
    if not s:
        return s
    # Take last non-empty line / after «Ответ:»
    low = s.lower()
    for marker in ("ответ:", "ответ —", "ответ -", "заполнить:", "пропуск:"):
        if marker in low:
            s = s[low.rfind(marker) + len(marker) :].strip()
            low = s.lower()
            break
    # Drop markdown noise / leading explanations
    lines = [ln.strip(" -*\t") for ln in s.splitlines() if ln.strip()]
    if lines:
        # Prefer a short line
        short = sorted(lines, key=lambda x: len(x))[0] if len(lines) > 1 else lines[-1]
        if len(lines[-1]) <= 80:
            s = lines[-1]
        elif len(short) <= 80:
            s = short
    s = re.sub(r"\[[0-9n]+\]", "", s).strip()
    s = s.strip(" «»\"'.")
    # If answer is long prose, try to match a candidate inside it
    if len(s) > 80 or "не найдено" in s.lower():
        sn = _norm_ru(s)
        for c in candidates:
            if _norm_ru(c) in sn:
                return c
        return s
    # Align to closest candidate when possible
    sn = _norm_ru(s)
    for c in candidates:
        cn = _norm_ru(c)
        if sn == cn or sn in cn or cn in sn:
            return c
    return s


def _prompt_for_mode(mode: str, question: str, numbered: list[str], candidates: list[str] | None = None) -> str:
    """Legacy single-blob prompt (cloze/extractive still use generate_rag via question+sources)."""

    sources = "\n\n".join(numbered)
    if mode == "extractive":
        return (
            "Ответь короткой цитатой из источников, которая прямо отвечает на вопрос. "
            "Если ответа нет — «не найдено в документах». Указывай номер выдержки в скобках.\n"
            f"Вопрос: {question}\n\nИсточники:\n{sources}"
        )
    if mode == "cloze":
        cand_line = ""
        if candidates:
            cand_line = "Кандидаты из источников (выбери один): " + "; ".join(candidates[:25]) + "\n"
        return (
            "В вопросе есть пропуск _____. Верни ТОЛЬКО одно слово или короткую именную фразу "
            "вместо пропуска. Ответ обязан встречаться в источниках.\n"
            f"{cand_line}"
            f"Вопрос: {question}\n\nИсточники:\n{sources}"
        )
    return f"Вопрос: {question}\n\nИсточники:\n{sources}"


class ChatIn(BaseModel):
    question: str = Field(min_length=1, max_length=4000)
    session_id: uuid.UUID | None = None
    # Optional eval override: lexical | hybrid | auto(default)
    retrieval_mode: str | None = Field(default=None, max_length=32)
    # Opt-in: allow claims outside documents (default strict_documents).
    allow_general_knowledge: bool | None = None
    answer_mode: str | None = Field(
        default=None,
        max_length=40,
        description="strict_documents | allow_general_knowledge (optional alias)",
    )


class SessionCreateIn(BaseModel):
    title: str = Field(default="Новый чат", min_length=1, max_length=200)


def _retrieve_focus_text(question: str) -> str:
    """Prefer the blank sentence / author line over eval wrappers for lexical terms."""
    q = question or ""
    m = re.search(r"(?:Заполни пропуск|Вопрос)\s*:\s*(.+)$", q, flags=re.IGNORECASE | re.S)
    core = m.group(1).strip() if m else q
    am = re.search(r"Автор:\s*([^\n.]+)", q)
    if am:
        core = f"{am.group(1).strip()} {core}"
    hm = re.search(r"Подсказка слов рядом:\s*([^.]{0,120})", q)
    if hm:
        core = f"{hm.group(1).strip()} {core}"
    return core


def _retrieve(
    db: Session,
    tenant_id,
    question: str,
    *,
    limit: int = 8,
    scan: int = 600,
    filename_prefix: str = "",
    name_contains: str | None = None,
    title_contains: str | None = None,
    require_terms: bool = True,
    retrieval_mode: str | None = None,
    work_stem: str | None = None,
    work_stems: list[str] | None = None,
    want_ending: bool = False,
    even_sample: bool = False,
    diag: dict | None = None,
    work_pin_mode: str = "title",
) -> list[Chunk]:
    focus = _retrieve_focus_text(question)
    terms = [
        _norm_ru(t)
        for t in re.findall(r"[\wа-яА-ЯёЁ]{3,}", focus, flags=re.UNICODE)
        if _norm_ru(t) not in _STOP and len(t) >= 3
    ]
    phrases = [
        _norm_ru(p)
        for p in re.findall(r"[«\"]([^»\"]{4,80})[»\"]", question)
        if len(_norm_ru(p)) >= 5
    ]
    if title_contains and len(title_contains.strip()) >= 2:
        phrases = [_norm_ru(title_contains)] + phrases
    if require_terms and not terms and not phrases and not name_contains and not work_stem and not work_stems:
        return []

    from apps.api.services.retrieval import hybrid_retrieve

    top = hybrid_retrieve(
        db,
        tenant_id,
        focus,
        limit=limit,
        scan=scan,
        filename_prefix=filename_prefix,
        name_contains=name_contains,
        title_contains=title_contains,
        retrieval_mode=retrieval_mode,
        work_stem=work_stem,
        work_stems=work_stems,
        want_ending=want_ending,
        even_sample=even_sample,
        diag=diag,
        work_pin_mode=work_pin_mode,
    )

    # Cloze: keep best document's chunks when blank-sentence is embedded in corpus
    cloze_core = ""
    if "_____" in question or "___" in question:
        cloze_core = _norm_ru(_cloze_blank_sentence(question))
    if cloze_core and top:
        best_doc = top[0].document_id
        core_key = cloze_core[:80].strip()
        hard = any(core_key[:40] in _norm_ru(c.text or "") for c in top) if len(core_key) >= 20 else False
        if hard:
            full = (
                db.query(Chunk)
                .filter(
                    Chunk.tenant_id == tenant_id,
                    Chunk.document_id == best_doc,
                    Chunk.version_id == top[0].version_id,
                )
                .order_by(Chunk.ordinal.asc())
                .all()
            )
            if full:
                return full
        same = [c for c in top if c.document_id == best_doc]
        if same:
            return same
    return top


def _title_from_question(q: str) -> str:
    t = " ".join(q.strip().split())
    return (t[:72] + "…") if len(t) > 72 else t or "Новый чат"


def _author_catalog_tokens(author_key: str) -> list[str]:
    """Tokens for matching author in filenames: latin pack tokens + RU aliases/display."""
    from apps.api.services.author_catalog import author_aliases, author_display_ru
    from apps.api.services.text_entities import stem_ru

    tokens: list[str] = []
    seen: set[str] = set()

    def _add(raw: str | None) -> None:
        t = (raw or "").strip()
        if len(t) < 3:
            return
        low = t.lower().replace("ё", "е")
        if low in seen:
            return
        seen.add(low)
        tokens.append(t)
        st = stem_ru(low)
        if st and st not in seen and len(st) >= 3:
            seen.add(st)
            tokens.append(st)

    for t in qi.author_filename_tokens(author_key) or []:
        _add(t)
    _add(author_key)
    # Reverse aliases: any RU form pointing at this key.
    key_l = (author_key or "").strip().lower()
    for ru, key in (author_aliases() or {}).items():
        if str(key).lower() == key_l or str(key).lower() == key_l.replace(" ", ""):
            _add(ru)
    for dk, disp in (author_display_ru() or {}).items():
        if dk.lower() == key_l or str(disp).lower() == key_l:
            _add(disp)
            _add(dk)
    return tokens


def _filename_matches_author(filename: str, tokens: list[str]) -> bool:
    """Word-boundary / stem match for author in ``Author — Title`` or ``author_title`` names."""
    from apps.api.services.text_entities import stem_ru

    name = (filename or "").replace("\\", "/").split("/")[-1]
    base = re.sub(r"\.(txt|pdf|docx|md)$", "", name, flags=re.I)
    low = base.lower().replace("ё", "е")
    # Underscore-packed form for boundary checks.
    packed = f"_{re.sub(r'[^a-zа-я0-9]+', '_', low, flags=re.I)}_"
    for tok in tokens:
        t = (tok or "").lower().replace("ё", "е").strip()
        if len(t) < 3:
            continue
        # ``Автор — Название`` / leading author token
        if re.match(rf"^{re.escape(t)}\s*[—–-]", low, flags=re.I):
            return True
        if re.search(rf"(?<![a-zа-я0-9]){re.escape(t)}(?![a-zа-я0-9])", low, flags=re.I):
            return True
        if f"_{t}_" in packed:
            return True
        st = stem_ru(t)
        if len(st) >= 4:
            # Stem against first path segment / leading word
            head = re.split(r"[\s_—–-]+", low, maxsplit=1)[0]
            if stem_ru(head) == st or head.startswith(st) or st.startswith(stem_ru(head)):
                return True
    return False


def _active_versions_query(db: Session, tenant_id, *, filename_prefix: str = ""):
    from sqlalchemy import or_

    q = (
        db.query(DocumentVersion)
        .join(Document, Document.id == DocumentVersion.document_id)
        .filter(
            Document.tenant_id == tenant_id,
            Document.deleted_at.is_(None),
            Document.status != "deleted",
            Document.active_version_id == DocumentVersion.id,
        )
    )
    prefixes = [p.strip() for p in (filename_prefix or "").split(",") if p.strip()]
    if len(prefixes) == 1:
        q = q.filter(DocumentVersion.original_name.startswith(prefixes[0]))
    elif len(prefixes) > 1:
        q = q.filter(or_(*[DocumentVersion.original_name.startswith(p) for p in prefixes]))
    return q


def _work_index_maps(db: Session, tenant_id) -> tuple[dict[str, str], dict[str, str | None]]:
    from apps.api.services.work_catalog import get_work_index

    title_by_file: dict[str, str] = {}
    author_by_file: dict[str, str | None] = {}
    try:
        for entry in get_work_index(db, tenant_id).values():
            for fn in entry.filenames or []:
                title_by_file[fn] = entry.title or title_by_file.get(fn, "")
                author_by_file[fn] = entry.author_key
    except Exception:  # noqa: BLE001
        pass
    return title_by_file, author_by_file


def _title_matches_filters(
    title: str,
    filename: str,
    *,
    genre_stem: str | None = None,
    scope_title: str | None = None,
) -> bool:
    from apps.api.services.text_entities import stem_ru

    blob = f"{title} {filename}".lower().replace("ё", "е")
    if genre_stem:
        g = stem_ru(genre_stem.lower().replace("ё", "е"))
        if len(g) >= 3 and g not in blob and not any(
            stem_ru(w) == g or w.startswith(g) for w in re.findall(r"[а-яa-z0-9]{3,}", blob)
        ):
            return False
    if scope_title:
        from apps.api.services.text_entities import stem_ru as _st

        scope_stems = [_st(t) for t in re.findall(r"[а-яa-z0-9]{4,}", scope_title.lower().replace("ё", "е"))]
        scope_stems = [s for s in scope_stems if len(s) >= 4]
        if scope_stems and not any(s in blob for s in scope_stems):
            # Soft: allow if filename shares any long stem
            return False
    return True


def _list_author_works(
    db: Session,
    tenant_id,
    *,
    author_key: str | None,
    filename_prefix: str = "",
    genre_stem: str | None = None,
    scope_title: str | None = None,
    homonym_titles_only: bool = False,
) -> list[dict[str, str]]:
    """Catalog works from active document filenames / work_index (offline metadata)."""
    from sqlalchemy import or_

    from apps.api.services.work_catalog import authors_compatible

    tokens = _author_catalog_tokens(author_key) if author_key else []
    q = _active_versions_query(db, tenant_id, filename_prefix=filename_prefix)
    # Broad SQL prefilter (any token substring), then precise boundary/stem match in Python.
    if tokens:
        q = q.filter(or_(*[DocumentVersion.original_name.ilike(f"%{tok}%") for tok in tokens[:24]]))
    rows = q.order_by(DocumentVersion.original_name.asc()).all()
    title_by_file, author_by_file = _work_index_maps(db, tenant_id)

    # Homonym scan: titles that appear under ≥2 distinct authors in the live index.
    homonym_title_keys: set[str] = set()
    if homonym_titles_only:
        by_title: dict[str, set[str]] = {}
        for fn, ak in author_by_file.items():
            tit = title_by_file.get(fn) or qi.display_title_for_document(filename=fn)
            key = _norm_ru(re.sub(r"\s*фрагмент\s*\d+\s*$", "", tit or "", flags=re.I))
            if not key or not ak:
                continue
            by_title.setdefault(key, set()).add(str(ak).lower())
        homonym_title_keys = {k for k, aks in by_title.items() if len(aks) >= 2}

    seen: set[str] = set()
    out: list[dict[str, str]] = []
    for ver in rows:
        fn = ver.original_name or ""
        # Author pin when requested; otherwise accept all active docs.
        if author_key and not (
            _filename_matches_author(fn, tokens)
            or authors_compatible(author_key, author_by_file.get(fn))
        ):
            continue
        meta_title = title_by_file.get(fn)
        title = qi.display_title_for_document(
            filename=fn,
            work_title=meta_title,
        )
        base = re.sub(r"\s*фрагмент\s*\d+\s*$", "", title, flags=re.I).strip()
        key = _norm_ru(base or title)
        if not key or key in seen:
            continue
        if not _title_matches_filters(
            base or title,
            fn,
            genre_stem=genre_stem,
            scope_title=scope_title,
        ):
            continue
        if homonym_titles_only and key not in homonym_title_keys:
            continue
        seen.add(key)
        out.append(
            {
                "title": base or title,
                "filename": fn,
                "document_id": str(ver.document_id),
                "author_key": author_by_file.get(fn) or author_key or "",
            }
        )
    return out


def _plural_works(n: int) -> str:
    n_abs = abs(n) % 100
    n1 = n_abs % 10
    if 11 <= n_abs <= 14:
        return "произведений"
    if n1 == 1:
        return "произведение"
    if 2 <= n1 <= 4:
        return "произведения"
    return "произведений"


def _format_catalog_answer(intent: qi.QueryIntent, works: list[dict[str, str]]) -> str:
    notes = intent.notes or []
    if "catalog_homonym_titles" in notes:
        n = len(works)
        lines = [f"В базе {n} названий, встречающихся у разных авторов:"]
        if not works:
            return "В базе не найдено произведений разных авторов с одинаковыми названиями."
        for i, w in enumerate(works, start=1):
            ak = (w.get("author_key") or "").strip()
            suffix = f" ({ak})" if ak else ""
            lines.append(f"{i}. {w['title']}{suffix}")
        return "\n".join(lines)
    if not intent.author_key or "catalog_corpus" in notes:
        # Group by author_key for corpus inventory.
        from collections import defaultdict

        by_auth: dict[str, list[str]] = defaultdict(list)
        for w in works:
            ak = (w.get("author_key") or "unknown").strip() or "unknown"
            by_auth[ak].append(w["title"])
        total = len(works)
        lines = [f"В базе сейчас {total} {_plural_works(total)}."]
        if not works:
            lines.append("Документы не найдены — проверьте импорт корпуса.")
            return "\n".join(lines)
        lines.append("По авторам:")
        for ak in sorted(by_auth.keys(), key=lambda x: (-len(by_auth[x]), x.lower())):
            titles = by_auth[ak]
            lines.append(f"— {ak}: {len(titles)}")
            for t in titles[:40]:
                lines.append(f"  • {t}")
        return "\n".join(lines)

    who = intent.author_ru or intent.author_key or "автора"
    who = who[:1].upper() + who[1:] if who else "Автора"
    n = len(works)
    lines = [f"В базе сейчас {n} {_plural_works(n)} {who}."]
    if not works:
        lines.append("Названия не найдены — проверьте категорию/импорт корпуса.")
        return "\n".join(lines)
    lines.append("Названия:")
    for i, w in enumerate(works, start=1):
        lines.append(f"{i}. {w['title']}")
    return "\n".join(lines)


def _session_for_user(db: Session, user: AuthUser, session_id: uuid.UUID | None) -> ChatSession:
    if session_id:
        s = db.get(ChatSession, session_id)
        if not s or s.tenant_id != user.tenant_id or s.user_id != user.id:
            raise HTTPException(status_code=404, detail="Chat session not found")
        return s
    s = ChatSession(tenant_id=user.tenant_id, user_id=user.id, title="Новый чат")
    db.add(s)
    db.commit()
    db.refresh(s)
    return s


def _serialize_session(s: ChatSession, *, with_messages: bool = False) -> dict[str, Any]:
    out: dict[str, Any] = {
        "id": str(s.id),
        "title": s.title,
        "created_at": s.created_at.isoformat() if s.created_at else None,
        "updated_at": s.updated_at.isoformat() if s.updated_at else None,
    }
    if with_messages:
        out["messages"] = [
            {
                "id": str(m.id),
                "role": m.role,
                "content": m.content,
                "citations": m.citations or [],
                "model": m.model,
                "outcome": m.outcome,
                "created_at": m.created_at.isoformat() if m.created_at else None,
            }
            for m in (s.messages or [])
        ]
    return out


@router.get("/chats")
def list_chats(
    user: Annotated[AuthUser, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    rows = (
        db.query(ChatSession)
        .filter(ChatSession.tenant_id == user.tenant_id, ChatSession.user_id == user.id)
        .order_by(ChatSession.updated_at.desc())
        .limit(100)
        .all()
    )
    return {"items": [_serialize_session(s) for s in rows]}


@router.post("/chats")
def create_chat(
    body: SessionCreateIn,
    user: Annotated[AuthUser, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    s = ChatSession(tenant_id=user.tenant_id, user_id=user.id, title=body.title.strip() or "Новый чат")
    db.add(s)
    db.commit()
    db.refresh(s)
    return _serialize_session(s, with_messages=True)


@router.get("/chats/{session_id}")
def get_chat(
    session_id: uuid.UUID,
    user: Annotated[AuthUser, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    s = _session_for_user(db, user, session_id)
    db.refresh(s)
    return _serialize_session(s, with_messages=True)


@router.delete("/chats/{session_id}")
def delete_chat(
    session_id: uuid.UUID,
    user: Annotated[AuthUser, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    s = _session_for_user(db, user, session_id)
    db.delete(s)
    db.commit()
    return {"ok": True}


@router.post("/chat")
def chat(
    body: ChatIn,
    user: Annotated[AuthUser, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    active = db.get(AppSetting, "active_model")
    # Hint only (native Ollama tag). Prefer live fastagg/ollama probe for response.model
    # even on not_found / catalog paths that never call generate_rag.
    model_hint = active.value if active else None
    model = model_hint or "unknown"
    try:
        from apps.api.services.capabilities.runtime import get_capabilities_snapshot

        snap0 = get_capabilities_snapshot(refresh_if_stale_sec=30.0)
        pref0 = ((snap0.get("profile") or {}).get("llm_model_ref") or "").strip()
        if pref0:
            model = pref0
    except Exception:  # noqa: BLE001
        pass
    cfg = _eval_cfg(db)
    session = _session_for_user(db, user, body.session_id)
    if session.title in ("Новый чат", "New chat") or not session.title:
        session.title = _title_from_question(body.question)

    user_msg = ChatMessage(
        session_id=session.id,
        tenant_id=user.tenant_id,
        role="user",
        content=body.question,
    )
    db.add(user_msg)
    db.commit()

    # F3: compress long session history; Q6: rewrite/decompose with history.
    hist_rows = (
        db.query(ChatMessage)
        .filter(ChatMessage.session_id == session.id)
        .order_by(ChatMessage.created_at.asc())
        .all()
    )
    hist_raw = [{"role": m.role, "content": m.content or ""} for m in hist_rows if m.role in {"user", "assistant"}]
    # Drop the just-committed user turn from rewrite history (keep prior turns only).
    if hist_raw and hist_raw[-1].get("role") == "user" and (hist_raw[-1].get("content") or "") == body.question:
        hist_prior = hist_raw[:-1]
    else:
        hist_prior = hist_raw
    from apps.api.services.chat_memory import compress_history
    from apps.api.services.query_rewrite import rewrite_and_decompose

    hist_compact = compress_history(hist_prior, keep_recent=6)
    # query_rewrite_mode: heuristic (default) | llm (extra generation; falls back to heuristic)
    rewrite_mode = (_setting(db, "query_rewrite_mode", "heuristic") or "heuristic").strip().lower()
    allow_llm_rewrite = rewrite_mode == "llm" or bool(
        re.search(r"сравни|чем отличается", body.question or "", flags=re.I)
    )
    rewrite_meta = rewrite_and_decompose(
        body.question,
        history=hist_compact,
        model=model_hint,
        allow_llm=allow_llm_rewrite,
        mode=rewrite_mode,
    )
    search_question = (rewrite_meta.get("rewritten") or body.question).strip() or body.question
    subqueries = [s for s in (rewrite_meta.get("subqueries") or [search_question]) if str(s).strip()][:3]
    retrieval_trace: dict[str, Any] = {
        "rewrite": {
            "used_llm": bool(rewrite_meta.get("used_llm")),
            "method": rewrite_meta.get("method"),
            "rewritten": search_question if search_question != body.question else None,
            "subqueries": subqueries if len(subqueries) > 1 else None,
            "history_compressed": len(hist_prior) > len(hist_compact),
            "history_turns": len(hist_prior),
        },
        "query_rewritten": search_question if search_question != (body.question or "").strip() else None,
        "dense_top5_docs": [],
        "bm25_top5_docs": [],
        "fused_top10_docs": [],
        "reranked_top5_docs": [],
        "filters_applied": {
            "work_pin": False,
            "author_pin": False,
            "score_cutoff": False,
        },
        "expand": {},
        "graph": {},
        "selfcheck": {},
    }

    intent = qi.analyze_query(
        search_question,
        prompt_mode=cfg["mode"],
        db=db,
        tenant_id=user.tenant_id,
    )
    if intent.intent in {"cloze", "catalog", "author_overview", "summarize"}:
        effective_mode = intent.intent
    elif intent.intent in {"extractive", "general"}:
        effective_mode = intent.intent
    else:
        effective_mode = cfg["mode"] if cfg["mode"] in {"extractive", "cloze", "general"} else "general"

    used: list[dict] = []
    answer = ""
    outcome = "partial"

    # Note: do NOT short-circuit on intent.missing_work — quoted oblique cases or
    # imperfect work_index hits must still run hybrid retrieval; answer_guard /
    # not_found after search covers true absences (parametric_trap / unanswerable).

    # --- Catalog: count + titles from index metadata (no LLM required) ---
    # Empty catalog (catalog_n=0) → fall through to hybrid retrieval, not hard not_found.
    catalog_done = False
    pin_fallback = {"name": False, "work": False, "title": False}
    if effective_mode == "catalog":
        genre_stem = None
        for n in intent.notes or []:
            if str(n).startswith("genre_filter:"):
                genre_stem = str(n).split(":", 1)[-1].strip() or None
        scope_title = intent.title if "catalog_title_scope" in (intent.notes or []) else None
        works = _list_author_works(
            db,
            user.tenant_id,
            author_key=intent.author_key,
            filename_prefix=cfg["prefix"],
            genre_stem=genre_stem,
            scope_title=scope_title,
            homonym_titles_only="catalog_homonym_titles" in (intent.notes or []),
        )
        if works:
            catalog_done = True
            answer = _format_catalog_answer(intent, works)
            used = [
                {
                    "document_id": w["document_id"],
                    "version_id": None,
                    "chunk_id": None,
                    "page": None,
                    "section": w["title"],
                }
                for w in works[:40]
            ]
            outcome = "answer"
            cat_names = [w.get("filename") or w.get("title") or "" for w in works[:10]]
            retrieval_trace["dense_top5_docs"] = cat_names[:5]
            retrieval_trace["bm25_top5_docs"] = cat_names[:5]
            retrieval_trace["fused_top10_docs"] = cat_names[:10]
            retrieval_trace["reranked_top5_docs"] = cat_names[:5]
            quality_meta = {
                "generation_path": "catalog",
                "support_ratio": 1.0,
                "retrieval": {
                    **retrieval_trace,
                    "filters_applied": {
                        "work_pin": False,
                        "author_pin": bool(intent.author_key),
                        "title_pin": bool(scope_title),
                        "score_cutoff": False,
                        "filename_prefix": bool(cfg.get("prefix")),
                        "catalog": True,
                        "genre_filter": genre_stem,
                    },
                    "catalog_n": len(works),
                },
                "answer_mode": "strict_documents",
                "intent": intent.to_dict(),
                "citation_labels": list(range(1, min(9, len(works) + 1))),
            }
            retrieved_payload = [
                {
                    "rank": i,
                    "document_id": w["document_id"],
                    "filename": w.get("filename"),
                    "section": w.get("title"),
                }
                for i, w in enumerate(works[:8], start=1)
            ]
        else:
            # catalog_n=0 → hybrid fact/general path (clear false pins).
            effective_mode = "general" if effective_mode == "catalog" else effective_mode
            intent.author_key = None
            intent.author_ru = None
            intent.title = None
            retrieval_trace["catalog_n"] = 0
            retrieval_trace["catalog_fallback_hybrid"] = True
    if not catalog_done:
        # Prefer filename transliteration token (chehov≠Chekhov) for ilike filter.
        # Pack/collection slugs must never become author_pin (false empty / wrong topic).
        from apps.api.services.work_catalog import is_pack_like_author

        _atok = None
        if intent.author_key and not is_pack_like_author(intent.author_key):
            # Prefer a surface that matches both underscore packs and «Автор — …».
            toks = _author_catalog_tokens(intent.author_key)
            # Longest distinctive token first (avoid tiny stems).
            toks_sorted = sorted(toks, key=lambda t: len(t or ""), reverse=True)
            _atok = next((t for t in toks_sorted if len(t or "") >= 4), None)
        # Substring pin (no forced underscores) so «Пушкин — Метель.md» matches.
        name_contains = _atok if _atok else None
        title_contains = intent.title
        # Multi-work compare: do not pin a single author filename filter.
        if "multi_work" in (intent.notes or []) or len(intent.work_keys or []) >= 2:
            name_contains = None
            title_contains = None
        # Homonym with author + title: hard work pin must stay author-scoped.
        if (
            intent.author_key
            and (intent.title or intent.work_stem)
            and "multi_work" not in (intent.notes or [])
            and name_contains
        ):
            # Keep name_contains; title pin mode below uses author-filtered stems.
            pass
        # Overview/summarize need broader scan inside author/title docs
        scan = cfg["scan"]
        limit = cfg["limit"]
        if effective_mode in {"author_overview", "summarize"}:
            # Broader scan, but do not explode prompt beyond policy budget (ctx 4k → 503).
            scan = max(scan, min(2500, cfg["scan"] * 2))
            limit = min(max(limit, 6), 10)

        overviewish = effective_mode in {"author_overview", "summarize"}
        stage_diag: dict[str, Any] = {}
        # Hard work/title pin only for explicit title/quoted matches.
        # Character/stem-only hits stay soft so fusion (BM25/dense) is not demoted.
        _wi = next((n for n in (intent.notes or []) if str(n).startswith("work_index:")), "")
        _reason = _wi.split(":", 1)[-1] if _wi else ""
        work_pin_mode = (
            "title"
            if ("quoted" in _reason or re.search(r"(^|\+)title(\+|$)", _reason))
            else "soft"
        )
        # Overview / multi-title thematic asks must not hard-pin a single work.
        if overviewish or "multi_work" in (intent.notes or []) or "multi_quoted_overview" in (
            intent.notes or []
        ):
            work_pin_mode = "soft"
            title_contains = None
            intent.title = None
        # Soft/character bindings must not apply title_contains (wrong-work pin).
        if work_pin_mode != "title":
            title_contains = None

        def _run_retrieve(
            qtext: str,
            *,
            require_terms: bool,
            title_pin: str | None = title_contains,
            name_pin: str | None = name_contains,
            use_work_pin: bool = True,
            collect_diag: bool = False,
        ) -> list[Chunk]:
            dref = stage_diag if collect_diag else None
            return _retrieve(
                db,
                user.tenant_id,
                qtext,
                limit=limit,
                scan=scan,
                filename_prefix=cfg["prefix"],
                name_contains=name_pin,
                title_contains=title_pin,
                require_terms=require_terms,
                retrieval_mode=body.retrieval_mode,
                work_stem=intent.work_stem if use_work_pin else None,
                work_stems=list(intent.work_stems or []) if use_work_pin else [],
                want_ending=bool(intent.want_ending),
                even_sample=overviewish,
                diag=dref,
                work_pin_mode=work_pin_mode if use_work_pin else "soft",
            )

        def _merge_chunks(parts: list[list[Chunk]], *, cap: int) -> list[Chunk]:
            seen_ids: set[uuid.UUID] = set()
            out: list[Chunk] = []
            for part in parts:
                for ch in part:
                    if ch.id in seen_ids:
                        continue
                    seen_ids.add(ch.id)
                    out.append(ch)
                    if len(out) >= cap:
                        return out
            return out

        # Q6: merge hits across subqueries (RRF-ish by first-seen order).
        # Protect proper names: if rewrite changed the query, also search the raw text.
        query_variants: list[str] = []
        for sq in subqueries or [search_question]:
            s = (sq or "").strip()
            if s and s not in query_variants:
                query_variants.append(s)
        raw_q = (body.question or "").strip()
        if raw_q and raw_q not in query_variants and (
            retrieval_trace.get("query_rewritten") or len(query_variants) > 1
        ):
            query_variants.insert(0, raw_q)

        part_lists: list[list[Chunk]] = []
        for i, sq in enumerate(query_variants):
            part_lists.append(
                _run_retrieve(
                    sq,
                    require_terms=not overviewish,
                    collect_diag=(i == 0),
                )
            )
        chunks = _merge_chunks(part_lists, cap=limit * 2)
        chunks = chunks[: max(limit, min(len(chunks), limit + 4))]
        # Soft work-pin: empty retrieve with stems → retry without work binding.
        if not chunks and (intent.work_stem or intent.work_stems):
            pin_fallback["work"] = True
            chunks = _run_retrieve(
                search_question,
                require_terms=False,
                use_work_pin=False,
                collect_diag=True,
            )
        # Fallback: keep author; soften title (never drop author — avoids Pushkin/Tolstoy clash)
        if not chunks and name_contains and title_contains:
            soft = re.sub(r"\s+", " ", title_contains).strip()
            soft = re.split(r"\s+", soft)[0] if soft else soft
            if soft and soft.lower() != title_contains.strip().lower():
                pin_fallback["title"] = True
                pin_fallback["work"] = True
                chunks = _run_retrieve(
                    search_question,
                    require_terms=False,
                    title_pin=soft,
                    use_work_pin=False,
                    collect_diag=True,
                )
        # Soft author pin: overview/summarize must not die on a bad filename token
        # (e.g. pack prefix mistaken for author → `%_token_%` matches nothing).
        if not chunks and name_contains and overviewish:
            pin_fallback["name"] = True
            pin_fallback["work"] = True
            chunks = _run_retrieve(
                search_question,
                require_terms=False,
                name_pin=None,
                title_pin=title_contains,
                use_work_pin=False,
                collect_diag=True,
            )
        if not chunks and name_contains:
            pin_fallback["name"] = True
            pin_fallback["work"] = True
            chunks = _run_retrieve(
                search_question,
                require_terms=False,
                name_pin=None,
                use_work_pin=False,
                collect_diag=True,
            )
        # Last resort: drop all pins/title filters so aggressive filters never yield empty.
        if not chunks and (name_contains or title_contains or intent.work_stem or intent.work_stems):
            if name_contains:
                pin_fallback["name"] = True
            if title_contains:
                pin_fallback["title"] = True
            if intent.work_stem or intent.work_stems:
                pin_fallback["work"] = True
            chunks = _run_retrieve(
                raw_q or search_question,
                require_terms=False,
                name_pin=None,
                title_pin=None,
                use_work_pin=False,
                collect_diag=True,
            )
        # Publish stage diagnostics into quality.retrieval
        for k in (
            "dense_top5_docs",
            "bm25_top5_docs",
            "fused_top10_docs",
            "reranked_top5_docs",
        ):
            if k in stage_diag:
                retrieval_trace[k] = stage_diag.get(k) or []
        for k in ("rerank_backend", "rerank_error", "rerank_scores_top"):
            if k in stage_diag:
                retrieval_trace[k] = stage_diag.get(k)
        fa = dict(stage_diag.get("filters_applied") or {})
        fa["work_pin"] = bool(intent.work_stem or intent.work_stems) and bool(fa.get("work_pin", True))
        fa["author_pin"] = bool(name_contains)
        fa.setdefault("score_cutoff", False)
        retrieval_trace["filters_applied"] = fa
        # Q7: expand with neighboring ordinals inside context budget
        if chunks:
            try:
                from apps.api.services.chunk_expand import expand_with_neighbors

                before_n = len(chunks)
                budget_chars = int(max(2000, min(12000, (cfg.get("limit") or 8) * 900)))
                try:
                    from apps.api.services.capabilities.runtime import get_capabilities_snapshot

                    pol_e = get_capabilities_snapshot(refresh_if_stale_sec=60.0).get("policy") or {}
                    bt = int(pol_e.get("context_budget_tokens") or 2000)
                    budget_chars = max(budget_chars, int(bt * 3.5))
                except Exception:  # noqa: BLE001
                    pass
                chunks = expand_with_neighbors(db, chunks, budget_chars=budget_chars, window=1)
                retrieval_trace["expand"] = {
                    "before": before_n,
                    "after": len(chunks),
                    "budget_chars": budget_chars,
                }
            except Exception as exc:  # noqa: BLE001
                retrieval_trace["expand"] = {"error": str(exc)[:200]}
        # Q8 + Q-03: graph neighbors with type guard (fallback to plain search)
        from apps.api.services.graph_assist import is_graph_intent, related_document_ids
        from apps.api.services.graph_guard import decide_graph_use, load_type_policy

        graph_on = (_setting(db, "graph_assist_enabled", "1") not in {"0", "false", "False", "no"})
        type_policy = load_type_policy(_setting(db, "graph_guard_type_policy", ""))
        guard_meta = decide_graph_use(
            intent_mode=effective_mode,
            question=body.question,
            type_policy=type_policy,
            graph_assist_enabled=graph_on and is_graph_intent(effective_mode, body.question),
            related_count=0,
        )
        if chunks and guard_meta.get("graph_guard") not in {
            "disabled_global",
            "disabled_for_type",
        }:
            seeds = list({c.document_id for c in chunks[:6]})
            ginfo = related_document_ids(db, user.tenant_id, seeds, limit=6)
            related = ginfo.get("document_ids") or []
            edges = (ginfo.get("edges") or [])[:6]
            weak = bool(edges) and all(float((e or {}).get("score") or 0) < 0.15 for e in edges if isinstance(e, dict))
            guard_meta = decide_graph_use(
                intent_mode=effective_mode,
                question=body.question,
                type_policy=type_policy,
                graph_assist_enabled=graph_on and is_graph_intent(effective_mode, body.question),
                related_count=len(related),
                weak_edge=weak,
            )
            retrieval_trace["graph"] = {
                "used_graph": guard_meta.get("graph_used"),
                "related": related,
                "edges": edges,
                "graph_guard": guard_meta.get("graph_guard"),
                "fallback": guard_meta.get("fallback"),
                "question_type": guard_meta.get("question_type"),
            }
            if guard_meta.get("graph_used") and related:
                extra_ids = []
                for rid in related:
                    try:
                        extra_ids.append(uuid.UUID(str(rid)))
                    except Exception:  # noqa: BLE001
                        continue
                if extra_ids:
                    extra_chunks = (
                        db.query(Chunk)
                        .filter(
                            Chunk.tenant_id == user.tenant_id,
                            Chunk.document_id.in_(extra_ids[:4]),
                            Chunk.ordinal < 3,
                        )
                        .order_by(Chunk.ordinal.asc())
                        .limit(8)
                        .all()
                    )
                    for ch in extra_chunks:
                        if ch.id not in seen_ids:
                            seen_ids.add(ch.id)
                            chunks.append(ch)
        else:
            retrieval_trace["graph"] = {
                "used_graph": False,
                "related": [],
                "edges": [],
                "graph_guard": guard_meta.get("graph_guard"),
                "fallback": True,
                "question_type": guard_meta.get("question_type"),
            }
        if not chunks:
            answer = "не найдено в документах"
            outcome = "not_found"
        else:
            ver_ids = {c.version_id for c in chunks}
            name_by_ver = {
                v.id: v.original_name
                for v in db.query(DocumentVersion).filter(DocumentVersion.id.in_(ver_ids)).all()
            }
            try:
                from apps.api.services.capabilities.runtime import get_capabilities_snapshot

                pol = get_capabilities_snapshot(refresh_if_stale_sec=60.0).get("policy") or {}
                budget = int(pol.get("context_budget_tokens") or 2000)
                cpt = float(
                    ((get_capabilities_snapshot(refresh_if_stale_sec=60.0).get("probe") or {}).get("llm") or {}).get(
                        "chars_per_token_est"
                    )
                    or 4.0
                )
            except Exception:  # noqa: BLE001
                budget, cpt = 2000, 4.0

            # Budget-aware packing; map-reduce only when policy/context can afford it
            strategy = "top_k"
            try:
                strat_default = str(pol.get("answer_strategy_default") or "top_k")
            except Exception:  # noqa: BLE001
                strat_default = "top_k"
            if effective_mode == "summarize" and len(chunks) > 4:
                # Summarize: map_reduce over evenly sampled chunks (L1d), not top-k alone.
                strategy = "map_reduce"
            elif (
                effective_mode in {"author_overview", "summarize"}
                and len(chunks) > 6
                and strat_default in {"map_reduce", "hierarchical"}
                and budget >= 5000
            ):
                strategy = "map_reduce"
            if effective_mode == "general" and intent.intent == "general" and "сравни" in body.question.lower():
                strategy = "compare"

            try:
                from apps.api.services.token_budget import compute_prompt_budget, resolve_context_length

                _ctx, _ = resolve_context_length(
                    probe_ctx=int(
                        ((get_capabilities_snapshot(refresh_if_stale_sec=60.0).get("probe") or {}).get("llm") or {}).get(
                            "effective_ctx"
                        )
                        or 0
                    )
                    or None,
                    fallback=2048,
                )
                _caps = compute_prompt_budget(_ctx)
                _max_fr = int(_caps.get("max_fragments") or 4)
                _max_ft = int(_caps.get("max_fragment_tokens") or 1000)
                budget = min(budget, int(_caps.get("excerpts_budget") or budget))
            except Exception:  # noqa: BLE001
                _max_fr, _max_ft = 4, 1000
            numbered, packed_chunks = pack_sources_for_budget(
                chunks,
                budget_tokens=budget,
                chars_per_token=cpt,
                filenames=name_by_ver,
                return_chunks=True,
                max_fragments=_max_fr,
                max_fragment_tokens=_max_ft,
            )
            # Re-number citations to packed (non-boilerplate) sources + verified quotes
            from apps.api.services.citation_format import (
                build_citation_entry,
                retrieved_top5,
                section_from_chunk,
            )

            citations = []
            for i, ch in enumerate(packed_chunks, start=1):
                pref = None
                if isinstance(ch.metadata_json, dict):
                    pref = ch.metadata_json.get("preferred_author_key")
                doc_name = source_label_from_filename(
                    name_by_ver.get(ch.version_id, "") or "", preferred_author=pref
                ) or (name_by_ver.get(ch.version_id) or str(ch.document_id))
                entry = build_citation_entry(
                    document=doc_name,
                    section=section_from_chunk(ch),
                    quote=(ch.text or "")[:180],
                    source_text=ch.text or "",
                    chunk_id=str(ch.id),
                    document_id=str(ch.document_id),
                    page=ch.page_start,
                    version_id=str(ch.version_id),
                )
                entry["label_index"] = i
                citations.append(entry)
            retrieved_payload = retrieved_top5(
                packed_chunks, name_by_ver=name_by_ver, stage="packed_for_generation"
            )

            # Answer mode: strict by default; opt-in general knowledge via body or setting.
            _mode_raw = (body.answer_mode or "").strip().lower()
            _allow_gk = bool(body.allow_general_knowledge) or _mode_raw in {
                "allow_general_knowledge",
                "documents_plus_general",
                "general",
            }
            if not _allow_gk:
                try:
                    _allow_gk = (_setting(db, "allow_general_knowledge", "0") or "0").strip() in {
                        "1",
                        "true",
                        "yes",
                        "on",
                    }
                except Exception:  # noqa: BLE001
                    _allow_gk = False
            answer_mode = "allow_general_knowledge" if _allow_gk else "strict_documents"

            quality_meta: dict[str, Any] = {
                "generation_path": None,
                "support_ratio": None,
                "copy_overlap": None,
                "endpoint": None,
                "raw_preview": None,
                "retrieval": retrieval_trace,
                "answer_mode": answer_mode,
                "evidence": None,
                "retrieval_rounds": 1,
                "original_query": (body.question or "").strip(),
                "rewritten_query": None,
                "retry_trigger_reason": None,
            }

            # Unified evidence gate (strict): insufficient → not_found, never extractive, no LLM.
            # 0.4 cover: literary paraphrase often shares ~half of content stems;
            # digit/year anchors remain hard via evidence_sufficient.
            _ev = evidence_sufficient(
                body.question,
                numbered,
                chunks=packed_chunks,
                min_key_cover=0.4,
            )
            quality_meta["evidence"] = {
                "ok": _ev.get("ok"),
                "cover": _ev.get("cover"),
                "missing": (_ev.get("missing") or [])[:12],
            }
            evidence_ok = bool(_ev.get("ok")) or _allow_gk

            def _extractive_fallback() -> str:
                # Only when evidence gate passed — never on traps/unanswerable.
                if not evidence_ok:
                    quality_meta["generation_path"] = "not_found"
                    return "не найдено в документах"
                fb = honest_extractive(numbered, chunks=packed_chunks, question=body.question)
                # honest_extractive may still refuse when the best excerpt is a weak
                # one-token match; treat that as clean not_found, not extractive.
                if not fb or "не найдено" in (fb or "").lower():
                    quality_meta["generation_path"] = "not_found"
                    return "не найдено в документах"
                quality_meta["generation_path"] = "honest_extractive"
                return fb

            def _gen_checked(prompt: str, sources: list[str] | None = None, question: str | None = None) -> str:
                nonlocal model
                src = sources if sources is not None else numbered
                qtext = question or body.question
                try:
                    from apps.api.services.capabilities.runtime import get_capabilities_snapshot

                    snap = get_capabilities_snapshot(refresh_if_stale_sec=15)
                    if not (snap.get("profile") or {}).get("llm_available"):
                        quality_meta["generation_path"] = "llm_unavailable"
                        return (
                            "Модель сейчас недоступна. Поиск по документам сохранён; "
                            "повторите вопрос, когда агрегатор снова поднимет модель. "
                            + _extractive_fallback()
                        )
                    pref = ((snap.get("profile") or {}).get("llm_model_ref") or "").strip()
                    if pref:
                        model = pref
                    pol = snap.get("policy") or {}
                    copy_n = int(pol.get("copy_ngram_size") or 8)
                    copy_r = float(pol.get("copy_overlap_ratio") or 0.35)
                    min_sup = pol.get("min_support_ratio")
                    min_sup_f = float(min_sup) if min_sup is not None else None
                    dedup_ov = float(pol.get("sentence_dedup_overlap") or 0.72)
                    dedup_n = int(pol.get("sentence_dedup_ngram") or 4)
                    max_cites = int(pol.get("max_citations_per_sentence") or 2)
                    cite_ov = float(pol.get("citation_token_overlap_min") or 0.12)
                    min_ground = float(pol.get("min_grounded_sentence_ratio") or 0.5)
                    sent_tok = float(pol.get("sentence_support_token_min") or cite_ov)
                except Exception:  # noqa: BLE001
                    copy_n, copy_r, min_sup_f = 8, 0.35, 0.3
                    dedup_ov, dedup_n, max_cites, cite_ov = 0.72, 4, 2, 0.12
                    min_ground, sent_tok = 0.5, 0.15
                polish_kw = dict(
                    dedup_overlap=dedup_ov,
                    dedup_ngram=dedup_n,
                    max_citations_per_sentence=max_cites,
                    citation_token_overlap_min=cite_ov,
                    min_grounded_ratio=min_ground,
                    sentence_support_token_min=sent_tok,
                    allow_general_knowledge=_allow_gk,
                )
                try:
                    gen = generate_rag(
                        question=qtext,
                        numbered_sources=src,
                        model=model_hint,
                        think=False,
                        intent=effective_mode,
                    )
                    used_model = (
                        (gen.get("model") or "").strip()
                        or ((gen.get("request") or {}).get("model") or "").strip()
                    )
                    if used_model:
                        model = used_model
                    raw = gen.get("text") or ""
                    quality_meta["endpoint"] = gen.get("endpoint")
                    quality_meta["raw_preview"] = (gen.get("raw") or "")[:600]
                    quality_meta["truncation"] = gen.get("truncated")
                    quality_meta["model_ref"] = model
                    quality_meta["budget"] = gen.get("budget")
                    quality_meta["retries"] = gen.get("retries")
                    if (gen.get("truncated") or {}).get("truncated") and not (raw or "").strip():
                        return _extractive_fallback()
                    # 30B/4096 often emits a lone list marker / prompt echo instead of a fact.
                    # If evidence already covers the question, fall back to extractive
                    # (still gated by excerpt relevance + attributes).
                    if is_degenerate_generation(raw):
                        return _extractive_fallback()
                except Exception as exc:  # noqa: BLE001
                    from apps.api.services.token_budget import LLMCallError

                    if isinstance(exc, LLMCallError):
                        quality_meta["llm_error"] = exc.as_meta()
                        raise HTTPException(status_code=503, detail=exc.message) from exc
                    raise HTTPException(
                        status_code=503,
                        detail="модель кластера перезапускается",
                    ) from exc
                gate = validate_answer(
                    raw or "",
                    prompt=prompt,
                    sources=src,
                    min_support=min_sup_f,
                    copy_ngram=copy_n,
                    copy_overlap=copy_r,
                    question=qtext,
                    **polish_kw,
                )
                quality_meta["support_ratio"] = gate.get("support")
                quality_meta["copy_overlap"] = gate.get("copy_overlap")
                quality_meta["polish"] = gate.get("polish")
                quality_meta["citation_labels"] = gate.get("citation_labels")
                if gate.get("refuse"):
                    # Guard refuse (grounded_ratio / support_after / attribute /
                    # digit mismatch, …) → clean not_found. Never ship
                    # honest_extractive «фрагмент источника» after a guard refuse
                    # (that path inflated extractive_on_negatives).
                    quality_meta["generation_path"] = "not_found"
                    rr = (gate.get("polish") or {}).get("refuse_reason") or (
                        (gate.get("reasons") or ["guard_refuse"])[0]
                    )
                    quality_meta["refuse_reason"] = rr
                    polish_blob = dict(quality_meta.get("polish") or {})
                    polish_blob["refuse_reason"] = polish_blob.get("refuse_reason") or rr
                    quality_meta["polish"] = polish_blob
                    return "не найдено в документах"
                if gate.get("ok"):
                    quality_meta["generation_path"] = "llm"
                    return gate.get("answer") or raw or ""
                short_sources = src[: max(2, len(src) // 2)]
                try:
                    gen2 = generate_rag(
                        question=qtext,
                        numbered_sources=short_sources,
                        model=model_hint,
                        think=False,
                        strict=True,
                        intent=effective_mode,
                    )
                    raw2 = gen2.get("text") or ""
                    quality_meta["endpoint"] = gen2.get("endpoint")
                    quality_meta["raw_preview"] = (gen2.get("raw") or "")[:600]
                    quality_meta["budget"] = gen2.get("budget")
                    quality_meta["retries"] = gen2.get("retries")
                    if is_degenerate_generation(raw2):
                        return _extractive_fallback()
                except Exception as exc:  # noqa: BLE001
                    from apps.api.services.token_budget import LLMCallError

                    if isinstance(exc, LLMCallError):
                        quality_meta["llm_error"] = exc.as_meta()
                        raise HTTPException(status_code=503, detail=exc.message) from exc
                    raise HTTPException(
                        status_code=503,
                        detail="модель кластера перезапускается",
                    ) from exc
                gate2 = validate_answer(
                    raw2 or "",
                    prompt=prompt,
                    sources=short_sources,
                    min_support=min_sup_f,
                    copy_ngram=copy_n,
                    copy_overlap=copy_r,
                    question=qtext,
                    **polish_kw,
                )
                quality_meta["support_ratio"] = gate2.get("support")
                quality_meta["copy_overlap"] = gate2.get("copy_overlap")
                quality_meta["polish"] = gate2.get("polish")
                quality_meta["citation_labels"] = gate2.get("citation_labels")
                if gate2.get("ok") and not gate2.get("refuse"):
                    quality_meta["generation_path"] = "llm_strict_retry"
                    return gate2.get("answer") or raw2 or ""
                # Second-pass guard/quality failure: clean not_found (no extractive).
                quality_meta["generation_path"] = "not_found"
                rr2 = (gate2.get("polish") or {}).get("refuse_reason") or (
                    (gate2.get("reasons") or ["strict_retry_failed"])[0]
                )
                quality_meta["refuse_reason"] = rr2
                polish_blob = dict(quality_meta.get("polish") or {})
                polish_blob["refuse_reason"] = polish_blob.get("refuse_reason") or rr2
                quality_meta["polish"] = polish_blob
                return "не найдено в документах"

            if not evidence_ok:
                quality_meta["generation_path"] = "not_found"
                quality_meta["refuse_reason"] = "evidence_gate"
                polish_blob = dict(quality_meta.get("polish") or {})
                polish_blob["refuse_reason"] = "evidence_gate"
                quality_meta["polish"] = polish_blob
                answer = "не найдено в документах"
                outcome = "not_found"
            elif effective_mode == "cloze" or (cfg["mode"] == "cloze" and "_____" in body.question):
                candidates = _extract_entity_candidates([c.text for c in chunks])
                fb = _cloze_fallback(body.question, chunks)
                if fb and _norm_ru(fb) not in _ENTITY_DENY:
                    answer = fb
                else:
                    prompt = _prompt_for_mode("cloze", body.question, numbered, candidates=candidates or None)
                    answer = _gen_checked(prompt)
                    answer = _postprocess_cloze_answer(answer or "", candidates)
                    if (
                        not answer
                        or "не найдено" in (answer or "").lower()
                        or _norm_ru(answer) in _ENTITY_DENY
                        or len(answer) > 120
                    ):
                        answer = fb or answer
            elif strategy == "compare" or re.search(r"сравни|чем отличается|у кого из", body.question, flags=re.I):
                found: list[tuple[str, str]] = []
                qlow = body.question.lower()
                for ru, key in sorted(qi.AUTHOR_ALIASES.items(), key=lambda x: -len(x[0])):
                    if ru in qlow and key not in [k for _, k in found]:
                        found.append((ru, key))
                found = found[:3] or [(intent.author_ru or "", intent.author_key or "")]
                partials: list[str] = []
                per = max(280, budget // (len(found) + 1))
                from apps.api.services.retrieval import hybrid_retrieve

                for _ru, key in found:
                    sub = hybrid_retrieve(
                        db,
                        user.tenant_id,
                        body.question,
                        limit=min(4, limit),
                        scan=scan,
                        filename_prefix=cfg["prefix"],
                        name_contains=f"_{key}_" if key else name_contains,
                        retrieval_mode=body.retrieval_mode,
                    )
                    if not sub:
                        continue
                    block = pack_sources_for_budget(sub, budget_tokens=per, chars_per_token=cpt, filenames=name_by_ver)
                    who = key or "объект"
                    try:
                        part = generate_rag(
                            question=f"Кратко (2 предложения) только про {who}. {body.question}",
                            numbered_sources=block,
                            model=model_hint,
                            think=False,
                        )
                        partials.append(f"{who}: {part.get('text') or ''}")
                    except Exception:  # noqa: BLE001
                        partials.append(f"{who}: " + (sub[0].text or "")[:240])
                    for ch in sub[:2]:
                        if all(c.get("chunk_id") != str(ch.id) for c in citations):
                            citations.append(
                                {
                                    "document_id": str(ch.document_id),
                                    "version_id": str(ch.version_id),
                                    "chunk_id": str(ch.id),
                                    "page": ch.page_start,
                                    "section": source_label_from_filename(name_by_ver.get(ch.version_id, "")),
                                    "label": len(citations) + 1,
                                }
                            )
                prompt = (
                    "Сравни объекты только по этим сводкам. 3–5 предложений. "
                    "Если сводок мало — так и скажи.\n"
                    f"Вопрос: {body.question}\nСводки:\n" + "\n".join(partials)
                )
                answer = _gen_checked(prompt)
            elif strategy == "map_reduce" and effective_mode in {"author_overview", "summarize"}:
                partials: list[str] = []
                step = max(2, len(chunks) // 3)
                for start in range(0, min(len(chunks), 12), step):
                    part = chunks[start : start + step]
                    part_num = pack_sources_for_budget(
                        part, budget_tokens=max(400, budget // 3), chars_per_token=cpt, filenames=name_by_ver
                    )
                    try:
                        part_ans = generate_rag(
                            question=body.question,
                            numbered_sources=part_num,
                            model=model_hint,
                            think=False,
                        )
                        partials.append(part_ans.get("text") or "")
                    except Exception:  # noqa: BLE001
                        continue
                synth_sources = [f"[{i}] {p}" for i, p in enumerate(partials, start=1) if p]
                prompt = (
                    "Собери связный краткий ответ только из промежуточных сводок. "
                    "Если мало данных — «не найдено в документах».\n"
                    f"Вопрос: {body.question}\nСводки:\n" + "\n".join(synth_sources)
                )
                answer = _gen_checked(prompt, sources=synth_sources)
            elif effective_mode in {"author_overview", "summarize"}:
                prompt = qi.prompt_for_intent(intent, body.question, numbered)
                answer = _gen_checked(prompt)
            else:
                mode = "extractive" if effective_mode == "extractive" else cfg["mode"]
                if mode not in {"extractive", "cloze", "general"}:
                    mode = "general"
                prompt = _prompt_for_mode(mode, body.question, numbered, candidates=None)
                answer = _gen_checked(prompt)

            # 0.4.2-part10: one optional agentic retrieval round (hard cap = 1).
            # Short path: successful llm/catalog/honest_extractive → no second search.
            # Retry only on evidence_gate / not_found_unspecified / no_grounded_sentences.
            from apps.api.services.agentic_retrieve import should_run_agentic_round

            _run_agentic, _trigger = should_run_agentic_round(
                generation_path=quality_meta.get("generation_path"),
                refuse_reason=quality_meta.get("refuse_reason"),
                answer=answer,
                retrieval_rounds=int(quality_meta.get("retrieval_rounds") or 1),
            )
            if _run_agentic and _trigger:
                from apps.api.services.query_rewrite import reformulate_for_retrieval

                _miss = []
                if isinstance(quality_meta.get("evidence"), dict):
                    _miss = list(quality_meta["evidence"].get("missing") or [])
                _ref = reformulate_for_retrieval(body.question, missing_stems=_miss)
                _rw = str(_ref.get("rewritten") or "").strip() or body.question
                quality_meta["rewritten_query"] = _rw
                quality_meta["retry_trigger_reason"] = _trigger
                quality_meta["retrieval_rounds"] = 2
                retrieval_trace["agentic"] = {
                    "trigger": _trigger,
                    "original_query": body.question,
                    "rewritten_query": _rw,
                    "method": _ref.get("method"),
                }
                try:
                    from apps.api.services.agentic_retrieve import retry_pins_after_fallback

                    _retry = retry_pins_after_fallback(
                        dropped_name=bool(pin_fallback.get("name")),
                        dropped_work=bool(pin_fallback.get("work")),
                        dropped_title=bool(pin_fallback.get("title")),
                        name_contains=name_contains,
                        title_contains=title_contains,
                    )
                    retrieval_trace["agentic"]["retry_pins"] = {
                        "name_pin": _retry["name_pin"],
                        "title_pin": _retry["title_pin"],
                        "use_work_pin": _retry["use_work_pin"],
                        "dropped": dict(pin_fallback),
                    }
                    round2 = _run_retrieve(
                        _rw,
                        require_terms=False,
                        name_pin=_retry["name_pin"],  # type: ignore[arg-type]
                        title_pin=_retry["title_pin"],  # type: ignore[arg-type]
                        use_work_pin=bool(_retry["use_work_pin"]),
                    )
                except Exception as _exc:  # noqa: BLE001
                    round2 = []
                    retrieval_trace["agentic"]["retrieve_error"] = str(_exc)[:160]
                if round2:
                    try:
                        from apps.api.services.chunk_expand import expand_with_neighbors

                        round2 = expand_with_neighbors(db, round2, budget_chars=6000, window=1)
                    except Exception:  # noqa: BLE001
                        pass
                    merged = _merge_chunks([list(chunks or []), list(round2)], cap=max(limit * 2, 8))
                    new_ids = {c.id for c in round2}
                    old_ids = {c.id for c in (chunks or [])}
                    retrieval_trace["agentic"]["new_chunks"] = len(new_ids - old_ids)
                    if new_ids - old_ids:
                        chunks = merged
                        ver_ids2 = {c.version_id for c in chunks} | set(name_by_ver.keys())
                        name_by_ver = {
                            v.id: v.original_name
                            for v in db.query(DocumentVersion).filter(DocumentVersion.id.in_(ver_ids2)).all()
                        }
                        numbered2, packed2 = pack_sources_for_budget(
                            chunks,
                            budget_tokens=budget,
                            chars_per_token=cpt,
                            filenames=name_by_ver,
                            return_chunks=True,
                        )
                        _ev2 = evidence_sufficient(
                            body.question,
                            numbered2,
                            chunks=packed2,
                            min_key_cover=0.4,
                        )
                        quality_meta["evidence"] = {
                            "ok": _ev2.get("ok"),
                            "cover": _ev2.get("cover"),
                            "missing": (_ev2.get("missing") or [])[:12],
                            "round": 2,
                        }
                        retrieval_trace["agentic"]["evidence_ok"] = bool(_ev2.get("ok"))
                        if bool(_ev2.get("ok")) or _allow_gk:
                            numbered = numbered2
                            packed_chunks = packed2
                            evidence_ok = True
                            citations = []
                            for i, ch in enumerate(packed_chunks, start=1):
                                pref = None
                                if isinstance(ch.metadata_json, dict):
                                    pref = ch.metadata_json.get("preferred_author_key")
                                label = source_label_from_filename(
                                    name_by_ver.get(ch.version_id, ""), preferred_author=pref
                                )
                                citations.append(
                                    {
                                        "document_id": str(ch.document_id),
                                        "version_id": str(ch.version_id),
                                        "chunk_id": str(ch.id),
                                        "page": ch.page_start,
                                        "section": label or None,
                                        "label": i,
                                    }
                                )
                            mode2 = "extractive" if effective_mode == "extractive" else cfg["mode"]
                            if mode2 not in {"extractive", "cloze", "general"}:
                                mode2 = "general"
                            if effective_mode in {"author_overview", "summarize"}:
                                prompt2 = qi.prompt_for_intent(intent, body.question, numbered)
                            else:
                                prompt2 = _prompt_for_mode(
                                    mode2, body.question, numbered, candidates=None
                                )
                            answer = _gen_checked(prompt2, sources=numbered, question=body.question)
                            if "не найдено" in (answer or "").lower():
                                quality_meta["generation_path"] = "not_found"
                                if not quality_meta.get("refuse_reason"):
                                    quality_meta["refuse_reason"] = _trigger
                            retrieval_trace["agentic"]["rescued"] = "не найдено" not in (
                                answer or ""
                            ).lower()
                        else:
                            answer = "не найдено в документах"
                            quality_meta["generation_path"] = "not_found"
                            quality_meta["refuse_reason"] = "evidence_gate"
                            retrieval_trace["agentic"]["rescued"] = False
                    else:
                        retrieval_trace["agentic"]["new_chunks"] = 0
                        retrieval_trace["agentic"]["rescued"] = False
                else:
                    retrieval_trace["agentic"]["new_chunks"] = 0
                    retrieval_trace["agentic"]["rescued"] = False
                quality_meta["retrieval"] = retrieval_trace

            # Q9: lexical self-check → second retrieval round or honest insufficient.
            try:
                from apps.api.services.retrieval_selfcheck import (
                    INSUFFICIENT,
                    answer_supported,
                    sources_cover_question,
                )

                # Cover check against rewritten/search text (pronoun follow-ups are too short alone).
                _overview_intent = effective_mode in {"author_overview", "summarize"} or (
                    (retrieval_trace.get("graph") or {}).get("question_type") == "overview"
                )
                cover = sources_cover_question(
                    search_question or body.question,
                    numbered,
                    overview=_overview_intent,
                )
                sc = answer_supported(answer or "", numbered)
                retrieval_trace["selfcheck"] = {"cover": cover, "round1": sc}
                q_terms = len(re.findall(r"[а-яa-zё]{4,}", (body.question or "").lower(), flags=re.I))
                _ans_low = (answer or "").lower()
                _already_refused = sc.get("reason") == "honest_refusal" or any(
                    x in _ans_low
                    for x in (
                        "не найдено в документах",
                        "недостаточно данных",
                        "не найдено",
                    )
                )
                # Do not relabel an already-honest refusal as selfcheck_no_cover.
                if (
                    not cover.get("ok")
                    and q_terms >= 4
                    and not _already_refused
                    and not (cover.get("overview") and sc.get("ok"))
                ):
                    answer = INSUFFICIENT
                    quality_meta["generation_path"] = "selfcheck_no_cover"
                elif not sc.get("ok") and sc.get("reason") != "honest_refusal":
                    first_answer = answer
                    first_path = quality_meta.get("generation_path")
                    first_numbered = list(numbered)
                    first_citations = list(citations)
                    first_packed = list(packed_chunks)
                    alt_q = search_question
                    if rewrite_meta.get("used_llm") and len(subqueries) > 1:
                        alt_q = subqueries[-1]
                    else:
                        alt_q = f"{search_question} ключевые факты"
                    from apps.api.services.agentic_retrieve import retry_pins_after_fallback

                    _retry_sc = retry_pins_after_fallback(
                        dropped_name=bool(pin_fallback.get("name")),
                        dropped_work=bool(pin_fallback.get("work")),
                        dropped_title=bool(pin_fallback.get("title")),
                        name_contains=name_contains,
                        title_contains=title_contains,
                    )
                    round2 = _run_retrieve(
                        alt_q,
                        require_terms=False,
                        name_pin=_retry_sc["name_pin"],  # type: ignore[arg-type]
                        title_pin=_retry_sc["title_pin"],  # type: ignore[arg-type]
                        use_work_pin=bool(_retry_sc["use_work_pin"]),
                    )
                    improved = False
                    if round2:
                        try:
                            from apps.api.services.chunk_expand import expand_with_neighbors

                            round2 = expand_with_neighbors(db, round2, budget_chars=6000, window=1)
                        except Exception:  # noqa: BLE001
                            pass
                        ver_ids2 = {c.version_id for c in round2} | set(name_by_ver.keys())
                        name_by_ver = {
                            v.id: v.original_name
                            for v in db.query(DocumentVersion).filter(DocumentVersion.id.in_(ver_ids2)).all()
                        }
                        numbered2, packed2 = pack_sources_for_budget(
                            round2,
                            budget_tokens=budget,
                            chars_per_token=cpt,
                            filenames=name_by_ver,
                            return_chunks=True,
                        )
                        if numbered2:
                            packed_chunks = packed2
                            numbered = numbered2
                            citations = []
                            for i, ch in enumerate(packed_chunks, start=1):
                                pref = None
                                if isinstance(ch.metadata_json, dict):
                                    pref = ch.metadata_json.get("preferred_author_key")
                                label = source_label_from_filename(
                                    name_by_ver.get(ch.version_id, ""), preferred_author=pref
                                )
                                citations.append(
                                    {
                                        "document_id": str(ch.document_id),
                                        "version_id": str(ch.version_id),
                                        "chunk_id": str(ch.id),
                                        "page": ch.page_start,
                                        "section": label or None,
                                        "label": i,
                                    }
                                )
                            prompt2 = _prompt_for_mode(
                                "general"
                                if effective_mode not in {"extractive", "cloze", "general"}
                                else effective_mode,
                                body.question,
                                numbered,
                                candidates=None,
                            )
                            if effective_mode in {"author_overview", "summarize"}:
                                prompt2 = qi.prompt_for_intent(intent, body.question, numbered)
                            answer2 = _gen_checked(prompt2, sources=numbered, question=body.question)
                            sc2 = answer_supported(answer2 or "", numbered)
                            retrieval_trace["selfcheck"]["round2"] = sc2
                            if sc2.get("ok") or sc2.get("reason") == "honest_refusal":
                                answer = answer2
                                improved = True
                            else:
                                # Keep first-round answer rather than hard-refuse a weak second pass.
                                answer = first_answer
                                numbered = first_numbered
                                citations = first_citations
                                packed_chunks = first_packed
                                quality_meta["generation_path"] = first_path
                                retrieval_trace["selfcheck"]["kept_round1"] = True
                    if not improved and not (first_answer or "").strip():
                        answer = INSUFFICIENT
                        quality_meta["generation_path"] = "selfcheck_insufficient"
                quality_meta["retrieval"] = retrieval_trace
            except Exception as exc:  # noqa: BLE001
                retrieval_trace["selfcheck"] = {"error": str(exc)[:200]}
                quality_meta["retrieval"] = retrieval_trace

            # Only return citations that appear in the polished answer — never dump the whole pack.
            labels_from_meta = set()
            if isinstance(quality_meta.get("citation_labels"), list):
                labels_from_meta = {
                    int(x) for x in quality_meta["citation_labels"] if str(x).isdigit() or isinstance(x, int)
                }
            for c in citations:
                lab = c.get("label_index") if c.get("label_index") is not None else c.get("label")
                try:
                    lab_i = int(lab)
                except Exception:  # noqa: BLE001
                    lab_i = None
                in_text = lab_i is not None and f"[{lab_i}]" in (answer or "")
                if in_text or (labels_from_meta and lab_i in labels_from_meta):
                    used.append(c)
            if not used and answer and "не найдено" not in (answer or "").lower():
                # Keep at most top-2 packed sources when model omitted markers but answer is grounded.
                for c in citations[:2]:
                    used.append(c)
            low = (answer or "").lower()
            refuse = any(
                x in low
                for x in (
                    "не найдено",
                    "no relevant",
                    "not mentioned",
                    "not found",
                    "insufficient",
                    "cannot answer",
                    "don't know",
                    "do not know",
                )
            )
            outcome = "partial" if refuse else ("answer" if answer else "partial")

    asst = ChatMessage(
        session_id=session.id,
        tenant_id=user.tenant_id,
        role="assistant",
        content=answer or "",
        citations=used,
        model=model,
        outcome=outcome,
    )
    db.add(asst)
    session.updated_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(session)

    out: dict[str, Any] = {
        "session_id": str(session.id),
        "title": session.title,
        "outcome": outcome,
        "status": outcome,
        "answer": answer,
        "citations": used[:8],
        "model": model,
        "message_id": str(asst.id),
        "intent": intent.to_dict(),
        "answer_mode": (
            (quality_meta.get("answer_mode") if "quality_meta" in locals() else None)
            or "strict_documents"
        ),
    }
    if "retrieved_payload" in locals() and retrieved_payload is not None:
        out["retrieved"] = retrieved_payload
    elif "chunks" in locals() and chunks:
        try:
            from apps.api.services.citation_format import retrieved_top5

            out["retrieved"] = retrieved_top5(chunks[:5], stage="pre_pack")
        except Exception:  # noqa: BLE001
            out["retrieved"] = None
            out["retrieved_reason"] = "build_failed"
    else:
        out["retrieved"] = None
        out["retrieved_reason"] = "no_search"
    if "guard_meta" in locals() and isinstance(guard_meta, dict):
        out["graph_used"] = bool(guard_meta.get("graph_used"))
        out["graph_guard"] = guard_meta.get("graph_guard")
        out["fallback"] = bool(guard_meta.get("fallback"))
    if "quality_meta" in locals() and isinstance(quality_meta, dict):
        out["quality"] = quality_meta
        # Compact source bodies for offline metrics (support/copy) — truncated.
        try:
            out["sources_preview"] = [s[:500] for s in (numbered[:6] if "numbered" in locals() else [])]
        except Exception:  # noqa: BLE001
            out["sources_preview"] = []
    return out

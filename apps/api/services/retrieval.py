"""Hybrid retrieval: lexical/FTS + optional dense, fused with RRF (L1b Step 4)."""

from __future__ import annotations

import math
import re
import uuid
from typing import Any

from sqlalchemy import or_, text
from sqlalchemy.orm import Session

from apps.api.models import Chunk, Document, DocumentVersion
from apps.api.services.capabilities.runtime import get_capabilities_snapshot
from apps.api.services.text_entities import norm_ru as _norm_ru
from apps.api.services.text_entities import stem_ru as _stem_ru

_STOP = {
    "это",
    "как",
    "что",
    "для",
    "или",
    "при",
    "без",
    "над",
    "под",
    "про",
    "кто",
    "где",
    "чем",
    "есть",
    "был",
    "была",
    "были",
    "the",
    "and",
    "for",
}


def rrf_fuse(
    ranked_lists: list[list[uuid.UUID]],
    *,
    weights: list[float] | None = None,
    k: int = 60,
) -> list[tuple[uuid.UUID, float]]:
    """Reciprocal Rank Fusion over id lists (rank starts at 1)."""

    weights = weights or [1.0] * len(ranked_lists)
    scores: dict[uuid.UUID, float] = {}
    for w, ids in zip(weights, ranked_lists):
        if w <= 0:
            continue
        for rank, cid in enumerate(ids, start=1):
            scores[cid] = scores.get(cid, 0.0) + float(w) / (k + rank)
    return sorted(scores.items(), key=lambda x: x[1], reverse=True)


def extract_query_specifiers(question: str) -> dict[str, list]:
    """Model/version/law/part markers from the question (corpus-agnostic)."""

    q = question or ""
    qn = _norm_ru(q)
    model_pairs: list[tuple[str, str]] = []
    law_nums: list[str] = []
    part_nums: list[str] = []
    for m in re.finditer(r"([A-Za-z][A-Za-z0-9\-]{1,40})\s*([0-9]{1,3})\b", q):
        model_pairs.append((m.group(1).lower(), m.group(2)))
    for m in re.finditer(r"(?i)(?:фз|fz)\s*(?:№\s*)?(\d{1,4})\b", qn):
        law_nums.append(m.group(1))
    for m in re.finditer(r"№\s*(\d{1,4})(?:\s*[-–]?\s*(?:фз|fz|i|і))?", qn):
        if m.group(1) not in law_nums:
            law_nums.append(m.group(1))
    for m in re.finditer(
        r"(?i)(?:часть|глава|главы|ч\.|гл\.)\s*([0-9ivxlc]+(?:\s*[-–]\s*[0-9ivxlc]+)?)",
        qn,
    ):
        part_nums.append(re.sub(r"\s+", "", m.group(1)))
    return {
        "model_pairs": model_pairs,
        "law_nums": law_nums,
        "part_nums": part_nums,
    }


def _filename_nums(name_l: str) -> list[str]:
    return re.findall(r"(?<!\d)(\d{1,4})(?!\d)", name_l or "")


def _strip_part_markers(name_l: str) -> str:
    return re.sub(
        r"(?:,?\s*)?(?:часть|глава|главы|ч\.|гл\.)\s*[0-9ivxlc\-–]+.*$",
        "",
        name_l or "",
        flags=re.I,
    ).strip(" ,;—-")


def specifier_score_delta(question: str, name: str, *, text: str = "") -> float:
    """Boost exact version/law match; penalize conflicting sibling markers."""

    specs = extract_query_specifiers(question)
    name_l = _norm_ru((name or "").replace("_", " ").replace("__", " "))
    text_l = _norm_ru(text or "")
    delta = 0.0
    name_nums = _filename_nums(name_l)

    for fam, num in specs["model_pairs"]:
        fam_n = _norm_ru(fam)
        family_hit = fam_n in name_l or fam_n in text_l
        if not family_hit:
            continue
        if num in name_nums or re.search(rf"(?<!\d){re.escape(num)}(?!\d)", name_l):
            delta += 0.7
        elif name_nums:
            # Same family, different version/model number → sibling conflict.
            delta -= 0.85

    for num in specs["law_nums"]:
        if re.search(rf"(?:фз|fz|№)\s*{re.escape(num)}\b", name_l) or (
            num in name_nums and re.search(r"(?:фз|fz|№|закон)", name_l)
        ):
            delta += 0.65
        elif re.search(r"(?:фз|fz|№)", name_l):
            others = [
                n
                for n in re.findall(r"(?:фз|fz|№)\s*(\d{1,4})", name_l)
                if n != num
            ]
            if others:
                delta -= 0.7

    if specs["part_nums"]:
        joined = "|".join(re.escape(p) for p in specs["part_nums"])
        if re.search(rf"(?:часть|глава|главы|ч\.|гл\.)\s*(?:{joined})", name_l):
            delta += 0.45
        elif re.search(r"(?:часть|глава|главы|ч\.|гл\.)\s*[0-9ivxlc]", name_l):
            delta -= 0.4
    return delta


def apply_candidate_rerank(
    question: str,
    chunks: list[Chunk],
    *,
    rerank_mode: str,
    filenames: dict[uuid.UUID, str] | None = None,
    want_ending: bool = False,
    work_stem: str | None = None,
    model_ref: str | None = None,
) -> tuple[list[Chunk], dict[str, Any]]:
    """Model rerank with heuristic fallback. ``none``/``heuristic`` keep heuristic."""

    mode = (rerank_mode or "heuristic").strip().lower()
    diag: dict[str, Any] = {}
    if mode == "model":
        from apps.api.services.rerank import model_rerank

        ordered, model_diag = model_rerank(question, chunks, model_ref=model_ref)
        if model_diag.get("rerank_error"):
            ordered = heuristic_rerank(
                question,
                chunks,
                filenames=filenames,
                want_ending=want_ending,
                work_stem=work_stem,
            )
            diag["rerank_backend"] = "heuristic_fallback"
            diag["rerank_error"] = model_diag.get("rerank_error")
            return ordered, diag
        diag["rerank_backend"] = "model"
        if model_diag.get("rerank_scores_top") is not None:
            diag["rerank_scores_top"] = model_diag.get("rerank_scores_top")
        return ordered, diag
    ordered = heuristic_rerank(
        question,
        chunks,
        filenames=filenames,
        want_ending=want_ending,
        work_stem=work_stem,
    )
    diag["rerank_backend"] = "heuristic"
    return ordered, diag


def heuristic_rerank(
    question: str,
    chunks: list[Chunk],
    *,
    filenames: dict[uuid.UUID, str] | None = None,
    want_ending: bool = False,
    work_stem: str | None = None,
) -> list[Chunk]:
    """Term coverage + title/filename proximity when no model reranker."""

    qn = _norm_ru(question)
    terms = [
        t
        for t in re.findall(r"[\wа-яА-ЯёЁ]{3,}", qn, flags=re.UNICODE)
        if t not in _STOP and len(t) >= 3
    ]
    specs = extract_query_specifiers(question)
    part_unspecified = not specs["part_nums"]
    max_ord = max((int(c.ordinal or 0) for c in chunks), default=1) or 1
    scored: list[tuple[float, Chunk]] = []
    for ch in chunks:
        text_l = _norm_ru(ch.text or "")
        cover = sum(1 for t in terms if t in text_l) / max(1, len(terms))
        bonus = 0.0
        name = (filenames or {}).get(ch.version_id) or ""
        name_l = _norm_ru(name.replace("_", " ").replace("__", " "))
        name_hits = 0
        for t in terms:
            if len(t) >= 4 and t in name_l:
                name_hits += 1
                bonus += 0.18
            elif t in name_l:
                bonus += 0.08
        # Multi-token title agreement beats single weak lexical neighbor.
        if name_hits >= 2:
            bonus += 0.45
        elif name_hits == 1 and len(terms) <= 4:
            bonus += 0.12
        if work_stem and work_stem.lower() in (name or "").lower().replace(" ", "_"):
            bonus += 0.35
        # Exact model/law/part markers; conflict penalty for siblings.
        bonus += specifier_score_delta(question, name, text=ch.text or "")
        # When the question does not name a part/chapter, do not let a part marker
        # in the filename outrank a stronger content match among sibling parts.
        if part_unspecified and re.search(r"(?:часть|глава|главы|ч\.|гл\.)\s*\d", name_l):
            bonus -= 0.12
            bonus += 0.35 * cover
        ordinal = float(ch.ordinal or 0)
        if want_ending:
            # Prefer last chunks of the matched work
            bonus += 0.45 * (ordinal / max_ord)
            ordinal_pen = 0.0
        else:
            ordinal_pen = 0.001 * ordinal
        scored.append((cover + bonus - ordinal_pen, ch))
    scored.sort(key=lambda x: x[0], reverse=True)
    return [c for _, c in scored]


def _unique_doc_names(db: Session, chunk_ids: list[uuid.UUID], *, limit: int = 10) -> list[str]:
    if not chunk_ids:
        return []
    rows = (
        db.query(Chunk.id, DocumentVersion.original_name)
        .join(DocumentVersion, DocumentVersion.id == Chunk.version_id)
        .filter(Chunk.id.in_(list(chunk_ids)[:80]))
        .all()
    )
    by = {r[0]: (r[1] or "") for r in rows}
    out: list[str] = []
    seen: set[str] = set()
    for cid in chunk_ids:
        nm = by.get(cid, "")
        if nm and nm not in seen:
            seen.add(nm)
            out.append(nm)
            if len(out) >= limit:
                break
    return out


def _boost_fused_by_filename(
    question: str,
    fused: list[tuple[uuid.UUID, float]],
    filenames_by_chunk: dict[uuid.UUID, str],
    *,
    title_weight: float = 0.35,
    work_stems: list[str] | None = None,
    soft_work_boost: float = 0.55,
) -> list[tuple[uuid.UUID, float]]:
    """Rebalance RRF with filename/title term overlap (BM25/dense stay unchanged).

    Optional ``work_stems`` apply a soft boost for matching filenames without
    dropping non-matching hybrid candidates.
    """

    if not fused:
        return fused
    qn = _norm_ru(question)
    terms = [
        t
        for t in re.findall(r"[\wа-яА-ЯёЁ]{4,}", qn, flags=re.UNICODE)
        if t not in _STOP
    ]
    stems = [s.lower() for s in (work_stems or []) if s]
    out: list[tuple[uuid.UUID, float]] = []
    for cid, score in fused:
        name = filenames_by_chunk.get(cid) or ""
        name_l = _norm_ru(name.replace("_", " ").replace("__", " "))
        name_pack = (name or "").lower().replace(" ", "_")
        hits = sum(1 for t in terms if t in name_l) if terms else 0
        bonus = title_weight * (hits / max(1, min(3, len(terms)))) if terms else 0.0
        if hits >= 2:
            bonus += title_weight * 0.5
        if stems and any(s in name_pack or s.replace("_", " ") in name_l for s in stems):
            bonus += soft_work_boost
        # Sibling version/law disambiguation at fusion stage.
        bonus += 0.85 * specifier_score_delta(question, name)
        out.append((cid, score + bonus))
    out.sort(key=lambda x: x[1], reverse=True)
    return out


def _base_chunk_query(
    db: Session,
    tenant_id,
    *,
    filename_prefix: str = "",
    name_contains: str | None = None,
    title_contains: str | None = None,
):
    q = (
        db.query(Chunk)
        .join(Document, Document.id == Chunk.document_id)
        .join(DocumentVersion, DocumentVersion.id == Chunk.version_id)
        .filter(
            Chunk.tenant_id == tenant_id,
            Document.tenant_id == tenant_id,
            Document.deleted_at.is_(None),
            Document.status != "deleted",
            Document.active_version_id == Chunk.version_id,
        )
    )
    prefixes = [p.strip() for p in (filename_prefix or "").split(",") if p.strip()]
    if len(prefixes) == 1:
        q = q.filter(DocumentVersion.original_name.startswith(prefixes[0]))
    elif len(prefixes) > 1:
        q = q.filter(or_(*[DocumentVersion.original_name.startswith(p) for p in prefixes]))
    if name_contains:
        q = q.filter(DocumentVersion.original_name.ilike(f"%{name_contains}%"))
    if title_contains and len(title_contains.strip()) >= 2:
        t = title_contains.strip()
        tnorm = t.replace(" ", "_")
        # Stem first token (Кавказского → Кавказск) for Cyrillic text match vs Latin filenames.
        first = re.split(r"\s+", t)[0]
        stem = re.sub(r"(ого|ему|ому|ой|ий|ая|ое|ые|ов|ей|ом|ем|у|а|я)$", "", first, flags=re.I)
        stem = stem if len(stem) >= 4 else first
        title_or = [
            DocumentVersion.original_name.ilike(f"%{tnorm}%"),
            DocumentVersion.original_name.ilike(f"%{t}%"),
            Chunk.text.ilike(f"%{stem}%"),
            Chunk.text.ilike(f"%{first}%"),
        ]
        # Author+title: keep author scope; allow text stem so Cyrillic titles hit Latin filenames.
        q = q.filter(or_(*title_or))
    return q


def _term_hit(term: str, text_l: str) -> int:
    """Count hits allowing light RU stemming (ё/е already normalized)."""
    if not term:
        return 0
    if term in text_l:
        return text_l.count(term)
    st = _stem_ru(term)
    if len(st) >= 4 and st != term and st in text_l:
        return text_l.count(st)
    return 0


def _bm25_rank_scanned(
    chunks: list[Any],
    question: str,
    *,
    limit: int,
    k1: float = 1.2,
    b: float = 0.75,
) -> list[uuid.UUID]:
    """Stdlib BM25-like rank over an in-memory chunk scan (no new deps / no PG extension)."""
    terms = [
        _norm_ru(t)
        for t in re.findall(r"[\wа-яА-ЯёЁ0-9]{3,}", question or "", flags=re.UNICODE)
        if _norm_ru(t) not in _STOP and len(t) >= 3
    ]
    if not terms or not chunks:
        return []

    def _lex_blob(ch: Any) -> str:
        meta = getattr(ch, "metadata_json", None) or {}
        idx = meta.get("index_text") if isinstance(meta, dict) else None
        return _norm_ru(idx or getattr(ch, "text", None) or "")

    docs = [(_lex_blob(ch), ch.id) for ch in chunks]
    N = len(docs)
    avgdl = sum(max(1, len(t.split())) for t, _ in docs) / max(1, N)
    df: dict[str, int] = {}
    for text_l, _ in docs:
        for term in set(terms):
            if _term_hit(term, text_l):
                df[term] = df.get(term, 0) + 1
    scored: list[tuple[float, uuid.UUID]] = []
    for text_l, cid in docs:
        dl = max(1, len(text_l.split()))
        score = 0.0
        for term in terms:
            tf = _term_hit(term, text_l)
            if tf <= 0:
                continue
            n_q = df.get(term, 0) or 1
            idf = math.log(1.0 + (N - n_q + 0.5) / (n_q + 0.5))
            denom = tf + k1 * (1.0 - b + b * dl / avgdl)
            score += idf * (tf * (k1 + 1.0)) / max(1e-9, denom)
        if score > 0:
            scored.append((score, cid))
    scored.sort(key=lambda x: x[0], reverse=True)
    return [cid for _, cid in scored[: max(10, limit * 4)]]


def diversify_chunks(
    chunks: list[Chunk],
    *,
    limit: int,
    max_per_document: int = 3,
    max_per_section: int = 2,
) -> list[Chunk]:
    """Soft diversity: prefer one chunk per document first, then fill with caps."""
    if not chunks or limit <= 0:
        return []
    max_per_document = max(1, int(max_per_document))
    max_per_section = max(1, int(max_per_section))

    def _sec(ch: Chunk) -> str:
        meta = ch.metadata_json or {}
        sec = ""
        if isinstance(meta, dict):
            sec = str(meta.get("section") or "")
        if not sec and ch.section_path:
            sec = " > ".join(str(x) for x in ch.section_path)
        return sec

    # Pass 1: first hit per document (keeps high-ranked unique docs in final top-k).
    picked: list[Chunk] = []
    seen_doc: set[uuid.UUID] = set()
    rest: list[Chunk] = []
    for ch in chunks:
        if ch.document_id in seen_doc:
            rest.append(ch)
            continue
        seen_doc.add(ch.document_id)
        picked.append(ch)
        if len(picked) >= limit:
            return picked

    doc_n: dict[uuid.UUID, int] = {c.document_id: 1 for c in picked}
    sec_n: dict[tuple[uuid.UUID, str], int] = {(c.document_id, _sec(c)): 1 for c in picked}
    deferred: list[Chunk] = []
    for ch in rest:
        did = ch.document_id
        skey = (did, _sec(ch))
        if doc_n.get(did, 0) >= max_per_document or sec_n.get(skey, 0) >= max_per_section:
            deferred.append(ch)
            continue
        picked.append(ch)
        doc_n[did] = doc_n.get(did, 0) + 1
        sec_n[skey] = sec_n.get(skey, 0) + 1
        if len(picked) >= limit:
            return picked
    for ch in deferred:
        if len(picked) >= limit:
            break
        picked.append(ch)
    return picked


def lexical_rank_ids(
    db: Session,
    tenant_id,
    question: str,
    *,
    limit: int = 50,
    scan: int = 800,
    filename_prefix: str = "",
    name_contains: str | None = None,
    title_contains: str | None = None,
    ranker: str | None = None,
) -> list[uuid.UUID]:
    """Lexical leg: `bm25` (default) in-memory or legacy PostgreSQL FTS (`fts`)."""

    focus = question or ""
    mode = (ranker or "").strip().lower()
    if not mode:
        try:
            from apps.api.settings import get_settings

            mode = (getattr(get_settings(), "lexical_ranker", None) or "bm25").strip().lower()
        except Exception:  # noqa: BLE001
            mode = "bm25"

    if mode in {"bm25", "okapi"}:
        q = _base_chunk_query(
            db,
            tenant_id,
            filename_prefix=filename_prefix,
            name_contains=name_contains,
            title_contains=title_contains,
        ).limit(max(50, min(5000, int(scan))))
        ids = _bm25_rank_scanned(list(q), focus, limit=limit)
        if ids:
            return ids

    # Legacy FTS ranking in SQL
    try:
        prefixes = [p.strip() for p in (filename_prefix or "").split(",") if p.strip()]
        sql = """
        SELECT c.id
        FROM chunks c
        JOIN documents d ON d.id = c.document_id
        JOIN document_versions v ON v.id = c.version_id
        WHERE c.tenant_id = :tenant
          AND d.deleted_at IS NULL
          AND d.status <> 'deleted'
          AND d.active_version_id = c.version_id
          AND to_tsvector('simple', coalesce(c.text,''))
              @@ plainto_tsquery('simple', :q)
        """
        params: dict[str, Any] = {"tenant": str(tenant_id), "q": focus[:500]}
        if len(prefixes) == 1:
            sql += " AND v.original_name LIKE :pfx"
            params["pfx"] = prefixes[0] + "%"
        if name_contains:
            sql += " AND v.original_name ILIKE :nc"
            params["nc"] = f"%{name_contains}%"
        if title_contains and len(title_contains.strip()) >= 2:
            first = re.split(r"\s+", title_contains.strip())[0]
            stem = re.sub(r"(ого|ему|ому|ой|ий|ая|ое|ые|ов|ей|ом|ем|у|а|я)$", "", first, flags=re.I)
            stem = stem if len(stem) >= 4 else first
            sql += " AND (v.original_name ILIKE :tc OR v.original_name ILIKE :tc2 OR c.text ILIKE :tc3 OR c.text ILIKE :tc4)"
            params["tc"] = f"%{title_contains.strip().replace(' ', '_')}%"
            params["tc2"] = f"%{title_contains.strip()}%"
            params["tc3"] = f"%{stem}%"
            params["tc4"] = f"%{first}%"
        sql += """
        ORDER BY ts_rank(to_tsvector('simple', coalesce(c.text,'')), plainto_tsquery('simple', :q)) DESC
        LIMIT :lim
        """
        params["lim"] = int(max(10, min(scan, limit * 8)))
        rows = db.execute(text(sql), params).fetchall()
        ids = [uuid.UUID(str(r[0])) for r in rows]
        # Cross-lang: plainto AND fails when EN labels are absent from RU docs.
        # Re-query long digit anchors alone and prepend those hits.
        digit_anchors = re.findall(r"\d{4,}", focus or "")
        if digit_anchors:
            dparams = dict(params)
            dparams["q"] = " ".join(digit_anchors)[:500]
            drows = db.execute(text(sql), dparams).fetchall()
            dids = [uuid.UUID(str(r[0])) for r in drows]
            if dids:
                seen = set(dids)
                ids = dids + [i for i in ids if i not in seen]
        if ids:
            return ids
    except Exception:
        db.rollback()

    # Fallback: term coverage on scanned rows
    q = _base_chunk_query(
        db,
        tenant_id,
        filename_prefix=filename_prefix,
        name_contains=name_contains,
        title_contains=title_contains,
    ).limit(max(50, min(5000, int(scan))))
    terms = [
        _norm_ru(t)
        for t in re.findall(r"[\wа-яА-ЯёЁ]{3,}", focus, flags=re.UNICODE)
        if _norm_ru(t) not in _STOP and len(t) >= 3
    ]
    scored: list[tuple[int, uuid.UUID]] = []
    for ch in q:
        text_l = _norm_ru(ch.text or "")
        score = sum(1 for t in terms if t in text_l)
        if score:
            scored.append((score, ch.id))
    scored.sort(key=lambda x: x[0], reverse=True)
    return [cid for _, cid in scored[: max(10, limit * 4)]]


def dense_scores_degenerate(scores: list[float] | tuple[float, ...] | None) -> bool:
    """True when every dense hit is non-positive — typical of a zero-vector index."""

    if not scores:
        return False
    try:
        return all(float(s) <= 0.0 for s in scores)
    except (TypeError, ValueError):
        return False


def dense_rank_ids(
    db: Session,
    tenant_id,
    question: str,
    *,
    limit: int = 50,
    filename_prefix: str = "",
    name_contains: str | None = None,
    scores_out: list[float] | None = None,
) -> list[uuid.UUID]:
    """Qdrant ANN when real embeddings exist; empty if unavailable/stub."""

    snap = get_capabilities_snapshot(refresh_if_stale_sec=60.0)
    policy = snap.get("policy") or {}
    if float(policy.get("vector_rrf_weight") or 0) <= 0:
        return []
    try:
        from apps.api.services.embeddings import embed_texts
        from apps.api.settings import get_settings
        from qdrant_client import QdrantClient
    except Exception:
        return []

    emb = embed_texts([question])
    if not emb.get("ok") or not emb.get("vectors"):
        return []
    settings = get_settings()
    from apps.api.services.qdrant_active import active_collection

    collection = active_collection(db)
    client = QdrantClient(url=settings.qdrant_url, timeout=20)
    prefs = [p.strip() for p in (filename_prefix or "").split(",") if p.strip()]
    try:
        from qdrant_client.http import models as qmodels

        must = [
            qmodels.FieldCondition(
                key="tenant_id", match=qmodels.MatchValue(value=str(tenant_id))
            )
        ]
        # Prefix inside ANN filter so foreign corpus does not consume top-k.
        if prefs:
            must.append(
                qmodels.FieldCondition(
                    key="filename_prefix_key",
                    match=qmodels.MatchAny(any=prefs),
                )
            )
        flt = qmodels.Filter(
            must=must,
            must_not=[
                qmodels.FieldCondition(
                    key="embedding_stub", match=qmodels.MatchValue(value=True)
                )
            ],
        )
        hits = client.search(
            collection_name=collection,
            query_vector=emb["vectors"][0],
            limit=max(10, limit * 4),
            query_filter=flt,
        )
    except Exception:
        return []

    # Map version/ordinal → chunk id via DB
    out: list[uuid.UUID] = []
    for h in hits:
        payload = h.payload or {}
        vid = payload.get("version_id")
        ord_ = payload.get("ordinal")
        if vid is None or ord_ is None:
            continue
        ch = (
            db.query(Chunk)
            .filter(Chunk.version_id == uuid.UUID(str(vid)), Chunk.ordinal == int(ord_))
            .first()
        )
        if not ch:
            continue
        if name_contains:
            ver = db.get(DocumentVersion, ch.version_id)
            if not ver or name_contains.lower() not in (ver.original_name or "").lower():
                continue
        # Post-filter safety for points missing filename_prefix_key / stale payload.
        if prefs:
            pl_key = str(payload.get("filename_prefix_key") or "")
            pl_name = str(payload.get("original_name") or "")
            if pl_key and pl_key not in prefs:
                continue
            if not pl_key:
                ver = db.get(DocumentVersion, ch.version_id)
                oname = (ver.original_name if ver else "") or pl_name
                if not any((oname or "").startswith(p) for p in prefs):
                    continue
        out.append(ch.id)
        if scores_out is not None:
            try:
                scores_out.append(float(h.score))
            except (TypeError, ValueError):
                scores_out.append(0.0)
    return out


def hybrid_retrieve(
    db: Session,
    tenant_id,
    question: str,
    *,
    limit: int | None = None,
    scan: int | None = None,
    filename_prefix: str = "",
    name_contains: str | None = None,
    title_contains: str | None = None,
    retrieval_mode: str | None = None,
    work_stem: str | None = None,
    work_stems: list[str] | None = None,
    want_ending: bool = False,
    even_sample: bool = False,
    diag: dict[str, Any] | None = None,
    work_pin_mode: str = "title",
) -> list[Chunk]:
    snap = get_capabilities_snapshot(refresh_if_stale_sec=60.0)
    policy = snap.get("policy") or {}
    limit = int(limit or policy.get("retrieve_limit") or 8)
    scan = int(scan or policy.get("retrieve_scan") or 800)
    # Pool before rerank: several× final top-k (CPU rerank budget). Default 4 —
    # enough for hybrid recall without drowning heuristic/model rerank on laptop.
    pool_mult = int(policy.get("retrieve_pool_mult") or 4)
    pool_mult = max(2, min(8, pool_mult))
    max_per_doc = int(policy.get("max_chunks_per_document") or 3)
    max_per_doc = max(1, min(8, max_per_doc))
    lex_w = float(policy.get("lexical_rrf_weight") or 1.0)
    vec_w = float(policy.get("vector_rrf_weight") or 0.0)
    mode = (retrieval_mode or "").strip().lower()
    if mode in {"lexical", "lex", "fts"}:
        vec_w = 0.0
        lex_w = 1.0
    elif mode in {"hybrid", "dense", "vector"} and vec_w <= 0:
        pass
    # Cross-lang technical asks (EN labels + shared digits): lean on lexical anchors —
    # dense bge-m3 alone often ranks unrelated RU prose above the invoice chunk.
    q_raw = question or ""
    digit_anchors = re.findall(r"\d{4,}", q_raw)
    mostly_latin = bool(re.search(r"[A-Za-z]", q_raw)) and not re.search(r"[А-Яа-яЁё]", q_raw)
    if mostly_latin and digit_anchors and vec_w > 0:
        lex_w = max(lex_w, 0.72)
        vec_w = max(0.0, 1.0 - lex_w)
    rerank_mode = policy.get("rerank_mode") or "heuristic"

    stems = [s.lower() for s in (work_stems or []) if s]
    if work_stem and work_stem.lower() not in stems:
        stems.insert(0, work_stem.lower())

    # Hard work filter: author prefix stays; work tokens applied post-fusion (OR).
    # Do not narrow FTS to a single chapter stem (Hero of Our Time is multi-file).
    nc = name_contains
    channel_limit = max(limit * pool_mult, limit)

    lex_ids = lexical_rank_ids(
        db,
        tenant_id,
        question,
        limit=channel_limit,
        scan=scan,
        filename_prefix=filename_prefix,
        name_contains=nc,
        title_contains=title_contains,
    )
    dense_ids: list[uuid.UUID] = []
    dense_scores: list[float] = []
    dense_ids_seen: list[uuid.UUID] = []
    dense_dropped_nonpositive = False
    if vec_w > 0:
        dense_ids = dense_rank_ids(
            db,
            tenant_id,
            question,
            limit=channel_limit,
            filename_prefix=filename_prefix,
            name_contains=nc,
            scores_out=dense_scores,
        )
        dense_ids_seen = list(dense_ids)
        if dense_ids and dense_scores_degenerate(dense_scores):
            # Zero / non-positive ANN scores are query-independent. Keep the
            # lexical channel and do not let the dense list dominate RRF.
            dense_dropped_nonpositive = True
            dense_ids = []
            vec_w = 0.0

    fused = rrf_fuse([lex_ids, dense_ids], weights=[lex_w, vec_w])
    if not fused and lex_ids:
        fused = [(i, 1.0) for i in lex_ids[:channel_limit]]
    # Soft title/filename rebalance so BM25/dense neighbors don't bury the named doc.
    fuse_ids_pre = [cid for cid, _ in fused[: max(limit * pool_mult, limit * 2)]]
    name_by_chunk: dict[uuid.UUID, str] = {}
    if fuse_ids_pre:
        rows = (
            db.query(Chunk.id, DocumentVersion.original_name)
            .join(DocumentVersion, DocumentVersion.id == Chunk.version_id)
            .filter(Chunk.id.in_(fuse_ids_pre))
            .all()
        )
        name_by_chunk = {r[0]: (r[1] or "") for r in rows}
        pin_mode_early = (work_pin_mode or "title").strip().lower()
        # Soft pin: stronger RRF boost for work stems; title pin still boosts lightly.
        fused = _boost_fused_by_filename(
            question,
            fused,
            name_by_chunk,
            work_stems=stems or None,
            soft_work_boost=0.65 if pin_mode_early in {"soft", "boost"} else 0.3,
        )
    top_ids = [cid for cid, _ in fused[: max(limit * pool_mult, limit)]]
    if diag is not None:
        diag["bm25_top5_docs"] = _unique_doc_names(db, lex_ids, limit=5)
        diag["dense_top5_docs"] = _unique_doc_names(db, dense_ids_seen or dense_ids, limit=5)
        diag["fused_top10_docs"] = _unique_doc_names(db, [i for i, _ in fused], limit=10)
        diag["dense_degenerate_zero_scores"] = dense_dropped_nonpositive
        if dense_dropped_nonpositive:
            diag["dense_channel"] = "dropped_nonpositive_scores"
        diag["filters_applied"] = {
            "work_pin": bool(stems),
            "author_pin": bool(nc),
            "title_pin": bool(title_contains),
            "score_cutoff": False,
            "filename_prefix": bool(filename_prefix),
            "dense_degenerate_zero_scores": dense_dropped_nonpositive,
        }
    if not top_ids:
        if diag is not None:
            diag["reranked_top5_docs"] = []
        return []

    chunks = db.query(Chunk).filter(Chunk.id.in_(top_ids)).all()
    by_id = {c.id: c for c in chunks}
    ordered = [by_id[i] for i in top_ids if i in by_id]

    # Promote chunks that literally contain long digit anchors from the query
    if digit_anchors:
        def _has_anchor(c: Chunk) -> bool:
            t = c.text or ""
            return any(d in t for d in digit_anchors)

        anchored = [c for c in ordered if _has_anchor(c)]
        if not anchored:
            for lid in lex_ids:
                ch = by_id.get(lid)
                if ch is None:
                    row = db.query(Chunk).filter(Chunk.id == lid).first()
                    if row:
                        by_id[lid] = row
                        ch = row
                if ch is not None and _has_anchor(ch):
                    anchored.append(ch)
        if anchored:
            rest = [c for c in ordered if c.id not in {a.id for a in anchored}]
            ordered = anchored + rest

    # Demote/drop navigation boilerplate (wikisource TOC, «Дата создания», …)
    try:
        from apps.api.services.answer_guard import is_boilerplate_text

        primary = [c for c in ordered if not is_boilerplate_text(c.text or "")]
        if primary:
            ordered = primary
    except Exception:  # noqa: BLE001
        pass

    # Work binding: restrict to matching filenames; also pull work-scoped candidates
    # so multi-file novels are not limited to whatever FTS returned first.
    if stems:
        def _name_ok(nm: str) -> bool:
            n = (nm or "").lower().replace(" ", "_")
            return any(s in n for s in stems)

        ver_q = db.query(DocumentVersion).join(Document, Document.id == DocumentVersion.document_id)
        ver_q = ver_q.filter(Document.tenant_id == tenant_id)
        if filename_prefix:
            ver_q = ver_q.filter(DocumentVersion.original_name.ilike(f"{filename_prefix}%"))
        if nc:
            ver_q = ver_q.filter(DocumentVersion.original_name.ilike(f"%{nc}%"))
        stem_versions = [v for v in ver_q.all() if _name_ok(v.original_name or "")]
        stem_ver_ids = [v.id for v in stem_versions]
        names = {v.id: v.original_name or "" for v in stem_versions}

        filtered = []
        if ordered:
            ver_ids = {c.version_id for c in ordered}
            miss = ver_ids - set(names)
            if miss:
                names.update(
                    {
                        v.id: v.original_name or ""
                        for v in db.query(DocumentVersion).filter(DocumentVersion.id.in_(miss)).all()
                    }
                )
            filtered = [c for c in ordered if _name_ok(names.get(c.version_id, ""))]

        scoped: list[Chunk] = []
        if stem_ver_ids:
            # Prefer chunks that mention question terms inside the bound works.
            qn = _norm_ru(question)
            terms = [
                t
                for t in re.findall(r"[\wа-яА-ЯёЁ]{4,}", qn, flags=re.UNICODE)
                if t not in _STOP
            ]
            cand = (
                db.query(Chunk)
                .filter(Chunk.version_id.in_(stem_ver_ids))
                .order_by(Chunk.ordinal.asc())
                .limit(min(400, max(80, limit * 40)))
                .all()
            )
            scored: list[tuple[float, Chunk]] = []
            for ch in cand:
                tl = _norm_ru(ch.text or "")
                cover = sum(1 for t in terms if t in tl) / max(1, len(terms))
                if cover <= 0 and terms:
                    continue
                scored.append((cover, ch))
            scored.sort(key=lambda x: x[0], reverse=True)
            scoped = [c for _, c in scored[: max(limit * 3, limit)]]

        # Merge policy:
        # - title/quoted hard pin: scoped first (work-bound), then fusion hits.
        # - soft pin: RRF/rerank boost only — keep full hybrid pool; optionally
        #   append scoped extras that fusion missed (never drop strong neighbors).
        pin_mode = (work_pin_mode or "title").strip().lower()
        promote_scoped = pin_mode in {"title", "hard", "strict"}
        seen: set[uuid.UUID] = set()
        merged: list[Chunk] = []
        if promote_scoped:
            primary = scoped + filtered
            for c in primary:
                if c.id in seen:
                    continue
                seen.add(c.id)
                merged.append(c)
            if merged:
                ordered = merged
            elif stem_ver_ids:
                by_stem = [c for c in ordered if c.version_id in set(stem_ver_ids)]
                if by_stem:
                    ordered = by_stem
        else:
            # Soft: keep fusion order intact; append unused scoped chunks at the end.
            for c in ordered:
                seen.add(c.id)
                merged.append(c)
            for c in scoped:
                if c.id in seen:
                    continue
                seen.add(c.id)
                merged.append(c)
            ordered = merged
        if diag is not None:
            fa = diag.setdefault("filters_applied", {})
            fa["work_pin_mode"] = pin_mode
    if even_sample and ordered:
        # Uniform sample across ordinals of the dominant work (summarize path).
        by_ver: dict[uuid.UUID, list[Chunk]] = {}
        for c in ordered:
            by_ver.setdefault(c.version_id, []).append(c)
        ver_id = max(by_ver.keys(), key=lambda v: len(by_ver[v]))
        full = (
            db.query(Chunk)
            .filter(Chunk.version_id == ver_id)
            .order_by(Chunk.ordinal.asc())
            .all()
        )
        if len(full) > limit:
            step = max(1, len(full) // limit)
            sampled = [full[i] for i in range(0, len(full), step)][: max(limit * 2, limit)]
            ordered = diversify_chunks(
                sampled,
                limit=limit,
                max_per_document=max_per_doc,
                max_per_section=2,
            )
        else:
            ordered = diversify_chunks(
                full,
                limit=limit,
                max_per_document=max_per_doc,
                max_per_section=2,
            )
    else:
        # model: /v1/rerank with heuristic fallback. heuristic/none: heuristic only.
        # Both paths must diversify; the old ``!= "model"`` guard skipped all three.
        ver_ids = {c.version_id for c in ordered}
        names = {
            v.id: v.original_name
            for v in db.query(DocumentVersion).filter(DocumentVersion.id.in_(ver_ids)).all()
        }
        profile = snap.get("profile") or {}
        model_ref = (
            policy.get("reranker_model_ref")
            or profile.get("reranker_model_ref")
            or "reranker"
        )
        ordered, rerank_diag = apply_candidate_rerank(
            question,
            ordered,
            rerank_mode=str(rerank_mode),
            filenames=names,
            want_ending=want_ending,
            work_stem=work_stem,
            model_ref=str(model_ref),
        )
        if diag is not None:
            diag.update(rerank_diag)
            diag["reranked_top5_docs"] = _unique_doc_names(db, [c.id for c in ordered], limit=5)
        if want_ending and ordered:
            # Force true tail of the bound work (not only high-ordinal among FTS hits).
            top_ver = ordered[0].version_id
            bound_ids = locals().get("stem_ver_ids") or []
            if bound_ids:
                counts = {
                    vid: db.query(Chunk).filter(Chunk.version_id == vid).count() for vid in bound_ids
                }
                top_ver = max(counts, key=lambda v: counts[v])
            full_tail = (
                db.query(Chunk)
                .filter(Chunk.version_id == top_ver)
                .order_by(Chunk.ordinal.desc())
                .limit(max(4, limit // 2))
                .all()
            )
            seen_t = {c.id for c in full_tail}
            rest = [c for c in ordered if c.id not in seen_t]
            ordered = full_tail + rest
        ordered = diversify_chunks(
            ordered,
            limit=max(limit * pool_mult, limit),
            max_per_document=max_per_doc,
            max_per_section=2,
        )
    return ordered[:limit]

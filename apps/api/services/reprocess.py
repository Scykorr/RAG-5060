"""Background reprocess: embeddings / normalize / analysis (L1b Step 3)."""

from __future__ import annotations

import threading
import time
import uuid
from datetime import datetime, timezone
from typing import Any

import structlog
from sqlalchemy.orm import Session

from apps.api.db import SessionLocal
from apps.api.models import Chunk, Document, DocumentVersion
from apps.api.services.embeddings import embed_texts, embedding_status
from apps.api.services.text_normalize import NORMALIZER_VERSION, normalize_document_text

log = structlog.get_logger()

_LOCK = threading.RLock()
_STATE: dict[str, Any] = {
    "job_id": None,
    "status": "idle",  # idle|running|ok|failed
    "scope": None,
    "where": None,
    "progress": 0,
    "total": 0,
    "done": 0,
    "errors": [],
    "started_at": None,
    "finished_at": None,
    "detail": None,
}


def get_reprocess_state() -> dict[str, Any]:
    with _LOCK:
        return dict(_STATE)


def _set(**kwargs: Any) -> None:
    with _LOCK:
        _STATE.update(kwargs)


def start_reprocess(*, scope: str, where: str = "all", tenant_id: uuid.UUID | None = None) -> dict[str, Any]:
    scope = (scope or "").strip().lower()
    if scope not in {"embeddings", "normalize", "analysis"}:
        return {"ok": False, "error": "scope must be embeddings|normalize|analysis"}
    with _LOCK:
        if _STATE.get("status") == "running":
            return {"ok": False, "error": "already_running", "state": dict(_STATE)}
        job_id = str(uuid.uuid4())
        _STATE.update(
            {
                "job_id": job_id,
                "status": "running",
                "scope": scope,
                "where": where,
                "progress": 0,
                "total": 0,
                "done": 0,
                "errors": [],
                "started_at": time.time(),
                "finished_at": None,
                "detail": "queued",
                "tenant_id": str(tenant_id) if tenant_id else None,
            }
        )

    t = threading.Thread(
        target=_run_job,
        kwargs={"job_id": job_id, "scope": scope, "where": where, "tenant_id": tenant_id},
        name=f"reprocess-{scope}",
        daemon=True,
    )
    t.start()
    return {"ok": True, "job_id": job_id, "scope": scope, "where": where, "status": "running"}


def _versions_query(db: Session, where: str, tenant_id: uuid.UUID | None):
    q = db.query(DocumentVersion).join(Document, Document.id == DocumentVersion.document_id)
    q = q.filter(Document.deleted_at.is_(None), Document.status != "deleted")
    if tenant_id:
        q = q.filter(DocumentVersion.tenant_id == tenant_id)
    where = (where or "all").lower()
    if where in {"pending", "embedding_pending", "empty"}:
        q = q.filter(DocumentVersion.status.in_(["embedding_pending", "embedding", "pending", "ready"]))
    elif where == "stub":
        # Versions marked ready historically but chunks lack real embeddings
        q = q.filter(DocumentVersion.status == "ready")
    elif where.startswith("prefix:"):
        prefix = where.split(":", 1)[1]
        q = q.filter(DocumentVersion.original_name.startswith(prefix))
    # all → no extra filter
    return q


def _run_job(*, job_id: str, scope: str, where: str, tenant_id: uuid.UUID | None) -> None:
    db = SessionLocal()
    try:
        _set(detail=f"scanning {scope}")
        versions = _versions_query(db, where, tenant_id).all()
        # For stub/all embeddings: also include ready docs whose chunks are embedding_status pending/missing
        if scope == "embeddings" and where in {"all", "stub", "empty"}:
            extra = []
            for v in list(versions):
                if where == "empty":
                    has_empty = False
                    for ch in db.query(Chunk).filter(Chunk.version_id == v.id).limit(200).all():
                        if (ch.metadata_json or {}).get("embedding_status") == "empty":
                            has_empty = True
                            break
                    if has_empty:
                        extra.append(v)
                    continue
                ch = (
                    db.query(Chunk)
                    .filter(Chunk.version_id == v.id)
                    .order_by(Chunk.ordinal)
                    .first()
                )
                meta = (ch.metadata_json or {}) if ch else {}
                st = meta.get("embedding_status")
                if where == "stub" and st == "ok":
                    continue
                extra.append(v)
            if where in {"stub", "empty"}:
                versions = extra
        total = len(versions)
        _set(total=total, done=0, progress=0, detail=f"total={total}")
        if total == 0:
            _set(status="ok", progress=100, finished_at=time.time(), detail="nothing_to_do")
            return

        if scope == "embeddings":
            _reprocess_embeddings(db, versions, job_id)
        elif scope == "normalize":
            _reprocess_normalize(db, versions, job_id)
        else:
            _reprocess_analysis(db, versions, job_id)
    except Exception as exc:  # noqa: BLE001
        log.exception("reprocess_failed", error=type(exc).__name__)
        _set(status="failed", finished_at=time.time(), detail=type(exc).__name__)
    finally:
        db.close()


def _reprocess_embeddings(db: Session, versions: list[DocumentVersion], job_id: str) -> None:
    st = embedding_status()
    if not st.get("available"):
        # Mark pending; do not delete Qdrant collection
        done = 0
        for v in versions:
            v.status = "embedding_pending"
            for ch in db.query(Chunk).filter(Chunk.version_id == v.id).all():
                meta = dict(ch.metadata_json or {})
                meta["embedding_status"] = "pending"
                meta["reprocess_marked_at"] = datetime.now(timezone.utc).isoformat()
                ch.metadata_json = meta
            done += 1
            _set(done=done, progress=int(100 * done / max(1, len(versions))))
        db.commit()
        _set(
            status="ok",
            finished_at=time.time(),
            detail="marked_embedding_pending; embedder unavailable — no collection deleted",
            errors=["embedding role unavailable; vectors not recomputed"],
        )
        return

    from apps.api.services.ingestion import _qdrant_upsert_vectors
    from apps.api.services.qdrant_active import active_collection, set_active_collection

    settings_dim = int(st.get("dim") or 0)
    model_ref = str(st.get("model_ref") or "embedder")
    slug = "".join(ch if ch.isalnum() else "_" for ch in model_ref)[:40]
    new_coll = f"chunks_{slug}_{settings_dim or 'd'}"[:60]
    previous = active_collection(db)
    _set(detail=f"target_collection={new_coll} previous={previous} (old kept)")
    t_embed = time.perf_counter()
    chunks_done = 0

    done = 0
    errors: list[str] = []
    window = 8  # embed+upsert in small windows so progress moves on huge docs
    for v in versions:
        chunks = db.query(Chunk).filter(Chunk.version_id == v.id).order_by(Chunk.ordinal).all()
        if not chunks:
            done += 1
            _set(done=done, progress=int(100 * done / max(1, len(versions))))
            continue
        # Resume: skip docs already written to this model/collection in a prior pass.
        already = 0
        for c in chunks:
            meta = dict(c.metadata_json or {})
            same_model = meta.get("embedding_model_id") in {model_ref, str(model_ref)}
            same_coll = meta.get("target_collection") in {None, new_coll, ""}
            if meta.get("embedding_status") == "ok" and same_model and meta.get("reprocessed_at") and same_coll:
                already += 1
        if already == len(chunks) and already > 0:
            # Mark target for future resumes
            for c in chunks:
                meta = dict(c.metadata_json or {})
                if meta.get("target_collection") != new_coll:
                    meta["target_collection"] = new_coll
                    c.metadata_json = meta
            db.commit()
            chunks_done += already
            done += 1
            elapsed = max(0.001, time.perf_counter() - t_embed)
            _set(
                done=done,
                progress=int(100 * done / max(1, len(versions))),
                chunks_done=chunks_done,
                sec_per_chunk=round(elapsed / max(1, chunks_done), 4),
                elapsed_sec=round(elapsed, 1),
                detail=f"skip_already {v.id} collection={new_coll}",
            )
            continue

        doc_ok = True
        doc_n = 0
        for start in range(0, len(chunks), window):
            part = chunks[start : start + window]
            texts = [c.text for c in part]
            pieces = [{"text": c.text} for c in part]
            # Retry empty/failed embedder responses with backoff (2s, 5s, 15s).
            emb: dict[str, Any] = {"ok": False}
            for attempt, pause in enumerate((0.0, 2.0, 5.0, 15.0)):
                if pause:
                    time.sleep(pause)
                emb = embed_texts(texts, model_ref=model_ref, timeout=90.0)
                vecs = emb.get("vectors") or []
                has_zero = False
                for vec in vecs:
                    if not vec or all(float(x) == 0.0 for x in vec):
                        has_zero = True
                        break
                if emb.get("ok") and vecs and not has_zero:
                    break
                emb = {
                    "ok": False,
                    "errors": (emb.get("errors") or [])
                    + (["zero_vector"] if has_zero else [])
                    + [f"retry={attempt}"],
                    "vectors": [],
                }
            if not emb.get("ok"):
                doc_ok = False
                errors.append(f"{v.id}@{start}:{';'.join((emb.get('errors') or [])[:3])}")
                for c in part:
                    meta = dict(c.metadata_json or {})
                    meta["embedding_status"] = "empty"
                    meta["target_collection"] = new_coll
                    c.metadata_json = meta
                db.commit()
                break
            try:
                # Never upsert zero vectors as ready.
                clean_vecs = []
                clean_pieces = []
                clean_chunks = []
                for c, vec, piece in zip(part, emb["vectors"], pieces):
                    if not vec or all(float(x) == 0.0 for x in vec):
                        meta = dict(c.metadata_json or {})
                        meta["embedding_status"] = "empty"
                        meta["target_collection"] = new_coll
                        c.metadata_json = meta
                        continue
                    clean_vecs.append(vec)
                    clean_pieces.append(piece)
                    clean_chunks.append(c)
                if not clean_vecs:
                    doc_ok = False
                    errors.append(f"{v.id}@{start}:all_zero_vectors")
                    db.commit()
                    break
                n = _qdrant_upsert_vectors(
                    v,
                    clean_pieces,
                    clean_vecs,
                    model_ref=str(emb.get("model_ref") or model_ref),
                    collection=new_coll,
                )
                for c in clean_chunks:
                    meta = dict(c.metadata_json or {})
                    meta["embedding_model_id"] = emb.get("model_ref")
                    meta["embedding_status"] = "ok"
                    meta["embedding_dim"] = emb.get("dim")
                    meta["target_collection"] = new_coll
                    meta["reprocessed_at"] = datetime.now(timezone.utc).isoformat()
                    c.metadata_json = meta
                doc_n += n
                chunks_done += n
                db.commit()
            except Exception as exc:  # noqa: BLE001
                doc_ok = False
                errors.append(f"{v.id}@{start}:{type(exc).__name__}")
                break
            elapsed = max(0.001, time.perf_counter() - t_embed)
            _set(
                done=done,
                progress=int(100 * (done + start / max(1, len(chunks))) / max(1, len(versions))),
                errors=errors[-20:],
                chunks_done=chunks_done,
                sec_per_chunk=round(elapsed / max(1, chunks_done), 4),
                elapsed_sec=round(elapsed, 1),
                detail=f"embedding {v.id} {start + len(part)}/{len(chunks)} → {new_coll}",
            )

        if doc_ok:
            v.status = "ready"
            v.indexed_chunk_count = doc_n or len(chunks)
        else:
            v.status = "embedding_pending"
        db.commit()
        done += 1
        elapsed = max(0.001, time.perf_counter() - t_embed)
        _set(
            done=done,
            progress=int(100 * done / max(1, len(versions))),
            errors=errors[-20:],
            chunks_done=chunks_done,
            sec_per_chunk=round(elapsed / max(1, chunks_done), 4),
            elapsed_sec=round(elapsed, 1),
        )

    zero_ratio = _sample_zero_ratio(new_coll)
    empty_ids: list[str] = []
    if versions:
        tid = versions[0].tenant_id
        for c in db.query(Chunk).filter(Chunk.tenant_id == tid).yield_per(500):
            if (c.metadata_json or {}).get("embedding_status") == "empty":
                empty_ids.append(str(c.id))
    empty_n = len(empty_ids)
    switched = False
    # Switch only when sample has no zeros AND no explicit empty chunks remain.
    if chunks_done > 0 and (zero_ratio == 0.0 or zero_ratio is None) and empty_n == 0:
        set_active_collection(db, new_coll)
        switched = True
    elapsed = max(0.001, time.perf_counter() - t_embed)
    reason = None
    if switched and not errors:
        status = "ok"
    elif switched:
        status = "ok_partial"
    else:
        status = "not_switched"
        reason = "zero_vectors" if (zero_ratio or 0) > 0 or empty_n else ("errors" if errors else "incomplete")
    detail = (
        f"embeddings_reprocessed collection={new_coll} status={status} "
        f"reason={reason} switched={switched} zero_ratio={zero_ratio} "
        f"zero_vectors≈{int(round((zero_ratio or 0) * 64))} (sample64) empty_chunks={empty_n} "
        f"chunks={chunks_done} active_collection={previous if not switched else new_coll} "
        f"new_collection={new_coll} sec_per_chunk={elapsed / max(1, chunks_done):.4f} errors={len(errors)}"
    )
    _set(
        status=status,
        finished_at=time.time(),
        detail=detail,
        errors=errors[-50:],
        zero_ratio=zero_ratio,
        zero_vectors_sample=int(round((zero_ratio or 0) * 64)) if zero_ratio is not None else None,
        empty_chunks=empty_n,
        empty_chunk_ids=empty_ids[:200],
        reason=reason,
        collection=new_coll,
        active_collection=previous if not switched else new_coll,
        new_collection=new_coll,
        switched=switched,
        sec_per_chunk=round(elapsed / max(1, chunks_done), 4),
        elapsed_sec=round(elapsed, 1),
        chunks_done=chunks_done,
        ui_message=(
            None
            if switched
            else (
                f"Новый индекс не включён: {empty_n or int(round((zero_ratio or 0) * 64))} чанков без эмбеддинга. "
                f"Работает прежний индекс ({previous}). Дообработать пустые — кнопка ниже."
            )
        ),
    )


def _sample_zero_ratio(collection: str, sample: int = 64) -> float | None:
    try:
        from qdrant_client import QdrantClient

        from apps.api.settings import get_settings

        client = QdrantClient(url=get_settings().qdrant_url, timeout=20)
        points, _ = client.scroll(collection_name=collection, limit=sample, with_vectors=True)
    except Exception:
        return None
    if not points:
        return None
    zeros = 0
    for point in points:
        vec = point.vector
        if isinstance(vec, dict):
            vec = next(iter(vec.values()), [])
        if not vec or all(float(x) == 0.0 for x in vec):
            zeros += 1
    return zeros / len(points)


def _reprocess_normalize(db: Session, versions: list[DocumentVersion], job_id: str) -> None:
    from apps.api.services.text_normalize import preferred_author_for_file

    done = 0
    mismatches = 0
    for v in versions:
        chunks = db.query(Chunk).filter(Chunk.version_id == v.id).order_by(Chunk.ordinal).all()
        sample = "\n".join((c.text or "")[:800] for c in chunks[:3])
        author_meta = preferred_author_for_file(v.original_name or "", sample)
        if author_meta.get("author_mismatch"):
            mismatches += 1
        for c in chunks:
            new_text, meta = normalize_document_text(c.text)
            c.text = new_text
            md = dict(c.metadata_json or {})
            md["normalizer_version"] = NORMALIZER_VERSION
            md["norm_meta"] = meta
            md["text_quality"] = meta.get("text_quality")
            md["normalized_at"] = datetime.now(timezone.utc).isoformat()
            md["filename_author"] = author_meta.get("filename_author")
            md["preferred_author_key"] = author_meta.get("preferred_author_key")
            md["author_mismatch"] = bool(author_meta.get("author_mismatch"))
            if md.get("embedding_status") == "ok":
                md["embedding_status"] = "stale"
            c.metadata_json = md
        db.commit()
        done += 1
        _set(done=done, progress=int(100 * done / max(1, len(versions))), author_mismatches=mismatches)
    _set(
        status="ok",
        finished_at=time.time(),
        detail=f"normalize_done author_mismatches={mismatches}",
        author_mismatches=mismatches,
    )


def _reprocess_analysis(db: Session, versions: list[DocumentVersion], job_id: str) -> None:
    """Mark analysis/summaries improvable; full Slice4 rewrite is heavier and opt-in later."""

    done = 0
    for v in versions:
        for c in db.query(Chunk).filter(Chunk.version_id == v.id).all():
            md = dict(c.metadata_json or {})
            md["analysis_status"] = "improvable"
            md["analysis_marked_at"] = datetime.now(timezone.utc).isoformat()
            c.metadata_json = md
        done += 1
        _set(done=done, progress=int(100 * done / max(1, len(versions))))
    db.commit()
    _set(status="ok", finished_at=time.time(), detail="analysis_marked_improvable")

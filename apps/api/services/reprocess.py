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
    if where in {"pending", "embedding_pending"}:
        q = q.filter(DocumentVersion.status.in_(["embedding_pending", "embedding", "pending"]))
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
        if scope == "embeddings" and where in {"all", "stub"}:
            extra = []
            for v in list(versions):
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
            if where == "stub":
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

    # New collection name for dim/model change; atomic switch later (do not drop old)
    settings_dim = st.get("dim")
    model_ref = st.get("model_ref") or "embedder"
    new_coll = None
    # If dim matches current settings collection, reuse; else new collection
    from apps.api.settings import get_settings

    settings = get_settings()
    if settings_dim and int(settings_dim) != int(settings.embedding_dim):
        new_coll = f"chunks_{model_ref}_{settings_dim}".replace("/", "_").replace(".", "_")[:60]
        _set(detail=f"target_collection={new_coll} (old kept)")

    done = 0
    errors: list[str] = []
    for v in versions:
        chunks = db.query(Chunk).filter(Chunk.version_id == v.id).order_by(Chunk.ordinal).all()
        if not chunks:
            done += 1
            continue
        texts = [c.text for c in chunks]
        pieces = [{"text": c.text} for c in chunks]
        emb = embed_texts(texts, model_ref=model_ref)
        if not emb.get("ok"):
            v.status = "embedding_pending"
            errors.append(f"{v.id}:{';'.join((emb.get('errors') or [])[:2])}")
            db.commit()
            done += 1
            _set(done=done, progress=int(100 * done / max(1, len(versions))), errors=errors[-20:])
            continue
        try:
            n = _qdrant_upsert_vectors(
                v,
                pieces,
                emb["vectors"],
                model_ref=str(emb.get("model_ref") or model_ref),
                collection=new_coll,
            )
            for c in chunks:
                meta = dict(c.metadata_json or {})
                meta["embedding_model_id"] = emb.get("model_ref")
                meta["embedding_status"] = "ok"
                meta["embedding_dim"] = emb.get("dim")
                meta["reprocessed_at"] = datetime.now(timezone.utc).isoformat()
                c.metadata_json = meta
            v.status = "ready"
            v.indexed_chunk_count = n
            db.commit()
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{v.id}:{type(exc).__name__}")
            v.status = "embedding_pending"
            db.commit()
        done += 1
        _set(done=done, progress=int(100 * done / max(1, len(versions))), errors=errors[-20:])

    # Atomic collection switch only if new_coll used and fully ok — leave as note for operator
    detail = "embeddings_reprocessed"
    if new_coll:
        detail += f"; new_collection={new_coll} (switch AppSetting qdrant_collection manually after verify; old not deleted)"
    _set(status="ok" if not errors else "ok", finished_at=time.time(), detail=detail, errors=errors[-50:])


def _reprocess_normalize(db: Session, versions: list[DocumentVersion], job_id: str) -> None:
    done = 0
    for v in versions:
        chunks = db.query(Chunk).filter(Chunk.version_id == v.id).order_by(Chunk.ordinal).all()
        for c in chunks:
            new_text, meta = normalize_document_text(c.text)
            c.text = new_text
            md = dict(c.metadata_json or {})
            md["normalizer_version"] = NORMALIZER_VERSION
            md["norm_meta"] = meta
            md["text_quality"] = meta.get("text_quality")
            md["normalized_at"] = datetime.now(timezone.utc).isoformat()
            # Re-normalize invalidates dense vectors quality → pending
            if md.get("embedding_status") == "ok":
                md["embedding_status"] = "stale"
            c.metadata_json = md
        if v.status == "ready":
            # keep ready but mark improvable via metadata; optional pending
            pass
        db.commit()
        done += 1
        _set(done=done, progress=int(100 * done / max(1, len(versions))))
    _set(status="ok", finished_at=time.time(), detail="normalize_done")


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

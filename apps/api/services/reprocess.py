"""Background reprocess: embeddings / normalize / analysis (L1b Step 3).

EMB-01 status contract (0.4.1):
- completed — empty vectors 0, request_errors 0, collection switched
- completed_with_empty — request_errors 0, empty > 0 after retries; NOT failed; switched=false
- failed — only real request/process errors (errors > 0) or uncaught exception
zero_ratio for switch decisions is counted over ALL points (full scroll), not a sample.
"""

from __future__ import annotations

import math
import threading
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Sequence

import structlog
from sqlalchemy.orm import Session

from apps.api.db import SessionLocal
from apps.api.models import Chunk, Document, DocumentVersion, IngestionJob
from apps.api.services.embeddings import embed_texts, embedding_status
from apps.api.services.text_normalize import NORMALIZER_VERSION, normalize_document_text

log = structlog.get_logger()

# Backoff between embed retries when the batch is empty / all-zero / wrong dim.
# Kept as a module constant (AppSetting hook later without migration).
EMBED_RETRY_PAUSES_SEC: tuple[float, ...] = (0.0, 2.0, 5.0, 15.0)

_LOCK = threading.RLock()
_STATE: dict[str, Any] = {
    "job_id": None,
    "status": "idle",  # idle|running|completed|completed_with_empty|failed|ok (legacy normalize)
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


def is_invalid_vector(vec: Any, *, expected_dim: int | None = None) -> bool:
    """True for empty, wrong dim, all-zero, or NaN vectors — must not be upserted."""

    if not isinstance(vec, (list, tuple)) or not vec:
        return True
    if expected_dim and len(vec) != expected_dim:
        return True
    try:
        vals = [float(x) for x in vec]
    except (TypeError, ValueError):
        return True
    if any(math.isnan(x) or math.isinf(x) for x in vals):
        return True
    return all(x == 0.0 for x in vals)


def decide_embedding_reprocess_outcome(
    *,
    chunks_total: int,
    chunks_ok: int,
    empty_n: int,
    request_errors: Sequence[str],
    zero_ratio: float | None,
    switched: bool,
    zero_vectors: int | None = None,
) -> dict[str, Any]:
    """Pure status decision — unit-tested. zero_ratio must be full-population (sampled=false)."""

    err_n = len(request_errors)
    qdrant_zeros = int(zero_vectors or 0)
    bad_n = max(empty_n, qdrant_zeros)
    if err_n > 0:
        status = "failed"
        reason = "request_errors"
    elif empty_n > 0 or (zero_ratio is not None and zero_ratio > 0) or qdrant_zeros > 0:
        status = "completed_with_empty"
        reason = "empty_vectors"
    elif chunks_ok <= 0 and chunks_total <= 0:
        status = "completed"
        reason = "nothing_to_do"
    elif not switched:
        status = "completed_with_empty"
        reason = "not_switched"
    else:
        status = "completed"
        reason = None

    if status == "completed":
        ui = (
            f"Готово: пересчитано {chunks_ok} чанков, пустых 0, "
            f"новый индекс включён."
        )
    elif status == "completed_with_empty":
        ui = (
            f"Пересчёт завершён без сетевых ошибок, но пустых/нулевых векторов: {bad_n}"
            f" (метаданные empty={empty_n}, нули в Qdrant={qdrant_zeros}). "
            f"Новый индекс не включён (работает прежний). "
            f"Нажмите «Дообработать пустые» или пересчитайте эмбеддинги снова."
        )
    else:
        ui = (
            f"Сбой пересчёта эмбеддингов: ошибок запроса {err_n}, пустых {empty_n}. "
            f"Индекс не переключён. См. детали в статусе."
        )
    return {
        "status": status,
        "reason": reason,
        "switched": switched,
        "empty_chunks": empty_n,
        "chunks_ok": chunks_ok,
        "chunks_total": chunks_total,
        "errors_count": err_n,
        "ui_message": ui,
    }


def _norm_model_ref(value: str | None) -> str:
    raw = (value or "").strip().lower().replace("\\", "/")
    raw = raw.rsplit("/", 1)[-1]
    if raw.endswith(".gguf"):
        raw = raw[: -len(".gguf")]
    return raw


def decide_embedding_recovery(
    *,
    collection_exists: bool,
    points: int,
    collection_model: str | None,
    collection_dim: int | None,
    current_model: str | None,
    current_dim: int | None,
    pending_chunks: int,
) -> str:
    """skip | pending | all. Healthy same-model index must not be fully rebuilt."""

    model_ok = True
    if collection_model and current_model:
        model_ok = _norm_model_ref(collection_model) == _norm_model_ref(current_model)
    dim_ok = True
    if collection_dim and current_dim:
        dim_ok = int(collection_dim) == int(current_dim)
    healthy = bool(collection_exists) and int(points or 0) > 0 and model_ok and dim_ok
    if healthy and int(pending_chunks or 0) <= 0:
        return "skip"
    if healthy and int(pending_chunks or 0) > 0:
        return "pending"
    return "all"


def inspect_active_embedding_index(db: Session) -> dict[str, Any]:
    """Active collection health for embedding recovery. Does not write Qdrant."""

    from apps.api.services.qdrant_active import active_collection

    st = embedding_status()
    coll = active_collection(db)
    out: dict[str, Any] = {
        "collection": coll,
        "collection_exists": False,
        "points": 0,
        "collection_model": None,
        "collection_dim": None,
        "current_model": st.get("model_ref"),
        "current_dim": st.get("dim"),
        "pending_chunks": 0,
    }
    pending = 0
    for ch in db.query(Chunk).yield_per(500):
        meta = ch.metadata_json or {}
        status = str(meta.get("embedding_status") or "")
        if status in {"pending", "empty"} or meta.get("embedding_pending"):
            pending += 1
    out["pending_chunks"] = pending
    try:
        from qdrant_client import QdrantClient

        from apps.api.settings import get_settings

        client = QdrantClient(url=get_settings().qdrant_url, timeout=30)
        names = {c.name for c in client.get_collections().collections}
        if coll not in names:
            return out
        info = client.get_collection(coll)
        out["collection_exists"] = True
        out["points"] = int(getattr(info, "points_count", 0) or 0)
        vectors = getattr(getattr(getattr(info, "config", None), "params", None), "vectors", None)
        size = getattr(vectors, "size", None)
        if size:
            out["collection_dim"] = int(size)
        points, _offset = client.scroll(
            collection_name=coll, limit=1, with_payload=True, with_vectors=False
        )
        if points:
            payload = points[0].payload or {}
            out["collection_model"] = payload.get("embedding_model_id")
    except Exception as exc:  # noqa: BLE001
        out["inspect_error"] = type(exc).__name__
    return out


def start_reprocess(*, scope: str, where: str = "all", tenant_id: uuid.UUID | None = None) -> dict[str, Any]:
    scope = (scope or "").strip().lower()
    if scope not in {"embeddings", "normalize", "analysis", "rechunk"}:
        return {"ok": False, "error": "scope must be embeddings|normalize|analysis|rechunk"}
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
        q = q.filter(DocumentVersion.status == "ready")
    elif where.startswith("prefix:"):
        prefix = where.split(":", 1)[1]
        q = q.filter(DocumentVersion.original_name.startswith(prefix))
    return q


def _run_job(*, job_id: str, scope: str, where: str, tenant_id: uuid.UUID | None) -> None:
    db = SessionLocal()
    try:
        _set(detail=f"scanning {scope}")
        versions = _versions_query(db, where, tenant_id).all()
        if scope == "embeddings" and where in {"all", "stub", "empty", "pending", "embedding_pending"}:
            extra = []
            for v in list(versions):
                if where in {"empty", "pending", "embedding_pending"}:
                    has_empty = False
                    for ch in db.query(Chunk).filter(Chunk.version_id == v.id).limit(200).all():
                        if (ch.metadata_json or {}).get("embedding_status") in {"empty", "pending"}:
                            has_empty = True
                            break
                    if v.status in {"embedding_pending", "embedding", "pending"}:
                        has_empty = True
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
            if where in {"stub", "empty", "pending", "embedding_pending"}:
                versions = extra
        total = len(versions)
        _set(total=total, done=0, progress=0, detail=f"total={total}")
        if total == 0:
            _set(status="completed", progress=100, finished_at=time.time(), detail="nothing_to_do")
            return

        if scope == "embeddings":
            _reprocess_embeddings(db, versions, job_id, where=where)
        elif scope == "normalize":
            _reprocess_normalize(db, versions, job_id)
        elif scope == "rechunk":
            _reprocess_rechunk(db, versions, job_id)
        else:
            _reprocess_analysis(db, versions, job_id)
    except Exception as exc:  # noqa: BLE001
        log.exception("reprocess_failed", error=type(exc).__name__)
        _set(
            status="failed",
            finished_at=time.time(),
            detail=type(exc).__name__,
            reason="exception",
            ui_message=f"Сбой процесса пересчёта: {type(exc).__name__}",
        )
    finally:
        db.close()


def _embed_batch_with_retries(
    texts: list[str],
    *,
    model_ref: str,
    expected_dim: int | None,
) -> dict[str, Any]:
    """Return ok vectors or ok=False after EMBED_RETRY_PAUSES_SEC. Never returns zeros as ok."""

    last: dict[str, Any] = {"ok": False, "errors": ["no_attempt"], "vectors": []}
    for attempt, pause in enumerate(EMBED_RETRY_PAUSES_SEC):
        if pause:
            time.sleep(pause)
        emb = embed_texts(texts, model_ref=model_ref, timeout=90.0)
        vecs = emb.get("vectors") or []
        bad = False
        if not emb.get("ok") or not vecs or len(vecs) != len(texts):
            bad = True
        else:
            for vec in vecs:
                if is_invalid_vector(vec, expected_dim=expected_dim or emb.get("dim")):
                    bad = True
                    break
        if not bad:
            return emb
        last = {
            "ok": False,
            "errors": (emb.get("errors") or [])
            + (["invalid_or_zero_vector"] if vecs else ["empty_response"])
            + [f"retry={attempt}"],
            "vectors": [],
            "model_ref": emb.get("model_ref") or model_ref,
            "dim": emb.get("dim"),
        }
    return last


def _mark_chunks_empty(chunks: list[Chunk], *, new_coll: str) -> None:
    for c in chunks:
        meta = dict(c.metadata_json or {})
        meta["embedding_status"] = "empty"
        meta["target_collection"] = new_coll
        meta["embedding_pending"] = True
        c.metadata_json = meta


def _upsert_clean(
    v: DocumentVersion,
    part: list[Chunk],
    emb: dict[str, Any],
    *,
    new_coll: str,
    model_ref: str,
    expected_dim: int | None,
) -> tuple[int, list[Chunk]]:
    """Upsert only valid vectors. Returns (upserted_count, still_empty_chunks)."""

    from apps.api.services.ingestion import _qdrant_upsert_vectors

    clean_vecs: list[list[float]] = []
    clean_pieces: list[dict[str, Any]] = []
    clean_chunks: list[Chunk] = []
    empty_chunks: list[Chunk] = []
    dim = expected_dim or emb.get("dim")
    for c, vec in zip(part, emb.get("vectors") or []):
        if is_invalid_vector(vec, expected_dim=dim):
            empty_chunks.append(c)
            continue
        clean_vecs.append(list(map(float, vec)))
        clean_pieces.append(
            {
                "text": c.text,
                "ordinal": int(c.ordinal),
                "chunk_id": str(c.id),
            }
        )
        clean_chunks.append(c)
    if not clean_vecs:
        _mark_chunks_empty(part, new_coll=new_coll)
        return 0, part
    n = _qdrant_upsert_vectors(
        v,
        clean_pieces,
        clean_vecs,
        model_ref=str(emb.get("model_ref") or model_ref),
        collection=new_coll,
        db=None,
    )
    # Filename payload + keyword index are mandatory on every embedding upsert.
    try:
        from qdrant_client import QdrantClient

        from apps.api.services.qdrant_payload import ensure_filename_payload_index
        from apps.api.settings import get_settings

        ensure_filename_payload_index(
            QdrantClient(url=get_settings().qdrant_url, timeout=30),
            new_coll,
        )
    except Exception:  # noqa: BLE001
        log.warning("filename_payload_index_skipped", collection=new_coll)
    for c in clean_chunks:
        meta = dict(c.metadata_json or {})
        meta["embedding_model_id"] = emb.get("model_ref") or model_ref
        meta["embedding_status"] = "ok"
        meta["embedding_dim"] = emb.get("dim") or dim
        meta["target_collection"] = new_coll
        meta["reprocessed_at"] = datetime.now(timezone.utc).isoformat()
        meta.pop("embedding_pending", None)
        c.metadata_json = meta
    if empty_chunks:
        _mark_chunks_empty(empty_chunks, new_coll=new_coll)
    return n, empty_chunks


def _reprocess_embeddings(
    db: Session,
    versions: list[DocumentVersion],
    job_id: str,
    *,
    where: str = "all",
) -> None:
    st = embedding_status()
    if not st.get("available"):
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
            status="failed",
            finished_at=time.time(),
            detail="embedder unavailable — no collection deleted",
            reason="embedder_unavailable",
            errors=["embedding role unavailable; vectors not recomputed"],
            ui_message="Эмбеддер недоступен. Индекс не менялся. Повторите, когда агрегатор поднят.",
        )
        return

    from apps.api.services.qdrant_active import active_collection, set_active_collection

    settings_dim = int(st.get("dim") or 0) or None
    model_ref = str(st.get("model_ref") or "embedder")
    slug = "".join(ch if ch.isalnum() else "_" for ch in model_ref)[:40]
    previous = active_collection(db)
    pending_only = (where or "all").lower() in {"pending", "embedding_pending", "empty"}
    # Catch-up of a few pending chunks stays in the active collection and keeps the pointer.
    if pending_only and previous:
        new_coll = previous
    else:
        new_coll = f"chunks_{slug}_{settings_dim or 'd'}"[:60]
    _set(detail=f"target_collection={new_coll} previous={previous} (old kept)")
    t_embed = time.perf_counter()
    chunks_done = 0
    chunks_total = 0

    # If PG metadata claims many "ok" vectors but Qdrant holds far fewer points
    # (volume wipe / partial run), disable skip_already for the whole job.
    claimed_ok = 0
    for v0 in versions:
        for c0 in db.query(Chunk).filter(Chunk.version_id == v0.id).yield_per(500):
            meta0 = c0.metadata_json or {}
            if meta0.get("embedding_status") != "ok":
                continue
            if meta0.get("embedding_model_id") not in {None, "", model_ref, str(model_ref)}:
                continue
            if meta0.get("target_collection") not in {None, "", new_coll}:
                continue
            claimed_ok += 1
    coll_points = _collection_points_count(new_coll)
    force_reembed = coll_points < max(1, int(claimed_ok * 0.95)) if claimed_ok else (
        coll_points <= 0 or _collection_is_all_zero(new_coll)
    )
    if force_reembed:
        log.info(
            "reprocess_force_reembed",
            collection=new_coll,
            claimed_ok=claimed_ok,
            coll_points=coll_points,
        )
        _set(detail=f"force_reembed collection={new_coll} claimed_ok={claimed_ok} points={coll_points}")

    done = 0
    request_errors: list[str] = []
    window = max(8, min(32, int(st.get("batch_size") or 16)))
    for v in versions:
        chunks = db.query(Chunk).filter(Chunk.version_id == v.id).order_by(Chunk.ordinal).all()
        chunks_total += len(chunks)
        if not chunks:
            done += 1
            _set(done=done, progress=int(100 * done / max(1, len(versions))))
            continue
        # Resume: skip docs already written to this model/collection in a prior pass.
        # Do not skip when collection is empty/all-zero OR under-covered vs PG "ok" claims.
        already = 0
        for c in chunks:
            meta = dict(c.metadata_json or {})
            same_model = meta.get("embedding_model_id") in {model_ref, str(model_ref)}
            same_coll = meta.get("target_collection") in {None, new_coll, ""}
            if meta.get("embedding_status") == "ok" and same_model and meta.get("reprocessed_at") and same_coll:
                already += 1
        if (
            already == len(chunks)
            and already > 0
            and not force_reembed
            and not _collection_is_all_zero(new_coll)
        ):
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
            texts = [
                ((c.metadata_json or {}).get("index_text") if isinstance(c.metadata_json, dict) else None)
                or c.text
                for c in part
            ]
            emb = _embed_batch_with_retries(texts, model_ref=model_ref, expected_dim=settings_dim)
            if not emb.get("ok"):
                # Exhausted retries → mark empty (not a hard request_error unless transport failed hard).
                errs = emb.get("errors") or []
                hard = any(
                    e
                    for e in errs
                    if isinstance(e, str)
                    and not e.startswith("retry=")
                    and e not in {"invalid_or_zero_vector", "empty_response", "zero_vector"}
                )
                _mark_chunks_empty(part, new_coll=new_coll)
                db.commit()
                if hard:
                    doc_ok = False
                    request_errors.append(f"{v.id}@{start}:{';'.join(str(x) for x in errs[:3])}")
                    break
                doc_ok = False
                continue
            try:
                n, _empty_part = _upsert_clean(
                    v, part, emb, new_coll=new_coll, model_ref=model_ref, expected_dim=settings_dim
                )
                if n == 0:
                    doc_ok = False
                    db.commit()
                    continue
                doc_n += n
                chunks_done += n
                db.commit()
            except Exception as exc:  # noqa: BLE001
                doc_ok = False
                request_errors.append(f"{v.id}@{start}:{type(exc).__name__}")
                break
            elapsed = max(0.001, time.perf_counter() - t_embed)
            _set(
                done=done,
                progress=int(100 * (done + start / max(1, len(chunks))) / max(1, len(versions))),
                errors=request_errors[-20:],
                chunks_done=chunks_done,
                sec_per_chunk=round(elapsed / max(1, chunks_done), 4),
                elapsed_sec=round(elapsed, 1),
                detail=f"embedding {v.id} {start + len(part)}/{len(chunks)} → {new_coll}",
            )

        if doc_ok:
            v.status = "ready"
            v.indexed_chunk_count = doc_n or len(chunks)
            db.query(IngestionJob).filter(IngestionJob.version_id == v.id).update(
                {
                    "stage": "ready",
                    "progress": 100,
                    "finished_at": datetime.now(timezone.utc),
                    "safe_error": None,
                    "error_code": None,
                },
                synchronize_session=False,
            )
        else:
            v.status = "embedding_pending"
        db.commit()
        done += 1
        elapsed = max(0.001, time.perf_counter() - t_embed)
        _set(
            done=done,
            progress=int(100 * done / max(1, len(versions))),
            errors=request_errors[-20:],
            chunks_done=chunks_done,
            sec_per_chunk=round(elapsed / max(1, chunks_done), 4),
            elapsed_sec=round(elapsed, 1),
        )

    # Final sweep: retry chunks still marked empty for this target collection.
    _set(detail=f"final_empty_pass collection={new_coll}")
    empty_chunks = (
        db.query(Chunk)
        .filter(Chunk.version_id.in_([v.id for v in versions]))
        .yield_per(200)
    )
    pending_empty: list[Chunk] = []
    for c in empty_chunks:
        if (c.metadata_json or {}).get("embedding_status") == "empty":
            pending_empty.append(c)
    recovered = 0
    for start in range(0, len(pending_empty), window):
        part = pending_empty[start : start + window]
        by_version: dict[Any, list[Chunk]] = {}
        for c in part:
            by_version.setdefault(c.version_id, []).append(c)
        for vid, group in by_version.items():
            v = next((x for x in versions if x.id == vid), None)
            if v is None:
                continue
            texts = [c.text for c in group]
            emb = _embed_batch_with_retries(texts, model_ref=model_ref, expected_dim=settings_dim)
            if not emb.get("ok"):
                _mark_chunks_empty(group, new_coll=new_coll)
                db.commit()
                continue
            try:
                n, _ = _upsert_clean(
                    v, group, emb, new_coll=new_coll, model_ref=model_ref, expected_dim=settings_dim
                )
                recovered += n
                chunks_done += n
                db.commit()
            except Exception as exc:  # noqa: BLE001
                request_errors.append(f"final:{vid}:{type(exc).__name__}")
                db.rollback()

    # Full population zero_ratio (not sample) + empty chunk counters.
    zero_stats = collection_vector_stats(new_coll, sample=None)
    zero_ratio = zero_stats.get("zero_ratio")
    empty_ids: list[str] = []
    if versions:
        tid = versions[0].tenant_id
        for c in db.query(Chunk).filter(Chunk.tenant_id == tid).yield_per(500):
            if (c.metadata_json or {}).get("embedding_status") == "empty":
                empty_ids.append(str(c.id))
    empty_n = len(empty_ids)
    switched = False
    points_n = int(zero_stats.get("points") or 0)
    # Refuse switch when Qdrant holds far fewer points than chunks we claim to have written
    # (guards against point-id collisions / partial upserts).
    coverage_ok = points_n >= max(1, int(chunks_done * 0.95)) if chunks_done else False
    if (
        chunks_done > 0
        and empty_n == 0
        and (zero_ratio == 0.0 or zero_ratio is None)
        and not request_errors
        and coverage_ok
    ):
        if new_coll != previous:
            set_active_collection(db, new_coll)
            switched = True
        else:
            switched = False
    elif chunks_done > 0 and not coverage_ok and not request_errors:
        # Surface under-count as empty/incomplete so status is not a false "completed".
        empty_n = max(empty_n, max(0, chunks_done - points_n))

    elapsed = max(0.001, time.perf_counter() - t_embed)
    outcome = decide_embedding_reprocess_outcome(
        chunks_total=chunks_total,
        chunks_ok=chunks_done,
        empty_n=empty_n,
        request_errors=request_errors,
        zero_ratio=zero_ratio,
        switched=switched,
        zero_vectors=zero_stats.get("zeros"),
    )
    detail = (
        f"embeddings_reprocessed collection={new_coll} status={outcome['status']} "
        f"reason={outcome['reason']} switched={switched} "
        f"zero_ratio={zero_ratio} sampled={zero_stats.get('sampled')} "
        f"points={zero_stats.get('points')} zero_vectors={zero_stats.get('zeros')} "
        f"empty_chunks={empty_n} chunks_ok={chunks_done} chunks_total={chunks_total} "
        f"recovered_final={recovered} "
        f"active_collection={previous if not switched else new_coll} "
        f"new_collection={new_coll} sec_per_chunk={elapsed / max(1, chunks_done):.4f} "
        f"errors={len(request_errors)}"
    )
    _set(
        status=outcome["status"],
        finished_at=time.time(),
        detail=detail,
        errors=request_errors[-50:],
        zero_ratio=zero_ratio,
        zero_vectors=zero_stats.get("zeros"),
        points_counted=zero_stats.get("points"),
        sampled=bool(zero_stats.get("sampled")),
        empty_chunks=empty_n,
        empty_chunk_ids=empty_ids[:200],
        reason=outcome["reason"],
        collection=new_coll,
        active_collection=previous if not switched else new_coll,
        new_collection=new_coll,
        switched=switched,
        sec_per_chunk=round(elapsed / max(1, chunks_done), 4),
        elapsed_sec=round(elapsed, 1),
        chunks_done=chunks_done,
        chunks_total=chunks_total,
        recovered_final=recovered,
        ui_message=outcome["ui_message"],
    )


def _collection_points_count(collection: str) -> int:
    """Cheap points_count from Qdrant collection info (0 if missing)."""

    try:
        from qdrant_client import QdrantClient

        from apps.api.settings import get_settings

        client = QdrantClient(url=get_settings().qdrant_url, timeout=30)
        info = client.get_collection(collection)
        return int(getattr(info, "points_count", 0) or 0)
    except Exception:  # noqa: BLE001
        return 0


def _collection_is_all_zero(collection: str) -> bool:
    """Fast guard for skip_already: True → must re-embed (all-zero OR empty/missing).

    Empty collection matters after Qdrant volume recreate while PG metadata still says
    embedding_status=ok — otherwise skip_already finishes in seconds with points=0.
    """

    stats = collection_vector_stats(collection, sample=32)
    ratio = stats.get("zero_ratio")
    points = int(stats.get("points") or 0)
    if points <= 0:
        return True
    return ratio is not None and ratio >= 0.99


def collection_vector_stats(collection: str, *, sample: int | None = None) -> dict[str, Any]:
    """Count zero/invalid vectors. sample=None → full scroll (sampled=false)."""

    try:
        from qdrant_client import QdrantClient

        from apps.api.settings import get_settings

        client = QdrantClient(url=get_settings().qdrant_url, timeout=60)
    except Exception as exc:  # noqa: BLE001
        return {"zero_ratio": None, "zeros": None, "points": 0, "sampled": False, "error": type(exc).__name__}

    zeros = 0
    points_n = 0
    sampled = sample is not None
    try:
        next_offset = None
        while True:
            limit = 64 if sample is None else min(64, max(1, sample - points_n))
            points, next_offset = client.scroll(
                collection_name=collection,
                limit=limit,
                offset=next_offset,
                with_vectors=True,
            )
            if not points:
                break
            for point in points:
                points_n += 1
                vec = point.vector
                if isinstance(vec, dict):
                    vec = next(iter(vec.values()), [])
                if is_invalid_vector(vec):
                    zeros += 1
                if sample is not None and points_n >= sample:
                    break
            if sample is not None and points_n >= sample:
                break
            if next_offset is None:
                break
    except Exception as exc:  # noqa: BLE001
        return {"zero_ratio": None, "zeros": zeros, "points": points_n, "sampled": sampled, "error": type(exc).__name__}

    if points_n == 0:
        return {"zero_ratio": None, "zeros": 0, "points": 0, "sampled": sampled}
    return {
        "zero_ratio": zeros / points_n,
        "zeros": zeros,
        "points": points_n,
        "sampled": sampled,
    }


def _sample_zero_ratio(collection: str, sample: int = 64) -> float | None:
    """Legacy helper — sample only. Prefer collection_vector_stats(..., sample=None)."""

    return collection_vector_stats(collection, sample=sample).get("zero_ratio")


def _reprocess_rechunk(db: Session, versions: list[DocumentVersion], job_id: str) -> None:
    """Explicit re-chunk from extracted text (section_path + index_text). Does not delete volumes."""
    from apps.api.services.ingestion import chunk_text
    from apps.api.services.section_chunking import SECTION_CTX_SCHEMA
    from apps.api.services.storage import data_root
    from apps.api.services.text_normalize import NORMALIZER_VERSION, normalize_document_text

    done = 0
    for v in versions:
        extracted = data_root() / "extracted" / f"{v.id}.txt"
        if extracted.is_file():
            raw = extracted.read_text(encoding="utf-8", errors="replace")
        else:
            # Fall back to concatenating existing chunk bodies
            old = db.query(Chunk).filter(Chunk.version_id == v.id).order_by(Chunk.ordinal).all()
            raw = "\n\n".join(c.text or "" for c in old)
        if not (raw or "").strip():
            done += 1
            _set(done=done, progress=int(100 * done / max(1, len(versions))), detail=f"skip_empty {v.id}")
            continue
        text, norm_meta = normalize_document_text(raw)
        pieces = chunk_text(text, document_name=v.original_name)
        db.query(Chunk).filter(Chunk.version_id == v.id).delete()
        for i, piece in enumerate(pieces):
            section = piece.get("section") or ""
            sec_path = piece.get("section_path") or ([] if not section else [section])
            db.add(
                Chunk(
                    tenant_id=v.tenant_id,
                    document_id=v.document_id,
                    version_id=v.id,
                    ordinal=i,
                    text=piece["text"],
                    page_start=piece.get("page"),
                    page_end=piece.get("page"),
                    section_path=sec_path or None,
                    token_count=max(1, len(piece["text"]) // 4),
                    metadata_json={
                        "normalizer_version": NORMALIZER_VERSION,
                        "text_quality": norm_meta.get("text_quality"),
                        "norm_meta": norm_meta,
                        "section": section,
                        "index_text": piece.get("index_text") or piece["text"],
                        "index_schema": piece.get("index_schema") or SECTION_CTX_SCHEMA,
                        "embedding_status": "stale",
                        "rechunked_at": datetime.now(timezone.utc).isoformat(),
                    },
                )
            )
        v.expected_chunk_count = len(pieces)
        v.indexed_chunk_count = 0
        if v.status == "ready":
            v.status = "embedding_pending"
        db.commit()
        done += 1
        _set(done=done, progress=int(100 * done / max(1, len(versions))), detail=f"rechunk {v.id} n={len(pieces)}")
    _set(
        status="completed",
        finished_at=time.time(),
        detail=f"rechunk_done schema={SECTION_CTX_SCHEMA}; next POST /api/reprocess?scope=embeddings",
    )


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
        status="completed",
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
    _set(status="completed", finished_at=time.time(), detail="analysis_marked_improvable")

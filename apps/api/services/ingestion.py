from __future__ import annotations

import hashlib
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy.orm import Session

from apps.api.models import Chunk, Document, DocumentVersion, IngestionJob
from apps.api.services.storage import data_root
from apps.api.settings import get_settings


def _qdrant_upsert_vectors(
    version: DocumentVersion,
    pieces: list[dict],
    vectors: list[list[float]],
    *,
    model_ref: str,
    collection: str | None = None,
    db: Session | None = None,
) -> int:
    """Upsert only real vectors. Never writes zeros.

    Collection defaults to ``active_collection(db)`` — same pointer retrieval uses.
    """

    settings = get_settings()
    from apps.api.services.qdrant_active import active_collection
    from apps.api.services.qdrant_payload import (
        chunk_payload_filename_fields,
        ensure_filename_payload_index,
    )

    coll = collection or active_collection(db)
    if len(pieces) != len(vectors) or not vectors:
        return 0
    dim = len(vectors[0])
    try:
        from qdrant_client import QdrantClient
        from qdrant_client.http import models as qmodels
    except ImportError:
        return 0
    client = QdrantClient(url=settings.qdrant_url, timeout=30)
    names = {c.name for c in client.get_collections().collections}
    if coll not in names:
        client.create_collection(
            collection_name=coll,
            vectors_config=qmodels.VectorParams(size=dim, distance=qmodels.Distance.COSINE),
        )
    ensure_filename_payload_index(client, coll)
    name_fields = chunk_payload_filename_fields(version.original_name)
    points = []
    version_uuid = uuid.UUID(str(version.id))
    for i, (piece, vec) in enumerate(zip(pieces, vectors)):
        if not vec or all(float(x) == 0.0 for x in vec):
            raise ValueError(f"refusing zero vector at ordinal {i}")
        # Prefer stable chunk id / absolute ordinal. Batch index `i` alone is wrong for
        # windowed reprocess (every window rewrote chunk:0..N-1 and collapsed the index).
        ordinal = piece.get("ordinal")
        if not isinstance(ordinal, int):
            ordinal = i
        chunk_key = piece.get("chunk_id") or piece.get("id")
        if chunk_key:
            point_id = str(uuid.uuid5(version_uuid, f"chunk_id:{chunk_key}"))
        else:
            point_id = str(uuid.uuid5(version_uuid, f"chunk:{ordinal}"))
        points.append(
            qmodels.PointStruct(
                id=point_id,
                vector=vec,
                payload={
                    "tenant_id": str(version.tenant_id),
                    "document_id": str(version.document_id),
                    "version_id": str(version.id),
                    "ordinal": ordinal,
                    "chunk_id": str(chunk_key) if chunk_key else None,
                    "embedding_model_id": model_ref,
                    "embedding_stub": False,
                    "text_preview": (piece.get("text") or "")[:180],
                    **name_fields,
                },
            )
        )
    if points:
        client.upsert(collection_name=coll, points=points)
    return len(points)


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def extract_text(path: Path, mime: str) -> tuple[str, str]:
    """Return (text, status) status ready|needs_ocr|failed."""
    suffix = path.suffix.lower()
    if suffix in {".txt", ".md"} or mime.startswith("text/"):
        raw = path.read_bytes()
        for enc in ("utf-8", "utf-8-sig", "cp1251", "latin-1"):
            try:
                return raw.decode(enc), "ready"
            except UnicodeDecodeError:
                continue
        return raw.decode("utf-8", errors="replace"), "ready"
    if suffix == ".pdf":
        try:
            from pypdf import PdfReader

            reader = PdfReader(str(path))
            parts = []
            for i, page in enumerate(reader.pages):
                t = page.extract_text() or ""
                if t.strip():
                    parts.append(f"[[page:{i+1}]]\n{t}")
            text = "\n\n".join(parts).strip()
            if not text:
                return "", "needs_ocr"
            return text, "ready"
        except Exception as exc:  # noqa: BLE001
            return "", f"failed:{type(exc).__name__}"
    if suffix == ".docx":
        try:
            import zipfile
            from xml.etree import ElementTree as ET

            with zipfile.ZipFile(path) as zf:
                xml = zf.read("word/document.xml")
            root = ET.fromstring(xml)
            ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
            texts = [n.text for n in root.findall(".//w:t", ns) if n.text]
            text = "\n".join(texts).strip()
            return (text, "ready") if text else ("", "failed:empty")
        except Exception as exc:  # noqa: BLE001
            return "", f"failed:{type(exc).__name__}"
    return "", "failed:unsupported"


def chunk_text(
    text: str,
    target_chars: int | None = None,
    overlap: int = 200,
    *,
    document_name: str | None = None,
) -> list[dict]:
    """Split document text into chunks with optional section metadata.

    Prefer section-aware path (Markdown ATX/Setext + conservative .txt headings).
    Display ``text`` stays clean; ``index_text`` carries document · section prefix.
    """
    from apps.api.services.section_chunking import chunk_text_with_sections

    return chunk_text_with_sections(
        text,
        document_name=document_name,
        target_chars=target_chars,
        overlap=overlap,
    )


def process_job(db: Session, job_id: uuid.UUID) -> None:
    job = db.get(IngestionJob, job_id)
    if not job:
        return
    version = db.get(DocumentVersion, job.version_id)
    doc = db.get(Document, job.document_id)
    if not version or not doc:
        return
    job.stage = "parsing"
    job.started_at = datetime.now(timezone.utc)
    job.attempts += 1
    db.commit()

    path = Path(version.storage_key)
    if not path.is_absolute():
        path = data_root() / path
    text, st = extract_text(path, version.mime_type)
    if st.startswith("failed") or st == "needs_ocr":
        version.status = "needs_ocr" if st == "needs_ocr" else "failed"
        job.stage = "failed"
        job.safe_error = st
        job.finished_at = datetime.now(timezone.utc)
        db.commit()
        return

    from apps.api.services.text_normalize import NORMALIZER_VERSION, normalize_document_text

    text, norm_meta = normalize_document_text(text)
    extracted = data_root() / "extracted" / f"{version.id}.txt"
    extracted.parent.mkdir(parents=True, exist_ok=True)
    extracted.write_text(text, encoding="utf-8")

    job.stage = "chunking"
    version.status = "chunking"
    db.commit()

    pieces = chunk_text(text, document_name=version.original_name)
    # clear old chunks for version
    db.query(Chunk).filter(Chunk.version_id == version.id).delete()
    provenance_base = {
        "normalizer_version": NORMALIZER_VERSION,
        "text_quality": norm_meta.get("text_quality"),
        "norm_meta": norm_meta,
    }
    for i, piece in enumerate(pieces):
        section = piece.get("section") or ""
        sec_path = piece.get("section_path") or ([] if not section else [section])
        db.add(
            Chunk(
                tenant_id=version.tenant_id,
                document_id=version.document_id,
                version_id=version.id,
                ordinal=i,
                text=piece["text"],
                page_start=piece.get("page"),
                page_end=piece.get("page"),
                section_path=sec_path or None,
                token_count=max(1, len(piece["text"]) // 4),
                metadata_json={
                    **provenance_base,
                    "section": section,
                    "index_text": piece.get("index_text") or piece["text"],
                    "index_schema": piece.get("index_schema"),
                    "embedding_model_id": None,
                    "embedding_status": "pending",
                },
            )
        )
    version.expected_chunk_count = len(pieces)
    db.commit()

    # --- Embedding stage: never write zeros; pending if role unavailable ---
    job.stage = "embedding"
    version.status = "embedding"
    db.commit()

    from apps.api.services.embeddings import embed_texts

    # Embed contextual index_text; Qdrant preview keeps clean display text via pieces["text"].
    texts = [p.get("index_text") or p["text"] for p in pieces]
    emb = embed_texts(texts) if texts else {"ok": False, "pending": True, "errors": ["empty"], "vectors": []}
    indexed = 0
    if emb.get("ok") and emb.get("vectors"):
        try:
            indexed = _qdrant_upsert_vectors(
                version,
                pieces,
                emb["vectors"],
                model_ref=str(emb.get("model_ref") or "unknown"),
                db=db,
            )
            # stamp provenance on chunks
            for ch in db.query(Chunk).filter(Chunk.version_id == version.id).all():
                meta = dict(ch.metadata_json or {})
                meta["embedding_model_id"] = emb.get("model_ref")
                meta["embedding_status"] = "ok"
                meta["embedding_dim"] = emb.get("dim")
                ch.metadata_json = meta
            version.indexed_chunk_count = indexed
            version.status = "ready"
            job.stage = "ready"
            job.safe_error = None
        except Exception as exc:  # noqa: BLE001
            version.indexed_chunk_count = len(pieces)
            version.status = "embedding_pending"
            job.stage = "embedding_pending"
            job.safe_error = f"qdrant_upsert:{type(exc).__name__}"
    elif emb.get("quality_failed"):
        version.indexed_chunk_count = len(pieces)
        version.status = "failed"
        job.stage = "failed"
        job.error_code = "embed_quality"
        job.safe_error = "; ".join((emb.get("errors") or [])[:5]) or "embed_quality"
    else:
        # Lexical-usable corpus without dense vectors
        version.indexed_chunk_count = len(pieces)
        version.status = "embedding_pending"
        job.stage = "embedding_pending"
        job.safe_error = "; ".join((emb.get("errors") or [])[:3]) or "embedding_pending"
        for ch in db.query(Chunk).filter(Chunk.version_id == version.id).all():
            meta = dict(ch.metadata_json or {})
            meta["embedding_status"] = "pending"
            meta["embedding_model_id"] = emb.get("model_ref")
            ch.metadata_json = meta

    doc.active_version_id = version.id
    doc.status = "active"
    # Searchable even when embedding_pending (lexical path)
    if version.status in {"ready", "embedding_pending"}:
        job.progress = 100
        job.finished_at = datetime.now(timezone.utc)
    elif version.status == "failed":
        job.finished_at = datetime.now(timezone.utc)
    db.commit()
    try:
        from apps.api.services.quality_trigger import after_ingestion_ready

        after_ingestion_ready(job.tenant_id)
    except Exception:  # noqa: BLE001
        pass
    try:
        from apps.api.services.graph.jobs import schedule_after_ingestion

        schedule_after_ingestion(job.tenant_id, job.document_id, version.id)
    except Exception:  # noqa: BLE001
        pass
    try:
        from apps.api.services.work_catalog import invalidate_work_catalog

        invalidate_work_catalog(job.tenant_id)
    except Exception:  # noqa: BLE001
        pass


def create_upload(
    db: Session,
    *,
    tenant_id: uuid.UUID,
    owner_id: uuid.UUID,
    filename: str,
    mime: str,
    data: bytes,
) -> tuple[Document, DocumentVersion, IngestionJob]:
    digest = _sha256(data)
    doc = Document(tenant_id=tenant_id, owner_id=owner_id, status="processing")
    db.add(doc)
    db.flush()
    rel = Path("originals") / str(tenant_id) / f"{doc.id}_{filename}"
    abs_path = data_root() / rel
    abs_path.parent.mkdir(parents=True, exist_ok=True)
    abs_path.write_bytes(data)
    version = DocumentVersion(
        tenant_id=tenant_id,
        document_id=doc.id,
        version_number=1,
        sha256=digest,
        original_name=filename,
        mime_type=mime or "application/octet-stream",
        storage_key=str(abs_path),
        status="pending",
    )
    db.add(version)
    db.flush()
    job = IngestionJob(
        tenant_id=tenant_id,
        document_id=doc.id,
        version_id=version.id,
        stage="queued",
    )
    db.add(job)
    db.commit()
    db.refresh(doc)
    db.refresh(version)
    db.refresh(job)
    process_job(db, job.id)
    db.refresh(doc)
    db.refresh(version)
    db.refresh(job)
    return doc, version, job
